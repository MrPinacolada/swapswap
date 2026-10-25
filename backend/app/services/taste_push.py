"""Пуши о вкусе (SWAP 2.0, волна 3, `14-wave3-spec.md` шаг 6): «подешевело то, что тебе подойдёт»
и «появилось под твой вкус».

Решение владельца 20.10: это не реклама — отдельного согласия и пометки «Реклама» нет, erid — в
шторке перехода, как везде в Shop. Шлются тем же проходом и по тем же правилам, что пуши по
сохранённому (`shop_saved_push`): согласие на передачу за рубеж и токен устройства, окно 9–11 по
её городу (здесь — только в будни), тихие часы, общий потолок «один в день, три в неделю» на все
пуши Shop. Сохранённое важнее: вкус идёт последним, и за проход — один пуш на человека.

Кому: вкус измерен — мудборд собран или в Shop не меньше 9 сердец.

Отбор товара (6.2): под профиль (палитра, силуэты, стили — `style_feed.match_sql`; без мудборда —
вкус по атомику), её «не хочу» и смахнутое — никогда; её размер (у безразмерных групп — любой), в
наличии, есть пэкшот; не сохранён (сохранённое — своим пушем), не показывался ей в ленте 14 дней,
не пушился раньше. Истории цены у несохранённого нет: «подешевело» — скидка магазина по фиду, и
текст не говорит «с тех пор как».
"""

from __future__ import annotations

import logging
from collections.abc import Mapping
from datetime import datetime, timedelta
from typing import Any, Final

from redis.asyncio import Redis
from sqlalchemy import ColumnElement, and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import get_settings
from app.core.flags import new_accent_open
from app.models.category import Category
from app.models.new_accent import ShopView, StyleProfile
from app.models.shop import ShopFavorite, ShopProduct, ShopStore, ShopSwipeLeft
from app.models.shop_interaction import ShopInteraction
from app.models.shop_product_features import ShopProductFeatures
from app.models.user import User
from app.services import (
    catalog_fill,
    push_service,
    shop_frames,
    shop_service,
    style_feed,
    style_service,
)

_log = logging.getLogger(__name__)

TASTE_DROP: Final = "shop:taste_drop"
TASTE_NEW: Final = "shop:taste_new"
#: «Подешевело»: скидка магазина не меньше 15 %.
DROP_SHARE: Final = 0.15
DROP_EVERY: Final = timedelta(days=7)
NEW_EVERY: Final = timedelta(days=14)
#: «Появилось»: не меньше трёх новых за 14 дней под профиль.
NEW_MIN: Final = 3
NEW_WINDOW: Final = timedelta(days=14)
SEEN_WINDOW: Final = timedelta(days=14)
#: Вкус измерен: девятое сердце — та же ступень, что вторая просьба о пушах.
HEARTS_MIN: Final = 9
#: «Под профиль»: совпадение с мудбордом не ниже этого (среднее по известным признакам).
MATCH_MIN: Final = 0.5
MEMORY_SEC: Final = 120 * 86_400


def _drop_at_key(uid: int) -> str:
    return f"shop:savedpush:taste_drop_at:{uid}"


def _new_at_key(uid: int) -> str:
    return f"shop:savedpush:taste_new_at:{uid}"


def _pushed_key(uid: int) -> str:
    return f"shop:savedpush:taste_pushed:{uid}"


async def forget(redis: Redis, uid: int) -> None:
    """Удаление аккаунта (волна 7, 1.5, security L1): метки пушей о вкусе — сразу."""
    await redis.delete(_drop_at_key(uid), _new_at_key(uid), _pushed_key(uid))


async def measured(session: AsyncSession, user_id: int) -> bool:
    """Мудборд собран или не меньше 9 сердец в Shop."""
    built = await session.scalar(
        select(StyleProfile.completed_at).where(StyleProfile.user_id == user_id)
    )
    if built is not None:
        return True
    hearts = await session.scalar(
        select(func.count()).select_from(ShopFavorite).where(ShopFavorite.user_id == user_id)
    )
    return int(hearts or 0) >= HEARTS_MIN


def _size_ok(user: User) -> ColumnElement[bool]:
    """Её размер: у групп с размером — SKU её размера в наличии; группа, размера которой мы не
    знаем, не предлагается вовсе (обязательность размера, 6.4). Безразмерные — любые."""
    parts: list[ColumnElement[bool]] = [
        Category.group_key.in_(sorted(catalog_fill.SIZELESS_GROUPS))
    ]
    for group in ("TOPS", "BOTTOMS", "DRESSES", "OUTERWEAR", "FOOTWEAR"):
        size = catalog_fill._user_size(user, group)
        if size is not None:
            parts.append(and_(Category.group_key == group, catalog_fill._in_size(size)))
    return or_(*parts)


def _pool(user: User, lens: Mapping[str, Any] | None, now: datetime, pushed: list[int]) -> Any:
    """Общий отбор обоих пушей и выражение «под профиль» (или вкус по атомику без мудборда)."""
    uid = user.id
    skipped = select(ShopSwipeLeft.product_id).where(
        ShopSwipeLeft.user_id == uid, ShopSwipeLeft.until > func.now()
    )
    saved = select(ShopFavorite.product_id).where(ShopFavorite.user_id == uid)
    since = now - SEEN_WINDOW
    viewed = select(ShopView.product_id).where(ShopView.user_id == uid, ShopView.created_at > since)
    decided = select(ShopInteraction.product_id).where(
        ShopInteraction.user_id == uid,
        ShopInteraction.created_at > since,
        ShopInteraction.product_id.is_not(None),
    )
    where: list[ColumnElement[bool]] = [
        *shop_service._visible_where("main"),
        shop_frames.has_packshot_sql(),
        ShopProduct.id.not_in(skipped),
        ShopProduct.id.not_in(saved),
        ShopProduct.id.not_in(viewed),
        ShopProduct.id.not_in(decided),
        ShopProduct.id.not_in(pushed or [0]),
        _size_ok(user),
    ]
    avoid = style_feed.avoid_sql((lens or {}).get("avoid") or ())
    if avoid is not None:
        where.append(~avoid)
    q = (
        select(ShopProduct.id)
        .join(ShopStore, ShopStore.id == ShopProduct.store_id)
        .join(Category, Category.key == ShopProduct.category_key)
        .outerjoin(ShopProductFeatures, ShopProductFeatures.product_id == ShopProduct.id)
    )
    match = style_feed.match_sql(lens) if lens else None
    if match is not None:
        where.append(match >= MATCH_MIN)
        score: ColumnElement[Any] = match
    else:
        taste = shop_service._taste_subquery(uid, get_settings(), now)
        q = q.outerjoin(taste, taste.c.category_key == ShopProduct.category_key)
        where.append(func.coalesce(taste.c.t, 0.0) > 0)
        score = func.coalesce(taste.c.t, 0.0)
    return q.where(*where), score


async def pick_drop(
    session: AsyncSession,
    user: User,
    lens: Mapping[str, Any] | None,
    pushed: list[int],
    now: datetime,
) -> int | None:
    q, score = _pool(user, lens, now, pushed)
    q = q.where(
        ShopProduct.old_price.is_not(None),
        ShopProduct.price <= ShopProduct.old_price * (1 - DROP_SHARE),
    ).order_by(score.desc(), ShopProduct.first_seen_at.desc(), ShopProduct.id.desc())
    got: int | None = await session.scalar(q.limit(1))
    return got


async def count_new(
    session: AsyncSession,
    user: User,
    lens: Mapping[str, Any] | None,
    pushed: list[int],
    now: datetime,
) -> int:
    q, _score = _pool(user, lens, now, pushed)
    q = q.where(ShopProduct.first_seen_at > now - NEW_WINDOW).limit(NEW_MIN)
    return len((await session.scalars(q)).all())


async def try_send(
    sm: async_sessionmaker[AsyncSession],
    redis: Redis,
    *,
    uid: int,
    day: str,
    now: datetime,
    stats: dict[str, Any],
) -> bool:
    """Один пуш о вкусе или ничего. Вызывающий (`shop_saved_push.run`) уже проверил окно, день и
    неделю; здесь — будни, флаг, «вкус измерен» и свои паузы (неделя / две недели)."""
    s = get_settings()
    if not s.taste_push_enabled:
        return False
    drop_due = not await redis.exists(_drop_at_key(uid))
    new_due = not await redis.exists(_new_at_key(uid))
    if not drop_due and not new_due:
        return False
    pushed = [int(m) for m in await redis.smembers(_pushed_key(uid)) or ()]  # type: ignore[misc]
    async with sm() as session:
        user = await session.get(User, uid)
        # Пуши о вкусе — часть 2.0 (tester 21.10, H-1): людям 1.x «в твоём стиле» без стиля не шлём.
        if user is None or not new_accent_open(s, user_id=uid, phone=user.phone):
            return False
        if not await measured(session, uid):
            return False
        lens = await style_service.lens_for(session, redis, uid)
        drop = await pick_drop(session, user, lens, pushed, now) if drop_due else None
        fresh = (
            0
            if drop is not None or not new_due
            else await count_new(session, user, lens, pushed, now)
        )
    if drop is not None:
        res = await push_service.notify(
            sm,
            user_ids=[uid],
            event_type=TASTE_DROP,
            entity_id=drop,
            dedup=day,
            window_checked=True,
        )
        if res.sent > 0:
            await redis.set(_drop_at_key(uid), "1", ex=int(DROP_EVERY.total_seconds()))
            await redis.sadd(_pushed_key(uid), str(drop))  # type: ignore[misc]
            await redis.expire(_pushed_key(uid), MEMORY_SEC)
            stats["taste_drop"] = stats.get("taste_drop", 0) + 1
            return True
        return False
    if fresh >= NEW_MIN:
        res = await push_service.notify(
            sm, user_ids=[uid], event_type=TASTE_NEW, entity_id=0, dedup=day, window_checked=True
        )
        if res.sent > 0:
            await redis.set(_new_at_key(uid), "1", ex=int(NEW_EVERY.total_seconds()))
            stats["taste_new"] = stats.get("taste_new", 0) + 1
            return True
    return False
