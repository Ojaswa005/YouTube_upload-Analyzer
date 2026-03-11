import os
from pathlib import Path
from typing import List

APP_DIR = Path(__file__).resolve().parent.parent.parent
TEMPLATES_DIR = APP_DIR / "templates"
UPLOAD_DIR = APP_DIR / "tmp_uploads"
LOG_FILE = APP_DIR / "app_logs.txt"
LEGACY_LOG_FILE = APP_DIR / "app_log.txt"
SESSION_COOKIE = "yt_uploader_session"
SESSION_MAX_AGE_SECONDS = 60 * 60 * 8
THUMBNAIL_MAX_BYTES = 2 * 1024 * 1024
ALLOWED_THUMBNAIL_SUFFIXES = {".jpg", ".jpeg", ".png", ".webp"}
THUMBNAIL_POLLINATIONS_BASE_URL = "https://image.pollinations.ai/prompt"
THUMBNAIL_HF_MODEL_URL_DEFAULT = (
    "https://api-inference.huggingface.co/models/black-forest-labs/FLUX.1-schnell"
)
OPENROUTER_BASE_URL = "https://openrouter.ai/api/v1"
GROQ_BASE_URL_DEFAULT = "https://api.groq.com/openai/v1"
SCOPES = ["https://www.googleapis.com/auth/youtube.upload"]
YOUTUBE_CREDENTIALS_FILE = APP_DIR / "youtube_credentials.pickle"

UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
TEMPLATES_DIR.mkdir(parents=True, exist_ok=True)


def load_local_env() -> None:
    env_candidates = [APP_DIR / ".env", APP_DIR / ".env.example"]
    for env_path in env_candidates:
        if not env_path.exists():
            continue
        try:
            with env_path.open("r", encoding="utf-8") as env_file:
                for raw_line in env_file:
                    line = raw_line.strip()
                    if not line or line.startswith("#") or "=" not in line:
                        continue
                    key, value = line.split("=", 1)
                    key = key.strip()
                    value = value.strip().strip("'").strip('"')
                    if key and key not in os.environ:
                        os.environ[key] = value
        except Exception:
            pass


def resolve_client_secrets_file() -> Path:
    configured = os.getenv("CLIENT_SECRETS_FILE")
    candidates: List[Path] = []
    if configured:
        configured_path = Path(configured)
        candidates.append(configured_path if configured_path.is_absolute() else APP_DIR / configured_path)
    candidates.extend([APP_DIR / "client_secrets.json", APP_DIR / "client_secrets_json.example"])

    for candidate in candidates:
        if candidate.exists():
            return candidate

    if configured:
        configured_path = Path(configured)
        return configured_path if configured_path.is_absolute() else APP_DIR / configured_path
    return APP_DIR / "client_secrets.json"


def resolve_openrouter_models() -> List[str]:
    configured = os.getenv("OPENROUTER_METADATA_MODELS", "").strip()
    if configured:
        models = [m.strip() for m in configured.split(",") if m.strip()]
        if models:
            return models
    return [
        "meta-llama/llama-3.3-70b-instruct:free",
        "meta-llama/llama-3.2-3b-instruct:free",
        "mistralai/mistral-small-3.1-24b-instruct:free",
        "openai/gpt-oss-20b:free",
        "nvidia/nemotron-3-nano-30b-a3b:free",
        "google/gemma-3n-e4b-it:free",
        "qwen/qwen3-next-80b-a3b-instruct:free",
        "stepfun/step-3.5-flash:free",
        "arcee-ai/trinity-mini:free",
        "deepseek/deepseek-r1-0528:free",
    ]


load_local_env()
OPENROUTER_API_KEY = os.getenv("OPENROUTER_API_KEY") or os.getenv("OPENAI_API_KEY")
GROQ_BASE_URL = os.getenv("GROQ_BASE_URL", GROQ_BASE_URL_DEFAULT)
GROQ_API_KEY = os.getenv("GROQ_API_KEY")
HF_TOKEN = os.getenv("HF_TOKEN") or os.getenv("HUGGINGFACE_API_TOKEN")
THUMBNAIL_HF_MODEL_URL = os.getenv("THUMBNAIL_HF_MODEL_URL", THUMBNAIL_HF_MODEL_URL_DEFAULT)
GROQ_WHISPER_MODEL = os.getenv("GROQ_WHISPER_MODEL", "whisper-large-v3-turbo")
CLIENT_SECRETS_FILE = resolve_client_secrets_file()
OPENROUTER_METADATA_MODELS = resolve_openrouter_models()
