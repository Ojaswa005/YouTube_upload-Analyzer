from fastapi import FastAPI

FEATURE_NAME = "youtube_uploader"
FEATURE_TITLE = "YouTube Uploader"
FEATURE_DESCRIPTION = "Upload videos, generate metadata, and publish to YouTube."
FEATURE_MOUNT_PATH = "/features/uploader"


def get_feature_manifest() -> dict[str, str]:
    return {
        "name": FEATURE_NAME,
        "title": FEATURE_TITLE,
        "description": FEATURE_DESCRIPTION,
        "mount_path": FEATURE_MOUNT_PATH,
        "entry_path": f"{FEATURE_MOUNT_PATH}/",
    }


def build_feature_app() -> FastAPI:
    from yt_uploader.main import create_app as create_uploader_app

    return create_uploader_app()
