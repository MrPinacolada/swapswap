"""Deal endpoints: the giver accept-gate (accept / decline). «Хочу забрать» (request)
lives on /items/{id}/request. Thin router; atomicity + state machine in deal_service."""

from __future__ import annotations

from fastapi import APIRouter

from app.api.deps import CurrentUser, SessionmakerDep
from app.core.errors import AppError
from app.schemas.deal import DealRead
from app.services import deal_service
from app.services.deal_service import DealActionView
from app.ws.manager import manager

router = APIRouter(prefix="/deals", tags=["deals"])


def _to_read(view: DealActionView) -> DealRead:
    return DealRead(
        id=view.deal_id,
        item_id=view.item_id,
        giver_id=view.giver_id,
        receiver_id=view.receiver_id,
        status=view.status,
        accepted_at=view.accepted_at,
    )


@router.post("/{deal_id}/accept", response_model=DealRead)
async def accept(deal_id: int, user: CurrentUser, sm: SessionmakerDep) -> DealRead:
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
