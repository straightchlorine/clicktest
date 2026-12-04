"""Tests for per-session virtual desktops: the pool, the vendor patches and the wiring."""

import importlib
import os
import sys
import threading
import time
from pathlib import Path
from typing import Any

import pytest
from app.agents import agent as agent_mod, displays as displays_mod, vendor_compat
from app.agents.displays import DisplayPool, NoDisplayAvailableError
from app.agents.registry import runner_registry
from app.agents.runner import AgentEvent, AgentRunConfig, AsyncAgentRunner
from app.api import sessions as sessions_api
from app.config import settings
from httpx import AsyncClient


class FakeProc:
    def __init__(self, argv: list[str]) -> None:
        self.argv = argv
        self.terminated = False

    def terminate(self) -> None:
        self.terminated = True

    def wait(self, timeout: float | None = None) -> int:
        return 0

    def kill(self) -> None:
        self.terminated = True


def make_pool(tmp_path: Path, max_displays: int = 4) -> tuple[DisplayPool, list[FakeProc]]:
    spawned: list[FakeProc] = []

    def spawn(argv: list[str], env: dict[str, str]) -> FakeProc:
        proc = FakeProc(argv)
        proc.env = env  # type: ignore[attr-defined]
        spawned.append(proc)
        return proc

    pool = DisplayPool(
        max_displays=max_displays,
        spawn=spawn,
        probe=lambda kind, num: True,
        home_root=tmp_path,
    )
    return pool, spawned


# --- pool -------------------------------------------------------------------


def test_same_session_gets_same_display(tmp_path: Path) -> None:
    pool, spawned = make_pool(tmp_path)
    first = pool.acquire("a")
    pool.mark_idle("a")
    assert pool.acquire("a") is first
    assert first.busy
    assert len(spawned) == 3  # Xvfb, fluxbox, x11vnc; nothing respawned


def test_different_sessions_get_different_displays_and_homes(tmp_path: Path) -> None:
    pool, spawned = make_pool(tmp_path)
    a, b = pool.acquire("a"), pool.acquire("b")
    assert a.num != b.num
    assert a.home != b.home and a.home.is_dir() and b.home.is_dir()
    assert (a.home / ".config").is_dir()
    xvfb = spawned[0]
    assert xvfb.argv[:2] == ["Xvfb", f":{a.num}"]
    assert xvfb.env["HOME"] == str(a.home)  # type: ignore[attr-defined]
    assert "DEBUG" not in xvfb.env  # type: ignore[attr-defined]
    assert f"{5900 + a.num}" in spawned[2].argv


def test_fifth_session_evicts_least_recently_used_idle(tmp_path: Path) -> None:
    pool, spawned = make_pool(tmp_path)
    for name in "abcd":
        pool.acquire(name)
    pool.mark_idle("c")
    pool.mark_idle("b")
    victim_procs = list(pool.get("c").procs)  # type: ignore[union-attr]
    new = pool.acquire("e")
    assert pool.get("c") is None
    assert pool.get("b") is not None
    assert new.num == 3
    assert all(p.terminated for p in victim_procs)


def test_all_busy_raises(tmp_path: Path) -> None:
    pool, _ = make_pool(tmp_path, max_displays=2)
    pool.acquire("a")
    pool.acquire("b")
    with pytest.raises(NoDisplayAvailableError, match="All 2 desktops are busy"):
        pool.acquire("c")


def test_release_frees_slot_and_terminates(tmp_path: Path) -> None:
    pool, _ = make_pool(tmp_path, max_displays=1)
    display = pool.acquire("a")
    pool.release("a")
    assert pool.get("a") is None
    assert all(p.terminated for p in display.procs)
    assert not display.home.exists()
    assert pool.acquire("b").num == display.num


def test_failed_boot_cleans_up(tmp_path: Path) -> None:
    pool, spawned = make_pool(tmp_path)
    pool._probe = lambda kind, num: False
    pool._wait = lambda kind, num, timeout=5.0: (_ for _ in ()).throw(RuntimeError("not ready"))  # type: ignore[method-assign]
    with pytest.raises(RuntimeError):
        pool.acquire("a")
    assert pool.get("a") is None
    assert all(p.terminated for p in spawned)


