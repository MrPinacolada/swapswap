"""D-88: куда уходят СЛУЖЕБНЫЕ уведомления оператора в Telegram.

Почему таблица, а не env: адресат меняется чаще, чем деплой (появился помощник на выездах —
и `tg_ops_chat_id` требует редеплоя). Почему не «любой привязанный пользователь»: человек
привязывал бота под СВОИ коды входа и свои сделки, и служебный поток туда — обработка в новой
цели плюс ПД третьих лиц в зарубежном канале (legal-гейт). Отсюда `kind`:

* `MODERATOR` — цель следует за человеком: храним `user_id`, а чат резолвим в момент отправки
  через `telegram_links`. Иначе сработает правило «последний привязавшийся забирает чат»
  (D-65), и сохранённый chat_id однажды молча доставится другому человеку.
* `CHAT` — служебная группа, куда добавлен бот. Долгосрочно правильный вариант: переживает уход
  человека и не завязан на личный аккаунт. Заложен структурно, чтобы переезд «владелец → команда»
  был строкой в таблице, а не рефактором.
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import BigInteger, Boolean, DateTime, Enum, ForeignKey, Index, String, func, text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, IdCreatedMixin
from app.models.enums import OpsNotifyTargetKind


class OpsNotifyTarget(IdCreatedMixin, Base):
    __tablename__ = "ops_notify_targets"
    # Волна 0 SWAP 2.0: индексы живут в базе с давней миграции, а модель о них не знала —
    # `alembic check` показывал дрейф. Описаны здесь, в базе ничего не меняется.
    __table_args__ = (
        Index(
            "uq_ops_notify_targets_user",
            "user_id",
            unique=True,
            postgresql_where=text("user_id IS NOT NULL"),
        ),
        Index(
            "uq_ops_notify_targets_chat",
            "chat_id",
            unique=True,
            postgresql_where=text("chat_id IS NOT NULL"),
        ),
    )

    kind: Mapped[OpsNotifyTargetKind] = mapped_column(
        Enum(OpsNotifyTargetKind, name="ops_notify_target_kind"), nullable=False
    )
    # Для kind=MODERATOR. Чат берётся из telegram_links в момент отправки — цель следует за
    # человеком, а не за чатом.
    user_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    # Для kind=CHAT: сырой chat_id группы (у групп он отрицательный и через telegram_links
    # не резолвится в принципе).
    chat_id: Mapped[int | None] = mapped_column(BigInteger)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")
    # Кто добавил — аудит. Учётка админки одна на всех, но хотя бы «когда появилось» видно.
    created_by: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="SET NULL")
    )
    last_sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Недоставка обязана быть ВИДНА: молчащий канал читается как «событий не было», и владелец
    # перестаёт открывать CRM ровно тогда, когда уведомления перестали доходить.
    last_error: Mapped[str | None] = mapped_column(String(200))
    last_error_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )
