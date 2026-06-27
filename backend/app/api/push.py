"""Push device-token registration (D-30). Upsert one token per (user, platform). The token
is a pseudonymous routing id; pushes carry event_type + entity_id only (no PD)."""

from __future__ import annotations

from fastapi import APIRouter, Response
from pydantic import BaseModel, field_validator
from sqlalchemy import func
from sqlalchemy.dialects.postgresql import insert as pg_insert

from app.api.deps import CurrentUser, SessionDep
from app.core.errors import AppError
from app.models.device_token import DeviceToken

router = APIRouter(prefix="/push", tags=["push"])

_PLATFORMS = {"rustore", "fcm", "ios"}


class PushRegisterIn(BaseModel):
    device_token: str
    platform: str  # rustore | fcm | ios

    @field_validator("platform")
    @classmethod
    def _platform(cls, v: str) -> str:
        if v not in _PLATFORMS:
            raise ValueError("platform must be one of rustore | fcm | ios")
        return v

    @field_validator("device_token")
    @classmethod
    def _token(cls, v: str) -> str:
        v = v.strip()
        if not 1 <= len(v) <= 500:
            raise ValueError("device_token length 1..500")
        return v


@router.post("/register", status_code=204, response_class=Response)
async def register(body: PushRegisterIn, user: CurrentUser, session: SessionDep) -> Response:
    """Idempotent upsert: re-registering (token rotation on reinstall) updates in place."""
    if not body.device_token:
        raise AppError("invalid_token", "Пустой токен.", 422)
    await session.execute(
        pg_insert(DeviceToken)
        .values(user_id=user.id, token=body.device_token, platform=body.platform)
        .on_conflict_do_update(
            constraint="uq_device_token_user_platform",
            set_={"token": body.device_token, "updated_at": func.now()},
        )
    )
    await session.commit()
    return Response(status_code=204)
