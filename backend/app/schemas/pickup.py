"""Контракт публичной формы «Заберём и выложим сами» (D-78).

Источник правды — здесь; лендинг зеркалит форму вручную (no shared package). Валидация
проходит ДО обработчика, поэтому кривое тело даёт 422 и НЕ тратит квоту заявителя.
"""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, Field, field_validator, model_validator

from app.models.enums import PickupItemsEstimate, PickupRequestStatus
from app.services.acquisition_service import CLICK_ID_KINDS, clip
from app.services.sms_service import normalize_phone


def _trimmed_non_blank(value: str, message: str) -> str:
    text = value.strip()
    if not text:
        raise ValueError(message)
    return text


class PickupRequestIn(BaseModel):
    contact_name: str = Field(min_length=1, max_length=80)
    # До нормализации длина произвольная («+7 (900) 000-00-00» — 18 символов), потолок стоит
    # только чтобы не тащить в валидатор мегабайт.
    phone: str = Field(min_length=1, max_length=32)
    city: str = Field(min_length=1, max_length=80)
    district: str | None = Field(default=None, max_length=80)
    items_estimate: PickupItemsEstimate
    comment: str | None = Field(default=None, max_length=500)

    # --- анти-абьюз (см. api/pickup.py, порядок операций) ---
    captcha_token: str | None = Field(default=None, max_length=4096)
    # Клиент не смог загрузить виджет SmartCaptcha (или клиентского ключа нет вовсе). Спуфится
    # тривиально — это НЕ защита, а признак «пропусти проверку, но ужесточи квоту и покажи
    # модератору бейдж».
    captcha_unavailable: bool = False
    # Honeypot: поле скрыто стилями, человек его не видит. Заполнено → тихий дроп.
    hp_website: str | None = Field(default=None, max_length=200)

    # D-84: ClientID счётчика Метрики, снятый на форме — по нему конверсия выгружается С СЕРВЕРА
    # (клиентская цель не уходит у людей с блокировщиками). Значение приходит от НЕдоверенного
    # клиента и едет в CSV для стороннего API, поэтому валидатор ниже пропускает только цифры:
    # запятая или перевод строки в этом поле дорисовали бы в выгрузку лишнюю колонку/строку.
    ym_client_id: str | None = Field(default=None, max_length=32)
    # Миллисекунды с монтирования формы. Человек физически не заполнит четыре поля за 3с.
    form_open_ms: int | None = Field(default=None, ge=0)

    # P2.4: метки кампании из того же `sessionStorage` лендинга, что кормит
    # `/analytics/acquisition`. Всё опционально и всё режется молча (см. валидатор ниже) -
    # 422 из-за длинной метки означал бы потерянный лид ради строки в отчёте.
    utm_source: str | None = Field(default=None, max_length=512)
    utm_medium: str | None = Field(default=None, max_length=512)
    utm_campaign: str | None = Field(default=None, max_length=512)
    utm_content: str | None = Field(default=None, max_length=512)
    utm_term: str | None = Field(default=None, max_length=512)
    click_id: str | None = Field(default=None, max_length=512)
    click_id_kind: str | None = Field(default=None, max_length=64)

    @field_validator("contact_name")
    @classmethod
    def _name(cls, v: str) -> str:
        return _trimmed_non_blank(v, "Напиши, как к тебе обращаться.")

    @field_validator("city")
    @classmethod
    def _city(cls, v: str) -> str:
        return _trimmed_non_blank(v, "Укажи город.")

    @field_validator("phone")
    @classmethod
    def _phone(cls, v: str) -> str:
        # Нормализуем ЗДЕСЬ: дальше телефон едет в дедуп и в LEFT JOIN на users — сравнение
        # строк, поэтому «8900…» и «+7900…» обязаны стать одной строкой.
        return normalize_phone(v)

    @field_validator("ym_client_id")
    @classmethod
    def _ym_client_id(cls, v: str | None) -> str | None:
        """ClientID Метрики — десятичное число строкой. Мусор молча превращаем в None: заявка
        важнее аналитики, ронять её из-за кривого идентификатора нельзя."""
        if v is None:
            return None
        text = v.strip()
        return text if text.isdigit() and len(text) <= 32 else None

    @field_validator("district", "comment")
    @classmethod
    def _optional_text(cls, v: str | None) -> str | None:
        if v is None:
            return None
        text = v.strip()
        return text or None

    @field_validator("utm_source", "utm_medium", "utm_campaign", "utm_content")
    @classmethod
    def _utm(cls, v: str | None) -> str | None:
        """Обрезка МОЛЧА, до размера колонки (P2.4). Те же 64, что в `acquisition_clicks`:
        одна метка обязана выглядеть одинаково в обеих таблицах, иначе связка «клик → лид» по
        ней не сойдётся."""
        return clip(v, 64)

    @field_validator("utm_term", "click_id")
    @classmethod
    def _utm_long(cls, v: str | None) -> str | None:
        return clip(v, 128)

    @field_validator("click_id_kind")
    @classmethod
    def _click_id_kind(cls, v: str | None) -> str | None:
        """Имя параметра - только из allowlist сервиса атрибуции. Незнакомое имя означает, что
        мы не знаем, чей это идентификатор, а значит и выгрузить его некуда."""
        kind = clip(v, 16)
        return kind.lower() if kind and kind.lower() in CLICK_ID_KINDS else None

    @model_validator(mode="after")
    def _click_id_pair(self) -> PickupRequestIn:
        """Значение без вида - мусор: неизвестно, чей это идентификатор и куда его выгружать.
        Дропаем пару целиком, как это делает `acquisition_service.record_click`."""
        if self.click_id_kind is None:
            self.click_id = None
        return self


class PickupRequestCreatedOut(BaseModel):
    """Ответ ОДИНАКОВ на всех путях (создание / дедуп / honeypot / timing) — и по форме, и по
    коду 201. Иначе форма превращается в оракул: «этот номер у вас уже есть» перебором."""

    ok: bool = True
    ticket: str


# ---- Admin CRM ------------------------------------------------------------------------------


class AdminPickupMatchedUser(BaseModel):
    """Аккаунт с тем же телефоном, что и в заявке. Не колонка и не FK — совпадение на момент
    чтения: модератору при созвоне важно, поставила ли она уже приложение."""

    id: int
    name: str | None


class AdminPickupRequestItem(BaseModel):
    """Заявка в очереди CRM.

    Телефон есть ЗДЕСЬ и только здесь — по нему модератор перезванивает. В логи и в
    AnalyticsEvent он не уходит никогда (D-60, см. api/pickup.py).
    """

    id: int
    public_ref: str
    contact_name: str
    phone: str
    city: str
    district: str | None
    items_estimate: PickupItemsEstimate
    comment: str | None
    status: PickupRequestStatus
    # Строка прошла ослабленную проверку (виджет капчи не загрузился) — бейдж модератору,
    # чтобы к содержимому отнестись внимательнее. Не признак фрода сам по себе.
    captcha_unavailable: bool
    matched_user: AdminPickupMatchedUser | None
    created_at: datetime
    contacted_at: datetime | None
    scheduled_for: datetime | None
    resolved_at: datetime | None
    decline_reason: str | None


class PickupStatusIn(BaseModel):
    """Ход по маршруту заявки. `decline_reason` обязателен ровно при DECLINED (проверяет
    pickup_service — гард один на все контуры), `scheduled_for` осмыслен только при SCHEDULED."""

    status: PickupRequestStatus
    decline_reason: str | None = Field(default=None, max_length=200)
    scheduled_for: datetime | None = None
