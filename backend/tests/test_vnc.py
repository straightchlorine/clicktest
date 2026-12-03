"""Tests for the VNC endpoint."""

from uuid import uuid4

import pytest
from httpx import AsyncClient


@pytest.mark.anyio
async def test_get_vnc_connection(client: AsyncClient) -> None:
    """Test getting VNC connection details."""
    # Create a session
    create_response = await client.post("/api/sessions", json={"title": "VNC Test"})
    assert create_response.status_code == 201
    session_id = create_response.json()["id"]

    # Get VNC connection details. The endpoint intentionally returns only the
    # noVNC URL the frontend needs — internal vnc_host/port are no longer leaked.
    response = await client.get(f"/api/sessions/{session_id}/vnc")
    assert response.status_code == 200

    data = response.json()
    assert data["session_id"] == session_id
    # No display is allocated until the session runs a real agent.
    assert data["vnc_url"] is None and data["display"] is None


@pytest.mark.anyio
async def test_get_vnc_connection_nonexistent_session(client: AsyncClient) -> None:
    """A well-formed but unknown session id returns 404."""
    response = await client.get(f"/api/sessions/{uuid4()}/vnc")
    assert response.status_code == 404
    assert response.json()["detail"] == "Session not found"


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
async def test_vnc_response_structure(client: AsyncClient) -> None:
    """Test VNC response has correct structure."""
    # Create a session
    create_response = await client.post("/api/sessions", json={"title": "VNC Structure Test"})
    session_id = create_response.json()["id"]

    # Get VNC connection
    response = await client.get(f"/api/sessions/{session_id}/vnc")
    assert response.status_code == 200

    data = response.json()
    # Only session_id + vnc_url are exposed (no internal host/port leak).
    for field in ("session_id", "display", "vnc_url"):
        assert field in data, f"Missing field: {field}"
    assert isinstance(data["session_id"], str)
    assert data["vnc_url"] is None


@pytest.mark.anyio
async def test_vnc_malformed_session_id(client: AsyncClient) -> None:
    """A non-UUID session id is rejected with 400."""
    response = await client.get("/api/sessions/nonexistent-session-id/vnc")
    assert response.status_code == 400


@pytest.mark.anyio
async def test_files_endpoint_is_gone(client: AsyncClient) -> None:
    response = await client.get(f"/api/sessions/{uuid4()}/files")
    assert response.status_code == 404
