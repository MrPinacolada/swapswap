"""PickupRequest (D-78) — заявка на услугу «Заберём и выложим сами».

Публичная форма лендинга: человек БЕЗ учётной записи оставляет имя, телефон и город, мы
перезваниваем и приезжаем за вещами. Заявка разбирается модератором в CRM
(NEW → CONTACTED → SCHEDULED → COMPLETED, DECLINED из любого нетерминального).

Правовое основание — п. 5 ч. 1 ст. 6 152-ФЗ (заключение договора по инициативе субъекта),
поэтому отдельного согласия нет и версионировать его нечего. Ретеншн: удаляем через
`pickup_request_retention_days` после терминального статуса (workers/retention).

Чего в таблице СОЗНАТЕЛЬНО нет:
- `user_id`/FK — заявку подают до регистрации; связь с аккаунтом вычисляется LEFT JOIN по
  телефону и живёт ТОЛЬКО в admin-ответе, не в данных;
- точного адреса — форма его не спрашивает, он обсуждается голосом (обещание в privacy §3.11);
- `source_ip`/хеша IP — весь IP-антиабьюз эфемерный, в Valkey (D-60 запрещает IP в хранимых
  данных);
- свободного `moderator_note` — туда неизбежно попал бы тот самый адрес, который мы обещали
  не хранить. Отказ пишется в узкий `decline_reason`.
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import Boolean, DateTime, Enum, Index, String, Text, text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, IdCreatedMixin
from app.models.enums import PickupItemsEstimate, PickupRequestStatus


class PickupRequest(Base, IdCreatedMixin):
    __tablename__ = "pickup_requests"

    # «Номер обращения»: показывается заявителю в success-экране и модератору в CRM. Публичный
    # id строки наружу не отдаём — по нему считается поток заявок.
    public_ref: Mapped[str] = mapped_column(String(12), unique=True, index=True, nullable=False)
    contact_name: Mapped[str] = mapped_column(String(80), nullable=False)
    # Нормализован (sms_service.normalize_phone) на границе API: и дедуп, и LEFT JOIN на users
    # сравнивают строки, поэтому «+7 900…» и «8900…» обязаны стать одной строкой.
    phone: Mapped[str] = mapped_column(String(20), index=True, nullable=False)
    # Свободный текст, не FK и не enum: гео услуги меняется быстрее схемы (сейчас лендинг
    # отдаёт одну Казань), а список городов приложения тут ни при чём.
    city: Mapped[str] = mapped_column(String(80), nullable=False)
    district: Mapped[str | None] = mapped_column(String(80))  # район/метро, НЕ адрес
    items_estimate: Mapped[PickupItemsEstimate] = mapped_column(
        Enum(PickupItemsEstimate, name="pickup_items_estimate"), nullable=False
    )
    comment: Mapped[str | None] = mapped_column(Text)  # ≤500 на границе API
    status: Mapped[PickupRequestStatus] = mapped_column(
        Enum(PickupRequestStatus, name="pickup_request_status"),
        default=PickupRequestStatus.NEW,
        server_default=PickupRequestStatus.NEW.value,
        index=True,
        nullable=False,
    )
    # Клиент сообщил, что виджет капчи не загрузился. НЕ доверенный сигнал (спуфится одним
    # полем в JSON) — это маркер для модератора «строка прошла ослабленную проверку», защита
    # на этом пути держится на honeypot + IP-квотах, а не на флаге.
    captcha_unavailable: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=text("false"), nullable=False
    )
    # ── Метрика: серверная выгрузка конверсий (D-84) ─────────────────────────────────────────
    # ClientID счётчика Яндекс.Метрики, снятый на форме. Нужен, чтобы отправить конверсию С
    # СЕРВЕРА, а не из браузера: клиентская цель не уходит у людей с блокировщиками, а при
    # оплате за конверсии Директ показывает объявление ровно до тех пор, пока видит конверсии.
    # То есть блокировщик у посетительницы тихо душит кампанию.
    #
    # Это НЕ персональные данные в смысле имени и телефона, но это идентификатор браузера, и
    # хранится он рядом с ними. Поэтому: ретеншн общий со строкой заявки (уходит вместе с ней),
    # в логи не пишется, наружу не отдаётся — в admin-схеме его нет.
    # Пусто → конверсию выгрузить нечем (счётчик был заблокирован или не успел ответить).
    ym_client_id: Mapped[str | None] = mapped_column(String(32))
    # Когда конверсия ушла в Метрику. Единственная защита от повторной выгрузки: воркер берёт
    # только строки с NULL. Дедуп получается ТОЧНЫМ — одна строка в базе даёт одну конверсию,
    # потому что повторная заявка с того же телефона строки не создаёт (см. api/pickup.py).
    conversion_uploaded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # ── Атрибуция лида (P2.4, code-fixes.md; BA A1-FR-06) ────────────────────────────────────
    # Заявка с `/zaberem` - самый дешёвый конверсионный шаг воронки, и до этой правки он был
    # единственным, о котором нельзя было сказать, какая кампания его привела: строка знала
    # `ym_client_id`, но не метки. Лендинг прикладывает содержимое того же `sessionStorage`
    # (`swap.utm`), что кормит `/analytics/acquisition`, - иначе клик и лид говорили бы о разных
    # кампаниях по одному визиту, и расхождение нечем было бы объяснить.
    #
    # Все поля опциональны: отсутствие меток лид НЕ блокирует (аналитика не имеет права уронить
    # заявку). Лимиты - те же, что в `acquisition_clicks`: 64 у меток, 128 у фразы и
    # клик-идентификатора, 16 у его вида. Уходят вместе со строкой по её ретеншну.
    utm_source: Mapped[str | None] = mapped_column(String(64))
    utm_medium: Mapped[str | None] = mapped_column(String(64))
    utm_campaign: Mapped[str | None] = mapped_column(String(64))
    utm_content: Mapped[str | None] = mapped_column(String(64))
    utm_term: Mapped[str | None] = mapped_column(String(128))
    click_id: Mapped[str | None] = mapped_column(String(128))
    click_id_kind: Mapped[str | None] = mapped_column(String(16))

    contacted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    scheduled_for: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Якорь ретеншна: ставится при COMPLETED/DECLINED (workers/retention.purge_pickup_requests).
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    decline_reason: Mapped[str | None] = mapped_column(String(200))

    __table_args__ = (
        # Очередь CRM: фильтр по статусу + newest-first — (status, id DESC) закрывает скан.
        Index("ix_pickup_request_status_id", "status", "id"),
        # Волна 0 SWAP 2.0: индекс живёт в базе с давней миграции, а модель о нём не знала —
        # `alembic check` показывал дрейф. Описан здесь, в базе ничего не меняется.
        Index(
            "ix_pickup_conversion_pending",
            "created_at",
            postgresql_where=text("ym_client_id IS NOT NULL AND conversion_uploaded_at IS NULL"),
        ),
    )
