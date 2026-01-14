"""Application configuration."""

from typing import Optional

from pydantic_settings import BaseSettings, SettingsConfigDict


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
    anthropic_default_model: str = "claude-haiku-4-5-20251001"


settings = Settings()
