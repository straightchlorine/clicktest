"""Database configuration and session management."""

from collections.abc import AsyncGenerator

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import declarative_base

from app.config import settings

# SQLAlchemy base for all models
Base = declarative_base()

# Create async engine
engine = create_async_engine(
    settings.database_url,
    echo=settings.debug,
    future=True,
    pool_pre_ping=True,
)

# Create session factory
AsyncSessionLocal = async_sessionmaker(
    engine,
    class_=AsyncSession,
    expire_on_commit=False,
)


async def get_session() -> AsyncGenerator[AsyncSession, None]:
    """Get a database session for dependency injection."""
    async with AsyncSessionLocal() as session:
        yield session


def load_models() -> None:
    """Load all models to register them with Base metadata."""
    # Import models to ensure they're registered with Base
    from app.models.message import Message  # noqa: F401  # type: ignore[reportUnusedImport]
    from app.models.session import Session  # noqa: F401  # type: ignore[reportUnusedImport]
    from app.models.tool_call import ToolCall  # noqa: F401  # type: ignore[reportUnusedImport]


async def init_db() -> None:
    """Initialize database tables."""
    # Ensure models are loaded before creating tables
    load_models()
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)


async def close_db() -> None:
    """Close database connection."""
    await engine.dispose()
