"""Почасовой сброс контекста уходов в магазин (security 05.10, M-1).

В момент ухода роутер только увеличивает счётчик в Valkey (`shop_signal_service.bump_out_context`).
Раз в час этот крон превращает прошедшие часы в строки `shop_out_context`: по одной на сочетание
«откуда нажата кнопка × был ли товар в шкафу × примеряла ли» с числом уходов. Строки на уход нет,
поэтому контекст не склеивается с кликом ни по времени, ни по id.
"""

from __future__ import annotations

import time
from typing import Any

from app.core.db import SessionFactory
from app.core.redis import redis
from app.services import shop_signal_service


async def flush_shop_out_context(
    ctx: dict[Any, Any], *_args: Any, **_kwargs: Any
) -> dict[str, int]:
    """Крон раз в час. Ключи удаляются только после коммита: упавшая база не стирает часы."""
    _ = ctx
    async with SessionFactory() as session, session.begin():
        written, taken = await shop_signal_service.flush_out_context(
            session, redis, now=time.time()
        )
    await shop_signal_service.drop_out_context_keys(redis, taken)
    return {"rows": written}
