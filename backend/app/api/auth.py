"""Auth router — thin. SMS request/verify → JWT. Logic lives in services."""

from __future__ import annotations

from fastapi import APIRouter

from app.core.config import get_settings
from app.core.db import SessionFactory
from app.core.redis import redis
from app.core.security import create_access_token, create_refresh_token
from app.schemas.auth import RequestCodeIn, RequestCodeOut, TokenOut, VerifyIn
from app.services import auth_service
from app.services.sms_service import DevSmsProvider, SmsProvider, SmsService

router = APIRouter(prefix="/auth", tags=["auth"])
_settings = get_settings()


def _build_sms_provider() -> SmsProvider:
    # Real RF gateway lands behind this same interface later (D-11). Dev-only for now.
    return DevSmsProvider()


_sms = SmsService(redis, _build_sms_provider(), _settings)


@router.post("/request-code", response_model=RequestCodeOut)
async def request_code(body: RequestCodeIn) -> RequestCodeOut:
    code, resend_in = await _sms.request_code(body.phone)
    # D-11: surface the code only in dev mode (config prod-guard forbids dev mode in prod).
    return RequestCodeOut(resend_in=resend_in, dev_code=code if _settings.sms_dev_mode else None)


@router.post("/verify", response_model=TokenOut)
async def verify(body: VerifyIn) -> TokenOut:
    await _sms.verify_code(body.phone, body.code)
    user_id, is_new = await auth_service.get_or_create_user(
        SessionFactory,
        body.phone,
        signup_bonus=_settings.signup_bonus_points,
        consent_version=_settings.consent_version,
    )
    return TokenOut(
        access_token=create_access_token(user_id),
        refresh_token=create_refresh_token(user_id),
        is_new_user=is_new,
    )
