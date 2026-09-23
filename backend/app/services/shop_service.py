"""shop_service — лента, карточка, магазин, фильтры, сохранённые/скрытые и уход к магазину
для SWAP Shop (D-0.36, 08-ui-final §1.5, 19-feed-mapping §5).

Что здесь НЕ так, как у Даром, и почему:

- **Ни баллов, ни холдов, ни сделок** (§0): сохранение — бесплатная закладка (`shop_favorites`),
  скрытие — на 7 дней (`shop_swipes_left.until`, D-0.9), покупка — только на сайте магазина.
- **Ранжирование в SQL, без снапшота колоды.** У Даром колода собирается в Valkey, потому что
  intrinsic-скор пересчитывает воркер и участвуют ε-пины. У товаров скор — три слагаемых, все
  считаются на месте: вкус по `category_key` из `user_category_taste` (тот же сигнал, что у
  Даром), скидка (`old_price > price`) и свежесть от `first_seen_at`. Курсор стабилен: он несёт
  «якорь» времени первой страницы, от которого считается свежесть на всех следующих, и позицию
  `(ярус, скор, id)` — чистый keyset без потерь и дублей.
- **Квота на магазин** (19-feed-mapping §5 п.5): не больше `shop_store_run_max` карточек подряд из
  одного магазина. Два механизма. В SQL каталог каждого магазина режется на ярусы по N
  (`row_number` внутри магазина): лучшие N всех магазинов идут раньше следующих N — так один
  магазин с сотней товаров не занимает первые пять страниц. Внутри страницы порядок дополнительно
  перемешивается (`_spread_store_runs`), чтобы ярусы не склеивались на границе (A A A | A A A).
  Перемешивается ТОЛЬКО префикс выдачи, поэтому курсор — ранжированно-последняя карточка
  страницы — остаётся верным keyset'ом.
- **Город (D-0.28) пока не участвует.** TODO: сети без магазинов в городе — ниже в ленте; для
  этого нужен `ShopStore.cities` × `User.city` слагаемым скора. Данных по городам в CRM ещё нет.
- **`user_id` наружу не уходит.** `subid` в партнёрской ссылке и в `shop_out_clicks` — хэш сессии
  (`analytics.session_hash`), который приносит роутер.

Известное упрощение: между страницами множество кандидатов может сдвинуться (сохранила товар на
первой странице → ярусы магазина пересчитались) — карточка может выпасть или встать раньше.
Для витрины магазинов это приемлемо; снапшот, как у Даром, — если замер покажет, что мешает.
"""

from __future__ import annotations

import base64
import binascii
import json
import math
from collections.abc import Callable, Sequence
from collections.abc import Set as AbstractSet
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any, Literal
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

from sqlalchemy import (
    DateTime,
    Float,
    and_,
    case,
    cast,
    delete,
    exists,
    extract,
    func,
    literal,
    or_,
    select,
    tuple_,
    update,
)
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql import ColumnElement
from sqlalchemy.sql.selectable import Subquery

from app.core.config import Settings, get_settings
from app.core.errors import AppError
from app.models.category import Category
from app.models.enums import ItemSize, ShopNetwork, ShopPlacement, ShopProductStatus
from app.models.shop import (
    ShopFavorite,
    ShopOutClick,
    ShopProduct,
    ShopSku,
    ShopStore,
    ShopSwipeLeft,
)
from app.models.user_category_taste import UserCategoryTaste
from app.schemas.shop import (
    ShopFeedPage,
    ShopFilterCategory,
    ShopFilterOnly,
    ShopFilters,
    ShopFilterSize,
    ShopFilterStore,
    ShopPictureRead,
    ShopProductAttrs,
    ShopProductCard,
    ShopProductDetail,
    ShopSkuRead,
    ShopStoreBrief,
    ShopStoreDetailBrief,
    ShopStoreRead,
)
from app.services import analytics, wardrobe_service
from app.services.category_service import SIZE_SCALE_OPTIONS
from app.services.shop_frames import ordered_pictures
from app.services.storage import StorageProvider
from app.shop.registry import CONNECTORS

Position = Literal["main", "kids"]

# Пресеты цены шторки фильтров («до 2 000 / 5 000 / 10 000 / любая», 08-ui-final §2.3).
PRICE_PRESETS: tuple[int, ...] = (2_000, 5_000, 10_000)

# 08-ui-final §2.5 (обязательный текст): строка условий на экране магазина и товара. Своей колонки
# у `shop_stores` нет — текст один на всех, пока CRM не заведёт правку по магазину.
STORE_CONDITIONS_TEXT = "Продавец и условия покупки на сайте магазина"

# Код размера (D-52) → метка чипа; источник тот же, что у пикера Даром (`GET /categories`).
SIZE_LABELS: dict[str, str] = {
    code: label for options in SIZE_SCALE_OPTIONS.values() for code, label in options
}
_SIZE_ORDER: dict[str, int] = {s.value: i for i, s in enumerate(ItemSize)}

# Какие размещения магазинов идут в какую ленту (D-0.19 / D-0.26) и ветка товара по умолчанию,
# если коннектор не проставил `attrs.branch`.
_PLACEMENTS: dict[str, tuple[ShopPlacement, ...]] = {
    "main": (ShopPlacement.MAIN, ShopPlacement.BOTH),
    "kids": (ShopPlacement.KIDS, ShopPlacement.BOTH),
}
_BRANCH: dict[str, str] = {"main": "women", "kids": "kids"}


@dataclass(frozen=True)
class FeedFilters:
    """Фильтры шторки (15). Пустой набор = без фильтра. «Есть мой размер» — это `sizes`: своего
    размера в профиле нет, мобилка присылает выбранные чипы."""

    categories: tuple[str, ...] = ()
    sizes: tuple[ItemSize, ...] = ()
    price_max: int | None = None
    stores: tuple[int, ...] = ()
    discount: bool = False

    @property
    def active(self) -> bool:
        return bool(
            self.categories
            or self.sizes
            or self.price_max is not None
            or self.stores
            or self.discount
        )


# ── Курсор ───────────────────────────────────────────────────────────────────────────────────


def _encode_cursor(payload: dict[str, Any]) -> str:
    raw = json.dumps(payload, separators=(",", ":")).encode()
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def _bad_cursor() -> AppError:
    return AppError("bad_cursor", "Курсор ленты повреждён.", 422)


# Границы разбора курсора (security 21.09, L-1). Числа из курсора уезжают в SQL как параметры, а
# asyncpg на значении вне int64 бросает `DataError` — это 500 и трейсбек в логе на каждый запрос
# с подделанным курсором. Ярус — счётчик страниц каталога, id — bigint.
_MAX_TIER = 2**31
_MAX_ID = 2**62


def _decode_cursor(cursor: str) -> dict[str, Any]:
    try:
        data = json.loads(base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4)))
    except (ValueError, binascii.Error) as exc:
        raise _bad_cursor() from exc
    if not isinstance(data, dict):
        raise _bad_cursor()
    return data


def _cursor_id(data: dict[str, Any]) -> int:
    """`i` курсора как положительный bigint; всё остальное — 422, а не 500 из asyncpg."""
    try:
        last_id = int(data["i"])
    except (KeyError, TypeError, ValueError) as exc:
        raise _bad_cursor() from exc
    if not 0 < last_id < _MAX_ID:
        raise _bad_cursor()
    return last_id


@dataclass(frozen=True)
class _FeedCursor:
    anchor: datetime
    tier: int | None = None
    score: float | None = None
    last_id: int | None = None

    @classmethod
    def parse(cls, cursor: str) -> _FeedCursor:
        data = _decode_cursor(cursor)
        last_id = _cursor_id(data)
        try:
            anchor = datetime.fromisoformat(str(data["a"]))
            tier, score = int(data["t"]), float(data["s"])
        except (KeyError, TypeError, ValueError) as exc:
            raise _bad_cursor() from exc
        if anchor.tzinfo is None:
            raise _bad_cursor()
        # L-1: `nan`/`inf` и числа вне int64 доезжали до asyncpg и давали 500.
        if not (0 <= tier < _MAX_TIER) or not math.isfinite(score):
            raise _bad_cursor()
        return cls(anchor=anchor, tier=tier, score=score, last_id=last_id)

    def encode(self, *, tier: int, score: float, last_id: int) -> str:
        return _encode_cursor({"a": self.anchor.isoformat(), "t": tier, "s": score, "i": last_id})


# ── Видимость и скор ─────────────────────────────────────────────────────────────────────────


def _store_live_where() -> list[ColumnElement[bool]]:
    """Магазин показываем, если его ВЫПУСТИЛИ в ленту, он включён в CRM И коннектор не гашен
    окружением. Три условия отвечают на разные вопросы, и порядок между ними не «сильнее-слабее»,
    а «И»:

    - `ready_for_feed` (D-0.48, владелец 23.09) — магазин когда-либо разрешали показывать. Ставит
      человек в CRM, снять нельзя: к этому моменту товар уже может лежать у людей в сохранённом.
      Новый магазин после первого снятия НЕ виден, пока галку не поставили, — это и есть смысл.
    - `enabled` — показывать ли прямо сейчас (обратимый рубильник CRM).
    - `SHOP_DISABLED_CONNECTORS` (D-0.34) — аварийный рубильник окружения; до security-правки
      21.09 (L-4) он гасил каталог только ночным кроном, и магазин оставался в ленте до суток.
      Читаем живым `get_settings()`, как и мастер-флаг: флип env доезжает перезапуском бэка.
    """
    where: list[ColumnElement[bool]] = [
        ShopStore.ready_for_feed.is_(True),
        ShopStore.enabled.is_(True),
    ]
    disabled = get_settings().shop_disabled_connector_keys
    if disabled:
        where.append(ShopStore.connector_key.not_in(sorted(disabled)))
    return where


def _visible_where(position: str) -> list[ColumnElement[bool]]:
    """Товар виден в ленте позиции: ACTIVE, магазин живой (CRM + env), размещение магазина
    подходит ленте, ветка товара (`attrs.branch`, дефолт по размещению) совпадает с лентой."""
    placements = _PLACEMENTS[position]
    branch_default = case(
        (ShopStore.placement == ShopPlacement.KIDS, literal("kids")), else_=literal("women")
    )
    branch = func.coalesce(ShopProduct.attrs["branch"].astext, branch_default)
    return [
        ShopProduct.status == ShopProductStatus.ACTIVE,
        *_store_live_where(),
        ShopStore.placement.in_(placements),
        branch == _BRANCH[position],
    ]


def _store_live(store: ShopStore) -> bool:
    """То же правило для уже загруженной строки магазина (карточка товара, экран магазина).
    Держать его в паре с `_store_live_where` обязательно: разъедутся — товар невыпущенного
    магазина не появится в ленте, но откроется по прямой ссылке."""
    return (
        bool(store.ready_for_feed)
        and bool(store.enabled)
        and (store.connector_key.strip().lower() not in get_settings().shop_disabled_connector_keys)
    )


def _in_stock() -> ColumnElement[bool]:
    return or_(ShopSku.stock.is_(None), ShopSku.stock > 0)


