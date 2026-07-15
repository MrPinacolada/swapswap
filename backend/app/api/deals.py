"""Deal endpoints: accept-gate (accept/decline), two-phase confirm (giver/receiver),
dispute, deal chat, and the My Deals list. «Хочу забрать» (request) lives on
/items/{id}/request. Thin router; atomicity + state machine in deal_service / chat_service."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi import APIRouter

from app.api.deps import (
    ActiveUser,
    BearerToken,
    CurrentUser,
    SessionDep,
    SessionmakerDep,
    StorageDep,
)
from app.core.config import get_settings
from app.core.errors import AppError
from app.models.enums import DealSettledBy, DealStatus
from app.schemas.deal import (
    ChatMessageCreate,
    ChatMessageRead,
    CounterpartyProfile,
    DealRead,
    IncomingRequester,
    IncomingRequestRead,
    PostDisputeIn,
    ReceiverConfirmIn,
)
from app.services import analytics, chat_service, deal_service, push_service
from app.services.deal_service import DealActionView
from app.ws.manager import manager

router = APIRouter(prefix="/deals", tags=["deals"])


def _post_dispute_available(
    status: DealStatus,
    settled_by: DealSettledBy | None,
    settled_at: datetime | None,
    opened_at: datetime | None,
    resolved_at: datetime | None,
) -> bool:
    """D-59: серверный расчёт доступности «Вещь не получена?» — клиент не гадает по своим часам.
    Только авто-закрытые (AUTO), спор не открывался/не решался, окно от settled_at не истекло."""
    if status != DealStatus.COMPLETED or settled_by != DealSettledBy.AUTO:
        return False
    if opened_at is not None or resolved_at is not None:
        return False
    if settled_at is None:
        return False
    window = timedelta(hours=get_settings().post_dispute_window_hours)
    return datetime.now(UTC) - settled_at <= window


def _to_read(view: DealActionView) -> DealRead:
    return DealRead(
        id=view.deal_id,
        item_id=view.item_id,
        giver_id=view.giver_id,
        receiver_id=view.receiver_id,
        status=view.status,
        accepted_at=view.accepted_at,
        giver_confirmed_at=view.giver_confirmed_at,
        receiver_confirmed_at=view.receiver_confirmed_at,
        disputed_at=view.disputed_at,
        settled_by=view.settled_by,
        post_dispute_opened_at=view.post_dispute_opened_at,
        post_dispute_resolved_at=view.post_dispute_resolved_at,
        post_dispute_outcome=view.post_dispute_outcome,
        post_dispute_available=_post_dispute_available(
            view.status,
            view.settled_by,
            view.settled_at,
            view.post_dispute_opened_at,
            view.post_dispute_resolved_at,
        ),
    )


async def _broadcast(
    view: DealActionView,
    event: str,
    sm: SessionmakerDep,
    extra: dict[str, Any] | None = None,
) -> None:
    """Fan a deal event out to both participants — WS (realtime) + push (offline, additive,
    no-PD, D-30). In-process; single-slot per deal."""
    base: dict[str, Any] = {"type": event, "deal_id": view.deal_id, "item_id": view.item_id}
    if extra:
        base.update(extra)
    # Per-recipient `role` so the client never infers giver/receiver from a global balance diff
    # (that misattributes role + amount under concurrent settlements). On deal:completed the giver
    # also carries `credit` (the +N), driving the #13 «Вещь дома» ceremony deterministically.
    giver_payload = {**base, "role": "giver"}
    if event == "deal:completed":
        giver_payload["credit"] = view.credit
    await manager.send_to_user(view.giver_id, giver_payload)
    await manager.send_to_user(view.receiver_id, {**base, "role": "receiver"})
    await push_service.notify(
        sm, user_ids=[view.giver_id, view.receiver_id], event_type=event, entity_id=view.deal_id
    )


@router.get("", response_model=list[DealRead])
async def my_deals(
    user: CurrentUser, session: SessionDep, storage: StorageDep, status_filter: str = "active"
) -> list[DealRead]:
    """My deals as giver or receiver. `status_filter=active` (default) → live deals only;
    `all` → full history (D-25 / BA start-gate)."""
    rows = await deal_service.list_deals(
        session, user_id=user.id, active_only=status_filter != "all"
    )
    return [
        DealRead(
            id=deal.id,
            item_id=deal.item_id,
            giver_id=deal.giver_id,
            receiver_id=deal.receiver_id,
            status=deal.status,
            accepted_at=deal.accepted_at,
            giver_confirmed_at=deal.giver_confirmed_at,
            receiver_confirmed_at=deal.receiver_confirmed_at,
            disputed_at=deal.disputed_at,
            item_title=title,
            item_photo_url=storage.url(photo) if photo else None,
            created_at=deal.created_at,  # D-39: drives the REQUESTED-row «осталось ~Xч» countdown
            settled_by=deal.settled_by,
            post_dispute_opened_at=deal.post_dispute_opened_at,
            post_dispute_resolved_at=deal.post_dispute_resolved_at,
            post_dispute_outcome=deal.post_dispute_outcome,
            post_dispute_available=_post_dispute_available(
                deal.status,
                deal.settled_by,
                deal.settled_at,
                deal.post_dispute_opened_at,
                deal.post_dispute_resolved_at,
            ),
        )
        for deal, title, photo in rows
    ]


@router.get("/incoming", response_model=list[IncomingRequestRead])
async def incoming_requests(
    user: CurrentUser, session: SessionDep, storage: StorageDep
) -> list[IncomingRequestRead]:
    """Pending «Хочу забрать» on my items (A). The mobile fetches this on (re)connect so the
    accept-card surfaces requests that arrived while I was offline (deal:requested WS is live-only;
    push is deferred, D-10). Giver-only by construction (filters on giver_id = me)."""
    rows = await deal_service.list_incoming_requests(session, giver_id=user.id)
    return [
        IncomingRequestRead(
            deal_id=r.deal_id,
            item_id=r.item_id,
            item_title=r.item_title,
            created_at=r.created_at,
            requester=IncomingRequester(
                id=r.requester_id,
                name=r.requester_name,
                avatar_url=storage.url(r.requester_avatar) if r.requester_avatar else None,
                rating=r.requester_rating,
                deal_count=r.requester_deal_count,
            ),
        )
        for r in rows
    ]


@router.get("/{deal_id}/partner", response_model=CounterpartyProfile)
async def deal_partner(
    deal_id: int, user: CurrentUser, session: SessionDep, storage: StorageDep
) -> CounterpartyProfile:
    """The other participant's public profile (D-40) — name, avatar, rating, N сделок — so both
    sides know who they're meeting before the handover. Participants only (404 otherwise); exposed
    on AGREED/GIVER_CONFIRMED/DISPUTED/COMPLETED. Strict whitelist; no bio/phone/geo."""
    p = await deal_service.get_partner(session, user_id=user.id, deal_id=deal_id)
    cases = p.name_cases or {}  # D-48
    return CounterpartyProfile(
        id=p.id,
        name=p.name,
        name_dative=cases.get("dative"),
        name_genitive=cases.get("genitive"),
        name_instrumental=cases.get("instrumental"),
        avatar_url=storage.url(p.avatar_key) if p.avatar_key else None,
        rating=p.rating,
        deal_count=p.deal_count,
        is_deleted=p.is_deleted,
    )


@router.post("/{deal_id}/accept", response_model=DealRead)
async def accept(deal_id: int, user: ActiveUser, sm: SessionmakerDep) -> DealRead:
    view = await deal_service.accept(sm, giver_id=user.id, deal_id=deal_id)
    if view.insufficient:
        raise AppError(
            "receiver_insufficient",
            "У получателя не хватило баллов — вещь вернулась в ленту.",
            422,
        )
    await manager.send_to_user(
        view.receiver_id,
        {"type": "deal:accepted", "deal_id": view.deal_id, "item_id": view.item_id},
    )
    await push_service.notify(
        sm, user_ids=[view.receiver_id], event_type="deal:accepted", entity_id=view.deal_id
    )
    return _to_read(view)


@router.post("/{deal_id}/decline", response_model=DealRead)
async def decline(deal_id: int, user: CurrentUser, sm: SessionmakerDep) -> DealRead:
    view = await deal_service.decline(sm, giver_id=user.id, deal_id=deal_id)
    await manager.send_to_user(
        view.receiver_id,
        {"type": "deal:declined", "deal_id": view.deal_id, "item_id": view.item_id},
    )
    # item back in the feed → clear the stale badge for everyone who favorited it.
    for uid in view.favoriter_ids:
        await manager.send_to_user(uid, {"type": "item:available", "item_id": view.item_id})
    return _to_read(view)


@router.post("/{deal_id}/giver-confirm", response_model=DealRead)
async def giver_confirm(
    deal_id: int, user: CurrentUser, sm: SessionmakerDep, token: BearerToken = None
) -> DealRead:
    """Giver «Я отдала» (T2). Arms the receiver's «Я забрала»; no points move yet."""
    view = await deal_service.giver_confirm(
        sm, giver_id=user.id, deal_id=deal_id, session_id=analytics.session_hash(token)
    )
    await _broadcast(view, "deal:giver_confirmed", sm)
    return _to_read(view)


