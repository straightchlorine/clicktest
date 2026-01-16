# ClickTest - Automated Visual Testing for Desktop Applications

**Automated visual regression testing for Electron and desktop applications using AI agents.**

ClickTest automates GUI testing of desktop applications by recording user
interactions, capturing visual states, and detecting regressions.

## Core Features

- **Visual Regression Detection** - Automatically compare screenshots, detect UI changes
- **Non-blocking Concurrent Testing** - Run multiple app tests in parallel without interference
- **Real-time Streaming** - Watch test progress in real-time as it happens
- **Screenshot Evidence** - Every action captured with visual proof
- **Flexible Test Scenarios** - Define click sequences, form filling, navigation workflows
- **Persistent Test History** - Track test results over time, identify flaky tests
- **Docker Ready** - Full containerized setup for local and CI/CD environments

## Installation

### Clone Repository (with Dependencies)

ClickTest uses git submodules to manage dependencies. Clone with `--recurse-submodules`:

```bash
# Clone with submodules
git clone --recurse-submodules https://github.com/yourusername/clicktest.git

# Or if you already cloned without submodules:
cd clicktest
git submodule update --init --recursive
```

See [DEPENDENCIES.md](./DEPENDENCIES.md) for detailed information about
external dependencies and how to update them.

## Getting Started

### Using Docker (Recommended)

```bash
# Start the full ClickTest platform
docker-compose up --build

# ClickTest will be available at:
# - API: http://localhost:8000
# - API Docs: http://localhost:8000/docs
# - Desktop viewer: http://localhost:8080 (VNC noVNC viewer)
```

### Local Development

```bash
cd backend

# Install dependencies
pip install -r requirements.txt

# Set API key
export ANTHROPIC_API_KEY=sk-ant-...

# Run backend
python run.py

# Run tests
pytest tests/ -v

# Check API docs
open http://localhost:8000/docs
```

## API Endpoints

### Test Sessions
```bash
POST   /api/sessions                    # Create test session
GET    /api/sessions                    # List all sessions
GET    /api/sessions/{id}              # Get session details
PATCH  /api/sessions/{id}              # Update session
DELETE /api/sessions/{id}              # Delete session
```

### Test Execution
```bash
POST   /api/sessions/{id}/messages            # Queue test scenario
GET    /api/sessions/{id}/messages            # Get test history
POST   /api/sessions/{id}/messages/stream     # Stream test execution (SSE)
```

### Desktop Access
```bash
GET    /api/sessions/{id}/vnc                 # Get VNC display info for viewing
```

## Testing Parallel Execution

ClickTest is designed for **true concurrent testing** - multiple app instances run simultaneously without blocking.

```bash
cd backend

# Run all tests
pytest tests/ -v

# Run concurrent execution tests
pytest tests/test_concurrent.py -v

# Key test scenarios:
# - test_concurrent_multiple_sessions - 2+ apps testing in parallel
# - test_non_blocking_agent_execution - Confirms non-blocking behavior
# - test_visual_regression_detection - Screenshot comparison
```

## Project Structure

```
clicktest/
├── backend/
│   ├── app/
│   │   ├── agents/      # AI agent orchestration + Claude integration
│   │   ├── api/         # FastAPI endpoints (test sessions, execution)
│   │   ├── models/      # SQLAlchemy DB models (sessions, test results)
│   │   ├── schemas/     # Request/response schemas
│   │   ├── services/    # Business logic (test management)
│   │   ├── config.py    # Environment & settings
│   │   ├── database.py  # Async database layer
│   │   └── main.py      # FastAPI app
│   ├── tests/           # 40+ unit, integration, concurrent tests
│   ├── run.py           # Dev server entry point
│   └── requirements.txt
├── computer-use-demo/   # Anthropic's computer use integration
├── frontend/            # Web UI for test management & viewing
├── docker-compose.yml   # Full stack orchestration
└── run-docker.sh        # Helper script
```

## How ClickTest Works

1. **Define Test Scenario** - Describe the test workflow (click buttons, enter text, navigate)
2. **Agent Takes Over** - AI reads your description and navigates the app automatically
3. **Capture Evidence** - Screenshots taken at each step, stored with timestamps
4. **Visual Comparison** - New screenshots compared against baseline for regressions
5. **Generate Report** - Detailed test results with visual diffs, pass/fail status

## Configuration

```bash
# Required
ANTHROPIC_API_KEY=sk-ant-...                              # Claude API key

# Optional
DEBUG=false                                              # Enable debug logging
DATABASE_URL=sqlite+aiosqlite:///clicktest.db            # Database connection
API_PORT=8000                                            # Backend API port
WIDTH=1920                                               # Desktop width
HEIGHT=1080                                              # Desktop height
ANTHROPIC_DEFAULT_MODEL=claude-opus-4-5-20251101         # Model selection (see docs/MODEL_OPTIONS.md)
```

## Real-time Test Execution

```bash
# Stream test execution as it happens
curl -X POST http://localhost:8000/api/sessions/{id}/messages/stream \
  -H "Content-Type: application/json" \
  -d '{"content": "Open calculator app and test 2+2"}' \
  --no-buffer

# Real-time events:
# data: {"type": "message_started", ...}       # Test starting
# data: {"type": "tool_use", "data": {"name": "screenshot"}}  # Taking screenshot
# data: {"type": "tool_result", ...}           # Result captured
# data: {"type": "text", "data": {"text": "..."}}  # Test commentary
# data: {"type": "message_completed", ...}     # Test finished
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

## Development Roadmap

See **[IMPLEMENTATION_PLAN.md](./IMPLEMENTATION_PLAN.md)** for detailed development roadmap including:
- MVP scope and success criteria
- Technical architecture decisions

## Attribution

ClickTest builds on [Anthropic's Computer Use Demo](https://github.com/anthropics/claude-quickstarts) for desktop automation capabilities. Gratefully acknowledged are:
- The original computer-use-demo for agent orchestration patterns
- Claude Opus for visual reasoning and action planning
- The open source testing community for best practices

## License

This project is licensed under MIT. See [LICENSE](./LICENSE) for details.

The computer-use-demo directory is part of Anthropic's claude-quickstarts and follows its respective licensing.
