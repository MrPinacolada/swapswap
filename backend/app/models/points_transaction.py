"""PointsTransaction — append-only ledger. The ONLY source of a user's balance.

balance(user) = SUM(amount). Never mutated/deleted. idempotency_key UNIQUE makes
every mutation safe to retry (ON CONFLICT DO NOTHING). related_item_id /
related_interest_id are plain ids for now; FK constraints are added when the
items/interests tables land (Sprints 2/3).
"""

from __future__ import annotations

from sqlalchemy import BigInteger, Enum, ForeignKey, Index, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, IdCreatedMixin
from app.models.enums import PointsTxType


class PointsTransaction(Base, IdCreatedMixin):
    __tablename__ = "points_transactions"

    user_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    type: Mapped[PointsTxType] = mapped_column(
        Enum(PointsTxType, name="points_tx_type"), nullable=False
    )
    # Signed integer. Sign convention per D-07 (see PointsTxType). Always whole points, never float.
    amount: Mapped[int] = mapped_column(Integer, nullable=False)
    related_item_id: Mapped[int | None] = mapped_column(BigInteger)
    # related_interest_id retires with Interest (D-18); related_deal_id is its successor.
    related_interest_id: Mapped[int | None] = mapped_column(BigInteger)
    related_deal_id: Mapped[int | None] = mapped_column(BigInteger)
    # D-132: строка REFERRAL_REWARD ссылается на исход приглашения. Plain BigInteger без FK —
    # тот же паттерн, что у related_deal_id: журнал append-only и переживает любую чистку связанных
    # сущностей, а FK заставил бы либо каскадно резать баланс, либо учить ретеншн про журнал.
    related_referral_id: Mapped[int | None] = mapped_column(BigInteger)
    # Retry-safety: a stable key per logical mutation (e.g. "signup:42", "hold:deal:99").
    idempotency_key: Mapped[str] = mapped_column(String(120), unique=True, nullable=False)

    __table_args__ = (Index("ix_points_tx_user_created", "user_id", "created_at"),)
