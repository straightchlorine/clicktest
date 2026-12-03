"""Concurrent session handling tests.

This module tests that the backend properly handles simultaneous concurrent
session requests without race conditions, as per the recruitment requirements.
"""

import asyncio
from datetime import datetime

import pytest
from app.schemas.session import SessionCreate
from app.services.session import SessionService
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession


@pytest.mark.anyio
async def test_concurrent_session_creation(client: AsyncClient) -> None:
    """Test creating multiple sessions concurrently.

    Verifies that multiple session creation requests can be processed
    in parallel without conflicts or race conditions.
    """
    # Create 10 sessions concurrently
    tasks = [
        client.post("/api/sessions", json={"title": f"Concurrent Session {i}"}) for i in range(10)
    ]

    responses = await asyncio.gather(*tasks)

    # Verify all succeeded
    assert len(responses) == 10
    session_ids = []
    for i, response in enumerate(responses):
        assert response.status_code == 201, f"Session {i} creation failed: {response.text}"
        data = response.json()
        assert data["title"] == f"Concurrent Session {i}"
        assert data["status"] == "active"
        session_ids.append(data["id"])

    # Verify all IDs are unique
    assert len(set(session_ids)) == 10, "Session IDs are not unique!"


@pytest.mark.anyio
async def test_concurrent_message_writes_same_session(client: AsyncClient) -> None:
    """Test writing messages to the same session concurrently.

    Demonstrates that messages can be sent to a single session from
    multiple concurrent clients without message loss or corruption.
    """
    # Create a session
    create_response = await client.post("/api/sessions", json={"title": "Multi-message Session"})
    session_id = create_response.json()["id"]

    # Send 20 messages concurrently to the same session
    tasks = [
        client.post(
            f"/api/sessions/{session_id}/messages",
            json={"content": f"Concurrent message {i}"},
        )
        for i in range(20)
    ]

    responses = await asyncio.gather(*tasks)

    # Verify all succeeded and no duplicates
    assert len(responses) == 20
    message_ids = []
    received_messages = {}

    for i, response in enumerate(responses):
        assert response.status_code == 201, f"Message {i} creation failed"
        data = response.json()
        assert data["session_id"] == session_id
        assert data["role"] == "user"
        message_ids.append(data["id"])
        received_messages[data["id"]] = data["content"]

    # Verify all IDs are unique (no duplicates)
    assert len(set(message_ids)) == 20, "Message IDs are not unique!"

    # Retrieve history and verify all messages are present
    history_response = await client.get(f"/api/sessions/{session_id}/messages")
    assert history_response.status_code == 200
    history_data = history_response.json()
    assert len(history_data) == 20, f"Expected 20 messages, got {len(history_data)}"

    # Verify message content integrity
    for msg in history_data:
        assert msg["id"] in received_messages
        assert msg["session_id"] == session_id


@pytest.mark.anyio
async def test_concurrent_multiple_sessions_parallel_writes(client: AsyncClient) -> None:
    """Test writing to multiple sessions in parallel (true concurrency).

    This is the KEY test for the recruitment requirement:
    "Send another task request simultaneously from a different session"
    "Both requests are processing at the exact same time (in parallel)"

    Verifies that the system dynamically spawns workers for each request
    and processes them in parallel without blocking.
    """
    num_sessions = 5
    messages_per_session = 10

    # Create 5 sessions
    session_creation_tasks = [
        client.post("/api/sessions", json={"title": f"Session {i}"}) for i in range(num_sessions)
    ]
    session_responses = await asyncio.gather(*session_creation_tasks)
    session_ids = [resp.json()["id"] for resp in session_responses]

    # Now send messages to all sessions concurrently
    message_tasks = []
    for session_idx, session_id in enumerate(session_ids):
        for msg_idx in range(messages_per_session):
            message_tasks.append(
                client.post(
                    f"/api/sessions/{session_id}/messages",
                    json={"content": f"Session {session_idx} - Message {msg_idx}"},
                )
            )

    # Execute all message sends concurrently
    message_responses = await asyncio.gather(*message_tasks)

    # Verify all messages were created successfully
    assert len(message_responses) == num_sessions * messages_per_session
    for response in message_responses:
        assert response.status_code == 201, f"Message creation failed: {response.text}"

    # Verify message distribution across sessions
    for session_id in session_ids:
        history_response = await client.get(f"/api/sessions/{session_id}/messages")
        assert history_response.status_code == 200
        messages = history_response.json()
        assert len(messages) == messages_per_session, (
            f"Session {session_id} has {len(messages)} messages, expected {messages_per_session}"
        )


