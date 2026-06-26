"""User self endpoints: read profile + set district (geo-denied fallback)."""

from __future__ import annotations

from fastapi import APIRouter

from app.api.deps import CurrentUser, SessionDep
from app.core.errors import AppError
from app.schemas.user import UserRead, UserUpdate
from app.services.geo import SUPPORTED_CITIES

router = APIRouter(tags=["users"])


@router.get("/users/me", response_model=UserRead)
async def me(user: CurrentUser) -> UserRead:
    return UserRead.model_validate(user)


@router.patch("/users/me", response_model=UserRead)
async def update_me(body: UserUpdate, user: CurrentUser, session: SessionDep) -> UserRead:
    # Manual geo-fallback is city-level (D-17), server-validated (no arbitrary self-assignment).
    # `district` carries the chosen city for now (the geo column is the feed-scope key).
    if body.district not in SUPPORTED_CITIES:
        raise AppError("invalid_city", "Этот город пока не поддерживается.", 422)
    if body.lat is not None and not -90 <= body.lat <= 90:
        raise AppError("invalid_geo", "Некорректные координаты.", 422)
    if body.lon is not None and not -180 <= body.lon <= 180:
        raise AppError("invalid_geo", "Некорректные координаты.", 422)

    user.district = body.district
    if body.lat is not None:
        user.lat = body.lat
    if body.lon is not None:
        user.lon = body.lon
    await session.commit()  # `user` shares the request session (FastAPI dependency cache)
    return UserRead.model_validate(user)
