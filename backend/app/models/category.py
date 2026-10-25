"""Category — wardrobe only. Цена в баллах (`base_price_points`, D-02) снята вместе с линией
Даром (m20).

D-44: categories are ATOMIC (Джинсы, Юбки…), the user picks one; `group_key` buckets them into
~10 type-groups (Низ, Верх…) for the picker AND for the vision auto-detect, which classifies the
photo to a GROUP (not the 40 atomics)."""

from __future__ import annotations

from sqlalchemy import Enum, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, IdCreatedMixin
from app.models.enums import SizeScale


class Category(Base, IdCreatedMixin):
    __tablename__ = "categories"

    # stable slug of the ATOMIC category, e.g. BOTTOMS_JEANS (D-44)
    key: Mapped[str] = mapped_column(String(40), unique=True, index=True)
    name: Mapped[str] = mapped_column(String(80))  # display name (RU)
    # D-44: type-group slug (e.g. BOTTOMS). The vision `_TAXONOMY` = the distinct group_keys.
    # server_default "" lets the add-column migration backfill before the data step repoints it.
    group_key: Mapped[str] = mapped_column(String(40), index=True, server_default="")
    sort_order: Mapped[int] = mapped_column(Integer, server_default="0")  # picker order
    # D-52: the size axis this atomic uses (APPAREL/SHOE/KIDS_*), or NULL = no size (one-size).
    size_scale: Mapped[SizeScale | None] = mapped_column(Enum(SizeScale, name="size_scale"))
