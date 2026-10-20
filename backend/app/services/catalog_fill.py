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

Палитра стиль-профиля встанет между первой и второй ступенью в волне 3 (до неё палитры нет).
Смахнутое влево не попадает никогда; `exclude_ids` — антиповтор вчерашнего.
Кирпичи — те же, что у карточки образа в колоде Shop (`shop_look_card`).
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import ColumnElement, exists, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.models.category import Category
from app.models.enums import ItemSize, LookSlot
from app.models.shop import ShopFavorite, ShopProduct, ShopSku, ShopStore, ShopSwipeLeft
from app.models.user import User
from app.services import shop_frames, shop_service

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
    #: в её размере); `None`, если вещь нашлась.
    reason: str | None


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
) -> FillResult:
    """Вещи магазина к образу: под пустой слот (`missing_slot`) или «к образу» (`None`).

    `packshot_only` (2.0: вход, вещь в образе дня, рост Шкафа) — только товары с готовым пэкшотом,
    отбором в SQL: пэкшот есть у малой доли каталога, и отбор после `limit` почти всегда пуст."""
    now = now or datetime.now(UTC)
    groups = _groups_for(look_groups, missing_slot)
    if not groups:
        return FillResult([], None, "stock")
    excluded = list(set(exclude_ids)) or [0]
    skipped = select(ShopSwipeLeft.product_id).where(
        ShopSwipeLeft.user_id == user.id, ShopSwipeLeft.until > func.now()
    )
    taste = shop_service._taste_subquery(user.id, get_settings(), now)

    def base(group: str, *, sized: bool) -> list[ColumnElement[bool]]:
        where: list[ColumnElement[bool]] = [
            Category.group_key == group,
            *shop_service._visible_where("main"),
            ShopProduct.id.not_in(skipped),
            ShopProduct.id.not_in(excluded),
        ]
        if packshot_only:
            where.append(shop_frames.has_packshot_sql())
        size = _user_size(user, group)
        if sized and size is not None:
            where.append(_in_size(size))
        return where

    async def pick(level: str, *, sized: bool, only: Iterable[str]) -> list[ShopProduct]:
        out: list[ShopProduct] = []
        for group in only:
            q = (
                select(ShopProduct)
                .join(ShopStore, ShopStore.id == ShopProduct.store_id)
                .join(Category, Category.key == ShopProduct.category_key)
                .where(*base(group, sized=sized))
            )
            if level == "saved":
                q = q.join(ShopFavorite, ShopFavorite.product_id == ShopProduct.id).where(
                    ShopFavorite.user_id == user.id
                )
                q = q.order_by(ShopFavorite.created_at.desc())
            elif level == "taste":
                q = q.outerjoin(taste, taste.c.category_key == ShopProduct.category_key).order_by(
                    func.coalesce(taste.c.t, 0.0).desc(), ShopProduct.first_seen_at.desc()
                )
            else:
                q = q.order_by(ShopProduct.first_seen_at.desc(), ShopProduct.id.desc())
            out.extend((await session.scalars(q.limit(limit - len(out)))).all())
            if len(out) >= limit:
                break
        return out

    for level in ("saved", "taste", "fresh"):
        found = await pick(level, sized=True, only=groups)
        if found:
            return FillResult(found[:limit], level, None)
    # Только из групп, которых в образе нет: вторая сумка к образу с сумкой — не добор
    # (tester MINOR-4). `groups` уже без занятых.
    sizeless = [g for g in groups if g in SIZELESS_GROUPS]
    found = await pick("fresh", sized=False, only=sizeless)
    if found:
        return FillResult(found[:limit], "sizeless", None)
    # Пусто: отличаем «нет в её размере» от «нет вообще» — разные починки (мерки vs каталог).
    any_in_stock = await pick("fresh", sized=False, only=groups)
    return FillResult([], None, "size" if any_in_stock else "stock")
