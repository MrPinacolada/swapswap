"""QA 2026-09-21 (линия E, стыки): реальный пакет коннекторов → воркер снятия → API.

`test_shop_sync.py` гоняет воркер против ФЕЙКА по контракту `ports.py` (attrs = dict,
network = enum). Здесь та же цепочка, но с настоящими `registry.CONNECTORS`, настоящими
адаптерами на MockTransport и фикстурами `tests/fixtures/shop/*.xml` — ровно то, что случится
при первом живом снятии на проде.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from test_shop_connectors import (
    BOUTIQUE_XML,
    MALL_XML,
    _admitad_adapter,
    _feed_adapter,
    _gdeslon_adapter,
)

from app.core.config import get_settings
from app.models.enums import ShopNetwork, ShopPlacement, ShopProductStatus
from app.models.shop import ShopProduct, ShopSku, ShopStore
from app.services import shop_service
from app.services.category_service import seed_categories
from app.services.storage import MemoryStorageProvider
from app.shop import registry, sync
from app.shop.ports import ShopPackage
from app.workers.shop import sync_store

SM = async_sessionmaker[AsyncSession]
T0 = datetime(2026, 9, 21, 2, 10, tzinfo=UTC)


def _real_package(adapter: Any) -> ShopPackage:
    """Настоящие CONNECTORS / build_products; сеть подменена MockTransport-адаптером."""
    return ShopPackage(
        connectors=registry.CONNECTORS,
        enabled_connectors=registry.enabled_connectors,
        build_products=sync.build_products,
        adapter_for=lambda c, s: adapter,
    )


async def _release(sm: SM, connector_key: str) -> None:
    """D-0.48: снятие фида магазин в ленту НЕ выпускает — это делает человек галкой в CRM.
    Сшивка проверяет путь «фид → лента», поэтому шаг модератора тут воспроизводится явно."""
    async with sm() as s, s.begin():
        store = await s.scalar(select(ShopStore).where(ShopStore.connector_key == connector_key))
        assert store is not None
        store.ready_for_feed = True


async def _seed(sm: SM) -> None:
    async with sm() as s, s.begin():
        await seed_categories(s)


@pytest.mark.parametrize(
    ("connector_key", "make_adapter", "network", "placement"),
    [
        ("admitad_finn_flare", lambda: _admitad_adapter([]), ShopNetwork.ADMITAD, "MAIN"),
        ("admitad_ostin", lambda: _feed_adapter(MALL_XML), ShopNetwork.ADMITAD, "BOTH"),
        ("admitad_love_republic", lambda: _feed_adapter(BOUTIQUE_XML), ShopNetwork.ADMITAD, "MAIN"),
        ("gdeslon_zarina", lambda: _gdeslon_adapter([]), ShopNetwork.GDESLON, "MAIN"),
    ],
)
async def test_real_connector_sync_writes_products(
    sm: SM, connector_key: str, make_adapter: Any, network: ShopNetwork, placement: str
) -> None:
    """Живая цепочка: адаптер (фикстура XML) → build_products → apply_products → shop_products.
    Ожидание: без `error` в статистике, ACTIVE-карточки есть, attrs в jsonb — словарь."""
    await _seed(sm)
    connector = registry.CONNECTORS[connector_key]
    stats = await sync_store(sm, _real_package(make_adapter()), connector, get_settings(), now=T0)
    assert stats.error is None, f"первое живое снятие упало: {stats.error}"
    await _release(sm, connector_key)
    assert stats.created > 0
    assert stats.active > 0, stats.as_json()

    async with sm() as s:
        store = await s.scalar(select(ShopStore).where(ShopStore.connector_key == connector_key))
        assert store is not None
        assert store.network is network
        # D-0.37: магазин с детской веткой ставится в обе ленты, лента выбирается по attrs.branch
        assert store.placement is ShopPlacement[placement]
        assert store.last_sync_stats and store.last_sync_stats.get("error") is None
        products = list(
            await s.scalars(select(ShopProduct).where(ShopProduct.store_id == store.id))
        )
        assert products
        for p in products:
            assert isinstance(p.attrs, dict), type(p.attrs)
            assert p.attrs.get("branch") in ("women", "kids")
            # M10: распроданное по фиду (в фикстурах есть `available="false"`) — SOLD_OUT.
            expected = (
                (ShopProductStatus.ACTIVE, ShopProductStatus.UNMAPPED)
                if p.available
                else (ShopProductStatus.SOLD_OUT,)
            )
            assert p.status in expected, (p.title, p.status, p.available)
        # D-0.35: бельё/купальники не импортируются
        titles = " ".join(p.title.lower() for p in products)
        for bad in ("бюстгальтер", "трусы", "купальник", "боди", "термобель"):
            assert bad not in titles, f"импортировано исключённое: {bad}"


async def test_real_connector_second_sync_is_unchanged(sm: SM) -> None:
    """Повтор того же фида без изменений: все карточки `unchanged`, ни одной `updated`
    (content_hash из коннектора совпадает с записанным)."""
    await _seed(sm)
    connector = registry.CONNECTORS["admitad_finn_flare"]
    first = await sync_store(
        sm, _real_package(_admitad_adapter([])), connector, get_settings(), now=T0
    )
    assert first.error is None
    second = await sync_store(
        sm,
        _real_package(_admitad_adapter([])),
        connector,
        get_settings(),
        now=datetime(2026, 9, 22, 2, 10, tzinfo=UTC),
    )
    assert second.error is None
    assert second.updated == 0
    assert second.unchanged == first.created
    assert second.missing == 0


async def test_real_connector_feed_and_product_api_shape(sm: SM) -> None:
    """После живого снятия карточка проходит через `shop_service.product` / `feed` (стык
    воркер ↔ API: `pictures` строки → `pictures_meta`, `sizes_in_stock`, `group_key`)."""
    await _seed(sm)
    connector = registry.CONNECTORS["admitad_finn_flare"]
    stats = await sync_store(
        sm, _real_package(_admitad_adapter([])), connector, get_settings(), now=T0
    )
    assert stats.error is None
    await _release(sm, connector.key)
    storage = MemoryStorageProvider()
    async with sm() as s:
        page = await shop_service.feed(
            s,
            user_id=1,
            position="main",
            cursor=None,
            limit=50,
            filters=shop_service.FeedFilters(),
            storage=storage,
            session_id=None,
        )
        assert page.items, "лента пуста после живого снятия"
        card = page.items[0]
        assert card.pictures and card.pictures_meta
        assert card.pictures[0].startswith("http")
        assert card.photo_count == len(card.pictures)
        assert card.status is ShopProductStatus.ACTIVE
        assert card.group_key is not None
        detail = await shop_service.product(s, product_id=card.id, user_id=1, storage=storage)
        assert detail.skus, "у Finn Flare размеры из param[Размер]"
        assert all(k.size_label for k in detail.skus)
        assert detail.destination_host
        dumped = detail.model_dump()
        assert "old_price" not in dumped and "user_id" not in dumped
        skus = list(await s.scalars(select(ShopSku).where(ShopSku.product_id == card.id)))
        assert len(skus) == len(detail.skus)


async def test_ostin_kids_cards_land_in_the_kids_feed(sm: SM) -> None:
    """D-0.37: один магазин, две ленты. Карточки «ДЕВОЧКИ»/«МАЛЬЧИКИ» видны в SWAP Kids,
    женские — в SWAP Shop, и ни одна не попадает в обе."""
    await _seed(sm)
    connector = registry.CONNECTORS["admitad_ostin"]
    stats = await sync_store(
        sm, _real_package(_feed_adapter(MALL_XML)), connector, get_settings(), now=T0
    )
    assert stats.error is None
    await _release(sm, connector.key)
    storage = MemoryStorageProvider()
    async with sm() as s:
        pages = {
            position: await shop_service.feed(
                s,
                user_id=1,
                position=position,
                cursor=None,
                limit=100,
                filters=shop_service.FeedFilters(),
                storage=storage,
                session_id=None,
            )
            for position in ("main", "kids")
        }
        main_ids = {c.id for c in pages["main"].items}
        kids_ids = {c.id for c in pages["kids"].items}
        assert main_ids and kids_ids
        assert not (main_ids & kids_ids)
        kids_groups = {c.group_key for c in pages["kids"].items}
        assert kids_groups == {"KIDS"}
        assert "KIDS" not in {c.group_key for c in pages["main"].items}
        # Склейка цветов дошла до БД: у карточки один `external_key`, а цветов несколько.
        merged = list(
            await s.scalars(
                # M11: ключ — база артикула + отпечаток подгруппы, без цвета и цены.
                select(ShopProduct).where(ShopProduct.external_key.startswith("OWNK01036AO02~"))
            )
        )
        assert len(merged) == 1
        assert merged[0].attrs.get("colors") == ["Красный", "Серый"]
        assert merged[0].title == "Джемпер с декором", "хвост «, Цвет» снят"


async def test_love_republic_description_reaches_the_product_screen(sm: SM) -> None:
    """У магазина нет ни состава, ни сезона, ни размеров: единственный текст под фото — описание
    из фида, и оно должно доехать до экрана товара, а не осесть в коннекторе."""
    await _seed(sm)
    connector = registry.CONNECTORS["admitad_love_republic"]
    stats = await sync_store(
        sm, _real_package(_feed_adapter(BOUTIQUE_XML)), connector, get_settings(), now=T0
    )
    assert stats.error is None
    await _release(sm, connector.key)
    storage = MemoryStorageProvider()
    async with sm() as s:
        page = await shop_service.feed(
            s,
            user_id=1,
            position="main",
            cursor=None,
            limit=10,
            filters=shop_service.FeedFilters(),
            storage=storage,
            session_id=None,
        )
        assert page.items
        detail = await shop_service.product(
            s, product_id=page.items[0].id, user_id=1, storage=storage
        )
        assert detail.description and len(detail.description) > 20
        assert detail.skus == [] and detail.has_sizes is False
        assert detail.attrs.materials == [] and detail.attrs.season is None


# ── Линия F п.13: нет кредов сети → понятная ошибка, задача не падает ─────────────────────────


async def test_no_network_credentials_is_recorded_not_raised(
    sm: SM, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Реальный `registry.adapter_for` без кредов бросает `NetworkNotConfigured`; `sync_store`
    обязан поймать и положить в `stats.error`. Плюс дефект 12: при первом снятии строки магазина
    ещё нет, и её заводит сам `_record_error` — иначе CRM показывает «никогда не снимался» без
    причины, и модератору нечего чинить."""
    s = get_settings()
    for name in ("admitad_client_id", "admitad_client_secret", "gdeslon_api_token"):
        monkeypatch.setattr(s, name, "")
    monkeypatch.setattr(s, "admitad_website_id", 0)
    real_pkg = ShopPackage(
        connectors=registry.CONNECTORS,
        enabled_connectors=registry.enabled_connectors,
        build_products=sync.build_products,
        adapter_for=registry.adapter_for,
    )
    for key in ("admitad_finn_flare", "gdeslon_zarina"):
        stats = await sync_store(sm, real_pkg, registry.CONNECTORS[key], s, now=T0)
        assert stats.error is not None and stats.error.startswith("NetworkNotConfigured:"), stats
        assert "нет" in stats.error
        async with sm() as session:
            store = await session.scalar(select(ShopStore).where(ShopStore.connector_key == key))
        # Первое снятие: строку заводит запись ошибки, и CRM видит ПРИЧИНУ, а не пустоту.
        assert store is not None
        assert store.name == registry.CONNECTORS[key].display_name
        assert store.external_id == registry.CONNECTORS[key].external_id
        assert store.last_sync_at == T0
        assert store.last_sync_stats is not None
        assert store.last_sync_stats["error"] == stats.error
        # Каталога у такой строки нет — снятие не дошло до карточек.
        assert store.last_sync_stats["products_total"] == 0


