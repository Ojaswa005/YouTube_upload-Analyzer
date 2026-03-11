from fastapi import FastAPI

FEATURE_NAME = "comment_analysis"
FEATURE_TITLE = "Comment Analysis"
FEATURE_DESCRIPTION = "Analyze video comments to understand audience sentiment, requests, and priorities."
FEATURE_MOUNT_PATH = "/features/comment-analysis"


def get_feature_manifest() -> dict[str, str]:
    return {
        "name": FEATURE_NAME,
        "title": FEATURE_TITLE,
        "description": FEATURE_DESCRIPTION,
        "mount_path": FEATURE_MOUNT_PATH,
        "entry_path": f"{FEATURE_MOUNT_PATH}/",
    }


def build_feature_app() -> FastAPI:
    from yt_comment_analysis.main import create_app as create_comment_analysis_app

    return create_comment_analysis_app()
