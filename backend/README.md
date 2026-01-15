# ClickTest Backend

FastAPI backend for ClickTest - manages test sessions, executes tests via AI agents, and provides real-time streaming of test execution.

## Core Features

- **Test Session Management**: Create and manage test sessions for desktop applications
- **Real-time Streaming**: Server-Sent Events (SSE) for live test execution progress
- **Visual Regression Testing**: Screenshot capture and comparison (in development)
- **Non-blocking Concurrency**: Multiple tests run in parallel without blocking
- **AI-Powered Execution**: Claude agent orchestration for desktop automation
- **Persistent Storage**: SQLite (dev) / PostgreSQL (prod) with SQLAlchemy ORM
- **REST API**: OpenAPI documentation at `/docs`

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

### Test Sessions

- `POST /api/sessions` - Create test session
- `GET /api/sessions` - List all sessions
- `GET /api/sessions/{id}` - Get session details
- `PATCH /api/sessions/{id}` - Update session
- `DELETE /api/sessions/{id}` - Delete session

### Test Execution

- `POST /api/sessions/{id}/messages` - Queue test scenario
- `GET /api/sessions/{id}/messages` - Get test history
- `POST /api/sessions/{id}/messages/stream` - Stream test execution (SSE)

### Desktop Viewing

- `GET /api/sessions/{id}/vnc` - Get VNC display info

### Upcoming (Phase 2+)

- `POST /api/scenarios` - Create test scenario
- `GET /api/scenarios` - List scenarios
- `GET /api/results/{id}` - Get test results
- `GET /api/results/{id}/diff` - Get visual regression diff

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

## Extending for ClickTest Features

The current backend provides the foundation. Next phases add:

### Phase 2: Test Scenarios & Visual Regression
- Add `TestScenario` model for structured test definitions
- Add `ScreenshotComparison` for visual diff results
- Implement visual regression detection algorithm
- Create scenario CRUD endpoints

### Phase 3: Test Results & Reporting
- Add `TestRun` and `TestResult` models
- Create results visualization endpoints
- Implement diff image generation

### Phase 4: Analytics & History
- Historical test tracking
- Flaky test detection
- Pass rate trending
- Performance metrics

See [IMPLEMENTATION_PLAN.md](../IMPLEMENTATION_PLAN.md) for detailed roadmap.

## Docker

See root `docker-compose.yml` for containerized deployment.

## Contributing

This backend is actively being extended. See [IMPLEMENTATION_PLAN.md](../IMPLEMENTATION_PLAN.md) for current priorities and how to contribute.
