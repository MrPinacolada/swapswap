"""FounderHoursLog — строка листа «Часы» (D-138 (draft)): труд владельца как себестоимость.

Главная цифра всего раздела — часов на одну ПЕРЕДАННУЮ вещь. Колонка `handed_14d` заполняется
через две недели после `worked_on` (поэтому NULL = «ещё не заполнено», а не 0); срок подсказки
`fill_after = worked_on + 14` считается на чтении.
"""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import BigInteger, Date, DateTime, ForeignKey, Integer, Numeric, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, IdCreatedMixin


class FounderHoursLog(Base, IdCreatedMixin):
    __tablename__ = "founder_hours_log"

    worked_on: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    # Шесть значений из Excel-списка — Literal в API, String в БД (06 §0.5).
    activity: Mapped[str] = mapped_column(String(32), nullable=False)
    # Шаг 0.25 — реальный труд не кратен часу (BA-гейт 02 §0); отсюда два знака, не один.
    hours: Mapped[Decimal] = mapped_column(Numeric(6, 2), nullable=False)
    items_brought: Mapped[int | None] = mapped_column(Integer)
    items_listed: Mapped[int | None] = mapped_column(Integer)
    # NULL = ещё не заполнено (две недели не прошли или владелец не дописал).
    handed_14d: Mapped[int | None] = mapped_column(Integer)
    comment: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="SET NULL")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )
