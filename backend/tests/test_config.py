"""Tests for model / tool-version configuration."""

from app.config import DEFAULT_TOOL_VERSION, MODEL_TO_TOOL_VERSION, Settings


def _settings(**kwargs) -> Settings:
    return Settings(_env_file=None, **kwargs)  # type: ignore[call-arg]


def test_default_model_dev_and_prod(monkeypatch) -> None:
    monkeypatch.delenv("ANTHROPIC_DEFAULT_MODEL", raising=False)
    assert _settings(environment="dev").get_default_model() == "claude-haiku-5-5"
    assert _settings(environment="prod").get_default_model() == "claude-opus-5-5"


def test_default_model_override(monkeypatch) -> None:
    monkeypatch.delenv("ANTHROPIC_DEFAULT_MODEL", raising=False)
    s = _settings(environment="prod", anthropic_default_model="claude-sonnet-5-5")
    assert s.get_default_model() == "claude-sonnet-5-5"


def test_tool_version_per_model_group() -> None:
    assert MODEL_TO_TOOL_VERSION["claude-opus-5-5"] == "computer_toolset_20260801"
    assert MODEL_TO_TOOL_VERSION["claude-opus-5"] == "computer_use_20251124"
    assert MODEL_TO_TOOL_VERSION["claude-haiku-4-5-20251001"] == "computer_use_20250124"


def test_unknown_model_gets_default_tool_version() -> None:
    assert DEFAULT_TOOL_VERSION == "computer_toolset_20260801"
    assert MODEL_TO_TOOL_VERSION.get("claude-unknown-9", DEFAULT_TOOL_VERSION) == (
        "computer_toolset_20260801"
    )
