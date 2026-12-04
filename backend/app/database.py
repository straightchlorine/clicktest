"""Database configuration and session management."""

from collections.abc import AsyncGenerator
from typing import Any

from sqlalchemy import event
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import declarative_base

from app.config import settings

Base = declarative_base()

_is_sqlite = settings.database_url.startswith("sqlite")
# In-memory DBs (used by tests) can't use WAL and don't need a busy_timeout.
_is_memory_sqlite = _is_sqlite and ":memory:" in settings.database_url

# For aiosqlite, `timeout` (seconds) maps to SQLite's busy_timeout: how long a
# connection waits on a locked DB before raising "database is locked". Crucial
# for the parallel-sessions demo where many sessions commit concurrently.
_connect_args = {"timeout": 30.0} if _is_sqlite and not _is_memory_sqlite else {}

engine = create_async_engine(
    settings.database_url,
    echo=settings.debug,
    future=True,
    pool_pre_ping=True,
    connect_args=_connect_args,
    # aiosqlite holds one connection per database file, so pool_size and
    # max_overflow have nothing to size; they are left out.
)


if _is_sqlite and not _is_memory_sqlite:

    @event.listens_for(engine.sync_engine, "connect")
    def _set_sqlite_pragmas(  # pyright: ignore[reportUnusedFunction]
        dbapi_connection: Any, _connection_record: Any
    ) -> None:
        """Enable WAL + relaxed sync + a busy timeout on every new connection.

        WAL allows readers and a writer to proceed concurrently and dramatically
        reduces 'database is locked' errors under parallel sessions. WAL is not
        supported on :memory: databases (guarded above). PRAGMAs run per
        connection, so they are registered on the connect event.
        """
        cursor = dbapi_connection.cursor()
        try:
            cursor.execute("PRAGMA journal_mode=WAL")
            cursor.execute("PRAGMA synchronous=NORMAL")
            cursor.execute("PRAGMA busy_timeout=30000")
        finally:
            cursor.close()


AsyncSessionLocal = async_sessionmaker(
    engine,
    class_=AsyncSession,
    expire_on_commit=False,
)


async def get_session() -> AsyncGenerator[AsyncSession, None]:
    async with AsyncSessionLocal() as session:
        yield session


def load_models() -> None:
    # Importing a model registers its table on Base.metadata; no name is used here.
    from app.models.message import Message  # noqa: F401  # type: ignore[reportUnusedImport]
    from app.models.session import Session  # noqa: F401  # type: ignore[reportUnusedImport]
    from app.models.tool_call import ToolCall  # noqa: F401  # type: ignore[reportUnusedImport]


async def init_db() -> None:
    load_models()
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)


async def close_db() -> None:
    await engine.dispose()
