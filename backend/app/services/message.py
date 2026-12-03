"""Message and tool call persistence service."""

import json
from datetime import datetime, timezone
from typing import Any
from uuid import uuid4

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.message import Message, MessageRole
from app.models.tool_call import ToolCall, ToolCallStatus


class MessageService:
    """Service for persisting messages and tool calls."""

    def __init__(self, db_session: AsyncSession):
        self.db = db_session

    async def create_message(
        self,
        session_id: str,
        role: MessageRole,
        content: str,
        thinking_content: str | None = None,
    ) -> Message:
        message = Message(
            id=str(uuid4()),
            session_id=session_id,
            role=role.value,
            content=content,
            thinking_content=thinking_content,
            created_at=datetime.now(timezone.utc),
        )
        self.db.add(message)
        await self.db.commit()

        return message

    async def create_tool_call(
        self,
        message_id: str,
        tool_name: str,
        input_data: dict[str, Any],
    ) -> ToolCall:
        tool_call = ToolCall(
            id=str(uuid4()),
            message_id=message_id,
            tool_name=tool_name,
            input=json.dumps(input_data),
            status=ToolCallStatus.PENDING.value,
            created_at=datetime.now(timezone.utc),
        )
        self.db.add(tool_call)
        await self.db.commit()

        return tool_call

    async def update_tool_call(
        self,
        tool_call_id: str,
        output: str | None = None,
        error: str | None = None,
        status: ToolCallStatus = ToolCallStatus.EXECUTED,
    ) -> ToolCall | None:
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
        return tool_call
