"""Computer Use Agent integration service."""

import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, AsyncGenerator, cast
from uuid import uuid4

import httpx
from anthropic.types.beta import BetaContentBlockParam, BetaMessageParam
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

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
        """Create and persist a tool call record."""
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
        from sqlalchemy import select

        from app.models.session import Session, SessionStatus

        try:
            # 1. Create and persist user message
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

            # 2. Get session and build message history
            stmt = (
                select(Session)
                .where(Session.id == session_id)
                .options(selectinload(Session.messages).selectinload(Message.tool_calls))
            )
            result = await self.db.execute(stmt)
            session = result.scalar_one()

            # Build message history for API (convert to BetaMessageParam format)
            messages: list[BetaMessageParam] = []
            for msg in session.messages[:-1]:  # Exclude the user message
                # Build message content list
                content: list[Any] = []

                # Add text content
                if msg.content:
                    content.append(
                        cast(
                            BetaContentBlockParam,
                            {"type": "text", "text": msg.content},
                        )
                    )

                # Add tool calls if present
                if msg.tool_calls:
                    for tool_call in msg.tool_calls:
                        content.append(
                            cast(
                                BetaContentBlockParam,
                                {
                                    "type": "tool_use",
                                    "id": tool_call.id,
                                    "name": tool_call.tool_name,
                                    "input": json.loads(tool_call.input),
                                },
                            )
                        )

                messages.append(
                    cast(
                        BetaMessageParam,
                        {
                            "role": msg.role,
                            "content": content if content else "",
                        },
                    )
                )

            # Add current user message
            messages.append(
                cast(
                    BetaMessageParam,
                    {
                        "role": "user",
                        "content": [
                            cast(
                                BetaContentBlockParam,
                                {"type": "text", "text": user_message},
                            )
                        ],
                    },
                )
            )

            # 3. Create event queue and callbacks
            events_to_yield: list[str] = []
            collected_blocks: list[BetaContentBlockParam] = []

            def output_callback(content_block: BetaContentBlockParam) -> None:
                """Handle output blocks from agent."""
                collected_blocks.append(content_block)

                # Emit event based on content type
                if isinstance(content_block, dict):
                    block_type = content_block.get("type")
                    if block_type == "text":
                        events_to_yield.append(
                            json.dumps(
                                {
                                    "type": "text",
                                    "data": {"text": content_block.get("text", "")},
                                }
                            )
                        )
                    elif block_type == "thinking":
                        events_to_yield.append(
                            json.dumps(
                                {
                                    "type": "thinking",
                                    "data": {"thinking": content_block.get("thinking", "")},
                                }
                            )
                        )
                    elif block_type == "tool_use":
                        events_to_yield.append(
                            json.dumps(
                                {
                                    "type": "tool_use",
                                    "data": {
                                        "id": content_block.get("id", ""),
                                        "name": content_block.get("name", ""),
                                        "input": content_block.get("input", {}),
                                    },
                                }
                            )
                        )

            def tool_output_callback(tool_result: ToolResult, tool_use_id: str) -> None:
                """Handle tool execution results."""
                output_text = getattr(tool_result, "output", "") or ""
                error_text = getattr(tool_result, "error", None)

                events_to_yield.append(
                    json.dumps(
                        {
                            "type": "tool_result",
                            "data": {
                                "tool_use_id": tool_use_id,
                                "output": str(output_text),
                                "error": str(error_text) if error_text else None,
                            },
                        }
                    )
                )

            def api_response_callback(
                request: httpx.Request,
                response: httpx.Response | object | None,
                error: Exception | None,
            ) -> None:
                """Handle API responses (logging/debugging)."""
                pass

            # 4. Emit message_started
            assistant_message_id = str(uuid4())
            yield json.dumps(
                {
                    "type": "message_started",
                    "data": {"message_id": assistant_message_id},
                }
            )

            # 5. Run the sampling loop
            try:
                await sampling_loop(
                    model=self.model,
                    provider=APIProvider.ANTHROPIC,
                    system_prompt_suffix=custom_system_prompt,
                    messages=messages,
                    output_callback=output_callback,
                    tool_output_callback=tool_output_callback,
                    api_response_callback=api_response_callback,
                    api_key=self.api_key,
                    tool_version="computer_use_20251124",
                    max_tokens=16384,
                )

                # 6. Extract assistant text response from collected blocks
                assistant_text_parts = []
                for block in collected_blocks:
                    if isinstance(block, dict) and block.get("type") == "text":
                        text = block.get("text", "")
                        if text:
                            assistant_text_parts.append(text)

                assistant_message_content = (
                    "\n".join(assistant_text_parts) or "Agent executed successfully."
                )

                # 7. Persist assistant message
                assistant_msg = await self.create_message(
                    session_id,
                    MessageRole.ASSISTANT,
                    assistant_message_content,
                )

                # 8. Yield queued events before completion
                for event in events_to_yield:
                    yield event

                # 9. Emit completion
                yield json.dumps(
                    {
                        "type": "message_completed",
                        "data": {
                            "id": assistant_msg.id,
                            "status": "success",
                            "content": assistant_message_content,
                        },
                    }
                )

            except Exception as e:
                raise RuntimeError(f"Agent loop failed: {str(e)}") from e

        except Exception as e:
            # Update session status to failed and emit error
            try:
                stmt = (
                    select(Session)
                    .where(Session.id == session_id)
                    .options(selectinload(Session.messages))
                )
                result = await self.db.execute(stmt)
                session = result.scalar_one()
                session.status = SessionStatus.FAILED.value
                session.updated_at = datetime.now(timezone.utc)
                await self.db.commit()
            except Exception:
                pass  # Session might not exist, continue

            yield json.dumps(
                {
                    "type": "error",
                    "data": {"error": str(e)},
                }
            )
