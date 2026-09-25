"""Профиль человека для ленты магазинов — фаза C «вещь, а не категория» (D-0.49,
21-feed-personalisation §3а.2).

Вкус по категории (`user_category_taste`) отвечает на вопрос «какие вещи ей нравятся»; профиль
здесь — на вопрос «какая именно вещь ей подойдёт»: размер, цена, цвет, чего в гардеробе нет и
есть ли магазин в её городе. Пять источников, ни одного нового поля у пользователя:

- **размер** — модальный `items.size` собственных публикаций (любой статус: снятая с ленты вещь
  всё равно была её размера) + размеры, которые она выбирала в шторке фильтров (Valkey
  `shop:sizes:{uid}:{position}`, 30 дней). По шкалам (D-52): размер одежды ничего не говорит про
  обувь. Выбор в шторке ВЫТЕСНЯЕТ догадку по своей шкале, а не копится с ней (K-LEAK/M12);
- **ценовой коридор** — медиана `shop_favorites.saved_price` товаров СВОЕЙ ветки при ≥ 3
  сохранениях → [0.5·m, 2·m]; выбранный в шторке `price_max` (Valkey
  `shop:price_max:{uid}:{position}`) режет потолок сверху — это прямое слово человека, оно
  сильнее догадки по сохранённому; снятый потолок перестаёт действовать сразу (M14);
- **цвет** — две самые частые семьи `visual_attrs.color_primary` по вещам гардероба (свои и из
  магазинов) при ≥ 5 вещах с цветом; сравнение с товаром — через `shop_color_map`;
- **комплементарность** — счётчики вещей гардероба по `group_key` при ≥ 6 вещах: группа, где
  пусто, — вверх; группа, которой в шкафу уже вдвое больше среднего, — вниз;
- **город** — `users.city` против `shop_stores.cities`: сеть без офлайна в её городе ниже.

Профиль — ПО ПОЗИЦИИ ленты (K-LEAK, план ленты 25.09 §Kids п.0): у основной и детской ленты
свои коридор, память шторки, кэш, размеры и палитра. Мама, сохранившая детское по 500 ₽, не
получает взрослый коридор [250, 1000]; её чёрный шкаф не красит детскую ленту в чёрное; рост, из
которого ребёнок вырос (отданные детские вещи), ничего не поднимает. Общий только город.

Всё это РАНЖИРУЕТ, а не прячет (§3а.2 против §3): размер и цена здесь — догадки, и спрятать по
догадке значит молча вырезать полкаталога у той, кто публиковала чужие вещи; прятать явно умеет
фильтр. Профиль собирается раз на запрос и живёт в Valkey `shop:profile:{uid}:{position}`
`shop_profile_ttl_sec` секунд; при выключателе персонализации (юрист §5 п.3) — пустой профиль
без единого запроса.

Слагаемые считаются в SQL по материализованным колонкам (`sizes_in_stock`, `price`, один ключ
`attrs->>'color'` против готового списка слов, `shop_stores.cities`), без коррелированных
подзапросов: read-path остаётся «SQL по странице» (D-0.49), снапшота колоды нет.
"""

from __future__ import annotations

import json
import logging
import statistics
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import TYPE_CHECKING, Any

from redis.asyncio import Redis
from sqlalchemy import Boolean, Float, and_, case, cast, false, func, literal, not_, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql import ColumnElement

from app.core.config import Settings
from app.models.category import Category
from app.models.enums import (
    SIZE_SCALE_MEMBERS,
    ShopPlacement,
    ShopProductStatus,
    SizeScale,
)
from app.models.item import Item
from app.models.shop import ShopFavorite, ShopProduct, ShopStore
from app.models.user import User
from app.models.wardrobe_item import WardrobeItem
from app.services import shop_color_map, shop_signal_service

if TYPE_CHECKING:
    from app.services.shop_service import FeedFilters, Position

_log = logging.getLogger("swap.shop.profile")

