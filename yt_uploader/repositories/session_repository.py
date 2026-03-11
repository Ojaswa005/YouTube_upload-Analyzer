import secrets
import threading
import time
from pathlib import Path
from typing import Dict, List, Tuple

from fastapi import Request

from ..core.config import SESSION_COOKIE, SESSION_MAX_AGE_SECONDS
from ..core.logging import logger
from ..models.session import SessionData

SESSIONS: Dict[str, SessionData] = {}
SESSIONS_LOCK = threading.Lock()


def cleanup_stale_sessions(max_age_seconds: int = SESSION_MAX_AGE_SECONDS) -> None:
    now = time.time()
    stale_ids: List[str] = []
    with SESSIONS_LOCK:
        for session_id, session in SESSIONS.items():
            if now - session.updated_at > max_age_seconds:
                stale_ids.append(session_id)
        for session_id in stale_ids:
            session = SESSIONS.pop(session_id)
            if session.uploaded_video_path:
                try:
                    Path(session.uploaded_video_path).unlink(missing_ok=True)
                except Exception:
                    logger.exception("Failed removing stale uploaded file.")
            if session.thumbnail_image_path:
                try:
                    Path(session.thumbnail_image_path).unlink(missing_ok=True)
                except Exception:
                    logger.exception("Failed removing stale thumbnail file.")
    if stale_ids:
        logger.info("Cleaned stale sessions. count=%s", len(stale_ids))


def get_or_create_session(request: Request) -> Tuple[str, SessionData]:
    cleanup_stale_sessions()
    incoming_id = request.cookies.get(SESSION_COOKIE)
    with SESSIONS_LOCK:
        if incoming_id and incoming_id in SESSIONS:
            session_id = incoming_id
            session = SESSIONS[session_id]
        else:
            session_id = secrets.token_urlsafe(24)
            session = SessionData()
            SESSIONS[session_id] = session
        session.updated_at = time.time()
    return session_id, session


def set_session_cookie(response, session_id: str) -> None:
    response.set_cookie(
        key=SESSION_COOKIE,
        value=session_id,
        max_age=SESSION_MAX_AGE_SECONDS,
        httponly=True,
        samesite="lax",
    )


def add_message(session: SessionData, level: str, message: str) -> None:
    session.messages.append((level, message))


def pop_messages(session: SessionData) -> List[Tuple[str, str]]:
    messages = list(session.messages)
    session.messages.clear()
    return messages


def _set_session_timestamp(session: SessionData) -> None:
    session.updated_at = time.time()
