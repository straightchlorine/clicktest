"""Async agent runner with timeout, cancellation, and structured events."""

import asyncio
import json
import logging
import os
import threading
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, AsyncGenerator, Protocol, runtime_checkable

import anthropic
import anyio
import httpx2 as httpx
from anthropic.types.beta import BetaContentBlockParam, BetaMessageParam
from anyio.to_thread import run_sync as run_sync_in_thread

from app.agents import vendor_compat
from app.config import settings

logger = logging.getLogger(__name__)

QUEUE_MAX_SIZE = 5000


def _thread_capacity() -> int:
    """Max concurrent vendor sampling-loop threads.

    Every real run holds an ``asyncio.to_thread`` slot for up to the run
    timeout (default 300s). The default AnyIO thread limiter (40) would
    silently cap parallelism; we use an explicit, sized limiter instead.
    """
    raw = os.environ.get("AGENT_THREAD_CAPACITY")
    if raw:
        try:
            value = int(raw)
            if value > 0:
                return value
        except ValueError:
            logger.warning("Invalid AGENT_THREAD_CAPACITY=%r; using default", raw)
    return 20


# Shared limiter bounding concurrent to_thread sampling-loop calls.
_thread_limiter = anyio.CapacityLimiter(_thread_capacity())


@dataclass
class AgentEvent:
    """Structured event emitted by the agent runner."""

    type: str
    data: dict[str, Any] = field(default_factory=dict)

    def to_json(self) -> str:
        return json.dumps(asdict(self))


@dataclass
class AgentRunConfig:
    """Configuration for a single agent run."""

    model: str
    api_key: str
    tool_version: str
    system_prompt_suffix: str = ""
    timeout_seconds: float = settings.agent_timeout_seconds
    max_tokens: int = settings.agent_max_tokens
    max_recent_images: int | None = settings.agent_max_recent_images
    token_efficient_tools: bool = settings.agent_token_efficient_tools
    # Identifies the owning session for log correlation (timeout/cancel lines).
    session_id: str | None = None
    # Scales scripted mock delays; 1.0 = realistic demo timing, 0 = instant.
    delay_scale: float = 1.0
    # The session's virtual desktop (real runs only); None keeps vendor defaults.
    display_num: int | None = None
    display_home: Path | None = None


@runtime_checkable
class Runner(Protocol):
    """Common interface for real and mock agent runners.

    Both ``AsyncAgentRunner`` and ``MockAgentRunner`` satisfy this so the
    service layer can treat them uniformly (register, iterate, cancel).
    """

    # Read-only property in both implementations; declaring it as a property
    # here keeps the protocol covariant (a plain ``list`` attribute would be
    # invariant and reject the concrete read-only properties).
    @property
    def collected_blocks(self) -> list[Any]: ...

    def run(self, messages: Any) -> AsyncGenerator[AgentEvent, None]: ...

    def cancel(self) -> None: ...


# Sentinel value to signal cancellation / forced stop.
_SENTINEL = object()
# Sentinel pushed by the worker as its final action so the drain loop knows
# there is nothing more coming (deterministic vs. emptying the queue).
_DONE = object()


def _describe_api_error(error: Exception) -> str:
    """Short, key-free text for the UI: status and the API's own message only."""
    if isinstance(error, anthropic.APIStatusError):
        body = error.body
        detail = body.get("error", {}).get("message") if isinstance(body, dict) else None
        if isinstance(detail, str) and detail:
            return f"Claude API error {error.status_code}: {detail}"
        return f"Claude API error {error.status_code}"
    if isinstance(error, anthropic.APIConnectionError):
        return "Claude API could not be reached"
    return f"Claude API error: {type(error).__name__}"


class _StopRequestedError(Exception):
    """Raised inside a vendor callback to unwind the sampling loop after a stop."""


class AsyncAgentRunner:
    """Wraps the vendor sampling_loop with timeout, cancellation, and structured events."""

    def __init__(self, config: AgentRunConfig) -> None:
        self.config = config
        self._events_queue: asyncio.Queue[AgentEvent | object] = asyncio.Queue(
            maxsize=QUEUE_MAX_SIZE
        )
        self._loop: asyncio.AbstractEventLoop | None = None
        self._collected_blocks: list[BetaContentBlockParam] = []
        # Tool name by tool_use id, so a result can be judged by the tool that made it.
        self._tool_names: dict[str, str] = {}
        self._cancelled = False
        # Set (from any thread) when the run is over for any reason; the vendor
        # callbacks check it so the worker thread stops at its next callback.
        self._stop = threading.Event()

    @property
    def cancelled(self) -> bool:
        """True if cancellation was requested for this run."""
        return self._cancelled

    def _put_event(self, event: AgentEvent) -> None:
        """Enqueue an event from the worker thread via call_soon_threadsafe."""
        if self._loop is None:
            return
        try:
            self._loop.call_soon_threadsafe(self._events_queue.put_nowait, event)
        except (RuntimeError, asyncio.QueueFull):
            tool_id = event.data.get("id") or event.data.get("tool_use_id")
            if event.type in ("tool_use", "tool_result"):
                logger.error(
                    "Dropped %s event (tool id=%s) for session %s",
                    event.type,
                    tool_id,
                    self.config.session_id,
                )
            else:
                logger.warning(
                    "Dropped %s event for session %s",
                    event.type,
                    self.config.session_id,
                )

    def _put_sentinel(self, sentinel: object) -> None:
        """Enqueue a control sentinel from any thread."""
        if self._loop is None:
            return
        try:
            self._loop.call_soon_threadsafe(self._events_queue.put_nowait, sentinel)
        except (RuntimeError, asyncio.QueueFull):
            pass

    def _raise_if_stopped(self) -> None:
        if self._stop.is_set():
            raise _StopRequestedError

    def _output_callback(self, content_block: BetaContentBlockParam) -> None:
        self._raise_if_stopped()
        self._collected_blocks.append(content_block)

        if not isinstance(content_block, dict):
            return

        block_type = content_block.get("type")
        if block_type == "text":
            self._put_event(
                AgentEvent(
                    type="text",
                    data={"text": content_block.get("text", "")},
                )
            )
        elif block_type == "thinking":
            self._put_event(
                AgentEvent(
                    type="thinking",
                    data={"thinking": content_block.get("thinking", "")},
                )
            )
        elif block_type == "tool_use":
            name = content_block.get("name", "")
            tool_input = content_block.get("input", {})
            toolset_name = content_block.get("toolset_name")
            if toolset_name:
                # Toolset member call: normalise to the single-tool shape
                # ("computer" + input.action) that the UI and DB expect.
                tool_input = {"action": name, **tool_input}
                name = toolset_name

            self._tool_names[content_block.get("id", "")] = name
            self._put_event(
                AgentEvent(
                    type="tool_use",
                    data={
                        "id": content_block.get("id", ""),
                        "name": name,
                        "input": tool_input,
                    },
                )
            )

    def _tool_output_callback(self, tool_result: Any, tool_use_id: str) -> None:
        self._raise_if_stopped()
        output_text = getattr(tool_result, "output", "") or ""
        error_text = getattr(tool_result, "error", None)

        # Shells write harmless noise to stderr (GUI programs, notices). Only a
        # ToolFailure from bash is an error; other stderr is shown as output.
        is_failure = type(tool_result).__name__ == "ToolFailure"
        if self._tool_names.get(tool_use_id) == "bash" and not is_failure and error_text:
            lines = [f"stderr: {line}" for line in str(error_text).splitlines()]
            output_text = "\n".join(filter(None, [str(output_text), *lines]))
            error_text = None

        self._put_event(
            AgentEvent(
                type="tool_result",
                data={
                    "tool_use_id": tool_use_id,
                    "output": str(output_text),
                    "error": str(error_text) if error_text else None,
                },
            )
        )

    def _api_response_callback(
        self,
        request: httpx.Request,
        response: httpx.Response | object | None,
        error: Exception | None,
    ) -> None:
        self._raise_if_stopped()
        if error:
            logger.error("API Error: %s", error)
            self._put_event(AgentEvent(type="error", data={"error": _describe_api_error(error)}))
            if isinstance(response, httpx.Response) and hasattr(response, "text"):
                logger.error("Response body: %s", response.text)
        if isinstance(response, httpx.Response) and response.status_code >= 400:
            response_text = response.text if hasattr(response, "text") else "No body"
            logger.error("HTTP %d: %s", response.status_code, response_text)

    def cancel(self) -> None:
        """Cooperatively request cancellation of the running agent.

        Sets a flag and pushes a sentinel so ``run()`` stops consuming and
        persisting events promptly. It also sets a stop flag that the vendor
        callbacks check. The worker thread cannot be force-killed, so the one
        in-flight LLM round-trip or tool execution finishes, then the thread
        exits at its next callback.
        """
        self._cancelled = True
        self._stop.set()
        self._put_sentinel(_SENTINEL)

    async def run(
        self,
        messages: list[BetaMessageParam],
    ) -> AsyncGenerator[AgentEvent, None]:
        """Run the sampling loop and yield structured events.

        The vendor sampling_loop is async but uses a sync Anthropic client
        internally. We run it in a separate thread (via asyncio.to_thread +
        asyncio.run) to avoid blocking the main FastAPI event loop while
        satisfying the vendor's async interface.
        """
        # All vendor access goes through the single compat seam. setup_vendor()
        # is idempotent, so calling it here also fixes import-order fragility.
        vendor_compat.setup_vendor()
        sampling_loop = vendor_compat.sampling_loop
        api_provider = vendor_compat.APIProvider

        # xdotool prints debug lines to stderr whenever DEBUG is set, to any
        # value. The vendored tools report stderr as an error, so the agent
        # would see every mouse and keyboard action as failed. Settings were
        # read at import, so dropping the variable here costs nothing.
        os.environ.pop("DEBUG", None)

        self._loop = asyncio.get_running_loop()
        config = self.config

        def run_sampling_loop() -> None:
            """Execute vendor sampling_loop in a new event loop on a worker thread."""
            token = None
            if config.display_num is not None and config.display_home is not None:
                token = vendor_compat.current_display.set(
                    (config.display_num, str(config.display_home))
                )
            try:
                asyncio.run(
                    sampling_loop(
                        model=config.model,
                        provider=api_provider.ANTHROPIC,
                        system_prompt_suffix=config.system_prompt_suffix,
                        messages=messages,
                        output_callback=self._output_callback,
                        tool_output_callback=self._tool_output_callback,
                        api_response_callback=self._api_response_callback,
                        api_key=config.api_key,
                        tool_version=config.tool_version,
                        max_tokens=config.max_tokens,
                        only_n_most_recent_images=config.max_recent_images,
                        token_efficient_tools_beta=config.token_efficient_tools,
                    )
                )
            except _StopRequestedError:
                pass
            finally:
                if token is not None:
                    vendor_compat.current_display.reset(token)

                # Always signal the consumer that no more events are coming,
                # so the drain loop terminates deterministically.
                self._put_sentinel(_DONE)

        sample_task: asyncio.Task[None] | None = None
        # wait_for cannot return until the worker thread does (to_thread is not
        # abandonable), so the stop flag must be set by a timer, not after it.
        stop_timer = self._loop.call_later(config.timeout_seconds, self._stop.set)
        try:

            async def _run_with_timeout() -> None:
                # anyio.to_thread.run_sync (not asyncio.to_thread) is what accepts
                # an explicit CapacityLimiter; asyncio.to_thread would forward
                # `limiter` straight to the target and raise TypeError.
                await asyncio.wait_for(
                    run_sync_in_thread(run_sampling_loop, limiter=_thread_limiter),
                    timeout=config.timeout_seconds,
                )

            sample_task = asyncio.create_task(_run_with_timeout())

            # Consume events from the queue until the worker signals _DONE,
            # cancellation is requested, or the run task fails (e.g. timeout).
            done_seen = False
            while True:
                try:
                    event = await asyncio.wait_for(self._events_queue.get(), timeout=0.1)
                except asyncio.TimeoutError:
                    if sample_task.done():
                        # Surface a worker failure (timeout/exception) here.
                        await sample_task
                        break
                    if self._cancelled:
                        break
                    continue

                if event is _DONE:
                    done_seen = True
                    break
                if event is _SENTINEL:
                    # Cooperative cancellation: stop consuming promptly.
                    self._cancelled = True
                    break
                if isinstance(event, AgentEvent):
                    yield event

            # If we stopped because the worker finished, ensure any pending
            # trailing events are surfaced before returning. We drain until the
            # explicit _DONE sentinel rather than relying on empty()/get_nowait,
            # so events still in flight under concurrency aren't dropped.
            # _DONE arrives exactly once: if the loop above already consumed it,
            # waiting for it again here would block the stream forever.
            if sample_task.done() and not self._cancelled:
                await sample_task  # propagate any deferred exception
                while not done_seen:
                    event = await self._events_queue.get()
                    if event is _DONE:
                        break
                    if event is _SENTINEL:
                        self._cancelled = True
                        break
                    if isinstance(event, AgentEvent):
                        yield event

        except asyncio.TimeoutError:
            self._stop.set()
            self._cancelled = False
            logger.error(
                "Agent timed out after %.1f seconds for session %s",
                config.timeout_seconds,
                config.session_id,
            )

            # Emitting an error event routes the service layer to the failure
            # path; run() must NOT fall through to a success/completed status.
            yield AgentEvent(
                type="error",
                data={"error": f"Agent timed out after {config.timeout_seconds:.0f} seconds"},
            )
        except asyncio.CancelledError:
            self._cancelled = True
            logger.info("Agent run was cancelled for session %s", config.session_id)
            raise
        finally:
            stop_timer.cancel()
            self._stop.set()
            if sample_task and not sample_task.done():
                sample_task.cancel()
                try:
                    await sample_task
                except asyncio.CancelledError:
                    pass
                except Exception:
                    logger.exception(
                        "Sampling task raised during cleanup for session %s",
                        config.session_id,
                    )
            self._loop = None

    @property
    def collected_blocks(self) -> list[BetaContentBlockParam]:
        return self._collected_blocks
