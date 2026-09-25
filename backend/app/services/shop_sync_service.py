"""Снятие фида магазина в `shop_*` (08-ui-final §1.4, 19-feed-mapping §5).

Чистая логика поверх сессии: сюда приходит уже нормализованный список карточек
(`app/shop/ports.py::NormalizedProduct`), отсюда уходит `SyncStats`. Сети здесь нет, транзакцией
владеет вызывающий (`workers/shop.py`): одно снятие магазина = одна транзакция, батчи по 500
карточек между `flush`.

Жизненный цикл карточки (статусы `ShopProductStatus`):

- есть в снятии, узел смаплен            → ACTIVE, `last_seen_at = now`, `missing_streak = 0`
- есть в снятии, но распродана (M10)     → SOLD_OUT: `available="false"` у карточки или ни одного
                                           SKU в наличии; вернулась в продажу — снова ACTIVE
- есть в снятии, узел без решения        → UNMAPPED + узел PENDING в `shop_category_map`
- есть в снятии, исключена (D-0.35)      → не создаётся; если уже была — HIDDEN
- нет в снятии                           → `missing_streak += 1`: из ленты уходит сразу
                                           (`shop_feed_hide_after_misses`, SZ-NULL), два подряд
                                           → SOLD_OUT (сохранённое не мигает от одного сбоя)
- вернулась после SOLD_OUT               → снова ACTIVE/UNMAPPED, streak 0
- магазин выключен (CRM или env)         → все карточки HIDDEN, снятие не применяется
- ключ карточки сменился (M11)           → строка со старым ключом (`legacy_keys`)
                                           переименовывается: id, сердца, скипы, шкаф и разметка
                                           кадров остаются при ней

Наличие SKU (M10): колонки `available` в `shop_skus` нет, поэтому SKU, снятый с продажи по фиду,
пишется с `stock = 0` — и фильтр «Мой размер», и слагаемое размера, и размеры на карточке читают
наличие только по `stock`.

Приоритет источников категории: решение модератора в карте (MANUAL / IGNORED) сильнее словаря
коннектора, словарь сильнее AUTO-записи прошлых снятий, PENDING ничего не даёт. Решённый узел
подхватывается следующим снятием без участия коннектора: карточки узла становятся ACTIVE.

Единственное исключение из «MANUAL сильнее всех» — карточка, чей атомик пришёл из СЛОВА
НАЗВАНИЯ, а не из узла (`node_category_key is None`, колонка `category_from_title`). У Zarina
узел сети даёт в лучшем случае группу: в одном узле лежат и юбки, и куртки, и решение модератора
по узлу переклеило бы куртки в юбки (QA 21.09, дефект 2). Поэтому AUTO-строка на узел заводится
ТОЛЬКО когда атомик дал сам узел, а MANUAL применяется только к карточкам без атомика из названия.

`content_hash` (считает коннектор, вместе с SKU): совпал → UPDATE полей и SKU пропускается,
трогаются только `last_seen_at` / `missing_streak` / статус / `category_key`. Не совпал → все
поля, SKU (upsert по `external_id`, лишние удаляются) и, при смене набора `pictures`, постановка
медиа-задачи (через `SyncStats.media_product_ids`, ставит вызывающий ПОСЛЕ коммита).

`pictures` в базе — список, где элемент либо `str` (оригинал, ещё не обработан), либо
`{src, preview_key, band_key, blurhash, w, h}` (обработан `shop_media`). При смене набора уже
обработанные записи с тем же `src` сохраняются — медиа-воркер идемпотентен по `src`.
"""

from __future__ import annotations

import logging
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, cast

from sqlalchemy import delete, exists, func, or_, select, tuple_, update
from sqlalchemy.engine import CursorResult
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.core.config import Settings
from app.models.category import Category
from app.models.enums import (
    ItemSize,
    ShopCategoryMapStatus,
    ShopNetwork,
    ShopPlacement,
    ShopProductStatus,
    WardrobeSourceType,
)
from app.models.shop import (
    ShopCategoryMap,
    ShopFavorite,
    ShopProduct,
    ShopSku,
    ShopStore,
    ShopSwipeLeft,
)
from app.models.shop_interaction import ShopInteraction
from app.models.wardrobe_item import WardrobeItem
from app.services import shop_features
from app.shop.ports import NormalizedProduct, StoreConnector, StoreInfo

_log = logging.getLogger("swap.shop.sync")

BATCH_SIZE = 500
# Пар (карточка, SKU) в одном UPDATE обнуления остатка (`_zero_unavailable_skus`).
_ZERO_SKUS_CHUNK = 2000
# Два пропуска подряд → SOLD_OUT (19-feed-mapping §5 п.3).
SOLD_OUT_AFTER_MISSES = 2
# Сколько несматченных узлов кладём в `last_sync_stats` (остальные — в карте категорий).
UNMAPPED_NODES_IN_STATS = 20
UNMAPPED_EXAMPLES_PER_NODE = 3
# Порог тревоги: активных стало меньше половины от прошлого снятия (08-ui-final §1.4).
CATALOG_DROP_RATIO = 0.5

# Код причины для карточек, чей узел модератор пометил IGNORED (D-0.35) — считается в
# `excluded_by_reason` рядом с причинами коннектора.
IGNORED_NODE_REASON = "ignored_node"
# Код причины для `category_key`, которого нет в `categories` (словарь коннектора обогнал сид).
UNKNOWN_CATEGORY_REASON = "unknown_category_key"
# Длина колонки `shop_products.exclusion_reason` (причина с подробностью: `excluded_word:…`).
EXCLUSION_REASON_MAX = 120


