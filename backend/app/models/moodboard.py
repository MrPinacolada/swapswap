"""MoodboardApplication (D-182) — анкета «Твой мудборд» с лендинга (`/mood`).

Спека `docs/research/mood-2026-10-10/README.md` §5, контракт `contract.md`. Разовый тест фичи:
человек без учётной записи оставляет Telegram, e-mail, имя, фото, рост и ответы анкеты; мы только
собираем и храним (ни генерации, ни полей оператора, ни статусов работы — владелец 10.10).

Черновик живёт по HttpOnly-куке `swap_mb`: в БД только sha256 токена (`resume_token_hash`), сам
токен знает лишь браузер. После отправки хэш обнуляется — по старой куке не открыть ничего.

Правовое основание — отдельное согласие с «мне есть 18» (юр-гейт 10.10): храним время, версию
текста и IP согласия. IP здесь — условие гейта, а не антиабьюз (тот, как у вывоза, эфемерный в
Valkey); уходит при анонимизации.

Ретеншн (`workers/retention.purge_moodboard`):
- `SUBMITTED` старше `moodboard_retention_days` (30) → фото из S3 удаляются, контакты, имя, IP и
  идентификаторы визита обнуляются, ставится `anonymized_at`; ответы остаются для решения
  «переносить ли в приложение»;
- `DRAFT` без сохранений дольше `moodboard_draft_ttl_days` (3) → удаляется целиком с фото.

`status` — строка с CHECK (как у автопостинга и моды), без PG-enum: значений два и навсегда.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    Index,
    SmallInteger,
    String,
    func,
)
from sqlalchemy import text as sa_text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, IdCreatedMixin
from app.models.enums import MoodboardStatus

STATUS_CHECK = "status IN ('DRAFT', 'SUBMITTED')"


class MoodboardApplication(Base, IdCreatedMixin):
    __tablename__ = "moodboard_applications"

    # sha256 (hex) токена куки. NULL после отправки: кука гаснет, и восстановить по ней нечего.
    resume_token_hash: Mapped[str | None] = mapped_column(String(64))
    # Контакты и имя. NULL после анонимизации (30 дней с отправки).
    telegram: Mapped[str | None] = mapped_column(String(32))  # без «@», в нижнем регистре
    email: Mapped[str | None] = mapped_column(String(254))  # в нижнем регистре
    name: Mapped[str | None] = mapped_column(String(40))
    height_cm: Mapped[int | None] = mapped_column(SmallInteger)

    consent_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    consent_version: Mapped[str] = mapped_column(String(20), nullable=False)
    consent_ip: Mapped[str | None] = mapped_column(String(45))  # хватает на IPv6

    status: Mapped[str] = mapped_column(
        String(10), nullable=False, server_default=MoodboardStatus.DRAFT.value
    )
    # Максимум достигнутого шага (v2.4: 1–9): «Назад» его не уменьшает.
    step: Mapped[int] = mapped_column(SmallInteger, nullable=False, server_default=sa_text("1"))
    # Версия анкеты: «2.4» с 15.10 (`moodboard_vocab.VERSION`); тестовые анкеты до неё — «2.2».
    version: Mapped[str] = mapped_column(String(8), nullable=False, server_default="2.2")
    # Разделы ответов v2.4 (`styles`, `details`, `self_answers`, `places`, `colors`, `photo`,
    # `animals`, `plants`, `final`), каждый проверен закрытой схемой (`schemas/moodboard.py`) и
    # пишется целиком. У анкет 2.2 — прежние разделы.
    answers: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=sa_text("'{}'::jsonb")
    )
    # `[{kind: enter|done, screen, at}]`, append, потолок 3000 (`moodboard_service.MAX_EVENTS`).
    events: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, nullable=False, server_default=sa_text("'[]'::jsonb")
    )
    # `[{kind, key, bytes, w, h}]`; после анонимизации `key` = null, слоты остаются для CRM.
    photos: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, nullable=False, server_default=sa_text("'[]'::jsonb")
    )
    # Порядок показа метафор `{animals: [12], plants: [10]}`, задаётся на создании
    # (`random.Random(id).shuffle`) и дальше не меняется.
    metaphor_order: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=sa_text("'{}'::jsonb")
    )
    # Виджет капчи не загрузился — отдельно на создании и на отправке (капча дважды, §4).
    # Не доверенный сигнал, а метка для CRM, как у вывоза.
    captcha_unavailable: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=sa_text("false")
    )
    captcha_unavailable_submit: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=sa_text("false")
    )
    # Двигается только сохранением (PATCH, фото) — по нему гаснет черновик (3 дня), в такт с
    # `Max-Age` куки, которую продлевает то же сохранение.
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    anonymized_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    # Метки визита (D-84, P2.4): те же поля и лимиты, что были у заявок на вывоз (сняты 25.10).
    ym_client_id: Mapped[str | None] = mapped_column(String(32))
    utm_source: Mapped[str | None] = mapped_column(String(64))
    utm_medium: Mapped[str | None] = mapped_column(String(64))
    utm_campaign: Mapped[str | None] = mapped_column(String(64))
    utm_content: Mapped[str | None] = mapped_column(String(64))
    utm_term: Mapped[str | None] = mapped_column(String(128))
    click_id: Mapped[str | None] = mapped_column(String(128))
    click_id_kind: Mapped[str | None] = mapped_column(String(16))

    __table_args__ = (
        CheckConstraint(STATUS_CHECK, name="ck_moodboard_applications_status"),
        # Поиск черновика по куке. Уникальность — страховка: 32 случайных байта не совпадут.
        Index("uq_moodboard_applications_token", "resume_token_hash", unique=True),
        # Список CRM: фильтр по статусу + newest-first.
        Index("ix_moodboard_applications_status_id", "status", "id"),
        # Метка «дубль №N»: ранняя заявка с тем же ником или почтой.
        Index("ix_moodboard_applications_telegram", "telegram"),
        Index("ix_moodboard_applications_email", "email"),
    )
