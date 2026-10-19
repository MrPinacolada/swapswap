"""Deal — the giver↔receiver transaction (D-18…D-23). Receiver requests, giver
accept-gates, then a two-phase confirm closes it. Full state machine + transitions
(T1a–T8): docs/architecture/deal-flow.md.

`receiver_id` is the user who tapped «Хочу забрать»; `giver_id` is the item owner.
The HOLD on the receiver is placed ONLY on accept (REQUESTED → AGREED), keyed by
deal id. Partial unique `(item_id) WHERE status <> CANCELLED` is the single-slot
guard: one live-or-completed deal per item, but re-request allowed after CANCELLED.
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import BigInteger, Boolean, DateTime, Enum, ForeignKey, Index, Text, text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, IdCreatedMixin
from app.models.enums import DealCancelReason, DealSettledBy, DealStatus, PostDisputeOutcome


class Deal(Base, IdCreatedMixin):
    __tablename__ = "deals"

    item_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("items.id", ondelete="CASCADE"), index=True, nullable=False
    )
    giver_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    receiver_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    status: Mapped[DealStatus] = mapped_column(
        Enum(DealStatus, name="deal_status"),
        default=DealStatus.REQUESTED,
        index=True,
        nullable=False,
    )
    accepted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    giver_confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    receiver_confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    disputed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Terminal anchor for the chat-purge clock (D-32), auto-stamped on → CANCELLED.
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # КТО закрыл сделку и ПОЧЕМУ. До этих полей все отмены выглядели в базе одинаково, и
    # знаменатель рейтинга не мог отличить «контрагентка передумала» от «оба промолчали 72ч».
    # cancelled_by = NULL означает «никто не нажимал» (таймаут/система) — такую сделку
    # не амнистируем никому.
    cancelled_by: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="SET NULL")
    )
    cancel_reason: Mapped[DealCancelReason | None] = mapped_column(
        Enum(DealCancelReason, name="deal_cancel_reason")
    )
    # Замороженное на момент отмены решение «эта отмена не идёт в знаменатель ТОГО, КТО ОТМЕНИЛ»
    # (квота честных отмен, см. deal_service). Решение считается один раз и хранится, а не
    # пересчитывается на лету: иначе рейтинг человека менялся бы задним числом от того, что он
    # сделал ПОЗЖЕ, и объяснить это было бы невозможно.
    rating_exempt: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("false")
    )
    # D-110: до какого сообщения чат прочитан каждой стороной. ID сообщения, а не время: индекс
    # `ix_chat_deal_id (deal_id, id)` уже есть, курсор чата тоже по `id`, и совпасть два `id`
    # не могут (в отличие от `created_at`). Не FK — `purge_chats` физически удаляет сообщения
    # через 90 дней, и FK заставил бы либо ложно откатывать знак, либо учить ретеншн про сделки.
    #
    # ⚠️ ЭТИ ПОЛЯ — ЧИСТО НАБЛЮДАТЕЛЬНЫЕ. Их НЕЛЬЗЯ читать в `deal_timeout.py` и
    # `rating_service.py` (гейт BA): если «не прочитал» начнёт продлевать дедлайн, получатель,
    # которому выгодно потянуть время, узнает, что не открывать чат — стратегия. Таймер T6 и
    # напоминания считаются от `accepted_at`/`giver_confirmed_at` и не смотрят на активность чата.
    #
    # Контрагенту знак отдаётся с D-174 (owner 2026-10-01, по отзыву пользовательницы): галки
    # прочтения «как в Telegram». Прежний запрет D-110 опасался «видела и молчишь» — социального
    # трекинга между малознакомыми людьми. Решение принято с ограничениями, их не снимать молча:
    # только булево «прочитано» (без времени и «в сети»), без пуша о прочтении, только в
    # статусах, где виден партнёр (не в отменённой сделке), и знак ставится по ОТРИСОВАННОМУ
    # сообщению (`up_to` в `mark_chat_read`), а не по последнему в базе.
    giver_read_up_to: Mapped[int] = mapped_column(
        BigInteger, nullable=False, server_default=text("0")
    )
    receiver_read_up_to: Mapped[int] = mapped_column(
        BigInteger, nullable=False, server_default=text("0")
    )
    # D-59: кем и когда сделка закрыта в COMPLETED. settled_at — ЧЕСТНЫЙ момент сеттлмента
    # (receiver_confirmed_at на T6-пути штампуется, хотя кнопку никто не жал — модератору
    # пост-спора нужна правда). NULL = закрыта до фичи (пост-спор недоступен — окно всё равно
    # прошло).
    settled_by: Mapped[DealSettledBy | None] = mapped_column(
        Enum(DealSettledBy, name="deal_settled_by")
    )
    settled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # D-59: пост-спор (только settled_by=AUTO, окно settings.post_dispute_window_hours).
    # Статус/Item/деньги НЕ трогаются при открытии — только флаг + очередь модератору;
    # one-shot: после resolved повтор → 409 (без релитигации «отклонено»).
    post_dispute_opened_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    post_dispute_reason: Mapped[str | None] = mapped_column(Text)
    post_dispute_resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    post_dispute_outcome: Mapped[PostDisputeOutcome | None] = mapped_column(
        Enum(PostDisputeOutcome, name="post_dispute_outcome")
    )

    __table_args__ = (
        # Single-slot: one non-cancelled deal per item; re-request allowed after CANCELLED.
        Index(
            "uq_deal_live_item",
            "item_id",
            unique=True,
            postgresql_where=text("status <> 'CANCELLED'"),
        ),
        # Волна 0 SWAP 2.0: индекс живёт в базе с давней миграции, а модель о нём не знала —
        # `alembic check` показывал дрейф. Описан здесь, в базе ничего не меняется.
        Index(
            "ix_deals_cancelled_by",
            "cancelled_by",
            "cancelled_at",
            postgresql_where=text("cancelled_by IS NOT NULL"),
        ),
    )
