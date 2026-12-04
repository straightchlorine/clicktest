"""Mock agent runner for zero-cost demos and testing.

Emits scripted, realistic-looking AgentEvents with deliberate delays
to simulate a real computer-use agent — without calling any API.
"""

import asyncio
import logging
import os
import re
from dataclasses import dataclass, field
from typing import Any, AsyncGenerator
from uuid import uuid4

from anthropic.types.beta import BetaContentBlockParam

from app.agents.runner import AgentEvent, AgentRunConfig

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Scenario data structures
# ---------------------------------------------------------------------------


@dataclass
class MockStep:
    """A single event with a preceding delay."""

    delay: float
    event: AgentEvent


@dataclass
class MockScenario:
    """A named sequence of mock steps."""

    name: str
    steps: list[MockStep] = field(default_factory=list)


# ---------------------------------------------------------------------------
# Built-in scenarios
# ---------------------------------------------------------------------------


def _tool_use_id() -> str:
    return f"toolu_{uuid4().hex[:24]}"


def _calculator_scenario() -> MockScenario:
    """Simulate opening a calculator, computing 42 * 37, verifying 1554."""
    tid1 = _tool_use_id()
    tid2 = _tool_use_id()
    tid3 = _tool_use_id()
    tid4 = _tool_use_id()
    tid5 = _tool_use_id()
    tid6 = _tool_use_id()

    return MockScenario(
        name="calculator",
        steps=[
            MockStep(
                0.8,
                AgentEvent(
                    type="thinking",
                    data={
                        "thinking": (
                            "I need to open the calculator application and "
                            "compute 42 * 37. Let me take a screenshot first "
                            "to see the current desktop state."
                        )
                    },
                ),
            ),
            MockStep(
                0.5,
                AgentEvent(
                    type="tool_use",
                    data={
                        "id": tid1,
                        "name": "computer",
                        "input": {"action": "screenshot"},
                    },
                ),
            ),
            MockStep(
                1.2,
                AgentEvent(
                    type="tool_result",
                    data={
                        "tool_use_id": tid1,
                        "output": "Screenshot captured (1920x1080)",
                        "error": None,
                    },
                ),
            ),
            MockStep(
                0.6,
                AgentEvent(
                    type="text",
                    data={
                        "text": (
                            "I can see the desktop with a taskbar at the bottom. "
                            "I'll open the calculator application."
                        )
                    },
                ),
            ),
            MockStep(
                0.4,
                AgentEvent(
                    type="tool_use",
                    data={
                        "id": tid2,
                        "name": "computer",
                        "input": {
                            "action": "mouse_move",
                            "coordinate": [42, 1058],
                        },
                    },
                ),
            ),
            MockStep(
                0.3,
                AgentEvent(
                    type="tool_result",
                    data={
                        "tool_use_id": tid2,
                        "output": "Mouse moved to (42, 1058)",
                        "error": None,
                    },
                ),
            ),
            MockStep(
                0.4,
                AgentEvent(
                    type="tool_use",
                    data={
                        "id": tid3,
                        "name": "computer",
                        "input": {"action": "left_click", "coordinate": [42, 1058]},
                    },
                ),
            ),
            MockStep(
                1.5,
                AgentEvent(
                    type="tool_result",
                    data={
                        "tool_use_id": tid3,
                        "output": "Clicked at (42, 1058) — application menu opened",
                        "error": None,
                    },
                ),
            ),
            MockStep(
                0.5,
                AgentEvent(
                    type="text",
                    data={
                        "text": (
                            "The application menu is open. I'll click on the "
                            "Calculator entry to launch it."
                        )
                    },
                ),
            ),
            MockStep(
                0.4,
                AgentEvent(
                    type="tool_use",
                    data={
                        "id": tid4,
                        "name": "computer",
                        "input": {"action": "left_click", "coordinate": [120, 920]},
                    },
                ),
            ),
            MockStep(
                1.8,
                AgentEvent(
                    type="tool_result",
                    data={
                        "tool_use_id": tid4,
                        "output": "Clicked at (120, 920) — Calculator launched",
                        "error": None,
                    },
                ),
            ),
            MockStep(
                0.6,
                AgentEvent(
                    type="text",
                    data={
                        "text": (
                            "Calculator is open. Now I'll type the expression "
                            "'42 * 37' using the keyboard."
                        )
                    },
                ),
            ),
            MockStep(
                0.3,
                AgentEvent(
                    type="tool_use",
                    data={
                        "id": tid5,
                        "name": "computer",
                        "input": {"action": "type", "text": "42 * 37\n"},
                    },
                ),
            ),
            MockStep(
                1.0,
                AgentEvent(
                    type="tool_result",
                    data={
                        "tool_use_id": tid5,
                        "output": "Typed '42 * 37' and pressed Enter",
                        "error": None,
                    },
                ),
            ),
            MockStep(
                0.8,
                AgentEvent(
                    type="tool_use",
                    data={
                        "id": tid6,
                        "name": "computer",
                        "input": {"action": "screenshot"},
                    },
                ),
            ),
            MockStep(
                1.2,
                AgentEvent(
                    type="tool_result",
                    data={
                        "tool_use_id": tid6,
                        "output": "Screenshot captured (1920x1080)",
                        "error": None,
                    },
                ),
            ),
            MockStep(
                0.6,
                AgentEvent(
                    type="text",
                    data={
                        "text": (
                            "The calculator displays 1554, which matches the "
                            "expected result of 42 × 37. Test passed."
                        )
                    },
                ),
            ),
        ],
    )