# Пороги §3а.2: ниже них источник молчит — три сохранения ещё не коридор, четыре вещи с цветом
# ещё не палитра, пять вещей ещё не гардероб.
MIN_SAVED_FOR_PRICE = 3
MIN_COLORED_FOR_COLORS = 5
MIN_ITEMS_FOR_COMPLEMENT = 6
TOP_COLOR_FAMILIES = 2
# Версия формата кэша: сменился состав полей — старые записи читаются как промах, а не как
# профиль с дырами.
_CACHE_V = 1

# Код размера → шкала (D-52): «APPAREL_44» → «APPAREL». Из публичного `SIZE_SCALE_MEMBERS`, а не
# по префиксу строки — у KIDS_H_/KIDS_S_ префикс не равен имени шкалы.
_SCALE_OF: dict[str, str] = {
    member.value: scale.value for scale, members in SIZE_SCALE_MEMBERS.items() for member in members
}

# K-LEAK: размер из собственных публикаций берётся только по взрослым шкалам и только для основной
# ленты. Отданная детская вещь — это рост, из которого ребёнок УЖЕ вырос (срез M12): +1 ей значило
# бы поднимать то, что мало. Детский размер лента Kids знает только из своей шторки.
_ADULT_SCALES: tuple[SizeScale, ...] = (SizeScale.APPAREL, SizeScale.SHOE)

# Позиция ленты → ветка товара. Зеркало `shop_service._BRANCH` (импорт оттуда — цикл); держит
# их вместе `test_shop_profile.py::test_branch_matches_the_feed_visibility`.
_BRANCH_OF: dict[str, str] = {"main": "women", "kids": "kids"}
# Все позиции `shop_service.Position` — для `forget`: память каждой ленты своя, стирать все.
_POSITIONS: tuple[Position, ...] = ("main", "kids")

# Группа вещи гардероба, которая считается детской (`wardrobe_service._ALLOWED_GROUP_KEYS`), и
# префикс детских атомиков (`category_service`, KIDS_*) — на случай вещи с атомиком без группы.
_KIDS_GROUP = "KIDS"
_KIDS_CATEGORY_PREFIX = "KIDS_"


def profile_key(user_id: int, position: Position) -> str:
    return f"shop:profile:{user_id}:{position}"


def sizes_key(user_id: int, position: Position) -> str:
    """HASH шкала → коды `ItemSize` через запятую: последний выбор в шторке по этой шкале."""
    return f"shop:sizes:{user_id}:{position}"


def price_max_key(user_id: int, position: Position) -> str:
    return f"shop:price_max:{user_id}:{position}"


def product_branch() -> ColumnElement[str]:
    """Ветка товара так же, как её видит лента (`shop_service._visible_where`): `attrs.branch`, а
    без него — по размещению магазина (KIDS → kids, остальное → women)."""
    default = case(
        (ShopStore.placement == ShopPlacement.KIDS, literal("kids")), else_=literal("women")
    )
    return func.coalesce(ShopProduct.attrs["branch"].astext, default)


def _is_kids_wardrobe() -> ColumnElement[bool]:
    return or_(
        WardrobeItem.group_key == _KIDS_GROUP,
        WardrobeItem.category_key.startswith(_KIDS_CATEGORY_PREFIX, autoescape=True),
    )


@dataclass(frozen=True)
class ShopProfile:
    """Что лента знает о человеке сверх вкуса по категории. Пустой профиль (нечего знать) даёт
    пустой список слагаемых."""

    # Шкала (`SizeScale.value`) → коды `ItemSize` этой шкалы, которые считаем «моими».
    sizes: dict[str, set[str]] = field(default_factory=dict)
    price_lo: int | None = None
    price_hi: int | None = None
    # Семьи цвета (`moderation._COLORS_PRIMARY`) — для чтения и тестов…
    colors: set[str] = field(default_factory=set)
    # …и сырые слова `attrs->>'color'` каталога, попадающие в эти семьи, — для SQL (`IN (…)`).
    color_words: tuple[str, ...] = ()
    # `group_key` → сколько вещей гардероба в группе.
    group_counts: dict[str, int] = field(default_factory=dict)
    city: str | None = None


