"""D-87: WebAuthn-ключ (passkey) как второй фактор входа в админскую CRM.

Ключ висит на `users.id` — сегодня это всегда `ADMIN_USER_ID`, потому что вход в CRM один на
всех по общему паролю. Это НЕ решение проблемы персонального аудита: два человека, заведшие по
ключу на одну учётку, по-прежнему неотличимы в журнале. Схема к пер-модераторным учёткам готова
(FK на users), сам вход — нет.
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import BigInteger, Boolean, DateTime, ForeignKey, LargeBinary, String, func
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, IdCreatedMixin


class AdminPasskey(IdCreatedMixin, Base):
    __tablename__ = "admin_passkeys"

    user_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    # credential_id приходит от аутентификатора; уникален глобально — по нему ищем ключ при
    # проверке, поэтому unique, а не просто index.
    credential_id: Mapped[bytes] = mapped_column(LargeBinary, unique=True, nullable=False)
    public_key: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    # Счётчик подписей. У синхронизированных passkey (iCloud/Google) он всегда 0 — правило
    # «новый ≤ сохранённого = клон» применимо ТОЛЬКО когда оба больше нуля, иначе владелец
    # получит отказ на втором же входе.
    sign_count: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    # Ключ синхронизируется в облако (iCloud Keychain / Google Password Manager) или живёт в
    # железе. Разница практическая: несинхронизированный ключ умирает вместе с устройством,
    # поэтому флаг показывается в интерфейсе, а не лежит мёртвым полем.
    backed_up: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    label: Mapped[str] = mapped_column(String(60), nullable=False)
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Выключатель ключа (owner 2026-08-22). Не удаление: удалённый ключ нельзя вернуть, а
    # выключенный виден в списке и включается обратно одним тапом.
    #
    # Зачем вообще: пасскей — ВТОРОЙ фактор, и гейт входа смотрит на НАЛИЧИЕ ключей, а не на
    # рубильник в конфиге. Значит первый же заведённый ключ запирает вход на всех устройствах,
    # где этого ключа нет: пароль сам по себе сессии больше не даёт, а пройти челлендж нечем.
    # Владелец с двумя устройствами оказывался снаружи на втором. Выключение ключа на первом
    # возвращает вход по паролю — осознанно, обратимо и с записью в журнал.
    disabled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )
