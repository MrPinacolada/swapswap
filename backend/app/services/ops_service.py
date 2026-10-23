"""ops_service — D-74: композитный health-чек и дамп логов из Loki.

/health/deep — одна точка для UptimeRobot: БД, Valkey, лендинг, админка, AI-контур,
доставка апдейтов Telegram-боту (getWebhookInfo — единственный способ узнать, что бот
не оглох). Пробы параллельны
и короткие; результат кэшируется в Valkey на 20с — эндпоинт публичный, кэш гасит
амплификацию (1 внешний хит ≠ N внутренних проб). URL проб — из env, не из запроса (no SSRF).

Дамп логов: постраничный проход Loki query_range (label `service` из promtail), отдаётся
файлом. Только за ModeratorUser: в логах ПД быть не должно (инвариант проекта), но канал
всё равно закрытый. Loki наружу не торчит — бэк единственная дверь к нему.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import re
import time
from collections.abc import AsyncIterator, Awaitable
from datetime import datetime

import httpx
from redis.asyncio import Redis
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.core.egress import foreign_client, push_client, telegram_client
from app.core.errors import AppError
from app.core.redis import WORKER_BEAT_KEY as _WORKER_BEAT_KEY
from app.services import billing_service, push, tg_bot_service
from app.services.moderation import CANARY_MODEL, anthropic_base

_log = logging.getLogger(__name__)

_PROBE_TIMEOUT = 5.0
_CACHE_KEY = "ops:healthdeep"
_CACHE_TTL_SEC = 20
# AI-пробы кэшируются ОТДЕЛЬНО и надолго: они ходят наружу через KZ-туннель и жгут токены,
# а эндпоинт публичный — короткий кэш превратил бы его в усилитель расхода. 300с = интервал
# бесплатного UptimeRobot, т.е. на каждый реальный опрос приходится ровно одна проба.
_AI_CACHE_KEY = "ops:aihealth"
_AI_CACHE_TTL_SEC = 300
# ...но у ПЛАТНОЙ пробы свой кэш и свой час. Дамп логов за 10 часов (2026-08-20, 09:23-19:23
# UTC) показал: 116 опросов монитора → 116 строк «health ai:» → 116 оплаченных POST
# /v1/messages. Из 140 вызовов Anthropic за день 116 сделал UptimeRobot и только 24 — живые
# люди через /vision/detect. Кэш выше не попадал НИ РАЗУ: UptimeRobot ходит раз в ~309с, а
# TTL — 300с, и каждый опрос честно промахивался.
# Час — не «побольше на всякий случай», а разная скорость отказа. Канарейка ловит отзыв ключа
# и исчерпание кредитов: это события масштаба дней, час задержки ничего не меняет. Туннель
# (`egress`) и остаток fashn остаются на 300с — туннель падает внезапно и ломает модерацию
# прямо сейчас, его надо видеть за пять минут. НЕ сводить эти TTL обратно к одному числу.
_NEURO_CACHE_KEY = "ops:aihealth:neuro"
_NEURO_CACHE_TTL_SEC = 3600
# Single-flight (security review 2026-08-19, H-2): без лока КАЖДЫЙ запрос, попавший в холодное
# AI-окно (первые секунды после рестарта, либо все 30с _AI_FAIL_CACHE_TTL_SEC после сбоя), сам
# запускал полный раунд проб — включая ПЛАТНЫЙ Anthropic-канареечный вызов. N параллельных
# запросов = N оплаченных вызовов, а не один. Держим TTL с запасом над `_AI_PROBE_TIMEOUT`, чтобы
# лок не истёк раньше, чем победитель дописал кэш.
_AI_LOCK_KEY = "ops:aihealth:lock"
_AI_LOCK_TTL_SEC = 30
_AI_LOCK_WAIT_SEC = 16.0
_AI_LOCK_POLL_SEC = 0.5
# А вот УПАВШУЮ пробу держать 300с нельзя: мы теряем и реальную длительность обрыва, и момент
# восстановления — монитор красный ровно 5 минут, даже если KZ-бокс ожил через секунду (owner
# диагностировал по этому сигналу «падает на 5 минут», хотя это был артефакт кэша).
_AI_FAIL_CACHE_TTL_SEC = 30
# Заграничные пробы идут через KZ-туннель к зарубежным API — 5с (пол для локальной инфры) для
# них слишком туго: медленный ответ Anthropic давал ложную тревогу (инцидент 29.07, 14:04).
_AI_PROBE_TIMEOUT = 15.0

# ОДИНОЧНЫЙ сетевой обрыв до чужого хоста больше не будит монитор.
#
# За неделю 02–09.08 `/health/deep` отдал 59 пятьсот-третьих — и ни один не означал, что SWAP
# лежит: 28 таймаутов до api.telegram.org, один ConnectError туда же и один ReadTimeout до
# fashn. Четыре ложные тревоги в сутки — это не «монитор строгий», это монитор, которому
# перестают верить, и тогда настоящую аварию читают как очередной шум.
#
# Мягкий ТОЛЬКО статус `unreachable` и только у заграничных проб: он означает ровно «не
# дозвонились», а такое из РФ-хоста случается само по себе. Все остальные статусы краснеют
# мгновенно, как и раньше, — `auth` (токен отозван), `not_set`/`mismatch`/`no_callbacks`
# (вебхук настроен неверно, бот молча глухой), `errors`/`backlog`, `low`/`no_credits` (деньги
# кончаются), `stuck:N` (платежи висят), `fail` у своей инфраструктуры. Это поломки на нашей
# стороне: сами они не рассосутся, ждать их бессмысленно.
_SOFT_CHECKS = frozenset({"tg_bot", "neuro", "tryon", "push_fcm", "push_apns"})
_SOFT_STATUS = "unreachable"
# 15 минут = три интервала бесплатного UptimeRobot. Все 30 инцидентов недели были одиночными
# (проба падала и следующая же проходила), так что грейс срезал бы их полностью и при этом
# разбудил бы на настоящем обрыве с задержкой максимум в три опроса.
_FLAP_GRACE_SEC = 900
# Момент первого обрыва живёт в Valkey, а не в памяти процесса: иначе рестарт (а их было 10 за
# неделю) обнулял бы отсчёт и удержание никогда не дозревало до тревоги.
_FLAP_KEY = "ops:flap:{check}"
_FLAP_TTL_SEC = 86_400

# Пульс воркера — имя ключа и TTL живут в core/redis.py, потому что пишет их другой процесс.

# Имя сервиса для фильтра: под Coolify имена контейнеров произвольные (coolify.name), поэтому
# вместо fixed-allowlist — строгая валидация символов (инъекция в LogQL невозможна: ввод идёт
# в exact-match строку без метасимволов). `all` = все стримы.
_SERVICE_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9_.-]{0,63}$")

_DUMP_PAGE_LIMIT = 5000  # серверный максимум Loki на страницу
_DUMP_MAX_LINES = 100_000  # жёсткий кап дампа — дальше пусть сужают период


async def _http_ok(url: str) -> bool:
    """GET без редиректов; живым считаем любой ответ < 500 (у лендинга/админки SPA-роутинг)."""
    try:
        async with httpx.AsyncClient(timeout=_PROBE_TIMEOUT, follow_redirects=True) as client:
            resp = await client.get(url)
        return resp.status_code < 500
    except httpx.HTTPError:
        return False


async def _db_ok(sm: async_sessionmaker[AsyncSession]) -> bool:
    try:
        async with sm() as s:
            await s.execute(text("SELECT 1"))
        return True
    except Exception:  # noqa: BLE001 — любой сбой БД = красный чек, детали в логе
        _log.exception("health: db probe failed")
        return False


async def _valkey_ok(redis: Redis) -> bool:
    try:
        return bool(await redis.ping())
    except Exception:  # noqa: BLE001
        _log.exception("health: valkey probe failed")
        return False


# ── AI-контур: KZ-туннель + оба провайдера (D-05/D-37) ───────────────────────────────────────
# Без него молча умирает ПОЛОВИНА продукта: новые вещи навсегда виснут в PENDING (нет вердикта
# модерации → не попадают в ленту), примерки и образы падают. Снаружи приложение при этом
# выглядит живым — поэтому чек здесь, в общей ручке монитора.


async def _egress_ok(s: Settings) -> str:
    """KZ CONNECT-прокси. Пробуем сам туннель — GET на api.anthropic.com БЕЗ ключа: любой
    HTTP-ответ означает, что байты прошли насквозь (что именно ответил хост — неважно).
    Прокси не настроен (dev / провайдер достижим напрямую) → фичи нет, чек пропускаем."""
    if not s.egress_proxy_url:
        return "skip"
    try:
        async with foreign_client(_AI_PROBE_TIMEOUT) as client:
            await client.get("https://api.anthropic.com/")
    except httpx.HTTPError as e:
        _log.warning("health: egress probe failed: %s", type(e).__name__)
        return "fail"
    return "ok"


async def _neuro_ok(s: Settings) -> str:
    """Anthropic: канарейка в 1 токен. Остаток кредитов по обычному ключу Anthropic НЕ отдаёт
    (admin-эндпоинты требуют sk-ant-admin — проверено 2026-07-29, отвечают 401), поэтому меряем
    не баланс, а работоспособность: ключ жив, кредиты не кончились, туннель проходит.
    `no_credits` — тот самый 400 «credit balance is too low»."""
    if s.neuro_provider != "anthropic" or not s.neuro_api_key:
        return "skip"
    try:
        async with foreign_client(_AI_PROBE_TIMEOUT) as client:
            resp = await client.post(
                f"{anthropic_base(s).rstrip('/')}/v1/messages",
                headers={
                    "x-api-key": s.neuro_api_key,
                    "anthropic-version": "2023-06-01",
                    "content-type": "application/json",
                },
                json={
                    "model": CANARY_MODEL,
                    "max_tokens": 1,
                    "messages": [{"role": "user", "content": "."}],
                },
            )
    except httpx.HTTPError as e:
        _log.warning("health: neuro probe failed: %s", type(e).__name__)
        return "unreachable"
    if resp.status_code == 200:
        return "ok"
    if resp.status_code == 429:
        return "ok"  # рейт-лимит: ключ жив и кредиты есть — это не поломка контура
    if "credit balance is too low" in resp.text.lower():
        return "no_credits"
    if resp.status_code in (401, 403):
        return "auth"
    _log.warning("health: neuro probe http %s", resp.status_code)
    return "fail"


async def _neuro_cached(redis: Redis, s: Settings) -> str:
    """`_neuro_ok` со своим часовым кэшем — см. _NEURO_CACHE_TTL_SEC.

    Живёт ВНУТРИ общего single-flight-лока `_ai_health`, поэтому отдельный лок не нужен:
    защита от N параллельных оплаченных вызовов (H-2) остаётся ровно та же.

    Долго кэшируем ТОЛЬКО "ok". Любой отказ — на общие 30с (_AI_FAIL_CACHE_TTL_SEC): иначе
    один сетевой чих залипал бы на час и монитор врал бы «neuro лежит» после того, как всё
    давно поднялось (тот же артефакт кэша, который однажды уже прочитали как «падает на пять
    минут»). "skip" не кэшируем вовсе — он считается без единого сетевого вызова.

    В логе попадание в кэш видно как neuro=ok(0ms): реальная проба через KZ-туннель за ноль
    миллисекунд не отвечает.
    """
    try:
        cached = await redis.get(_NEURO_CACHE_KEY)
        if cached:
            return str(cached)
    except Exception:  # noqa: BLE001 — кэш best-effort, лучше лишняя проба, чем 500
        _log.debug("neuro health cache read failed", exc_info=True)

    status = await _neuro_ok(s)
    if status != "skip":
        try:
            await redis.set(
                _NEURO_CACHE_KEY,
                status,
                ex=_NEURO_CACHE_TTL_SEC if status == "ok" else _AI_FAIL_CACHE_TTL_SEC,
            )
        except Exception:  # noqa: BLE001
            _log.debug("neuro health cache write failed", exc_info=True)
    return status


async def _fashn_credits(s: Settings) -> tuple[str, int | None]:
    """fashn.ai отдаёт РЕАЛЬНЫЙ остаток: GET /v1/credits → {"credits":{"total":N,…}}.
    `low` (ниже health_fashn_min_credits) — предупреждение с запасом хода: примерки ещё
    работают, но пора пополнять. Кредит ≠ примерка: tryon-max/balanced съедает 2 за вызов,
    образ — до 3 вызовов (до 6 кредитов)."""
    if s.tryon_provider != "fashn" or not s.tryon_api_key:
        return "skip", None
    try:
        async with foreign_client(_AI_PROBE_TIMEOUT) as client:
            resp = await client.get(
                f"{s.tryon_endpoint.rstrip('/')}/v1/credits",
                headers={"Authorization": f"Bearer {s.tryon_api_key}"},
            )
    except httpx.HTTPError as e:
        _log.warning("health: fashn probe failed: %s", type(e).__name__)
        return "unreachable", None
    if resp.status_code in (401, 403):
        return "auth", None
    if resp.status_code != 200:
        _log.warning("health: fashn probe http %s", resp.status_code)
        return "fail", None
    try:
        raw_total = (resp.json().get("credits") or {}).get("total")
        if raw_total is None:
            raise ValueError("no total")
        total = int(raw_total)
    except (AttributeError, TypeError, ValueError):
        _log.warning("health: fashn credits response shape changed")
        return "fail", None
    return ("ok" if total >= s.health_fashn_min_credits else "low"), total


# ── Telegram-бот: доставку событий обеспечивает ВЕБХУК, а его никто не регистрирует за нас ────
# Бот — единственный канал уведомлений в альфе (D-10: пуши отложены), и ломается он ТИХО:
# setWebhook живёт вне кода (регистрируется руками один раз), после смены домена/секрета или
# случайного deleteWebhook апдейты просто перестают приходить — ни ошибки, ни лога, потому что
# запросов к нам больше нет. Поэтому проверяем со стороны Telegram: getWebhookInfo.
_TG_PROBE_TIMEOUT = 8.0
_TG_ERR_FRESH_SEC = 900  # ошибка доставки моложе 15 мин = живая проблема, а не след прошлого
_TG_BACKLOG_MAX = 20  # копящаяся очередь = вебхук отвечает, но обработчик падает


async def _tg_bot_ok(s: Settings) -> str:
    """Статус доставки апдейтов боту. НИКОГДА не логируем url из ответа: в нём наш
    tg_webhook_path_secret."""
    if not tg_bot_service.bot_enabled(s):
        return "skip"  # kill-switch: пустой токен = бота нет, монитор не будим
    try:
        # Тем же клиентом, что и настоящие отправки: проба, ходящая другим маршрутом, мерит
        # не тот путь и врёт ровно тогда, когда важнее всего не врать.
        async with telegram_client(_TG_PROBE_TIMEOUT) as client:
            resp = await client.get(f"https://api.telegram.org/bot{s.tg_bot_token}/getWebhookInfo")
    except httpx.HTTPError as e:
        _log.warning("health: tg probe failed: %s", type(e).__name__)
        return "unreachable"
    if resp.status_code in (401, 403, 404):
        return "auth"  # токен отозван/подменён в BotFather
    if resp.status_code != 200:
        _log.warning("health: tg probe http %s", resp.status_code)
        return "fail"
    info = (resp.json() or {}).get("result") or {}
    url = info.get("url") or ""
    if not url:
        return "not_set"  # вебхук не зарегистрирован — бот молчит на любые команды
    if s.tg_webhook_path_secret not in url:
        return "mismatch"  # зарегистрирован ЧУЖОЙ url (старый домен/старый секрет)
    # Вся касса бота — inline-кнопки (`buy:*` → callback_query, см. tg_bot_service._route).
    # Если setWebhook зарегистрировали с allowed_updates=["message"], команды доходят, а кнопки
    # МОЛЧАТ: Telegram просто не присылает callback_query. Ровно это и было в проде 30.07.
    # Поле отсутствует → дефолтный набор Telegram, а он callback_query включает.
    allowed = info.get("allowed_updates")
    if isinstance(allowed, list) and "callback_query" not in allowed:
        return "no_callbacks"
    pending = int(info.get("pending_update_count") or 0)
    last_err = int(info.get("last_error_date") or 0)
    if last_err and (time.time() - last_err) < _TG_ERR_FRESH_SEC:
        # message от Telegram («Wrong response from the webhook: 500») — без url, безопасно
        _log.warning("health: tg webhook errors: %.120s", info.get("last_error_message") or "?")
        return "errors"
    if pending > _TG_BACKLOG_MAX:
        _log.warning("health: tg webhook backlog %s", pending)
        return "backlog"
    return "ok"


async def _timed[T](aw: Awaitable[T]) -> tuple[T, int]:
    """Результат пробы + сколько она заняла в миллисекундах."""
    started = time.monotonic()
    res = await aw
    return res, int((time.monotonic() - started) * 1000)


async def _ai_health(redis: Redis, s: Settings) -> tuple[dict[str, str], dict[str, int]]:
    """({check: status}, {balance: value}) со своим длинным кэшем — см. _AI_CACHE_TTL_SEC."""
    try:
        cached = await redis.get(_AI_CACHE_KEY)
        if cached:
            data = json.loads(cached)
            return data["checks"], data["balances"]
    except Exception:  # noqa: BLE001 — кэш best-effort
        _log.debug("ai health cache read failed", exc_info=True)

    # Single-flight: кэш холодный, проба стоит денег — пусть бежит только ОДИН вызывающий.
    # Redis недоступен → set() падает как обычно (см. except ниже) и мы честно пробуем сами:
    # деградация Valkey не должна означать «AI-контур больше не проверяем».
    try:
        got_lock = await redis.set(_AI_LOCK_KEY, "1", ex=_AI_LOCK_TTL_SEC, nx=True)
    except Exception:  # noqa: BLE001
        got_lock = True
    if not got_lock:
        waited = 0.0
        while waited < _AI_LOCK_WAIT_SEC:
            await asyncio.sleep(_AI_LOCK_POLL_SEC)
            waited += _AI_LOCK_POLL_SEC
            try:
                cached = await redis.get(_AI_CACHE_KEY)
            except Exception:  # noqa: BLE001
                break
            if cached:
                data = json.loads(cached)
                return data["checks"], data["balances"]
        # Победитель не дописал кэш за отведённое время (сам завис на _AI_PROBE_TIMEOUT) —
        # отдаём "unknown", а не запускаем ВТОРОЙ платный раунд поверх зависшего первого.
        return {"egress": "unknown", "neuro": "unknown", "tryon": "unknown"}, {}

    try:
        (
            (egress_r, egress_ms),
            (neuro_r, neuro_ms),
            ((fashn_r, fashn_total), fashn_ms),
        ) = await asyncio.gather(
            _timed(_egress_ok(s)), _timed(_neuro_cached(redis, s)), _timed(_fashn_credits(s))
        )
        checks = {"egress": egress_r, "neuro": neuro_r, "tryon": fashn_r}
        balances = {} if fashn_total is None else {"fashn_credits": fashn_total}
        ok = _all_ok(checks)
        # Латентность в лог ВСЕГДА: она отличает «мгновенный отказ» (порт не слушает, squid лежит)
        # от «ушло в тишину» (таймаут — сеть или зависший бокс), а на здоровых прогонах даёт
        # историю деградации перед обрывом. Одна строка на прогон пробы — при 300с кэша это
        # ~288/сутки.
        _log.log(
            logging.INFO if ok else logging.WARNING,
            "health ai: egress=%s(%dms) neuro=%s(%dms) tryon=%s(%dms)",
            egress_r,
            egress_ms,
            neuro_r,
            neuro_ms,
            fashn_r,
            fashn_ms,
        )
        try:
            await redis.set(
                _AI_CACHE_KEY,
                json.dumps({"checks": checks, "balances": balances}),
                ex=_AI_CACHE_TTL_SEC if ok else _AI_FAIL_CACHE_TTL_SEC,
            )
        except Exception:  # noqa: BLE001
            _log.debug("ai health cache write failed", exc_info=True)
        return checks, balances
    finally:
        with contextlib.suppress(Exception):
            await redis.delete(_AI_LOCK_KEY)


def _all_ok(checks: dict[str, str]) -> bool:
    """Зелёным считаем ok и skip. Всё остальное (fail/low/no_credits/auth/unreachable) — 503:
    у владельца ОДИН монитор на бесплатном тарифе, так что «скоро кончится» обязано будить
    заранее, а не молча жить в теле ответа."""
    return all(v in ("ok", "skip") for v in checks.values())


async def _soften(redis: Redis, checks: dict[str, str]) -> dict[str, str]:
    """Вид чеков ДЛЯ ВЕРДИКТА: свежая недоступность чужого хоста ещё не авария (см. _SOFT_*).

    Наружу отдаются исходные `checks` — в теле ответа всегда правда, `unreachable` там виден и
    при коде 200. Меняется только то, что решает 200/503.

    Возврат в `ok` сбрасывает отсчёт. Значит перемежающийся отказ (обрыв → успех → обрыв) в
    тревогу не дозреет — ловим удержание, а не мигание. Осознанный размен: настоящая поломка
    бота приходит не как `unreachable`, а как `auth`/`not_set`/`errors`, и они жёсткие.

    Valkey недоступен → грейс просто не применяется; его собственный чек в этот момент и так
    красный, так что 503 уйдёт по делу.
    """
    verdict = dict(checks)
    now = int(time.time())
    for name, status in checks.items():
        key = _FLAP_KEY.format(check=name)
        try:
            if name not in _SOFT_CHECKS or status != _SOFT_STATUS:
                if status in ("ok", "skip"):
                    await redis.delete(key)
                continue
            first = await redis.get(key)
            if first is None:
                await redis.set(key, now, ex=_FLAP_TTL_SEC)
                first_ts = now
            else:
                first_ts = int(first)
            held = now - first_ts
            if held < _FLAP_GRACE_SEC:
                verdict[name] = "ok"
                _log.warning(
                    "health: %s=%s, грейс (%dс из %d)", name, status, held, _FLAP_GRACE_SEC
                )
            else:
                _log.warning("health: %s=%s держится %dс — будим монитор", name, status, held)
        except Exception:  # noqa: BLE001 — отслеживание best-effort, монитор важнее грейса
            _log.debug("health flap tracking failed: %s", name, exc_info=True)
    return verdict


async def _payments_ok(redis: Redis, sm: async_sessionmaker[AsyncSession], s: Settings) -> str:
    """Зависшие платежи — тихая потеря денег, поэтому у неё есть монитор (аудит 2.2).

    PENDING старше 30 минут означает, что вебхук не доехал И крон-сверка тоже не справилась
    (она ходит каждые 5 минут). Оферта п. 2.5 обещает зачисление «не позднее 1 часа» — до этой
    границы монитор успевает разбудить владельца.

    Сверх того проверяем, что сверке вообще есть кем работать. Конфиг API и воркера задаётся
    РАЗДЕЛЬНО (в Coolify это разные ресурсы), и 02–09.08 они разъехались: во всех десяти
    рестартах недели API поднимался с `billing=on`, а воркер — с `billing=off`. Снаружи это
    невидимо и безвредно ровно до первого потерянного вебхука: приём денег живой, а
    единственная страховка от «списали и не начислили» молча выключена. Значение пульса воркера
    (`workers/heartbeat`) как раз и несёт его собственное состояние кассы.
    """
    if not (s.billing_enabled and s.yookassa_shop_id):
        return "skip"  # касса выключена — платежей быть не может
    try:
        stuck = await billing_service.stale_pending_count(sm)
    except Exception:  # noqa: BLE001 — БД уже проверяется своим чеком
        return "fail"
    if stuck:
        # Конкретный ущерб важнее латентного риска: если деньги уже висят, в статусе должно
        # стоять именно это, а не «сверка настроена не так».
        _log.warning("health: зависших платежей (PENDING >30 мин): %s", stuck)
        return f"stuck:{stuck}"
    try:
        unmatched = await billing_service.period_payments_unmatched(sm)
    except Exception:  # noqa: BLE001
        return "fail"
    if unmatched:
        # Волна 6 (6.5): деньги за доступ пришли, а срока нет — нужен возврат или разбор.
        _log.warning("health: платежей за доступ без выданного срока: %s", unmatched)
        return f"access_unmatched:{unmatched}"
    if await _worker_beat(redis) == "off":
        _log.warning("health: касса включена в API, но у воркера billing=off — сверки нет")
        return "no_reconcile"
    # Пульса нет вовсе — про это отдельный чек `worker`, дублировать красный незачем.
    return "ok"


async def _worker_beat(redis: Redis) -> str | None:
    """Последнее значение пульса воркера или None, если он молчит."""
    try:
        beat = await redis.get(_WORKER_BEAT_KEY)
    except Exception:  # noqa: BLE001 — Valkey краснит свой чек
        return None
    return beat.decode() if isinstance(beat, bytes) else beat


async def _worker_ok(redis: Redis, s: Settings) -> str:
    """Жив ли ARQ-воркер. Единственный чек фонового слоя — и появился он дорого.

    09.08 воркер два часа крутился в краш-петле (прод-гард требовал переменную, которой ему не
    выдали): 121 перезапуск, стоят модерация, ранжирование ленты, таймауты сделок и истечение
    заявок. Монитор при этом был зелёным — снаружи API отвечает, а на фоновый слой не смотрел
    никто. Вещи просто копились в PENDING, и узнать об этом можно было только по жалобе.

    Вне прода молчание — норма: локально и в тестах воркера обычно нет вовсе, и красный чек там
    был бы шумом, который приучит игнорировать этот же чек в проде.
    """
    if await _worker_beat(redis) is not None:
        return "ok"
    if s.environment != "production":
        return "skip"
    _log.warning("health: воркер не отмечался — фоновые задачи не идут")
    return "fail"


# ── Пуши: достижимость FCM и APNs с прод-хоста (D-129) ───────────────────────────────────────
# ⚠️ НЕ ИЗМЕРЕНА ни разу. Прямых данных нет ни у кого, а наша собственная улика указывает в
# другую сторону: `api.telegram.org` с РФ-хоста отвечал через раз (28 таймаутов за неделю) и
# уехал в KZ-туннель 27.08. Поэтому пробы — «мягкие» (одиночный обрыв до чужого хоста не будит
# монитор) и ходят ТЕМ ЖЕ клиентом, что боевой трафик: иначе монитор мерил бы не тот маршрут,
# по которому реально идут уведомления, — ровно та ошибка, которую однажды уже сделали с ботом.
#
# Обе пробы намеренно БЕЗ авторизации и без отправки: любой HTTP-ответ означает, что байты
# прошли насквозь. Что именно ответил хост — неважно, доставку это не проверяет и не может.


async def _push_fcm_ok(s: Settings) -> str:
    if s.push_provider != "live" or not push.fcm_configured(s):
        return "skip"
    try:
        async with push_client(_AI_PROBE_TIMEOUT) as client:
            await client.get("https://oauth2.googleapis.com/token")
    except httpx.HTTPError as e:
        _log.warning("health: fcm probe failed: %s", type(e).__name__)
        return "unreachable"
    return "ok"


async def _push_apns_ok(s: Settings) -> str:
    if s.push_provider != "live" or not push.apns_configured(s):
        return "skip"
    host = "api.sandbox.push.apple.com" if s.push_apns_use_sandbox else "api.push.apple.com"
    try:
        # http2=True сознательно: у APNs это единственный поддерживаемый транспорт, и внутри
        # CONNECT-туннеля ALPN-негоциация — как раз то, что не проверено на стенде.
        async with push_client(_AI_PROBE_TIMEOUT, http2=True) as client:
            await client.get(f"https://{host}/")
    except httpx.HTTPError as e:
        _log.warning("health: apns probe failed: %s", type(e).__name__)
        return "unreachable"
    return "ok"


async def deep_health(
    redis: Redis, sm: async_sessionmaker[AsyncSession], s: Settings
) -> tuple[bool, dict[str, str], dict[str, int]]:
    """(всё_ок, {check: статус}, {баланс: значение}). Инфра-пробы кэшируются 20с, AI-контур —
    300с (своя цена, см. _AI_CACHE_TTL_SEC). Valkey лёг → кэш пропускаем (его чек всё равно
    красный, и 503 уйдёт без кэша). `skip` = проба неприменима в этой конфигурации (провайдер
    выключен, прокси не настроен) и НЕ роняет монитор."""
    try:
        cached = await redis.get(_CACHE_KEY)
        if cached:
            data = json.loads(cached)
            ai_checks, balances = await _ai_health(redis, s)
            checks = {**data["checks"], **ai_checks}
            return _all_ok(await _soften(redis, checks)), checks, balances
    except Exception:  # noqa: BLE001 — кэш best-effort
        _log.debug("health cache read failed", exc_info=True)

    db_r, vk_r, land_r, adm_r, tg_r, pay_r, wrk_r, fcm_r, apns_r = await asyncio.gather(
        _db_ok(sm),
        _valkey_ok(redis),
        _http_ok(s.health_landing_url),
        _http_ok(s.health_admin_url),
        _tg_bot_ok(s),
        _payments_ok(redis, sm, s),
        _worker_ok(redis, s),
        _push_fcm_ok(s),
        _push_apns_ok(s),
    )
    checks = {
        "db": "ok" if db_r else "fail",
        "valkey": "ok" if vk_r else "fail",
        "landing": "ok" if land_r else "fail",
        "admin": "ok" if adm_r else "fail",
        "tg_bot": tg_r,
        "payments": pay_r,
        "worker": wrk_r,
        "push_fcm": fcm_r,
        "push_apns": apns_r,
    }
    try:
        await redis.set(_CACHE_KEY, json.dumps({"checks": checks}), ex=_CACHE_TTL_SEC)
    except Exception:  # noqa: BLE001
        _log.debug("health cache write failed", exc_info=True)
    ai_checks, balances = await _ai_health(redis, s)
    checks = {**checks, **ai_checks}
    return _all_ok(await _soften(redis, checks)), checks, balances


class LokiUnavailable(AppError):
    def __init__(self) -> None:
        super().__init__("loki_unavailable", "Loki недоступен. Проверь контейнер loki.", 502)


async def loki_ready(s: Settings) -> None:
    """Дёшево проверяем Loki ДО начала стриминга — иначе 502 не отдать (заголовки уже ушли)."""
    try:
        async with httpx.AsyncClient(timeout=5) as client:
            resp = await client.get(f"{s.loki_url}/ready")
    except httpx.HTTPError as e:
        raise LokiUnavailable() from e
    if resp.status_code != 200:
        raise LokiUnavailable()


async def list_log_services(s: Settings, frm: datetime, to: datetime) -> list[str]:
    """Какие значения метки `service` реально есть в Loki за период.

    Заведено после разбора логов 2026-08-18. Ручка дампа документировала фиксированный набор
    имён (`backend | worker | landing | admin | postgres | valkey`), и на проде из него работало
    ровно одно — `postgres`. Остальное отдавало ПУСТОЙ файл с кодом 200: Coolify пишет в метку
    ID контейнера (`dfk3s7x1t86ed3xdc0x4p8fi`), а не имя сервиса, и совпасть с ожидаемым именем
    оно не может в принципе. Молчаливый пустой ответ — худший вид поломки: выглядит как «логов
    нет», а не как «спросили не то».

    Поэтому имена больше не угадываем, а спрашиваем у Loki.
    """
    try:
        async with httpx.AsyncClient(timeout=15) as client:
            resp = await client.get(
                f"{s.loki_url}/loki/api/v1/label/service/values",
                params={
                    "start": str(int(frm.timestamp() * 1_000_000_000)),
                    "end": str(int(to.timestamp() * 1_000_000_000)),
                },
            )
    except httpx.HTTPError as e:
        _log.warning("loki labels failed: %s", type(e).__name__)
        raise LokiUnavailable() from e
    if resp.status_code != 200:
        _log.warning("loki labels http %s", resp.status_code)
        raise LokiUnavailable()
    return sorted(resp.json().get("data") or [])


async def _loki_page(
    s: Settings, query: str, start_ns: int, end_ns: int
) -> list[tuple[int, str, str]]:
    """Одна страница query_range → [(ts_ns, service, line)], отсортированная по времени."""
    try:
        async with httpx.AsyncClient(timeout=30) as client:
            resp = await client.get(
                f"{s.loki_url}/loki/api/v1/query_range",
                params={
                    "query": query,
                    "start": str(start_ns),
                    "end": str(end_ns),
                    "limit": str(_DUMP_PAGE_LIMIT),
                    "direction": "forward",
                },
            )
    except httpx.HTTPError as e:
        _log.warning("loki query failed: %s", type(e).__name__)
        raise LokiUnavailable() from e
    if resp.status_code != 200:
        _log.warning("loki query http %s", resp.status_code)
        raise LokiUnavailable()
    rows: list[tuple[int, str, str]] = []
    for stream in resp.json().get("data", {}).get("result", []):
        svc = stream.get("stream", {}).get("service", "?")
        for ts, line in stream.get("values", []):
            rows.append((int(ts), svc, line))
    rows.sort(key=lambda r: r[0])
    return rows


async def dump_logs(s: Settings, service: str, frm: datetime, to: datetime) -> AsyncIterator[str]:
    """Построчный дамп `<iso> [service] line` за период, страницами, до _DUMP_MAX_LINES."""
    # Подстрока, а не строгое равенство. На проде метка — ID контейнера, и требовать его целиком
    # значит заставлять человека копировать хеш из другой ручки без единой опечатки. Точное имя
    # (`postgres`) под этот же шаблон подходит, так что прежние вызовы не ломаются.
    query = '{service=~".+"}' if service == "all" else '{service=~".*' + re.escape(service) + '.*"}'
    start_ns = int(frm.timestamp() * 1_000_000_000)
    end_ns = int(to.timestamp() * 1_000_000_000)
    emitted = 0
    while start_ns < end_ns and emitted < _DUMP_MAX_LINES:
        rows = await _loki_page(s, query, start_ns, end_ns)
        if not rows:
            break
        for ts, svc, line in rows:
            iso = datetime.fromtimestamp(ts / 1_000_000_000).isoformat(timespec="milliseconds")
            yield f"{iso} [{svc}] {line}" + ("" if line.endswith("\n") else "\n")
            emitted += 1
            if emitted >= _DUMP_MAX_LINES:
                yield f"... обрезано на {_DUMP_MAX_LINES} строк — сузь период или сервис\n"
                break
        start_ns = rows[-1][0] + 1  # следующая страница строго после последней строки
        if len(rows) < _DUMP_PAGE_LIMIT:
            break


def parse_dump_params(
    service: str, frm: str | None, to: str | None
) -> tuple[str, datetime, datetime]:
    """Валидация параметров дампа (строгий чарсет имени сервиса + ISO-время)."""
    if service != "all" and not _SERVICE_RE.match(service):
        raise AppError(
            "bad_service", "service — «all» или имя сервиса (латиница/цифры/-_., до 64)", 400
        )
    from datetime import UTC, timedelta

    now = datetime.now(UTC)
    try:
        to_dt = datetime.fromisoformat(to) if to else now
        frm_dt = datetime.fromisoformat(frm) if frm else to_dt - timedelta(hours=1)
    except ValueError as e:
        raise AppError(
            "bad_time", "from/to — ISO-8601, напр. 2026-07-27T12:00:00+03:00", 400
        ) from e
    if frm_dt >= to_dt:
        raise AppError("bad_time", "from должен быть раньше to", 400)
    return service, frm_dt, to_dt
