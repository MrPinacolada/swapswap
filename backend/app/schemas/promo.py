"""D-151: промокоды на баллы — контракт (источник правды для mobile и frontend-admin)."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field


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
