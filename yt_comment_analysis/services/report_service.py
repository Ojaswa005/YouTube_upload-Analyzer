import csv
import io
import json
from typing import Any, Dict, Iterable, List


class ReportService:
    CSV_COLUMNS = [
        "comment_id",
        "video_id",
        "author_display_name",
        "text_original",
        "published_at",
        "like_count",
        "reply_count",
        "is_reply",
        "sentiment_label",
        "sentiment_confidence",
        "intent_label",
        "intent_confidence",
        "theme_label",
        "priority_score",
        "analyzed_at",
    ]

    def to_csv(self, rows: Iterable[Dict[str, Any]]) -> str:
        output = io.StringIO()
        writer = csv.DictWriter(output, fieldnames=self.CSV_COLUMNS, extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            writer.writerow(row)
        return output.getvalue()

    def to_json(self, payload: Dict[str, Any]) -> str:
        return json.dumps(payload, ensure_ascii=False, indent=2)

    def simplify_cards(self, rows: List[Dict[str, Any]], limit: int = 10) -> List[Dict[str, Any]]:
        return [
            {
                "comment_id": row.get("comment_id"),
                "author_display_name": row.get("author_display_name", ""),
                "text_original": row.get("text_original", ""),
                "priority_score": row.get("priority_score", 0),
                "sentiment_label": row.get("sentiment_label", ""),
                "intent_label": row.get("intent_label", ""),
            }
            for row in rows[: max(1, int(limit))]
        ]