def _filter_where(filters: FeedFilters) -> list[ColumnElement[bool]]:
    where: list[ColumnElement[bool]] = []
    if filters.categories:
        where.append(ShopProduct.category_key.in_(filters.categories))
    if filters.price_max is not None:
        where.append(ShopProduct.price <= filters.price_max)
    if filters.stores:
        where.append(ShopProduct.store_id.in_(filters.stores))
    if filters.discount:
        where.append(_discounted())
    if filters.sizes:
        where.append(
            exists(
                select(ShopSku.id).where(
                    ShopSku.product_id == ShopProduct.id,
                    ShopSku.size.in_(filters.sizes),
                    _in_stock(),
                )
            )
        )
    return where


def _discounted() -> ColumnElement[bool]:
    return and_(ShopProduct.old_price.isnot(None), ShopProduct.old_price > ShopProduct.price)


def _user_exclusions(user_id: int, now: datetime) -> list[ColumnElement[bool]]:
    """Минус скрытые на срок (D-0.9) и уже сохранённые (сохранённое живёт во вкладке, в ленте ему
    делать нечего)."""
    return [
        ~exists(
            select(ShopSwipeLeft.id).where(
                ShopSwipeLeft.user_id == user_id,
                ShopSwipeLeft.product_id == ShopProduct.id,
                ShopSwipeLeft.until > now,
            )
        ),
        ~exists(
            select(ShopFavorite.id).where(
                ShopFavorite.user_id == user_id, ShopFavorite.product_id == ShopProduct.id
            )
        ),
    ]


def _taste_subquery(user_id: int) -> Subquery:
    """Вкус по атомику: Σ `taste_score` по сезонам, нормированная к [−1, 1] (делим на максимум
    модуля — самая любимая или самая нелюбимая категория = ±1). Пусто у новичка → 0."""
    raw = (
        select(
            UserCategoryTaste.category_key.label("category_key"),
            func.sum(UserCategoryTaste.taste_score).label("raw"),
        )
        .where(UserCategoryTaste.user_id == user_id)
        .group_by(UserCategoryTaste.category_key)
        .subquery("taste_raw")
    )
    peak = func.nullif(func.max(func.abs(raw.c.raw)).over(), 0.0)
    return select(raw.c.category_key, (raw.c.raw / peak).label("t")).subquery("taste")


def _score_expr(s: Settings, anchor: datetime, taste_t: ColumnElement[Any]) -> ColumnElement[Any]:
    """Скор карточки — та же грамматика, что `feed_ranking.compute_feed_score`, но три слагаемых:
    вкус × w_taste, доля скидки (потолок 50 %) × w_discount, свежесть 2^(−age/halflife) × w_fresh.
    Возраст — от `anchor` (время первой страницы), а не `now()`: иначе скор плыл бы между
    страницами и keyset терял карточки."""
    age_sec = extract("epoch", literal(anchor, DateTime(timezone=True)) - ShopProduct.first_seen_at)
    age_h = age_sec / 3600.0
    fresh = func.power(2.0, -(func.greatest(age_h, 0.0) / s.shop_fresh_halflife_h))
    discount = case(
        (
            _discounted(),
            func.least(
                cast(ShopProduct.old_price - ShopProduct.price, Float)
                / cast(ShopProduct.old_price, Float),
                0.5,
            )
            / 0.5,
        ),
        else_=0.0,
    )
    return (
        s.shop_w_taste * func.coalesce(taste_t, 0.0)
        + s.shop_w_discount * discount
        + s.shop_w_fresh * fresh
    )


def _spread_store_runs[T](rows: Sequence[T], run_max: int, store_of: Callable[[T], int]) -> list[T]:
    """Переставить страницу так, чтобы из одного магазина шло не больше `run_max` подряд, сохраняя
    ранговый порядок где можно.

    На каждом шаге берётся лучшая по рангу карточка, которая (а) не продлевает серию сверх
    `run_max` и (б) оставляет остаток РАЗМЕЩАЕМЫМ. Проверка (б) — классическая для «не больше k
    одинаковых подряд»: у самого частого магазина осталось M карточек, у остальных S; M
    укладывается в k·(S+1) блоков, а если серия на хвосте — его же, то первый блок короче на
    длину серии. Без (б) простая жадность растрачивала разделители (ставила B B B подряд рано и
    упиралась в хвост из одних A). Если ничего не подходит — ставим первую по рангу, что не рвёт
    серию, а если и такой нет (страница из одного магазина — больше показать нечего), хвост
    остаётся серией: «не скрывать, а сортировать». O(n²) при n ≤ 50."""
    remaining = list(rows)
    counts: dict[int, int] = {}
    for r in rows:
        counts[store_of(r)] = counts.get(store_of(r), 0) + 1
    out: list[T] = []
    run_store: int | None = None
    run_len = 0

    def feasible(store_id: int, new_run: int) -> bool:
        if not counts:
            return True
        top_store, top = max(counts.items(), key=lambda kv: kv[1])
        others = sum(counts.values()) - top
        cap = run_max * (others + 1)
        if top_store == store_id:
            cap -= new_run
        return top <= cap

    while remaining:
        chosen: int | None = None
        fallback: int | None = None
        for i, r in enumerate(remaining):
            st = store_of(r)
            new_run = run_len + 1 if st == run_store else 1
            if new_run > run_max:
                continue
            if fallback is None:
                fallback = i
            counts[st] -= 1
            if counts[st] == 0:
                del counts[st]
            ok = feasible(st, new_run)
            counts[st] = counts.get(st, 0) + 1
            if ok:
                chosen = i
                break
        if chosen is None:
            chosen = fallback if fallback is not None else 0
        r = remaining.pop(chosen)
        st = store_of(r)
        counts[st] -= 1
        if counts[st] == 0:
            del counts[st]
        run_len = run_len + 1 if st == run_store else 1
        run_store = st
        out.append(r)
    return out


# ── Гидратация карточек ─────────────────────────────────────────────────────────────────────


