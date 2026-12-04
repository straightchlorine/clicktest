"""Session management service."""

from datetime import datetime, timezone
from typing import TYPE_CHECKING
from uuid import uuid4

from sqlalchemy import CursorResult, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.session import Session, SessionStatus
from app.schemas.session import SessionCreate, SessionUpdate

if TYPE_CHECKING:
    from app.models.message import Message


class SessionService:
    def __init__(self, db_session: AsyncSession):
        self.db = db_session

    async def create_session(self, data: SessionCreate) -> Session:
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
        stmt = select(Session)
        if status:
            stmt = stmt.where(Session.status == status)

        count_stmt = select(func.count()).select_from(Session)
        if status:
            count_stmt = count_stmt.where(Session.status == status)
        total = await self.db.scalar(count_stmt) or 0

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

        stmt = (
            select(Session).where(Session.id == session_id).options(selectinload(Session.messages))
        )
        result = await self.db.execute(stmt)
        return result.scalar_one_or_none()

    async def delete_session(self, session_id: str) -> bool:
        from sqlalchemy import delete

        from app.models.message import Message
        from app.models.tool_call import ToolCall

        # SQLite ignores ON DELETE CASCADE unless foreign keys are switched on
        # per connection, and a bulk DELETE skips the ORM cascade, so the
        # children are deleted explicitly. One transaction; the session row's
        # rowcount decides which of several concurrent deletes succeeded.
        message_ids = select(Message.id).where(Message.session_id == session_id)
        await self.db.execute(delete(ToolCall).where(ToolCall.message_id.in_(message_ids)))
        await self.db.execute(delete(Message).where(Message.session_id == session_id))

        result = await self.db.execute(delete(Session).where(Session.id == session_id))
        await self.db.commit()

        assert isinstance(result, CursorResult)
        return result.rowcount > 0

    async def get_message(self, message_id: str) -> "Message | None":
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
        session = await self.get_session(session_id)
        if not session:
            return []
        return session.messages[skip : skip + limit]
