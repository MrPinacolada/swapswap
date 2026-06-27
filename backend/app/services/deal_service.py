"""deal_service — request / accept-gate / decline (D-18..D-23, transitions T1a–T1c).
Confirm/dispute/timeout land in Sprints 5–6. Every points mutation rides the
points_service atomic pattern (advisory-lock + recompute-in-lock + idempotency) in
the SAME transaction as the Deal + Item status change.

Single-slot: the request locks the Item row (SELECT FOR UPDATE) and re-checks ACTIVE,
so two simultaneous «Хочу забрать» yield exactly one REQUESTED deal (the loser → 409);
the partial unique `uq_deal_live_item` is the DB backstop. The HOLD is placed ONLY on
accept (keyed by deal id), never at request.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.errors import AppError
from app.models.deal import Deal
from app.models.enums import DealStatus, ItemStatus, PointsTxType
from app.models.favorite import Favorite
from app.models.item import Item
from app.services.points_service import apply_ledger_entry, atomic, get_balance

_LIVE = (
    DealStatus.REQUESTED,
    DealStatus.AGREED,
    DealStatus.GIVER_CONFIRMED,
    DealStatus.DISPUTED,
)


@dataclass(frozen=True)
class DealRequestView:
    deal_id: int
    item_id: int
    item_title: str
    giver_id: int
    receiver_id: int


@dataclass(frozen=True)
class DealActionView:
    deal_id: int
    item_id: int
    giver_id: int
    receiver_id: int
    status: DealStatus
    accepted_at: datetime | None = None
    insufficient: bool = False
    favoriter_ids: tuple[int, ...] = ()


async def _lock_user(session: AsyncSession, user_id: int) -> None:
    await session.execute(select(func.pg_advisory_xact_lock(user_id)))


def _view(
    deal: Deal, *, insufficient: bool = False, favoriter_ids: tuple[int, ...] = ()
) -> DealActionView:
    return DealActionView(
        deal_id=deal.id,
        item_id=deal.item_id,
        giver_id=deal.giver_id,
        receiver_id=deal.receiver_id,
        status=deal.status,
        accepted_at=deal.accepted_at,
        insufficient=insufficient,
        favoriter_ids=favoriter_ids,
    )


async def request(
    sm: async_sessionmaker[AsyncSession], *, user_id: int, item_id: int
) -> DealRequestView:
    """«Хочу забрать» (T1a): Deal(REQUESTED), item→PENDING_ACCEPTANCE, drop the favorite.
    NO hold (placed on accept). first-come single-slot via item lock + partial unique."""
    async with atomic(sm) as session:
        item = await session.get(Item, item_id, with_for_update=True)
        if item is None:
            raise AppError("not_found", "Вещь не найдена.", 404)
        if item.status != ItemStatus.ACTIVE or item.price_points is None:
            raise AppError("item_not_available", "Вещь уже недоступна — кто-то опередил.", 409)
        if item.owner_id == user_id:
            raise AppError("self_request", "Нельзя забрать свою вещь.", 422)
        live = await session.scalar(
            select(Deal.id).where(Deal.item_id == item_id, Deal.status.in_(_LIVE))
        )
        if live is not None:
            raise AppError("already_requested", "Эту вещь уже кто-то попросил.", 409)
        deal = Deal(
            item_id=item_id,
            giver_id=item.owner_id,
            receiver_id=user_id,
            status=DealStatus.REQUESTED,
        )
        session.add(deal)
        try:
            await session.flush()  # assigns deal.id; partial-unique backstops the race
        except IntegrityError as exc:
            # uq_deal_live_item fired on a narrow interleave → surface 409, not a 500.
            raise AppError("already_requested", "Эту вещь уже кто-то попросил.", 409) from exc
        item.status = ItemStatus.PENDING_ACCEPTANCE
        await session.execute(
            delete(Favorite).where(Favorite.user_id == user_id, Favorite.item_id == item_id)
        )
        return DealRequestView(
            deal_id=deal.id,
            item_id=item_id,
            item_title=item.title,
            giver_id=item.owner_id,
            receiver_id=user_id,
        )


async def accept(
    sm: async_sessionmaker[AsyncSession], *, giver_id: int, deal_id: int
) -> DealActionView:
    """Giver «Принять» (T1b): HOLD receiver's price + item→RESERVED + Deal→AGREED, atomic.
    Receiver can't afford now → cancel, item→ACTIVE, flag `insufficient` (router → 422)."""
    async with atomic(sm) as session:
        deal = await session.get(Deal, deal_id, with_for_update=True)
        if deal is None or deal.giver_id != giver_id:
            raise AppError("not_found", "Сделка не найдена.", 404)
        if deal.status == DealStatus.AGREED:
            return _view(deal)  # idempotent: already accepted
        if deal.status != DealStatus.REQUESTED:
            raise AppError("deal_not_requested", "Этот запрос уже не активен.", 409)
        item = await session.get(Item, deal.item_id, with_for_update=True)
        if item is None or item.price_points is None:
            raise AppError("not_found", "Вещь не найдена.", 404)
        price = item.price_points

        await _lock_user(session, deal.receiver_id)
        if await get_balance(session, deal.receiver_id) < price:
            deal.status = DealStatus.CANCELLED
            item.status = ItemStatus.ACTIVE
            await session.flush()
            return _view(deal, insufficient=True)

        await apply_ledger_entry(
            session,
            user_id=deal.receiver_id,
            tx_type=PointsTxType.HOLD,
            amount=-price,
            idempotency_key=f"hold:deal:{deal.id}",
            related_item_id=deal.item_id,
            related_deal_id=deal.id,
        )
        deal.status = DealStatus.AGREED
        deal.accepted_at = datetime.now(UTC)
        item.status = ItemStatus.RESERVED
        await session.flush()
        return _view(deal)


async def decline(
    sm: async_sessionmaker[AsyncSession], *, giver_id: int, deal_id: int
) -> DealActionView:
    """Giver «Отклонить» (T1c): Deal→CANCELLED, item→ACTIVE. No hold existed → no release,
    no penalty (D-22). Returns favoriters so the router can fan out item:available."""
    async with atomic(sm) as session:
        deal = await session.get(Deal, deal_id, with_for_update=True)
        if deal is None or deal.giver_id != giver_id:
            raise AppError("not_found", "Сделка не найдена.", 404)
        if deal.status == DealStatus.CANCELLED:
            return _view(deal)  # idempotent
        if deal.status != DealStatus.REQUESTED:
            raise AppError("deal_not_requested", "Запрос уже принят — используй отмену.", 409)
        deal.status = DealStatus.CANCELLED
        item = await session.get(Item, deal.item_id)
        if item is not None and item.status == ItemStatus.PENDING_ACCEPTANCE:
            item.status = ItemStatus.ACTIVE
        favoriters = tuple(
            await session.scalars(
                select(Favorite.user_id).where(Favorite.item_id == deal.item_id)
            )
        )
        await session.flush()
        return _view(deal, favoriter_ids=favoriters)
