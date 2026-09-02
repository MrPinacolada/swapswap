"""Реферальная регистрация (D-132) — три таблицы: постоянная ссылка, заявка по номеру и исход.

Почему привязка идёт к НОМЕРУ, а не к устройству: детерминированной атрибуции установки на iOS
не существует (фингерпринтинг запрещён безусловно), а вероятностный матч — это он и есть. Телефон
в этом продукте и так является личностью: вход по SMS, номер уникален, стартовый бонус один раз
на номер. Полное обоснование — D-132, контракт — docs/architecture/referral-spec.md.

⚠️ Сырой номер не хранится НИГДЕ, включая логи. В базу едет `hmac_sha256(ключ, номер)`, ключ живёт
только в переменной окружения и в бэкапы не попадает — украденный дамп не восстанавливает ни
одного номера. Это НЕ анонимизация: оператор сопоставить может, значит это по-прежнему ПД со всеми
обязанностями (152-ФЗ), просто дамп без ключа бесполезен. Голого `sha256` тут мало: российских
мобильных номеров меньше миллиарда, и перебор на видеокарте занимает секунды.
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import BigInteger, DateTime, Enum, ForeignKey, Index, String, text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, IdCreatedMixin
from app.models.enums import ReferralClaimStatus, ReferralStatus


class ReferralLink(Base, IdCreatedMixin):
    """Одна постоянная ссылка на человека, создаётся лениво при первом открытии карточки.

    Не пачка одноразовых кодов: ссылку кидают в чат, пересылают дальше и скриншотят, поэтому она
    обязана работать столько же, сколько живёт аккаунт. Отсюда же UNIQUE на владельце — «дай мне
    мою ссылку» должно быть идемпотентно, а не плодить по строке на каждый тап.
    """

    __tablename__ = "referral_links"

    owner_user_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="CASCADE"), unique=True, nullable=False
    )
    # `secrets.token_urlsafe(8)` — 11 символов из 64 бит энтропии. Непрозрачный: по нему нельзя
    # ни узнать id владельца, ни перебрать соседние ссылки. String(16) — запас на смену длины.
    token: Mapped[str] = mapped_column(String(16), unique=True, index=True, nullable=False)


class ReferralPhoneClaim(Base, IdCreatedMixin):
    """Единственная сущность, живущая ДО регистрации приглашённого.

    Лендинг ничего не отправляет на этот номер и ничего о нём не сообщает: он только запоминает
    производную от строки и молчит. Владельца номера мы узнаём тогда и только тогда, когда он
    приходит сам и подтверждает владение нашим же обычным входом по SMS. Отправки третьему лицу
    нет — значит нет и вектора SMS-бомбардировки; действия на основании чужого согласия нет —
    значит нет и ничтожного согласия за другого человека (развязка гейтов, D-132).

    Правовое основание хранения — ст. 6 ч. 1 п. 7 (законный интерес), а НЕ согласие: субъект на
    момент хранения не идентифицирован, а подпись под кнопкой относится к тому, кто заполнял
    форму. Объём минимален, срок короткий, эффекта на человека нет до его собственного входа, и у
    него есть однокликовый способ прекратить обработку («Это не я» удаляет строку физически).
    """

    __tablename__ = "referral_phone_claims"

    # hex-дайджест hmac_sha256 — ровно 64 символа. Индекс: по нему идёт единственный поиск
    # (вход приглашённого) и он же держит партиал-уникальность ниже.
    phone_hmac: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    referral_link_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("referral_links.id", ondelete="CASCADE"), index=True, nullable=False
    )
    status: Mapped[ReferralClaimStatus] = mapped_column(
        Enum(ReferralClaimStatus, name="referral_claim_status"),
        default=ReferralClaimStatus.PENDING,
        server_default=ReferralClaimStatus.PENDING.value,
        nullable=False,
    )
    # Окно на установку (`referral_claim_ttl_days`). После него заявка не потребляется и
    # физически сносится воркером ретеншна: хэш чужого номера без цели хранить нечем оправдать.
    expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), index=True, nullable=False
    )
    consumed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    consumed_user_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="SET NULL")
    )

    __table_args__ = (
        # На номер в моменте живёт максимум ОДНА активная заявка. Партиал (а не обычный UNIQUE)
        # потому, что потреблённые заявки того же номера остаются в таблице до ретеншна.
        #
        # На этом индексе держится last-click-wins: повторный переход по ДРУГОЙ ссылке до
        # потребления перезаписывает `referral_link_id` этой же строки (ON CONFLICT DO UPDATE),
        # а не создаёт вторую. Симметрично поведению Google Play — побеждает последний клик.
        Index(
            "uq_referral_claim_pending_phone",
            "phone_hmac",
            unique=True,
            postgresql_where=text("status = 'PENDING'"),
        ),
    )


class Referral(Base, IdCreatedMixin):
    """Append-only исход приглашения, ровно один на приглашённого за всю жизнь.

    Создаётся СРАЗУ терминальным и только ПОСЛЕ того, как человек сам ответил на шторку. Почему
    не в `/auth/verify`: экран «Это не я» — единственный способ поймать чужой номер, вбитый по
    ошибке или злонамеренно, значит между входом и начислением обязана быть пауза. Промежуточных
    состояний у записи о начислении не существует; если человек не ответил никогда, не происходит
    ничего — заявка тихо истекает по TTL (инвариант 2: молчание не конвертируется в начисление).

    ⚠️ При ОТКАЗЕ строки здесь не появляется вовсе (инвариант 1): она сохранила бы ровно ту связь,
    против которой человек и возразил.

    `UNIQUE(invitee_user_id)` — второй из ДВУХ уровней, которые держат защиту от двойного
    начисления; первый — `FOR UPDATE` на заявке в `referral_service.confirm`.

    ⚠️ Здесь раньше стояло «третий из трёх независимых уровней», третьим назывался
    `idempotency_key` строки журнала (поймано гейтом `tester` 2026-09-02). Формулировка неверна:
    ключ строится из id УЖЕ созданной строки `Referral`, поэтому от появления ВТОРОЙ строки не
    защищает — он про ретрай одной операции, а не про гонку разных.
    """

    __tablename__ = "referrals"

    referral_link_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("referral_links.id", ondelete="CASCADE"), index=True, nullable=False
    )
    referrer_user_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    invitee_user_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="CASCADE"), unique=True, nullable=False
    )
    # SET NULL, а не CASCADE: заявку через 30 дней сносит ретеншн, и исход обязан это пережить —
    # иначе чистка хэшей задним числом стирала бы историю начислений.
    claim_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("referral_phone_claims.id", ondelete="SET NULL")
    )
    status: Mapped[ReferralStatus] = mapped_column(
        Enum(ReferralStatus, name="referral_status"), nullable=False
    )

    __table_args__ = (
        # Суточный кап начислений на пригласившую считается по (referrer, status, created_at).
        Index("ix_referral_referrer_created", "referrer_user_id", "created_at"),
    )
