"""Tests for the mock agent runner."""

import pytest
from app.agents.mock_runner import (
    MockAgentRunner,
    _calculator_scenario,
    _default_scenario,
    _select_scenario,
    _text_editor_scenario,
    _tool_use_id,
)
from app.agents.runner import AgentEvent, AgentRunConfig


def _make_config() -> AgentRunConfig:
    return AgentRunConfig(
        model="claude-haiku-4-5-20251001",
        api_key="fake-key",
        tool_version="computer_use_20250124",
    )


# ---------------------------------------------------------------------------
# Scenario selection
# ---------------------------------------------------------------------------


class TestScenarioSelection:
    def test_calculator_keywords(self) -> None:
        for keyword in ["calculator", "calc", "compute", "multiply", "math"]:
            msgs = [{"role": "user", "content": f"Open {keyword} and test"}]
            scenario = _select_scenario(msgs)
            assert scenario.name == "calculator", f"'{keyword}' should select calculator"

    def test_editor_keywords(self) -> None:
        for keyword in ["editor", "text", "write", "save", "file", "nano"]:
            msgs = [{"role": "user", "content": f"Open {keyword} and test"}]
            scenario = _select_scenario(msgs)
            assert scenario.name == "text_editor", f"'{keyword}' should select text_editor"

    def test_default_fallback(self) -> None:
        msgs = [{"role": "user", "content": "Do something random"}]
        scenario = _select_scenario(msgs)
        assert scenario.name == "default"

    def test_case_insensitive(self) -> None:
        msgs = [{"role": "user", "content": "Open CALCULATOR"}]
        scenario = _select_scenario(msgs)
        assert scenario.name == "calculator"

    def test_uses_last_user_message(self) -> None:
        msgs = [
            {"role": "user", "content": "Open calculator"},
            {"role": "assistant", "content": "Sure"},
            {"role": "user", "content": "Now open text editor"},
        ]
        scenario = _select_scenario(msgs)
        assert scenario.name == "text_editor"

    def test_handles_content_as_list(self) -> None:
        msgs = [
            {
                "role": "user",
                "content": [{"type": "text", "text": "open calculator"}],
            }
        ]
        scenario = _select_scenario(msgs)
        assert scenario.name == "calculator"

    def test_empty_messages(self) -> None:
        scenario = _select_scenario([])
        assert scenario.name == "default"

    def test_no_user_messages(self) -> None:
        msgs = [{"role": "assistant", "content": "Hello"}]
        scenario = _select_scenario(msgs)
        assert scenario.name == "default"

    def test_word_boundary_matching(self) -> None:
        # \bfile\b matches the standalone word, not the "file" inside "profile".
        msgs = [{"role": "user", "content": "update the profile page"}]
        assert _select_scenario(msgs).name == "default"

        msgs = [{"role": "user", "content": "save the file please"}]
        scenario = _select_scenario(msgs)
        assert scenario.name == "text_editor"


# ---------------------------------------------------------------------------
# Scenario structure
# ---------------------------------------------------------------------------


class TestScenarioStructure:
    def test_calculator_scenario_valid(self) -> None:
        s = _calculator_scenario()
        assert s.name == "calculator"
        assert len(s.steps) > 0

        types = [step.event.type for step in s.steps]
        assert "thinking" in types
        assert "tool_use" in types
        assert "tool_result" in types
        assert "text" in types

    def test_text_editor_scenario_valid(self) -> None:
        s = _text_editor_scenario()
        assert s.name == "text_editor"
        assert len(s.steps) > 0

        types = [step.event.type for step in s.steps]
        assert "thinking" in types
        assert "tool_use" in types

    def test_default_scenario_valid(self) -> None:
        s = _default_scenario()
        assert s.name == "default"
        assert len(s.steps) > 0

    def test_all_steps_have_positive_delays(self) -> None:
        for factory in [_calculator_scenario, _text_editor_scenario, _default_scenario]:
            scenario = factory()
            for step in scenario.steps:
                assert step.delay > 0, f"{scenario.name} has step with delay={step.delay}"

    def test_tool_use_and_result_ids_match(self) -> None:
        """Every tool_use event's ID should have a matching tool_result."""
        for factory in [_calculator_scenario, _text_editor_scenario, _default_scenario]:
            scenario = factory()
            tool_use_ids = []
            tool_result_ids = []
            for step in scenario.steps:
                if step.event.type == "tool_use":
                    tool_use_ids.append(step.event.data.get("id"))
                elif step.event.type == "tool_result":
                    tool_result_ids.append(step.event.data.get("tool_use_id"))
            assert set(tool_use_ids) == set(tool_result_ids), (
                f"{scenario.name}: tool_use IDs {tool_use_ids} != tool_result IDs {tool_result_ids}"
            )

    def test_scenarios_generate_unique_ids(self) -> None:
        """Two calls to the same factory should generate different IDs."""
        s1 = _calculator_scenario()
        s2 = _calculator_scenario()
        ids1 = {step.event.data.get("id") for step in s1.steps if step.event.type == "tool_use"}
        ids2 = {step.event.data.get("id") for step in s2.steps if step.event.type == "tool_use"}
        assert ids1.isdisjoint(ids2), "Two scenario instances share tool_use IDs"


