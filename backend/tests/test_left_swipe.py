"""Left-swipe recovery «Пропущенные» (D-31): GET /swipes/missed + reclaim (no balance check)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.security import create_access_token
from app.models.category import Category
from app.models.enums import ItemStatus
from app.models.item import Item
from app.models.swipe_left import SwipeLeft
from app.models.user import User


def _auth(uid: int) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_access_token(uid)}"}


async def _setup(sm: async_sessionmaker[AsyncSession]) -> tuple[int, int]:
    async with sm() as s, s.begin():
        u = User(phone="+79994440001")
        owner = User(phone="+79994440002")
        c = Category(key="BAGS", name="Сумки", base_price_points=9)
        s.add_all([u, owner, c])
        await s.flush()
        item = Item(owner_id=owner.id, category_id=c.id, photos=["a.jpg"], title="Сумка",
                    status=ItemStatus.ACTIVE, price_points=10)
        s.add(item)
        await s.flush()
        return u.id, item.id


async def _skip(
    sm: async_sessionmaker[AsyncSession], uid: int, item_id: int, *, age_h: float = 1
) -> None:
    async with sm() as s, s.begin():
        s.add(SwipeLeft(user_id=uid, item_id=item_id,
                        created_at=datetime.now(UTC) - timedelta(hours=age_h)))


async def test_missed_lists_recent_active(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    uid, item_id = await _setup(sm)
    await _skip(sm, uid, item_id, age_h=1)
    r = await api.get("/swipes/missed", headers=_auth(uid))
    assert r.status_code == 200
    body = r.json()
    assert len(body) == 1 and body[0]["id"] == item_id and "swiped_left_at" in body[0]


async def test_missed_excludes_old_and_non_active(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    uid, item_id = await _setup(sm)
    await _skip(sm, uid, item_id, age_h=73)  # outside 72h
    assert (await api.get("/swipes/missed", headers=_auth(uid))).json() == []
    # bring it inside the window, but reserve the item → still excluded (only ACTIVE shows)
    async with sm() as s, s.begin():
        row = await s.scalar(
            select(SwipeLeft).where(SwipeLeft.user_id == uid, SwipeLeft.item_id == item_id)
        )
        assert row is not None
        row.created_at = datetime.now(UTC) - timedelta(hours=1)
        item = await s.get(Item, item_id)
        item.status = ItemStatus.RESERVED
    assert (await api.get("/swipes/missed", headers=_auth(uid))).json() == []


async def test_reclaim_removes_swipe(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    uid, item_id = await _setup(sm)
    await _skip(sm, uid, item_id, age_h=1)
    r = await api.post(f"/swipes/missed/{item_id}/reclaim", headers=_auth(uid))
    assert r.status_code == 204
    async with sm() as s:
        from sqlalchemy import text

        cnt = await s.scalar(
            text("SELECT count(*) FROM swipe_lefts WHERE user_id = :u"), {"u": uid}
        )
        assert cnt == 0
    # Reclaim again → 404 (no fresh skip).
    again = await api.post(f"/swipes/missed/{item_id}/reclaim", headers=_auth(uid))
    assert again.status_code == 404


async def test_reclaim_item_not_active_409(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    uid, item_id = await _setup(sm)
    await _skip(sm, uid, item_id, age_h=1)
    async with sm() as s, s.begin():
        item = await s.get(Item, item_id)
        item.status = ItemStatus.HANDED_OVER
    r = await api.post(f"/swipes/missed/{item_id}/reclaim", headers=_auth(uid))
    assert r.status_code == 409 and r.json()["error"] == "item_not_available"


async def test_missed_excludes_items_of_deleted_owners(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    """B-85 (гейт-прогон 2026-08-30, подтверждено тремя независимыми линиями): фильтр был только
    по статусу, и «Пропущенные» показывали вещи ушедших владельцев — третья читающая ручка с той
    же дырой, что лента и избранное. Показ такой карточки — тупик: вернуть в ленту нельзя (лента
    её отфильтрует), забрать нельзя (`/items/{id}/request` отвечает 409)."""
    uid, item_id = await _setup(sm)
    await _skip(sm, uid, item_id, age_h=1)
    assert len((await api.get("/swipes/missed", headers=_auth(uid))).json()) == 1
    async with sm() as s, s.begin():
        item = await s.get(Item, item_id)
        assert item is not None
        owner = await s.get(User, item.owner_id)
        assert owner is not None
        owner.deleted_at = datetime.now(UTC)  # мягко: вещь остаётся ACTIVE

    assert (await api.get("/swipes/missed", headers=_auth(uid))).json() == []
