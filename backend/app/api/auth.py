"""Auth router — thin. SMS request/verify → JWT. Logic lives in services."""

from __future__ import annotations

from fastapi import APIRouter

from app.api.deps import SessionmakerDep
from app.core.config import get_settings
from app.core.errors import AppError
from app.core.redis import redis
from app.core.security import create_access_token, create_refresh_token
from app.schemas.auth import ConsentPayload, RequestCodeIn, RequestCodeOut, TokenOut, VerifyIn
from app.services import auth_service, legal_service
from app.services.auth_service import ConsentCapture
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


def _enforce_consent(consent: ConsentPayload) -> ConsentCapture:
    """Validate the 152-ФЗ consent (D-28). Required-to-register: phone_pd + age18 + tos.
    geo_pd / trans_border are separable (may be false). Version must match (re-consent on
    bump). 422 with a specific error code on each failure."""
    if consent.version != _settings.consent_version:
        raise AppError(
            "consent_version_mismatch",
            "Обновите приложение, чтобы принять актуальные условия.",
            422,
        )
    if not consent.phone_pd:
        raise AppError("consent_required", "Нужно согласие на обработку персональных данных.", 422)
    if not consent.age18:
        raise AppError("age_required", "Приложение доступно с 18 лет.", 422)
    if not consent.tos:
        raise AppError("tos_required", "Нужно принять условия использования.", 422)
    return ConsentCapture(
        version=consent.version,
        phone_pd=consent.phone_pd,
        geo_pd=consent.geo_pd,
        trans_border=consent.trans_border,
        age18=consent.age18,
        tos=consent.tos,
        platform=consent.platform,
        doc_hash_pp=legal_service.document_hash("privacy"),
        doc_hash_tos=legal_service.document_hash("tos"),
    )


@router.post("/verify", response_model=TokenOut)
async def verify(body: VerifyIn, sm: SessionmakerDep) -> TokenOut:
    capture = _enforce_consent(body.consent)
    await _sms.verify_code(body.phone, body.code)
    user_id, is_new = await auth_service.get_or_create_user(
        sm,
        body.phone,
        signup_bonus=_settings.signup_bonus_points,
        consent=capture,
    )
    return TokenOut(
        access_token=create_access_token(user_id),
        refresh_token=create_refresh_token(user_id),
        is_new_user=is_new,
    )
