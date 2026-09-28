"""Наличие и ключи Shop (план ленты 25.09: M10, SZ-NULL, M11).

Проверяется ЭФФЕКТ на выдаче, а не «не падает»:
- M10: распроданного по фиду в ленте 0; «Мой размер» не пропускает снятый фидом размер;
  карточка не показывает распроданный размер; вернувшееся в продажу снова в ленте;
- SZ-NULL: `sizes_in_stock` NULL («нет данных») и `[]` («всё распродано») различаются; пропавшая
  из фида карточка уходит из ленты после первого пропуска, а «РАСПРОДАНО» — только после второго;
  пустое снятие при живом каталоге его не стирает;
- M11: смена ключа карточки не создаёт новый товар — старая строка переименовывается с id,
  сердцами, скипами и шкафом; две старые строки сливаются в одну без дублей; сохранённое не
  становится «РАСПРОДАНО».
"""

from __future__ import annotations

import hashlib
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import get_settings
from app.core.security import create_access_token
from app.models.category import Category
from app.models.enums import (
    BgStatus,
    ItemSize,
    ShopInteractionOutcome,
    ShopNetwork,
    ShopPlacement,
    ShopProductStatus,
    WardrobeSourceType,
)
from app.models.shop import ShopFavorite, ShopProduct, ShopSku, ShopStore, ShopSwipeLeft
from app.models.shop_interaction import LANE_ADULT, ShopInteraction
from app.models.user import User
from app.models.wardrobe_item import WardrobeItem
from app.services import shop_sync_service as svc
from app.shop.ports import NormalizedProduct, NormalizedSku

SM = async_sessionmaker[AsyncSession]
CAT = "DRESSES"
T0 = datetime(2026, 9, 25, 2, 10, tzinfo=UTC)


def _at(day: int) -> datetime:
    return T0 + timedelta(days=day)


def _auth(user_id: int) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_access_token(user_id)}"}


@pytest.fixture
def shop_on(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_settings(), "shop_feed_enabled", True)


def _sku(ext: str, size: ItemSize | None, *, stock: int | None = None, ok: bool = True) -> Any:
    return NormalizedSku(ext, ext, size, stock=stock, price=2990, available=ok)


def _product(
    key: str,
    *,
    skus: Sequence[NormalizedSku] = (),
    available: bool = True,
    legacy: Sequence[str] = (),
    pictures: Sequence[str] = ("https://cdn.example/1.jpg",),
) -> NormalizedProduct:
    fingerprint = "|".join(
        [
            key,
            str(available),
            *pictures,
            *(f"{s.external_id}:{s.stock}:{s.available}" for s in skus),
        ]
    )
    return NormalizedProduct(
        external_key=key,
        title=f"Платье {key}",
        vendor="V",
        category_key=CAT,
        group_key=None,
        external_category_id="n1",
        external_category_path="Женщинам / Платья",
        price=2990,
        old_price=None,
        pictures=list(pictures),
        attrs={"branch": "women"},
        has_sizes=bool(skus),
        out_url=f"https://ad.example/g/{key}/?subid={{subid}}",
        destination_url=f"https://shop.example/{key}",
        erid=None,
        available=available,
        skus=list(skus),
        exclusion_reason=None,
        content_hash=hashlib.sha256(fingerprint.encode()).hexdigest(),
        node_category_key=CAT,
        legacy_keys=tuple(legacy),
    )


async def _seed(sm: SM) -> int:
    async with sm() as s, s.begin():
        s.add(Category(key=CAT, name="Платья", base_price_points=9, group_key="DRESSES"))
        store = ShopStore(
            connector_key="admitad_x",
            network=ShopNetwork.ADMITAD,
            external_id="1",
            name="Магазин",
            placement=ShopPlacement.MAIN,
            ready_for_feed=True,
        )
        s.add(store)
        await s.flush()
        return store.id


async def _sync(sm: SM, store_id: int, products: Sequence[NormalizedProduct], day: int) -> Any:
    async with sm() as s, s.begin():
        store = await s.get(ShopStore, store_id)
        assert store is not None
        return await svc.apply_products(s, store, list(products), _at(day))


async def _rows(sm: SM) -> dict[str, ShopProduct]:
    async with sm() as s:
        return {p.external_key: p for p in (await s.scalars(select(ShopProduct))).all()}


