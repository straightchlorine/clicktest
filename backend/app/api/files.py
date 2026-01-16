"""File management endpoints."""

from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.database import get_session
from app.services.session import SessionService

router = APIRouter()


@router.get("/{session_id}/files")
async def list_session_files(
    session_id: str,
    db: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    session_service = SessionService(db)
    session = await session_service.get_session(session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")

    files_dir = Path(settings.files_directory)
    session_files_dir = files_dir / session_id

    files = []
    if session_files_dir.exists():
        for file_path in session_files_dir.rglob("*"):
            if file_path.is_file():
                files.append(
                    {
                        "name": file_path.name,
                        "path": str(file_path.relative_to(files_dir)),
                        "size": file_path.stat().st_size,
                        "modified": file_path.stat().st_mtime,
                    }
                )

    return {
        "session_id": session_id,
        "files": files,
        "count": len(files),
    }


@router.get("/{session_id}/vnc")
async def get_vnc_connection(
    session_id: str,
    db: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    session_service = SessionService(db)
    session = await session_service.get_session(session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")

    # All sessions share the same noVNC proxy connection
    return {
        "session_id": session_id,
        "vnc_url": f"http://{settings.novnc_host}:{settings.novnc_port}/vnc.html",
        "vnc_host": settings.vnc_host,
        "vnc_port": settings.vnc_port,
        "novnc_host": settings.novnc_host,
        "novnc_port": settings.novnc_port,
    }
