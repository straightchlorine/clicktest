"""Tests for the real AsyncAgentRunner with the vendor sampling_loop faked.

We never call Anthropic here. Instead we monkeypatch
``app.agents.vendor_compat`` so the runner drives a fake sampling_loop that
invokes the same callbacks the real vendor loop would. This lets us assert that
the structured AgentEvents the runner emits match the shapes the MockAgentRunner
produces (the two are interchangeable behind the Runner protocol).
"""

import asyncio
import copy
import importlib
import os
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import pytest
from app.agents import runner as runner_mod, vendor_compat
from app.agents.runner import AgentEvent, AgentRunConfig, AsyncAgentRunner, Runner


@dataclass
class _FakeToolResult:
    """Mimics the vendor ToolResult shape consumed by _tool_output_callback."""

    output: str = ""
    error: str | None = None


class _FakeProvider:
    ANTHROPIC = "anthropic"


def _make_config(timeout: float = 30.0) -> AgentRunConfig:
    return AgentRunConfig(
        model="claude-haiku-4-5-20251001",
        api_key="fake-key",
        tool_version="computer_use_20250124",
        timeout_seconds=timeout,
        session_id="async-runner-test",
    )


def _patch_vendor(monkeypatch: pytest.MonkeyPatch, sampling_loop) -> None:
    """Point the runner at a fake sampling_loop and a no-op setup_vendor."""
    monkeypatch.setattr(runner_mod.vendor_compat, "setup_vendor", lambda: None)
    monkeypatch.setattr(runner_mod.vendor_compat, "sampling_loop", sampling_loop)
    monkeypatch.setattr(runner_mod.vendor_compat, "APIProvider", _FakeProvider)


def test_async_runner_satisfies_protocol() -> None:
    runner = AsyncAgentRunner(_make_config())
    assert isinstance(runner, Runner)


@pytest.mark.anyio
async def test_run_hides_debug_env_from_tool_subprocesses(monkeypatch: pytest.MonkeyPatch) -> None:
    """xdotool turns any DEBUG value into stderr noise that tools report as errors."""
    seen: list[str | None] = []

    async def fake_sampling_loop(**kwargs):
        seen.append(os.environ.get("DEBUG"))

    monkeypatch.setenv("DEBUG", "false")
    _patch_vendor(monkeypatch, fake_sampling_loop)

    runner = AsyncAgentRunner(_make_config())
    _ = [event async for event in runner.run([])]

    assert seen == [None]


@pytest.mark.anyio
async def test_run_ends_when_worker_finishes_before_done_is_consumed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """_DONE arrives once; consuming it after the worker task is done must not hang.

    On Python 3.11 the consumer wakes one loop iteration later than the worker
    task finishes, which is the order this test forces on every version.
    """

    async def fake_sampling_loop(**kwargs):
        kwargs["output_callback"]({"type": "text", "text": "done"})

    _patch_vendor(monkeypatch, fake_sampling_loop)
    real_wait_for = asyncio.wait_for

    async def late_wait_for(awaitable, timeout):
        result = await real_wait_for(awaitable, timeout)
        if result is runner_mod._DONE:
            await asyncio.sleep(0.05)  # let the worker task complete first
        return result

    runner = AsyncAgentRunner(_make_config())
    monkeypatch.setattr(runner_mod.asyncio, "wait_for", late_wait_for)

    async def collect() -> list[AgentEvent]:
        return [event async for event in runner.run([])]

    events = await real_wait_for(collect(), timeout=3)

    assert [e.type for e in events] == ["text"]


@pytest.mark.anyio
async def test_run_emits_callback_driven_events(monkeypatch: pytest.MonkeyPatch) -> None:
    """A fake sampling_loop driving the callbacks yields well-shaped AgentEvents."""

    async def fake_sampling_loop(**kwargs):
        output_callback = kwargs["output_callback"]
        tool_output_callback = kwargs["tool_output_callback"]

        output_callback({"type": "thinking", "thinking": "Let me look."})
        output_callback({"type": "text", "text": "Opening the calculator."})
        output_callback(
            {
                "type": "tool_use",
                "id": "toolu_abc123",
                "name": "computer",
                "input": {"action": "screenshot"},
            }
        )
        tool_output_callback(
            _FakeToolResult(output="Screenshot captured (1920x1080)"),
            "toolu_abc123",
        )
        return []

    _patch_vendor(monkeypatch, fake_sampling_loop)

    runner = AsyncAgentRunner(_make_config())
    events = []
    async for event in runner.run([{"role": "user", "content": "open calculator"}]):
        assert isinstance(event, AgentEvent)
        events.append(event)

    by_type = {e.type: e for e in events}
    assert set(by_type) >= {"thinking", "text", "tool_use", "tool_result"}

    # Shapes must match what MockAgentRunner emits for the same event types.
    assert by_type["thinking"].data == {"thinking": "Let me look."}
    assert by_type["text"].data == {"text": "Opening the calculator."}
    assert by_type["tool_use"].data == {
        "id": "toolu_abc123",
        "name": "computer",
        "input": {"action": "screenshot"},
    }
    assert by_type["tool_result"].data == {
        "tool_use_id": "toolu_abc123",
        "output": "Screenshot captured (1920x1080)",
        "error": None,
    }

    # collected_blocks mirrors the raw content blocks (like the mock does).
    text_blocks = [
        b for b in runner.collected_blocks if isinstance(b, dict) and b.get("type") == "text"
    ]
    assert any(
        cast(dict[str, Any], b).get("text") == "Opening the calculator." for b in text_blocks
    )


