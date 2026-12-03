"""Tests for session management endpoints."""

import pytest
from app.config import settings
from httpx import AsyncClient


@pytest.mark.anyio
async def test_health_check(client: AsyncClient) -> None:
    """Test health check endpoint."""
    response = await client.get("/health")
    assert response.status_code == 200

    data = response.json()
    assert data["status"] == "ok"
    assert "app" in data
    assert "version" in data


@pytest.mark.anyio
async def test_config_endpoint(client: AsyncClient) -> None:
    """Test /api/config returns mock_mode and environment."""
    response = await client.get("/api/config")
    assert response.status_code == 200

    data = response.json()
    assert "mock_mode" in data
    assert "environment" in data
    assert isinstance(data["mock_mode"], bool)
    assert data["max_displays"] == settings.max_displays
    assert data["model"] == (None if settings.mock_mode else settings.get_default_model())
    assert data["environment"] in ("dev", "prod")


@pytest.mark.anyio
async def test_create_session(client: AsyncClient) -> None:
    """Test creating a new session."""
    response = await client.post("/api/sessions", json={"title": "Test Session"})

    assert response.status_code == 201
    data = response.json()
    assert data["title"] == "Test Session"
    assert data["status"] == "active"
    assert "id" in data
    assert "created_at" in data
    assert "updated_at" in data


@pytest.mark.anyio
async def test_list_sessions(client: AsyncClient) -> None:
    """Test listing sessions."""
    # Create two sessions
    await client.post("/api/sessions", json={"title": "Session 1"})
    await client.post("/api/sessions", json={"title": "Session 2"})

    # List sessions
    response = await client.get("/api/sessions")
    assert response.status_code == 200

    data = response.json()
    assert "items" in data
    assert "total" in data
    assert "skip" in data
    assert "limit" in data
    assert len(data["items"]) == 2
    assert data["total"] == 2


@pytest.mark.anyio
async def test_list_sessions_pagination(client: AsyncClient) -> None:
    """Test session pagination."""
    # Create 5 sessions
    for i in range(5):
        await client.post("/api/sessions", json={"title": f"Session {i}"})

    # Get first page (limit 2)
    response = await client.get("/api/sessions?skip=0&limit=2")
    assert response.status_code == 200

    data = response.json()
    assert len(data["items"]) == 2
    assert data["total"] == 5
    assert data["skip"] == 0
    assert data["limit"] == 2

    # Get second page
    response = await client.get("/api/sessions?skip=2&limit=2")
    data = response.json()
    assert len(data["items"]) == 2


@pytest.mark.anyio
async def test_get_session(client: AsyncClient) -> None:
    """Test retrieving a session."""
    # Create session
    create_response = await client.post("/api/sessions", json={"title": "Test Session"})
    session_id = create_response.json()["id"]

    # Retrieve session
    response = await client.get(f"/api/sessions/{session_id}")
    assert response.status_code == 200

    data = response.json()
    assert data["id"] == session_id
    assert data["title"] == "Test Session"


@pytest.mark.anyio
async def test_get_nonexistent_session(client: AsyncClient) -> None:
    """Test retrieving non-existent session."""
    response = await client.get("/api/sessions/nonexistent-id")
    assert response.status_code == 404


@pytest.mark.anyio
async def test_update_session(client: AsyncClient) -> None:
    """Test updating a session."""
    # Create session
    create_response = await client.post("/api/sessions", json={"title": "Original Title"})
    session_id = create_response.json()["id"]

    # Update session
    response = await client.patch(f"/api/sessions/{session_id}", json={"title": "Updated Title"})
    assert response.status_code == 200

    data = response.json()
    assert data["title"] == "Updated Title"
    assert data["id"] == session_id


@pytest.mark.anyio
async def test_delete_session(client: AsyncClient) -> None:
    """Test deleting a session."""
    # Create session
    create_response = await client.post("/api/sessions", json={"title": "To Delete"})
    session_id = create_response.json()["id"]

    # Delete session
    response = await client.delete(f"/api/sessions/{session_id}")
    assert response.status_code == 204

    # Verify it's deleted
    response = await client.get(f"/api/sessions/{session_id}")
    assert response.status_code == 404


@pytest.mark.anyio
async def test_delete_nonexistent_session(client: AsyncClient) -> None:
    """Test deleting non-existent session."""
    response = await client.delete("/api/sessions/nonexistent-id")
    assert response.status_code == 404


@pytest.mark.anyio
async def test_get_session_messages_empty(client: AsyncClient) -> None:
    """Test getting messages for empty session."""
    # Create session
    create_response = await client.post("/api/sessions", json={"title": "Empty Session"})
    session_id = create_response.json()["id"]

    # Get messages
    response = await client.get(f"/api/sessions/{session_id}/messages")
    assert response.status_code == 200

    data = response.json()
    assert data == []


@pytest.mark.anyio
async def test_send_message(client: AsyncClient) -> None:
    """Test sending a message."""
    # Create session
    create_response = await client.post("/api/sessions", json={"title": "Test"})
    session_id = create_response.json()["id"]

    # Send message
    response = await client.post(
        f"/api/sessions/{session_id}/messages", json={"content": "Hello, Agent!"}
    )
    assert response.status_code == 201

    data = response.json()
    assert data["content"] == "Hello, Agent!"
    assert data["role"] == "user"
    assert data["session_id"] == session_id


@pytest.mark.anyio
async def test_send_message_to_nonexistent_session(client: AsyncClient) -> None:
    """Test sending message to non-existent session."""
    response = await client.post("/api/sessions/nonexistent/messages", json={"content": "Hello"})
    assert response.status_code == 404


@pytest.mark.anyio
async def test_message_history(client: AsyncClient) -> None:
    """Test retrieving message history."""
    # Create session
    create_response = await client.post("/api/sessions", json={"title": "Test"})
    session_id = create_response.json()["id"]

    # Send multiple messages
    for i in range(3):
        await client.post(f"/api/sessions/{session_id}/messages", json={"content": f"Message {i}"})

    # Get history
    response = await client.get(f"/api/sessions/{session_id}/messages")
    assert response.status_code == 200

    data = response.json()
    assert len(data) == 3
    assert data[0]["content"] == "Message 0"
    assert data[1]["content"] == "Message 1"
    assert data[2]["content"] == "Message 2"
