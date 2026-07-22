"""Wardrobe contract (D-66). `photo` is the effective display URL (cutout when ready, else the
original); `bg_status` drives the «убираем фон…» skeleton on the client."""

from __future__ import annotations

from pydantic import BaseModel, Field

from app.models.enums import BgStatus, LookSlot, WardrobeDisplayMode, WardrobeSourceType


class WardrobeItemRead(BaseModel):
    id: int
    source_type: WardrobeSourceType
    item_id: int | None = None  # provenance (FEED_ITEM); None for OWN
    title: str | None = None
    group_key: str | None = None
    bg_status: BgStatus
    display_mode: WardrobeDisplayMode
    has_cutout: bool  # a real cutout exists (≠ original) → the «Без фона / Оригинал» toggle is live
    photo: str  # effective display URL per display_mode + bg_status


class AddFeedItemIn(BaseModel):
    item_id: int


class SetGroupIn(BaseModel):
    group_key: str = Field(min_length=1, max_length=32)


class SetDisplayModeIn(BaseModel):
    display_mode: WardrobeDisplayMode


class LookItemRead(BaseModel):
    slot: LookSlot
    item: WardrobeItemRead


class LookRead(BaseModel):
    id: int
    title: str | None = None
    items: list[LookItemRead]


class CreateLookIn(BaseModel):
    title: str | None = Field(default=None, max_length=120)


class RenameLookIn(BaseModel):
    title: str | None = Field(default=None, max_length=120)


class SetLookItemIn(BaseModel):
    wardrobe_item_id: int
    slot: LookSlot