@pytest.mark.anyio
async def test_run_tool_result_error_is_surfaced(monkeypatch: pytest.MonkeyPatch) -> None:
    """A tool result carrying an error propagates into the event data."""

    async def fake_sampling_loop(**kwargs):
        output_callback = kwargs["output_callback"]
        tool_output_callback = kwargs["tool_output_callback"]
        output_callback(
            {
                "type": "tool_use",
                "id": "toolu_err",
                "name": "computer",
                "input": {"action": "left_click"},
            }
        )
        tool_output_callback(_FakeToolResult(output="", error="element not found"), "toolu_err")
        return []

    _patch_vendor(monkeypatch, fake_sampling_loop)

    runner = AsyncAgentRunner(_make_config())
    events = [e async for e in runner.run([{"role": "user", "content": "click"}])]

    result = next(e for e in events if e.type == "tool_result")
    assert result.data["tool_use_id"] == "toolu_err"
    assert result.data["error"] == "element not found"


@pytest.mark.anyio
async def test_run_timeout_emits_error_and_no_success(monkeypatch: pytest.MonkeyPatch) -> None:
    """A tiny timeout against a blocking loop yields an error event, no success."""

    started = asyncio.Event()

    async def blocking_sampling_loop(**kwargs):
        # Emit one event so we can observe it, then block past the timeout.
        kwargs["output_callback"]({"type": "text", "text": "starting"})
        started.set()
        await asyncio.sleep(5.0)
        # Should never get here within the timeout window.
        kwargs["output_callback"]({"type": "text", "text": "finished"})
        return []

    _patch_vendor(monkeypatch, blocking_sampling_loop)

    runner = AsyncAgentRunner(_make_config(timeout=0.2))
    events = [e async for e in runner.run([{"role": "user", "content": "slow task"}])]

    event_types = [e.type for e in events]
    assert "error" in event_types, f"Expected a timeout error event, got {event_types}"

    error_event = next(e for e in events if e.type == "error")
    assert "timed out" in error_event.data["error"].lower()

    # The "finished" text after the sleep must never be emitted.
    texts = [e.data.get("text") for e in events if e.type == "text"]
    assert "finished" not in texts


@pytest.mark.anyio
async def test_run_cancel_stops_stream(monkeypatch: pytest.MonkeyPatch) -> None:
    """cancel() sets the flag and stops the run cooperatively."""

    async def slow_sampling_loop(**kwargs):
        output_callback = kwargs["output_callback"]
        for i in range(50):
            output_callback({"type": "text", "text": f"chunk {i}"})
            await asyncio.sleep(0.02)
        return []

    _patch_vendor(monkeypatch, slow_sampling_loop)

    runner = AsyncAgentRunner(_make_config())
    events = []
    async for event in runner.run([{"role": "user", "content": "stream"}]):
        events.append(event)
        runner.cancel()  # cancel after the first event we see

    assert runner.cancelled is True
    # We stopped well before the worker emitted all 50 chunks.
    assert len(events) < 50


_MAX_ITERATIONS = 500


def _make_counting_loop(counter: list[int]):
    """Fake sampling_loop like the real one: many blocking iterations, each calling back."""

    async def counting_sampling_loop(**kwargs):
        output_callback = kwargs["output_callback"]
        for i in range(_MAX_ITERATIONS):
            output_callback({"type": "text", "text": f"step {i}"})
            counter[0] += 1
            time.sleep(0.01)  # stands in for the blocking API call
        return []

    return counting_sampling_loop


