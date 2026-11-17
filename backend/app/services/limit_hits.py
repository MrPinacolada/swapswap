"""Серверный факт «упёрлась в лимит» для образа и примерки (SPEC-2, шаг 10; E1).

Нить пишет свой `limit_hit` сама (`stylist/quota.note_limit_hit`). Здесь — образ на фото и
примерка: раз в местные сутки на человека и часть. Отказ откатывает транзакцию запроса, поэтому
событие пишется своей короткой сессией. Valkey или база лежат — событие не пишем: отказ важнее.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from typing import Literal

from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.models.user import User
from app.services import analytics, geo

_log = logging.getLogger("swap.limit_hits")

Part = Literal["look", "tryon"]


def key(part: str, user_id: int, day: str) -> str:
    return f"rl:limit_hit:{part}:{user_id}:{day}"


async def note(
    sm: async_sessionmaker[AsyncSession],
    redis: Redis,
    user: User,
    part: Part,
    plan: str,
    now: datetime | None = None,
) -> None:
    now = now or datetime.now(UTC)
    day = geo.local_day(user.city, now).isoformat()
    try:
        if not await redis.set(key(part, user.id, day), "1", nx=True, ex=172_800):
            return
        async with sm() as s, s.begin():
            analytics.emit(s, "limit_hit", props={"part": part, "plan": plan}, actor=user.id)
    except Exception:  # noqa: BLE001
        _log.warning("limit_hit not written part=%s user=%s", part, user.id, exc_info=True)
