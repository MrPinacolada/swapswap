"""Добор вещи магазина в системный образ (SWAP 2.0, волна 0, §3.4; README §27).

Правило владельца 19.10: образ, который собирает система (образ дня, недели, Нить, образ под
знак), всегда включает вещь из магазина — мостик в партнёрку. «Всегда» измеряется: цель — не
меньше 95 % системных образов со слотом; пусто — образ без слота и событие с причиной.

Лестница ослабления (BA 19.10), первая ступень, давшая вещь, побеждает:
1. сохранённое человеком, в наличии и в его размере;
2. по вкусу (атомик, как у ленты), в его размере;
3. любое свежее в наличии, в его размере;
4. безразмерные группы — сумка, аксессуар, обувь без размера, если мерок нет;
5. пусто.

Стиль-профиль (волна 3, `14-wave3-spec.md` 4.2): её «не хочу» — жёсткий фильтр на всех ступенях;
совпадение с профилем (палитра, силуэты, стили) — первый ключ порядка внутри `taste` и `fresh`, не
фильтр. Палитра знака слабее и только без палитры профиля: в `taste` она идёт после вкуса; в карте
знака (`sign_first`) — первой.
Смахнутое влево не попадает никогда; `exclude_ids` — антиповтор вчерашнего.
Кирпичи — те же, что у карточки образа в колоде Shop (`shop_look_card`).
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import ColumnElement, case, exists, func, literal, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.models.category import Category
from app.models.enums import ItemSize, LookSlot
from app.models.shop import ShopFavorite, ShopProduct, ShopSku, ShopStore, ShopSwipeLeft
from app.models.shop_product_features import ShopProductFeatures
from app.models.user import User
from app.services import shop_features, shop_frames, shop_service, style_feed
from app.services.autopost import zodiac

#: Слот образа → группа каталога.
SLOT_GROUP: dict[LookSlot, str] = {
    LookSlot.TOP: "TOPS",
    LookSlot.BOTTOM: "BOTTOMS",
    LookSlot.DRESS: "DRESSES",
    LookSlot.OUTERWEAR: "OUTERWEAR",
    LookSlot.FOOTWEAR: "FOOTWEAR",
    LookSlot.BAG: "BAGS",
    LookSlot.ACCESSORY: "ACCESSORIES",
}
#: «К образу» без пустого слота — сначала то, что образ дополняет, потом то, что меняет.
COMPLEMENT_ORDER: tuple[str, ...] = (
    "OUTERWEAR",
    "FOOTWEAR",
    "BAGS",
    "ACCESSORIES",
    "TOPS",
    "BOTTOMS",
    "DRESSES",
)
SIZELESS_GROUPS: frozenset[str] = frozenset({"BAGS", "ACCESSORIES"})


@dataclass(frozen=True)
class FillResult:
    products: list[ShopProduct]
    #: Ступень, давшая вещь: `saved` | `taste` | `fresh` | `sizeless`; пусто — `None`.
    level: str | None
    #: Почему пусто: `stock` (нет ничего в наличии в нужных группах) | `size` (есть, но не
    #: в её размере) | `avoid` (есть, но всё под её «не хочу»); `None`, если вещь нашлась.
    reason: str | None


def palette_rank(families: list[str]) -> ColumnElement[Any]:
    """2 — цвет из первых трёх семей палитры, 1 — из остальных, 0 — мимо или неизвестен (как
    `outfit_service.item_style_score` у её вещей)."""
    color = shop_features.effective_color_sql()
    return case(
        (color.in_(families[:3]), literal(2)),
        (color.in_(families), literal(1)),
        else_=literal(0),
    )


def _sign_rank(sign: zodiac.Profile) -> ColumnElement[Any]:
    """1 — основной цвет в фирменных цветах знака (база знака не считается, как `in_palette`)."""
    return case(
        (shop_features.effective_color_sql().in_(sorted(sign.colors)), literal(1)),
        else_=literal(0),
    )


def _user_size(user: User, group: str) -> ItemSize | None:
    raw = {
        "TOPS": user.size_top,
        "DRESSES": user.size_top,
        "OUTERWEAR": user.size_top,
        "BOTTOMS": user.size_bottom,
        "FOOTWEAR": user.size_shoe,
    }.get(group)
    if not raw or raw == "unknown":
        return None
    try:
        return ItemSize(raw)
    except ValueError:
        return None


def _in_size(size: ItemSize) -> ColumnElement[bool]:
    """Есть SKU её размера в наличии (остаток неизвестен — считаем, что есть)."""
    return exists().where(
        ShopSku.product_id == ShopProduct.id,
        ShopSku.size == size,
        (ShopSku.stock.is_(None)) | (ShopSku.stock > 0),
    )


#: Платье заменяет верх и низ: к образу с платьем не предлагаем футболку или брюки, к верху или
#: низу — платье (владелец 19.10: футболка «к образу» с платьем и пуховиком).
_REPLACES: dict[str, tuple[str, ...]] = {
    "DRESSES": ("TOPS", "BOTTOMS"),
    "TOPS": ("DRESSES",),
    "BOTTOMS": ("DRESSES",),
}


def _groups_for(look_groups: Iterable[str], missing_slot: LookSlot | None) -> list[str]:
    if missing_slot is not None:
        return [SLOT_GROUP[missing_slot]]
    taken = set(look_groups)
    blocked = {g for t in taken for g in _REPLACES.get(t, ())}
    return [g for g in COMPLEMENT_ORDER if g not in taken and g not in blocked]


async def fill(
    session: AsyncSession,
    user: User,
    look_groups: Iterable[str],
    *,
    missing_slot: LookSlot | None = None,
    limit: int = 1,
    exclude_ids: Iterable[int] = (),
    now: datetime | None = None,
    packshot_only: bool = False,
    style: Mapping[str, Any] | None = None,
    sign: zodiac.Profile | None = None,
    sign_first: bool = False,
    levels: tuple[str, ...] = ("saved", "taste", "fresh"),
    categories: Iterable[str] = (),
) -> FillResult:
    """Вещи магазина к образу: под пустой слот (`missing_slot`) или «к образу» (`None`).

    `packshot_only` (2.0: вход, вещь в образе дня, рост Шкафа) — только товары с готовым пэкшотом,
    отбором в SQL: пэкшот есть у малой доли каталога, и отбор после `limit` почти всегда пуст.
    `style` — лупа профиля (`style_service.lens_for`), `sign` — знак; оба `None` — прежний
    запрос. `levels` — ступени по порядку: герой карты знака идёт без «сохранённого» (там свой
    порядок, без знака, и первая непустая ступень заслоняла бы каталог — гейт tester 21.10, M-3).
    `categories` — только эти атомарные категории внутри группы (мостик мудборда v4, шаг 3.1:
    юбки ≠ брюки, туфли ≠ босоножки); пусто — вся группа."""
    now = now or datetime.now(UTC)
    groups = _groups_for(look_groups, missing_slot)
    if not groups:
        return FillResult([], None, "stock")
    excluded = list(set(exclude_ids)) or [0]
    cats = sorted(set(categories))
    skipped = select(ShopSwipeLeft.product_id).where(
        ShopSwipeLeft.user_id == user.id, ShopSwipeLeft.until > func.now()
    )
    taste = shop_service._taste_subquery(user.id, get_settings(), now)
    avoid = style_feed.avoid_sql((style or {}).get("avoid") or ())
    families = [str(f) for f in (style or {}).get("families") or ()]
    # Совпадение с профилем целиком (палитра, силуэты, стили — `style_feed.match_sql`): у лупы до
    # «Собрать» в ней только явные цвета, и порядок сводится к палитре.
    first_key = style_feed.match_sql(style) if style else None
    # Знак слабее профиля; `sign_first` — карта знака: там знак и есть вопрос.
    late_key = _sign_rank(sign) if sign is not None and (sign_first or not families) else None
    needs_features = avoid is not None or first_key is not None or late_key is not None

    def base(group: str, *, sized: bool, avoiding: bool) -> list[ColumnElement[bool]]:
        where: list[ColumnElement[bool]] = [
            Category.group_key == group,
            *shop_service._visible_where("main"),
            ShopProduct.id.not_in(skipped),
            ShopProduct.id.not_in(excluded),
        ]
        if packshot_only:
            where.append(shop_frames.has_packshot_sql())
        if cats:
            where.append(ShopProduct.category_key.in_(cats))
        size = _user_size(user, group)
        if sized and size is not None:
            where.append(_in_size(size))
        if avoiding and avoid is not None:
            where.append(~avoid)
        return where

    async def pick(
        level: str, *, sized: bool, only: Iterable[str], avoiding: bool = True
    ) -> list[ShopProduct]:
        out: list[ShopProduct] = []
        for group in only:
            q = (
                select(ShopProduct)
                .join(ShopStore, ShopStore.id == ShopProduct.store_id)
                .join(Category, Category.key == ShopProduct.category_key)
            )
            if needs_features:
                q = q.outerjoin(
                    ShopProductFeatures, ShopProductFeatures.product_id == ShopProduct.id
                )
            q = q.where(*base(group, sized=sized, avoiding=avoiding))
            order: list[ColumnElement[Any]] = []
            if level == "saved":
                q = q.join(ShopFavorite, ShopFavorite.product_id == ShopProduct.id).where(
                    ShopFavorite.user_id == user.id
                )
                order = [ShopFavorite.created_at.desc()]
            elif level == "taste":
                q = q.outerjoin(taste, taste.c.category_key == ShopProduct.category_key)
                order = [func.coalesce(taste.c.t, 0.0).desc(), ShopProduct.first_seen_at.desc()]
            else:
                order = [ShopProduct.first_seen_at.desc(), ShopProduct.id.desc()]
            if level != "saved":
                # Сохранённое она выбрала сама — его порядок не трогаем.
                if first_key is not None:
                    order.insert(0, first_key.desc())
                if late_key is not None:
                    at = 0 if sign_first or level != "taste" else 1
                    order.insert(at, late_key.desc())
            q = q.order_by(*order)
            out.extend((await session.scalars(q.limit(limit - len(out)))).all())
            if len(out) >= limit:
                break
        return out

    for level in levels:
        found = await pick(level, sized=True, only=groups)
        if found:
            return FillResult(found[:limit], level, None)
    # Только из групп, которых в образе нет: вторая сумка к образу с сумкой — не добор
    # (tester MINOR-4). `groups` уже без занятых.
    sizeless = [g for g in groups if g in SIZELESS_GROUPS]
    found = await pick("fresh", sized=False, only=sizeless)
    if found:
        return FillResult(found[:limit], "sizeless", None)
    # Пусто: отличаем «нет в её размере» от «нет вообще» — разные починки (мерки vs каталог), и
    # «всё под её "не хочу"» — это не дыра каталога.
    if await pick("fresh", sized=False, only=groups):
        return FillResult([], None, "size")
    if avoid is not None and await pick("fresh", sized=False, only=groups, avoiding=False):
        return FillResult([], None, "avoid")
    return FillResult([], None, "stock")
