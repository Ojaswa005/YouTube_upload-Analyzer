import unittest

from yt_comment_analysis.models.comment import CommentRecord
from yt_comment_analysis.services.comment_analysis_service import CommentAnalysisService


class CommentAnalysisServiceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.service = CommentAnalysisService()

    def test_sentiment_classification_negative(self) -> None:
        label, confidence = self.service.classify_sentiment("This audio quality is terrible and confusing.")
        self.assertEqual(label, "negative")
        self.assertGreaterEqual(confidence, 0.55)

    def test_intent_classification_request(self) -> None:
        label, confidence = self.service.classify_intent("Can you please make part 2 on this topic?")
        self.assertEqual(label, "request")
        self.assertGreaterEqual(confidence, 0.7)

    def test_summary_contains_top_buckets(self) -> None:
        comments = [
            CommentRecord(comment_id="c1", video_id="v1", text_original="Great tutorial, very helpful!"),
            CommentRecord(comment_id="c2", video_id="v1", text_original="Can you make part 2?"),
            CommentRecord(comment_id="c3", video_id="v1", text_original="Audio is bad, please fix it."),
        ]
        analyses = self.service.analyze_comments(comments)
        summary = self.service.build_summary(comments, analyses)
        self.assertEqual(summary.total_comments, 3)
        self.assertTrue(summary.sentiment_counts)
        self.assertTrue(summary.intent_counts)
        self.assertTrue(summary.top_themes)

    def test_generate_reply_suggestions_heuristic(self) -> None:
        rows = [
            {
                "comment_id": "c1",
                "video_id": "v1",
                "text_original": "Can you make part 2 on this?",
                "intent_label": "request",
                "sentiment_label": "neutral",
                "priority_score": 0.8,
                "is_reply": 0,
            },
            {
                "comment_id": "c2",
                "video_id": "v1",
                "text_original": "Audio is confusing",
                "intent_label": "confusion",
                "sentiment_label": "negative",
                "priority_score": 0.7,
                "is_reply": 0,
            },
        ]
        suggestions, model_used, warnings = self.service.generate_reply_suggestions(
            analysis_rows=rows,
            selected_model="",
            tone_profile="friendly_professional",
            max_suggestions=5,
        )
        self.assertEqual(model_used, "heuristic")
        self.assertEqual(len(suggestions), 2)
        self.assertFalse(warnings)
        self.assertEqual(suggestions[0]["status"], "pending")
        self.assertTrue(suggestions[0]["suggested_reply_text"])

    def test_generate_creator_summary_fallback_without_llm_config(self) -> None:
        insights = {
            "video_id": "v1",
            "total_comments": 3,
            "analyzed_comments": 3,
            "sentiment_counts": {"positive": 1, "negative": 1, "neutral": 1},
            "intent_counts": {"question": 1, "request": 1, "complaint": 1},
            "top_themes": [{"theme": "feature_request", "count": 2}],
            "top_questions": [{"text_original": "How exactly should we set this up?"}],
            "top_requests": [{"text_original": "Please create part 2"}],
            "priority_comments": [{"text_original": "Please explain the setup step again"}],
            "creator_summary": {
                "overview": "Audience feedback is mixed, with strong demand for follow-up guidance.",
                "key_strengths": ["Some viewers found the tutorial helpful."],
                "improvement_areas": ["Setup details are still unclear for multiple viewers."],
                "suggested_actions": ["Clarify the setup workflow in the next upload."],
                "next_video_opportunities": ["Create a part 2 focused on setup mistakes."],
                "snapshot": {
                    "positive_pct": 33.3,
                    "negative_pct": 33.3,
                    "question_or_request_pct": 66.7,
                    "complaint_or_confusion_pct": 33.3,
                },
            },
        }
        analysis_rows = [
            {
                "comment_id": "c1",
                "video_id": "v1",
                "text_original": "Please create part 2",
                "intent_label": "request",
                "sentiment_label": "neutral",
                "priority_score": 0.8,
                "like_count": 4,
            }
        ]
        summary, model_used, warnings = self.service.generate_creator_summary(
            insights=insights,
            analysis_rows=analysis_rows,
            selected_model="llama-3.1-8b-instant",
        )
        self.assertEqual(model_used, "heuristic")
        self.assertTrue(warnings)
        self.assertTrue(summary.get("overview"))
        self.assertTrue(summary.get("suggested_actions"))
        self.assertIn("snapshot", summary)


if __name__ == "__main__":
    unittest.main()