async def _user(sm: SM, phone: str) -> int:
    async with sm() as s, s.begin():
        u = User(phone=phone, name="Аня")
        s.add(u)
        await s.flush()
        return u.id


async def _feed_ids(api: httpx.AsyncClient, uid: int, **params: Any) -> list[int]:
    r = await api.get("/shop/feed", headers=_auth(uid), params=params)
    assert r.status_code == 200, r.text
    return [it["id"] for it in r.json()["items"]]


# ── M10: распроданное вне ленты ──────────────────────────────────────────────────────────────


async def test_sold_out_by_feed_leaves_the_feed_and_the_size_filter(
    api: httpx.AsyncClient, sm: SM, shop_on: None
) -> None:
    store_id = await _seed(sm)
    uid = await _user(sm, "+79990000101")
    catalog = [
        # 44 в продаже, 46 снят фидом (остаток неизвестен — так у Спортмастера): до M10 он
        # читался «в наличии» и проходил «Мой размер».
        _product(
            "mixed",
            skus=[_sku("m44", ItemSize.APPAREL_44), _sku("m46", ItemSize.APPAREL_46, ok=False)],
        ),
        # карточка снята фидом целиком
        _product("gone", available=False, skus=[_sku("g44", ItemSize.APPAREL_44, ok=False)]),
        # `available="true"`, но ни одного размера в наличии
        _product("empty", skus=[_sku("e46", ItemSize.APPAREL_46, stock=0)]),
        _product("fine"),
    ]
    await _sync(sm, store_id, catalog, 0)
    rows = await _rows(sm)

    assert rows["mixed"].status is ShopProductStatus.ACTIVE and rows["mixed"].available
    assert rows["mixed"].sizes_in_stock == ["APPAREL_44"]
    assert rows["gone"].status is ShopProductStatus.SOLD_OUT and not rows["gone"].available
    assert rows["empty"].status is ShopProductStatus.SOLD_OUT and not rows["empty"].available
    async with sm() as s:
        stock = dict((await s.execute(select(ShopSku.external_id, ShopSku.stock))).tuples().all())
    assert stock["m46"] == 0 and stock["m44"] is None, "снятый фидом размер — нулевой остаток"

    # Распроданного в выдаче 0.
    feed = await _feed_ids(api, uid)
    assert sorted(feed) == sorted([rows["mixed"].id, rows["fine"].id])
    # «Мой размер» не пропускает недоступный SKU: у mixed 46 снят фидом — под 46 его нет.
    # fine размеров не отдаёт вовсе — проходит любой размер (D-162: нет данных — считаем, что есть).
    assert await _feed_ids(api, uid, sizes="APPAREL_46") == [rows["fine"].id]
    assert sorted(await _feed_ids(api, uid, sizes="APPAREL_44")) == sorted(
        [rows["mixed"].id, rows["fine"].id]
    )
    # Карточка не показывает распроданный размер.
    r = await api.get(f"/shop/products/{rows['mixed'].id}", headers=_auth(uid))
    assert r.status_code == 200, r.text
    assert r.json()["sizes_in_stock"] == ["m44"]
    r = await api.get(f"/shop/products/{rows['gone'].id}", headers=_auth(uid))
    assert r.status_code == 200 and r.json()["status"] == "SOLD_OUT"
    assert r.json()["sizes_in_stock"] == []

    # Вернулось в продажу — снова в ленте, размер снова в фильтре.
    catalog[1] = _product("gone", skus=[_sku("g44", ItemSize.APPAREL_44)])
    await _sync(sm, store_id, catalog, 1)
    assert (await _rows(sm))["gone"].status is ShopProductStatus.ACTIVE
    assert rows["gone"].id in await _feed_ids(api, uid, sizes="APPAREL_44")


async def test_crm_revived_but_unavailable_card_stays_out_of_the_feed(
    api: httpx.AsyncClient, sm: SM, shop_on: None
) -> None:
    """ACTIVE ставит не только снятие (решение по узлу, включение магазина в CRM): распроданное
    по фиду держит вне ленты сам `available`, до ближайшего снятия."""
    store_id = await _seed(sm)
    uid = await _user(sm, "+79990000102")
    await _sync(sm, store_id, [_product("gone", available=False), _product("fine")], 0)
    async with sm() as s, s.begin():
        row = (await s.scalars(select(ShopProduct).where(ShopProduct.external_key == "gone"))).one()
        row.status = ShopProductStatus.ACTIVE
    assert await _feed_ids(api, uid) == [(await _rows(sm))["fine"].id]


async def test_pre_m10_sku_rows_are_healed_without_content_change(sm: SM) -> None:
    """До M10 снятый фидом SKU писался с `stock = NULL`, а хэш карточки с тех пор тот же:
    снятие переписывает SKU и `sizes_in_stock`, не дожидаясь смены содержимого."""
    store_id = await _seed(sm)
    p = _product(
        "old",
        skus=[_sku("o44", ItemSize.APPAREL_44), _sku("o46", ItemSize.APPAREL_46, ok=False)],
    )
    await _sync(sm, store_id, [p], 0)
    async with sm() as s, s.begin():
        for sku in (await s.scalars(select(ShopSku))).all():
            sku.stock = None
        row = (await s.scalars(select(ShopProduct))).one()
        row.sizes_in_stock = ["APPAREL_44", "APPAREL_46"]

    stats = await _sync(sm, store_id, [p], 1)
    assert stats.unchanged == 1
    async with sm() as s:
        stock = dict((await s.execute(select(ShopSku.external_id, ShopSku.stock))).tuples().all())
    assert stock == {"o44": None, "o46": 0}
    assert (await _rows(sm))["old"].sizes_in_stock == ["APPAREL_44"]


# ── SZ-NULL ─────────────────────────────────────────────────────────────────────────────────


async def test_sizes_null_means_no_data_and_empty_means_sold_out(sm: SM) -> None:
    store_id = await _seed(sm)
    await _sync(
        sm,
        store_id,
        [
            _product("nodata"),  # магазин без размеров
            _product("unrecognized", skus=[_sku("u", None)]),  # метка не распознана
            # размеры известны, в наличии ни одного: 44 снят фидом, но есть нераспознанный
            # «One Size» в продаже — карточка жива, а распознанных размеров у неё нет
            _product(
                "soldsizes",
                skus=[_sku("s44", ItemSize.APPAREL_44, ok=False), _sku("os", None, stock=3)],
            ),
        ],
        0,
    )
    rows = await _rows(sm)
    assert rows["nodata"].sizes_in_stock is None
    assert rows["unrecognized"].sizes_in_stock is None
    assert rows["soldsizes"].sizes_in_stock == []
    assert rows["soldsizes"].status is ShopProductStatus.ACTIVE


async def test_missing_card_leaves_feed_at_first_miss_but_is_sold_out_only_at_second(
    api: httpx.AsyncClient, sm: SM, shop_on: None
) -> None:
    store_id = await _seed(sm)
    uid = await _user(sm, "+79990000103")
    a, b = _product("a"), _product("b")
    await _sync(sm, store_id, [a, b], 0)
    ids = {k: r.id for k, r in (await _rows(sm)).items()}
    assert sorted(await _feed_ids(api, uid)) == sorted(ids.values())

    await _sync(sm, store_id, [a], 1)
    rows = await _rows(sm)
    assert rows["b"].status is ShopProductStatus.ACTIVE and rows["b"].missing_streak == 1
    assert await _feed_ids(api, uid) == [ids["a"]], "до M10/SZ-NULL висела бы ещё сутки"

    await _sync(sm, store_id, [a], 2)
    assert (await _rows(sm))["b"].status is ShopProductStatus.SOLD_OUT

    await _sync(sm, store_id, [a, b], 3)
    assert sorted(await _feed_ids(api, uid)) == sorted(ids.values())


async def test_hide_window_is_configurable(
    api: httpx.AsyncClient, sm: SM, shop_on: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "shop_feed_hide_after_misses", 2)
    store_id = await _seed(sm)
    uid = await _user(sm, "+79990000104")
    a, b = _product("a"), _product("b")
    await _sync(sm, store_id, [a, b], 0)
    await _sync(sm, store_id, [a], 1)
    assert len(await _feed_ids(api, uid)) == 2


