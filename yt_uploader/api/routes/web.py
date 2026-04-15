import mimetypes
import threading
import time
from pathlib import Path
from typing import Dict, List, Optional

from fastapi import APIRouter, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse

from ...core.config import (
    CLIENT_SECRETS_FILE,
    GROQ_API_KEY,
    GROQ_WHISPER_MODEL,
    OPENROUTER_API_KEY,
    OPENROUTER_METADATA_MODELS,
)
from ...core.logging import logger
from ...models.session import SessionData
from ...repositories.session_repository import (
    SESSIONS,
    SESSIONS_LOCK,
    _set_session_timestamp,
    add_message,
    get_or_create_session,
    pop_messages,
    set_session_cookie,
)
from ...services.service_registry import thumbnail_generator
from ...utils.file_storage import (
    normalize_generated_thumbnail,
    save_generated_thumbnail,
    save_thumbnail_image,
    save_uploaded_video,
)
from ...utils.metadata_utils import flatten_hashtags
from ...workers.pipeline_workers import (
    _metadata_worker,
    _transcript_notes_worker,
    _transcript_summary_worker,
    _video_finalize_worker,
    _youtube_upload_worker,
)

router = APIRouter()


def _redirect_to_index(request: Request, session_id: str) -> RedirectResponse:
    base_path = request.scope.get("root_path", "").rstrip("/")
    target_url = f"{base_path}/" if base_path else "/"
    response = RedirectResponse(url=target_url, status_code=303)
    set_session_cookie(response, session_id)
    return response


def _status_payload(session: SessionData) -> Dict:
    return {
        "upload_status": session.upload_status,
        "upload_status_text": session.upload_status_text,
        "transcript_status": session.transcript_status,
        "transcript_status_text": session.transcript_status_text,
        "transcript_stage_text": session.transcript_stage_text,
        "transcript_started_at": session.transcript_started_at,
        "transcript_duration_seconds": session.transcript_duration_seconds,
        "transcript_model_used": session.transcript_model_used,
        "selected_summary_model": session.selected_summary_model,
        "transcript_summary_model_used": session.transcript_summary_model_used,
        "metadata_status": session.metadata_status,
        "metadata_status_text": session.metadata_status_text,
        "selected_metadata_model": session.selected_metadata_model,
        "metadata_current_model": session.metadata_current_model,
        "metadata_attempt_counter": session.metadata_attempt_counter,
        "metadata_started_at": session.metadata_started_at,
        "metadata_duration_seconds": session.metadata_duration_seconds,
        "youtube_upload_status": session.youtube_upload_status,
        "youtube_upload_status_text": session.youtube_upload_status_text,
        "youtube_upload_progress": session.youtube_upload_progress,
        "youtube_upload_started_at": session.youtube_upload_started_at,
        "youtube_upload_duration_seconds": session.youtube_upload_duration_seconds,
        "thumbnail_image_name": session.thumbnail_image_name,
        "thumbnail_selected": bool(session.thumbnail_image_path and Path(session.thumbnail_image_path).exists()),
        "has_generated_metadata": bool(session.generated_metadata),
        "has_transcript_summary": bool(session.transcript_summary_notes),
    }


def _resolve_thumbnail_prompt_description(session: SessionData, final_description: str = "") -> str:
    typed_description = (final_description or "").strip()
    if typed_description:
        return typed_description
    if session.final_description.strip():
        return session.final_description.strip()
    metadata = session.generated_metadata if isinstance(session.generated_metadata, dict) else {}
    return str(metadata.get("description", "")).strip()


def _guess_thumbnail_suffix(content_type: str) -> str:
    normalized = (content_type or "").lower()
    if "png" in normalized:
        return ".png"
    if "webp" in normalized:
        return ".webp"
    if "jpeg" in normalized or "jpg" in normalized:
        return ".jpg"
    return ".jpg"


def _apply_metadata_tags_to_session(session: SessionData, custom_tags: str = "") -> None:
    existing_tags = flatten_hashtags(session.generated_metadata)
    extra_tags: List[str] = []
    if custom_tags.strip():
        extra_tags = [f"#{tag.strip()}" for tag in custom_tags.split(",") if tag.strip()]

    final_tags = []
    seen = set()
    for tag in existing_tags + extra_tags:
        clean = tag.strip()
        if not clean:
            continue
        if not clean.startswith("#"):
            clean = f"#{clean}"
        if clean.lower() in seen:
            continue
        seen.add(clean.lower())
        final_tags.append(clean)
    session.final_tags = final_tags


