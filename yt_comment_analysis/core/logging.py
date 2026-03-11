import atexit
import logging
import os
from typing import Optional

from .config import (
    COMMENT_ANALYSIS_DB_FILE,
    COMMENT_ANALYSIS_MAX_COMMENTS_PER_RUN,
    LEGACY_LOG_FILE,
    LOG_FILE,
)


def configure_logger() -> logging.Logger:
    logger = logging.getLogger("yt_comment_analysis")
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
    logger.info("Comment analysis process exiting. pid=%s", os.getpid())


logger = configure_logger()
logger.info(
    "Comment analysis bootstrap. pid=%s db=%s max_comments=%s",
    os.getpid(),
    COMMENT_ANALYSIS_DB_FILE,
    COMMENT_ANALYSIS_MAX_COMMENTS_PER_RUN,
)
atexit.register(log_process_exit)

