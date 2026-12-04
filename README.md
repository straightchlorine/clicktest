<h1 align="center">ClickTest</h1>

<div align="center">

[Codeberg](https://codeberg.org/piotrkrzysztof/clicktest) &middot; [GitHub mirror](https://github.com/straightchlorine/clicktest)

[![Docker Pulls](https://img.shields.io/docker/pulls/straightchlorine/clicktest.svg)](https://hub.docker.com/r/straightchlorine/clicktest)
[![ghcr.io](https://img.shields.io/badge/ghcr.io-latest-blue?logo=github)](https://github.com/straightchlorine/clicktest/pkgs/container/clicktest)

GUI tests written in plain language, each carried out by a Claude agent on a virtual desktop of its own.

</div>

<p align="center">
  <img src="docs/demo-real-run.gif"
       width="800"
       alt="Four tests running at once, each on its own live desktop: a calculator, Firefox, an xterm window and a second Firefox page. Under the desktops, the timeline of every agent's steps drawn as a musical score. Sped up 3 times.">
</p>

Type up to four tests, one per field, for example "Compute 42 × 37 in the calculator". A
Claude agent (`claude-haiku-5-5` by default) carries out each one with screenshots, mouse
and keyboard on its own Linux desktop, all at once in a single Docker container. Every
desktop streams live to the browser.

## Architecture

```mermaid
graph LR
    UI[Web UI] -->|POST messages/stream<br/>SSE back| API
    subgraph box["ClickTest container"]
        API[FastAPI + AgentService<br/>MOCK_MODE: scripted runner] --> Run[AsyncAgentRunner<br/>computer-use loop]
        API --> Pool[Display pool]
        Pool --> Desk[Desktops :1 to :4]
        Run -->|xdotool, scrot| Desk
        Desk --> WS[websockify :6080]
        API --> DB[(SQLite)]
    end
    Run -->|Messages API| Claude((Claude API))
    WS -.->|noVNC, view only| UI
```

`POST /api/sessions/{id}/messages/stream` answers with Server-Sent Events. `AgentService`
takes a desktop from the pool and starts a runner. The agent loop is the synchronous
sampling loop from Anthropic's computer-use-demo, so `AsyncAgentRunner` runs it on a worker
thread and passes events back through a queue. Sessions, messages and tool calls are stored
in SQLite.

A desktop is an Xvfb display with fluxbox and x11vnc. The pool gives each session one,
created on its first run and kept for follow-ups until the session is deleted or, with the
pool full, it is the least recently used idle one. One websockify serves all desktops; the
browser picks one with a token.

## What it does

- Runs every filled field as a test, all at once
- Gives each test its own desktop, at most `MAX_DISPLAYS` (4 by default)
- Streams every step to the wall and the score as it happens
- Enlarges a desktop to show its step log and take a follow-up on the same session and desktop
- Stops runs on request (Stop all, or per desktop), on a dropped connection or after 300 s
- Runs without an API key when `MOCK_MODE=true`, with scripted scenarios and no desktops

<p align="center">
  <img src="docs/demo-real-followup.gif"
       width="800"
       alt="Desktop 1 enlarged after the calculator test. The follow-up 'Now divide that result by 6 in the same calculator. Tell me what it shows.' is typed and sent; the agent clicks the divide, 6 and equals keys and the calculator shows 259. Real time.">
</p>

## Limits

- The agent's final message is the result: there is no screenshot comparison and no
  pass/fail verdict.
- Isolation is per display, not per container. Agents have a shell, run as the backend's
  Unix user and share the container's filesystem outside their home directories. The API
  key is stripped from their environment, but this is hardening, not a security boundary:
  use a key with a spend limit.
- No authentication by default, so `docker compose` binds all ports to 127.0.0.1.
  `API_ACCESS_KEY` enables an `X-API-Key` check, but the page does not send it, so only
  direct API calls work then.
- The page keeps no state: reloading clears the wall and closing it stops the agents.
- A follow-up carries the earlier conversation as text only; the agent takes a new screenshot.
- Real mode allows 20 starts a minute per client address.

## Running locally

Prerequisites: Docker with the compose plugin. Development needs
[uv](https://docs.astral.sh/uv/) and Python 3.11 or newer.

```bash
git clone --recurse-submodules https://codeberg.org/piotrkrzysztof/clicktest.git
cd clicktest
MOCK_MODE=true docker compose up -d --build   # mock mode, no API key needed
```

Open http://localhost:8080 and press Run: the fields are prefilled with four tests.

### Real agents

```bash
cp backend/.env.example backend/.env                  # then set ANTHROPIC_API_KEY in it
docker compose --env-file backend/.env up -d --build  # compose does not read backend/.env by itself
```

Every real run is billed by Anthropic, and the real agent runs only in the container. The
default model is `claude-haiku-5-5`; `ANTHROPIC_DEFAULT_MODEL` overrides it.

### Published image

The same image is on Docker Hub (`straightchlorine/clicktest`) and GHCR
(`ghcr.io/straightchlorine/clicktest`):

```bash
docker run -d --shm-size 1g \
  -p 127.0.0.1:8080:8080 -p 127.0.0.1:8000:8000 -p 127.0.0.1:6080:6080 \
  -v clicktest-data:/home/computeruse/data \
  -e ANTHROPIC_API_KEY=sk-ant-... \
  straightchlorine/clicktest                     # or -e MOCK_MODE=true without a key
```

### Development

```bash
cd backend
uv sync --extra dev
uv run pytest tests/ -q          # tests
uv run ruff check app tests      # lint
cd ..
uv run --project backend pyright backend/app    # types
```

## URLs

Web UI http://localhost:8080; API http://localhost:8000 (every route with its schema at
`/docs`); desktops http://localhost:6080 (one per session, embedded by the UI).

## Attributions

ClickTest builds on Anthropic's computer-use-demo from
[claude-quickstarts](https://github.com/anthropics/claude-quickstarts) (MIT), vendored as
a git submodule at `vendor/claude-quickstarts` and imported through
`backend/app/agents/vendor_compat.py`. The desktop viewer uses noVNC. The interface is set
in Public Sans (copyright 2015 The Public Sans Project Authors), under the SIL Open Font
License 1.1; the license text is in `frontend/fonts/OFL.txt`.

## License

MIT License. See [LICENSE](LICENSE) for details.

---

<div align="center">

To the only God, be honour and glory for ever and ever.

</div>