def sync_lock_key(connector_key: str) -> str:
    """Valkey-лок одного снятия. Живёт здесь, а не в воркере: его читает и CRM, чтобы ответить
    409 на «Снять фид сейчас», пока снятие идёт (QA 21.09, дефект 6 = security L-3)."""
    return f"shop:sync:lock:{connector_key}"


@dataclass(slots=True)
class SyncStats:
    """Счётчики одного снятия. `as_json()` — то, что ложится в `shop_stores.last_sync_stats`."""

    offers_total: int = 0
    products_total: int = 0
    created: int = 0
    updated: int = 0
    unchanged: int = 0
    missing: int = 0
    duplicates: int = 0
    active: int = 0
    unmapped: int = 0
    hidden: int = 0
    sold_out: int = 0
    # M11: строк, переименованных со старого ключа, и строк, слитых в них (две ценовые подгруппы
    # старого правила стали одной карточкой).
    rekeyed: int = 0
    merged: int = 0
    excluded_by_reason: dict[str, int] = field(default_factory=dict)
    unmapped_nodes: list[dict[str, Any]] = field(default_factory=list)
    duration_ms: int = 0
    error: str | None = None
    # Карточки, которым нужна медиа-задача (новые / со сменой `pictures`). В jsonb не пишется:
    # это план действий вызывающего, а не итог снятия.
    media_product_ids: list[int] = field(default_factory=list)
    # Карточки на ПЕРЕПРОВЕРКУ кадров (роадмап Shop §7 п.7, 23.09): фид обновил карточку, а адреса
    # кадров те же — кадр под тем же адресом мог быть подменён, HEAD по метке версии это узнает.
    # Тоже план действий, не итог; ограничено обновлёнными карточками, чтобы HEAD не шёл по
    # всему каталогу каждую ночь.
    media_recheck_ids: list[int] = field(default_factory=list)

    def as_json(self) -> dict[str, Any]:
        return {
            "offers_total": self.offers_total,
            "products_total": self.products_total,
            "created": self.created,
            "updated": self.updated,
            "unchanged": self.unchanged,
            "missing": self.missing,
            "duplicates": self.duplicates,
            "active": self.active,
            "unmapped": self.unmapped,
            "hidden": self.hidden,
            "sold_out": self.sold_out,
            "rekeyed": self.rekeyed,
            "merged": self.merged,
            "excluded_by_reason": dict(self.excluded_by_reason),
            "unmapped_nodes": list(self.unmapped_nodes),
            "duration_ms": self.duration_ms,
            "error": self.error,
        }


# ── Магазин ──────────────────────────────────────────────────────────────────────────────────


def connector_env_disabled(settings: Settings, connector_key: str) -> bool:
    """D-0.34: env-выключатель сильнее CRM. Сравнение по lower/strip — см. Settings."""
    return connector_key.strip().lower() in settings.shop_disabled_connector_keys


async def upsert_store(
    session: AsyncSession,
    connector: StoreConnector,
    info: StoreInfo,
    *,
    settings: Settings,
) -> ShopStore:
    """Строка `shop_stores` по `connector_key`: создать или обновить то, что приходит из сети.

    `enabled`: env-выключатель (`SHOP_DISABLED_CONNECTORS`) всегда гасит; иначе на создании
    магазин включён, а на обновлении сохраняется значение из CRM. Иначе ежесуточное снятие
    молча возвращало бы магазин, выключенный модератором (модель: «env-выключатель отдельный,
    сильнее этого» — сильнее, но не вместо).

    `cities` и `placement` из CRM не трогаются: сеть про них не знает (D-0.28).
    """
    store = await session.scalar(
        select(ShopStore).where(ShopStore.connector_key == connector.key).with_for_update()
    )
    env_disabled = connector_env_disabled(settings, connector.key)
    # Реальные коннекторы (`app/shop/connectors`) держат сеть и размещение строчными литералами
    # (`"admitad"`, `"main"`), колонки — PG-enum'ы с верхним регистром: приводим здесь, в
    # единственной точке записи, иначе первое живое снятие падает на INSERT (находка CRM-линии).
    network = ShopNetwork(str(connector.network).upper())
    placement = ShopPlacement(str(connector.placement).upper())
    if store is None:
        store = ShopStore(
            connector_key=connector.key,
            network=network,
            external_id=info.external_id or connector.external_id,
            name=info.name,
            placement=placement,
            enabled=not env_disabled,
        )
        session.add(store)
    elif env_disabled:
        store.enabled = False
    store.network = network
    store.external_id = info.external_id or connector.external_id
    store.name = info.name[:120]
    store.legal_name = _clip(info.legal_name, 300)
    store.inn = _clip(info.inn, 12)
    store.site_url = _clip(info.site_url, 500)
    store.logo_url = _clip(info.logo_url, 500)
    store.ad_mark_text = _clip(info.ad_mark_text, 300)
    store.erid_default = _clip(info.erid_default, 60)
    await session.flush()
    return store


async def hide_store_products(session: AsyncSession, store: ShopStore) -> int:
    """Магазин выключен (CRM или env): весь его каталог → HIDDEN. Возвращает число переведённых."""
    result = await session.execute(
        update(ShopProduct)
        .where(ShopProduct.store_id == store.id, ShopProduct.status != ShopProductStatus.HIDDEN)
        .values(status=ShopProductStatus.HIDDEN)
    )
    return int(cast("CursorResult[Any]", result).rowcount or 0)


