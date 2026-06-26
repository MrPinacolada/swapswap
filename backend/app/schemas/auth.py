"""Auth contract — phone/code in, tokens out. Source of truth for the mobile TS mirror."""

from __future__ import annotations

from pydantic import BaseModel, field_validator

from app.services.sms_service import normalize_phone


class RequestCodeIn(BaseModel):
    phone: str

    @field_validator("phone")
    @classmethod
    def _normalize(cls, v: str) -> str:
        return normalize_phone(v)


class RequestCodeOut(BaseModel):
    resend_in: int
    dev_code: str | None = None  # populated ONLY in SMS dev mode (D-11); never in prod


class VerifyIn(BaseModel):
    phone: str
    code: str

    @field_validator("phone")
    @classmethod
    def _normalize(cls, v: str) -> str:
        return normalize_phone(v)

    @field_validator("code")
    @classmethod
    def _digits(cls, v: str) -> str:
        v = v.strip()
        if not v.isdigit():
            raise ValueError("Код должен состоять из цифр.")
        return v


class TokenOut(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"  # noqa: S105 — not a secret, the OAuth token_type label
    is_new_user: bool
