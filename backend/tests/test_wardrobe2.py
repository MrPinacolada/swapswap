"""Шкаф 2.0, данные волны 2 (`11-wave2-spec.md` шаги 1–2, 3.3, 6.2).

Приёмка:
- свои = только `OWN` без отданных: чужие снимки Даром и товары магазинов не попадают ни в «Мои»
  (`?source=own`), ни в счётчик, ни в ступень;
- `GET /wardrobe/home`: ступень 0 / 1–2 / 3+, места образа входа, лесенка, строка «не хватает»
  только про группу, которой у неё нет;
- полка образов: потолка нет, без `limit` — не больше `LOOKS_PAGE_MAX`, страницы по `cursor`;
  `LookRead` знает происхождение («Понравился» / «Собран»), знак сумки и вид кадра;
- сохранённое знает категорию и «В образах · N»;
- «✓ Твой размер M есть» — только когда мерка известна и SKU в наличии;
- строка «почему» на ленте — только когда вещь закрывает пустое место образа на полке.
"""

from __future__ import annotations

from typing import Any

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import get_settings
from app.core.security import create_access_token
from app.models.category import Category
from app.models.enums import LookSlot, WardrobeSourceType
from app.models.look import Look
from app.models.look_item import LookItem
from app.models.shop import ShopFavorite, ShopSku
from app.models.user import User
from app.models.wardrobe_item import WardrobeItem
from app.services import look_service, wardrobe_home
from tests.test_shop_api import _seed_shop

SM = async_sessionmaker[AsyncSession]


def _auth(uid: int) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_access_token(uid)}"}


@pytest.fixture
def on(monkeypatch: pytest.MonkeyPatch) -> None:
    s = get_settings()
    monkeypatch.setattr(s, "wardrobe_enabled", True)
    monkeypatch.setattr(s, "shop_feed_enabled", True)


async def _user(sm: SM, phone: str, **kw: Any) -> int:
    async with sm() as s, s.begin():
        u = User(phone=phone, name="Аня", city="Казань", **kw)
        s.add(u)
        await s.flush()
        return u.id


async def _categories(sm: SM) -> None:
    async with sm() as s, s.begin():
        for key, group in (
            ("TOPS_SWEATERS", "TOPS"),
            ("BOTTOMS_JEANS", "BOTTOMS"),
            ("BOTTOMS_SKIRTS", "BOTTOMS"),
            ("OUTERWEAR_COATS", "OUTERWEAR"),
        ):
            if await s.scalar(select(Category.id).where(Category.key == key)) is None:
                s.add(Category(key=key, name=key, group_key=group))


async def _item(
    sm: SM,
    uid: int,
    *,
    source: WardrobeSourceType = WardrobeSourceType.OWN,
    group: str = "TOPS",
    category: str | None = "TOPS_SWEATERS",
    shop_product_id: int | None = None,
) -> int:
    async with sm() as s, s.begin():
        wi = WardrobeItem(
            user_id=uid,
            source_type=source,
            original_photo_key=f"wardrobe/{uid}-{group}.jpg",
            group_key=group,
            category_key=category,
            shop_product_id=shop_product_id,
        )
        s.add(wi)
        await s.flush()
        return wi.id


async def _look(sm: SM, uid: int, members: list[tuple[int, LookSlot]], **kw: Any) -> int:
    async with sm() as s, s.begin():
        look = Look(user_id=uid, **kw)
        s.add(look)
        await s.flush()
        for wid, slot in members:
            s.add(LookItem(look_id=look.id, wardrobe_item_id=wid, slot=slot))
        return look.id


# ── Свои = только OWN ─────────────────────────────────────────────────────────────────────────


# ── Ступени ──────────────────────────────────────────────────────────────────────────────────