@dataclass
class _Hydrated:
    products: dict[int, ShopProduct] = field(default_factory=dict)
    stores: dict[int, ShopStore] = field(default_factory=dict)
    skus: dict[int, list[ShopSku]] = field(default_factory=dict)
    # category_key → group_key (D-44): карточка гейтит «Try on» по тип-группе, как вещь.
    groups: dict[str, str] = field(default_factory=dict)


async def _hydrate(session: AsyncSession, ids: Sequence[int]) -> _Hydrated:
    """Товары + магазины + SKU для набора id — три запроса на страницу, не по одному на карточку."""
    h = _Hydrated()
    if not ids:
        return h
    rows = (
        await session.execute(
            select(ShopProduct, ShopStore)
            .join(ShopStore, ShopStore.id == ShopProduct.store_id)
            .where(ShopProduct.id.in_(list(ids)))
        )
    ).all()
    for prod, st in rows:
        h.products[prod.id] = prod
        h.stores[st.id] = st
    skus = await session.scalars(
        select(ShopSku).where(ShopSku.product_id.in_(list(ids))).order_by(ShopSku.id)
    )
    for sku in skus:
        h.skus.setdefault(sku.product_id, []).append(sku)
    keys = {p.category_key for p in h.products.values() if p.category_key}
    if keys:
        cats = await session.execute(
            select(Category.key, Category.group_key).where(Category.key.in_(list(keys)))
        )
        h.groups = {k: g for k, g in cats.all()}
    return h


def _picture_meta(storage: StorageProvider, prod: ShopProduct) -> list[ShopPictureRead]:
    """`shop_products.pictures` хранит либо строку-оригинал (до `shop_media`), либо словарь
    `{src, preview_key, band_key, blurhash, w, h}` после обработки (см. `shop_media`). Порядок
    показа — от нейронки, если её перестановка применима (D-0.46, `shop_frames.ordered_pictures`),
    иначе порядок магазина."""
    out: list[ShopPictureRead] = []
    for p in ordered_pictures(prod):
        if isinstance(p, dict):
            preview = p.get("preview_key") or p.get("src")
            if not preview:
                continue
            band = p.get("band_key")
            out.append(
                ShopPictureRead(
                    url=storage.url(str(preview)),
                    band_url=storage.url(str(band)) if band else None,
                    blurhash=p.get("blurhash"),
                    w=p.get("w"),
                    h=p.get("h"),
                    band_h=p.get("band_h"),
                )
            )
        elif p:
            out.append(ShopPictureRead(url=storage.url(str(p))))
    return out


async def in_wardrobe_ids(
    session: AsyncSession, *, user_id: int, product_ids: Sequence[int]
) -> set[int]:
    """Какие из этих товаров уже лежат в шкафу человека — ОДИН запрос на страницу (22.09).

    Гейт мастер-флагом здесь, а не у каждого вызова: при выключенном `WARDROBE_ENABLED` весь
    роутер `/wardrobe` отвечает 404, кнопки «В гардероб» на клиенте нет, и ответ заведомо пуст —
    платить за него запросом на каждой странице ленты не за что (тот же приём, что в
    `favorite_service.list_favorites`).
    """
    if not get_settings().wardrobe_enabled:
        return set()
    return await wardrobe_service.shop_products_in_wardrobe(
        session, user_id=user_id, product_ids=product_ids
    )


def _card(
    storage: StorageProvider,
    prod: ShopProduct,
    st: ShopStore,
    skus: Sequence[ShopSku],
    group_key: str | None = None,
    in_wardrobe: bool = False,
) -> ShopProductCard:
    meta = _picture_meta(storage, prod)
    pictures = [m.url for m in meta]
    sizes_in_stock: list[str] = []
    if prod.has_sizes:
        seen: set[str] = set()
        for sku in skus:
            if (sku.stock is None or sku.stock > 0) and sku.size_label not in seen:
                seen.add(sku.size_label)
                sizes_in_stock.append(sku.size_label)
    return ShopProductCard(
        id=prod.id,
        title=prod.title,
        price=prod.price,
        pictures=pictures,
        pictures_meta=meta,
        band_blur_url=(meta[0].band_url if meta and meta[0].band_url else None)
        or (storage.url(prod.picture_blur) if prod.picture_blur else None),
        store=ShopStoreBrief(
            id=st.id,
            name=brand_name(st.connector_key, st.name),
        ),
        has_sizes=prod.has_sizes,
        sizes_in_stock=sizes_in_stock,
        photo_count=len(pictures),
        status=prod.status,
        group_key=group_key,
        in_wardrobe=in_wardrobe,
    )


def cards_for(
    storage: StorageProvider,
    h: _Hydrated,
    ids: Sequence[int],
    in_wardrobe: AbstractSet[int] = frozenset(),
) -> list[ShopProductCard]:
    out: list[ShopProductCard] = []
    for pid in ids:
        product = h.products.get(pid)
        if product is None:
            continue
        out.append(
            _card(
                storage,
                product,
                h.stores[product.store_id],
                h.skus.get(pid, ()),
                h.groups.get(product.category_key or ""),
                pid in in_wardrobe,
            )
        )
    return out


# ── Лента ───────────────────────────────────────────────────────────────────────────────────


