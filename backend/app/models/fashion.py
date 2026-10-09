"""Мода в образе дня (спека tg-autopost §17, D-181). Шесть таблиц:

- `fashion_guides` — сезонный гайд стилиста (часть Б черновика), правит владелец в CRM. Одна
  активная версия (частичный уникальный индекс), прошлые остаются историей;
- `fashion_phrases` — словарь поисковых фраз «категория × значение оси» (§17.2). Значения строго
  из словарей наших осей (`services/fashion/vocab.py`), фразы только из словаря, никогда из
  поиска пользователей (license-гейт);
- `fashion_signal_points` — точки рядов источников (§17.3): Wordstat по фразе и региону, DataForSEO
  по фразе и стране, наши сигналы по значению оси. Сырые частотности наружу не выходят;
- `fashion_trends` — тренды недели (§17.4) со всеми посчитанными значениями (для страницы CRM);
- `fashion_trend_overrides` — выключатель владельца на значение: «не брать» / «брать всегда»;
- `fashion_source_runs` — последний прогон каждого источника (страница «Мода», блок «Сбор») и
  прогресс недельного сбора, растянутого на несколько часов квотой Wordstat.

`axis`, `mode`, `status` — строки с CHECK, как у автопостинга (без PG-enum).
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy import text as sa_text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, IdCreatedMixin

#: Оси словаря (§17.2). Модель и миграция берут одну строку CHECK.
AXIS_CHECK = "axis IN ('color', 'print', 'fit', 'silhouette', 'length', 'material_look', 'style')"
MODE_CHECK = "mode IN ('off', 'on')"
STATUS_CHECK = "status IN ('ok', 'error', 'no_key', 'disabled', 'running')"


class FashionGuide(Base, IdCreatedMixin):
    __tablename__ = "fashion_guides"

    text: Mapped[str] = mapped_column(Text, nullable=False)
    is_active: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=sa_text("false")
    )
    updated_by: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="SET NULL")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    __table_args__ = (
        # Одна активная версия: новая сохраняется, прошлая гасится в той же транзакции.
        Index(
            "uq_fashion_guides_active",
            "is_active",
            unique=True,
            postgresql_where=sa_text("is_active"),
        ),
    )


class FashionPhrase(Base, IdCreatedMixin):
    __tablename__ = "fashion_phrases"

    axis: Mapped[str] = mapped_column(String(16), nullable=False)
    #: Код значения оси в верхнем регистре, как в `shop_product_features` (`MIDI`, `SATIN`).
    value: Mapped[str] = mapped_column(String(16), nullable=False)
    #: Атомик (`categories.key`); NULL — фраза без категории (стили).
    category_key: Mapped[str | None] = mapped_column(String(40))
    phrase_ru: Mapped[str] = mapped_column(String(120), nullable=False, unique=True)
    #: Базовая фраза категории («юбка»): знаменатель доли внутри категории. NULL — без доли.
    baseline_ru: Mapped[str | None] = mapped_column(String(120))
    #: {"GB": "satin midi skirt", "DE": …}: фразы глобального сигнала по странам.
    phrases_global: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=sa_text("'{}'::jsonb")
    )
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=sa_text("true"))
    updated_by: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="SET NULL")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    __table_args__ = (
        CheckConstraint(AXIS_CHECK, name="ck_fashion_phrases_axis"),
        Index("ix_fashion_phrases_axis_value", "axis", "value"),
    )


class FashionSignalPoint(Base, IdCreatedMixin):
    __tablename__ = "fashion_signal_points"

    #: `wordstat` | `dataforseo` | `audience` | `supply`.
    source: Mapped[str] = mapped_column(String(16), nullable=False)
    #: Фраза (Wordstat — русская, DataForSEO — фраза страны) или `axis:VALUE` у наших сигналов.
    key: Mapped[str] = mapped_column(String(160), nullable=False)
    #: Регион Wordstat (`225`, `213`, `2`, `43`), страна (`GB`) или окно нашего сигнала (`7d`).
    geo: Mapped[str] = mapped_column(String(8), nullable=False)
    #: Понедельник недели ряда.
    week: Mapped[date] = mapped_column(Date, nullable=False)
    value: Mapped[float] = mapped_column(Float, nullable=False)
    fetched_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    __table_args__ = (
        UniqueConstraint("source", "key", "geo", "week", name="uq_fashion_signal_points"),
        CheckConstraint(
            "source IN ('wordstat', 'dataforseo', 'audience', 'supply')",
            name="ck_fashion_signal_points_source",
        ),
    )


class FashionTrend(Base, IdCreatedMixin):
    __tablename__ = "fashion_trends"

    #: Понедельник недели, на которую собраны тренды (МСК).
    week: Mapped[date] = mapped_column(Date, nullable=False, unique=True)
    built_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    #: Все значения с посчитанными сигналами (`services/fashion/trends.ValueTrend.as_json`).
    items: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, nullable=False, server_default=sa_text("'[]'::jsonb")
    )
    #: Блок `trends` для стилиста на момент сборки (без фильтра погоды дня). NULL — сигналов нет.
    payload: Mapped[dict[str, Any] | None] = mapped_column(JSONB)


class FashionTrendOverride(Base):
    __tablename__ = "fashion_trend_overrides"

    axis: Mapped[str] = mapped_column(String(16), primary_key=True)
    value: Mapped[str] = mapped_column(String(16), primary_key=True)
    mode: Mapped[str] = mapped_column(String(4), nullable=False)
    updated_by: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="SET NULL")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    __table_args__ = (
        CheckConstraint(AXIS_CHECK, name="ck_fashion_trend_overrides_axis"),
        CheckConstraint(MODE_CHECK, name="ck_fashion_trend_overrides_mode"),
    )


class FashionSourceRun(Base):
    __tablename__ = "fashion_source_runs"

    #: `wordstat` | `dataforseo` | `audience` | `supply`.
    source: Mapped[str] = mapped_column(String(16), primary_key=True)
    last_run_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(String(10), nullable=False)
    #: Короткий код или пояснение («квота, продолжу в следующий час»). Ни ключей, ни тел ответов.
    message: Mapped[str | None] = mapped_column(String(300))
    #: Неделя (понедельник МСК), к которой относится `progress`.
    week: Mapped[date | None] = mapped_column(Date)
    #: Сделанные в эту неделю задания (`["225:юбка миди", …]`) и флаг `done`.
    progress: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=sa_text("'{}'::jsonb")
    )

    __table_args__ = (CheckConstraint(STATUS_CHECK, name="ck_fashion_source_runs_status"),)
