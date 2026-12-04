"""Per-session virtual desktops: a small pool of Xvfb + fluxbox + x11vnc stacks.

Each session that runs a real agent gets its own X display and home directory,
so two agents never share a mouse. One websockify serves every display; the
browser selects one with ``desktop.html?token=d<N>``.
"""

import logging
import os
import shutil
import socket
import subprocess
import tempfile
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from app.config import settings

logger = logging.getLogger(__name__)


_STRIPPED_ENV = {"DEBUG", "ANTHROPIC_API_KEY", "API_ACCESS_KEY"}


class NoDisplayAvailableError(Exception):
    """Every desktop slot is in use by a running agent."""


@dataclass
class Display:
    num: int
    session_id: str
    home: Path
    procs: list[Any] = field(default_factory=list)
    busy: bool = False
    last_used: float = 0.0
    # Set when startup finished, successfully (error is None) or not.
    ready: threading.Event = field(default_factory=threading.Event)
    error: Exception | None = None


def _spawn(argv: list[str], env: dict[str, str]) -> Any:
    return subprocess.Popen(
        argv,
        env=env,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )


def _probe(kind: str, num: int) -> bool:
    """True once display ``num``'s X server (kind "x") or VNC port (kind "vnc") answers."""
    if kind == "x":
        result = subprocess.run(
            ["xdotool", "getdisplaygeometry"],
            env={**os.environ, "DISPLAY": f":{num}"},
            capture_output=True,
        )
        return result.returncode == 0
    try:
        with socket.create_connection(("127.0.0.1", 5900 + num), timeout=0.5):
            return True
    except OSError:
        return False


def _stop(procs: list[Any]) -> None:
    for proc in procs:
        proc.terminate()
    for proc in procs:
        try:
            proc.wait(timeout=3)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()


