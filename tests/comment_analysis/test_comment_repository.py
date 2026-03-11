import gc
import tempfile
import time
import unittest
from pathlib import Path

from yt_comment_analysis.models.analysis import CommentAnalysisRecord
from yt_comment_analysis.models.comment import CommentRecord
from yt_comment_analysis.repositories.comment_repository import CommentRepository


class CommentRepositoryTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp_dir.name) / "comment_repo_test.sqlite3"
        self.repo = CommentRepository(db_path=self.db_path)

    def tearDown(self) -> None:
        self.repo = None
        gc.collect()
        last_error: Exception | None = None
        for _ in range(8):
            try:
                self.temp_dir.cleanup()
                return
            except PermissionError as exc:
                last_error = exc
                time.sleep(0.05)
                gc.collect()
        if last_error:
            raise last_error

    def test_upsert_and_list_comments(self) -> None:
        comments = [
            CommentRecord(comment_id="c1", video_id="v1", text_original="hello world", like_count=1),
            CommentRecord(comment_id="c2", video_id="v1", text_original="reply text", is_reply=True),
        ]
        saved = self.repo.upsert_comments(comments)
        self.assertEqual(saved, 2)
        self.assertEqual(self.repo.count_comments("v1"), 2)
        self.assertEqual(self.repo.count_comments("v1", include_replies=False), 1)

        updated = [CommentRecord(comment_id="c1", video_id="v1", text_original="updated", like_count=7)]
        self.repo.upsert_comments(updated)
        rows = self.repo.list_comments("v1", limit=10)
        c1 = next(row for row in rows if row.comment_id == "c1")
        self.assertEqual(c1.like_count, 7)
        self.assertEqual(c1.text_original, "updated")

    def test_replace_analysis_and_insights(self) -> None:
        self.repo.upsert_comments(
            [
                CommentRecord(comment_id="c1", video_id="v2", text_original="great video"),
                CommentRecord(comment_id="c2", video_id="v2", text_original="please make part 2"),
            ]
        )
        analysis = [
            CommentAnalysisRecord(
                comment_id="c1",
                video_id="v2",
                sentiment_label="positive",
                sentiment_confidence=0.9,
                intent_label="praise",
                intent_confidence=0.8,
                theme_label="content_praise",
                priority_score=0.5,
            ),
            CommentAnalysisRecord(
                comment_id="c2",
                video_id="v2",
                sentiment_label="neutral",
                sentiment_confidence=0.6,
                intent_label="request",
                intent_confidence=0.85,
                theme_label="feature_request",
                priority_score=0.8,
            ),
        ]
        saved = self.repo.replace_analysis("v2", analysis)
        self.assertEqual(saved, 2)
        insights = self.repo.get_insights("v2")
        self.assertEqual(insights["video_id"], "v2")
        self.assertEqual(insights["analyzed_comments"], 2)
        self.assertGreaterEqual(len(insights["top_themes"]), 1)
        self.assertGreaterEqual(len(insights["priority_comments"]), 1)
        self.assertIn("creator_summary", insights)
        creator_summary = insights["creator_summary"]
        self.assertTrue(creator_summary.get("overview"))
        self.assertIn("suggested_actions", creator_summary)
        self.assertTrue(creator_summary.get("next_video_opportunities"))

    def test_reply_suggestion_crud(self) -> None:
        self.repo.upsert_comments(
            [
                CommentRecord(comment_id="c10", video_id="v3", text_original="How to do this step?"),
            ]
        )
        self.repo.replace_analysis(
            "v3",
            [
                CommentAnalysisRecord(
                    comment_id="c10",
                    video_id="v3",
                    sentiment_label="neutral",
                    sentiment_confidence=0.7,
                    intent_label="question",
                    intent_confidence=0.8,
                    theme_label="tutorial_depth",
                    priority_score=0.75,
                ),
            ],
        )
        saved = self.repo.upsert_reply_suggestions(
            [
                {
                    "comment_id": "c10",
                    "video_id": "v3",
                    "suggested_reply_text": "Thanks for asking. I will cover this in detail soon.",
                    "tone_profile": "friendly_professional",
                    "status": "pending",
                    "generated_by_model": "heuristic",
                    "generated_at": 123.45,
                }
            ]
        )
        self.assertEqual(saved, 1)
        suggestions = self.repo.list_reply_suggestions("v3", limit=10)
        self.assertEqual(len(suggestions), 1)
        self.assertEqual(suggestions[0]["status"], "pending")
        self.assertTrue(self.repo.update_reply_status("c10", "reviewed"))
        updated = self.repo.get_reply_suggestion("c10")
        self.assertIsNotNone(updated)
        self.assertEqual(updated["status"], "reviewed")
        self.assertTrue(self.repo.mark_reply_posted("c10", "r123", posted_at=200.0))
        posted = self.repo.get_reply_suggestion("c10")
        self.assertEqual(posted["status"], "replied")
        self.assertEqual(posted["youtube_reply_id"], "r123")

    def test_persisted_video_summary_overrides_heuristic_text_fields(self) -> None:
        self.repo.upsert_comments(
            [
                CommentRecord(comment_id="cx1", video_id="v4", text_original="Can you make part 2?", like_count=4),
            ]
        )
        self.repo.replace_analysis(
            "v4",
            [
                CommentAnalysisRecord(
                    comment_id="cx1",
                    video_id="v4",
                    sentiment_label="neutral",
                    sentiment_confidence=0.7,
                    intent_label="request",
                    intent_confidence=0.8,
                    theme_label="feature_request",
                    priority_score=0.8,
                ),
            ],
        )
        saved_summary = {
            "overview": "LLM summary overview.",
            "key_strengths": ["Strong community response."],
            "improvement_areas": ["Need clearer examples."],
            "suggested_actions": ["Publish follow-up tutorial."],
            "next_video_opportunities": ["Part 2: advanced setup."],
            "snapshot": {
                "positive_pct": 0.0,
                "negative_pct": 0.0,
                "question_or_request_pct": 100.0,
                "complaint_or_confusion_pct": 0.0,
            },
            "generated_by_model": "llama-3.1-8b-instant",
            "generated_at": 123.0,
        }
        self.assertTrue(
            self.repo.upsert_video_summary(
                video_id="v4",
                creator_summary=saved_summary,
                model_used="llama-3.1-8b-instant",
                generated_at=123.0,
            )
        )

        insights = self.repo.get_insights("v4")
        creator_summary = insights.get("creator_summary", {})
        self.assertEqual(creator_summary.get("overview"), "LLM summary overview.")
        self.assertEqual(creator_summary.get("generated_by_model"), "llama-3.1-8b-instant")
        self.assertEqual(creator_summary.get("suggested_actions"), ["Publish follow-up tutorial."])
        self.assertIn("snapshot", creator_summary)


if __name__ == "__main__":
    unittest.main()
