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
from app.models.user import User
from app.services import catalog_fill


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
