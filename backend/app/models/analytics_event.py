"""AnalyticsEvent — funnel/liquidity instrumentation (D-34). No raw user_id, no PD in props
(enforced by the emit() guard). `session_id` is sha256(token)[:16], not the token. No FK — events
survive user deletion (aggregate signal, not ПД). First-party RF only (no foreign analytics SaaS).
The 72h-liquidity cohort is computed by SQL over the production tables (users.city +
Item.activated_at/terminal_at), not from this table.

D-183 (аналитика v2): строка может нести человека — `actor_id` = HMAC(`ANALYTICS_ACTOR_KEY`,
user_id)[:24], считает только сервер (`analytics.emit(actor=…)`). Это псевдоним с ключом у
оператора, то есть ПД: в строке с человеком нет `session_id`, `product_id` и `store_id`, через
180 дней `actor_id`, `episode_id`, `launch_id` и `client_at` обнуляются (`actor_kv` = 0 —
«привязку сняли»), через 365 строка удаляется; удаление аккаунта снимает привязку сразу
(`account_service`), смена ключа — в ближайшую ночь ретеншна.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import BigInteger, DateTime, Index, SmallInteger, String, text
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
    # ── D-183 ──
    # Псевдоним человека; наружу не отдаётся (ни API, ни CRM, ни логи). NULL — строки без
    # человека и строки, с которых привязку сняли.
    actor_id: Mapped[str | None] = mapped_column(String(24))
    # Версия ключа (`analytics.ACTOR_KV`); 0 — привязку сняли (180 дней / удаление аккаунта), а
    # строка ещё ждёт 12-месячной чистки.
    actor_kv: Mapped[int | None] = mapped_column(SmallInteger)
    # Заход (выход на передний план → уход в фон) — от клиента, формат `^[A-Za-z0-9_-]{8,64}$`;
    # пишется только в строку с человеком.
    episode_id: Mapped[str | None] = mapped_column(String(64))
    # Холодный старт — НЕ сам `launch_id` клиента, а его ссылка `analytics.launch_ref` (HMAC на
    # ключе привязки, 16 hex; security 12.10 H-1): открытый запуск лежит в props строк без
    # ключей рядом со старой партнёрской меткой. Только в строке с человеком; обнуляется вместе
    # с ним (180 дней, удаление аккаунта, смена ключа).
    launch_id: Mapped[str | None] = mapped_column(String(64))
    # Версия контракта батча (`schema_version`, 1..9); NULL — старый клиент или сервер.
    schema_version: Mapped[int | None] = mapped_column(SmallInteger)
    # Время устройства (`at` события) — порядок действий внутри захода: батч ложится одним
    # `created_at`. Только в строке с человеком и только в окне [now − 48 ч, now + 5 мин];
    # наружу (CRM, выгрузки) не отдаётся, как и `actor_id`.
    client_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        Index("ix_analytics_type_created", "event_type", "created_at"),
        # Путь человека по времени (отчёты SQL, волна 3), снятие привязки при удалении аккаунта и
        # 180/365-дневный ретеншн строк с человеком — всё читает по этому индексу. Частичный:
        # строк без человека в таблице на порядки больше, и в индексе им делать нечего (а
        # миграция на живой таблице строит его по пустой выборке, без долгой блокировки записи).
        Index(
            "ix_analytics_actor_created",
            "actor_id",
            "created_at",
            postgresql_where=text("actor_id IS NOT NULL"),
        ),
    )
