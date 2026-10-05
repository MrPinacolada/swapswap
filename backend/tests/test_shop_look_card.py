"""Карточка образа в колоде Shop (05.10, холст кадры 12–13): образ из своих вещей и товаров
магазина, хотя бы одна вещь из сохранённых; «Примерить в гардеробе» уносит товары в шкаф и
сохраняет образ.
"""

from __future__ import annotations

import io
from typing import Any

import httpx
import pytest
from PIL import Image
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import get_settings
from app.core.security import create_access_token
from app.models.category import Category
from app.models.enums import (
    LookSlot,
    ShopNetwork,
    ShopPlacement,
    ShopProductStatus,
    WardrobeSourceType,
)
from app.models.look_item import LookItem
from app.models.shop import ShopFavorite, ShopProduct, ShopStore
from app.models.user import User
from app.models.wardrobe_item import WardrobeItem
from app.services.shop_look_card import Member, card_title
from app.services.storage import MemoryStorageProvider

SM = async_sessionmaker[AsyncSession]


def _auth(user_id: int) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_access_token(user_id)}"}


def _m(kind: str, title: str) -> Member:
    return Member(
        slot=LookSlot.TOP,
        kind=kind,
        wardrobe_item_id=None,
        product=None,
        photo_url=None,
        title=title,
    )  # type: ignore[arg-type]


def test_title_follows_the_canvas() -> None:
    assert (
        card_title([_m("own", "Джемпер голубой"), _m("saved", "Джинсы"), _m("saved", "Кардиган")])
        == "Твой джемпер и две вещи из сохранённых"
    )
    assert (
        card_title([_m("saved", "Джинсы прямые"), _m("shop", "Джемпер"), _m("shop", "Кардиган")])
        == "Джинсы из сохранённых и две вещи к ним"
    )
    assert card_title([_m("own", "Юбка"), _m("shop", "Блузка")]) == "Твоя юбка и одна вещь из Shop"
    assert card_title(
        [_m("own", "Чёрные ботильоны"), _m("saved", "Брюки"), _m("shop", "Куртка")]
    ) == ("Твои ботильоны и две вещи к ним")
    assert card_title([_m("saved", "Платье"), _m("shop", "Жакет")]) == (
        "Платье из сохранённых и одна вещь к нему"
    )


@pytest.fixture
def on(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_settings(), "shop_feed_enabled", True)
    monkeypatch.setattr(get_settings(), "wardrobe_enabled", True)


def _jpeg() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (240, 320), (120, 140, 200)).save(buf, "JPEG")
    return buf.getvalue()


async def _world(sm: SM, storage: MemoryStorageProvider, phone: str) -> tuple[int, dict[str, int]]:
    async with sm() as s, s.begin():
        for key, group in (("JEANS_STRAIGHT", "BOTTOMS"), ("TOPS_JUMPERS", "TOPS")):
            if (await s.scalar(select(Category).where(Category.key == key))) is None:
                s.add(Category(key=key, name=key, base_price_points=9, group_key=group))
        u = User(phone=phone, name="Аня", city="Москва")
        st = ShopStore(
            connector_key=f"admitad_{phone[-4:]}",
            network=ShopNetwork.ADMITAD,
            ready_for_feed=True,
            external_id=phone[-4:],
            name="Befree",
            placement=ShopPlacement.MAIN,
            enabled=True,
        )
        s.add_all([u, st])
        await s.flush()
        ids: dict[str, int] = {}
        for key, cat, title in (
            ("jeans", "JEANS_STRAIGHT", "Джинсы прямые"),
            ("jumper", "TOPS_JUMPERS", "Джемпер с шерстью"),
        ):
            pkey = f"shop/{st.id}/{key}/0.jpg"
            await storage.put(pkey, _jpeg(), "image/jpeg")
            p = ShopProduct(
                store_id=st.id,
                external_key=f"{key}-{phone}",
                title=title,
                category_key=cat,
                price=3000,
                pictures=[{"src": f"https://cdn.example/{key}.jpg", "preview_key": pkey}],
                out_url="https://ad.example/g/?subid={subid}",
                status=ShopProductStatus.ACTIVE,
            )
            s.add(p)
            await s.flush()
            ids[key] = p.id
        return u.id, ids


async def _save(sm: SM, uid: int, pid: int) -> None:
    async with sm() as s, s.begin():
        s.add(ShopFavorite(user_id=uid, product_id=pid, saved_price=3000))


async def test_no_saved_in_stock_no_card(
    api: httpx.AsyncClient, sm: SM, mem_storage: MemoryStorageProvider, on: None
) -> None:
    uid, _ids = await _world(sm, mem_storage, "+79995556001")
    r = await api.get("/shop/look-card", headers=_auth(uid))
    assert r.status_code == 200 and r.json() is None


async def test_card_mixes_saved_with_shop_by_taste(
    api: httpx.AsyncClient, sm: SM, mem_storage: MemoryStorageProvider, on: None
) -> None:
    uid, ids = await _world(sm, mem_storage, "+79995556002")
    await _save(sm, uid, ids["jeans"])

    r = await api.get("/shop/look-card", headers=_auth(uid))

    body: dict[str, Any] = r.json()
    assert r.status_code == 200 and body is not None
    kinds = {m["kind"] for m in body["members"]}
    assert "saved" in kinds and "own" not in kinds
    saved = next(m for m in body["members"] if m["kind"] == "saved")
    assert saved["product"]["id"] == ids["jeans"] and saved["photo_url"]
    assert body["title"].startswith("Джинсы из сохранённых и")
    assert body["kicker"].startswith("Собрали образ на ")


async def test_apply_saves_look_and_products_then_card_does_not_repeat(
    api: httpx.AsyncClient,
    sm: SM,
    mem_storage: MemoryStorageProvider,
    bg_enqueued: list[int],
    on: None,
) -> None:
    uid, ids = await _world(sm, mem_storage, "+79995556003")
    await _save(sm, uid, ids["jeans"])
    card = (await api.get("/shop/look-card", headers=_auth(uid))).json()
    members = [
        {"slot": m["slot"], "product_id": m["product"]["id"]}
        if m["product"]
        else {"slot": m["slot"], "wardrobe_item_id": m["wardrobe_item_id"]}
        for m in card["members"]
    ]

    r = await api.post(
        "/shop/look-card/apply",
        headers=_auth(uid),
        json={"members": members, "title": card["title"], "signature": card["signature"]},
    )

    assert r.status_code == 200, r.text
    out = r.json()
    assert out["added"] == len(members)
    async with sm() as s:
        items = (await s.scalars(select(WardrobeItem).where(WardrobeItem.user_id == uid))).all()
        in_look = (
            await s.scalars(select(LookItem).where(LookItem.look_id == out["look_id"]))
        ).all()
    assert {wi.shop_product_id for wi in items} == {m["product_id"] for m in members}
    assert len(in_look) == len(members)
    # Тот же состав карточкой больше не приходит.
    again = (await api.get("/shop/look-card", headers=_auth(uid))).json()
    assert again is None or again["signature"] != card["signature"]


async def test_apply_rejects_a_member_without_a_thing(
    api: httpx.AsyncClient, sm: SM, mem_storage: MemoryStorageProvider, on: None
) -> None:
    uid, _ids = await _world(sm, mem_storage, "+79995556004")
    r = await api.post(
        "/shop/look-card/apply",
        headers=_auth(uid),
        json={"members": [{"slot": "TOP"}], "title": "x", "signature": "x"},
    )
    assert r.status_code == 422 and r.json()["error"] == "look_member_invalid"


async def test_look_card_is_behind_the_wardrobe_flag(
    api: httpx.AsyncClient,
    sm: SM,
    mem_storage: MemoryStorageProvider,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(get_settings(), "shop_feed_enabled", True)
    monkeypatch.setattr(get_settings(), "wardrobe_enabled", False)
    uid, _ids = await _world(sm, mem_storage, "+79995556005")
    assert (await api.get("/shop/look-card", headers=_auth(uid))).status_code == 404


async def test_apply_checks_cap_and_ownership_before_any_download(
    api: httpx.AsyncClient,
    sm: SM,
    mem_storage: MemoryStorageProvider,
    monkeypatch: pytest.MonkeyPatch,
    on: None,
) -> None:
    """Security 05.10, M-1: отказ на капе или на чужой вещи не качает кадры и не пишет в шкаф."""
    from app.services import wardrobe_service

    calls: list[int] = []

    async def spy(*_a: Any, **kw: Any) -> Any:
        calls.append(kw["product"].id)
        raise AssertionError("скачивание до проверок")

    monkeypatch.setattr(wardrobe_service, "add_shop_product", spy)
    uid, ids = await _world(sm, mem_storage, "+79995556006")
    other, _ = await _world(sm, mem_storage, "+79995556007")
    async with sm() as s, s.begin():
        foreign = WardrobeItem(
            user_id=other,
            title="Чужая",
            group_key="TOPS",
            source_type=WardrobeSourceType.OWN,
            original_photo_key="w/x.jpg",
        )
        s.add(foreign)
        await s.flush()
        foreign_id = foreign.id

    r = await api.post(
        "/shop/look-card/apply",
        headers=_auth(uid),
        json={
            "title": "x",
            "members": [
                {"slot": "BOTTOM", "product_id": ids["jeans"]},
                {"slot": "TOP", "wardrobe_item_id": foreign_id},
            ],
        },
    )
    assert r.status_code == 404 and calls == []

    monkeypatch.setattr(get_settings(), "wardrobe_max_looks", 0)
    r = await api.post(
        "/shop/look-card/apply",
        headers=_auth(uid),
        json={"title": "x", "members": [{"slot": "BOTTOM", "product_id": ids["jeans"]}]},
    )
    assert r.status_code == 422 and r.json()["error"] == "wardrobe_looks_full" and calls == []


async def test_huge_ids_are_422_not_500(
    api: httpx.AsyncClient, sm: SM, mem_storage: MemoryStorageProvider, on: None
) -> None:
    """Security 05.10, L-1."""
    uid, _ids = await _world(sm, mem_storage, "+79995556008")
    big = 2**70
    r = await api.post(
        "/shop/look-card/apply",
        headers=_auth(uid),
        json={"title": "x", "members": [{"slot": "TOP", "product_id": big}]},
    )
    assert r.status_code == 422
    assert (await api.get(f"/shop/duel?fresh={big}", headers=_auth(uid))).status_code == 422
