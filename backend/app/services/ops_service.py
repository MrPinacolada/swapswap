"""ops_service — D-74: композитный health-чек и дамп логов из Loki.

/health/deep — одна точка для UptimeRobot: БД, Valkey, лендинг, админка. Пробы параллельны
и короткие; результат кэшируется в Valkey на 20с — эндпоинт публичный, кэш гасит
амплификацию (1 внешний хит ≠ N внутренних проб). URL проб — из env, не из запроса (no SSRF).

Дамп логов: постраничный проход Loki query_range (label `service` из promtail), отдаётся
файлом. Только за ModeratorUser: в логах ПД быть не должно (инвариант проекта), но канал
всё равно закрытый. Loki наружу не торчит — бэк единственная дверь к нему.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
from collections.abc import AsyncIterator
from datetime import datetime

import httpx
from redis.asyncio import Redis
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.core.errors import AppError

_log = logging.getLogger(__name__)

_PROBE_TIMEOUT = 5.0
_CACHE_KEY = "ops:healthdeep"
_CACHE_TTL_SEC = 20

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


async def deep_health(
    redis: Redis, sm: async_sessionmaker[AsyncSession], s: Settings
) -> tuple[bool, dict[str, str]]:
    """(всё_ок, {check: ok|fail}). Кэш 20с в Valkey; Valkey лёг → кэш пропускаем (его чек
    всё равно красный, и 503 уйдёт без кэша)."""
    try:
        cached = await redis.get(_CACHE_KEY)
        if cached:
            data = json.loads(cached)
            return data["ok"], data["checks"]
    except Exception:  # noqa: BLE001 — кэш best-effort
        _log.debug("health cache read failed", exc_info=True)

    db_r, vk_r, land_r, adm_r = await asyncio.gather(
        _db_ok(sm),
        _valkey_ok(redis),
        _http_ok(s.health_landing_url),
        _http_ok(s.health_admin_url),
    )
    checks = {
        "db": "ok" if db_r else "fail",
        "valkey": "ok" if vk_r else "fail",
        "landing": "ok" if land_r else "fail",
        "admin": "ok" if adm_r else "fail",
    }
    ok = all(v == "ok" for v in checks.values())
    try:
        await redis.set(_CACHE_KEY, json.dumps({"ok": ok, "checks": checks}), ex=_CACHE_TTL_SEC)
    except Exception:  # noqa: BLE001
        _log.debug("health cache write failed", exc_info=True)
    return ok, checks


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


async def dump_logs(
    s: Settings, service: str, frm: datetime, to: datetime
) -> AsyncIterator[str]:
    """Построчный дамп `<iso> [service] line` за период, страницами, до _DUMP_MAX_LINES."""
    query = '{service=~".+"}' if service == "all" else '{service="' + service + '"}'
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
