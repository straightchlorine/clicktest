# ClickTest Architecture

## System Overview

```
┌─────────────────────────────────────────────────────────┐
│                   React Frontend                         │
│              (Test Definition & Results)                │
└────────────────┬────────────────────────────────────────┘
                 │
                 │ REST API + SSE Streaming
                 │
┌────────────────┴────────────────────────────────────────┐
│              FastAPI Backend                            │
│          (Session & Test Management)                    │
├─────────────────────────────────────────────────────────┤
│  Routing Layer      (API endpoints)                     │
│  ↓                                                      │
│  Service Layer      (Business logic)                    │
│  ↓                                                      │
│  Agent Orchestration (Claude + Computer Use)           │
│  ↓                                                      │
│  Database Layer     (SQLAlchemy)                        │
└──────────┬──────────────────────────┬──────────────────┘
           │                          │
    ┌──────┴──────┐          ┌────────┴─────────┐
    │ SQLite/Pg   │          │ X11 Displays     │
    │ (Metadata)  │          │ (Xvfb + VNC)     │
    └─────────────┘          └──────────────────┘
           │                          │
           │                          │
    ┌──────┴──────────────────────────┴──────┐
    │     Desktop Automation                 │
    │     (App screenshots & interaction)    │
    └────────────────────────────────────────┘
```

## Component Architecture

### 1. Frontend Layer

**Technology**: React + TypeScript + Vite

**Components**:
- `ScenarioEditor` - Define test scenarios
- `Dashboard` - Monitor test execution
- `ResultsViewer` - View test results
- `ScreenshotDiff` - Visual regression viewer

**Data Flow**:
1. User creates test scenario
2. Submits via REST API
3. Subscribes to SSE stream for real-time updates
4. Displays results and visual diffs

### 2. API Layer

**Technology**: FastAPI with async/await

**Endpoints**:
```python
Sessions:
  POST   /api/sessions              # Create session
  GET    /api/sessions              # List
  GET    /api/sessions/{id}         # Get
  PATCH  /api/sessions/{id}         # Update
  DELETE /api/sessions/{id}         # Delete

Messages (Test Execution):
  POST   /api/sessions/{id}/messages/stream    # Execute & stream
  GET    /api/sessions/{id}/messages           # History

Desktop:
  GET    /api/sessions/{id}/vnc                # Get display info
```

**Request/Response**:
- Pydantic schemas for validation
- JSON request/response bodies
- SSE streaming for long-running operations

### 3. Service Layer

**SessionService** (`app/services/session.py`)
- Manage session lifecycle
- Create/read/update/delete operations
- Non-blocking database operations

**AgentService** (`app/services/agent.py`)
- Orchestrate Claude agent execution
- Manage event streaming
- Handle tool calls

**ScreenshotService** (TBD)
- Screenshot comparison
- Visual diff generation
- Baseline management

### 4. Agent Layer

**Integration**: Anthropic's `computer-use-demo`

**Workflow**:
```
Test Scenario
    ↓
Parse into steps
    ↓
For each step:
  1. Take screenshot
  2. Send to Claude with current state
  3. Claude decides next action
  4. Execute action (click, type, etc)
  5. Capture result
    ↓
Compare with baseline
    ↓
Generate report
```

**Tools Available to Agent**:
- `computer_use_screenshot` - Capture desktop
- `computer_use_click` - Click on coordinates
- `computer_use_type` - Type text
- `computer_use_wait` - Wait for condition
- `computer_use_scroll` - Scroll window

### 5. Database Layer

**Technology**: SQLAlchemy with async support

**Models**:
```python
Session
  ├─ id: UUID
  ├─ title: str
  ├─ status: SessionStatus
  ├─ created_at: datetime
  └─ messages: List[Message]

Message
  ├─ id: UUID
  ├─ session_id: UUID (FK)
  ├─ role: MessageRole
  ├─ content: str
  ├─ tool_calls: List[ToolCall]
  └─ timestamp: datetime

ToolCall
  ├─ id: UUID
  ├─ message_id: UUID (FK)
  ├─ tool_name: str
  ├─ input: JSON
  ├─ output: str
  └─ status: ToolCallStatus
```

**Future Models** (Phase 2+):
```python
TestScenario
  ├─ id: UUID
  ├─ app_path: str
  ├─ steps: List[TestStep]
  └─ baseline_screenshots: Dict

TestRun
  ├─ id: UUID
  ├─ scenario_id: UUID
  ├─ status: TestRunStatus
  └─ results: List[TestResult]

ScreenshotComparison
  ├─ id: UUID
  ├─ baseline_path: str
  ├─ current_path: str
  ├─ diff_image_path: str
  └─ diff_percentage: float
```

### 6. Display Management

**X11 Display Isolation**:
Each test session gets its own:
- Xvfb virtual display (`:2`, `:3`, `:4`, etc)
- x11vnc VNC server (port 5902, 5903, 5904, etc)
- websockify proxy (port 6082, 6083, 6084, etc)

**Benefits**:
- True parallel execution (not emulated)
- Visual isolation (no interference)
- Independent screenshot capture per test

