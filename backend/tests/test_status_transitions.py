"""Tests for session status transitions during agent execution.

Verifies that session.status moves through:
  ACTIVE → RUNNING → COMPLETED (success)
  ACTIVE → RUNNING → FAILED    (error / timeout)
  ACTIVE → RUNNING → STOPPED   (cancelled)
"""

import asyncio
import json

import pytest
from app.agents import AgentService
from app.agents.registry import runner_registry
from app.config import settings
from app.models.session import SessionStatus
from app.schemas.session import SessionCreate
from app.services.session import SessionService
from sqlalchemy.ext.asyncio import AsyncSession


@pytest.fixture(autouse=True)
def _enable_mock_mode(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "mock_mode", True)


@pytest.mark.anyio
async def test_session_starts_active(test_db: AsyncSession) -> None:
    session_service = SessionService(test_db)
    session = await session_service.create_session(SessionCreate(title="Status Test"))
    assert session.status == SessionStatus.ACTIVE.value


@pytest.mark.anyio
async def test_session_transitions_to_running_then_completed(test_db: AsyncSession) -> None:
    """Full happy path: ACTIVE → RUNNING → COMPLETED."""
    session_service = SessionService(test_db)
    session = await session_service.create_session(SessionCreate(title="Status Test"))

    agent_service = AgentService(test_db)

    saw_running = False
    events = []
    async for event_str in agent_service.run_agent(session.id, "Open calculator"):
        event = json.loads(event_str)
        events.append(event)

        # Check mid-execution status
        if event.get("type") == "message_started":
            refreshed = await session_service.get_session(session.id)
            assert refreshed is not None
            if refreshed.status == SessionStatus.RUNNING.value:
                saw_running = True

    assert saw_running, "Session should have been RUNNING during execution"

    # After completion
    refreshed = await session_service.get_session(session.id)
    assert refreshed is not None
    assert refreshed.status == SessionStatus.COMPLETED.value


@pytest.mark.anyio
async def test_completed_session_has_message_completed_event(test_db: AsyncSession) -> None:
    session_service = SessionService(test_db)
    session = await session_service.create_session(SessionCreate(title="Complete Test"))

    agent_service = AgentService(test_db)
    events = []
    async for event_str in agent_service.run_agent(session.id, "Open calculator"):
        events.append(json.loads(event_str))

    event_types = [e["type"] for e in events]
    assert "message_completed" in event_types

    completed_event = next(e for e in events if e["type"] == "message_completed")
    assert completed_event["data"]["status"] == "success"


@pytest.mark.anyio
async def test_mock_runner_persists_tool_calls(test_db: AsyncSession) -> None:
    """Mock events should be persisted to DB just like real events."""
    session_service = SessionService(test_db)
    session = await session_service.create_session(SessionCreate(title="Persistence Test"))

    agent_service = AgentService(test_db)
    tool_use_count = 0
    tool_result_count = 0

    async for event_str in agent_service.run_agent(session.id, "Open calculator"):
        event = json.loads(event_str)
        if event.get("type") == "tool_use":
            tool_use_count += 1
        elif event.get("type") == "tool_result":
            tool_result_count += 1

    assert tool_use_count > 0, "Should have tool_use events"
    assert tool_result_count > 0, "Should have tool_result events"
    assert tool_use_count == tool_result_count, "Each tool_use should have a matching tool_result"

    # Verify messages are stored in DB via direct query
    from app.models.message import Message
    from sqlalchemy import select
    from sqlalchemy.orm import selectinload

    stmt = (
        select(Message)
        .where(Message.session_id == session.id)
        .options(selectinload(Message.tool_calls))
    )
    result = await test_db.execute(stmt)
    messages = list(result.scalars().all())
    assert len(messages) >= 2, f"Expected >= 2 messages (user + assistant), got {len(messages)}"

    # The assistant message should have tool_calls
    assistant_msgs = [m for m in messages if m.role == "assistant"]
    assert len(assistant_msgs) == 1
    assert len(assistant_msgs[0].tool_calls) == tool_use_count


@pytest.mark.anyio
async def test_mock_runner_event_sequence(test_db: AsyncSession) -> None:
    """Events should follow: message_created → message_started → [stream events] → message_completed."""
    session_service = SessionService(test_db)
    session = await session_service.create_session(SessionCreate(title="Sequence Test"))

    agent_service = AgentService(test_db)
    event_types = []
    async for event_str in agent_service.run_agent(session.id, "Open calculator"):
        event = json.loads(event_str)
        event_types.append(event["type"])

    assert event_types[0] == "message_created"
    assert event_types[1] == "message_started"
    assert event_types[-1] == "message_completed"

    # Middle events should be agent events
    middle_types = set(event_types[2:-1])
    expected_types = {"thinking", "tool_use", "tool_result", "text"}
    assert middle_types.issubset(expected_types), (
        f"Unexpected types: {middle_types - expected_types}"
    )


@pytest.mark.anyio
async def test_session_transitions_to_failed_on_runner_error(
    test_db: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """If runner.run() raises, the final event is an error and session is FAILED.

    Per the frozen status contract, the error path must NOT also emit a success
    message_completed.
    """
    session_service = SessionService(test_db)
    session = await session_service.create_session(SessionCreate(title="Failure Test"))

    # Force the mock runner to blow up partway through iteration.
    async def _boom(self, messages):  # noqa: ANN001
        raise RuntimeError("simulated runner failure")
        yield  # make this an async generator

    from app.agents.mock_runner import MockAgentRunner

    monkeypatch.setattr(MockAgentRunner, "run", _boom)

    agent_service = AgentService(test_db)
    events = []
    async for event_str in agent_service.run_agent(session.id, "Open calculator"):
        events.append(json.loads(event_str))

    event_types = [e["type"] for e in events]
    assert event_types[-1] == "error", f"Expected terminal error event, got {event_types}"
    assert "message_completed" not in event_types, "Failure path must not emit success"

    error_event = events[-1]
    assert "error" in error_event["data"]
    assert "simulated runner failure" in error_event["data"]["error"]

    refreshed = await session_service.get_session(session.id)
    assert refreshed is not None
    assert refreshed.status == SessionStatus.FAILED.value


@pytest.mark.anyio
async def test_session_transitions_to_stopped_on_cancel(test_db: AsyncSession) -> None:
    """Cancelling mid-run yields a 'stopped' terminal event and session STOPPED."""
    session_service = SessionService(test_db)
    session = await session_service.create_session(SessionCreate(title="Stop Test"))

    agent_service = AgentService(test_db)
    events = []
    cancelled_once = False

    async for event_str in agent_service.run_agent(session.id, "Open calculator and compute"):
        event = json.loads(event_str)
        events.append(event)
        # Once the run is registered and streaming, cancel it via the registry
        # (mirrors the abort endpoint) and let the generator observe it.
        if not cancelled_once:
            runner = runner_registry.get(session.id)
            if runner is not None and event["type"] in {"thinking", "text", "tool_use"}:
                runner.cancel()
                cancelled_once = True
                await asyncio.sleep(0)

    assert cancelled_once, "Should have found and cancelled the in-flight runner"

    terminal = events[-1]
    assert terminal["type"] == "message_completed"
    assert terminal["data"]["status"] == "stopped", (
        f"Expected stopped terminal status, got {terminal['data']}"
    )

    refreshed = await session_service.get_session(session.id)
    assert refreshed is not None
    assert refreshed.status == SessionStatus.STOPPED.value
