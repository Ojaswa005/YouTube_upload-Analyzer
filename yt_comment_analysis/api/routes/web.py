import threading
import time
from typing import Any, Dict, Optional

from fastapi import APIRouter, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response

from ...core.config import (
    COMMENT_ANALYSIS_GROQ_API_KEY,
    COMMENT_ANALYSIS_MAX_COMMENTS_PER_RUN,
    COMMENT_ANALYSIS_MODELS,
)
from ...repositories.session_repository import (
    SESSIONS,
    SESSIONS_LOCK,
    add_message,
    get_or_create_session,
    pop_messages,
    set_session_cookie,
    set_session_timestamp,
)
from ...services.service_registry import (
    comment_analyzer,
    comment_repository,
    report_service,
    youtube_comments_service,
)
from ...workers.analysis_workers import run_analysis_worker, sync_comments_worker

router = APIRouter()


def _redirect_to_index(request: Request, session_id: str) -> RedirectResponse:
    base_path = request.scope.get("root_path", "").rstrip("/")
    target_url = f"{base_path}/" if base_path else "/"
    response = RedirectResponse(url=target_url, status_code=303)
    set_session_cookie(response, session_id)
    return response


def _status_payload(session) -> Dict[str, Any]:
    return {
        "selected_video_id": session.selected_video_id,
        "selected_analysis_model": session.selected_analysis_model,
        "selected_reply_model": session.selected_reply_model,
        "sync_status": session.sync_status,
        "sync_status_text": session.sync_status_text,
        "sync_started_at": session.sync_started_at,
        "sync_duration_seconds": session.sync_duration_seconds,
        "sync_processed_comments": session.sync_processed_comments,
        "sync_saved_comments": session.sync_saved_comments,
        "analysis_status": session.analysis_status,
        "analysis_status_text": session.analysis_status_text,
        "analysis_started_at": session.analysis_started_at,
        "analysis_duration_seconds": session.analysis_duration_seconds,
        "analysis_model_used": session.analysis_model_used,
        "analysis_summary": session.analysis_summary,
        "reply_generation_status": session.reply_generation_status,
        "reply_generation_status_text": session.reply_generation_status_text,
        "reply_model_used": session.reply_model_used,
    }


def _safe_max_comments(value: Optional[int]) -> int:
    if value is None:
        return COMMENT_ANALYSIS_MAX_COMMENTS_PER_RUN
    return max(1, min(int(value), COMMENT_ANALYSIS_MAX_COMMENTS_PER_RUN))


def _resolve_video_id(requested_video_id: str, session) -> str:
    target_video_id = (requested_video_id or session.selected_video_id).strip()
    if not target_video_id:
        raise HTTPException(status_code=400, detail="No video selected.")
    return target_video_id


@router.get("/", response_class=HTMLResponse, name="comment_analysis_index")
async def index(request: Request):
    session_id, session = get_or_create_session(request)
    base_path = request.scope.get("root_path", "").rstrip("/")
    if not session.selected_analysis_model and COMMENT_ANALYSIS_MODELS:
        session.selected_analysis_model = COMMENT_ANALYSIS_MODELS[0]
    if not session.selected_reply_model and COMMENT_ANALYSIS_MODELS:
        session.selected_reply_model = COMMENT_ANALYSIS_MODELS[0]
    messages = pop_messages(session)
    synced_videos = comment_repository.list_synced_videos()

    analysis_rows_preview = []
    insights = {}
    reply_suggestions = []
    if session.selected_video_id:
        analysis_rows_preview = comment_repository.list_analysis(session.selected_video_id, limit=20)
        insights = comment_repository.get_insights(session.selected_video_id, limit=2000)
        reply_suggestions = comment_repository.list_reply_suggestions(session.selected_video_id, limit=30)

    context = {
        "request": request,
        "base_path": base_path,
        "messages": messages,
        "session": session,
        "synced_videos": synced_videos,
        "analysis_rows_preview": analysis_rows_preview,
        "insights": insights,
        "reply_suggestions": reply_suggestions,
        "max_comments_cap": COMMENT_ANALYSIS_MAX_COMMENTS_PER_RUN,
        "analysis_models": COMMENT_ANALYSIS_MODELS,
        "groq_key_present": bool(COMMENT_ANALYSIS_GROQ_API_KEY),
        "reply_tone_options": [
            "friendly_professional",
            "warm",
            "direct",
        ],
    }
    response = request.app.state.templates.TemplateResponse(
        request,
        "comment_analysis.html",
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


@router.get("/insights")
async def insights(request: Request, video_id: str = ""):
    session_id, session = get_or_create_session(request)
    target_video_id = _resolve_video_id(video_id, session)
    payload = comment_repository.get_insights(target_video_id, limit=5000)
    response = JSONResponse(payload)
    set_session_cookie(response, session_id)
    return response


@router.get("/comments")
async def comments(
    request: Request,
    video_id: str = "",
    limit: int = 100,
    include_replies: bool = True,
    sentiment: str = "",
    intent: str = "",
    theme: str = "",
    min_priority: float = 0.0,
    search: str = "",
):
    session_id, session = get_or_create_session(request)
    target_video_id = _resolve_video_id(video_id, session)
    safe_limit = _safe_max_comments(limit)

    rows = comment_repository.list_analysis(
        target_video_id,
        limit=COMMENT_ANALYSIS_MAX_COMMENTS_PER_RUN,
    )
    normalized_sentiment = sentiment.strip().lower()
    normalized_intent = intent.strip().lower()
    normalized_theme = theme.strip().lower()
    normalized_search = search.strip().lower()
    safe_min_priority = max(0.0, min(float(min_priority), 1.0))

    filtered_rows = []
    for row in rows:
        if not include_replies and bool(row.get("is_reply")):
            continue
        row_sentiment = str(row.get("sentiment_label") or "").lower()
        row_intent = str(row.get("intent_label") or "").lower()
        row_theme = str(row.get("theme_label") or "").lower()
        row_text = str(row.get("text_original") or "")
        row_priority = float(row.get("priority_score") or 0)

        if normalized_sentiment and row_sentiment != normalized_sentiment:
            continue
        if normalized_intent and row_intent != normalized_intent:
            continue
        if normalized_theme and row_theme != normalized_theme:
            continue
        if row_priority < safe_min_priority:
            continue
        if normalized_search and normalized_search not in row_text.lower():
            continue
        filtered_rows.append(row)
        if len(filtered_rows) >= safe_limit:
            break

    response = JSONResponse(
        {
            "video_id": target_video_id,
            "count": len(filtered_rows),
            "items": filtered_rows,
        }
    )
    set_session_cookie(response, session_id)
    return response


@router.get("/themes")
async def themes(request: Request, video_id: str = "", limit: int = 5):
    session_id, session = get_or_create_session(request)
    target_video_id = _resolve_video_id(video_id, session)
    payload = comment_repository.get_insights(target_video_id, limit=COMMENT_ANALYSIS_MAX_COMMENTS_PER_RUN)
    response = JSONResponse(
        {
            "video_id": target_video_id,
            "count": min(max(1, int(limit)), COMMENT_ANALYSIS_MAX_COMMENTS_PER_RUN),
            "items": payload.get("top_themes", [])[: max(1, int(limit))],
        }
    )
    set_session_cookie(response, session_id)
    return response


@router.get("/questions")
async def questions(request: Request, video_id: str = "", limit: int = 5):
    session_id, session = get_or_create_session(request)
    target_video_id = _resolve_video_id(video_id, session)
    payload = comment_repository.get_insights(target_video_id, limit=COMMENT_ANALYSIS_MAX_COMMENTS_PER_RUN)
    safe_limit = min(max(1, int(limit)), COMMENT_ANALYSIS_MAX_COMMENTS_PER_RUN)
    response = JSONResponse(
        {
            "video_id": target_video_id,
            "count": safe_limit,
            "items": payload.get("top_questions", [])[:safe_limit],
        }
    )
    set_session_cookie(response, session_id)
    return response


@router.get("/requests")
async def requests(request: Request, video_id: str = "", limit: int = 5):
    session_id, session = get_or_create_session(request)
    target_video_id = _resolve_video_id(video_id, session)
    payload = comment_repository.get_insights(target_video_id, limit=COMMENT_ANALYSIS_MAX_COMMENTS_PER_RUN)
    safe_limit = min(max(1, int(limit)), COMMENT_ANALYSIS_MAX_COMMENTS_PER_RUN)
    response = JSONResponse(
        {
            "video_id": target_video_id,
            "count": safe_limit,
            "items": payload.get("top_requests", [])[:safe_limit],
        }
    )
    set_session_cookie(response, session_id)
    return response


@router.get("/priority-comments")
async def priority_comments(request: Request, video_id: str = "", limit: int = 10):
    session_id, session = get_or_create_session(request)
    target_video_id = _resolve_video_id(video_id, session)
    payload = comment_repository.get_insights(target_video_id, limit=COMMENT_ANALYSIS_MAX_COMMENTS_PER_RUN)
    safe_limit = min(max(1, int(limit)), COMMENT_ANALYSIS_MAX_COMMENTS_PER_RUN)
    response = JSONResponse(
        {
            "video_id": target_video_id,
            "count": safe_limit,
            "items": payload.get("priority_comments", [])[:safe_limit],
        }
    )
    set_session_cookie(response, session_id)
    return response


@router.get("/reply-suggestions")
async def reply_suggestions(
    request: Request,
    video_id: str = "",
    status: str = "",
    limit: int = 30,
):
    session_id, session = get_or_create_session(request)
    target_video_id = _resolve_video_id(video_id, session)
    rows = comment_repository.list_reply_suggestions(
        video_id=target_video_id,
        status=status,
        limit=min(max(1, int(limit)), 200),
    )
    response = JSONResponse(
        {
            "video_id": target_video_id,
            "count": len(rows),
            "items": rows,
        }
    )
    set_session_cookie(response, session_id)
    return response


@router.post("/authenticate-youtube")
async def authenticate_youtube(request: Request):
    session_id, session = get_or_create_session(request)
    ok, message = youtube_comments_service.authenticate()
    session.youtube_authenticated = ok
    add_message(session, "success" if ok else "error", message)
    set_session_timestamp(session)
    return _redirect_to_index(request, session_id)


@router.post("/refresh-videos")
async def refresh_videos(request: Request):
    session_id, session = get_or_create_session(request)
    if not session.youtube_authenticated:
        add_message(session, "warning", "Authenticate with YouTube first.")
        return _redirect_to_index(request, session_id)

    videos, message = youtube_comments_service.list_channel_videos(limit=50)
    if videos:
        session.available_videos = videos
        known_ids = {video["video_id"] for video in videos}
        if session.selected_video_id not in known_ids:
            session.selected_video_id = videos[0]["video_id"]
        add_message(session, "success", message)
    else:
        add_message(session, "error", message or "No videos found.")
    set_session_timestamp(session)
    return _redirect_to_index(request, session_id)


@router.post("/sync-comments")
async def sync_comments(
    request: Request,
    video_id: str = Form(""),
    max_comments: int = Form(COMMENT_ANALYSIS_MAX_COMMENTS_PER_RUN),
    include_replies: Optional[str] = Form("on"),
):
    session_id, session = get_or_create_session(request)
    selected_video_id = (video_id or session.selected_video_id).strip()
    if not selected_video_id:
        add_message(session, "warning", "Select a video before syncing comments.")
        return _redirect_to_index(request, session_id)
    if session.sync_status == "running":
        add_message(session, "info", "Comment sync is already running.")
        return _redirect_to_index(request, session_id)

    safe_max = _safe_max_comments(max_comments)
    include_reply_rows = bool(include_replies)
    session.selected_video_id = selected_video_id
    session.max_comments = safe_max
    session.include_replies = include_reply_rows
    session.sync_status = "running"
    session.sync_status_text = "Syncing comments from YouTube..."
    session.sync_started_at = time.time()
    session.sync_duration_seconds = None
    session.sync_processed_comments = 0
    session.sync_saved_comments = 0
    set_session_timestamp(session)

    worker = threading.Thread(
        target=sync_comments_worker,
        args=(session_id, selected_video_id, safe_max, include_reply_rows),
        daemon=True,
    )
    worker.start()
    add_message(session, "info", "Comment sync started in background.")
    return _redirect_to_index(request, session_id)


@router.post("/run-analysis")
async def run_analysis(
    request: Request,
    video_id: str = Form(""),
    analysis_model: str = Form(""),
):
    session_id, session = get_or_create_session(request)
    selected_video_id = (video_id or session.selected_video_id).strip()
    chosen_model = (analysis_model or "").strip() or session.selected_analysis_model
    if not selected_video_id:
        add_message(session, "warning", "Select a video before running analysis.")
        return _redirect_to_index(request, session_id)
    if not chosen_model:
        add_message(session, "warning", "Select an analysis model before running analysis.")
        return _redirect_to_index(request, session_id)
    if chosen_model not in COMMENT_ANALYSIS_MODELS:
        add_message(session, "error", f"Selected analysis model is not supported: {chosen_model}")
        return _redirect_to_index(request, session_id)
    if session.analysis_status == "running":
        add_message(session, "info", "Analysis is already running.")
        return _redirect_to_index(request, session_id)
    comment_count = comment_repository.count_comments(
        selected_video_id,
        include_replies=session.include_replies,
    )
    if comment_count <= 0:
        add_message(session, "warning", "No synced comments found. Run sync first.")
        return _redirect_to_index(request, session_id)

    session.selected_video_id = selected_video_id
    session.selected_analysis_model = chosen_model
    session.analysis_status = "running"
    session.analysis_status_text = f"Analyzing comments with {chosen_model}..."
    session.analysis_started_at = time.time()
    session.analysis_duration_seconds = None
    session.analysis_model_used = ""
    session.analysis_summary = {}
    set_session_timestamp(session)

    worker = threading.Thread(
        target=run_analysis_worker,
        args=(
            session_id,
            selected_video_id,
            session.include_replies,
            session.max_comments,
            chosen_model,
        ),
        daemon=True,
    )
    worker.start()
    add_message(session, "info", f"Comment analysis started with model: {chosen_model}")
    return _redirect_to_index(request, session_id)


@router.post("/generate-replies")
async def generate_replies(
    request: Request,
    video_id: str = Form(""),
    reply_model: str = Form(""),
    tone_profile: str = Form("friendly_professional"),
    max_suggestions: int = Form(10),
):
    session_id, session = get_or_create_session(request)
    selected_video_id = (video_id or session.selected_video_id).strip()
    chosen_model = (reply_model or "").strip() or session.selected_reply_model
    if not selected_video_id:
        add_message(session, "warning", "Select a video before generating reply suggestions.")
        return _redirect_to_index(request, session_id)
    if chosen_model not in COMMENT_ANALYSIS_MODELS:
        add_message(session, "error", f"Selected reply model is not supported: {chosen_model}")
        return _redirect_to_index(request, session_id)

    session.selected_video_id = selected_video_id
    session.selected_reply_model = chosen_model
    session.selected_reply_tone = (tone_profile or "friendly_professional").strip() or "friendly_professional"
    session.reply_generation_status = "running"
    session.reply_generation_status_text = "Generating reply suggestions..."
    session.reply_model_used = ""
    set_session_timestamp(session)

    analysis_rows = comment_repository.list_analysis(selected_video_id, limit=COMMENT_ANALYSIS_MAX_COMMENTS_PER_RUN)
    if not analysis_rows:
        session.reply_generation_status = "error"
        session.reply_generation_status_text = "No analyzed comments found. Run analysis first."
        add_message(session, "warning", session.reply_generation_status_text)
        set_session_timestamp(session)
        return _redirect_to_index(request, session_id)

    try:
        suggestions, model_used, warnings = comment_analyzer.generate_reply_suggestions(
            analysis_rows=analysis_rows,
            selected_model=chosen_model,
            tone_profile=session.selected_reply_tone,
            max_suggestions=max_suggestions,
        )
        if not suggestions:
            session.reply_generation_status = "error"
            session.reply_generation_status_text = "No reply suggestions generated."
            add_message(session, "warning", session.reply_generation_status_text)
        else:
            saved_count = comment_repository.upsert_reply_suggestions(suggestions)
            session.reply_generation_status = "completed"
            session.reply_generation_status_text = (
                f"Generated {saved_count} reply suggestions using {model_used}."
            )
            session.reply_model_used = model_used
            add_message(session, "success", session.reply_generation_status_text)
        for warning in warnings[:3]:
            add_message(session, "warning", warning)
        set_session_timestamp(session)
    except Exception as exc:
        session.reply_generation_status = "error"
        session.reply_generation_status_text = f"Reply suggestion generation failed: {exc}"
        add_message(session, "error", session.reply_generation_status_text)
        set_session_timestamp(session)
    return _redirect_to_index(request, session_id)


@router.post("/mark-reply-status")
async def mark_reply_status(
    request: Request,
    comment_id: str = Form(""),
    status: str = Form("reviewed"),
):
    session_id, session = get_or_create_session(request)
    clean_comment_id = (comment_id or "").strip()
    clean_status = (status or "").strip().lower()
    if not clean_comment_id:
        add_message(session, "warning", "Missing comment id for reply status update.")
        return _redirect_to_index(request, session_id)
    if clean_status not in {"pending", "reviewed", "replied", "failed"}:
        add_message(session, "error", f"Unsupported reply status: {clean_status}")
        return _redirect_to_index(request, session_id)
    ok = comment_repository.update_reply_status(clean_comment_id, clean_status)
    if ok:
        add_message(session, "success", f"Reply status updated to '{clean_status}'.")
    else:
        add_message(session, "warning", "Reply suggestion not found.")
    set_session_timestamp(session)
    return _redirect_to_index(request, session_id)


@router.post("/post-reply")
async def post_reply(
    request: Request,
    comment_id: str = Form(""),
    reply_text: str = Form(""),
):
    session_id, session = get_or_create_session(request)
    clean_comment_id = (comment_id or "").strip()
    if not clean_comment_id:
        add_message(session, "warning", "Missing comment id for posting reply.")
        return _redirect_to_index(request, session_id)
    if not session.youtube_authenticated:
        add_message(session, "warning", "Authenticate with YouTube before posting replies.")
        return _redirect_to_index(request, session_id)

    suggestion = comment_repository.get_reply_suggestion(clean_comment_id)
    comment = comment_repository.get_comment(clean_comment_id)
    if not comment:
        add_message(session, "error", "Original comment not found.")
        return _redirect_to_index(request, session_id)

    content = (reply_text or "").strip()
    if not content and suggestion:
        content = str(suggestion.get("suggested_reply_text") or "").strip()
    if not content:
        add_message(session, "warning", "Reply text is empty.")
        return _redirect_to_index(request, session_id)

    parent_comment_id = str(comment.get("parent_comment_id") or "").strip() if bool(comment.get("is_reply")) else ""
    if not parent_comment_id:
        parent_comment_id = str(comment.get("comment_id") or "").strip()
    reply_id, message = youtube_comments_service.post_reply(parent_comment_id, content)
    if reply_id:
        comment_repository.mark_reply_posted(clean_comment_id, reply_id, posted_at=time.time())
        add_message(session, "success", f"Reply posted successfully. reply_id={reply_id}")
    else:
        comment_repository.mark_reply_failed(clean_comment_id, message)
        add_message(session, "error", message)
    set_session_timestamp(session)
    return _redirect_to_index(request, session_id)


@router.get("/export.csv")
async def export_csv(request: Request, video_id: str = ""):
    session_id, session = get_or_create_session(request)
    target_video_id = _resolve_video_id(video_id, session)
    rows = comment_repository.list_analysis(target_video_id, limit=COMMENT_ANALYSIS_MAX_COMMENTS_PER_RUN)
    content = report_service.to_csv(rows)
    response = Response(
        content=content,
        media_type="text/csv",
        headers={
            "Content-Disposition": f'attachment; filename="comment_analysis_{target_video_id}.csv"',
        },
    )
    set_session_cookie(response, session_id)
    return response


@router.get("/export.json")
async def export_json(request: Request, video_id: str = ""):
    session_id, session = get_or_create_session(request)
    target_video_id = _resolve_video_id(video_id, session)
    rows = comment_repository.list_analysis(target_video_id, limit=COMMENT_ANALYSIS_MAX_COMMENTS_PER_RUN)
    payload = {
        "video_id": target_video_id,
        "generated_at": time.time(),
        "insights": comment_repository.get_insights(target_video_id, limit=COMMENT_ANALYSIS_MAX_COMMENTS_PER_RUN),
        "rows": rows,
    }
    response = Response(
        content=report_service.to_json(payload),
        media_type="application/json",
        headers={
            "Content-Disposition": f'attachment; filename="comment_analysis_{target_video_id}.json"',
        },
    )
    set_session_cookie(response, session_id)
    return response


@router.post("/reset-session")
async def reset_session(request: Request):
    session_id, session = get_or_create_session(request)
    with SESSIONS_LOCK:
        SESSIONS[session_id] = type(session)()
    response = _redirect_to_index(request, session_id)
    return response
