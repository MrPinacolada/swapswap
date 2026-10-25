"""WardrobeDrawerPref — пользовательский порядок ящиков комода (D-95 edit mode).
Одна строка на юзера; drawer_order — JSON-массив ключей (бакеты + `c<id>` полок). Клиент мержит его
с фактическим набором ящиков (пропавшие ключи игнорирует, новые доставляет в конец). Расцветки
ящиков (D-99) были только у Шкафа 1.x и сняты m20."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import JSON, BigInteger, DateTime, ForeignKey, func
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class WardrobeDrawerPref(Base):
    __tablename__ = "wardrobe_drawer_prefs"

    user_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    drawer_order: Mapped[list[str]] = mapped_column(JSON, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )
