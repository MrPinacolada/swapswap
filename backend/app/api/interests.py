"""Interest actions. Cancel withdraws an ACTIVE interest and releases its hold."""

from __future__ import annotations

from fastapi import APIRouter

from app.api.deps import CurrentUser, SessionmakerDep
from app.schemas.interest import InterestRead
from app.services import interest_service

router = APIRouter(prefix="/interests", tags=["interests"])


@router.post("/{interest_id}/cancel", response_model=InterestRead)
async def cancel(interest_id: int, user: CurrentUser, sm: SessionmakerDep) -> InterestRead:
    view = await interest_service.cancel_interest(
        sm, user_id=user.id, interest_id=interest_id
    )
    return InterestRead.from_view(view)
