"""Слой данных SWAP Shop (D-0.36): таблицы `shop_*`, их уникальности и каскады, конфиг.

Товары НЕ в `items` — проверяем, что своя семёрка таблиц собирается, дефолты fail-closed
(`UNMAPPED`), уникальности держат повтор, FK ведут себя как задумано (категория → SET NULL,
магазин → CASCADE на каталог, журнал уходов переживает чистку каталога), а выключатель
коннекторов из env читается множеством без зависимости от пробелов и регистра.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import get_settings
from app.core.logging_setup import _known_secrets
from app.models.category import Category
from app.models.enums import (
    ItemSize,
    ShopCategoryMapStatus,
    ShopNetwork,
    ShopPlacement,
    ShopProductStatus,
)
from app.models.shop import (
    ShopCategoryMap,
    ShopFavorite,
    ShopOutClick,
    ShopProduct,
    ShopSku,
    ShopStore,
    ShopSwipeLeft,
)
from app.models.user import User

SM = async_sessionmaker[AsyncSession]


def _store(**kw: object) -> ShopStore:
    base: dict[str, object] = {
        "connector_key": "admitad_finn_flare",
        "network": ShopNetwork.ADMITAD,
        "external_id": "115422",
        "name": "Магазин А",
        "ready_for_feed": True,
    }
    base.update(kw)
    return ShopStore(**base)


def _product(store_id: int, **kw: object) -> ShopProduct:
    base: dict[str, object] = {
        "store_id": store_id,
        "external_key": "g1:синий",
        "title": "Пальто шерстяное",
        "price": 12990,
        "out_url": "https://ad.example/g/xyz/?subid={subid}",
    }
    base.update(kw)
    return ShopProduct(**base)


async def _seed(sm: SM) -> tuple[int, int, int]:
    """Пользователь + магазин + товар с двумя SKU. Возвращает (user_id, store_id, product_id)."""
    async with sm() as s, s.begin():
        u = User(phone="+79997770001")
        store = _store()
        s.add_all([u, store])
        await s.flush()
        p = _product(store.id, has_sizes=True)
        s.add(p)
        await s.flush()
        s.add_all(
            [
                ShopSku(
                    product_id=p.id,
                    external_id="sku-44",
                    size_label="44",
                    size=ItemSize.APPAREL_44,
                    stock=3,
                ),
                ShopSku(product_id=p.id, external_id="sku-os", size_label="One Size", stock=0),
            ]
        )
        return u.id, store.id, p.id


async def test_store_product_skus_roundtrip(sm: SM) -> None:
    """Магазин, карточка и два SKU читаются обратно; дефолты — fail-closed и без float."""
    _, store_id, product_id = await _seed(sm)
    async with sm() as s:
        store = await s.get(ShopStore, store_id)
        product = await s.get(ShopProduct, product_id)
        assert store is not None and product is not None
        # Дефолты магазина: включён, MAIN, городов нет, снятия не было.
        assert store.enabled is True
        assert store.placement is ShopPlacement.MAIN
        assert store.cities == []
        assert store.last_sync_at is None and store.last_sync_stats is None
        assert store.updated_at.tzinfo is not None
        # Дефолты карточки: в ленту не идёт, пока узел не смаплен; JSONB пустые, а не NULL.
        assert product.status is ShopProductStatus.UNMAPPED
        assert product.category_key is None
        assert product.pictures == [] and product.attrs == {}
        assert product.available is True and product.missing_streak == 0
        assert isinstance(product.price, int) and product.old_price is None
        assert product.first_seen_at.tzinfo is not None and product.last_seen_at.tzinfo is not None
        skus = (
            (
                await s.execute(
                    select(ShopSku).where(ShopSku.product_id == product_id).order_by(ShopSku.id)
                )
            )
            .scalars()
            .all()
        )
        assert [x.size_label for x in skus] == ["44", "One Size"]
        assert skus[0].size is ItemSize.APPAREL_44 and skus[1].size is None
        assert skus[1].price is None and skus[1].out_url is None


async def test_favorite_is_unique_per_user_and_product(sm: SM) -> None:
    """Повтор сохранения падает IntegrityError; идиома проекта — ON CONFLICT DO NOTHING."""
    uid, _, product_id = await _seed(sm)
    async with sm() as s, s.begin():
        s.add(ShopFavorite(user_id=uid, product_id=product_id, saved_price=12990))
    with pytest.raises(IntegrityError):
        async with sm() as s, s.begin():
            s.add(ShopFavorite(user_id=uid, product_id=product_id, saved_price=11990))
    # Тот же повтор через ON CONFLICT — тихий no-op, цена первого сохранения не трогается.
    async with sm() as s, s.begin():
        stmt = (
            pg_insert(ShopFavorite)
            .values(user_id=uid, product_id=product_id, saved_price=11990)
            .on_conflict_do_nothing(constraint="uq_shop_favorite_user_product")
        )
        await s.execute(stmt)  # не бросает — конфликт проглочен
    async with sm() as s:
        rows = (await s.execute(select(ShopFavorite))).scalars().all()
        assert len(rows) == 1 and rows[0].saved_price == 12990 and rows[0].seen_at is None


async def test_swipe_left_is_unique_and_carries_until(sm: SM) -> None:
    uid, _, product_id = await _seed(sm)
    until = datetime.now(UTC) + timedelta(days=7)
    async with sm() as s, s.begin():
        s.add(ShopSwipeLeft(user_id=uid, product_id=product_id, until=until))
    with pytest.raises(IntegrityError):
        async with sm() as s, s.begin():
            s.add(ShopSwipeLeft(user_id=uid, product_id=product_id, until=until))
    async with sm() as s:
        row = (await s.execute(select(ShopSwipeLeft))).scalar_one()
        assert row.until == until


async def test_product_unique_per_store_and_sku_unique_per_product(sm: SM) -> None:
    _, store_id, product_id = await _seed(sm)
    with pytest.raises(IntegrityError):
        async with sm() as s, s.begin():
            s.add(_product(store_id))  # тот же external_key в том же магазине
    with pytest.raises(IntegrityError):
        async with sm() as s, s.begin():
            s.add(ShopSku(product_id=product_id, external_id="sku-44", size_label="44"))
    # А в ДРУГОМ магазине тот же external_key — нормально.
    async with sm() as s, s.begin():
        other = _store(connector_key="gdeslon_zarina", network=ShopNetwork.GDESLON, external_id="1")
        s.add(other)
        await s.flush()
        s.add(_product(other.id))


async def test_store_connector_key_is_unique(sm: SM) -> None:
    await _seed(sm)
    with pytest.raises(IntegrityError):
        async with sm() as s, s.begin():
            s.add(_store(external_id="999"))


async def test_category_delete_sets_null_not_cascade(sm: SM) -> None:
    """Снятие категории не уносит каталог: `category_key` → NULL у товара и у карты узлов."""
    _, store_id, product_id = await _seed(sm)
    async with sm() as s, s.begin():
        s.add(Category(key="OUTERWEAR_COATS", name="Пальто", base_price_points=9))
        await s.flush()
        p = await s.get(ShopProduct, product_id)
        assert p is not None
        p.category_key = "OUTERWEAR_COATS"
        p.status = ShopProductStatus.ACTIVE
        s.add(
            ShopCategoryMap(
                store_id=store_id,
                external_category_id="c-42",
                external_path="Женщинам / Пальто",
                category_key="OUTERWEAR_COATS",
                status=ShopCategoryMapStatus.AUTO,
            )
        )
    async with sm() as s, s.begin():
        await s.execute(delete(Category).where(Category.key == "OUTERWEAR_COATS"))
    async with sm() as s:
        p = await s.get(ShopProduct, product_id)
        m = (await s.execute(select(ShopCategoryMap))).scalar_one()
        assert p is not None and p.category_key is None
        assert m.category_key is None and m.status is ShopCategoryMapStatus.AUTO


async def test_category_map_unique_per_store_node_and_pending_default(sm: SM) -> None:
    _, store_id, _ = await _seed(sm)
    async with sm() as s, s.begin():
        s.add(ShopCategoryMap(store_id=store_id, external_category_id="c-1"))
    async with sm() as s:
        m = (await s.execute(select(ShopCategoryMap))).scalar_one()
        assert m.status is ShopCategoryMapStatus.PENDING
        assert m.category_key is None and m.decided_by is None and m.decided_at is None
    with pytest.raises(IntegrityError):
        async with sm() as s, s.begin():
            s.add(ShopCategoryMap(store_id=store_id, external_category_id="c-1"))


async def test_store_delete_cascades_catalog_but_keeps_out_clicks(sm: SM) -> None:
    """Удаление магазина уносит товары, SKU, сохранённые и скрытые; журнал уходов остаётся
    (append-only, FK → SET NULL), потому что сверка с кабинетом сети идёт по дням и subid."""
    uid, store_id, product_id = await _seed(sm)
    async with sm() as s, s.begin():
        sku_id = (
            (await s.execute(select(ShopSku.id).where(ShopSku.product_id == product_id)))
            .scalars()
            .first()
        )
        s.add_all(
            [
                ShopFavorite(user_id=uid, product_id=product_id, saved_price=12990),
                ShopSwipeLeft(
                    user_id=uid, product_id=product_id, until=datetime.now(UTC) + timedelta(days=7)
                ),
                ShopOutClick(product_id=product_id, sku_id=sku_id, subid="a" * 64),
            ]
        )
    async with sm() as s, s.begin():
        await s.execute(delete(ShopStore).where(ShopStore.id == store_id))
    async with sm() as s:
        for model in (ShopProduct, ShopSku, ShopFavorite, ShopSwipeLeft):
            n = (await s.execute(select(func.count()).select_from(model))).scalar_one()
            assert n == 0, model.__tablename__
        click = (await s.execute(select(ShopOutClick))).scalar_one()
        assert click.product_id is None and click.sku_id is None and click.subid == "a" * 64


async def test_user_delete_cascades_favorites_and_swipes(sm: SM) -> None:
    uid, _, product_id = await _seed(sm)
    async with sm() as s, s.begin():
        s.add_all(
            [
                ShopFavorite(user_id=uid, product_id=product_id, saved_price=12990),
                ShopSwipeLeft(
                    user_id=uid, product_id=product_id, until=datetime.now(UTC) + timedelta(days=7)
                ),
            ]
        )
    async with sm() as s, s.begin():
        await s.execute(delete(User).where(User.id == uid))
    async with sm() as s:
        for model in (ShopFavorite, ShopSwipeLeft):
            n = (await s.execute(select(func.count()).select_from(model))).scalar_one()
            assert n == 0, model.__tablename__
        # Каталог от пользователя не зависит.
        assert await s.get(ShopProduct, product_id) is not None


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("", frozenset()),
        ("   ", frozenset()),
        ("gdeslon_zarina", frozenset({"gdeslon_zarina"})),
        (
            " Gdeslon_Zarina , ADMITAD_FINN_FLARE,,",
            frozenset({"gdeslon_zarina", "admitad_finn_flare"}),
        ),
    ],
)
def test_disabled_connectors_parse_to_a_set(
    monkeypatch: pytest.MonkeyPatch, raw: str, expected: frozenset[str]
) -> None:
    """D-0.34: пробелы, регистр и пустые элементы не оставляют коннектор тихо включённым."""
    monkeypatch.setattr(get_settings(), "shop_disabled_connectors", raw)
    keys = get_settings().shop_disabled_connector_keys
    assert isinstance(keys, frozenset) and keys == expected


def test_shop_defaults_are_off_and_bounded() -> None:
    s = get_settings()
    assert s.shop_feed_enabled is False
    assert 0 <= s.shop_sync_hour_utc <= 23
    assert s.admitad_website_id == 0


def test_shop_secrets_are_masked_by_field_name(monkeypatch: pytest.MonkeyPatch) -> None:
    """Секреты сетей попадают под маскировку логов по ИМЕНИ поля; client_id — публичный id,
    его маскировать не нужно (иначе `***` заслонит половину URL Admitad в логах)."""
    monkeypatch.setattr(get_settings(), "admitad_client_secret", "adm-secret-0123456789abcdef")
    monkeypatch.setattr(get_settings(), "gdeslon_api_token", "gs-token-0123456789abcdef")
    monkeypatch.setattr(get_settings(), "admitad_client_id", "adm-client-id-0123456789")
    secrets = _known_secrets()
    assert "adm-secret-0123456789abcdef" in secrets
    assert "gs-token-0123456789abcdef" in secrets
    assert "adm-client-id-0123456789" not in secrets
