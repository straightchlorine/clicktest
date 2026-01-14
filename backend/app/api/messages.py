"""Message and agent interaction endpoints."""

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents import AgentService
from app.database import get_session
from app.schemas.message import MessageCreate, MessageResponse
from app.services.session import SessionService

router = APIRouter()


@router.post("/{session_id}/messages", response_model=MessageResponse, status_code=201)
async def send_message(
    session_id: str,
    data: MessageCreate,
    db: AsyncSession = Depends(get_session),
) -> MessageResponse:
    """Send a user message to the agent (non-streaming version)."""
    # Verify session exists
    session_service = SessionService(db)
    session = await session_service.get_session(session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")

    # For now, just persist the message
    # Full agent integration will follow in streaming version
    from uuid import uuid4

    from app.models.message import Message

    user_msg = Message(
        id=str(uuid4()),
        session_id=session_id,
        role="user",
        content=data.content,
        thinking_content=data.thinking_content,
    )
    db.add(user_msg)
    await db.commit()
    await db.refresh(user_msg)

    return MessageResponse.model_validate(user_msg)


@router.post("/{session_id}/messages/stream")
async def stream_agent_response(
    session_id: str,
    data: MessageCreate,
    db: AsyncSession = Depends(get_session),
):
    """Send a message and stream real-time agent response (SSE)."""
    # Verify session exists
    session_service = SessionService(db)
    session = await session_service.get_session(session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")

    # Initialize agent service
    agent_service = AgentService(db)

    async def event_generator():
        """Generate SSE events for agent response."""
        async for event in agent_service.run_agent(
            session_id,
            data.content,
        ):
            yield f"data: {event}\n\n"

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
        },
    )
