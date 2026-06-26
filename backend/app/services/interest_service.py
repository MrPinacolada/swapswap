"""interest_service — right/left swipe + cancel. Right-swipe «беру» holds points;
cancel releases them. Every points mutation rides the points_service atomic pattern
(advisory-lock + recompute-in-lock + idempotency), in the SAME transaction as the
Interest row, so the ledger and the state machine can never drift.

Concurrency model:
  - `pg_advisory_xact_lock(user_id)` at the top serializes a user's own mutations, so a
    double-tap on the same item becomes a clean 409 (the second call sees the first's
    committed ACTIVE interest) rather than racing.
  - The partial unique index `uq_interest_active_chosen` is the DB backstop for that race.
  - The HOLD's idempotency_key is keyed by the freshly-created interest id (not user+item),
    so re-interest after CANCELLED/REJECTED holds points again instead of being swallowed
    by ON CONFLICT DO NOTHING.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.errors import AppError
from app.models.enums import InterestStatus, ItemStatus, PointsTxType
from app.models.interest import Interest
from app.models.item import Item
from app.models.swipe_left import SwipeLeft
from app.services.points_service import apply_ledger_entry, atomic, get_balance_detail


@dataclass(frozen=True)
class InterestView:
    """Snapshot captured inside the transaction (attributes expire after commit)."""

    id: int
    item_id: int
    owner_id: int  # item owner — recipient of the interest:created WS event
    status: InterestStatus
    price_points: int
    created_at: datetime
    available: int
    held: int
    active_count: int  # ACTIVE interests on the item now («N человек хотят твою вещь»)


async def _active_count(session: AsyncSession, item_id: int) -> int:
    n = await session.scalar(
        select(func.count())
        .select_from(Interest)
        .where(Interest.item_id == item_id, Interest.status == InterestStatus.ACTIVE)
    )
    return int(n or 0)


async def _lock_user(session: AsyncSession, user_id: int) -> None:
    await session.execute(select(func.pg_advisory_xact_lock(user_id)))


async def swipe_right(
    sm: async_sessionmaker[AsyncSession], *, user_id: int, item_id: int
) -> InterestView:
    """Right-swipe «беру»: create an ACTIVE Interest and HOLD its price, atomically."""
    async with atomic(sm) as session:
        await _lock_user(session, user_id)

        item = await session.get(Item, item_id, with_for_update=True)
        if item is None:
            raise AppError("not_found", "Вещь не найдена.", 404)
        if item.status != ItemStatus.ACTIVE or item.price_points is None:
            raise AppError("item_not_available", "Вещь больше недоступна.", 422)
        if item.owner_id == user_id:
            raise AppError("self_swipe", "Нельзя откликнуться на свою вещь.", 422)

        skipped = await session.scalar(
            select(SwipeLeft.id).where(
                SwipeLeft.user_id == user_id, SwipeLeft.item_id == item_id
            )
        )
        if skipped is not None:
            raise AppError("already_skipped", "Ты уже пропустил эту вещь.", 422)

        live = await session.scalar(
            select(Interest.id).where(
                Interest.item_id == item_id,
                Interest.user_id == user_id,
                Interest.status.in_([InterestStatus.ACTIVE, InterestStatus.CHOSEN]),
            )
        )
        if live is not None:
            raise AppError("already_interested", "Ты уже откликнулся на эту вещь.", 409)

        interest = Interest(item_id=item_id, user_id=user_id, status=InterestStatus.ACTIVE)
        session.add(interest)
        await session.flush()  # assigns interest.id; partial-unique backstop for the race

        # HOLD raises InsufficientPoints (422) → whole txn rolls back, interest undone.
        await apply_ledger_entry(
            session,
            user_id=user_id,
            tx_type=PointsTxType.HOLD,
            amount=-item.price_points,
            idempotency_key=f"hold:interest:{interest.id}",
            related_item_id=item_id,
            related_interest_id=interest.id,
        )

        await session.refresh(interest)
        available, held = await get_balance_detail(session, user_id)
        return InterestView(
            id=interest.id,
            item_id=item_id,
            owner_id=item.owner_id,
            status=interest.status,
            price_points=item.price_points,
            created_at=interest.created_at,
            available=available,
            held=held,
            active_count=await _active_count(session, item_id),
        )


async def swipe_left(
    sm: async_sessionmaker[AsyncSession], *, user_id: int, item_id: int
) -> None:
    """Left-swipe «мимо»: permanent skip. Idempotent (unique user+item)."""
    async with sm() as session, session.begin():
        exists = await session.scalar(select(Item.id).where(Item.id == item_id))
        if exists is None:
            raise AppError("not_found", "Вещь не найдена.", 404)
        await session.execute(
            pg_insert(SwipeLeft)
            .values(user_id=user_id, item_id=item_id)
            .on_conflict_do_nothing(constraint="uq_swipe_left_user_item")
        )


async def cancel_interest(
    sm: async_sessionmaker[AsyncSession], *, user_id: int, interest_id: int
) -> InterestView:
    """Withdraw an ACTIVE interest: RELEASE the hold + Interest→CANCELLED, atomically."""
    async with atomic(sm) as session:
        await _lock_user(session, user_id)

        interest = await session.get(Interest, interest_id, with_for_update=True)
        # 404 (not 403) on someone else's interest — don't confirm it exists (IDOR-safe).
        if interest is None or interest.user_id != user_id:
            raise AppError("not_found", "Отклик не найден.", 404)
        if interest.status != InterestStatus.ACTIVE:
            raise AppError(
                "interest_not_cancellable", "Отозвать можно только активный отклик.", 422
            )

        item = await session.get(Item, interest.item_id)
        price = item.price_points if item and item.price_points is not None else 0

        await apply_ledger_entry(
            session,
            user_id=user_id,
            tx_type=PointsTxType.RELEASE,
            amount=price,
            idempotency_key=f"release:interest:{interest.id}",
            related_item_id=interest.item_id,
            related_interest_id=interest.id,
        )
        interest.status = InterestStatus.CANCELLED
        await session.flush()

        available, held = await get_balance_detail(session, user_id)
        return InterestView(
            id=interest.id,
            item_id=interest.item_id,
            owner_id=item.owner_id if item else 0,
            status=interest.status,
            price_points=price,
            created_at=interest.created_at,
            available=available,
            held=held,
            active_count=await _active_count(session, interest.item_id),
        )