EMPTY = ShopProfile()


# ── Сборка ───────────────────────────────────────────────────────────────────────────────────


async def load(
    session: AsyncSession,
    redis: Redis | None,
    s: Settings,
    *,
    user_id: int,
    position: Position,
) -> ShopProfile:
    """Профиль ленты `position` на запрос: кэш Valkey → как есть; промах → пять маленьких
    запросов и запись в кэш. Без Valkey (тесты, вызовы мимо роутера) — каждый раз заново:
    правильность важнее экономии. Выключателя «не подстраивать» нет (владелец 23.09): профиль
    строится всем живым."""
    cached = await _read_cache(redis, user_id, position)
    if cached is not None:
        return cached
    profile = await _build(session, redis, s, user_id=user_id, position=position)
    await _write_cache(redis, s, user_id, position, profile)
    return profile


async def load_frozen(
    session: AsyncSession,
    s: Settings,
    *,
    user_id: int,
    position: Position,
    as_of: datetime,
) -> ShopProfile:
    """Профиль ленты `position` «на момент якоря» для keyset-фолбэка ленты (H1): мимо кэша, и из
    базы берётся только то, что было создано до `as_of` — публикации, сохранённое, гардероб.
    Сердце посреди сессии двигало бы медиану коридора цены, скор плыл бы между страницами, и
    keyset терял бы карточки; с отсечкой по времени профиль одной сессии один и тот же на каждой
    странице. Удалённое за сессию (снятое сердце, вещь из шкафа) так не вернуть — это редкость, а
    цена промаха — одна-две карточки в режиме, который и так аварийный.

    Память шторки (размеры, «не дороже N») живёт в Valkey без истории, поэтому здесь её нет
    вовсе (ревью H1): фолбэк начинается как раз без Valkey, а ожившее посреди сессии хранилище с
    чужой за это время шторкой сдвинуло бы коридор цены и увело границу keyset. Разделение по
    линиям (K-LEAK) то же, что у `load`."""
    return await _build(session, None, s, user_id=user_id, position=position, as_of=as_of)


async def _build(
    session: AsyncSession,
    redis: Redis | None,
    s: Settings,
    *,
    user_id: int,
    position: Position,
    as_of: datetime | None = None,
) -> ShopProfile:
    kids = position == "kids"
    # K-LEAK: догадка по публикациям — только взрослая и только основной ленте; выбор в шторке
    # своей ленты вытесняет её по своей шкале целиком (выбрала 46 — 44 из публикаций больше не
    # «мой»), а не дописывается к ней.
    sizes = {} if kids else await _sizes_from_items(session, user_id, as_of)
    sizes.update(await _remembered_sizes(redis, user_id, position))

    # K-LEAK: коридор — по сохранённому СВОЕЙ ветки. Детское по 500 ₽ не сужает взрослую ленту
    # до [250, 1000], взрослое по 5 000 не задирает детскую.
    saved = (
        select(ShopFavorite.saved_price)
        .join(ShopProduct, ShopProduct.id == ShopFavorite.product_id)
        .join(ShopStore, ShopStore.id == ShopProduct.store_id)
        .where(ShopFavorite.user_id == user_id, product_branch() == _BRANCH_OF[position])
    )
    if as_of is not None:
        saved = saved.where(ShopFavorite.created_at <= as_of)
    prices = [int(p) for p in await session.scalars(saved)]
    price_lo, price_hi = _corridor(prices, await _remembered_price_max(redis, user_id, position))

    colors, group_counts = await _wardrobe(session, user_id, kids=kids, as_of=as_of)
    color_words: tuple[str, ...] = ()
    if colors:
        vocabulary = [
            str(v)
            for v in await session.scalars(
                select(func.distinct(ShopProduct.attrs["color"].astext)).where(
                    ShopProduct.status == ShopProductStatus.ACTIVE
                )
            )
            if v
        ]
        color_words = tuple(shop_color_map.words_for(colors, vocabulary))

    city = await session.scalar(select(User.city).where(User.id == user_id))
    return ShopProfile(
        sizes=sizes,
        price_lo=price_lo,
        price_hi=price_hi,
        colors=colors,
        color_words=color_words,
        group_counts=group_counts,
        city=str(city) if city else None,
    )


async def _sizes_from_items(
    session: AsyncSession, user_id: int, as_of: datetime | None = None
) -> dict[str, set[str]]:
    """Модальный размер по каждой ВЗРОСЛОЙ шкале среди собственных публикаций любого статуса
    (детские — нет, см. `_ADULT_SCALES`). Ничья — меньший размер шкалы (детерминированно; какой
    именно — не важно, важно не прыгать между запросами)."""
    where = [Item.owner_id == user_id, Item.size.isnot(None)]
    if as_of is not None:
        where.append(Item.created_at <= as_of)
    rows = (
        await session.execute(select(Item.size, func.count()).where(*where).group_by(Item.size))
    ).all()
    counts = {str(size.value): int(n) for size, n in rows if size is not None}
    out: dict[str, set[str]] = {}
    for scale in _ADULT_SCALES:
        members = SIZE_SCALE_MEMBERS[scale]
        best: str | None = None
        best_n = 0
        for member in members:  # порядок шкалы по возрастанию — он и решает ничью
            n = counts.get(member.value, 0)
            if n > best_n:
                best, best_n = member.value, n
        if best is not None:
            out[scale.value] = {best}
    return out


def _corridor(prices: Sequence[int], price_max: int | None) -> tuple[int | None, int | None]:
    """[0.5·m, 2·m] от медианы сохранённого при ≥ 3 сохранениях; `price_max` шторки режет
    потолок (а без медианы задаёт его сам: «не дороже N» — прямое слово человека, ему коридор
    не нужен). Потолок ниже пола схлопывает пол к потолку — коридор не бывает пустым."""
    lo: int | None = None
    hi: int | None = None
    if len(prices) >= MIN_SAVED_FOR_PRICE:
        m = int(round(statistics.median(prices)))
        lo, hi = m // 2, m * 2
    if price_max is not None and price_max > 0:
        hi = price_max if hi is None else min(hi, price_max)
        if lo is not None and lo > hi:
            lo = hi
    return lo, hi


async def _wardrobe(
    session: AsyncSession, user_id: int, *, kids: bool, as_of: datetime | None = None
) -> tuple[set[str], dict[str, int]]:
    """Один запрос на оба источника из гардероба: (группа, семья цвета, сколько). Семьи — только
    известные нейроразметке (`shop_color_map.FAMILIES`), чужое слово в JSON не считается.

    K-LEAK: детская лента видит только детские вещи шкафа, основная — только взрослые. Маме
    чёрное, ребёнку яркое: пять розовых детских кофт не делают взрослую палитру розовой, а мамин
    чёрный шкаф не красит детскую ленту."""
    color = WardrobeItem.visual_attrs["color_primary"].astext
    # NULL в обеих колонках (вещь без группы и атомика) — взрослая: COALESCE, иначе NOT NULL
    # выбросил бы её из обеих лент.
    is_kids = func.coalesce(_is_kids_wardrobe(), false(), type_=Boolean)
    where = [WardrobeItem.user_id == user_id, is_kids if kids else not_(is_kids)]
    if as_of is not None:
        where.append(WardrobeItem.created_at <= as_of)
    rows = (
        await session.execute(
            select(WardrobeItem.group_key, color, func.count())
            .where(*where)
            .group_by(WardrobeItem.group_key, color)
        )
    ).all()
    group_counts: dict[str, int] = {}
    color_counts: dict[str, int] = {}
    for group, family, n in rows:
        if group:
            group_counts[str(group)] = group_counts.get(str(group), 0) + int(n)
        if family and str(family) in shop_color_map.FAMILIES:
            color_counts[str(family)] = color_counts.get(str(family), 0) + int(n)
    colors: set[str] = set()
    if sum(color_counts.values()) >= MIN_COLORED_FOR_COLORS:
        ranked = sorted(color_counts.items(), key=lambda kv: (-kv[1], kv[0]))
        colors = {family for family, _n in ranked[:TOP_COLOR_FAMILIES]}
    return colors, group_counts


# ── Valkey: кэш профиля и память шторки ──────────────────────────────────────────────────────


async def remember_filters(
    redis: Redis | None, s: Settings, *, user_id: int, position: Position, filters: FeedFilters
) -> None:
    """Запомнить, что человек выбрал в шторке ленты `position`: размеры (по шкале — последний
    выбор, K-LEAK) и `price_max`. Зовёт `feed()` на первой странице. Кэш профиля этой ленты тут же
    сбрасывается: выбранный чип должен сказаться на следующем же запросе, а не через TTL. Память
    другой ленты не трогается.

    M14: первая страница БЕЗ `price_max` — потолок снят, и память о нём стирается сразу, а не
    держит ленту 30 дней штрафом за «дороже 2 000». Клиент шлёт текущую шторку с каждой первой
    страницей, и отдельного сигнала «сняла» у него нет: отсутствие потолка и есть это слово.
    Следствие: пока шторка мобилки живёт в `useState` экрана (shop-feed-mobile: сброс на
    монтировании и при смене ленты, до M7), запомненный потолок держится, только пока он выбран
    в шторке, — потерять выбор человека дешевле, чем месяц резать ленту после снятия.
    Размеры так не стираются: снятый чип размера — «не фильтруй», а не «это не мой размер».

    Best-effort: Valkey упал — лента едет без памяти, не падает."""
    if redis is None:
        return
    by_scale: dict[str, set[str]] = {}
    for z in filters.sizes:
        scale = _SCALE_OF.get(z.value)
        if scale is not None:
            by_scale.setdefault(scale, set()).add(z.value)
    price_max = (
        filters.price_max if filters.price_max is not None and filters.price_max > 0 else None
    )
    ttl = s.shop_profile_filter_memory_days * 86400
    try:
        if not by_scale and price_max is None:
            # Пустая шторка: кэш сбрасываем, только если потолок действительно был.
            if await redis.delete(price_max_key(user_id, position)):
                await redis.delete(profile_key(user_id, position))
            return
        pipe = redis.pipeline(transaction=False)
        if by_scale:
            pipe.hset(
                sizes_key(user_id, position),
                mapping={scale: ",".join(sorted(codes)) for scale, codes in by_scale.items()},
            )
            pipe.expire(sizes_key(user_id, position), ttl)
        if price_max is not None:
            pipe.set(price_max_key(user_id, position), str(price_max), ex=ttl)
        else:
            pipe.delete(price_max_key(user_id, position))
        pipe.delete(profile_key(user_id, position))
        await pipe.execute()
    except Exception:  # noqa: BLE001 — память шторки не важнее ленты
        _log.warning("shop-profile: remember filters failed (user %s)", user_id)


async def forget(redis: Redis | None, user_id: int) -> None:
    """Удаление аккаунта (security 24.09 L-3): память шторки и кэш профиля ВСЕХ лент уходят
    сразу, а не через 30 дней TTL — размеры и потолок цены это предпочтения человека. Заодно
    ключи до K-LEAK без позиции (`shop:sizes:{uid}` и т. п.): TTL их ещё не добрал. Best-effort:
    Valkey упал — аккаунт всё равно удалён, ключи дойдут по TTL."""
    if redis is None:
        return
    keys = [
        key(user_id, position)
        for position in _POSITIONS
        for key in (profile_key, sizes_key, price_max_key)
    ]
    keys += [f"shop:{kind}:{user_id}" for kind in ("profile", "sizes", "price_max")]
    # Гейт 25.09: эфемерный счётчик уходов (S-LOG) тоже предпочтения — уходит сразу, не по сроку.
    keys.append(shop_signal_service.out_counter_key(user_id))
    try:
        await redis.delete(*keys)
    except Exception:  # noqa: BLE001 — удаление аккаунта не падает из-за кэша
        _log.warning("shop-profile: forget failed (user %s)", user_id)