@router.get("/", response_class=HTMLResponse)
async def index(request: Request):
    session_id, session = get_or_create_session(request)
    if not session.selected_metadata_model and OPENROUTER_METADATA_MODELS:
        session.selected_metadata_model = OPENROUTER_METADATA_MODELS[0]
    if not session.selected_summary_model and OPENROUTER_METADATA_MODELS:
        session.selected_summary_model = OPENROUTER_METADATA_MODELS[0]
    messages = pop_messages(session)
    metadata = session.generated_metadata or {}
    titles = metadata.get("titles", []) if isinstance(metadata, dict) else []
    if not isinstance(titles, list):
        titles = []
    if titles and session.selected_title not in titles:
        session.selected_title = titles[0]
    if titles and not session.selected_title:
        session.selected_title = titles[0]
    if metadata and not session.final_description:
        session.final_description = str(metadata.get("description", ""))
    hashtags_by_category = metadata.get("hashtags", {}) if isinstance(metadata, dict) else {}
    if not isinstance(hashtags_by_category, dict):
        hashtags_by_category = {}
    base_path = request.scope.get("root_path", "").rstrip("/")

    context = {
        "request": request,
        "base_path": base_path,
        "messages": messages,
        "openrouter_key_present": bool(OPENROUTER_API_KEY),
        "groq_key_present": bool(GROQ_API_KEY),
        "groq_whisper_model": GROQ_WHISPER_MODEL,
        "openrouter_models": OPENROUTER_METADATA_MODELS,
        "youtube_client_file": str(CLIENT_SECRETS_FILE),
        "session": session,
        "titles": titles,
        "hashtags_by_category": hashtags_by_category,
        "video_ready": bool(session.uploaded_video_path and Path(session.uploaded_video_path).exists()),
    }
    response = request.app.state.templates.TemplateResponse(
        request,
        "index.html",
        context,
    )
    set_session_cookie(response, session_id)
    return response


@router.get("/status")
async def status(request: Request):
    session_id, session = get_or_create_session(request)
    response = JSONResponse(_status_payload(session))
    set_session_cookie(response, session_id)
    return response


@router.get("/video-preview")
async def video_preview(request: Request):
    session_id, session = get_or_create_session(request)
    if not session.uploaded_video_path:
        return _redirect_to_index(request, session_id)
    path = Path(session.uploaded_video_path)
    if not path.exists():
        add_message(session, "error", "Uploaded video file was not found.")
        return _redirect_to_index(request, session_id)
    media_type, _ = mimetypes.guess_type(str(path))
    response = FileResponse(
        path,
        media_type=media_type or "application/octet-stream",
        filename=session.uploaded_video_name,
    )
    set_session_cookie(response, session_id)
    return response


@router.get("/thumbnail-preview")
async def thumbnail_preview(request: Request):
    session_id, session = get_or_create_session(request)
    if not session.thumbnail_image_path:
        raise HTTPException(status_code=404, detail="Thumbnail not found.")

    path = Path(session.thumbnail_image_path)
    if not path.exists():
        raise HTTPException(status_code=404, detail="Thumbnail not found.")

    media_type, _ = mimetypes.guess_type(str(path))
    response = FileResponse(
        path,
        media_type=media_type or "image/jpeg",
        filename=session.thumbnail_image_name or path.name,
    )
    set_session_cookie(response, session_id)
    return response


@router.post("/upload-video")
async def upload_video(request: Request, video_file: UploadFile = File(...)):
    session_id, session = get_or_create_session(request)
    try:
        if not video_file.filename:
            add_message(session, "error", "Please select a video file.")
            return _redirect_to_index(request, session_id)

        new_path = save_uploaded_video(video_file)
        old_path = Path(session.uploaded_video_path) if session.uploaded_video_path else None
        old_thumbnail_path = Path(session.thumbnail_image_path) if session.thumbnail_image_path else None
        session.uploaded_video_path = str(new_path)
        session.uploaded_video_name = video_file.filename
        session.video_info = {}
        session.generated_metadata = None
        session.selected_title = ""
        session.final_description = ""
        session.final_tags = []
        session.thumbnail_image_path = None
        session.thumbnail_image_name = ""
        session.upload_status = "running"
        session.upload_status_text = "Uploading and analyzing video..."
        session.metadata_status = "idle"
        session.metadata_status_text = "No metadata generation in progress."
        session.metadata_current_model = ""
        session.metadata_attempt_counter = 0
        session.metadata_attempt_history = []
        session.metadata_started_at = None
        session.metadata_duration_seconds = None
        session.transcript_status = "idle"
        session.transcript_status_text = "No transcript generation in progress."
        session.transcript_stage_text = ""
        session.transcript_started_at = None
        session.transcript_duration_seconds = None
        session.transcript_full_text = ""
        session.transcript_summary_notes = ""
        session.transcript_model_used = ""
        session.transcript_summary_model_used = ""
        session.transcript_attempt_log = []
        session.youtube_upload_status = "idle"
        session.youtube_upload_status_text = "No YouTube upload in progress."
        session.youtube_upload_progress = 0
        session.youtube_upload_started_at = None
        session.youtube_upload_duration_seconds = None
        session.youtube_video_url = ""
        _set_session_timestamp(session)

        if old_path and old_path != new_path:
            old_path.unlink(missing_ok=True)
        if old_thumbnail_path:
            old_thumbnail_path.unlink(missing_ok=True)

        worker = threading.Thread(
            target=_video_finalize_worker,
            args=(session_id, str(new_path), video_file.filename),
            daemon=True,
        )
        worker.start()
        add_message(session, "info", "Uploading... video analysis started in background.")
    except Exception as exc:
        logger.exception("Video upload endpoint failed.")
        session.upload_status = "error"
        session.upload_status_text = f"Upload failed: {exc}"
        add_message(session, "error", f"Video upload failed: {exc}")

    return _redirect_to_index(request, session_id)


@router.post("/set-notes")
async def set_notes(request: Request, voice_notes: str = Form("")):
    session_id, session = get_or_create_session(request)
    session.voice_notes = voice_notes or ""
    add_message(session, "info", "Voice notes updated.")
    return _redirect_to_index(request, session_id)


@router.post("/clear-notes")
async def clear_notes(request: Request):
    session_id, session = get_or_create_session(request)
    session.voice_notes = ""
    add_message(session, "info", "Voice notes cleared.")
    return _redirect_to_index(request, session_id)


@router.post("/generate-video-notes")
async def generate_video_notes(request: Request, summary_model: str = Form("")):
    session_id, session = get_or_create_session(request)
    chosen_summary_model = (summary_model or "").strip() or session.selected_summary_model
    if not chosen_summary_model and OPENROUTER_METADATA_MODELS:
        chosen_summary_model = OPENROUTER_METADATA_MODELS[0]
    if chosen_summary_model and chosen_summary_model not in OPENROUTER_METADATA_MODELS:
        add_message(session, "error", f"Selected summary model is not supported: {chosen_summary_model}")
        return _redirect_to_index(request, session_id)
    session.selected_summary_model = chosen_summary_model
    has_saved_transcript = bool(session.transcript_full_text.strip())

    if session.transcript_status == "running":
        add_message(session, "info", "Transcript generation is already running.")
    elif not has_saved_transcript and (
        not session.uploaded_video_path or not Path(session.uploaded_video_path).exists()
    ):
        add_message(session, "warning", "Please upload a video first.")
    else:
        session.transcript_status = "running"
        if has_saved_transcript:
            session.transcript_status_text = "Summary regeneration started from saved transcript."
            session.transcript_stage_text = "Using saved transcript; generating summary notes..."
        else:
            session.transcript_status_text = "Transcript generation started."
            session.transcript_stage_text = "Preparing video audio for transcription..."
        session.transcript_started_at = time.time()
        session.transcript_duration_seconds = None
        if not has_saved_transcript:
            session.transcript_full_text = ""
        session.transcript_summary_notes = ""
        if not has_saved_transcript:
            session.transcript_model_used = GROQ_WHISPER_MODEL
        session.transcript_summary_model_used = chosen_summary_model
        session.transcript_attempt_log = []
        _set_session_timestamp(session)

        if has_saved_transcript:
            worker = threading.Thread(
                target=_transcript_summary_worker,
                args=(
                    session_id,
                    session.transcript_full_text,
                    chosen_summary_model,
                    session.uploaded_video_path or "",
                ),
                daemon=True,
            )
        else:
            worker = threading.Thread(
                target=_transcript_notes_worker,
                args=(session_id, session.uploaded_video_path, chosen_summary_model),
                daemon=True,
            )
        worker.start()
        if has_saved_transcript:
            add_message(session, "info", "Started summary regeneration from saved transcript.")
        else:
            add_message(session, "info", "Started transcript + summary generation from video audio.")

    return _redirect_to_index(request, session_id)


@router.post("/apply-summary-notes")
async def apply_summary_notes(request: Request):
    session_id, session = get_or_create_session(request)
    if not session.transcript_summary_notes.strip():
        add_message(session, "warning", "No summarized transcript notes available yet.")
    else:
        session.voice_notes = session.transcript_summary_notes
        add_message(session, "success", "Summarized transcript copied to notes.")
        _set_session_timestamp(session)
    return _redirect_to_index(request, session_id)


@router.post("/generate-metadata")
async def generate_metadata(request: Request, metadata_model: str = Form("")):
    session_id, session = get_or_create_session(request)
    chosen_metadata_model = (metadata_model or "").strip() or session.selected_metadata_model
    if not chosen_metadata_model and OPENROUTER_METADATA_MODELS:
        chosen_metadata_model = OPENROUTER_METADATA_MODELS[0]
    if chosen_metadata_model and chosen_metadata_model not in OPENROUTER_METADATA_MODELS:
        add_message(session, "error", f"Selected metadata model is not supported: {chosen_metadata_model}")
        return _redirect_to_index(request, session_id)
    session.selected_metadata_model = chosen_metadata_model

    if not session.voice_notes.strip():
        add_message(session, "warning", "Please enter voice notes before generating metadata.")
    elif not session.uploaded_video_path or not Path(session.uploaded_video_path).exists():
        add_message(session, "warning", "Please upload a video first.")
    elif session.metadata_status == "running":
        add_message(session, "info", "Metadata generation is already running.")
    else:
        session.metadata_status = "running"
        session.metadata_status_text = "Metadata generating..."
        session.metadata_current_model = chosen_metadata_model
        session.metadata_attempt_counter = 0
        session.metadata_attempt_history = []
        session.metadata_started_at = None
        session.metadata_duration_seconds = None
        _set_session_timestamp(session)

        worker = threading.Thread(
            target=_metadata_worker,
            args=(
                session_id,
                session.voice_notes,
                session.uploaded_video_path,
                dict(session.video_info),
                chosen_metadata_model,
            ),
            daemon=True,
        )
        worker.start()
        add_message(session, "info", "Metadata generating in background...")

    return _redirect_to_index(request, session_id)


@router.post("/authenticate-youtube")
async def authenticate_youtube(request: Request):
    session_id, session = get_or_create_session(request)
    ok, message = session.uploader.authenticate()
    session.youtube_authenticated = ok
    add_message(session, "success" if ok else "error", message)
    return _redirect_to_index(request, session_id)


@router.post("/generate-thumbnail")
async def generate_thumbnail(
    request: Request,
    selected_title: str = Form(""),
    final_description: str = Form(""),
    custom_tags: str = Form(""),
):
    session_id, session = get_or_create_session(request)
    if selected_title.strip():
        session.selected_title = selected_title.strip()
    if final_description.strip():
        session.final_description = final_description.strip()
    _apply_metadata_tags_to_session(session, custom_tags=custom_tags)

    description_for_prompt = _resolve_thumbnail_prompt_description(session, final_description)
    if not description_for_prompt:
        add_message(session, "warning", "Description is empty. Generate metadata first, then create thumbnail.")
        _set_session_timestamp(session)
        return _redirect_to_index(request, session_id)

    prompt = thumbnail_generator.build_prompt_from_description(
        description=description_for_prompt,
        title_hint=session.selected_title,
    )
    if not prompt:
        add_message(session, "warning", "Could not build thumbnail prompt from description.")
        _set_session_timestamp(session)
        return _redirect_to_index(request, session_id)
    add_message(session, "info", f"Generating thumbnail with prompt length {len(prompt)}.")

    try:
        image_bytes, source, content_type = thumbnail_generator.generate_thumbnail(prompt)
        suffix = _guess_thumbnail_suffix(content_type)
        normalized_bytes, normalized_suffix = normalize_generated_thumbnail(
            image_bytes=image_bytes,
            target_width=1280,
            target_height=720,
        )
        new_thumbnail_path = save_generated_thumbnail(normalized_bytes, suffix=normalized_suffix or suffix)
        old_thumbnail_path = Path(session.thumbnail_image_path) if session.thumbnail_image_path else None
        session.thumbnail_image_path = str(new_thumbnail_path)
        session.thumbnail_image_name = f"generated_thumbnail_{int(time.time())}{normalized_suffix or suffix}"
        if old_thumbnail_path and old_thumbnail_path != new_thumbnail_path:
            old_thumbnail_path.unlink(missing_ok=True)
        add_message(session, "success", f"Thumbnail generated using {source} and normalized to 1280x720.")
    except Exception as exc:
        logger.exception("Thumbnail generation failed.")
        add_message(session, "error", f"Thumbnail generation failed: {exc}")
    _set_session_timestamp(session)
    return _redirect_to_index(request, session_id)


@router.post("/upload-youtube")
async def upload_to_youtube(
    request: Request,
    selected_title: str = Form(""),
    final_description: str = Form(""),
    custom_tags: str = Form(""),
    privacy: str = Form("private"),
    thumbnail_file: Optional[UploadFile] = File(None),
):
    session_id, session = get_or_create_session(request)
    if privacy not in {"private", "unlisted", "public"}:
        privacy = "private"

    session.selected_title = selected_title.strip() or session.selected_title or "Untitled Video"
    session.final_description = final_description.strip() or session.final_description
    _apply_metadata_tags_to_session(session, custom_tags=custom_tags)

    if thumbnail_file and thumbnail_file.filename:
        try:
            new_thumbnail_path = save_thumbnail_image(thumbnail_file)
            old_thumbnail_path = Path(session.thumbnail_image_path) if session.thumbnail_image_path else None
            session.thumbnail_image_path = str(new_thumbnail_path)
            session.thumbnail_image_name = thumbnail_file.filename
            if old_thumbnail_path and old_thumbnail_path != new_thumbnail_path:
                old_thumbnail_path.unlink(missing_ok=True)
            add_message(session, "info", f"Thumbnail selected: {thumbnail_file.filename}")
        except ValueError as exc:
            add_message(session, "error", str(exc))
            return _redirect_to_index(request, session_id)
        except Exception as exc:
            logger.exception("Thumbnail upload failed.")
            add_message(session, "error", f"Thumbnail upload failed: {exc}")
            return _redirect_to_index(request, session_id)

    if not session.youtube_authenticated:
        add_message(session, "error", "Please authenticate with YouTube first.")
    elif not session.uploaded_video_path or not Path(session.uploaded_video_path).exists():
        add_message(session, "error", "Uploaded video file is missing.")
    elif session.youtube_upload_status == "running":
        add_message(session, "info", "YouTube upload is already running.")
    else:
        started_at = time.time()
        session.youtube_upload_status = "running"
        session.youtube_upload_status_text = "0% uploaded"
        session.youtube_upload_progress = 0
        session.youtube_upload_started_at = started_at
        session.youtube_upload_duration_seconds = None
        session.youtube_video_url = ""
        _set_session_timestamp(session)

        worker = threading.Thread(
            target=_youtube_upload_worker,
            args=(
                session_id,
                session.uploaded_video_path,
                session.uploader,
                session.selected_title,
                session.final_description,
                [tag.strip("#") for tag in session.final_tags],
                privacy,
                session.thumbnail_image_path or "",
                started_at,
            ),
            daemon=True,
        )
        worker.start()
        add_message(session, "info", "YouTube upload started in background.")

    return _redirect_to_index(request, session_id)


@router.post("/reset-session")
async def reset_session(request: Request):
    session_id, session = get_or_create_session(request)
    if session.uploaded_video_path:
        Path(session.uploaded_video_path).unlink(missing_ok=True)
    if session.thumbnail_image_path:
        Path(session.thumbnail_image_path).unlink(missing_ok=True)
    with SESSIONS_LOCK:
        SESSIONS[session_id] = SessionData()
    return _redirect_to_index(request, session_id)
