from pathlib import Path
from typing import Dict

from moviepy.video.io.VideoFileClip import VideoFileClip

from ..core.logging import logger

class VideoProcessor:
    @staticmethod
    def get_video_info(video_path: Path) -> Dict[str, str]:
        logger.info("Video processing started. file=%s", video_path)
        try:
            with VideoFileClip(str(video_path)) as video:
                duration = video.duration
                size = video_path.stat().st_size
                fps = video.fps
                resolution = f"{video.w}x{video.h}"

            info = {
                "duration": f"{int(duration // 60)}:{int(duration % 60):02d}",
                "size": f"{size / (1024 * 1024):.1f} MB",
                "fps": f"{fps:.2f}",
                "resolution": resolution,
            }
            logger.info("Video processing complete. info=%s", info)
            return info
        except Exception:
            logger.exception("Video processing failed.")
            return {
                "duration": "Unknown",
                "size": "Unknown",
                "fps": "Unknown",
                "resolution": "Unknown",
            }

