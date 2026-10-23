"""CRM: доступ на 30 дней (SWAP 2.0, волна 6, `24-wave6-spec.md` шаг 5).

Зеркалится вручную в `frontend-admin/src/types.ts`. Суммы, расход в рублях и номера платежей —
только супер-админу: у модератора эти поля `None` (5.2).
"""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field


class AdminPeriodOut(BaseModel):
    id: int
    plan: Literal["basic", "pro"]
    starts_at: datetime
    ends_at: datetime
    ends_at_original: datetime | None
    source: Literal["payment", "upgrade", "comp"]
    state: Literal["live", "ahead", "ended", "revoked"]
    revoke_reason: Literal["refund", "converted", "manual"] | None
    ticket: str | None
    #: Только супер-админу.
    amount_rub: int | None = None
    yookassa_id: str | None = None


class AdminUsageOut(BaseModel):
    """Расход текущего периода по частям, в вызовах (не кредитах)."""

    look: int
    look_total: int
    tryon: int
    tryon_total: int
    stylist: int
    video: int
    mood: int
    #: Только супер-админу: платные вызовы и расход в рублях.
    paid_calls: int | None = None
    spent_rub: float | None = None


class AdminAccessOut(BaseModel):
    user_id: int
    plan: Literal["free", "basic", "pro"]
    period_end: datetime | None
    next_plan: Literal["basic", "pro"] | None
    next_period_end: datetime | None
    tryon_wallet: int
    periods: list[AdminPeriodOut]
    usage: AdminUsageOut | None
    can_manage: bool


class AdminCompIn(BaseModel):
    user_id: int
    plan: Literal["basic", "pro"]
    days: int = Field(ge=1, le=30)
    ticket: str = Field(min_length=3, max_length=64)
    reason: Literal["store_review", "downtime", "support"]


class AdminRefundQuoteOut(BaseModel):
    period_id: int
    yookassa_id: str | None
    price_rub: int
    already_refunded_rub: int
    days_left: float
    paid_calls: int
    spent_rub: float
    amount_rub: int
    full: bool
    # Дни этого Basic ушли в Pro #id: возврат по нему срежет их с Pro (security волны 6, M-A).
    converted_into_id: int | None = None


class AccessRevenueOut(BaseModel):
    product: Literal["basic", "pro", "packs"]
    payments: int
    revenue_rub: int
    refunded_rub: int


class AccessMarginOut(BaseModel):
    plan: Literal["basic", "pro"]
    periods: int
    avg_spend_rub: float
    net_price_rub: float
    margin_rub: float


class AccessMoneyOut(BaseModel):
    month: str
    revenue: list[AccessRevenueOut]
    live_basic: int
    live_pro: int
    paid_ahead: int
    upgrades: int
    ended: int
    renewed: int
    margins: list[AccessMarginOut]
    npd_year: int
    npd_income_rub: int
    npd_limit_rub: int
    npd_pct: float
