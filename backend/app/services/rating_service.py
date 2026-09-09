"""rating_service — reliability score shown to a giver at the accept-gate (D-13 + D-22).

    rating = clamp(base_ratio − rating_penalty, 1.0, 5.0)

base_ratio = 5.0 × completed / denominator, where `denominator` = deals that ever reached
AGREED (`accepted_at IS NOT NULL`) involving the user as giver OR receiver, МИНУС отменённые
до встречи не по его вине (см. `excused` ниже — правило владельца 2026-08-03), и `completed`
= those that reached COMPLETED. Floor 4.0 while the denominator is < 3 (cold-start, no
stigma). `rating_penalty` is the running sum of D-22 discrete penalties (fraud −1.0, cancel
−0.05 у получательницы, 0 у отдающей после амендмента D-81), kept on the user so a
completion-driven recompute never erases a past penalty.

Почему знаменатель вообще пришлось трогать: дискретный штраф за отмену — это 0.1, а вот
попадание в знаменатель без попадания в completed стоит куда дороже и НАВСЕГДА. У женщины с
7 отданными вещами и 3 сорвавшимися сделками выходило 5.0 × 7/10 − 0.2 = 3.30, то есть она
читалась троечницей за то, что живая жизнь пару раз не сложилась. Снятие одного лишь штрафа
дало бы 3.50 — косметика; 94% ущерба сидело в дроби.

Atomicity (BA start-gate, Sprint 5): `recompute` is ONE `UPDATE users SET rating=(subquery)`
statement. The users-row write-lock serializes two concurrent deals that both touch the same
participant, and READ COMMITTED makes the later UPDATE re-snapshot the now-committed deal
counts — so no second advisory-lock is needed for the counterparty's rating.
"""

from __future__ import annotations

from sqlalchemy import and_, case, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.deal import Deal
from app.models.enums import DealCancelReason, DealStatus, PostDisputeOutcome
from app.models.user import User

_FLOOR_DEALS = 3  # < this many AGREED-reaching deals → neutral 4.0 (D-13)


def _rating_value(user_id: int) -> object:
    """SQL expression: clamp(base_ratio − rating_penalty, 1.0, 5.0) for `user_id`.

    Built from scalar subqueries only (no bare `users` column in the SET), so the UPDATE
    renders without a FROM clause — no implicit self-join / cartesian product. Each subquery
    filters by the literal user_id, so they're 1-row and uncorrelated."""
    involved = or_(Deal.giver_id == user_id, Deal.receiver_id == user_id)
    # Сделка НЕ идёт в знаменатель этого пользователя, если она умерла отменой до всякого
    # физического действия И вины пользователя в этом нет. Два случая (owner 2026-08-03):
    #   • отменил КОНТРАГЕНТ — чужой поступок никогда не должен портить твою статистику; раньше
    #     сорванная сделка засчитывалась ОБЕИМ сторонам, и объяснить это человеку было нечем;
    #   • отменил ты сам, но в пределах квоты честных отмен (rating_exempt заморожен на момент
    #     отмены, см. deal_service._cancel_is_exempt).
    # Молчание (cancelled_by IS NULL — таймауты, старые T5-строки) не амнистируется никому:
    # пропасть должно быть
    # дороже, чем честно нажать «Отменить», иначе продукт платит тому, кто ведёт себя хуже.
    # После «Я отдала» и после спора сделка считается всегда — там уже было действие в реальности.
    excused = and_(
        Deal.status == DealStatus.CANCELLED,
        Deal.disputed_at.is_(None),
        or_(
            # D-103: вещь снял МОДЕРАТОР. Единственная ветка вне guard'а по `cancelled_by`, и это
            # намеренно. Инициатор здесь — не сторона сделки, поэтому `cancelled_by` остаётся
            # NULL (иначе такая отмена ела бы чью-то квоту честных отмен), а общий guard читает
            # NULL как «молчание» и штрафует ОБЕИХ — хозяйку и получательницу — за поступок
            # администрации. Безусловна и после «Я отдала» по той же причине, что ветка
            # OWNER_WITHDREW ниже: решения в этой сделке не принимал никто из двоих.
            Deal.cancel_reason == DealCancelReason.MODERATOR_TAKEDOWN,
            and_(
                Deal.cancelled_by.is_not(None),
                or_(
                    # Обычная отмена — до «Я отдала»: после физического действия считается всем.
                    and_(
                        Deal.giver_confirmed_at.is_(None),
                        or_(Deal.cancelled_by != user_id, Deal.rating_exempt.is_(True)),
                    ),
                    # Хозяйка сняла вещь (D-23): вторая сторона не при чём НИКОГДА, в том числе
                    # после «Я отдала» — она в этой сделке вообще ничего не решала. Без отдельной
                    # ветки её топил бы общий guard по giver_confirmed_at, и получалось бы прямое
                    # противоречие уже записанному в D-23 принципу «RELEASE без штрафа — вины
                    # получателя нет».
                    and_(
                        Deal.cancel_reason == DealCancelReason.OWNER_WITHDREW,
                        Deal.cancelled_by != user_id,
                    ),
                ),
            ),
        ),
    )
    denom = (
        select(func.count())
        .where(involved, Deal.accepted_at.is_not(None), ~excused)
        .scalar_subquery()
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


async def apply_penalty(
    session: AsyncSession, *, user_id: int, amount: float, recompute_now: bool = True
) -> None:
    """Accrue a D-22 discrete penalty, then recompute (penalty persists across completions).

    `recompute_now=False` — только начислить, пересчёт оставить вызывающему. Нужно там, где
    следом всё равно идёт `_recompute_ratings` по ОБЕИМ сторонам: пересчёт внутри взял бы строку
    users до того, как вызывающий возьмёт обе в отсортированном порядке, и порядок блокировок
    перестал бы быть детерминированным (ровно тот дедлок, ради которого _recompute_ratings и
    сортирует id)."""
    await session.execute(
        update(User).where(User.id == user_id).values(rating_penalty=User.rating_penalty + amount)
    )
    if recompute_now:
        await recompute(session, user_id=user_id)
