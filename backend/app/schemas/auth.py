"""Auth contract — phone/code in, tokens out. Source of truth for the mobile TS mirror."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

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
    # D-11: канал доставки кода — мобилка меняет копию подсказки. "voice" = OTPcall (робот
    # диктует код), "flashcall" = звонок-сброс (код = последние цифры входящего номера) —
    # оба с СМС-фолбэком на стороне провайдера; "dev" = код в UI.
    channel: str = "dev"


class EntryConsentIn(BaseModel):
    """SWAP 2.0, волна 1 (§1.1): две галки экрана номера. Пишутся сервером при успешном verify,
    только человеку 2.0 и только когда согласие ему нужно. Хэши документов клиент НЕ шлёт: их
    считает сервер (`legal_service.document_hash`), иначе журнал согласий можно подделать."""

    model_config = ConfigDict(extra="forbid")

    version: str = Field(max_length=32)
    #: «Согласна на обработку персональных данных».
    pd: bool
    #: «Принимаю условия и политику, мне есть 18».
    terms: bool
    platform: Literal["ios", "android"]


class VerifyIn(BaseModel):
    # Старый клиент согласия здесь не шлёт (B-08): вход, потом `POST /users/me/consent`. Клиент 2.0
    # шлёт галки экрана номера в `consent` (волна 1, §1.1); его отсутствие — прежний путь.
    phone: str
    code: str
    consent: EntryConsentIn | None = None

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
    # Fast post-login signal: true → mobile shows the ConsentGate. /users/me is the authoritative
    # source on every later start/reconnect (B-08). True for a new user or a stale consent version.
    consent_required: bool
    # QS-L3 (B-65, D-33 gate: PM=reactivate + legal=proceed-with-safeguards): when the verified
    # phone belongs to a SOFT-DELETED account (within the 30d pre-pseudonymization window),
    # /auth/verify does NOT mint tokens — it returns reactivation_required + a one-shot ticket. The
    # mobile shows an explicit «Восстановить аккаунт?» step (no SILENT reactivation), then POSTs the
    # ticket to /auth/reactivate. On that path access/refresh are empty — the client uses the flag.
    reactivation_required: bool = False
    reactivation_ticket: str | None = None


class ReactivateIn(BaseModel):
    # QS-L3: the one-shot ticket issued by /auth/verify for a soft-deleted account (proves the SMS
    # was just verified). Consuming it restores the account — an explicit, user-confirmed act.
    # Гейт 26.10, M-2: строка клиента уходит ключом в Valkey — потолок длины.
    ticket: str = Field(min_length=16, max_length=128)


class RefreshIn(BaseModel):
    refresh_token: str = Field(min_length=1, max_length=4096)


class LogoutIn(BaseModel):
    """Выход на сервере (гейт 26.10, security M-1): этот refresh больше не обменять; `all` —
    погасить все сессии человека («Выйти на всех устройствах»)."""

    refresh_token: str = Field(min_length=1, max_length=4096)
    all: bool = False


class RefreshOut(BaseModel):
    # B-07: rotation issues a NEW refresh each call. No is_new_user/consent_required here — those
    # are login-time facts; /users/me is authoritative.
    access_token: str
    refresh_token: str
    token_type: str = "bearer"  # noqa: S105 — OAuth token_type label, not a secret


class TgTicketIn(BaseModel):
    # D-73: телефон, для которого уже запрошен код (живая code-сессия — проверяет сервис).
    phone: str

    @field_validator("phone")
    @classmethod
    def _normalize(cls, v: str) -> str:
        return normalize_phone(v)


class TgTicketOut(BaseModel):
    # Только deep-link: ни кода, ни сырого тикета сверх того, что уже в ссылке (BA FR-4).
    deep_link: str
    expires_in: int
