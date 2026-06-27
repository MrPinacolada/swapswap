"""swipe_service — the left-swipe «мимо» (permanent skip). Right-swipe is now a
zero-cost Favorite (D-18, see favorite_service); skip stays a separate, points-free
signal that drives feed exclusion."""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError
from app.models.item import Item
from app.models.swipe_left import SwipeLeft


async def skip(session: AsyncSession, *, user_id: int, item_id: int) -> None:
    """Left-swipe «мимо»: permanent skip. Idempotent (unique user+item)."""
    if await session.scalar(select(Item.id).where(Item.id == item_id)) is None:
        raise AppError("not_found", "Вещь не найдена.", 404)
    await session.execute(
        pg_insert(SwipeLeft)
        .values(user_id=user_id, item_id=item_id)
        .on_conflict_do_nothing(constraint="uq_swipe_left_user_item")
    )
