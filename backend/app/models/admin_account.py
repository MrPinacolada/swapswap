"""D-139 (draft): именная учётка оператора CRM — логин + пароль + обязательный passkey.

До этого вход в CRM был один на всех (общий пароль, D-49/D-50), и журнал D-113 различал
операторов только по IP. Учётка висит на СВОЕЙ строке `users` (`phone = admin:{login}`,
`is_moderator=True`, см. `ADMIN_PHONE_PREFIX` в `models/user.py`): так
`admin_audit_log.moderator_id` и `events.created_by` указывают на конкретного человека, а все
существующие проверки `is_moderator` работают без единой правки.

Супер-админ (`ADMIN_USER_ID`) строки здесь НЕ имеет (security R-24): у одного человека не должно
быть двух путей входа с разными правилами второго фактора. «Есть строка в `admin_accounts`» и
означает «приглашённая учётка, ключ обязателен всегда» (R-28) — отдельной колонки
`mfa_required` нет намеренно, чтобы её нельзя было выключить.

Удаления учётки нет — только `disabled_at` (R-21, R-23). FK на `users` — RESTRICT, а не CASCADE:
история решений оператора обязана пережить любую попытку снести его строку.
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import BigInteger, DateTime, ForeignKey, String, func
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, IdCreatedMixin

# Логин: `^[a-z0-9_.-]{3,32}$`, нижний регистр, не из одних цифр (R-16). Проверяется в схеме.
LOGIN_MAX_LEN = 32
DISPLAY_NAME_MAX_LEN = 60


class AdminAccount(Base, IdCreatedMixin):
    __tablename__ = "admin_accounts"

    user_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="RESTRICT"), unique=True, nullable=False
    )
    login: Mapped[str] = mapped_column(String(LOGIN_MAX_LEN), unique=True, nullable=False)
    # `scrypt$ln=15,r=8,p=3$<salt>$<dk>` (R-12, самоописывающий формат — параметры можно поднять
    # без миграции). NULL после `reset`: пароля у учётки нет, пока человек не пройдёт повторный
    # инвайт. Хеш сюда пишет только `core/security.hash_password`.
    password_hash: Mapped[str | None] = mapped_column(String(255))
    display_name: Mapped[str] = mapped_column(String(DISPLAY_NAME_MAX_LEN), nullable=False)
    # Кто пригласил (создатель инвайта). SET NULL: приглашающий может быть отключён/снесён,
    # а связка «кто привёл» читается и через `invite_id` → `admin_invites.created_by`.
    invited_by: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="SET NULL")
    )
    # Без FK намеренно: `admin_invites.used_by_account_id` уже ссылается сюда, и второй FK в
    # обратную сторону дал бы цикл, который в миграциях и TRUNCATE CASCADE тестов только мешает.
    invite_id: Mapped[int | None] = mapped_column(BigInteger)
    # Единственный способ закрыть доступ (R-21). `users.deleted_at` на админ-строку не ставится
    # НИКОГДА: он ведёт в `account_deleted`, а через 30 дней `pseudonymize_phones` стёр бы имя
    # оператора из журнала.
    disabled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Legal-гейт 03 п. 2: факт и момент согласия на обработку ПД оператора — отдельно от
    # `created_at`, с версией текста (тот же паттерн, что D-51 `handoff_offer_version`).
    # На повторном инвайте (reset) перезаписываются: человек подтверждает согласие заново.
    consent_version: Mapped[str] = mapped_column(String(20), nullable=False)
    consent_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    # R-46: вход/выход в журнал D-113 не пишем (шум); «кто и когда был внутри» отвечают эти два
    # поля плюс строка в app-логе.
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_login_ip: Mapped[str | None] = mapped_column(String(45))  # хватает на IPv6
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )
