"""Tests for the optional X-API-Key check."""

import pytest
from app.config import settings
from httpx import AsyncClient

KEY = "test-key"
SESSION_ID = "00000000-0000-0000-0000-000000000000"

# Every route under /api/sessions; the check runs before the handler, so a
# missing session still answers 401 without the key and 404/422 with it.
GUARDED = [
    ("POST", "/api/sessions"),
    ("GET", "/api/sessions"),
    ("GET", f"/api/sessions/{SESSION_ID}"),
    ("PATCH", f"/api/sessions/{SESSION_ID}"),
    ("DELETE", f"/api/sessions/{SESSION_ID}"),
    ("GET", f"/api/sessions/{SESSION_ID}/messages"),
    ("POST", f"/api/sessions/{SESSION_ID}/messages"),
    ("POST", f"/api/sessions/{SESSION_ID}/messages/stream"),
    ("POST", f"/api/sessions/{SESSION_ID}/abort"),
    ("GET", f"/api/sessions/{SESSION_ID}/vnc"),
    ("GET", f"/api/sessions/{SESSION_ID}/vnc"),
]


@pytest.fixture
def key_required(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "api_access_key", KEY)
    monkeypatch.setattr(settings, "mock_mode", False)


@pytest.mark.anyio
@pytest.mark.parametrize(("method", "path"), GUARDED)
async def test_session_routes_reject_missing_or_wrong_key(
    client: AsyncClient, key_required: None, method: str, path: str
) -> None:
    assert (await client.request(method, path, json={})).status_code == 401
    wrong = await client.request(method, path, json={}, headers={"X-API-Key": "nope"})
    assert wrong.status_code == 401


@pytest.mark.anyio
@pytest.mark.parametrize(("method", "path"), GUARDED)
async def test_session_routes_accept_the_key(
    client: AsyncClient, key_required: None, method: str, path: str
) -> None:
    response = await client.request(method, path, json={}, headers={"X-API-Key": KEY})
    assert response.status_code != 401


@pytest.mark.anyio
async def test_mock_mode_needs_no_key(client: AsyncClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "api_access_key", KEY)
    monkeypatch.setattr(settings, "mock_mode", True)
    assert (await client.get("/api/sessions")).status_code == 200
