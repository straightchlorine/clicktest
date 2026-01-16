"""Computer Use Agent integration service."""

import json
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
    DEFAULT_TOOL_VERSION,
    MODEL_TO_TOOL_VERSION,
    settings,
)
from app.models.message import Message, MessageRole
from app.models.tool_call import ToolCall, ToolCallStatus

if "PYTHONPATH" in os.environ:
    sys.path.insert(0, os.environ["PYTHONPATH"].split(":")[0])
else:
    computer_use_demo_path = Path(__file__).parent.parent.parent.parent / "computer_use_demo"
    if computer_use_demo_path.exists():
        sys.path.insert(0, str(computer_use_demo_path))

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

    _original_response_to_params = cu_loop._response_to_params
except ImportError:
    pass


def _patched_response_to_params(response: Any) -> list[BetaContentBlockParam]:
    """Remove extra fields from tool_use blocks (API rejects extra fields like 'caller')."""
    import logging

    logger = logging.getLogger(__name__)

    if _original_response_to_params is None:
        return []

    result = _original_response_to_params(response)
    sanitized: list[BetaContentBlockParam] = []
    for block in result:
        if isinstance(block, dict) and block.get("type") == "tool_use":
            logger.debug(f"Removing extra fields from tool_use block: {list(block.keys())}")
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


if cu_loop is not None:
    cu_loop._response_to_params = _patched_response_to_params


def _sanitize_messages(messages: list[BetaMessageParam]) -> list[BetaMessageParam]:
    """Sanitize messages by removing extra fields from tool_use blocks."""
    sanitized: list[BetaMessageParam] = []
    for msg in messages:
        msg_dict: dict[str, Any] = dict(msg)
        if isinstance(msg_dict.get("content"), list):
            content: list[Any] = []
            content_blocks = msg_dict.get("content", [])
            if isinstance(content_blocks, list):
                for block in content_blocks:
                    if isinstance(block, dict) and block.get("type") == "tool_use":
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
        self.db = db_session
        self.api_key = settings.anthropic_api_key
        self.model = settings.get_default_model()

    def _get_tool_version(self, model: str) -> str:
        """Get tool version for a given model."""
        return MODEL_TO_TOOL_VERSION.get(model, DEFAULT_TOOL_VERSION)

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

    async def run_agent(
        self,
        session_id: str,
        user_message: str,
        api_provider: str = "anthropic",
        custom_system_prompt: str = "",
    ) -> AsyncGenerator[str, None]:
        """Run the agent loop and stream JSON-encoded events."""
        from sqlalchemy import select

        from app.models.session import Session, SessionStatus

        if sampling_loop is None or APIProvider is None or ToolResult is None:
            yield json.dumps(
                {
                    "type": "error",
                    "data": {"error": "Computer-use-demo module not available."},
                }
            )
            return

        import logging

        logging.basicConfig(level=logging.DEBUG)
        logger = logging.getLogger(__name__)

        assert sampling_loop is not None
        assert APIProvider is not None

        try:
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

            stmt = (
                select(Session)
                .where(Session.id == session_id)
                .options(selectinload(Session.messages).selectinload(Message.tool_calls))
            )
            result = await self.db.execute(stmt)
            session = result.scalar_one()

            messages: list[BetaMessageParam] = []
            for msg in session.messages[:-1]:
                content: list[Any] = []

                if msg.content:
                    content.append(
                        cast(
                            BetaContentBlockParam,
                            {"type": "text", "text": msg.content},
                        )
                    )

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

                if msg.role == "assistant":
                    messages.append(
                        cast(
                            BetaMessageParam,
                            {
                                "role": msg.role,
                                "content": content,
                            },
                        )
                    )
                else:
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

            messages.append(
                cast(
                    BetaMessageParam,
                    {
                        "role": "user",
                        "content": user_message,
                    },
                )
            )

            import asyncio
            import queue

            events_queue: queue.Queue[str] = queue.Queue(maxsize=1000)
            collected_blocks: list[BetaContentBlockParam] = []

            def output_callback(content_block: BetaContentBlockParam) -> None:
                collected_blocks.append(content_block)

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
                            pass

            def tool_output_callback(tool_result: Any, tool_use_id: str) -> None:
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
                    pass

            def api_response_callback(
                request: httpx.Request,
                response: httpx.Response | object | None,
                error: Exception | None,
            ) -> None:
                if error:
                    logger.error(f"API Error: {error}")
                    if isinstance(response, httpx.Response) and hasattr(response, "text"):
                        logger.error(f"Response body: {response.text}")
                if isinstance(response, httpx.Response):
                    if response.status_code >= 400:
                        response_text = response.text if hasattr(response, "text") else "No body"
                        logger.error(f"HTTP {response.status_code}: {response_text}")

            assistant_message_id = str(uuid4())
            yield json.dumps(
                {
                    "type": "message_started",
                    "data": {"message_id": assistant_message_id},
                }
            )

            try:
                tool_version = self._get_tool_version(self.model)
                logger.info(f"Starting sampling loop with model: {self.model}")
                logger.info(f"Number of messages: {len(messages)}")
                logger.info(f"API Key: {self.api_key[:10] if self.api_key else 'NOT SET'}...")
                logger.info(f"Tool version: {tool_version}")

                logger.debug(f"Messages to send: {json.dumps(messages, default=str, indent=2)}")

                try:

                    def run_sampling_loop() -> None:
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

                    while not sample_task.done():
                        try:
                            event = events_queue.get_nowait()
                            yield event
                        except queue.Empty:
                            await asyncio.sleep(0.01)
                            continue
                        except asyncio.CancelledError:
                            break

                    await sample_task
                    while not events_queue.empty():
                        try:
                            event = events_queue.get_nowait()
                            yield event
                        except queue.Empty:
                            break

                    logger.info("Sampling loop completed successfully!")
                    messages = _sanitize_messages(messages)
                except Exception as loop_error:
                    logger.error(
                        f"Sampling loop error: {type(loop_error).__name__}: {str(loop_error)}",
                        exc_info=True,
                    )
                    raise

                assistant_text_parts = []
                for block in collected_blocks:
                    if isinstance(block, dict) and block.get("type") == "text":
                        text = block.get("text", "")
                        if text:
                            assistant_text_parts.append(text)

                assistant_message_content = (
                    "\n".join(assistant_text_parts) or "Agent executed successfully."
                )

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
                            "content": assistant_message_content,
                        },
                    }
                )

            except Exception as e:
                raise RuntimeError(f"Agent loop failed: {str(e)}") from e

        except Exception as e:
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
                pass

            yield json.dumps(
                {
                    "type": "error",
                    "data": {"error": str(e)},
                }
            )
