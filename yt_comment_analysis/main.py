from fastapi import FastAPI
from fastapi.templating import Jinja2Templates

from .api.router import api_router
from .core.config import TEMPLATES_DIR


def create_app() -> FastAPI:
    application = FastAPI(title="YouTube Comment Analysis", version="1.0.0")
    application.state.templates = Jinja2Templates(directory=str(TEMPLATES_DIR))
    application.include_router(api_router)
    return application


app = create_app()

