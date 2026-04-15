import mimetypes
import pickle
from pathlib import Path
from typing import Callable, List, Optional, Tuple

from google.auth.transport.requests import Request as GoogleAuthRequest
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload

from ..core.config import CLIENT_SECRETS_FILE, SCOPES, YOUTUBE_CREDENTIALS_FILE
from ..core.logging import logger
from ..utils.metadata_utils import sanitize_youtube_tags

class YouTubeUploader:
    def __init__(self):
        self.youtube_service = None
        self.credentials = None

    def _start_oauth_flow(self):
        if not CLIENT_SECRETS_FILE.exists():
            msg = f"Missing YouTube OAuth file: {CLIENT_SECRETS_FILE}"
            logger.error(msg)
            raise FileNotFoundError(msg)

        flow = InstalledAppFlow.from_client_secrets_file(str(CLIENT_SECRETS_FILE), SCOPES)
        credentials = flow.run_local_server(port=0)
        with YOUTUBE_CREDENTIALS_FILE.open("wb") as token:
            pickle.dump(credentials, token)
        logger.info("Saved new YouTube credentials.")
        return credentials

    def authenticate(self) -> Tuple[bool, str]:
        logger.info("YouTube auth started.")
        try:
            if YOUTUBE_CREDENTIALS_FILE.exists():
                with YOUTUBE_CREDENTIALS_FILE.open("rb") as token:
                    self.credentials = pickle.load(token)
                logger.info("Loaded cached YouTube credentials.")

            if not self.credentials or not self.credentials.valid:
                if self.credentials and self.credentials.expired and self.credentials.refresh_token:
                    try:
                        self.credentials.refresh(GoogleAuthRequest())
                        logger.info("Refreshed YouTube credentials.")
                    except Exception as exc:
                        if "scope has changed" in str(exc).lower():
                            logger.warning("Cached YouTube credentials have outdated scopes. Re-running OAuth flow.")
                            YOUTUBE_CREDENTIALS_FILE.unlink(missing_ok=True)
                            self.credentials = self._start_oauth_flow()
                        else:
                            raise
                else:
                    self.credentials = self._start_oauth_flow()

            self.youtube_service = build("youtube", "v3", credentials=self.credentials)
            logger.info("YouTube service initialized.")
            return True, "Authenticated with YouTube."
        except Exception as exc:
            logger.exception("YouTube authentication failed.")
            return False, f"Authentication failed: {exc}"

    def upload_video(
        self,
        video_path: Path,
        title: str,
        description: str,
        tags: List[str],
        privacy_status: str = "private",
        progress_callback: Optional[Callable[[int], None]] = None,
    ) -> Tuple[Optional[str], str]:
        if not self.youtube_service:
            return None, "YouTube not authenticated."

        try:
            valid_tags = sanitize_youtube_tags(tags)
            logger.info(
                "Starting upload. file=%s title_len=%s tags_count=%s sanitized_tags_count=%s privacy=%s",
                video_path,
                len(title or ""),
                len(tags or []),
                len(valid_tags),
                privacy_status,
            )
            body = {
                "snippet": {
                    "title": title,
                    "description": description,
                    "categoryId": "22",
                },
                "status": {
                    "privacyStatus": privacy_status,
                    "selfDeclaredMadeForKids": False,
                },
            }
            if valid_tags:
                body["snippet"]["tags"] = valid_tags

            media = MediaFileUpload(str(video_path), resumable=True)
            upload_request = self.youtube_service.videos().insert(
                part=",".join(body.keys()),
                body=body,
                media_body=media,
            )

            response = None
            while response is None:
                status, response = upload_request.next_chunk()
                if status:
                    percent = int(status.progress() * 100)
                    logger.info("Upload progress=%s%%", percent)
                    if progress_callback:
                        progress_callback(percent)

            if response:
                video_id = response.get("id")
                logger.info("Upload complete. video_id=%s", video_id)
                if progress_callback:
                    progress_callback(100)
                return video_id, "Upload complete."
            return None, "Upload failed: no response."
        except Exception as exc:
            logger.exception("YouTube upload failed.")
            return None, f"Upload failed: {exc}"

    def set_thumbnail(self, video_id: str, thumbnail_path: Path) -> Tuple[bool, str]:
        if not self.youtube_service:
            return False, "YouTube not authenticated."
        if not video_id:
            return False, "Cannot set thumbnail without a video id."
        if not thumbnail_path.exists():
            return False, "Thumbnail file was not found."

        media_type, _ = mimetypes.guess_type(str(thumbnail_path))
        try:
            logger.info("Setting thumbnail. video_id=%s file=%s", video_id, thumbnail_path)
            media = MediaFileUpload(str(thumbnail_path), mimetype=media_type or "image/jpeg")
            self.youtube_service.thumbnails().set(videoId=video_id, media_body=media).execute()
            logger.info("Thumbnail applied. video_id=%s", video_id)
            return True, "Thumbnail applied successfully."
        except Exception as exc:
            logger.exception("Thumbnail upload failed. video_id=%s", video_id)
            return False, f"Thumbnail upload failed: {exc}"


