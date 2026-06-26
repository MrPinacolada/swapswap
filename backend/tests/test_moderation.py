"""Moderation loop: PENDING → ACTIVE (GOOD + price) / REJECTED (reason), idempotent."""

from __future__ import annotations

from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.models.category import Category
from app.models.enums import ItemCondition, ItemStatus
from app.models.item import Item
from app.models.user import User
from app.services.moderation import ModerationResult, RejectionReason, StubModerationProvider
from app.services.moderation_service import process_item_moderation


async def _pending_item(sm: async_sessionmaker[AsyncSession], base_price: int = 6) -> int:
    async with sm() as s, s.begin():
        user = User(phone="+79990003333")
        category = Category(key="TOPS_BOTTOMS", name="Верх и низ", base_price_points=base_price)
        s.add_all([user, category])
        await s.flush()
        item = Item(
            owner_id=user.id,
            category_id=category.id,
            photos=["items/x.jpg"],
            title="Вязаная кофта",
            status=ItemStatus.PENDING,
        )
        s.add(item)
        await s.flush()
        return item.id


class _RejectProvider:
    async def moderate(self, **_: Any) -> ModerationResult:
        return ModerationResult(approved=False, reason=RejectionReason.WRONG_CATEGORY)


async def test_stub_approves_active_good_with_price(sm: async_sessionmaker[AsyncSession]) -> None:
    item_id = await _pending_item(sm, base_price=6)
    await process_item_moderation(sm, item_id, StubModerationProvider())
    async with sm() as s:
        item = await s.get(Item, item_id)
        assert item is not None
        assert item.status == ItemStatus.ACTIVE
        assert item.condition == ItemCondition.GOOD
        assert item.price_points == 7  # 6 × 1.15 → 7


async def test_reject_sets_reason(sm: async_sessionmaker[AsyncSession]) -> None:
    item_id = await _pending_item(sm)
    await process_item_moderation(sm, item_id, _RejectProvider())
    async with sm() as s:
        item = await s.get(Item, item_id)
        assert item is not None
        assert item.status == ItemStatus.REJECTED
        assert item.rejected_reason is not None and "гардероб" in item.rejected_reason.lower()
        assert item.price_points is None


async def test_moderation_is_idempotent(sm: async_sessionmaker[AsyncSession]) -> None:
    item_id = await _pending_item(sm)
    await process_item_moderation(sm, item_id, StubModerationProvider())  # → ACTIVE
    await process_item_moderation(sm, item_id, _RejectProvider())  # no-op (not PENDING)
    async with sm() as s:
        item = await s.get(Item, item_id)
        assert item is not None
        assert item.status == ItemStatus.ACTIVE  # unchanged by the second run
