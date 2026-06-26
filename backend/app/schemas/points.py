"""Points contract — balance + ledger rows."""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict

from app.models.enums import PointsTxType


class BalanceRead(BaseModel):
    balance: int


class PointsTransactionRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    type: PointsTxType
    amount: int
    related_item_id: int | None
    related_interest_id: int | None
    created_at: datetime
