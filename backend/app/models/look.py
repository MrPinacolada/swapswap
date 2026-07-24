"""Look — a saved outfit combining WardrobeItems into slots (D-66). 1:N via LookItem."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import BigInteger, DateTime, ForeignKey, String, func
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, IdCreatedMixin


class Look(Base, IdCreatedMixin):
    __tablename__ = "looks"

    user_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    title: Mapped[str | None] = mapped_column(String(120))
    # §4.1: последний результат примерки цепочкой — S3-КЛЮЧ (presign на чтении, как фото вещей),
    # чтобы результат переживал рестарт приложения и обрыв WS. failed_slot != NULL = кадр
    # частичный (этот слот надеть не вышло). Перезаписывается каждым новым прогоном.
    tryon_result_key: Mapped[str | None] = mapped_column(String(255))
    tryon_failed_slot: Mapped[str | None] = mapped_column(String(16))
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )
