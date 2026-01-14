"""Tests for service layer."""

import pytest
from sqlalchemy.ext.asyncio import AsyncSession


@pytest.mark.anyio
async def test_create_session_via_service(test_db: AsyncSession) -> None:
    """Test creating session via service."""
    from app.schemas.session import SessionCreate
    from app.services.session import SessionService

    service = SessionService(test_db)
    session_data = SessionCreate(title="Service Test")
    session = await service.create_session(session_data)

    assert session.id
    assert session.title == "Service Test"
    assert session.status == "active"


@pytest.mark.anyio
async def test_update_session_via_service(test_db: AsyncSession) -> None:
    """Test updating session via service."""
    from app.schemas.session import SessionCreate, SessionUpdate
    from app.services.session import SessionService

    service = SessionService(test_db)

    # Create session
    session_data = SessionCreate(title="Original")
    session = await service.create_session(session_data)
    session_id = session.id

    # Update session
    update_data = SessionUpdate(title="Updated", status="completed")
    updated = await service.update_session(session_id, update_data)

    assert updated is not None
    assert updated.title == "Updated"
    assert updated.status == "completed"


@pytest.mark.anyio
async def test_delete_session_via_service(test_db: AsyncSession) -> None:
    """Test deleting session via service."""
    from app.schemas.session import SessionCreate
    from app.services.session import SessionService

    service = SessionService(test_db)

    # Create session
    session_data = SessionCreate(title="To Delete")
    session = await service.create_session(session_data)
    session_id = session.id

    # Delete session
    success = await service.delete_session(session_id)
    assert success

    # Verify it's deleted
    retrieved = await service.get_session(session_id)
    assert retrieved is None


@pytest.mark.anyio
async def test_list_sessions_with_pagination_via_service(test_db: AsyncSession) -> None:
    """Test listing sessions with pagination via service."""
    from app.schemas.session import SessionCreate
    from app.services.session import SessionService

    service = SessionService(test_db)

    # Create multiple sessions
    for i in range(5):
        await service.create_session(SessionCreate(title=f"Session {i}"))

    # Test pagination
    sessions, total = await service.list_sessions(skip=0, limit=2)
    assert len(sessions) == 2
    assert total == 5

    # Test second page
    sessions, total = await service.list_sessions(skip=2, limit=2)
    assert len(sessions) == 2


@pytest.mark.anyio
async def test_get_session_messages_empty_via_service(test_db: AsyncSession) -> None:
    """Test getting empty message list via service."""
    from app.schemas.session import SessionCreate
    from app.services.session import SessionService

    service = SessionService(test_db)
    session = await service.create_session(SessionCreate(title="Empty"))

    messages = await service.get_session_messages(session.id)
    assert messages == []


@pytest.mark.anyio
async def test_filter_sessions_by_status_via_service(test_db: AsyncSession) -> None:
    """Test filtering sessions by status via service."""
    from app.models.session import SessionStatus
    from app.schemas.session import SessionCreate, SessionUpdate
    from app.services.session import SessionService

    service = SessionService(test_db)

    # Create sessions with different statuses
    s1 = await service.create_session(SessionCreate(title="Session 1"))
    s2 = await service.create_session(SessionCreate(title="Session 2"))

    # Update one to completed
    await service.update_session(s2.id, SessionUpdate(status=SessionStatus.COMPLETED.value))

    # Filter by active status
    active_sessions, count = await service.list_sessions(status="active")
    assert count == 1
    assert len(active_sessions) == 1
    assert active_sessions[0].id == s1.id

    # Filter by completed status
    completed_sessions, count = await service.list_sessions(status="completed")
    assert count == 1
    assert len(completed_sessions) == 1
    assert completed_sessions[0].id == s2.id
