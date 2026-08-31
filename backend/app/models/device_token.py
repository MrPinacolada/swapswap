"""DeviceToken — цель доставки пуша (D-30 / D-129).

Уникален ТОКЕН, а не пара (user, platform), и это разворот прежнего решения. Три причины,
все из кода, ни одна не про мультидевайс (он получается бесплатным довеском):

1. **Таблица в проде пуста** — токен ни разу не запрашивался мобилкой (заглушка `null` в
   `registerForPush.ts`). Мигрировать нечего; после включения это была бы миграция живых
   токенов.
2. **Без `UNIQUE(token)` возможна доставка ЧУЖОМУ человеку.** Один и тот же токен физически мог
   лежать под двумя `user_id`: A вышла, на том же телефоне вошла B и зарегистрировала токен под
   собой — строка A осталась. Пуш «Тебя выбрали» для A прилетал бы на телефон B. Утечки ПД нет
   (payload обезличен), но это ложное уведомление о чужой сделке на чужом устройстве. Теперь
   строка ПЕРЕЕЗЖАЕТ к последнему вошедшему.
3. **Чистка мёртвых токенов иначе невозможна.** FCM `UNREGISTERED` и APNs `410` возвращают
   ЗНАЧЕНИЕ токена, а не `user_id`; удалять надо `WHERE token = :t`, и без уникальности это
   удалило бы непредсказуемое число строк. Без чистки протухшие токены копятся вечно.

Токен — псевдонимный маршрутный идентификатор; сам пуш несёт только `event_type` + `entity_id`
(+ константный текст при `push_copy_mode="alert"`), см. `services/push.py`. Удаляется каскадом
с пользователем и явно при удалении аккаунта.
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import BigInteger, DateTime, ForeignKey, String, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, IdCreatedMixin


class DeviceToken(Base, IdCreatedMixin):
    __tablename__ = "device_tokens"

    user_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    token: Mapped[str] = mapped_column(String(500), nullable=False)
    platform: Mapped[str] = mapped_column(String(30), nullable=False)  # fcm | ios
    # Не для логики, для разбора: когда APNs вернёт 410, это единственный способ понять, с какой
    # сборки был мёртвый токен. В аналитику не уходит.
    app_version: Mapped[str | None] = mapped_column(String(20))
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )

    __table_args__ = (UniqueConstraint("token", name="uq_device_token_token"),)
