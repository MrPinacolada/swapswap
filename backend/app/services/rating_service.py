"""rating_service — reliability score shown to a giver at the accept-gate (D-13 + D-22).

    rating = clamp(base_ratio − rating_penalty, 1.0, 5.0)

base_ratio = 5.0 × completed / denominator, where `denominator` = deals that ever reached
AGREED (`accepted_at IS NOT NULL`) involving the user as giver OR receiver, and `completed`
= those that reached COMPLETED. Floor 4.0 while the denominator is < 3 (cold-start, no
stigma). `rating_penalty` is the running sum of D-22 discrete penalties (fraud −1.0, cancel
−0.1/−0.05), kept on the user so a completion-driven recompute never erases a past penalty.

Atomicity (BA start-gate, Sprint 5): `recompute` is ONE `UPDATE users SET rating=(subquery)`
statement. The users-row write-lock serializes two concurrent deals that both touch the same
participant, and READ COMMITTED makes the later UPDATE re-snapshot the now-committed deal
counts — so no second advisory-lock is needed for the counterparty's rating.
"""

from __future__ import annotations

from sqlalchemy import case, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.deal import Deal
from app.models.enums import DealStatus, PostDisputeOutcome
from app.models.user import User

_FLOOR_DEALS = 3  # < this many AGREED-reaching deals → neutral 4.0 (D-13)


def _rating_value(user_id: int) -> object:
    """SQL expression: clamp(base_ratio − rating_penalty, 1.0, 5.0) for `user_id`.

    Built from scalar subqueries only (no bare `users` column in the SET), so the UPDATE
    renders without a FROM clause — no implicit self-join / cartesian product. Each subquery
    filters by the literal user_id, so they're 1-row and uncorrelated."""
    involved = or_(Deal.giver_id == user_id, Deal.receiver_id == user_id)
    denom = (
        select(func.count()).where(involved, Deal.accepted_at.is_not(None)).scalar_subquery()
    )
    completed = (
        select(func.count())
        .where(
            involved,
            Deal.status == DealStatus.COMPLETED,
            # D-59: подтверждённый пост-спором обман не засчитывается как успешная сделка
            # (иначе фрод продолжал бы кормить рейтинг обманщика). Остаётся в знаменателе.
            Deal.post_dispute_outcome.is_distinct_from(PostDisputeOutcome.FRAUD_CONFIRMED),
        )
        .scalar_subquery()
    )
    penalty = select(User.rating_penalty).where(User.id == user_id).scalar_subquery()
    base = case((denom < _FLOOR_DEALS, 4.0), else_=5.0 * completed / func.nullif(denom, 0))
    return func.greatest(1.0, func.least(5.0, base - penalty))


async def recompute(session: AsyncSession, *, user_id: int) -> None:
    """Recompute and store `user_id`'s rating from current deal counts + accrued penalty.
    Must run inside the caller's transaction (commits atomically with the status change)."""
    await session.execute(
        update(User).where(User.id == user_id).values(rating=_rating_value(user_id))
    )


async def count_completed_deals(session: AsyncSession, *, user_id: int) -> int:
    """B-04: number of COMPLETED deals the user took part in (giver or receiver) — the «N сделок»
    shown next to their rating on the profile. Distinct from the rating denominator (which counts
    AGREED-reaching deals)."""
    n = await session.scalar(
        select(func.count()).where(
            or_(Deal.giver_id == user_id, Deal.receiver_id == user_id),
            Deal.status == DealStatus.COMPLETED,
            # D-59: фрод не считается «N сделок» в trust-профиле.
            Deal.post_dispute_outcome.is_distinct_from(PostDisputeOutcome.FRAUD_CONFIRMED),
        )
    )
    return n or 0


async def apply_penalty(session: AsyncSession, *, user_id: int, amount: float) -> None:
    """Accrue a D-22 discrete penalty, then recompute (penalty persists across completions)."""
    await session.execute(
        update(User).where(User.id == user_id).values(rating_penalty=User.rating_penalty + amount)
    )
    await recompute(session, user_id=user_id)
