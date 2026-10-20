"""Event announcement contract (D-49). Backend is the source of truth; mobile mirrors this.

Admin create/update come in as multipart Form fields (optional cover File) — see the router —
so there is no request-body model here; these are the read shapes. `cover_image_url` is the
presigned URL built in the router (the DB holds an opaque S3 key), never the raw key.
"""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel

from app.models.enums import EventStatus

EVENT_TITLE_MAX = 120
EVENT_DESCRIPTION_MAX = 2000
EVENT_ADDRESS_MAX = 300


class EventCard(BaseModel):
    """A row of GET /events/active — the minimum the overlay/banner need. `seen` (per-user,
    server-side) decides first-time full-screen vs banner; the client never guesses it."""

    id: int
    title: str
    cover_image_url: str | None
    city: str
    starts_at: datetime
    ends_at: datetime
    seen: bool
    #: Площадка — публичная (D-49, без обфускации): строка анонса на «Сегодня» (холст `TodayEvent`,
    #: «Кремлёвская, 21 · сб, 14:00»). Необязательное: старые клиенты его не читают.
    address: str | None = None


class EventDetail(BaseModel):
    """The detail screen — public venue info (precise address, D-49). Reachable for
    PUBLISHED/ENDED only; DRAFT/CANCELLED ids 404 (anti-enum)."""

    id: int
    title: str
    description: str | None
    city: str
    address: str
    lat: float
    lon: float
    starts_at: datetime
    ends_at: datetime
    cover_image_url: str | None
    status: EventStatus


class EventAdminRead(BaseModel):
    """Full admin/CRM view (any status), incl. lifecycle timestamps + author."""

    id: int
    title: str
    description: str | None
    city: str
    address: str
    lat: float
    lon: float
    starts_at: datetime
    ends_at: datetime
    cover_image_url: str | None
    status: EventStatus
    published_at: datetime | None
    cancelled_at: datetime | None
    created_by: int | None
    created_at: datetime
    updated_at: datetime