# ── Снятие ───────────────────────────────────────────────────────────────────────────────────


@dataclass(slots=True)
class _NodeAcc:
    external_category_id: str
    external_path: str | None
    products: int = 0
    examples: list[str] = field(default_factory=list)


async def apply_products(
    session: AsyncSession,
    store: ShopStore,
    products: Sequence[NormalizedProduct],
    now: datetime,
) -> SyncStats:
    """Применить снятие к каталогу магазина. Вызывающий держит транзакцию и `store` под локом.

    Магазин выключен → каталог в HIDDEN, снятие не применяется (счётчики только по статусам).
    """
    stats = SyncStats(products_total=len(products))
    if not store.enabled:
        stats.hidden = await hide_store_products(session, store)
        await _count_statuses(session, store, stats)
        return stats

    known_keys = set((await session.scalars(select(Category.key))).all())
    cat_map = await _load_category_map(session, store)
    unmapped_nodes: dict[str, _NodeAcc] = {}

    deduped = _dedupe(products, stats)
    snapshot_keys = {p.external_key for p in deduped}
    adopted: set[int] = set()
    for start in range(0, len(deduped), BATCH_SIZE):
        batch = deduped[start : start + BATCH_SIZE]
        existing = await _load_existing(session, store, [p.external_key for p in batch])
        await _adopt_legacy(
            session,
            store,
            batch,
            existing,
            snapshot_keys=snapshot_keys,
            adopted=adopted,
            stats=stats,
        )
        zero_skus: list[tuple[int, str]] = []
        for p in batch:
            await _apply_one(
                session,
                store,
                p,
                existing.get(p.external_key),
                now=now,
                known_keys=known_keys,
                cat_map=cat_map,
                unmapped_nodes=unmapped_nodes,
                stats=stats,
                zero_skus=zero_skus,
            )
        await session.flush()
        await _zero_unavailable_skus(session, zero_skus)

    if deduped or not await _has_live(session, store):
        stats.missing = await _mark_missing(session, store, now)
    else:
        # Пустое снятие при живом каталоге — это сбой выгрузки, а не распродажа всего магазина:
        # с тех пор как пропавшее уходит из ленты после ПЕРВОГО пропуска (SZ-NULL), такое
        # снятие иначе стёрло бы магазин из ленты на сутки. Каталог замирает до следующего.
        _log.warning("shop sync: empty snapshot for live store %s, missing not marked", store.id)
    # Признаки фида для ленты (план ленты 25.09, Ф3): семья цвета по слову, пол детской вещи,
    # ценовая полоса. Та же транзакция, пишутся только расхождения; Sonnet-часть не трогается.
    await shop_features.refresh_store_feed(session, store.id)
    await _count_statuses(session, store, stats)
    stats.unmapped_nodes = _nodes_for_stats(unmapped_nodes)
    return stats


def _dedupe(products: Sequence[NormalizedProduct], stats: SyncStats) -> list[NormalizedProduct]:
    """Один `external_key` — одна карточка; повторы (склейка вариантов у коннектора дала дубль)
    считаем и берём первый: поля те же, а второй UPDATE в одном батче — гонка сама с собой."""
    seen: set[str] = set()
    out: list[NormalizedProduct] = []
    for p in products:
        if p.external_key in seen:
            stats.duplicates += 1
            continue
        seen.add(p.external_key)
        out.append(p)
    if stats.duplicates:
        _log.warning("shop sync: %d duplicate external_key(s) in snapshot", stats.duplicates)
    return out


async def _load_category_map(session: AsyncSession, store: ShopStore) -> dict[str, ShopCategoryMap]:
    rows = await session.scalars(
        select(ShopCategoryMap).where(ShopCategoryMap.store_id == store.id)
    )
    return {row.external_category_id: row for row in rows}


async def _load_existing(
    session: AsyncSession, store: ShopStore, keys: Iterable[str]
) -> dict[str, ShopProduct]:
    rows = await session.scalars(
        select(ShopProduct).where(
            ShopProduct.store_id == store.id, ShopProduct.external_key.in_(list(keys))
        )
    )
    return {row.external_key: row for row in rows}


async def _has_live(session: AsyncSession, store: ShopStore) -> bool:
    live = await session.scalar(
        select(
            exists().where(
                ShopProduct.store_id == store.id,
                ShopProduct.status.in_([ShopProductStatus.ACTIVE, ShopProductStatus.UNMAPPED]),
            )
        )
    )
    return bool(live)


# ── Смена ключа карточки (M11) ────────────────────────────────────────────────────────────────

#: Причина исключения строки, слитой в другую при смене ключа (`merged_into:<id выжившей>`).
MERGED_INTO_PREFIX = "merged_into:"