# ── Диагностика: что ещё ломается ПОСЛЕ attrs (обход дефекта только в тесте) ────────────────


def _package_with_attrs_workaround(adapter: Any) -> ShopPackage:
    """Тот же реальный пакет, но `attrs` приведён к dict — чтобы увидеть стыки дальше по цепочке.
    Обход живёт только в тесте; продуктовый код не трогаем."""

    def build(connector: Any, raw: Any) -> Any:
        products, report = sync.build_products(connector, raw)
        for p in products:
            if hasattr(p.attrs, "as_dict"):
                p.attrs = p.attrs.as_dict()  # type: ignore[assignment]
        return products, report

    return ShopPackage(
        connectors=registry.CONNECTORS,
        enabled_connectors=registry.enabled_connectors,
        build_products=build,
        adapter_for=lambda c, s: adapter,
    )


@pytest.mark.parametrize(
    ("connector_key", "make_adapter"),
    [
        ("admitad_finn_flare", lambda: _admitad_adapter([])),
        ("gdeslon_zarina", lambda: _gdeslon_adapter([])),
    ],
)
async def test_diag_downstream_of_attrs(
    sm: SM, connector_key: str, make_adapter: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Весь каталог одной страницей (limit=50): резка страницы до 10 здесь ни при чём.
    monkeypatch.setattr(get_settings(), "shop_live_page_size", 0)
    await _seed(sm)
    connector = registry.CONNECTORS[connector_key]
    stats = await sync_store(
        sm, _package_with_attrs_workaround(make_adapter()), connector, get_settings(), now=T0
    )
    assert stats.error is None, stats.error
    await _release(sm, connector_key)
    print("DIAG", connector_key, stats.as_json())
    storage = MemoryStorageProvider()
    async with sm() as s:
        store = await s.scalar(select(ShopStore).where(ShopStore.connector_key == connector_key))
        assert store is not None
        page = await shop_service.feed(
            s,
            user_id=1,
            position="main",
            cursor=None,
            limit=50,
            filters=shop_service.FeedFilters(),
            storage=storage,
            session_id=None,
        )
        assert stats.active == len(page.items) or len(page.items) == 50
        for card in page.items:
            assert card.pictures and card.photo_count == len(card.pictures)
            assert card.group_key is not None, card
        detail = await shop_service.product(
            s, product_id=page.items[0].id, user_id=1, storage=storage
        )
        assert detail.destination_host
        if connector_key == "admitad_finn_flare":
            assert detail.has_sizes and detail.skus and detail.sizes_in_stock
            row = await s.get(ShopProduct, detail.id)
            assert row is not None
            url = shop_service.build_out_url(store.network, row.out_url, "sess")
            assert "subid=sess" in url, url
        else:
            assert detail.has_sizes is False and detail.skus == []
        f = await shop_service.filters(s, position="main")
        assert f.categories and f.stores
        print(
            "DIAG filters",
            connector_key,
            [c.key for c in f.categories],
            [x.label for x in f.sizes],
            f.only,
        )


# ── Стык коннектор (узел = подсказка группы) ↔ воркер (узел = атомик) ─────────────────────────


def _gs_offer(oid: str, article: str, title: str, node: str = "1924") -> Any:
    from app.shop.dto import RawOffer

    return RawOffer(
        id=oid,
        group_key=article,
        title=title,
        price=2990,
        old_price=None,
        pictures=[f"https://cdn.example/{oid}.jpg"],
        url=f"https://gs.example/{oid}",
        destination_url=None,
        category_id=node,
        category_path=(),
        attrs={"article": article},
    )


async def test_titleless_product_in_multi_atomic_node_must_stay_unmapped(sm: SM) -> None:
    """19-feed-mapping §3.4/§3.5 и докстринг `gdeslon_zarina.py`: у Zarina узел сети даёт в лучшем
    случае группу, атомик — только из слова названия; без слова карточка должна уйти в очередь
    (`unmapped`). Воркер же заводит на узел AUTO-строку с атомиком ПЕРВОЙ карточки и раздаёт его
    всем «безымянным» соседям по узлу."""
    from app.models.enums import ShopCategoryMapStatus
    from app.models.shop import ShopCategoryMap
    from app.services import shop_sync_service as svc
    from app.shop.dto import StoreInfo as RealStoreInfo

    await _seed(sm)
    connector = registry.CONNECTORS["gdeslon_zarina"]
    offers = [
        _gs_offer("1", "SK1", "Юбка миди из вискозы"),
        _gs_offer("2", "JK1", "Куртка утеплённая"),
        _gs_offer("3", "XX1", "Изделие модельное"),  # ни одного слова лексикона
    ]
    products, _report = sync.build_products(connector, offers)
    by_key = {p.external_key: p for p in products}
    assert by_key["SK1"].category_key == "BOTTOMS_SKIRTS"
    assert by_key["JK1"].category_key == "OUTERWEAR_JACKETS"
    assert by_key["XX1"].category_key is None and by_key["XX1"].group_key == "TOPS"
    for p in products:  # обход дефекта attrs, см. выше
        p.attrs = p.attrs.as_dict()  # type: ignore[assignment]

    info = RealStoreInfo(
        external_id="110385",
        name="Z",
        legal_name=None,
        inn=None,
        site_url=None,
        logo_url=None,
        ad_mark_text=None,
        erid_default=None,
    )
    async with sm() as s, s.begin():
        store = await svc.upsert_store(s, connector, info, settings=get_settings())
        stats = await svc.apply_products(s, store, products, T0)
    async with sm() as s:
        rows = {
            p.external_key: p
            for p in await s.scalars(select(ShopProduct).where(ShopProduct.store_id == store.id))
        }
        node = await s.scalar(
            select(ShopCategoryMap).where(ShopCategoryMap.external_category_id == "1924")
        )
    assert node is not None
    print(
        "DIAG node 1924 ->",
        node.status,
        node.category_key,
        "| XX1 ->",
        rows["XX1"].status,
        rows["XX1"].category_key,
        "| stats",
        stats.unmapped,
        stats.active,
    )
    # Ожидание спека: безымянная карточка — UNMAPPED, у узла нет «одного атомика на всех».
    assert rows["XX1"].status is ShopProductStatus.UNMAPPED, (
        f"«{rows['XX1'].title}» стала {rows['XX1'].category_key} по соседу в узле"
    )
    assert node.status is not ShopCategoryMapStatus.AUTO or node.category_key is None
