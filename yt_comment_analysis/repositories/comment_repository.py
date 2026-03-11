import json
import sqlite3
import threading
from collections import Counter
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional

from ..core.config import COMMENT_ANALYSIS_DB_FILE
from ..models.analysis import CommentAnalysisRecord
from ..models.comment import CommentRecord


class CommentRepository:
    def __init__(self, db_path: Path | None = None) -> None:
        self.db_path = db_path or COMMENT_ANALYSIS_DB_FILE
        self._write_lock = threading.Lock()
        self.ensure_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, timeout=30)
        conn.row_factory = sqlite3.Row
        # WAL can keep sidecar handles open on Windows and make temp cleanup flaky in tests.
        # Default journal mode is sufficient for this feature's current write profile.
        conn.execute("PRAGMA foreign_keys=ON;")
        return conn

    def ensure_schema(self) -> None:
        with self._write_lock:
            with self._connect() as conn:
                conn.executescript(
                    """
                    CREATE TABLE IF NOT EXISTS comments (
                        comment_id TEXT PRIMARY KEY,
                        video_id TEXT NOT NULL,
                        parent_comment_id TEXT,
                        author_channel_id TEXT,
                        author_display_name TEXT NOT NULL DEFAULT '',
                        text_original TEXT NOT NULL,
                        published_at TEXT NOT NULL DEFAULT '',
                        updated_at TEXT NOT NULL DEFAULT '',
                        like_count INTEGER NOT NULL DEFAULT 0,
                        reply_count INTEGER NOT NULL DEFAULT 0,
                        is_reply INTEGER NOT NULL DEFAULT 0,
                        language_code TEXT,
                        synced_at REAL NOT NULL DEFAULT 0
                    );

                    CREATE TABLE IF NOT EXISTS comment_analysis (
                        comment_id TEXT PRIMARY KEY,
                        video_id TEXT NOT NULL,
                        sentiment_label TEXT NOT NULL,
                        sentiment_confidence REAL NOT NULL DEFAULT 0,
                        intent_label TEXT NOT NULL,
                        intent_confidence REAL NOT NULL DEFAULT 0,
                        theme_label TEXT NOT NULL,
                        priority_score REAL NOT NULL DEFAULT 0,
                        analyzed_at REAL NOT NULL DEFAULT 0,
                        FOREIGN KEY(comment_id) REFERENCES comments(comment_id) ON DELETE CASCADE
                    );

                    CREATE INDEX IF NOT EXISTS idx_comments_video_id ON comments(video_id);
                    CREATE INDEX IF NOT EXISTS idx_comments_is_reply ON comments(is_reply);
                    CREATE INDEX IF NOT EXISTS idx_analysis_video_id ON comment_analysis(video_id);
                    CREATE INDEX IF NOT EXISTS idx_analysis_priority ON comment_analysis(priority_score DESC);

                    CREATE TABLE IF NOT EXISTS reply_suggestions (
                        comment_id TEXT PRIMARY KEY,
                        video_id TEXT NOT NULL,
                        suggested_reply_text TEXT NOT NULL,
                        tone_profile TEXT NOT NULL DEFAULT 'helpful',
                        status TEXT NOT NULL DEFAULT 'pending',
                        generated_by_model TEXT NOT NULL DEFAULT 'heuristic',
                        generated_at REAL NOT NULL DEFAULT 0,
                        posted_at REAL,
                        youtube_reply_id TEXT,
                        last_error TEXT,
                        FOREIGN KEY(comment_id) REFERENCES comments(comment_id) ON DELETE CASCADE
                    );

                    CREATE INDEX IF NOT EXISTS idx_reply_suggestions_video_id ON reply_suggestions(video_id);
                    CREATE INDEX IF NOT EXISTS idx_reply_suggestions_status ON reply_suggestions(status);

                    CREATE TABLE IF NOT EXISTS analysis_video_summaries (
                        video_id TEXT PRIMARY KEY,
                        summary_json TEXT NOT NULL DEFAULT '{}',
                        summary_model TEXT NOT NULL DEFAULT 'heuristic',
                        generated_at REAL NOT NULL DEFAULT 0
                    );
                    """
                )
                conn.commit()

    def upsert_comments(self, comments: Iterable[CommentRecord]) -> int:
        rows = list(comments)
        if not rows:
            return 0
        with self._write_lock:
            with self._connect() as conn:
                conn.executemany(
                    """
                    INSERT INTO comments (
                        comment_id,
                        video_id,
                        parent_comment_id,
                        author_channel_id,
                        author_display_name,
                        text_original,
                        published_at,
                        updated_at,
                        like_count,
                        reply_count,
                        is_reply,
                        language_code,
                        synced_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(comment_id) DO UPDATE SET
                        video_id=excluded.video_id,
                        parent_comment_id=excluded.parent_comment_id,
                        author_channel_id=excluded.author_channel_id,
                        author_display_name=excluded.author_display_name,
                        text_original=excluded.text_original,
                        published_at=excluded.published_at,
                        updated_at=excluded.updated_at,
                        like_count=excluded.like_count,
                        reply_count=excluded.reply_count,
                        is_reply=excluded.is_reply,
                        language_code=excluded.language_code,
                        synced_at=excluded.synced_at
                    """,
                    [
                        (
                            row.comment_id,
                            row.video_id,
                            row.parent_comment_id,
                            row.author_channel_id,
                            row.author_display_name,
                            row.text_original,
                            row.published_at,
                            row.updated_at,
                            int(row.like_count),
                            int(row.reply_count),
                            int(row.is_reply),
                            row.language_code,
                            float(row.synced_at),
                        )
                        for row in rows
                    ],
                )
                conn.commit()
        return len(rows)

    def list_comments(self, video_id: str, limit: int = 5000, include_replies: bool = True) -> List[CommentRecord]:
        if not video_id.strip():
            return []
        query = """
            SELECT
                comment_id,
                video_id,
                text_original,
                author_display_name,
                parent_comment_id,
                author_channel_id,
                published_at,
                updated_at,
                like_count,
                reply_count,
                is_reply,
                language_code,
                synced_at
            FROM comments
            WHERE video_id = ?
        """
        params: List[Any] = [video_id]
        if not include_replies:
            query += " AND is_reply = 0"
        query += " ORDER BY published_at DESC LIMIT ?"
        params.append(max(1, int(limit)))

        with self._connect() as conn:
            rows = conn.execute(query, params).fetchall()
        return [
            CommentRecord(
                comment_id=row["comment_id"],
                video_id=row["video_id"],
                text_original=row["text_original"],
                author_display_name=row["author_display_name"],
                parent_comment_id=row["parent_comment_id"],
                author_channel_id=row["author_channel_id"],
                published_at=row["published_at"],
                updated_at=row["updated_at"],
                like_count=int(row["like_count"]),
                reply_count=int(row["reply_count"]),
                is_reply=bool(row["is_reply"]),
                language_code=row["language_code"],
                synced_at=float(row["synced_at"]),
            )
            for row in rows
        ]

    def count_comments(self, video_id: str, include_replies: bool = True) -> int:
        if not video_id.strip():
            return 0
        query = "SELECT COUNT(*) AS count FROM comments WHERE video_id = ?"
        params: List[Any] = [video_id]
        if not include_replies:
            query += " AND is_reply = 0"
        with self._connect() as conn:
            row = conn.execute(query, params).fetchone()
        return int(row["count"]) if row else 0

    def replace_analysis(self, video_id: str, analysis_rows: Iterable[CommentAnalysisRecord]) -> int:
        rows = list(analysis_rows)
        with self._write_lock:
            with self._connect() as conn:
                conn.execute("DELETE FROM comment_analysis WHERE video_id = ?", (video_id,))
                conn.execute("DELETE FROM analysis_video_summaries WHERE video_id = ?", (video_id,))
                if rows:
                    conn.executemany(
                        """
                        INSERT INTO comment_analysis (
                            comment_id,
                            video_id,
                            sentiment_label,
                            sentiment_confidence,
                            intent_label,
                            intent_confidence,
                            theme_label,
                            priority_score,
                            analyzed_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                        ON CONFLICT(comment_id) DO UPDATE SET
                            video_id=excluded.video_id,
                            sentiment_label=excluded.sentiment_label,
                            sentiment_confidence=excluded.sentiment_confidence,
                            intent_label=excluded.intent_label,
                            intent_confidence=excluded.intent_confidence,
                            theme_label=excluded.theme_label,
                            priority_score=excluded.priority_score,
                            analyzed_at=excluded.analyzed_at
                        """,
                        [
                            (
                                row.comment_id,
                                row.video_id,
                                row.sentiment_label,
                                float(row.sentiment_confidence),
                                row.intent_label,
                                float(row.intent_confidence),
                                row.theme_label,
                                float(row.priority_score),
                                float(row.analyzed_at),
                            )
                            for row in rows
                        ],
                    )
                conn.commit()
        return len(rows)

    def list_analysis(self, video_id: str, limit: int = 5000) -> List[Dict[str, Any]]:
        if not video_id.strip():
            return []
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT
                    c.comment_id,
                    c.video_id,
                    c.author_display_name,
                    c.text_original,
                    c.published_at,
                    c.like_count,
                    c.reply_count,
                    c.is_reply,
                    a.sentiment_label,
                    a.sentiment_confidence,
                    a.intent_label,
                    a.intent_confidence,
                    a.theme_label,
                    a.priority_score,
                    a.analyzed_at
                FROM comments c
                LEFT JOIN comment_analysis a ON a.comment_id = c.comment_id
                WHERE c.video_id = ?
                ORDER BY COALESCE(a.priority_score, 0) DESC, c.like_count DESC, c.published_at DESC
                LIMIT ?
                """,
                (video_id, max(1, int(limit))),
            ).fetchall()
        return [dict(row) for row in rows]

    def list_synced_videos(self, limit: int = 100) -> List[Dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT
                    video_id,
                    COUNT(*) AS comment_count,
                    MAX(synced_at) AS last_synced_at
                FROM comments
                GROUP BY video_id
                ORDER BY last_synced_at DESC
                LIMIT ?
                """,
                (max(1, int(limit)),),
            ).fetchall()
        return [dict(row) for row in rows]

    def get_insights(self, video_id: str, limit: int = 5000) -> Dict[str, Any]:
        rows = self.list_analysis(video_id, limit=limit)
        analyzed_rows = [row for row in rows if row.get("sentiment_label")]
        sentiment_counts = Counter((row.get("sentiment_label") or "unknown") for row in analyzed_rows)
        intent_counts = Counter((row.get("intent_label") or "unknown") for row in analyzed_rows)
        theme_counts = Counter((row.get("theme_label") or "unknown") for row in analyzed_rows)

        def to_card(row: Dict[str, Any]) -> Dict[str, Any]:
            return {
                "comment_id": row.get("comment_id"),
                "author_display_name": row.get("author_display_name", ""),
                "text_original": row.get("text_original", ""),
                "like_count": int(row.get("like_count") or 0),
                "priority_score": round(float(row.get("priority_score") or 0), 3),
                "intent_label": row.get("intent_label", ""),
                "sentiment_label": row.get("sentiment_label", ""),
            }

        questions = [to_card(row) for row in analyzed_rows if row.get("intent_label") == "question"][:5]
        requests = [to_card(row) for row in analyzed_rows if row.get("intent_label") == "request"][:5]
        priority_comments = [to_card(row) for row in analyzed_rows][:10]
        top_themes = [
            {"theme": theme, "count": count}
            for theme, count in theme_counts.most_common(5)
        ]
        heuristic_summary = self._build_creator_summary(
            analyzed_rows=analyzed_rows,
            sentiment_counts=dict(sentiment_counts),
            intent_counts=dict(intent_counts),
            top_themes=top_themes,
            top_questions=questions,
            top_requests=requests,
            priority_comments=priority_comments,
        )
        creator_summary = dict(heuristic_summary)
        saved_summary = self.get_video_summary(video_id)
        if saved_summary:
            for key in (
                "overview",
                "key_strengths",
                "improvement_areas",
                "suggested_actions",
                "next_video_opportunities",
                "generated_by_model",
                "generated_at",
            ):
                if key in saved_summary:
                    creator_summary[key] = saved_summary[key]

        return {
            "video_id": video_id,
            "total_comments": len(rows),
            "analyzed_comments": len(analyzed_rows),
            "sentiment_counts": dict(sentiment_counts),
            "intent_counts": dict(intent_counts),
            "top_themes": top_themes,
            "top_questions": questions,
            "top_requests": requests,
            "priority_comments": priority_comments,
            "creator_summary": creator_summary,
        }

    def upsert_video_summary(
        self,
        video_id: str,
        creator_summary: Dict[str, Any],
        model_used: str,
        generated_at: float,
    ) -> bool:
        clean_video_id = (video_id or "").strip()
        if not clean_video_id:
            return False
        payload = json.dumps(creator_summary or {}, ensure_ascii=False)
        with self._write_lock:
            with self._connect() as conn:
                conn.execute(
                    """
                    INSERT INTO analysis_video_summaries (
                        video_id,
                        summary_json,
                        summary_model,
                        generated_at
                    ) VALUES (?, ?, ?, ?)
                    ON CONFLICT(video_id) DO UPDATE SET
                        summary_json=excluded.summary_json,
                        summary_model=excluded.summary_model,
                        generated_at=excluded.generated_at
                    """,
                    (
                        clean_video_id,
                        payload,
                        (model_used or "heuristic").strip() or "heuristic",
                        float(generated_at or 0.0),
                    ),
                )
                conn.commit()
        return True

    def get_video_summary(self, video_id: str) -> Optional[Dict[str, Any]]:
        clean_video_id = (video_id or "").strip()
        if not clean_video_id:
            return None
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT
                    summary_json,
                    summary_model,
                    generated_at
                FROM analysis_video_summaries
                WHERE video_id = ?
                LIMIT 1
                """,
                (clean_video_id,),
            ).fetchone()
        if not row:
            return None
        try:
            payload = json.loads(row["summary_json"] or "{}")
        except (TypeError, ValueError):
            payload = {}
        if not isinstance(payload, dict):
            payload = {}
        payload["generated_by_model"] = str(row["summary_model"] or "heuristic")
        payload["generated_at"] = float(row["generated_at"] or 0.0)
        return payload

    @staticmethod
    def _safe_percent(value: int, total: int) -> float:
        if total <= 0:
            return 0.0
        return round((max(0, int(value)) / total) * 100, 1)

    @staticmethod
    def _humanize_theme(theme: str) -> str:
        clean = str(theme or "").strip()
        if not clean:
            return "General"
        return clean.replace("_", " ").title()

    @staticmethod
    def _comment_excerpt(text: str, max_length: int = 96) -> str:
        clean = " ".join((text or "").split())
        if len(clean) <= max_length:
            return clean
        return f"{clean[: max_length - 3].rstrip()}..."

    @staticmethod
    def _append_unique(target: List[str], item: str, limit: int = 6) -> None:
        text = str(item or "").strip()
        if not text:
            return
        if text in target:
            return
        if len(target) >= limit:
            return
        target.append(text)

    def _build_creator_summary(
        self,
        analyzed_rows: List[Dict[str, Any]],
        sentiment_counts: Dict[str, int],
        intent_counts: Dict[str, int],
        top_themes: List[Dict[str, Any]],
        top_questions: List[Dict[str, Any]],
        top_requests: List[Dict[str, Any]],
        priority_comments: List[Dict[str, Any]],
    ) -> Dict[str, Any]:
        total = len(analyzed_rows)
        if total <= 0:
            return {
                "overview": "No analyzed comments yet. Run sync and analysis to generate creator recommendations.",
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
            }

        positive = int(sentiment_counts.get("positive", 0))
        negative = int(sentiment_counts.get("negative", 0))
        question = int(intent_counts.get("question", 0))
        request = int(intent_counts.get("request", 0))
        complaint = int(intent_counts.get("complaint", 0))
        confusion = int(intent_counts.get("confusion", 0))
        praise = int(intent_counts.get("praise", 0))

        positive_pct = self._safe_percent(positive, total)
        negative_pct = self._safe_percent(negative, total)
        demand_pct = self._safe_percent(question + request, total)
        friction_pct = self._safe_percent(complaint + confusion, total)

        if positive_pct >= 60 and negative_pct <= 15:
            mood_summary = "Audience response is strongly positive with low friction."
        elif negative_pct >= 35:
            mood_summary = "Audience response is mixed with notable negative feedback that needs attention."
        elif positive_pct > negative_pct:
            mood_summary = "Audience response leans positive, but there are clear improvement signals."
        else:
            mood_summary = "Audience response is mixed; positive and negative reactions are close."

        top_theme = str((top_themes[0] or {}).get("theme") or "").strip() if top_themes else ""
        top_theme_label = self._humanize_theme(top_theme)
        demand_summary = (
            f"{demand_pct}% of analyzed comments are questions or requests."
            if (question + request) > 0
            else "Questions and explicit requests are currently low."
        )
        theme_summary = (
            f"Most discussed theme: {top_theme_label}."
            if top_theme and top_theme != "general"
            else "Discussion is distributed across general feedback."
        )
        overview = f"{mood_summary} {demand_summary} {theme_summary}"

        strengths: List[str] = []
        if positive > 0:
            self._append_unique(
                strengths,
                f"{positive_pct}% positive sentiment indicates the content is landing with many viewers.",
            )
        if praise > 0:
            self._append_unique(strengths, f"{praise} comments were explicit praise, showing trust in the channel.")
        if top_theme == "content_praise":
            self._append_unique(
                strengths,
                "Content style and delivery are repeatedly appreciated by the audience.",
            )
        if top_theme == "tutorial_depth":
            self._append_unique(
                strengths,
                "Audience values instructional depth; detailed walkthrough format is working.",
            )
        if not strengths:
            self._append_unique(
                strengths,
                "No dominant positive cluster yet; use next uploads to test stronger hooks and clarity.",
            )

        improvements: List[str] = []
        if negative > 0:
            self._append_unique(
                improvements,
                f"{negative_pct}% negative sentiment suggests specific friction points should be addressed.",
            )
        if (complaint + confusion) > 0:
            self._append_unique(
                improvements,
                f"{complaint + confusion} comments indicate confusion/complaints that need clearer explanation.",
            )
        if question > 0:
            self._append_unique(
                improvements,
                f"{question} question comments suggest unclear steps or missing context.",
            )
        if request > 0:
            self._append_unique(
                improvements,
                f"{request} request comments show demand for follow-up topics.",
            )
        if not improvements:
            self._append_unique(improvements, "No major friction trend detected in the analyzed sample.")

        actions: List[str] = []
        theme_actions = {
            "audio_quality": "Improve audio consistency (levels, noise reduction, and microphone distance).",
            "video_quality": "Improve visuals (lighting/resolution) so details stay easy to follow.",
            "editing_pacing": "Tighten pacing by cutting repetitive segments and adding clearer transitions.",
            "tutorial_depth": "Add explicit step markers/checkpoints to make tutorials easier to execute.",
            "feature_request": "Publish a follow-up focused on the most requested topic.",
        }
        if top_theme in theme_actions:
            self._append_unique(actions, theme_actions[top_theme])
        if (complaint + confusion) > 0:
            self._append_unique(actions, "Post a pinned clarification comment covering repeated confusion points.")
        if question > 0:
            self._append_unique(actions, "Address top audience questions in the next video intro or pinned FAQ.")
        if request > 0:
            self._append_unique(actions, "Use a poll/community post to prioritize the next requested video topic.")
        if priority_comments:
            self._append_unique(actions, "Reply first to high-priority comments to improve viewer trust and retention.")
        if negative_pct >= 25:
            self._append_unique(
                actions,
                "Review this video's weak segments before the next upload to prevent repeated complaints.",
            )
        if not actions:
            self._append_unique(
                actions,
                "Continue the current content format and monitor changes in sentiment for the next upload.",
            )

        opportunities: List[str] = []
        for row in top_requests[:3]:
            excerpt = self._comment_excerpt(str(row.get("text_original") or ""))
            if excerpt:
                self._append_unique(opportunities, f"Requested topic to consider: \"{excerpt}\"", limit=5)
        for row in top_questions[:2]:
            excerpt = self._comment_excerpt(str(row.get("text_original") or ""))
            if excerpt:
                self._append_unique(opportunities, f"Question to answer next: \"{excerpt}\"", limit=5)
        if not opportunities and top_theme and top_theme != "general":
            self._append_unique(
                opportunities,
                f"Create a deeper video around {top_theme_label}, which is a recurring discussion theme.",
                limit=5,
            )
        if not opportunities:
            self._append_unique(
                opportunities,
                "Gather specific follow-up topic ideas via pinned comment in the current video.",
                limit=5,
            )

        return {
            "overview": overview,
            "key_strengths": strengths[:4],
            "improvement_areas": improvements[:4],
            "suggested_actions": actions[:6],
            "next_video_opportunities": opportunities[:5],
            "snapshot": {
                "positive_pct": positive_pct,
                "negative_pct": negative_pct,
                "question_or_request_pct": demand_pct,
                "complaint_or_confusion_pct": friction_pct,
            },
            "generated_by_model": "heuristic",
            "generated_at": 0.0,
        }

    def get_comment(self, comment_id: str) -> Optional[Dict[str, Any]]:
        if not comment_id.strip():
            return None
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT
                    comment_id,
                    video_id,
                    parent_comment_id,
                    text_original,
                    is_reply
                FROM comments
                WHERE comment_id = ?
                LIMIT 1
                """,
                (comment_id,),
            ).fetchone()
        return dict(row) if row else None

    def upsert_reply_suggestions(self, suggestions: Iterable[Dict[str, Any]]) -> int:
        rows = list(suggestions)
        if not rows:
            return 0
        with self._write_lock:
            with self._connect() as conn:
                conn.executemany(
                    """
                    INSERT INTO reply_suggestions (
                        comment_id,
                        video_id,
                        suggested_reply_text,
                        tone_profile,
                        status,
                        generated_by_model,
                        generated_at,
                        posted_at,
                        youtube_reply_id,
                        last_error
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(comment_id) DO UPDATE SET
                        video_id=excluded.video_id,
                        suggested_reply_text=excluded.suggested_reply_text,
                        tone_profile=excluded.tone_profile,
                        status=excluded.status,
                        generated_by_model=excluded.generated_by_model,
                        generated_at=excluded.generated_at,
                        posted_at=excluded.posted_at,
                        youtube_reply_id=excluded.youtube_reply_id,
                        last_error=excluded.last_error
                    """,
                    [
                        (
                            str(row.get("comment_id", "")).strip(),
                            str(row.get("video_id", "")).strip(),
                            str(row.get("suggested_reply_text", "")).strip(),
                            str(row.get("tone_profile", "helpful")).strip() or "helpful",
                            str(row.get("status", "pending")).strip() or "pending",
                            str(row.get("generated_by_model", "heuristic")).strip() or "heuristic",
                            float(row.get("generated_at", 0.0) or 0.0),
                            row.get("posted_at"),
                            str(row.get("youtube_reply_id", "")).strip() or None,
                            str(row.get("last_error", "")).strip() or None,
                        )
                        for row in rows
                        if str(row.get("comment_id", "")).strip()
                    ],
                )
                conn.commit()
        return len(rows)

    def list_reply_suggestions(
        self,
        video_id: str,
        status: str = "",
        limit: int = 50,
    ) -> List[Dict[str, Any]]:
        if not video_id.strip():
            return []
        query = """
            SELECT
                rs.comment_id,
                rs.video_id,
                rs.suggested_reply_text,
                rs.tone_profile,
                rs.status,
                rs.generated_by_model,
                rs.generated_at,
                rs.posted_at,
                rs.youtube_reply_id,
                rs.last_error,
                c.text_original,
                c.author_display_name,
                c.parent_comment_id,
                c.is_reply,
                a.intent_label,
                a.sentiment_label,
                a.priority_score
            FROM reply_suggestions rs
            LEFT JOIN comments c ON c.comment_id = rs.comment_id
            LEFT JOIN comment_analysis a ON a.comment_id = rs.comment_id
            WHERE rs.video_id = ?
        """
        params: List[Any] = [video_id]
        normalized_status = status.strip().lower()
        if normalized_status:
            query += " AND LOWER(rs.status) = ?"
            params.append(normalized_status)
        query += " ORDER BY COALESCE(a.priority_score, 0) DESC, rs.generated_at DESC LIMIT ?"
        params.append(max(1, int(limit)))
        with self._connect() as conn:
            rows = conn.execute(query, params).fetchall()
        return [dict(row) for row in rows]

    def get_reply_suggestion(self, comment_id: str) -> Optional[Dict[str, Any]]:
        if not comment_id.strip():
            return None
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT
                    comment_id,
                    video_id,
                    suggested_reply_text,
                    tone_profile,
                    status,
                    generated_by_model,
                    generated_at,
                    posted_at,
                    youtube_reply_id,
                    last_error
                FROM reply_suggestions
                WHERE comment_id = ?
                LIMIT 1
                """,
                (comment_id,),
            ).fetchone()
        return dict(row) if row else None

    def update_reply_status(self, comment_id: str, status: str) -> bool:
        normalized_status = status.strip().lower()
        if not comment_id.strip() or not normalized_status:
            return False
        with self._write_lock:
            with self._connect() as conn:
                cur = conn.execute(
                    """
                    UPDATE reply_suggestions
                    SET status = ?
                    WHERE comment_id = ?
                    """,
                    (normalized_status, comment_id),
                )
                conn.commit()
        return bool(cur.rowcount)

    def mark_reply_posted(self, comment_id: str, youtube_reply_id: str, posted_at: float) -> bool:
        if not comment_id.strip():
            return False
        with self._write_lock:
            with self._connect() as conn:
                cur = conn.execute(
                    """
                    UPDATE reply_suggestions
                    SET
                        status = 'replied',
                        posted_at = ?,
                        youtube_reply_id = ?,
                        last_error = NULL
                    WHERE comment_id = ?
                    """,
                    (float(posted_at), youtube_reply_id or None, comment_id),
                )
                conn.commit()
        return bool(cur.rowcount)

    def mark_reply_failed(self, comment_id: str, error_message: str) -> bool:
        if not comment_id.strip():
            return False
        with self._write_lock:
            with self._connect() as conn:
                cur = conn.execute(
                    """
                    UPDATE reply_suggestions
                    SET
                        status = 'failed',
                        last_error = ?
                    WHERE comment_id = ?
                    """,
                    (error_message[:1000], comment_id),
                )
                conn.commit()
        return bool(cur.rowcount)