async def _adopt_legacy(
    session: AsyncSession,
    store: ShopStore,
    batch: Sequence[NormalizedProduct],
    existing: dict[str, ShopProduct],
    *,
    snapshot_keys: set[str],
    adopted: set[int],
    stats: SyncStats,
) -> None:
    """Карточка без строки по новому ключу, но со строкой по одному из `legacy_keys` → эта строка
    получает новый ключ и дальше обновляется как обычно. Смысл — сохранить `shop_products.id`:
    на нём сердца, скипы, вещи шкафа и оплаченная разметка кадров (D-0.46), и ни одно из них не
    должно превратиться в «РАСПРОДАНО» оттого, что магазин или мы поменяли правило ключа.

    Старых строк на одну карточку бывает несколько (у Ostin до M11 цена делила подгруппы):
    выживает старшая по id, остальные сливаются в неё (`_merge_into`) и гаснут. Строка, чей ключ
    есть в текущем снятии, не усыновляется никогда — это живая карточка, а не прошлое имя."""
    wanted: dict[str, str] = {}
    for p in batch:
        if p.external_key in existing:
            continue
        for old in getattr(p, "legacy_keys", ()) or ():
            old = old[:120]
            if old and old != p.external_key and old not in snapshot_keys:
                wanted.setdefault(old, p.external_key)
    if not wanted:
        return
    rows = await session.scalars(
        select(ShopProduct)
        .where(
            ShopProduct.store_id == store.id,
            ShopProduct.external_key.in_(list(wanted)),
            # Слитая строка (`_merge_into`) отдала сердца выжившей — оживлять её под новым
            # ключом значило бы завести карточку-двойник без единой связи.
            or_(
                ShopProduct.exclusion_reason.is_(None),
                ~ShopProduct.exclusion_reason.startswith(MERGED_INTO_PREFIX),
            ),
        )
        .order_by(ShopProduct.id)
    )
    by_new: dict[str, list[ShopProduct]] = {}
    for row in rows:
        if row.id not in adopted:
            by_new.setdefault(wanted[row.external_key], []).append(row)
    for new_key, olds in by_new.items():
        survivor, *rest = olds
        adopted.update(r.id for r in olds)
        for loser in rest:
            await _merge_into(session, loser, survivor)
            stats.merged += 1
        _log.info(
            "shop sync: product %s re-keyed %s -> %s", survivor.id, survivor.external_key, new_key
        )
        survivor.external_key = new_key[:120]
        existing[new_key] = survivor
        stats.rekeyed += 1
    await session.flush()


async def _merge_into(session: AsyncSession, loser: ShopProduct, survivor: ShopProduct) -> None:
    """Всё, что люди связали со строкой `loser`, переезжает на `survivor`; сама `loser` гаснет с
    причиной (HIDDEN + `merged_into:<id>`, CRM её не оживит) и остаётся строкой — на неё ссылается
    журнал уходов. Сердце или скип, которые у человека уже есть на выжившей, не дублируются;
    вещь шкафа при таком конфликте остаётся на старой ссылке (две вещи — два цвета, обе его)."""
    fav = aliased(ShopFavorite)
    await session.execute(
        update(ShopFavorite)
        .where(
            ShopFavorite.product_id == loser.id,
            ~exists().where(fav.user_id == ShopFavorite.user_id, fav.product_id == survivor.id),
        )
        .values(product_id=survivor.id)
        .execution_options(synchronize_session=False)
    )
    # Удаляются только дубли (сердце уже есть на выжившей), а не «всё, что осталось»: сердце,
    # поставленное старой строке параллельно со снятием, иначе пропало бы молча.
    await session.execute(
        delete(ShopFavorite)
        .where(
            ShopFavorite.product_id == loser.id,
            exists().where(fav.user_id == ShopFavorite.user_id, fav.product_id == survivor.id),
        )
        .execution_options(synchronize_session=False)
    )
    left = aliased(ShopSwipeLeft)
    await session.execute(
        update(ShopSwipeLeft)
        .where(
            ShopSwipeLeft.product_id == loser.id,
            ~exists().where(left.user_id == ShopSwipeLeft.user_id, left.product_id == survivor.id),
        )
        .values(product_id=survivor.id)
        .execution_options(synchronize_session=False)
    )
    # Скип на обеих строках: действует более поздний срок (D-0.9), иначе слияние укоротило бы
    # скрытие той подгруппы, что человек скрыл дольше.
    await session.execute(
        update(ShopSwipeLeft)
        .where(
            ShopSwipeLeft.product_id == survivor.id,
            left.product_id == loser.id,
            left.user_id == ShopSwipeLeft.user_id,
        )
        .values(until=func.greatest(ShopSwipeLeft.until, left.until))
        .execution_options(synchronize_session=False)
    )
    await session.execute(
        delete(ShopSwipeLeft)
        .where(
            ShopSwipeLeft.product_id == loser.id,
            exists().where(left.user_id == ShopSwipeLeft.user_id, left.product_id == survivor.id),
        )
        .execution_options(synchronize_session=False)
    )
    ward = aliased(WardrobeItem)
    await session.execute(
        update(WardrobeItem)
        .where(
            WardrobeItem.shop_product_id == loser.id,
            ~exists().where(
                ward.user_id == WardrobeItem.user_id,
                ward.shop_product_id == survivor.id,
                ward.source_type == WardrobeSourceType.SHOP_PRODUCT,
            ),
        )
        .values(shop_product_id=survivor.id)
        .execution_options(synchronize_session=False)
    )
    # Журнал решений (S-LOG) — факты о человеке и товаре: едут на выжившую строку вместе с
    # сердцами и скипами, уникальности у журнала нет. Снимки категории/цвета остаются как были.
    await session.execute(
        update(ShopInteraction)
        .where(ShopInteraction.product_id == loser.id)
        .values(product_id=survivor.id)
        .execution_options(synchronize_session=False)
    )
    # Обработанные кадры (превью, полоса) и разметка кадров оплачены — выжившая их наследует:
    # `merge_pictures` ниже по снятию подберёт обработанную запись по `src`, а разметка сама
    # погаснет, если набор кадров у карточки другой (`shop_frames`).
    survivor_srcs = set(picture_srcs(survivor.pictures))
    inherited = [
        entry
        for entry in (loser.pictures or [])
        if _processed(entry) and picture_src(entry) not in survivor_srcs
    ]
    if inherited:
        survivor.pictures = [*(survivor.pictures or []), *inherited]
    if survivor.frame_analysis is None and loser.frame_analysis is not None:
        survivor.frame_analysis = loser.frame_analysis
    loser.status = ShopProductStatus.HIDDEN
    loser.exclusion_reason = f"{MERGED_INTO_PREFIX}{survivor.id}"[:EXCLUSION_REASON_MAX]


