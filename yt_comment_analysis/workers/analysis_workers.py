import time

from ..core.logging import logger
from ..repositories.session_repository import SESSIONS, SESSIONS_LOCK, add_message, set_session_timestamp
from ..services.service_registry import comment_analyzer, comment_repository, youtube_comments_service


def sync_comments_worker(
    session_id: str,
    video_id: str,
    max_comments: int,
    include_replies: bool,
) -> None:
    started_at = time.time()
    try:
        comments, message = youtube_comments_service.fetch_comments(
            video_id=video_id,
            max_comments=max_comments,
            include_replies=include_replies,
        )
        if not comments:
            with SESSIONS_LOCK:
                session = SESSIONS.get(session_id)
                if not session:
                    return
                session.sync_status = "error"
                session.sync_duration_seconds = round(time.time() - started_at, 2)
                session.sync_status_text = message or "No comments fetched."
                add_message(session, "error", session.sync_status_text)
                set_session_timestamp(session)
            return

        saved_count = comment_repository.upsert_comments(comments)
        with SESSIONS_LOCK:
            session = SESSIONS.get(session_id)
            if not session:
                return
            if session.selected_video_id != video_id:
                logger.info("Discarding stale sync result for video_id=%s", video_id)
                return
            session.sync_status = "completed"
            session.sync_duration_seconds = round(time.time() - started_at, 2)
            session.sync_processed_comments = len(comments)
            session.sync_saved_comments = saved_count
            session.sync_status_text = (
                f"Sync complete. fetched={len(comments)} saved={saved_count} in {session.sync_duration_seconds}s."
            )
            add_message(session, "success", session.sync_status_text)
            set_session_timestamp(session)
    except Exception as exc:
        logger.exception("Comment sync worker failed for video_id=%s", video_id)
        with SESSIONS_LOCK:
            session = SESSIONS.get(session_id)
            if session:
                if session.selected_video_id != video_id:
                    return
                session.sync_status = "error"
                session.sync_duration_seconds = round(time.time() - started_at, 2)
                session.sync_status_text = f"Sync failed: {exc}"
                add_message(session, "error", session.sync_status_text)
                set_session_timestamp(session)


def run_analysis_worker(
    session_id: str,
    video_id: str,
    include_replies: bool,
    max_comments: int,
    selected_model: str = "",
) -> None:
    started_at = time.time()
    try:
        comments = comment_repository.list_comments(
            video_id=video_id,
            limit=max_comments,
            include_replies=include_replies,
        )
        if not comments:
            with SESSIONS_LOCK:
                session = SESSIONS.get(session_id)
                if not session:
                    return
                session.analysis_status = "error"
                session.analysis_duration_seconds = round(time.time() - started_at, 2)
                session.analysis_status_text = "No comments found. Please sync comments first."
                add_message(session, "warning", session.analysis_status_text)
                set_session_timestamp(session)
            return

        analysis_rows, model_used, warnings = comment_analyzer.analyze_comments_with_model(
            comments=comments,
            selected_model=selected_model,
        )
        comment_repository.replace_analysis(video_id=video_id, analysis_rows=analysis_rows)
        summary = comment_analyzer.build_summary(comments=comments, analyses=analysis_rows)
        insights_payload = comment_repository.get_insights(video_id=video_id, limit=max_comments)
        analysis_rows_view = comment_repository.list_analysis(
            video_id=video_id,
            limit=min(max_comments, 500),
        )
        creator_summary, creator_summary_model_used, creator_summary_warnings = (
            comment_analyzer.generate_creator_summary(
                insights=insights_payload,
                analysis_rows=analysis_rows_view,
                selected_model=selected_model,
            )
        )
        comment_repository.upsert_video_summary(
            video_id=video_id,
            creator_summary=creator_summary,
            model_used=creator_summary_model_used,
            generated_at=time.time(),
        )

        with SESSIONS_LOCK:
            session = SESSIONS.get(session_id)
            if not session:
                return
            if session.selected_video_id != video_id:
                logger.info("Discarding stale analysis result for video_id=%s", video_id)
                return
            session.analysis_status = "completed"
            session.analysis_duration_seconds = round(time.time() - started_at, 2)
            session.analysis_model_used = model_used
            session.analysis_summary = {
                "total_comments": summary.total_comments,
                "sentiment_counts": summary.sentiment_counts,
                "intent_counts": summary.intent_counts,
                "top_themes": summary.top_themes,
                "top_questions": summary.top_questions,
                "top_requests": summary.top_requests,
                "priority_comments": summary.priority_comments,
                "creator_summary": creator_summary,
                "creator_summary_model_used": creator_summary_model_used,
            }
            session.analysis_status_text = (
                f"Analysis complete for {summary.total_comments} comments using {model_used} "
                f"in {session.analysis_duration_seconds}s."
            )
            add_message(session, "success", session.analysis_status_text)
            for warning in warnings[:3]:
                add_message(session, "warning", warning)
            for warning in creator_summary_warnings[:2]:
                add_message(session, "warning", warning)
            set_session_timestamp(session)
    except Exception as exc:
        logger.exception("Analysis worker failed for video_id=%s", video_id)
        with SESSIONS_LOCK:
            session = SESSIONS.get(session_id)
            if session:
                if session.selected_video_id != video_id:
                    return
                session.analysis_status = "error"
                session.analysis_duration_seconds = round(time.time() - started_at, 2)
                session.analysis_status_text = f"Analysis failed: {exc}"
                add_message(session, "error", session.analysis_status_text)
                set_session_timestamp(session)