async def test_empty_snapshot_does_not_wipe_a_live_store(sm: SM) -> None:
    store_id = await _seed(sm)
    await _sync(sm, store_id, [_product("a"), _product("b")], 0)
    stats = await _sync(sm, store_id, [], 1)
    rows = await _rows(sm)
    assert stats.missing == 0 and stats.active == 2
    assert {r.missing_streak for r in rows.values()} == {0}


# ── M11: смена ключа карточки ────────────────────────────────────────────────────────────────


async def test_rekey_keeps_the_row_hearts_skips_wardrobe_and_never_sells_out(
    api: httpx.AsyncClient, sm: SM, shop_on: None
) -> None:
    store_id = await _seed(sm)
    uid = await _user(sm, "+79990000105")
    # Строка со старым ключом Ostin (полный артикул младшего цвета) и всё, что к ней привязано.
    await _sync(sm, store_id, [_product("OW01-14")], 0)
    old = (await _rows(sm))["OW01-14"]
    async with sm() as s, s.begin():
        s.add(ShopFavorite(user_id=uid, product_id=old.id, saved_price=2990))
        s.add(ShopSwipeLeft(user_id=uid, product_id=old.id, until=_at(30)))
        s.add(
            WardrobeItem(
                user_id=uid,
                source_type=WardrobeSourceType.SHOP_PRODUCT,
                shop_product_id=old.id,
                original_photo_key="wardrobe/x.jpg",
                bg_status=BgStatus.DONE,
            )
        )
        row = await s.get(ShopProduct, old.id)
        assert row is not None
        row.frame_analysis = {"v": 1, "order": ["https://cdn.example/1.jpg"]}

    new = _product("OW01~abc", legacy=("OW01-95", "OW01-14"))
    for day in (1, 2, 3):
        stats = await _sync(sm, store_id, [new], day)
    rows = await _rows(sm)
    assert set(rows) == {"OW01~abc"}, "новый товар не создан"
    row = rows["OW01~abc"]
    assert row.id == old.id and row.status is ShopProductStatus.ACTIVE
    assert row.first_seen_at == _at(0), "для ленты это не новинка"
    assert row.frame_analysis is not None, "разметка кадров не оплачивается заново"
    assert stats.rekeyed == 0, "переименование одно, дальше обычное обновление"
    async with sm() as s:
        assert (await s.scalars(select(ShopFavorite.product_id))).all() == [old.id]
        assert (await s.scalars(select(ShopSwipeLeft.product_id))).all() == [old.id]
        assert (await s.scalars(select(WardrobeItem.shop_product_id))).all() == [old.id]
    r = await api.get("/favorites/all", headers=_auth(uid))
    assert r.status_code == 200, r.text
    assert len(r.json()) == 1, r.json()
    assert "SOLD_OUT" not in r.text, "сохранённое не становится «РАСПРОДАНО»"
    assert str(old.id) in r.text


async def test_two_old_price_buckets_merge_into_one_card_without_duplicates(sm: SM) -> None:
    store_id = await _seed(sm)
    anna = await _user(sm, "+79990000106")
    olga = await _user(sm, "+79990000107")
    await _sync(sm, store_id, [_product("OW02-01"), _product("OW02-98")], 0)
    rows = await _rows(sm)
    first, second = rows["OW02-01"], rows["OW02-98"]
    processed = {"src": "https://cdn.example/98.jpg", "preview_key": "shop/98.jpg"}
    async with sm() as s, s.begin():
        # Аня сохранила обе подгруппы, Оля — только вторую.
        s.add_all(
            [
                ShopFavorite(user_id=anna, product_id=first.id, saved_price=2990),
                ShopFavorite(user_id=anna, product_id=second.id, saved_price=1999),
                ShopFavorite(user_id=olga, product_id=second.id, saved_price=1999),
                ShopSwipeLeft(user_id=olga, product_id=second.id, until=_at(7)),
            ]
        )
        row = await s.get(ShopProduct, second.id)
        assert row is not None
        row.pictures = [processed]

    merged = _product(
        "OW02~abc",
        legacy=("OW02-01", "OW02-98"),
        pictures=("https://cdn.example/1.jpg", "https://cdn.example/98.jpg"),
    )
    stats = await _sync(sm, store_id, [merged], 1)
    assert stats.rekeyed == 1 and stats.merged == 1 and stats.created == 0
    rows = await _rows(sm)
    survivor = rows["OW02~abc"]
    assert survivor.id == first.id, "выживает старшая строка"
    assert processed in survivor.pictures, "обработанный кадр слитой строки не качается заново"
    loser = rows["OW02-98"]
    assert loser.status is ShopProductStatus.HIDDEN
    assert loser.exclusion_reason == f"merged_into:{first.id}"
    async with sm() as s:
        favs = sorted(
            (await s.execute(select(ShopFavorite.user_id, ShopFavorite.product_id))).tuples()
        )
        lefts = (await s.execute(select(ShopSwipeLeft.user_id, ShopSwipeLeft.product_id))).tuples()
        assert favs == sorted([(anna, first.id), (olga, first.id)]), "сердце Ани не задвоилось"
        assert list(lefts) == [(olga, first.id)]

    # Слитая строка больше никого не усыновляет и не всплывает: второе снятие — обычное.
    stats = await _sync(sm, store_id, [merged], 2)
    assert stats.rekeyed == 0 and stats.merged == 0
    assert (await _rows(sm))["OW02-98"].status is ShopProductStatus.HIDDEN


