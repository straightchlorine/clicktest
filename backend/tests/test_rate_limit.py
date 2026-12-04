"""Tests for rate limiting middleware."""

import pytest
from httpx import AsyncClient


@pytest.mark.anyio
async def test_rate_limit_not_applied_to_other_paths(client: AsyncClient) -> None:
    """Non-stream endpoints should not be rate-limited."""
    for _ in range(20):
        resp = await client.get("/health")
        assert resp.status_code == 200


@pytest.mark.anyio
async def test_rate_limit_allows_under_threshold(client: AsyncClient) -> None:
    """Requests under the limit should succeed."""
    # Create a session to use
    create_resp = await client.post("/api/sessions", json={"title": "Rate Test"})
    session_id = create_resp.json()["id"]

    # The limit is 20 requests per 60 s (settings.rate_limit_max_requests).
    for i in range(20):
        resp = await client.post(
            f"/api/sessions/{session_id}/messages/stream",
            json={"content": f"message {i}"},
        )
        # Should get either 200 (streaming) or some valid response, not 429
        assert resp.status_code != 429, f"Request {i + 1} was rate-limited unexpectedly"


@pytest.mark.anyio
async def test_rate_limit_blocks_over_threshold(client: AsyncClient) -> None:
    """The 21st request within the window should be blocked."""
    create_resp = await client.post("/api/sessions", json={"title": "Rate Test 2"})
    session_id = create_resp.json()["id"]

    # Send 20 requests (all should succeed)
    for i in range(20):
        await client.post(
            f"/api/sessions/{session_id}/messages/stream",
            json={"content": f"message {i}"},
        )

    # 21st request should be rate-limited
    resp = await client.post(
        f"/api/sessions/{session_id}/messages/stream",
        json={"content": "one too many"},
    )
    assert resp.status_code == 429
    assert "Rate limit" in resp.text
