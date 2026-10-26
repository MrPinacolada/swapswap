"""Выпил Даром (m20, 25.10): журнал переноса вещей в Шкаф и очередь ключей S3 на удаление.

Обе таблицы временные, под день релиза 2.0 (`29-darom-removal.md`, шаг 2).

`darom_item_transfers` — какая вещь Даром стала какой строкой Шкафа. По ней разовый скрипт
`scripts/darom_purge.py` переносит первое фото вещи из ПУБЛИЧНОГО бакета вещей (`items/`) в
приватный бакет Шкафа (`wardrobe/`): бакет выбирается префиксом ключа, и строка Шкафа со старым
ключом показывала бы личную вещь по постоянной публичной ссылке. Строка живёт 30 дней после
переноса фото, потом её снимает ретеншн.

`darom_purge_keys` — ключи S3, которые после дропа таблиц иначе не найти: фото вещей, фото из чатов
сделок, аватары, копии фото для постов о сделках, кадры удалённых строк Шкафа. Скрипт удаляет
объект и строку; пустая таблица — уборка закончена.

`darom_release_notices` — кому разовый пуш дня релиза (шаг 2 п. 4): владелицы перенесённых вещей
(`items`) и участницы живых сделок (`closed`). Заполняет m20 до дропа `deals` — потом адресатов не
найти. Шлёт `scripts/darom_release_push.py`, строка живёт 30 дней.
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import BigInteger, DateTime, ForeignKey, String, func
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class DaromItemTransfer(Base):
    __tablename__ = "darom_item_transfers"

    item_id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    wardrobe_item_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("wardrobe_items.id", ondelete="CASCADE"), index=True
    )
    user_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    #: Публичный ключ первого фото вещи, с которого строка Шкафа стартовала.
    source_key: Mapped[str] = mapped_column(String, nullable=False)
    #: Когда скрипт перенёс фото в приватный бакет. NULL — ещё не перенесено.
    copied_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class DaromPurgeKey(Base):
    __tablename__ = "darom_purge_keys"

    key: Mapped[str] = mapped_column(String, primary_key=True)
    #: Откуда ключ: `item`, `chat`, `avatar`, `autopost`, `wardrobe` — для счётчиков скрипта.
    source: Mapped[str] = mapped_column(String(32), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class DaromReleaseNotice(Base):
    __tablename__ = "darom_release_notices"

    user_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    #: `items` — её вещи перенесены в Шкаф; `closed` — была живая сделка, вещей у неё не было.
    kind: Mapped[str] = mapped_column(String(8), nullable=False)
    #: Когда пуш ушёл (или решено не слать: удалена). NULL — ещё не обработана.
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
