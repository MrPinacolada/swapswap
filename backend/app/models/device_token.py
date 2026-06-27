"""DeviceToken — a push delivery target (D-30). One token per (user, platform); upserted on
register. CASCADE-deleted with the user (and explicitly on account deletion). The token is a
pseudonymous routing identifier; the push payload carries event_type + entity_id only (no PD)."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import BigInteger, DateTime, ForeignKey, String, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, IdCreatedMixin


class DeviceToken(Base, IdCreatedMixin):
    __tablename__ = "device_tokens"

    user_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    token: Mapped[str] = mapped_column(String(500), nullable=False)
    platform: Mapped[str] = mapped_column(String(30), nullable=False)  # rustore | fcm | ios
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )

    __table_args__ = (
        UniqueConstraint("user_id", "platform", name="uq_device_token_user_platform"),
    )
