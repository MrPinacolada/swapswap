"""Valkey sliding-window rate limiter (D-04). Antibot brake on «Хочу забрать» — D-18
moved the throttle off the now-free favorite swipe onto the request (claim) action.

Sliding-window-log per key: a sorted set scored by timestamp. Each enforced action
runs in two phases — (1) evict entries older than the window and count; reject if any
window is at its limit; (2) only if all windows pass, record this action in each. So a
rejected request consumes no budget. The two phases aren't a single atomic unit, so a
burst of simultaneous requests may over-admit by a few; that tolerance is fine for an
antibot guard and keeps us off Lua.

Исключение одно — реферальная квота «разных номеров на токен» (D-132) внизу файла: там
допуск лишнего номера означает лишний хэш чужого телефона в Valkey, а не лишний запрос,
поэтому проверка и запись делаются одним Lua-шагом.

Limits live in Settings (tunable without a migration, D-04).
"""

from __future__ import annotations

import ipaddress
import secrets
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import cast

from redis.asyncio import Redis
from starlette.requests import Request

from app.core.config import Settings
from app.core.errors import AppError, QuotaHit

# D-138 (draft): отказы по квотам ПЛАТНЫХ фич наследуют `QuotaHit` и несут `feature` — ключ
# строки листа «Фичи». Обработчик ошибок пишет по ним «упёрлись в лимит» (см. `core/errors.py`).
# Квоты жалоб/фидбэка (не деньги) остаются обычными `AppError`.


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


def ip_bucket(ip: str) -> str:
    """Адрес → подсеть-владелец: /24 для IPv4, /64 для IPv6.

    Нужен там, где ключевать по ОДНОМУ адресу бессмысленно в обе стороны сразу. Отдельный адрес
    и слишком узок (за мобильным CGNAT на одном выходе сидит пол-оператора), и слишком широк по
    бюджету (арендованная /24 даёт злоумышленнику 256 отдельных квот по цене одной машины, а в
    IPv6 провайдер выдаёт /64 целиком — там «отдельный адрес» вообще не единица измерения).

    Неразобранное значение (`unknown`, мусор из заголовка) возвращается как есть: ключ всё равно
    получится, а притворяться, что мы знаем подсеть, нельзя.
    """
    try:
        addr = ipaddress.ip_address(ip)
    except ValueError:
        return ip
    prefix = 24 if addr.version == 4 else 64
    return str(ipaddress.ip_network(f"{ip}/{prefix}", strict=False).network_address)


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


def _clock() -> float:
    """Время для фиксированных окон. Отдельной функцией, чтобы тест мог прибить его к середине
    окна: иначе пара запросов на стыке минут изредка попадала бы в два разных окна."""
    return time.time()


async def enforce_fixed(redis: Redis, windows: list[Window]) -> None:
    """Фиксированные окна без времён в Valkey (гейт 25.09, класс M-1/D-60).

    Скользящее окно `enforce` пишет ZSET с member/score = время действия до микросекунды. Там,
    где у действия есть строка с псевдонимом (`shop_out_clicks.subid`, `analytics_events.
    session_id`) и точным `created_at`, такой ZSET под ключом с `user_id` восстанавливает пару
    псевдоним → человек одним сравнением времён, и AOF хранит это дольше окна.

    Здесь ключ = `{key}:{номер окна}`, значение — только счётчик, срок жизни — граница окна по
    сетке эпохи (EXPIREAT, а не TTL от первого действия: TTL выдал бы и время первого). Увеличение
    и срок идут одной транзакцией (MULTI, как у `enforce_promo_attempt`), поэтому пачка
    параллельных запросов пропускает ровно `limit`; отклонённая попытка бюджет тратит. Цена
    фиксированного окна — до 2× лимита на стыке двух окон: для анти-DoS потолка это допустимо."""
    now = _clock()
    ends: list[int] = []
    pipe = redis.pipeline(transaction=True)
    for w in windows:
        bucket = int(now // w.window_sec)
        end = (bucket + 1) * w.window_sec
        ends.append(end)
        key = f"{w.key}:{bucket}"
        pipe.incr(key)
        pipe.expireat(key, end)
    res = await pipe.execute()
    retry_after = 0
    for i, w in enumerate(windows):
        if int(res[2 * i]) > w.limit:
            retry_after = max(retry_after, max(int(ends[i] - now), 0) + 1)
    if retry_after:
        raise RateLimited(retry_after)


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


#: Потолок попыток примерки товара Shop (см. `_shop_action_windows`, security 05.10 M-2).
LOOK_CARD_PER_MIN = 10
LOOK_CARD_PER_DAY = 200
#: Вертикальная лента 2.0 (волна 2, 5.1 п. 7): пролистывание шлёт скип на каждую вещь дольше
#: 0,5 с — живая сессия упирается в 60 в минуту за минуту быстрого листания.
SKIP_PER_MIN = 180
SKIP_PER_DAY = 6000
#: Пакет просмотров — раз в страницу (10 вещей): 30 в минуту — это 300 вещей в минуту.
VIEWS_PER_MIN = 30
VIEWS_PER_DAY = 1500
TRYON_TARGET_PER_MIN = 6
TRYON_TARGET_PER_DAY = 60


def _shop_action_windows(settings: Settings, user_id: int, action: str) -> list[Window]:
    """Security 21.09 (M-3): `POST /shop/*/out|favorite|skip` пишут строку на каждый вызов
    (`shop_out_clicks` ещё и сверяется с кабинетом сети) — тот же анти-DoS-потолок, что у
    `/swipes/*`, не UX-лимитер: 60/мин не мешает живой сессии, останавливает скрипт.

    Security 24.09 (M-3): `feed` — чтение ленты, и у него свой, более щедрый потолок
    (`shop_feed_rate_*`): страница ленты дешевле записи для человека, но дорога для базы (оконная
    функция по всему каталогу на каждой странице), а листание делает больше вызовов, чем тапы.

    Гейт 25.09: окна фиксированные (`enforce_fixed`). `out` пишет `shop_out_clicks` с `subid`,
    `feed` — событие `shop_feed_loaded` с `session_id`: времена действий под ключом с `user_id`
    связали бы псевдоним с человеком."""
    # `search` (разбор запроса по мере набора, 02.10) идёт в окнах чтения ленты: вызовов много,
    # а стоимость каждого — стемы токенов и один COUNT по индексу. `filters` (фасеты по скоупу)
    # остаётся в окнах действий: открытие шторки реже листания, а проходов по каталогу больше.
    if action in ("feed", "search"):
        per_min, per_day = settings.shop_feed_rate_per_min, settings.shop_feed_rate_per_day
    elif action == "look_card":
        # Security 05.10 (M-2): карточка образа — десяток запросов, подборщик и погода на вызов.
        # Клиенту нужна одна за сессию, общий потолок 60/мин был бы щедр для скрипта.
        per_min, per_day = LOOK_CARD_PER_MIN, LOOK_CARD_PER_DAY
    elif action == "skip":
        per_min, per_day = SKIP_PER_MIN, SKIP_PER_DAY
    elif action == "views":
        per_min, per_day = VIEWS_PER_MIN, VIEWS_PER_DAY
    elif action == "tryon_target":
        # Security 05.10 (M-2): примерка товара качает кадр с CDN магазина и декодирует его ДО
        # дневного капа и списания, а отказ после этого слот не тратит. Без своего потолка один
        # кредит и битое фото тела давали бесконечные походы на CDN. Живая примерка — минуты на
        # штуку, так что 6 в минуту и 60 в сутки человеку не мешают.
        per_min, per_day = TRYON_TARGET_PER_MIN, TRYON_TARGET_PER_DAY
    else:
        per_min, per_day = settings.shop_action_rate_per_min, settings.shop_action_rate_per_day
    return [
        Window(f"rl:shop:{action}:min:{user_id}", per_min, 60),
        Window(f"rl:shop:{action}:day:{user_id}", per_day, 86_400),
    ]


async def enforce_shop_action(
    redis: Redis, settings: Settings, *, user_id: int, action: str
) -> None:
    await enforce_fixed(redis, _shop_action_windows(settings, user_id, action))


def _feed_read_windows(settings: Settings, user_id: int) -> list[Window]:
    """Гейт 25.09 (A04): анти-DoS-потолок чтения ленты Даром, как у `feed` в Shop. Окна
    фиксированные (`enforce_fixed`): у страницы ленты есть аналитика с псевдонимом сессии, и
    времена запросов под ключом с `user_id` связывать с ней нельзя."""
    return [
        Window(f"rl:feed:min:{user_id}", settings.feed_read_rate_per_min, 60),
        Window(f"rl:feed:day:{user_id}", settings.feed_read_rate_per_day, 86_400),
    ]


async def enforce_feed_read(redis: Redis, settings: Settings, *, user_id: int) -> None:
    await enforce_fixed(redis, _feed_read_windows(settings, user_id))


#: Анти-DoS-потолок чтения образа из Telegram-канала (security L-5, 07.10).
POST_LOOK_PER_MIN = 60


def _post_look_windows(user_id: int) -> list[Window]:
    """`GET /post-looks/{id}` и `/latest`: каждый вызов — гидрация товаров образа из базы. Живому
    человеку хватает единиц за сессию (кнопка под постом, плашка в ленте); 60 в минуту — потолок
    для скрипта, перебирающего id. Окно фиксированное: с открытием образа пишется аналитика с
    псевдонимом сессии, времена запросов под ключом с `user_id` связывать с ней нельзя."""
    return [Window(f"rl:postlook:min:{user_id}", POST_LOOK_PER_MIN, 60)]


async def enforce_post_look_read(redis: Redis, *, user_id: int) -> None:
    await enforce_fixed(redis, _post_look_windows(user_id))


# --- Автопостинг: глобальные суточные потолки CRM (§12.4, security M, 07.10) -----------------
# Не на человека, а на всю CRM: «вне очереди» и платные пэкшоты fashn жмёт любой модератор, а
# угнанная учётка модератора без потолка выжгла бы кредиты fashn за вечер. UTC-сутки — как у всех
# дневных квот этого файла. Ключи под `rl:` (их чистят тесты).


class AutopostQuotaExceeded(AppError):
    """Не `QuotaHit`: человека-потребителя нет, расход — служебный (строка «Пэкшоты автопостинга»
    в «Деньгах» пишется по факту оплаты, а не по отказу)."""

    def __init__(self, message: str) -> None:
        super().__init__("autopost_quota", message, 429)


def _utc_day() -> int:
    return int(time.time() // 86_400)


def autopost_out_of_turn_key() -> str:
    return f"rl:autopost:out_of_turn:{_utc_day()}"


def autopost_packshot_credits_key() -> str:
    return f"rl:autopost:packshot_credits:{_utc_day()}"


async def _take_global_day_amount(redis: Redis, key: str, cap: int, amount: int) -> int | None:
    """Списать `amount` из суточного бюджета `cap` одним атомарным INCRBY. Не влезло — вернуть
    списанное и отдать, сколько оставалось (`int`); влезло — `None`. Пачка параллельных запусков
    не проскочит потолок: каждый видит сумму после своего INCRBY."""
    if amount <= 0:
        return None
    pipe = redis.pipeline(transaction=True)
    pipe.incrby(key, amount)
    pipe.expire(key, 2 * 86_400)
    used, _ = await pipe.execute()
    # `cap <= 0` — без потолка (владелец 08.10: «лимиты ни к чему»): счётчик дня ведём (возвраты
    # и глаз в Valkey), но не отказываем.
    if cap > 0 and int(used) > cap:
        await redis.decrby(key, amount)
        return max(cap - (int(used) - amount), 0)
    return None


async def enforce_autopost_out_of_turn(redis: Redis, settings: Settings) -> None:
    cap = settings.autopost_out_of_turn_per_day
    if await _take_global_day_amount(redis, autopost_out_of_turn_key(), cap, 1) is not None:
        raise AutopostQuotaExceeded(
            f"На сегодня внеочередных образов достаточно (лимит {cap} в сутки). Продолжишь завтра."
        )


async def enforce_autopost_packshot_credits(
    redis: Redis, settings: Settings, *, amount: int
) -> None:
    """`amount` — число вещей, которые РЕАЛЬНО пойдут в fashn (кадр-пэкшот магазина бесплатен)."""
    cap = settings.autopost_packshot_credits_per_day
    left = await _take_global_day_amount(redis, autopost_packshot_credits_key(), cap, amount)
    if left is not None:
        raise AutopostQuotaExceeded(
            f"Дневной лимит платных пэкшотов: нужно {amount}, осталось {left} из {cap}. "
            "Продолжишь завтра."
        )


async def refund_autopost_packshot_credits(redis: Redis, *, amount: int) -> None:
    """Вернуть кредиты, которые не ушли в fashn (задача не встала в очередь)."""
    if amount > 0:
        await redis.decrby(autopost_packshot_credits_key(), amount)


def autopost_stylist_key() -> str:
    return f"rl:autopost:stylist:{_utc_day()}"


async def take_autopost_stylist_call(redis: Redis, settings: Settings) -> bool:
    """§13.5: один вызов Opus из суточного бюджета `autopost_stylist_per_day` (крон и кнопки CRM
    вместе, внеочередные образы считаются). `True` — вызов списан и разрешён; `False` — потолок,
    и генератор идёт запасным путём без оплаты. Не исключение: образ собирается всегда."""
    cap = settings.autopost_stylist_per_day
    return await _take_global_day_amount(redis, autopost_stylist_key(), cap, 1) is None


#: Москва без перехода на летнее время: фиксированный сдвиг, как `autopost/scheduling.MSK`.
_MSK = timedelta(hours=3)


def _msk_day() -> str:
    return (datetime.now(UTC) + _MSK).date().isoformat()


def autopost_gpt_image_key() -> str:
    """§16.2: потолок картинок GPT — по МОСКОВСКИМ суткам, а не UTC, как остальные квоты
    автопостинга: крон рисует образ ДНЯ в 07:09 МСК, и «пять в сутки» должны считаться по тому
    же дню, что и сам образ."""
    return f"rl:autopost:gpt_image:{_msk_day()}"


async def enforce_autopost_gpt_images(redis: Redis, settings: Settings) -> None:
    """Одна картинка из суточного бюджета `autopost_gpt_images_per_day` (крон и кнопка CRM
    разом). Сверх — 429 `autopost_quota`; крон на него пропускает автозапуск с записью в лог."""
    cap = settings.autopost_gpt_images_per_day
    left = await _take_global_day_amount(redis, autopost_gpt_image_key(), cap, 1)
    if left is not None:
        raise AutopostQuotaExceeded(
            f"Дневной лимит картинок GPT: {cap} в сутки, на сегодня все израсходованы. "
            "Продолжишь завтра."
        )


async def refund_autopost_gpt_image(redis: Redis) -> None:
    """Вернуть картинку в бюджет, когда до запроса к OpenAI дело не дошло (задача не встала в
    очередь, нет фото вещей). Ответ пришёл — не возвращается: деньги списаны."""
    await redis.decrby(autopost_gpt_image_key(), 1)


# Try-on cost-guard переехал (D-57): суточный Valkey-счётчик заменён lifetime-счётчиком
# ledger tryon_credits (D-55, welcome-грант + покупки), логика — в services/billing_service.py.


# --- Upload cost-guard (B-53) ---------------------------------------------------------------
# The moderation escalation ladder spends up to ~6 vision calls per pass, so per-user spend must
# be bounded: a daily create+resubmit counter (same UTC-day-bucket pattern as try-on). The cap is
# deliberately generous (Settings.items_max_uploads_per_day) — a decluttering afternoon of 25
# uploads is a target-persona session, not abuse; this only stops wallet-DoS loops.


class UploadQuotaExceeded(QuotaHit):
    feature = "item_upload"

    def __init__(self, *, user_id: int | None = None) -> None:
        super().__init__(
            error="upload_quota_exceeded",
            message="На сегодня загрузки закончились. Продолжишь завтра — вещи никуда не денутся.",
            status_code=429,
            user_id=user_id,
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
        raise UploadQuotaExceeded(user_id=user_id)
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


class VisionDetectQuotaExceeded(QuotaHit):
    feature = "detect"

    def __init__(self, *, user_id: int | None = None) -> None:
        super().__init__(
            error="vision_detect_quota_exceeded",
            message="Пока не получилось распознать вещь — заполни поля вручную.",
            status_code=429,
            user_id=user_id,
        )


def _vision_detect_quota_key(user_id: int) -> str:
    day = int(time.time() // 86_400)  # UTC day index
    return f"vision:quota:{user_id}:{day}"


async def enforce_vision_detect_quota(redis: Redis, settings: Settings, *, user_id: int) -> None:
    """Check-and-count one auto-detect against today's budget (counted only when admitted)."""
    key = _vision_detect_quota_key(user_id)
    raw = await redis.get(key)
    if (int(raw) if raw is not None else 0) >= settings.vision_detect_max_per_day:
        raise VisionDetectQuotaExceeded(user_id=user_id)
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


# --- Анкета «Твой мудборд» (D-182) ------------------------------------------------------------
# Тот же стек, что у вывоза (D-78): бурст и сутки по адресу плюс глобальный дневной потолок на
# создание, отдельное узкое окно на путь «капча не загрузилась». Ключи свои (`rl:moodboard:*`),
# как у реферальной формы: две публичные формы не должны есть квоту друг друга. Сверху —
# анти-DoS на саму заявку (ключ — id заявки): сохранения, фото и отправка.
#
# Security M-1 / tester M2 (10.10), исправлено по tester N1 (10.10):
#   - узкие окна (бурст и сутки) — по адресу (`_ip_key`: сам адрес IPv4, подсеть /64 для IPv6,
#     где отдельный адрес не единица измерения), а сверху широкое суточное окно на подсеть
#     `ip_bucket` (/24, /64), как у рефералки. Одни подсетевые окна с узкими числами били по
#     живым людям: за мобильным CGNAT подписчицы одного оператора в городе выходят из одной /24,
#     и третья за 5 минут после ссылки в чате получала «Слишком часто»;
#   - общий дневной потолок проверяется до капчи, а списывается только ПОСЛЕ неё
#     (`spend_moodboard_global_quota`): иначе 200 запросов с мусорным токеном с ротацией адресов
#     закрывали форму на сутки для всех, не пройдя ни одной проверки.
#
# Числа — константы, не env (владелец 10.10: анкета — разовый тест, тюнить лимиты окружением
# незачем). Тесты меняют их monkeypatch'ем атрибута модуля.

# Бурст 2 за 5 минут, а не 1, как у вывоза: дедупа здесь нет, и повторный тап «Дальше» на шаге
# заявки должен создать вторую заявку (её черновик тихо умрёт через 3 дня), а не упасть в 429.
MOODBOARD_IP_BURST = 2
MOODBOARD_IP_BURST_WINDOW_SEC = 300
# 5 в сутки на адрес: две-три подруги за одним домашним Wi-Fi пройдут, скрипт с одного адреса
# или одной /64 — нет.
MOODBOARD_IP_PER_DAY = 5
# Широкое окно на подсеть /24 (/64), как `referral_subnet_per_day`: CGNAT оператора не упирается,
# аренда /24 ради 256 отдельных квот не окупается.
MOODBOARD_SUBNET_PER_DAY = 120
# Потолок ущерба при ботнете с ротацией IP — как `pickup_global_per_day`. Тест на десяток людей
# до него не дойдёт никогда.
MOODBOARD_GLOBAL_PER_DAY = 200
# Путь «капча не загрузилась», отдельно на создании и на отправке: честному человеку нужно по
# одному разу на каждом шаге, перебору — сотни.
MOODBOARD_IP_PER_HOUR_NO_CAPTCHA = 1
MOODBOARD_SUBNET_PER_HOUR_NO_CAPTCHA = 10
MOODBOARD_GLOBAL_PER_DAY_NO_CAPTCHA = 20
# Анти-DoS на заявку. Ответ сохраняется сразу после нажатия (до ~100 сохранений за анкету), так
# что 120 в минуту человек не наберёт и в спешке. Фото — тяжёлая обработка Pillow: пять слотов с
# заменами укладываются в 30 в час с большим запасом. Отправка — платная проверка капчи у Яндекса.
MOODBOARD_PATCH_PER_MINUTE = 120
# HR5 2026-10-19 (surface M-1): часовой потолок сохранений. Минутного окна мало: черновик живёт
# трое суток, и один посетитель после одной капчи переписывал JSONB до 100 КБ 120 раз в минуту —
# гигабайты WAL в сутки на общем Postgres. Вся анкета — около сотни сохранений.
MOODBOARD_PATCH_PER_HOUR = 300
MOODBOARD_PHOTO_PER_HOUR = 30
MOODBOARD_SUBMIT_PER_HOUR = 10
# Security H-1 / tester M1: одна загрузка фото на заявку за раз. Лок снимается в `finally`;
# срок — страховка на случай, если процесс умрёт посреди заливки: честная загрузка (Pillow на
# кадре ≤ 2048 и S3) укладывается в секунды.
MOODBOARD_UPLOAD_LOCK_SEC = 30


def _day_key(prefix: str) -> str:
    day = int(time.time() // 86_400)  # UTC day index — тот же приём, что у пикапа
    return f"{prefix}:{day}"


async def _enforce_global_day(redis: Redis, key: str, limit: int) -> None:
    raw = await redis.get(key)
    if (int(raw) if raw is not None else 0) >= limit:
        raise RateLimited(_seconds_to_utc_midnight())


async def _count_global_day(redis: Redis, key: str) -> None:
    pipe = redis.pipeline(transaction=False)
    pipe.incr(key)
    pipe.expire(key, 2 * 86_400)
    await pipe.execute()


def _moodboard_global_key() -> str:
    return _day_key("rl:moodboard:global")


def _ip_key(ip: str) -> str:
    """Узкие окна анкеты: сам адрес для IPv4 (CGNAT делит /24 на многих живых людей), подсеть
    /64 для IPv6 (провайдер выдаёт её целиком, «отдельный адрес» там бесплатен). Tester N1."""
    return ip_bucket(ip) if ":" in ip else ip


async def enforce_moodboard_quota(redis: Redis, *, ip: str) -> None:
    """Создание заявки, шаг ДО капчи: общий дневной потолок ещё не выбран (только проверка, без
    списания) и окна по подсети адреса (списываются сразу: мусорный токен тратит бюджет своей
    подсети, не общий). Списание общего потолка — `spend_moodboard_global_quota` после капчи
    (security M-1)."""
    await _enforce_global_day(redis, _moodboard_global_key(), MOODBOARD_GLOBAL_PER_DAY)
    addr, net = _ip_key(ip), ip_bucket(ip)
    await enforce(
        redis,
        [
            Window(f"rl:moodboard:ip:{addr}", MOODBOARD_IP_BURST, MOODBOARD_IP_BURST_WINDOW_SEC),
            Window(f"rl:moodboard:ip:day:{addr}", MOODBOARD_IP_PER_DAY, 86_400),
            Window(f"rl:moodboard:net:day:{net}", MOODBOARD_SUBNET_PER_DAY, 86_400),
        ],
    )


async def spend_moodboard_global_quota(redis: Redis) -> None:
    """Списать единицу общего дневного потолка: капча пройдена (или выключена), либо принято
    решение «капча недоступна» и пройден её отдельный потолок. Security M-1 / tester M2."""
    await _count_global_day(redis, _moodboard_global_key())


async def enforce_moodboard_no_captcha_quota(redis: Redis, *, ip: str, stage: str) -> None:
    """Путь «капча не загрузилась» (флаг клиента, спуфится за секунду) — как у вывоза: узкое окно
    по подсети адреса и глобальный дневной потолок. `stage` (`create` / `submit`) разводит окна:
    капча на анкете дважды, и честный человек с незагрузившимся виджетом проходит оба шага."""
    key = _day_key(f"rl:moodboard:nocaptcha:{stage}:global")
    await _enforce_global_day(redis, key, MOODBOARD_GLOBAL_PER_DAY_NO_CAPTCHA)
    await enforce(
        redis,
        [
            Window(
                f"rl:moodboard:nocaptcha:{stage}:{_ip_key(ip)}",
                MOODBOARD_IP_PER_HOUR_NO_CAPTCHA,
                3_600,
            ),
            Window(
                f"rl:moodboard:nocaptcha:{stage}:net:{ip_bucket(ip)}",
                MOODBOARD_SUBNET_PER_HOUR_NO_CAPTCHA,
                3_600,
            ),
        ],
    )
    await _count_global_day(redis, key)


async def enforce_moodboard_application_quota(
    redis: Redis, *, application_id: int, action: str
) -> None:
    """Анти-DoS на одну заявку: `patch` (сохранения и удаление фото), `photo` (загрузка — Pillow на
    кадре до 8 МБ), `submit` (отправка — платная проверка капчи у Яндекса)."""
    key = f"rl:moodboard:app:{action}:{application_id}"
    windows = {
        "patch": [
            Window(key, MOODBOARD_PATCH_PER_MINUTE, 60),
            Window(f"{key}:hour", MOODBOARD_PATCH_PER_HOUR, 3_600),
        ],
        "photo": [Window(key, MOODBOARD_PHOTO_PER_HOUR, 3_600)],
        "submit": [Window(key, MOODBOARD_SUBMIT_PER_HOUR, 3_600)],
    }[action]
    await enforce(redis, windows)


class MoodboardUploadBusy(RateLimited):
    """Занят лок загрузки фото этой заявки: свой код, чтобы лендинг тихо повторил загрузку, а на
    часовом лимите фото (`rate_limit_exceeded`) не крутил повторы впустую (tester N3)."""

    def __init__(self, retry_after: int):
        super().__init__(retry_after)
        self.error = "moodboard_upload_busy"
        self.message = "Догружаем предыдущее фото, сейчас продолжим."


#: Снять лок, только если он ещё наш (security N-1): загрузка, пережившая срок лока, иначе
#: снимала бы лок следующей.
_UNLOCK_IF_OWNER = (
    "if redis.call('get', KEYS[1]) == ARGV[1] then return redis.call('del', KEYS[1]) end return 0"
)


@asynccontextmanager
async def moodboard_upload_slot(redis: Redis, *, application_id: int) -> AsyncIterator[None]:
    """Security H-1 / tester M1: одна загрузка фото на заявку за раз (`SET NX EX` со случайным
    значением). Занято — 429 `moodboard_upload_busy`: параллельные загрузки с одной кукой
    умножали бы Pillow на одном черновике. Лок снимается в `finally`, только если он ещё наш."""
    key = f"rl:moodboard:upl:{application_id}"
    token = secrets.token_hex(8)
    if not await redis.set(key, token, nx=True, ex=MOODBOARD_UPLOAD_LOCK_SEC):
        raise MoodboardUploadBusy(MOODBOARD_UPLOAD_LOCK_SEC)
    try:
        yield
    finally:
        await cast("Awaitable[int]", redis.eval(_UNLOCK_IF_OWNER, 1, key, token))


# --- Wardrobe cost-guards (D-66; security review 2026-08-19, H-4 / MED-3; D-142) ------------
# Пополнить шкаф можно ДВУМЯ путями, и оба ставят задачу в очередь ARQ, которую воркер делит с
# `moderate_item`: своё фото и импорт чужой вещи из ленты. Размерные потолки шкафа тут не помогают
# — они про то, сколько лежит, а не сколько раз в час это можно перезалить: DELETE освобождает
# место мгновенно.
#
# D-142: раньше бакет был ОДИН на 120, висел на своих фото и на смене фото фигуры, а импорт из
# ленты не метрировало вообще ничто. Теперь три независимых бакета по источнику: разная цена,
# разные потолки, и отказ в одном не гасит остальные. Смена фото фигуры в очередь не ставит
# ничего и живёт отдельно просто потому, что делила бакет со шкафом исторически.


class WardrobeOwnUploadQuotaExceeded(QuotaHit):
    feature = "wardrobe_add"

    def __init__(self, *, user_id: int | None = None) -> None:
        super().__init__(
            # Код ошибки НЕ меняется: на него завязан `BATCH_STOP_CODES` в мобилке, и переименование
            # тихо сломало бы остановку партии на полпути.
            error="wardrobe_upload_quota_exceeded",
            message="На сегодня хватит новых вещей в шкафу. Продолжишь завтра.",
            status_code=429,
            user_id=user_id,
        )


class WardrobeFeedAddQuotaExceeded(QuotaHit):
    # Своя строка в сетке «Фичи»: импорт из ленты платит столько же, сколько своё фото, но упирается
    # в свой потолок — смешав их в одном источнике, мы не увидели бы, какой из путей жжёт бюджет.
    feature = "wardrobe_add_feed"

    def __init__(self, *, user_id: int | None = None) -> None:
        super().__init__(
            error="wardrobe_feed_quota_exceeded",
            message=(
                "На сегодня хватит вещей из ленты. Продолжишь завтра — избранное никуда не денется."
            ),
            status_code=429,
            user_id=user_id,
        )


class WardrobeShopAddQuotaExceeded(QuotaHit):
    # Четвёртый источник наполнения шкафа (владелец 22.09: товар магазина до покупки). Свой код и
    # своя строка в «Фичах»: смешав с лентой, мы бы не увидели, какой из путей жжёт бюджет.
    # Бакетов под ним два (security 24.09, M-2): бесплатный товар (кадр уже пэкшот) считает свой
    # `wardrobe:shop:*`, платный (кадр на модели → fashn) — общий с импортом из ленты.
    feature = "wardrobe_add_shop"

    def __init__(self, *, user_id: int | None = None) -> None:
        super().__init__(
            error="wardrobe_shop_quota_exceeded",
            message=(
                "На сегодня хватит товаров в шкафу. Продолжишь завтра — товары никуда не денутся."
            ),
            status_code=429,
            user_id=user_id,
        )


class TryOnModelPhotoQuotaExceeded(AppError):
    """Смена фото фигуры примерки. НЕ `QuotaHit`: в очередь она ничего не ставит и в помесячную
    сетку расходов не идёт — считать её отказом фичи значило бы приписать шкафу чужой расход."""

    def __init__(self) -> None:
        super().__init__(
            "tryon_model_photo_quota_exceeded",
            "На сегодня хватит смен фото фигуры. Продолжишь завтра.",
            429,
        )


class LookTryOnQuotaExceeded(QuotaHit):
    # Дневной кап — отдельно от 402 «кончились кредиты» (`NoCredits(LOOK)` → tryon_look_credits):
    # в сетке «Фичи» строка «Примерка образа» показывает сумму и раскладку (06 §2.3).
    feature = "tryon_look_day"

    def __init__(self, *, user_id: int | None = None) -> None:
        super().__init__(
            error="look_tryon_quota_exceeded",
            message="На сегодня примерок образов достаточно. Продолжишь завтра.",
            status_code=429,
            user_id=user_id,
        )


class DailyLookRenderQuotaExceeded(QuotaHit):
    """Кап отрисовок образа дня. Форма — как у соседей (429 + код), но наружу этот отказ не
    выходит: вызывающий его гасит и отдаёт слейт без новой картинки (см. `_enqueue_renders`).
    Исключение здесь ради одного — чтобы `_enforce_day_bucket` остался одним на все квоты.

    Раз до обработчика ошибок он не доходит, «упёрлись в лимит» для него пишет сам
    `_enqueue_renders` в `except` (D-138 (draft), BA 02 §2.4 AC-12)."""

    feature = "daily_look"

    def __init__(self, *, user_id: int | None = None) -> None:
        super().__init__(
            error="daily_look_render_quota_exceeded",
            message="На сегодня отрисовок образа дня достаточно. Продолжишь завтра.",
            status_code=429,
            user_id=user_id,
        )


def _wardrobe_own_upload_quota_key(user_id: int) -> str:
    day = int(time.time() // 86_400)  # UTC day index
    return f"wardrobe:own:{user_id}:{day}"


def _wardrobe_feed_quota_key(user_id: int) -> str:
    day = int(time.time() // 86_400)  # UTC day index
    return f"wardrobe:feed:{user_id}:{day}"


def _wardrobe_shop_quota_key(user_id: int) -> str:
    day = int(time.time() // 86_400)  # UTC day index
    return f"wardrobe:shop:{user_id}:{day}"


def _tryon_model_photo_quota_key(user_id: int) -> str:
    day = int(time.time() // 86_400)  # UTC day index
    return f"tryon:model_photo:{user_id}:{day}"


def _look_tryon_quota_key(user_id: int) -> str:
    day = int(time.time() // 86_400)  # UTC day index
    return f"look:tryon:{user_id}:{day}"


async def _enforce_day_bucket(
    redis: Redis,
    key: str,
    cap: int,
    exc: Callable[[], AppError],
    *,
    user_id: int | None = None,
) -> None:
    """Check-and-count против дневного потолка. Считаем только допущенные — отклонённая попытка
    бюджета не тратит (тот же контракт, что у `enforce`/`enforce_upload_quota`).

    `user_id` — для протокола `QuotaHit` (D-138 (draft)): отказ уносит с собой человека, и
    обработчик ошибок пишет «упёрлись в лимит» без участия эндпоинта."""
    raw = await redis.get(key)
    if (int(raw) if raw is not None else 0) >= cap:
        err = exc()
        if isinstance(err, QuotaHit):
            err.user_id = user_id
        raise err
    pipe = redis.pipeline(transaction=False)
    pipe.incr(key)
    pipe.expire(key, 2 * 86_400)
    await pipe.execute()


async def enforce_wardrobe_own_upload_quota(
    redis: Redis, settings: Settings, *, user_id: int
) -> None:
    """H-4: одна загрузка = один self-host ONNX-инференс на общем воркере."""
    await _enforce_day_bucket(
        redis,
        _wardrobe_own_upload_quota_key(user_id),
        settings.wardrobe_own_uploads_max_per_day,
        WardrobeOwnUploadQuotaExceeded,
        user_id=user_id,
    )


async def enforce_wardrobe_feed_quota(redis: Redis, settings: Settings, *, user_id: int) -> None:
    """D-142: импорт из ленты стоит столько же, сколько своё фото — ONNX плюс платный пэкшот.
    Заряжается на СОЗДАНИИ строки, а не на входе в ручку: идемпотентный повтор той же вещи ничего
    не ставит в очередь и бюджета тратить не должен."""
    await _enforce_day_bucket(
        redis,
        _wardrobe_feed_quota_key(user_id),
        settings.wardrobe_feed_adds_max_per_day,
        WardrobeFeedAddQuotaExceeded,
        user_id=user_id,
    )


async def enforce_wardrobe_shop_quota(
    redis: Redis, settings: Settings, *, user_id: int, paid: bool
) -> None:
    """Товар магазина в шкаф. Заряжается на СОЗДАНИИ строки: повтор того же товара идемпотентен
    и бюджета тратить не должен. Считаются ДОБАВЛЕНИЯ, а не вещи в шкафу: цикл «добавил → убрал
    → добавил» каждый раз создаёт новую строку и каждый раз списывает квоту.

    `paid` — выбранный кадр НЕ пэкшот (`shop_frame_packshot is False`), и воркер заплатит fashn
    (с 22.09). Security 24.09 (M-2): такой импорт стоит ровно как импорт из ленты и списывает
    ОБЩИЙ с ним бакет (`wardrobe:feed:*`, `wardrobe_feed_adds_max_per_day`) — иначе отдельный
    бакет товаров добавлял к согласованному владельцем конверту «30 своих + 20 из ленты = 50
    платных пополнений в сутки» ещё 20 платных. Свой бакет (`wardrobe:shop:*`) остаётся только
    бесплатному пути: там в очередь уходит одна ONNX-вырезка, и потолок про очередь, не про
    деньги. Код отказа в обоих случаях товарный — человеку незачем знать, какой бакет кончился."""
    await _enforce_day_bucket(
        redis,
        _wardrobe_feed_quota_key(user_id) if paid else _wardrobe_shop_quota_key(user_id),
        settings.wardrobe_feed_adds_max_per_day
        if paid
        else settings.wardrobe_shop_adds_max_per_day,
        WardrobeShopAddQuotaExceeded,
        user_id=user_id,
    )


async def enforce_tryon_model_photo_quota(
    redis: Redis, settings: Settings, *, user_id: int
) -> None:
    """D-142: свой бакет вместо общего со шкафом. `user_id` не передаётся в исключение — оно не
    `QuotaHit` и в помесячную сетку расходов не идёт (см. класс)."""
    await _enforce_day_bucket(
        redis,
        _tryon_model_photo_quota_key(user_id),
        settings.tryon_model_photo_max_per_day,
        TryOnModelPhotoQuotaExceeded,
    )


async def enforce_look_tryon_quota(redis: Redis, settings: Settings, *, user_id: int) -> None:
    """MED-3: одна цепочка = до 3 ПЛАТНЫХ вызовов fashn. Кап держится и при включённом промо —
    в этом весь смысл: `promo_active()` снимает квоту кошелька, а расход остаётся реальным."""
    await _enforce_day_bucket(
        redis,
        _look_tryon_quota_key(user_id),
        settings.look_tryon_daily_cap,
        LookTryOnQuotaExceeded,
        user_id=user_id,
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
        user_id=user_id,
    )


# --- Реферальная форма «оставь номер» (D-132) ------------------------------------------------
# ВТОРОЙ публичный неаутентифицированный POST в проекте. Стек слоёв — тот же, что у пикапа
# (honeypot → IP-бурст → IP-сутки → капча), но бюджеты СВОИ и по ключам, и по числам: пикаповская
# 1 заявка / 5 минут отбила бы живых людей за общим мобильным NAT, а общие ключи означали бы, что
# одна форма молча съедает квоту другой.
#
# Сверх пикапа здесь есть третье измерение — ТОКЕН. Окна по IP ловят перебор с одного адреса, но
# не ловят ровно тот сценарий, ради которого форму и стали бы абьюзить: владелец ссылки набивает
# себе связи, подставляя чужие номера с разных адресов. Ключ там один и тот же — его токен.
#
# Ревью 2026-09-02 переразложило слои по адресу (оба гейта, независимо):
#   - суточное окно по ОДНОМУ адресу осталось (и подросло), но рядом встало окно по /24-подсети:
#     арендованная /24 давала 256 отдельных суточных квот по цене одной машины;
#   - появился ГЛОБАЛЬНЫЙ суточный потолок — тот же «потолок ущерба при ботнете с ротацией IP»,
#     что у пикапа. Подсетевое окно нужно именно рядом с ним: без него один /24 выедал бы весь
#     глобальный бюджет и форма умирала бы для всех остальных.


def _referral_claim_windows(settings: Settings, ip: str) -> list[Window]:
    return [
        Window(
            f"rl:referral:ip:{ip}",
            settings.referral_ip_burst_per_window,
            settings.referral_ip_burst_window_sec,
        ),
        Window(f"rl:referral:ip:day:{ip}", settings.referral_ip_per_day, 86_400),
        Window(
            f"rl:referral:net:day:{ip_bucket(ip)}",
            settings.referral_subnet_per_day,
            86_400,
        ),
    ]


def _referral_global_key() -> str:
    day = int(time.time() // 86_400)  # UTC day index
    return f"rl:referral:global:{day}"


async def enforce_referral_claim_quota(redis: Redis, settings: Settings, *, ip: str) -> None:
    """Check-and-count заявки: глобальный потолок + окна по адресу и по подсети.

    Порядок — как в `enforce_pickup_quota`: глобальный cap проверяется ПЕРВЫМ и списывается
    ПОСЛЕДНИМ, чтобы отбитый по IP запрос не съедал общий бюджет, а упёршийся в общий cap не
    тратил личное окно посетителя. Отклонённая попытка бюджета не тратит (контракт `enforce`).
    """
    key = _referral_global_key()
    raw = await redis.get(key)
    if (int(raw) if raw is not None else 0) >= settings.referral_global_per_day:
        raise RateLimited(_seconds_to_utc_midnight())
    await enforce(redis, _referral_claim_windows(settings, ip))
    pipe = redis.pipeline(transaction=False)
    pipe.incr(key)
    pipe.expire(key, 2 * 86_400)
    await pipe.execute()


async def enforce_referral_resolve_quota(redis: Redis, settings: Settings, *, ip: str) -> None:
    """Бюджет публичного `GET /referrals/resolve/{token}` (ревью 2026-09-02).

    Ручка неаутентифицированная и на каждый вызов делает SELECT в Postgres. Перебор токенов тут
    не проблема (64 бита), проблема — стоимость: без единого потолка страницу приглашения можно
    было держать в качестве бесплатного генератора запросов к базе.

    Окно НАМЕРЕННО шире, чем у claim-формы: resolve вызывается на каждом открытии страницы, ещё
    до всякого ввода, и по одному адресу за мобильным NAT их прилетает пачками. Ключ — точный
    адрес, а не подсеть: тут мы ограничиваем стоимость, а не считаем «разных людей».
    """
    await enforce(
        redis,
        [
            Window(
                f"rl:referral:resolve:{ip}",
                settings.referral_resolve_ip_per_window,
                settings.referral_resolve_ip_window_sec,
            )
        ],
    )


def _referral_token_phones_key(token: str, day: int | None = None) -> str:
    # UTC day index — тот же приём, что у дневных капов выше.
    return f"rl:referral:token:{token}:{int(time.time() // 86_400) if day is None else day}"


def _referral_token_ip_key(token: str, ip: str) -> str:
    day = int(time.time() // 86_400)
    return f"rl:referral:token:{token}:net:{ip_bucket(ip)}:{day}"


# Три обращения к Valkey (`SISMEMBER` → `SCARD`/`GET` → `SADD`) атомарности не давали: параллельные
# запросы читали одно и то же «ещё не выбрано» и переступали лимит. Скрипт делает то же самое
# одним неделимым шагом.
#
# KEYS[1] — СЧЁТЧИК пары (токен, подсеть); KEYS[2] — МНОЖЕСТВО hmac'ов токена.
# ARGV: [1] hmac, [2] лимит пары, [3] потолок токена, [4] TTL.
# Возврат: 0 — пропустить, 1 — упёрлись в пару (429), 2 — выбран потолок токена (тихий «ок»).
#
# Почему у пары счётчик, а у токена множество: hmac обязан лежать ровно в одном месте, из
# которого его можно вычеркнуть по «Это не я» — а ключ пары строится из адреса, которого при
# отказе уже нет. Заодно в счётчике нет ПД вовсе. Повтор ТОГО ЖЕ номера ловится по множеству
# токена (первая строка) и бесплатен в обоих слоях.
_PHONES_QUOTA_LUA = """
local member = ARGV[1]
if redis.call('SISMEMBER', KEYS[2], member) == 1 then
  return 0
end
if redis.call('SCARD', KEYS[2]) >= tonumber(ARGV[3]) then
  return 2
end
local used = tonumber(redis.call('GET', KEYS[1]) or '0')
if used >= tonumber(ARGV[2]) then
  return 1
end
redis.call('INCR', KEYS[1])
redis.call('EXPIRE', KEYS[1], tonumber(ARGV[4]))
redis.call('SADD', KEYS[2], member)
redis.call('EXPIRE', KEYS[2], tonumber(ARGV[4]))
return 0
"""


async def enforce_referral_token_phones_quota(
    redis: Redis, settings: Settings, *, token: str, phone_hmac: str, ip: str
) -> bool:
    """Сколько РАЗНЫХ номеров заявлено с одного токена за сутки (§3 спеки D-132).

    Возвращает True («пиши заявку») или False («ответь как обычно и НЕ пиши»); на исчерпании
    узкого слоя поднимает `RateLimited`.

    Два слоя вместо одного (ревью 2026-09-02, нашли оба гейта независимо). Раньше ключ был
    голым токеном, лимит — 10 номеров, а на исчерпании наружу уходил 429. Токен публичный, так
    что десять фиктивных номеров гасили ЧУЖУЮ ссылку до полуночи UTC, а сам 429 работал
    индикатором «по этой ссылке сегодня уже было десять номеров». Этим же лимитом упиралась и
    честная виральность: ссылку кидают в чат на тридцать человек.

      1. `(токен, /24-подсеть)` — узкий рабочий лимит и единственный, кто отвечает 429. Погасить
         им можно только собственную подсеть: у чужой ссылки на других адресах бюджет свой.
      2. Сам токен — потолок ущерба, заметно выше, и ТИХИЙ. Ответ формы обязан быть одинаковым на
         всех исходах (§3), поэтому исчерпание отдаётся обычным «ок»: наружу это неотличимо от
         сохранённой заявки, и оракула не остаётся.

    У слоя токена множество, а не счётчик, — потому что повторная отправка ТОГО ЖЕ номера
    (ретрай, второй тап, обновление страницы) обязана быть бесплатной: иначе человек, у которого
    ответ потерялся в сети, упрётся в лимит на собственном номере. Повтор гасится по этому
    множеству первым же шагом скрипта, поэтому у слоя пары хватает обычного счётчика — и в нём
    не лежит ничего, что относилось бы к человеку.

    В Valkey ложится псевдоним (hmac), а не номер, и живёт двое суток — тот же класс данных, что и
    в колонке `phone_hmac`, с тем же ключом. Сырого номера здесь нет и быть не может.
    """
    verdict = int(
        await cast(
            "Awaitable[int]",
            redis.eval(
                _PHONES_QUOTA_LUA,
                2,
                _referral_token_ip_key(token, ip),
                _referral_token_phones_key(token),
                phone_hmac,
                str(settings.referral_token_phones_per_day),
                str(settings.referral_token_phones_global_per_day),
                str(2 * 86_400),
            ),
        )
    )
    if verdict == 1:
        raise RateLimited(_seconds_to_utc_midnight())
    return verdict == 0


async def forget_referral_token_phone(redis: Redis, *, token: str, phone_hmac: str) -> None:
    """Вычеркнуть hmac из множества квоты («Это не я», ревью 2026-09-02).

    Инвариант 1 из §1 спеки заявлен абсолютно: отказ УДАЛЯЕТ след, а не помечает его. Строку в
    БД `decline` сносит физически, но тот же hmac оставался лежать в Valkey и ещё двое суток
    позволял восстановить связь «номер ↔ ссылка» — то есть ровно то, против чего человек и
    возразил. Уборка чинит не поведение, а обещание.

    Ключей два — сегодняшний и вчерашний: TTL множества двое суток, поэтому за пределами этой
    пары члена не существует, а заявка могла быть оставлена вчера.
    """
    day = int(time.time() // 86_400)
    pipe = redis.pipeline(transaction=False)
    pipe.srem(_referral_token_phones_key(token, day), phone_hmac)
    pipe.srem(_referral_token_phones_key(token, day - 1), phone_hmac)
    await pipe.execute()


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


# --- Промокоды на баллы (D-151) ---------------------------------------------------------------
# Три слоя: окна попыток (человек час/сутки + подсеть час), счётчик НЕУДАЧ за сутки и блок
# погашения после порога. Окна считают ВСЕ попытки, включая успешные: это тормоз перебора, а у
# честного человека попыток единицы. Неудача — любой содержательный отказ (единый 400): считать
# «только неверные коды» значило бы отдать оракул «этот код существует, но уже погашен».
# Все ключи под `rl:promo:*` — тестовая уборка `rl:*` их покрывает, а сам код в ключи не попадает.


class PromoAttemptsExceeded(RateLimited):
    def __init__(self, retry_after: int):
        super().__init__(retry_after)
        self.message = "Слишком много попыток. Попробуй позже."


def _promo_fail_key(user_id: int) -> str:
    return f"rl:promo:fail:{user_id}"


def _promo_block_key(user_id: int) -> str:
    return f"rl:promo:block:{user_id}"


async def enforce_promo_attempt(redis: Redis, settings: Settings, *, user_id: int, ip: str) -> None:
    """Блок после серии неудач → окна попыток.

    Security 24.09 (M-1): общий `enforce` сначала считает, потом записывает, и параллельная пачка
    запросов проходила вся (50 из 50 при лимите 5). Здесь окна — фиксированные счётчики, и
    увеличение со сроком жизни идёт ОДНОЙ транзакцией Valkey (MULTI): решение принимается по уже
    увеличенному значению, поэтому пачка из N запросов пропускает ровно `limit`. Отклонённая
    попытка бюджет тратит — для промокода это осознанно: перебирающему не положено «бесплатных»
    попыток.
    """
    ttl = await redis.ttl(_promo_block_key(user_id))
    if ttl and ttl > 0:
        raise PromoAttemptsExceeded(int(ttl))
    windows = [
        (f"rl:promo:user:h:{user_id}", settings.promo_attempts_user_per_hour, 3600),
        (f"rl:promo:user:d:{user_id}", settings.promo_attempts_user_per_day, 86_400),
        (f"rl:promo:net:h:{ip_bucket(ip)}", settings.promo_attempts_subnet_per_hour, 3600),
    ]
    pipe = redis.pipeline(transaction=True)
    for key, _limit, window in windows:
        pipe.incr(key)
        pipe.expire(key, window, nx=True)
        pipe.ttl(key)
    res = await pipe.execute()
    retry_after = 0
    for i, (_key, limit, window) in enumerate(windows):
        count, _, key_ttl = res[3 * i], res[3 * i + 1], res[3 * i + 2]
        if int(count) > limit:
            retry_after = max(retry_after, int(key_ttl) if key_ttl and key_ttl > 0 else window)
    if retry_after:
        raise PromoAttemptsExceeded(retry_after)


async def record_promo_failure(redis: Redis, settings: Settings, *, user_id: int) -> None:
    """+1 к суточному счётчику неудач; на пороге — блок погашения на `promo_fail_block_hours`.

    Окно счётчика — сутки от ПЕРВОЙ неудачи (TTL ставится только при создании ключа), а не
    скользящее: для порога «10 за сутки» этого достаточно и не требует Lua.
    """
    key = _promo_fail_key(user_id)
    pipe = redis.pipeline(transaction=True)
    pipe.incr(key)
    pipe.expire(key, 86_400, nx=True)
    count, _ = await pipe.execute()
    if int(count) >= settings.promo_fail_block_threshold:
        await redis.set(_promo_block_key(user_id), "1", ex=settings.promo_fail_block_hours * 3600)
