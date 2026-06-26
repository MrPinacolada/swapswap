"""User — identified by phone (SMS-verified). Balance is NOT a column; it is the
running sum of PointsTransaction (invariant #1)."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import DateTime, Float, String
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, IdCreatedMixin


class User(Base, IdCreatedMixin):
    __tablename__ = "users"

    phone: Mapped[str] = mapped_column(String(20), unique=True, index=True)
    name: Mapped[str | None] = mapped_column(String(120))
    avatar_url: Mapped[str | None] = mapped_column(String(500))
    # Reliability rating (D-13). MVP starts neutral-high; updated on deal completion.
    rating: Mapped[float] = mapped_column(Float, default=5.0, server_default="5.0", nullable=False)
    city: Mapped[str | None] = mapped_column(String(80))
    district: Mapped[str | None] = mapped_column(String(120))
    lat: Mapped[float | None] = mapped_column(Float)
    lon: Mapped[float | None] = mapped_column(Float)
    # 152-ФЗ consent (geo + phone). Captured at verification.
    consent_given_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    consent_version: Mapped[str | None] = mapped_column(String(20))
