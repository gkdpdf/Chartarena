"""In-process sliding-window rate limiter (sufficient for a single-VM deployment;
swap for Redis when scaling horizontally)."""
from __future__ import annotations

import time
from collections import defaultdict, deque
from threading import Lock

from fastapi import Request
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import JSONResponse

from .config import get_settings
from .security import decode_token


class RateLimiter:
    def __init__(self) -> None:
        self._hits: dict[str, deque[float]] = defaultdict(deque)
        self._lock = Lock()

    def allow(self, key: str, limit: int, window: float = 60.0) -> tuple[bool, float]:
        now = time.monotonic()
        with self._lock:
            q = self._hits[key]
            while q and q[0] <= now - window:
                q.popleft()
            if len(q) >= limit:
                return False, window - (now - q[0])
            q.append(now)
            return True, 0.0

    def reset(self) -> None:
        with self._lock:
            self._hits.clear()


limiter = RateLimiter()


def _client_key(request: Request) -> str:
    auth = request.headers.get("authorization", "")
    if auth.lower().startswith("bearer "):
        payload = decode_token(auth[7:])
        if payload:
            return f"u:{payload['sub']}"
    # Each trusted proxy appends the address it saw to X-Forwarded-For, so with N trusted
    # proxies the client is the N-th entry from the right. Entries further left are
    # client-controlled and therefore spoofable.
    hops = get_settings().proxy_hops
    fwd = request.headers.get("x-forwarded-for")
    if fwd and hops > 0:
        parts = [p.strip() for p in fwd.split(",") if p.strip()]
        if parts:
            return f"ip:{parts[-min(hops, len(parts))]}"
    return f"ip:{request.client.host if request.client else 'unknown'}"


class RateLimitMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        s = get_settings()
        path = request.url.path
        if not s.rate_limit_enabled or not path.startswith("/api") or request.method == "OPTIONS":
            return await call_next(request)
        if path.startswith("/api/auth"):
            bucket, limit = "auth", s.rate_limit_auth_per_minute
        elif path.startswith("/api/strategy/backtest"):
            bucket, limit = "backtest", s.rate_limit_backtest_per_minute
        elif path.startswith("/api/game"):
            bucket, limit = "game", s.rate_limit_game_per_minute
        else:
            bucket, limit = "default", s.rate_limit_default_per_minute
        ok, retry = limiter.allow(f"{bucket}:{_client_key(request)}", limit)
        if not ok:
            return JSONResponse(
                {"detail": "Too many requests. Please slow down."},
                status_code=429,
                headers={"Retry-After": str(int(retry) + 1)},
            )
        return await call_next(request)
