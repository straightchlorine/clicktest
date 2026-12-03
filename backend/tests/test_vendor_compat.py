"""Tests for the vendor compatibility sanitiser."""

from types import SimpleNamespace
from typing import Any

import pytest
from app.agents import vendor_compat


def _sanitise(monkeypatch: pytest.MonkeyPatch, blocks: list[dict[str, Any]]) -> list[Any]:
    monkeypatch.setattr(vendor_compat, "_original_response_to_params", lambda response: blocks)
    return vendor_compat._patched_response_to_params(SimpleNamespace())


def test_sanitiser_keeps_toolset_name_and_drops_other_extras(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    result = _sanitise(
        monkeypatch,
        [
            {
                "type": "tool_use",
                "id": "t1",
                "name": "screenshot",
                "input": {},
                "toolset_name": "computer",
                "caller": {"type": "direct"},
            },
            {
                "type": "tool_use",
                "id": "t2",
                "name": "bash",
                "input": {"command": "ls"},
                "caller": {},
            },
            {"type": "text", "text": "hi"},
        ],
    )
    assert result[0] == {
        "type": "tool_use",
        "id": "t1",
        "name": "screenshot",
        "input": {},
        "toolset_name": "computer",
    }
    assert result[1] == {"type": "tool_use", "id": "t2", "name": "bash", "input": {"command": "ls"}}
    assert result[2] == {"type": "text", "text": "hi"}
