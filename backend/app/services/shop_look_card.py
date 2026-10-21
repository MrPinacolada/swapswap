"""Карточка образа в колоде Shop и пуш «Собрали образ» (владелец 04–05.10, холст «Shop: дуэль»,
ряд 4, кадры 12–13).

Образ собирает тот же подборщик, что «Образ дня» (`outfit_service.generate`: скелет, погода,
ротация), только в кандидатах кроме своих вещей стоят товары магазина. Товары подаются ему
временными вещами гардероба (не сохраняются): подборщику нужны группа, атомик и тепло, а не
таблица.

Правила состава (холст, правила карточки образа):
- вещь из магазина есть всегда, и хотя бы одна из них — из сохранённых, в наличии;
- своих вещей не больше половины мест;
- своих нет или нет подходящей на место — место занимает вещь магазина;
- вещи магазина сначала из сохранённых, не хватило — из Shop по вкусу человека (тот же вкус по
  атомику, что у ленты), смахнутое влево не попадает никогда;
- погода отсеивает, вкус сортирует оставшееся.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Literal

from redis.asyncio import Redis
from sqlalchemy import ColumnElement, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.models.category import Category
from app.models.enums import LookSlot, ShopProductStatus, WardrobeSourceType
from app.models.shop import ShopFavorite, ShopProduct, ShopStore, ShopSwipeLeft
from app.models.shop_product_features import ShopProductFeatures
from app.models.wardrobe_item import WardrobeItem
from app.schemas.shop import ShopProductCard
from app.services import (
    catalog_fill,
    outfit_service,
    shop_saved_push,
    shop_service,
    style_feed,
    style_service,
    wardrobe_service,
)
from app.services.storage import StorageProvider
from app.services.weather_score import Conditions, default_warmth, season_ok

#: Группы, из которых магазин добирает образ. Аксессуары и сумки — нет: их подборщик кладёт
#: «надстройкой», и из магазина они превращали бы образ в витрину.
SHOP_GROUPS = ("TOPS", "BOTTOMS", "DRESSES", "OUTERWEAR")
#: Сколько товаров по вкусу на группу и сколько сохранённых смотрим.
PICKS_PER_GROUP = 4
SAVED_SCAN = 80
#: Сколько вариантов просим у подборщика, прежде чем отобрать по правилам состава.
CANDIDATES = 60
#: Мест в образе карточки: 2–4 (холст). Больше — уже не образ, а витрина.
MAX_MEMBERS = 4
#: Своё из этих групп в карточку не берём: шарф и сумка не делают образ, а занимают место.
OWN_SKIP_GROUPS = frozenset({"ACCESSORIES", "BAGS"})

Kind = Literal["own", "saved", "shop"]


def applied_key(user_id: int) -> str:
    """Образы, уже унесённые в гардероб с карточки или экрана образа (05.10): их больше не
    показываем и о них не пишем."""
    return f"shop:lookcard:applied:{user_id}"


async def applied_signatures(redis: Redis, user_id: int) -> frozenset[str]:
    """Подписи унесённых образов; Valkey недоступен — пусто (карточка важнее памяти)."""
    try:
        raw = await redis.smembers(applied_key(user_id))  # type: ignore[misc]
    except Exception:  # noqa: BLE001
        return frozenset()
    return frozenset(m.decode() if isinstance(m, bytes) else str(m) for m in raw)


@dataclass(frozen=True)
class Member:
    slot: LookSlot
    kind: Kind
    wardrobe_item_id: int | None
    product: ShopProductCard | None
    photo_url: str | None
    title: str


@dataclass(frozen=True)
class LookCard:
    members: list[Member]
    title: str
    kicker: str
    temp: int | None
    signature: str


_WEEKDAY_ACC = ("понедельник", "вторник", "среду", "четверг", "пятницу", "субботу", "воскресенье")
_NUM = {1: "одна", 2: "две", 3: "три"}


def _things(n: int) -> str:
    return "вещь" if n == 1 else "вещи"


def _gender(word: str) -> str:
    w = word.lower()
    if w.endswith(("ы", "и")):
        return "pl"
    if w.endswith(("а", "я")):
        return "f"
    if w.endswith(("о", "е", "ё")):
        return "n"
    return "m"


def _yours(word: str) -> str:
    return {"pl": "Твои", "f": "Твоя", "n": "Твоё", "m": "Твой"}[_gender(word)]


def _to_it(word: str) -> str:
    return {"pl": "к ним", "f": "к ней", "n": "к нему", "m": "к нему"}[_gender(word)]


def card_title(members: list[Member]) -> str:
    """Заголовок по составу (холст): «Твой джемпер и две вещи из сохранённых», «Джинсы из
    сохранённых и две вещи к ним». Подставить нечего — нейтральный «Образ из сохранённых»."""
    own = [m for m in members if m.kind == "own"]
    rest_n = len(members) - 1
    if own:
        word = shop_saved_push.category_word(own[0].title)
        others = [m for m in members if m is not own[0]]
        kinds = {m.kind for m in others}
        src = "из сохранённых" if kinds == {"saved"} else "из Shop" if kinds == {"shop"} else None
        if word and rest_n in _NUM:
            tail = src or _to_it(word)
            return f"{_yours(word)} {word.lower()} и {_NUM[rest_n]} {_things(rest_n)} {tail}"
        return "Образ с твоей вещью"
    saved = next(m for m in members if m.kind == "saved")
    word = shop_saved_push.category_word(saved.title)
    if word and rest_n in _NUM:
        return f"{word} из сохранённых и {_NUM[rest_n]} {_things(rest_n)} {_to_it(word)}"
    return "Образ из сохранённых"


def _transient(prod: ShopProduct, group: str, user_id: int) -> WardrobeItem:
    """Товар как временная вещь шкафа для подборщика. Отрицательный id — чтобы не спутать со
    своими вещами; в базу не пишется."""
    return WardrobeItem(
        id=-int(prod.id),
        user_id=user_id,
        source_type=WardrobeSourceType.SHOP_PRODUCT,
        group_key=group,
        category_key=prod.category_key,
        title=prod.title,
        # Тепло по атомику, как у вещи шкафа (`wardrobe_service`, FR-1.3): без него подборщик
        # считал босоножки нейтральной обувью и ставил их в образ на +9° (владелец 07.10).
        warmth=default_warmth(prod.category_key),
    )


async def _saved(session: AsyncSession, user_id: int) -> list[tuple[ShopProduct, str]]:
    rows = (
        await session.execute(
            select(ShopProduct, Category.group_key)
            .join(ShopFavorite, ShopFavorite.product_id == ShopProduct.id)
            .join(ShopStore, ShopStore.id == ShopProduct.store_id)
            .join(Category, Category.key == ShopProduct.category_key)
            .where(
                ShopFavorite.user_id == user_id,
                ShopProduct.status == ShopProductStatus.ACTIVE,
                Category.group_key.in_(SHOP_GROUPS),
                *shop_service._on_sale_where(),
                *shop_service._store_live_where(),
            )
            .order_by(ShopFavorite.created_at.desc())
            .limit(SAVED_SCAN)
        )
    ).all()
    return [(p, str(g)) for p, g in rows]


async def _picks(
    session: AsyncSession,
    user_id: int,
    exclude: set[int],
    now: datetime,
    lens: Mapping[str, Any] | None = None,
) -> list[tuple[ShopProduct, str]]:
    """Товары по вкусу (атомик, как у ленты) на каждую группу, в наличии, не смахнутые. С лупой
    профиля — мимо её «не хочу» и палитрой первой, как добор каталога (`catalog_fill`, 4.2)."""
    s = get_settings()
    taste = shop_service._taste_subquery(user_id, s, now)
    skipped = select(ShopSwipeLeft.product_id).where(
        ShopSwipeLeft.user_id == user_id, ShopSwipeLeft.until > func.now()
    )
    avoid = style_feed.avoid_sql((lens or {}).get("avoid") or ())
    families = [str(f) for f in (lens or {}).get("families") or ()]
    out: list[tuple[ShopProduct, str]] = []
    for group in SHOP_GROUPS:
        q = (
            select(ShopProduct)
            .join(ShopStore, ShopStore.id == ShopProduct.store_id)
            .join(Category, Category.key == ShopProduct.category_key)
            .outerjoin(taste, taste.c.category_key == ShopProduct.category_key)
            .where(
                Category.group_key == group,
                *shop_service._visible_where("main"),
                ShopProduct.id.not_in(skipped),
                ShopProduct.id.not_in(list(exclude) or [0]),
            )
        )
        order: list[ColumnElement[Any]] = [
            func.coalesce(taste.c.t, 0.0).desc(),
            ShopProduct.first_seen_at.desc(),
            ShopProduct.id.desc(),
        ]
        if avoid is not None or families:
            q = q.outerjoin(ShopProductFeatures, ShopProductFeatures.product_id == ShopProduct.id)
        if avoid is not None:
            q = q.where(~avoid)
        if families:
            order.insert(0, catalog_fill.palette_rank(families).desc())
        rows = (await session.execute(q.order_by(*order).limit(PICKS_PER_GROUP))).scalars()
        out.extend((p, group) for p in rows)
    return out


async def build(
    session: AsyncSession,
    storage: StorageProvider,
    *,
    user_id: int,
    c: Conditions | None,
    local_today: datetime,
    skip_signatures: frozenset[str] = frozenset(),
) -> LookCard | None:
    """Образ для карточки или `None` (нет сохранённой вещи в наличии, не собрался скелет)."""
    saved = await _saved(session, user_id)
    if not saved:
        return None
    saved_ids = {int(p.id) for p, _g in saved}
    lens = await style_service.lens_for(session, None, user_id)
    picks = await _picks(session, user_id, saved_ids, datetime.now(UTC), lens)
    own = [
        wi
        for wi in await wardrobe_service.wearable_items(
            session,
            user_id=user_id,
            rows=await wardrobe_service.list_items(session, user_id=user_id),
        )
        if wi.group_key not in OWN_SKIP_GROUPS
    ]
    # Товары магазина — по сезонному правилу каталога (`season_ok`); своих вещей оно не касается.
    products = {int(p.id): (p, g) for p, g in [*saved, *picks] if season_ok(p.category_key, c)}
    items = [*own, *(_transient(p, g, user_id) for p, g in products.values())]
    seed = user_id * 1_000_003 + local_today.toordinal()
    outfits = outfit_service.generate(items, c, count=CANDIDATES, seed=seed, style=lens)

    def kind_of(wi: WardrobeItem) -> Kind:
        if wi.id > 0:
            return "own"
        return "saved" if -wi.id in saved_ids else "shop"

    best = None
    best_key: tuple[int, int, int] | None = None
    for i, o in enumerate(outfits):
        slots = {slot for slot, _wi in o.members}
        # Слоёный скелет (платье поверх верха и низа) в карточке не показываем: на маленьком
        # коллаже он читается как три разных образа.
        if LookSlot.DRESS in slots and (LookSlot.TOP in slots or LookSlot.BOTTOM in slots):
            continue
        kinds = [kind_of(wi) for _slot, wi in o.members]
        n = len(kinds)
        if n > MAX_MEMBERS:
            continue
        n_own = kinds.count("own")
        n_saved = kinds.count("saved")
        if n_saved == 0 or n_own * 2 > n or n_own == n:
            continue
        sig = ",".join(sorted(str(wi.id) for _s, wi in o.members))
        if sig in skip_signatures:
            continue
        # Сначала со своей вещью (если шкаф её даёт), потом больше сохранённых, потом порядок
        # подборщика (погода и ротация).
        key = (0 if (n_own > 0 or not own) else 1, -n_saved, i)
        if best_key is None or key < best_key:
            best, best_key = o, key
    if best is None:
        return None

    product_ids = [-wi.id for _s, wi in best.members if wi.id < 0]
    h = await shop_service._hydrate(session, product_ids)
    cards = {c_.id: c_ for c_ in shop_service.cards_for(storage, h, product_ids)}
    members: list[Member] = []
    for slot, wi in best.members:
        if wi.id > 0:
            members.append(
                Member(
                    slot=slot,
                    kind="own",
                    wardrobe_item_id=wi.id,
                    product=None,
                    photo_url=storage.url(wardrobe_service.display_key(wi)),
                    title=wi.title or "",
                )
            )
            continue
        card = cards.get(-wi.id)
        if card is None:
            return None
        members.append(
            Member(
                slot=slot,
                kind=kind_of(wi),
                wardrobe_item_id=None,
                product=card,
                photo_url=card.pictures[0] if card.pictures else None,
                title=card.title,
            )
        )
    sig = ",".join(sorted(str(wi.id) for _s, wi in best.members))
    temp = round(c.t_ref) if c is not None else None
    kicker = f"Собрали образ на {_WEEKDAY_ACC[local_today.weekday()]}"
    return LookCard(
        members=members, title=card_title(members), kicker=kicker, temp=temp, signature=sig
    )
