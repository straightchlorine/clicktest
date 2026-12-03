"""Process-local registry of active agent runners, keyed by session id.

Owning the abort concern here (rather than in the API layer) keeps the
dependency direction pointing downward: the agent execution core registers
and unregisters runners, and the API layer only needs to look one up to
request cancellation. No upward import from app.agents into app.api.
"""

import logging
import threading
from typing import TYPE_CHECKING, Optional

if TYPE_CHECKING:
    from app.agents.runner import Runner

logger = logging.getLogger(__name__)


class RunnerRegistry:
    """Thread-safe map of session_id -> active runner.

    Used to look up a runner so an inbound abort request can cooperatively
    cancel an in-flight agent run.
    """

    def __init__(self) -> None:
        self._runners: dict[str, "Runner"] = {}
        self._lock = threading.Lock()

    def register(self, session_id: str, runner: "Runner") -> None:
        """Store the runner for a session, replacing any prior entry."""
        with self._lock:
            self._runners[session_id] = runner
        logger.debug("Registered runner for session %s", session_id)

    def unregister(self, session_id: str, runner: Optional["Runner"] = None) -> None:
        """Remove the runner for a session.

        If ``runner`` is provided, only remove the entry when it is the same
        object currently registered. This avoids a late-finishing run clearing
        a newer run that has already taken its place for the same session.
        """
        with self._lock:
            current = self._runners.get(session_id)
            if current is None:
                return
            if runner is not None and current is not runner:
                return
            self._runners.pop(session_id, None)
        logger.debug("Unregistered runner for session %s", session_id)

    def get(self, session_id: str) -> Optional["Runner"]:
        """Return the runner registered for a session, or None."""
        with self._lock:
            return self._runners.get(session_id)


# Module-level singleton shared across the process.
runner_registry = RunnerRegistry()
