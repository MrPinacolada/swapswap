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
    condition: ItemCondition | None  # B-05: effective (priced) condition
    price_points: int | None
    photos: list[str]  # presigned URLs in API responses (keys in the DB)
    title: str
    description: str | None
    # B-05: neuro defect tags + optional user note (shown to the receiver, descriptive only).
    defect_flags: list[str] | None = None
    condition_note: str | None = None
    status: ItemStatus
    rejected_reason: str | None
    # B-53: machine-readable reject reason (RejectionReason value) — the card branches on it.
    rejected_reason_code: str | None = None
    # B-53: sanitized tap-chip labels for AMBIGUOUS_MULTIPLE («какую вещь отдаёшь?»), else [].
    clarify_options: list[str] = []
    # D-44: for CATEGORY_MISMATCH — the type-group the moderator detected (e.g. "OUTERWEAR"), so
    # the card can say «похоже, это X» + pre-scroll the picker. None otherwise.
    suggested_group: str | None = None
    # B-53: attempts the owner still has (item_max_resubmits − resubmit_count).
    resubmits_left: int | None = None
    # B-55: Airbnb-style location. The true lat/lon is NEVER serialized — only the obfuscated
    # circle (approx_* filled iff has_precise_location). Stable per item (not per request).
    has_precise_location: bool = False
    approx_lat: float | None = None
    approx_lon: float | None = None
    approx_radius_m: int | None = None
    district: str | None
    created_at: datetime


class FeedItemRead(BaseModel):
    """Feed card — NO raw lat/lon (privacy, D-03 / 152-ФЗ); only distance_bucket."""

    id: int
    title: str
    photos: list[str]  # all presigned URLs (B-14: card does tap-nav across them)
    price_points: int
    condition: ItemCondition | None
    # B-05: defect tags + note help the receiver decide before a personal pickup (UX-4).
    defect_flags: list[str] = []
    condition_note: str | None = None
    distance_bucket: str  # "own" | "neighbor"
    category_name: str
    # D-44 type-group of the item — the card uses it to gate the try-on icon to fit-relevant
    # groups (TOPS/BOTTOMS/DRESSES/OUTERWEAR/SWIMWEAR), hidden for FOOTWEAR/BAGS/ACCESSORIES (D-46).
    group_key: str | None = None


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
    declared_condition: ItemCondition | None  # B-05: what the user claimed (moderator context)
    confidence_category: float | None
    confidence_condition: float | None
    moderation_meta: dict[str, Any] | None
    resubmit_count: int
    created_at: datetime


class ManualApproveIn(BaseModel):
    condition: ItemCondition  # moderator sets it explicitly (drives the price, D-02)
    category_id: int  # confirm or correct the submitted category


class ManualRejectIn(BaseModel):
    reason: RejectionReason  # one of the 4 enumerated reasons (B-53 added AMBIGUOUS_MULTIPLE)


class ItemModerationActionResult(BaseModel):
    id: int
    status: ItemStatus
    price_points: int | None = None
    rejected_reason: str | None = None
