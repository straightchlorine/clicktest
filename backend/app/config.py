"""Application configuration."""

from typing import Literal, Optional

from pydantic_settings import BaseSettings, SettingsConfigDict

ToolVersion = Literal[
    "computer_use_20241022",
    "computer_use_20250124",
    "computer_use_20250429",
    "computer_use_20251124",
]

# Map Claude models to their compatible tool versions
MODEL_TO_TOOL_VERSION: dict[str, ToolVersion] = {
    # Opus 4.5 - Latest zoomable tool (20251124)
    "claude-opus-4-5-20251101": "computer_use_20251124",
    # Opus 4 / Sonnet 4 - Standard tool (20250429)
    "claude-opus-4-1-20250805": "computer_use_20250429",
    "claude-opus-4-20250514": "computer_use_20250429",
    "claude-sonnet-4-20250514": "computer_use_20250429",
    # Sonnet 4.5 / Haiku 4.5 - Enhanced tool (20250124)
    "claude-sonnet-4-5-20250929": "computer_use_20250124",
    "claude-haiku-4-5-20251001": "computer_use_20250124",
    # Bedrock variants
    "anthropic.claude-sonnet-4-5-20250929-v1:0": "computer_use_20250124",
    "anthropic.claude-haiku-4-5-20251001-v1:0": "computer_use_20250124",
    # Vertex variants
    "claude-sonnet-4-5@20250929": "computer_use_20250124",
    "claude-haiku-4-5@20251001": "computer_use_20250124",
}

# Default tool version for models not in the mapping
DEFAULT_TOOL_VERSION: ToolVersion = "computer_use_20250124"


class Settings(BaseSettings):
    """Application settings loaded from environment variables."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
    )

    # App
    app_name: str = "Computer Use Backend"
    app_version: str = "0.1.0"
    debug: bool = False
    environment: Literal["dev", "prod"] = "dev"

    # Database
    database_url: str = "sqlite+aiosqlite:///./computer_use.db"

    # API
    api_host: str = "0.0.0.0"
    api_port: int = 8000
    api_prefix: str = "/api"

    # VNC
    vnc_host: str = "localhost"
    vnc_port: int = 5900

    # noVNC Web Interface
    novnc_host: str = "localhost"
    novnc_port: int = 6080

    # File Management
    files_directory: str = "/app/files"

    # Anthropic API
    anthropic_api_key: Optional[str] = None
    anthropic_default_model: Optional[str] = None

    def get_default_model(self) -> str:
        """Get the default model based on environment.

        - dev: claude-haiku-4-5-20251001 (cheapest, ~$0.11 per test)
        - prod: claude-opus-4-5-20251101 (best quality, ~$2.10 per test)
        """
        if self.anthropic_default_model:
            return self.anthropic_default_model

        if self.environment == "prod":
            return "claude-opus-4-5-20251101"
        else:  # dev
            return "claude-haiku-4-5-20251001"


settings = Settings()
