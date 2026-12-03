"""Tests for the abort endpoint and runner registry.

The abort concern moved out of the API layer into
``app.agents.registry.runner_registry`` (a process-local singleton). Both the
real ``AsyncAgentRunner`` and the ``MockAgentRunner`` are registered there so an
inbound abort request can cooperatively cancel an in-flight run.
"""

import asyncio

import pytest
from app.agents.mock_runner import MockAgentRunner
from app.agents.registry import RunnerRegistry, runner_registry
from app.agents.runner import AgentRunConfig, AsyncAgentRunner
from app.config import settings
from httpx import AsyncClient


def _make_runner() -> AsyncAgentRunner:
    config = AgentRunConfig(
        model="claude-haiku-4-5-20251001",
        api_key="fake",
        tool_version="computer_use_20250124",
    )
    return AsyncAgentRunner(config)


def _make_mock_runner() -> MockAgentRunner:
    config = AgentRunConfig(
        model="claude-haiku-4-5-20251001",
        api_key="fake",
        tool_version="computer_use_20250124",
        # Instant delays so cancellation timing is deterministic.
        delay_scale=0.0,
    )
    return MockAgentRunner(config)


# ---------------------------------------------------------------------------
# Runner registry
# ---------------------------------------------------------------------------


class TestRunnerRegistry:
    def setup_method(self) -> None:
        # Use a private instance per test so we never disturb the global one.
        self.registry = RunnerRegistry()

    def test_register_adds_runner(self) -> None:
        runner = _make_runner()
        self.registry.register("session-1", runner)
        assert self.registry.get("session-1") is runner

    def test_get_missing_returns_none(self) -> None:
        assert self.registry.get("nope") is None

    def test_unregister_removes_runner(self) -> None:
        runner = _make_runner()
        self.registry.register("session-1", runner)
        self.registry.unregister("session-1")
        assert self.registry.get("session-1") is None

    def test_unregister_missing_key_is_safe(self) -> None:
        # Should not raise.
        self.registry.unregister("nonexistent")

    def test_double_register_overwrites(self) -> None:
        runner1 = _make_runner()
        runner2 = _make_runner()
        self.registry.register("session-1", runner1)
        self.registry.register("session-1", runner2)
        assert self.registry.get("session-1") is runner2

    def test_identity_aware_unregister_keeps_newer_runner(self) -> None:
        """A late-finishing run must not evict the newer run for the session."""
        old = _make_runner()
        new = _make_runner()
        self.registry.register("session-1", old)
        self.registry.register("session-1", new)
        # The old run finishes and unregisters itself by identity.
        self.registry.unregister("session-1", old)
        # The newer run is still registered.
        assert self.registry.get("session-1") is new

    def test_identity_aware_unregister_removes_matching_runner(self) -> None:
        runner = _make_runner()
        self.registry.register("session-1", runner)
        self.registry.unregister("session-1", runner)
        assert self.registry.get("session-1") is None


# ---------------------------------------------------------------------------
# Runner.cancel() is observable
# ---------------------------------------------------------------------------


@pytest.mark.anyio
async def test_mock_runner_cancel_stops_run() -> None:
    """Cancelling a mock runner mid-iteration stops it before all steps emit."""
    runner = _make_mock_runner()
    messages = [{"role": "user", "content": "open calculator and compute"}]

    emitted = []
    async for event in runner.run(messages):
        emitted.append(event)
        # Cancel right after the first event; the loop should stop promptly.
        runner.cancel()

    assert runner.cancelled is True
    # We stopped early: far fewer than the full scripted scenario.
    assert len(emitted) >= 1
    from app.agents.mock_runner import _calculator_scenario

    assert len(emitted) < len(_calculator_scenario().steps)


# ---------------------------------------------------------------------------
# Abort endpoint
# ---------------------------------------------------------------------------


@pytest.mark.anyio
async def test_abort_nonexistent_session(client: AsyncClient) -> None:
    """Aborting a session with no active runner returns 404."""
    resp = await client.post("/api/sessions/nonexistent/abort")
    assert resp.status_code == 404
    assert "No active agent" in resp.json()["detail"]


@pytest.mark.anyio
async def test_abort_active_session(client: AsyncClient) -> None:
    """Aborting a session with an active runner returns 200 and calls cancel()."""
    runner = _make_runner()
    runner_registry.register("test-abort-session", runner)

    try:
        resp = await client.post("/api/sessions/test-abort-session/abort")
        assert resp.status_code == 200
        data = resp.json()
        assert data["status"] == "cancelling"
        assert data["session_id"] == "test-abort-session"
        assert runner.cancelled is True
    finally:
        runner_registry.unregister("test-abort-session", runner)


@pytest.mark.anyio
async def test_mock_run_is_registered_and_abortable(
    test_db, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Behavior change: a mock-mode run IS now registered in the registry.

    Previously only real runs were abortable. We assert the runner becomes
    findable via the registry while a mock run is in flight, then cancelling it
    through the registry stops the stream.
    """
    monkeypatch.setattr(settings, "mock_mode", True)

    from app.agents import AgentService
    from app.schemas.session import SessionCreate
    from app.services.session import SessionService

    session_service = SessionService(test_db)
    session = await session_service.create_session(SessionCreate(title="Abort Mock"))

    agent_service = AgentService(test_db)

    events: list[str] = []
    found_in_registry = False
    gen = agent_service.run_agent(session.id, "open calculator and compute")

    async for event_str in gen:
        events.append(event_str)
        runner = runner_registry.get(session.id)
        if runner is not None:
            found_in_registry = True
            # Cancel through the registry, mirroring the abort endpoint.
            runner.cancel()
            # Give the generator a turn to observe the cancellation.
            await asyncio.sleep(0)

    assert found_in_registry, "Mock run should be registered while in flight"
    # After the run finishes, the registry entry is cleaned up.
    assert runner_registry.get(session.id) is None