@dataclass(slots=True)
class _Resolution:
    """Итог разбора категории одной карточки."""

    category_key: str | None = None
    exclusion_reason: str | None = None
    # Атомик карточки пришёл из слова названия, а не из узла: решение модератора по узлу такую
    # карточку не трогает (см. шапку модуля). Ложится в `shop_products.category_from_title`.
    from_title: bool = False


def _resolve_category(
    p: NormalizedProduct,
    *,
    cat_map: dict[str, ShopCategoryMap],
    known_keys: set[str],
    session: AsyncSession,
    store: ShopStore,
    stats: SyncStats,
) -> _Resolution:
    """Категория карточки + обновление карты категорий по ходу:

    - IGNORED — решение модератора «узел не импортируем», сильнее всего;
    - MANUAL — решение модератора по узлу; не применяется к карточке с атомиком из названия;
    - узел сам дал атомик (`node_category_key`) → узел AUTO (создать или поднять из PENDING);
    - атомик только из названия → карточка ACTIVE, а узел остаётся в очереди CRM (PENDING):
      соседям по узлу этот атомик не принадлежит;
    - атомика нет → UNMAPPED, узел PENDING.
    """
    node_id = p.external_category_id
    row = cat_map.get(node_id) if node_id else None

    key = p.category_key
    if key is not None and key not in known_keys:
        # Словарь коннектора обогнал сид категорий: в ленту не пускаем, но и не теряем —
        # карточка ждёт как UNMAPPED, узел уходит в очередь CRM.
        _bump(stats.excluded_by_reason, UNKNOWN_CATEGORY_REASON)
        key = None
    node_key = getattr(p, "node_category_key", None)
    if node_key is not None and node_key not in known_keys:
        node_key = None
    from_title = key is not None and node_key is None

    if row is not None and row.status is ShopCategoryMapStatus.IGNORED:
        return _Resolution(exclusion_reason=IGNORED_NODE_REASON)
    if row is not None and row.status is ShopCategoryMapStatus.MANUAL and row.category_key:
        # Слово названия сильнее решения по узлу: узел у таких магазинов — только подсказка
        # группы, и «куртка» из узла с юбками должна остаться курткой (19-feed-mapping §3.4).
        return _Resolution(key if from_title else row.category_key, None, from_title)

    if node_key is not None:
        if node_id and row is None:
            row = ShopCategoryMap(
                store_id=store.id,
                external_category_id=node_id,
                external_path=_clip(p.external_category_path, 500),
                category_key=node_key,
                status=ShopCategoryMapStatus.AUTO,
            )
            session.add(row)
            cat_map[node_id] = row
        elif row is not None and row.status is ShopCategoryMapStatus.PENDING:
            row.category_key = node_key
            row.status = ShopCategoryMapStatus.AUTO
        elif (
            row is not None
            and row.status is ShopCategoryMapStatus.AUTO
            and row.category_key != node_key
        ):
            # Словарь коннектора поменялся — AUTO-строка идёт за ним (MANUAL так не перетирается).
            row.category_key = node_key
        return _Resolution(key or node_key, None, False)

    if node_id and row is None:
        row = ShopCategoryMap(
            store_id=store.id,
            external_category_id=node_id,
            external_path=_clip(p.external_category_path, 500),
            status=ShopCategoryMapStatus.PENDING,
        )
        session.add(row)
        cat_map[node_id] = row
    if key is not None:
        return _Resolution(key, None, True)

    if row is not None and row.status is ShopCategoryMapStatus.AUTO and row.category_key:
        return _Resolution(row.category_key, None, False)
    return _Resolution()


async def _apply_one(
    session: AsyncSession,
    store: ShopStore,
    p: NormalizedProduct,
    existing: ShopProduct | None,
    *,
    now: datetime,
    known_keys: set[str],
    cat_map: dict[str, ShopCategoryMap],
    unmapped_nodes: dict[str, _NodeAcc],
    stats: SyncStats,
    zero_skus: list[tuple[int, str]],
) -> None:
    exclusion = p.exclusion_reason
    category_key: str | None = None
    from_title = False
    # M-2 (security 21.09): ссылка из фида уходит в системный openURL, поэтому только http(s);
    # tel:/intent:/javascript: и прочее не импортируем (гаснет, если уже было).
    if not exclusion and not _is_web_url(p.out_url):
        exclusion = "bad_out_url_scheme"
    if not exclusion:
        resolved = _resolve_category(
            p, cat_map=cat_map, known_keys=known_keys, session=session, store=store, stats=stats
        )
        category_key, exclusion, from_title = (
            resolved.category_key,
            resolved.exclusion_reason,
            resolved.from_title,
        )

    if exclusion:
        _bump(stats.excluded_by_reason, exclusion)
        if existing is not None:
            # Уже была в каталоге, теперь исключена — гаснет, но остаётся строкой: на неё могут
            # ссылаться сохранённые (штамп «недоступно»). Причину храним (QA 21.09, дефект 8):
            # без неё решение модератора по узлу и включение магазина оживляли карточку, которую
            # коннектор выбросил по слову названия (D-0.35), до ближайшего ночного снятия.
            existing.status = ShopProductStatus.HIDDEN
            existing.exclusion_reason = exclusion[:EXCLUSION_REASON_MAX]
            existing.last_seen_at = now
            existing.missing_streak = 0
        return

    in_stock = product_in_stock(p)
    if category_key is None:
        target = ShopProductStatus.UNMAPPED
    else:
        # M10: распроданное по фиду не в ленте, а в сохранённых — со штампом «РАСПРОДАНО».
        target = ShopProductStatus.ACTIVE if in_stock else ShopProductStatus.SOLD_OUT
    if category_key is None and p.external_category_id:
        acc = unmapped_nodes.setdefault(
            p.external_category_id,
            _NodeAcc(p.external_category_id, _clip(p.external_category_path, 500)),
        )
        acc.products += 1
        if len(acc.examples) < UNMAPPED_EXAMPLES_PER_NODE:
            acc.examples.append(p.title[:120])

    if existing is None:
        product = ShopProduct(
            store_id=store.id,
            external_key=p.external_key[:120],
            category_key=category_key,
            category_from_title=from_title,
            status=target,
            first_seen_at=now,
            last_seen_at=now,
            missing_streak=0,
            pictures=list(p.pictures),
        )
        _assign_fields(product, p)
        session.add(product)
        await session.flush()
        await _sync_skus(session, product, p, existing_skus={})
        stats.created += 1
        if p.pictures:
            stats.media_product_ids.append(product.id)
        return

    existing.last_seen_at = now
    existing.missing_streak = 0
    existing.status = target
    existing.available = in_stock
    existing.category_key = category_key
    existing.category_from_title = from_title
    # Карточка вернулась живой — прошлая причина исключения больше не действует.
    existing.exclusion_reason = None
    if existing.content_hash == p.content_hash:
        stats.unchanged += 1
        skus = _unique_skus(p.skus)
        if existing.sizes_in_stock != _sizes_from((s.size, _effective_stock(s)) for s in skus):
            # Хэш тот же, а снимок записан до M10/SZ-NULL: снятый фидом размер в нём «в наличии»,
            # распроданная по размерам карточка лежит с NULL вместо `[]`. Снимок сверяется в
            # памяти; SELECT и полная перезапись SKU — только при расхождении.
            current = await session.scalars(
                select(ShopSku).where(ShopSku.product_id == existing.id)
            )
            await _sync_skus(
                session, existing, p, existing_skus={s.external_id: s for s in current}
            )
        else:
            # Снятый фидом SKU, который снимок не двигает (метка не распознана, тот же размер
            # есть в наличии другим SKU), до M10 мог остаться с `stock = NULL`: его остаток
            # правит один UPDATE на батч (`_zero_unavailable_skus`), без SELECT на карточку.
            zero_skus.extend(
                (existing.id, s.external_id[:120])
                for s in skus
                if not getattr(s, "available", True)
            )
        if any(media_retryable(entry) for entry in existing.pictures or []):
            # Прошлая медиа-задача не дошла (CDN лежал, картинка битая) — снятие даёт ей ещё
            # один шанс раз в сутки; обработанные элементы воркер не трогает. Кадр, не
            # скачавшийся `MEDIA_DEAD_AFTER` раз, снятие больше не гоняет: мёртвая ссылка в фиде
            # жила бы в очереди вечно; ему остаётся ручной прогон из CRM.
            stats.media_product_ids.append(existing.id)
        return

    old_srcs = picture_srcs(existing.pictures)
    _assign_fields(existing, p)
    if old_srcs != list(p.pictures):
        existing.pictures = merge_pictures(existing.pictures, p.pictures)
        if p.pictures:
            stats.media_product_ids.append(existing.id)
    elif any(_processed(entry) for entry in existing.pictures or []):
        # Карточка изменилась, адреса кадров нет: единственный способ узнать, что сам кадр
        # подменили, — спросить метку версии у CDN (см. `shop_media.process_product_media`).
        stats.media_recheck_ids.append(existing.id)
    current = await session.scalars(select(ShopSku).where(ShopSku.product_id == existing.id))
    await _sync_skus(session, existing, p, existing_skus={s.external_id: s for s in current})
    stats.updated += 1


def _is_web_url(url: str | None) -> bool:
    return isinstance(url, str) and url.lower().startswith(("http://", "https://"))


def _attrs_dict(attrs: object) -> dict[str, Any]:
    """Реальный `dto.NormalizedProduct.attrs` это slots-dataclass `ProductAttrs` (с `as_dict()`),
    контракт `ports.py` обещал Mapping; фейк в тестах клал словарь и прятал `TypeError` на
    первом живом снятии (находка security 21.09). Принимаем оба."""
    as_dict = getattr(attrs, "as_dict", None)
    if callable(as_dict):
        return dict(as_dict())
    if isinstance(attrs, Mapping):
        return dict(attrs)
    return {}


