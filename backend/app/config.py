"""Application configuration."""

from typing import Literal, Optional

from pydantic_settings import BaseSettings, SettingsConfigDict

ToolVersion = Literal[
    "computer_use_20241022",
    "computer_use_20250124",
    "computer_use_20250429",
    "computer_use_20251124",
    "computer_toolset_20260801",
]

# Map Claude models to their compatible tool versions (Anthropic API ids only;
# the runner always uses the Anthropic provider).
MODEL_TO_TOOL_VERSION: dict[str, ToolVersion] = {
    # Toolset only
    "claude-fable-5-2": "computer_toolset_20260801",
    "claude-opus-5-5": "computer_toolset_20260801",
    "claude-sonnet-5-5": "computer_toolset_20260801",
    "claude-haiku-5-5": "computer_toolset_20260801",
    # computer_20251124
    "claude-opus-5": "computer_use_20251124",
    "claude-sonnet-5": "computer_use_20251124",
    "claude-opus-4-8": "computer_use_20251124",
    "claude-opus-4-7": "computer_use_20251124",
    "claude-opus-4-6": "computer_use_20251124",
    "claude-sonnet-4-6": "computer_use_20251124",
    "claude-opus-4-5-20251101": "computer_use_20251124",  # deprecated
    # computer_20250124
    "claude-haiku-4-5-20251001": "computer_use_20250124",
}

# Default tool version for models not in the mapping
DEFAULT_TOOL_VERSION: ToolVersion = "computer_toolset_20260801"


class Settings(BaseSettings):
    """Application settings loaded from environment variables."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
    )

    # App
    app_name: str = "ClickTest"
    app_version: str = "0.1.0"
    debug: bool = False
    environment: Literal["dev", "prod"] = "dev"
    mock_mode: bool = False

    # CORS
    cors_origins: list[str] = ["http://localhost:8080", "http://localhost:8000"]

    # Auth — when empty (and in mock mode) the API is open (demo mode).
    api_access_key: str = ""

    # Rate limiting
    rate_limit_max_requests: int = 20
    rate_limit_window_seconds: int = 60
    # Trust X-Forwarded-For only when behind a known reverse proxy.
    rate_limit_trust_proxy: bool = False

    # Database
    database_url: str = "sqlite+aiosqlite:///./clicktest.db"

    # API
    api_host: str = "0.0.0.0"
    api_port: int = 8000

    # noVNC Web Interface
    novnc_host: str = "localhost"
    novnc_port: int = 6080
    # Directory websockify serves; falls back to noVNC's own when absent.
    novnc_web_root: str = "/opt/clicktest-novnc"

    # Per-session virtual desktops (each costs about 100 MB)
    max_displays: int = 4

    # Anthropic API
    anthropic_api_key: Optional[str] = None
    anthropic_default_model: Optional[str] = None

    # Agent execution
    agent_timeout_seconds: float = 300.0
    agent_max_tokens: int = 16384
    agent_max_recent_images: int | None = None
    agent_token_efficient_tools: bool = False

    def get_default_model(self) -> str:
        """Get the default model based on environment.

        - dev: claude-haiku-5-5
        - prod: claude-opus-5-5
        """
        if self.anthropic_default_model:
            return self.anthropic_default_model

        if self.environment == "prod":
            return "claude-opus-5-5"
        else:  # dev
            return "claude-haiku-5-5"


settings = Settings()
