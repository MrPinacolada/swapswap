"""Moderation endpoints (D-24). Guarded by ModeratorUser (User.is_moderator, read from
the DB per request). MVP surface = dispute resolution; the moderation-queue UI/SLA is
Sprint 7 (D-21). Thin router; state machine + ledger in deal_service."""

from __future__ import annotations

from fastapi import APIRouter

from app.api.deps import ModeratorUser, SessionmakerDep
from app.models.enums import DealStatus
from app.schemas.deal import DealRead
from app.services import deal_service
from app.services.deal_service import DealActionView, DisputeOutcome
from app.ws.manager import manager

router = APIRouter(prefix="/admin", tags=["admin"])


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
    )


@router.post("/deals/{deal_id}/resolve", response_model=DealRead)
async def resolve_deal(
    deal_id: int, outcome: DisputeOutcome, _mod: ModeratorUser, sm: SessionmakerDep
) -> DealRead:
    """Resolve a DISPUTED deal (T8). `outcome=giver` → settle (CREDIT, COMPLETED);
    `outcome=receiver` → refund + giver fraud penalty/ban (D-22). Idempotent per outcome.
    Invalid `outcome` → 422 (validation envelope)."""
    view = await deal_service.admin_resolve(sm, deal_id=deal_id, outcome=outcome)
    event = "deal:completed" if view.status == DealStatus.COMPLETED else "deal:resolved"
    payload = {"type": event, "deal_id": view.deal_id, "item_id": view.item_id}
    await manager.send_to_user(view.giver_id, payload)
    await manager.send_to_user(view.receiver_id, payload)
    return _to_read(view)
