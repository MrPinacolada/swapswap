"""AcquisitionSpend — строка листа «Реклама и офлайн» (D-138 (draft), раздел «Деньги» в CRM).

Одна строка = одна трата на привлечение: рекламная кампания или офлайн-событие. Вводит владелец
руками, как в Excel; производные (₽ за пользователя, ₽ за вещь) не хранятся, считаются на чтении.

Счётчики (`hours`, `users_came`, `reached_feed`, `items_brought`) — NULLABLE намеренно (BA-гейт
02 §0): пустое поле формы ≠ «заполнено нулём». В суммах NULL идёт как 0, но на экране остаётся
прочерком — Excel этого не различает, мы обязаны.
"""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import BigInteger, Date, DateTime, ForeignKey, Integer, Numeric, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, IdCreatedMixin


class AcquisitionSpend(Base, IdCreatedMixin):
    __tablename__ = "acquisition_spend"

    spent_on: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    # vk_ads | telegram_seeding | other_ads | offline_event — Literal в API, строка в БД, чтобы
    # список правился без миграции.
    channel: Mapped[str] = mapped_column(String(24), nullable=False)
    title: Mapped[str | None] = mapped_column(String(120))
    # Целые рубли (CLAUDE.md #5). NOT NULL: строка без денег — это «потратили 0», а не «не знаем».
    money_rub: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    # Два знака: шаг ввода 0.25 ч (BA 02 §0), одного знака мало — 0.25 округлилось бы в 0.3.
    hours: Mapped[Decimal | None] = mapped_column(Numeric(6, 2))
    users_came: Mapped[int | None] = mapped_column(Integer)
    reached_feed: Mapped[int | None] = mapped_column(Integer)
    items_brought: Mapped[int | None] = mapped_column(Integer)
    comment: Mapped[str | None] = mapped_column(Text)
    # Кто завёл строку — вместо аудита (07-decisions: CRUD денег в admin_audit_log не пишем).
    created_by: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="SET NULL")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )
