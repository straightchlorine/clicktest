# Computer Use Backend API

Backend for managing Computer Use agent sessions with real-time streaming, database persistence, and support for concurrent sessions.

## Features

- **Session Management**: Create, retrieve, and manage chat sessions
- **Real-time Streaming**: Server-Sent Events (SSE) for real-time progress updates
- **Database Persistence**: SQLAlchemy ORM with SQLite (dev) / PostgreSQL (prod)
- **Concurrent Sessions**: Support for simultaneous agent requests without race conditions
- **Computer Use Integration**: Direct integration with the Computer Use agent loop
- **REST API**: Clean RESTful API with OpenAPI documentation

## Project Structure

```
backend/
├── app/
│   ├── models/              # SQLAlchemy ORM models
│   │   ├── session.py
│   │   ├── message.py
│   │   └── tool_call.py
│   ├── schemas/             # Pydantic schemas (TBD)
│   ├── api/                 # API route handlers (TBD)
│   ├── services/            # Business logic (TBD)
│   ├── agents/              # Agent integration (TBD)
│   ├── config.py            # Configuration management
│   ├── database.py          # Database setup
│   └── main.py              # FastAPI app creation
├── migrations/              # Alembic migrations (TBD)
├── tests/                   # Test suite (TBD)
├── pyproject.toml           # Project metadata and dependencies
├── run.py                   # Entry point
└── README.md                # <- You're here
```

## Setup & Development

### Prerequisites

- Python 3.11+
- pip or uv package manager

### Installation

1. Navigate to the backend directory:
```bash
cd backend
```

2. Install dependencies:
```bash
pip install -e .
# or with dev dependencies:
pip install -e ".[dev]"
```

3. Create a `.env` file from the example:
```bash
cp .env.example .env
```

4. Update `.env` with your configuration:
```
ANTHROPIC_API_KEY=your_api_key_here
```

### Running the Server

```bash
python run.py
```

The server will start at `http://localhost:8000`

Visit `http://localhost:8000/docs` for interactive API documentation.

### Database

#### Initialize Database

The database is automatically initialized on server startup.

#### Create Alembic Migration (TBD)

```bash
alembic revision --autogenerate -m "migration name"
alembic upgrade head
```

## API Endpoints

### Health Check

```
GET /health
```

Response:
```json
{
  "status": "ok",
  "app": "Computer Use Backend",
  "version": "0.1.0"
}
```

### Sessions (TBD)

- `POST /api/sessions` - Create new session
- `GET /api/sessions` - List all sessions
- `GET /api/sessions/{id}` - Get session details
- `DELETE /api/sessions/{id}` - Delete session

### Messages (TBD)

- `POST /api/sessions/{session_id}/messages` - Send message
- `GET /api/sessions/{session_id}/messages` - Get chat history
- `GET /api/sessions/{session_id}/stream` - Stream SSE updates

## Code Quality

### Pre-commit

```bash
git commit
```

Configured pre-commits are enough to keep things nice :)
Runs ruff and pyright automatically.

### Tests

```bash
pytest
# or run a specific test:
pytest tests/path_to_test.py::test_name -v
```

## Docker

See root `docker-compose.yml` for containerized deployment.

## Next Steps

1. Create Pydantic schemas for API request/response validation
2. Implement session management endpoints
3. Add message history endpoints
4. Integrate Computer Use agent loop
5. Implement SSE streaming for real-time updates
6. Add comprehensive tests
7. Create database migrations with Alembic