async def test_live_card_is_never_adopted_by_another_key(sm: SM) -> None:
    """Старый ключ, который сам есть в текущем снятии, — живая карточка, а не прошлое имя."""
    store_id = await _seed(sm)
    await _sync(sm, store_id, [_product("K-1")], 0)
    stats = await _sync(sm, store_id, [_product("K-1"), _product("K~new", legacy=("K-1",))], 1)
    rows = await _rows(sm)
    assert stats.rekeyed == 0 and set(rows) == {"K-1", "K~new"}


# ── Ревью пакета: сетка магазина, пути CRM, лечение снимка, слитые строки ─────────────────────


async def test_store_grid_hides_sold_out_and_missing_like_the_feed(
    api: httpx.AsyncClient, sm: SM, shop_on: None
) -> None:
    """«Распроданного в выдаче 0» касается и сетки магазина: иначе карточка, убранная из колоды,
    всплывала бы на соседнем экране (и та, что пропала из фида, и распроданная, ожившая в CRM)."""
    store_id = await _seed(sm)
    uid = await _user(sm, "+79990000108")
    fine, gone, missing = _product("fine"), _product("gone", available=False), _product("miss")
    await _sync(sm, store_id, [fine, gone, missing], 0)
    await _sync(sm, store_id, [fine, gone], 1)
    rows = await _rows(sm)
    async with sm() as s, s.begin():
        row = await s.get(ShopProduct, rows["gone"].id)
        assert row is not None
        row.status = ShopProductStatus.ACTIVE  # как после старого пути CRM

    r = await api.get(f"/shop/stores/{store_id}", headers=_auth(uid))
    assert r.status_code == 200, r.text
    assert [it["id"] for it in r.json()["items"]] == [rows["fine"].id]
    assert r.json()["products_count"] == 1


async def test_crm_paths_do_not_revive_a_card_sold_out_by_feed(sm: SM) -> None:
    """Включение магазина и решение по узлу ставят распроданной по фиду SOLD_OUT, а не ACTIVE:
    статус читают сохранённые («РАСПРОДАНО»), «В гардероб» и сердце, не только лента."""
    from dataclasses import replace

    from app.models.enums import ShopCategoryMapStatus
    from app.models.shop import ShopCategoryMap
    from app.services import admin_shop_service

    store_id = await _seed(sm)
    unmapped = replace(
        _product("node", available=False),
        category_key=None,
        node_category_key=None,
        external_category_id="n2",
    )
    await _sync(sm, store_id, [_product("gone", available=False), _product("fine"), unmapped], 0)
    rows = await _rows(sm)
    assert rows["node"].status is ShopProductStatus.UNMAPPED and not rows["node"].available

    async with sm() as s, s.begin():
        store = await s.get(ShopStore, store_id)
        assert store is not None
        for p in (await s.scalars(select(ShopProduct))).all():
            p.status = ShopProductStatus.HIDDEN
        await s.flush()
        await admin_shop_service.revive_store_products(s, store)
    rows = await _rows(sm)
    assert rows["gone"].status is ShopProductStatus.SOLD_OUT
    assert rows["fine"].status is ShopProductStatus.ACTIVE
    assert rows["node"].status is ShopProductStatus.UNMAPPED

    async with sm() as s, s.begin():
        node = (
            await s.scalars(
                select(ShopCategoryMap).where(
                    ShopCategoryMap.store_id == store_id,
                    ShopCategoryMap.external_category_id == "n2",
                )
            )
        ).one()
        assert node.status is ShopCategoryMapStatus.PENDING
        await admin_shop_service.decide_category_map(
            s,
            get_settings(),
            map_id=node.id,
            category_key=CAT,
            moderator_id=await _moderator(s),
            moderator_ip=None,
        )
    assert (await _rows(sm))["node"].status is ShopProductStatus.SOLD_OUT


async def _moderator(s: AsyncSession) -> int:
    u = User(phone="+79990000199", name="Модератор")
    s.add(u)
    await s.flush()
    return u.id


async def test_pre_sz_null_snapshot_heals_to_empty_list_without_content_change(sm: SM) -> None:
    """Размеры есть, в наличии ни одного (остаток 0, фид их не снимал): до SZ-NULL снимок лежал
    NULL. Хэш с тех пор тот же, и снятие всё равно пишет `[]` — «всё распродано», не «не знаем»."""
    store_id = await _seed(sm)
    p = _product("zero", skus=[_sku("z44", ItemSize.APPAREL_44, stock=0)])
    await _sync(sm, store_id, [p], 0)
    async with sm() as s, s.begin():
        row = (await s.scalars(select(ShopProduct))).one()
        row.sizes_in_stock = None
    stats = await _sync(sm, store_id, [p], 1)
    assert stats.unchanged == 1
    assert (await _rows(sm))["zero"].sizes_in_stock == []


async def test_merged_row_is_never_adopted_again(sm: SM) -> None:
    """Слитая строка отдала сердца выжившей; если модель потом переименуют (новый ключ), под
    новым ключом оживает выжившая по своим прежним артикулам, а не пустой двойник."""
    store_id = await _seed(sm)
    await _sync(sm, store_id, [_product("OW03-01"), _product("OW03-98")], 0)
    first = (await _rows(sm))["OW03-01"]
    await _sync(sm, store_id, [_product("OW03~a", legacy=("OW03-01", "OW03-98"))], 1)
    # Переименованная модель: строки по новому ключу нет, прежние артикулы те же. Живой строки
    # с таким артикулом больше нет (выжившая уже под ключом OW03~a) — заводится новая карточка,
    # слитая OW03-98 остаётся погашенной.
    stats = await _sync(sm, store_id, [_product("OW03~b", legacy=("OW03-01", "OW03-98"))], 2)
    rows = await _rows(sm)
    assert stats.rekeyed == 0 and stats.created == 1
    assert rows["OW03-98"].status is ShopProductStatus.HIDDEN
    assert rows["OW03~a"].id == first.id


# ── Ревью пакета, второй проход: распроданное по пропускам, SKU без SELECT, слияние скипов ──────


async def test_sold_out_by_misses_shows_no_sizes(
    api: httpx.AsyncClient, sm: SM, shop_on: None
) -> None:
    """Ушедшая из фида карточка (SOLD_OUT по двум пропускам, `available` у неё прежний) в
    сохранённых не показывает размеры «в наличии»: купить их уже нельзя."""
    store_id = await _seed(sm)
    uid = await _user(sm, "+79990000110")
    p = _product("gone", skus=[_sku("g44", ItemSize.APPAREL_44, stock=2)])
    await _sync(sm, store_id, [p], 0)
    pid = (await _rows(sm))["gone"].id
    r = await api.get(f"/shop/products/{pid}", headers=_auth(uid))
    assert r.json()["sizes_in_stock"] == ["g44"]

    await _sync(sm, store_id, [], 1)  # пустое снятие при живом каталоге не считается пропуском
    await _sync(sm, store_id, [_product("other")], 1)
    await _sync(sm, store_id, [_product("other")], 2)
    row = (await _rows(sm))["gone"]
    assert row.status is ShopProductStatus.SOLD_OUT and row.available
    r = await api.get(f"/shop/products/{pid}", headers=_auth(uid))
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "SOLD_OUT" and r.json()["sizes_in_stock"] == []


async def test_unrecognized_sold_size_is_zeroed_without_a_per_card_select(sm: SM) -> None:
    """Снятый фидом SKU с нераспознанной меткой снимок `sizes_in_stock` не двигает. До M10 он
    лежал с `stock = NULL` и показывался на карточке «в наличии»: снятие обнуляет его пакетным
    UPDATE, и в установившемся режиме SELECT по SKU на каждую карточку не делает."""
    from sqlalchemy import event

    store_id = await _seed(sm)
    products = [
        _product(
            f"c{i}",
            skus=[_sku(f"c{i}-44", ItemSize.APPAREL_44), _sku(f"c{i}-os", None, ok=False)],
        )
        for i in range(3)
    ]
    await _sync(sm, store_id, products, 0)
    async with sm() as s, s.begin():
        for sku in (await s.scalars(select(ShopSku))).all():
            sku.stock = None  # как писалось до M10

    statements: list[str] = []

    def _log(_conn: Any, _cursor: Any, sql: str, *_a: Any) -> None:
        statements.append(sql)

    engine = sm.kw["bind"].sync_engine
    event.listen(engine, "before_cursor_execute", _log)
    try:
        stats = await _sync(sm, store_id, products, 1)
    finally:
        event.remove(engine, "before_cursor_execute", _log)
    assert stats.unchanged == 3
    async with sm() as s:
        stock = dict((await s.execute(select(ShopSku.external_id, ShopSku.stock))).tuples().all())
    assert all(stock[f"c{i}-os"] == 0 for i in range(3)), stock
    assert all(stock[f"c{i}-44"] is None for i in range(3)), stock
    sku_selects = [
        q for q in statements if q.lstrip().upper().startswith("SELECT") and "shop_skus" in q
    ]
    assert sku_selects == [], "обнуление без SELECT на карточку"
    sku_updates = [
        q for q in statements if q.lstrip().upper().startswith("UPDATE shop_skus".upper())
    ]
    assert len(sku_updates) == 1, "один UPDATE на батч"


async def test_merge_keeps_the_later_skip_of_the_two(sm: SM) -> None:
    """Человек скрыл обе ценовые подгруппы на разные сроки: после слияния скрытие не короче."""
    store_id = await _seed(sm)
    uid = await _user(sm, "+79990000111")
    await _sync(sm, store_id, [_product("OW04-01"), _product("OW04-98")], 0)
    rows = await _rows(sm)
    async with sm() as s, s.begin():
        s.add_all(
            [
                ShopSwipeLeft(user_id=uid, product_id=rows["OW04-01"].id, until=_at(3)),
                ShopSwipeLeft(user_id=uid, product_id=rows["OW04-98"].id, until=_at(9)),
            ]
        )
    await _sync(sm, store_id, [_product("OW04~a", legacy=("OW04-01", "OW04-98"))], 1)
    async with sm() as s:
        lefts = (await s.execute(select(ShopSwipeLeft.product_id, ShopSwipeLeft.until))).all()
    assert [(pid, until) for pid, until in lefts] == [(rows["OW04-01"].id, _at(9))]


async def test_merge_moves_the_decision_journal_to_the_survivor(sm: SM) -> None:
    """Журнал решений (S-LOG) едет на выжившую строку вместе с сердцами: решение по старой ценовой
    подгруппе остаётся фактом о той же вещи, а не повисает на погашенной строке."""
    store_id = await _seed(sm)
    uid = await _user(sm, "+79990000112")
    await _sync(sm, store_id, [_product("OW05-01"), _product("OW05-98")], 0)
    rows = await _rows(sm)
    async with sm() as s, s.begin():
        s.add_all(
            [
                ShopInteraction(
                    user_id=uid,
                    product_id=rows[key].id,
                    store_id=store_id,
                    outcome=outcome,
                    lane=LANE_ADULT,
                )
                for key, outcome in (
                    ("OW05-01", ShopInteractionOutcome.HEART),
                    ("OW05-98", ShopInteractionOutcome.SKIP),
                    ("OW05-98", ShopInteractionOutcome.HEART),
                )
            ]
        )
    await _sync(sm, store_id, [_product("OW05~a", legacy=("OW05-01", "OW05-98"))], 1)
    async with sm() as s:
        pids = (await s.scalars(select(ShopInteraction.product_id))).all()
    assert pids == [rows["OW05-01"].id] * 3, "строки журнала не остались на слитой строке"