async def feed(
    session: AsyncSession,
    *,
    user_id: int,
    position: Position,
    cursor: str | None,
    limit: int,
    filters: FeedFilters,
    storage: StorageProvider,
    session_id: str | None,
) -> ShopFeedPage:
    """Колода Shop: keyset по `(ярус, скор, id)` с якорем времени в курсоре, квота на магазин,
    минус скрытые и сохранённые. На первой странице пишет `shop_feed_loaded` (в транзакцию
    вызывающего; коммит — за роутером)."""
    s = get_settings()
    now = datetime.now(UTC)
    cur = _FeedCursor.parse(cursor) if cursor else _FeedCursor(anchor=now)

    taste = _taste_subquery(user_id)
    score = _score_expr(s, cur.anchor, taste.c.t)
    tier = (
        func.row_number().over(
            partition_by=ShopProduct.store_id, order_by=(score.desc(), ShopProduct.id.desc())
        )
        - 1
    ) // s.shop_store_run_max
    cand = (
        select(
            ShopProduct.id.label("id"),
            ShopProduct.store_id.label("store_id"),
            score.label("score"),
            tier.label("tier"),
        )
        .select_from(ShopProduct)
        .join(ShopStore, ShopStore.id == ShopProduct.store_id)
        .outerjoin(taste, taste.c.category_key == ShopProduct.category_key)
        .where(*_visible_where(position), *_user_exclusions(user_id, now), *_filter_where(filters))
        .cte("shop_cand")
    )
    stmt = select(cand.c.id, cand.c.store_id, cand.c.score, cand.c.tier)
    if cur.tier is not None and cur.score is not None and cur.last_id is not None:
        # Все три члена по возрастанию (`-score`, `-id`): Postgres сравнивает ROW одним оператором.
        stmt = stmt.where(
            tuple_(cand.c.tier, -cand.c.score, -cand.c.id)
            > tuple_(literal(cur.tier), literal(-cur.score), literal(-cur.last_id))
        )
    stmt = stmt.order_by(cand.c.tier, cand.c.score.desc(), cand.c.id.desc()).limit(limit + 1)
    rows = list((await session.execute(stmt)).all())

    next_cursor: str | None = None
    if len(rows) > limit:
        rows = rows[:limit]
        last = rows[-1]  # ранжированно-последняя карточка префикса — до перестановки
        next_cursor = cur.encode(tier=int(last.tier), score=float(last.score), last_id=int(last.id))

    ordered = _spread_store_runs(rows, s.shop_store_run_max, lambda r: int(r.store_id))
    page_ids = [int(r.id) for r in ordered]
    h = await _hydrate(session, page_ids)
    # Курсора это не касается: запрос отдельный, по уже выбранным id, и ни `where`, ни `order_by`
    # колоды он не трогает (иначе keyset поехал бы на первой же добавленной в шкаф карточке).
    items = cards_for(
        storage, h, page_ids, await in_wardrobe_ids(session, user_id=user_id, product_ids=page_ids)
    )

    if cursor is None:
        analytics.emit(
            session,
            "shop_feed_loaded",
            session_id=session_id,
            props={"position": position, "filtered": filters.active, "count": len(items)},
        )
    return ShopFeedPage(items=items, next_cursor=next_cursor)


# ── Карточка, магазин, фильтры ──────────────────────────────────────────────────────────────

# Что можно ОТКРЫТЬ (карточка, уход к магазину): активное и распроданное — последнее живёт в
# сохранённых со штампом; UNMAPPED / HIDDEN не показываются нигде → 404, без утечки причины.
_OPENABLE = (ShopProductStatus.ACTIVE, ShopProductStatus.SOLD_OUT)


async def ensure_openable(session: AsyncSession, *, product_id: int) -> None:
    """404, если карточки нет, она погашена или магазин выключен. Нужна ручкам, которые ничего
    не отдают (`POST …/photos`): без неё они принимали бы любой id."""
    await _load_openable(session, product_id)


async def _load_openable(session: AsyncSession, product_id: int) -> tuple[ShopProduct, ShopStore]:
    row = (
        await session.execute(
            select(ShopProduct, ShopStore)
            .join(ShopStore, ShopStore.id == ShopProduct.store_id)
            .where(ShopProduct.id == product_id)
        )
    ).first()
    if row is None:
        raise AppError("not_found", "Товар не найден.", 404)
    product, store = row
    if product.status not in _OPENABLE or not _store_live(store):
        raise AppError("not_found", "Товар не найден.", 404)
    return product, store


def _host(url: str | None) -> str | None:
    if not url:
        return None
    host = urlparse(url).hostname
    return host.removeprefix("www.") if host else None


def brand_name(connector_key: str, network_name: str) -> str:
    """Имя магазина наружу — `display_name` коннектора («O'STIN»), а не имя программы в сети
    («Ostin.com», владелец 22.09). Источник один — код коннектора; строка магазина хранит имя
    сети для CRM и логов. Магазин без коннектора в реестре (сняли из кода) — как назван в сети."""
    connector = CONNECTORS.get(connector_key)
    name = str(getattr(connector, "display_name", "") or "") if connector is not None else ""
    return name or network_name


def store_wide_url(storage: StorageProvider, st: ShopStore) -> str | None:
    """Широкий логотип для экрана магазина: из логотипа сети, поля срезаны, наша коробка."""
    return storage.url(st.logo_wide_key) if st.logo_wide_key else None


def _attrs(prod: ShopProduct) -> ShopProductAttrs:
    raw: dict[str, Any] = prod.attrs or {}
    materials = raw.get("materials")
    colors = raw.get("colors")
    return ShopProductAttrs(
        materials=[str(m) for m in materials] if isinstance(materials, list) else [],
        season=str(raw["season"]) if raw.get("season") else None,
        color=str(raw["color"]) if raw.get("color") else None,
        colors=[str(c) for c in colors if str(c).strip()] if isinstance(colors, list) else [],
    )


