import json
import time
from typing import Callable, Dict, List, Optional

import requests

from ..core.config import OPENROUTER_BASE_URL, OPENROUTER_METADATA_MODELS
from ..core.logging import logger

class AIMetadataGenerator:
    def __init__(self, api_key: Optional[str]):
        self.api_key = api_key
        self.base_url = OPENROUTER_BASE_URL
        self.models = list(OPENROUTER_METADATA_MODELS)
        self.max_attempts_per_model = 3

    def generate_metadata(
        self,
        voice_notes: str,
        video_info: Dict,
        selected_model: Optional[str] = None,
        progress_callback: Optional[Callable[[Dict], None]] = None,
    ) -> Dict:
        logger.info(
            "Metadata generation requested. notes_len=%s video_info=%s",
            len(voice_notes or ""),
            video_info,
        )

        if not self.api_key:
            logger.error("OpenRouter key missing.")
            raise RuntimeError("OpenRouter API key missing.")

        prompt = f"""
Generate YouTube metadata from the provided notes and video info.

Input:
- Voice notes: {voice_notes}
- Video duration: {video_info.get('duration', 'Unknown')}
- Video size: {video_info.get('size', 'Unknown')}
- Resolution: {video_info.get('resolution', 'Unknown')}
- FPS: {video_info.get('fps', 'Unknown')}

Requirements:
1. Return exactly 5 unique title options.
2. Each title must be under 60 characters and click-worthy, without clickbait spam.
3. Write a description between 180 and 280 words, optimized for discovery.
4. Provide hashtag groups in 3 categories:
   - content_type
   - topic_relevant
   - trending
5. Total hashtags across groups should be around 12-15 and relevant.
6. Output must be valid JSON only. No markdown, no backticks, no extra text.

Expected JSON schema:
{{
  "titles": ["...", "...", "...", "...", "..."],
  "description": "...",
  "hashtags": {{
    "content_type": ["#...", "#..."],
    "topic_relevant": ["#...", "#..."],
    "trending": ["#...", "#..."]
  }}
}}
"""

        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }
        if selected_model and selected_model not in self.models:
            raise RuntimeError(
                f"Selected metadata model '{selected_model}' is not available. Please select another model."
            )

        candidate_models = [selected_model] if selected_model else list(self.models)
        user_selected_model = bool(selected_model)
        last_error_message = "Unknown metadata generation error."
        attempt_counter = 0
        total_attempt_slots = len(candidate_models) * self.max_attempts_per_model
        for model in candidate_models:
            data = {
                "model": model,
                "messages": [
                    {
                        "role": "system",
                        "content": (
                            "You are a YouTube SEO strategist. "
                            "Return only strict JSON matching the requested schema."
                        ),
                    },
                    {"role": "user", "content": prompt},
                ],
                "temperature": 0.55,
            }
            for attempt in range(1, self.max_attempts_per_model + 1):
                attempt_counter += 1
                attempt_started_at = time.time()
                if progress_callback:
                    progress_callback(
                        {
                            "event": "attempt_start",
                            "model": model,
                            "attempt": attempt,
                            "attempt_counter": attempt_counter,
                            "max_attempts_per_model": self.max_attempts_per_model,
                            "total_attempt_slots": total_attempt_slots,
                            "started_at": attempt_started_at,
                        }
                    )
                try:
                    response = requests.post(
                        f"{self.base_url}/chat/completions",
                        headers=headers,
                        json=data,
                        timeout=60,
                    )
                    logger.info(
                        "OpenRouter status=%s model=%s attempt=%s/%s",
                        response.status_code,
                        model,
                        attempt,
                        self.max_attempts_per_model,
                    )
                    response.raise_for_status()
                    result = response.json()
                    content = result["choices"][0]["message"]["content"]
                    json_start = content.find("{")
                    json_end = content.rfind("}") + 1
                    if json_start < 0 or json_end <= json_start:
                        raise ValueError("No JSON object in model response.")
                    metadata = json.loads(content[json_start:json_end])
                    metadata = self._normalize_metadata(metadata)
                    attempt_elapsed = round(time.time() - attempt_started_at, 2)
                    metadata["_is_fallback"] = False
                    metadata["_source_model"] = model
                    metadata["_model_elapsed_seconds"] = attempt_elapsed
                    metadata["_attempt_counter"] = attempt_counter
                    logger.info("Metadata generation succeeded using model=%s", model)
                    if progress_callback:
                        progress_callback(
                            {
                                "event": "attempt_success",
                                "model": model,
                                "attempt": attempt,
                                "attempt_counter": attempt_counter,
                                "elapsed_seconds": attempt_elapsed,
                            }
                        )
                    return metadata
                except requests.HTTPError as exc:
                    status = getattr(exc.response, "status_code", None)
                    body = (getattr(exc.response, "text", "") or "")[:500]
                    last_error_message = f"HTTP {status} on model {model}"
                    attempt_elapsed = round(time.time() - attempt_started_at, 2)
                    retryable = status in {429, 500, 502, 503, 504}
                    if retryable and attempt < self.max_attempts_per_model:
                        wait_seconds = self._compute_retry_delay(attempt, exc.response)
                        if progress_callback:
                            progress_callback(
                                {
                                    "event": "attempt_retry",
                                    "model": model,
                                    "attempt": attempt,
                                    "attempt_counter": attempt_counter,
                                    "status": status,
                                    "elapsed_seconds": attempt_elapsed,
                                    "wait_seconds": wait_seconds,
                                }
                            )
                        logger.warning(
                            "Retrying model=%s after HTTP %s. wait=%ss attempt=%s/%s body=%s",
                            model,
                            status,
                            wait_seconds,
                            attempt,
                            self.max_attempts_per_model,
                            body,
                        )
                        time.sleep(wait_seconds)
                        continue
                    if progress_callback:
                        progress_callback(
                            {
                                "event": "attempt_failed",
                                "model": model,
                                "attempt": attempt,
                                "attempt_counter": attempt_counter,
                                "status": status,
                                "elapsed_seconds": attempt_elapsed,
                            }
                        )

                    logger.exception(
                        "OpenRouter HTTP error. model=%s status=%s attempt=%s body=%s",
                        model,
                        status,
                        attempt,
                        body,
                    )
                    break
                except requests.RequestException as exc:
                    last_error_message = f"Request exception on model {model}: {exc}"
                    attempt_elapsed = round(time.time() - attempt_started_at, 2)
                    if attempt < self.max_attempts_per_model:
                        wait_seconds = min(2**attempt, 8)
                        if progress_callback:
                            progress_callback(
                                {
                                    "event": "attempt_retry",
                                    "model": model,
                                    "attempt": attempt,
                                    "attempt_counter": attempt_counter,
                                    "status": "request_error",
                                    "elapsed_seconds": attempt_elapsed,
                                    "wait_seconds": wait_seconds,
                                }
                            )
                        logger.warning(
                            "Request error model=%s. retry in %ss attempt=%s/%s error=%s",
                            model,
                            wait_seconds,
                            attempt,
                            self.max_attempts_per_model,
                            exc,
                        )
                        time.sleep(wait_seconds)
                        continue
                    if progress_callback:
                        progress_callback(
                            {
                                "event": "attempt_failed",
                                "model": model,
                                "attempt": attempt,
                                "attempt_counter": attempt_counter,
                                "status": "request_error",
                                "elapsed_seconds": attempt_elapsed,
                            }
                        )
                    logger.exception("OpenRouter request error. model=%s", model)
                    break
                except Exception as exc:
                    last_error_message = f"Parse/unexpected error on model {model}: {exc}"
                    attempt_elapsed = round(time.time() - attempt_started_at, 2)
                    if progress_callback:
                        progress_callback(
                            {
                                "event": "attempt_failed",
                                "model": model,
                                "attempt": attempt,
                                "attempt_counter": attempt_counter,
                                "status": "parse_or_unexpected",
                                "elapsed_seconds": attempt_elapsed,
                            }
                        )
                    logger.exception("OpenRouter parsing/unexpected error. model=%s", model)
                    break

        if user_selected_model:
            message = (
                f"Selected metadata model '{selected_model}' failed. "
                "Please select another model and try again."
            )
            logger.warning("%s reason=%s", message, last_error_message)
            raise RuntimeError(message)

        logger.warning("Using fallback metadata. reason=%s", last_error_message)
        if progress_callback:
            progress_callback(
                {
                    "event": "fallback",
                    "reason": last_error_message,
                    "attempt_counter": attempt_counter,
                }
            )
        return self._get_fallback_metadata(last_error_message)

    @staticmethod
    def _compute_retry_delay(attempt: int, response: Optional[requests.Response]) -> float:
        if response is not None:
            retry_after_value = response.headers.get("Retry-After")
            if retry_after_value:
                try:
                    retry_after_seconds = float(retry_after_value)
                    if retry_after_seconds > 0:
                        return min(retry_after_seconds, 20.0)
                except ValueError:
                    pass
        return float(min(2**attempt, 10))

    def _normalize_metadata(self, metadata: Dict) -> Dict:
        if not isinstance(metadata, dict):
            return self._get_fallback_metadata("Invalid model response structure.")

        raw_titles = metadata.get("titles", [])
        titles: List[str] = []
        seen_titles = set()
        if isinstance(raw_titles, list):
            for item in raw_titles:
                title = str(item).strip()
                if not title:
                    continue
                key = title.lower()
                if key in seen_titles:
                    continue
                seen_titles.add(key)
                titles.append(title[:60])
        elif raw_titles:
            one_title = str(raw_titles).strip()
            if one_title:
                titles.append(one_title[:60])

        while len(titles) < 5:
            titles.append(f"Title Option {len(titles) + 1}")
        titles = titles[:5]

        description = str(metadata.get("description", "")).strip()
        if not description:
            description = "This is an awesome video. Watch and enjoy!"

        raw_hashtags = metadata.get("hashtags", {})
        if not isinstance(raw_hashtags, dict):
            raw_hashtags = {}

        fallback_hashtags = {
            "content_type": ["#video", "#content"],
            "topic_relevant": ["#youtube", "#ai"],
            "trending": ["#2026", "#viral"],
        }

        normalized_hashtags: Dict[str, List[str]] = {}
        for category in ["content_type", "topic_relevant", "trending"]:
            tags = raw_hashtags.get(category, [])
            if not isinstance(tags, list):
                tags = [tags] if tags else []

            cleaned_tags: List[str] = []
            seen_tags = set()
            for tag in tags:
                value = str(tag).strip()
                if not value:
                    continue
                value = "#" + value.lstrip("#")
                tag_key = value.lower()
                if tag_key in seen_tags:
                    continue
                seen_tags.add(tag_key)
                cleaned_tags.append(value)

            if not cleaned_tags:
                cleaned_tags = list(fallback_hashtags[category])

            normalized_hashtags[category] = cleaned_tags[:5]

        return {
            "titles": titles,
            "description": description,
            "hashtags": normalized_hashtags,
        }

    @staticmethod
    def _get_fallback_metadata(reason: str = "") -> Dict:
        return {
            "titles": [
                "Amazing Video You Should Watch",
                "Must Watch: Key Highlights",
                "Incredible Content in Minutes",
                "Top Insights You Don't Want to Miss",
                "Quick Breakdown: What You Need to Know",
            ],
            "description": "This is an awesome video. Watch and enjoy!",
            "hashtags": {
                "content_type": ["#video", "#content"],
                "topic_relevant": ["#youtube", "#ai"],
                "trending": ["#2026", "#viral"],
            },
            "_is_fallback": True,
            "_fallback_reason": reason,
            "_source_model": "fallback",
        }