def _assign_fields(product: ShopProduct, p: NormalizedProduct) -> None:
    product.title = p.title[:300]
    product.vendor = _clip(p.vendor, 120)
    product.description = _clip(getattr(p, "description", None), 2000)
    product.external_category_id = _clip(p.external_category_id, 60)
    product.external_category_path = _clip(p.external_category_path, 500)
    product.price = int(p.price)
    product.old_price = int(p.old_price) if p.old_price is not None else None
    product.attrs = _attrs_dict(p.attrs)
    product.has_sizes = bool(p.has_sizes)
    product.out_url = p.out_url[:2000]
    product.destination_url = _clip(p.destination_url, 2000)
    product.erid = _clip(p.erid, 60)
    # Наличие по фиду целиком: и флаг карточки, и её SKU (M10). Карточка с `available="true"`, у
    # которой ни одного размера в наличии, распродана так же, как с `available="false"`.
    product.available = product_in_stock(p)
    product.content_hash = p.content_hash[:64]


def sku_in_stock(sku: Any) -> bool:
    """SKU в наличии: не снят фидом (`available`, M10) и остаток не ноль. Неизвестный остаток
    (`stock = None`, Спортмастер, The Cultt) — «есть»: фид остатков не даёт, но и не отрицает."""
    if not getattr(sku, "available", True):
        return False
    return sku.stock is None or sku.stock > 0


def product_in_stock(p: NormalizedProduct) -> bool:
    """Карточка в продаже по фиду: сама не снята и, если размеры есть, хоть один в наличии."""
    if not p.available:
        return False
    return not p.skus or any(sku_in_stock(s) for s in p.skus)


async def _sync_skus(
    session: AsyncSession,
    product: ShopProduct,
    p: NormalizedProduct,
    *,
    existing_skus: dict[str, ShopSku],
) -> None:
    """SKU upsert по `external_id`; отсутствующие в снятии удаляются (размер кончился — его нет
    и на сайте магазина, хранить нечего). Тут же пересчитывается `sizes_in_stock` карточки
    (D-0.49): единственный писатель SKU обязан быть и единственным писателем её снимка, иначе
    фильтр «Мой размер» и слагаемое размера разъедутся с реальными остатками."""
    keep: set[str] = set()
    kept: list[ShopSku] = []
    for sku in _unique_skus(p.skus):
        ext = sku.external_id[:120]
        keep.add(ext)
        row = existing_skus.get(ext)
        if row is None:
            row = ShopSku(product_id=product.id, external_id=ext, size_label=sku.size_label[:40])
            session.add(row)
        row.size_label = sku.size_label[:40]
        row.size = sku.size
        row.stock = _effective_stock(sku)
        row.price = int(sku.price) if sku.price is not None else None
        row.out_url = _clip(sku.out_url, 2000)
        kept.append(row)
    for ext, row in existing_skus.items():
        if ext not in keep:
            await session.delete(row)
    product.sizes_in_stock = sizes_in_stock(kept)


def _unique_skus(skus: Iterable[Any]) -> list[Any]:
    """SKU снятия без повторов `external_id` (первый выигрывает) — так их пишет `_sync_skus`, и
    так же обязана считать сверка снимка, иначе повтор давал бы вечное расхождение."""
    seen: set[str] = set()
    out: list[Any] = []
    for sku in skus:
        ext = sku.external_id[:120]
        if ext not in seen:
            seen.add(ext)
            out.append(sku)
    return out


async def _zero_unavailable_skus(session: AsyncSession, pairs: Sequence[tuple[int, str]]) -> None:
    """M10 для карточек с тем же хэшем: снятым фидом SKU — нулевой остаток, одним UPDATE на батч.
    В установившемся режиме он не находит ни одной строки (`IS DISTINCT FROM 0`). Пары идут
    кусками: две bind-переменные на пару, а у asyncpg потолок 32 767 на запрос."""
    for start in range(0, len(pairs), _ZERO_SKUS_CHUNK):
        await session.execute(
            update(ShopSku)
            .where(
                tuple_(ShopSku.product_id, ShopSku.external_id).in_(
                    list(pairs[start : start + _ZERO_SKUS_CHUNK])
                ),
                ShopSku.stock.is_distinct_from(0),
            )
            .values(stock=0)
            .execution_options(synchronize_session=False)
        )


def sizes_in_stock(skus: Iterable[ShopSku]) -> list[str] | None:
    """Коды `ItemSize` размеров в наличии (`stock > 0` или остаток неизвестен), отсортированные
    по значению. Нераспознанные метки (`size IS NULL`) не считаются: по ним нельзя ни
    фильтровать, ни сравнивать с человеком.

    SZ-NULL: два пустых ответа — разные. `None` — «про размеры данных нет» (магазин без размеров,
    метки не распознаны); `[]` — «размеры есть, в наличии ни одного». До 25.09 оба давали NULL, и
    по колонке нельзя было отличить «не знаем» от «всё распродано»."""
    return _sizes_from((k.size, k.stock) for k in skus)


def _sizes_from(pairs: Iterable[tuple[Any, int | None]]) -> list[str] | None:
    sized = [(size, stock) for size, stock in pairs if size is not None]
    if not sized:
        return None
    return sorted({ItemSize(size).value for size, stock in sized if stock is None or stock > 0})


def _effective_stock(sku: Any) -> int | None:
    """Остаток, который ложится в `shop_skus.stock`: колонки `available` у SKU нет, поэтому
    снятый фидом размер пишется нулевым остатком (M10)."""
    return sku.stock if getattr(sku, "available", True) else 0