async def test_empty_wardrobe_shows_the_entry_look_slots(
    api: httpx.AsyncClient, sm: SM, on: None
) -> None:
    await _categories(sm)
    uid = await _user(sm, "+79995581003")
    coat = await _item(
        sm,
        uid,
        source=WardrobeSourceType.SHOP_PRODUCT,
        group="OUTERWEAR",
        category="OUTERWEAR_COATS",
    )
    skirt = await _item(
        sm, uid, source=WardrobeSourceType.SHOP_PRODUCT, group="BOTTOMS", category="BOTTOMS_SKIRTS"
    )
    await _look(sm, uid, [(skirt, LookSlot.BOTTOM), (coat, LookSlot.OUTERWEAR)], kind="onboarding")

    home = (await api.get("/wardrobe/home", headers=_auth(uid))).json()

    assert (home["stage"], home["own_count"], home["looks_total"]) == ("empty", 0, 1)
    assert [(x["group_key"], x["label"], x["item"]["id"]) for x in home["first_slots"]] == [
        ("OUTERWEAR", "Сними своё пальто", coat),
        ("BOTTOMS", "Сними свою юбку", skirt),
    ]
    assert home["ladder"] is None and home["missing"] is None


async def test_hidden_entry_look_gives_no_slots(api: httpx.AsyncClient, sm: SM, on: None) -> None:
    await _categories(sm)
    uid = await _user(sm, "+79995581004")
    top = await _item(sm, uid, source=WardrobeSourceType.SHOP_PRODUCT)
    from datetime import UTC, datetime

    await _look(sm, uid, [(top, LookSlot.TOP)], kind="onboarding", hidden_at=datetime.now(UTC))
    home = (await api.get("/wardrobe/home", headers=_auth(uid))).json()
    assert home["stage"] == "empty" and home["first_slots"] is None


async def test_one_or_two_own_items_show_the_ladder(
    api: httpx.AsyncClient, sm: SM, on: None
) -> None:
    await _categories(sm)
    uid = await _user(sm, "+79995581005")
    await _item(sm, uid)  # свитер — верх есть, не хватает низа

    home = (await api.get("/wardrobe/home", headers=_auth(uid))).json()

    assert home["stage"] == "few"
    ladder = home["ladder"]
    assert (ladder["need"], ladder["title"], ladder["missing_line"]) == (
        1,
        "Ещё одна вещь, и образ будет весь твой",
        "Не хватает низа",
    )
    assert len(ladder["items"]) == 1


def test_ladder_is_gone_once_a_skeleton_is_own() -> None:
    top = WardrobeItem(group_key="TOPS")
    bottom = WardrobeItem(group_key="BOTTOMS")
    assert wardrobe_home.ladder_for([top, bottom]) is None
    two = wardrobe_home.ladder_for([WardrobeItem(group_key="FOOTWEAR")])
    assert two is not None and two.need == 2


def test_shoot_labels_agree_in_gender() -> None:
    assert wardrobe_home.shoot_label("свитер") == "Сними свой свитер"
    assert wardrobe_home.shoot_label("юбка") == "Сними свою юбку"
    assert wardrobe_home.shoot_label("пальто") == "Сними своё пальто"
    assert wardrobe_home.shoot_label("джинсы") == "Сними свои джинсы"


def test_missing_text_uses_the_dative_and_skips_unknown_words() -> None:
    coat = WardrobeItem(category_key="OUTERWEAR_COATS")
    # Холст 13к: «К твоему бежевому пальто · её не хватало» — «её» про сумку, род ТОВАРА.
    assert wardrobe_home._missing_text(coat, "BAGS") == (
        "К пальто не хватает сумки",
        "Сумка к пальто",
        "К твоему пальто",
        "её не хватало",
    )
    sweater = WardrobeItem(category_key="TOPS_SWEATERS")
    assert wardrobe_home._missing_text(sweater, "OUTERWEAR") == (
        "К свитеру не хватает верхнего слоя",
        "Верхний слой к свитеру",
        "К твоему свитеру",
        "его не хватало",
    )
    assert wardrobe_home._missing_text(WardrobeItem(category_key=None), "BAGS") is None


