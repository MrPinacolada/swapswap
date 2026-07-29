"""TelegramLink — привязка Telegram-чата к аккаунту (D-65 FR-2, использует D-55 PR-B2).

Один chat_id = один АКТИВНЫЙ аккаунт («последний привязавшийся забирает чат»): при релинке
у старого юзера chat_id → NULL + DISABLED (строка-аудит остаётся), NULL освобождает
unique-слот. Привязка — только из аутентифицированной сессии по одноразовому токену
(Valkey tg:link:*, TTL 10 мин); бот никогда не логинит (149-ФЗ ч.10 ст.8).

TgBonusChat — анти-фарм BOT_BONUS: бонус выдаётся один раз на юзера (idempotency-ключ
журнала botbonus:{uid}) И один раз на tg-аккаунт (строка здесь). Перелинковка чата между
аккаунтами второй бонус не даёт ни тому ни другому.
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import BigInteger, DateTime, Enum, ForeignKey, func
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base
from app.models.enums import TelegramLinkState


class TelegramLink(Base):
    __tablename__ = "telegram_links"

    user_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    # NULL освобождает unique-слот при релинке чата к другому аккаунту.
    chat_id: Mapped[int | None] = mapped_column(BigInteger, unique=True)
    state: Mapped[TelegramLinkState] = mapped_column(
        Enum(TelegramLinkState, name="telegram_link_state"),
        nullable=False,
        default=TelegramLinkState.ACTIVE,
        server_default="ACTIVE",
    )
    linked_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    disabled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class TgBonusChat(Base):
    __tablename__ = "tg_bonus_chats"

    chat_id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
