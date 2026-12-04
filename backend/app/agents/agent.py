"""Computer Use Agent integration service."""

import asyncio
import json
import logging
from datetime import datetime, timezone
from typing import Any, AsyncGenerator, cast

from anthropic.types.beta import BetaMessageParam
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.agents import vendor_compat
from app.agents.displays import NoDisplayAvailableError, display_pool
from app.agents.mock_runner import MockAgentRunner
from app.agents.registry import runner_registry
from app.agents.runner import AgentRunConfig, AsyncAgentRunner, Runner
from app.config import (
    DEFAULT_TOOL_VERSION,
    MODEL_TO_TOOL_VERSION,
    settings,
)
from app.models.message import Message, MessageRole
from app.models.tool_call import ToolCallStatus
from app.services.message import MessageService

logger = logging.getLogger(__name__)


class MissingApiKeyError(Exception):
    """Real mode was started without ANTHROPIC_API_KEY."""


# Follow-ups replay earlier turns as text only. Without this note the model reads its own
# earlier answer, sees no tool calls behind it, and "corrects" it as something it never did.
FOLLOW_UP_NOTE = (
    "Earlier turns of this conversation show only the text. Your tool calls and screenshots "
    "from those turns were carried out on this same desktop and are simply not shown, so do "
    "not retract or apologise for earlier answers. Take a screenshot to see the current state."
)


# Sent with every test, after the user's words, and not stored. Clicking a keypad from the
# full screenshot, the agent presses the wrong key in most runs (7 for 4, 21 for 12) and
# starts over. The same rule in the system prompt was ignored (1 run in 8 zoomed).
DESKTOP_NOTE = (
    "(Desktop note: before the first click on a keypad or another grid of small targets, "
    "use the zoom action on that area and read each target's position from the zoomed image.)"
)


