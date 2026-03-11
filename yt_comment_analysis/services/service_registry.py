from ..core.config import (
    COMMENT_ANALYSIS_GROQ_API_KEY,
    COMMENT_ANALYSIS_GROQ_BASE_URL,
    COMMENT_ANALYSIS_LLM_BATCH_SIZE,
    COMMENT_ANALYSIS_LLM_MAX_COMMENTS,
    COMMENT_ANALYSIS_MODELS,
)
from ..repositories.comment_repository import CommentRepository
from .comment_analysis_service import CommentAnalysisService
from .report_service import ReportService
from .youtube_comments_service import YouTubeCommentsService

comment_repository = CommentRepository()
comment_analyzer = CommentAnalysisService(
    api_key=COMMENT_ANALYSIS_GROQ_API_KEY,
    base_url=COMMENT_ANALYSIS_GROQ_BASE_URL,
    available_models=COMMENT_ANALYSIS_MODELS,
    llm_batch_size=COMMENT_ANALYSIS_LLM_BATCH_SIZE,
    llm_max_comments=COMMENT_ANALYSIS_LLM_MAX_COMMENTS,
)
report_service = ReportService()
youtube_comments_service = YouTubeCommentsService()