async def _mark_missing(session: AsyncSession, store: ShopStore, now: datetime) -> int:
    """Карточки магазина, которых не было в снятии: у всех увиденных `last_seen_at == now`,
    значит «не увидены» — это `last_seen_at < now`. Два пропуска подряд → SOLD_OUT; HIDDEN не
    трогаем (исключённая или выключенная карточка и так не в ленте). Из ЛЕНТЫ карточка уходит
    раньше — по самому `missing_streak` (`shop_service._visible_where`, SZ-NULL)."""
    bumped = await session.execute(
        update(ShopProduct)
        .where(ShopProduct.store_id == store.id, ShopProduct.last_seen_at < now)
        .values(missing_streak=ShopProduct.missing_streak + 1)
    )
    await session.execute(
        update(ShopProduct)
        .where(
            ShopProduct.store_id == store.id,
            ShopProduct.last_seen_at < now,
            ShopProduct.missing_streak >= SOLD_OUT_AFTER_MISSES,
            ShopProduct.status.in_([ShopProductStatus.ACTIVE, ShopProductStatus.UNMAPPED]),
        )
        .values(status=ShopProductStatus.SOLD_OUT)
    )
    return int(cast("CursorResult[Any]", bumped).rowcount or 0)


async def _count_statuses(session: AsyncSession, store: ShopStore, stats: SyncStats) -> None:
    rows = await session.execute(
        select(ShopProduct.status, func.count())
        .where(ShopProduct.store_id == store.id)
        .group_by(ShopProduct.status)
    )
    counts = {status: int(n) for status, n in rows.all()}
    stats.active = counts.get(ShopProductStatus.ACTIVE, 0)
    stats.unmapped = counts.get(ShopProductStatus.UNMAPPED, 0)
    stats.hidden = counts.get(ShopProductStatus.HIDDEN, 0)
    stats.sold_out = counts.get(ShopProductStatus.SOLD_OUT, 0)


def _nodes_for_stats(nodes: dict[str, _NodeAcc]) -> list[dict[str, Any]]:
    top = sorted(nodes.values(), key=lambda n: (-n.products, n.external_category_id))
    return [
        {
            "external_category_id": n.external_category_id,
            "external_path": n.external_path,
            "products": n.products,
            "examples": list(n.examples),
        }
        for n in top[:UNMAPPED_NODES_IN_STATS]
    ]


# ── Картинки ─────────────────────────────────────────────────────────────────────────────────


def picture_src(entry: Any) -> str | None:
    """`src` элемента `pictures` в любом из двух видов (см. шапку модуля)."""
    if isinstance(entry, str):
        return entry
    if isinstance(entry, dict):
        src = entry.get("src")
        return src if isinstance(src, str) else None
    return None


def _processed(entry: Any) -> bool:
    """Обработанный элемент `pictures` — словарь с `preview_key` (то же правило, что
    `shop_media.is_processed`; продублировано здесь, чтобы сервис снятия не тянул медиа-модуль
    с Pillow ради одной проверки)."""
    return isinstance(entry, dict) and bool(entry.get("preview_key")) and bool(entry.get("src"))


#: Сколько раз кадр может не скачаться, прежде чем снятие перестанет ставить его в очередь
#: (хвост D-0.48, 23.09). Счётчик живёт в самой записи `pictures`: `{"src", "fails", "failed_at"}`
#: без `preview_key` — это по-прежнему НЕобработанный кадр, только с историей. В CRM такие кадры
#: видны отдельным числом («не скачались после 3 попыток»); прогон «Обработать все фото» из CRM
#: берёт их снова — это и есть ручное «попробуй ещё раз».
MEDIA_DEAD_AFTER = 3


def media_fails(entry: Any) -> int:
    """Сколько раз кадр не скачался: 0 у строки и у обработанной записи."""
    if not isinstance(entry, dict) or _processed(entry):
        return 0
    fails = entry.get("fails")
    return fails if isinstance(fails, int) and fails > 0 else 0


def is_media_dead(entry: Any) -> bool:
    return media_fails(entry) >= MEDIA_DEAD_AFTER


def media_retryable(entry: Any) -> bool:
    """Необработанный кадр, за которым снятие ещё ходит: не обработан и не мёртв."""
    return picture_src(entry) is not None and not _processed(entry) and not is_media_dead(entry)


def picture_srcs(pictures: Any) -> list[str]:
    if not isinstance(pictures, list):
        return []
    return [src for src in (picture_src(e) for e in pictures) if src is not None]


def merge_pictures(current: Any, new_srcs: Sequence[str]) -> list[Any]:
    """Новый порядок из фида, обработанные записи с тем же `src` переживают смену набора."""
    processed = {
        src: entry
        for entry in (current if isinstance(current, list) else [])
        if isinstance(entry, dict) and (src := picture_src(entry)) is not None
    }
    return [processed.get(src, src) for src in new_srcs]


# ── Тревога ──────────────────────────────────────────────────────────────────────────────────


def catalog_dropped(
    previous_stats: dict[str, Any] | None, current: SyncStats
) -> tuple[int, int] | None:
    """(было, стало), если активных стало меньше половины от прошлого снятия; иначе None.
    Прошлое снятие с ошибкой или без активных карточек базой не считается."""
    if not previous_stats or previous_stats.get("error"):
        return None
    prev = previous_stats.get("active")
    if not isinstance(prev, int) or prev <= 0:
        return None
    if current.active < prev * CATALOG_DROP_RATIO:
        return prev, current.active
    return None


def _bump(counter: dict[str, int], key: str) -> None:
    counter[key] = counter.get(key, 0) + 1


def _clip(value: str | None, limit: int) -> str | None:
    if value is None:
        return None
    return value[:limit]