class AgentService:
    """Service for managing Computer Use agent execution."""

    def __init__(self, db_session: AsyncSession):
        self.db = db_session
        self.messages = MessageService(db_session)
        self.api_key = settings.anthropic_api_key
        self.model = settings.get_default_model()

    def _get_tool_version(self, model: str) -> str:
        """Get tool version for a given model."""
        return MODEL_TO_TOOL_VERSION.get(model, DEFAULT_TOOL_VERSION)

    async def run_agent(
        self,
        session_id: str,
        user_message: str,
        custom_system_prompt: str = "",
    ) -> AsyncGenerator[str, None]:
        """Run the agent loop and stream JSON-encoded events."""
        from sqlalchemy import select

        from app.models.session import Session, SessionStatus

        if not settings.mock_mode and not vendor_compat.vendor_available():
            yield json.dumps(
                {
                    "type": "error",
                    "data": {"error": "Computer-use-demo module not available."},
                }
            )
            return

        try:
            user_msg = await self.messages.create_message(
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

            api_messages = self._build_message_history(session)
            history = bool(api_messages)
            api_messages.append(
                cast(
                    BetaMessageParam,
                    {"role": "user", "content": f"{user_message}\n\n{DESKTOP_NOTE}"},
                )
            )

            # Mark session as running
            session.status = SessionStatus.RUNNING.value
            session.updated_at = datetime.now(timezone.utc)
            await self.db.commit()

            if not settings.mock_mode and not self.api_key:
                raise MissingApiKeyError(
                    "ANTHROPIC_API_KEY is not set. Start the stack with a key, "
                    "or with MOCK_MODE=true."
                )

            runner: Runner | None = None
            display = None
            try:
                if not settings.mock_mode:
                    display = await asyncio.to_thread(display_pool.acquire, session_id)
                tool_version = self._get_tool_version(self.model)
                config = AgentRunConfig(
                    model=self.model,
                    api_key=self.api_key or "",
                    tool_version=tool_version,
                    system_prompt_suffix=" ".join(
                        filter(None, [custom_system_prompt, FOLLOW_UP_NOTE if history else ""])
                    ),
                    session_id=session_id,
                    display_num=display.num if display else None,
                    display_home=display.home if display else None,
                )

                if settings.mock_mode:
                    logger.info("Mock mode enabled — using MockAgentRunner")
                    runner = MockAgentRunner(config)
                else:
                    logger.info("Starting sampling loop with model: %s", self.model)
                    logger.info("Number of messages: %d", len(api_messages))
                    logger.info("API key present: %s", bool(self.api_key))
                    logger.info("Tool version: %s", tool_version)
                    runner = AsyncAgentRunner(config)

                # Register uniformly (real + mock) BEFORE iterating so an abort
                # request can find and cancel the runner mid-run.
                runner_registry.register(session_id, runner)

                tool_use_id_to_db_id: dict[str, str] = {}
                saw_error = False

                # Create the assistant message first so message_started can
                # carry its real id (consumed by the frontend / slice B).
                assistant_msg = await self.messages.create_message(
                    session_id,
                    MessageRole.ASSISTANT,
                    "",
                )

                yield json.dumps(
                    {
                        "type": "message_started",
                        "data": {"message_id": assistant_msg.id},
                    }
                )

                async for event in runner.run(api_messages):
                    if event.type == "error":
                        saw_error = True

                    if event.type == "tool_use":
                        try:
                            db_tool_call = await self.messages.create_tool_call(
                                message_id=assistant_msg.id,
                                tool_name=event.data.get("name", ""),
                                input_data=event.data.get("input", {}),
                            )
                            api_tool_use_id = event.data.get("id", "")
                            if api_tool_use_id:
                                tool_use_id_to_db_id[api_tool_use_id] = db_tool_call.id
                        except Exception:
                            logger.exception("Failed to persist tool_use event")

                    elif event.type == "tool_result":
                        try:
                            api_tool_use_id = event.data.get("tool_use_id", "")
                            db_id = tool_use_id_to_db_id.get(api_tool_use_id)
                            if db_id:
                                error_text = event.data.get("error")
                                status = (
                                    ToolCallStatus.FAILED if error_text else ToolCallStatus.EXECUTED
                                )
                                await self.messages.update_tool_call(
                                    tool_call_id=db_id,
                                    output=event.data.get("output"),
                                    error=error_text,
                                    status=status,
                                )
                        except Exception:
                            logger.exception("Failed to persist tool_result event")

                    yield event.to_json()

                assistant_text_parts = []
                for block in runner.collected_blocks:
                    if isinstance(block, dict) and block.get("type") == "text":
                        text = block.get("text", "")
                        if text:
                            assistant_text_parts.append(text)

                cancelled = bool(getattr(runner, "cancelled", False))

                # Honest terminal status machine (FROZEN CONTRACT 4):
                #   cancelled  -> STOPPED   + message_completed status "stopped"
                #   saw_error  -> FAILED    (error event already streamed; no success)
                #   otherwise  -> COMPLETED + message_completed status "success"
                if cancelled:
                    assistant_message_content = (
                        "\n".join(assistant_text_parts) or "Agent run stopped."
                    )
                    assistant_msg.content = assistant_message_content
                    await self.db.commit()

                    yield json.dumps(
                        {
                            "type": "message_completed",
                            "data": {
                                "id": assistant_msg.id,
                                "status": "stopped",
                                "content": assistant_message_content,
                            },
                        }
                    )

                    session.status = SessionStatus.STOPPED.value
                    session.updated_at = datetime.now(timezone.utc)
                    await self.db.commit()
                    logger.info("Agent execution stopped (cancelled) for session %s", session_id)

                elif saw_error:
                    # The error event was already streamed by the runner; do not
                    # also emit a success message_completed.
                    assistant_text = "\n".join(assistant_text_parts)
                    if assistant_text:
                        assistant_msg.content = assistant_text
                    else:
                        # Drop the empty placeholder so it isn't a blank bubble.
                        await self.db.delete(assistant_msg)
                    await self.db.commit()

                    session.status = SessionStatus.FAILED.value
                    session.updated_at = datetime.now(timezone.utc)
                    await self.db.commit()
                    logger.warning("Agent execution failed for session %s", session_id)

                else:
                    assistant_message_content = (
                        "\n".join(assistant_text_parts) or "Agent executed successfully."
                    )
                    assistant_msg.content = assistant_message_content
                    await self.db.commit()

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

                    session.status = SessionStatus.COMPLETED.value
                    session.updated_at = datetime.now(timezone.utc)
                    await self.db.commit()
                    logger.info("Agent execution completed successfully")

            except NoDisplayAvailableError:
                raise
            except Exception as e:
                raise RuntimeError(f"Agent loop failed: {str(e)}") from e
            finally:
                # Identity-aware so a newer run for the same session isn't cleared.
                if runner is not None:
                    runner_registry.unregister(session_id, runner)
                if display is not None:
                    display_pool.mark_idle(session_id)

        except Exception as e:
            if isinstance(e, (NoDisplayAvailableError, MissingApiKeyError)):
                logger.warning("Session %s not started: %s", session_id, e)
            else:
                logger.exception("Agent run failed for session %s", session_id)
            try:
                await self.db.rollback()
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
                logger.exception("Failed to mark session %s as FAILED", session_id)

            yield json.dumps(
                {
                    "type": "error",
                    "data": {"error": str(e)},
                }
            )

    @staticmethod
    def _build_message_history(session: Any) -> list[BetaMessageParam]:
        """Build API message list from session's stored messages (excluding last).

        Only text is replayed: stored tool calls are not, because the API
        requires every tool_use to be answered by a tool_result in the next
        user message and those results are not stored in API form.
        """
        messages: list[BetaMessageParam] = []
        for msg in session.messages[:-1]:
            if not msg.content:
                continue
            messages.append(cast(BetaMessageParam, {"role": msg.role, "content": msg.content}))

        return messages