async def product(
    session: AsyncSession, *, product_id: int, user_id: int, storage: StorageProvider
) -> ShopProductDetail:
    prod, store = await _load_openable(session, product_id)
    skus = list(
        await session.scalars(
            select(ShopSku).where(ShopSku.product_id == prod.id).order_by(ShopSku.id)
        )
    )
    # `ShopProductDetail(ShopProductCard)` обещает ту же форму, что карточка в ленте, и гейт
    # «Try on» (D-44) читает `group_key` — без этого запроса экран товара отдавал null (QA 21.09,
    # дефект 3). Один запрос к `categories` на карточку, как `_hydrate` делает для страницы.
    group_key = (
        await session.scalar(select(Category.group_key).where(Category.key == prod.category_key))
        if prod.category_key
        else None
    )
    # Экран товара — то самое место, где кнопка «В гардероб» и живёт: без серверной правды она
    # предлагала бы завести вещь, которая в шкафу уже лежит (B-80 у вещей — ровно этот случай).
    in_wardrobe = await in_wardrobe_ids(session, user_id=user_id, product_ids=[prod.id])
    card = _card(storage, prod, store, skus, group_key, prod.id in in_wardrobe)
    return ShopProductDetail(
        **card.model_dump(exclude={"store"}),
        skus=[
            ShopSkuRead(id=k.id, size_label=k.size_label, size=k.size, stock=k.stock, price=k.price)
            for k in skus
        ],
        vendor=prod.vendor,
        attrs=_attrs(prod),
        description=prod.description,
        ad_mark_text=store.ad_mark_text,
        erid=prod.erid or store.erid_default,
        store=ShopStoreDetailBrief(
            id=store.id,
            name=brand_name(store.connector_key, store.name),
            legal_name=store.legal_name,
            inn=store.inn,
            site_url=store.site_url,
            conditions_text=STORE_CONDITIONS_TEXT,
        ),
        destination_host=_host(prod.destination_url) or _host(store.site_url),
    )


async def store(
    session: AsyncSession,
    *,
    store_id: int,
    user_id: int,
    cursor: str | None,
    limit: int,
    storage: StorageProvider,
) -> ShopStoreRead:
    """Шапка магазина + сетка ACTIVE-товаров, keyset по id (новые первыми). Курсор — id последней
    отданной карточки (непрозрачный для клиента)."""
    st = await session.get(ShopStore, store_id)
    if st is None or not _store_live(st):
        raise AppError("not_found", "Магазин не найден.", 404)
    base = [ShopProduct.store_id == st.id, ShopProduct.status == ShopProductStatus.ACTIVE]
    count = await session.scalar(select(func.count()).select_from(ShopProduct).where(*base))
    stmt = select(ShopProduct.id).where(*base)
    if cursor:
        stmt = stmt.where(ShopProduct.id < _cursor_id(_decode_cursor(cursor)))
    ids = [
        int(i) for i in await session.scalars(stmt.order_by(ShopProduct.id.desc()).limit(limit + 1))
    ]
    next_cursor: str | None = None
    if len(ids) > limit:
        ids = ids[:limit]
        next_cursor = _encode_cursor({"i": ids[-1]})
    h = await _hydrate(session, ids)
    return ShopStoreRead(
        id=st.id,
        name=brand_name(st.connector_key, st.name),
        legal_name=st.legal_name,
        inn=st.inn,
        site_url=st.site_url,
        logo_wide_url=store_wide_url(storage, st),
        conditions_text=STORE_CONDITIONS_TEXT,
        ad_mark_text=st.ad_mark_text,
        cities=list(st.cities or []),
        products_count=int(count or 0),
        # Карточка в сетке магазина — та же, что в колоде, значит и метка «уже в шкафу» на ней та
        # же: без неё один и тот же товар выглядел бы по-разному на двух соседних экранах.
        items=cards_for(
            storage, h, ids, await in_wardrobe_ids(session, user_id=user_id, product_ids=ids)
        ),
        next_cursor=next_cursor,
    )


async def filters(session: AsyncSession, *, position: Position) -> ShopFilters:
    """Источники чипов шторки: считаются по ACTIVE-товарам позиции (без пользовательских
    исключений — это словарь ленты, а не её остаток)."""
    visible = _visible_where(position)
    base = select(ShopProduct).join(ShopStore, ShopStore.id == ShopProduct.store_id).where(*visible)

    cat_rows = (
        await session.execute(
            select(Category.key, Category.name, Category.group_key, func.count(ShopProduct.id))
            .select_from(ShopProduct)
            .join(ShopStore, ShopStore.id == ShopProduct.store_id)
            .join(Category, Category.key == ShopProduct.category_key)
            .where(*visible)
            .group_by(Category.key, Category.name, Category.group_key, Category.sort_order)
            .order_by(Category.sort_order, Category.key)
        )
    ).all()
    size_rows = (
        await session.execute(
            select(ShopSku.size, func.count(func.distinct(ShopSku.product_id)))
            .select_from(ShopSku)
            .join(ShopProduct, ShopProduct.id == ShopSku.product_id)
            .join(ShopStore, ShopStore.id == ShopProduct.store_id)
            .where(*visible, ShopSku.size.isnot(None), _in_stock())
            .group_by(ShopSku.size)
        )
    ).all()
    store_rows = (
        await session.execute(
            select(
                ShopStore.id, ShopStore.connector_key, ShopStore.name, func.count(ShopProduct.id)
            )
            .select_from(ShopProduct)
            .join(ShopStore, ShopStore.id == ShopProduct.store_id)
            .where(*visible)
            .group_by(ShopStore.id, ShopStore.connector_key, ShopStore.name)
        )
    ).all()
    any_discount = await session.scalar(select(exists(base.where(_discounted()))))
    any_sizes = await session.scalar(select(exists(base.where(ShopProduct.has_sizes.is_(True)))))

    sizes = sorted(
        (
            ShopFilterSize(key=size, label=SIZE_LABELS.get(size.value, size.value), count=int(n))
            for size, n in size_rows
            if size is not None
        ),
        key=lambda x: _SIZE_ORDER.get(x.key.value, 0),
    )
    return ShopFilters(
        categories=[
            # Пустой `group_key` (server_default "" у легаси-строк) отдаём как None: «группы нет»
            # честнее, чем группа с пустым ключом, под которую мобилка завела бы безымянную строку.
            ShopFilterCategory(
                key=str(key), name=str(name), group_key=str(group or "") or None, count=int(n)
            )
            for key, name, group, n in cat_rows
        ],
        sizes=sizes,
        price_presets=list(PRICE_PRESETS),
        # Чипы магазинов — по имени бренда, в алфавитном порядке этих же имён.
        stores=sorted(
            (
                ShopFilterStore(id=int(sid), name=brand_name(str(key), str(name)), count=int(n))
                for sid, key, name, n in store_rows
            ),
            key=lambda x: x.name.casefold(),
        ),
        only=ShopFilterOnly(discount=bool(any_discount), my_size=bool(any_sizes)),
    )


# ── Сохранённые / скрытые ───────────────────────────────────────────────────────────────────


async def unseen_count(session: AsyncSession, *, user_id: int) -> int:
    """Счётчик на сердце (D-0.21): сохранённые, которых человек ещё не видел во вкладке."""
    n = await session.scalar(
        select(func.count())
        .select_from(ShopFavorite)
        .where(ShopFavorite.user_id == user_id, ShopFavorite.seen_at.is_(None))
    )
    return int(n or 0)


async def mark_seen(session: AsyncSession, *, user_id: int) -> None:
    """Вход на вкладку «Избранное» гасит счётчик всем сохранённым разом. Идемпотентно."""
    await session.execute(
        update(ShopFavorite)
        .where(ShopFavorite.user_id == user_id, ShopFavorite.seen_at.is_(None))
        .values(seen_at=func.now())
    )


async def favorite_add(session: AsyncSession, *, user_id: int, product_id: int) -> int:
    """Сохранить товар (свайп вправо, D-0.21). Идемпотентно (`ON CONFLICT DO NOTHING`);
    `saved_price` — цена в момент сохранения, снятие фида её не трогает (чип «Дешевле на N ₽»).
    Только ACTIVE: распроданный — 422 `sold_out` (карточка ещё на экране, а товар уже ушёл),
    невидимый — 404. Аналитика — только на реальную вставку. Возвращает `unseen_count`."""
    prod, _store = await _load_openable(session, product_id)
    if prod.status != ShopProductStatus.ACTIVE:
        raise AppError("sold_out", "Товар распродан.", 422)
    inserted = await session.scalar(
        pg_insert(ShopFavorite)
        .values(user_id=user_id, product_id=prod.id, saved_price=prod.price)
        .on_conflict_do_nothing(constraint="uq_shop_favorite_user_product")
        .returning(ShopFavorite.id)
    )
    if inserted is not None:
        analytics.emit(
            session,
            "shop_favorite_add",
            props={"product_id": prod.id, "store_id": prod.store_id},
        )
    return await unseen_count(session, user_id=user_id)


async def favorite_remove(session: AsyncSession, *, user_id: int, product_id: int) -> int:
    """Убрать из сохранённых. Идемпотентно (нет строки — нет ошибки). Возвращает `unseen_count`."""
    deleted = await session.scalar(
        delete(ShopFavorite)
        .where(ShopFavorite.user_id == user_id, ShopFavorite.product_id == product_id)
        .returning(ShopFavorite.id)
    )
    if deleted is not None:
        analytics.emit(session, "shop_favorite_remove", props={"product_id": product_id})
    return await unseen_count(session, user_id=user_id)


# ── Товар в гардеробе (владелец 22.09) ───────────────────────────────────────────────────────


@dataclass(frozen=True)
class WardrobeProductBrief:
    """Что шкаф показывает про товар, из которого снят кадр: метка «хочу» и кнопка «в магазин».

    Снимок ЖИВОЙ карточки, а не то, что застыло в строке шкафа: цена меняется, товар уходит из
    каталога, магазин выключают. Название при этом берётся из шкафа (там снимок) — здесь оно
    нужно только тем, кто смотрит на карточку магазина.
    """

    id: int
    title: str
    price: int
    store_name: str
    #: Карточку ещё можно открыть и уйти в магазин: ACTIVE + живой магазин. Распроданный товар
    #: остаётся в шкафу (кадр-то наш), но вести человека в магазин за ним уже незачем.
    available: bool


async def briefs_for_wardrobe(
    session: AsyncSession, product_ids: Sequence[int]
) -> dict[int, WardrobeProductBrief]:
    """Карточки товаров для ответа гардероба — ОДНИМ запросом на весь список (`id IN (…)`).

    Тот же приём и по той же причине, что `wardrobe_service.publication_states_for`: шкаф
    рисуется целиком, и пер-элементный `session.get` дал бы N обращений на самой горячей ручке.
    Пустой вход — пустой ответ без запроса.
    """
    ids = {int(i) for i in product_ids}
    if not ids:
        return {}
    rows = (
        await session.execute(
            select(ShopProduct, ShopStore)
            .join(ShopStore, ShopStore.id == ShopProduct.store_id)
            .where(ShopProduct.id.in_(ids))
        )
    ).all()
    return {
        prod.id: WardrobeProductBrief(
            id=prod.id,
            title=prod.title,
            price=prod.price,
            store_name=brand_name(store.connector_key, store.name),
            available=prod.status == ShopProductStatus.ACTIVE and _store_live(store),
        )
        for prod, store in rows
    }


async def load_addable(session: AsyncSession, *, product_id: int) -> ShopProduct:
    """Карточка, из которой МОЖНО завести вещь в шкафу. Тот же гард, что у сохранения
    (`favorite_add`): невидимая — 404 без объяснения причины, распроданная — 422 `sold_out`.

    Распроданную не пускаем сознательно: смысл фичи в примерке ПЕРЕД покупкой, а покупать уже
    нечего. Уже заведённая вещь при этом в шкафу остаётся — гаснет только ссылка в магазин.
    """
    prod, _store = await _load_openable(session, product_id)
    if prod.status != ShopProductStatus.ACTIVE:
        raise AppError("sold_out", "Товар распродан.", 422)
    return prod


