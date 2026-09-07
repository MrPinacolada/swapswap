"""FixedCost — строка листа «Постоянные» (D-138 (draft)).

Источник правды для «Постоянных» в отчёте о себестоимости (D-136): `money.report()` берёт
Σ месячных эквивалентов отсюда, а `Settings.cost_infra_monthly_rub` остаётся лишь фолбэком на
пустую таблицу.

`amount_rub` — СЫРАЯ сумма за период: для `monthly` это и есть месячная цифра, для `yearly` —
годовая целиком (BA-гейт 02 §1 A3: делить на 12 обязан бэк, а не владелец в уме — иначе ловушка
двойного деления).
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import DateTime, Integer, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, IdCreatedMixin


class FixedCost(Base, IdCreatedMixin):
    __tablename__ = "fixed_costs"

    title: Mapped[str] = mapped_column(String(120), nullable=False)
    # monthly | yearly
    period: Mapped[str] = mapped_column(String(8), nullable=False)
    amount_rub: Mapped[int] = mapped_column(Integer, nullable=False)
    comment: Mapped[str | None] = mapped_column(Text)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )
