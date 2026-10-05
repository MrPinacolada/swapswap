"""Полка «Мимо» в избранном для ленты Shop (05.10): смахнутые товары видны и возвращаются тапом.

До правки полка показывала только вещи Даром (`GET /swipes/missed`), а скип товара жил в
`shop_swipes_left` и наружу не отдавался никак.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import get_settings
from app.core.security import create_access_token
from app.models.category import Category
from app.models.enums import ShopNetwork, ShopPlacement, ShopProductStatus
from app.models.shop import ShopProduct, ShopStore, ShopSwipeLeft
from app.models.user import User

SM = async_sessionmaker[AsyncSession]


def _auth(user_id: int) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_access_token(user_id)}"}


@pytest.fixture
def shop_on(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_settings(), "shop_feed_enabled", True)


async def _user(sm: SM, phone: str) -> int:
    async with sm() as s, s.begin():
        u = User(phone=phone, name="Аня")
        s.add(u)
        await s.flush()
        return u.id


async def _store(sm: SM) -> int:
    async with sm() as s, s.begin():
        s.add(
            Category(key="DRESSES_DRESSES", name="Платья", base_price_points=9, group_key="DRESSES")
        )
        st = ShopStore(
            connector_key="admitad_a",
            network=ShopNetwork.ADMITAD,
            ready_for_feed=True,
            external_id="1",
            name="Магазин А",
            placement=ShopPlacement.MAIN,
            enabled=True,
        )
        s.add(st)
        await s.flush()
        return st.id


async def _product(sm: SM, store_id: int, key: str, **kw: Any) -> int:
    async with sm() as s, s.begin():
        p = ShopProduct(
            store_id=store_id,
            external_key=key,
            title=f"Платье {key}",
            category_key="DRESSES_DRESSES",
            price=2990,
            pictures=[f"https://cdn.example/{key}.jpg"],
            out_url="https://ad.example/g/?subid={subid}",
            status=kw.pop("status", ShopProductStatus.ACTIVE),
            **kw,
        )
        s.add(p)
        await s.flush()
        return p.id


async def _skip(api: httpx.AsyncClient, uid: int, pid: int) -> None:
    r = await api.post(f"/shop/products/{pid}/skip", headers=_auth(uid))
    assert r.status_code == 204, r.text


async def _age_skip(sm: SM, uid: int, pid: int, hours: float) -> None:
    async with sm() as s, s.begin():
        await s.execute(
            update(ShopSwipeLeft)
            .where(ShopSwipeLeft.user_id == uid, ShopSwipeLeft.product_id == pid)
            .values(created_at=datetime.now(UTC) - timedelta(hours=hours))
        )


async def test_skipped_products_show_up_newest_first(
    api: httpx.AsyncClient, sm: SM, shop_on: None
) -> None:
    uid = await _user(sm, "+79995552001")
    store_id = await _store(sm)
    first = await _product(sm, store_id, "a")
    second = await _product(sm, store_id, "b")
    await _skip(api, uid, first)
    await _skip(api, uid, second)
    await _age_skip(sm, uid, first, 1)

    r = await api.get("/shop/missed", headers=_auth(uid))

    assert r.status_code == 200
    body = r.json()
    assert [x["product"]["id"] for x in body] == [second, first]
    assert body[0]["product"]["title"] == "Платье b"
    assert body[0]["product"]["pictures"] and body[0]["swiped_left_at"]


async def test_shelf_hides_what_cannot_be_returned(
    api: httpx.AsyncClient, sm: SM, shop_on: None
) -> None:
    """Старше окна, распроданное и скрытое у другого человека на полку не попадают."""
    uid = await _user(sm, "+79995552002")
    other = await _user(sm, "+79995552003")
    store_id = await _store(sm)
    old = await _product(sm, store_id, "old")
    gone = await _product(sm, store_id, "gone")
    alive = await _product(sm, store_id, "alive")
    for pid in (old, gone, alive):
        await _skip(api, uid, pid)
    await _age_skip(sm, uid, old, get_settings().swipe_missed_window_hours + 1)
    async with sm() as s, s.begin():
        await s.execute(
            update(ShopProduct)
            .where(ShopProduct.id == gone)
            .values(status=ShopProductStatus.SOLD_OUT)
        )

    mine = await api.get("/shop/missed", headers=_auth(uid))
    theirs = await api.get("/shop/missed", headers=_auth(other))

    assert [x["product"]["id"] for x in mine.json()] == [alive]
    assert theirs.json() == []


async def test_reclaim_returns_the_product_to_the_feed(
    api: httpx.AsyncClient, sm: SM, shop_on: None
) -> None:
    uid = await _user(sm, "+79995552004")
    store_id = await _store(sm)
    pid = await _product(sm, store_id, "a")
    await _skip(api, uid, pid)
    before = await api.get("/shop/feed?position=main", headers=_auth(uid))
    assert pid not in [c["id"] for c in before.json()["items"]]

    r = await api.post(f"/shop/products/{pid}/reclaim", headers=_auth(uid))

    assert r.status_code == 204
    after = await api.get("/shop/feed?position=main", headers=_auth(uid))
    assert pid in [c["id"] for c in after.json()["items"]]
    assert (await api.get("/shop/missed", headers=_auth(uid))).json() == []
    async with sm() as s:
        assert (await s.scalars(select(ShopSwipeLeft))).all() == []


async def test_reclaim_refuses_without_a_fresh_skip_or_a_live_product(
    api: httpx.AsyncClient, sm: SM, shop_on: None
) -> None:
    uid = await _user(sm, "+79995552005")
    other = await _user(sm, "+79995552006")
    store_id = await _store(sm)
    pid = await _product(sm, store_id, "a")
    gone = await _product(sm, store_id, "gone")

    never = await api.post(f"/shop/products/{pid}/reclaim", headers=_auth(uid))
    assert never.status_code == 404 and never.json()["error"] == "missed_swipe_not_found"

    await _skip(api, other, pid)  # чужой скип вернуть нельзя
    foreign = await api.post(f"/shop/products/{pid}/reclaim", headers=_auth(uid))
    assert foreign.status_code == 404

    await _skip(api, uid, gone)
    async with sm() as s, s.begin():
        await s.execute(update(ShopProduct).where(ShopProduct.id == gone).values(available=False))
    sold = await api.post(f"/shop/products/{gone}/reclaim", headers=_auth(uid))
    assert sold.status_code == 409 and sold.json()["error"] == "item_not_available"


async def test_missed_is_behind_the_shop_flag(
    api: httpx.AsyncClient, sm: SM, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "shop_feed_enabled", False)
    uid = await _user(sm, "+79995552007")
    assert (await api.get("/shop/missed", headers=_auth(uid))).status_code == 404
