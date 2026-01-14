"""Session management service."""

from datetime import datetime, timezone
from typing import TYPE_CHECKING
from uuid import uuid4

from sqlalchemy import CursorResult, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.session import Session, SessionStatus
from app.schemas.session import SessionCreate, SessionUpdate

if TYPE_CHECKING:
    from app.models.message import Message


class SessionService:
    """Service for managing chat sessions."""

    def __init__(self, db_session: AsyncSession):
        """Initialize service with database session."""
        self.db = db_session

    async def create_session(self, data: SessionCreate) -> Session:
        """Create a new session."""
        now = datetime.now(timezone.utc)
        session = Session(
            id=str(uuid4()),
            title=data.title,
            status=SessionStatus.ACTIVE.value,
            created_at=now,
            updated_at=now,
        )
        self.db.add(session)
        await self.db.commit()

        return session

    async def get_session(self, session_id: str) -> Session | None:
        """Get session by ID with eager-loaded messages."""
        from sqlalchemy.orm import selectinload

        stmt = (
            select(Session).where(Session.id == session_id).options(selectinload(Session.messages))
        )
        result = await self.db.execute(stmt)
        return result.scalar_one_or_none()

    async def list_sessions(
        self,
        skip: int = 0,
        limit: int = 100,
        status: str | None = None,
    ) -> tuple[list[Session], int]:
        """List sessions with pagination."""
        # Build query
        stmt = select(Session)
        if status:
            stmt = stmt.where(Session.status == status)

        # Get total count
        count_stmt = select(Session)
        if status:
            count_stmt = count_stmt.where(Session.status == status)
        count_result = await self.db.execute(count_stmt)
        total = len(count_result.all())

        # Get paginated results
        stmt = stmt.order_by(Session.created_at.desc())
        stmt = stmt.offset(skip).limit(limit)
        result = await self.db.execute(stmt)
        sessions = result.scalars().all()

        return list(sessions), total

    async def update_session(
        self,
        session_id: str,
        data: SessionUpdate,
    ) -> Session | None:
        """Update session."""
        from sqlalchemy.orm import selectinload

        session = await self.get_session(session_id)
        if not session:
            return None

        if data.title is not None:
            session.title = data.title
        if data.status is not None:
            session.status = data.status
        session.updated_at = datetime.now(timezone.utc)

        await self.db.commit()

        # Re-fetch to ensure we have all relationships properly loaded
        # post commit - safe
        stmt = (
            select(Session).where(Session.id == session_id).options(selectinload(Session.messages))
        )
        result = await self.db.execute(stmt)
        updated_session = result.scalar_one_or_none()

        return updated_session

    async def delete_session(self, session_id: str) -> bool:
        """Delete session."""
        from sqlalchemy import delete

        from app.models.session import Session

        # Atomic delete to avoid race conditions
        stmt = delete(Session).where(Session.id == session_id)
        result = await self.db.execute(stmt)
        await self.db.commit()

        cursor = result
        assert isinstance(cursor, CursorResult)
        return cursor.rowcount > 0

    async def get_message(self, message_id: str) -> "Message | None":
        """Get message by ID with eager-loaded tool calls."""
        from sqlalchemy.orm import selectinload

        from app.models.message import Message

        stmt = (
            select(Message)
            .where(Message.id == message_id)
            .options(selectinload(Message.tool_calls))
        )
        result = await self.db.execute(stmt)
        return result.scalar_one_or_none()

    async def get_session_messages(
        self,
        session_id: str,
        skip: int = 0,
        limit: int = 100,
    ) -> list["Message"]:
        """Get messages for a session."""
        session = await self.get_session(session_id)
        if not session:
            return []

        # Return messages in order
        return session.messages[skip : skip + limit]
