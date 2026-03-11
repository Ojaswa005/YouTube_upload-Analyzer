import time
from dataclasses import dataclass, field
from typing import Optional


@dataclass
class CommentRecord:
    comment_id: str
    video_id: str
    text_original: str
    author_display_name: str = ""
    parent_comment_id: Optional[str] = None
    author_channel_id: Optional[str] = None
    published_at: str = ""
    updated_at: str = ""
    like_count: int = 0
    reply_count: int = 0
    is_reply: bool = False
    language_code: Optional[str] = None
    synced_at: float = field(default_factory=time.time)

