"""Swipe → Interest → HOLD (Sprint 3). Covers the FR contract: atomic hold, overdraft
rejection, the Interest state machine, concurrency (double-tap + cross-item overdraft),
left-swipe skip, cancel/release, re-interest after cancel, and the D-04 rate limit.
"""

from __future__ import annotations

import asyncio

import httpx
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import get_settings
from app.core.security import create_access_token
from app.models.category import Category
from app.models.enums import InterestStatus, ItemCondition, ItemStatus, PointsTxType
from app.models.interest import Interest
from app.models.item import Item
from app.models.points_transaction import PointsTransaction as PT
from app.models.swipe_left import SwipeLeft
from app.models.user import User
from app.services.points_service import apply_ledger_entry, atomic, get_balance


def _auth(user_id: int) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_access_token(user_id)}"}


async def _user(
    sm: async_sessionmaker[AsyncSession], phone: str, district: str = "Хамовники"
) -> int:
    async with sm() as s, s.begin():
        u = User(phone=phone, district=district)
        s.add(u)
        await s.flush()
        return u.id


async def _right(api: httpx.AsyncClient, item_id: int, user_id: int) -> httpx.Response:
    return await api.post("/swipes/right", json={"item_id": item_id}, headers=_auth(user_id))


async def _left(api: httpx.AsyncClient, item_id: int, user_id: int) -> httpx.Response:
    return await api.post("/swipes/left", json={"item_id": item_id}, headers=_auth(user_id))


async def _category(sm: async_sessionmaker[AsyncSession]) -> int:
    async with sm() as s, s.begin():
        c = Category(key="DRESSES", name="Платья", base_price_points=9)
        s.add(c)
        await s.flush()
        return c.id


async def _item(
    sm: async_sessionmaker[AsyncSession],
    owner_id: int,
    category_id: int,
    *,
    district: str = "Хамовники",
    price: int = 7,
    status: ItemStatus = ItemStatus.ACTIVE,
) -> int:
    async with sm() as s, s.begin():
        it = Item(
            owner_id=owner_id,
            category_id=category_id,
            photos=["items/x.jpg"],
            title="Платье",
            status=status,
            condition=ItemCondition.GOOD,
            price_points=price,
            district=district,
        )
        s.add(it)
        await s.flush()
        return it.id


async def _grant(sm: async_sessionmaker[AsyncSession], user_id: int, amount: int) -> None:
    async with atomic(sm) as s:
        await apply_ledger_entry(
            s,
            user_id=user_id,
            tx_type=PointsTxType.SIGNUP_BONUS,
            amount=amount,
            idempotency_key=f"seed:{user_id}",
        )


async def _holds(sm: async_sessionmaker[AsyncSession], user_id: int) -> list[int]:
    async with sm() as s:
        rows = await s.scalars(
            select(PT.amount).where(PT.user_id == user_id, PT.type == PointsTxType.HOLD)
        )
        return list(rows)


# --- right-swipe / HOLD --------------------------------------------------------------


async def test_swipe_right_holds_points(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    giver = await _user(sm, "+790000001")
    taker = await _user(sm, "+790000002")
    cid = await _category(sm)
    item = await _item(sm, giver, cid, price=7)
    await _grant(sm, taker, 9)

    r = await api.post("/swipes/right", json={"item_id": item}, headers=_auth(taker))
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["status"] == "ACTIVE"
    assert body["price_points"] == 7
    assert body["balance"] == {"available": 2, "held": 7}

    assert await _holds(sm, taker) == [-7]
    async with sm() as s:
        interest = await s.get(Interest, body["id"])
        assert interest is not None and interest.status == InterestStatus.ACTIVE


async def test_swipe_right_insufficient_422(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    giver = await _user(sm, "+790000011")
    taker = await _user(sm, "+790000012")
    cid = await _category(sm)
    item = await _item(sm, giver, cid, price=7)
    await _grant(sm, taker, 3)  # < 7

    r = await api.post("/swipes/right", json={"item_id": item}, headers=_auth(taker))
    assert r.status_code == 422 and r.json()["error"] == "insufficient_points"
    async with sm() as s:
        assert await get_balance(s, taker) == 3  # untouched
        n = await s.scalar(
            select(func.count()).select_from(Interest).where(Interest.user_id == taker)
        )
        assert n == 0  # no dangling interest


async def test_swipe_right_self_swipe_422(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    owner = await _user(sm, "+790000021")
    cid = await _category(sm)
    item = await _item(sm, owner, cid)
    await _grant(sm, owner, 9)
    r = await api.post("/swipes/right", json={"item_id": item}, headers=_auth(owner))
    assert r.status_code == 422 and r.json()["error"] == "self_swipe"


async def test_swipe_right_nonactive_item_422(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    giver = await _user(sm, "+790000031")
    taker = await _user(sm, "+790000032")
    cid = await _category(sm)
    item = await _item(sm, giver, cid, status=ItemStatus.RESERVED)
    await _grant(sm, taker, 9)
    r = await api.post("/swipes/right", json={"item_id": item}, headers=_auth(taker))
    assert r.status_code == 422 and r.json()["error"] == "item_not_available"


async def test_swipe_right_already_interested_409(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    giver = await _user(sm, "+790000041")
    taker = await _user(sm, "+790000042")
    cid = await _category(sm)
    item = await _item(sm, giver, cid, price=7)
    await _grant(sm, taker, 9)
    r1 = await api.post("/swipes/right", json={"item_id": item}, headers=_auth(taker))
    assert r1.status_code == 200
    r2 = await api.post("/swipes/right", json={"item_id": item}, headers=_auth(taker))
    assert r2.status_code == 409 and r2.json()["error"] == "already_interested"
    assert await _holds(sm, taker) == [-7]  # still just one hold


# --- concurrency ---------------------------------------------------------------------


async def test_concurrent_double_tap_one_hold(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    giver = await _user(sm, "+790000051")
    taker = await _user(sm, "+790000052")
    cid = await _category(sm)
    item = await _item(sm, giver, cid, price=7)
    await _grant(sm, taker, 9)

    rs = await asyncio.gather(
        api.post("/swipes/right", json={"item_id": item}, headers=_auth(taker)),
        api.post("/swipes/right", json={"item_id": item}, headers=_auth(taker)),
    )
    assert sorted(r.status_code for r in rs) == [200, 409]
    assert await _holds(sm, taker) == [-7]  # exactly one hold despite the race


async def test_concurrent_overdraft_prevented(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    giver = await _user(sm, "+790000061")
    taker = await _user(sm, "+790000062")
    cid = await _category(sm)
    items = [await _item(sm, giver, cid, price=7) for _ in range(3)]
    await _grant(sm, taker, 7)  # exactly one item's worth

    rs = await asyncio.gather(
        *[api.post("/swipes/right", json={"item_id": i}, headers=_auth(taker)) for i in items]
    )
    codes = [r.status_code for r in rs]
    assert codes.count(200) == 1  # advisory-lock lets exactly one through
    assert all(c in (200, 422) for c in codes)
    async with sm() as s:
        assert await get_balance(s, taker) == 0  # never went negative
    assert await _holds(sm, taker) == [-7]


# --- left-swipe ----------------------------------------------------------------------


async def test_swipe_left_skips_and_hides_from_feed(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    giver = await _user(sm, "+790000071")
    taker = await _user(sm, "+790000072")
    cid = await _category(sm)
    item = await _item(sm, giver, cid)

    assert (await _left(api, item, taker)).status_code == 204
    # idempotent: a repeated skip is still 204 and adds no row
    assert (await _left(api, item, taker)).status_code == 204
    async with sm() as s:
        n = await s.scalar(
            select(func.count()).select_from(SwipeLeft).where(SwipeLeft.user_id == taker)
        )
        assert n == 1

    feed = await api.get("/items/feed", headers=_auth(taker))
    assert all(it["id"] != item for it in feed.json())


async def test_left_then_right_blocked_422(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    giver = await _user(sm, "+790000081")
    taker = await _user(sm, "+790000082")
    cid = await _category(sm)
    item = await _item(sm, giver, cid)
    await _grant(sm, taker, 9)
    await api.post("/swipes/left", json={"item_id": item}, headers=_auth(taker))
    r = await api.post("/swipes/right", json={"item_id": item}, headers=_auth(taker))
    assert r.status_code == 422 and r.json()["error"] == "already_skipped"


# --- cancel / release ----------------------------------------------------------------


async def test_cancel_releases_hold(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    giver = await _user(sm, "+790000091")
    taker = await _user(sm, "+790000092")
    cid = await _category(sm)
    item = await _item(sm, giver, cid, price=7)
    await _grant(sm, taker, 9)
    iid = (await _right(api, item, taker)).json()["id"]

    c = await api.post(f"/interests/{iid}/cancel", headers=_auth(taker))
    assert c.status_code == 200
    body = c.json()
    assert body["status"] == "CANCELLED"
    assert body["balance"] == {"available": 9, "held": 0}
    async with sm() as s:
        assert await get_balance(s, taker) == 9
        interest = await s.get(Interest, iid)
        assert interest is not None and interest.status == InterestStatus.CANCELLED


async def test_cancel_others_interest_404(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    giver = await _user(sm, "+790000101")
    a = await _user(sm, "+790000102")
    b = await _user(sm, "+790000103")
    cid = await _category(sm)
    item = await _item(sm, giver, cid)
    await _grant(sm, a, 9)
    iid = (await _right(api, item, a)).json()["id"]

    c = await api.post(f"/interests/{iid}/cancel", headers=_auth(b))  # b is not the interest owner
    assert c.status_code == 404
    async with sm() as s:
        interest = await s.get(Interest, iid)
        assert interest is not None and interest.status == InterestStatus.ACTIVE  # untouched


async def test_cancel_nonactive_422(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    giver = await _user(sm, "+790000111")
    taker = await _user(sm, "+790000112")
    cid = await _category(sm)
    item = await _item(sm, giver, cid)
    await _grant(sm, taker, 9)
    iid = (await _right(api, item, taker)).json()["id"]
    await api.post(f"/interests/{iid}/cancel", headers=_auth(taker))
    again = await api.post(f"/interests/{iid}/cancel", headers=_auth(taker))
    assert again.status_code == 422 and again.json()["error"] == "interest_not_cancellable"


async def test_reinterest_after_cancel(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    """The bug the design guards against: a fresh HOLD must fire on re-interest, not be
    swallowed by ON CONFLICT (so the key is per-interest, not per user+item)."""
    giver = await _user(sm, "+790000121")
    taker = await _user(sm, "+790000122")
    cid = await _category(sm)
    item = await _item(sm, giver, cid, price=7)
    await _grant(sm, taker, 9)

    iid1 = (await _right(api, item, taker)).json()["id"]
    await api.post(f"/interests/{iid1}/cancel", headers=_auth(taker))
    r2 = await _right(api, item, taker)
    assert r2.status_code == 200
    body = r2.json()
    assert body["id"] != iid1  # a brand new interest
    assert body["balance"] == {"available": 2, "held": 7}  # held again, not swallowed
    async with sm() as s:
        assert sorted(await _holds(sm, taker)) == [-7, -7]  # two distinct holds
        releases = await s.scalar(
            select(func.count()).select_from(PT).where(
                PT.user_id == taker, PT.type == PointsTxType.RELEASE
            )
        )
        assert releases == 1
        assert await get_balance(s, taker) == 2  # 9 - 7 + 7 - 7


# --- rate limit (D-04) ---------------------------------------------------------------


async def test_swipe_rate_limit_429(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession], monkeypatch
) -> None:
    monkeypatch.setattr(get_settings(), "swipe_burst_user_per_window", 2)  # tiny burst for the test
    giver = await _user(sm, "+790000131")
    taker = await _user(sm, "+790000132")
    cid = await _category(sm)
    items = [await _item(sm, giver, cid, price=1) for _ in range(3)]
    await _grant(sm, taker, 9)

    codes = []
    for it in items:
        r = await api.post("/swipes/right", json={"item_id": it}, headers=_auth(taker))
        codes.append(r.status_code)
        last = r
    assert codes == [200, 200, 429]  # 3rd trips the burst window
    assert last.json()["error"] == "rate_limit_exceeded"
    assert "retry-after" in {k.lower() for k in last.headers}
