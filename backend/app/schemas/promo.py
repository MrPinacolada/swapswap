"""D-151 / D-166: промокоды на баллы — контракт (источник правды для mobile и frontend-admin)."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints


class PromoRedeemIn(BaseModel):
    # 32 с запасом на дефисы/пробелы вокруг 12 значащих символов; нормализация — на сервере.
    code: str = Field(min_length=1, max_length=32)


class PromoRedeemOut(BaseModel):
    points: int
    balance: int


class PromoCreateIn(BaseModel):
    # Верхняя граница — `promo_code_max_points` из конфига, проверяется в роутере.
    points: int = Field(ge=1)


class PromoCreatedOut(BaseModel):
    id: int
    code: str  # ПОЛНЫЙ код XXXX-XXXX-XXXX — существует только в этом ответе
    last4: str
    points: int
    expires_at: datetime
    created_at: datetime


class PromoCodeRow(BaseModel):
    id: int
    last4: str
    points: int
    status: Literal["active", "redeemed", "revoked", "expired"]
    created_at: datetime
    created_by_name: str | None
    expires_at: datetime
    redeemed_at: datetime | None
    redeemed_by_id: int | None
    redeemed_by_name: str | None
    revoked_at: datetime | None


class PromoCodeListOut(BaseModel):
    items: list[PromoCodeRow]
    total: int
    today_emitted: int  # Σ погашений за московские сутки
    daily_cap: int
    enabled: bool


# ---- D-166: промокоды для листовок ----------------------------------------------------------


class PromoCampaignCreateIn(BaseModel):
    # Код не задаётся: только генерация (security 29.09, M-3). Лишние поля — 422.
    model_config = ConfigDict(extra="forbid")

    label: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]
    # Верхняя граница — `promo_code_max_points` из конфига, проверяется в роутере.
    points: int = Field(ge=1)
    # Границы = `promo_campaign_service.MAX_TTL_DAYS` / `MAX_REDEMPTIONS` (и CHECK в БД).
    expires_in_days: int = Field(default=90, ge=1, le=365)
    max_redemptions: int = Field(ge=1, le=1000)
    # Не больше `max_redemptions` — проверяется в роутере. Не задано — 30, но не больше
    # потолка кода.
    daily_max_redemptions: int | None = Field(default=None, ge=1, le=1000)


class PromoCampaignCreatedOut(BaseModel):
    id: int
    code: str  # ПОЛНЫЙ код XXXX-XXXX-XXXX
    last4: str
    label: str
    points: int
    expires_at: datetime
    max_redemptions: int
    daily_max_redemptions: int
    created_at: datetime


class PromoCampaignRow(BaseModel):
    id: int
    label: str
    last4: str
    points: int
    status: Literal["active", "exhausted", "expired", "revoked"]
    created_at: datetime
    created_by_name: str | None
    expires_at: datetime
    max_redemptions: int
    daily_max_redemptions: int
    redemptions_count: int
    today_redemptions: int
    emitted_points: int  # номинал × погашения
    revoked_at: datetime | None


class PromoCampaignListOut(BaseModel):
    items: list[PromoCampaignRow]
    total: int
    today_emitted: int  # Σ погашений всех кампаний за московские сутки
    daily_cap: int
    enabled: bool


class PromoCampaignCodeOut(BaseModel):
    code: str


class PromoCampaignRedemptionRow(BaseModel):
    user_id: int | None
    user_name: str | None
    points: int
    created_at: datetime


class PromoCampaignRedemptionListOut(BaseModel):
    items: list[PromoCampaignRedemptionRow]
    total: int