def _text_editor_scenario() -> MockScenario:
    """Simulate opening a text editor, typing content, and saving."""
    tid1 = _tool_use_id()
    tid2 = _tool_use_id()
    tid3 = _tool_use_id()
    tid4 = _tool_use_id()
    tid5 = _tool_use_id()

    return MockScenario(
        name="text_editor",
        steps=[
            MockStep(
                0.7,
                AgentEvent(
                    type="thinking",
                    data={
                        "thinking": (
                            "I need to open a text editor, type some content, "
                            "and save the file. Let me start by taking a "
                            "screenshot of the desktop."
                        )
                    },
                ),
            ),
            MockStep(
                0.5,
                AgentEvent(
                    type="tool_use",
                    data={
                        "id": tid1,
                        "name": "computer",
                        "input": {"action": "screenshot"},
                    },
                ),
            ),
            MockStep(
                1.1,
                AgentEvent(
                    type="tool_result",
                    data={
                        "tool_use_id": tid1,
                        "output": "Screenshot captured (1920x1080)",
                        "error": None,
                    },
                ),
            ),
            MockStep(
                0.5,
                AgentEvent(
                    type="text",
                    data={
                        "text": (
                            "I see the desktop. I'll open the terminal and launch a text editor."
                        )
                    },
                ),
            ),
            MockStep(
                0.4,
                AgentEvent(
                    type="tool_use",
                    data={
                        "id": tid2,
                        "name": "computer",
                        "input": {"action": "left_click", "coordinate": [960, 540]},
                    },
                ),
            ),
            MockStep(
                0.8,
                AgentEvent(
                    type="tool_result",
                    data={
                        "tool_use_id": tid2,
                        "output": "Clicked at (960, 540) — desktop focused",
                        "error": None,
                    },
                ),
            ),
            MockStep(
                0.3,
                AgentEvent(
                    type="tool_use",
                    data={
                        "id": tid3,
                        "name": "computer",
                        "input": {"action": "key", "text": "ctrl+alt+t"},
                    },
                ),
            ),
            MockStep(
                1.5,
                AgentEvent(
                    type="tool_result",
                    data={
                        "tool_use_id": tid3,
                        "output": "Terminal opened",
                        "error": None,
                    },
                ),
            ),
            MockStep(
                0.5,
                AgentEvent(
                    type="text",
                    data={
                        "text": (
                            "Terminal is open. I'll create a test file "
                            "with some content using nano."
                        )
                    },
                ),
            ),
            MockStep(
                0.3,
                AgentEvent(
                    type="tool_use",
                    data={
                        "id": tid4,
                        "name": "computer",
                        "input": {
                            "action": "type",
                            "text": (
                                "echo 'Hello from ClickTest!' > test_output.txt"
                                " && cat test_output.txt\n"
                            ),
                        },
                    },
                ),
            ),
            MockStep(
                1.2,
                AgentEvent(
                    type="tool_result",
                    data={
                        "tool_use_id": tid4,
                        "output": ("Typed command and pressed Enter — file created and displayed"),
                        "error": None,
                    },
                ),
            ),
            MockStep(
                0.6,
                AgentEvent(
                    type="tool_use",
                    data={
                        "id": tid5,
                        "name": "computer",
                        "input": {"action": "screenshot"},
                    },
                ),
            ),
            MockStep(
                1.0,
                AgentEvent(
                    type="tool_result",
                    data={
                        "tool_use_id": tid5,
                        "output": "Screenshot captured (1920x1080)",
                        "error": None,
                    },
                ),
            ),
            MockStep(
                0.5,
                AgentEvent(
                    type="text",
                    data={
                        "text": (
                            "The terminal shows 'Hello from ClickTest!' — "
                            "the file was created and verified successfully. "
                            "Test passed."
                        )
                    },
                ),
            ),
        ],
    )


