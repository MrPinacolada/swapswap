"""Moderation endpoints (D-24). Guarded by ModeratorUser (User.is_moderator, read from
the DB per request). Surfaces: dispute resolution (Sprint 5) + the manual moderation queue
(Sprint 7, D-27). No custom moderator UI for the alpha — these endpoints are the surface
(curl/Postman/simple form). Thin router; state machine + ledger in services."""

from __future__ import annotations

from fastapi import APIRouter

from app.api.deps import ModeratorUser, SessionmakerDep, StorageDep
from app.models.enums import DealStatus
from app.schemas.deal import DealRead
from app.schemas.item import (
    ItemModerationActionResult,
    ManualApproveIn,
    ManualRejectIn,
    ModerationQueueItem,
)
from app.services import deal_service, moderation_service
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


@router.get("/moderation/queue", response_model=list[ModerationQueueItem])
async def moderation_queue(
    _mod: ModeratorUser, sm: SessionmakerDep, storage: StorageDep, page: int = 1, limit: int = 20
) -> list[ModerationQueueItem]:
    """FIFO page of NEEDS_REVIEW items awaiting a human (D-27). Photos as presigned URLs."""
    limit = min(max(limit, 1), 50)
    offset = max(page - 1, 0) * limit
    views = await moderation_service.list_review_queue(sm, limit=limit, offset=offset)
    return [
        ModerationQueueItem(
            id=v.id,
            title=v.title,
            category_id=v.category_id,
            photos=[storage.url(k) for k in v.photos],
            declared_condition=v.declared_condition,
            confidence_category=v.confidence_category,
            confidence_condition=v.confidence_condition,
            moderation_meta=v.moderation_meta,
            resubmit_count=v.resubmit_count,
            created_at=v.created_at,
        )
        for v in views
    ]


@router.post("/moderation/items/{item_id}/approve", response_model=ItemModerationActionResult)
async def moderation_approve(
    item_id: int, body: ManualApproveIn, mod: ModeratorUser, sm: SessionmakerDep
) -> ItemModerationActionResult:
    """Moderator approves a NEEDS_REVIEW item → ACTIVE with condition + price (D-02, D-27).
    Idempotent by status (already-resolved → 422). Notifies the owner over WS."""
    owner_id, payload = await moderation_service.manual_approve(
        sm, item_id=item_id, moderator_id=mod.id, condition=body.condition,
        category_id=body.category_id,
    )
    await manager.send_to_user(owner_id, payload)
    return ItemModerationActionResult(
        id=item_id, status=payload["status"], price_points=payload.get("price_points")
    )


@router.post("/moderation/items/{item_id}/reject", response_model=ItemModerationActionResult)
async def moderation_reject(
    item_id: int, body: ManualRejectIn, mod: ModeratorUser, sm: SessionmakerDep
) -> ItemModerationActionResult:
    """Moderator rejects a NEEDS_REVIEW item → REJECTED with an enumerated reason (D-27).
    Idempotent by status. Notifies the owner over WS."""
    owner_id, payload = await moderation_service.manual_reject(
        sm, item_id=item_id, moderator_id=mod.id, reason=body.reason
    )
    await manager.send_to_user(owner_id, payload)
    return ItemModerationActionResult(
        id=item_id, status=payload["status"], rejected_reason=payload.get("rejected_reason")
    )
