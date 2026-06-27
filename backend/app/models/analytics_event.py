"""AnalyticsEvent — funnel/liquidity instrumentation (D-34). ANONYMIZED: no raw user_id,
no PD in props (enforced by the emit() guard). `session_id` is sha256(token)[:16], not the
token. No FK — events survive user deletion (aggregate signal, not ПД). First-party RF only
(no foreign analytics SaaS). The 72h-liquidity cohort is computed by SQL over the production
tables (users.city + Item.activated_at/terminal_at), not from this table."""

from __future__ import annotations

from typing import Any

from sqlalchemy import BigInteger, Index, String
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, IdCreatedMixin


class AnalyticsEvent(Base, IdCreatedMixin):
    __tablename__ = "analytics_events"

    event_type: Mapped[str] = mapped_column(String(60), nullable=False, index=True)
    session_id: Mapped[str | None] = mapped_column(String(64))  # sha256(token)[:16], not PD
    # Internal entity references — NOT PD, NOT FKs (must outlive user deletion).
    item_id: Mapped[int | None] = mapped_column(BigInteger)
    deal_id: Mapped[int | None] = mapped_column(BigInteger)
    props: Mapped[dict[str, Any] | None] = mapped_column(JSONB)  # no PD keys (emit() guard)

    __table_args__ = (Index("ix_analytics_type_created", "event_type", "created_at"),)
