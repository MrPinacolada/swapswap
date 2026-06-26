"""Item contract (source of truth for the mobile TS mirror)."""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict

from app.models.enums import ItemCondition, ItemStatus, ItemType


class ItemRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    owner_id: int
    type: ItemType
    category_id: int
    condition: ItemCondition | None
    price_points: int | None
    photos: list[str]  # presigned URLs in API responses (keys in the DB)
    title: str
    description: str | None
    status: ItemStatus
    rejected_reason: str | None
    district: str | None
    created_at: datetime


class FeedItemRead(BaseModel):
    """Feed card — NO raw lat/lon (privacy, D-03 / 152-ФЗ); only distance_bucket."""

    id: int
    title: str
    photos: list[str]  # presigned URLs (card uses photos[0])
    price_points: int
    condition: ItemCondition | None
    distance_bucket: str  # "own" | "neighbor"
    category_name: str
