import pickle
import time
from typing import List, Optional, Tuple

from google.auth.transport.requests import Request as GoogleAuthRequest
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError

from ..core.config import (
    CLIENT_SECRETS_FILE,
    YOUTUBE_COMMENT_CREDENTIALS_FILE,
    YOUTUBE_COMMENT_SCOPES,
)
from ..core.logging import logger
from ..models.comment import CommentRecord


class YouTubeCommentsService:
    def __init__(self) -> None:
        self.youtube_service = None
        self.credentials = None

    def _clear_cached_credentials(self) -> None:
        try:
            if YOUTUBE_COMMENT_CREDENTIALS_FILE.exists():
                YOUTUBE_COMMENT_CREDENTIALS_FILE.unlink(missing_ok=True)
                logger.info("Removed cached comment credentials file for scope refresh.")
        except Exception:
            logger.exception("Failed to remove cached comment credentials file.")
        self.credentials = None
        self.youtube_service = None

    def _has_required_scopes(self) -> bool:
        if not self.credentials:
            return False
        has_scopes = getattr(self.credentials, "has_scopes", None)
        if callable(has_scopes):
            try:
                return bool(has_scopes(YOUTUBE_COMMENT_SCOPES))
            except Exception:
                return False
        token_scopes = set(getattr(self.credentials, "scopes", []) or [])
        required = set(YOUTUBE_COMMENT_SCOPES)
        return required.issubset(token_scopes)

    @staticmethod
    def _is_insufficient_scope_error(exc: HttpError) -> bool:
        details = ""
        try:
            details = (exc.content or b"").decode("utf-8", errors="ignore").lower()
        except Exception:
            details = str(exc).lower()
        return "insufficientpermissions" in details or "insufficient permission" in details

    @staticmethod
    def _is_invalid_grant_error(exc: Exception) -> bool:
        details = str(exc).lower()
        return "invalid_grant" in details

    def authenticate(self) -> Tuple[bool, str]:
        logger.info("YouTube comment auth started.")
        try:
            if YOUTUBE_COMMENT_CREDENTIALS_FILE.exists():
                with YOUTUBE_COMMENT_CREDENTIALS_FILE.open("rb") as token:
                    self.credentials = pickle.load(token)
                logger.info("Loaded cached comment credentials.")
                if not self._has_required_scopes():
                    logger.warning("Cached comment credentials missing required scopes; forcing re-consent.")
                    self._clear_cached_credentials()

            if not self.credentials or not self.credentials.valid:
                if self.credentials and self.credentials.expired and self.credentials.refresh_token:
                    try:
                        self.credentials.refresh(GoogleAuthRequest())
                        if not self._has_required_scopes():
                            logger.warning("Refreshed token still missing required scopes; forcing re-consent.")
                            self._clear_cached_credentials()
                        else:
                            logger.info("Refreshed comment credentials.")
                    except Exception as exc:
                        if "scope has changed" in str(exc).lower():
                            logger.warning("Cached comment credentials have conflicting scopes; forcing re-consent.")
                            self._clear_cached_credentials()
                        elif self._is_invalid_grant_error(exc):
                            logger.warning("Cached comment credentials were rejected by Google; forcing re-consent.")
                            self._clear_cached_credentials()
                            return (
                                False,
                                "Your saved YouTube comment authorization expired or was revoked. "
                                "Please click Authenticate YouTube again and grant permissions.",
                            )
                        else:
                            raise
                else:
                    if not CLIENT_SECRETS_FILE.exists():
                        msg = f"Missing YouTube OAuth file: {CLIENT_SECRETS_FILE}"
                        logger.error(msg)
                        return False, msg

                    flow = InstalledAppFlow.from_client_secrets_file(
                        str(CLIENT_SECRETS_FILE), YOUTUBE_COMMENT_SCOPES
                    )
                    self.credentials = flow.run_local_server(
                        port=0,
                        prompt="consent",
                        access_type="offline",
                    )
                    with YOUTUBE_COMMENT_CREDENTIALS_FILE.open("wb") as token:
                        pickle.dump(self.credentials, token)
                    logger.info("Saved new comment credentials.")

            if not self._has_required_scopes():
                self._clear_cached_credentials()
                return (
                    False,
                    "OAuth token does not include required YouTube comment scopes. "
                    "Please authenticate again and grant requested permissions.",
                )

            self.youtube_service = build("youtube", "v3", credentials=self.credentials)
            logger.info("YouTube comment service initialized.")
            return True, "Authenticated with YouTube for comment analysis."
        except Exception as exc:
            logger.exception("YouTube comment authentication failed.")
            return False, f"Authentication failed: {exc}"

    def _ensure_service(self) -> Tuple[bool, str]:
        if self.youtube_service:
            return True, ""
        ok, message = self.authenticate()
        return ok, message

    def list_channel_videos(self, limit: int = 25) -> Tuple[List[dict[str, str]], str]:
        ok, message = self._ensure_service()
        if not ok:
            return [], message

        videos: List[dict[str, str]] = []
        page_token: Optional[str] = None
        target_limit = max(1, min(limit, 100))
        try:
            while len(videos) < target_limit:
                batch_size = min(50, target_limit - len(videos))
                response = (
                    self.youtube_service.search()
                    .list(
                        part="snippet",
                        forMine=True,
                        type="video",
                        maxResults=batch_size,
                        order="date",
                        pageToken=page_token,
                    )
                    .execute()
                )

                for item in response.get("items", []):
                    snippet = item.get("snippet", {})
                    identifier = item.get("id", {})
                    video_id = identifier.get("videoId")
                    if not video_id:
                        continue
                    videos.append(
                        {
                            "video_id": str(video_id),
                            "title": str(snippet.get("title", "Untitled Video")),
                            "published_at": str(snippet.get("publishedAt", "")),
                            "channel_title": str(snippet.get("channelTitle", "")),
                        }
                    )

                page_token = response.get("nextPageToken")
                if not page_token:
                    break
            return videos, f"Loaded {len(videos)} videos."
        except HttpError as exc:
            logger.exception("Failed to list channel videos.")
            if self._is_insufficient_scope_error(exc):
                self._clear_cached_credentials()
                return (
                    [],
                    "Insufficient YouTube permissions for listing your videos. "
                    "Please click Authenticate YouTube again and grant scopes.",
                )
            return [], f"Failed to list channel videos: {exc}"
        except Exception as exc:
            logger.exception("Unexpected video list error.")
            return [], f"Unexpected video list error: {exc}"

    def fetch_comments(
        self,
        video_id: str,
        max_comments: int = 5000,
        include_replies: bool = True,
    ) -> Tuple[List[CommentRecord], str]:
        ok, message = self._ensure_service()
        if not ok:
            return [], message
        target_max = max(1, int(max_comments))
        comments: List[CommentRecord] = []
        page_token: Optional[str] = None
        started_at = time.time()

        try:
            while len(comments) < target_max:
                batch_size = min(100, target_max - len(comments))
                response = (
                    self.youtube_service.commentThreads()
                    .list(
                        part="snippet,replies",
                        videoId=video_id,
                        maxResults=batch_size,
                        pageToken=page_token,
                        textFormat="plainText",
                        order="time",
                    )
                    .execute()
                )

                for item in response.get("items", []):
                    thread_snippet = item.get("snippet", {})
                    top_comment = thread_snippet.get("topLevelComment", {})
                    top_comment_id = top_comment.get("id")
                    top_comment_snippet = top_comment.get("snippet", {})
                    if not top_comment_id:
                        continue
                    comments.append(
                        CommentRecord(
                            comment_id=str(top_comment_id),
                            video_id=video_id,
                            parent_comment_id=None,
                            author_channel_id=str(
                                (top_comment_snippet.get("authorChannelId") or {}).get("value", "")
                            )
                            or None,
                            author_display_name=str(
                                top_comment_snippet.get("authorDisplayName", "Unknown")
                            ),
                            text_original=str(top_comment_snippet.get("textDisplay", "")),
                            published_at=str(top_comment_snippet.get("publishedAt", "")),
                            updated_at=str(top_comment_snippet.get("updatedAt", "")),
                            like_count=int(top_comment_snippet.get("likeCount", 0)),
                            reply_count=int(thread_snippet.get("totalReplyCount", 0)),
                            is_reply=False,
                        )
                    )
                    if len(comments) >= target_max:
                        break

                    if include_replies:
                        reply_items = (item.get("replies") or {}).get("comments", [])
                        for reply in reply_items:
                            if len(comments) >= target_max:
                                break
                            reply_id = str(reply.get("id", "")).strip()
                            if not reply_id:
                                continue
                            reply_snippet = reply.get("snippet", {})
                            comments.append(
                                CommentRecord(
                                    comment_id=reply_id,
                                    video_id=video_id,
                                    parent_comment_id=str(top_comment_id),
                                    author_channel_id=str(
                                        (reply_snippet.get("authorChannelId") or {}).get("value", "")
                                    )
                                    or None,
                                    author_display_name=str(
                                        reply_snippet.get("authorDisplayName", "Unknown")
                                    ),
                                    text_original=str(reply_snippet.get("textDisplay", "")),
                                    published_at=str(reply_snippet.get("publishedAt", "")),
                                    updated_at=str(reply_snippet.get("updatedAt", "")),
                                    like_count=int(reply_snippet.get("likeCount", 0)),
                                    reply_count=0,
                                    is_reply=True,
                                )
                            )

                page_token = response.get("nextPageToken")
                if not page_token or len(comments) >= target_max:
                    break

            duration = round(time.time() - started_at, 2)
            return comments[:target_max], f"Fetched {len(comments[:target_max])} comments in {duration}s."
        except HttpError as exc:
            logger.exception("Failed to fetch comments for video=%s", video_id)
            if self._is_insufficient_scope_error(exc):
                self._clear_cached_credentials()
                return (
                    [],
                    "Insufficient YouTube permissions for reading comments. "
                    "Please click Authenticate YouTube again and grant scopes.",
                )
            return [], f"Failed to fetch comments: {exc}"
        except Exception as exc:
            logger.exception("Unexpected comment fetch error video=%s", video_id)
            return [], f"Unexpected comment fetch error: {exc}"

    def post_reply(self, parent_comment_id: str, reply_text: str) -> Tuple[Optional[str], str]:
        ok, message = self._ensure_service()
        if not ok:
            return None, message
        clean_parent = (parent_comment_id or "").strip()
        clean_text = (reply_text or "").strip()
        if not clean_parent:
            return None, "Cannot post reply without parent comment id."
        if not clean_text:
            return None, "Reply text cannot be empty."

        try:
            logger.info("Posting YouTube reply for parent_comment_id=%s", clean_parent)
            body = {"snippet": {"parentId": clean_parent, "textOriginal": clean_text}}
            response = (
                self.youtube_service.comments()
                .insert(part="snippet", body=body)
                .execute()
            )
            reply_id = response.get("id")
            if not reply_id:
                return None, "Reply API call succeeded but no reply id returned."
            return str(reply_id), "Reply posted to YouTube."
        except HttpError as exc:
            logger.exception("Failed to post YouTube reply. parent_comment_id=%s", clean_parent)
            if self._is_insufficient_scope_error(exc):
                self._clear_cached_credentials()
                return (
                    None,
                    "Insufficient YouTube permissions for posting replies. "
                    "Please authenticate again and grant scopes.",
                )
            return None, f"Failed to post reply: {exc}"
        except Exception as exc:
            logger.exception("Unexpected error posting YouTube reply. parent_comment_id=%s", clean_parent)
            return None, f"Unexpected reply post error: {exc}"
