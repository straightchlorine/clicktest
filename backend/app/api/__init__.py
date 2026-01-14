"""API routes."""

from fastapi import APIRouter

from app.api.sessions import router as sessions_router

# Main API router
api_router = APIRouter(prefix="/api")

# Include all route modules
api_router.include_router(sessions_router, prefix="/sessions", tags=["sessions"])

__all__ = ["api_router"]
