"""Pytest configuration and fixtures."""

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
