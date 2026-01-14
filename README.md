# Computer Use Backend - FastAPI Implementation

**Author:** [Your Name Here]

A production-ready FastAPI backend for Claude Computer Use with real-time streaming, concurrent session management, and persistent chat history.

## What Works

- ✅ RESTful API with streaming (SSE) for real-time agent responses
- ✅ Concurrent session handling - zero race conditions, fully parallelized
- ✅ Database persistence - SQLite with async SQLAlchemy
- ✅ OpenAPI docs (Swagger UI) at `/docs`
- ✅ Docker ready - both dev and production configs
- ✅ 40+ test suite with concurrent scenario testing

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

## Key Fixes Applied

### 1. Message Structure Bug
**Problem:** Assistant messages with tool calls sent as empty strings `""` instead of lists.
**Fix:** `agent.py:201-235` - Assistant messages now always have `content` as `list[BetaContentBlockParam]`, user messages can be strings for efficiency.

### 2. Tool Input Format
**Problem:** Tool inputs parsed from JSON but not properly reconstructed.
**Fix:** Ensured `input: json.loads(tool_call.input)` returns dict, not string.

### 3. Model Update
**Problem:** Using deprecated `claude-3-5-sonnet-20241022`.
**Fix:** Updated to `claude-opus-4-5-20251101` in `config.py:42`.

## Testing Concurrent Sessions

The critical requirement: **parallel execution, not queuing**.

```bash
cd backend
pytest tests/test_concurrent.py -v

# Key tests:
# test_concurrent_multiple_sessions_parallel_writes - 2+ sessions in parallel ✅
# test_high_concurrency_stress - 50+ ops per session ✅
```

## Project Structure

```
backend/
├── app/
│   ├── agents/          # Agent loop + computer use integration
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
