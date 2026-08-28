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
from collections.abc import Callable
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
    explicitly enabled (never dev).

    ВНИМАНИЕ (ревью D-78, 2026-07-31): фолбэк на `request.client.host` в ПРОДЕ небезопасен.
    Мы запускаем uvicorn с `--forwarded-allow-ips "*"` (docker/start-api.sh), а он в этом режиме
    берёт ЛЕВЫЙ хоп XFF, то есть значение, которое написал сам клиент. Поэтому при выключенном
    `trust_proxy_headers` все окна по IP становятся подменяемыми одним заголовком. Гард в
    config.py (`_forbid_insecure_prod`) громко предупреждает при загрузке, если флаг выключен в
    проде — НЕ фатально (security review 2026-08-19, H-6: этот докстринг раньше утверждал, что
    гард не даёт взлететь вообще, чего не было; сам факт «хорошо звучащего» неверного комментария
    и был первым сигналом дыры). Фолбэк остаётся только для дева, где прокси нет вовсе.
    """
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


def _swipe_signal_windows(settings: Settings, user_id: int) -> list[Window]:
    """feed-signals.md §4.4: /swipes/* до сигнального довеска жили без лимита ВООБЩЕ (осознанно,
    D-18: zero-cost). С довеском у свайпа появилась write-amplification (строка interactions +
    Valkey-агрегат) → анти-DoS-потолок, НЕ UX-лимитер: 90/мин не мешает живой decluttering-сессии,
    но останавливает скрипт, накручивающий dwell/zoom чужой вещи. Ключи настроек —
    swipe_signal_* (swipe_rate_* занят тормозом заявок «Хочу забрать», см. config.py)."""
    return [
        Window(f"rl:swipesig:min:{user_id}", settings.swipe_signal_rate_per_min, 60),
        Window(f"rl:swipesig:day:{user_id}", settings.swipe_signal_rate_per_day, 86_400),
    ]


async def enforce_swipe_signal(redis: Redis, settings: Settings, *, user_id: int) -> None:
    await enforce(redis, _swipe_signal_windows(settings, user_id))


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


# --- Pickup-request anti-abuse (D-78) --------------------------------------------------------
# ПЕРВЫЙ публичный неаутентифицированный POST в проекте: юзера нет, значит единственный ключ —
# IP, и слой обязан работать ВСЕГДА, а не только когда включена капча (CAPTCHA_ENABLED=false на
# выкате). Отсюда три бюджета:
#   - burst 1/5мин на IP — повторный тап «Отправить» и примитивный скрипт;
#   - 3/сутки на IP — потолок для одного посетителя (заявка на вывоз — событие редкое);
#   - глобальный cap на эндпоинт — потолок ущерба при ботнете с ротацией IP: очередь модератора
#     физически разбирается руками, залить её на неделю вперёд не должно быть возможно.
# Ключи в пространстве `rl:*`, как и остальные окна.


def _pickup_windows(settings: Settings, ip: str) -> list[Window]:
    return [
        Window(
            f"rl:pickup:ip:{ip}",
            settings.pickup_ip_burst_per_window,
            settings.pickup_ip_burst_window_sec,
        ),
        Window(f"rl:pickup:ip:day:{ip}", settings.pickup_ip_per_day, 86_400),
    ]


def _pickup_global_key() -> str:
    day = int(time.time() // 86_400)  # UTC day index
    return f"rl:pickup:global:{day}"


def _seconds_to_utc_midnight() -> int:
    return 86_400 - int(time.time()) % 86_400


def _pickup_nocaptcha_global_key() -> str:
    day = int(time.time() // 86_400)  # UTC day index — тот же приём, что у общего cap'а
    return f"rl:pickup:nocaptcha:global:{day}"


async def enforce_pickup_quota(redis: Redis, settings: Settings, *, ip: str) -> None:
    """Check-and-count одну публичную заявку. Глобальный cap проверяется ПЕРВЫМ и списывается
    ПОСЛЕДНИМ: так отбитый по IP запрос не съедает общий дневной бюджет, а упёршийся в общий
    cap не тратит личное окно посетителя (в обе стороны — «отказ не стоит бюджета», как в
    `enforce`)."""
    key = _pickup_global_key()
    raw = await redis.get(key)
    if (int(raw) if raw is not None else 0) >= settings.pickup_global_per_day:
        raise RateLimited(_seconds_to_utc_midnight())
    await enforce(redis, _pickup_windows(settings, ip))
    pipe = redis.pipeline(transaction=False)
    pipe.incr(key)
    pipe.expire(key, 2 * 86_400)
    await pipe.execute()


async def enforce_pickup_no_captcha_quota(redis: Redis, settings: Settings, *, ip: str) -> None:
    """Ужесточённое окно для пути «капча не загрузилась» (клиентский флаг, спуфится за секунду).

    Ревью D-78: одного окна по IP тут мало. Личная квота 3/сутки уже списана шагом раньше, и
    отдельный час-лимит лишь растягивал те же три заявки на три часа — обойти капчу стоило
    ровно столько же, сколько её пройти. Поэтому рядом стоит ГЛОБАЛЬНЫЙ дневной потолок на
    этот путь: сколько бы адресов ни перебрал скрипт, мимо проверки за сутки пройдёт
    ограниченное число заявок, и очередь модератора не утонет.
    """
    key = _pickup_nocaptcha_global_key()
    raw = await redis.get(key)
    if (int(raw) if raw is not None else 0) >= settings.pickup_global_per_day_no_captcha:
        raise RateLimited(_seconds_to_utc_midnight())
    await enforce(
        redis,
        [
            Window(
                f"rl:pickup:nocaptcha:{ip}",
                settings.pickup_ip_per_hour_no_captcha,
                3_600,
            )
        ],
    )
    pipe = redis.pipeline(transaction=False)
    pipe.incr(key)
    pipe.expire(key, 2 * 86_400)
    await pipe.execute()


# --- Wardrobe cost-guards (D-66; security review 2026-08-19, H-4 / MED-3) -------------------
# Обе ручки ниже ставят задачу в ЕДИНСТВЕННУЮ очередь ARQ, которую воркер делит с `moderate_item`.
# Размерные потолки шкафа (`wardrobe_max_own_items` / `wardrobe_max_items`) тут не помогают: они
# про то, сколько лежит, а не сколько раз в час это можно перезалить — DELETE освобождает место
# мгновенно. Дневной бакет на пользователя, как у upload/report/vision.


class WardrobeUploadQuotaExceeded(AppError):
    def __init__(self) -> None:
        super().__init__(
            error="wardrobe_upload_quota_exceeded",
            # Бакет общий для ДВУХ ручек: добавление вещи и смена фото фигуры примерки
            # (обе — загрузка фото плюс тяжёлая обработка на общем воркере). Поэтому текст
            # намеренно не называет гардероб: на смене фигуры «загрузок в гардероб» звучало бы
            # не про то, что человек только что делал.
            message="На сегодня достаточно загрузок фото. Продолжишь завтра.",
            status_code=429,
        )


class LookTryOnQuotaExceeded(AppError):
    def __init__(self) -> None:
        super().__init__(
            error="look_tryon_quota_exceeded",
            message="На сегодня примерок образов достаточно. Продолжишь завтра.",
            status_code=429,
        )


class DailyLookRenderQuotaExceeded(AppError):
    """Кап отрисовок образа дня. Форма — как у соседей (429 + код), но наружу этот отказ не
    выходит: вызывающий его гасит и отдаёт слейт без новой картинки (см. `_enqueue_renders`).
    Исключение здесь ради одного — чтобы `_enforce_day_bucket` остался одним на все квоты."""

    def __init__(self) -> None:
        super().__init__(
            error="daily_look_render_quota_exceeded",
            message="На сегодня отрисовок образа дня достаточно. Продолжишь завтра.",
            status_code=429,
        )


def _wardrobe_upload_quota_key(user_id: int) -> str:
    day = int(time.time() // 86_400)  # UTC day index
    return f"wardrobe:upload:{user_id}:{day}"


def _look_tryon_quota_key(user_id: int) -> str:
    day = int(time.time() // 86_400)  # UTC day index
    return f"look:tryon:{user_id}:{day}"


async def _enforce_day_bucket(
    redis: Redis, key: str, cap: int, exc: Callable[[], AppError]
) -> None:
    """Check-and-count против дневного потолка. Считаем только допущенные — отклонённая попытка
    бюджета не тратит (тот же контракт, что у `enforce`/`enforce_upload_quota`)."""
    raw = await redis.get(key)
    if (int(raw) if raw is not None else 0) >= cap:
        raise exc()
    pipe = redis.pipeline(transaction=False)
    pipe.incr(key)
    pipe.expire(key, 2 * 86_400)
    await pipe.execute()


async def enforce_wardrobe_upload_quota(redis: Redis, settings: Settings, *, user_id: int) -> None:
    """H-4: одна загрузка = один self-host ONNX-инференс на общем воркере."""
    await _enforce_day_bucket(
        redis,
        _wardrobe_upload_quota_key(user_id),
        settings.wardrobe_uploads_max_per_day,
        WardrobeUploadQuotaExceeded,
    )


async def enforce_look_tryon_quota(redis: Redis, settings: Settings, *, user_id: int) -> None:
    """MED-3: одна цепочка = до 3 ПЛАТНЫХ вызовов fashn. Кап держится и при включённом промо —
    в этом весь смысл: `promo_active()` снимает квоту кошелька, а расход остаётся реальным."""
    await _enforce_day_bucket(
        redis,
        _look_tryon_quota_key(user_id),
        settings.look_tryon_daily_cap,
        LookTryOnQuotaExceeded,
    )


def _daily_look_render_quota_key(user_id: int) -> str:
    day = int(time.time() // 86_400)  # UTC day index
    return f"look:daily_render_quota:{user_id}:{day}"


async def enforce_daily_look_render_quota(
    redis: Redis, settings: Settings, *, user_id: int
) -> None:
    """Кап на путь GET /wardrobe/daily → отрисовка. Родной брат `enforce_look_tryon_quota`: та же
    цепочка платных вызовов fashn, только заказывает её не человек кнопкой «примерить», а витрина
    при открытии гардероба. У ручного пути кап стоит с 2026-08-19, у витрины его не было вовсе.

    С D-123 упереться в него можно единственным способом — честным повтором сорвавшейся цепочки:
    смена фигуры сегодняшний образ больше не перерисовывает."""
    await _enforce_day_bucket(
        redis,
        _daily_look_render_quota_key(user_id),
        settings.daily_look_renders_max_per_day,
        DailyLookRenderQuotaExceeded,
    )


async def enforce_pickup_repeat_quota(redis: Redis, settings: Settings, *, ip: str) -> None:
    """Бюджет для ветки «такая заявка уже есть» (security review 2026-08-19, M-9).

    Дедуп в `api/pickup.py` стоит ДО квот намеренно (ревью D-78): при обратном порядке повторный
    тап «Отправить» ловил 429 из бурст-окна, и человек, у которого ответ потерялся в сети, не знал,
    ушла заявка или нет. Но «до квот» означало ещё и «бесплатно», а это уже оракул: отправь чужой
    номер, потом свой — если свой прошёл, у чужого открытой заявки НЕ было (бюджет не тратился),
    если упёрся в 429 — была. Плюс в ответ отдавался `public_ref` того человека.

    Поэтому ветка дедупа теперь списывает СУТОЧНОЕ окно — то же самое, что и создание, так что по
    расходу бюджета две ветки неразличимы и оракул исчезает. Бурст-окно при этом НЕ трогаем: в нём
    и живёт законный повторный тап, ради которого D-78 и переставлял порядок.
    """
    await enforce(redis, [Window(f"rl:pickup:ip:day:{ip}", settings.pickup_ip_per_day, 86_400)])
