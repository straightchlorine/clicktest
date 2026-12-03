"""Vendor compatibility layer for computer-use-demo imports and patching.

This is the single seam through which the rest of the codebase touches the
vendored ``computer_use_demo`` package. It isolates all sys.path manipulation,
conditional imports, and monkey-patching so callers can simply import
``sampling_loop`` / ``APIProvider`` from here (or guard on
``vendor_available()``) and never reach into ``computer_use_demo`` directly.
"""

import logging
import os
import shlex
import sys
from contextvars import ContextVar
from pathlib import Path
from typing import Any, cast

from anthropic.types.beta import BetaContentBlockParam

logger = logging.getLogger(__name__)

# Public exports, populated by setup_vendor(). They remain None when the vendor
# package is unavailable (e.g. mock mode or a slim deployment).
sampling_loop: Any = None
APIProvider: Any = None

# (display number, home directory) of the run executing in this context. A
# ContextVar rather than os.environ, because the environment is shared by every
# concurrent run. Set by AsyncAgentRunner on its worker thread; None otherwise.
current_display: ContextVar[tuple[int, str] | None] = ContextVar("current_display", default=None)

_PROMPT_REPLACEMENTS = {
    "* To open firefox": (
        "* There are no desktop icons or launchers. Start GUI applications from the bash tool "
        'in a subshell, for example "(firefox-esr &)". They may take some time to appear; '
        "take a screenshot to confirm."
    ),
    "* Using bash tool you can start GUI applications": (
        "* DISPLAY is already set in the bash tool and must not be changed. The installed GUI "
        "applications are firefox-esr, xterm and xcalc. "
        "xcalc is the calculator."
    ),
}

_cu_loop = None
_original_response_to_params = None
_setup_done = False


def _patched_response_to_params(response: Any) -> list[BetaContentBlockParam]:
    """Remove extra fields from tool_use blocks (API rejects extra fields like 'caller')."""
    if _original_response_to_params is None:
        return []

    result = _original_response_to_params(response)
    sanitized: list[BetaContentBlockParam] = []
    for block in result:
        if isinstance(block, dict) and block.get("type") == "tool_use":
            clean = {
                "type": "tool_use",
                "id": block["id"],
                "name": block["name"],
                "input": block["input"],
            }
            # Toolset member calls must keep toolset_name or the API rejects them.
            if block.get("toolset_name") is not None:
                clean["toolset_name"] = block["toolset_name"]
            sanitized.append(cast(BetaContentBlockParam, clean))
        else:
            sanitized.append(cast(BetaContentBlockParam, block))
    return sanitized


def _patch_display(loop_mod: Any, computer_mod: Any, bash_mod: Any) -> None:
    """Point the vendored tools and prompt at the display of the current run."""
    base = computer_mod.BaseComputerTool
    if not getattr(base.__init__, "_clicktest", False):
        original_computer_init = base.__init__

        def computer_init(self: Any) -> None:
            original_computer_init(self)
            ctx = current_display.get()
            if ctx is not None:
                self.display_num = ctx[0]
                self._display_prefix = f"DISPLAY=:{ctx[0]} "
                self.xdotool = f"{self._display_prefix}xdotool"

        computer_init._clicktest = True  # type: ignore[attr-defined]
        base.__init__ = computer_init

    session = bash_mod._BashSession
    if not getattr(session.__init__, "_clicktest", False):
        original_bash_init = session.__init__

        def bash_init(self: Any) -> None:
            original_bash_init(self)
            ctx = current_display.get()
            if ctx is not None:
                num, home = ctx[0], shlex.quote(ctx[1])
                self.command = f"cd {home} && exec env DISPLAY=:{num} HOME={home} /bin/bash"

        bash_init._clicktest = True  # type: ignore[attr-defined]
        session.__init__ = bash_init

    lines = loop_mod.SYSTEM_PROMPT.split("\n")
    for prefix, text in _PROMPT_REPLACEMENTS.items():
        for i, line in enumerate(lines):
            if line.startswith(prefix):
                lines[i] = text
                break
        else:
            logger.warning("System prompt line %r not found; left unpatched", prefix)
    loop_mod.SYSTEM_PROMPT = "\n".join(lines)


def _resolve_vendor_path() -> Path | None:
    """Resolve the directory that should be on sys.path to import the vendor pkg.

    Honors an explicit, absolute ``CLICKTEST_VENDOR_PATH`` override first; falls
    back to the legacy ``PYTHONPATH`` first-entry behavior, then to the known
    repo layout. Returns an absolute path that exists, or None.
    """
    override = os.environ.get("CLICKTEST_VENDOR_PATH")
    if override:
        candidate = Path(override).expanduser()
        if candidate.is_absolute() and candidate.exists():
            return candidate
        logger.warning(
            "CLICKTEST_VENDOR_PATH=%r is not an existing absolute path; ignoring",
            override,
        )

    pythonpath = os.environ.get("PYTHONPATH")
    if pythonpath:
        first = pythonpath.split(os.pathsep)[0]
        if first:
            candidate = Path(first).expanduser().resolve()
            if candidate.exists():
                return candidate

    fallback = (Path(__file__).parent.parent.parent.parent / "computer_use_demo").resolve()
    if fallback.exists():
        return fallback

    return None


def setup_vendor() -> None:
    """Set up sys.path, import computer_use_demo, and apply monkey-patches.

    Idempotent: the first successful (or attempted) call wins and subsequent
    calls are cheap no-ops. Populates the module-level ``sampling_loop`` and
    ``APIProvider`` exports.
    """
    global sampling_loop, APIProvider, _cu_loop, _original_response_to_params, _setup_done

    if _setup_done:
        return
    _setup_done = True

    vendor_path = _resolve_vendor_path()
    if vendor_path is not None:
        vendor_str = str(vendor_path)
        # Append rather than shadowing sys.path[0]; only add if absent.
        if vendor_str not in sys.path:
            sys.path.append(vendor_str)

    try:
        from computer_use_demo import loop as cu_loop_mod  # type: ignore[reportMissingImports]
        from computer_use_demo.loop import (  # type: ignore[reportMissingImports]
            APIProvider as _APIProvider,
            sampling_loop as _sampling_loop,
        )

        _cu_loop = cu_loop_mod
        _original_response_to_params = cu_loop_mod._response_to_params
        sampling_loop = _sampling_loop
        APIProvider = _APIProvider

        cu_loop_mod._response_to_params = _patched_response_to_params

        from computer_use_demo.tools import (  # type: ignore[reportMissingImports]
            bash as bash_mod,
            computer as computer_mod,
        )

        _patch_display(cu_loop_mod, computer_mod, bash_mod)
    except ImportError:
        logger.info("computer_use_demo not importable; vendor features disabled")


def vendor_available() -> bool:
    """Return True when the vendor sampling_loop has been imported successfully."""
    return sampling_loop is not None


setup_vendor()
