"""Tests for database models."""

from uuid import uuid4

import pytest
from sqlalchemy.ext.asyncio import AsyncSession


@pytest.mark.anyio
async def test_session_creation(test_db: AsyncSession) -> None:
    """Test creating a session model."""
    from app.models.session import Session, SessionStatus

    session = Session(
        id=str(uuid4()),
        title="Test Session",
        status=SessionStatus.ACTIVE.value,
    )

    test_db.add(session)
    await test_db.commit()
    await test_db.refresh(session)

    assert session.id
    assert session.title == "Test Session"
    assert session.status == "active"
    assert session.created_at
    assert session.updated_at


@pytest.mark.anyio
async def test_message_creation_and_retrieval(test_db: AsyncSession) -> None:
    """Test creating and retrieving messages."""
    from uuid import uuid4

    from app.models.message import Message, MessageRole
    from app.models.session import Session, SessionStatus

    # Create session
    session = Session(
        id=str(uuid4()),
        title="Test",
        status=SessionStatus.ACTIVE.value,
    )
    test_db.add(session)
    await test_db.commit()

    # Create message
    message = Message(
        id=str(uuid4()),
        session_id=session.id,
        role=MessageRole.USER.value,
        content="Hello, Agent!",
    )
    test_db.add(message)
    await test_db.commit()
    await test_db.refresh(message)

    assert message.id
    assert message.session_id == session.id
    assert message.role == "user"
    assert message.content == "Hello, Agent!"
    assert message.created_at


@pytest.mark.anyio
async def test_tool_call_creation(test_db: AsyncSession) -> None:
    """Test creating tool calls."""
    import json
    from uuid import uuid4

    from app.models.message import Message, MessageRole
    from app.models.session import Session, SessionStatus
    from app.models.tool_call import ToolCall, ToolCallStatus

    # Create session and message
    session = Session(
        id=str(uuid4()),
        title="Test",
        status=SessionStatus.ACTIVE.value,
    )
    test_db.add(session)
    await test_db.commit()

    message = Message(
        id=str(uuid4()),
        session_id=session.id,
        role=MessageRole.ASSISTANT.value,
        content="I will take a screenshot",
    )
    test_db.add(message)
    await test_db.commit()

    # Create tool call
    tool_call = ToolCall(
        id=str(uuid4()),
        message_id=message.id,
        tool_name="computer",
        input=json.dumps({"action": "screenshot"}),
        status=ToolCallStatus.PENDING.value,
    )
    test_db.add(tool_call)
    await test_db.commit()
    await test_db.refresh(tool_call)

    assert tool_call.id
    assert tool_call.message_id == message.id
    assert tool_call.tool_name == "computer"
    assert tool_call.status == "pending"


@pytest.mark.anyio
async def test_session_cascade_delete(test_db: AsyncSession) -> None:
    """Test that deleting session cascades to messages."""
    from uuid import uuid4

    from app.models.message import Message, MessageRole
    from app.models.session import Session, SessionStatus
    from sqlalchemy import select

    # Create session with message
    session = Session(
        id=str(uuid4()),
        title="Test",
        status=SessionStatus.ACTIVE.value,
    )
    test_db.add(session)
    await test_db.commit()

    message = Message(
        id=str(uuid4()),
        session_id=session.id,
        role=MessageRole.USER.value,
        content="Hello",
    )
    test_db.add(message)
    await test_db.commit()

    # Delete session
    await test_db.delete(session)
    await test_db.commit()

    # Verify message is deleted
    stmt = select(Message).where(Message.id == message.id)
    result = await test_db.execute(stmt)
    deleted_message = result.scalar_one_or_none()
    assert deleted_message is None


@pytest.mark.anyio
async def test_message_relationships(test_db: AsyncSession) -> None:
    """Test message relationships with tool calls."""
    import json
    from uuid import uuid4

    from app.models.message import Message, MessageRole
    from app.models.session import Session, SessionStatus
    from app.models.tool_call import ToolCall, ToolCallStatus
    from app.services.session import SessionService

    # Setup
    session = Session(
        id=str(uuid4()),
        title="Test",
        status=SessionStatus.ACTIVE.value,
    )
    test_db.add(session)
    await test_db.commit()

    message = Message(
        id=str(uuid4()),
        session_id=session.id,
        role=MessageRole.ASSISTANT.value,
        content="Taking action",
    )
    test_db.add(message)
    await test_db.commit()

    # Add multiple tool calls
    for i in range(3):
        tool_call = ToolCall(
            id=str(uuid4()),
            message_id=message.id,
            tool_name="computer",
            input=json.dumps({"action": f"action_{i}"}),
            status=ToolCallStatus.PENDING.value,
        )
        test_db.add(tool_call)
    await test_db.commit()

    # Use service to retrieve message with eager-loaded tool calls
    service = SessionService(test_db)
    loaded_message = await service.get_message(message.id)

    assert loaded_message is not None
    assert len(loaded_message.tool_calls) == 3
    for tc in loaded_message.tool_calls:
        assert tc.message_id == message.id
