"""Swipe → Favorite / skip (Sprint 4 pivot, D-18). Right-swipe is now a zero-cost
favorite (no hold); left-swipe is a permanent skip that hides the item from the feed.
The points mechanics moved to the deal accept-gate — see test_deal_flow."""

from __future__ import annotations

import httpx
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.core.security import create_access_token
from app.models.category import Category
from app.models.enums import ItemCondition, ItemStatus
from app.models.favorite import Favorite
from app.models.item import Item
from app.models.points_transaction import PointsTransaction as PT
from app.models.swipe_left import SwipeLeft
from app.models.user import User


def _auth(user_id: int) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_access_token(user_id)}"}


async def _user(sm: async_sessionmaker, phone: str) -> int:
    async with sm() as s, s.begin():
        u = User(phone=phone, district="Хамовники")
        s.add(u)
        await s.flush()
        return u.id


async def _category(sm: async_sessionmaker) -> int:
    async with sm() as s, s.begin():
        c = Category(key="DRESSES", name="Платья", base_price_points=9)
        s.add(c)
        await s.flush()
        return c.id


async def _item(sm: async_sessionmaker, owner_id: int, category_id: int) -> int:
    async with sm() as s, s.begin():
        it = Item(
            owner_id=owner_id,
            category_id=category_id,
            photos=["items/x.jpg"],
            title="Платье",
            status=ItemStatus.ACTIVE,
            condition=ItemCondition.GOOD,
            price_points=7,
            district="Хамовники",
        )
        s.add(it)
        await s.flush()
        return it.id


# --- right-swipe = favorite (zero-cost) -----------------------------------------------


async def test_swipe_right_creates_favorite_no_hold(
    api: httpx.AsyncClient, sm: async_sessionmaker
) -> None:
    giver = await _user(sm, "+790000001")
    taker = await _user(sm, "+790000002")
    cid = await _category(sm)
    item = await _item(sm, giver, cid)

    r = await api.post("/swipes/right", json={"item_id": item}, headers=_auth(taker))
    assert r.status_code == 204, r.text
    async with sm() as s:
        favs = await s.scalar(
            select(func.count()).select_from(Favorite).where(Favorite.user_id == taker)
        )
        assert favs == 1
        ledger = await s.scalar(select(func.count()).select_from(PT).where(PT.user_id == taker))
        assert ledger == 0  # zero-cost — no hold, no ledger row


async def test_swipe_right_idempotent(
    api: httpx.AsyncClient, sm: async_sessionmaker
) -> None:
    giver = await _user(sm, "+790000011")
    taker = await _user(sm, "+790000012")
    cid = await _category(sm)
    item = await _item(sm, giver, cid)

    r1 = await api.post("/swipes/right", json={"item_id": item}, headers=_auth(taker))
    r2 = await api.post("/swipes/right", json={"item_id": item}, headers=_auth(taker))
    assert r1.status_code == 204 and r2.status_code == 204
    async with sm() as s:
        favs = await s.scalar(
            select(func.count()).select_from(Favorite).where(Favorite.user_id == taker)
        )
        assert favs == 1  # still one row


async def test_swipe_right_nonexistent_item_404(
    api: httpx.AsyncClient, sm: async_sessionmaker
) -> None:
    taker = await _user(sm, "+790000021")
    r = await api.post("/swipes/right", json={"item_id": 999999}, headers=_auth(taker))
    assert r.status_code == 404


# --- left-swipe = skip ----------------------------------------------------------------


async def test_swipe_left_skips_and_hides_from_feed(
    api: httpx.AsyncClient, sm: async_sessionmaker
) -> None:
    giver = await _user(sm, "+790000031")
    taker = await _user(sm, "+790000032")
    cid = await _category(sm)
    item = await _item(sm, giver, cid)

    r1 = await api.post("/swipes/left", json={"item_id": item}, headers=_auth(taker))
    r2 = await api.post("/swipes/left", json={"item_id": item}, headers=_auth(taker))  # idempotent
    assert r1.status_code == 204 and r2.status_code == 204
    async with sm() as s:
        n = await s.scalar(
            select(func.count()).select_from(SwipeLeft).where(SwipeLeft.user_id == taker)
        )
        assert n == 1

    feed = await api.get("/items/feed", headers=_auth(taker))
    assert all(it["id"] != item for it in feed.json())
