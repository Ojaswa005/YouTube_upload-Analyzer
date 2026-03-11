import unittest
from unittest.mock import patch
from uuid import uuid4

from yt_comment_analysis.models.analysis import CommentAnalysisRecord
from yt_comment_analysis.models.comment import CommentRecord
from yt_comment_analysis.services.service_registry import comment_repository

TESTCLIENT_IMPORT_ERROR: Exception | None = None
try:
    from fastapi.testclient import TestClient
except Exception as exc:  # pragma: no cover - environment dependent
    TestClient = None  # type: ignore[assignment]
    TESTCLIENT_IMPORT_ERROR = exc


class FeatureRoutesTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        if TestClient is None:
            raise unittest.SkipTest(
                f"fastapi TestClient unavailable ({TESTCLIENT_IMPORT_ERROR}). Install httpx to run route tests."
            )
        from app import app

        cls.client = TestClient(app)

    def setUp(self) -> None:
        self.client.cookies.clear()

    def test_home_lists_comment_analysis_feature(self) -> None:
        response = self.client.get("/")
        self.assertEqual(response.status_code, 200)
        self.assertIn("/features/comment-analysis/", response.text)

    def test_comment_analysis_index_and_status(self) -> None:
        index = self.client.get("/features/comment-analysis/")
        self.assertEqual(index.status_code, 200)
        self.assertIn("YouTube Comment Analysis", index.text)
        self.assertIn("Creator Summary & Suggestions", index.text)

        status = self.client.get("/features/comment-analysis/status")
        self.assertEqual(status.status_code, 200)
        payload = status.json()
        self.assertIn("sync_status", payload)
        self.assertIn("analysis_status", payload)

    def test_data_endpoints_require_video_when_not_selected(self) -> None:
        endpoints = [
            "/features/comment-analysis/insights",
            "/features/comment-analysis/comments",
            "/features/comment-analysis/themes",
            "/features/comment-analysis/questions",
            "/features/comment-analysis/requests",
            "/features/comment-analysis/priority-comments",
            "/features/comment-analysis/reply-suggestions",
        ]
        for endpoint in endpoints:
            response = self.client.get(endpoint)
            self.assertEqual(response.status_code, 400, msg=f"Expected 400 for endpoint: {endpoint}")

    def test_refresh_videos_redirects_when_not_authenticated(self) -> None:
        response = self.client.post(
            "/features/comment-analysis/refresh-videos",
            follow_redirects=False,
        )
        self.assertEqual(response.status_code, 303)
        self.assertEqual(response.headers.get("location"), "/features/comment-analysis/")

    def test_data_endpoints_with_video_seed(self) -> None:
        video_id = f"video_{uuid4().hex}"
        comment_repository.upsert_comments(
            [
                CommentRecord(
                    comment_id=f"c_{uuid4().hex}",
                    video_id=video_id,
                    text_original="Can you make part 2 on this setup?",
                    author_display_name="Viewer A",
                    like_count=7,
                ),
                CommentRecord(
                    comment_id=f"c_{uuid4().hex}",
                    video_id=video_id,
                    text_original="Why is the audio so low in this video?",
                    author_display_name="Viewer B",
                    like_count=5,
                ),
            ]
        )
        comments = comment_repository.list_comments(video_id, limit=10)
        self.assertGreaterEqual(len(comments), 2)
        analysis_rows = [
            CommentAnalysisRecord(
                comment_id=comments[0].comment_id,
                video_id=video_id,
                sentiment_label="neutral",
                sentiment_confidence=0.6,
                intent_label="request",
                intent_confidence=0.85,
                theme_label="feature_request",
                priority_score=0.84,
            ),
            CommentAnalysisRecord(
                comment_id=comments[1].comment_id,
                video_id=video_id,
                sentiment_label="negative",
                sentiment_confidence=0.82,
                intent_label="question",
                intent_confidence=0.78,
                theme_label="audio_quality",
                priority_score=0.79,
            ),
        ]
        comment_repository.replace_analysis(video_id, analysis_rows)

        response_comments = self.client.get(
            "/features/comment-analysis/comments",
            params={"video_id": video_id, "limit": 10},
        )
        self.assertEqual(response_comments.status_code, 200)
        self.assertGreaterEqual(response_comments.json().get("count", 0), 2)

        response_insights = self.client.get(
            "/features/comment-analysis/insights",
            params={"video_id": video_id},
        )
        self.assertEqual(response_insights.status_code, 200)
        summary = response_insights.json().get("creator_summary", {})
        self.assertTrue(summary.get("overview"))
        self.assertTrue(summary.get("suggested_actions"))

        response_themes = self.client.get(
            "/features/comment-analysis/themes",
            params={"video_id": video_id, "limit": 5},
        )
        self.assertEqual(response_themes.status_code, 200)
        self.assertTrue(response_themes.json().get("items"))

        response_questions = self.client.get(
            "/features/comment-analysis/questions",
            params={"video_id": video_id, "limit": 5},
        )
        self.assertEqual(response_questions.status_code, 200)
        self.assertTrue(response_questions.json().get("items"))

        response_requests = self.client.get(
            "/features/comment-analysis/requests",
            params={"video_id": video_id, "limit": 5},
        )
        self.assertEqual(response_requests.status_code, 200)
        self.assertTrue(response_requests.json().get("items"))

        response_priority = self.client.get(
            "/features/comment-analysis/priority-comments",
            params={"video_id": video_id, "limit": 10},
        )
        self.assertEqual(response_priority.status_code, 200)
        self.assertTrue(response_priority.json().get("items"))

    def test_generate_reply_suggestions_and_mark_status(self) -> None:
        video_id = f"video_{uuid4().hex}"
        comment_id = f"c_{uuid4().hex}"
        comment_repository.upsert_comments(
            [
                CommentRecord(
                    comment_id=comment_id,
                    video_id=video_id,
                    text_original="Can you make a follow-up tutorial?",
                    author_display_name="Viewer",
                    like_count=3,
                )
            ]
        )
        comment_repository.replace_analysis(
            video_id,
            [
                CommentAnalysisRecord(
                    comment_id=comment_id,
                    video_id=video_id,
                    sentiment_label="neutral",
                    sentiment_confidence=0.6,
                    intent_label="request",
                    intent_confidence=0.8,
                    theme_label="feature_request",
                    priority_score=0.82,
                )
            ],
        )

        with patch(
            "yt_comment_analysis.api.routes.web.comment_analyzer.generate_reply_suggestions",
            return_value=(
                [
                    {
                        "comment_id": comment_id,
                        "video_id": video_id,
                        "suggested_reply_text": "Thanks, great suggestion. I will create that soon.",
                        "tone_profile": "friendly_professional",
                        "status": "pending",
                        "generated_by_model": "llama-3.1-8b-instant",
                        "generated_at": 100.0,
                    }
                ],
                "llama-3.1-8b-instant",
                [],
            ),
        ):
            response_generate = self.client.post(
                "/features/comment-analysis/generate-replies",
                data={
                    "video_id": video_id,
                    "reply_model": "llama-3.1-8b-instant",
                    "tone_profile": "friendly_professional",
                    "max_suggestions": 5,
                },
                follow_redirects=False,
            )
        self.assertEqual(response_generate.status_code, 303)

        response_list = self.client.get(
            "/features/comment-analysis/reply-suggestions",
            params={"video_id": video_id},
        )
        self.assertEqual(response_list.status_code, 200)
        items = response_list.json().get("items", [])
        self.assertGreaterEqual(len(items), 1)

        response_mark = self.client.post(
            "/features/comment-analysis/mark-reply-status",
            data={"comment_id": comment_id, "status": "reviewed"},
            follow_redirects=False,
        )
        self.assertEqual(response_mark.status_code, 303)
        response_list_after = self.client.get(
            "/features/comment-analysis/reply-suggestions",
            params={"video_id": video_id},
        )
        self.assertEqual(response_list_after.status_code, 200)
        self.assertEqual(response_list_after.json()["items"][0]["status"], "reviewed")

    def test_post_reply_requires_youtube_auth(self) -> None:
        video_id = f"video_{uuid4().hex}"
        comment_id = f"c_{uuid4().hex}"
        comment_repository.upsert_comments(
            [
                CommentRecord(
                    comment_id=comment_id,
                    video_id=video_id,
                    text_original="Please explain this more",
                    author_display_name="Viewer",
                )
            ]
        )
        comment_repository.upsert_reply_suggestions(
            [
                {
                    "comment_id": comment_id,
                    "video_id": video_id,
                    "suggested_reply_text": "Thanks for the feedback. I will explain this in more detail soon.",
                    "tone_profile": "friendly_professional",
                    "status": "pending",
                    "generated_by_model": "heuristic",
                    "generated_at": 100.0,
                }
            ]
        )
        response = self.client.post(
            "/features/comment-analysis/post-reply",
            data={"comment_id": comment_id, "reply_text": "Thanks for the feedback!"},
            follow_redirects=False,
        )
        self.assertEqual(response.status_code, 303)


if __name__ == "__main__":
    unittest.main()
