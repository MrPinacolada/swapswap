"""Deal + chat contract (D-18..D-25). Backend is the source of truth; mobile mirrors this."""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict, field_validator

from app.models.enums import DealStatus

CHAT_TEXT_MAX = 2000


class DealRead(BaseModel):
    """One deal. `item_title` / `item_photo_url` are populated only by the list endpoint
    (GET /deals, joined Item) — they stay None on action responses where the client
    already holds the item context (accept/decline/confirm/dispute)."""

    id: int
    item_id: int
    giver_id: int
    receiver_id: int
    status: DealStatus
    accepted_at: datetime | None = None
    giver_confirmed_at: datetime | None = None
    receiver_confirmed_at: datetime | None = None
    disputed_at: datetime | None = None
    item_title: str | None = None
    item_photo_url: str | None = None


class ChatMessageRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    sender_id: int | None  # None = platform system message (D-25)
    text: str
    created_at: datetime


class ChatMessageCreate(BaseModel):
    text: str

    @field_validator("text")
    @classmethod
    def _clean(cls, v: str) -> str:
        cleaned = v.strip()
        if not 1 <= len(cleaned) <= CHAT_TEXT_MAX:
            raise ValueError(f"Сообщение: от 1 до {CHAT_TEXT_MAX} символов.")
        return cleaned