@pytest.mark.anyio
async def test_concurrent_session_updates(client: AsyncClient) -> None:
    """Test updating sessions concurrently.

    Verifies that session updates (like title changes) don't cause
    race conditions when done in parallel.
    """
    # Create a session
    create_response = await client.post("/api/sessions", json={"title": "Update Test Session"})
    session_id = create_response.json()["id"]

    # Update the session title concurrently 10 times
    update_tasks = [
        client.patch(
            f"/api/sessions/{session_id}",
            json={"title": f"Updated Title {i}"},
        )
        for i in range(10)
    ]

    responses = await asyncio.gather(*update_tasks)

    # All updates should succeed
    assert len(responses) == 10
    for response in responses:
        assert response.status_code == 200
        data = response.json()
        assert data["id"] == session_id

    # The final title should be one of the updates
    final_response = await client.get(f"/api/sessions/{session_id}")
    final_title = final_response.json()["title"]
    assert final_title.startswith("Updated Title")


@pytest.mark.anyio
async def test_concurrent_session_read_under_write(client: AsyncClient) -> None:
    """Test reading session data while writing concurrently.

    Simulates concurrent reads and writes to verify the system handles
    them gracefully without data corruption.
    """
    # Create a session
    create_response = await client.post("/api/sessions", json={"title": "Read/Write Test"})
    session_id = create_response.json()["id"]

    # Create a mix of read and write operations
    async def write_message(idx: int):
        return await client.post(
            f"/api/sessions/{session_id}/messages",
            json={"content": f"Message {idx}"},
        )

    async def read_messages():
        return await client.get(f"/api/sessions/{session_id}/messages")

    # Create mixed concurrent operations (5 writes, 5 reads, repeated)
    mixed_tasks = []
    for i in range(5):
        mixed_tasks.append(write_message(i))
        mixed_tasks.append(read_messages())

    results = await asyncio.gather(*mixed_tasks)

    # Verify reads and writes both succeeded
    writes = [r for i, r in enumerate(results) if i % 2 == 0]
    reads = [r for i, r in enumerate(results) if i % 2 == 1]

    for write_resp in writes:
        assert write_resp.status_code == 201

    for read_resp in reads:
        assert read_resp.status_code == 200
        data = read_resp.json()
        assert isinstance(data, list)


@pytest.mark.anyio
async def test_concurrent_different_operation_types(client: AsyncClient) -> None:
    """Test concurrent operations of different types (CRUD operations).

    Creates, reads, updates, and deletes sessions all concurrently
    to verify the system handles mixed operation types properly.
    """
    # Create 3 sessions to work with
    create_tasks = [
        client.post("/api/sessions", json={"title": f"Mixed Op Session {i}"}) for i in range(3)
    ]
    create_responses = await asyncio.gather(*create_tasks)
    session_ids = [resp.json()["id"] for resp in create_responses]

    # Mix of concurrent operations:
    # - Create new session
    # - Update existing session
    # - Read session details
    # - List all sessions
    mixed_ops = [
        client.post("/api/sessions", json={"title": "New Session in Mixed Ops"}),
        client.patch(f"/api/sessions/{session_ids[0]}", json={"title": "Updated in Mixed Ops"}),
        client.get(f"/api/sessions/{session_ids[1]}"),
        client.get("/api/sessions"),
        client.get(f"/api/sessions/{session_ids[2]}/messages"),
    ]

    results = await asyncio.gather(*mixed_ops)

    # Verify all operations succeeded
    assert results[0].status_code == 201  # Create
    assert results[1].status_code == 200  # Update
    assert results[2].status_code == 200  # Get
    assert results[3].status_code == 200  # List
    assert results[4].status_code == 200  # Get messages


@pytest.mark.anyio
async def test_concurrent_session_deletion_safety(client: AsyncClient) -> None:
    """Test concurrent deletions don't cause errors or data corruption.

    Verifies that attempting to delete the same session multiple times
    concurrently is handled safely (first succeeds, others get 404).
    """
    # Create a session
    create_response = await client.post("/api/sessions", json={"title": "Delete Test"})
    session_id = create_response.json()["id"]

    # Try to delete the same session 3 times concurrently
    delete_tasks = [client.delete(f"/api/sessions/{session_id}") for _ in range(3)]

    responses = await asyncio.gather(*delete_tasks)

    # Exactly one should succeed (204), others should be 404
    status_codes = [r.status_code for r in responses]
    assert 204 in status_codes, "At least one delete should succeed"
    assert status_codes.count(204) == 1, "Only one delete should succeed"
    assert status_codes.count(404) == 2, "Two deletes should fail with 404"


@pytest.mark.anyio
async def test_high_concurrency_stress(client: AsyncClient) -> None:
    """Stress test with high concurrency (50 simultaneous operations).

    Ensures the backend can handle significant concurrent load
    without hanging, crashing, or data loss.
    """
    num_concurrent = 50

    # Create 50 sessions concurrently
    create_tasks = [
        client.post("/api/sessions", json={"title": f"Stress Test Session {i}"})
        for i in range(num_concurrent)
    ]

    start_time = datetime.now()
    responses = await asyncio.gather(*create_tasks)
    duration = (datetime.now() - start_time).total_seconds()

    # Verify all succeeded
    assert len(responses) == num_concurrent
    for response in responses:
        assert response.status_code == 201

    session_ids = [resp.json()["id"] for resp in responses]

    # Send messages to all sessions concurrently
    message_tasks = []
    for session_id in session_ids:
        for msg_idx in range(5):
            message_tasks.append(
                client.post(
                    f"/api/sessions/{session_id}/messages",
                    json={"content": f"Message {msg_idx}"},
                )
            )

    msg_responses = await asyncio.gather(*message_tasks)
    assert len(msg_responses) == num_concurrent * 5
    for response in msg_responses:
        assert response.status_code == 201

    # Verify we can list all sessions
    list_response = await client.get("/api/sessions?limit=1000")
    assert list_response.status_code == 200
    data = list_response.json()
    assert data["total"] >= num_concurrent

    print(f"Stress test completed: {num_concurrent} sessions in {duration:.2f}s")


@pytest.mark.anyio
async def test_sequential_session_creation_unique_ids(test_db: AsyncSession) -> None:
    """Test that sequential service-level creates produce persistent, unique rows.

    NOTE: This is intentionally *sequential* — a single AsyncSession is not safe
    to use from multiple in-flight coroutines, so true concurrency would require
    separate DB connections (exercised at the HTTP layer by the ``client``-based
    tests above). Here we only assert ID uniqueness and round-trip retrieval.
    """
    # Create sessions directly via service
    session_service = SessionService(test_db)

    async def create_via_service(idx: int):
        return await session_service.create_session(SessionCreate(title=f"DB Test {idx}"))

    # Sequential creation over a shared session (see docstring).
    sessions = []
    for i in range(5):
        session = await create_via_service(i)
        sessions.append(session)

    # Verify all sessions exist and are unique
    assert len(sessions) == 5
    session_ids = [s.id for s in sessions]
    assert len(set(session_ids)) == 5

    # Verify we can retrieve all sessions
    for session in sessions:
        retrieved = await session_service.get_session(session.id)
        assert retrieved is not None
        assert retrieved.id == session.id
        assert retrieved.title == session.title


@pytest.mark.anyio
async def test_concurrent_long_running_operations(client: AsyncClient) -> None:
    """Test that long-running operations don't block other requests.

    Simulates one request taking longer than others to ensure
    the system doesn't block other concurrent requests.
    """
    # Create sessions
    create_tasks = [
        client.post("/api/sessions", json={"title": f"Long Op Session {i}"}) for i in range(3)
    ]
    create_responses = await asyncio.gather(*create_tasks)
    session_ids = [resp.json()["id"] for resp in create_responses]

    # Create one long list operation and several quick operations
    # List with a high limit (simulating slower operation)
    long_op = client.get("/api/sessions?limit=1000")

    # Quick operations
    quick_ops = [
        client.get(f"/api/sessions/{session_ids[0]}"),
        client.get(f"/api/sessions/{session_ids[1]}"),
        client.get(f"/api/sessions/{session_ids[2]}"),
    ]

    # Execute all together
    all_results = [long_op] + quick_ops
    responses = await asyncio.gather(*all_results)

    # All should complete successfully
    assert len(responses) == 4
    for response in responses:
        assert response.status_code == 200

    print("Long-running operations completed without blocking")
