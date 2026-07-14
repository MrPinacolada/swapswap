"""Swipe endpoints (D-18 pivot). Right «в избранное» → Favorite (zero-cost, no hold,
no rate-limit); left «мимо» → permanent skip; «Пропущенные» recovery un-skips (D-31).
Thin router; logic in favorite_service / swipe_service. The points brake moved to «Хочу
забрать» (POST /items/{id}/request)."""

from __future__ import annotations

import contextlib

from fastapi import APIRouter, Response

from app.api.deps import CurrentUser, RedisDep, SessionDep, StorageDep
from app.core.config import get_settings
from app.schemas.item import MissedItemRead
from app.schemas.swipe import SwipeLeftIn, SwipeRightIn
from app.services import favorite_service, swipe_service

router = APIRouter(prefix="/swipes", tags=["swipes"])
_settings = get_settings()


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


@router.get("/missed", response_model=list[MissedItemRead])
async def missed(
    user: CurrentUser, session: SessionDep, storage: StorageDep
) -> list[MissedItemRead]:
    """«Пропущенные» (D-31): recent left-swipes on still-ACTIVE items, newest first."""
    rows = await swipe_service.list_missed(
        session,
        user_id=user.id,
        within_hours=_settings.swipe_missed_window_hours,
        limit=_settings.swipe_missed_max,
    )
    return [
        MissedItemRead(
            id=item.id,
            title=item.title,
            photos=[storage.url(item.photos[0])] if item.photos else [],
            price_points=item.price_points or 0,
            condition=item.condition,
            size=item.size,  # D-52
            distance_bucket="neighbor",
            category_name=category_name,
            swiped_left_at=swiped_left_at,
        )
        for item, category_name, swiped_left_at in rows
    ]


@router.post("/missed/{item_id}/reclaim", status_code=204, response_class=Response)
async def reclaim(
    item_id: int, user: CurrentUser, session: SessionDep, redis: RedisDep
) -> Response:
    """Un-skip a recent left-swipe → the item returns to the feed (D-31). No points cost."""
    await swipe_service.reclaim(
        session,
        user_id=user.id,
        item_id=item_id,
        within_hours=_settings.swipe_missed_window_hours,
    )
    await session.commit()
    # Bug #4 (QS-H2): вещь могла попасть в деку explore-картой — тогда она сидит в per-user
    # shown-set и исключается из КАЖДОГО feed-запроса до конца TTL (~1ч), даже после reclaim.
    # Явный SREM: повторный показ после «вернуть» — желаемое поведение, не дубль. Best-effort:
    # Valkey-хиккап не должен ронять уже закоммиченный reclaim (204 в любом случае).
    with contextlib.suppress(Exception):
        await redis.srem(swipe_service.explore_shown_key(user.id), str(item_id))  # type: ignore[misc]
    return Response(status_code=204)
