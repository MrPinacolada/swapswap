"""UserBlock — «не хочу видеть этого человека» (D-63, Play UGC compliance).

Directional row (blocker → blocked), but ENFORCEMENT is symmetric: a block in EITHER
direction hides the pair's items from each other's feed, 404s their public profiles and
blocks new requests — without ever revealing who blocked whom (anti-enum, like
public_hidden). LIVE deals and their chat are deliberately untouched (BA FR-1.3/1.5): a
block must never strand a hold or a scheduled meetup.
"""

from __future__ import annotations

from sqlalchemy import BigInteger, ForeignKey, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, IdCreatedMixin


class UserBlock(Base, IdCreatedMixin):
    __tablename__ = "user_blocks"

    blocker_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    blocked_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )

    # One block per (blocker, blocked); re-blocking is idempotent (ON CONFLICT DO NOTHING).
    __table_args__ = (UniqueConstraint("blocker_id", "blocked_id", name="uq_user_block_pair"),)
