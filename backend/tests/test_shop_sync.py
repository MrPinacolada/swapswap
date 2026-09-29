"""Снятие фидов SWAP Shop (08-ui-final §1.4, 19-feed-mapping §5) и медиа товаров (D-0.20).

Коннектор — фейковый по контракту `app/shop/ports.py`: in-memory `StoreInfo` + список
`NormalizedProduct`; сеть и настоящий пакет коннекторов здесь не участвуют. Проверяется
жизненный цикл карточки (ACTIVE / UNMAPPED / HIDDEN / SOLD_OUT), карта категорий, выключатели
(env и CRM), тревога о просевшем каталоге, и медиа: геометрия полосы и идемпотентность по `src`.
"""

from __future__ import annotations

import dataclasses
import hashlib
import io
import logging
from collections.abc import AsyncIterator, Iterable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from PIL import Image
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import get_settings
from app.models.category import Category
from app.models.enums import (
    ItemSize,
    ShopCategoryMapStatus,
    ShopNetwork,
    ShopPlacement,
    ShopProductStatus,
)
from app.models.shop import ShopCategoryMap, ShopProduct, ShopSku, ShopStore
from app.services import ops_notify, shop_media
from app.services.storage import MemoryStorageProvider
from app.shop.ports import (
    NormalizedProduct,
    NormalizedSku,
    RawOffer,
    ShopPackage,
    StoreConnector,
    StoreInfo,
    SyncReport,
)
from app.workers.shop import sync_store

SM = async_sessionmaker[AsyncSession]

CAT = "OUTERWEAR_COATS"
NODE = "c-1"
NODE_PATH = "Женщинам / Одежда / Пальто"
UNMAPPED_NODE = "c-9"
T0 = datetime(2026, 9, 21, 2, 10, tzinfo=UTC)


def _at(day: int) -> datetime:
    return T0 + timedelta(days=day)


# ── Фейковый пакет коннекторов по контракту ports.py ────────────────────────────────────────


@dataclass
class FakeAdapter:
    """По контракту `ports.NetworkAdapter`: id магазина на входе, async-итератор каталога,
    `aclose` после снятия (воркер закрывает адаптер сам)."""

    info: StoreInfo
    catalog: list[NormalizedProduct] = field(default_factory=list)
    calls: int = 0
    closed: int = 0

    async def fetch_store(self, store_external_id: str) -> StoreInfo:
        return self.info

    async def fetch_catalog(self, store_external_id: str) -> AsyncIterator[RawOffer]:
        self.calls += 1
        for offer in list(self.catalog):
            yield offer

    async def aclose(self) -> None:
        self.closed += 1


@dataclass
class FakeConnector:
    adapter: FakeAdapter
    key: str = "fake_store"
    network: ShopNetwork = ShopNetwork.ADMITAD
    external_id: str = "115422"
    placement: ShopPlacement = ShopPlacement.MAIN


def _build_products(
    connector: StoreConnector, raw: Iterable[RawOffer]
) -> tuple[Sequence[NormalizedProduct], SyncReport]:
    products = list(raw)
    # У Finn Flare строка фида = размер: `offers_total` больше числа карточек.
    return products, SyncReport(offers_total=sum(max(1, len(p.skus)) for p in products))


def _package(connector: FakeConnector) -> ShopPackage:
    return ShopPackage(
        connectors={connector.key: connector},
        enabled_connectors=lambda s: [connector],
        build_products=_build_products,
        # Реальный `registry.adapter_for` строит адаптер из кредов Settings; фейк хранит его
        # на коннекторе, чтобы тесты могли подменять каталог между снятиями.
        adapter_for=lambda c, s: c.adapter,  # type: ignore[attr-defined]
    )


def _info() -> StoreInfo:
    return StoreInfo(
        external_id="115422",
        name="Магазин А",
        legal_name="ООО «Магазин А»",
        inn="7701234567",
        site_url="https://shop-a.example",
        logo_url="https://cdn.example/logo.png",
        ad_mark_text="Реклама · ООО «Магазин А»",
        erid_default="2Vtzq",
        tariffs=[{"id": 1, "title": "Оплаченный заказ", "percent": 8}],
    )


def _product(
    key: str,
    *,
    title: str = "Пальто шерстяное",
    price: int = 12990,
    old_price: int | None = None,
    category_key: str | None = CAT,
    node: str | None = NODE,
    path: str | None = NODE_PATH,
    pictures: Sequence[str] = ("https://cdn.example/1.jpg",),
    skus: Sequence[NormalizedSku] = (),
    exclusion_reason: str | None = None,
    available: bool = True,
    from_title: bool = False,
) -> NormalizedProduct:
    """`from_title=True` — атомик карточки дал не узел, а слово названия (случай Zarina): тогда
    `node_category_key` пуст, и слой данных не заводит на узел AUTO-строку (19-feed-mapping §3.4).
    По умолчанию карточка «узловая», как у Finn Flare: узел дал тот же атомик."""
    fingerprint = "|".join(
        [
            key,
            title,
            str(price),
            str(old_price),
            ",".join(pictures),
            ",".join(f"{s.external_id}:{s.size_label}:{s.stock}" for s in skus),
        ]
    )
    return NormalizedProduct(
        external_key=key,
        title=title,
        vendor="Vendor",
        category_key=category_key,
        group_key=key.split(":")[0],
        external_category_id=node,
        external_category_path=path,
        price=price,
        old_price=old_price,
        pictures=list(pictures),
        attrs={"color": "синий", "branch": "women"},
        has_sizes=bool(skus),
        out_url=f"https://ad.example/g/{key}/?subid={{subid}}",
        destination_url=f"https://shop-a.example/p/{key}",
        erid=None,
        available=available,
        skus=list(skus),
        exclusion_reason=exclusion_reason,
        content_hash=hashlib.sha256(fingerprint.encode()).hexdigest(),
        node_category_key=None if from_title else category_key,
    )


def _skus() -> list[NormalizedSku]:
    return [
        NormalizedSku("sku-44", "44", ItemSize.APPAREL_44, stock=3),
        NormalizedSku("sku-46", "46", ItemSize.APPAREL_46, stock=0),
    ]


async def _seed_categories(sm: SM) -> None:
    async with sm() as s, s.begin():
        s.add(Category(key=CAT, name="Пальто", base_price_points=9))


async def _run(
    sm: SM,
    connector: FakeConnector,
    day: int,
    *,
    media: list[int] | None = None,
) -> Any:
    async def _enqueue(product_id: int) -> None:
        if media is not None:
            media.append(product_id)

    return await sync_store(
        sm, _package(connector), connector, get_settings(), now=_at(day), enqueue_media=_enqueue
    )


async def _products(sm: SM) -> dict[str, ShopProduct]:
    async with sm() as s:
        rows = (await s.execute(select(ShopProduct))).scalars().all()
        return {p.external_key: p for p in rows}


async def _store(sm: SM) -> ShopStore:
    async with sm() as s:
        return (await s.execute(select(ShopStore))).scalar_one()


@pytest.fixture
def connector() -> FakeConnector:
    return FakeConnector(adapter=FakeAdapter(info=_info()))


# ── Снятие ───────────────────────────────────────────────────────────────────────────────────


async def test_sync_enqueues_store_logo_only_when_source_changed(
    sm: SM, connector: FakeConnector
) -> None:
    """D-0.45: широкий логотип делает медиа-очередь ПОСЛЕ коммита снятия — когда сеть отдала
    новый адрес или логотип ещё не забирали. Тот же адрес при готовом логотипе задачи не ставит."""
    await _seed_categories(sm)
    logo_calls: list[int] = []

    async def _logo(store_id: int) -> None:
        logo_calls.append(store_id)

    async def _noop(product_id: int) -> None:
        return None

    async def _sync(day: int) -> Any:
        return await sync_store(
            sm,
            _package(connector),
            connector,
            get_settings(),
            now=_at(day),
            enqueue_media=_noop,
            enqueue_store_logo=_logo,
        )

    await _sync(1)
    store = await _store(sm)
    assert logo_calls == [store.id], "первое снятие: логотипа у нас ещё нет"

    # Логотип сделан (ключ и адрес-источник совпадают с сетью) — второе снятие задачи не ставит.
    async with sm() as s, s.begin():
        st = await s.get(ShopStore, store.id)
        assert st is not None
        st.logo_wide_key, st.logo_wide_src = "shop/stores/1/logo-wide-abc.png", st.logo_url
    await _sync(2)
    assert logo_calls == [store.id]

    # Сеть сменила адрес логотипа — снятие переписало `logo_url`, задача снова в очереди.
    connector.adapter.info = dataclasses.replace(_info(), logo_url="https://cdn.example/v2.svg")
    await _sync(3)
    assert logo_calls == [store.id, store.id]
    async with sm() as s:
        st = await s.get(ShopStore, store.id)
        assert st is not None and st.logo_url == "https://cdn.example/v2.svg"
        # Источник широкого — ещё старый: его перепишет сама задача логотипа, не снятие.
        assert st.logo_wide_src == "https://cdn.example/logo.png"


