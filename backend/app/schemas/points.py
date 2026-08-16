"""Points contract — balance + ledger rows."""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict

from app.models.enums import PointsTxType


class BalanceRead(BaseModel):
    balance: int  # = available; kept for the Sprint 1 client contract (Profile)
    available: int  # spendable now (Σ ledger)
    held: int  # frozen by a live Deal (AGREED / GIVER_CONFIRMED), D-18
    committed: int  # D-97: reserved by live REQUESTED requests (no HOLD yet, but request-gated)


class PointsTransactionRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    type: PointsTxType
    amount: int
    related_item_id: int | None
    related_interest_id: int | None
    created_at: datetime
