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
from datetime import UTC, datetime, timedelta
from typing import Literal

from sqlalchemy import delete, func, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import get_settings
from app.core.errors import AppError
from app.models.deal import Deal
from app.models.enums import DealStatus, ItemStatus, PointsTxType
from app.models.favorite import Favorite
from app.models.item import Item
from app.models.user import User
from app.services import chat_service, rating_service
from app.services.points_service import apply_ledger_entry, atomic, get_balance

_settings = get_settings()

_LIVE = (
    DealStatus.REQUESTED,
    DealStatus.AGREED,
    DealStatus.GIVER_CONFIRMED,
    DealStatus.DISPUTED,
)
# Deal statuses surfaced by GET /deals?status_filter=active (the My Deals tab).
_ACTIVE_STATUSES = (DealStatus.AGREED, DealStatus.GIVER_CONFIRMED, DealStatus.DISPUTED)

DisputeOutcome = Literal["giver", "receiver"]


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
    giver_confirmed_at: datetime | None = None
    receiver_confirmed_at: datetime | None = None
    disputed_at: datetime | None = None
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
        giver_confirmed_at=deal.giver_confirmed_at,
        receiver_confirmed_at=deal.receiver_confirmed_at,
        disputed_at=deal.disputed_at,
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
        # Open the chat with an actionable platform seed (D-25 / UX start-gate).
        chat_service.add_system_message(session, deal.id, chat_service.SEED_AGREED_TEXT)
        # Reaching AGREED is a denominator event for both parties (D-13) → refresh ratings.
        await rating_service.recompute(session, user_id=deal.giver_id)
        await rating_service.recompute(session, user_id=deal.receiver_id)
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


async def _settle_to_giver(
    session: AsyncSession, deal: Deal, item: Item, price: int, *, mark_receiver_confirmed: bool
) -> None:
    """Close a deal in the giver's favour (T3 / T6 / T8-giver): CREDIT the giver (mint),
    COMPLETED, item HANDED_OVER, recompute both ratings. Лена's HOLD stays as her permanent
    debit (burn, D-07). Idempotent on key=credit:deal:{id} — a replay (double T3, or T3
    racing the Sprint-6 T6 worker) appends no second CREDIT."""
    await apply_ledger_entry(
        session,
        user_id=deal.giver_id,  # advisory-lock(giver) for the CREDIT (mirrors accept)
        tx_type=PointsTxType.CREDIT,
        amount=price,
        idempotency_key=f"credit:deal:{deal.id}",
        related_item_id=deal.item_id,
        related_deal_id=deal.id,
    )
    if mark_receiver_confirmed:
        deal.receiver_confirmed_at = datetime.now(UTC)
    deal.status = DealStatus.COMPLETED
    item.status = ItemStatus.HANDED_OVER
    await rating_service.recompute(session, user_id=deal.giver_id)
    await rating_service.recompute(session, user_id=deal.receiver_id)


async def giver_confirm(
    sm: async_sessionmaker[AsyncSession], *, giver_id: int, deal_id: int
) -> DealActionView:
    """Giver «Я отдала» (T2): AGREED→GIVER_CONFIRMED. **No journal entry** — only arms the
    receiver's «Я забрала» and the Sprint-6 auto-settle timer. Idempotent."""
    async with atomic(sm) as session:
        deal = await session.get(Deal, deal_id, with_for_update=True)
        if deal is None or deal.giver_id != giver_id:
            raise AppError("not_found", "Сделка не найдена.", 404)
        if deal.status == DealStatus.GIVER_CONFIRMED:
            return _view(deal)  # idempotent
        if deal.status != DealStatus.AGREED:
            raise AppError("deal_not_agreed", "Сейчас это действие недоступно.", 409)
        deal.status = DealStatus.GIVER_CONFIRMED
        deal.giver_confirmed_at = datetime.now(UTC)
        await session.flush()
        return _view(deal)


async def receiver_confirm(
    sm: async_sessionmaker[AsyncSession], *, receiver_id: int, deal_id: int
) -> DealActionView:
    """Receiver «Я забрала» (T3): GIVER_CONFIRMED→COMPLETED, CREDIT the giver. Receiver
    can't confirm before the giver → 422 from AGREED. Idempotent (replay → 1 CREDIT)."""
    async with atomic(sm) as session:
        deal = await session.get(Deal, deal_id, with_for_update=True)
        if deal is None or deal.receiver_id != receiver_id:
            raise AppError("not_found", "Сделка не найдена.", 404)
        if deal.status == DealStatus.COMPLETED:
            return _view(deal)  # idempotent
        if deal.status == DealStatus.AGREED:
            raise AppError("giver_not_confirmed", "Сначала отдающий подтверждает передачу.", 422)
        if deal.status != DealStatus.GIVER_CONFIRMED:
            raise AppError("deal_not_confirmable", "Сейчас это действие недоступно.", 409)
        item = await session.get(Item, deal.item_id, with_for_update=True)
        if item is None or item.price_points is None:
            raise AppError("not_found", "Вещь не найдена.", 404)
        price = item.price_points
        await _settle_to_giver(session, deal, item, price, mark_receiver_confirmed=True)
        await session.flush()
        return _view(deal)


