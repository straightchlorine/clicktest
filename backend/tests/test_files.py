"""Tests for file management endpoints."""

import pytest
from httpx import AsyncClient


@pytest.mark.anyio
async def test_list_files_empty_session(client: AsyncClient) -> None:
    """Test listing files for a session with no files."""
    # Create a session
    create_response = await client.post("/api/sessions", json={"title": "Test Session"})
    assert create_response.status_code == 201
    session_id = create_response.json()["id"]

    # List files (should be empty)
    response = await client.get(f"/api/sessions/{session_id}/files")
    assert response.status_code == 200

    data = response.json()
    assert data["session_id"] == session_id
    assert data["files"] == []
    assert data["count"] == 0


@pytest.mark.anyio
async def test_list_files_nonexistent_session(client: AsyncClient) -> None:
    """Test listing files for a non-existent session."""
    response = await client.get("/api/sessions/nonexistent-session-id/files")
    assert response.status_code == 404
    assert response.json()["detail"] == "Session not found"


@pytest.mark.anyio
async def test_get_vnc_connection(client: AsyncClient) -> None:
    """Test getting VNC connection details."""
    # Create a session
    create_response = await client.post("/api/sessions", json={"title": "VNC Test"})
    assert create_response.status_code == 201
    session_id = create_response.json()["id"]

    # Get VNC connection details
    response = await client.get(f"/api/sessions/{session_id}/vnc")
    assert response.status_code == 200

    data = response.json()
    assert data["session_id"] == session_id
    assert "vnc_url" in data
    assert "vnc_host" in data
    assert "vnc_port" in data
    assert "novnc_host" in data
    assert "novnc_port" in data

    # Verify expected values
    assert data["vnc_port"] == 5900
    assert data["novnc_port"] == 6080
    assert "vnc.html" in data["vnc_url"]


@pytest.mark.anyio
async def test_get_vnc_connection_nonexistent_session(client: AsyncClient) -> None:
    """Test getting VNC connection for non-existent session."""
    response = await client.get("/api/sessions/nonexistent-session-id/vnc")
    assert response.status_code == 404
    assert response.json()["detail"] == "Session not found"


@pytest.mark.anyio
async def test_files_endpoint_multiple_sessions(client: AsyncClient) -> None:
    """Test file listing with multiple sessions."""
    # Create multiple sessions
    session_ids = []
    for i in range(3):
        create_response = await client.post("/api/sessions", json={"title": f"Session {i}"})
        assert create_response.status_code == 201
        session_ids.append(create_response.json()["id"])

    # List files for each session (all empty)
    for session_id in session_ids:
        response = await client.get(f"/api/sessions/{session_id}/files")
        assert response.status_code == 200
        data = response.json()
        assert data["session_id"] == session_id
        assert data["count"] == 0


@pytest.mark.anyio
async def test_vnc_endpoint_multiple_sessions(client: AsyncClient) -> None:
    """Test VNC endpoint returns consistent connection details across sessions."""
    # Create multiple sessions
    session_ids = []
    for i in range(3):
        create_response = await client.post("/api/sessions", json={"title": f"VNC Session {i}"})
        assert create_response.status_code == 201
        session_ids.append(create_response.json()["id"])

    # Get VNC connection for each session
    vnc_urls = []
    for session_id in session_ids:
        response = await client.get(f"/api/sessions/{session_id}/vnc")
        assert response.status_code == 200
        data = response.json()
        vnc_urls.append(data["vnc_url"])

    # All sessions should have the same VNC URL (shared connection)
    assert len(set(vnc_urls)) == 1


@pytest.mark.anyio
async def test_files_response_structure(client: AsyncClient) -> None:
    """Test files response has correct structure."""
    # Create a session
    create_response = await client.post("/api/sessions", json={"title": "Structure Test"})
    session_id = create_response.json()["id"]

    # List files
    response = await client.get(f"/api/sessions/{session_id}/files")
    assert response.status_code == 200

    data = response.json()
    # Check required fields
    assert "session_id" in data
    assert "files" in data
    assert "count" in data
    # Check types
    assert isinstance(data["session_id"], str)
    assert isinstance(data["files"], list)
    assert isinstance(data["count"], int)
    # Check count matches files length
    assert data["count"] == len(data["files"])


@pytest.mark.anyio
async def test_vnc_response_structure(client: AsyncClient) -> None:
    """Test VNC response has correct structure."""
    # Create a session
    create_response = await client.post("/api/sessions", json={"title": "VNC Structure Test"})
    session_id = create_response.json()["id"]

    # Get VNC connection
    response = await client.get(f"/api/sessions/{session_id}/vnc")
    assert response.status_code == 200

    data = response.json()
    # Check required fields
    required_fields = [
        "session_id",
        "vnc_url",
        "vnc_host",
        "vnc_port",
        "novnc_host",
        "novnc_port",
    ]
    for field in required_fields:
        assert field in data, f"Missing field: {field}"

    # Check types
    assert isinstance(data["session_id"], str)
    assert isinstance(data["vnc_url"], str)
    assert isinstance(data["vnc_host"], str)
    assert isinstance(data["vnc_port"], int)
    assert isinstance(data["novnc_host"], str)
    assert isinstance(data["novnc_port"], int)