def _default_scenario() -> MockScenario:
    """Generic desktop interaction for unmatched prompts."""
    tid1 = _tool_use_id()
    tid2 = _tool_use_id()
    tid3 = _tool_use_id()

    return MockScenario(
        name="default",
        steps=[
            MockStep(
                0.7,
                AgentEvent(
                    type="thinking",
                    data={
                        "thinking": (
                            "Let me take a screenshot to see the current "
                            "state of the desktop and proceed with the task."
                        )
                    },
                ),
            ),
            MockStep(
                0.4,
                AgentEvent(
                    type="tool_use",
                    data={
                        "id": tid1,
                        "name": "computer",
                        "input": {"action": "screenshot"},
                    },
                ),
            ),
            MockStep(
                1.0,
                AgentEvent(
                    type="tool_result",
                    data={
                        "tool_use_id": tid1,
                        "output": "Screenshot captured (1920x1080)",
                        "error": None,
                    },
                ),
            ),
            MockStep(
                0.5,
                AgentEvent(
                    type="text",
                    data={
                        "text": "I can see the desktop environment. "
                        "Proceeding with the requested task."
                    },
                ),
            ),
            MockStep(
                0.4,
                AgentEvent(
                    type="tool_use",
                    data={
                        "id": tid2,
                        "name": "computer",
                        "input": {"action": "left_click", "coordinate": [500, 400]},
                    },
                ),
            ),
            MockStep(
                0.8,
                AgentEvent(
                    type="tool_result",
                    data={
                        "tool_use_id": tid2,
                        "output": "Clicked at (500, 400)",
                        "error": None,
                    },
                ),
            ),
            MockStep(
                0.5,
                AgentEvent(
                    type="tool_use",
                    data={
                        "id": tid3,
                        "name": "computer",
                        "input": {"action": "screenshot"},
                    },
                ),
            ),
            MockStep(
                1.0,
                AgentEvent(
                    type="tool_result",
                    data={
                        "tool_use_id": tid3,
                        "output": "Screenshot captured (1920x1080)",
                        "error": None,
                    },
                ),
            ),
            MockStep(
                0.5,
                AgentEvent(
                    type="text",
                    data={
                        "text": "Task completed successfully. "
                        "The interaction was performed as requested."
                    },
                ),
            ),
        ],
    )


