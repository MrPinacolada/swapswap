"""PromoCode (D-151) — одноразовый промокод на баллы. Один код — одно погашение.

В БД лежит ТОЛЬКО `HMAC-SHA256(PROMO_CODE_HMAC_KEY, нормализованный код)` и последние четыре
символа для CRM. Полный код показывается супер-админу один раз в ответе на создание и дальше не
существует нигде: ни в списке, ни в журнале аудита, ни в логах, ни в аналитике. HMAC, а не голый
sha256: у кода ~59 бит энтропии, это много для перебора через API, но дамп таблицы без ключа не
должен давать офлайн-перебор вообще.

Состояния вычисляемые (отдельной колонки нет, как у `AdminInvite`):
  redeemed  — `redeemed_at IS NOT NULL` (терминально, отзыв запрещён — 409);
  revoked   — `revoked_at IS NOT NULL`;
  expired   — ни то ни другое и `expires_at <= now()`;
  active    — остальное.
Одноразовость держат два уровня: `SELECT … FOR UPDATE` строки кода в транзакции погашения и
`UNIQUE(idempotency_key='promo:{id}')` в журнале баллов.
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import BigInteger, CheckConstraint, DateTime, ForeignKey, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, IdCreatedMixin


class PromoCode(Base, IdCreatedMixin):
    __tablename__ = "promo_codes"

    code_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    code_last4: Mapped[str] = mapped_column(String(4), nullable=False)
    points: Mapped[int] = mapped_column(Integer, nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    # SET NULL, не CASCADE: код (и факт эмиссии) переживает удаление учётки — баланс получателя
    # держится на журнале, а журнал ссылается на код по ключу идемпотентности.
    created_by_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="SET NULL")
    )
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    revoked_by_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="SET NULL")
    )
    redeemed_by_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="SET NULL"), index=True
    )
    redeemed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    __table_args__ = (CheckConstraint("points > 0", name="ck_promo_codes_points_positive"),)
