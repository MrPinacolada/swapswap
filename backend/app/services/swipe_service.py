"""swipe_service — the left-swipe «мимо» (permanent skip) + recovery (D-31). Right-swipe is
now a zero-cost Favorite (D-18, see favorite_service); skip stays a separate, points-free
signal that drives feed exclusion. Recovery («Пропущенные») un-skips a recent left-swipe so
the item reappears in the feed — zero-cost, no balance check (D-18)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from sqlalchemy import Row, func, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError
from app.models.category import Category
from app.models.enums import ItemStatus
from app.models.item import Item
from app.models.swipe_left import SwipeLeft
from app.services import account_service, analytics


def explore_shown_key(user_id: int) -> str:
    """QS-H2 (B-65): per-user Valkey-set page-1 explore-карт, уже показанных за сессию (feed
    исключает их из каждого запроса, TTL ~1ч). Живёт здесь как ОБЩАЯ точка: пишет её feed
    (api/items), а reclaim (bug #4) обязан делать SREM — иначе возвращённая из «Пропущенного»
    вещь, попавшая в деку explore-картой, оставалась исключённой из ленты до конца TTL."""
    return f"feed:shown_explore:{user_id}"


async def skip(session: AsyncSession, *, user_id: int, item_id: int) -> tuple[Item, bool]:
    """Left-swipe «мимо»: permanent skip. Idempotent (unique user+item). Returns (item, был ли
    РЕАЛЬНЫЙ insert) — сигнальному слою (feed-signals §4.3) нужны снимок вещи и факт нового
    решения (идемпотентный повтор строку interactions не плодит)."""
    item = await session.get(Item, item_id)
    if item is None:
        raise AppError("not_found", "Вещь не найдена.", 404)
    # Count only a REAL insert (None = idempotent re-skip) → left_count feeds the score.
    inserted = await session.scalar(
        pg_insert(SwipeLeft)
        .values(user_id=user_id, item_id=item_id)
        .on_conflict_do_nothing(constraint="uq_swipe_left_user_item")
        .returning(SwipeLeft.id)
    )
    if inserted is not None:
        await session.execute(
            update(Item).where(Item.id == item_id).values(left_count=Item.left_count + 1)
        )
        # D-183: серверное смахивание — история «мимо» в потоке аналитики. Таблица `swipe_lefts`
        # живёт несколько дней (на проде 3, её роль — исключение из ленты и счётчик в скоре), а
        # отчёты за 7 и 30 дней считали по ней и тихо видели только хвост. Только реальная
        # вставка, как у `swipe_right`: идемпотентный повтор не инфлирует счёт.
        analytics.emit(session, "swipe_left", item_id=item_id, actor=user_id)
    return item, inserted is not None


async def list_missed(
    session: AsyncSession, *, user_id: int, within_hours: int, limit: int
) -> list[Row[tuple[Item, str, datetime]]]:
    """Recent left-swipes (within the recovery window) on still-ACTIVE items, newest first.

    B-85 (гейт-прогон 2026-08-30): фильтр был ТОЛЬКО по статусу, и «Пропущенные» показывали вещи
    ушедших владельцев — третья читающая ручка с той же дырой, что лента и избранное. Вернуть
    такую карточку в ленту нельзя (лента её отфильтрует), забрать нельзя (`deal_service.request`
    отвечает 409), то есть единственный исход показа — тупик. `NOT EXISTS` по `users`, форма и
    мотив — см. `account_service.owner_deleted_clause`.
    """
    cutoff = datetime.now(UTC) - timedelta(hours=within_hours)
    stmt = (
        select(Item, Category.name, SwipeLeft.created_at)
        .join(Category, Category.id == Item.category_id)
        .join(SwipeLeft, SwipeLeft.item_id == Item.id)
        .where(
            SwipeLeft.user_id == user_id,
            SwipeLeft.created_at > cutoff,
            Item.status == ItemStatus.ACTIVE,
            ~account_service.owner_deleted_clause(Item.owner_id),
        )
        .order_by(SwipeLeft.created_at.desc())
        .limit(limit)
    )
    return list((await session.execute(stmt)).all())


async def reclaim(session: AsyncSession, *, user_id: int, item_id: int, within_hours: int) -> None:
    """Un-skip a recent left-swipe → the item reappears in the feed. 404 if no fresh skip,
    409 if the item is no longer ACTIVE. No points cost (D-18)."""
    cutoff = datetime.now(UTC) - timedelta(hours=within_hours)
    row = await session.scalar(
        select(SwipeLeft).where(
            SwipeLeft.user_id == user_id,
            SwipeLeft.item_id == item_id,
            SwipeLeft.created_at > cutoff,
        )
    )
    if row is None:
        raise AppError("missed_swipe_not_found", "Свежий пропуск для этой вещи не найден.", 404)
    item = await session.get(Item, item_id)
    if item is None or item.status != ItemStatus.ACTIVE:
        raise AppError("item_not_available", "Вещь уже недоступна.", 409)
    await session.delete(row)
    await session.execute(
        update(Item)
        .where(Item.id == item_id)
        .values(left_count=func.greatest(Item.left_count - 1, 0))
    )
