# Computer Use Backend - FastAPI Implementation

**Author:** [Piotr Krzysztof Lis](https://www.linkedin.com/in/straightchlorine/)
**Demo:** [drive](https://drive.google.com/file/d/1G8wqhA03_S4NfpeNj6OrUAHf8fvNeK8Q/view?usp=sharing)

FastAPI backend for Claude Computer Use with real-time streaming, concurrent session management, and persistent chat history.

## What Works

- RESTful API with streaming (SSE) for real-time agent responses
- Concurrent session handling - handling race conditions, fully parallelized
- Database persistence - SQLite with async SQLAlchemy (changing `database.py` to PostgreSQL would probably work without any problems)
- OpenAPI docs (Swagger UI) at `/docs`
- Docker ready
- test suite with concurrent scenario testing

## Quick Start

### Backend

```bash
cd backend

# Install & run
pip install -r requirements.txt
python run.py

# Test
pytest tests/ -v

# Open http://localhost:8000/docs
```

### Docker

```bash
# Full stack
docker-compose up --build

# Backend only
cd backend
docker build -t computer-use-backend:local .
docker run -e ANTHROPIC_API_KEY=$ANTHROPIC_API_KEY -p 8000:8000 computer-use-backend:local
```

## API Endpoints

```bash
# Sessions
POST   /api/sessions                    # Create session
GET    /api/sessions                    # List all
GET    /api/sessions/{id}              # Get one
PATCH  /api/sessions/{id}              # Update
DELETE /api/sessions/{id}              # Delete

# Messages (Non-streaming)
POST   /api/sessions/{id}/messages     # Send message
GET    /api/sessions/{id}/messages     # Get history

# Messages (Streaming with SSE)
POST   /api/sessions/{id}/messages/stream  # Stream agent response
```

## Testing Concurrent Sessions

The critical requirement: **parallel execution, not queuing**.

```bash
cd backend
pytest tests/test_concurrent.py -v

# Key tests:
# test_concurrent_multiple_sessions_parallel_writes - 2+ sessions in parallel
# test_high_concurrency_stress - 50+ ops per session
```

## Project Structure

```
backend/
├── app/
│   ├── agents/         # Agent loop + computer use integration
│   ├── api/            # FastAPI routes (sessions, messages)
│   ├── models/         # SQLAlchemy models
│   ├── schemas/        # Pydantic request/response schemas
│   ├── services/       # Business logic
│   ├── config.py       # Settings (model, API key, etc)
│   ├── database.py     # SQLAlchemy + async session
│   └── main.py         # FastAPI app factory
├── tests/              # 40+ tests (unit + integration + concurrent)
├── run.py              # Dev server entry
└── requirements.txt
```

## Environment Variables

```bash
ANTHROPIC_API_KEY=sk-ant-...
DEBUG=false
DATABASE_URL=sqlite+aiosqlite:///computer_use.db
API_PORT=8000
WIDTH=1920          # VNC desktop width (supports concurrent tasks side-by-side)
HEIGHT=1080         # VNC desktop height
```

## Streaming Example

```bash
curl -X POST http://localhost:8000/api/sessions/{id}/messages/stream \
  -H "Content-Type: application/json" \
  -d '{"content": "Search weather in Dubai"}' \
  --no-buffer

# Streams JSON events in real-time:
# data: {"type": "message_created", ...}
# data: {"type": "message_started", ...}
# data: {"type": "tool_use", ...}
# data: {"type": "tool_result", ...}
# data: {"type": "message_completed", ...}
```

## CI/CD Ready

Pretty simple GitHub actions workflows - helpful nevertheless - especially the coverage.

```bash
# Type check
pyright app/

# Format check
ruff format --check app/ tests/

# Lint
ruff check app/ tests/

# Test coverage (81%)
pytest tests/ --cov=app --cov-report=term-missing
```

## Production Deployment

See `backend/README.md` for detailed deployment instructions with Gunicorn + Nginx.

## Computer Use Demo

See `computer-use-demo/README.md` for instructions on using the original Computer Use agent loop. This backend integrates with the `sampling_loop` and tool collection from that repo.

## License

MIT
