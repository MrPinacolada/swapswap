"""ChatMessage — deal chat (D-25). Opens on AGREED; immutable (no edit/delete API),
evidence-grade for dispute moderation (D-21). Access is scoped to the deal's two
participants at the service layer; `sender_id IS NULL` marks a platform system message
(e.g. the AGREED seed «договоритесь о встрече»).

Persist-before-broadcast: the row commits, then the WS fanout runs — REST stays the
source of truth and a dropped socket never loses a message.

D-80 (фото в чате): к сообщению можно приложить ОДНО фото — `image_key` в приватном
бакете (префикс `chat/`, отдаётся только по короткой presigned-ссылке). Одна строка = одно
сообщение = максимум одно фото: три фото это три сообщения. Отдельная таблица вложений
отвергнута BA-гейтом — с колонкой ключи приезжают тем же DELETE ... RETURNING, что и строки,
а вторая таблица дала бы вторую точку, где про S3 забудут (это и есть механика появления сирот).

Иммутабельность распространяется на СООБЩЕНИЕ, но не на бинарник: модератор может удалить
объект (`image_removed_at`), и тогда на месте фото рисуется отметка об удалении, а строка,
подпись и метаданные остаются уликой. Без этого пути неисполнимы ни ст. 21 152-ФЗ, ни
требование изображённого по ст. 152.1, ни обязанность прекратить оборот запрещёнки.
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    SmallInteger,
    String,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, IdCreatedMixin


class ChatMessage(Base, IdCreatedMixin):
    __tablename__ = "chat_messages"

    deal_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("deals.id", ondelete="CASCADE"), nullable=False
    )
    # NULL = platform system message (survives a participant's account deletion).
    #
    # ⚠️ Каскад по users НЕ срабатывает при обычном удалении аккаунта: D-33 — это soft-delete
    # (`User.deleted_at`), строка в `users` остаётся жить. Сообщения удалившегося пользователя
    # доживают до `purge_chats`. Прежняя формулировка утверждала обратное, и построенная на ней
    # логика удаления фото дала бы либо сирот в S3, либо потерянные улики (найдено BA-гейтом
    # D-80, 2026-08-01). Единственный владелец жизненного цикла фото — воркер ретеншна.
    sender_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="CASCADE")
    )
    # NULL допустим только когда есть фото (см. CHECK ниже): фото без подписи — обычный случай.
    text: Mapped[str | None] = mapped_column(String(2000))

    # ── D-80: приложенное фото ──────────────────────────────────────────────────────────────
    # Ключ в ПРИВАТНОМ бакете (`chat/<uuid>.<ext>`). NULL = обычное текстовое сообщение либо
    # фото, удалённое модератором (тогда стоит `image_removed_at`).
    image_key: Mapped[str | None] = mapped_column(String(255))
    # Размеры кадра после ресайза — чтобы пузырь занял место ДО загрузки картинки и лента не
    # прыгала; blurhash — размытый плейсхолдер на это время (тот же приём, что у карточек, D-64).
    image_w: Mapped[int | None] = mapped_column(SmallInteger)
    image_h: Mapped[int | None] = mapped_column(SmallInteger)
    image_blurhash: Mapped[str | None] = mapped_column(String(64))
    # Модераторское удаление объекта. Строка остаётся, `image_key` обнуляется, клиент рисует
    # «изображение удалено». Кто удалил — для журнала доступа (ст. 19 ч. 2 + ПП-1119).
    image_removed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    image_removed_by: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="SET NULL")
    )

    __table_args__ = (
        # Cursor pagination per deal, newest-first: (deal_id, id DESC) covers the scan.
        Index("ix_chat_deal_id", "deal_id", "id"),
        # Пустое сообщение невозможно на уровне БД: либо текст, либо фото, либо оба. Третьего
        # состояния нет — иначе «фото без подписи» закодируется пустой строкой и сломает
        # и рендер, и транскрипт. Удалённое модератором фото остаётся валидным: у него есть
        # `image_removed_at`, даже когда ключ уже обнулён и текста не было.
        CheckConstraint(
            "(text IS NOT NULL AND length(btrim(text)) > 0)"
            " OR image_key IS NOT NULL"
            " OR image_removed_at IS NOT NULL",
            name="chk_chat_message_payload",
        ),
        # Свип сирот в S3 ходит по ключам — частичный индекс держит его дешёвым.
        Index("ix_chat_image_key", "image_key", postgresql_where="image_key IS NOT NULL"),
    )
