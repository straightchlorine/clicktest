"""Session management endpoints."""

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_session
from app.schemas.message import MessageResponse
from app.schemas.session import SessionCreate, SessionResponse, SessionUpdate
from app.services.session import SessionService

router = APIRouter()


@router.post("", response_model=SessionResponse, status_code=201)
async def create_session(
    data: SessionCreate,
    db: AsyncSession = Depends(get_session),
) -> SessionResponse:
    """Create a new chat session."""
    service = SessionService(db)
    session = await service.create_session(data)
    return SessionResponse.model_validate(session)


@router.get("", response_model=dict)
async def list_sessions(
    skip: int = Query(0, ge=0),
    limit: int = Query(100, ge=1, le=1000),
    status: str | None = Query(None),
    db: AsyncSession = Depends(get_session),
) -> dict[str, list[SessionResponse] | int]:
    """List all sessions with pagination."""
    service = SessionService(db)
    sessions, total = await service.list_sessions(skip=skip, limit=limit, status=status)
    return {
        "items": [SessionResponse.model_validate(s) for s in sessions],
        "total": total,
        "skip": skip,
        "limit": limit,
    }


@router.get("/{session_id}", response_model=SessionResponse)
async def retrieve_session(
    session_id: str,
    db: AsyncSession = Depends(get_session),
) -> SessionResponse:
    """Get session details."""
    service = SessionService(db)
    session = await service.get_session(session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")
    return SessionResponse.model_validate(session)


@router.patch("/{session_id}", response_model=SessionResponse)
async def update_session(
    session_id: str,
    data: SessionUpdate,
    db: AsyncSession = Depends(get_session),
) -> SessionResponse:
    """Update session details."""
    service = SessionService(db)
    session = await service.update_session(session_id, data)
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")
    return SessionResponse.model_validate(session)


@router.delete("/{session_id}", status_code=204)
async def delete_session(
    session_id: str,
    db: AsyncSession = Depends(get_session),
) -> None:
    """Delete a session."""
    service = SessionService(db)
    success = await service.delete_session(session_id)
    if not success:
        raise HTTPException(status_code=404, detail="Session not found")


@router.get("/{session_id}/messages", response_model=list[MessageResponse])
async def get_session_messages(
    session_id: str,
    skip: int = Query(0, ge=0),
    limit: int = Query(100, ge=1, le=1000),
    db: AsyncSession = Depends(get_session),
) -> list[MessageResponse]:
    """Get chat history for a session."""
    from sqlalchemy import select
    from sqlalchemy.orm import selectinload

    from app.models.message import Message
    from app.models.session import Session

    # Fetch session (eagerly loaded)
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

    # Convert to response objects while still in session context
    # this helps avoiding lazy loading issues with concurrent requests
    response_messages = [MessageResponse.model_validate(m) for m in messages]

    return response_messages
