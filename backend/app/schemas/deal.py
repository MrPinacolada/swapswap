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
    # Populated by the list endpoint (joined Deal.created_at) so a REQUESTED row can show the
    # «осталось ~Xч» accept-window countdown (D-39); None on action responses (client has context).
    created_at: datetime | None = None


class IncomingRequester(BaseModel):
    """The requester's trust-profile the giver vets before accepting (D-13). Mirrors the
    `requester` object on the deal:requested WS event so the mobile accept-card consumes both.
    `deal_count` = the requester's COMPLETED deals → rendered «★ 4.8 (N сделок)» (D-13)."""

    id: int
    name: str | None
    avatar_url: str | None  # presigned in the endpoint
    rating: float
    deal_count: int


class IncomingRequestRead(BaseModel):
    """A pending «Хочу забрать» on one of MY items (A, B-16). Fetched on (re)connect so the
    accept-card surfaces requests that arrived while offline (WS is live-only; push is D-10).
    `created_at` drives the «осталось ~Xч» accept-window countdown (D-39)."""

    deal_id: int
    item_id: int
    item_title: str
    created_at: datetime
    requester: IncomingRequester


class CounterpartyProfile(BaseModel):
    """Public profile of the OTHER deal participant, shown in the deal/chat so both sides know who
    they're meeting before the in-person handover (D-40). STRICT whitelist — never «User minus
    phone» — so a future User column can't leak (legal must-have, 152-ФЗ ст.5 ч.5 minimization).
    Exposed ONLY to the deal's participants, ONLY on AGREED/GIVER_CONFIRMED/DISPUTED/COMPLETED.
    `deal_count` = the partner's COMPLETED deals (D-13); NO bio / phone / geo / consent. When the
    partner soft-deleted their account, name/avatar are null and `is_deleted` is true (D-33)."""

    id: int
    name: str | None
    # D-48: pre-declined FIRST name (падежи) for warm copy — «Написать {dative}» / «у {genitive}» /
    # «с {instrumental}». NULL when the name can't be declined confidently → client uses `name`.
    name_dative: str | None = None
    name_genitive: str | None = None
    name_instrumental: str | None = None
    avatar_url: str | None  # presigned in the endpoint
    rating: float
    deal_count: int
    is_deleted: bool


class ChatMessageRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    sender_id: int | None  # None = platform system message (D-25)
    text: str
    created_at: datetime


class ReceiverConfirmIn(BaseModel):
    """D-54: необязательный ответ получателя при «Я забрала». None = старый клиент/пропустил —
    подтверждение работает как раньше (обратная совместимость обязательна)."""

    condition_ok: bool | None = None


class ChatMessageCreate(BaseModel):
    text: str

    @field_validator("text")
    @classmethod
    def _clean(cls, v: str) -> str:
        cleaned = v.strip()
        if not 1 <= len(cleaned) <= CHAT_TEXT_MAX:
            raise ValueError(f"Сообщение: от 1 до {CHAT_TEXT_MAX} символов.")
        return cleaned
