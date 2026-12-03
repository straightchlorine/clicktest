"""API-key authentication dependency.

In mock mode (or when no api_access_key is configured) the API runs in open
demo mode and no key is required. Otherwise endpoints guarded by
``require_api_key`` must present a matching ``X-API-Key`` header.
"""

from fastapi import Header, HTTPException, status

from app.config import settings


async def require_api_key(x_api_key: str | None = Header(default=None)) -> None:
    """Validate the X-API-Key header unless running in open/demo mode."""
    # Open mode: mock demos and unconfigured deployments need no key.
    if settings.mock_mode or not settings.api_access_key:
        return

    if x_api_key != settings.api_access_key:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or missing API key",
        )