class DisplayPool:
    def __init__(
        self,
        max_displays: int | None = None,
        spawn: Callable[[list[str], dict[str, str]], Any] = _spawn,
        probe: Callable[[str, int], bool] = _probe,
        home_root: Path = Path("/tmp"),
    ) -> None:
        self.max_displays = max_displays if max_displays is not None else settings.max_displays
        self._spawn = spawn
        self._probe = probe
        self._home_root = home_root
        self._displays: dict[int, Display] = {}
        self._lock = threading.Lock()
        self._websockify: Any = None
        self.token_file: Path | None = None

    def start(self) -> None:
        """Spawn the single websockify that fronts every display."""
        missing = [b for b in ("websockify", "Xvfb") if shutil.which(b) is None]
        if missing:
            logger.warning("%s not found; per-session desktops are disabled", ", ".join(missing))
            return
        fd, path = tempfile.mkstemp(prefix="clicktest-tokens-")
        with os.fdopen(fd, "w") as f:
            for num in range(1, self.max_displays + 1):
                f.write(f"d{num}: 127.0.0.1:{5900 + num}\n")
        self.token_file = Path(path)
        web_root = settings.novnc_web_root
        if not Path(web_root).is_dir():
            web_root = "/usr/share/novnc"

        self._websockify = self._spawn(
            [
                "websockify",
                "--web",
                web_root,
                "--token-plugin",
                "TokenFile",
                "--token-source",
                path,
                str(settings.novnc_port),
            ],
            self._env(),
        )

    def shutdown(self) -> None:
        with self._lock:
            displays = list(self._displays.values())
            self._displays.clear()
        for display in displays:
            _stop(display.procs)
            shutil.rmtree(display.home, ignore_errors=True)
        if self._websockify is not None:
            _stop([self._websockify])
            self._websockify = None
        if self.token_file is not None:
            self.token_file.unlink(missing_ok=True)
            self.token_file = None

    def get(self, session_id: str) -> Display | None:
        """The session's display, only once it is fully started."""
        with self._lock:
            display = self._find(session_id)
        if display is None or not display.ready.is_set() or display.error is not None:
            return None
        return display

    def acquire(self, session_id: str) -> Display:
        """Return the session's display (starting one if needed) and mark it busy."""
        evicted: Display | None = None
        with self._lock:
            display = self._find(session_id)
            if display is not None:
                display.busy = True
                starting = True
            else:
                starting = False
                free = [n for n in range(1, self.max_displays + 1) if n not in self._displays]
                if free:
                    num = free[0]
                else:
                    idle = [d for d in self._displays.values() if not d.busy]
                    if not idle:
                        raise NoDisplayAvailableError(
                            f"All {self.max_displays} desktops are busy. "
                            "Wait for a run to finish or delete a session."
                        )

                    evicted = min(idle, key=lambda d: d.last_used)
                    logger.info(
                        "Evicting idle display :%d of session %s", evicted.num, evicted.session_id
                    )
                    del self._displays[evicted.num]
                    num = evicted.num

                display = Display(
                    num=num,
                    session_id=session_id,
                    home=self._home_root / f"home{num}",
                    busy=True,
                    last_used=time.monotonic(),
                )
                self._displays[num] = display

        if starting:
            # Another thread is (or was) starting this session's display.
            display.ready.wait()
            if display.error is not None:
                raise RuntimeError(f"Display for session {session_id} failed to start") from (
                    display.error
                )
            return display

        try:
            if evicted is not None:
                _stop(evicted.procs)
                shutil.rmtree(evicted.home, ignore_errors=True)
            shutil.rmtree(display.home, ignore_errors=True)
            (display.home / ".config").mkdir(parents=True)  # some apps do not create parents
            self._boot(display)
            with self._lock:
                if self._displays.get(display.num) is not display:
                    raise RuntimeError(f"Display :{display.num} was released while starting")
        except Exception as exc:
            display.error = exc
            with self._lock:
                if self._displays.get(display.num) is display:
                    del self._displays[display.num]

            _stop(display.procs)
            shutil.rmtree(display.home, ignore_errors=True)
            display.ready.set()
            raise
        display.ready.set()
        return display

    def mark_idle(self, session_id: str) -> None:
        with self._lock:
            display = self._find(session_id)
            if display is not None:
                display.busy = False
                display.last_used = time.monotonic()

    def release(self, session_id: str) -> None:
        with self._lock:
            display = self._find(session_id)
            if display is not None:
                del self._displays[display.num]
        if display is not None:
            _stop(display.procs)
            shutil.rmtree(display.home, ignore_errors=True)

    def _find(self, session_id: str) -> Display | None:
        return next((d for d in self._displays.values() if d.session_id == session_id), None)

    @staticmethod
    def _env(**extra: str) -> dict[str, str]:
        # DEBUG makes xdotool noisy on stderr; the keys must not reach agent-launched apps.
        env = {k: v for k, v in os.environ.items() if k not in _STRIPPED_ENV}
        env.update(extra)
        return env

    def _boot(self, display: Display) -> None:
        num = display.num
        width = os.environ.get("WIDTH", "1280")
        height = os.environ.get("HEIGHT", "720")
        env = self._env(DISPLAY=f":{num}", HOME=str(display.home))

        display.procs.append(
            self._spawn(
                [
                    "Xvfb",
                    f":{num}",
                    "-ac",
                    "-screen",
                    "0",
                    f"{width}x{height}x24",
                    "-dpi",
                    "96",
                    "-nolisten",
                    "tcp",
                ],
                env,
            )
        )
        self._wait("x", num)

        display.procs.append(self._spawn(["fluxbox"], env))
        display.procs.append(
            self._spawn(
                [
                    "x11vnc",
                    "-display",
                    f":{num}",
                    "-localhost",
                    "-rfbport",
                    str(5900 + num),
                    "-forever",
                    "-shared",
                    "-nopw",
                    "-quiet",
                ],
                env,
            )
        )
        self._wait("vnc", num)

    def _wait(self, kind: str, num: int, timeout: float = 5.0) -> None:
        deadline = time.monotonic() + timeout
        while not self._probe(kind, num):
            if time.monotonic() > deadline:
                raise RuntimeError(f"Display :{num} did not become ready ({kind})")
            time.sleep(0.1)


display_pool = DisplayPool()


def _self_check() -> None:
    """Container-only smoke test: two real displays, distinct and independent."""
    width, height = os.environ.get("WIDTH", "1280"), os.environ.get("HEIGHT", "720")

    def geometry(num: int) -> str | None:
        result = subprocess.run(
            ["xdotool", "getdisplaygeometry"],
            env={**os.environ, "DISPLAY": f":{num}"},
            capture_output=True,
            text=True,
        )
        return result.stdout.strip() if result.returncode == 0 else None

    pool = DisplayPool(max_displays=2)
    pool.start()
    try:
        a, b = pool.acquire("check-a"), pool.acquire("check-b")
        assert a.num != b.num and a.home != b.home, "displays or homes are not distinct"
        for display in (a, b):
            assert geometry(display.num) == f"{width} {height}", f"bad geometry on :{display.num}"
        pool.release("check-a")
        assert geometry(a.num) is None, f"display :{a.num} still answers after release"
        assert geometry(b.num) is not None, f"display :{b.num} died with its neighbour"
    finally:
        pool.shutdown()
    print("OK")


if __name__ == "__main__":
    _self_check()
