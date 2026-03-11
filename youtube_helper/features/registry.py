from fastapi import FastAPI

from .comment_analysis import (
    build_feature_app as build_comment_analysis_feature_app,
    get_feature_manifest as get_comment_analysis_feature_manifest,
)
from .uploader import build_feature_app as build_uploader_feature_app
from .uploader import get_feature_manifest as get_uploader_feature_manifest


def get_feature_manifests() -> list[dict[str, str]]:
    return [
        get_uploader_feature_manifest(),
        get_comment_analysis_feature_manifest(),
    ]


def get_feature_mounts() -> list[dict[str, str | FastAPI]]:
    return [
        {
            "name": "youtube_uploader",
            "mount_path": "/features/uploader",
            "app": build_uploader_feature_app(),
        },
        {
            "name": "comment_analysis",
            "mount_path": "/features/comment-analysis",
            "app": build_comment_analysis_feature_app(),
        },
    ]
