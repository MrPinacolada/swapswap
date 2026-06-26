"""Interest — a right-swipe «беру». Carries the points HOLD via the ledger.

The partial unique index is the ONLY uniqueness guard: it forbids two ACTIVE/CHOSEN
interests for the same (item, user), but allows a fresh interest after CANCELLED/REJECTED
(re-interest, D-08). A user's HOLD lives in points_transactions, keyed by interest id.
"""

from __future__ import annotations

from sqlalchemy import BigInteger, Enum, ForeignKey, Index, text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, IdCreatedMixin
from app.models.enums import InterestStatus


class Interest(Base, IdCreatedMixin):
    __tablename__ = "interests"

    item_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("items.id", ondelete="CASCADE"), index=True, nullable=False
    )
    user_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    status: Mapped[InterestStatus] = mapped_column(
        Enum(InterestStatus, name="interest_status"),
        default=InterestStatus.ACTIVE,
        index=True,
        nullable=False,
    )

    __table_args__ = (
        # One live interest per (item, user); re-interest allowed after CANCELLED/REJECTED.
        Index(
            "uq_interest_active_chosen",
            "item_id",
            "user_id",
            unique=True,
            postgresql_where=text("status IN ('ACTIVE', 'CHOSEN')"),
        ),
    )