async def _remembered_sizes(
    redis: Redis | None, user_id: int, position: Position
) -> dict[str, set[str]]:
    """Шкала → последний выбор в шторке этой ленты. Чужой или битый код отбрасывается: поле
    шкалы принимает только коды своей шкалы."""
    if redis is None:
        return {}
    try:
        raw = await redis.hgetall(sizes_key(user_id, position))  # type: ignore[misc]
    except Exception:  # noqa: BLE001
        _log.warning("shop-profile: Valkey read failed (user %s)", user_id)
        return {}
    out: dict[str, set[str]] = {}
    for scale, codes in raw.items():
        mine = {c for c in str(codes).split(",") if _SCALE_OF.get(c) == str(scale)}
        if mine:
            out[str(scale)] = mine
    return out


async def _remembered_price_max(
    redis: Redis | None, user_id: int, position: Position
) -> int | None:
    if redis is None:
        return None
    try:
        raw = await redis.get(price_max_key(user_id, position))
    except Exception:  # noqa: BLE001
        return None
    try:
        value = int(raw) if raw is not None else None
    except (TypeError, ValueError):
        return None
    return value if value is not None and value > 0 else None


def _dump(profile: ShopProfile) -> str:
    return json.dumps(
        {
            "v": _CACHE_V,
            "sizes": {scale: sorted(codes) for scale, codes in profile.sizes.items()},
            "lo": profile.price_lo,
            "hi": profile.price_hi,
            "colors": sorted(profile.colors),
            "words": list(profile.color_words),
            "groups": profile.group_counts,
            "city": profile.city,
        },
        ensure_ascii=False,
        separators=(",", ":"),
    )


def _parse(raw: str) -> ShopProfile | None:
    """Кэш — свои же данные, но версия и форма проверяются: битая запись это промах, не 500."""
    try:
        data = json.loads(raw)
        if not isinstance(data, dict) or data.get("v") != _CACHE_V:
            return None
        sizes = {
            str(scale): {str(c) for c in codes}
            for scale, codes in dict(data.get("sizes") or {}).items()
        }
        lo, hi = data.get("lo"), data.get("hi")
        return ShopProfile(
            sizes=sizes,
            price_lo=int(lo) if lo is not None else None,
            price_hi=int(hi) if hi is not None else None,
            colors={str(c) for c in data.get("colors") or []},
            color_words=tuple(str(w) for w in data.get("words") or []),
            group_counts={str(g): int(n) for g, n in dict(data.get("groups") or {}).items()},
            city=str(data["city"]) if data.get("city") else None,
        )
    except (TypeError, ValueError, AttributeError):
        return None


async def _read_cache(redis: Redis | None, user_id: int, position: Position) -> ShopProfile | None:
    if redis is None:
        return None
    try:
        raw = await redis.get(profile_key(user_id, position))
    except Exception:  # noqa: BLE001
        _log.warning("shop-profile: cache read failed (user %s)", user_id)
        return None
    return _parse(str(raw)) if raw is not None else None


async def _write_cache(
    redis: Redis | None, s: Settings, user_id: int, position: Position, profile: ShopProfile
) -> None:
    if redis is None:
        return
    try:
        await redis.set(profile_key(user_id, position), _dump(profile), ex=s.shop_profile_ttl_sec)
    except Exception:  # noqa: BLE001
        _log.warning("shop-profile: cache write failed (user %s)", user_id)


# ── Слагаемые скора (§3а.2) ──────────────────────────────────────────────────────────────────


def _complement_plan(profile: ShopProfile) -> tuple[frozenset[str], frozenset[str]] | None:
    """(группы, где что-то есть; группы, которых вдвое больше среднего) — или None, если вещей
    меньше порога. «Средняя» — по группам, в которых у человека что-то есть: три верха и три
    низа — это ровный шкаф, а не два перекоса; перекос начинается там, где одна группа тянет
    вдвое больше остальных."""
    counts = {g: n for g, n in profile.group_counts.items() if g and n > 0}
    total = sum(counts.values())
    if total < MIN_ITEMS_FOR_COMPLEMENT:
        return None
    avg = total / len(counts)
    penalised = frozenset(g for g, n in counts.items() if n >= 2 * avg)
    return frozenset(counts), penalised


