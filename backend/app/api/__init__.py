"""API routes."""

from fastapi import APIRouter

from app.api.files import router as files_router
from app.api.messages import router as messages_router
from app.api.sessions import router as sessions_router

# Main API router
api_router = APIRouter(prefix="/api")

# Include all route modules
api_router.include_router(sessions_router, prefix="/sessions", tags=["sessions"])
api_router.include_router(messages_router, prefix="/sessions", tags=["messages"])
api_router.include_router(files_router, prefix="/sessions", tags=["files"])

__all__ = ["api_router"]