@router.post("/{deal_id}/receiver-confirm", response_model=DealRead)
async def receiver_confirm(
    deal_id: int, user: CurrentUser, sm: SessionmakerDep, body: ReceiverConfirmIn | None = None
) -> DealRead:
    """Receiver «Я забрала» (T3). Settles: CREDIT to the giver, item handed over.
    D-54: необязательный condition_ok («состояние соответствует фото?») — «нет» бьёт по рейтингу
    отдающего; сеттлмент не меняется (тело опционально — старые клиенты шлют пустой POST)."""
    view = await deal_service.receiver_confirm(
        sm,
        receiver_id=user.id,
        deal_id=deal_id,
        condition_ok=body.condition_ok if body else None,
    )
    await _broadcast(view, "deal:completed", sm)
    return _to_read(view)


@router.post("/{deal_id}/dispute", response_model=DealRead)
async def dispute(deal_id: int, user: CurrentUser, sm: SessionmakerDep) -> DealRead:
    """«Есть проблема» (T7). Either participant; freezes timers; routes to moderation."""
    view = await deal_service.dispute(sm, user_id=user.id, deal_id=deal_id)
    await _broadcast(view, "deal:disputed", sm)
    return _to_read(view)


@router.post("/{deal_id}/post-dispute", response_model=DealRead)
async def post_dispute(
    deal_id: int, body: PostDisputeIn, user: CurrentUser, sm: SessionmakerDep
) -> DealRead:
    """D-59 «Вещь не получена?» — спор ПОСЛЕ авто-закрытия T6 (только settled_by=AUTO, окно
    post_dispute_window_hours). Деньги/статус не трогаются — очередь модератору (CRM).
    Копия на клиенте сдержанная (PM): без обещаний возврата."""
    view = await deal_service.post_dispute(
        sm, receiver_id=user.id, deal_id=deal_id, reason=body.reason
    )
    # Отдающему — best-effort уведомление (реплики на альфе нет — вариант Б D-59; модератор
    # судит по переписке и описанию получателя).
    await manager.send_to_user(
        view.giver_id,
        {"type": "deal:post_disputed", "deal_id": view.deal_id, "item_id": view.item_id},
    )
    return _to_read(view)


@router.post("/{deal_id}/cancel", response_model=DealRead)
async def cancel(deal_id: int, user: CurrentUser, sm: SessionmakerDep) -> DealRead:
    """«Отменить сделку» (T4a AGREED any side / T4b GIVER_CONFIRMED receiver-only). RELEASE,
    item back in the feed, D-22 penalty, no CREDIT. Giver can't cancel after «Я отдала» → 422."""
    view = await deal_service.cancel(sm, user_id=user.id, deal_id=deal_id)
    await _broadcast(view, "deal:cancelled", sm)
    for uid in view.favoriter_ids:
        await manager.send_to_user(uid, {"type": "item:available", "item_id": view.item_id})
    return _to_read(view)


@router.get("/{deal_id}/chat", response_model=list[ChatMessageRead])
async def chat_history(
    deal_id: int, user: CurrentUser, session: SessionDep, cursor: int | None = None, limit: int = 30
) -> list[ChatMessageRead]:
    """Newest-first cursor page. Participants only (404 otherwise); readable in any status."""
    msgs = await chat_service.list_messages(
        session, user_id=user.id, deal_id=deal_id, cursor=cursor, limit=limit
    )
    return [ChatMessageRead.model_validate(m) for m in msgs]


@router.post("/{deal_id}/chat", response_model=ChatMessageRead, status_code=201)
async def chat_send(
    deal_id: int, body: ChatMessageCreate, user: CurrentUser, sm: SessionmakerDep
) -> ChatMessageRead:
    """Send a message. Participants only; writable while the deal is live (D-25)."""
    posted = await chat_service.post_message(
        sm, user_id=user.id, deal_id=deal_id, text=body.text
    )
    message = ChatMessageRead(
        id=posted.id, sender_id=posted.sender_id, text=posted.text, created_at=posted.created_at
    )
    event = {
        "type": "deal:message",
        "deal_id": posted.deal_id,
        "message": message.model_dump(mode="json"),
    }
    await manager.send_to_user(posted.giver_id, event)
    await manager.send_to_user(posted.receiver_id, event)
    return message
