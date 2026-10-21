"""SWAP 2.0, волна 0 (§3.4, README §27): вещь магазина в системный образ — мостик в партнёрку.

Лестница: сохранённое в её размере → по вкусу → любое свежее → безразмерное → пусто с причиной.
Смахнутое влево не попадает никогда, вчерашнее исключается.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.core.config import get_settings
from app.models.category import Category
from app.models.enums import ItemSize, LookSlot, ShopNetwork, ShopPlacement, ShopProductStatus
from app.models.shop import ShopFavorite, ShopProduct, ShopSku, ShopStore, ShopSwipeLeft
from app.models.shop_product_features import SOURCE_SONNET, ShopProductFeatures
from app.models.user import User
from app.services import catalog_fill
from app.services.autopost import zodiac


@pytest.fixture(autouse=True)
def _shop_on(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_settings(), "shop_feed_enabled", True)


async def _setup(sm: async_sessionmaker) -> tuple[int, int]:
    async with sm() as s, s.begin():
        s.add_all(
            [
                Category(
                    key="OUTERWEAR_COATS", name="Пальто", base_price_points=9, group_key="OUTERWEAR"
                ),
                Category(key="BAGS_BAGS", name="Сумки", base_price_points=9, group_key="BAGS"),
            ]
        )
        st = ShopStore(
            connector_key="admitad_a",
            network=ShopNetwork.ADMITAD,
            ready_for_feed=True,
            external_id="1",
            name="Магазин",
            placement=ShopPlacement.MAIN,
            enabled=True,
        )
        u = User(phone="+79995550901", size_top=ItemSize.APPAREL_44.value)
        s.add_all([st, u])
        await s.flush()
        return st.id, u.id


async def _product(
    sm: async_sessionmaker, store_id: int, key: str, cat: str, sizes: list[ItemSize] | None
) -> int:
    async with sm() as s, s.begin():
        p = ShopProduct(
            store_id=store_id,
            external_key=key,
            title=key,
            category_key=cat,
            price=4990,
            pictures=["https://cdn.example/x.jpg"],
            out_url="https://ad.example/g/?subid={subid}",
            status=ShopProductStatus.ACTIVE,
            available=True,
            first_seen_at=datetime.now(UTC) - timedelta(hours=len(key)),
        )
        s.add(p)
        await s.flush()
        for i, size in enumerate(sizes or []):
            s.add(
                ShopSku(
                    product_id=p.id, external_id=f"{key}-{i}", size_label=size, size=size, stock=3
                )
            )
        return p.id


async def _fill(sm: async_sessionmaker, uid: int, **kw: object) -> catalog_fill.FillResult:
    async with sm() as s:
        user = await s.get(User, uid)
        assert user is not None
        return await catalog_fill.fill(s, user, ["TOPS", "BOTTOMS"], **kw)  # type: ignore[arg-type]


async def test_ladder_saved_then_in_size_then_complement(sm: async_sessionmaker) -> None:
    store, uid = await _setup(sm)
    wrong_size = await _product(sm, store, "coat-48", "OUTERWEAR_COATS", [ItemSize.APPAREL_48])
    right_size = await _product(sm, store, "coat-44", "OUTERWEAR_COATS", [ItemSize.APPAREL_44])
    saved = await _product(sm, store, "coat-44-saved", "OUTERWEAR_COATS", [ItemSize.APPAREL_44])
    bag = await _product(sm, store, "bag", "BAGS_BAGS", None)
    async with sm() as s, s.begin():
        s.add(ShopFavorite(user_id=uid, product_id=saved, saved_price=4990))

    # 1. Сохранённое в её размере — первым.
    r = await _fill(sm, uid, missing_slot=LookSlot.OUTERWEAR)
    assert ([p.id for p in r.products], r.level) == ([saved], "saved")
    # Вчерашнее исключено — дальше свежее в её размере; чужой размер не берём.
    r = await _fill(sm, uid, missing_slot=LookSlot.OUTERWEAR, exclude_ids=[saved])
    assert [p.id for p in r.products] == [right_size] and r.level in ("taste", "fresh")
    # Смахнутое влево не попадает никогда; в размере больше ничего — безразмерное «к образу».
    async with sm() as s, s.begin():
        s.add(
            ShopSwipeLeft(
                user_id=uid, product_id=right_size, until=datetime.now(UTC) + timedelta(days=3)
            )
        )
    r = await _fill(sm, uid, exclude_ids=[saved])
    # Сумке размер не нужен, поэтому она находится уже на ступени вкуса, а не только на последней.
    assert [p.id for p in r.products] == [bag]
    # Пустой слот, вещи есть, но не её размера — пусто с причиной «размер».
    r = await _fill(sm, uid, missing_slot=LookSlot.OUTERWEAR, exclude_ids=[saved])
    assert (r.products, r.reason) == ([], "size")
    assert wrong_size  # в наличии, но не её размера


async def test_empty_catalog_reports_stock(sm: async_sessionmaker) -> None:
    _store, uid = await _setup(sm)
    r = await _fill(sm, uid, missing_slot=LookSlot.OUTERWEAR)
    assert (r.products, r.level, r.reason) == ([], None, "stock")


async def test_bag_already_in_look_is_not_doubled(sm: async_sessionmaker) -> None:
    """Сумка в образе уже есть — добор «к образу» вторую не кладёт (tester MINOR-4)."""
    store, uid = await _setup(sm)
    await _product(sm, store, "bag", "BAGS_BAGS", None)
    async with sm() as s:
        user = await s.get(User, uid)
        assert user is not None
        r = await catalog_fill.fill(s, user, ["TOPS", "BOTTOMS", "BAGS"])
    assert (r.products, r.reason) == ([], "stock")


def test_complement_groups_respect_dress_replacing_top_and_bottom() -> None:
    """Владелец 19.10: к платью с пуховиком подбор предлагал футболку."""
    groups = catalog_fill._groups_for(["DRESSES", "OUTERWEAR", "FOOTWEAR"], None)
    assert "TOPS" not in groups and "BOTTOMS" not in groups and "DRESSES" not in groups
    assert groups[:2] == ["BAGS", "ACCESSORIES"]
    assert "DRESSES" not in catalog_fill._groups_for(["TOPS", "BOTTOMS"], None)


# ── Волна 3 (`14-wave3-spec.md` 4.2): «не хочу» фильтром, палитра порядком ──────────────────────


async def _features(sm: async_sessionmaker, pid: int, store_id: int, **kw: object) -> None:
    async with sm() as s, s.begin():
        s.add(ShopProductFeatures(product_id=pid, store_id=store_id, **kw))


async def _skirts(sm: async_sessionmaker) -> tuple[int, int]:
    async with sm() as s, s.begin():
        s.add(Category(key="BOTTOMS_SKIRTS", name="Юбки", base_price_points=9, group_key="BOTTOMS"))
    return await _setup(sm)


async def test_avoid_is_a_hard_filter_on_every_level(sm: async_sessionmaker) -> None:
    store, uid = await _skirts(sm)
    async with sm() as s, s.begin():
        u = await s.get(User, uid)
        assert u is not None
        u.size_bottom = ItemSize.APPAREL_44.value
    mini = await _product(sm, store, "мини-юбка", "BOTTOMS_SKIRTS", [ItemSize.APPAREL_44])
    shorts = await _product(sm, store, "шорты джинсовые", "BOTTOMS_SKIRTS", [ItemSize.APPAREL_44])
    await _features(sm, mini, store, text_length="SHORT")
    await _features(sm, shorts, store, text_length="SHORT")
    async with sm() as s, s.begin():
        s.add(ShopFavorite(user_id=uid, product_id=mini, saved_price=4990))
    lens = {"families": [], "axes": {}, "avoid": ["mini"]}

    # Без лупы сохранённая мини — первой; с «не хочу» её нет даже среди сохранённого,
    # а шорты не мини (исключающий стем).
    r = await _fill(sm, uid, missing_slot=LookSlot.BOTTOM)
    assert [p.id for p in r.products] == [mini] and r.level == "saved"
    r = await _fill(sm, uid, missing_slot=LookSlot.BOTTOM, style=lens)
    assert [p.id for p in r.products] == [shorts] and r.level != "saved"

    # Безразмерная ступень тоже фильтрует: сумка с пайетками не идёт «к образу».
    bag = await _product(sm, store, "Сумка с пайетками", "BAGS_BAGS", None)
    r = await _fill(sm, uid, style={**lens, "avoid": ["rhinestones"]})
    assert bag not in [p.id for p in r.products]

    # Всё под «не хочу» — пусто с причиной `avoid`, а не дыра каталога.
    async with sm() as s, s.begin():
        s.add(
            ShopSwipeLeft(
                user_id=uid, product_id=shorts, until=datetime.now(UTC) + timedelta(days=3)
            )
        )
    r = await _fill(sm, uid, missing_slot=LookSlot.BOTTOM, style=lens)
    assert (r.products, r.reason) == ([], "avoid")


async def test_attr_rule_reads_only_sure_sonnet(sm: async_sessionmaker) -> None:
    """Принт Sonnet с низкой уверенностью не узнаётся — вещь не прячем по догадке."""
    store, uid = await _setup(sm)
    sure = await _product(sm, store, "coat-a", "OUTERWEAR_COATS", [ItemSize.APPAREL_44])
    unsure = await _product(sm, store, "coat-bb", "OUTERWEAR_COATS", [ItemSize.APPAREL_44])
    await _features(sm, sure, store, source=SOURCE_SONNET, print="FLORAL", attrs_confidence=0.9)
    await _features(sm, unsure, store, source=SOURCE_SONNET, print="FLORAL", attrs_confidence=0.2)
    r = await _fill(
        sm,
        uid,
        missing_slot=LookSlot.OUTERWEAR,
        limit=5,
        style={"families": [], "axes": {}, "avoid": ["prints"]},
    )
    assert [p.id for p in r.products] == [unsure]


async def test_profile_palette_orders_but_does_not_filter(sm: async_sessionmaker) -> None:
    store, uid = await _setup(sm)
    # Ключ короче — товар свежее (`first_seen_at` в `_product`).
    fresh_red = await _product(sm, store, "c1", "OUTERWEAR_COATS", [ItemSize.APPAREL_44])
    older_grey = await _product(sm, store, "c22", "OUTERWEAR_COATS", [ItemSize.APPAREL_44])
    await _features(sm, fresh_red, store, feed_color="RED")
    await _features(sm, older_grey, store, feed_color="GREY")
    plain = await _fill(sm, uid, missing_slot=LookSlot.OUTERWEAR, limit=2)
    assert [p.id for p in plain.products] == [fresh_red, older_grey]
    lens = {"families": ["GREY"], "axes": {}, "avoid": []}
    styled = await _fill(sm, uid, missing_slot=LookSlot.OUTERWEAR, limit=2, style=lens)
    assert [p.id for p in styled.products] == [older_grey, fresh_red]  # порядок, не фильтр


async def test_sign_palette_only_without_profile_palette(sm: async_sessionmaker) -> None:
    store, uid = await _setup(sm)
    fresh_red = await _product(sm, store, "c1", "OUTERWEAR_COATS", [ItemSize.APPAREL_44])
    older_black = await _product(sm, store, "c22", "OUTERWEAR_COATS", [ItemSize.APPAREL_44])
    await _features(sm, fresh_red, store, feed_color="RED")
    await _features(sm, older_black, store, feed_color="BLACK")
    sign = next(p for p in zodiac.profiles() if "BLACK" in p.colors and "RED" not in p.colors)
    r = await _fill(sm, uid, missing_slot=LookSlot.OUTERWEAR, limit=2, sign=sign)
    assert [p.id for p in r.products] == [older_black, fresh_red]
    lens = {"families": ["RED"], "axes": {}, "avoid": []}
    r = await _fill(sm, uid, missing_slot=LookSlot.OUTERWEAR, limit=2, sign=sign, style=lens)
    assert [p.id for p in r.products] == [fresh_red, older_black]  # профиль главнее знака
