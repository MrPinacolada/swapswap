"""Category — wardrobe only (MVP). base_price_points is the ×3 scale (D-02);
final Item.price_points = round(base × condition_factor) is snapshotted at publish."""

from __future__ import annotations

from sqlalchemy import Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, IdCreatedMixin


class Category(Base, IdCreatedMixin):
    __tablename__ = "categories"

    # stable slug, e.g. TOPS_BOTTOMS
    key: Mapped[str] = mapped_column(String(40), unique=True, index=True)
    name: Mapped[str] = mapped_column(String(80))  # display name (RU)
    base_price_points: Mapped[int] = mapped_column(Integer)
