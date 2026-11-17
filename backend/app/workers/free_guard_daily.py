"""Стоп-правило бесплатных (SPEC-2, шаг 8; F4): раз в сутки — вчерашний расход fashn на
бесплатного активного. Выше порога — одно служебное сообщение владельцу; выключает он сам
(`FREE_FASHN_ENABLED=false`): возврат людей против денег решает человек, а не крон.
Автоматически стоит только суточный предохранитель (`services/free_guard`). Без ПД: только суммы."""

from __future__ import annotations

import contextlib
import logging
from datetime import UTC, datetime, timedelta
from typing import Any

from app.core.config import get_settings
from app.core.db import SessionFactory
from app.core.redis import redis
from app.services import free_guard, fx, tg_bot_service

_log = logging.getLogger(__name__)


async def free_spend_daily(ctx: dict[Any, Any], *_args: Any, **_kwargs: Any) -> int:
    del ctx
    s = get_settings()
    day = free_guard.msk_day(datetime.now(UTC)) - timedelta(days=1)
    rate = await fx.usd_rub(redis, s)
    async with SessionFactory() as session:
        spend = await free_guard.day_spend(session, s, rate.rate, day)
    _log.info(
        "free_guard: %s бесплатные %s ₽ на %s активных (%s кредитов)",
        day,
        spend.rub,
        spend.actives,
        spend.credits,
    )
    message = free_guard.stop_text(spend)
    if message is None:
        return 0
    with contextlib.suppress(Exception):
        await tg_bot_service.notify_ops(s, message)
    return 1
