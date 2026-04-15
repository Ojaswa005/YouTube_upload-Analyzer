import time
from pathlib import Path
from typing import Dict, List

from ..core.logging import logger
from ..repositories.session_repository import SESSIONS, SESSIONS_LOCK, _set_session_timestamp
from ..services.service_registry import ai_generator, transcript_service
from ..services.video_service import VideoProcessor
from ..services.youtube_service import YouTubeUploader
from ..utils.metadata_utils import flatten_hashtags, sanitize_youtube_tags

def _video_finalize_worker(session_id: str, video_path_str: str, filename: str) -> None:
    video_path = Path(video_path_str)
    try:
        info = VideoProcessor.get_video_info(video_path)
        with SESSIONS_LOCK:
            session = SESSIONS.get(session_id)
            if not session:
                return
            if session.uploaded_video_path != str(video_path):
                logger.info("Discarding stale upload finalize result for file=%s", filename)
                return
            session.video_info = info
            session.upload_status = "completed"
            session.upload_status_text = f"Upload complete: {filename}"
            session.messages.append(("success", f"Video uploaded: {filename}"))
            _set_session_timestamp(session)
        logger.info("Background upload finalize complete. file=%s", filename)
    except Exception as exc:
        logger.exception("Background upload finalize failed.")
        with SESSIONS_LOCK:
            session = SESSIONS.get(session_id)
            if session:
                if session.uploaded_video_path != str(video_path):
                    return
                session.upload_status = "error"
                session.upload_status_text = f"Upload failed: {exc}"
                session.messages.append(("error", f"Video upload failed: {exc}"))
                _set_session_timestamp(session)
        try:
            video_path.unlink(missing_ok=True)
        except Exception:
            logger.exception("Failed cleaning temporary uploaded file.")


def _transcript_notes_worker(session_id: str, video_path_str: str, selected_summary_model: str = "") -> None:
    video_path = Path(video_path_str)

    def _progress(event: Dict) -> None:
        with SESSIONS_LOCK:
            session = SESSIONS.get(session_id)
            if not session:
                return
            if session.uploaded_video_path != str(video_path):
                return

            ev = str(event.get("event", ""))
            if ev == "stage":
                stage = str(event.get("stage", "")).strip()
                if stage:
                    session.transcript_stage_text = stage
                model_name = str(event.get("transcription_model", "")).strip()
                if model_name:
                    session.transcript_model_used = model_name
            elif ev == "transcript_ready":
                transcript_text = str(event.get("full_transcript", "")).strip()
                if transcript_text:
                    session.transcript_full_text = transcript_text
                    session.transcript_stage_text = "Transcript ready. Generating summary notes..."
            elif ev == "summary_attempt_start":
                model = str(event.get("model", "")).strip()
                attempt = int(event.get("attempt", 0))
                if model:
                    session.transcript_summary_model_used = model
                session.transcript_stage_text = f"Summarizing notes with {model} (attempt {attempt})..."
                session.transcript_attempt_log.append(
                    f"Summary model attempt started: {model} (attempt {attempt})"
                )
                session.transcript_started_at = float(event.get("started_at", time.time()))
                session.transcript_duration_seconds = None
            elif ev == "summary_attempt_retry":
                model = str(event.get("model", ""))
                status = str(event.get("status", "unknown"))
                wait_seconds = event.get("wait_seconds", 0)
                session.transcript_attempt_log.append(
                    f"{model} retry due to {status}; waiting {wait_seconds}s."
                )
            elif ev == "summary_attempt_failed":
                model = str(event.get("model", ""))
                status = str(event.get("status", "unknown"))
                session.transcript_attempt_log.append(f"{model} failed ({status}).")
            elif ev == "summary_attempt_success":
                model = str(event.get("model", ""))
                session.transcript_attempt_log.append(f"{model} summary succeeded.")
            _set_session_timestamp(session)

    try:
        result = transcript_service.generate_notes_from_video(
            video_path,
            selected_summary_model=(selected_summary_model or None),
            progress_callback=_progress,
        )
        with SESSIONS_LOCK:
            session = SESSIONS.get(session_id)
            if not session:
                return
            if session.uploaded_video_path != str(video_path):
                logger.info("Discarding stale transcript result due to newer uploaded file.")
                return
            session.transcript_status = "completed"
            if session.transcript_started_at:
                session.transcript_duration_seconds = round(time.time() - session.transcript_started_at, 2)
            session.transcript_stage_text = "Transcript and notes ready."
            session.transcript_status_text = "Video transcript generated successfully."
            session.transcript_full_text = result.get("full_transcript", "")
            session.transcript_summary_notes = result.get("summary_notes", "")
            session.transcript_model_used = result.get("transcription_model", session.transcript_model_used)
            session.transcript_summary_model_used = result.get("summary_model", session.transcript_summary_model_used)

            if session.transcript_summary_notes:
                # Use clean summarized notes by default for metadata generation.
                session.voice_notes = session.transcript_summary_notes
                session.messages.append(("success", "Summarized transcript added to notes for metadata generation."))
            else:
                session.messages.append(("warning", "Transcript generated, but summary notes are empty."))
            _set_session_timestamp(session)
        logger.info("Background transcript generation complete.")
    except Exception as exc:
        logger.exception("Background transcript generation failed.")
        with SESSIONS_LOCK:
            session = SESSIONS.get(session_id)
            if session:
                if session.uploaded_video_path != str(video_path):
                    return
                session.transcript_status = "error"
                if session.transcript_started_at:
                    session.transcript_duration_seconds = round(time.time() - session.transcript_started_at, 2)
                if session.transcript_full_text.strip():
                    session.transcript_stage_text = "Summary generation failed. Transcript is available."
                else:
                    session.transcript_stage_text = "Failed to generate transcript."
                session.transcript_status_text = f"Transcript/summary generation failed: {exc}"
                session.messages.append(("error", f"Transcript/summary generation failed: {exc}"))
                _set_session_timestamp(session)


def _transcript_summary_worker(
    session_id: str,
    transcript_text: str,
    selected_summary_model: str = "",
    expected_video_path: str = "",
) -> None:
    transcript_value = transcript_text or ""

    def _progress(event: Dict) -> None:
        with SESSIONS_LOCK:
            session = SESSIONS.get(session_id)
            if not session:
                return
            if expected_video_path and session.uploaded_video_path != expected_video_path:
                return

            ev = str(event.get("event", ""))
            if ev == "stage":
                stage = str(event.get("stage", "")).strip()
                if stage:
                    session.transcript_stage_text = stage
            elif ev == "transcript_ready":
                latest_transcript = str(event.get("full_transcript", "")).strip()
                if latest_transcript:
                    session.transcript_full_text = latest_transcript
            elif ev == "summary_attempt_start":
                model = str(event.get("model", "")).strip()
                attempt = int(event.get("attempt", 0))
                if model:
                    session.transcript_summary_model_used = model
                session.transcript_stage_text = f"Summarizing notes with {model} (attempt {attempt})..."
                session.transcript_attempt_log.append(
                    f"Summary model attempt started: {model} (attempt {attempt})"
                )
                session.transcript_duration_seconds = None
            elif ev == "summary_attempt_retry":
                model = str(event.get("model", ""))
                status = str(event.get("status", "unknown"))
                wait_seconds = event.get("wait_seconds", 0)
                session.transcript_attempt_log.append(
                    f"{model} retry due to {status}; waiting {wait_seconds}s."
                )
            elif ev == "summary_attempt_failed":
                model = str(event.get("model", ""))
                status = str(event.get("status", "unknown"))
                session.transcript_attempt_log.append(f"{model} failed ({status}).")
            elif ev == "summary_attempt_success":
                model = str(event.get("model", ""))
                session.transcript_attempt_log.append(f"{model} summary succeeded.")
            _set_session_timestamp(session)

    try:
        result = transcript_service.generate_summary_from_transcript(
            transcript_value,
            selected_summary_model=(selected_summary_model or None),
            progress_callback=_progress,
        )
        with SESSIONS_LOCK:
            session = SESSIONS.get(session_id)
            if not session:
                return
            if expected_video_path and session.uploaded_video_path != expected_video_path:
                return
            session.transcript_status = "completed"
            if session.transcript_started_at:
                session.transcript_duration_seconds = round(time.time() - session.transcript_started_at, 2)
            session.transcript_stage_text = "Transcript and notes ready."
            session.transcript_status_text = "Summary generated successfully from saved transcript."
            session.transcript_full_text = result.get("full_transcript", session.transcript_full_text)
            session.transcript_summary_notes = result.get("summary_notes", "")
            session.transcript_summary_model_used = result.get("summary_model", session.transcript_summary_model_used)
            if session.transcript_summary_notes:
                session.voice_notes = session.transcript_summary_notes
                session.messages.append(("success", "Summary regenerated from saved transcript and added to notes."))
            else:
                session.messages.append(("warning", "Summary generation finished but notes are empty."))
            _set_session_timestamp(session)
        logger.info("Background transcript summary regeneration complete.")
    except Exception as exc:
        logger.exception("Background transcript summary regeneration failed.")
        with SESSIONS_LOCK:
            session = SESSIONS.get(session_id)
            if session:
                if expected_video_path and session.uploaded_video_path != expected_video_path:
                    return
                session.transcript_status = "error"
                if session.transcript_started_at:
                    session.transcript_duration_seconds = round(time.time() - session.transcript_started_at, 2)
                session.transcript_stage_text = "Summary generation failed. Transcript is available."
                session.transcript_status_text = f"Summary regeneration failed: {exc}"
                session.messages.append(("error", f"Summary regeneration failed: {exc}"))
                _set_session_timestamp(session)


def _metadata_worker(
    session_id: str,
    voice_notes: str,
    video_path_str: str,
    video_info_snapshot: Dict[str, str],
    selected_metadata_model: str = "",
) -> None:
    try:
        video_path = Path(video_path_str)
        effective_video_info = dict(video_info_snapshot or {})
        if not effective_video_info and video_path.exists():
            effective_video_info = VideoProcessor.get_video_info(video_path)

        def _metadata_progress(event: Dict) -> None:
            with SESSIONS_LOCK:
                session = SESSIONS.get(session_id)
                if not session:
                    return
                if session.uploaded_video_path != str(video_path):
                    return

                ev = str(event.get("event", ""))
                if ev == "attempt_start":
                    model = str(event.get("model", ""))
                    attempt_counter = int(event.get("attempt_counter", 0))
                    total_slots = int(event.get("total_attempt_slots", 0))
                    started_at = float(event.get("started_at", time.time()))
                    session.metadata_current_model = model
                    session.metadata_attempt_counter = attempt_counter
                    session.metadata_started_at = started_at
                    session.metadata_duration_seconds = None
                    session.metadata_status_text = (
                        f"Generating with {model} "
                        f"(attempt {attempt_counter}/{total_slots})..."
                    )
                elif ev == "attempt_retry":
                    model = str(event.get("model", ""))
                    status = event.get("status", "unknown")
                    elapsed = event.get("elapsed_seconds", 0)
                    wait_seconds = event.get("wait_seconds", 0)
                    session.metadata_attempt_history.append(
                        f"{model} attempt failed ({status}) in {elapsed}s, retry in {wait_seconds}s."
                    )
                elif ev == "attempt_failed":
                    model = str(event.get("model", ""))
                    status = event.get("status", "unknown")
                    elapsed = event.get("elapsed_seconds", 0)
                    session.metadata_attempt_history.append(
                        f"{model} failed ({status}) in {elapsed}s."
                    )
                elif ev == "attempt_success":
                    model = str(event.get("model", ""))
                    elapsed = event.get("elapsed_seconds", 0)
                    session.metadata_attempt_history.append(
                        f"{model} succeeded in {elapsed}s."
                    )
                elif ev == "fallback":
                    reason = str(event.get("reason", "")).strip()
                    if reason:
                        session.metadata_attempt_history.append(f"Fallback used: {reason}")
                    else:
                        session.metadata_attempt_history.append("Fallback metadata used.")
                _set_session_timestamp(session)

        metadata = ai_generator.generate_metadata(
            voice_notes,
            effective_video_info,
            selected_model=(selected_metadata_model or None),
            progress_callback=_metadata_progress,
        )
        titles = metadata.get("titles", []) if isinstance(metadata, dict) else []
        selected_title = str(titles[0]) if isinstance(titles, list) and titles else "Untitled Video"
        final_description = str(metadata.get("description", "")) if isinstance(metadata, dict) else ""
        final_tags = sanitize_youtube_tags(flatten_hashtags(metadata))
        is_fallback = bool(metadata.get("_is_fallback")) if isinstance(metadata, dict) else False
        fallback_reason = str(metadata.get("_fallback_reason", "")).strip() if isinstance(metadata, dict) else ""
        source_model = str(metadata.get("_source_model", "")).strip() if isinstance(metadata, dict) else ""
        model_elapsed = metadata.get("_model_elapsed_seconds") if isinstance(metadata, dict) else None

        with SESSIONS_LOCK:
            session = SESSIONS.get(session_id)
            if not session:
                return
            if session.uploaded_video_path != str(video_path):
                logger.info("Discarding stale metadata result due to newer uploaded file.")
                return
            session.generated_metadata = metadata
            session.selected_title = selected_title
            session.final_description = final_description
            session.final_tags = final_tags
            session.metadata_status = "completed"
            if isinstance(model_elapsed, (int, float)):
                session.metadata_duration_seconds = round(float(model_elapsed), 2)
            elif session.metadata_started_at:
                session.metadata_duration_seconds = round(time.time() - session.metadata_started_at, 2)
            else:
                session.metadata_duration_seconds = None
            session.metadata_current_model = source_model or session.metadata_current_model
            if is_fallback:
                reason_text = f" Reason: {fallback_reason}" if fallback_reason else ""
                duration_text = (
                    f" in {session.metadata_duration_seconds} seconds"
                    if session.metadata_duration_seconds is not None
                    else ""
                )
                session.metadata_status_text = (
                    f"Metadata generated using fallback{duration_text}.{reason_text}"
                )
                session.messages.append(
                    (
                        "warning",
                        "Metadata generated using fallback due to provider/rate-limit issues.",
                    )
                )
            else:
                model_text = f" using {source_model}" if source_model else ""
                duration_text = (
                    f" in {session.metadata_duration_seconds} seconds"
                    if session.metadata_duration_seconds is not None
                    else ""
                )
                session.metadata_status_text = (
                    f"Metadata generated successfully{model_text}{duration_text}."
                )
                session.messages.append(("success", "Metadata generated."))
            _set_session_timestamp(session)
        logger.info("Background metadata generation complete.")
    except RuntimeError as exc:
        with SESSIONS_LOCK:
            session = SESSIONS.get(session_id)
            if session:
                if session.uploaded_video_path != str(video_path):
                    return
                session.metadata_status = "error"
                if session.metadata_started_at:
                    session.metadata_duration_seconds = round(time.time() - session.metadata_started_at, 2)
                session.metadata_status_text = str(exc)
                session.messages.append(("error", str(exc)))
                _set_session_timestamp(session)
    except Exception as exc:
        logger.exception("Background metadata generation failed.")
        with SESSIONS_LOCK:
            session = SESSIONS.get(session_id)
            if session:
                if session.uploaded_video_path != str(video_path):
                    return
                session.metadata_status = "error"
                if session.metadata_started_at:
                    session.metadata_duration_seconds = round(time.time() - session.metadata_started_at, 2)
                session.metadata_status_text = f"Metadata generation failed: {exc}"
                session.messages.append(("error", f"Metadata generation failed: {exc}"))
                _set_session_timestamp(session)


