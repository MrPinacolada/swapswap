"""Deal — the giver↔receiver transaction (D-18…D-23). Receiver requests, giver
accept-gates, then a two-phase confirm closes it. Full state machine + transitions
(T1a–T8): docs/architecture/deal-flow.md.

`receiver_id` is the user who tapped «Хочу забрать»; `giver_id` is the item owner.
The HOLD on the receiver is placed ONLY on accept (REQUESTED → AGREED), keyed by
deal id. Partial unique `(item_id) WHERE status <> CANCELLED` is the single-slot
guard: one live-or-completed deal per item, but re-request allowed after CANCELLED.
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import BigInteger, DateTime, Enum, ForeignKey, Index, text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, IdCreatedMixin
from app.models.enums import DealStatus


class Deal(Base, IdCreatedMixin):
    __tablename__ = "deals"

    item_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("items.id", ondelete="CASCADE"), index=True, nullable=False
    )
    giver_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    receiver_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    status: Mapped[DealStatus] = mapped_column(
        Enum(DealStatus, name="deal_status"),
        default=DealStatus.REQUESTED,
        index=True,
        nullable=False,
    )
    accepted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    giver_confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    receiver_confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    disputed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Terminal anchor for the chat-purge clock (D-32), auto-stamped on → CANCELLED.
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        # Single-slot: one non-cancelled deal per item; re-request allowed after CANCELLED.
        Index(
            "uq_deal_live_item",
            "item_id",
            unique=True,
            postgresql_where=text("status <> 'CANCELLED'"),
        ),
    )
