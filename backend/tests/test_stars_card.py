"""SWAP 2.0, волна 3 (`14-wave3-spec.md` 1.6, 1.10): карта знака `GET /stars/card`.

- «Из твоего» — только её вещи, со счётом под знак; своя — с меткой, из магазина — без;
- Z2а (вещей нет) и Z2б (есть, под знак ничего);
- «Не хватает» — без смахнутого, в её размере, в цвете знака, мимо «избегать» знака и её
  «не хочу»; подпись в родительном с материалом;
- даты в ответе нет; кэш с отпечатком меняется вместе со Шкафом.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import get_settings
from app.core.security import create_access_token
from app.models.category import Category
from app.models.enums import (
    ItemSize,
    ShopNetwork,
    ShopPlacement,
    ShopProductStatus,
    WardrobeSourceType,
)
from app.models.shop import ShopProduct, ShopSku, ShopStore, ShopSwipeLeft
from app.models.shop_product_features import SOURCE_SONNET, ShopProductFeatures
from app.models.user import User
from app.models.wardrobe_item import WardrobeItem
from app.services import stars_card

SM = async_sessionmaker[AsyncSession]
SIGN = "scorpio"  # цвета: чёрный, тёмно-синий, бордо…; «избегать» — пастель, неон


def _auth(uid: int) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_access_token(uid)}"}


@pytest.fixture(autouse=True)
def _flags(monkeypatch: pytest.MonkeyPatch) -> None:
    s = get_settings()
    monkeypatch.setattr(s, "new_accent_enabled", True)
    monkeypatch.setattr(s, "shop_feed_enabled", True)


async def _user(sm: SM, phone: str, *, sign: str | None = SIGN) -> int:
    async with sm() as s, s.begin():
        u = User(
            phone=phone,
            city="Казань",
            birth_day=5,
            birth_month=11,
            birth_year=1994,
            sun_sign=sign,
            venus_sign="libra" if sign else None,
            size_bottom=ItemSize.APPAREL_44.value,
        )
        s.add(u)
        await s.flush()
        return u.id


async def _own(sm: SM, uid: int, *, own: bool = True, **attrs: object) -> int:
    async with sm() as s, s.begin():
        wi = WardrobeItem(
            user_id=uid,
            source_type=WardrobeSourceType.OWN if own else WardrobeSourceType.SHOP_PRODUCT,
            original_photo_key=f"wardrobe/{uid}/{len(attrs)}-{own}.jpg",
            group_key="TOPS",
            category_key="TOPS_SWEATERS",
            visual_attrs=dict(attrs),
        )
        s.add(wi)
        await s.flush()
        return wi.id


async def _store(sm: SM) -> int:
    async with sm() as s, s.begin():
        s.add(Category(key="BOTTOMS_SKIRTS", name="Юбки", base_price_points=9, group_key="BOTTOMS"))
        st = ShopStore(
            connector_key="admitad_a",
            network=ShopNetwork.ADMITAD,
            ready_for_feed=True,
            external_id="1",
            name="Магазин",
            placement=ShopPlacement.MAIN,
            enabled=True,
        )
        s.add(st)
        await s.flush()
        return st.id


async def _skirt(
    sm: SM, store: int, key: str, *, color: str, material: str | None, size: ItemSize
) -> int:
    src = f"https://cdn.example/{key}.jpg"
    async with sm() as s, s.begin():
        p = ShopProduct(
            store_id=store,
            external_key=key,
            title=f"Юбка {key}",
            category_key="BOTTOMS_SKIRTS",
            price=4990,
            pictures=[src],
            out_url="https://ad.example/g/?subid={subid}",
            status=ShopProductStatus.ACTIVE,
            available=True,
            first_seen_at=datetime.now(UTC) - timedelta(hours=1),
            frame_analysis={
                "v": 1,
                "order": [src],
                "confidence": 0.9,
                "frames": {src: {"packshot_fit": 3, "tryon_fit": 1}},
            },
        )
        s.add(p)
        await s.flush()
        s.add(ShopSku(product_id=p.id, external_id=f"{key}-1", size_label="44", size=size, stock=2))
        s.add(
            ShopProductFeatures(
                product_id=p.id,
                store_id=store,
                source=SOURCE_SONNET,
                color_primary=color,
                color_confidence=0.9,
                material_look=material,
                attrs_confidence=0.9,
            )
        )
        return p.id


def test_missing_caption_genitive_and_material() -> None:
    assert stars_card.missing_caption("BOTTOMS_SKIRTS", "LEATHER") == "Не хватает кожаной юбки"
    assert stars_card.missing_caption("TOPS_SWEATERS", "KNIT") == "Не хватает вязаного свитера"
    assert stars_card.missing_caption("FOOTWEAR_BOOTS", "SUEDE") == "Не хватает замшевых ботинок"
    assert stars_card.missing_caption("DRESSES_DRESSES", None) == "Не хватает платья"
    assert stars_card.missing_caption("KIDS_TOYS", None) is None


async def test_card_needs_a_sign_and_the_2_0_flag(api: httpx.AsyncClient, sm: SM) -> None:
    uid = await _user(sm, "+79990095001", sign=None)
    assert (await api.get("/stars/card", headers=_auth(uid))).status_code == 409
    s = get_settings()
    s.new_accent_enabled = False
    try:
        assert (await api.get("/stars/card", headers=_auth(uid))).status_code == 404
    finally:
        s.new_accent_enabled = True


async def test_empty_wardrobe_is_z2a_without_a_date(api: httpx.AsyncClient, sm: SM) -> None:
    uid = await _user(sm, "+79990095002")
    r = await api.get("/stars/card", headers=_auth(uid))
    assert r.status_code == 200
    card = r.json()
    assert card["wardrobe_empty"] and card["items"] == [] and card["missing"] is None
    assert card["name"] == "Скорпион" and card["venus"] == "Венера в Весах"
    assert card["dates"].startswith("С ") and card["venus_line"]
    raw = json.dumps(card, ensure_ascii=False)
    assert "1994" not in raw and "birth" not in raw


async def test_items_are_hers_scored_under_the_sign(api: httpx.AsyncClient, sm: SM) -> None:
    uid = await _user(sm, "+79990095003")
    leather = await _own(sm, uid, color_primary="BLACK", material_look="LEATHER")
    shop = await _own(sm, uid, own=False, color_primary="BLACK", material_look="LEATHER")
    pastel = await _own(sm, uid, color_primary="PINK", material_look="PLAIN")
    card = (await api.get("/stars/card", headers=_auth(uid))).json()
    got = {it["id"]: it["own"] for it in card["items"]}
    assert got.get(leather) is True and pastel not in got
    assert got[shop] is False  # из магазина — без метки «Твоя»
    assert not card["wardrobe_empty"]


async def test_nothing_under_the_sign_is_z2b(api: httpx.AsyncClient, sm: SM) -> None:
    uid = await _user(sm, "+79990095004")
    await _own(sm, uid, color_primary="PINK", material_look="PLAIN")
    card = (await api.get("/stars/card", headers=_auth(uid))).json()
    assert card["items"] == [] and card["wardrobe_empty"] is False
    assert card["closest"] is None  # ничего хоть немного в духе знака — строки нет


async def test_closest_only_in_z2b_above_near_and_follows_wardrobe(
    api: httpx.AsyncClient, sm: SM
) -> None:
    """Волна 4, шаг 8: «Покажу, что в твоих вещах ближе всего» — её своя вещь с лучшим счётом,
    только в Z2б и только не ниже `near`; кэш карты меняется вместе со Шкафом."""
    uid = await _user(sm, "+79990095009")
    await _own(sm, uid, color_primary="PINK", material_look="PLAIN")
    # Из магазина и ближе — но «ближе всего» только из её своих.
    await _own(sm, uid, own=False, color_primary="BEIGE", material_look="LEATHER")
    first = (await api.get("/stars/card", headers=_auth(uid))).json()
    assert first["items"] == [] or all(not it["own"] for it in first["items"])
    assert first["closest"] is None

    black = await _own(sm, uid, color_primary="BLACK", material_look="PLAIN")  # цвет знака
    card = (await api.get("/stars/card", headers=_auth(uid))).json()
    assert card["items"] == []
    assert card["closest"] is not None
    assert card["closest"]["id"] == black and card["closest"]["own"] is True

    await _own(sm, uid, color_primary="BLACK", material_look="LEATHER")  # под знак — Z2 полная
    full = (await api.get("/stars/card", headers=_auth(uid))).json()
    assert full["items"] and full["closest"] is None


async def test_missing_hero_respects_size_skip_sign_and_her_avoid(
    api: httpx.AsyncClient, sm: SM
) -> None:
    uid = await _user(sm, "+79990095005")
    await _own(sm, uid, color_primary="PINK", material_look="PLAIN")  # верх есть, низа нет
    store = await _store(sm)
    hero = await _skirt(sm, store, "a", color="BLACK", material="LEATHER", size=ItemSize.APPAREL_44)
    await _skirt(sm, store, "bb", color="PINK", material="LEATHER", size=ItemSize.APPAREL_44)
    await _skirt(sm, store, "ccc", color="BLACK", material="LEATHER", size=ItemSize.APPAREL_48)
    card = (await api.get("/stars/card", headers=_auth(uid))).json()
    assert card["missing"]["caption"] == "Не хватает кожаной юбки"
    assert card["missing"]["product"]["id"] == hero

    # Смахнула — героя нет (пастель — не цвет знака, чужой размер — не её).
    async with sm() as s, s.begin():
        s.add(
            ShopSwipeLeft(user_id=uid, product_id=hero, until=datetime.now(UTC) + timedelta(days=3))
        )
    await stars_card.forget(None, uid)
    async with sm() as s, s.begin():  # отпечаток Шкафа меняется — кэш не мешает
        await s.get(User, uid)
    await _own(sm, uid, color_primary="PINK", material_look="PLAIN")
    card = (await api.get("/stars/card", headers=_auth(uid))).json()
    assert card["missing"] is None


async def test_hero_comes_from_the_catalog_even_when_she_saved_something(
    api: httpx.AsyncClient, sm: SM
) -> None:
    """Гейт tester 21.10 (M-3): сохранённое шло первой ступенью добора без порядка по знаку,
    отсеивалось палитрой целиком — и у самых активных героя не было."""
    from app.models.shop import ShopFavorite

    uid = await _user(sm, "+79990095009")
    await _own(sm, uid, color_primary="PINK", material_look="PLAIN")  # верх есть, низа нет
    store = await _store(sm)
    saved = await _skirt(sm, store, "s", color="PINK", material="PLAIN", size=ItemSize.APPAREL_44)
    hero = await _skirt(sm, store, "h", color="BLACK", material="LEATHER", size=ItemSize.APPAREL_44)
    async with sm() as s, s.begin():
        s.add(ShopFavorite(user_id=uid, product_id=saved, saved_price=4990))
    card = (await api.get("/stars/card", headers=_auth(uid))).json()
    assert card["missing"] is not None and card["missing"]["product"]["id"] == hero


async def test_account_delete_wipes_signs_and_both_caches(api: httpx.AsyncClient, sm: SM) -> None:
    from redis.asyncio import Redis

    from app.services import style_service

    uid = await _user(sm, "+79990095006")
    h = _auth(uid)
    await api.put("/style/answers", headers=h, json={"avoid": ["mini"]})
    assert (await api.get("/stars/card", headers=h)).status_code == 200
    r = Redis.from_url(get_settings().redis_url, decode_responses=True)
    try:
        assert await r.exists(style_service.lens_key(uid), stars_card.card_key(uid)) == 2
        assert (await api.delete("/users/me", headers=h)).status_code == 204
        assert await r.exists(style_service.lens_key(uid), stars_card.card_key(uid)) == 0
    finally:
        await r.aclose()
    async with sm() as s:
        u = await s.get(User, uid)
        assert u is not None
        assert (u.birth_day, u.birth_year, u.sun_sign, u.venus_sign) == (None, None, None, None)
