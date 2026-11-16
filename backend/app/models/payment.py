"""Payment — платёж ЮKassa за пакет примерок (D-55).

id (uuid4, строка) = Idempotence-Key запроса создания в ЮKassa: ретрай нашего POST не
создаёт второй платёж на их стороне. Цена и размер пакета — СНАПШОТ на момент создания
(каталог в config может меняться, старый платёж зачисляет то, что покупали).
Достоверность: webhook НЕ доверяет своему телу — платёж перечитывается из API ЮKassa,
сумма сверяется со снапшотом (подмена не пройдёт).
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import BigInteger, DateTime, Enum, ForeignKey, Index, Integer, String, func, text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base
from app.models.enums import PaymentStatus


class Payment(Base):
    __tablename__ = "payments"
    # Волна 0 SWAP 2.0: индексы живут в базе с давней миграции, а модель о них не знала —
    # `alembic check` показывал дрейф. Описаны здесь, в базе ничего не меняется.
    __table_args__ = (
        Index(
            "ix_payments_status_created",
            "status",
            "created_at",
            postgresql_where=text("yookassa_id IS NOT NULL"),
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)  # uuid4 = Idempotence-Key
    user_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    product_key: Mapped[str] = mapped_column(String(32), nullable=False)  # tryon_1|tryon_10|…
    amount_rub: Mapped[int] = mapped_column(Integer, nullable=False)  # снапшот цены, целые ₽
    credits: Mapped[int] = mapped_column(Integer, nullable=False)  # снапшот размера пакета
    status: Mapped[PaymentStatus] = mapped_column(
        Enum(PaymentStatus, name="payment_status"),
        nullable=False,
        default=PaymentStatus.PENDING,
        server_default="PENDING",
    )
    # app (direct APK / RuStore) | landing | bot — аналитика воронки, не бизнес-логика.
    channel: Mapped[str] = mapped_column(String(16), nullable=False)
    # Повод экрана оплаты (`access.OFFER_TRIGGERS`), m22: чтобы воронка «повод → оплата» читалась
    # из самого платежа, а не только из события создания. NULL — сайт и платежи до m22.
    trigger: Mapped[str | None] = mapped_column(String(16))
    # id платежа на стороне ЮKassa; NULL до успешного создания там. Unique — один их платёж
    # не может зачислиться в два наших (guard идемпотентности webhook'а).
    yookassa_id: Mapped[str | None] = mapped_column(String(64), unique=True)
    # hosted-страница оплаты; отдаётся клиенту повторно при анти-дабл-сабмите.
    confirmation_url: Mapped[str | None] = mapped_column(String(500))
    # Возвраты (аудит 2.1). Накопительно: ЮKassa допускает несколько частичных возвратов одного
    # платежа, и без счётчика второй возврат снял бы примерки повторно. Пара «сколько денег
    # вернули / сколько единиц сняли» расходится штатно, когда пакет уже потрачен, — расхождение
    # видно в отчётности и разбирается вручную (approve PM 2026-07-31, вариант А).
    #
    # В КОПЕЙКАХ, в отличие от цены: цену задаём мы и она целая в рублях, а возврат оператор
    # оформляет на любую сумму («вернуть 174.30 ₽»). Целыми рублями такой возврат не мерился —
    # вебхук уходил в вечный 503, и примерки не снимались никогда (ревью D-76).
    refunded_kop: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    refunded_credits: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )
