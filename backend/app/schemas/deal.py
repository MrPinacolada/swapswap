"""Deal contract (D-18..D-23). Backend is the source of truth; mobile mirrors this."""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel

from app.models.enums import DealStatus


class DealRead(BaseModel):
    id: int
    item_id: int
    giver_id: int
    receiver_id: int
    status: DealStatus
    accepted_at: datetime | None = None
