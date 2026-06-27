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

from redis.asyncio import Redis
from sqlalchemy import delete, func, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import get_settings
from app.core.errors import AppError
from app.models.deal import Deal
from app.models.enums import LIVE_DEAL_STATUSES, DealStatus, ItemStatus, PointsTxType
from app.models.favorite import Favorite
from app.models.item import Item
from app.models.user import User
from app.services import analytics, chat_service, rating_service
from app.services.points_service import apply_ledger_entry, atomic, get_balance

_settings = get_settings()

_LIVE = LIVE_DEAL_STATUSES  # D-26 m-2: single source in models.enums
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
        analytics.emit(session, "deal_requested", item_id=item_id, deal_id=deal.id)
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
        analytics.emit(session, "deal_accepted", item_id=deal.item_id, deal_id=deal.id)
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
        analytics.emit(session, "deal_completed", item_id=deal.item_id, deal_id=deal.id)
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


# --- Sprint 6: user-cancel, cascade-delete, timeout sweeps, reminders -------------------
# System chat messages (sender_id NULL) — neutral register, docs/ux/sprint-6-microcopy.md.
_MSG_T5 = "Сделка отменилась автоматически — время на встречу истекло. Вещь снова в ленте."
_MSG_T6 = (
    "Вещь засчитана как полученная — Маша подтвердила передачу, время для подтверждения истекло."
)
_MSG_CANCEL_GIVER = "Маша отменила сделку. Баллы вернулись."
_MSG_CANCEL_RECEIVER_AGREED = "Сделка отменена."
_MSG_CANCEL_RECEIVER_CONFIRMED = "Лена отменила получение. Сделка отменена."


@dataclass(frozen=True)
class ReminderDue:
    deal_id: int
    receiver_id: int
    giver_id: int
    item_title: str
    timepoint: int


async def cancel(
    sm: async_sessionmaker[AsyncSession], *, user_id: int, deal_id: int
) -> DealActionView:
    """User «Отменить» (T4a AGREED any side / T4b GIVER_CONFIRMED receiver-only): RELEASE the
    receiver, item→ACTIVE, no CREDIT, D-22 penalty. Idempotent by status — a replay returns
    BEFORE apply_penalty so a double-tap never double-penalizes (D-26 M-4). bare release key."""
    async with atomic(sm) as session:
        deal = await session.get(Deal, deal_id, with_for_update=True)
        if deal is None or user_id not in (deal.giver_id, deal.receiver_id):
            raise AppError("not_found", "Сделка не найдена.", 404)
        # INVARIANT (D-26 M-4): this CANCELLED short-circuit MUST stay above apply_penalty —
        # apply_penalty is not idempotency-keyed, so a retry/double-tap that reaches it twice
        # would double-penalize. The status-guard (under the row-lock) is the single defense.
        if deal.status == DealStatus.CANCELLED:
            return _view(deal)  # idempotent — returns before any penalty
        if deal.status == DealStatus.GIVER_CONFIRMED and user_id == deal.giver_id:
            raise AppError("giver_cannot_cancel", "После «Я отдала» отменить нельзя.", 422)
        if deal.status not in (DealStatus.AGREED, DealStatus.GIVER_CONFIRMED):
            raise AppError("deal_not_cancelable", "Сейчас сделку отменить нельзя.", 409)
        item = await session.get(Item, deal.item_id, with_for_update=True)
        if item is None or item.price_points is None:
            raise AppError("not_found", "Вещь не найдена.", 404)
        prev = deal.status
        await apply_ledger_entry(
            session,
            user_id=deal.receiver_id,
            tx_type=PointsTxType.RELEASE,
            amount=item.price_points,
            idempotency_key=f"release:deal:{deal.id}",
            related_item_id=deal.item_id,
            related_deal_id=deal.id,
        )
        deal.status = DealStatus.CANCELLED
        item.status = ItemStatus.ACTIVE
        if user_id == deal.giver_id:
            await rating_service.apply_penalty(
                session, user_id=deal.giver_id, amount=_settings.giver_cancel_penalty
            )
            chat_service.add_system_message(session, deal.id, _MSG_CANCEL_GIVER)
        else:
            await rating_service.apply_penalty(
                session, user_id=deal.receiver_id, amount=_settings.receiver_cancel_penalty
            )
            msg = (
                _MSG_CANCEL_RECEIVER_CONFIRMED
                if prev == DealStatus.GIVER_CONFIRMED
                else _MSG_CANCEL_RECEIVER_AGREED
            )
            chat_service.add_system_message(session, deal.id, msg)
        favoriters = tuple(
            await session.scalars(select(Favorite.user_id).where(Favorite.item_id == deal.item_id))
        )
        await session.flush()
        return _view(deal, favoriter_ids=favoriters)


async def cascade_delete_item(
    sm: async_sessionmaker[AsyncSession], *, owner_id: int, item_id: int
) -> tuple[int, ...]:
    """Owner withdraws their item (D-23 full cascade; single executor — D-26). A DISPUTED live
    deal blocks (423). Otherwise auto-cancel REQUESTED (no journal) + AGREED/GIVER_CONFIRMED
    (RELEASE, NO penalty — not the receiver's fault), then delete the item. Deal + chat rows go
    via cascade-FK; the append-only ledger (no FK) stays. Returns affected receiver ids for the
    deal:cancelled / item:gone fanout."""
    async with atomic(sm) as session:
        item = await session.get(Item, item_id, with_for_update=True)
        if item is None or item.owner_id != owner_id:
            raise AppError("not_found", "Вещь не найдена.", 404)
        live = list(
            await session.scalars(
                select(Deal)
                .where(Deal.item_id == item_id, Deal.status.in_(_LIVE))
                .with_for_update()
            )
        )
        if any(d.status == DealStatus.DISPUTED for d in live):
            raise AppError(
                "item_locked", "Вещь участвует в споре — сначала заверши его.", 423
            )
        affected: list[int] = []
        for d in live:
            if d.status in (DealStatus.AGREED, DealStatus.GIVER_CONFIRMED) and item.price_points:
                await apply_ledger_entry(
                    session,
                    user_id=d.receiver_id,
                    tx_type=PointsTxType.RELEASE,
                    amount=item.price_points,
                    idempotency_key=f"release:deal:{d.id}:cascade",
                    related_item_id=item_id,
                    related_deal_id=d.id,
                )
            affected.append(d.receiver_id)
        await session.delete(item)  # Deal + chat cascade-FK away
        await session.flush()
        return tuple(affected)


async def _timeout_request(
    sm: async_sessionmaker[AsyncSession], deal_id: int, cutoff: datetime
) -> DealActionView | None:
    """T1c: REQUESTED past the accept window → CANCELLED, item→ACTIVE. No journal, no penalty."""
    async with atomic(sm) as session:
        deal = await session.get(Deal, deal_id, with_for_update=True)
        if deal is None or deal.status != DealStatus.REQUESTED or deal.created_at >= cutoff:
            return None  # raced or not actually expired (TOCTOU re-check under lock)
        deal.status = DealStatus.CANCELLED
        item = await session.get(Item, deal.item_id)
        if item is not None and item.status == ItemStatus.PENDING_ACCEPTANCE:
            item.status = ItemStatus.ACTIVE
        favoriters = tuple(
            await session.scalars(select(Favorite.user_id).where(Favorite.item_id == deal.item_id))
        )
        await session.flush()
        return _view(deal, favoriter_ids=favoriters)


async def _timeout_agreed(
    sm: async_sessionmaker[AsyncSession], deal_id: int, cutoff: datetime
) -> DealActionView | None:
    """T5 backstop: AGREED idle 72h → CANCELLED + RELEASE + receiver −0.05. Frozen if disputed
    (re-checked under the row-lock, D-26 B-1). Lock order: deal-row → advisory (B-2)."""
    async with atomic(sm) as session:
        deal = await session.get(Deal, deal_id, with_for_update=True)
        if deal is None or deal.status != DealStatus.AGREED or deal.disputed_at is not None:
            return None
        if deal.accepted_at is None or deal.accepted_at >= cutoff:
            return None
        item = await session.get(Item, deal.item_id, with_for_update=True)
        if item is None or item.price_points is None:
            return None
        await apply_ledger_entry(
            session,
            user_id=deal.receiver_id,
            tx_type=PointsTxType.RELEASE,
            amount=item.price_points,
            idempotency_key=f"release:deal:{deal.id}:timeout",
            related_item_id=deal.item_id,
            related_deal_id=deal.id,
        )
        deal.status = DealStatus.CANCELLED
        item.status = ItemStatus.ACTIVE
        await rating_service.apply_penalty(
            session, user_id=deal.receiver_id, amount=_settings.agreed_timeout_penalty
        )
        chat_service.add_system_message(session, deal.id, _MSG_T5)
        favoriters = tuple(
            await session.scalars(select(Favorite.user_id).where(Favorite.item_id == deal.item_id))
        )
        await session.flush()
        return _view(deal, favoriter_ids=favoriters)


