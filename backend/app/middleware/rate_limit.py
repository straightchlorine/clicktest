"""Simple in-memory rate limiting middleware."""

import logging
import time
from collections import defaultdict

from fastapi import Request, Response
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint

from app.config import settings

logger = logging.getLogger(__name__)


class RateLimitMiddleware(BaseHTTPMiddleware):
    """Per-IP rate limiter using a sliding window.

    Only applied to paths containing '/messages/stream' (the expensive endpoint).
    Mock mode is exempt so demo re-runs are never blocked.
    """

    def __init__(
        self,
        app: object,
        max_requests: int = 10,
        window_seconds: int = 60,
        trust_proxy: bool | None = None,
    ) -> None:
        super().__init__(app)  # type: ignore[arg-type]
        self.max_requests = max_requests
        self.window_seconds = window_seconds
        self.trust_proxy = settings.rate_limit_trust_proxy if trust_proxy is None else trust_proxy
        self._requests: dict[str, list[float]] = defaultdict(list)

    def _client_ip(self, request: Request) -> str:
        """Resolve the client IP, honouring X-Forwarded-For only when trusted."""
        if self.trust_proxy:
            forwarded = request.headers.get("x-forwarded-for")
            if forwarded:
                # Left-most entry is the original client.
                return forwarded.split(",")[0].strip()
        return request.client.host if request.client else "unknown"

    def _evict_expired(self, cutoff: float) -> None:
        """Drop empty/expired buckets so _requests doesn't grow unbounded."""
        stale = [ip for ip, ts in self._requests.items() if not ts or ts[-1] <= cutoff]
        for ip in stale:
            del self._requests[ip]

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        # Only rate-limit the stream endpoint.
        if "/messages/stream" not in request.url.path:
            return await call_next(request)

        # Demo/mock mode is exempt so repeated demo runs aren't throttled.
        if settings.mock_mode:
            return await call_next(request)

        client_ip = self._client_ip(request)
        now = time.monotonic()
        cutoff = now - self.window_seconds

        # Prune old timestamps for this bucket and evict stale buckets globally.
        self._requests[client_ip] = [t for t in self._requests[client_ip] if t > cutoff]
        self._evict_expired(cutoff)

        if len(self._requests[client_ip]) >= self.max_requests:
            logger.warning("Rate limit exceeded for %s on %s", client_ip, request.url.path)
            return Response(
                content="Rate limit exceeded. Try again later.",
                status_code=429,
                media_type="text/plain",
            )

        self._requests[client_ip].append(now)
        return await call_next(request)
