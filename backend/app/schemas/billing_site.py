"""Контракт страницы оплаты на сайте `/pay` (SWAP 2.0, волна 6, `24-wave6-spec.md` шаг 4).

Зеркалится вручную в `frontend-landing/src/lib/billing.ts`. Денег здесь нет, кроме того, что и
так на публичной витрине: цены и состав — `GET /billing/products`.
"""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field, field_validator

from app.services.sms_service import normalize_phone


class _Phone(BaseModel):
    phone: str

    @field_validator("phone")
    @classmethod
    def _normalize(cls, v: str) -> str:
        return normalize_phone(v)


class SiteCodeIn(_Phone):
    """Код в привязанный Telegram (основная кнопка) или звонком. Ответ одинаковый, есть у номера
    бот или нет (решение 4.8)."""

    via: Literal["telegram", "call"]


class SiteCodeOut(BaseModel):
    resend_in: int
    channel: Literal["telegram", "voice", "flashcall", "dev"]
    dev_code: str | None = None  # только в SMS dev mode, только для звонка


class SiteSessionIn(_Phone):
    code: str = Field(min_length=4, max_length=8)


class SiteAccountOut(BaseModel):
    """Подтверждение аккаунта перед оплатой (ux, гейт 12): имя, маска номера, доступ."""

    name: str | None
    phone_mask: str
    plan: Literal["free", "basic", "pro"]
    period_end: datetime | None
    next_plan: Literal["basic", "pro"] | None
    next_starts_at: datetime | None
    next_period_end: datetime | None
    can_buy_ahead: bool
    tryon_balance: int


class SiteSessionOut(BaseModel):
    #: Токен оплаты: 15 минут, только касса этого аккаунта. Сайт держит его в памяти.
    pay_token: str
    account: SiteAccountOut
