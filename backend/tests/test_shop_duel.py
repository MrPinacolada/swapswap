"""Карточка-дуэль в колоде Shop (05.10): пара из сохранённых по правилам холста.

Одна вещь свежая (из этой сессии, её присылает клиент), вторая из сохранённых; одна группа; цены
не дальше чем в полтора раза; обе в продаже; пара не повторяется; в сохранённых минимум четыре
вещи в наличии.
"""

from __future__ import annotations

from typing import Any

import httpx
import pytest
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import get_settings
from app.core.security import create_access_token
from app.models.category import Category
from app.models.enums import ShopNetwork, ShopPlacement, ShopProductStatus
from app.models.shop import ShopFavorite, ShopProduct, ShopStore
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
        s.add_all(
            [
                Category(
                    key="JEANS_STRAIGHT", name="Джинсы", base_price_points=9, group_key="BOTTOMS"
                ),
                Category(
                    key="DRESSES_MIDI", name="Платья", base_price_points=9, group_key="DRESSES"
                ),
            ]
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


async def _product(
    sm: SM, store_id: int, key: str, *, price: int = 3000, cat: str = "JEANS_STRAIGHT", **kw: Any
) -> int:
    async with sm() as s, s.begin():
        p = ShopProduct(
            store_id=store_id,
            external_key=key,
            title=f"Вещь {key}",
            category_key=cat,
            price=price,
            pictures=[f"https://cdn.example/{key}.jpg"],
            out_url="https://ad.example/g/?subid={subid}",
            status=kw.pop("status", ShopProductStatus.ACTIVE),
            **kw,
        )
        s.add(p)
        await s.flush()
        return p.id


async def _save(sm: SM, uid: int, *pids: int) -> None:
    async with sm() as s, s.begin():
        for pid in pids:
            s.add(ShopFavorite(user_id=uid, product_id=pid, saved_price=3000))


async def _duel(api: httpx.AsyncClient, uid: int, *fresh: int) -> Any:
    q = "&".join(f"fresh={f}" for f in fresh)
    r = await api.get(f"/shop/duel?{q}", headers=_auth(uid))
    assert r.status_code == 200, r.text
    return r.json()


async def test_pair_is_fresh_plus_saved_of_the_same_group(
    api: httpx.AsyncClient, sm: SM, shop_on: None
) -> None:
    uid = await _user(sm, "+79995553001")
    st = await _store(sm)
    old = await _product(sm, st, "old", price=3500)
    dress = await _product(sm, st, "dress", cat="DRESSES_MIDI")
    extra = await _product(sm, st, "extra", cat="DRESSES_MIDI", price=9000)
    fresh = await _product(sm, st, "fresh", price=3000)
    # Свежая ещё не доехала в сохранённые (очередь сердечек) — пара всё равно собирается.
    await _save(sm, uid, old, dress, extra)

    body = await _duel(api, uid, fresh)

    assert {body["left"]["id"], body["right"]["id"]} == {fresh, old}
    assert body["left"]["pictures"] and body["right"]["title"]


async def test_no_pair_when_price_too_far_or_too_few_saved(
    api: httpx.AsyncClient, sm: SM, shop_on: None
) -> None:
    uid = await _user(sm, "+79995553002")
    st = await _store(sm)
    pricey = await _product(sm, st, "pricey", price=5000)  # 5000 / 3000 > 1.5
    a = await _product(sm, st, "a", cat="DRESSES_MIDI")
    b = await _product(sm, st, "b", cat="DRESSES_MIDI")
    fresh = await _product(sm, st, "fresh", price=3000)
    await _save(sm, uid, pricey, a, b)
    assert await _duel(api, uid, fresh) is None

    uid2 = await _user(sm, "+79995553003")
    near = await _product(sm, st, "near", price=3200)
    await _save(sm, uid2, near)  # вместе со свежей две вещи, а нужно четыре
    assert await _duel(api, uid2, fresh) is None


async def test_pair_never_repeats(api: httpx.AsyncClient, sm: SM, shop_on: None) -> None:
    uid = await _user(sm, "+79995553004")
    st = await _store(sm)
    p1 = await _product(sm, st, "p1", price=3100)
    p2 = await _product(sm, st, "p2", price=2900)
    d = await _product(sm, st, "d", cat="DRESSES_MIDI")
    fresh = await _product(sm, st, "fresh", price=3000)
    await _save(sm, uid, p1, p2, d)

    first = await _duel(api, uid, fresh)
    second = await _duel(api, uid, fresh)
    third = await _duel(api, uid, fresh)

    pair1 = {first["left"]["id"], first["right"]["id"]}
    pair2 = {second["left"]["id"], second["right"]["id"]}
    assert pair1 != pair2 and fresh in pair1 and fresh in pair2
    assert third is None


async def test_sold_out_and_foreign_saved_are_not_used(
    api: httpx.AsyncClient, sm: SM, shop_on: None
) -> None:
    uid = await _user(sm, "+79995553005")
    other = await _user(sm, "+79995553006")
    st = await _store(sm)
    gone = await _product(sm, st, "gone", price=3000)
    theirs = await _product(sm, st, "theirs", price=3000)
    a = await _product(sm, st, "a", cat="DRESSES_MIDI")
    b = await _product(sm, st, "b", cat="DRESSES_MIDI")
    c = await _product(sm, st, "c", cat="DRESSES_MIDI")
    fresh = await _product(sm, st, "fresh", price=3000)
    await _save(sm, uid, gone, a, b, c)
    await _save(sm, other, theirs)
    async with sm() as s, s.begin():
        await s.execute(
            update(ShopProduct)
            .where(ShopProduct.id == gone)
            .values(status=ShopProductStatus.SOLD_OUT)
        )

    assert await _duel(api, uid, fresh) is None


async def test_duel_needs_fresh_and_is_behind_the_flag(
    api: httpx.AsyncClient, sm: SM, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "shop_feed_enabled", True)
    uid = await _user(sm, "+79995553007")
    assert (await api.get("/shop/duel", headers=_auth(uid))).status_code == 422
    too_many = "&".join(f"fresh={i}" for i in range(1, 12))
    assert (await api.get(f"/shop/duel?{too_many}", headers=_auth(uid))).status_code == 422
    monkeypatch.setattr(get_settings(), "shop_feed_enabled", False)
    assert (await api.get("/shop/duel?fresh=1", headers=_auth(uid))).status_code == 404
