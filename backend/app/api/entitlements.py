"""SWAP 2.0, волна 0 (§2.2): что человеку положено по тарифу и сколько осталось.

Тот же блок едет в `GET /users/me` (`features`), здесь — целиком, для обновления после оплаты.
"""

from __future__ import annotations

from fastapi import APIRouter

from app.api.deps import (
    CurrentUser,
    RedisDep,
    SessionDep,
    SessionmakerDep,
)
from app.core.config import get_settings
from app.schemas.features import Features
from app.services import entitlements_view

router = APIRouter(tags=["new-accent"])


@router.get("/me/entitlements", response_model=Features)
async def my_entitlements(
    user: CurrentUser, session: SessionDep, redis: RedisDep, sm: SessionmakerDep
) -> Features:
    return await entitlements_view.build(session, redis, sm, get_settings(), user)
