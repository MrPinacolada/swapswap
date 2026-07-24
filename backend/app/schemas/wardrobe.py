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
    # FEED_ITEM the owner GAVE away (was giver + source Item HANDED_OVER) → grey + «Отдана»
    # (wardrobe.md §7.4). OWN / receiver-side / non-terminal → False.
    given_away: bool = False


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
    # §4.1: последний результат примерки цепочкой (presigned на чтении; None — не примеряли).
    # failed_slot != None — кадр частичный: этот слот надеть не вышло.
    tryon_result_url: str | None = None
    tryon_failed_slot: LookSlot | None = None


class CreateLookIn(BaseModel):
    title: str | None = Field(default=None, max_length=120)


class RenameLookIn(BaseModel):
    title: str | None = Field(default=None, max_length=120)


class SetLookItemIn(BaseModel):
    wardrobe_item_id: int
    slot: LookSlot


class LookTryOnAccepted(BaseModel):
    """202 на постановку цепочки примерки образа (§4.1): результат приедет по WS
    (`look:tryon_step` → `look:tryon_done`/`look:tryon_partial`/`look:tryon_failed`)."""

    steps: list[LookSlot]  # порядок проходов (от тела наружу)
    total: int
    promo: bool  # промо-запуск — бесплатный, счётчик не тратится
    free_looks_left: int  # ДО этого запуска (списание — только по успеху, в воркере)
