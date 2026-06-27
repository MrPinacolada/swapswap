"""Manual moderation queue API (D-27): moderator-only, idempotent-by-status, price via the
same compute_price_points as the auto path."""

from __future__ import annotations

import httpx
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.security import create_access_token
from app.models.category import Category
from app.models.enums import ItemCondition, ItemStatus
from app.models.item import Item
from app.models.user import User


def _auth(user_id: int) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_access_token(user_id)}"}


async def _moderator(sm: async_sessionmaker[AsyncSession], phone: str) -> int:
    async with sm() as s, s.begin():
        u = User(phone=phone, is_moderator=True)
        s.add(u)
        await s.flush()
        return u.id


async def _user(sm: async_sessionmaker[AsyncSession], phone: str) -> int:
    async with sm() as s, s.begin():
        u = User(phone=phone)
        s.add(u)
        await s.flush()
        return u.id


async def _category(
    sm: async_sessionmaker[AsyncSession], key: str = "OUTERWEAR", base: int = 12
) -> int:
    async with sm() as s, s.begin():
        c = Category(key=key, name="Верхняя одежда", base_price_points=base)
        s.add(c)
        await s.flush()
        return c.id


async def _review_item(
    sm: async_sessionmaker[AsyncSession], owner_id: int, category_id: int
) -> int:
    async with sm() as s, s.begin():
        item = Item(
            owner_id=owner_id,
            category_id=category_id,
            photos=["items/x.jpg"],
            title="Пуховик",
            status=ItemStatus.NEEDS_REVIEW,
            moderation_meta={"confidence_condition": 0.6, "confidence_category": 0.9},
        )
        s.add(item)
        await s.flush()
        return item.id


async def test_queue_lists_only_needs_review(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    mod = await _moderator(sm, "+79991110001")
    owner = await _user(sm, "+79991110002")
    cid = await _category(sm)
    review_id = await _review_item(sm, owner, cid)
    # An ACTIVE item must NOT appear in the queue.
    async with sm() as s, s.begin():
        s.add(Item(owner_id=owner, category_id=cid, photos=["a.jpg"], title="x",
                   status=ItemStatus.ACTIVE, price_points=7, condition=ItemCondition.GOOD))
    r = await api.get("/admin/moderation/queue", headers=_auth(mod))
    assert r.status_code == 200
    ids = [it["id"] for it in r.json()]
    assert ids == [review_id]
    assert r.json()[0]["confidence_condition"] == 0.6


async def test_non_moderator_cannot_access_queue(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    plain = await _user(sm, "+79991110003")
    r = await api.get("/admin/moderation/queue", headers=_auth(plain))
    assert r.status_code == 403


async def test_manual_approve_sets_price_and_active(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    mod = await _moderator(sm, "+79991110010")
    owner = await _user(sm, "+79991110011")
    cid = await _category(sm, base=12)  # OUTERWEAR
    item_id = await _review_item(sm, owner, cid)
    r = await api.post(
        f"/admin/moderation/items/{item_id}/approve",
        json={"condition": "NEW", "category_id": cid},
        headers=_auth(mod),
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["status"] == "ACTIVE" and body["price_points"] == 19  # 12 × 1.6 → 19 (D-02)
    async with sm() as s:
        item = await s.get(Item, item_id)
        assert item is not None and item.condition == ItemCondition.NEW
        assert item.moderation_meta and item.moderation_meta["manual_approve"] is True


async def test_manual_approve_idempotent_second_call_422(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    mod = await _moderator(sm, "+79991110020")
    owner = await _user(sm, "+79991110021")
    cid = await _category(sm)
    item_id = await _review_item(sm, owner, cid)
    body = {"condition": "GOOD", "category_id": cid}
    path = f"/admin/moderation/items/{item_id}/approve"
    first = await api.post(path, json=body, headers=_auth(mod))
    assert first.status_code == 200
    second = await api.post(path, json=body, headers=_auth(mod))
    assert second.status_code == 422 and second.json()["error"] == "not_in_review"


async def test_manual_reject_sets_reason(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    mod = await _moderator(sm, "+79991110030")
    owner = await _user(sm, "+79991110031")
    cid = await _category(sm)
    item_id = await _review_item(sm, owner, cid)
    r = await api.post(
        f"/admin/moderation/items/{item_id}/reject",
        json={"reason": "prohibited"},
        headers=_auth(mod),
    )
    assert r.status_code == 200 and r.json()["status"] == "REJECTED"
    async with sm() as s:
        item = await s.get(Item, item_id)
        assert item is not None and item.status == ItemStatus.REJECTED
        assert item.rejected_reason is not None


async def test_manual_approve_not_found_404(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    mod = await _moderator(sm, "+79991110040")
    cid = await _category(sm)
    r = await api.post(
        "/admin/moderation/items/999999/approve",
        json={"condition": "GOOD", "category_id": cid},
        headers=_auth(mod),
    )
    assert r.status_code == 404
