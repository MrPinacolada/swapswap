"""Apply a moderation result to an Item. PENDING → ACTIVE (condition + price snapshot,
D-02) or REJECTED (reason). Idempotent — acts only on a PENDING item, and the provider
call runs OUTSIDE any DB transaction (a real LLM call must not hold a row lock)."""

from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.models.category import Category
from app.models.enums import ItemStatus
from app.models.item import Item
from app.services.moderation import REASON_TEXT, ModerationProvider
from app.services.pricing import compute_price_points


async def process_item_moderation(
    sm: async_sessionmaker[AsyncSession], item_id: int, provider: ModerationProvider
) -> None:
    async with sm() as session:
        item = await session.get(Item, item_id)
        if item is None or item.status != ItemStatus.PENDING:
            return
        category_id, photo_keys = item.category_id, list(item.photos)

    result = await provider.moderate(
        item_id=item_id, category_id=category_id, photo_keys=photo_keys
    )

    async with sm() as session, session.begin():
        item = await session.get(Item, item_id, with_for_update=True)
        if item is None or item.status != ItemStatus.PENDING:
            return  # raced / already processed
        item.moderation_meta = result.meta
        if result.approved and result.condition is not None:
            category = await session.get(Category, result.category_id or item.category_id)
            if category is None:
                item.status = ItemStatus.REJECTED
                item.rejected_reason = "Не прошла проверку."
                return
            item.category_id = category.id
            item.condition = result.condition
            item.price_points = compute_price_points(category.base_price_points, result.condition)
            item.status = ItemStatus.ACTIVE
        else:
            item.status = ItemStatus.REJECTED
            reason = REASON_TEXT.get(result.reason) if result.reason else None
            item.rejected_reason = reason or "Не прошла проверку."
    # WS item:moderated → owner is deferred to the realtime sprint; until push (Sprint 8, D-10)
    # the mobile refreshes MyItems (UX gate open-Q #4).
