"""LookItem — a WardrobeItem placed in a Look's slot (D-66). One item per slot EXCEPT ACCESSORY
(multiple allowed, capped in the service). Both FKs CASCADE: removing a look or a wardrobe item
frees the slot without a dangling row."""

from __future__ import annotations

from sqlalchemy import BigInteger, Enum, ForeignKey, Index, text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, IdCreatedMixin
from app.models.enums import LookSlot


class LookItem(Base, IdCreatedMixin):
    __tablename__ = "look_items"

    look_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("looks.id", ondelete="CASCADE"), index=True, nullable=False
    )
    wardrobe_item_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("wardrobe_items.id", ondelete="CASCADE"), index=True, nullable=False
    )
    slot: Mapped[LookSlot] = mapped_column(Enum(LookSlot, name="look_slot"), nullable=False)

    __table_args__ = (
        # One item per slot — except ACCESSORY (multiple, capped in the service). Partial unique
        # enforces the single-slot invariant for TOP/BOTTOM/DRESS/OUTERWEAR/FOOTWEAR/BAG.
        Index(
            "uq_look_slot_single",
            "look_id",
            "slot",
            unique=True,
            postgresql_where=text("slot != 'ACCESSORY'"),
        ),
    )
