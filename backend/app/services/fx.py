"""Курс доллара к рублю для отчёта о себестоимости (D-136).

ЗАЧЕМ ОТДЕЛЬНЫЙ МОДУЛЬ. Две наши платные внешние услуги — Anthropic и fashn — прайсятся в
долларах, а отчёт владелец читает в рублях. Значит между «$0.075 за кредит» и строкой «потратили
на этого человека 42 ₽» стоит курс, и он обязан быть виден: в деньгах цифра без происхождения
хуже отсутствия цифры.

ПОЧЕМУ НЕ ЦБ РФ. Владелец 2026-09-07: «там врут». Формально курс ЦБ верен, но купить по нему
доллар нельзя, а платим мы по рыночному, обычно выше. Отсюда рыночный источник плюс две ручки —
`fx_usd_rub_markup_pct` (насколько покупка дороже котировки) и `fx_usd_rub_override` (поставить
своё число и не спорить). Override выигрывает у всего и в сеть не ходит вовсе.

НАДЁЖНОСТЬ. Источник бесплатный и без ключа, то есть без обязательств: он может лечь или начать
отдавать мусор. Поэтому три ступени — свежий кэш, `stale:`-кэш (живёт вдвое дольше, приём из
`weather.py`), константа из конфига. Отчёт о деньгах не имеет права падать из-за курса, но обязан
честно сказать, что показывает несвежее: у результата есть `source`, и страница его печатает.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from datetime import UTC, datetime

import httpx
from redis.asyncio import Redis

from app.core.config import Settings

_log = logging.getLogger("swap.fx")

_KEY = "fx:usd_rub"

#: Санитарный коридор. Источник без ключа и без SLA может отдать 0, null или единицу (курс к
#: самому себе) — и тогда рублёвый отчёт молча уедет в тысячи раз. Диапазон нарочно широкий: он
#: ловит мусор, а не «неправильный по чьему-то мнению курс».
_MIN_RATE = 10.0
_MAX_RATE = 1000.0


@dataclass(frozen=True)
class FxRate:
    """Курс и его происхождение — второе не менее важно, чем первое."""

    rate: float
    #: "override" | "market" | "cache" | "stale" | "fallback" — что именно сработало.
    source: str
    #: Когда котировка обновлена у источника (или когда мы её взяли). None у override/fallback.
    at: datetime | None
    #: Надбавка, УЖЕ учтённая в `rate`. Печатается рядом, чтобы курс сходился с котировкой.
    markup_pct: float


def _apply_markup(rate: float, s: Settings) -> float:
    return rate * (1.0 + s.fx_usd_rub_markup_pct / 100.0)


def _parse(payload: dict[str, object]) -> tuple[float, datetime | None] | None:
    """open.er-api.com: {"result":"success","time_last_update_unix":N,"rates":{"RUB":x,…}}."""
    if payload.get("result") not in (None, "success"):
        return None
    rates = payload.get("rates")
    if not isinstance(rates, dict):
        return None
    raw = rates.get("RUB")
    if not isinstance(raw, int | float):
        return None
    rate = float(raw)
    if not _MIN_RATE <= rate <= _MAX_RATE:
        return None
    ts = payload.get("time_last_update_unix")
    at = datetime.fromtimestamp(float(ts), UTC) if isinstance(ts, int | float) else None
    return rate, at


async def usd_rub(redis: Redis, s: Settings) -> FxRate:
    """Курс с надбавкой. Никогда не бросает — отчёт о деньгах важнее свежести котировки."""
    if s.fx_usd_rub_override > 0:
        # Ручной курс НЕ трогаем надбавкой: человек вписал ровно то число, которое имел в виду.
        return FxRate(rate=s.fx_usd_rub_override, source="override", at=None, markup_pct=0.0)

    cached = await _read(redis, _KEY)
    if cached is not None:
        rate, at = cached
        return FxRate(_apply_markup(rate, s), "cache", at, s.fx_usd_rub_markup_pct)

    fresh = await _fetch(s)
    if fresh is not None:
        rate, at = fresh
        payload = json.dumps({"rate": rate, "at": at.isoformat() if at else None})
        try:
            await redis.set(_KEY, payload, ex=s.fx_cache_ttl_sec)
            await redis.set(f"stale:{_KEY}", payload, ex=s.fx_cache_ttl_sec * 14)
        except Exception:  # noqa: BLE001 — Valkey лёг: курс отдадим, кэш переживём
            _log.warning("fx: не удалось сохранить курс в кэш")
        return FxRate(_apply_markup(rate, s), "market", at, s.fx_usd_rub_markup_pct)

    stale = await _read(redis, f"stale:{_KEY}")
    if stale is not None:
        rate, at = stale
        return FxRate(_apply_markup(rate, s), "stale", at, s.fx_usd_rub_markup_pct)

    _log.warning("fx: источник и кэш недоступны — курс из конфига")
    return FxRate(s.fx_usd_rub_fallback, "fallback", None, 0.0)


async def _read(redis: Redis, key: str) -> tuple[float, datetime | None] | None:
    try:
        raw = await redis.get(key)
    except Exception:  # noqa: BLE001
        return None
    if not raw:
        return None
    try:
        data = json.loads(raw)
        rate = float(data["rate"])
        at = datetime.fromisoformat(data["at"]) if data.get("at") else None
    except Exception:  # noqa: BLE001 — мусор в кэше не должен ронять отчёт
        return None
    if not _MIN_RATE <= rate <= _MAX_RATE:
        return None
    return rate, at


async def _fetch(s: Settings) -> tuple[float, datetime | None] | None:
    """Прямой запрос, БЕЗ egress-прокси: котировка — не ПД и не заблокированный хост, гнать её
    через казахстанский туннель незачем. Недоступность — не ошибка, а ступень вниз по лестнице."""
    try:
        async with httpx.AsyncClient(timeout=s.fx_timeout_sec) as client:
            resp = await client.get(s.fx_usd_rub_url)
            resp.raise_for_status()
            payload = resp.json()
    except Exception as exc:  # noqa: BLE001
        _log.warning("fx: источник курса недоступен: %s", type(exc).__name__)
        return None
    if not isinstance(payload, dict):
        return None
    return _parse(payload)
