from __future__ import annotations

import re
import time
from io import BytesIO
from typing import Optional, Tuple
from urllib.parse import quote

import requests
from huggingface_hub import InferenceClient

from ..core.config import (
    HF_TOKEN,
    THUMBNAIL_HF_MODEL_URL,
    THUMBNAIL_POLLINATIONS_BASE_URL,
)


class ThumbnailGenerationService:
    STOPWORDS = {
        "a", "an", "and", "are", "as", "at", "be", "by", "for", "from",
        "how", "i", "in", "is", "it", "of", "on", "or", "that", "the",
        "this", "to", "was", "we", "with", "you", "your", "video", "youtube",
    }

    # Model IDs for huggingface_hub InferenceClient (not full URLs)
    HF_FALLBACK_MODELS = [
        "black-forest-labs/FLUX.1-schnell",
        "black-forest-labs/FLUX.1-dev",
        "stabilityai/stable-diffusion-xl-base-1.0",
        "stabilityai/stable-diffusion-2-1",
    ]

    def __init__(
        self,
        hf_token: Optional[str] = None,
        pollinations_base_url: str = THUMBNAIL_POLLINATIONS_BASE_URL,
        hf_model_url: str = THUMBNAIL_HF_MODEL_URL,
    ) -> None:
        self.hf_token = (hf_token or HF_TOKEN or "").strip()
        self.pollinations_base_url = pollinations_base_url.rstrip("/")
        # Normalize: strip full URL prefix if someone passes old-style full URL
        self.hf_model_id = self._normalize_hf_model_id(hf_model_url)

    # ------------------------------------------------------------------ #
    #  Public API                                                          #
    # ------------------------------------------------------------------ #

    def build_prompt_from_description(self, description: str, title_hint: str = "") -> str:
        clean_description = " ".join((description or "").split()).strip()
        clean_title = " ".join((title_hint or "").split()).strip()
        if not clean_description:
            return ""

        normalized = self._normalize_description_for_prompt(clean_description)
        summary = self._extract_summary_sentence(normalized)
        keywords = self._extract_keywords(normalized, limit=8)
        topic = clean_title or ", ".join(keywords[:3]) or "creator tutorial"

        prompt = (
            "YouTube thumbnail, 16:9, cinematic lighting, high contrast, vivid colors. "
            f"Main topic: {self._trim(topic, 70)}. "
            f"Scene concept: {self._trim(summary, 130)}. "
            f"Visual elements: {self._trim(', '.join(keywords), 90)}. "
            "single focal subject, clean composition, no text, no logo, no watermark."
        )
        return self._trim(prompt, 320)

    def generate_thumbnail(self, prompt: str) -> Tuple[bytes, str, str]:
        """
        Returns (image_bytes, source_name, content_type).
        Raises RuntimeError if all methods fail.
        """
        clean_prompt = " ".join((prompt or "").split()).strip()
        if not clean_prompt:
            raise ValueError("Thumbnail prompt is empty.")

        errors = []

        # Primary: HuggingFace InferenceClient (reliable, managed API)
        hf_result, hf_error = self._generate_with_hf(clean_prompt)
        if hf_result:
            return hf_result
        errors.append(f"HuggingFace: {hf_error}")

        # Fallback: Pollinations (free but flaky infrastructure)
        poll_result, poll_error = self._generate_with_pollinations(clean_prompt)
        if poll_result:
            return poll_result
        errors.append(f"Pollinations: {poll_error}")

        raise RuntimeError("Thumbnail generation failed. " + " | ".join(errors))

    # ------------------------------------------------------------------ #
    #  Generation strategies                                               #
    # ------------------------------------------------------------------ #

    def _generate_with_hf(
        self, prompt: str
    ) -> Tuple[Optional[Tuple[bytes, str, str]], str]:
        if not self.hf_token:
            return None, "HF token not configured"

        # Build ordered model list: configured model first, then fallbacks
        models = [self.hf_model_id] + [
            m for m in self.HF_FALLBACK_MODELS if m != self.hf_model_id
        ]

        client = InferenceClient(api_key=self.hf_token)
        last_message = "unknown failure"

        for model_id in models:
            for attempt in range(1, 4):
                try:
                    pil_image = client.text_to_image(
                        prompt=prompt[:200],
                        model=model_id,
                    )
                    buffer = BytesIO()
                    pil_image.save(buffer, format="PNG")
                    image_bytes = buffer.getvalue()
                    return (image_bytes, f"huggingface/{model_id}", "image/png"), ""

                except Exception as exc:
                    last_message = f"{model_id} attempt {attempt}: {exc}"
                    # Retry on transient errors, skip model on 404/410/403
                    err_str = str(exc).lower()
                    if any(code in err_str for code in ("404", "410", "403", "not found", "unavailable")):
                        last_message = f"{model_id}: skipped ({exc})"
                        break  # move to next model
                    if attempt < 3:
                        time.sleep(1.5 * attempt)
                    else:
                        break  # move to next model

        return None, last_message

    def _generate_with_pollinations(
        self, prompt: str
    ) -> Tuple[Optional[Tuple[bytes, str, str]], str]:
        attempts = [
            (prompt[:200].rstrip(), 42),
            (prompt[:170].rstrip(), 73),
        ]
        last_message = "unknown failure"

        for index, (attempt_prompt, seed) in enumerate(attempts, start=1):
            try:
                encoded_prompt = quote(attempt_prompt, safe="")
                url = (
                    f"{self.pollinations_base_url}/{encoded_prompt}"
                    f"?width=1280&height=720&nologo=true&seed={seed}"
                )
                response = requests.get(url, timeout=60)

                if response.status_code == 530:
                    # Cloudflare tunnel down — infrastructure outage, no point retrying
                    return None, "HTTP 530 (Pollinations Cloudflare tunnel down — service outage)"

                if response.status_code != 200:
                    last_message = f"HTTP {response.status_code}"
                    continue

                image = self._extract_image_payload(
                    response.content,
                    response.headers.get("content-type", ""),
                    source="pollinations",
                )
                if image:
                    return image, ""
                last_message = "non-image payload returned"

            except Exception as exc:
                last_message = str(exc)

            if index < len(attempts):
                time.sleep(0.6)

        return None, f"{last_message}. prompt_length={len(prompt)}"

    # ------------------------------------------------------------------ #
    #  Image payload helpers                                               #
    # ------------------------------------------------------------------ #

    def _extract_image_payload(
        self,
        content: bytes,
        content_type_header: str,
        source: str = "unknown",
    ) -> Optional[Tuple[bytes, str, str]]:
        if not content:
            return None
        content_type = (content_type_header or "").split(";")[0].strip().lower()
        if content_type.startswith("image/"):
            return content, source, content_type
        detected = self._detect_image_content_type(content)
        if detected:
            return content, source, detected
        return None

    @staticmethod
    def _detect_image_content_type(content: bytes) -> str:
        if content.startswith(b"\x89PNG\r\n\x1a\n"):
            return "image/png"
        if content.startswith(b"\xff\xd8\xff"):
            return "image/jpeg"
        if content.startswith(b"RIFF") and content[8:12] == b"WEBP":
            return "image/webp"
        return ""

    # ------------------------------------------------------------------ #
    #  Prompt helpers                                                      #
    # ------------------------------------------------------------------ #

    def _normalize_description_for_prompt(self, text: str) -> str:
        value = (text or "").strip().lower()
        value = re.sub(r"https?://\S+", " ", value)
        value = value.replace("#", " ")
        value = re.sub(r"[^a-z0-9.,!?'\- ]+", " ", value)
        value = re.sub(r"\s+", " ", value).strip()
        return value

    def _extract_summary_sentence(self, text: str) -> str:
        if not text:
            return ""
        sentences = re.split(r"[.!?]+", text)
        candidates = [s.strip() for s in sentences if len(s.strip()) >= 24]
        return candidates[0] if candidates else text

    def _extract_keywords(self, text: str, limit: int = 8) -> list[str]:
        words = re.findall(r"[a-z0-9][a-z0-9\-]{2,}", text)
        scores: dict[str, int] = {}
        for word in words:
            if word in self.STOPWORDS:
                continue
            scores[word] = scores.get(word, 0) + 1
        ranked = sorted(scores.items(), key=lambda x: (-x[1], -len(x[0]), x[0]))
        return [item[0] for item in ranked[: max(1, limit)]]

    @staticmethod
    def _trim(value: str, max_len: int) -> str:
        clean = " ".join((value or "").split())
        if len(clean) <= max_len:
            return clean
        return f"{clean[: max_len - 3].rstrip()}..."

    # ------------------------------------------------------------------ #
    #  Utility                                                             #
    # ------------------------------------------------------------------ #

    @staticmethod
    def _normalize_hf_model_id(value: str) -> str:
        """
        Accepts either a full HF inference URL or a bare model ID.
        Always returns a bare model ID like 'org/model-name'.

        Examples:
          'https://api-inference.huggingface.co/models/black-forest-labs/FLUX.1-schnell'
          → 'black-forest-labs/FLUX.1-schnell'

          'black-forest-labs/FLUX.1-schnell'
          → 'black-forest-labs/FLUX.1-schnell'
        """
        value = (value or "").strip()
        prefix = "https://api-inference.huggingface.co/models/"
        if value.startswith(prefix):
            return value[len(prefix):]
        return value
