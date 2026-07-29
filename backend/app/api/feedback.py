"""Feedback endpoint (D-72): «Написать нам» — the alpha bug/wish channel. Thin router; logic in
feedback_service. Auth-required; per-day anti-spam quota."""

from __future__ import annotations

from fastapi import APIRouter

from app.api.deps import CurrentUser, RedisDep, SessionDep
from app.core.config import get_settings
from app.core.ratelimit import enforce_feedback_quota
from app.schemas.feedback import FeedbackCreatedOut, FeedbackCreateIn
from app.services import feedback_service

router = APIRouter(prefix="/feedback", tags=["feedback"])
_settings = get_settings()


@router.post("", status_code=201, response_model=FeedbackCreatedOut)
async def create_feedback(
    body: FeedbackCreateIn, user: CurrentUser, session: SessionDep, redis: RedisDep
) -> FeedbackCreatedOut:
    """Submit one bug/wish/other (auth required). Body validation (trimmed non-empty, ≤2000) runs
    before this handler, so a bad body 422s without consuming quota. The per-day quota is checked
    (and counted only when admitted) before the insert."""
    await enforce_feedback_quota(redis, _settings, user_id=user.id)
    fb_id = await feedback_service.create_feedback(
        session,
        user_id=user.id,
        kind=body.kind,
        text=body.text,
        app_version=body.app_version,
        platform=body.platform,
    )
    await session.commit()
    return FeedbackCreatedOut(id=fb_id)
