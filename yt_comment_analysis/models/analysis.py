import time
from dataclasses import dataclass, field
from typing import Any, Dict, List


@dataclass
class CommentAnalysisRecord:
    comment_id: str
    video_id: str
    sentiment_label: str
    sentiment_confidence: float
    intent_label: str
    intent_confidence: float
    theme_label: str
    priority_score: float
    analyzed_at: float = field(default_factory=time.time)


@dataclass
class AnalysisSummary:
    total_comments: int = 0
    sentiment_counts: Dict[str, int] = field(default_factory=dict)
    intent_counts: Dict[str, int] = field(default_factory=dict)
    top_themes: List[Dict[str, Any]] = field(default_factory=list)
    top_questions: List[Dict[str, Any]] = field(default_factory=list)
    top_requests: List[Dict[str, Any]] = field(default_factory=list)
    priority_comments: List[Dict[str, Any]] = field(default_factory=list)

