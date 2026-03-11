import tempfile
import time
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

import requests
from moviepy.video.io.VideoFileClip import VideoFileClip

from ..core.config import GROQ_BASE_URL, GROQ_WHISPER_MODEL, OPENROUTER_BASE_URL, OPENROUTER_METADATA_MODELS, UPLOAD_DIR
from ..core.logging import logger

class TranscriptService:
    def __init__(
        self,
        groq_api_key: Optional[str],
        openrouter_api_key: Optional[str],
        groq_base_url: str = GROQ_BASE_URL,
        whisper_model: str = GROQ_WHISPER_MODEL,
        summary_models: Optional[List[str]] = None,
    ):
        self.groq_api_key = groq_api_key
        self.openrouter_api_key = openrouter_api_key
        self.groq_base_url = groq_base_url.rstrip("/")
        self.whisper_model = whisper_model
        self.summary_models = list(summary_models or OPENROUTER_METADATA_MODELS)
        self.summary_attempts_per_model = 2

    def generate_notes_from_video(
        self,
        video_path: Path,
        selected_summary_model: Optional[str] = None,
        progress_callback: Optional[Callable[[Dict], None]] = None,
    ) -> Dict:
        audio_path: Optional[Path] = None
        try:
            self._emit(progress_callback, {"event": "stage", "stage": "Extracting audio from video..."})
            audio_path = self._extract_audio(video_path)

            self._emit(
                progress_callback,
                {
                    "event": "stage",
                    "stage": f"Transcribing audio with Groq ({self.whisper_model})...",
                    "transcription_model": self.whisper_model,
                },
            )
            transcript_text = self._transcribe_with_groq(audio_path)
            if not transcript_text:
                raise RuntimeError("Transcript is empty.")
            self._emit(
                progress_callback,
                {
                    "event": "transcript_ready",
                    "full_transcript": transcript_text,
                },
            )

            self._emit(progress_callback, {"event": "stage", "stage": "Summarizing transcript into clean notes..."})
            summary_notes, summary_model, used_fallback = self._summarize_transcript(
                transcript_text,
                progress_callback,
                selected_summary_model=selected_summary_model,
            )

            return {
                "full_transcript": transcript_text,
                "summary_notes": summary_notes,
                "transcription_model": self.whisper_model,
                "summary_model": summary_model,
                "summary_fallback_used": used_fallback,
            }
        finally:
            if audio_path and audio_path.exists():
                try:
                    audio_path.unlink(missing_ok=True)
                except Exception:
                    logger.exception("Failed to remove temporary audio file.")

    def generate_summary_from_transcript(
        self,
        transcript_text: str,
        selected_summary_model: Optional[str] = None,
        progress_callback: Optional[Callable[[Dict], None]] = None,
    ) -> Dict:
        if not transcript_text.strip():
            raise RuntimeError("No transcript is available. Please generate transcript from video first.")

        self._emit(
            progress_callback,
            {
                "event": "transcript_ready",
                "full_transcript": transcript_text,
            },
        )
        self._emit(progress_callback, {"event": "stage", "stage": "Summarizing existing transcript..."})
        summary_notes, summary_model, used_fallback = self._summarize_transcript(
            transcript_text,
            progress_callback,
            selected_summary_model=selected_summary_model,
        )
        return {
            "full_transcript": transcript_text,
            "summary_notes": summary_notes,
            "transcription_model": self.whisper_model,
            "summary_model": summary_model,
            "summary_fallback_used": used_fallback,
        }

    @staticmethod
    def _emit(progress_callback: Optional[Callable[[Dict], None]], event: Dict) -> None:
        if progress_callback:
            progress_callback(event)

    def _extract_audio(self, video_path: Path) -> Path:
        if not video_path.exists():
            raise FileNotFoundError(f"Video file not found: {video_path}")

        with tempfile.NamedTemporaryFile(dir=UPLOAD_DIR, delete=False, suffix=".mp3") as tmp_file:
            audio_path = Path(tmp_file.name)

        try:
            with VideoFileClip(str(video_path)) as clip:
                if clip.audio is None:
                    raise RuntimeError("Video does not contain an audio track.")
                clip.audio.write_audiofile(str(audio_path), codec="mp3", logger=None)
            return audio_path
        except Exception:
            audio_path.unlink(missing_ok=True)
            raise

    def _transcribe_with_groq(self, audio_path: Path) -> str:
        if not self.groq_api_key:
            raise RuntimeError("GROQ_API_KEY is missing.")

        headers = {"Authorization": f"Bearer {self.groq_api_key}"}
        data = {
            "model": self.whisper_model,
            "response_format": "json",
            "temperature": "0",
        }
        with audio_path.open("rb") as audio_file:
            files = {"file": (audio_path.name, audio_file, "audio/mpeg")}
            response = requests.post(
                f"{self.groq_base_url}/audio/transcriptions",
                headers=headers,
                data=data,
                files=files,
                timeout=300,
            )
        response.raise_for_status()
        payload = response.json()
        transcript_text = str(payload.get("text", "")).strip()
        if not transcript_text:
            raise RuntimeError("Groq transcription returned empty text.")
        return transcript_text

    def _summarize_transcript(
        self,
        transcript_text: str,
        progress_callback: Optional[Callable[[Dict], None]] = None,
        selected_summary_model: Optional[str] = None,
    ) -> Tuple[str, str, bool]:
        if not transcript_text.strip():
            return self._local_summary(transcript_text), "local-summary", True

        if not self.openrouter_api_key:
            logger.warning("OPENROUTER_API_KEY missing for transcript summary. Using local summary.")
            return self._local_summary(transcript_text), "local-summary", True

        if selected_summary_model and selected_summary_model not in self.summary_models:
            raise RuntimeError(
                f"Selected summary model '{selected_summary_model}' is not available. Please select another model."
            )

        models_to_try = [selected_summary_model] if selected_summary_model else list(self.summary_models)
        user_selected_model = bool(selected_summary_model)

        prompt = f"""
You are summarizing a video transcript into concise notes for YouTube metadata generation.

Requirements:
1. Keep only meaningful content and remove filler words, repetitions, and off-topic chatter.
2. Keep names, products, features, claims, and key moments.
3. Output clean notes in plain text with:
   - Topic
   - Audience
   - 8 to 12 key points
   - Tone/style
   - Important keywords/entities
4. Keep total length between 180 and 320 words.
5. Do not include markdown code fences.

Transcript:
{transcript_text}
"""

        headers = {
            "Authorization": f"Bearer {self.openrouter_api_key}",
            "Content-Type": "application/json",
        }
        last_error = "Summary generation failed."
        for model in models_to_try:
            for attempt in range(1, self.summary_attempts_per_model + 1):
                self._emit(
                    progress_callback,
                    {
                        "event": "summary_attempt_start",
                        "model": model,
                        "attempt": attempt,
                        "started_at": time.time(),
                    },
                )
                data = {
                    "model": model,
                    "messages": [
                        {"role": "system", "content": "You produce concise, factual transcript summaries."},
                        {"role": "user", "content": prompt},
                    ],
                    "temperature": 0.2,
                }
                try:
                    response = requests.post(
                        f"{OPENROUTER_BASE_URL}/chat/completions",
                        headers=headers,
                        json=data,
                        timeout=120,
                    )
                    status = response.status_code
                    response.raise_for_status()
                    payload = response.json()
                    summary_text = str(payload["choices"][0]["message"]["content"]).strip()
                    summary_text = self._clean_summary_text(summary_text)
                    if not summary_text:
                        raise RuntimeError("Empty summary response.")
                    self._emit(
                        progress_callback,
                        {
                            "event": "summary_attempt_success",
                            "model": model,
                            "attempt": attempt,
                        },
                    )
                    return summary_text, model, False
                except requests.HTTPError as exc:
                    status = getattr(exc.response, "status_code", None)
                    last_error = f"Summary HTTP {status} on model {model}"
                    retryable = status in {429, 500, 502, 503, 504}
                    if retryable and attempt < self.summary_attempts_per_model:
                        wait_s = min(2**attempt, 8)
                        self._emit(
                            progress_callback,
                            {
                                "event": "summary_attempt_retry",
                                "model": model,
                                "attempt": attempt,
                                "status": status,
                                "wait_seconds": wait_s,
                            },
                        )
                        time.sleep(wait_s)
                        continue
                    self._emit(
                        progress_callback,
                        {
                            "event": "summary_attempt_failed",
                            "model": model,
                            "attempt": attempt,
                            "status": status,
                        },
                    )
                    logger.exception("Summary HTTP error. model=%s status=%s", model, status)
                    break
                except Exception as exc:
                    last_error = f"Summary error on model {model}: {exc}"
                    self._emit(
                        progress_callback,
                        {
                            "event": "summary_attempt_failed",
                            "model": model,
                            "attempt": attempt,
                            "status": "error",
                        },
                    )
                    logger.exception("Summary generation error. model=%s", model)
                    break

        if user_selected_model:
            message = (
                f"Selected summary model '{selected_summary_model}' failed. "
                "Please select another model and try again."
            )
            logger.warning("%s reason=%s", message, last_error)
            raise RuntimeError(message)

        logger.warning("Using local transcript summary fallback. reason=%s", last_error)
        return self._local_summary(transcript_text), "local-summary", True

    @staticmethod
    def _clean_summary_text(summary_text: str) -> str:
        cleaned = summary_text.replace("```", "").strip()
        return "\n".join([line.rstrip() for line in cleaned.splitlines()]).strip()

    @staticmethod
    def _local_summary(transcript_text: str) -> str:
        text = " ".join(transcript_text.split())
        if not text:
            return "No transcript content available."

        condensed = text
        if len(condensed) > 2800:
            sentences = condensed.replace("?", ".").replace("!", ".").split(".")
            picked: List[str] = []
            total_len = 0
            for sentence in sentences:
                part = sentence.strip()
                if not part:
                    continue
                candidate = part + "."
                if total_len + len(candidate) > 2400:
                    break
                picked.append(candidate)
                total_len += len(candidate)
                if len(picked) >= 16:
                    break
            if picked:
                condensed = " ".join(picked)
            else:
                condensed = condensed[:2400]

        return (
            "Topic: Video transcript summary\n"
            "Audience: General viewers interested in this topic\n"
            f"Key Notes:\n{condensed}\n"
            "Tone/Style: Informative\n"
            "Keywords: Extracted from transcript context"
        )


