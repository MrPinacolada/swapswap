"""Valkey sliding-window rate limiter (D-04). Antibot brake on «Хочу забрать» — D-18
moved the throttle off the now-free favorite swipe onto the request (claim) action.

Sliding-window-log per key: a sorted set scored by timestamp. Each enforced action
runs in two phases — (1) evict entries older than the window and count; reject if any
window is at its limit; (2) only if all windows pass, record this action in each. So a
rejected request consumes no budget. The two phases aren't a single atomic unit, so a
burst of simultaneous requests may over-admit by a few; that tolerance is fine for an
antibot guard and keeps us off Lua.

Limits live in Settings (tunable without a migration, D-04).
"""

from __future__ import annotations

import secrets
import time
from dataclasses import dataclass

from redis.asyncio import Redis

from app.core.config import Settings
from app.core.errors import AppError


class RateLimited(AppError):
    def __init__(self, retry_after: int):
        super().__init__(
            error="rate_limit_exceeded",
            message="Слишком часто. Попробуй чуть позже.",
            status_code=429,
        )
        self.retry_after = retry_after


@dataclass(frozen=True)
class Window:
    key: str
    limit: int
    window_sec: int


def _request_windows(settings: Settings, user_id: int, ip: str) -> list[Window]:
    # Settings keys keep the `swipe_*` names (D-04 params); they now govern the request action.
    return [
        Window(
            f"rl:request:user:{user_id}",
            settings.swipe_rate_user_per_window,
            settings.swipe_rate_user_window_sec,
        ),
        Window(
            f"rl:request:burst:{user_id}",
            settings.swipe_burst_user_per_window,
            settings.swipe_burst_user_window_sec,
        ),
        Window(
            f"rl:request:ip:{ip}",
            settings.swipe_rate_ip_per_window,
            settings.swipe_rate_ip_window_sec,
        ),
    ]


async def enforce(redis: Redis, windows: list[Window]) -> None:
    """Raise RateLimited(retry_after) if any window is full; otherwise record the action."""
    now = time.time()

    # Phase 1: evict + count. Reject before recording anything.
    retry_after = 0
    for w in windows:
        await redis.zremrangebyscore(w.key, 0, now - w.window_sec)
        count = await redis.zcard(w.key)
        if count >= w.limit:
            oldest = await redis.zrange(w.key, 0, 0, withscores=True)
            wait = int(w.window_sec - (now - oldest[0][1])) + 1 if oldest else w.window_sec
            retry_after = max(retry_after, wait)
    if retry_after:
        raise RateLimited(retry_after)

    # Phase 2: record this action in every window.
    member = f"{now:.6f}-{secrets.token_hex(6)}"
    pipe = redis.pipeline(transaction=False)
    for w in windows:
        pipe.zadd(w.key, {member: now})
        pipe.expire(w.key, w.window_sec)
    await pipe.execute()


async def enforce_request(redis: Redis, settings: Settings, *, user_id: int, ip: str) -> None:
    await enforce(redis, _request_windows(settings, user_id, ip))