# Keyword → scenario factory
_SCENARIO_REGISTRY: dict[str, Any] = {
    "calculator": _calculator_scenario,
    "calc": _calculator_scenario,
    "multiply": _calculator_scenario,
    "compute": _calculator_scenario,
    "math": _calculator_scenario,
    "editor": _text_editor_scenario,
    "text": _text_editor_scenario,
    "write": _text_editor_scenario,
    "save": _text_editor_scenario,
    "file": _text_editor_scenario,
    "nano": _text_editor_scenario,
}


def _select_scenario(messages: list[dict[str, Any]]) -> MockScenario:
    """Pick a scenario based on keywords in the most recent user message."""
    last_user_content = ""
    for msg in reversed(messages):
        if msg.get("role") == "user":
            content = msg.get("content", "")
            if isinstance(content, str):
                last_user_content = content.lower()
            elif isinstance(content, list):
                for block in content:
                    if isinstance(block, dict) and block.get("type") == "text":
                        last_user_content = block.get("text", "").lower()
                        break
            break

    for keyword, factory in _SCENARIO_REGISTRY.items():
        if re.search(rf"\b{keyword}\b", last_user_content):
            return factory()

    return _default_scenario()


# ---------------------------------------------------------------------------
# MockAgentRunner
# ---------------------------------------------------------------------------


class MockAgentRunner:
    """Emits scripted AgentEvents with realistic timing — no API calls."""

    def __init__(self, config: AgentRunConfig) -> None:
        self.config = config
        self._collected_blocks: list[BetaContentBlockParam] = []
        self._cancelled = False

    @property
    def cancelled(self) -> bool:
        """True if cancellation was requested for this run."""
        return self._cancelled

    def cancel(self) -> None:
        """Cooperatively request cancellation.

        Sets a flag that the run loop checks between scripted steps so the mock
        run stops promptly, mirroring the real runner's abort behavior.
        """
        self._cancelled = True
        logger.info("Mock agent cancellation requested for session %s", self.config.session_id)

    def _delay_scale(self) -> float:
        """Resolve the delay multiplier (config wins; env var overrides default)."""
        scale = self.config.delay_scale
        if scale == 1.0:
            raw = os.environ.get("MOCK_DELAY_SCALE")
            if raw:
                try:
                    scale = float(raw)
                except ValueError:
                    logger.warning("Invalid MOCK_DELAY_SCALE=%r; using 1.0", raw)
        return max(scale, 0.0)

    async def run(
        self,
        messages: list[Any],
    ) -> AsyncGenerator[AgentEvent, None]:
        """Yield mock events with delays simulating agent execution."""
        scenario = _select_scenario(messages)
        scale = self._delay_scale()
        logger.info(
            "Mock run starting: scenario=%s steps=%d delay_scale=%.2f session=%s",
            scenario.name,
            len(scenario.steps),
            scale,
            self.config.session_id,
        )

        for index, step in enumerate(scenario.steps):
            if self._cancelled:
                logger.info(
                    "Mock run cancelled before step %d (scenario=%s)",
                    index,
                    scenario.name,
                )
                return

            await asyncio.sleep(step.delay * scale)

            if self._cancelled:
                logger.info(
                    "Mock run cancelled after delay at step %d (scenario=%s)",
                    index,
                    scenario.name,
                )
                return

            # Mirror what the real runner does: collect content blocks
            event = step.event
            logger.debug(
                "Mock step %d/%d: %s (scenario=%s)",
                index + 1,
                len(scenario.steps),
                event.type,
                scenario.name,
            )
            # Plain dicts: a BetaContentBlockParam literal would need a cast per field.
            if event.type == "text":
                self._collected_blocks.append(
                    {"type": "text", "text": event.data.get("text", "")}  # type: ignore[arg-type]
                )
            elif event.type == "tool_use":
                self._collected_blocks.append(
                    {  # type: ignore[arg-type]
                        "type": "tool_use",
                        "id": event.data.get("id", ""),
                        "name": event.data.get("name", ""),
                        "input": event.data.get("input", {}),
                    }
                )

            yield event

    @property
    def collected_blocks(self) -> list[BetaContentBlockParam]:
        return self._collected_blocks