async def _assert_worker_stopped(counter: list[int]) -> None:
    """The worker must be well short of its natural end and no longer advancing."""
    await asyncio.sleep(0.1)
    after_stop = counter[0]
    await asyncio.sleep(0.3)
    assert counter[0] == after_stop, "worker thread kept running after the run ended"
    assert after_stop < _MAX_ITERATIONS // 2, (
        f"worker ran {after_stop}/{_MAX_ITERATIONS} iterations after the run ended"
    )


@pytest.mark.anyio
async def test_cancel_stops_worker_thread(monkeypatch: pytest.MonkeyPatch) -> None:
    counter = [0]
    _patch_vendor(monkeypatch, _make_counting_loop(counter))

    runner = AsyncAgentRunner(_make_config())
    async for _ in runner.run([{"role": "user", "content": "go"}]):
        runner.cancel()

    assert runner.cancelled is True
    await _assert_worker_stopped(counter)


@pytest.mark.anyio
async def test_timeout_stops_worker_thread(monkeypatch: pytest.MonkeyPatch) -> None:
    counter = [0]
    _patch_vendor(monkeypatch, _make_counting_loop(counter))

    runner = AsyncAgentRunner(_make_config(timeout=0.2))
    events = [e async for e in runner.run([{"role": "user", "content": "go"}])]

    errors = [e for e in events if e.type == "error"]
    assert len(errors) == 1
    assert "timed out" in errors[0].data["error"].lower()
    await _assert_worker_stopped(counter)


@pytest.mark.anyio
async def test_consumer_close_stops_worker_thread(monkeypatch: pytest.MonkeyPatch) -> None:
    counter = [0]
    _patch_vendor(monkeypatch, _make_counting_loop(counter))

    runner = AsyncAgentRunner(_make_config())
    gen = runner.run([{"role": "user", "content": "go"}])
    async for _ in gen:
        break
    await gen.aclose()

    await _assert_worker_stopped(counter)


def _run_output_callback(block: dict[str, Any]) -> AgentEvent:
    runner = AsyncAgentRunner(_make_config())
    captured: list[AgentEvent] = []
    runner._put_event = captured.append  # type: ignore[method-assign]
    runner._output_callback(cast(Any, block))
    assert len(captured) == 1
    return captured[0]


def test_output_callback_normalises_toolset_block() -> None:
    event = _run_output_callback(
        {
            "type": "tool_use",
            "id": "toolu_1",
            "name": "left_click",
            "toolset_name": "computer",
            "input": {"coordinate": [10, 20], "text": "ctrl"},
        }
    )
    assert event.type == "tool_use"
    assert event.data == {
        "id": "toolu_1",
        "name": "computer",
        "input": {"action": "left_click", "coordinate": [10, 20], "text": "ctrl"},
    }


def test_output_callback_passes_through_old_computer_and_bash() -> None:
    computer = _run_output_callback(
        {
            "type": "tool_use",
            "id": "toolu_2",
            "name": "computer",
            "input": {"action": "left_click", "coordinate": [1, 2]},
        }
    )
    assert computer.data == {
        "id": "toolu_2",
        "name": "computer",
        "input": {"action": "left_click", "coordinate": [1, 2]},
    }
    bash = _run_output_callback(
        {"type": "tool_use", "id": "toolu_3", "name": "bash", "input": {"command": "ls"}}
    )
    assert bash.data == {"id": "toolu_3", "name": "bash", "input": {"command": "ls"}}


@pytest.fixture
def real_vendor(monkeypatch: pytest.MonkeyPatch):
    """Import the real vendored loop and wire vendor_compat to it for one test.

    ``setup_vendor`` is idempotent and may already have run without the vendor on
    sys.path, so we bypass it and restore every module-level value we touch.
    """
    vendor_dir = (
        Path(__file__).resolve().parents[2] / "vendor" / "claude-quickstarts" / "computer-use-demo"
    )
    if not vendor_dir.is_dir():
        pytest.skip(f"vendor package not found at {vendor_dir}")

    existing = {n for n in sys.modules if n.split(".")[0] == "computer_use_demo"}
    monkeypatch.syspath_prepend(str(vendor_dir))
    monkeypatch.setenv("WIDTH", "1024")
    monkeypatch.setenv("HEIGHT", "768")
    loop_mod = importlib.import_module("computer_use_demo.loop")
    computer_mod = importlib.import_module("computer_use_demo.tools.computer")
    original = loop_mod._response_to_params
    monkeypatch.setattr(vendor_compat, "setup_vendor", lambda: None)
    monkeypatch.setattr(vendor_compat, "sampling_loop", loop_mod.sampling_loop)
    monkeypatch.setattr(vendor_compat, "APIProvider", loop_mod.APIProvider)
    monkeypatch.setattr(vendor_compat, "_original_response_to_params", original)
    monkeypatch.setattr(loop_mod, "_response_to_params", vendor_compat._patched_response_to_params)
    yield loop_mod, computer_mod
    for name in [n for n in sys.modules if n.split(".")[0] == "computer_use_demo"]:
        if name not in existing:
            del sys.modules[name]


