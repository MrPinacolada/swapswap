"""Item — a thing offered (MVP: GIVEAWAY only). Status machine:
PENDING → ACTIVE → RESERVED → HANDED_OVER / REJECTED.

condition + price_points are NULL until moderation runs, then snapshotted (D-02).
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import (
    BigInteger,
    DateTime,
    Enum,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, IdCreatedMixin
from app.models.enums import ItemCondition, ItemStatus, ItemType


class Item(Base, IdCreatedMixin):
    __tablename__ = "items"

    owner_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    type: Mapped[ItemType] = mapped_column(
        Enum(ItemType, name="item_type"), default=ItemType.GIVEAWAY, nullable=False
    )
    category_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("categories.id"), index=True, nullable=False
    )
    # condition + price are the EFFECTIVE (priced) values, set by moderation (NULL while PENDING).
    condition: Mapped[ItemCondition | None] = mapped_column(
        Enum(ItemCondition, name="item_condition")
    )
    # B-05: what the user claimed at upload (immutable). The neuro-sanitizer verifies it; on a
    # material overstatement (rank gap ≥2) the effective `condition` is downgraded to neuro's.
    declared_condition: Mapped[ItemCondition | None] = mapped_column(
        Enum(ItemCondition, name="item_condition")
    )
    # B-05: optional free-text «что стоит знать» about the condition (≤80), shown to the receiver.
    condition_note: Mapped[str | None] = mapped_column(String(80))
    # B-05: neuro-detected defect tags (stains/pilling/...), a descriptive axis (NOT a price input).
    defect_flags: Mapped[list[str] | None] = mapped_column(ARRAY(String))
    price_points: Mapped[int | None] = mapped_column(Integer)
    photos: Mapped[list[str]] = mapped_column(ARRAY(String), nullable=False)
    title: Mapped[str] = mapped_column(String(120), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    status: Mapped[ItemStatus] = mapped_column(
        Enum(ItemStatus, name="item_status"),
        default=ItemStatus.PENDING,
        index=True,
        nullable=False,
    )
    rejected_reason: Mapped[str | None] = mapped_column(String(300))
    resubmit_count: Mapped[int] = mapped_column(
        Integer, default=0, server_default="0", nullable=False
    )
    # Retention/analytics anchors (D-32/D-34), auto-stamped by the lifecycle listener:
    # activated_at = first ACTIVE (72h-liquidity clock); terminal_at = HANDED_OVER/REJECTED
    # (photo-purge clock, cleared on resubmit back to a non-terminal status).
    activated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    terminal_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Geo (D-03): feed is filtered by district (current + 1 neighbor).
    district: Mapped[str | None] = mapped_column(String(120), index=True)
    lat: Mapped[float | None] = mapped_column(Float)
    lon: Mapped[float | None] = mapped_column(Float)
    moderation_meta: Mapped[dict[str, Any] | None] = mapped_column(JSONB)

    __table_args__ = (
        # Feed query: ACTIVE items in a district, newest first. Partial + (district, id desc)
        # lets Postgres MergeAppend the per-district index scans under LIMIT — scales to many
        # thousands of active items without a seq scan.
        Index(
            "ix_items_feed_active",
            "district",
            text("id DESC"),
            postgresql_where=text("status = 'ACTIVE'"),
        ),
    )
