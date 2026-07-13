"""Auth router — thin. SMS request/verify → JWT. Logic lives in services."""

from __future__ import annotations

from fastapi import APIRouter, Request

from app.api.deps import RedisDep, SessionmakerDep
from app.core.config import get_settings
from app.core.ratelimit import Window, client_ip, enforce
from app.core.redis import redis
from app.core.security import create_access_token, create_refresh_token
from app.schemas.auth import (
    RefreshIn,
    RefreshOut,
    RequestCodeIn,
    RequestCodeOut,
    TokenOut,
    VerifyIn,
)
from app.services import auth_service
from app.services.sms_service import DevSmsProvider, SmsProvider, SmsService

router = APIRouter(prefix="/auth", tags=["auth"])
_settings = get_settings()


def _build_sms_provider() -> SmsProvider:
    # Real RF gateway lands behind this same interface later (D-11). Dev-only for now.
    return DevSmsProvider()


_sms = SmsService(redis, _build_sms_provider(), _settings)


@router.post("/request-code", response_model=RequestCodeOut)
async def request_code(body: RequestCodeIn, request: Request, redis: RedisDep) -> RequestCodeOut:
    # QS-M2 (B-65): per-IP cap — the per-phone cooldown/daily-cap can't stop one host walking many
    # victims' numbers (SMS-pumping). Sits ahead of the per-phone guards in sms_service.
    ip = client_ip(request, _settings)
    await enforce(
        redis,
        [
            Window(
                f"rl:reqcode:ip:{ip}",
                _settings.auth_reqcode_ip_per_window,
                _settings.auth_reqcode_ip_window_sec,
            )
        ],
    )
    code, resend_in = await _sms.request_code(body.phone)
    # D-11: surface the code only in dev mode (config prod-guard forbids dev mode in prod).
    return RequestCodeOut(resend_in=resend_in, dev_code=code if _settings.sms_dev_mode else None)


@router.post("/verify", response_model=TokenOut)
async def verify(body: VerifyIn, sm: SessionmakerDep) -> TokenOut:
    # Authenticate first; 152-ФЗ consent is captured post-login (B-08) via POST /users/me/consent.
    await _sms.verify_code(body.phone, body.code)
    user_id, is_new, consent_required = await auth_service.get_or_create_user(
        sm,
        body.phone,
        signup_bonus=_settings.signup_bonus_points,
        consent_version=_settings.consent_version,
    )
    token_version = await auth_service.get_token_version(sm, user_id)
    return TokenOut(
        access_token=create_access_token(user_id),
        refresh_token=create_refresh_token(user_id, token_version=token_version),
        is_new_user=is_new,
        consent_required=consent_required,
    )


@router.post("/refresh", response_model=RefreshOut)
async def refresh(
    body: RefreshIn, request: Request, sm: SessionmakerDep, redis: RedisDep
) -> RefreshOut:
    """B-07: redeem a refresh token for a new access (+ rotated refresh). Per-IP rate-limited
    (DoS / secret brute-force). Reuse of a rotated token revokes the family (401 token_reuse)."""
    ip = client_ip(request, _settings)  # QS-M1: proxy-aware
    await enforce(
        redis,
        [
            Window(
                f"rl:refresh:ip:{ip}",
                _settings.auth_refresh_ip_per_window,
                _settings.auth_refresh_ip_window_sec,
            )
        ],
    )
    access, new_refresh = await auth_service.rotate_refresh(sm, redis, body.refresh_token)
    return RefreshOut(access_token=access, refresh_token=new_refresh)
