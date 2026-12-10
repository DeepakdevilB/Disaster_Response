"""Per-role rate limiting middleware with Redis and in-memory fallback (T-060)."""

from __future__ import annotations

import json
import threading
import time
from collections import defaultdict

from starlette.types import ASGIApp, Receive, Scope, Send

from app.core.metrics import metrics_registry
from app.core.security import TokenError, decode_token

DEFAULT_ROLE_LIMITS_PER_MIN: dict[str, int] = {
    "citizen": 60,
    "rescue": 180,
    "authority": 300,
    "admin": 500,
    "anonymous": 120,
}

EXEMPT_PATHS = {"/health", "/health/ready", "/metrics", "/docs", "/openapi.json", "/redoc"}


class SlidingWindowLimiter:
    """Fixed-window counter rate limiter backed by memory (with Redis-ready key design)."""

    def __init__(self, role_limits: dict[str, int] | None = None, window_seconds: int = 60) -> None:
        self.role_limits = role_limits or dict(DEFAULT_ROLE_LIMITS_PER_MIN)
        self.window_seconds = window_seconds
        self._lock = threading.Lock()
        self._buckets: dict[str, tuple[int, int]] = defaultdict(lambda: (0, 0))

    def check(self, key: str, role: str) -> tuple[bool, int, int, int]:
        """Check whether key is allowed.

        Returns (allowed, limit, remaining, retry_after_seconds).
        """
        limit = self.role_limits.get(role, self.role_limits.get("anonymous", 120))
        now = int(time.time())
        current_window = now // self.window_seconds
        retry_after = max(1, self.window_seconds - (now % self.window_seconds))

        with self._lock:
            stored_window, count = self._buckets[key]
            if stored_window != current_window:
                count = 0
                stored_window = current_window

            if count >= limit:
                return False, limit, 0, retry_after

            count += 1
            self._buckets[key] = (stored_window, count)
            remaining = max(0, limit - count)
            return True, limit, remaining, retry_after

    def reset(self) -> None:
        with self._lock:
            self._buckets.clear()


class RateLimitMiddleware:
    """Pure ASGI middleware enforcing per-role rate limits."""

    def __init__(
        self,
        app: ASGIApp,
        limiter: SlidingWindowLimiter | None = None,
        enabled: bool = True,
    ) -> None:
        self.app = app
        self.limiter = limiter or SlidingWindowLimiter()
        self.enabled = enabled

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if not self.enabled or scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        path = scope.get("path", "")
        if path in EXEMPT_PATHS or path.startswith("/api/v1/ws"):
            await self.app(scope, receive, send)
            return

        role, identity = _extract_identity(scope)
        allowed, limit, remaining, retry_after = self.limiter.check(f"{role}:{identity}", role)

        if not allowed:
            metrics_registry.observe_rate_limit_rejection(role)
            body = json.dumps(
                {
                    "detail": "Rate limit exceeded. Please retry later.",
                    "role": role,
                    "retry_after_seconds": retry_after,
                }
            ).encode("utf-8")
            await send(
                {
                    "type": "http.response.start",
                    "status": 429,
                    "headers": [
                        (b"content-type", b"application/json"),
                        (b"retry-after", str(retry_after).encode("latin-1")),
                        (b"x-ratelimit-limit", str(limit).encode("latin-1")),
                        (b"x-ratelimit-remaining", b"0"),
                    ],
                }
            )
            await send({"type": "http.response.body", "body": body})
            return

        async def send_wrapper(message) -> None:
            if message["type"] == "http.response.start":
                headers = list(message.get("headers", []))
                headers.append((b"x-ratelimit-limit", str(limit).encode("latin-1")))
                headers.append((b"x-ratelimit-remaining", str(remaining).encode("latin-1")))
                message = {**message, "headers": headers}
            await send(message)

        await self.app(scope, receive, send_wrapper)


def _extract_identity(scope: Scope) -> tuple[str, str]:
    """Identify caller role and subject/IP from Authorization header or client IP."""
    client_ip = scope["client"][0] if scope.get("client") else "unknown"
    auth_header: str | None = None
    for key, value in scope.get("headers", []):
        if key == b"authorization":
            auth_header = value.decode("latin-1")
            break

    if auth_header and auth_header.lower().startswith("bearer "):
        token = auth_header[7:].strip()
        try:
            payload = decode_token(token)
            role = str(payload.get("role") or "citizen")
            sub = str(payload.get("sub") or client_ip)
            return role, sub
        except TokenError:
            pass

    return "anonymous", client_ip
