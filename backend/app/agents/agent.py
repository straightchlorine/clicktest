"""Computer Use Agent integration service."""

import json

# Import from computer-use-demo
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, AsyncGenerator
from uuid import uuid4

from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.models.message import Message, MessageRole
from app.models.tool_call import ToolCall, ToolCallStatus

# Add computer-use-demo to path
computer_use_demo_path = Path(__file__).parent.parent.parent.parent / "computer-use-demo"
sys.path.insert(0, str(computer_use_demo_path))

try:
    from computer_use_demo.tools import (  # noqa: F401  # type: ignore[reportMissingImports]
        TOOL_GROUPS_BY_VERSION,  # type: ignore[reportUnknownVariableType, reportUnusedImport]
        ToolCollection,  # type: ignore[reportUnknownVariableType, reportUnusedImport]
        ToolVersion,  # type: ignore[reportUnknownVariableType, reportUnusedImport]
    )
except ImportError as e:
    raise ImportError(
        "Could not import computer-use-demo. Ensure it's installed and the path is correct."
    ) from e


class AgentService:
    """Service for managing Computer Use agent execution."""

    def __init__(self, db_session: AsyncSession):
        """Initialize agent service with database session."""
        self.db = db_session
        self.api_key = settings.anthropic_api_key
        self.model = settings.anthropic_default_model

    async def create_message(
        self,
        session_id: str,
        role: MessageRole,
        content: str,
        thinking_content: str | None = None,
    ) -> Message:
        """Create and persist a message."""
        message = Message(
            id=str(uuid4()),
            session_id=session_id,
            role=role.value,
            content=content,
            thinking_content=thinking_content,
        )
        self.db.add(message)
        await self.db.commit()
        await self.db.refresh(message)
        return message

    async def create_tool_call(
        self,
        message_id: str,
        tool_name: str,
        input_data: dict[str, Any],
    ) -> ToolCall:
        """Create and persist a tool call record."""
        tool_call = ToolCall(
            id=str(uuid4()),
            message_id=message_id,
            tool_name=tool_name,
            input=json.dumps(input_data),
            status=ToolCallStatus.PENDING.value,
        )
        self.db.add(tool_call)
        await self.db.commit()
        await self.db.refresh(tool_call)
        return tool_call

    async def update_tool_call(
        self,
        tool_call_id: str,
        output: str | None = None,
        error: str | None = None,
        status: ToolCallStatus = ToolCallStatus.EXECUTED,
    ) -> ToolCall | None:
        """Update tool call with result."""
        from sqlalchemy import select

        stmt = select(ToolCall).where(ToolCall.id == tool_call_id)
        result = await self.db.execute(stmt)
        tool_call = result.scalar_one_or_none()

        if not tool_call:
            return None

        if output is not None:
            tool_call.output = output
        if error is not None:
            tool_call.error = error
        tool_call.status = status.value

        await self.db.commit()
        await self.db.refresh(tool_call)
        return tool_call

    async def run_agent(
        self,
        session_id: str,
        user_message: str,
        api_provider: str = "anthropic",
        custom_system_prompt: str = "",
    ) -> AsyncGenerator[str, None]:
        """
        Run the agent loop and stream responses.

        Yields JSON-encoded event strings with structure:
        {
            "type": "message_started" | "thinking" | "tool_call" | "tool_result" | "message_completed",
            "data": {...}
        }
        """
        try:
            # Create user message
            user_msg = await self.create_message(
                session_id,
                MessageRole.USER,
                user_message,
            )
            yield json.dumps(
                {
                    "type": "message_created",
                    "data": {
                        "id": user_msg.id,
                        "session_id": session_id,
                        "role": "user",
                        "content": user_message,
                    },
                }
            )

            # Note: Actual sampling_loop implementation would be called here
            # For now, this is a skeleton that will be filled in during integration
            # TODO: Implement actual agent loop integration
            yield json.dumps(
                {
                    "type": "message_started",
                    "data": {"message_id": "placeholder"},
                }
            )

            # Placeholder: would call actual sampling_loop here
            # The actual implementation depends on the agent loop structure

            yield json.dumps(
                {
                    "type": "message_completed",
                    "data": {"status": "success"},
                }
            )

        except Exception as e:
            # Update session status to failed
            from sqlalchemy import select

            from app.models.session import Session, SessionStatus

            stmt = select(Session).where(Session.id == session_id)
            result = await self.db.execute(stmt)
            session = result.scalar_one()
            session.status = SessionStatus.FAILED.value
            session.updated_at = datetime.now(timezone.utc)
            await self.db.commit()

            yield json.dumps(
                {
                    "type": "error",
                    "data": {"error": str(e)},
                }
            )
