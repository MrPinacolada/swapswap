"""D-139 (draft): контракт инвайтов и именных учёток операторов CRM (часть B).

Токен инвайта фигурирует ровно в двух местах: в ответе на создание (`InviteCreated.token`,
один раз) и в теле публичных POST (`InviteTokenIn`, `InviteAcceptIn`) — никогда в path/query.
"""

from __future__ import annotations

import re
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator

from app.core.security import PASSWORD_MAX_LEN, check_password_policy
from app.models.admin_account import DISPLAY_NAME_MAX_LEN, LOGIN_MAX_LEN
from app.models.admin_invite import LABEL_MAX_LEN

# R-16: нижний регистр ДО любого сравнения; из одних цифр — нельзя (см. `ADMIN_PHONE_PREFIX`).
_LOGIN_RE = re.compile(rf"^[a-z0-9_.-]{{3,{LOGIN_MAX_LEN}}}$")
RESERVED_LOGINS = frozenset({"admin", "root", "swap", "seed", "pseudo", "purged"})

InviteStatus = Literal["pending", "used", "expired", "revoked"]


def normalize_login(raw: str) -> str:
    login = raw.strip().lower()
    if not _LOGIN_RE.match(login):
        raise ValueError(
            f"Логин: 3–{LOGIN_MAX_LEN} символов, только a-z, 0-9, точка, дефис, подчёркивание."
        )
    if login.isdigit():
        raise ValueError("Логин не может состоять из одних цифр.")
    if login in RESERVED_LOGINS:
        raise ValueError("Этот логин зарезервирован.")
    return login


# ---- Инвайты ---------------------------------------------------------------------------------


class InviteCreateIn(BaseModel):
    # R-10: имя человека, не контакт — попадает в `reason` журнала на 3 года.
    label: str = Field(min_length=1, max_length=LABEL_MAX_LEN)

    @field_validator("label")
    @classmethod
    def _strip(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("Подпись пустая.")
        # R-10 (security L-3): подпись живёт в `admin_audit_log.reason` 3 года — телефон или
        # почта там ни к чему. Семь и больше цифр (с любыми разделителями) — уже номер.
        if "@" in v or len(re.sub(r"\D", "", v)) >= 7:
            raise ValueError("Имя человека, не контакт: без телефона и почты.")
        return v


class InviteCreated(BaseModel):
    """Единственное место, где токен уходит наружу. Ссылка на фронте: `/invite#<token>`."""

    id: int
    label: str
    token: str
    expires_at: datetime
    account_id: int | None = None


class InviteOut(BaseModel):
    """Список — без токена и без хеша (R-2)."""

    id: int
    label: str
    created_by: int | None
    created_at: datetime
    expires_at: datetime
    used_at: datetime | None
    used_by_account_id: int | None
    revoked_at: datetime | None
    account_id: int | None
    status: InviteStatus


class InviteTokenIn(BaseModel):
    # token_urlsafe(32) — 43 символа; потолок с запасом, но не «любой размер».
    token: str = Field(min_length=16, max_length=128)


class InvitePreviewOut(BaseModel):
    label: str
    expires_at: datetime
    login: str | None = None  # re-enroll: логин фиксирован
    consent_version: str


class InviteAcceptIn(BaseModel):
    token: str = Field(min_length=16, max_length=128)
    login: str = Field(max_length=64)
    display_name: str = Field(min_length=1, max_length=DISPLAY_NAME_MAX_LEN)
    password: str = Field(max_length=PASSWORD_MAX_LEN * 2)  # до NFKC; точная длина — в политике
    # Legal-гейт 03 п. 1: чекбокс не преддефолтный, отказ = форма не сабмитится. На бэке —
    # `Literal[True]`: `False` и отсутствие поля равно невалидны.
    consent: Literal[True]

    @field_validator("login")
    @classmethod
    def _login(cls, v: str) -> str:
        return normalize_login(v)

    @field_validator("display_name")
    @classmethod
    def _name(cls, v: str) -> str:
        v = " ".join(v.split())
        if not v:
            raise ValueError("Имя пустое.")
        return v

    @model_validator(mode="after")
    def _password_policy(self) -> InviteAcceptIn:
        # R-14: сообщение НЕ повторяет пароль (ValueError → 422 с текстом).
        self.password = check_password_policy(
            self.password, login=self.login, display_name=self.display_name
        )
        return self


class InviteAcceptOut(BaseModel):
    """Форма `AdminTokenOut` + флаг обязательной регистрации ключа (R-51)."""

    access_token: str
    mfa_required: bool = False
    pending_token: str | None = None
    must_enroll_passkey: bool = True


# ---- Учётки ----------------------------------------------------------------------------------


class AccountOut(BaseModel):
    id: int
    user_id: int
    login: str
    display_name: str
    created_at: datetime
    invited_by: int | None
    invite_id: int | None
    disabled_at: datetime | None
    # False после reset: пароля нет, учётка ждёт повторного инвайта.
    password_set: bool
    consent_version: str
    consent_at: datetime
    last_login_at: datetime | None
    last_login_ip: str | None
    passkeys_enabled_count: int
    # «Ключа нет с …» (UX 04): null, когда ключ есть.
    no_passkey_since: datetime | None


class AccountResetOut(BaseModel):
    account: AccountOut
    invite: InviteCreated


class AdminMeOut(BaseModel):
    """R-25: единственный источник правды для фронта о роли и состоянии второго фактора.
    `amr` — из токена; остальное — из БД на каждый запрос."""

    user_id: int
    display_name: str
    login: str | None
    is_superadmin: bool
    mfa_required: bool
    passkeys_enabled_count: int
    amr: list[str]
    must_enroll_passkey: bool
    # Волна 7 (4.2): линия Даром жива — CRM показывает её разделы. Закрывает сервер, это вид.
    darom_enabled: bool = True