# ---------------------------------------------------------------------------
# Tool use ID generation
# ---------------------------------------------------------------------------


class TestToolUseId:
    def test_format(self) -> None:
        tid = _tool_use_id()
        assert tid.startswith("toolu_")
        assert len(tid) == 30  # "toolu_" (6) + 24 hex chars

    def test_uniqueness(self) -> None:
        ids = {_tool_use_id() for _ in range(100)}
        assert len(ids) == 100


# ---------------------------------------------------------------------------
# MockAgentRunner
# ---------------------------------------------------------------------------


@pytest.mark.anyio
async def test_runner_yields_all_events() -> None:
    """Runner should yield every event from the selected scenario."""
    config = _make_config()
    runner = MockAgentRunner(config)
    messages = [{"role": "user", "content": "Open calculator and compute 42 * 37"}]

    events = []
    async for event in runner.run(messages):
        events.append(event)

    scenario = _calculator_scenario()
    assert len(events) == len(scenario.steps)


@pytest.mark.anyio
async def test_runner_events_are_agent_events() -> None:
    config = _make_config()
    runner = MockAgentRunner(config)
    messages = [{"role": "user", "content": "open calculator"}]

    async for event in runner.run(messages):
        assert isinstance(event, AgentEvent)
        assert isinstance(event.type, str)
        assert isinstance(event.data, dict)


@pytest.mark.anyio
async def test_runner_collects_text_blocks() -> None:
    config = _make_config()
    runner = MockAgentRunner(config)
    messages = [{"role": "user", "content": "open calculator"}]

    async for _ in runner.run(messages):
        pass

    text_blocks = [
        b for b in runner.collected_blocks if isinstance(b, dict) and b.get("type") == "text"
    ]
    assert len(text_blocks) > 0
    for block in text_blocks:
        assert "text" in block
        assert isinstance(block["text"], str)


@pytest.mark.anyio
async def test_runner_collects_tool_use_blocks() -> None:
    config = _make_config()
    runner = MockAgentRunner(config)
    messages = [{"role": "user", "content": "open calculator"}]

    async for _ in runner.run(messages):
        pass

    tool_blocks = [
        b for b in runner.collected_blocks if isinstance(b, dict) and b.get("type") == "tool_use"
    ]
    assert len(tool_blocks) > 0
    for block in tool_blocks:
        assert "id" in block
        assert "name" in block
        assert "input" in block


@pytest.mark.anyio
async def test_runner_event_order_preserved() -> None:
    """Events should arrive in the same order as scenario steps."""
    config = _make_config()
    runner = MockAgentRunner(config)
    messages = [{"role": "user", "content": "open calculator"}]

    event_types = []
    async for event in runner.run(messages):
        event_types.append(event.type)

    scenario = _calculator_scenario()
    expected_types = [step.event.type for step in scenario.steps]
    assert event_types == expected_types


@pytest.mark.anyio
async def test_runner_timing_is_nonzero(monkeypatch: pytest.MonkeyPatch) -> None:
    """At delay_scale 1.0, events take measurable time (delays are applied).

    The suite-wide autouse fixture forces MOCK_DELAY_SCALE=0 for speed, so we
    remove it here and pin the config to realistic timing. This is the ONE test
    that intentionally exercises non-zero delays.
    """
    import time

    # _delay_scale() only consults the env var when config.delay_scale == 1.0,
    # so clear the fixture's override to let the realistic config take effect.
    monkeypatch.delenv("MOCK_DELAY_SCALE", raising=False)

    config = _make_config()
    config.delay_scale = 1.0
    runner = MockAgentRunner(config)
    # Use default scenario (shorter)
    messages = [{"role": "user", "content": "do something"}]

    start = time.monotonic()
    async for _ in runner.run(messages):
        pass
    elapsed = time.monotonic() - start

    # Default scenario has ~4.3s of delays; allow some tolerance
    assert elapsed > 1.0, f"Elapsed {elapsed:.2f}s is too fast — delays not applied"


@pytest.mark.anyio
async def test_runner_timing_is_fast_at_scale_zero(monkeypatch: pytest.MonkeyPatch) -> None:
    """At delay_scale 0, the scripted run completes near-instantly."""
    import time

    monkeypatch.delenv("MOCK_DELAY_SCALE", raising=False)

    config = _make_config()
    config.delay_scale = 0.0
    runner = MockAgentRunner(config)
    messages = [{"role": "user", "content": "open calculator and compute"}]

    start = time.monotonic()
    async for _ in runner.run(messages):
        pass
    elapsed = time.monotonic() - start

    assert elapsed < 0.5, f"Elapsed {elapsed:.2f}s — delays should be skipped at scale 0"


@pytest.mark.anyio
async def test_runner_to_json_serializable() -> None:
    """All events should be JSON-serializable via to_json()."""
    import json

    config = _make_config()
    runner = MockAgentRunner(config)
    messages = [{"role": "user", "content": "open calculator"}]

    async for event in runner.run(messages):
        json_str = event.to_json()
        parsed = json.loads(json_str)
        assert parsed["type"] == event.type
        assert parsed["data"] == event.data
