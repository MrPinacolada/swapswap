"""Interest / swipe contract. Backend is the source of truth; mobile mirrors this."""

from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING

from pydantic import BaseModel

from app.models.enums import InterestStatus

if TYPE_CHECKING:
    from app.services.interest_service import InterestView


class BalanceDetail(BaseModel):
    available: int  # spendable now (Σ ledger)
    held: int  # frozen by ACTIVE interests


class SwipeRightIn(BaseModel):
    item_id: int


class SwipeLeftIn(BaseModel):
    item_id: int


class InterestRead(BaseModel):
    id: int
    item_id: int
    status: InterestStatus
    price_points: int
    created_at: datetime
    balance: BalanceDetail  # post-mutation balance so the client header updates in one round-trip

    @classmethod
    def from_view(cls, view: InterestView) -> InterestRead:
        return cls(
            id=view.id,
            item_id=view.item_id,
            status=view.status,
            price_points=view.price_points,
            created_at=view.created_at,
            balance=BalanceDetail(available=view.available, held=view.held),
        )