**Implementation** (`app/agents/agent.py`):
```python
# Display allocation with thread-safe locking
_display_lock = threading.Lock()
_session_displays: Dict[session_id, (display_num, vnc_port)]

def allocate_display(session_id):
    with _display_lock:
        display_num = _next_display_num
        _next_display_num += 1

    # Spawn Xvfb, x11vnc, websockify for this display
    # Set DISPLAY env var for this thread
    os.environ["DISPLAY"] = f":{display_num}"
```

## Data Flow

### Test Execution Flow

```
User Action (Frontend)
    │
    ├─ Create Session → POST /api/sessions
    │       │
    │       └─ SessionService.create_session()
    │           ├─ Allocate X11 display (agent.py:allocate_display)
    │           ├─ Create DB session record
    │           └─ Return session_id
    │
    ├─ Submit Test → POST /api/sessions/{id}/messages/stream
    │       │
    │       └─ AgentService.run_agent()
    │           ├─ Create user message record
    │           ├─ Build message history
    │           ├─ Create event queue
    │           ├─ Run sampling_loop in thread pool
    │           │   └─ For each agent step:
    │           │       ├─ output_callback() → queue.put_nowait(event)
    │           │       └─ tool_output_callback() → queue.put_nowait(event)
    │           └─ Yield events to client in real-time
    │
    └─ View Results → GET /api/sessions/{id}/messages
            │
            └─ SessionService.get_messages()
                ├─ Query DB for messages
                └─ Return with tool call details
```

### Event Streaming Flow

```
Agent runs in thread:
    ├─ Takes screenshot → output_callback()
    │   └─ events_queue.put_nowait({"type": "tool_use", ...})
    │
    ├─ Gets tool result → tool_output_callback()
    │   └─ events_queue.put_nowait({"type": "tool_result", ...})
    │
    └─ Emits text → output_callback()
        └─ events_queue.put_nowait({"type": "text", ...})

Main async loop yields from queue:
    while not sample_task.done():
        try:
            event = events_queue.get_nowait()
            yield event  # Send to client via SSE
        except queue.Empty:
            await asyncio.sleep(0.01)  # Don't busy-wait
```

## Concurrency Model

### Non-blocking Execution

**Problem**: Agent execution is synchronous (blocking). Multiple tests would queue.

**Solution**:
```python
# Run agent in thread pool (doesn't block event loop)
sample_task = asyncio.create_task(
    asyncio.to_thread(run_sampling_loop)
)

# While agent runs, main loop yields events
while not sample_task.done():
    event = events_queue.get_nowait()
    yield event

# Other requests processed while first test runs
```

**Result**: Multiple requests execute simultaneously

### Thread Safety

**Display Allocation**:
```python
_display_lock = threading.Lock()  # Prevents race condition

with _display_lock:
    display_num = _next_display_num  # Get unique number
    _next_display_num += 1
    _session_displays[session_id] = (display_num, vnc_port)
```

**Event Queue**:
```python
events_queue = queue.Queue()  # Thread-safe by default

# Callbacks from tool thread (safe)
events_queue.put_nowait(event)

# Main async loop (safe)
event = events_queue.get_nowait()
```

**Database**:
```python
# AsyncSession ensures proper async handling
async with get_session() as db:
    await db.execute(stmt)
    await db.commit()
```

## Scaling Considerations

### Current Limits
- Max concurrent displays: 14 (docker-compose ports 5900-5915)
- Memory per display: ~100-150 MB
- Thread pool workers: CPU count (typically 4-8)

### To Scale Beyond 14

1. **Increase Port Range**:
   ```yaml
   # docker-compose.yml
   ports:
     - "5900-5950:5900-5950"  # Supports :2-:50
     - "6080-6130:6080-6130"
   ```

2. **Database Optimization**:
   - Migrate to PostgreSQL for prod
   - Connection pooling
   - Query optimization

3. **Infrastructure**:
   - Run agent backend on multiple machines
   - Load balance across instances
   - Centralized database
   - Shared screenshot storage (S3)

## Security Considerations

### Display Isolation
- Each display accessible only via VNC on localhost
- WebSocket proxy (websockify) on localhost:6080+
- Only authenticated users can create sessions (TBD)

### API Security
- Input validation via Pydantic
- CORS configuration (TBD)
- Rate limiting (TBD)
- Authentication (TBD)

### Screenshot Storage
- Screenshots stored on disk (dev)
- For production: S3 with access controls
- Sensitive data in screenshots (be careful!)

## Future Improvements

1. **Visual Regression AI**
   - Use Claude's vision to detect meaningful changes
   - Reduce false positives from pixel-level diffs

2. **Test Intelligence**
   - Learn patterns from test history
   - Auto-generate test cases

3. **Multi-Environment**
   - Test same app on multiple OS/browsers
   - Configuration variants

4. **Real-time Collaboration**
   - WebSocket for live test viewing
   - Shared test session debugging

5. **CI/CD Integration**
   - GitHub Actions workflow
   - Report comments on PRs
   - Artifact storage
