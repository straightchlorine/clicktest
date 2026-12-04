# ClickTest Architecture

ClickTest runs GUI tests written in plain language. Each test is carried out by a
Claude agent on its own virtual Linux desktop; up to four run at once in one container.

## Overview

```mermaid
flowchart LR
    UI["Web UI<br/>frontend/index.html<br/>:8080"]
    API["FastAPI backend<br/>backend/app<br/>:8000"]
    DB[("SQLite")]
    WS["websockify + noVNC<br/>:6080"]
    pool["Display pool<br/>Xvfb + x11vnc per desktop"]
    V["computer_use_demo<br/>(vendored)"]
    LLM["Anthropic API"]

    UI -- "REST + SSE" --> API
    API --> DB
    API --> V
    V -- "xdotool, scrot, bash" --> pool
    V --> LLM
    UI -- "iframe: desktop.html?token=dN" --> WS
    WS -- "VNC 590N, localhost" --> pool
```

Three processes (`docker/entrypoint.clicktest.sh`): `http.server` on 8080 serves
`frontend/`; `uvicorn app.main:app` on 8000 is the API; one `websockify` on 6080,
started by the backend, serves the noVNC viewer and proxies VNC for every desktop.
Desktops are started by the backend when a session needs one.

## Backend (`backend/app`)

| Path | Role |
|---|---|
| `main.py`, `config.py`, `auth.py` | App factory and startup, settings, `X-API-Key` check |
| `api/`, `services/`, `models/`, `schemas/` | Routes, database operations, models, schemas |
| `middleware/rate_limit.py` | Rate limit on the stream endpoint |
| `agents/agent.py` | `AgentService`: one agent run, persistence, status, events |
| `agents/runner.py`, `mock_runner.py` | Runner for the vendored loop on a worker thread; scripted mock |
| `agents/registry.py`, `displays.py` | Active runner per session (for cancel); `DisplayPool` |
| `agents/vendor_compat.py` | The only code that touches `computer_use_demo` |

### API

Except `/health` and `/api/config`, routes require `X-API-Key` when `API_ACCESS_KEY`
is set and mock mode is off; otherwise the API is open.

```
POST   /api/sessions                      create a session
GET    /api/sessions                      list (skip, limit, status)
GET    /api/sessions/{id}                 get
PATCH  /api/sessions/{id}                 update title or status
DELETE /api/sessions/{id}                 delete; cancels its runner, frees its desktop
GET    /api/sessions/{id}/messages        messages with their tool calls
POST   /api/sessions/{id}/messages        store a user message, no agent run
POST   /api/sessions/{id}/messages/stream run the agent, stream events (SSE)
POST   /api/sessions/{id}/abort           cancel the running agent; 404 if none
GET    /api/sessions/{id}/vnc             {session_id, display, vnc_url}
GET    /health
GET    /api/config                        {mock_mode, environment, model, max_displays}
```

`/vnc` returns nulls until the desktop has started, and always in mock mode;
`vnc_url` is `http://{NOVNC_HOST}:{NOVNC_PORT}/desktop.html?token=d{N}`.

### Stream events

`POST .../messages/stream` takes `{content}` and answers with `text/event-stream`;
each message is `data: <json>` with a `type` and a `data` object.

| Type | Source | Meaning |
|---|---|---|
| `message_created` | `AgentService` | The user message was stored |
| `message_started` | `AgentService` | The assistant message exists; carries its id |
| `text`, `thinking` | runner | Model output |
| `tool_use`, `tool_result` | runner | A tool call (`id`, `name`, `input`) and its result (`tool_use_id`, `output`, `error`) |
| `error` | runner or service | The run failed |
| `message_completed` | `AgentService` | `status` is `success` or `stopped`, with the final text |

A failed run ends the stream without `message_completed`. A client disconnect
cancels the runner.

### Run lifecycle

`AgentService.run_agent` (`agents/agent.py`):

1. Store the user message, emit `message_created`, set the session to `running`.
2. Replay earlier messages as text only (stored tool calls are not in the API form
   that needs a `tool_result` per `tool_use`). Append `DESKTOP_NOTE` (zoom before
   clicking small targets) to the user's text for this call only; it is not stored.
3. In real mode, require `ANTHROPIC_API_KEY` and acquire the session's desktop.
4. Register the runner, create the assistant message, emit `message_started`.
5. Store each `tool_use` as a `ToolCall`, mark it `executed` or `failed` on its
   `tool_result`, and forward every event.
6. Final status: `stopped` if cancelled, `failed` if an `error` event was seen (an
   empty assistant message is deleted), else `completed`. A missing desktop or key
   or an unexpected exception also ends `failed` with an `error` event. The runner
   is always unregistered and the desktop marked idle.

A follow-up is another stream request for the same session and desktop;
`FOLLOW_UP_NOTE` tells the model that earlier tool calls are not shown.

### The agent runner

`AsyncAgentRunner` (`agents/runner.py`) wraps the vendored `sampling_loop`, which is
async but uses a synchronous Anthropic client.

- The loop runs under `asyncio.run` on a worker thread (`CapacityLimiter`);
  callbacks queue `AgentEvent`s with `call_soon_threadsafe` and `run()` yields them.
- On timeout the runner yields an `error` event, so the session ends `failed`.
- `cancel()` sets a stop flag and pushes a sentinel. A thread cannot be killed: the
  call in flight finishes, then the next callback raises and unwinds the loop.
- API errors are reduced to a status code and the API's message, never request
  headers, so the key cannot reach the UI.

The model is `ANTHROPIC_DEFAULT_MODEL`, else `claude-haiku-5-5` (dev) or
`claude-opus-5-5` (prod); `MODEL_TO_TOOL_VERSION` picks the tool version.

### Mock mode

With `MOCK_MODE=true` no key or desktops are needed. `MockAgentRunner` plays a
scripted sequence of the same events, chosen by keywords in the last user message.
The display pool is not started; authentication and the rate limit are off.

### Vendored code

`vendor/claude-quickstarts` is never edited. `vendor_compat.py` adds it to
`sys.path` (`CLICKTEST_VENDOR_PATH`, or the first `PYTHONPATH` entry) and patches at
import:

- `_response_to_params` drops fields the API rejects from `tool_use` blocks.
- The computer and bash tools read the run's display from a `ContextVar`
  (`current_display`), since `os.environ` is shared by all runs.
- Two lines of the system prompt are replaced to describe launching GUI applications
  and the installed ones.

## Virtual desktops

`DisplayPool` (`agents/displays.py`) holds at most `MAX_DISPLAYS` desktops
(default 4). Desktop N is `Xvfb :N` (no TCP listener), `fluxbox`, `x11vnc` on
`127.0.0.1:590N` without a password, and a home `/tmp/homeN`. At startup in real
mode, `start()` writes a token file (`dN: 127.0.0.1:590N`, one line per slot) and
starts one `websockify` with the `TokenFile` plugin on `NOVNC_PORT`. If `websockify`
or `Xvfb` is missing, desktops are disabled with a warning.

- `acquire(session_id)` returns the session's desktop and marks it busy, or starts
  one on the lowest free number. If all are taken, it stops and reuses the
  least recently used idle desktop. If all are busy it raises
  `NoDisplayAvailableError` and the run fails.
- `mark_idle` runs when a run ends; the desktop and its windows stay for follow-ups.
- `release` runs on session delete: it stops the processes and removes the home.

`DEBUG`, `ANTHROPIC_API_KEY` and `API_ACCESS_KEY` are removed from the environment
of every desktop process and the frontend server. `main.py` also removes them from
its own environment and calls `prctl(PR_SET_DUMPABLE, 0)`, so the agent's shell
(same user) cannot read them from `/proc`.

## Frontend (`frontend/index.html`)

One file of HTML, CSS and JavaScript, no build step. It reads `/api/config` for the
mode and desktop count, creates a session per filled test field and opens all
streams at once. Each desktop has a frame with an event log; in real mode the frame
embeds `desktop.html?token=dN` once `/vnc` returns an address. A timeline draws the
events per desktop. An enlarged frame takes a follow-up (same session and desktop)
or a first test, and Stop calls `/abort` for one desktop or all.

## Persistence

SQLite through SQLAlchemy async, created with `create_all`, no migrations, in the
Docker volume `/home/computeruse/data`. Connections use WAL, `synchronous=NORMAL`
and a 30 second busy timeout, so parallel sessions can commit at once.

```
sessions   id, title, status (active|running|completed|failed|stopped), created_at, updated_at
messages   id, session_id, role (user|assistant), content, thinking_content, created_at
tool_calls id, message_id, tool_name, input (JSON text), output, error,
           status (pending|executed|failed), created_at
```

Deleting a session removes its rows explicitly. Image data is not stored.

## Concurrency limits

| Limit | Value | Where |
|---|---|---|
| Desktops, so concurrent real runs | 4 (`MAX_DISPLAYS`) | `config.py`, `docker-compose.yml` |
| Worker threads for agent loops | 20 (`AGENT_THREAD_CAPACITY`) | `agents/runner.py` |
| Run time | 300 s (`AGENT_TIMEOUT_SECONDS`) | `config.py` |
| Stream requests per client IP | 20 per 60 s (`RATE_LIMIT_MAX_REQUESTS`, `RATE_LIMIT_WINDOW_SECONDS`) | `middleware/rate_limit.py` |

The rate limit counts in memory and reads `X-Forwarded-For` only when
`RATE_LIMIT_TRUST_PROXY` is true. Each desktop costs about 100 MB, and Firefox needs
the 1 GB `/dev/shm` set in `docker-compose.yml`. Runners, the pool and the rate
limit are process-local, so there is one backend process per container.

## Security

- `docker-compose.yml` publishes 8000, 8080 and 6080 on `127.0.0.1` only. The API,
  the UI and the desktops have no authentication by default.
- `x11vnc` listens on localhost; only websockify, with tokens `d1` to `dN`, is
  reachable.
- The agent has a shell, so the real agent runs only in the container, as the
  unprivileged `computeruse` user.
- Every real run is billed; the timeout, rate limit and stop on disconnect bound it.
