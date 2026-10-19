"""TryonCredit — append-only журнал примерок, единственный источник баланса (D-55).

balance(user) = SUM(amount). Зеркало PointsTransaction: никогда не мутируется/не удаляется,
idempotency_key UNIQUE делает каждую мутацию retry-safe (ON CONFLICT DO NOTHING). Отдельное
пространство advisory-локов от баллов (см. billing_service). Деньги ↔ баллы не пересекаются:
пакеты примерок НЕ являются баллами, не покупаются баллами и не конвертируются (юр. инвариант
D-14/D-55 — держит баллы вне 161-ФЗ).
"""

from __future__ import annotations

from sqlalchemy import BigInteger, Enum, ForeignKey, Index, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, IdCreatedMixin
from app.models.enums import CreditWallet, TryonCreditType


class TryonCredit(Base, IdCreatedMixin):
    __tablename__ = "tryon_credits"

    user_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    # Кошелёк (амендмент 2026-07-29): TRYON и LOOK — независимые балансы (Σ по кошельку).
    wallet: Mapped[CreditWallet] = mapped_column(
        Enum(CreditWallet, name="credit_wallet"),
        nullable=False,
        default=CreditWallet.TRYON,
        server_default="TRYON",
    )
    type: Mapped[TryonCreditType] = mapped_column(
        Enum(TryonCreditType, name="tryon_credit_type"), nullable=False
    )
    # Знаковое целое, конвенция — в TryonCreditType. SPEND всегда −1 (единица = примерка).
    amount: Mapped[int] = mapped_column(Integer, nullable=False)
    # У PURCHASE / REFUND_CLAWBACK — связка с платежом (аудит «за что зачислено/возвращено»).
    related_payment_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("payments.id", ondelete="SET NULL")
    )
    # Стабильный ключ логической мутации: "welcome:{uid}", "purchase:{payment_id}",
    # "botbonus:{uid}", "spend:{request_uuid}" (+ ":revert").
    idempotency_key: Mapped[str] = mapped_column(String(120), unique=True, nullable=False)

    __table_args__ = (
        Index("ix_tryon_credits_user_created", "user_id", "created_at"),
        # Волна 0 SWAP 2.0: индекс живёт в базе с давней миграции, а модель о нём не знала —
        # `alembic check` показывал дрейф. Описан здесь, в базе ничего не меняется.
        Index("ix_tryon_credits_user_wallet", "user_id", "wallet"),
    )
