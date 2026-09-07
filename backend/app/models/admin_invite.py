"""D-139 (draft): одноразовая ссылка-приглашение в CRM.

В БД лежит ТОЛЬКО `sha256(token)` (R-2): сам токен (`secrets.token_urlsafe(32)`, R-1) показывается
супер-админу один раз в ответе на создание и дальше нигде не существует — ни в списке, ни в
журнале, ни в логах (R-4). На фронте он живёт во фрагменте URL (`/invite#<token>`) и на сервер
приходит только в теле POST (R-3) — путь и query пишутся в access-лог и уезжают в Loki.

Состояния (BA 02 §4.1): `pending` → `used` | `revoked`; `expired` — вычисляемое
(`used_at IS NULL AND revoked_at IS NULL AND now() > expires_at`), отдельной колонки нет.
Одноразовость обеспечивается атомарным `UPDATE … WHERE used_at IS NULL … RETURNING` в той же
транзакции, что и создание учётки (R-6).
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import BigInteger, DateTime, ForeignKey, String
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, IdCreatedMixin

LABEL_MAX_LEN = 60


class AdminInvite(Base, IdCreatedMixin):
    __tablename__ = "admin_invites"

    token_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    # Внутренняя подпись «кому» (имя человека, не контакт — R-10): она попадает в `reason`
    # журнала D-113 и живёт там три года.
    label: Mapped[str] = mapped_column(String(LABEL_MAX_LEN), nullable=False)
    created_by: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="SET NULL")
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    used_by_account_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("admin_accounts.id", ondelete="SET NULL")
    )
    # R-7: отзыв — только супер-админ, с записью в журнал.
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # R-30/R-31: NULL — приглашение в НОВУЮ учётку; иначе — повторная регистрация (re-enroll)
    # существующей после `reset`: логин фиксирован, задаётся новый пароль, потом обязательный
    # ключ. Так человек остаётся одним `user_id` в журнале, а не плодит новые на каждую потерю
    # телефона.
    account_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("admin_accounts.id", ondelete="SET NULL")
    )
