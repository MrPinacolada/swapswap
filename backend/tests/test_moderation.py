"""Moderation loop: PENDING → ACTIVE (GOOD + price) / NEEDS_REVIEW (low confidence) /
REJECTED (reason), idempotent (D-27). Plus the Gemini adapter (parse + data-minimization)."""

from __future__ import annotations

import json
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.models.category import Category
from app.models.enums import ItemCondition, ItemStatus
from app.models.item import Item
from app.models.user import User
from app.services.moderation import (
    GeminiModerationProvider,
    ModerationResult,
    RejectionReason,
    StubModerationProvider,
    _parse_gemini_payload,
)
from app.services.moderation_service import process_item_moderation
from app.services.storage import MemoryStorageProvider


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


class _FixedProvider:
    """Returns a pre-built ModerationResult so routing (D-27) can be exercised directly."""

    def __init__(self, result: ModerationResult) -> None:
        self._result = result

    async def moderate(self, **_: Any) -> ModerationResult:
        return self._result


async def _status(sm: async_sessionmaker[AsyncSession], item_id: int) -> ItemStatus:
    async with sm() as s:
        item = await s.get(Item, item_id)
        assert item is not None
        return item.status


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


# ───────────────────────────── confidence routing (D-27) ─────────────────────────────


async def test_low_condition_confidence_routes_to_review(
    sm: async_sessionmaker[AsyncSession],
) -> None:
    item_id = await _pending_item(sm)
    result = ModerationResult(
        approved=True, condition=ItemCondition.GOOD,
        confidence_category=0.95, confidence_condition=0.60,  # condition below 0.80
    )
    await process_item_moderation(sm, item_id, _FixedProvider(result), threshold=0.80)
    assert await _status(sm, item_id) == ItemStatus.NEEDS_REVIEW


async def test_low_category_confidence_routes_to_review(
    sm: async_sessionmaker[AsyncSession],
) -> None:
    item_id = await _pending_item(sm)
    result = ModerationResult(
        approved=True, condition=ItemCondition.GOOD,
        confidence_category=0.50, confidence_condition=0.95,
    )
    await process_item_moderation(sm, item_id, _FixedProvider(result), threshold=0.80)
    assert await _status(sm, item_id) == ItemStatus.NEEDS_REVIEW


async def test_needs_manual_review_flag_routes_to_review(
    sm: async_sessionmaker[AsyncSession],
) -> None:
    item_id = await _pending_item(sm)
    result = ModerationResult(
        approved=True, condition=ItemCondition.GOOD,
        confidence_category=1.0, confidence_condition=1.0, needs_manual_review=True,
    )
    await process_item_moderation(sm, item_id, _FixedProvider(result), threshold=0.80)
    assert await _status(sm, item_id) == ItemStatus.NEEDS_REVIEW


async def test_approved_without_condition_routes_to_review(
    sm: async_sessionmaker[AsyncSession],
) -> None:
    item_id = await _pending_item(sm)
    result = ModerationResult(approved=True, condition=None, confidence_category=0.99)
    await process_item_moderation(sm, item_id, _FixedProvider(result), threshold=0.80)
    assert await _status(sm, item_id) == ItemStatus.NEEDS_REVIEW


async def test_high_confidence_routes_to_active(sm: async_sessionmaker[AsyncSession]) -> None:
    item_id = await _pending_item(sm, base_price=6)
    result = ModerationResult(
        approved=True, condition=ItemCondition.NEW,
        confidence_category=0.99, confidence_condition=0.99,
    )
    await process_item_moderation(sm, item_id, _FixedProvider(result), threshold=0.80)
    async with sm() as s:
        item = await s.get(Item, item_id)
        assert item is not None
        assert item.status == ItemStatus.ACTIVE
        assert item.condition == ItemCondition.NEW
        assert item.price_points == 10  # 6 × 1.6 → 10 (D-02)


async def test_prohibited_routes_to_rejected(sm: async_sessionmaker[AsyncSession]) -> None:
    item_id = await _pending_item(sm)
    result = ModerationResult(approved=False, reason=RejectionReason.PROHIBITED)
    await process_item_moderation(sm, item_id, _FixedProvider(result), threshold=0.80)
    async with sm() as s:
        item = await s.get(Item, item_id)
        assert item is not None
        assert item.status == ItemStatus.REJECTED
        assert item.rejected_reason is not None and "правил" in item.rejected_reason.lower()


# ───────────────────────────── Gemini adapter (D-29) ─────────────────────────────


def test_gemini_parse_prohibited() -> None:
    r = _parse_gemini_payload("m", {"prohibited": True, "category_confidence": 0.9})
    assert r.approved is False and r.reason == RejectionReason.PROHIBITED
    assert r.meta["trans_border"] is True


def test_gemini_parse_not_clothing() -> None:
    r = _parse_gemini_payload("m", {"is_clothing": False, "category_confidence": 0.4})
    assert r.approved is False and r.reason == RejectionReason.WRONG_CATEGORY


def test_gemini_parse_good_with_confidence() -> None:
    r = _parse_gemini_payload(
        "m",
        {
            "is_clothing": True,
            "category_confidence": 0.92,
            "condition": "FAIR",
            "condition_confidence": 0.81,
            "prohibited": False,
        },
    )
    assert r.approved is True and r.condition == ItemCondition.FAIR
    assert r.confidence_category == 0.92 and r.confidence_condition == 0.81


def test_gemini_parse_unknown_condition_needs_review() -> None:
    r = _parse_gemini_payload("m", {"is_clothing": True, "condition": "???"})
    assert r.approved is True and r.condition is None and r.needs_manual_review is True


def test_gemini_request_is_data_minimized() -> None:
    """The body sent abroad must carry the image + prompt ONLY — no user identifier
    (trans-border data-minimization, license-engineer checklist)."""
    provider = GeminiModerationProvider(
        api_key="k", endpoint="https://x", model_id="gemini-flash-lite-latest",
        timeout_sec=5, no_train=True, storage=MemoryStorageProvider(),
    )
    body = provider._build_request("BASE64IMG", "image/jpeg", "DRESSES")
    blob = json.dumps(body)
    assert "BASE64IMG" in blob and "DRESSES" in blob
    for leaked in ("phone", "user_id", "+7999", "lat", "lon", "district", "avatar"):
        assert leaked not in blob


async def test_gemini_unreadable_photo_routes_to_review() -> None:
    """Storage read failure → manual queue, never auto-approve (D-29 fallback)."""

    class _BrokenStorage(MemoryStorageProvider):
        async def get(self, key: str) -> bytes:
            raise RuntimeError("boom")

    provider = GeminiModerationProvider(
        api_key="k", endpoint="https://x", model_id="m",
        timeout_sec=5, no_train=True, storage=_BrokenStorage(),
    )
    r = await provider.moderate(item_id=1, category_id=2, photo_keys=["items/x.jpg"])
    assert r.approved is True and r.condition is None and r.needs_manual_review is True
