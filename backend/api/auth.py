"""Authentication and rate limiting for the API.

The public demo keeps read-only endpoints open. The sensitive owner endpoints
(``/api/export.csv``, ``/api/status``, ``/api/sync``) require the configured
API token, and the write endpoints used by the live assistant are rate-limited
per client so the demo stays interactive but cannot be spammed.
"""

from __future__ import annotations

import hmac
import time
from collections import defaultdict
from typing import Annotated

from fastapi import Depends, Header, HTTPException, Request

from backend.runtime import get_runtime


def api_token(
    authorization: str = Header(default=""),
    runtime=Depends(get_runtime),
) -> str:
    """Require ``Authorization: Bearer <token>`` matching the configured API token.

    Fails closed when no token is configured.
    """
    token = (runtime.config.get("api") or {}).get("token")
    if not token:
        raise HTTPException(401, "API token is not configured")
    if not authorization:
        raise HTTPException(401, "Missing Authorization header")
    scheme, _, provided = authorization.partition(" ")
    if scheme.lower() != "bearer" or not provided.strip():
        raise HTTPException(401, "Invalid Authorization header")
    provided = provided.strip()
    if not hmac.compare_digest(provided.encode(), token.encode()):
        raise HTTPException(401, "Invalid API token")
    return provided


ApiToken = Annotated[str, Depends(api_token)]


class RateLimiter:
    """Simple in-memory sliding-window rate limiter, keyed by client IP."""

    def __init__(self, max_requests: int, window_seconds: int):
        self.max_requests = max_requests
        self.window_seconds = window_seconds
        self.hits: dict[str, list[float]] = defaultdict(list)

    def allow(self, key: str) -> bool:
        now = time.monotonic()
        recent = [ts for ts in self.hits[key] if now - ts < self.window_seconds]
        self.hits[key] = recent
        if len(recent) >= self.max_requests:
            return False
        recent.append(now)
        self.hits[key] = recent
        return True

    def retry_after(self, key: str) -> int:
        now = time.monotonic()
        recent = [ts for ts in self.hits[key] if now - ts < self.window_seconds]
        if len(recent) >= self.max_requests:
            return max(1, int(self.window_seconds - (now - recent[0])))
        return 0


def _client_ip(request: Request) -> str:
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        return forwarded.split(",")[0].strip() or "unknown"
    return request.client.host if request.client else "unknown"


# Shared limiter for the write endpoints used by the live assistant.
_write_limiter = RateLimiter(max_requests=20, window_seconds=60)


def rate_limited(request: Request) -> None:
    """Reject write requests that exceed the shared per-IP rate limit."""
    key = _client_ip(request)
    if not _write_limiter.allow(key):
        raise HTTPException(
            429,
            "Rate limit exceeded",
            headers={"Retry-After": str(_write_limiter.retry_after(key))},
        )
