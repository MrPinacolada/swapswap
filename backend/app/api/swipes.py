"""Swipe endpoints (D-18 pivot). Right «в избранное» → Favorite (zero-cost, no hold,
no rate-limit); left «мимо» → permanent skip. Thin router; logic in favorite_service /
swipe_service. The points brake moved to «Хочу забрать» (POST /items/{id}/request)."""

from __future__ import annotations

from fastapi import APIRouter, Response

from app.api.deps import CurrentUser, SessionDep
from app.schemas.swipe import SwipeLeftIn, SwipeRightIn
from app.services import favorite_service, swipe_service

router = APIRouter(prefix="/swipes", tags=["swipes"])


@router.post("/right", status_code=204, response_class=Response)
async def swipe_right(body: SwipeRightIn, user: CurrentUser, session: SessionDep) -> Response:
    """Right-swipe «в избранное» (D-18): add to favorites. No hold, item stays in the feed."""
    await favorite_service.add_favorite(session, user_id=user.id, item_id=body.item_id)
    await session.commit()
    return Response(status_code=204)


@router.post("/left", status_code=204, response_class=Response)
async def swipe_left(body: SwipeLeftIn, user: CurrentUser, session: SessionDep) -> Response:
    await swipe_service.skip(session, user_id=user.id, item_id=body.item_id)
    await session.commit()
    return Response(status_code=204)
