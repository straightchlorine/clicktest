"""Computer Use Agent integration service."""

import json

# Add computer-use-demo to path
# computer-use-demo is symlinked from vendor/claude-quickstarts/computer-use-demo
# (Anthropic's claude-quickstarts repo as a git submodule)
# In container: /home/computeruse/computer_use_demo or via PYTHONPATH
import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, AsyncGenerator, cast
from uuid import uuid4

import httpx
from anthropic.types.beta import BetaContentBlockParam, BetaMessageParam
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.config import (
    MODEL_TO_TOOL_VERSION,
    DEFAULT_TOOL_VERSION,
    settings,
)
from app.models.message import Message, MessageRole
from app.models.tool_call import ToolCall, ToolCallStatus

if "PYTHONPATH" in os.environ:
    sys.path.insert(0, os.environ["PYTHONPATH"].split(":")[0])
else:
    # Path calculation: __file__ = .../backend/app/agents/agent.py
    # Need to go up 4 levels to reach project root
    # computer_use_demo/ symlinks to vendor/claude-quickstarts/computer-use-demo/
    computer_use_demo_path = Path(__file__).parent.parent.parent.parent / "computer_use_demo"
    if computer_use_demo_path.exists():
        sys.path.insert(0, str(computer_use_demo_path))

# Try to import computer-use-demo, but allow graceful degradation for tests
cu_loop = None
APIProvider = None
sampling_loop = None
ToolResult = None
_original_response_to_params = None

try:
    from computer_use_demo import loop as cu_loop  # type: ignore[reportMissingImports]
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

    # Patch _response_to_params to filter extra fields from tool_use blocks
    # The API rejects tool_use blocks with extra fields like 'caller'
    _original_response_to_params = cu_loop._response_to_params
except ImportError:
    # Module not available (e.g., in test environment)
    # The agent won't work, but allow the service to be imported for dependency injection
    pass


def _patched_response_to_params(response: Any) -> list[BetaContentBlockParam]:
    """Patched version that removes extra fields from tool_use blocks."""
    import logging

    logger = logging.getLogger(__name__)

    if _original_response_to_params is None:
        return []

    result = _original_response_to_params(response)
    sanitized: list[BetaContentBlockParam] = []
    for block in result:
        if isinstance(block, dict) and block.get("type") == "tool_use":
            logger.debug(
                f"Patched _response_to_params: removing extra fields from tool_use block. Fields before: {list(block.keys())}"
            )
            # Only include required fields - API rejects extra fields
            sanitized.append(
                cast(
                    BetaContentBlockParam,
                    {
                        "type": "tool_use",
                        "id": block["id"],
                        "name": block["name"],
                        "input": block["input"],
                    },
                )
            )
        else:
            sanitized.append(cast(BetaContentBlockParam, block))
    return sanitized


# Apply the patch only if the module was imported successfully
if cu_loop is not None:
    cu_loop._response_to_params = _patched_response_to_params


def _sanitize_messages(messages: list[BetaMessageParam]) -> list[BetaMessageParam]:
    """
    Remove extra fields from tool_use blocks that API doesn't accept.

    When loop.py converts API responses using block.model_dump(), tool_use blocks
    include extra fields like 'caller'. The API only accepts: type, id, name, input.
    """
    sanitized: list[BetaMessageParam] = []
    for msg in messages:
        msg_dict: dict[str, Any] = dict(msg)
        if isinstance(msg_dict.get("content"), list):
            content: list[Any] = []
            content_blocks = msg_dict.get("content", [])
            if isinstance(content_blocks, list):
                for block in content_blocks:
                    if isinstance(block, dict) and block.get("type") == "tool_use":
                        # Only keep required fields for tool_use blocks
                        content.append(
                            {
                                "type": "tool_use",
                                "id": block["id"],
                                "name": block["name"],
                                "input": block["input"],
                            }
                        )
                    else:
                        content.append(block)
            msg_dict["content"] = content
        sanitized.append(cast(BetaMessageParam, msg_dict))
    return sanitized


class AgentService:
    """Service for managing Computer Use agent execution."""

    def __init__(self, db_session: AsyncSession):
        """Initialize agent service with database session."""
        self.db = db_session
        self.api_key = settings.anthropic_api_key
        self.model = settings.get_default_model()

    def _get_tool_version(self, model: str) -> str:
        """Get the appropriate tool version for a given model."""
        return MODEL_TO_TOOL_VERSION.get(model, DEFAULT_TOOL_VERSION)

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

        if sampling_loop is None or APIProvider is None or ToolResult is None:
            yield json.dumps(
                {
                    "type": "error",
                    "data": {
                        "error": "Computer-use-demo module not available. Agent execution not supported in this environment."
                    },
                }
            )
            return

        import logging

        logging.basicConfig(level=logging.DEBUG)
        logger = logging.getLogger(__name__)

        # Type narrowing - we've already checked these are not None above
        assert sampling_loop is not None
        assert APIProvider is not None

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

                # Assistant messages must have content as list, user messages can be string
                if msg.role == "assistant":
                    # Assistant messages always have content as list
                    messages.append(
                        cast(
                            BetaMessageParam,
                            {
                                "role": msg.role,
                                "content": content,  # Always list for assistant
                            },
                        )
                    )
                else:
                    # User messages can be string or list
                    # Use string for efficiency when only text content
                    if len(content) == 1 and content[0].get("type") == "text":
                        messages.append(
                            cast(
                                BetaMessageParam,
                                {
                                    "role": msg.role,
                                    "content": content[0]["text"],
                                },
                            )
                        )
                    else:
                        messages.append(
                            cast(
                                BetaMessageParam,
                                {
                                    "role": msg.role,
                                    "content": content if content else [],
                                },
                            )
                        )

            # Add current user message (as string for efficiency)
            messages.append(
                cast(
                    BetaMessageParam,
                    {
                        "role": "user",
                        "content": user_message,
                    },
                )
            )

            # 3. Create event queue and callbacks
            import asyncio
            import queue

            # Use thread-safe queue instead of asyncio.Queue
            # (callbacks run in different threads)
            events_queue: queue.Queue[str] = queue.Queue(maxsize=1000)
            collected_blocks: list[BetaContentBlockParam] = []

            def output_callback(content_block: BetaContentBlockParam) -> None:
                """Handle output blocks from agent - emit events in real-time."""
                collected_blocks.append(content_block)

                # Emit event based on content type
                if isinstance(content_block, dict):
                    block_type = content_block.get("type")
                    event_data = None
                    if block_type == "text":
                        event_data = {
                            "type": "text",
                            "data": {"text": content_block.get("text", "")},
                        }
                    elif block_type == "thinking":
                        event_data = {
                            "type": "thinking",
                            "data": {"thinking": content_block.get("thinking", "")},
                        }
                    elif block_type == "tool_use":
                        event_data = {
                            "type": "tool_use",
                            "data": {
                                "id": content_block.get("id", ""),
                                "name": content_block.get("name", ""),
                                "input": content_block.get("input", {}),
                            },
                        }

                    if event_data:
                        try:
                            events_queue.put_nowait(json.dumps(event_data))
                        except queue.Full:
                            pass  # Queue full, skip event

            def tool_output_callback(tool_result: Any, tool_use_id: str) -> None:
                """Handle tool execution results - emit in real-time."""
                output_text = getattr(tool_result, "output", "") or ""
                error_text = getattr(tool_result, "error", None)

                try:
                    events_queue.put_nowait(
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
                except queue.Full:
                    pass  # Queue full, skip event

            def api_response_callback(
                request: httpx.Request,
                response: httpx.Response | object | None,
                error: Exception | None,
            ) -> None:
                """Handle API responses (logging/debugging)."""
                if error:
                    logger.error(f"API Error: {error}")
                    if isinstance(response, httpx.Response) and hasattr(response, "text"):
                        logger.error(f"Response body: {response.text}")
                if isinstance(response, httpx.Response):
                    if response.status_code >= 400:
                        response_text = response.text if hasattr(response, "text") else "No body"
                        logger.error(f"HTTP {response.status_code}: {response_text}")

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
                tool_version = self._get_tool_version(self.model)
                logger.info(f"Starting sampling loop with model: {self.model}")
                logger.info(f"Number of messages: {len(messages)}")
                logger.info(f"API Key: {self.api_key[:10] if self.api_key else 'NOT SET'}...")
                logger.info(f"Tool version: {tool_version}")

                # Debug: Log the actual messages being sent
                logger.debug(f"Messages to send: {json.dumps(messages, default=str, indent=2)}")

                try:
                    logger.info("About to call sampling_loop...")

                    # Run sampling_loop in a thread pool to avoid blocking the event loop
                    # The sampling_loop uses a synchronous Anthropic client internally
                    def run_sampling_loop() -> None:
                        """Run the sampling loop in a new event loop."""
                        asyncio.run(
                            cast(Any, sampling_loop)(
                                model=self.model,
                                provider=cast(Any, APIProvider).ANTHROPIC,
                                system_prompt_suffix=custom_system_prompt,
                                messages=messages,
                                output_callback=output_callback,
                                tool_output_callback=tool_output_callback,
                                api_response_callback=api_response_callback,
                                api_key=self.api_key,
                                tool_version=tool_version,
                                max_tokens=16384,
                            )
                        )

                    sample_task = asyncio.create_task(asyncio.to_thread(run_sampling_loop))

                    # Yield events from the queue in real-time as sampling_loop produces them
                    while not sample_task.done():
                        try:
                            # Non-blocking get with small sleep to avoid busy-waiting
                            event = events_queue.get_nowait()
                            yield event
                        except queue.Empty:
                            # No events yet, yield to event loop
                            await asyncio.sleep(0.01)
                            continue
                        except asyncio.CancelledError:
                            break

                    # Wait for task to complete and handle any errors
                    await sample_task

                    # Yield any remaining events after task completes
                    while not events_queue.empty():
                        try:
                            event = events_queue.get_nowait()
                            yield event
                        except queue.Empty:
                            break

                    logger.info("Sampling loop completed successfully!")
                    # Sanitize messages to remove extra fields from tool_use blocks
                    # This prevents API errors on subsequent calls
                    messages = _sanitize_messages(messages)
                    logger.debug("Messages sanitized to remove extra fields")
                except Exception as loop_error:
                    logger.error(
                        f"Sampling loop error: {type(loop_error).__name__}: {str(loop_error)}",
                        exc_info=True,
                    )
                    raise

                logger.info(f"Sampling loop completed. Collected blocks: {len(collected_blocks)}")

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

                # 8. Emit completion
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
