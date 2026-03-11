import math
import json
import re
import time
from collections import Counter
from typing import Any, Dict, Iterable, List, Optional, Tuple

import requests

from ..models.analysis import AnalysisSummary, CommentAnalysisRecord
from ..models.comment import CommentRecord


class CommentAnalysisService:
    POSITIVE_KEYWORDS = {
        "great",
        "awesome",
        "love",
        "amazing",
        "helpful",
        "nice",
        "good",
        "perfect",
        "thanks",
        "thank you",
        "useful",
        "clear",
    }
    NEGATIVE_KEYWORDS = {
        "bad",
        "worst",
        "terrible",
        "hate",
        "boring",
        "confusing",
        "problem",
        "issue",
        "broken",
        "not working",
        "didn't work",
        "poor",
        "annoying",
    }
    REQUEST_KEYWORDS = {
        "please",
        "can you",
        "could you",
        "part 2",
        "next video",
        "make a video",
        "do a video",
        "cover",
        "tutorial on",
        "more videos",
    }
    COMPLAINT_KEYWORDS = {
        "problem",
        "issue",
        "bug",
        "doesn't work",
        "didn't work",
        "bad",
        "terrible",
        "hate",
        "fix this",
        "why is",
    }
    CONFUSION_KEYWORDS = {
        "confused",
        "don't understand",
        "did not understand",
        "not clear",
        "unclear",
        "what do you mean",
        "how exactly",
    }
    SPAM_KEYWORDS = {
        "subscribe to my",
        "check my channel",
        "free crypto",
        "earn money fast",
        "http://",
        "https://",
        "www.",
    }
    PRAISE_KEYWORDS = {
        "thank you",
        "thanks",
        "great video",
        "love this",
        "very helpful",
        "keep it up",
    }
    THEME_KEYWORDS = {
        "audio_quality": {"audio", "mic", "microphone", "sound", "volume", "noise"},
        "video_quality": {"video quality", "resolution", "blur", "camera", "visual"},
        "editing_pacing": {"editing", "pace", "pacing", "slow", "fast", "length"},
        "tutorial_depth": {"step", "explain", "details", "tutorial", "guide", "example"},
        "feature_request": {"part 2", "next video", "can you", "please", "request", "cover"},
        "content_praise": {"great", "awesome", "amazing", "helpful", "love"},
    }
    VALID_SENTIMENTS = {"positive", "neutral", "negative"}
    VALID_INTENTS = {"praise", "question", "request", "complaint", "confusion", "spam", "general"}

    def __init__(
        self,
        api_key: Optional[str] = None,
        base_url: str = "",
        available_models: Optional[List[str]] = None,
        llm_batch_size: int = 15,
        llm_max_comments: int = 250,
    ) -> None:
        self.api_key = api_key
        self.base_url = base_url.rstrip("/")
        self.available_models = list(available_models or [])
        self.llm_batch_size = max(1, int(llm_batch_size))
        self.llm_max_comments = max(1, int(llm_max_comments))

    def normalize_text(self, text: str) -> str:
        value = (text or "").strip().lower()
        value = re.sub(r"\s+", " ", value)
        return value

    def _count_hits(self, text: str, keywords: Iterable[str]) -> int:
        return sum(1 for keyword in keywords if keyword in text)

    def classify_sentiment(self, text: str) -> tuple[str, float]:
        normalized = self.normalize_text(text)
        pos_hits = self._count_hits(normalized, self.POSITIVE_KEYWORDS)
        neg_hits = self._count_hits(normalized, self.NEGATIVE_KEYWORDS)

        if pos_hits > neg_hits:
            confidence = min(0.95, 0.55 + (0.1 * (pos_hits - neg_hits)))
            return "positive", round(confidence, 3)
        if neg_hits > pos_hits:
            confidence = min(0.95, 0.55 + (0.1 * (neg_hits - pos_hits)))
            return "negative", round(confidence, 3)
        return "neutral", 0.55

    def classify_intent(self, text: str) -> tuple[str, float]:
        normalized = self.normalize_text(text)

        if self._count_hits(normalized, self.SPAM_KEYWORDS) > 0:
            return "spam", 0.95
        if "?" in normalized or self._count_hits(normalized, {"how", "what", "why", "when", "where"}) > 0:
            if self._count_hits(normalized, self.REQUEST_KEYWORDS) > 0:
                return "request", 0.8
            return "question", 0.78
        if self._count_hits(normalized, self.REQUEST_KEYWORDS) > 0:
            return "request", 0.82
        if self._count_hits(normalized, self.COMPLAINT_KEYWORDS) > 0:
            return "complaint", 0.84
        if self._count_hits(normalized, self.CONFUSION_KEYWORDS) > 0:
            return "confusion", 0.8
        if self._count_hits(normalized, self.PRAISE_KEYWORDS) > 0:
            return "praise", 0.82
        return "general", 0.6

    def extract_theme(self, text: str) -> str:
        normalized = self.normalize_text(text)
        best_theme = "general"
        best_score = 0
        for theme, keywords in self.THEME_KEYWORDS.items():
            score = self._count_hits(normalized, keywords)
            if score > best_score:
                best_theme = theme
                best_score = score
        return best_theme

    def compute_priority(self, comment: CommentRecord, sentiment: str, intent: str) -> float:
        base = 0.1
        if sentiment == "negative":
            base += 0.3
        elif sentiment == "positive":
            base += 0.1

        intent_weights = {
            "complaint": 0.35,
            "confusion": 0.28,
            "question": 0.25,
            "request": 0.24,
            "praise": 0.12,
            "general": 0.1,
            "spam": -0.35,
        }
        base += intent_weights.get(intent, 0.1)

        like_boost = min(0.25, math.log10(max(1, comment.like_count) + 1) * 0.1)
        detail_boost = min(0.2, len(self.normalize_text(comment.text_original)) / 500)
        penalty = 0.15 if len(self.normalize_text(comment.text_original)) < 12 else 0.0
        score = max(0.0, min(1.0, base + like_boost + detail_boost - penalty))
        return round(score, 3)

    def analyze_comment(self, comment: CommentRecord) -> CommentAnalysisRecord:
        sentiment_label, sentiment_confidence = self.classify_sentiment(comment.text_original)
        intent_label, intent_confidence = self.classify_intent(comment.text_original)
        theme_label = self.extract_theme(comment.text_original)
        priority_score = self.compute_priority(comment, sentiment_label, intent_label)
        return CommentAnalysisRecord(
            comment_id=comment.comment_id,
            video_id=comment.video_id,
            sentiment_label=sentiment_label,
            sentiment_confidence=sentiment_confidence,
            intent_label=intent_label,
            intent_confidence=intent_confidence,
            theme_label=theme_label,
            priority_score=priority_score,
        )

    def analyze_comments(self, comments: Iterable[CommentRecord]) -> List[CommentAnalysisRecord]:
        return [self.analyze_comment(comment) for comment in comments]

    def analyze_comments_with_model(
        self,
        comments: Iterable[CommentRecord],
        selected_model: str = "",
    ) -> Tuple[List[CommentAnalysisRecord], str, List[str]]:
        comment_list = list(comments)
        if not comment_list:
            return [], "heuristic", []

        normalized_model = (selected_model or "").strip()
        if not normalized_model:
            return self.analyze_comments(comment_list), "heuristic", []

        if self.available_models and normalized_model not in self.available_models:
            raise ValueError(f"Selected analysis model is not supported: {normalized_model}")

        if not self.api_key or not self.base_url:
            warnings = [
                "Groq key/base URL missing. Falling back to heuristic analysis.",
            ]
            return self.analyze_comments(comment_list), "heuristic", warnings

        warnings: List[str] = []
        results_by_id: Dict[str, CommentAnalysisRecord] = {}
        used_llm = False
        llm_comments = comment_list[: self.llm_max_comments]
        overflow_comments = comment_list[self.llm_max_comments :]

        for i in range(0, len(llm_comments), self.llm_batch_size):
            chunk = llm_comments[i : i + self.llm_batch_size]
            try:
                chunk_results = self._classify_batch_with_llm(chunk, normalized_model)
                if chunk_results:
                    used_llm = True
                for record in chunk_results:
                    results_by_id[record.comment_id] = record
            except Exception as exc:
                warnings.append(
                    f"Model {normalized_model} failed for a batch; used heuristic fallback. reason={exc}"
                )
                for comment in chunk:
                    results_by_id[comment.comment_id] = self.analyze_comment(comment)

        if overflow_comments:
            warnings.append(
                f"Only first {self.llm_max_comments} comments analyzed with LLM; remaining "
                f"{len(overflow_comments)} used heuristic."
            )
            for comment in overflow_comments:
                results_by_id[comment.comment_id] = self.analyze_comment(comment)

        ordered_results = [
            results_by_id.get(comment.comment_id) or self.analyze_comment(comment)
            for comment in comment_list
        ]
        return ordered_results, (normalized_model if used_llm else "heuristic"), warnings

    def _classify_batch_with_llm(
        self,
        comments: List[CommentRecord],
        model: str,
    ) -> List[CommentAnalysisRecord]:
        if not comments:
            return []

        prompt_payload = [
            {
                "comment_id": comment.comment_id,
                "text": comment.text_original,
                "like_count": comment.like_count,
                "is_reply": bool(comment.is_reply),
            }
            for comment in comments
        ]
        system_prompt = (
            "You classify YouTube comments for creator analytics. "
            "Return ONLY valid JSON with this schema: "
            "{\"results\":[{\"comment_id\":\"...\",\"sentiment_label\":\"positive|neutral|negative\","
            "\"sentiment_confidence\":0.0,\"intent_label\":\"praise|question|request|complaint|confusion|spam|general\","
            "\"intent_confidence\":0.0,\"theme_label\":\"snake_case_theme\",\"priority_score\":0.0}]}. "
            "priority_score must be 0..1. Use exactly one result for each input comment_id."
        )
        user_prompt = (
            "Classify these comments for YouTube creator insights:\n"
            f"{json.dumps(prompt_payload, ensure_ascii=False)}"
        )
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }
        data = {
            "model": model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            "temperature": 0.1,
        }

        last_error: Optional[Exception] = None
        for attempt in range(1, 3):
            try:
                response = requests.post(
                    f"{self.base_url}/chat/completions",
                    headers=headers,
                    json=data,
                    timeout=60,
                )
                response.raise_for_status()
                result = response.json()
                content = result["choices"][0]["message"]["content"]
                parsed = self._extract_json_object(content)
                rows = parsed.get("results", [])
                if not isinstance(rows, list):
                    raise ValueError("LLM response missing 'results' list.")
                return self._normalize_llm_rows(comments, rows)
            except Exception as exc:
                last_error = exc
                if attempt < 2:
                    time.sleep(1.2 * attempt)
                    continue
        raise RuntimeError(f"LLM batch classification failed: {last_error}")

    @staticmethod
    def _extract_json_object(content: str) -> Dict[str, Any]:
        start = content.find("{")
        end = content.rfind("}")
        if start < 0 or end <= start:
            raise ValueError("No JSON object in LLM response.")
        return json.loads(content[start : end + 1])

    def _normalize_llm_rows(
        self,
        comments: List[CommentRecord],
        llm_rows: List[Dict[str, Any]],
    ) -> List[CommentAnalysisRecord]:
        by_id = {comment.comment_id: comment for comment in comments}
        normalized: Dict[str, CommentAnalysisRecord] = {}
        for raw in llm_rows:
            comment_id = str(raw.get("comment_id", "")).strip()
            comment = by_id.get(comment_id)
            if not comment:
                continue
            sentiment_label = self._normalize_sentiment_label(raw.get("sentiment_label"))
            intent_label = self._normalize_intent_label(raw.get("intent_label"))
            sentiment_confidence = self._clamp_01(raw.get("sentiment_confidence"), fallback=0.6)
            intent_confidence = self._clamp_01(raw.get("intent_confidence"), fallback=0.6)
            theme_label = self._normalize_theme_label(raw.get("theme_label")) or self.extract_theme(
                comment.text_original
            )
            priority_score = self._clamp_01(raw.get("priority_score"), fallback=-1)
            if priority_score < 0:
                priority_score = self.compute_priority(comment, sentiment_label, intent_label)
            normalized[comment_id] = CommentAnalysisRecord(
                comment_id=comment.comment_id,
                video_id=comment.video_id,
                sentiment_label=sentiment_label,
                sentiment_confidence=sentiment_confidence,
                intent_label=intent_label,
                intent_confidence=intent_confidence,
                theme_label=theme_label,
                priority_score=priority_score,
            )

        for comment in comments:
            if comment.comment_id not in normalized:
                normalized[comment.comment_id] = self.analyze_comment(comment)

        return [normalized[comment.comment_id] for comment in comments]

    def _normalize_sentiment_label(self, value: Any) -> str:
        label = str(value or "").strip().lower()
        if label not in self.VALID_SENTIMENTS:
            return "neutral"
        return label

    def _normalize_intent_label(self, value: Any) -> str:
        label = str(value or "").strip().lower()
        if label not in self.VALID_INTENTS:
            return "general"
        return label

    @staticmethod
    def _normalize_theme_label(value: Any) -> str:
        raw = str(value or "").strip().lower()
        if not raw:
            return ""
        raw = re.sub(r"[^a-z0-9_ ]+", "", raw)
        raw = raw.replace(" ", "_")
        raw = re.sub(r"_+", "_", raw).strip("_")
        return raw[:40]

    @staticmethod
    def _clamp_01(value: Any, fallback: float = 0.0) -> float:
        try:
            parsed = float(value)
        except (TypeError, ValueError):
            return fallback
        return max(0.0, min(1.0, round(parsed, 3)))

    def build_summary(
        self, comments: Iterable[CommentRecord], analyses: Iterable[CommentAnalysisRecord]
    ) -> AnalysisSummary:
        comment_map: Dict[str, CommentRecord] = {comment.comment_id: comment for comment in comments}
        analysis_rows = list(analyses)
        sentiment_counts = Counter(row.sentiment_label for row in analysis_rows)
        intent_counts = Counter(row.intent_label for row in analysis_rows)
        theme_counts = Counter(row.theme_label for row in analysis_rows)

        def to_view(row: CommentAnalysisRecord) -> Dict[str, Any]:
            comment = comment_map.get(row.comment_id)
            return {
                "comment_id": row.comment_id,
                "author_display_name": comment.author_display_name if comment else "",
                "text_original": comment.text_original if comment else "",
                "like_count": comment.like_count if comment else 0,
                "priority_score": row.priority_score,
                "intent_label": row.intent_label,
                "sentiment_label": row.sentiment_label,
                "theme_label": row.theme_label,
            }

        sorted_rows = sorted(analysis_rows, key=lambda row: row.priority_score, reverse=True)
        top_questions = [to_view(row) for row in sorted_rows if row.intent_label == "question"][:5]
        top_requests = [to_view(row) for row in sorted_rows if row.intent_label == "request"][:5]
        priority_comments = [to_view(row) for row in sorted_rows][:10]
        top_themes = [{"theme": key, "count": count} for key, count in theme_counts.most_common(5)]
        return AnalysisSummary(
            total_comments=len(analysis_rows),
            sentiment_counts=dict(sentiment_counts),
            intent_counts=dict(intent_counts),
            top_themes=top_themes,
            top_questions=top_questions,
            top_requests=top_requests,
            priority_comments=priority_comments,
        )

    def generate_creator_summary(
        self,
        insights: Dict[str, Any],
        analysis_rows: List[Dict[str, Any]],
        selected_model: str = "",
    ) -> Tuple[Dict[str, Any], str, List[str]]:
        fallback = self._fallback_creator_summary(insights)
        normalized_model = (selected_model or "").strip()
        if not normalized_model:
            return fallback, "heuristic", []
        if self.available_models and normalized_model not in self.available_models:
            raise ValueError(f"Selected summary model is not supported: {normalized_model}")
        if not self.api_key or not self.base_url:
            return fallback, "heuristic", ["Groq key/base URL missing. Using heuristic summary."]

        warnings: List[str] = []
        try:
            payload = self._build_creator_summary_payload(insights, analysis_rows)
            llm_output = self._generate_creator_summary_with_llm(payload, normalized_model)
            normalized = self._normalize_creator_summary(llm_output, fallback)
            normalized["generated_by_model"] = normalized_model
            normalized["generated_at"] = time.time()
            return normalized, normalized_model, warnings
        except Exception as exc:
            warnings.append(f"LLM creator summary failed; used heuristic fallback. reason={exc}")
            return fallback, "heuristic", warnings

    def _build_creator_summary_payload(
        self,
        insights: Dict[str, Any],
        analysis_rows: List[Dict[str, Any]],
    ) -> Dict[str, Any]:
        def simplify_cards(items: List[Dict[str, Any]], limit: int) -> List[Dict[str, Any]]:
            out: List[Dict[str, Any]] = []
            for row in items[:limit]:
                out.append(
                    {
                        "text": self._truncate_text(str(row.get("text_original") or ""), 180),
                        "intent": str(row.get("intent_label") or ""),
                        "sentiment": str(row.get("sentiment_label") or ""),
                        "priority_score": float(row.get("priority_score") or 0.0),
                        "like_count": int(row.get("like_count") or 0),
                    }
                )
            return out

        rows = list(analysis_rows or [])
        negative_examples = [row for row in rows if str(row.get("sentiment_label", "")).lower() == "negative"]
        positive_examples = [row for row in rows if str(row.get("sentiment_label", "")).lower() == "positive"]
        question_examples = [row for row in rows if str(row.get("intent_label", "")).lower() == "question"]
        request_examples = [row for row in rows if str(row.get("intent_label", "")).lower() == "request"]

        summary_snapshot = dict((insights.get("creator_summary") or {}).get("snapshot") or {})
        return {
            "video_id": str(insights.get("video_id") or ""),
            "totals": {
                "total_comments": int(insights.get("total_comments") or 0),
                "analyzed_comments": int(insights.get("analyzed_comments") or 0),
            },
            "sentiment_counts": dict(insights.get("sentiment_counts") or {}),
            "intent_counts": dict(insights.get("intent_counts") or {}),
            "top_themes": list(insights.get("top_themes") or [])[:5],
            "snapshot_percentages": {
                "positive_pct": float(summary_snapshot.get("positive_pct") or 0.0),
                "negative_pct": float(summary_snapshot.get("negative_pct") or 0.0),
                "question_or_request_pct": float(summary_snapshot.get("question_or_request_pct") or 0.0),
                "complaint_or_confusion_pct": float(summary_snapshot.get("complaint_or_confusion_pct") or 0.0),
            },
            "priority_examples": simplify_cards(list(insights.get("priority_comments") or []), limit=10),
            "top_question_examples": simplify_cards(list(insights.get("top_questions") or []), limit=6),
            "top_request_examples": simplify_cards(list(insights.get("top_requests") or []), limit=6),
            "negative_examples": simplify_cards(negative_examples, limit=6),
            "positive_examples": simplify_cards(positive_examples, limit=6),
            "question_examples": simplify_cards(question_examples, limit=6),
            "request_examples": simplify_cards(request_examples, limit=6),
        }

    def _generate_creator_summary_with_llm(
        self,
        payload: Dict[str, Any],
        model: str,
    ) -> Dict[str, Any]:
        system_prompt = (
            "You are a senior YouTube audience strategist. "
            "Your job is to convert analyzed comment signals into creator-ready guidance. "
            "Use only evidence from the provided JSON. Do not invent facts, metrics, or themes. "
            "Keep output concise and actionable for a YouTube creator planning the next upload. "
            "Return ONLY valid JSON with this schema: "
            "{\"overview\":\"string\",\"key_strengths\":[\"string\"],"
            "\"improvement_areas\":[\"string\"],\"suggested_actions\":[\"string\"],"
            "\"next_video_opportunities\":[\"string\"]}. "
            "Constraints: "
            "overview must be 2-3 sentences and under 90 words. "
            "key_strengths: 2-4 bullets, each under 20 words. "
            "improvement_areas: 2-4 bullets, each under 20 words. "
            "suggested_actions: 3-6 bullets, each starts with a verb and under 22 words. "
            "next_video_opportunities: 2-5 concrete topic angles grounded in requests/questions."
        )
        user_prompt = (
            "Generate creator summary and suggestions from this analyzed-comment payload:\n"
            f"{json.dumps(payload, ensure_ascii=False)}"
        )
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }
        request_body = {
            "model": model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            "temperature": 0.2,
        }

        last_error: Optional[Exception] = None
        for attempt in range(1, 3):
            try:
                response = requests.post(
                    f"{self.base_url}/chat/completions",
                    headers=headers,
                    json=request_body,
                    timeout=60,
                )
                response.raise_for_status()
                content = response.json()["choices"][0]["message"]["content"]
                return self._extract_json_object(content)
            except Exception as exc:
                last_error = exc
                if attempt < 2:
                    time.sleep(1.2 * attempt)
                    continue
        raise RuntimeError(f"LLM creator summary request failed: {last_error}")

    def _fallback_creator_summary(self, insights: Dict[str, Any]) -> Dict[str, Any]:
        fallback = self._default_creator_summary()
        raw = insights.get("creator_summary") if isinstance(insights, dict) else {}
        normalized = self._normalize_creator_summary(raw if isinstance(raw, dict) else {}, fallback)
        normalized["generated_by_model"] = str(raw.get("generated_by_model") or "heuristic") if isinstance(raw, dict) else "heuristic"
        normalized["generated_at"] = float(raw.get("generated_at") or 0.0) if isinstance(raw, dict) else 0.0
        return normalized

    @staticmethod
    def _default_creator_summary() -> Dict[str, Any]:
        return {
            "overview": "Audience insight summary is available from analyzed comments.",
            "key_strengths": [],
            "improvement_areas": [],
            "suggested_actions": [],
            "next_video_opportunities": [],
            "snapshot": {
                "positive_pct": 0.0,
                "negative_pct": 0.0,
                "question_or_request_pct": 0.0,
                "complaint_or_confusion_pct": 0.0,
            },
            "generated_by_model": "heuristic",
            "generated_at": 0.0,
        }

    def _normalize_creator_summary(
        self,
        raw: Dict[str, Any],
        fallback: Dict[str, Any],
    ) -> Dict[str, Any]:
        summary = dict(fallback)
        summary["overview"] = self._truncate_text(
            str(raw.get("overview") or fallback.get("overview") or "").strip(),
            600,
        )
        summary["key_strengths"] = self._normalize_text_list(raw.get("key_strengths"), limit=4, max_chars=180)
        summary["improvement_areas"] = self._normalize_text_list(raw.get("improvement_areas"), limit=4, max_chars=180)
        summary["suggested_actions"] = self._normalize_text_list(raw.get("suggested_actions"), limit=6, max_chars=220)
        summary["next_video_opportunities"] = self._normalize_text_list(
            raw.get("next_video_opportunities"),
            limit=5,
            max_chars=220,
        )
        if not summary["key_strengths"]:
            summary["key_strengths"] = list(fallback.get("key_strengths") or [])
        if not summary["improvement_areas"]:
            summary["improvement_areas"] = list(fallback.get("improvement_areas") or [])
        if not summary["suggested_actions"]:
            summary["suggested_actions"] = list(fallback.get("suggested_actions") or [])
        if not summary["next_video_opportunities"]:
            summary["next_video_opportunities"] = list(fallback.get("next_video_opportunities") or [])
        summary["snapshot"] = dict(fallback.get("snapshot") or {})
        return summary

    def _normalize_text_list(self, value: Any, limit: int, max_chars: int) -> List[str]:
        if not isinstance(value, list):
            return []
        normalized: List[str] = []
        for item in value:
            text = self._truncate_text(str(item or "").strip(), max_chars)
            if not text:
                continue
            if text in normalized:
                continue
            normalized.append(text)
            if len(normalized) >= limit:
                break
        return normalized

    @staticmethod
    def _truncate_text(value: str, max_chars: int) -> str:
        clean = " ".join((value or "").split())
        if len(clean) <= max_chars:
            return clean
        return f"{clean[: max_chars - 3].rstrip()}..."

    def generate_reply_suggestions(
        self,
        analysis_rows: List[Dict[str, Any]],
        selected_model: str = "",
        tone_profile: str = "friendly_professional",
        max_suggestions: int = 10,
    ) -> Tuple[List[Dict[str, Any]], str, List[str]]:
        if not analysis_rows:
            return [], "heuristic", []
        safe_limit = max(1, min(int(max_suggestions), 25))
        candidates = self._select_reply_candidates(analysis_rows, safe_limit)
        if not candidates:
            return [], "heuristic", ["No suitable comments found for reply suggestions."]

        normalized_model = (selected_model or "").strip()
        warnings: List[str] = []
        if normalized_model and self.api_key and self.base_url:
            try:
                suggestions = self._generate_reply_suggestions_with_llm(
                    candidates=candidates,
                    model=normalized_model,
                    tone_profile=tone_profile,
                )
                return suggestions, normalized_model, warnings
            except Exception as exc:
                warnings.append(f"LLM reply generation failed; used heuristic fallback. reason={exc}")

        heuristic = self._generate_reply_suggestions_heuristic(candidates, tone_profile=tone_profile)
        return heuristic, "heuristic", warnings

    @staticmethod
    def _select_reply_candidates(rows: List[Dict[str, Any]], limit: int) -> List[Dict[str, Any]]:
        chosen: List[Dict[str, Any]] = []
        for row in rows:
            intent = str(row.get("intent_label") or "").lower()
            if intent in {"spam"}:
                continue
            if bool(row.get("is_reply")):
                continue
            if not str(row.get("comment_id") or "").strip():
                continue
            if not str(row.get("text_original") or "").strip():
                continue
            chosen.append(row)
            if len(chosen) >= limit:
                break
        return chosen

    def _generate_reply_suggestions_with_llm(
        self,
        candidates: List[Dict[str, Any]],
        model: str,
        tone_profile: str,
    ) -> List[Dict[str, Any]]:
        payload = [
            {
                "comment_id": str(row.get("comment_id")),
                "video_id": str(row.get("video_id")),
                "comment_text": str(row.get("text_original") or ""),
                "intent": str(row.get("intent_label") or ""),
                "sentiment": str(row.get("sentiment_label") or ""),
                "priority_score": float(row.get("priority_score") or 0),
            }
            for row in candidates
        ]
        system_prompt = (
            "You write concise creator replies to YouTube comments. "
            "Rules: be respectful, avoid overpromising, no spammy language, max 70 words each. "
            "Return ONLY valid JSON: "
            "{\"replies\":[{\"comment_id\":\"...\",\"suggested_reply_text\":\"...\"}]}"
        )
        user_prompt = (
            f"Tone profile: {tone_profile}\n"
            "Generate one suggested creator reply for each comment:\n"
            f"{json.dumps(payload, ensure_ascii=False)}"
        )
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }
        body = {
            "model": model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            "temperature": 0.35,
        }
        response = requests.post(f"{self.base_url}/chat/completions", headers=headers, json=body, timeout=60)
        response.raise_for_status()
        content = response.json()["choices"][0]["message"]["content"]
        parsed = self._extract_json_object(content)
        raw_replies = parsed.get("replies", [])
        if not isinstance(raw_replies, list):
            raise ValueError("LLM response missing replies list.")

        by_comment = {str(item.get("comment_id") or ""): item for item in raw_replies}
        generated_at = time.time()
        normalized: List[Dict[str, Any]] = []
        for row in candidates:
            comment_id = str(row.get("comment_id"))
            item = by_comment.get(comment_id, {})
            text = str(item.get("suggested_reply_text", "")).strip()
            if not text:
                text = self._heuristic_reply_text(row, tone_profile=tone_profile)
            normalized.append(
                {
                    "comment_id": comment_id,
                    "video_id": str(row.get("video_id")),
                    "suggested_reply_text": text[:700],
                    "tone_profile": tone_profile,
                    "status": "pending",
                    "generated_by_model": model,
                    "generated_at": generated_at,
                    "posted_at": None,
                    "youtube_reply_id": None,
                    "last_error": None,
                }
            )
        return normalized

    def _generate_reply_suggestions_heuristic(
        self,
        candidates: List[Dict[str, Any]],
        tone_profile: str,
    ) -> List[Dict[str, Any]]:
        generated_at = time.time()
        suggestions: List[Dict[str, Any]] = []
        for row in candidates:
            suggestions.append(
                {
                    "comment_id": str(row.get("comment_id")),
                    "video_id": str(row.get("video_id")),
                    "suggested_reply_text": self._heuristic_reply_text(row, tone_profile=tone_profile),
                    "tone_profile": tone_profile,
                    "status": "pending",
                    "generated_by_model": "heuristic",
                    "generated_at": generated_at,
                    "posted_at": None,
                    "youtube_reply_id": None,
                    "last_error": None,
                }
            )
        return suggestions

    @staticmethod
    def _heuristic_reply_text(row: Dict[str, Any], tone_profile: str = "friendly_professional") -> str:
        intent = str(row.get("intent_label") or "").lower()
        text = str(row.get("text_original") or "").strip()
        prefix = "Thanks for the comment"
        if tone_profile == "warm":
            prefix = "Thanks so much for sharing this"
        elif tone_profile == "direct":
            prefix = "Thanks for the feedback"

        if intent == "question":
            return (
                f"{prefix}. Great question. I'll cover this in more detail in an upcoming upload, "
                "and I appreciate you pointing it out."
            )
        if intent == "request":
            return (
                f"{prefix}. Noted your request, and I'll prioritize this topic for a future video. "
                "Really appreciate the suggestion."
            )
        if intent in {"complaint", "confusion"}:
            return (
                f"{prefix}. Sorry this part was unclear. I'll improve this in the next video and add "
                "clearer explanations so it's easier to follow."
            )
        return f"{prefix}. I appreciate you watching and taking time to leave feedback."
