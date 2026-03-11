import atexit
import logging
import os
from typing import Optional

from .config import (
    CLIENT_SECRETS_FILE,
    GROQ_API_KEY,
    GROQ_WHISPER_MODEL,
    LEGACY_LOG_FILE,
    LOG_FILE,
    OPENROUTER_API_KEY,
    OPENROUTER_METADATA_MODELS,
)


def configure_logger() -> logging.Logger:
    logger = logging.getLogger("youtube_uploader")
    if logger.handlers:
        return logger

    logger.setLevel(logging.INFO)
    formatter = logging.Formatter("%(asctime)s | %(levelname)s | %(name)s | %(message)s")

    file_handler = logging.FileHandler(LOG_FILE, encoding="utf-8", delay=True)
    file_handler.setFormatter(formatter)
    logger.addHandler(file_handler)

    legacy_file_handler = logging.FileHandler(LEGACY_LOG_FILE, encoding="utf-8", delay=True)
    legacy_file_handler.setFormatter(formatter)
    logger.addHandler(legacy_file_handler)

    console_handler = logging.StreamHandler()
    console_handler.setFormatter(formatter)
    logger.addHandler(console_handler)

    logger.propagate = False
    return logger


def mask_secret(secret: Optional[str]) -> str:
    if not secret:
        return "missing"
    if len(secret) <= 8:
        return "***"
    return f"{secret[:4]}...{secret[-4:]}"


def log_process_exit() -> None:
    logger.info("FastAPI process exiting. pid=%s", os.getpid())


logger = configure_logger()
logger.info(
    "FastAPI process bootstrap. pid=%s log_file=%s openrouter_key=%s groq_key=%s groq_whisper_model=%s client_secrets=%s metadata_models=%s",
    os.getpid(),
    LOG_FILE,
    mask_secret(OPENROUTER_API_KEY),
    mask_secret(GROQ_API_KEY),
    GROQ_WHISPER_MODEL,
    CLIENT_SECRETS_FILE,
    OPENROUTER_METADATA_MODELS,
)
atexit.register(log_process_exit)
