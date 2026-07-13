"""Category — wardrobe only (MVP). base_price_points is the ×3 scale (D-02);
final Item.price_points = round(base × condition_factor) is snapshotted at publish.

D-44: categories are ATOMIC (Джинсы, Юбки…), the user picks one; `group_key` buckets them into
~10 type-groups (Низ, Верх…) for the picker AND for moderation — the neuro classifies the photo to
a GROUP (not the 40 atomics), so category-mismatch is judged at group granularity (declared «Брюки»
vs detected «Низ» → same group → not a mismatch). base_price lives per-atomic so within a group we
can nudge (домашняя обувь < кроссовки)."""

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
    base_price_points: Mapped[int] = mapped_column(Integer)
    # D-44: type-group slug (e.g. BOTTOMS). The moderation `_TAXONOMY` = the distinct group_keys;
    # mismatch is compared at this granularity. server_default "" lets the add-column migration
    # backfill before the data step repoints it.
    group_key: Mapped[str] = mapped_column(String(40), index=True, server_default="")
    sort_order: Mapped[int] = mapped_column(Integer, server_default="0")  # picker order
    # D-52: the size axis this atomic uses (APPAREL/SHOE/KIDS_*), or NULL = no size (one-size). The
    # upload picker + feed filter render the right chips off this; server validates Item.size vs it.
    size_scale: Mapped[SizeScale | None] = mapped_column(Enum(SizeScale, name="size_scale"))
