"""Requests per minute, per client (M10, ADR 0034).

Fixed one-minute windows. Counts live in Redis when it answers, so every API process
shares them; otherwise in this process's memory (a single-process deployment, tests).
When Redis stops answering we fall back to memory and try Redis again a minute later.
"""

import logging
import time
from collections.abc import Awaitable, Callable
from typing import Any

from fastapi import Request, Response
from fastapi.responses import JSONResponse

from gst_copilot.config import get_settings
from gst_copilot.workspace.security import decode_token

log = logging.getLogger("gst_copilot.ratelimit")

AUTH_PATHS = {
    "/auth/login",
    "/auth/login/2fa",
    "/auth/signup",
    "/auth/forgot",
    "/auth/set-password",
    "/auth/verify-email",
    "/auth/verify-email/resend",
}
TOOL_PATHS = {
    "/ask",
    "/ask/stream",
    "/reconcile",
    "/returns/outward",
    "/notices/read",
    "/check-invoice",
    "/check-invoice/upload",
    "/voice/transcribe",
    "/voice/speak",
    "/documents/classify",
}
EXEMPT_PREFIXES = ("/health", "/ready", "/ui", "/metrics", "/docs", "/openapi.json", "/redoc")
SESSION_COOKIE = "gstc_session"


class Counter:
    def __init__(self) -> None:
        self._mem: dict[str, tuple[int, int]] = {}
        self._redis: Any = None
        self._redis_down_until = 0.0

    def reset(self) -> None:
        self._mem.clear()

    async def hit(self, key: str, window: int) -> int:
        """Count one request for `key` in this window; returns the count so far."""
        if get_settings().redis_url and time.monotonic() >= self._redis_down_until:
            try:
                if self._redis is None:
                    from redis.asyncio import from_url

                    self._redis = from_url(  # type: ignore[no-untyped-call]
                        get_settings().redis_url, socket_connect_timeout=0.2, socket_timeout=0.2
                    )
                rkey = f"rl:{key}:{window}"
                pipe = self._redis.pipeline()
                pipe.incr(rkey)
                pipe.expire(rkey, 120)
                count, _ = await pipe.execute()
                return int(count)
            except Exception:  # noqa: BLE001 (any Redis failure: count in memory)
                self._redis_down_until = time.monotonic() + 60
                self._redis = None
                log.info("rate limit: Redis unavailable, counting in memory")
        if len(self._mem) > 50_000:
            self._mem = {k: v for k, v in self._mem.items() if v[0] == window}
        win, count = self._mem.get(key, (window, 0))
        count = count + 1 if win == window else 1
        self._mem[key] = (window, count)
        return count


counter = Counter()


def client_ip(request: Request) -> str:
    if get_settings().trust_proxy_headers:
        fwd = request.headers.get("x-forwarded-for")
        if fwd:
            return fwd.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


def _caller(request: Request) -> str:
    """The signed-in user if the request carries a valid token, else the client IP."""
    auth = request.headers.get("authorization", "")
    token = auth[7:].strip() if auth.lower().startswith("bearer ") else None
    token = token or request.cookies.get(SESSION_COOKIE)
    if token:
        claims = decode_token(token)
        if claims is not None:
            return f"u{claims.user_id}"
    return f"ip{client_ip(request)}"


def classify(request: Request) -> tuple[str, int] | None:
    s = get_settings()
    path = request.url.path
    if request.method == "OPTIONS" or path == "/" or path.startswith(EXEMPT_PREFIXES):
        return None
    if request.method == "POST" and path in AUTH_PATHS:
        return f"auth:{client_ip(request)}", s.rate_limit_auth_per_minute
    if path.startswith("/public/"):  # client upload links (ADR 0067): no account, per IP
        return f"public:{client_ip(request)}", s.rate_limit_tools_per_minute
    if path in TOOL_PATHS:
        return f"tool:{_caller(request)}", s.rate_limit_tools_per_minute
    return f"api:{_caller(request)}", s.rate_limit_api_per_minute


async def rate_limit_middleware(
    request: Request, call_next: Callable[[Request], Awaitable[Response]]
) -> Response:
    if not get_settings().rate_limit_enabled:
        return await call_next(request)
    rule = classify(request)
    if rule is None:
        return await call_next(request)
    key, limit = rule
    now = time.time()
    window = int(now // 60)
    count = await counter.hit(key, window)
    if limit > 0 and count > limit:
        retry = str(60 - int(now % 60))
        return JSONResponse(
            {"detail": "Too many requests. Please wait a minute and try again."},
            status_code=429,
            headers={"Retry-After": retry},
        )
    return await call_next(request)