def test_pair_for_own_items_only() -> None:
    sweater = WardrobeItem(
        source_type=WardrobeSourceType.OWN, group_key="TOPS", category_key="TOPS_SWEATERS"
    )
    p = wardrobe_home.pair_for(sweater)
    assert p is not None
    assert (p.groups, p.line, p.title, p.reason) == (
        ("BOTTOMS", "FOOTWEAR"),
        "Низ и обувь к этому свитеру",
        "Низ и обувь к свитеру",
        "К твоему свитеру",
    )
    skirt = WardrobeItem(
        source_type=WardrobeSourceType.OWN, group_key="BOTTOMS", category_key="BOTTOMS_SKIRTS"
    )
    assert wardrobe_home.pair_for(skirt).line == "Верх и обувь к этой юбке"  # type: ignore[union-attr]
    jeans = WardrobeItem(
        source_type=WardrobeSourceType.OWN, group_key="BOTTOMS", category_key="BOTTOMS_JEANS"
    )
    assert wardrobe_home.pair_for(jeans).reason == "К твоим джинсам"  # type: ignore[union-attr]
    shop = WardrobeItem(
        source_type=WardrobeSourceType.SHOP_PRODUCT, group_key="TOPS", category_key="TOPS_SWEATERS"
    )
    assert wardrobe_home.pair_for(shop) is None


async def test_feed_groups_narrow_to_the_group(api: httpx.AsyncClient, sm: SM, on: None) -> None:
    ids = await _seed_shop(sm)  # a2 — пальто (OUTERWEAR), a1/a3/a4 — платья (DRESSES)
    uid = await _user(sm, "+79995581013")
    r = await api.get("/shop/feed", headers=_auth(uid), params={"groups": "OUTERWEAR", "limit": 20})
    assert r.status_code == 200, r.text
    assert [it["id"] for it in r.json()["items"]] == [ids["a2"]]
    bad = await api.get("/shop/feed", headers=_auth(uid), params={"groups": "SOCKS"})
    assert bad.status_code == 422
    # «Похожие» (13ж): тот же атомик, что у товара, без самого товара.
    sim = await api.get("/shop/feed", headers=_auth(uid), params={"similar_to": ids["a1"]})
    got = [it["id"] for it in sim.json()["items"]]
    assert ids["a1"] not in got and ids["a3"] in got and ids["a2"] not in got


async def test_full_wardrobe_without_shop_has_no_missing_line(
    api: httpx.AsyncClient, sm: SM, on: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "shop_feed_enabled", False)
    await _categories(sm)
    uid = await _user(sm, "+79995581006")
    for _ in range(3):
        await _item(sm, uid)
    home = (await api.get("/wardrobe/home", headers=_auth(uid))).json()
    assert (home["stage"], home["own_count"], home["missing"]) == ("full", 3, None)


# ── Полка образов ────────────────────────────────────────────────────────────────────────────


async def test_look_read_knows_origin_shop_sign_and_frame(
    api: httpx.AsyncClient, sm: SM, on: None
) -> None:
    await _categories(sm)
    uid = await _user(sm, "+79995581007")
    own = await _item(sm, uid)
    shop = await _item(sm, uid, source=WardrobeSourceType.SHOP_PRODUCT, group="BOTTOMS")
    daily = await _look(sm, uid, [(own, LookSlot.TOP)], kind="daily")
    from datetime import date

    async with sm() as s, s.begin():
        src = await s.get(Look, daily)
        assert src is not None
        src.daily_on = date(2026, 10, 14)
    liked = await _look(
        sm,
        uid,
        [(own, LookSlot.TOP), (shop, LookSlot.BOTTOM)],
        src_look_id=daily,
        tryon_result_key="tryon/x.jpg",
    )
    built = await _look(sm, uid, [(own, LookSlot.TOP)], title="На выпускной")

    rows = {x["id"]: x for x in (await api.get("/wardrobe/looks", headers=_auth(uid))).json()}

    assert set(rows) == {liked, built}
    assert (rows[liked]["origin"], rows[liked]["liked_kind"], rows[liked]["has_shop"]) == (
        "liked",
        "daily",
        True,
    )
    assert rows[liked]["frame"] == "tryon" and rows[liked]["liked_at"]
    assert (rows[built]["origin"], rows[built]["has_shop"], rows[built]["frame"]) == (
        "built",
        False,
        "flat",
    )
    assert rows[built]["liked_at"] is None and rows[built]["created_at"]


async def test_looks_are_paged_and_capped_without_limit(
    api: httpx.AsyncClient, sm: SM, on: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(look_service, "LOOKS_PAGE_MAX", 4)
    uid = await _user(sm, "+79995581008")
    ids = [await _look(sm, uid, []) for _ in range(6)]
    newest_first = ids[::-1]

    everything = [x["id"] for x in (await api.get("/wardrobe/looks", headers=_auth(uid))).json()]
    assert everything == newest_first[:4]
    first = [x["id"] for x in (await api.get("/wardrobe/looks?limit=2", headers=_auth(uid))).json()]
    assert first == newest_first[:2]
    second = await api.get(f"/wardrobe/looks?limit=2&cursor={first[-1]}", headers=_auth(uid))
    assert [x["id"] for x in second.json()] == newest_first[2:4]


# ── Сохранённое ──────────────────────────────────────────────────────────────────────────────


async def test_saved_products_know_category_and_looks_count(
    api: httpx.AsyncClient, sm: SM, on: None
) -> None:
    ids = await _seed_shop(sm)
    uid = await _user(sm, "+79995581009")
    async with sm() as s, s.begin():
        s.add(ShopFavorite(user_id=uid, product_id=ids["a2"], saved_price=12990))
        s.add(ShopFavorite(user_id=uid, product_id=ids["a3"], saved_price=2990))
    # Её вещь из магазина («В шкаф» → `OWN`): только такая зажигает `in_wardrobe` (гейт 26.10,
    # tester M-7), а образы считаются по товару при любом типе строки.
    coat = await _item(
        sm,
        uid,
        source=WardrobeSourceType.OWN,
        group="OUTERWEAR",
        category="OUTERWEAR_COATS",
        shop_product_id=ids["a2"],
    )
    await _look(sm, uid, [(coat, LookSlot.OUTERWEAR)])
    await _look(sm, uid, [(coat, LookSlot.OUTERWEAR)])
    await _look(sm, uid, [(coat, LookSlot.OUTERWEAR)], kind="daily", daily_on=None)

    rows = (await api.get("/favorites/all", headers=_auth(uid))).json()
    by_id = {r["product"]["id"]: r["product"] for r in rows}
    assert (by_id[ids["a2"]]["category_key"], by_id[ids["a2"]]["looks_count"]) == (
        "OUTERWEAR_COATS",
        3,
    )
    assert by_id[ids["a2"]]["in_wardrobe"] is True
    assert (by_id[ids["a3"]]["looks_count"], by_id[ids["a3"]]["in_wardrobe"]) == (0, False)


# ── Твой размер ──────────────────────────────────────────────────────────────────────────────


async def test_my_size_only_when_measured_and_in_stock(
    api: httpx.AsyncClient, sm: SM, on: None
) -> None:
    ids = await _seed_shop(sm)
    measured = await _user(sm, "+79995581010", size_top="APPAREL_46")
    unmeasured = await _user(sm, "+79995581011")
    async with sm() as s, s.begin():
        s.add(
            ShopSku(
                product_id=ids["a2"],
                external_id="w2-a2-46",
                size_label="46",
                size="APPAREL_46",
                stock=3,
            )
        )
        s.add(
            ShopSku(
                product_id=ids["a3"],
                external_id="w2-a3-46",
                size_label="46",
                size="APPAREL_46",
                stock=0,
            )
        )

    got = (await api.get(f"/shop/products/{ids['a2']}", headers=_auth(measured))).json()
    assert got["my_size"] == {"label": "M"}
    sold = (await api.get(f"/shop/products/{ids['a3']}", headers=_auth(measured))).json()
    assert sold["my_size"] is None
    none = (await api.get(f"/shop/products/{ids['a2']}", headers=_auth(unmeasured))).json()
    assert none["my_size"] is None


async def test_product_detail_says_if_saved(api: httpx.AsyncClient, sm: SM, on: None) -> None:
    """Сердце на экране товара — с сервера, не из параметра навигации (вход со «Сегодня»)."""
    ids = await _seed_shop(sm)
    uid = await _user(sm, "+79995581013")
    url = f"/shop/products/{ids['a2']}"
    assert (await api.get(url, headers=_auth(uid))).json()["saved"] is False
    r = await api.post(f"{url}/favorite", headers=_auth(uid))
    assert r.status_code == 200, r.text
    assert (await api.get(url, headers=_auth(uid))).json()["saved"] is True


# ── Строка «почему» ──────────────────────────────────────────────────────────────────────────


async def test_reason_only_for_a_group_a_shelf_look_lacks(
    api: httpx.AsyncClient, sm: SM, on: None
) -> None:
    await _seed_shop(sm)  # a2 — пальто (верхний слой), остальные — платья
    uid = await _user(sm, "+79995581012")
    await _categories(sm)
    top = await _item(sm, uid)
    jeans = await _item(sm, uid, group="BOTTOMS", category="BOTTOMS_JEANS")
    await _look(sm, uid, [(top, LookSlot.TOP), (jeans, LookSlot.BOTTOM)], title="В офис")

    r = await api.get("/shop/feed", headers=_auth(uid), params={"limit": 20})
    assert r.status_code == 200, r.text
    reasons = {it["id"]: it["reason"] for it in r.json()["items"]}
    # Образу «В офис» не хватает только обуви: ни платье, ни пальто его не «закрывают».
    assert all(v is None for v in reasons.values())

    from app.services import wardrobe_service

    async with sm() as s:
        gaps = await wardrobe_service.shelf_look_gaps(s, user_id=uid)
    assert set(gaps) == {"FOOTWEAR"}
    assert (gaps["FOOTWEAR"].title, gaps["FOOTWEAR"].sub) == (
        "Закроет твой образ «В офис»",
        "к нему не хватало обуви",
    )
    # Мини-кадры вещей образа (холст 13а): по порядку добавления, свои — с пометкой.
    thumbs = gaps["FOOTWEAR"].thumbs
    assert len(thumbs) == 2
    assert all(own for _key, own in thumbs)
    assert all(key for key, _own in thumbs)


# ── «Похожие» (13ж) ──────────────────────────────────────────────────────────────────────────


def test_this_accusative_by_gender() -> None:
    from app.services.wardrobe_home import this_accusative

    assert this_accusative("платье") == "это платье"
    assert this_accusative("сумка") == "эту сумку"
    assert this_accusative("свитер") == "этот свитер"
    assert this_accusative("джинсы") == "эти джинсы"


async def test_similar_feed_has_header_title(api: httpx.AsyncClient, sm: SM, on: None) -> None:
    ids = await _seed_shop(sm)  # a2 — пальто
    uid = await _user(sm, "+79995581014")
    r = await api.get("/shop/feed", headers=_auth(uid), params={"similar_to": ids["a2"]})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["title"] == "Похожие на это пальто"
    assert all(it["id"] != ids["a2"] for it in body["items"])
    plain = (await api.get("/shop/feed", headers=_auth(uid))).json()
    assert plain["title"] is None


async def test_look_writes_and_home_are_rate_limited(
    api: httpx.AsyncClient, sm: SM, on: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Security 20.10 (M-2, L-2): потолок числа образов снят, поэтому у записи образов и у
    `GET /wardrobe/home` свои анти-DoS-окна. Окно в тесте длинное: у фиксированного окна стык
    минуты посреди теста обнулил бы счёт."""
    from app.api import wardrobe as wardrobe_api
    from app.core.ratelimit import Window

    big = 10**9
    monkeypatch.setattr(
        wardrobe_api, "_look_write_windows", lambda uid: [Window(f"rl:look-write:t:{uid}", 2, big)]
    )
    monkeypatch.setattr(
        wardrobe_api, "_home_windows", lambda uid: [Window(f"rl:wardrobe-home:t:{uid}", 2, big)]
    )
    uid = await _user(sm, "+79995572900")
    codes = []
    for _ in range(3):
        r = await api.post("/wardrobe/looks", headers=_auth(uid), json={})
        codes.append(r.status_code)
    assert codes == [201, 201, 429]
    home = [(await api.get("/wardrobe/home", headers=_auth(uid))).status_code for _ in range(3)]
    assert home == [200, 200, 429]


async def test_wardrobe_survives_a_dead_valkey_limiter(
    api: httpx.AsyncClient, sm: SM, on: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Перепроверка security 20.10 (N-1): лимитер — не ядро. Упавший Valkey Шкаф не роняет."""
    from app.api import wardrobe as wardrobe_api

    async def dead(*_a: object, **_k: object) -> None:
        raise ConnectionError("valkey down")

    monkeypatch.setattr(wardrobe_api, "enforce_fixed", dead)
    uid = await _user(sm, "+79995572901")
    assert (await api.post("/wardrobe/looks", headers=_auth(uid), json={})).status_code == 201
    assert (await api.get("/wardrobe/home", headers=_auth(uid))).status_code == 200


async def test_look_card_names_the_missing_slot(
    api: httpx.AsyncClient, sm: SM, on: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Сверка 26.10, C15: в карточке образа — «Не хватает: обувь · в магазинах» с опорой на её
    вещь; образ целый — строки нет; без ленты магазинов вести некуда — тоже нет."""
    uid = await _user(sm, "+79995581201")
    top = await _item(sm, uid, group="TOPS", category="TOPS_SWEATERS")
    bottom = await _item(sm, uid, group="BOTTOMS", category="BOTTOMS_JEANS")
    shoes = await _item(sm, uid, group="FOOTWEAR", category="FOOTWEAR_SNEAKERS")
    no_shoes = await _look(sm, uid, [(top, LookSlot.TOP), (bottom, LookSlot.BOTTOM)])
    whole = await _look(
        sm, uid, [(top, LookSlot.TOP), (bottom, LookSlot.BOTTOM), (shoes, LookSlot.FOOTWEAR)]
    )
    only_top = await _look(sm, uid, [(top, LookSlot.TOP)])

    m = (await api.get(f"/wardrobe/looks/{no_shoes}", headers=_auth(uid))).json()["missing"]
    assert (m["group_key"], m["title"], m["where"], m["query"], m["anchor_id"]) == (
        "FOOTWEAR",
        "Не хватает: обувь",
        "в магазинах",
        "Обувь к образу",
        top,
    )
    assert (await api.get(f"/wardrobe/looks/{whole}", headers=_auth(uid))).json()["missing"] is None
    base = (await api.get(f"/wardrobe/looks/{only_top}", headers=_auth(uid))).json()["missing"]
    assert base["group_key"] == "BOTTOMS" and base["title"] == "Не хватает: низ"

    monkeypatch.setattr(get_settings(), "shop_feed_enabled", False)
    off = (await api.get(f"/wardrobe/looks/{no_shoes}", headers=_auth(uid))).json()
    assert off["missing"] is None