async def test_first_sync_creates_store_products_skus_and_category_map(
    sm: SM, connector: FakeConnector
) -> None:
    """Первое снятие: магазин из `StoreInfo`, карточки, SKU, узлы фида в карте (AUTO у
    смапленного, PENDING у несмапленного), медиа-задача на каждую карточку с картинками."""
    await _seed_categories(sm)
    connector.adapter.catalog = [
        _product("g1:синий", skus=_skus()),
        _product("g2:белый", category_key=None, node=UNMAPPED_NODE, path="Женщинам / Жакеты"),
    ]
    media: list[int] = []
    stats = await _run(sm, connector, 0, media=media)

    assert stats.error is None
    assert stats.offers_total == 3 and stats.products_total == 2 and stats.created == 2
    assert stats.active == 1 and stats.unmapped == 1 and stats.hidden == 0
    assert stats.unmapped_nodes == [
        {
            "external_category_id": UNMAPPED_NODE,
            "external_path": "Женщинам / Жакеты",
            "products": 1,
            "examples": ["Пальто шерстяное"],
        }
    ]

    store = await _store(sm)
    assert store.connector_key == "fake_store" and store.network is ShopNetwork.ADMITAD
    assert store.enabled is True and store.placement is ShopPlacement.MAIN
    assert store.legal_name == "ООО «Магазин А»" and store.inn == "7701234567"
    assert store.ad_mark_text == "Реклама · ООО «Магазин А»" and store.erid_default == "2Vtzq"
    assert store.last_sync_at == _at(0)
    assert store.last_sync_stats is not None and store.last_sync_stats["active"] == 1

    products = await _products(sm)
    p1, p2 = products["g1:синий"], products["g2:белый"]
    assert p1.status is ShopProductStatus.ACTIVE and p1.category_key == CAT
    assert p1.has_sizes is True and p1.price == 12990 and p1.attrs["color"] == "синий"
    assert p1.first_seen_at == _at(0) and p1.last_seen_at == _at(0) and p1.missing_streak == 0
    assert p1.pictures == ["https://cdn.example/1.jpg"]  # оригиналы, до медиа-воркера
    assert p2.status is ShopProductStatus.UNMAPPED and p2.category_key is None
    assert sorted(media) == sorted([p1.id, p2.id])

    async with sm() as s:
        skus = (await s.execute(select(ShopSku).where(ShopSku.product_id == p1.id))).scalars().all()
        assert {x.external_id: (x.size, x.stock) for x in skus} == {
            "sku-44": (ItemSize.APPAREL_44, 3),
            "sku-46": (ItemSize.APPAREL_46, 0),
        }
        nodes = {
            m.external_category_id: m
            for m in (await s.execute(select(ShopCategoryMap))).scalars().all()
        }
    assert nodes[NODE].status is ShopCategoryMapStatus.AUTO and nodes[NODE].category_key == CAT
    assert nodes[UNMAPPED_NODE].status is ShopCategoryMapStatus.PENDING
    assert nodes[UNMAPPED_NODE].category_key is None
    assert nodes[UNMAPPED_NODE].external_path == "Женщинам / Жакеты"


async def test_repeat_without_changes_touches_only_last_seen(
    sm: SM, connector: FakeConnector
) -> None:
    """Тот же `content_hash` → поля и SKU не трогаются (те же строки), только `last_seen_at`;
    медиа-задача не ставится, если картинки уже обработаны (необработанные — повторяются: это
    страховка от упавшего CDN). Смена хэша → поля и SKU обновляются, лишний SKU удаляется."""
    await _seed_categories(sm)
    connector.adapter.catalog = [_product("g1:синий", skus=_skus())]
    await _run(sm, connector, 0)
    before = await _products(sm)
    async with sm() as s:
        sku_ids_before = set(
            (await s.execute(select(ShopSku.id).where(ShopSku.product_id == before["g1:синий"].id)))
            .scalars()
            .all()
        )

    # Медиа-воркер ещё не отработал (элемент — строка) → повтор снятия ставит задачу заново.
    media: list[int] = []
    stats = await _run(sm, connector, 1, media=media)
    assert stats.unchanged == 1 and media == [before["g1:синий"].id]

    # Отработал (элемент — словарь с `preview_key`) → повтор без изменений ничего не ставит.
    processed = {
        "src": "https://cdn.example/1.jpg",
        "preview_key": "shop/1/1/abc.jpg",
        "band_key": "shop/1/1/abc-band.png",
        "blurhash": "LKO2",
        "w": 800,
        "h": 1000,
    }
    async with sm() as s, s.begin():
        row = await s.get(ShopProduct, before["g1:синий"].id)
        assert row is not None
        row.pictures = [processed]
    media.clear()
    stats = await _run(sm, connector, 1, media=media)
    assert stats.unchanged == 1 and stats.updated == 0 and stats.created == 0
    assert media == []
    after = await _products(sm)
    p = after["g1:синий"]
    assert p.last_seen_at == _at(1) and p.first_seen_at == _at(0)
    assert p.title == before["g1:синий"].title and p.price == 12990
    async with sm() as s:
        sku_ids_after = set(
            (await s.execute(select(ShopSku.id).where(ShopSku.product_id == p.id))).scalars().all()
        )
    assert sku_ids_after == sku_ids_before

    # Цена и набор размеров изменились → хэш другой → UPDATE + SKU-синк (46 ушёл, 48 пришёл).
    connector.adapter.catalog = [
        _product(
            "g1:синий",
            price=9990,
            old_price=12990,
            skus=[
                NormalizedSku("sku-44", "44", ItemSize.APPAREL_44, stock=1),
                NormalizedSku("sku-48", "48", ItemSize.APPAREL_48, stock=2),
            ],
        )
    ]
    stats = await _run(sm, connector, 2, media=media)
    assert stats.updated == 1 and stats.unchanged == 0
    assert media == []  # картинки те же — медиа не переделывается
    p = (await _products(sm))["g1:синий"]
    assert p.price == 9990 and p.old_price == 12990
    assert p.pictures == [processed]  # обработанная запись пережила UPDATE
    async with sm() as s:
        skus = (await s.execute(select(ShopSku).where(ShopSku.product_id == p.id))).scalars().all()
    assert {x.external_id: x.stock for x in skus} == {"sku-44": 1, "sku-48": 2}


async def test_missing_twice_becomes_sold_out_and_returns_active(
    sm: SM, connector: FakeConnector
) -> None:
    await _seed_categories(sm)
    a, b = _product("a"), _product("b")
    connector.adapter.catalog = [a, b]
    await _run(sm, connector, 0)

    connector.adapter.catalog = [a]
    stats = await _run(sm, connector, 1)
    pb = (await _products(sm))["b"]
    assert stats.missing == 1
    # Один пропуск — ещё не SOLD_OUT.
    assert pb.missing_streak == 1 and pb.status is ShopProductStatus.ACTIVE

    stats = await _run(sm, connector, 2)
    pb = (await _products(sm))["b"]
    assert pb.missing_streak == 2 and pb.status is ShopProductStatus.SOLD_OUT
    assert stats.sold_out == 1 and stats.active == 1
    assert pb.last_seen_at == _at(0)

    connector.adapter.catalog = [a, b]
    stats = await _run(sm, connector, 3)
    pb = (await _products(sm))["b"]
    assert pb.status is ShopProductStatus.ACTIVE and pb.missing_streak == 0
    assert pb.last_seen_at == _at(3) and pb.first_seen_at == _at(0)
    assert stats.sold_out == 0 and stats.active == 2


async def test_excluded_product_is_not_created_and_existing_becomes_hidden(
    sm: SM, connector: FakeConnector
) -> None:
    """D-0.35: исключённая карточка не импортируется; уже импортированная гаснет в HIDDEN
    (на неё могут ссылаться сохранённые), и пропуском в снятии не считается."""
    await _seed_categories(sm)
    connector.adapter.catalog = [
        _product("coat"),
        _product("bra", exclusion_reason="underwear"),
    ]
    stats = await _run(sm, connector, 0)
    products = await _products(sm)
    assert set(products) == {"coat"}
    assert stats.excluded_by_reason == {"underwear": 1} and stats.products_total == 2

    connector.adapter.catalog = [
        _product("coat", exclusion_reason="swimwear"),
        _product("bra", exclusion_reason="underwear"),
    ]
    stats = await _run(sm, connector, 1)
    coat = (await _products(sm))["coat"]
    assert coat.status is ShopProductStatus.HIDDEN
    assert coat.last_seen_at == _at(1) and coat.missing_streak == 0
    assert stats.excluded_by_reason == {"swimwear": 1, "underwear": 1}
    assert stats.hidden == 1 and stats.active == 0 and stats.missing == 0


async def test_unmapped_node_is_pending_and_product_not_active(
    sm: SM, connector: FakeConnector
) -> None:
    """Узел без словаря → PENDING в карте, карточки UNMAPPED; примеры названий — в отчёте (до
    трёх на узел), повтор снятия узел не дублирует."""
    await _seed_categories(sm)
    connector.adapter.catalog = [
        _product(f"j{i}", title=f"Жакет {i}", category_key=None, node="c-7", path="Жакеты")
        for i in range(5)
    ]
    stats = await _run(sm, connector, 0)
    assert stats.active == 0 and stats.unmapped == 5
    assert stats.unmapped_nodes[0]["products"] == 5
    assert stats.unmapped_nodes[0]["examples"] == ["Жакет 0", "Жакет 1", "Жакет 2"]
    await _run(sm, connector, 1)
    async with sm() as s:
        nodes = (await s.execute(select(ShopCategoryMap))).scalars().all()
    assert len(nodes) == 1 and nodes[0].status is ShopCategoryMapStatus.PENDING
    assert all(p.status is ShopProductStatus.UNMAPPED for p in (await _products(sm)).values())


async def test_resolved_node_activates_products_on_next_sync(
    sm: SM, connector: FakeConnector
) -> None:
    """Модератор решил узел в CRM (MANUAL) → следующее снятие делает карточки ACTIVE без участия
    коннектора; IGNORED → карточки HIDDEN. Решение MANUAL сильнее словаря коннектора."""
    await _seed_categories(sm)
    async with sm() as s, s.begin():
        s.add(Category(key="TOPS_JACKETS", name="Жакеты", base_price_points=6))
    connector.adapter.catalog = [
        _product("j1", category_key=None, node="c-7", path="Жакеты"),
        _product("s1", category_key=None, node="c-8", path="Купальники"),
        _product("coat", node=NODE),  # словарь коннектора говорит CAT
    ]
    await _run(sm, connector, 0)
    assert {k: p.status for k, p in (await _products(sm)).items()} == {
        "j1": ShopProductStatus.UNMAPPED,
        "s1": ShopProductStatus.UNMAPPED,
        "coat": ShopProductStatus.ACTIVE,
    }

    async with sm() as s, s.begin():
        nodes = {
            m.external_category_id: m
            for m in (await s.execute(select(ShopCategoryMap))).scalars().all()
        }
        nodes["c-7"].category_key = "TOPS_JACKETS"
        nodes["c-7"].status = ShopCategoryMapStatus.MANUAL
        nodes["c-8"].status = ShopCategoryMapStatus.IGNORED
        # Модератор переназначил и узел пальто — его решение сильнее словаря коннектора.
        nodes[NODE].category_key = "TOPS_JACKETS"
        nodes[NODE].status = ShopCategoryMapStatus.MANUAL

    stats = await _run(sm, connector, 1)
    products = await _products(sm)
    assert products["j1"].status is ShopProductStatus.ACTIVE
    assert products["j1"].category_key == "TOPS_JACKETS"
    assert products["s1"].status is ShopProductStatus.HIDDEN
    assert products["coat"].category_key == "TOPS_JACKETS"
    assert stats.excluded_by_reason == {"ignored_node": 1}
    assert stats.active == 2 and stats.hidden == 1 and stats.unmapped == 0


async def test_unknown_category_key_from_connector_stays_unmapped(
    sm: SM, connector: FakeConnector
) -> None:
    """Словарь коннектора обогнал сид категорий: ключа нет в `categories` → карточка ждёт как
    UNMAPPED, узел в очереди CRM, снятие не падает на FK."""
    connector.adapter.catalog = [_product("x", category_key="NOT_SEEDED_YET")]
    stats = await _run(sm, connector, 0)
    assert stats.error is None
    p = (await _products(sm))["x"]
    assert p.status is ShopProductStatus.UNMAPPED and p.category_key is None
    assert stats.excluded_by_reason == {"unknown_category_key": 1}


async def test_env_disabled_connector_hides_catalog_and_skips_network(
    sm: SM, connector: FakeConnector, monkeypatch: pytest.MonkeyPatch
) -> None:
    """D-0.34: коннектор в `SHOP_DISABLED_CONNECTORS` → каталог HIDDEN, фид не снимается,
    магазин выключен. Регистр и пробелы в env не спасают коннектор."""
    await _seed_categories(sm)
    connector.adapter.catalog = [_product("a"), _product("b")]
    await _run(sm, connector, 0)
    assert connector.adapter.calls == 1

    monkeypatch.setattr(get_settings(), "shop_disabled_connectors", " Fake_Store ,")
    stats = await _run(sm, connector, 1)
    assert connector.adapter.calls == 1  # сети не было
    assert stats.hidden == 2 and stats.active == 0 and stats.error is None
    store = await _store(sm)
    assert store.enabled is False and store.last_sync_at == _at(1)
    assert store.last_sync_stats is not None and store.last_sync_stats["hidden"] == 2
    assert all(p.status is ShopProductStatus.HIDDEN for p in (await _products(sm)).values())

    # Вернули в env → магазин остаётся выключенным, пока CRM не включит (env сильнее, но не вместо).
    monkeypatch.setattr(get_settings(), "shop_disabled_connectors", "")
    await _run(sm, connector, 2)
    assert connector.adapter.calls == 1
    assert (await _store(sm)).enabled is False

    async with sm() as s, s.begin():
        row = (await s.execute(select(ShopStore))).scalar_one()
        row.enabled = True
    stats = await _run(sm, connector, 3)
    assert connector.adapter.calls == 2
    assert stats.active == 2
    assert all(p.status is ShopProductStatus.ACTIVE for p in (await _products(sm)).values())


async def test_crm_disabled_store_hides_catalog_and_skips_network(
    sm: SM, connector: FakeConnector
) -> None:
    await _seed_categories(sm)
    connector.adapter.catalog = [_product("a")]
    await _run(sm, connector, 0)
    async with sm() as s, s.begin():
        row = (await s.execute(select(ShopStore))).scalar_one()
        row.enabled = False
    stats = await _run(sm, connector, 1)
    assert connector.adapter.calls == 1 and stats.hidden == 1
    assert (await _products(sm))["a"].status is ShopProductStatus.HIDDEN


async def test_catalog_drop_over_half_warns_and_notifies_ops(
    sm: SM,
    connector: FakeConnector,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Активных стало на 60 % меньше, чем в прошлом снятии → warning в лог + событие в ops-канал
    (без ПД: ключ коннектора и два числа, дедуп по дню)."""
    await _seed_categories(sm)
    sent: list[dict[str, Any]] = []

    async def _fake_send(*_args: Any, **kwargs: Any) -> int:
        sent.append(kwargs)
        return 1

    monkeypatch.setattr(ops_notify, "send", _fake_send)
    caplog.set_level(logging.WARNING, logger="swap.shop.sync")
    connector.adapter.catalog = [_product(f"p{i}") for i in range(10)]
    await _run(sm, connector, 0)

    connector.adapter.catalog = [_product(f"p{i}") for i in range(4)]  # 10 → 4, −60 %
    # Пропавшие карточки после первого пропуска ещё ACTIVE, активных по-прежнему 10 — тревоги нет.
    stats = await _run(sm, connector, 1)
    assert stats.active == 10 and sent == []

    # Второй пропуск → SOLD_OUT, активных 4 против 10 в прошлом снятии.
    stats = await _run(sm, connector, 2)
    assert stats.active == 4 and stats.sold_out == 6
    assert len(sent) == 1 and sent[0]["event"] is ops_notify.OpsEvent.SHOP_CATALOG_DROP
    assert sent[0]["payload"] == {
        "connector_key": "fake_store",
        "previous_active": 10,
        "active": 4,
    }
    assert sent[0]["entity_id"] == f"fake_store:{_at(2).date().isoformat()}"
    assert any("dropped 10 -> 4" in r.getMessage() for r in caplog.records if r.levelno >= 30)

    # Следующее снятие без изменений: база сравнения — уже 4, тревога не повторяется.
    stats = await _run(sm, connector, 3)
    assert stats.active == 4 and len(sent) == 1


@pytest.mark.parametrize(
    ("previous", "active", "expected"),
    [
        ({"active": 10}, 4, (10, 4)),  # −60 %
        ({"active": 10}, 6, None),  # −40 %
        ({"active": 10}, 5, None),  # ровно половина — не «больше чем на 50 %»
        ({"active": 0}, 0, None),  # пустое прошлое снятие — не база
        ({"active": 10, "error": "boom"}, 0, None),  # прошлое снятие упало
        (None, 0, None),
    ],
)
def test_catalog_drop_threshold(
    previous: dict[str, Any] | None, active: int, expected: tuple[int, int] | None
) -> None:
    from app.services.shop_sync_service import SyncStats, catalog_dropped

    assert catalog_dropped(previous, SyncStats(active=active)) == expected


async def test_network_failure_lands_in_stats_error(sm: SM, connector: FakeConnector) -> None:
    """Сеть упала на втором снятии → `last_sync_stats.error` без исключения наружу, каталог не
    тронут (карточки не считаются пропавшими)."""
    await _seed_categories(sm)
    connector.adapter.catalog = [_product("a")]
    await _run(sm, connector, 0)

    async def _boom(_store_external_id: str) -> AsyncIterator[RawOffer]:
        raise RuntimeError("feed unavailable https://x.example/?_gs_at=SECRET")
        yield  # pragma: no cover  (делает функцию async-генератором по контракту)

    monkeypatch_target = connector.adapter
    monkeypatch_target.fetch_catalog = _boom  # type: ignore[method-assign]
    stats = await _run(sm, connector, 1)
    assert stats.error is not None and stats.error.startswith("RuntimeError")
    store = await _store(sm)
    assert store.last_sync_stats is not None and store.last_sync_stats["error"] == stats.error
    p = (await _products(sm))["a"]
    assert p.status is ShopProductStatus.ACTIVE and p.missing_streak == 0


# ── Медиа (D-0.20) ───────────────────────────────────────────────────────────────────────────


def _jpeg(width: int, height: int, color: tuple[int, int, int] = (200, 40, 40)) -> bytes:
    img = Image.new("RGB", (width, height), color)
    # Градиент по высоте, чтобы блюру было что размывать и полоса не была плоской заливкой.
    for y in range(height):
        for x in range(0, width, max(1, width // 8)):
            img.putpixel((x, y), ((y * 7) % 256, (x * 3) % 256, 90))
    out = io.BytesIO()
    img.save(out, format="JPEG", quality=85)
    return out.getvalue()


def test_band_geometry_matches_card_spec() -> None:
    """Опора 600 pt (высота живой карточки колоды): при превью 1200 px полоса 288 px (144/600),
    блюр 6 px (3 pt), кромка 80 px; при превью 600 px ровно 144 / 3 / 40."""
    band_h, radius, edge = shop_media.band_geometry(1200)
    assert band_h == 288 and radius == pytest.approx(6.0) and edge == 80
    band_h, radius, edge = shop_media.band_geometry(600)
    assert band_h == 144 and radius == pytest.approx(3.0) and edge == 40


def test_band_png_has_soft_top_edge_and_solid_bottom() -> None:
    preview = _jpeg(600, 1200)
    png = shop_media.make_band_png(preview)
    with Image.open(io.BytesIO(png)) as band:
        assert band.format == "PNG" and band.mode == "RGBA"
        # 1200 px превью при опоре 600 pt: полоса 288 px (24 %), кромка 80 px.
        assert band.size == (600, 288)
        alpha = band.getchannel("A")
        assert alpha.getpixel((0, 0)) == 0 and alpha.getpixel((599, 0)) == 0
        assert alpha.getpixel((300, 287)) == 255 and alpha.getpixel((300, 144)) == 255
        # Кромка монотонно растёт сверху вниз до высоты 80 px.
        column = [alpha.getpixel((300, y)) for y in range(80)]
        assert column == sorted(column) and column[-1] == 255
        # Скрим тёмный: полоса темнее исходного низа (10 % к rgb(39,33,40)).
        with Image.open(io.BytesIO(preview)) as src:
            src_px = src.convert("RGB").getpixel((300, 1199))
        band_px = band.convert("RGB").getpixel((300, 239))
        assert sum(band_px) < sum(src_px)


async def _seed_product_with_pictures(sm: SM, pictures: list[Any]) -> int:
    async with sm() as s, s.begin():
        store = ShopStore(
            connector_key="fake_store",
            network=ShopNetwork.ADMITAD,
            ready_for_feed=True,  # D-0.48: фикстура — выпущенный магазин
            external_id="1",
            name="Магазин А",
        )
        s.add(store)
        await s.flush()
        p = ShopProduct(
            store_id=store.id,
            external_key="g1",
            title="Пальто",
            price=1000,
            out_url="https://ad.example/?subid={subid}",
            pictures=pictures,
        )
        s.add(p)
        await s.flush()
        return p.id


async def test_media_is_idempotent_by_src(sm: SM, monkeypatch: pytest.MonkeyPatch) -> None:
    """Повторный запуск не перекачивает обработанные `src`; смена набора картинок сохраняет
    обработанные и докачивает только новые. Ключи публичные (`shop/…`), полоса — PNG (полоса —
    по флагу `shop_media_bands`, выключен с 28.09; здесь проверяется путь с ней)."""
    monkeypatch.setattr(get_settings(), "shop_media_bands", True)
    storage = MemoryStorageProvider()
    fetched: list[str] = []

    async def _fetch(url: str) -> bytes | None:
        fetched.append(url)
        return _jpeg(800, 1000) if url.endswith(".jpg") else None

    a, b, c = "https://cdn.example/a.jpg", "https://cdn.example/b.jpg", "https://cdn.example/c.jpg"
    product_id = await _seed_product_with_pictures(sm, [a, b])

    n = await shop_media.process_product_media(sm, storage, product_id, fetch=_fetch, max_dim=1200)
    assert n == 2 and sorted(fetched) == [a, b]
    async with sm() as s:
        p = await s.get(ShopProduct, product_id)
        assert p is not None
        entries = p.pictures
    assert [e["src"] for e in entries] == [a, b]
    for e in entries:
        assert e["preview_key"].startswith(f"shop/{p.store_id}/{product_id}/")
        assert e["preview_key"].endswith(".jpg") and e["band_key"].endswith("-band.png")
        assert e["w"] == 800 and e["h"] == 1000 and e["blurhash"]
        assert e["preview_key"] in storage.store and e["band_key"] in storage.store
        assert storage.url(e["preview_key"]).startswith("memory://")
    assert p.picture_blur == entries[0]["band_key"]
    with Image.open(io.BytesIO(storage.store[entries[0]["band_key"]])) as band:
        assert band.size == (800, 240) and band.mode == "RGBA"

    fetched.clear()
    n = await shop_media.process_product_media(sm, storage, product_id, fetch=_fetch, max_dim=1200)
    assert n == 0 and fetched == []

    # Снятие фида поменяло набор: b остался, a ушла, c новая → обработанная b переживает слияние.
    from app.services.shop_sync_service import merge_pictures

    async with sm() as s, s.begin():
        p = await s.get(ShopProduct, product_id)
        assert p is not None
        p.pictures = merge_pictures(p.pictures, [b, c])
    n = await shop_media.process_product_media(sm, storage, product_id, fetch=_fetch, max_dim=1200)
    assert n == 1 and fetched == [c]
    async with sm() as s:
        p = await s.get(ShopProduct, product_id)
        assert p is not None
        assert [e["src"] for e in p.pictures] == [b, c]
        assert p.pictures[0] == entries[1]  # та же запись, без перекачки
        assert p.picture_blur == entries[1]["band_key"]


async def test_media_limit_takes_first_frames_only(sm: SM, monkeypatch: pytest.MonkeyPatch) -> None:
    """Владелец 21.09: снятие фида готовит только первые кадры карточки, остальные ждут сигнала
    из ленты. Потолок считается по ПЕРВЫМ кадрам, а не по первым необработанным, иначе каждое
    ночное снятие доедало бы ещё по три и ленивая обработка растаяла бы сама собой."""
    monkeypatch.setattr(get_settings(), "shop_media_bands", True)
    storage = MemoryStorageProvider()
    fetched: list[str] = []

    async def _fetch(url: str) -> bytes | None:
        fetched.append(url)
        return _jpeg(400, 500)

    srcs = [f"https://cdn.example/{i}.jpg" for i in range(6)]
    product_id = await _seed_product_with_pictures(sm, list(srcs))

    n = await shop_media.process_product_media(
        sm, storage, product_id, fetch=_fetch, max_dim=1200, limit=3
    )
    assert n == 3 and fetched == srcs[:3]
    async with sm() as s:
        p = await s.get(ShopProduct, product_id)
        assert p is not None
        assert [shop_media.is_processed(e) for e in p.pictures] == [True] * 3 + [False] * 3
        # Полоса первого кадра готова сразу: именно её видно в ленте.
        assert p.picture_blur == p.pictures[0]["band_key"]

    # Повтор с тем же потолком ничего не доедает: первые три уже обработаны.
    fetched.clear()
    n = await shop_media.process_product_media(
        sm, storage, product_id, fetch=_fetch, max_dim=1200, limit=3
    )
    assert (n, fetched) == (0, [])

    # Сигнал из ленты («тапнул за вторым фото») — без потолка, доготавливаются остальные.
    n = await shop_media.process_product_media(sm, storage, product_id, fetch=_fetch, max_dim=1200)
    assert n == 3 and fetched == srcs[3:]
    async with sm() as s:
        p = await s.get(ShopProduct, product_id)
        assert p is not None
        assert all(shop_media.is_processed(e) for e in p.pictures)


async def test_media_failed_picture_stays_unprocessed(
    sm: SM, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Сбой скачивания одной картинки не роняет карточку: элемент остаётся необработанным (с
    23.09 — словарь со счётчиком неудач, а не голая строка) и подберётся следующим запуском;
    обработанные соседи записываются, полоса берётся с первого ОБРАБОТАННОГО кадра."""
    monkeypatch.setattr(get_settings(), "shop_media_bands", True)
    storage = MemoryStorageProvider()

    async def _fetch(url: str) -> bytes | None:
        return _jpeg(400, 400) if "ok" in url else None

    ok, bad = "https://cdn.example/ok.jpg", "https://cdn.example/bad.jpg"
    product_id = await _seed_product_with_pictures(sm, [bad, ok])
    n = await shop_media.process_product_media(sm, storage, product_id, fetch=_fetch, max_dim=1200)
    assert n == 1
    async with sm() as s:
        p = await s.get(ShopProduct, product_id)
        assert p is not None
        first, second = p.pictures
        assert not shop_media.is_processed(first) and first["src"] == bad and first["fails"] == 1
        assert second["src"] == ok
        assert p.picture_blur == second["band_key"]


@pytest.mark.parametrize(
    ("url", "allowed"),
    [
        ("https://cdn.example/a.jpg", True),
        ("http://cdn.example/a.jpg", True),
        ("ftp://cdn.example/a.jpg", False),
        ("https://localhost/a.jpg", False),
        ("http://127.0.0.1/a.jpg", False),
        ("http://10.0.0.5/a.jpg", False),
        ("http://169.254.169.254/latest/meta-data", False),
        ("not a url", False),
    ],
)
def test_media_url_guard(url: str, allowed: bool) -> None:
    assert shop_media.url_allowed(url) is allowed


# ── Регистрация в воркерах (по образцу test_worker_queues.py) ───────────────────────────────


def test_shop_tasks_are_registered_where_they_run() -> None:
    """`shop_media` — в очереди медиа (D-142) и, на переходное окно, в основной; `shop_sync_store`
    — в основной; крон `shop_sync_all` — в `shop_sync_hour_utc`:10. Задача медиа читает
    `ctx["storage"]`, поэтому у медиа-воркера обязан быть тот же `on_startup`."""
    import inspect

    from app.workers import run as worker_run
    from app.workers import shop as shop_worker

    media = worker_run._media_worker()
    main = worker_run._main_worker()
    assert "shop_media" in {f.name for f in media.functions.values()}
    assert {"shop_media", "shop_sync_store"} <= {f.name for f in main.functions.values()}
    assert media.on_startup is main.on_startup
    assert 'ctx["storage"]' in inspect.getsource(shop_worker.shop_media)
    crons = [c for c in main.cron_jobs if c.name == "cron:shop_sync_all"]
    assert crons and crons[0].hour == get_settings().shop_sync_hour_utc and crons[0].minute == 10


async def test_shop_sync_all_sleeps_while_feature_is_off(monkeypatch: pytest.MonkeyPatch) -> None:
    """Мастер-флаг выключен → крон ничего не ставит и в реестр не ходит."""
    from app.workers import shop as shop_worker

    class _NoRedis:
        async def enqueue_job(self, *_a: Any, **_kw: Any) -> None:
            raise AssertionError("крон не должен ставить задачи при выключенном флаге")

    monkeypatch.setattr(get_settings(), "shop_feed_enabled", False)
    assert await shop_worker.shop_sync_all({"redis": _NoRedis()}) == {
        "skipped": "shop_feed_disabled"
    }


async def test_shop_sync_all_enqueues_every_connector_once_a_day(
    monkeypatch: pytest.MonkeyPatch, connector: FakeConnector
) -> None:
    """Флаг включён → по задаче на КАЖДЫЙ коннектор реестра (и выключенный — его каталог надо
    спрятать), `_job_id` с датой против двойного запуска в один день."""
    from app.workers import shop as shop_worker

    calls: list[tuple[Any, ...]] = []

    class _Redis:
        async def enqueue_job(self, *args: Any, **kwargs: Any) -> object:
            calls.append((args, kwargs))
            return object()

    monkeypatch.setattr(get_settings(), "shop_feed_enabled", True)
    monkeypatch.setattr(shop_worker, "load_shop_package", lambda: _package(connector))
    result = await shop_worker.shop_sync_all({"redis": _Redis()})
    assert result == {"enqueued": ["fake_store"]}
    assert calls[0][0] == ("shop_sync_store", "fake_store")
    assert calls[0][1]["_job_id"].startswith("shop_sync:fake_store:")


# ── Регресс: реальный коннектор пишет сеть/размещение строчными литералами, колонки — enum ──
async def test_upsert_store_accepts_real_connector_literals(sm: SM) -> None:
    """Находка CRM-линии 21.09: `AdmitadFinnFlareConnector.network == "admitad"`, а PG-enum
    `shop_network` знает только `ADMITAD`; фейк в этих тестах прячет расхождение enum'ом."""
    from app.services.shop_sync_service import upsert_store
    from app.shop.dto import StoreInfo as RealStoreInfo
    from app.shop.registry import CONNECTORS

    connector = CONNECTORS["gdeslon_zarina"]
    info = RealStoreInfo(
        external_id="110385",
        name="Магазин Ф",
        legal_name=None,
        inn=None,
        site_url=None,
        logo_url=None,
        ad_mark_text=None,
        erid_default=None,
    )
    async with sm() as session, session.begin():
        store = await upsert_store(session, connector, info, settings=get_settings())
        assert store.network is ShopNetwork.GDESLON
        assert store.placement is ShopPlacement.MAIN
    # Повторный upsert по той же строке идёт через UPDATE-ветку и тоже не должен упасть.
    async with sm() as session, session.begin():
        again = await upsert_store(session, connector, info, settings=get_settings())
        assert again.id == store.id and again.network is ShopNetwork.GDESLON


# ── Интеграция: фикстура → реальный коннектор → apply_products (закрывает слепую зону фейка) ──
async def test_real_connector_products_apply_to_db(sm: SM) -> None:
    """Security 21.09: `product.attrs = dict(p.attrs)` падал на `ProductAttrs` (dataclass), а
    фейк-пакет клал словарь. Здесь весь путь без сети: фикстура Admitad через MockTransport →
    `build_products` реального коннектора → `apply_products` → строки в базе."""
    from app.services.shop_sync_service import apply_products, upsert_store
    from app.shop.dto import StoreInfo as RealStoreInfo
    from app.shop.registry import CONNECTORS
    from app.shop.sync import build_products
    from tests.test_shop_connectors import _admitad_adapter

    await _seed_categories(sm)
    connector = CONNECTORS["admitad_finn_flare"]
    adapter = _admitad_adapter([])
    try:
        raw = [o async for o in adapter.fetch_catalog("115422")]
    finally:
        await adapter.aclose()
    products, report = build_products(connector, raw)
    assert report.offers_total > 0 and products
    info = RealStoreInfo(
        external_id="115422",
        name="Магазин Ф",
        legal_name=None,
        inn=None,
        site_url=None,
        logo_url=None,
        ad_mark_text=None,
        erid_default=None,
    )
    async with sm() as session, session.begin():
        store = await upsert_store(session, connector, info, settings=get_settings())
        stats = await apply_products(session, store, products, _at(0))
    assert stats.created > 0
    rows = await _products(sm)
    any_row = next(iter(rows.values()))
    assert isinstance(any_row.attrs, dict) and "branch" in any_row.attrs
    assert all(r.out_url.startswith("http") for r in rows.values())


async def test_gate31_fixture_applies_with_nodes_auto_and_novelties_pending(sm: SM) -> None:
    """Gate31 (28.09): атомик из названия, узел — запасной. Узлы одежды ложатся в карту CRM
    AUTO (очередь модератора пуста), «Новинки коллекции» типа не дают и остаются PENDING, а
    карточки из них активны по слову названия. Джинсы `W27L30` ложатся нашей шкалой, и фильтр
    «Мой размер» их видит."""
    from app.services.category_service import seed_categories
    from app.services.shop_sync_service import apply_products, upsert_store
    from app.shop.dto import StoreInfo as RealStoreInfo
    from app.shop.registry import CONNECTORS
    from app.shop.sync import build_products
    from tests.test_shop_connectors import GATE31_XML, _feed_adapter

    async with sm() as s, s.begin():
        await seed_categories(s)
    connector = CONNECTORS["admitad_gate31"]
    adapter = _feed_adapter(GATE31_XML)
    try:
        raw = [o async for o in adapter.fetch_catalog("22489")]
    finally:
        await adapter.aclose()
    products, _ = build_products(connector, raw)
    info = RealStoreInfo(
        external_id="22489",
        name="Магазин Г",
        legal_name=None,
        inn=None,
        site_url=None,
        logo_url=None,
        ad_mark_text=None,
        erid_default=None,
    )
    async with sm() as session, session.begin():
        store = await upsert_store(session, connector, info, settings=get_settings())
        stats = await apply_products(session, store, products, _at(0))
    assert (stats.active, stats.unmapped) == (26, 0)

    rows = await _products(sm)
    assert len(rows) == 26, "исключённые карточки не заводятся"
    assert all(r.status is ShopProductStatus.ACTIVE for r in rows.values())
    novelty = rows["platie-mayki-iz-mohera"]
    assert (novelty.category_key, novelty.category_from_title) == ("DRESSES_DRESSES", True)
    parka = rows["parka-parma-so-semnym-kapyushonom-2"]
    assert (parka.category_key, parka.category_from_title) == ("OUTERWEAR_PUFFERS", False)
    assert rows["bryuki-ivi-s-zavyazkami-fe9440"].sizes_in_stock == [
        "APPAREL_40",
        "APPAREL_42",
        "APPAREL_44",
        "APPAREL_46",
    ]
    assert rows["dzhinsy-emma-s-vysokoy-posadkoy"].sizes_in_stock == [
        "APPAREL_42",
        "APPAREL_44",
        "APPAREL_46",
    ]

    async with sm() as s:
        nodes = {m.external_path: m for m in (await s.execute(select(ShopCategoryMap))).scalars()}
    pending = {path for path, m in nodes.items() if m.status is ShopCategoryMapStatus.PENDING}
    assert pending == {"КОЛЛЕКЦИИ / НОВИНКИ КОЛЛЕКЦИИ"}
    assert nodes["ЖЕНСКОЕ / ЖАКЕТЫ И ЖИЛЕТЫ"].status is ShopCategoryMapStatus.AUTO
    assert nodes["ЖЕНСКОЕ / ЖАКЕТЫ И ЖИЛЕТЫ"].category_key == "OUTERWEAR_BLAZERS"


# ── M-1 (security 21.09): SSRF-гард отвергает сокращённые и внутренние хосты ─────────────────
def test_url_allowed_rejects_shorthand_and_internal_hosts() -> None:
    from app.services.shop_media import url_allowed

    for bad in (
        "http://127.1/x.jpg",
        "http://2130706433/x.jpg",
        "http://0x7f000001/x.jpg",
        "http://localhost/x.jpg",
        "http://10.0.0.5/x.jpg",
        "http://169.254.169.254/latest/meta-data",
        "http://[::1]/x.jpg",
        "http://0.0.0.0/x.jpg",
        "ftp://cdn.example/x.jpg",
        "javascript:alert(1)",
    ):
        assert url_allowed(bad) is False, bad
    for ok in ("https://cdn.example/x.jpg", "http://imgng.gdeslon.ru/a/b.jpg", "https://8.8.8.8/x"):
        assert url_allowed(ok) is True, ok


async def test_url_allowed_resolved_rejects_names_pointing_inside(monkeypatch) -> None:
    import asyncio

    from app.services import shop_media

    async def fake_getaddrinfo(host, port, **kw):
        return (
            [(None, None, None, "", ("10.1.2.3", 0))]
            if host == "evil.example"
            else [(None, None, None, "", ("93.184.216.34", 0))]
        )

    loop = asyncio.get_running_loop()
    monkeypatch.setattr(loop, "getaddrinfo", fake_getaddrinfo)
    monkeypatch.setattr(shop_media, "_resolve_ok_until", {})  # кэш вердиктов — свой на тест
    assert await shop_media.url_allowed_resolved("https://evil.example/x.jpg") is False
    assert await shop_media.url_allowed_resolved("https://cdn.example/x.jpg") is True


async def test_url_verdict_caches_ok_but_never_a_failure(monkeypatch) -> None:
    """Прод 24.09: на импорте магазина DNS за 4 минуты отказал 10 946 раз — тысячи одинаковых
    резолвов одного CDN. Положительный ответ по хосту живёт минуту; отказ не кэшируется, а
    «DNS не ответил» отличается от «такого имени нет»: первое — повод повторить, второе — ответ."""
    import asyncio
    import socket

    lookups: list[str] = []

    async def fake_getaddrinfo(host, port, **kw):
        lookups.append(host)
        if host == "flaky.example":
            raise socket.gaierror(socket.EAI_AGAIN, "Temporary failure in name resolution")
        if host == "gone.example":
            raise socket.gaierror(socket.EAI_NONAME, "Name or service not known")
        return [(None, None, None, "", ("93.184.216.34", 0))]

    monkeypatch.setattr(asyncio.get_running_loop(), "getaddrinfo", fake_getaddrinfo)
    monkeypatch.setattr(shop_media, "_resolve_ok_until", {})

    for _ in range(3):
        assert await shop_media.url_verdict("https://cdn.example/a.jpg") == "ok"
    assert lookups == ["cdn.example"]

    assert await shop_media.url_verdict("https://flaky.example/a.jpg") == "dns_failed"
    assert await shop_media.url_verdict("https://flaky.example/b.jpg") == "dns_failed"
    assert await shop_media.url_verdict("https://gone.example/a.jpg") == "no_such_host"
    assert lookups.count("flaky.example") == 2  # сбой не запомнен — следующий раз спросим снова
    assert await shop_media.url_verdict("http://127.0.0.1/a.jpg") == "blocked"


async def test_download_tells_transient_failures_from_dead_links(monkeypatch) -> None:
    """Счётчик до «мёртвого» кадра (`MEDIA_DEAD_AFTER`) должен считать только ответы про саму
    ссылку. Сбой сети, DNS и 5xx CDN с `raise_transient` — исключение, 404 — по-прежнему None;
    без флага (примерка из шкафа, логотип) контракт прежний: None на всё."""
    import httpx

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/busy.jpg":
            return httpx.Response(503)
        if request.url.path == "/gone.jpg":
            return httpx.Response(404)
        raise httpx.ConnectError("connection reset", request=request)

    verdicts = {"dns.example": "dns_failed", "inside.example": "blocked"}

    async def _verdict(url: str) -> str:
        return verdicts.get(httpx.URL(url).host, "ok")

    monkeypatch.setattr(shop_media, "url_verdict", _verdict)
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:

        async def get(url: str, transient: bool) -> object:
            try:
                return await shop_media.download_image_meta(
                    client, url, max_bytes=1_000_000, raise_transient=transient
                )
            except shop_media.TransientFetchError:
                return "transient"

        assert await get("https://cdn.example/busy.jpg", True) == "transient"
        assert await get("https://cdn.example/reset.jpg", True) == "transient"
        assert await get("https://dns.example/a.jpg", True) == "transient"
        assert await get("https://cdn.example/gone.jpg", True) is None
        assert await get("https://inside.example/a.jpg", True) is None
        for url in ("https://cdn.example/busy.jpg", "https://dns.example/a.jpg"):
            assert await get(url, False) is None


async def test_media_transient_failure_does_not_count_toward_dead(sm: SM) -> None:
    """Временный сбой не двигает счётчик попыток: кадр остаётся как был и подберётся следующим
    запуском. Окончательный отказ (None) — по-прежнему попытка."""
    storage = MemoryStorageProvider()
    flaky, dead = "https://cdn.example/flaky.jpg", "https://cdn.example/dead.jpg"

    async def _fetch(url: str) -> bytes | None:
        raise AssertionError("обработка с fetch_meta не ходит в fetch")

    async def _fetch_meta(url: str) -> tuple[bytes, str | None] | None:
        if url == flaky:
            raise shop_media.TransientFetchError("http 503")
        return None

    product_id = await _seed_product_with_pictures(sm, [flaky, dead])
    for _ in range(3):
        n = await shop_media.process_product_media(
            sm, storage, product_id, fetch=_fetch, fetch_meta=_fetch_meta, max_dim=1200
        )
        assert n == 0
    async with sm() as s:
        p = await s.get(ShopProduct, product_id)
        assert p is not None
        first, second = p.pictures
    from app.services.shop_sync_service import is_media_dead, media_fails

    assert media_fails(first) == 0 and not is_media_dead(first)
    assert media_fails(second) == 3 and is_media_dead(second)


# ── QA 21.09, дефект 2: узел-подсказка группы не раздаёт свой атомик соседям ─────────────────


async def test_title_only_atomic_leaves_node_pending_and_neighbours_unmapped(
    sm: SM, connector: FakeConnector
) -> None:
    """Коннектор с узлом-подсказкой группы (Zarina): атомик даёт слово названия, а не узел.

    Карточка со словом — ACTIVE со своим атомиком, узел при этом остаётся PENDING (очередь CRM),
    а безымянная соседка по узлу его НЕ наследует: до правки первая карточка узла заводила
    AUTO-строку, и «Изделие модельное» становилось юбкой по соседу.
    """
    await _seed_categories(sm)
    async with sm() as s, s.begin():
        s.add(Category(key="BOTTOMS_SKIRTS", name="Юбки", base_price_points=6))
    node = "1924"
    connector.adapter.catalog = [
        _product(
            "skirt",
            title="Юбка миди",
            category_key="BOTTOMS_SKIRTS",
            node=node,
            path="Одежда",
            from_title=True,
        ),
        _product(
            "coat2", title="Пальто", category_key=CAT, node=node, path="Одежда", from_title=True
        ),
        _product("void", title="Изделие модельное", category_key=None, node=node, path="Одежда"),
    ]
    stats = await _run(sm, connector, 0)
    products = await _products(sm)
    assert products["skirt"].status is ShopProductStatus.ACTIVE
    assert products["skirt"].category_key == "BOTTOMS_SKIRTS"
    assert products["skirt"].category_from_title is True
    assert products["void"].status is ShopProductStatus.UNMAPPED
    assert products["void"].category_key is None and products["void"].category_from_title is False
    assert stats.unmapped == 1 and stats.active == 2

    async with sm() as s:
        rows = (await s.execute(select(ShopCategoryMap))).scalars().all()
    assert len(rows) == 1
    assert rows[0].status is ShopCategoryMapStatus.PENDING and rows[0].category_key is None
    assert stats.unmapped_nodes[0]["examples"] == ["Изделие модельное"]


async def test_manual_node_decision_spares_products_mapped_by_title(
    sm: SM, connector: FakeConnector
) -> None:
    """Модератор решил «узел-подсказка = юбки»: безымянная карточка получает юбки, а «Пальто»,
    у которого атомик из названия, остаётся пальто (иначе куртки станут юбками)."""
    await _seed_categories(sm)
    async with sm() as s, s.begin():
        s.add(Category(key="BOTTOMS_SKIRTS", name="Юбки", base_price_points=6))
    node = "1924"
    connector.adapter.catalog = [
        _product(
            "coat2", title="Пальто", category_key=CAT, node=node, path="Одежда", from_title=True
        ),
        _product("void", title="Изделие модельное", category_key=None, node=node, path="Одежда"),
    ]
    await _run(sm, connector, 0)
    async with sm() as s, s.begin():
        row = (await s.execute(select(ShopCategoryMap))).scalar_one()
        row.category_key = "BOTTOMS_SKIRTS"
        row.status = ShopCategoryMapStatus.MANUAL

    stats = await _run(sm, connector, 1)
    products = await _products(sm)
    assert products["void"].category_key == "BOTTOMS_SKIRTS"
    assert products["void"].status is ShopProductStatus.ACTIVE
    assert products["coat2"].category_key == CAT  # слово названия сильнее решения по узлу
    assert stats.active == 2 and stats.unmapped == 0


async def test_excluded_product_keeps_reason_for_crm(sm: SM, connector: FakeConnector) -> None:
    """QA 21.09, дефект 8: причина исключения хранится у карточки — по ней CRM понимает, что
    оживлять её нельзя; вернулась живой — причина снимается."""
    await _seed_categories(sm)
    connector.adapter.catalog = [_product("socks")]
    await _run(sm, connector, 0)
    connector.adapter.catalog = [_product("socks", exclusion_reason="excluded_word:носки")]
    await _run(sm, connector, 1)
    row = (await _products(sm))["socks"]
    assert row.status is ShopProductStatus.HIDDEN
    assert row.exclusion_reason == "excluded_word:носки"

    connector.adapter.catalog = [_product("socks")]
    await _run(sm, connector, 2)
    row = (await _products(sm))["socks"]
    assert row.status is ShopProductStatus.ACTIVE and row.exclusion_reason is None


# ── ETag-перепроверка кадров (роадмап Shop §7 п.7, построено 23.09) ──────────────────────────


async def test_recheck_redownloads_only_frames_whose_version_tag_changed(sm: SM) -> None:
    """Магазин обновил карточку в фиде, адреса кадров те же. Обычная задача обработанные записи
    не трогает — и подменённый под тем же адресом кадр жил бы у нас вечно. Перепроверка
    спрашивает HEAD у КАЖДОЙ обработанной записи с меткой версии и перекачивает только те, у
    кого метка сменилась; запись без метки (CDN её не даёт) не перепроверяется."""
    storage = MemoryStorageProvider()
    a, b, c = "https://cdn.example/a.jpg", "https://cdn.example/b.jpg", "https://cdn.example/c.jpg"
    product_id = await _seed_product_with_pictures(sm, [a, b, c])

    tags = {a: "v1", b: "v1", c: None}

    async def _fetch_meta(url: str) -> tuple[bytes, str | None] | None:
        return _jpeg(800, 1000), tags[url]

    async def _fetch(url: str) -> bytes | None:
        return _jpeg(800, 1000)

    n = await shop_media.process_product_media(
        sm, storage, product_id, fetch=_fetch, max_dim=1200, fetch_meta=_fetch_meta
    )
    assert n == 3
    async with sm() as s:
        p = await s.get(ShopProduct, product_id)
        assert p is not None
        first = list(p.pictures)
    assert [e["etag"] for e in first] == ["v1", "v1", None]

    # CDN подменил кадр `a` (новая метка), `b` прежний, `c` метки не давал и не даёт.
    tags[a] = "v2"
    headed: list[str] = []

    async def _head(url: str) -> str | None:
        headed.append(url)
        return tags[url]

    fetched: list[str] = []

    async def _fetch_meta2(url: str) -> tuple[bytes, str | None] | None:
        fetched.append(url)
        return _jpeg(640, 800), tags[url]

    n = await shop_media.process_product_media(
        sm,
        storage,
        product_id,
        fetch=_fetch,
        max_dim=1200,
        recheck=True,
        head=_head,
        fetch_meta=_fetch_meta2,
    )
    assert n == 1
    assert sorted(headed) == [a, b], "HEAD — только по записям с меткой; `c` без метки не трогаем"
    assert fetched == [a], "перекачан ровно подменённый кадр"
    async with sm() as s:
        p = await s.get(ShopProduct, product_id)
        assert p is not None
        after = list(p.pictures)
    assert after[0]["etag"] == "v2" and after[0]["preview_key"] == first[0]["preview_key"]
    assert after[0]["w"] == 640, "запись заменена новой обработкой"
    assert after[1] == first[1] and after[2] == first[2]

    # Без `recheck` та же ситуация проходит мимо: обработанное не трогаем, HEAD не идёт.
    headed.clear()
    fetched.clear()
    tags[b] = "v3"
    n = await shop_media.process_product_media(
        sm, storage, product_id, fetch=_fetch, max_dim=1200, head=_head, fetch_meta=_fetch_meta2
    )
    assert n == 0 and headed == [] and fetched == []


async def test_sync_marks_recheck_when_hash_changed_but_frame_urls_did_not(
    sm: SM, connector: FakeConnector
) -> None:
    """Смена хэша при тех же адресах кадров — единственный сигнал, что кадр под тем же адресом
    могли подменить. Карточка идёт в `media_recheck_ids` (и в `enqueue_recheck`), а не в обычную
    медиа-очередь; если обработанных записей нет, перепроверять нечего — идёт обычная очередь."""
    await _seed_categories(sm)
    connector.adapter.catalog = [_product("g1:синий", skus=_skus())]
    await _run(sm, connector, 0)
    pid = (await _products(sm))["g1:синий"].id

    # Кадр ещё не обработан (строка) → смена цены даёт обычную медиа-задачу, не перепроверку.
    connector.adapter.catalog = [_product("g1:синий", price=9990, skus=_skus())]
    media: list[int] = []
    stats = await _run(sm, connector, 1, media=media)
    assert stats.updated == 1 and stats.media_recheck_ids == []
    assert media == [], "адреса те же — обычной задачи тоже нет, кадр доедет со следующим снятием"

    processed = {
        "src": "https://cdn.example/1.jpg",
        "preview_key": "shop/1/1/abc.jpg",
        "band_key": "shop/1/1/abc-band.png",
        "blurhash": "LKO2",
        "w": 800,
        "h": 1000,
        "etag": '"v1"',
    }
    async with sm() as s, s.begin():
        row = await s.get(ShopProduct, pid)
        assert row is not None
        row.pictures = [processed]

    rechecks: list[int] = []

    async def _recheck(product_id: int) -> None:
        rechecks.append(product_id)

    async def _noop(product_id: int) -> None:
        return None

    # Хэш сменился ещё раз (цена), адреса кадров те же, запись обработана → перепроверка.
    connector.adapter.catalog = [_product("g1:синий", price=8990, skus=_skus())]
    stats = await sync_store(
        sm,
        _package(connector),
        connector,
        get_settings(),
        now=_at(2),
        enqueue_media=_noop,
        enqueue_recheck=_recheck,
    )
    assert stats.updated == 1 and stats.media_recheck_ids == [pid] and rechecks == [pid]

    # Без изменений → ни перепроверки, ни задачи.
    stats = await sync_store(
        sm,
        _package(connector),
        connector,
        get_settings(),
        now=_at(3),
        enqueue_media=_noop,
        enqueue_recheck=_recheck,
    )
    assert stats.unchanged == 1 and stats.media_recheck_ids == [] and rechecks == [pid]


# ── Кадры, которые не скачались (хвост D-0.48, построено 23.09) ─────────────────────────────


async def test_failed_download_counts_attempts_and_keeps_the_frame_unprocessed(sm: SM) -> None:
    """Неудача не пропадает: запись остаётся необработанной (без `preview_key`), но копит
    `fails`; удачный кадр в той же карточке обрабатывается как обычно. Три неудачи — «мёртвый»
    кадр: снятие его больше не гоняет, а CRM показывает отдельным числом."""
    from app.services.shop_sync_service import (
        MEDIA_DEAD_AFTER,
        is_media_dead,
        media_fails,
        media_retryable,
    )

    storage = MemoryStorageProvider()
    dead, alive = "https://cdn.example/dead.jpg", "https://cdn.example/alive.jpg"
    product_id = await _seed_product_with_pictures(sm, [dead, alive])

    async def _fetch(url: str) -> bytes | None:
        return None if url == dead else _jpeg(800, 1000)

    n = await shop_media.process_product_media(sm, storage, product_id, fetch=_fetch, max_dim=1200)
    assert n == 1
    async with sm() as s:
        p = await s.get(ShopProduct, product_id)
        assert p is not None
        first, second = p.pictures
    assert shop_media.is_processed(second)
    assert not shop_media.is_processed(first) and first["src"] == dead
    assert media_fails(first) == 1 and first["failed_at"]
    assert media_retryable(first), "одна неудача — ещё не приговор"

    for expected in (2, MEDIA_DEAD_AFTER):
        n = await shop_media.process_product_media(
            sm, storage, product_id, fetch=_fetch, max_dim=1200
        )
        assert n == 0, "живой кадр уже обработан и не перекачивается"
        async with sm() as s:
            p = await s.get(ShopProduct, product_id)
            assert p is not None
            first = p.pictures[0]
        assert media_fails(first) == expected
    assert is_media_dead(first) and not media_retryable(first)

    # Строка и обработанная запись неудач не имеют — счётчик только у необработанных словарей.
    assert media_fails(dead) == 0 and media_fails(second) == 0


async def test_sync_stops_requeueing_a_dead_frame_but_not_a_live_one(
    sm: SM, connector: FakeConnector
) -> None:
    """Снятие без изменений даёт необработанному кадру ещё шанс раз в сутки — пока он не
    мёртв. Мёртвая ссылка в фиде иначе жила бы в очереди вечно."""
    from app.services.shop_sync_service import MEDIA_DEAD_AFTER

    await _seed_categories(sm)
    connector.adapter.catalog = [_product("g1:синий", skus=_skus())]
    await _run(sm, connector, 0)
    pid = (await _products(sm))["g1:синий"].id

    async def _set_fails(n: int) -> None:
        async with sm() as s, s.begin():
            row = await s.get(ShopProduct, pid)
            assert row is not None
            row.pictures = [
                {"src": "https://cdn.example/1.jpg", "fails": n, "failed_at": "2026-09-23T00:00:00"}
            ]

    await _set_fails(MEDIA_DEAD_AFTER - 1)
    media: list[int] = []
    stats = await _run(sm, connector, 1, media=media)
    assert stats.unchanged == 1 and media == [pid], "две неудачи — снятие ещё пробует"

    await _set_fails(MEDIA_DEAD_AFTER)
    media.clear()
    stats = await _run(sm, connector, 2, media=media)
    assert stats.unchanged == 1 and media == [], "три — мёртвый, снятие больше не гоняет"


# ── Материализованные размеры (D-0.49, фаза C) ─────────────────────────────────────────────


async def test_sizes_in_stock_follows_the_skus_on_every_sync(
    sm: SM, connector: FakeConnector
) -> None:
    """`shop_products.sizes_in_stock` — снимок SKU в наличии, пересчитывается снятием: размер
    появился → в массиве, кончился (`stock = 0`) → выпал, остаток неизвестен → в наличии,
    нераспознанная метка не считается, размеров нет → NULL (как у бэкфилла миграции)."""
    await _seed_categories(sm)
    connector.adapter.catalog = [_product("g1:синий", skus=_skus())]  # 44×3, 46×0
    await _run(sm, connector, 0)
    assert (await _products(sm))["g1:синий"].sizes_in_stock == ["APPAREL_44"]

    connector.adapter.catalog = [
        _product(
            "g1:синий",
            skus=[
                NormalizedSku("sku-44", "44", ItemSize.APPAREL_44, stock=0),
                NormalizedSku("sku-46", "46", ItemSize.APPAREL_46, stock=2),
                NormalizedSku("sku-48", "48", ItemSize.APPAREL_48, stock=None),
                NormalizedSku("sku-os", "One Size", None, stock=7),
            ],
        )
    ]
    await _run(sm, connector, 1)
    assert (await _products(sm))["g1:синий"].sizes_in_stock == ["APPAREL_46", "APPAREL_48"]

    connector.adapter.catalog = [_product("g1:синий", skus=[])]
    await _run(sm, connector, 2)
    assert (await _products(sm))["g1:синий"].sizes_in_stock is None


async def test_sync_writes_feed_features_and_updates_them_on_change(
    sm: SM, connector: FakeConnector
) -> None:
    """План ленты 25.09, Ф3: снятие кладёт признаки фида (семья цвета по слову, ценовая
    полоса) той же транзакцией и обновляет их, когда фид меняет цену."""
    from app.models.shop_product_features import ShopProductFeatures

    await _seed_categories(sm)
    connector.adapter.catalog = [_product("g1:синий")]
    await _run(sm, connector, 0)
    pid = (await _products(sm))["g1:синий"].id
    async with sm() as s:
        row = await s.get(ShopProductFeatures, pid)
    assert row is not None
    assert (row.source, row.feed_color, row.price_band) == ("feed", "BLUE", 5)

    connector.adapter.catalog = [_product("g1:синий", price=990)]
    await _run(sm, connector, 1)
    async with sm() as s:
        row = await s.get(ShopProductFeatures, pid)
    assert row is not None and row.price_band == 0


async def test_media_without_bands_by_default(sm: SM) -> None:
    """Владелец 28.09: стекла под подписью на карточке нет — по умолчанию кадр обрабатывается без
    полосы: ни `band_key`, ни PNG в хранилище, у карточки `picture_blur` пустой."""
    storage = MemoryStorageProvider()

    async def _fetch(url: str) -> bytes | None:
        return _jpeg(600, 900)

    product_id = await _seed_product_with_pictures(sm, ["https://cdn.example/a.jpg"])
    n = await shop_media.process_product_media(sm, storage, product_id, fetch=_fetch, max_dim=1200)
    assert n == 1
    async with sm() as s:
        p = await s.get(ShopProduct, product_id)
        assert p is not None
        (entry,) = p.pictures
    assert shop_media.is_processed(entry)
    assert "band_key" not in entry and "band_h" not in entry
    assert p.picture_blur is None
    assert not any(k.endswith("-band.png") for k in storage.store)


async def test_drop_bands_script_strips_db_then_deletes_files(sm: SM) -> None:
    """Разовый снос полос (28.09): сухой прогон только считает; `apply` убирает `band_key`/
    `band_h` из кадров и `picture_blur` у карточки, потом удаляет файлы. Уже пропавший файл —
    не ошибка; превью и остальные поля кадра не трогаются."""
    from app.scripts.shop_drop_bands import run

    storage = MemoryStorageProvider()
    a, b = "https://cdn.example/a.jpg", "https://cdn.example/b.jpg"
    product_id = await _seed_product_with_pictures(sm, [a, b])
    async with sm() as s, s.begin():
        p = await s.get(ShopProduct, product_id)
        assert p is not None
        p.pictures = [
            {
                "src": a,
                "preview_key": "shop/1/1/a.jpg",
                "band_key": "shop/1/1/a-band.png",
                "band_h": 144,
                "blurhash": "LEHV6nWB",
                "w": 600,
                "h": 900,
            },
            {
                "src": b,
                "preview_key": "shop/1/1/b.jpg",
                "band_key": "shop/1/1/b-band.png",
                "band_h": 144,
                "blurhash": "LEHV6nWB",
                "w": 600,
                "h": 900,
            },
        ]
        p.picture_blur = "shop/1/1/a-band.png"
    for key in ("shop/1/1/a.jpg", "shop/1/1/b.jpg", "shop/1/1/a-band.png"):
        await storage.put(key, b"x", "image/png")  # b-band.png уже пропал — не ошибка

    dry = await run(sm, storage, apply=False)
    assert (dry["products"], dry["bands"], dry["products_updated"]) == (1, 2, 0)
    assert "shop/1/1/a-band.png" in storage.store

    done = await run(sm, storage, apply=True)
    assert done["products_updated"] == 1
    # Удаление отсутствующего ключа идемпотентно (и в памяти, и в S3 `DeleteObject`): считается
    # удалённым, а не ошибкой.
    assert (done["files_deleted"], done["files_failed"]) == (2, 0)
    async with sm() as s:
        p = await s.get(ShopProduct, product_id)
        assert p is not None
        assert p.picture_blur is None
        assert all("band_key" not in e and "band_h" not in e for e in p.pictures)
        assert [e["preview_key"] for e in p.pictures] == ["shop/1/1/a.jpg", "shop/1/1/b.jpg"]
        assert p.pictures[0]["blurhash"] == "LEHV6nWB"
    assert set(storage.store) == {"shop/1/1/a.jpg", "shop/1/1/b.jpg"}
    assert (await run(sm, storage, apply=False))["products"] == 0  # повтор — пусто