def needs_category(profile: ShopProfile) -> bool:
    """Нужен ли ленте джойн `Category` (группа товара) ради слагаемых профиля."""
    return _complement_plan(profile) is not None


def terms(
    s: Settings, profile: ShopProfile, *, live_color: bool = False
) -> list[ColumnElement[Any]]:
    """Слагаемые скора по профилю — каждое в [−1, 1] × свой вес, все без подзапросов. Пустой
    профиль → пустой список. Порядок: размер, цена, цвет, комплементарность, город.

    `live_color` — цвет уже в живом профиле (Ф4): палитра шкафа не добавляется второй раз."""
    out: list[ColumnElement[Any]] = []

    # Размер: по каждой шкале, где он известен, и ТОЛЬКО у товаров этой шкалы (у которых в
    # наличии хоть один её размер): пересечение с моими → +1, нет → −1; товар без размеров или
    # чужой шкалы → 0 (NULL && … даёт NULL, и CASE уходит в else).
    for scale_key in sorted(profile.sizes):
        mine = sorted(profile.sizes[scale_key])
        if not mine:
            continue
        members = [m.value for m in SIZE_SCALE_MEMBERS[SizeScale(scale_key)]]
        out.append(
            s.shop_w_size
            * case(
                (ShopProduct.sizes_in_stock.overlap(mine), 1.0),
                (ShopProduct.sizes_in_stock.overlap(members), -1.0),
                else_=0.0,
            )
        )

    # Цена: внутри коридора +1; выше потолка — штраф, растущий с перебором до −1 (вдвое дороже
    # потолка и дальше — одинаково мимо); ниже пола 0 — «дёшево» не повод прятать.
    if profile.price_hi is not None or profile.price_lo is not None:
        lo = profile.price_lo or 0
        hi = profile.price_hi
        whens: list[tuple[ColumnElement[bool], Any]] = []
        if hi is not None and hi > 0:
            over = cast(ShopProduct.price - hi, Float) / float(hi)
            whens.append((ShopProduct.price > hi, -func.least(over, 1.0)))
        whens.append((ShopProduct.price >= lo, 1.0))
        out.append(s.shop_w_price * case(*whens, else_=0.0))

    # Цвет: слово товара в списке слов моих семей → +1. Список готов заранее
    # (`shop_color_map.words_for`), в SQL — один ключ JSONB против `IN (…)`.
    if profile.color_words and not live_color:
        out.append(
            s.shop_w_color
            * case(
                (ShopProduct.attrs["color"].astext.in_(list(profile.color_words)), 1.0), else_=0.0
            )
        )

    # Комплементарность: группа, где в шкафу пусто, → +1; группа-перекос → −0.5; остальные 0.
    # Группа товара — через `Category.group_key` (джойн ставит `feed()` по `needs_category`).
    plan = _complement_plan(profile)
    if plan is not None:
        owned, penalised = plan
        whens_c: list[tuple[ColumnElement[bool], float]] = []
        if penalised:
            whens_c.append((Category.group_key.in_(sorted(penalised)), -0.5))
        whens_c.append((Category.group_key.in_(sorted(owned)), 0.0))
        whens_c.append((and_(Category.group_key.isnot(None), Category.group_key != ""), 1.0))
        out.append(s.shop_w_complement * case(*whens_c, else_=0.0))

    # Город: у магазина города заданы, и моего среди них нет → −1; магазин без данных по городам
    # не штрафуется (D-0.28: данных в CRM пока мало).
    if profile.city:
        out.append(
            s.shop_w_city
            * case(
                (
                    and_(
                        func.cardinality(ShopStore.cities) > 0,
                        ~ShopStore.cities.contains([profile.city]),
                    ),
                    -1.0,
                ),
                else_=0.0,
            )
        )
    return out