@pytest.mark.anyio
async def test_real_sampling_loop_toolset_roundtrip(
    monkeypatch: pytest.MonkeyPatch, real_vendor
) -> None:
    """Real vendor loop + toolset: events are normalised, toolset_name round-trips."""
    loop_mod, computer_mod = real_vendor
    from anthropic.types.beta import BetaTextBlock, BetaToolUseBlock

    responses = [
        SimpleNamespace(
            content=[
                BetaToolUseBlock.model_validate(
                    {
                        "type": "tool_use",
                        "id": "toolu_ts1",
                        "name": "screenshot",
                        "toolset_name": "computer",
                        "input": {},
                    }
                )
            ]
        ),
        SimpleNamespace(content=[BetaTextBlock(type="text", text="All done.", citations=None)]),
    ]
    requests: list[list[Any]] = []

    def fake_create(**kwargs: Any) -> Any:
        requests.append(copy.deepcopy(kwargs["messages"]))
        return SimpleNamespace(
            http_response=SimpleNamespace(request=None, status_code=200),
            parse=lambda: responses[len(requests) - 1],
        )

    fake_client = SimpleNamespace(
        beta=SimpleNamespace(
            messages=SimpleNamespace(with_raw_response=SimpleNamespace(create=fake_create))
        )
    )
    monkeypatch.setattr(loop_mod, "Anthropic", lambda **kw: fake_client)

    async def fake_toolset_call(self, **kwargs: Any) -> Any:
        assert kwargs["action"] == "screenshot"
        return computer_mod.ToolResult(output="shot taken")

    monkeypatch.setattr(computer_mod.ComputerToolset20260801, "__call__", fake_toolset_call)

    config = _make_config()
    config.tool_version = "computer_toolset_20260801"
    runner = AsyncAgentRunner(config)
    events = [e async for e in runner.run([{"role": "user", "content": "take a screenshot"}])]

    types = [e.type for e in events]
    assert types == ["tool_use", "tool_result", "text"]
    assert events[0].data == {
        "id": "toolu_ts1",
        "name": "computer",
        "input": {"action": "screenshot"},
    }
    assert events[1].data["tool_use_id"] == "toolu_ts1"
    assert events[1].data["output"] == "shot taken"
    assert events[2].data == {"text": "All done."}

    assert len(requests) == 2
    assistant, user = requests[1][-2], requests[1][-1]
    assert assistant["role"] == "assistant"
    tool_use = assistant["content"][0]
    assert tool_use["type"] == "tool_use"
    assert tool_use["toolset_name"] == "computer"
    assert tool_use["name"] == "screenshot"
    tool_result = user["content"][0]
    assert tool_result["type"] == "tool_result"
    assert tool_result["tool_use_id"] == "toolu_ts1"
    assert tool_result["toolset_name"] == "computer"


class ToolResult(_FakeToolResult):
    pass


class ToolFailure(_FakeToolResult):
    pass


def _result_event(name: str, result: Any) -> AgentEvent:
    runner = AsyncAgentRunner(_make_config())
    events: list[AgentEvent] = []
    runner._put_event = events.append  # type: ignore[method-assign]
    runner._output_callback(cast(Any, {"type": "tool_use", "id": "t1", "name": name, "input": {}}))
    runner._tool_output_callback(result, "t1")
    return events[-1]


def test_bash_stderr_is_output_not_error() -> None:
    event = _result_event(
        "bash", ToolResult(output="started", error="[129] Sandbox: EPERM\nnotice")
    )
    assert event.data["output"] == "started\nstderr: [129] Sandbox: EPERM\nstderr: notice"
    assert event.data["error"] is None


def test_bash_stderr_without_stdout() -> None:
    event = _result_event("bash", ToolResult(output="", error="noise"))
    assert event.data["output"] == "stderr: noise"
    assert event.data["error"] is None


def test_bash_tool_failure_stays_error() -> None:
    event = _result_event("bash", ToolFailure(output="", error="timed out"))
    assert event.data["error"] == "timed out"
    assert "stderr" not in event.data["output"]


def test_computer_error_stays_error() -> None:
    event = _result_event("computer", ToolResult(output="", error="element not found"))
    assert event.data["error"] == "element not found"
    assert event.data["output"] == ""