async def skip(session: AsyncSession, *, user_id: int, product_id: int) -> datetime:
    """Свайп влево: скрыть на `shop_skip_days` (D-0.9). Повтор сдвигает срок (upsert по uq).
    Возвращает `until`."""
    if await session.scalar(select(ShopProduct.id).where(ShopProduct.id == product_id)) is None:
        raise AppError("not_found", "Товар не найден.", 404)
    until = datetime.now(UTC) + timedelta(days=get_settings().shop_skip_days)
    stmt = pg_insert(ShopSwipeLeft).values(user_id=user_id, product_id=product_id, until=until)
    await session.execute(
        stmt.on_conflict_do_update(
            constraint="uq_shop_swipe_left_user_product", set_={"until": stmt.excluded.until}
        )
    )
    return until


@dataclass(frozen=True)
class SavedProduct:
    """Строка сохранённого для склейки с избранным Даром (`GET /favorites/all`)."""

    card: ShopProductCard
    saved_at: datetime
    saved_price: int
    current_price: int
    price_drop: int | None  # saved − current, если > 0 (чип «Дешевле на N ₽»)
    sold_out: bool  # штамп «РАСПРОДАНО»: товар не ACTIVE или магазин выключен
    seen: bool


async def list_saved(
    session: AsyncSession, *, user_id: int, storage: StorageProvider
) -> list[SavedProduct]:
    """Сохранённые товары человека, новые первыми. Статус товара НЕ фильтруется: распроданный и
    скрытый остаются в списке со штампом — молча испарившееся избранное читается как баг."""
    rows = (
        await session.execute(
            select(ShopFavorite, ShopProduct, ShopStore)
            .join(ShopProduct, ShopProduct.id == ShopFavorite.product_id)
            .join(ShopStore, ShopStore.id == ShopProduct.store_id)
            .where(ShopFavorite.user_id == user_id)
            .order_by(ShopFavorite.created_at.desc(), ShopFavorite.id.desc())
        )
    ).all()
    if not rows:
        return []
    ids = [int(p.id) for _f, p, _s in rows]
    h = await _hydrate(session, ids)
    in_wardrobe = await in_wardrobe_ids(session, user_id=user_id, product_ids=ids)
    out: list[SavedProduct] = []
    for fav, prod, st in rows:
        drop = fav.saved_price - prod.price
        out.append(
            SavedProduct(
                card=_card(
                    storage,
                    prod,
                    st,
                    h.skus.get(prod.id, ()),
                    h.groups.get(prod.category_key or ""),
                    prod.id in in_wardrobe,
                ),
                saved_at=fav.created_at,
                saved_price=fav.saved_price,
                current_price=prod.price,
                price_drop=drop if drop > 0 else None,
                # Магазин погашен (CRM или env, L-4) — товар в сохранённых остаётся со штампом,
                # а не исчезает: молча испарившееся избранное читается как баг.
                sold_out=prod.status != ShopProductStatus.ACTIVE or not _store_live(st),
                seen=fav.seen_at is not None,
            )
        )
    return out


# ── Уход к магазину ─────────────────────────────────────────────────────────────────────────


def build_out_url(network: ShopNetwork, template: str, subid: str) -> str:
    """Подставить subid в партнёрскую ссылку. Плейсхолдер `{subid}` (его ставит коннектор) —
    для любой сети; без плейсхолдера Admitad получает `&subid=` в query, GdeSlon — ссылку как
    есть (TODO: имя параметра уточняется у сети, до ответа не добавляем — 08-ui-final §1.3)."""
    if "{subid}" in template:
        return template.replace("{subid}", subid)
    if network is ShopNetwork.ADMITAD:
        parts = urlparse(template)
        query = [(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True) if k != "subid"]
        query.append(("subid", subid))
        return urlunparse(parts._replace(query=urlencode(query)))
    return template


async def out(
    session: AsyncSession,
    *,
    product_id: int,
    sku_id: int | None,
    subid: str,
    in_wardrobe: bool = False,
) -> str:
    """`POST /shop/products/{id}/out`: ссылка с subid + строка `shop_out_clicks` + событие.
    `subid` — хэш сессии от роутера; `user_id` сюда не приходит и не пишется (§0).

    `in_wardrobe` — БУЛЕВ признак «на момент ухода товар лежал у неё в шкафу», посчитанный
    роутером. Именно булев и именно снаружи: путь «положила в гардероб → ушла в магазин» владелец
    хочет видеть числом, а поток `analytics_events` обезличен (D-60), и класть сюда `user_id`
    ради того же ответа нельзя. Флаг снимается В МОМЕНТ ухода: вещь потом уберут из шкафа, и
    восстановить состояние задним числом будет нечем.
    """
    prod, st = await _load_openable(session, product_id)
    template = prod.out_url
    if sku_id is not None:
        sku = await session.scalar(
            select(ShopSku).where(ShopSku.id == sku_id, ShopSku.product_id == prod.id)
        )
        if sku is None:
            raise AppError("not_found", "Размер не найден.", 404)
        template = sku.out_url or template
    url = build_out_url(st.network, template, subid)
    # Security 21.09 (M-2): ссылка уходит в системный openURL на телефоне; только http(s).
    if not url.lower().startswith(("http://", "https://")):
        raise AppError("not_found", "Ссылка магазина недоступна.", 404)
    session.add(ShopOutClick(product_id=prod.id, sku_id=sku_id, subid=subid))
    analytics.emit(
        session,
        "shop_out",
        session_id=subid,
        props={
            "product_id": prod.id,
            "store_id": st.id,
            "sku": sku_id is not None,
            "in_wardrobe": in_wardrobe,
        },
    )
    return url
