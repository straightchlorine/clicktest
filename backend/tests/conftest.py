"""Pytest configuration and fixtures."""

import os
from collections.abc import AsyncGenerator, Generator

import pytest
from app.database import Base, get_session
from app.main import create_app
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)


@pytest.fixture(scope="session")
def anyio_backend() -> str:
    """Pin AnyIO to asyncio so @pytest.mark.anyio tests never need trio.

    Without this fixture, AnyIO parametrizes ``anyio`` tests over every
    installed backend; the suite only works today because trio happens to be
    absent. Declaring it explicitly removes that implicit dependency.
    """
    return "asyncio"


@pytest.fixture(autouse=True)
def _fast_mock_delays() -> Generator[None, None, None]:
    """Make scripted mock delays instant for the whole suite.

    The MockAgentRunner resolves ``MOCK_DELAY_SCALE`` from the environment when
    its config delay_scale is the default 1.0. Forcing 0 here keeps the
    mock-driven tests from spending real wall-clock seconds in
    ``asyncio.sleep``. Tests that explicitly want realistic timing set
    ``AgentRunConfig.delay_scale`` (which wins over the env var).
    """
    previous = os.environ.get("MOCK_DELAY_SCALE")
    os.environ["MOCK_DELAY_SCALE"] = "0"
    try:
        yield
    finally:
        if previous is None:
            os.environ.pop("MOCK_DELAY_SCALE", None)
        else:
            os.environ["MOCK_DELAY_SCALE"] = previous


@pytest.fixture
async def test_db_engine() -> AsyncGenerator[AsyncEngine, None]:
    """Create test database engine."""
    # Use in-memory SQLite for testing
    # Use journal_mode=WAL for better concurrent access handling
    engine = create_async_engine(
        "sqlite+aiosqlite:///:memory:",
        connect_args={
            "check_same_thread": False,
            "timeout": 10.0,  # 10 second timeout for concurrent operations
        },
        echo=False,
        pool_pre_ping=True,  # Verify connection before using
    )

    # Create tables
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    yield engine

    await engine.dispose()


@pytest.fixture
async def test_db(test_db_engine: AsyncEngine) -> AsyncGenerator[AsyncSession, None]:
    """Create test database session."""
    # Create session factory
    test_session_local = async_sessionmaker(
        test_db_engine, class_=AsyncSession, expire_on_commit=False
    )

    async with test_session_local() as session:
        yield session


@pytest.fixture
def app(test_db_engine: AsyncEngine) -> Generator[FastAPI, None, None]:
    """Create FastAPI test app with dependency override."""
    app = create_app()

    # Create session factory for the app
    test_session_local = async_sessionmaker(
        test_db_engine,
        class_=AsyncSession,
        expire_on_commit=False,
    )

    # Override dependency injection to create a new session per request
    async def override_get_session():
        async with test_session_local() as session:
            yield session

    app.dependency_overrides[get_session] = override_get_session

    yield app

    app.dependency_overrides.clear()


@pytest.fixture
async def client(app: FastAPI) -> AsyncGenerator[AsyncClient, None]:
    """Create async HTTP client for testing."""
    async with AsyncClient(
        transport=ASGITransport(app=app),
        base_url="http://test",
    ) as ac:
        yield ac
