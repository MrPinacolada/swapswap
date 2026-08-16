"""WardrobeDrawerPref — пользовательские настройки комода (D-95 edit mode + D-99 расцветки).
Одна строка на юзера; drawer_order — JSON-массив ключей (бакеты + `c<id>` полок), drawer_colors —
JSON-словарь ключ-ящика → ключ расцветки. Клиент мержит и то и другое с фактическим набором
ящиков (пропавшие ключи игнорирует, новые доставляет в конец / красит дефолтом)."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import JSON, BigInteger, DateTime, ForeignKey, func, text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class WardrobeDrawerPref(Base):
    __tablename__ = "wardrobe_drawer_prefs"

    user_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    drawer_order: Mapped[list[str]] = mapped_column(JSON, nullable=False)
    # D-99: {"TOPS": "mauve", "c3": "sage"}. Пустой словарь = всё дефолтной расцветкой.
    drawer_colors: Mapped[dict[str, str]] = mapped_column(
        JSON, nullable=False, server_default=text("'{}'")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )
