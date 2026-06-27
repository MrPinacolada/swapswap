"""ChatMessage — deal chat (D-25). Opens on AGREED; immutable (no edit/delete API),
evidence-grade for dispute moderation (D-21). Access is scoped to the deal's two
participants at the service layer; `sender_id IS NULL` marks a platform system message
(e.g. the AGREED seed «договоритесь о встрече»).

Persist-before-broadcast: the row commits, then the WS fanout runs — REST stays the
source of truth and a dropped socket never loses a message.
"""

from __future__ import annotations

from sqlalchemy import BigInteger, ForeignKey, Index, String
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, IdCreatedMixin


class ChatMessage(Base, IdCreatedMixin):
    __tablename__ = "chat_messages"

    deal_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("deals.id", ondelete="CASCADE"), nullable=False
    )
    # NULL = platform system message (survives a participant's account deletion; a real
    # sender CASCADE-deletes with the user per 152-ФЗ, the counterparty's lines stay).
    sender_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="CASCADE")
    )
    text: Mapped[str] = mapped_column(String(2000), nullable=False)

    __table_args__ = (
        # Cursor pagination per deal, newest-first: (deal_id, id DESC) covers the scan.
        Index("ix_chat_deal_id", "deal_id", "id"),
    )
