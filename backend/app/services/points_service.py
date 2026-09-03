"""points_service — the ONLY way balances change. Invariant #1: balance = SUM(ledger).

Every mutation runs inside `atomic()` (one DB transaction) and:
  1. takes pg_advisory_xact_lock(user_id) so concurrent same-user mutations serialize;
  2. recomputes balance = SUM(amount) AFTER the lock. We deliberately stay at READ
     COMMITTED (not SERIALIZABLE): each statement re-snapshots, so the post-lock SUM
     sees every committed prior mutation. A SERIALIZABLE snapshot freezes at the txn's
     first statement — i.e. before the advisory-lock wait returns — which would let a
     second mutation read a stale balance and overdraw. Advisory-lock + READ COMMITTED
     is the provably-correct pairing; `test_concurrent_hold_prevents_negative_balance`
     pins it.
  3. rejects overdraft (balance + amount < 0) — no bypass (QS-L11);
  4. appends the ledger row ON CONFLICT(idempotency_key) DO NOTHING (retry-safe).

Related-entity status changes (Deal, Item) MUST run in the SAME `atomic()` block so
they commit atomically with the ledger row.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.errors import AppError
from app.models.deal import Deal
from app.models.enums import DealStatus, PointsTxType
from app.models.item import Item
from app.models.points_transaction import PointsTransaction as PT

# QS-M13 (B-65): deal statuses in which a HOLD is still frozen (shown as «заморожено»). DISPUTED
# included — the receiver's points stay held until admin_resolve. REQUESTED has no HOLD yet (D-18).
_HELD_DEAL_STATUSES = (DealStatus.AGREED, DealStatus.GIVER_CONFIRMED, DealStatus.DISPUTED)


class InsufficientPoints(AppError):
    def __init__(self, needed: int, have: int, committed: int = 0, *, with_details: bool = True):
        # D-97 (BA-гейт): при перерасходе заявками `have` — ЭФФЕКТИВНЫЙ доступный (balance − Σ
        # REQUESTED), и хвост объясняет расхождение с цифрой профиля; при committed=0 формат
        # прежний (контракт «Нужно N, у тебя M» зафиксирован тестами и клиентским тостом).
        msg = (
            f"Нужно {needed} баллов, у тебя {have} свободно ({committed} в других заявках)."
            if committed > 0
            else f"Нужно {needed} баллов, у тебя {have}."
        )
        super().__init__(
            error="insufficient_points",
            message=msg,
            status_code=422,  # D-07: a balance-rule violation is a 422, not a generic 400
            # «Корешок» (2026-09-03): те же числа структурно — клиент рисует «не хватает N» по
            # ним, а не регуляркой по тексту тоста. `free` уже клампнут вызывающим (см. request).
            # ИНВАРИАНТ: `details` только там, где `have` — баланс ВЫЗЫВАЮЩЕГО (request-time,
            # deal_service.request). Ledger-level raise (apply_ledger_entry) поднимается для
            # user_id леджера, а вызывающий может быть другой стороной — см. `with_details`.
            details={"need": needed, "free": have, "committed": committed}
            if with_details
            else None,
        )


@dataclass(frozen=True)
class LedgerResult:
    balance: int
    applied: bool  # False = idempotent replay (row already existed), nothing changed


@asynccontextmanager
async def atomic(sm: async_sessionmaker[AsyncSession]) -> AsyncIterator[AsyncSession]:
    """Open one transaction for a balance mutation (+ its related-entity status change)."""
    async with sm() as session, session.begin():
        yield session


async def get_balance(session: AsyncSession, user_id: int) -> int:
    total = await session.scalar(
        select(func.coalesce(func.sum(PT.amount), 0)).where(PT.user_id == user_id)
    )
    return int(total or 0)


async def get_balance_detail(session: AsyncSession, user_id: int) -> tuple[int, int, int]:
    """Return (available, held, committed). `available` = Σ amount (already spendable — HOLDs are
    negative and not yet released). `held` = points frozen by a live Deal: a HOLD keyed to such a
    deal returns to the user on release. QS-M13 (B-65): DISPUTED belongs here — the receiver's HOLD
    stays frozen until admin_resolve (release or burn), so it must show as «заморожено», not vanish
    from the balance display. Mirrors _HELD_DEAL_STATUSES (AGREED/GIVER_CONFIRMED/DISPUTED).

    `committed` (D-97) — цены живых REQUESTED-заявок юзера: холда ещё нет, из `available` они НЕ
    вычтены, но request-гейт их резервирует (overcommit-гард). Отдаём клиенту, чтобы цифра
    профиля не противоречила отказу «занято в других заявках» (BA-гейт 2026-08-16).
    """
    available = await get_balance(session, user_id)
    held = await session.scalar(
        select(func.coalesce(func.sum(-PT.amount), 0))
        .join(Deal, Deal.id == PT.related_deal_id)
        .where(
            PT.user_id == user_id,
            PT.type == PointsTxType.HOLD,
            Deal.status.in_(_HELD_DEAL_STATUSES),
        )
    )
    committed = await get_committed(session, user_id)
    return available, int(held or 0), committed


async def get_committed(session: AsyncSession, user_id: int) -> int:
    """D-97: Σ price_points живых REQUESTED-заявок получателя. СТРОГО status==REQUESTED, не
    LIVE_DEAL_STATUSES: AGREED/GIVER_CONFIRMED/DISPUTED уже сидят в балансе реальным HOLD'ом —
    сумма по _LIVE дала бы двойной вычет (BA-гейт 2026-08-16)."""
    committed = await session.scalar(
        select(func.coalesce(func.sum(Item.price_points), 0))
        .select_from(Deal)
        .join(Item, Item.id == Deal.item_id)
        .where(Deal.receiver_id == user_id, Deal.status == DealStatus.REQUESTED)
    )
    return int(committed or 0)


async def apply_ledger_entry(
    session: AsyncSession,
    *,
    user_id: int,
    tx_type: PointsTxType,
    amount: int,
    idempotency_key: str,
    related_item_id: int | None = None,
    related_interest_id: int | None = None,
    related_deal_id: int | None = None,
    related_referral_id: int | None = None,
) -> LedgerResult:
    """Append one signed ledger entry atomically. Must be called inside `atomic()`."""
    # 1. serialize same-user mutations for the rest of this transaction
    await session.execute(select(func.pg_advisory_xact_lock(user_id)))

    # idempotent short-circuit under the lock — replays never re-run the overdraft check
    existing = await session.scalar(select(PT.id).where(PT.idempotency_key == idempotency_key))
    if existing is not None:
        return LedgerResult(balance=await get_balance(session, user_id), applied=False)

    # 2. recompute under the lock; 3. reject overdraft (QS-L11: the dead `allow_negative` escape
    # hatch was removed — invariant #1 has no bypass until a gated DEBIT path lands, D-07).
    balance = await get_balance(session, user_id)
    new_balance = balance + amount
    if new_balance < 0:
        # ИНВАРИАНТ (security-ревью «Корешок» 2026-09-03, LOW): БЕЗ `details`. `balance` здесь —
        # баланс `user_id` леджера, а HTTP-вызывающий может быть другой стороной сделки (HOLD на
        # accept ставится получателю, жмёт хозяйка): структурный `free` уехал бы чужим балансом.
        # Сегодня ветка на accept недостижима (пре-чек в deal_service.accept под тем же локом),
        # но конверт сериализует `details` автоматически, и полагаться на недостижимость нельзя.
        raise InsufficientPoints(needed=-amount, have=balance, with_details=False)

    # 4. append (ON CONFLICT DO NOTHING backstops the unique idempotency_key)
    inserted = await session.scalar(
        pg_insert(PT)
        .values(
            user_id=user_id,
            type=tx_type,
            amount=amount,
            idempotency_key=idempotency_key,
            related_item_id=related_item_id,
            related_interest_id=related_interest_id,
            related_deal_id=related_deal_id,
            related_referral_id=related_referral_id,
        )
        .on_conflict_do_nothing(index_elements=["idempotency_key"])
        .returning(PT.id)
    )
    applied = inserted is not None
    return LedgerResult(balance=new_balance if applied else balance, applied=applied)


async def grant_signup_bonus(session: AsyncSession, user_id: int, amount: int) -> LedgerResult:
    """SIGNUP_BONUS — exactly once per user (idempotency_key 'signup:{id}'), D-01."""
    return await apply_ledger_entry(
        session,
        user_id=user_id,
        tx_type=PointsTxType.SIGNUP_BONUS,
        amount=amount,
        idempotency_key=f"signup:{user_id}",
    )
