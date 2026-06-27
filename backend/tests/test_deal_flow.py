"""Sprint 4 pivot: Favorites + Request/Accept-gate + Deal (D-18..D-23). Covers the
request → accept/decline transitions (T1a–T1c): NO hold at request, atomic
hold-on-accept, single-slot first-come race, insufficient-at-accept rollback,
idempotency, IDOR-safe accept, and the held recompute against the Deal."""

from __future__ import annotations

import asyncio

import httpx
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.core.config import get_settings
from app.core.security import create_access_token
from app.models.category import Category
from app.models.deal import Deal
from app.models.enums import DealStatus, ItemCondition, ItemStatus, PointsTxType
from app.models.item import Item
from app.models.points_transaction import PointsTransaction as PT
from app.models.user import User
from app.services.points_service import (
    apply_ledger_entry,
    atomic,
    get_balance,
    get_balance_detail,
)

# AsyncSession import omitted: helpers only need the sessionmaker type.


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


async def _item(
    sm: async_sessionmaker,
    owner_id: int,
    category_id: int,
    *,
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
            district="Хамовники",
        )
        s.add(it)
        await s.flush()
        return it.id


async def _grant(sm: async_sessionmaker, user_id: int, amount: int) -> None:
    async with atomic(sm) as s:
        await apply_ledger_entry(
            s,
            user_id=user_id,
            tx_type=PointsTxType.SIGNUP_BONUS,
            amount=amount,
            idempotency_key=f"seed:{user_id}",
        )


async def _request(api: httpx.AsyncClient, item_id: int, user_id: int) -> httpx.Response:
    return await api.post(f"/items/{item_id}/request", headers=_auth(user_id))


async def _accept(api: httpx.AsyncClient, deal_id: int, giver_id: int) -> httpx.Response:
    return await api.post(f"/deals/{deal_id}/accept", headers=_auth(giver_id))


async def _decline(api: httpx.AsyncClient, deal_id: int, giver_id: int) -> httpx.Response:
    return await api.post(f"/deals/{deal_id}/decline", headers=_auth(giver_id))


async def _holds(sm: async_sessionmaker, user_id: int) -> list[int]:
    async with sm() as s:
        rows = await s.scalars(
            select(PT.amount).where(PT.user_id == user_id, PT.type == PointsTxType.HOLD)
        )
        return list(rows)


# --- request (T1a): no hold, item leaves the feed -------------------------------------


async def test_request_creates_requested_deal_no_hold(
    api: httpx.AsyncClient, sm: async_sessionmaker
) -> None:
    giver = await _user(sm, "+791000001")
    taker = await _user(sm, "+791000002")
    cid = await _category(sm)
    item = await _item(sm, giver, cid, price=7)
    await _grant(sm, taker, 9)

    r = await _request(api, item, taker)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["status"] == "REQUESTED" and body["item_id"] == item
    assert await _holds(sm, taker) == []  # NO hold at request — only on accept
    async with sm() as s:
        it = await s.get(Item, item)
        assert it is not None and it.status == ItemStatus.PENDING_ACCEPTANCE
        deal = await s.get(Deal, body["id"])
        assert deal is not None
        assert deal.status == DealStatus.REQUESTED
        assert deal.receiver_id == taker and deal.giver_id == giver


async def test_request_self_422(api: httpx.AsyncClient, sm: async_sessionmaker) -> None:
    owner = await _user(sm, "+791000011")
    cid = await _category(sm)
    item = await _item(sm, owner, cid)
    r = await _request(api, item, owner)
    assert r.status_code == 422 and r.json()["error"] == "self_request"


async def test_request_twice_409(api: httpx.AsyncClient, sm: async_sessionmaker) -> None:
    giver = await _user(sm, "+791000021")
    a = await _user(sm, "+791000022")
    b = await _user(sm, "+791000023")
    cid = await _category(sm)
    item = await _item(sm, giver, cid)
    assert (await _request(api, item, a)).status_code == 200
    r = await _request(api, item, b)
    assert r.status_code == 409
    assert r.json()["error"] in ("already_requested", "item_not_available")


async def test_request_race_single_slot(
    api: httpx.AsyncClient, sm: async_sessionmaker
) -> None:
    giver = await _user(sm, "+791000031")
    a = await _user(sm, "+791000032")
    b = await _user(sm, "+791000033")
    cid = await _category(sm)
    item = await _item(sm, giver, cid)

    rs = await asyncio.gather(_request(api, item, a), _request(api, item, b))
    assert sorted(r.status_code for r in rs) == [200, 409]  # exactly one wins
    async with sm() as s:
        n = await s.scalar(
            select(func.count())
            .select_from(Deal)
            .where(Deal.item_id == item, Deal.status != DealStatus.CANCELLED)
        )
        assert n == 1  # exactly one live deal


# --- accept (T1b): hold + reserve -----------------------------------------------------


async def test_accept_holds_and_reserves(
    api: httpx.AsyncClient, sm: async_sessionmaker
) -> None:
    giver = await _user(sm, "+791000041")
    taker = await _user(sm, "+791000042")
    cid = await _category(sm)
    item = await _item(sm, giver, cid, price=7)
    await _grant(sm, taker, 9)
    deal_id = (await _request(api, item, taker)).json()["id"]

    r = await _accept(api, deal_id, giver)
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "AGREED"
    assert await _holds(sm, taker) == [-7]  # hold placed now
    async with sm() as s:
        it = await s.get(Item, item)
        assert it is not None and it.status == ItemStatus.RESERVED
        deal = await s.get(Deal, deal_id)
        assert deal is not None and deal.status == DealStatus.AGREED
        assert deal.accepted_at is not None
        available, held = await get_balance_detail(s, taker)
        assert (available, held) == (2, 7)  # 9 − 7 held by the Deal


async def test_accept_insufficient_returns_item(
    api: httpx.AsyncClient, sm: async_sessionmaker
) -> None:
    giver = await _user(sm, "+791000051")
    taker = await _user(sm, "+791000052")
    cid = await _category(sm)
    item = await _item(sm, giver, cid, price=7)
    await _grant(sm, taker, 3)  # < 7
    deal_id = (await _request(api, item, taker)).json()["id"]

    r = await _accept(api, deal_id, giver)
    assert r.status_code == 422 and r.json()["error"] == "receiver_insufficient"
    assert await _holds(sm, taker) == []  # nothing held
    async with sm() as s:
        it = await s.get(Item, item)
        assert it is not None and it.status == ItemStatus.ACTIVE  # back in the feed
        deal = await s.get(Deal, deal_id)
        assert deal is not None and deal.status == DealStatus.CANCELLED
        assert await get_balance(s, taker) == 3  # untouched


async def test_accept_not_giver_404(
    api: httpx.AsyncClient, sm: async_sessionmaker
) -> None:
    giver = await _user(sm, "+791000061")
    taker = await _user(sm, "+791000062")
    intruder = await _user(sm, "+791000063")
    cid = await _category(sm)
    item = await _item(sm, giver, cid)
    await _grant(sm, taker, 9)
    deal_id = (await _request(api, item, taker)).json()["id"]
    r = await _accept(api, deal_id, intruder)  # not the giver
    assert r.status_code == 404


async def test_accept_idempotent_single_hold(
    api: httpx.AsyncClient, sm: async_sessionmaker
) -> None:
    giver = await _user(sm, "+791000071")
    taker = await _user(sm, "+791000072")
    cid = await _category(sm)
    item = await _item(sm, giver, cid, price=7)
    await _grant(sm, taker, 9)
    deal_id = (await _request(api, item, taker)).json()["id"]
    assert (await _accept(api, deal_id, giver)).status_code == 200
    r2 = await _accept(api, deal_id, giver)  # retry
    assert r2.status_code == 200 and r2.json()["status"] == "AGREED"
    assert await _holds(sm, taker) == [-7]  # exactly one hold


# --- decline (T1c): item back, no penalty, single-slot frees --------------------------


async def test_decline_returns_item_no_penalty(
    api: httpx.AsyncClient, sm: async_sessionmaker
) -> None:
    giver = await _user(sm, "+791000081")
    taker = await _user(sm, "+791000082")
    cid = await _category(sm)
    item = await _item(sm, giver, cid)
    await _grant(sm, taker, 9)
    deal_id = (await _request(api, item, taker)).json()["id"]

    r = await _decline(api, deal_id, giver)
    assert r.status_code == 200 and r.json()["status"] == "CANCELLED"
    assert await _holds(sm, taker) == []  # no hold ever existed → nothing to release
    async with sm() as s:
        it = await s.get(Item, item)
        assert it is not None and it.status == ItemStatus.ACTIVE
        n = await s.scalar(select(func.count()).select_from(PT).where(PT.user_id == taker))
        assert n == 1  # only the signup grant — no RELEASE written


async def test_decline_then_rerequest(
    api: httpx.AsyncClient, sm: async_sessionmaker
) -> None:
    giver = await _user(sm, "+791000091")
    a = await _user(sm, "+791000092")
    b = await _user(sm, "+791000093")
    cid = await _category(sm)
    item = await _item(sm, giver, cid)
    deal_id = (await _request(api, item, a)).json()["id"]
    await _decline(api, deal_id, giver)
    r = await _request(api, item, b)  # single-slot freed after CANCELLED
    assert r.status_code == 200 and r.json()["status"] == "REQUESTED"


# --- rate limit (D-04, moved from swipe to request) -----------------------------------


async def test_request_rate_limit_429(
    api: httpx.AsyncClient, sm: async_sessionmaker, monkeypatch
) -> None:
    monkeypatch.setattr(get_settings(), "swipe_burst_user_per_window", 2)  # tiny burst
    giver = await _user(sm, "+791000101")
    taker = await _user(sm, "+791000102")
    cid = await _category(sm)
    items = [await _item(sm, giver, cid) for _ in range(3)]
    codes = [(await _request(api, it, taker)).status_code for it in items]
    assert codes == [200, 200, 429]  # 3rd trips the burst window


# --- concurrent accept (D-07-equivalent: exactly one hold) -----------------------------


async def test_concurrent_accept_single_hold(
    api: httpx.AsyncClient, sm: async_sessionmaker
) -> None:
    giver = await _user(sm, "+791000231")
    taker = await _user(sm, "+791000232")
    cid = await _category(sm)
    item = await _item(sm, giver, cid, price=7)
    await _grant(sm, taker, 9)
    deal_id = (await _request(api, item, taker)).json()["id"]

    rs = await asyncio.gather(_accept(api, deal_id, giver), _accept(api, deal_id, giver))
    assert all(r.status_code == 200 for r in rs)  # idempotent under the race
    assert await _holds(sm, taker) == [-7]  # exactly one hold despite two accepts


# --- item withdrawal (D-23: Sprint-6 cascade replaced the interim 423-on-any-deal guard) ---
# Full by-status cascade behaviour is covered in test_deal_timeout.py; here we just pin that a
# REQUESTED deal no longer BLOCKS deletion (it auto-declines + cascades → 204).


async def test_delete_item_with_requested_deal_cascades(
    api: httpx.AsyncClient, sm: async_sessionmaker
) -> None:
    giver = await _user(sm, "+791000241")
    taker = await _user(sm, "+791000242")
    cid = await _category(sm)
    item = await _item(sm, giver, cid)
    await _grant(sm, taker, 9)
    await _request(api, item, taker)  # live REQUESTED deal — no longer blocks (D-23)
    r = await api.delete(f"/items/{item}", headers=_auth(giver))
    assert r.status_code == 204
    async with sm() as s:
        assert await s.get(Item, item) is None  # cascaded away


async def test_delete_item_ok_when_no_deal(
    api: httpx.AsyncClient, sm: async_sessionmaker
) -> None:
    owner = await _user(sm, "+791000251")
    cid = await _category(sm)
    item = await _item(sm, owner, cid)
    r = await api.delete(f"/items/{item}", headers=_auth(owner))
    assert r.status_code == 204
    async with sm() as s:
        assert await s.get(Item, item) is None


async def test_delete_item_not_owner_404(
    api: httpx.AsyncClient, sm: async_sessionmaker
) -> None:
    owner = await _user(sm, "+791000261")
    other = await _user(sm, "+791000262")
    cid = await _category(sm)
    item = await _item(sm, owner, cid)
    r = await api.delete(f"/items/{item}", headers=_auth(other))
    assert r.status_code == 404
    async with sm() as s:
        assert await s.get(Item, item) is not None

