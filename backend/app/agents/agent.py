"""Computer Use Agent integration service."""

import json

# Import from computer-use-demo
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, AsyncGenerator, cast
from uuid import uuid4

import httpx
from anthropic.types.beta import BetaContentBlockParam, BetaMessageParam
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.models.message import Message, MessageRole
from app.models.tool_call import ToolCall, ToolCallStatus

# Add computer-use-demo to path
computer_use_demo_path = Path(__file__).parent.parent.parent.parent / "computer-use-demo"
sys.path.insert(0, str(computer_use_demo_path))

try:
    from computer_use_demo.loop import (  # type: ignore[reportMissingImports]
        APIProvider,
        sampling_loop,
    )
    from computer_use_demo.tools import (  # noqa: F401  # type: ignore[reportMissingImports]
        TOOL_GROUPS_BY_VERSION,  # type: ignore[reportUnusedImport]
        ToolCollection,  # type: ignore[reportUnusedImport]
        ToolResult,
        ToolVersion,  # type: ignore[reportUnusedImport]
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
            "type": "message_created" | "message_started" | "thinking" | "tool_use" | "tool_result" | "message_completed" | "error",
            "data": {...}
        }
        """
        try:
            # Create and persist user message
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

            # Get session message history to build context
            from sqlalchemy import select

            from app.models.session import Session

            stmt = select(Session).where(Session.id == session_id)
            result = await self.db.execute(stmt)
            session = result.scalar_one()

            # Build message history for API
            messages: list[BetaMessageParam] = []
            for msg in session.messages[:-1]:  # Exclude the user message we just added
                messages.append(
                    cast(
                        BetaMessageParam,
                        {
                            "role": msg.role,
                            "content": msg.content,
                        },
                    )
                )

            # Add current user message
            messages.append(
                cast(
                    BetaMessageParam,
                    {
                        "role": "user",
                        "content": user_message,
                    },
                )
            )

            # Create callbacks for the sampling loop
            assistant_message_id = str(uuid4())

            def output_callback(content_block: BetaContentBlockParam) -> None:
                """Handle output blocks from agent."""

                # Emit event based on content type
                if hasattr(content_block, "type"):
                    block_type = getattr(content_block, "type", None)
                    if block_type == "text":
                        yield_event(
                            json.dumps(
                                {
                                    "type": "text",
                                    "data": {"text": getattr(content_block, "text", "")},
                                }
                            )
                        )
                    elif block_type == "thinking":
                        yield_event(
                            json.dumps(
                                {
                                    "type": "thinking",
                                    "data": {"thinking": getattr(content_block, "thinking", "")},
                                }
                            )
                        )
                    elif block_type == "tool_use":
                        yield_event(
                            json.dumps(
                                {
                                    "type": "tool_use",
                                    "data": {
                                        "id": getattr(content_block, "id", ""),
                                        "name": getattr(content_block, "name", ""),
                                        "input": getattr(content_block, "input", {}),
                                    },
                                }
                            )
                        )

            def tool_output_callback(tool_result: ToolResult, tool_name: str) -> None:
                """Handle tool execution results."""
                yield_event(
                    json.dumps(
                        {
                            "type": "tool_result",
                            "data": {
                                "tool": tool_name,
                                "output": str(getattr(tool_result, "output", ""))
                                if tool_result
                                else "",
                                "error": getattr(tool_result, "error", None)
                                if tool_result
                                else None,
                            },
                        }
                    )
                )

            def api_response_callback(
                request: httpx.Request,
                response: httpx.Response | object | None,
                error: Exception | None,
            ) -> None:
                """Handle API responses (for logging)."""
                pass

            # Create event queue for non-blocking yielding
            events_to_yield = []

            def yield_event(event: str) -> None:
                """Queue event for yielding."""
                events_to_yield.append(event)

            # Run sampling loop
            yield json.dumps(
                {
                    "type": "message_started",
                    "data": {"message_id": assistant_message_id},
                }
            )

            try:
                # Run the sampling loop
                await sampling_loop(
                    model=self.model,
                    provider=APIProvider.ANTHROPIC,
                    system_prompt_suffix=custom_system_prompt,
                    messages=messages,
                    output_callback=output_callback,
                    tool_output_callback=tool_output_callback,
                    api_response_callback=api_response_callback,
                    api_key=self.api_key,
                    tool_version=ToolVersion.computer_use_20251124,
                )

                # TODO: Implement actual sampling_loop integration
                # For now, create a placeholder assistant message
                assistant_message_content = "Agent loop integration in progress."
                assistant_msg = await self.create_message(
                    session_id,
                    MessageRole.ASSISTANT,
                    assistant_message_content,
                )

                yield json.dumps(
                    {
                        "type": "message_completed",
                        "data": {
                            "id": assistant_msg.id,
                            "status": "success",
                        },
                    }
                )

                # Yield any queued events
                for event in events_to_yield:
                    yield event

            except Exception as e:
                raise RuntimeError(f"Agent loop failed: {str(e)}") from e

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