def make_blocking_pool(tmp_path: Path, fail: bool = False):
    """Pool whose Xvfb spawn blocks until released; records who is inside spawn."""
    inside: list[str] = []
    release = threading.Event()
    both_in = threading.Event()
    lock = threading.Lock()

    def spawn(argv: list[str], env: dict[str, str]) -> FakeProc:
        if argv[0] == "Xvfb":
            with lock:
                inside.append(argv[1])
                if len(inside) >= 2:
                    both_in.set()
            release.wait(5)
            if fail:
                raise OSError("spawn failed")
        return FakeProc(argv)

    pool = DisplayPool(
        max_displays=4, spawn=spawn, probe=lambda kind, num: True, home_root=tmp_path
    )
    return pool, inside, release, both_in


def _in_thread(fn: Any, results: list[Any]) -> threading.Thread:
    def run() -> None:
        try:
            results.append(fn())
        except Exception as exc:
            results.append(exc)

    thread = threading.Thread(target=run)
    thread.start()
    return thread


def test_acquires_for_different_sessions_spawn_concurrently(tmp_path: Path) -> None:
    pool, inside, release, both_in = make_blocking_pool(tmp_path)
    results: list[Any] = []
    threads = [_in_thread(lambda n=n: pool.acquire(n), results) for n in "ab"]
    assert both_in.wait(3), f"spawns were serialised: {inside}"
    release.set()
    for t in threads:
        t.join(5)
    assert sorted(d.num for d in results) == [1, 2]


def test_get_and_mark_idle_do_not_wait_for_a_blocked_spawn(tmp_path: Path) -> None:
    pool, inside, release, _ = make_blocking_pool(tmp_path)
    results: list[Any] = []
    thread = _in_thread(lambda: pool.acquire("a"), results)
    while not inside:
        time.sleep(0.01)
    started = time.monotonic()
    assert pool.get("a") is None  # not ready yet
    pool.mark_idle("a")
    pool.mark_idle("other")
    assert time.monotonic() - started < 0.5
    release.set()
    thread.join(5)
    assert pool.get("a") is results[0]


def test_failed_spawn_frees_slot_and_fails_waiter(tmp_path: Path) -> None:
    pool, inside, release, _ = make_blocking_pool(tmp_path, fail=True)
    results: list[Any] = []
    first = _in_thread(lambda: pool.acquire("a"), results)
    while not inside:
        time.sleep(0.01)
    second = _in_thread(lambda: pool.acquire("a"), results)
    time.sleep(0.1)  # let the waiter park on the ready event
    release.set()
    first.join(5)
    second.join(5)
    assert len(results) == 2 and all(isinstance(r, Exception) for r in results)
    assert pool.get("a") is None
    assert pool._displays == {}


def test_child_env_has_no_secrets(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("ANTHROPIC_API_KEY", "API_ACCESS_KEY", "DEBUG"):
        monkeypatch.setenv(name, "secret")
    pool, spawned = make_pool(tmp_path)
    pool.acquire("a")
    for proc in spawned:
        for name in ("ANTHROPIC_API_KEY", "API_ACCESS_KEY", "DEBUG"):
            assert name not in proc.env  # type: ignore[attr-defined]


def test_start_writes_tokens_and_shutdown_terminates_everything(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(displays_mod.shutil, "which", lambda name: f"/usr/bin/{name}")
    pool, spawned = make_pool(tmp_path, max_displays=3)
    pool.start()
    token_file = pool.token_file
    assert token_file is not None
    assert token_file.read_text().splitlines() == [
        "d1: 127.0.0.1:5901",
        "d2: 127.0.0.1:5902",
        "d3: 127.0.0.1:5903",
    ]
    assert spawned[0].argv[0] == "websockify" and str(token_file) in spawned[0].argv
    pool.acquire("a")
    pool.shutdown()
    assert all(p.terminated for p in spawned)
    assert pool.get("a") is None
    assert not token_file.exists()


def test_start_without_binaries_only_warns(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setattr(displays_mod.shutil, "which", lambda name: None)
    pool, spawned = make_pool(tmp_path)
    pool.start()
    assert spawned == [] and "disabled" in caplog.text


# --- vendor patches ---------------------------------------------------------


@pytest.fixture
def patched_vendor(monkeypatch: pytest.MonkeyPatch):
    vendor_dir = (
        Path(__file__).resolve().parents[2] / "vendor" / "claude-quickstarts" / "computer-use-demo"
    )
    if not vendor_dir.is_dir():
        pytest.skip(f"vendor package not found at {vendor_dir}")

    existing = {n for n in sys.modules if n.split(".")[0] == "computer_use_demo"}
    monkeypatch.syspath_prepend(str(vendor_dir))
    monkeypatch.setenv("WIDTH", "1024")
    monkeypatch.setenv("HEIGHT", "768")
    loop_mod = importlib.import_module("computer_use_demo.loop")
    computer_mod = importlib.import_module("computer_use_demo.tools.computer")
    bash_mod = importlib.import_module("computer_use_demo.tools.bash")
    # Record the current values so monkeypatch restores them, whether or not
    # setup_vendor() already patched these modules.
    monkeypatch.setattr(
        computer_mod.BaseComputerTool, "__init__", computer_mod.BaseComputerTool.__init__
    )
    monkeypatch.setattr(bash_mod._BashSession, "__init__", bash_mod._BashSession.__init__)
    monkeypatch.setattr(loop_mod, "SYSTEM_PROMPT", loop_mod.SYSTEM_PROMPT)
    vendor_compat._patch_display(loop_mod, computer_mod, bash_mod)
    yield loop_mod, computer_mod, bash_mod
    for name in [n for n in sys.modules if n.split(".")[0] == "computer_use_demo"]:
        if name not in existing:
            del sys.modules[name]


def test_computer_tool_uses_context_display(
    patched_vendor, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, computer_mod, _ = patched_vendor
    monkeypatch.delenv("DISPLAY_NUM", raising=False)
    token = vendor_compat.current_display.set((3, "/tmp/home3"))
    try:
        tool = computer_mod.ComputerToolset20260801()
    finally:
        vendor_compat.current_display.reset(token)
    assert tool.display_num == 3
    assert tool._display_prefix == "DISPLAY=:3 "
    assert tool.xdotool == "DISPLAY=:3 xdotool"

    unset = computer_mod.ComputerToolset20260801()
    assert unset.display_num is None and unset.xdotool == "xdotool"


def test_bash_session_starts_in_session_home(patched_vendor) -> None:
    _, _, bash_mod = patched_vendor
    token = vendor_compat.current_display.set((3, "/tmp/home 3"))
    try:
        command = bash_mod._BashSession().command
    finally:
        vendor_compat.current_display.reset(token)
    assert "DISPLAY=:3" in command and "'/tmp/home 3'" in command
    assert bash_mod._BashSession().command == "/bin/bash"


def test_system_prompt_is_display_neutral(patched_vendor) -> None:
    loop_mod, _, _ = patched_vendor
    assert "DISPLAY=:1" not in loop_mod.SYSTEM_PROMPT
    assert "firefox icon" not in loop_mod.SYSTEM_PROMPT
    assert "(firefox-esr &)" in loop_mod.SYSTEM_PROMPT
    assert "firefox-esr, xterm and xcalc" in loop_mod.SYSTEM_PROMPT
    assert "xcalc is the calculator" in loop_mod.SYSTEM_PROMPT
    assert "galculator" not in loop_mod.SYSTEM_PROMPT


@pytest.mark.anyio
async def test_runner_sets_context_only_inside_worker(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[Any] = []

    async def fake_sampling_loop(**kwargs: Any) -> None:
        seen.append(vendor_compat.current_display.get())

    monkeypatch.setattr(vendor_compat, "setup_vendor", lambda: None)
    monkeypatch.setattr(vendor_compat, "sampling_loop", fake_sampling_loop)
    monkeypatch.setattr(vendor_compat, "APIProvider", type("P", (), {"ANTHROPIC": "anthropic"}))
    config = AgentRunConfig(
        model="m", api_key="k", tool_version="t", display_num=2, display_home=Path("/tmp/home2")
    )
    _ = [e async for e in AsyncAgentRunner(config).run([])]
    assert seen == [(2, "/tmp/home2")]
    assert vendor_compat.current_display.get() is None


# --- run_agent wiring -------------------------------------------------------


class FakePool:
    def __init__(self, exhausted: bool = False) -> None:
        self.exhausted = exhausted
        self.calls: list[tuple[str, str]] = []

    def acquire(self, session_id: str) -> Any:
        self.calls.append(("acquire", session_id))
        if self.exhausted:
            raise NoDisplayAvailableError(
                "All 4 desktops are busy. Wait for a run to finish or delete a session."
            )
        return type("D", (), {"num": 2, "home": Path("/tmp/home2")})()

    def mark_idle(self, session_id: str) -> None:
        self.calls.append(("mark_idle", session_id))

    def get(self, session_id: str) -> Any:
        return type("D", (), {"num": 2})() if session_id in self.known else None

    known: set[str] = set()

    def release(self, session_id: str) -> None:
        self.calls.append(("release", session_id))


class FakeRunner:
    configs: list[AgentRunConfig] = []
    messages: Any = None

    def __init__(self, config: AgentRunConfig, mode: str = "ok") -> None:
        self.config = config
        self.mode = mode
        self.cancelled = False
        self.collected_blocks: list[Any] = []
        FakeRunner.configs.append(config)

    def cancel(self) -> None:
        self.cancelled = True

    async def run(self, messages: Any):
        FakeRunner.messages = messages
        if self.mode == "error":
            yield AgentEvent(type="error", data={"error": "boom"})
        elif self.mode == "cancel":
            self.cancel()
        else:
            yield AgentEvent(type="text", data={"text": "hi"})


async def _run(
    test_db: Any,
    monkeypatch: pytest.MonkeyPatch,
    pool: FakePool,
    mode: str,
    real_runner: bool = False,
):
    from app.agents import AgentService
    from app.schemas.session import SessionCreate
    from app.services.session import SessionService

    monkeypatch.setattr(settings, "mock_mode", False)
    monkeypatch.setattr(settings, "anthropic_api_key", "sk-test")
    monkeypatch.setattr(agent_mod.vendor_compat, "vendor_available", lambda: True)
    monkeypatch.setattr(agent_mod, "display_pool", pool)
    if not real_runner:
        monkeypatch.setattr(agent_mod, "AsyncAgentRunner", lambda c: FakeRunner(c, mode))
    FakeRunner.configs = []
    session = await SessionService(test_db).create_session(SessionCreate(title="D"))
    events = [e async for e in AgentService(test_db).run_agent(session.id, "go")]
    await test_db.refresh(session)
    return session, events


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("mode", "status"), [("ok", "completed"), ("error", "failed"), ("cancel", "stopped")]
)
async def test_run_agent_passes_display_and_marks_idle(
    test_db: Any, monkeypatch: pytest.MonkeyPatch, mode: str, status: str
) -> None:
    pool = FakePool()
    session, _ = await _run(test_db, monkeypatch, pool, mode)
    config = FakeRunner.configs[0]
    assert config.display_num == 2 and config.display_home == Path("/tmp/home2")
    assert pool.calls == [("acquire", session.id), ("mark_idle", session.id)]
    assert session.status == status


@pytest.mark.anyio
async def test_run_agent_pool_exhausted(
    test_db: Any, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    pool = FakePool(exhausted=True)
    session, events = await _run(test_db, monkeypatch, pool, "ok")
    errors = [e for e in events if '"type": "error"' in e]
    assert len(errors) == 1
    assert "All 4 desktops are busy. Wait for a run to finish or delete a session." in errors[0]
    assert session.status == "failed"
    assert FakeRunner.configs == []
    assert "Traceback" not in caplog.text
    assert ("mark_idle", session.id) not in pool.calls


@pytest.mark.anyio
async def test_mock_mode_never_touches_pool(test_db: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    from app.agents import AgentService
    from app.schemas.session import SessionCreate
    from app.services.session import SessionService

    class Boom:
        def __getattr__(self, name: str) -> Any:
            raise AssertionError(f"pool.{name} used in mock mode")

    monkeypatch.setattr(settings, "mock_mode", True)
    monkeypatch.setattr(agent_mod, "display_pool", Boom())
    session = await SessionService(test_db).create_session(SessionCreate(title="M"))
    events = [e async for e in AgentService(test_db).run_agent(session.id, "go")]
    assert events


@pytest.mark.anyio
async def test_mock_startup_never_starts_pool(app: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    import app.main as main_mod

    class Spy:
        def __init__(self) -> None:
            self.calls: list[str] = []

        def start(self) -> None:
            self.calls.append("start")

        def shutdown(self) -> None:
            self.calls.append("shutdown")

    spy = Spy()
    monkeypatch.setattr(main_mod, "display_pool", spy)
    monkeypatch.setattr(settings, "mock_mode", True)
    async with app.router.lifespan_context(app):
        pass
    assert spy.calls == ["shutdown"]
    monkeypatch.setattr(settings, "mock_mode", False)
    async with app.router.lifespan_context(app):
        pass
    assert spy.calls == ["shutdown", "start", "shutdown"]


@pytest.mark.anyio
async def test_startup_removes_secrets_from_environment(
    app: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    import app.main as main_mod

    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test")
    monkeypatch.setenv("API_ACCESS_KEY", "access-test")
    monkeypatch.setattr(settings, "anthropic_api_key", "sk-test")
    monkeypatch.setattr(settings, "mock_mode", True)
    monkeypatch.setattr(main_mod, "display_pool", type("P", (), {"shutdown": lambda s: None})())
    async with app.router.lifespan_context(app):
        assert "ANTHROPIC_API_KEY" not in os.environ
        assert "API_ACCESS_KEY" not in os.environ
        assert settings.anthropic_api_key == "sk-test"


# --- endpoints --------------------------------------------------------------


@pytest.mark.anyio
async def test_vnc_endpoint(client: AsyncClient, monkeypatch: pytest.MonkeyPatch) -> None:
    session_id = (await client.post("/api/sessions", json={"title": "V"})).json()["id"]
    pool = FakePool()
    monkeypatch.setattr(sessions_api, "display_pool", pool)
    data = (await client.get(f"/api/sessions/{session_id}/vnc")).json()
    assert data == {"session_id": session_id, "display": None, "vnc_url": None}

    pool.known = {session_id}
    data = (await client.get(f"/api/sessions/{session_id}/vnc")).json()
    assert data["display"] == 2
    assert data["vnc_url"] == (
        f"http://{settings.novnc_host}:{settings.novnc_port}/desktop.html?token=d2"
    )


@pytest.mark.anyio
async def test_delete_session_releases_display_and_cancels_runner(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    session_id = (await client.post("/api/sessions", json={"title": "X"})).json()["id"]
    pool = FakePool()
    monkeypatch.setattr(sessions_api, "display_pool", pool)
    runner = FakeRunner(AgentRunConfig(model="m", api_key="k", tool_version="t"))
    runner_registry.register(session_id, runner)  # type: ignore[arg-type]
    try:
        assert (await client.delete(f"/api/sessions/{session_id}")).status_code == 204
    finally:
        runner_registry.unregister(session_id)
    assert runner.cancelled
    assert pool.calls == [("release", session_id)]


@pytest.mark.anyio
async def test_run_agent_without_key_fails_before_display(
    test_db: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    pool = FakePool()
    monkeypatch.setattr(settings, "anthropic_api_key", "")
    session, events = await _run_no_key(test_db, monkeypatch, pool)
    errors = [e for e in events if '"type": "error"' in e]
    assert len(errors) == 1 and "ANTHROPIC_API_KEY is not set" in errors[0]
    assert "MOCK_MODE=true." in errors[0]
    assert session.status == "failed"
    assert pool.calls == [] and FakeRunner.configs == []


async def _run_no_key(test_db: Any, monkeypatch: pytest.MonkeyPatch, pool: FakePool):
    from app.agents import AgentService
    from app.schemas.session import SessionCreate
    from app.services.session import SessionService

    monkeypatch.setattr(settings, "mock_mode", False)
    monkeypatch.setattr(agent_mod.vendor_compat, "vendor_available", lambda: True)
    monkeypatch.setattr(agent_mod, "display_pool", pool)
    monkeypatch.setattr(agent_mod, "AsyncAgentRunner", lambda c: FakeRunner(c))
    FakeRunner.configs = []
    session = await SessionService(test_db).create_session(SessionCreate(title="K"))
    service = AgentService(test_db)
    service.api_key = settings.anthropic_api_key
    events = [e async for e in service.run_agent(session.id, "go")]
    await test_db.refresh(session)
    return session, events


@pytest.mark.anyio
async def test_api_status_error_fails_the_run(
    test_db: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    import anthropic
    import httpx

    request = httpx.Request("POST", "https://api.anthropic.com/v1/messages")
    response = httpx.Response(401, request=request)
    error = anthropic.AuthenticationError(
        "Error code: 401",
        response=response,
        body={
            "type": "error",
            "error": {"type": "authentication_error", "message": "invalid x-api-key"},
        },
    )

    async def fake_loop(**kwargs: Any) -> None:
        kwargs["api_response_callback"](request, response, error)

    monkeypatch.setattr(vendor_compat, "setup_vendor", lambda: None)
    monkeypatch.setattr(vendor_compat, "sampling_loop", fake_loop)
    monkeypatch.setattr(vendor_compat, "APIProvider", type("P", (), {"ANTHROPIC": "anthropic"}))
    monkeypatch.setattr(agent_mod, "AsyncAgentRunner", AsyncAgentRunner)
    session, events = await _run(test_db, monkeypatch, FakePool(), "ok", real_runner=True)
    errors = [e for e in events if '"type": "error"' in e]
    assert len(errors) == 1
    assert "Claude API error 401: invalid x-api-key" in errors[0]
    assert "sk-test" not in errors[0]
    assert not any('"status": "success"' in e for e in events)
    assert session.status == "failed"


@pytest.mark.anyio
async def test_api_callback_without_error_emits_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    async def fake_loop(**kwargs: Any) -> None:
        kwargs["api_response_callback"](None, None, None)

    monkeypatch.setattr(vendor_compat, "setup_vendor", lambda: None)
    monkeypatch.setattr(vendor_compat, "sampling_loop", fake_loop)
    monkeypatch.setattr(vendor_compat, "APIProvider", type("P", (), {"ANTHROPIC": "anthropic"}))
    events = [
        e
        async for e in AsyncAgentRunner(
            AgentRunConfig(model="m", api_key="k", tool_version="t")
        ).run([])
    ]
    assert events == []


@pytest.mark.anyio
async def test_follow_up_tells_the_agent_its_earlier_tool_calls_happened(
    test_db: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Only a follow-up carries the note; a first run has no earlier turns to explain."""
    from app.agents import AgentService
    from app.agents.agent import FOLLOW_UP_NOTE

    session, _ = await _run(test_db, monkeypatch, FakePool(), "ok")
    assert FakeRunner.configs[0].system_prompt_suffix == ""

    _ = [e async for e in AgentService(test_db).run_agent(session.id, "and again")]
    assert FakeRunner.configs[1].system_prompt_suffix == FOLLOW_UP_NOTE


@pytest.mark.anyio
async def test_desktop_note_goes_to_the_agent_but_is_not_stored(
    test_db: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.agents.agent import DESKTOP_NOTE
    from app.models.message import Message
    from sqlalchemy import select

    session, _ = await _run(test_db, monkeypatch, FakePool(), "ok")

    assert FakeRunner.messages[-1] == {"role": "user", "content": f"go\n\n{DESKTOP_NOTE}"}
    stored = await test_db.scalars(
        select(Message.content).where(Message.session_id == session.id, Message.role == "user")
    )
    assert list(stored) == ["go"]
