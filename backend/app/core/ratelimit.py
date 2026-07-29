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
from starlette.requests import Request

from app.core.config import Settings
from app.core.errors import AppError


def client_ip(request: Request, settings: Settings) -> str:
    """Best-effort client IP for per-IP rate-limit keys. QS-M1 (B-65): behind the reverse proxy
    `request.client.host` is the proxy loopback → every per-IP bucket collapses into ONE (an abusive
    client throttles the whole userbase = self-DoS). When `trust_proxy_headers` is on (prod, with
    `uvicorn --proxy-headers`), read the LAST X-Forwarded-For hop — the one stamped by our own
    edge proxy. The FIRST hop is client-controlled whenever the edge APPENDS to an inbound XFF
    (nginx `$proxy_add_x_forwarded_for` default) — taking it would let anyone rotate fake IPs and
    zero out every per-IP window (security-gate). With an overwrite-style edge (Traefik/Caddy
    defaults) the header has one hop and both readings coincide. XFF is trusted ONLY when
    explicitly enabled (never dev)."""
    if settings.trust_proxy_headers:
        xff = request.headers.get("x-forwarded-for")
        if xff:
            last = xff.rsplit(",", 1)[-1].strip()
            if last:
                return last
    return request.client.host if request.client else "unknown"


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


# Try-on cost-guard переехал (D-57): суточный Valkey-счётчик заменён lifetime-счётчиком
# ledger tryon_credits (D-55, welcome-грант + покупки), логика — в services/billing_service.py.


# --- Upload cost-guard (B-53) ---------------------------------------------------------------
# The moderation escalation ladder spends up to ~6 vision calls per pass, so per-user spend must
# be bounded: a daily create+resubmit counter (same UTC-day-bucket pattern as try-on). The cap is
# deliberately generous (Settings.items_max_uploads_per_day) — a decluttering afternoon of 25
# uploads is a target-persona session, not abuse; this only stops wallet-DoS loops.


class UploadQuotaExceeded(AppError):
    def __init__(self) -> None:
        super().__init__(
            error="upload_quota_exceeded",
            message="На сегодня загрузки закончились. Продолжишь завтра — вещи никуда не денутся.",
            status_code=429,
        )


def _upload_quota_key(user_id: int) -> str:
    day = int(time.time() // 86_400)  # UTC day index
    return f"upload:quota:{user_id}:{day}"


async def enforce_upload_quota(redis: Redis, settings: Settings, *, user_id: int) -> None:
    """Check-and-count one upload/resubmit against today's budget (counted only when admitted,
    like `enforce` — a rejected attempt costs nothing)."""
    key = _upload_quota_key(user_id)
    raw = await redis.get(key)
    if (int(raw) if raw is not None else 0) >= settings.items_max_uploads_per_day:
        raise UploadQuotaExceeded()
    pipe = redis.pipeline(transaction=False)
    pipe.incr(key)
    pipe.expire(key, 2 * 86_400)
    await pipe.execute()


# --- Report cost-guard (§6, security-gate M2) -----------------------------------------------
# A report can fan out into a PAID vision re-check (remoderate_item → provider.moderate). Without
# a cap, a couple of accounts could script /report across the whole catalog and amplify into
# catalog-sized weekly LLM spend. Same per-user UTC-day-bucket pattern as upload/try-on.


class ReportQuotaExceeded(AppError):
    def __init__(self) -> None:
        super().__init__(
            error="report_quota_exceeded",
            message="На сегодня жалоб достаточно. Продолжишь завтра.",
            status_code=429,
        )


def _report_quota_key(user_id: int) -> str:
    day = int(time.time() // 86_400)  # UTC day index
    return f"report:quota:{user_id}:{day}"


async def enforce_report_quota(redis: Redis, settings: Settings, *, user_id: int) -> None:
    """Check-and-count one report against today's budget (counted only when admitted)."""
    key = _report_quota_key(user_id)
    raw = await redis.get(key)
    if (int(raw) if raw is not None else 0) >= settings.report_max_per_user_per_day:
        raise ReportQuotaExceeded()
    pipe = redis.pipeline(transaction=False)
    pipe.incr(key)
    pipe.expire(key, 2 * 86_400)
    await pipe.execute()


# --- Vision auto-detect cost-guard (D-67) ---------------------------------------------------
# Each /vision/detect admit fires ONE paid Claude Haiku vision call (photo → group+title). Same
# per-user UTC-day-bucket as upload/report. The client is meant to call it once per form session
# (first photo only), so the cap is just a wallet-DoS backstop, not a UX limiter.


class VisionDetectQuotaExceeded(AppError):
    def __init__(self) -> None:
        super().__init__(
            error="vision_detect_quota_exceeded",
            message="Пока не получилось распознать вещь — заполни поля вручную.",
            status_code=429,
        )


def _vision_detect_quota_key(user_id: int) -> str:
    day = int(time.time() // 86_400)  # UTC day index
    return f"vision:quota:{user_id}:{day}"


async def enforce_vision_detect_quota(redis: Redis, settings: Settings, *, user_id: int) -> None:
    """Check-and-count one auto-detect against today's budget (counted only when admitted)."""
    key = _vision_detect_quota_key(user_id)
    raw = await redis.get(key)
    if (int(raw) if raw is not None else 0) >= settings.vision_detect_max_per_day:
        raise VisionDetectQuotaExceeded()
    pipe = redis.pipeline(transaction=False)
    pipe.incr(key)
    pipe.expire(key, 2 * 86_400)
    await pipe.execute()


# --- User-report cost-guard (D-63, Play UGC) -------------------------------------------------
# A user report lands in the human CRM queue (no paid fanout), so the cap is about queue
# flooding/brigading, not spend. Same per-user UTC-day-bucket pattern as the item-report quota;
# the 24h per-pair dedup (SET NX, keyed in the endpoint) handles repeats on ONE target.


class UserReportQuotaExceeded(AppError):
    def __init__(self) -> None:
        super().__init__(
            error="report_quota_exceeded",
            message="На сегодня жалоб достаточно. Продолжишь завтра.",
            status_code=429,
        )


def _user_report_quota_key(user_id: int) -> str:
    day = int(time.time() // 86_400)  # UTC day index
    return f"user-report:quota:{user_id}:{day}"


async def enforce_user_report_quota(redis: Redis, settings: Settings, *, user_id: int) -> None:
    """Check-and-count one USER report against today's budget (counted only when admitted)."""
    key = _user_report_quota_key(user_id)
    raw = await redis.get(key)
    if (int(raw) if raw is not None else 0) >= settings.report_user_max_per_day:
        raise UserReportQuotaExceeded()
    pipe = redis.pipeline(transaction=False)
    pipe.incr(key)
    pipe.expire(key, 2 * 86_400)
    await pipe.execute()


# --- Feedback cost-guard (D-72) --------------------------------------------------------------
# «Написать нам» lands in the human CRM queue (no paid fanout), so the cap is anti-spam/flood, not
# spend. Same per-user UTC-day-bucket pattern as report/upload (BA-gate: reuse, don't invent a new
# hourly-window shape).


class FeedbackQuotaExceeded(AppError):
    def __init__(self) -> None:
        super().__init__(
            error="feedback_quota_exceeded",
            message="Спасибо за отзывы! На сегодня достаточно — продолжишь завтра.",
            status_code=429,
        )


def _feedback_quota_key(user_id: int) -> str:
    day = int(time.time() // 86_400)  # UTC day index
    return f"feedback:quota:{user_id}:{day}"


async def enforce_feedback_quota(redis: Redis, settings: Settings, *, user_id: int) -> None:
    """Check-and-count one feedback submission against today's budget (only when admitted)."""
    key = _feedback_quota_key(user_id)
    raw = await redis.get(key)
    if (int(raw) if raw is not None else 0) >= settings.feedback_max_per_day:
        raise FeedbackQuotaExceeded()
    pipe = redis.pipeline(transaction=False)
    pipe.incr(key)
    pipe.expire(key, 2 * 86_400)
    await pipe.execute()
