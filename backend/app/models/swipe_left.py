"""SwipeLeft — a left-swipe «мимо». Permanent skip: the item never reappears in the
user's feed. Kept separate from Interest (no points, no state machine) for a clean
boundary. Unique (user, item) makes a repeated skip idempotent.
"""

from __future__ import annotations

from sqlalchemy import BigInteger, ForeignKey, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, IdCreatedMixin


class SwipeLeft(Base, IdCreatedMixin):
    __tablename__ = "swipe_lefts"

    user_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    item_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("items.id", ondelete="CASCADE"), index=True, nullable=False
    )

    __table_args__ = (UniqueConstraint("user_id", "item_id", name="uq_swipe_left_user_item"),)
