import time
from dataclasses import dataclass, field
from typing import Any, Dict, List, Tuple

from ..core.config import COMMENT_ANALYSIS_MAX_COMMENTS_PER_RUN, COMMENT_ANALYSIS_MODELS


@dataclass
class SessionData:
    youtube_authenticated: bool = False
    selected_video_id: str = ""
    available_videos: List[Dict[str, str]] = field(default_factory=list)
    include_replies: bool = True
    max_comments: int = COMMENT_ANALYSIS_MAX_COMMENTS_PER_RUN
    selected_analysis_model: str = field(
        default_factory=lambda: COMMENT_ANALYSIS_MODELS[0] if COMMENT_ANALYSIS_MODELS else ""
    )
    selected_reply_model: str = field(
        default_factory=lambda: COMMENT_ANALYSIS_MODELS[0] if COMMENT_ANALYSIS_MODELS else ""
    )
    selected_reply_tone: str = "friendly_professional"

    sync_status: str = "idle"
    sync_status_text: str = "No sync in progress."
    sync_started_at: float | None = None
    sync_duration_seconds: float | None = None
    sync_processed_comments: int = 0
    sync_saved_comments: int = 0

    analysis_status: str = "idle"
    analysis_status_text: str = "No analysis in progress."
    analysis_started_at: float | None = None
    analysis_duration_seconds: float | None = None
    analysis_model_used: str = ""
    analysis_summary: Dict[str, Any] = field(default_factory=dict)

    reply_generation_status: str = "idle"
    reply_generation_status_text: str = "No reply suggestion generation in progress."
    reply_model_used: str = ""

    messages: List[Tuple[str, str]] = field(default_factory=list)
    created_at: float = field(default_factory=time.time)
    updated_at: float = field(default_factory=time.time)
