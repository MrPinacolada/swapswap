"""PromoCampaign (D-166) — промокод для листовок: один код на многих, каждому один раз.

Отдельная сущность рядом с одноразовым `PromoCode` (D-151), общие у них только формат кода, ключ
`PROMO_CODE_HMAC_KEY`, ручка погашения и тип строки журнала `PROMO`.

Код ищется по `code_hash` (HMAC, как у одноразовых). Сам код нужен владельцу для допечатки
листовки, поэтому он хранится, но зашифрованным (`code_cipher`, AES-GCM ключом из того же секрета):
бэкап БД без ключа не отдаёт коды, которые ещё не напечатаны. UNIQUE только на хеше — у
шифротекста случайный nonce, а ошибка уникальности по открытому коду вынесла бы его в лог.

Состояния вычисляемые: revoked → expired → exhausted (`redemptions_count >= max_redemptions`) →
active. Одно погашение на человека держат три уровня: проверка под user-локом, UNIQUE(campaign,
user) у `PromoCampaignRedemption` и ключ журнала `promo_campaign:{id}:{user_id}`.
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, IdCreatedMixin


class PromoCampaign(Base, IdCreatedMixin):
    __tablename__ = "promo_campaigns"

    label: Mapped[str] = mapped_column(String(80), nullable=False)
    code_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    code_last4: Mapped[str] = mapped_column(String(4), nullable=False)
    code_cipher: Mapped[str] = mapped_column(String(128), nullable=False)
    points: Mapped[int] = mapped_column(Integer, nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    max_redemptions: Mapped[int] = mapped_column(Integer, nullable=False)
    daily_max_redemptions: Mapped[int] = mapped_column(Integer, nullable=False)
    redemptions_count: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    created_by_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="SET NULL")
    )
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    revoked_by_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="SET NULL")
    )

    __table_args__ = (
        CheckConstraint("points > 0", name="ck_promo_campaigns_points_positive"),
        CheckConstraint(
            "max_redemptions BETWEEN 1 AND 1000", name="ck_promo_campaigns_max_redemptions"
        ),
        CheckConstraint(
            "daily_max_redemptions BETWEEN 1 AND max_redemptions",
            name="ck_promo_campaigns_daily_max",
        ),
        CheckConstraint(
            "redemptions_count BETWEEN 0 AND max_redemptions",
            name="ck_promo_campaigns_redemptions_count",
        ),
    )


class PromoCampaignRedemption(Base, IdCreatedMixin):
    """Одно погашение кампании одним человеком. `user_id` — SET NULL: факт эмиссии переживает
    удаление учётки (баланс держится на журнале, журнал ссылается сюда ключом идемпотентности)."""

    __tablename__ = "promo_campaign_redemptions"

    campaign_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("promo_campaigns.id", ondelete="RESTRICT"), nullable=False
    )
    user_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="SET NULL")
    )
    points: Mapped[int] = mapped_column(Integer, nullable=False)

    __table_args__ = (
        UniqueConstraint("campaign_id", "user_id", name="uq_promo_campaign_redemption_user"),
        # Погашения кода за сутки (потолок на код) и список погасивших в CRM.
        Index("ix_promo_campaign_redemptions_campaign_created", "campaign_id", "created_at"),
        Index("ix_promo_campaign_redemptions_user", "user_id"),
        CheckConstraint("points > 0", name="ck_promo_campaign_redemptions_points_positive"),
    )
