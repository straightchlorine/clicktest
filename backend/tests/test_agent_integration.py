"""Tests for agent service integration."""

import pytest
from sqlalchemy.ext.asyncio import AsyncSession


@pytest.mark.anyio
async def test_create_message_via_message_service(test_db: AsyncSession) -> None:
    """Test creating message via message service."""
    from app.models.message import MessageRole
    from app.schemas.session import SessionCreate
    from app.services.message import MessageService
    from app.services.session import SessionService

    session_service = SessionService(test_db)
    session = await session_service.create_session(SessionCreate(title="Agent Test"))

    message_service = MessageService(test_db)
    message = await message_service.create_message(
        session.id,
        MessageRole.USER,
        "Take a screenshot",
    )

    assert message.id
    assert message.session_id == session.id
    assert message.role == "user"
    assert message.content == "Take a screenshot"


@pytest.mark.anyio
async def test_create_tool_call_via_message_service(test_db: AsyncSession) -> None:
    """Test creating tool call via message service."""
    import json

    from app.models.message import MessageRole
    from app.models.tool_call import ToolCallStatus
    from app.schemas.session import SessionCreate
    from app.services.message import MessageService
    from app.services.session import SessionService

    session_service = SessionService(test_db)
    session = await session_service.create_session(SessionCreate(title="Tool Test"))

    message_service = MessageService(test_db)
    message = await message_service.create_message(
        session.id,
        MessageRole.ASSISTANT,
        "I will take a screenshot",
    )

    tool_input = {"action": "screenshot"}
    tool_call = await message_service.create_tool_call(
        message.id,
        "computer",
        tool_input,
    )

    assert tool_call.id
    assert tool_call.message_id == message.id
    assert tool_call.tool_name == "computer"
    assert tool_call.input == json.dumps(tool_input)
    assert tool_call.status == ToolCallStatus.PENDING.value


@pytest.mark.anyio
async def test_update_tool_call_via_message_service(test_db: AsyncSession) -> None:
    """Test updating tool call result via message service."""
    import json

    from app.models.message import MessageRole
    from app.models.tool_call import ToolCallStatus
    from app.schemas.session import SessionCreate
    from app.services.message import MessageService
    from app.services.session import SessionService

    session_service = SessionService(test_db)
    session = await session_service.create_session(SessionCreate(title="Tool Update Test"))

    message_service = MessageService(test_db)
    message = await message_service.create_message(
        session.id,
        MessageRole.ASSISTANT,
        "Taking screenshot",
    )

    tool_call = await message_service.create_tool_call(
        message.id,
        "computer",
        {"action": "screenshot"},
    )

    output_data = json.dumps({"status": "success", "screenshot": "base64_data"})
    updated = await message_service.update_tool_call(
        tool_call.id,
        output=output_data,
        status=ToolCallStatus.EXECUTED,
    )

    assert updated is not None
    assert updated.status == ToolCallStatus.EXECUTED.value
    assert updated.output == output_data
    assert updated.error is None


@pytest.mark.anyio
async def test_message_service_error_handling(test_db: AsyncSession) -> None:
    """Test message service handles errors properly."""
    from app.models.message import MessageRole
    from app.services.message import MessageService

    message_service = MessageService(test_db)

    message = await message_service.create_message(
        "nonexistent-session-id",
        MessageRole.USER,
        "This message references a nonexistent session",
    )

    assert message.session_id == "nonexistent-session-id"
    assert message.role == MessageRole.USER.value


@pytest.mark.anyio
async def test_run_agent_stream_initialization(test_db: AsyncSession) -> None:
    """Test agent streaming initialization."""
    from app.agents import AgentService
    from app.schemas.session import SessionCreate
    from app.services.session import SessionService

    session_service = SessionService(test_db)
    session = await session_service.create_session(SessionCreate(title="Stream Test"))

    agent_service = AgentService(test_db)
    events = []

    async for event in agent_service.run_agent(session.id, "Hello"):
        events.append(event)
        if len(events) >= 5:
            break

    assert len(events) > 0
    for event in events:
        assert isinstance(event, str)
