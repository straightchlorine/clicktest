"""Session management endpoints."""

import asyncio
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.displays import display_pool
from app.agents.registry import runner_registry
from app.auth import require_api_key
from app.config import settings
from app.database import get_session
from app.schemas.message import MessageResponse
from app.schemas.session import SessionCreate, SessionResponse, SessionUpdate
from app.services.session import SessionService

router = APIRouter()


def _validate_session_id(session_id: str) -> None:
    """Reject anything that is not a well-formed UUID before touching disk."""
    try:
        UUID(session_id)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid session id")


@router.post(
    "",
    response_model=SessionResponse,
    status_code=201,
    dependencies=[Depends(require_api_key)],
)
async def create_session(
    data: SessionCreate,
    db: AsyncSession = Depends(get_session),
) -> SessionResponse:
    service = SessionService(db)
    session = await service.create_session(data)
    return SessionResponse.model_validate(session)


@router.get("", response_model=dict, dependencies=[Depends(require_api_key)])
async def list_sessions(
    skip: int = Query(0, ge=0),
    limit: int = Query(100, ge=1, le=1000),
    status: str | None = Query(None),
    db: AsyncSession = Depends(get_session),
) -> dict[str, list[SessionResponse] | int]:
    service = SessionService(db)
    sessions, total = await service.list_sessions(skip=skip, limit=limit, status=status)
    return {
        "items": [SessionResponse.model_validate(s) for s in sessions],
        "total": total,
        "skip": skip,
        "limit": limit,
    }


@router.get(
    "/{session_id}", response_model=SessionResponse, dependencies=[Depends(require_api_key)]
)
async def retrieve_session(
    session_id: str,
    db: AsyncSession = Depends(get_session),
) -> SessionResponse:
    service = SessionService(db)
    session = await service.get_session(session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")
    return SessionResponse.model_validate(session)


@router.patch(
    "/{session_id}", response_model=SessionResponse, dependencies=[Depends(require_api_key)]
)
async def update_session(
    session_id: str,
    data: SessionUpdate,
    db: AsyncSession = Depends(get_session),
) -> SessionResponse:
    service = SessionService(db)
    session = await service.update_session(session_id, data)
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")
    return SessionResponse.model_validate(session)


@router.delete(
    "/{session_id}",
    status_code=204,
    dependencies=[Depends(require_api_key)],
)
async def delete_session(
    session_id: str,
    db: AsyncSession = Depends(get_session),
) -> None:
    service = SessionService(db)
    success = await service.delete_session(session_id)
    if not success:
        raise HTTPException(status_code=404, detail="Session not found")

    runner = runner_registry.get(session_id)
    if runner is not None:
        runner.cancel()
    await asyncio.to_thread(display_pool.release, session_id)


@router.get(
    "/{session_id}/messages",
    response_model=list[MessageResponse],
    dependencies=[Depends(require_api_key)],
)
async def get_session_messages(
    session_id: str,
    skip: int = Query(0, ge=0),
    limit: int = Query(100, ge=1, le=1000),
    db: AsyncSession = Depends(get_session),
) -> list[MessageResponse]:
    from sqlalchemy import select
    from sqlalchemy.orm import selectinload

    from app.models.message import Message
    from app.models.session import Session

    stmt = (
        select(Session)
        .where(Session.id == session_id)
        .options(selectinload(Session.messages).selectinload(Message.tool_calls))
    )
    result = await db.execute(stmt)
    session = result.scalar_one_or_none()

    if not session:
        return []

    messages = session.messages[skip : skip + limit]

    # Convert to response objects while in session context to avoid lazy loading issues
    return [MessageResponse.model_validate(m) for m in messages]


@router.get("/{session_id}/vnc", dependencies=[Depends(require_api_key)])
async def get_vnc_connection(
    session_id: str,
    db: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    _validate_session_id(session_id)

    session_service = SessionService(db)
    session = await session_service.get_session(session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")

    display = display_pool.get(session_id)
    if display is None:
        return {"session_id": session_id, "display": None, "vnc_url": None}
    return {
        "session_id": session_id,
        "display": display.num,
        "vnc_url": (
            f"http://{settings.novnc_host}:{settings.novnc_port}/desktop.html?token=d{display.num}"
        ),
    }
