import os
from pathlib import Path

from yt_uploader.core.config import load_local_env, resolve_client_secrets_file

APP_DIR = Path(__file__).resolve().parent.parent.parent
TEMPLATES_DIR = APP_DIR / "templates"
COMMENT_ANALYSIS_DIR = APP_DIR / "tmp_comment_analysis"
COMMENT_ANALYSIS_DB_FILE = COMMENT_ANALYSIS_DIR / "comments.sqlite3"
LOG_FILE = APP_DIR / "app_logs.txt"
LEGACY_LOG_FILE = APP_DIR / "app_log.txt"
SESSION_COOKIE = "yt_comment_analysis_session"
SESSION_MAX_AGE_SECONDS = 60 * 60 * 8
YOUTUBE_COMMENT_SCOPES = [
    "https://www.googleapis.com/auth/youtube.readonly",
    "https://www.googleapis.com/auth/youtube.force-ssl",
]
YOUTUBE_COMMENT_CREDENTIALS_FILE = APP_DIR / "youtube_comment_credentials.pickle"

load_local_env()

COMMENT_ANALYSIS_DIR.mkdir(parents=True, exist_ok=True)
TEMPLATES_DIR.mkdir(parents=True, exist_ok=True)

COMMENT_ANALYSIS_MAX_COMMENTS_PER_RUN = int(
    os.getenv("COMMENT_ANALYSIS_MAX_COMMENTS_PER_RUN", "5000")
)
COMMENT_ANALYSIS_DEFAULT_LOOKBACK_DAYS = int(
    os.getenv("COMMENT_ANALYSIS_DEFAULT_LOOKBACK_DAYS", "30")
)
COMMENT_ANALYSIS_ENABLE_REPLY_DRAFTS = (
    os.getenv("COMMENT_ANALYSIS_ENABLE_REPLY_DRAFTS", "true").strip().lower() in {"1", "true", "yes"}
)
COMMENT_ANALYSIS_SUMMARY_MODEL = os.getenv(
    "COMMENT_ANALYSIS_SUMMARY_MODEL",
    "meta-llama/llama-3.2-3b-instruct:free",
)
COMMENT_ANALYSIS_INTENT_MODEL = os.getenv(
    "COMMENT_ANALYSIS_INTENT_MODEL",
    "meta-llama/llama-3.2-3b-instruct:free",
)
COMMENT_ANALYSIS_LANGUAGE_FALLBACK = os.getenv("COMMENT_ANALYSIS_LANGUAGE_FALLBACK", "en")
DEFAULT_COMMENT_ANALYSIS_GROQ_MODELS = [
    "qwen/qwen3-32b",
    "groq/compound",
    "llama-3.3-70b-versatile",
    "llama-3.1-8b-instant",
    "openai/gpt-oss-120b",
]
_configured_comment_models = (
    os.getenv("COMMENT_ANALYSIS_GROQ_MODELS") or ""
).strip()
if _configured_comment_models:
    COMMENT_ANALYSIS_MODELS = [m.strip() for m in _configured_comment_models.split(",") if m.strip()]
else:
    COMMENT_ANALYSIS_MODELS = list(DEFAULT_COMMENT_ANALYSIS_GROQ_MODELS)
COMMENT_ANALYSIS_GROQ_API_KEY = os.getenv("COMMENT_ANALYSIS_GROQ_API_KEY") or os.getenv("GROQ_API_KEY")
COMMENT_ANALYSIS_GROQ_BASE_URL = os.getenv(
    "COMMENT_ANALYSIS_GROQ_BASE_URL",
    os.getenv("GROQ_BASE_URL", "https://api.groq.com/openai/v1"),
)
COMMENT_ANALYSIS_LLM_BATCH_SIZE = int(os.getenv("COMMENT_ANALYSIS_LLM_BATCH_SIZE", "15"))
COMMENT_ANALYSIS_LLM_MAX_COMMENTS = int(os.getenv("COMMENT_ANALYSIS_LLM_MAX_COMMENTS", "250"))
CLIENT_SECRETS_FILE = resolve_client_secrets_file()
