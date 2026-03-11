from fastapi import FastAPI

from .api.router import api_router
from .features.registry import get_feature_mounts


def create_app() -> FastAPI:
    application = FastAPI(title="YouTube Helper Bot", version="1.0.0")
    application.include_router(api_router)
    for feature in get_feature_mounts():
        application.mount(
            str(feature["mount_path"]),
            feature["app"],  # type: ignore[arg-type]
            name=str(feature["name"]),
        )
    return application


app = create_app()

