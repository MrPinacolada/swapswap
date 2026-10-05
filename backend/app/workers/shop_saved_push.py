"""Пуши по сохранённому в Shop: «подешевела» и «нет в продаже, нашли похожую» (05.10).

Крон раз в час; каждому, у кого по местному времени сейчас 9 или 10 часов, — не больше одного
пуша в день. Правила и тексты — `services/shop_saved_push.py`.
"""

from __future__ import annotations

from typing import Any

from app.core.db import SessionFactory
from app.core.redis import redis
from app.services import shop_saved_push


async def send_shop_saved_pushes(
    ctx: dict[Any, Any], *_args: Any, **_kwargs: Any
) -> dict[str, int]:
    # Выключателя нет (владелец 05.10): пуши идут всегда, остановить — снять крон. Хранилище из
    # контекста воркера нужно образу: у своих вещей в нём ссылки на фото.
    return await shop_saved_push.run(SessionFactory, redis, storage=ctx.get("storage"))