async def _timeout_giver_confirmed(
    sm: async_sessionmaker[AsyncSession], deal_id: int, cutoff: datetime
) -> DealActionView | None:
    """T6 auto-settle: GIVER_CONFIRMED idle 72h → COMPLETED in the giver's favour (CREDIT, item
    HANDED_OVER, receiver neutral). Frozen if disputed (re-checked under the row-lock, B-1)."""
    async with atomic(sm) as session:
        deal = await session.get(Deal, deal_id, with_for_update=True)
        if (
            deal is None
            or deal.status != DealStatus.GIVER_CONFIRMED
            or deal.disputed_at is not None
        ):
            return None
        if deal.giver_confirmed_at is None or deal.giver_confirmed_at >= cutoff:
            return None
        item = await session.get(Item, deal.item_id, with_for_update=True)
        if item is None or item.price_points is None:
            return None
        await _settle_to_giver(
            session, deal, item, item.price_points, mark_receiver_confirmed=True
        )
        chat_service.add_system_message(session, deal.id, _MSG_T6)
        await session.flush()
        return _view(deal)


async def sweep_request_timeouts(
    sm: async_sessionmaker[AsyncSession], *, hours: int
) -> list[DealActionView]:
    cutoff = datetime.now(UTC) - timedelta(hours=hours)
    async with sm() as session:
        ids = list(
            await session.scalars(
                select(Deal.id).where(
                    Deal.status == DealStatus.REQUESTED, Deal.created_at < cutoff
                )
            )
        )
    return [v for did in ids if (v := await _timeout_request(sm, did, cutoff)) is not None]


async def sweep_agreed_timeouts(
    sm: async_sessionmaker[AsyncSession], *, hours: int
) -> list[DealActionView]:
    cutoff = datetime.now(UTC) - timedelta(hours=hours)
    async with sm() as session:
        ids = list(
            await session.scalars(
                select(Deal.id).where(
                    Deal.status == DealStatus.AGREED,
                    Deal.disputed_at.is_(None),
                    Deal.accepted_at < cutoff,
                )
            )
        )
    return [v for did in ids if (v := await _timeout_agreed(sm, did, cutoff)) is not None]


async def sweep_giver_confirmed_timeouts(
    sm: async_sessionmaker[AsyncSession], *, hours: int
) -> list[DealActionView]:
    cutoff = datetime.now(UTC) - timedelta(hours=hours)
    async with sm() as session:
        ids = list(
            await session.scalars(
                select(Deal.id).where(
                    Deal.status == DealStatus.GIVER_CONFIRMED,
                    Deal.disputed_at.is_(None),
                    Deal.giver_confirmed_at < cutoff,
                )
            )
        )
    return [v for did in ids if (v := await _timeout_giver_confirmed(sm, did, cutoff)) is not None]


async def due_reminders(
    sm: async_sessionmaker[AsyncSession],
    redis: Redis,
    *,
    timepoints: list[int],
    ttl_sec: int = 7 * 86_400,
) -> list[ReminderDue]:
    """Receiver reminders for GIVER_CONFIRMED deals awaiting «Я забрала». Per (deal, timepoint)
    Valkey-NX dedup; emits only the HIGHEST passed timepoint per run, marking lower passed ones
    sent without emitting (no backfill, D-26 M-1)."""
    now = datetime.now(UTC)
    async with sm() as session:
        rows = (
            await session.execute(
                select(
                    Deal.id, Deal.receiver_id, Deal.giver_id, Deal.giver_confirmed_at, Item.title
                )
                .join(Item, Item.id == Deal.item_id)
                .where(
                    Deal.status == DealStatus.GIVER_CONFIRMED,
                    Deal.receiver_confirmed_at.is_(None),
                    Deal.disputed_at.is_(None),
                )
            )
        ).all()
    due: list[ReminderDue] = []
    for deal_id, receiver_id, giver_id, gca, title in rows:
        if gca is None:
            continue
        elapsed_h = (now - gca).total_seconds() / 3600
        passed = sorted(tp for tp in timepoints if elapsed_h >= tp)
        if not passed:
            continue
        highest = passed[-1]
        if await redis.set(f"reminder:{deal_id}:{highest}", "1", ex=ttl_sec, nx=True):
            for tp in passed[:-1]:  # mark earlier-passed as sent, don't backfill
                await redis.set(f"reminder:{deal_id}:{tp}", "1", ex=ttl_sec, nx=True)
            due.append(ReminderDue(deal_id, receiver_id, giver_id, title, highest))
    return due
