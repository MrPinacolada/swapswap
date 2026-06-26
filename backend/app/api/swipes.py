"""Swipe endpoints. Right «беру» holds points (rate-limited, D-04); left «мимо» skips.

Thin router (CLAUDE.md §3): atomicity + the state machine live in interest_service, which
opens its own transaction via the session factory (not the request session).
"""

from __future__ import annotations

from fastapi import APIRouter, Request, Response

from app.api.deps import CurrentUser, RedisDep, SessionmakerDep
from app.core.config import get_settings
from app.core.ratelimit import enforce_swipe_right
from app.schemas.interest import InterestRead, SwipeLeftIn, SwipeRightIn
from app.services import interest_service
from app.ws.manager import manager

router = APIRouter(prefix="/swipes", tags=["swipes"])
_settings = get_settings()


def _client_ip(request: Request) -> str:
    # Direct peer. In prod behind nginx, run uvicorn --proxy-headers so this is the real client.
    return request.client.host if request.client else "unknown"


@router.post("/right", response_model=InterestRead)
async def swipe_right(
    body: SwipeRightIn, user: CurrentUser, request: Request, sm: SessionmakerDep, redis: RedisDep
) -> InterestRead:
    await enforce_swipe_right(redis, _settings, user_id=user.id, ip=_client_ip(request))
    view = await interest_service.swipe_right(sm, user_id=user.id, item_id=body.item_id)
    # Realtime nudge to the giver — post-commit, best-effort (REST stays the source of truth).
    await manager.send_to_user(
        view.owner_id,
        {"type": "interest:created", "item_id": view.item_id, "count": view.active_count},
    )
    return InterestRead.from_view(view)


@router.post("/left", status_code=204, response_class=Response)
async def swipe_left(body: SwipeLeftIn, user: CurrentUser, sm: SessionmakerDep) -> Response:
    await interest_service.swipe_left(sm, user_id=user.id, item_id=body.item_id)
    return Response(status_code=204)
