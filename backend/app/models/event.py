"""Event — an admin-published offline-swap announcement (D-49). NOT user-generated:
only moderators create these; users see them as an announcement (first time full-screen,
then a Feed banner). Status machine: DRAFT → PUBLISHED → ENDED / CANCELLED.

EventSeen is the server-side per-user seen-state — the source of truth for
overlay-vs-banner (it must survive reinstall / a second device, unlike the in-memory
signature-moment dedupe). Address is PRECISE (a public, admin-curated venue) — no D-43
obfuscation, unlike an item's private pickup pin.
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import BigInteger, DateTime, Enum, Float, ForeignKey, Index, String, func
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, IdCreatedMixin
from app.models.enums import EventStatus


class Event(Base, IdCreatedMixin):
    __tablename__ = "events"

    title: Mapped[str] = mapped_column(String(120), nullable=False)
    description: Mapped[str | None] = mapped_column(String(2000))
    # City must come from the SAME canonical set as the onboarding picker (D-17), else
    # Event.city never matches User.city and the announcement reaches no one (CRM form FR).
    city: Mapped[str] = mapped_column(String(80), index=True, nullable=False)
    # Precise, public venue (D-49) — shown in full on the detail screen. No obfuscation.
    address: Mapped[str] = mapped_column(String(300), nullable=False)
    lat: Mapped[float] = mapped_column(Float, nullable=False)
    lon: Mapped[float] = mapped_column(Float, nullable=False)
    starts_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    # Auto-hide predicate: the GET /events/active filter is (status=PUBLISHED AND ends_at>now)
    # so a lagging worker never leaks a past event; the worker only tidies the status for CRM.
    ends_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True, nullable=False)
    # S3 key (Timeweb, D-06); presigned via storage.url() at read. NULL → client falls back to a
    # template overlay (never blocks publish).
    cover_image: Mapped[str | None] = mapped_column(String(500))
    status: Mapped[EventStatus] = mapped_column(
        Enum(EventStatus, name="event_status"),
        default=EventStatus.DRAFT,
        server_default=EventStatus.DRAFT.value,
        index=True,
        nullable=False,
    )
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # The moderator author (CRM audit trail).
    created_by: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )

    __table_args__ = (
        # The GET /events/active query: PUBLISHED events in a city not yet ended.
        Index("ix_events_active", "status", "city", "ends_at"),
    )


class EventSeen(Base):
    """Per-user seen-state (D-49). Composite PK doubles as (a) the idempotency key for the
    mark-seen insert (ON CONFLICT DO NOTHING) and (b) the «what has this user seen» index
    (leftmost user_id). No separate id/created_at — seen_at carries the timestamp."""

    __tablename__ = "event_seen"

    user_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    event_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("events.id", ondelete="CASCADE"), primary_key=True
    )
    seen_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
