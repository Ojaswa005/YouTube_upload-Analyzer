from fastapi import APIRouter

from .routes.web import router as web_router

api_router = APIRouter()
api_router.include_router(web_router)

