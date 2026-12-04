"""Main FastAPI application."""

import asyncio
import ctypes
import logging
import os
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.agents.displays import display_pool
from app.api import api_router
from app.config import settings
from app.database import close_db, init_db
from app.middleware.rate_limit import RateLimitMiddleware


@asynccontextmanager
async def lifespan(app: FastAPI):
    log_level = logging.DEBUG if settings.debug else logging.INFO
    logging.basicConfig(
        level=log_level,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )

    await init_db()
    # Settings are already loaded; keep the secrets out of every process the agent can launch.
    os.environ.pop("ANTHROPIC_API_KEY", None)
    os.environ.pop("API_ACCESS_KEY", None)

    # The initial environment block stays readable via /proc/<pid>/environ by the agent's shell
    # (same user); PR_SET_DUMPABLE=0 makes it, and /proc/<pid>/mem, unreadable.
    try:
        ctypes.CDLL(None).prctl(4, 0)
    except (OSError, AttributeError):
        logging.getLogger(__name__).debug("prctl(PR_SET_DUMPABLE) unavailable")

    if not settings.mock_mode:
        await asyncio.to_thread(display_pool.start)

    if settings.mock_mode:
        logging.getLogger(__name__).info("Mock mode enabled — no API key required")
    elif not settings.anthropic_api_key:
        logging.getLogger(__name__).warning("ANTHROPIC_API_KEY not set — agent execution will fail")

    yield
    await asyncio.to_thread(display_pool.shutdown)
    await close_db()


def create_app() -> FastAPI:
    app = FastAPI(
        title=settings.app_name,
        version=settings.app_version,
        debug=settings.debug,
        lifespan=lifespan,
    )

    # Middleware order matters: in Starlette the LAST added middleware is the
    # OUTERMOST layer. Add the rate limiter FIRST and CORS LAST so that CORS
    # wraps the rate limiter — a 429 short-circuit response then still carries
    # the Access-Control-Allow-Origin header the browser needs.
    rate_limit_max = (
        settings.rate_limit_max_requests * 100
        if settings.mock_mode
        else settings.rate_limit_max_requests
    )
    app.add_middleware(
        RateLimitMiddleware,
        max_requests=rate_limit_max,
        window_seconds=settings.rate_limit_window_seconds,
    )

    # Never pair a wildcard origin with credentials (Starlette reflects the
    # Origin header, which is a CSRF vector). Use the explicit allowlist in
    # every environment.
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    app.include_router(api_router)

    @app.get("/health")
    async def health_check() -> dict[str, str]:  # type: ignore[reportUnusedFunction]
        return {
            "status": "ok",
            "app": settings.app_name,
            "version": settings.app_version,
        }

    @app.get("/api/config")
    async def get_config() -> dict[str, object]:  # type: ignore[reportUnusedFunction]
        """Public configuration for the frontend."""
        return {
            "mock_mode": settings.mock_mode,
            "environment": settings.environment,
            "model": None if settings.mock_mode else settings.get_default_model(),
            "max_displays": settings.max_displays,
        }

    return app


app = create_app()
