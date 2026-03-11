import time
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

from ..services.youtube_service import YouTubeUploader


@dataclass
class SessionData:
    voice_notes: str = ""
    generated_metadata: Optional[Dict] = None
    selected_title: str = ""
    final_description: str = ""
    final_tags: List[str] = field(default_factory=list)
    youtube_authenticated: bool = False
    messages: List[Tuple[str, str]] = field(default_factory=list)
    uploaded_video_path: Optional[str] = None
    uploaded_video_name: str = ""
    video_info: Dict[str, str] = field(default_factory=dict)
    upload_status: str = "idle"
    upload_status_text: str = "No upload in progress."
    metadata_status: str = "idle"
    metadata_status_text: str = "No metadata generation in progress."
    selected_metadata_model: str = ""
    metadata_current_model: str = ""
    metadata_attempt_counter: int = 0
    metadata_attempt_history: List[str] = field(default_factory=list)
    metadata_started_at: Optional[float] = None
    metadata_duration_seconds: Optional[float] = None
    transcript_status: str = "idle"
    transcript_status_text: str = "No transcript generation in progress."
    transcript_stage_text: str = ""
    transcript_started_at: Optional[float] = None
    transcript_duration_seconds: Optional[float] = None
    transcript_full_text: str = ""
    transcript_summary_notes: str = ""
    transcript_model_used: str = ""
    selected_summary_model: str = ""
    transcript_summary_model_used: str = ""
    transcript_attempt_log: List[str] = field(default_factory=list)
    youtube_upload_status: str = "idle"
    youtube_upload_status_text: str = "No YouTube upload in progress."
    youtube_upload_progress: int = 0
    youtube_upload_started_at: Optional[float] = None
    youtube_upload_duration_seconds: Optional[float] = None
    youtube_video_url: str = ""
    thumbnail_image_path: Optional[str] = None
    thumbnail_image_name: str = ""
    created_at: float = field(default_factory=time.time)
    updated_at: float = field(default_factory=time.time)
    uploader: YouTubeUploader = field(default_factory=YouTubeUploader)