def _youtube_upload_worker(
    session_id: str,
    video_path_str: str,
    uploader: YouTubeUploader,
    title: str,
    description: str,
    tags: List[str],
    privacy: str,
    thumbnail_path_str: str,
    started_at: float,
) -> None:
    video_path = Path(video_path_str)

    def _progress_callback(percent: int) -> None:
        with SESSIONS_LOCK:
            session = SESSIONS.get(session_id)
            if not session:
                return
            if session.uploaded_video_path != str(video_path):
                return
            session.youtube_upload_progress = max(0, min(100, int(percent)))
            session.youtube_upload_status_text = f"{session.youtube_upload_progress}% uploaded"
            _set_session_timestamp(session)

    try:
        video_id, message = uploader.upload_video(
            video_path=video_path,
            title=title,
            description=description,
            tags=tags,
            privacy_status=privacy,
            progress_callback=_progress_callback,
        )
        thumbnail_ok = False
        thumbnail_message = ""
        if video_id and thumbnail_path_str:
            thumbnail_path = Path(thumbnail_path_str)
            if thumbnail_path.exists():
                thumbnail_ok, thumbnail_message = uploader.set_thumbnail(video_id, thumbnail_path)
            else:
                thumbnail_message = "Thumbnail file not found. Video uploaded without thumbnail."

        with SESSIONS_LOCK:
            live_session = SESSIONS.get(session_id)
            if not live_session:
                return
            if live_session.uploaded_video_path != str(video_path):
                logger.info("Discarding stale YouTube upload result.")
                return
            live_session.youtube_upload_duration_seconds = round(time.time() - started_at, 2)
            if video_id:
                live_session.youtube_upload_status = "completed"
                live_session.youtube_upload_progress = 100
                live_session.youtube_video_url = f"https://www.youtube.com/watch?v={video_id}"
                status_text = f"Upload complete in {live_session.youtube_upload_duration_seconds} seconds."
                if thumbnail_ok:
                    status_text = f"{status_text} Thumbnail applied."
                elif thumbnail_path_str and thumbnail_message:
                    status_text = f"{status_text} Thumbnail not applied."
                live_session.youtube_upload_status_text = status_text
                live_session.messages.append(("success", f"Uploaded successfully: {live_session.youtube_video_url}"))
                if thumbnail_ok:
                    live_session.messages.append(("success", "Custom thumbnail applied to uploaded video."))
                elif thumbnail_path_str and thumbnail_message:
                    live_session.messages.append(("warning", thumbnail_message))
            else:
                live_session.youtube_upload_status = "error"
                live_session.youtube_upload_status_text = message
                live_session.messages.append(("error", message))
            _set_session_timestamp(live_session)
    except Exception as exc:
        logger.exception("Background YouTube upload failed.")
        with SESSIONS_LOCK:
            live_session = SESSIONS.get(session_id)
            if live_session:
                if live_session.uploaded_video_path != str(video_path):
                    return
                live_session.youtube_upload_status = "error"
                live_session.youtube_upload_duration_seconds = round(time.time() - started_at, 2)
                live_session.youtube_upload_status_text = f"Upload failed: {exc}"
                live_session.messages.append(("error", f"Upload failed: {exc}"))
                _set_session_timestamp(live_session)
