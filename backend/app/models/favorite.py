"""Favorite — a right-swipe «в избранное» (D-18). Zero-cost, NO points hold.

Many users can favorite the same item; it stays in everyone's feed. The "taken
(not by you)" display state is derived at query time from item.status + the user's
own Deal — never a column here. Replaces the retired Interest as the swipe target.
"""

from __future__ import annotations

from sqlalchemy import BigInteger, ForeignKey, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, IdCreatedMixin


class Favorite(Base, IdCreatedMixin):
    __tablename__ = "favorites"

    user_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    item_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("items.id", ondelete="CASCADE"), index=True, nullable=False
    )

    # One favorite per (user, item); re-adding is idempotent (ON CONFLICT DO NOTHING).
    __table_args__ = (UniqueConstraint("user_id", "item_id", name="uq_favorite_user_item"),)