async def dispute(
    sm: async_sessionmaker[AsyncSession], *, user_id: int, deal_id: int
) -> DealActionView:
    """«Есть проблема» (T7): AGREED|GIVER_CONFIRMED→DISPUTED. Either participant only
    (404 otherwise, anti-enumeration). Freezes timers + HOLD; no journal entry. Idempotent."""
    async with atomic(sm) as session:
        deal = await session.get(Deal, deal_id, with_for_update=True)
        if deal is None or user_id not in (deal.giver_id, deal.receiver_id):
            raise AppError("not_found", "Сделка не найдена.", 404)
        if deal.status == DealStatus.DISPUTED:
            return _view(deal)  # idempotent
        if deal.status not in (DealStatus.AGREED, DealStatus.GIVER_CONFIRMED):
            raise AppError("deal_not_disputable", "Спор сейчас открыть нельзя.", 409)
        deal.status = DealStatus.DISPUTED
        deal.disputed_at = datetime.now(UTC)
        await session.flush()
        return _view(deal)


async def admin_resolve(
    sm: async_sessionmaker[AsyncSession], *, deal_id: int, outcome: DisputeOutcome
) -> DealActionView:
    """Moderator resolves a dispute (T8). `giver` → settle as a completed handover. `receiver`
    → refund (RELEASE, distinct `:dispute` key) + CANCELLED + giver fraud penalty/ban (D-22).
    Idempotent per outcome (replay on the matching terminal status → no-op)."""
    async with atomic(sm) as session:
        deal = await session.get(Deal, deal_id, with_for_update=True)
        if deal is None:
            raise AppError("not_found", "Сделка не найдена.", 404)
        if outcome == "giver" and deal.status == DealStatus.COMPLETED:
            return _view(deal)  # idempotent replay
        if outcome == "receiver" and deal.status == DealStatus.CANCELLED:
            return _view(deal)  # idempotent replay
        if deal.status != DealStatus.DISPUTED:
            raise AppError("deal_not_disputed", "Сделка не в споре.", 409)
        item = await session.get(Item, deal.item_id, with_for_update=True)
        if item is None or item.price_points is None:
            raise AppError("not_found", "Вещь не найдена.", 404)
        price = item.price_points
        if outcome == "giver":
            await _settle_to_giver(session, deal, item, price, mark_receiver_confirmed=False)
        else:
            await apply_ledger_entry(
                session,
                user_id=deal.receiver_id,
                tx_type=PointsTxType.RELEASE,
                amount=price,
                idempotency_key=f"release:deal:{deal.id}:dispute",
                related_item_id=deal.item_id,
                related_deal_id=deal.id,
            )
            deal.status = DealStatus.CANCELLED
            item.status = ItemStatus.ACTIVE
            # Confirmed fraud by the giver («Я отдала» was a lie): penalty + temp-ban (D-22).
            await rating_service.apply_penalty(
                session, user_id=deal.giver_id, amount=_settings.fraud_rating_penalty
            )
            await session.execute(
                update(User)
                .where(User.id == deal.giver_id)
                .values(banned_until=datetime.now(UTC) + timedelta(days=_settings.fraud_ban_days))
            )
            await rating_service.recompute(session, user_id=deal.receiver_id)
        await session.flush()
        return _view(deal)


async def list_deals(
    session: AsyncSession, *, user_id: int, active_only: bool
) -> list[tuple[Deal, str, str | None]]:
    """My deals as giver or receiver, newest-first. `active_only` → AGREED/GIVER_CONFIRMED/
    DISPUTED (the My Deals tab); otherwise full history. Returns (deal, item_title, photo_key)."""
    stmt = (
        select(Deal, Item.title, Item.photos)
        .join(Item, Item.id == Deal.item_id)
        .where(or_(Deal.giver_id == user_id, Deal.receiver_id == user_id))
    )
    if active_only:
        stmt = stmt.where(Deal.status.in_(_ACTIVE_STATUSES))
    stmt = stmt.order_by(Deal.id.desc())
    rows = (await session.execute(stmt)).all()
    return [(deal, title, photos[0] if photos else None) for deal, title, photos in rows]
