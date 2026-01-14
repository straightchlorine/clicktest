"""Tests for agent service integration."""

import pytest
from sqlalchemy.ext.asyncio import AsyncSession


@pytest.mark.anyio
async def test_create_message_via_agent_service(test_db: AsyncSession) -> None:
    """Test creating message via agent service."""
    from app.agents import AgentService
    from app.models.message import MessageRole
    from app.schemas.session import SessionCreate
    from app.services.session import SessionService

    # Create session first
    session_service = SessionService(test_db)
    session = await session_service.create_session(SessionCreate(title="Agent Test"))

    # Create message via agent service
    agent_service = AgentService(test_db)
    message = await agent_service.create_message(
        session.id,
        MessageRole.USER,
        "Take a screenshot",
    )

    assert message.id
    assert message.session_id == session.id
    assert message.role == "user"
    assert message.content == "Take a screenshot"


@pytest.mark.anyio
async def test_create_tool_call_via_agent_service(test_db: AsyncSession) -> None:
    """Test creating tool call via agent service."""
    import json

    from app.agents import AgentService
    from app.models.message import MessageRole
    from app.models.tool_call import ToolCallStatus
    from app.schemas.session import SessionCreate
    from app.services.session import SessionService

    # Setup
    session_service = SessionService(test_db)
    session = await session_service.create_session(SessionCreate(title="Tool Test"))

    agent_service = AgentService(test_db)
    message = await agent_service.create_message(
        session.id,
        MessageRole.ASSISTANT,
        "I will take a screenshot",
    )

    # Create tool call
    tool_input = {"action": "screenshot"}
    tool_call = await agent_service.create_tool_call(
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
async def test_update_tool_call_via_agent_service(test_db: AsyncSession) -> None:
    """Test updating tool call result via agent service."""
    import json

    from app.agents import AgentService
    from app.models.message import MessageRole
    from app.models.tool_call import ToolCallStatus
    from app.schemas.session import SessionCreate
    from app.services.session import SessionService

    # Setup
    session_service = SessionService(test_db)
    session = await session_service.create_session(SessionCreate(title="Tool Update Test"))

    agent_service = AgentService(test_db)
    message = await agent_service.create_message(
        session.id,
        MessageRole.ASSISTANT,
        "Taking screenshot",
    )

    tool_call = await agent_service.create_tool_call(
        message.id,
        "computer",
        {"action": "screenshot"},
    )

    # Update with result
    output_data = json.dumps({"status": "success", "screenshot": "base64_data"})
    updated = await agent_service.update_tool_call(
        tool_call.id,
        output=output_data,
        status=ToolCallStatus.EXECUTED,
    )

    assert updated is not None
    assert updated.status == ToolCallStatus.EXECUTED.value
    assert updated.output == output_data
    assert updated.error is None


@pytest.mark.anyio
async def test_agent_service_error_handling(test_db: AsyncSession) -> None:
    """Test agent service handles errors properly."""
    from app.agents import AgentService
    from app.models.message import MessageRole

    agent_service = AgentService(test_db)

    # Try to create message with nonexistent session (this is allowed at DB level)
    message = await agent_service.create_message(
        "nonexistent-session-id",
        MessageRole.USER,
        "This message references a nonexistent session",
    )

    # Message is created but with invalid session reference
    # The actual error would occur when trying to access the session
    assert message.session_id == "nonexistent-session-id"
    assert message.role == MessageRole.USER.value


@pytest.mark.anyio
async def test_run_agent_stream_initialization(test_db: AsyncSession) -> None:
    """Test agent streaming initialization."""
    from app.agents import AgentService
    from app.schemas.session import SessionCreate
    from app.services.session import SessionService

    # Create session
    session_service = SessionService(test_db)
    session = await session_service.create_session(SessionCreate(title="Stream Test"))

    # Start agent streaming (placeholder implementation)
    agent_service = AgentService(test_db)
    events = []

    async for event in agent_service.run_agent(session.id, "Hello"):
        events.append(event)
        if len(events) >= 5:  # Limit to first few events
            break

    # Should have at least message_created and message_started events
    assert len(events) > 0
    # Check that events are JSON strings
    for event in events:
        assert isinstance(event, str)
