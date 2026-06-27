"""Item contract (source of truth for the mobile TS mirror)."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict

from app.models.enums import ItemCondition, ItemStatus, ItemType
from app.services.moderation import RejectionReason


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


class MissedItemRead(FeedItemRead):
    """A recently left-swiped item shown in «Пропущенные» (D-31) + when it was skipped."""

    swiped_left_at: datetime


# ───────────── manual moderation queue (D-27, moderator-only) ─────────────


class ModerationQueueItem(BaseModel):
    """A NEEDS_REVIEW item shown to a moderator. `condition` is intentionally absent —
    it is the moderator's call (D-02 price driver)."""

    id: int
    title: str
    category_id: int
    photos: list[str]  # presigned URLs
    confidence_category: float | None
    confidence_condition: float | None
    moderation_meta: dict[str, Any] | None
    resubmit_count: int
    created_at: datetime


class ManualApproveIn(BaseModel):
    condition: ItemCondition  # moderator sets it explicitly (drives the price, D-02)
    category_id: int  # confirm or correct the submitted category


class ManualRejectIn(BaseModel):
    reason: RejectionReason  # one of the 3 enumerated reasons


class ItemModerationActionResult(BaseModel):
    id: int
    status: ItemStatus
    price_points: int | None = None
    rejected_reason: str | None = None
