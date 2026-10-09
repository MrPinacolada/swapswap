"""Мода в образе дня: крон сбора сигналов и сборки трендов (спека tg-autopost §17.3, D-181).

Раз в час каждый день, минута :39 (из свободного ряда, см. `workers/autopost.py`). Новая неделя
начинается в понедельник 00:39 МСК; Wordstat добирает словарь × 4 региона за ~9 часов квоты
(100 в час), DataForSEO — за 2–3 часа. Собранная неделя — тик без запросов и без пересборки.
Выключен `FASHION_TRENDS_ENABLED` — тик только ставит источникам статус `disabled`.

Два тика одновременно не идут: Valkey-лок на час (задача, перевалившая за час, не встретится со
следующей).
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from typing import Any

from app.core.config import get_settings
from app.core.db import SessionFactory
from app.core.redis import redis
from app.services.fashion import collect

_log = logging.getLogger("swap.fashion.worker")

LOCK_KEY = "fashion:tick:lock"
LOCK_TTL_SEC = 55 * 60
#: Таймаут задачи ARQ: бюджет тика плюс запас на сборку.
JOB_TIMEOUT_SEC = collect.TICK_BUDGET_SEC + 10 * 60


async def fashion_trends_tick(ctx: dict[Any, Any], *_a: Any, **_k: Any) -> dict[str, str] | str:
    s = get_settings()
    if not await redis.set(LOCK_KEY, "1", nx=True, ex=LOCK_TTL_SEC):
        return "locked"
    try:
        result = await collect.tick(SessionFactory, s, now=datetime.now(UTC))
    finally:
        await redis.delete(LOCK_KEY)
    _log.info("fashion tick: %s", result)
    return result
