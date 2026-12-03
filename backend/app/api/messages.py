"""Message and agent interaction endpoints."""

import asyncio
import logging

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents import AgentService
from app.agents.registry import runner_registry
from app.auth import require_api_key
from app.database import get_session
from app.models.message import MessageRole
from app.schemas.message import MessageCreate, MessageResponse
from app.services.message import MessageService
from app.services.session import SessionService

logger = logging.getLogger(__name__)
router = APIRouter()


@router.post(
    "/{session_id}/messages",
    response_model=MessageResponse,
    status_code=201,
    dependencies=[Depends(require_api_key)],
)
async def send_message(
    session_id: str,
    data: MessageCreate,
    db: AsyncSession = Depends(get_session),
) -> MessageResponse:
    session_service = SessionService(db)
    session = await session_service.get_session(session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")

    message_service = MessageService(db)
    user_msg = await message_service.create_message(
        session_id=session_id,
        role=MessageRole.USER,
        content=data.content,
        thinking_content=data.thinking_content,
    )

    return MessageResponse.model_validate(user_msg)


@router.post(
    "/{session_id}/messages/stream",
    dependencies=[Depends(require_api_key)],
)
async def stream_agent_response(
    session_id: str,
    data: MessageCreate,
    request: Request,
    db: AsyncSession = Depends(get_session),
):
    """Stream real-time agent response via SSE."""
    session_service = SessionService(db)
    session = await session_service.get_session(session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")

    agent_service = AgentService(db)

    async def event_generator():
        try:
            async for event in agent_service.run_agent(
                session_id,
                data.content,
            ):
                # Stop promptly if the client has gone away.
                if await request.is_disconnected():
                    logger.info("Client disconnected from stream for session %s", session_id)
                    break
                yield f"data: {event}\n\n"
        except (asyncio.CancelledError, GeneratorExit):
            # Client left mid-stream — tear the agent run down so we stop
            # burning Anthropic spend and free the session.
            logger.info("Stream cancelled for session %s — cancelling agent", session_id)
            runner = runner_registry.get(session_id)
            if runner is not None:
                runner.cancel()
            raise
        finally:
            # Defensive: ensure any still-running agent is told to stop on exit.
            runner = runner_registry.get(session_id)
            if runner is not None and await request.is_disconnected():
                runner.cancel()

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
        },
    )


@router.post(
    "/{session_id}/abort",
    status_code=200,
    dependencies=[Depends(require_api_key)],
)
async def abort_agent(
    session_id: str,
) -> dict[str, str]:
    """Cancel a running agent for the given session."""
    runner = runner_registry.get(session_id)
    if runner is None:
        raise HTTPException(status_code=404, detail="No active agent for this session")

    runner.cancel()
    logger.info("Abort requested for session %s", session_id)
    return {"status": "cancelling", "session_id": session_id}
