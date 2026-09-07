"""MoneySetting — единичные вводимые числа раздела «Деньги» (D-138 (draft)).

Единственный ключ сейчас — `capital_rub` («Готовы вложить всего, ₽», Excel Сводка!C42). Таблица
ключ-значение, а не колонка в настройках: цифра принадлежит владельцу, правится из CRM и не должна
требовать деплоя.
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import BigInteger, DateTime, String, func
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class MoneySetting(Base):
    __tablename__ = "money_settings"

    key: Mapped[str] = mapped_column(String(32), primary_key=True)
    value_int: Mapped[int | None] = mapped_column(BigInteger)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )
