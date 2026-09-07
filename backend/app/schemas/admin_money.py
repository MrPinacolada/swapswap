"""D-138 (draft): контракты раздела «Деньги» в CRM — три таблицы ввода + настройки.

Зеркалятся в `frontend-admin/src/types.ts`. Правила общие на все ручки (BA-гейт 02 §0):
- деньги — целые рубли, счётчики — целые ≥ 0, часы — decimal шаг 0.25;
- пустое поле формы = `null` в БД, а не 0 (форма обязана отличать «не заполнено» от «ноль»);
- деление на ноль → `null`, никогда не 0 и не HTTP-ошибка;
- денежные производные округлены до целого ₽ (half-up) и в CSV идут той же цифрой.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, Field, field_validator

Channel = Literal["vk_ads", "telegram_seeding", "other_ads", "offline_event"]
Period = Literal["monthly", "yearly"]
Activity = Literal[
    "pickup_trip", "swap_event", "shoot_publish", "moderation", "handover_chat", "other"
]

#: Подписи как в Excel-списках — печатаются в CSV и на экране (порядок фиксированный).
CHANNEL_TITLES: dict[str, str] = {
    "vk_ads": "VK таргет",
    "telegram_seeding": "Telegram посев",
    "other_ads": "Другая реклама",
    "offline_event": "Офлайн-событие",
}
#: Реклама = VK + Telegram + другая; офлайн — событие целиком (Excel «Реклама и офлайн»!A92).
ADS_CHANNELS: tuple[str, ...] = ("vk_ads", "telegram_seeding", "other_ads")
PERIOD_TITLES: dict[str, str] = {"monthly": "ежемесячно", "yearly": "ежегодно"}
ACTIVITY_TITLES: dict[str, str] = {
    "pickup_trip": "Выезд за вещами",
    "swap_event": "Своп / событие",
    "shoot_publish": "Съёмка и выкладка",
    "moderation": "Модерация",
    "handover_chat": "Передачи и переписка",
    "other": "Другое",
}

#: Часов в самом длинном месяце — потолок валидации (06 §1.4).
_MAX_HOURS = 24 * 31


def _not_far_future(value: date) -> date:
    # Не дальше чем на сутки вперёд: разрешает заполнить «сегодня» из другого часового пояса,
    # но ловит опечатку в годе (06 §1.4).
    if value > datetime.now(UTC).date() + timedelta(days=1):
        raise ValueError("дата в будущем")
    return value


class AcquisitionRowIn(BaseModel):
    spent_on: date
    channel: Channel
    title: str | None = Field(default=None, max_length=120)
    money_rub: int = Field(default=0, ge=0)
    hours: Decimal | None = Field(default=None, ge=0, le=_MAX_HOURS, decimal_places=2)
    users_came: int | None = Field(default=None, ge=0)
    reached_feed: int | None = Field(default=None, ge=0)
    items_brought: int | None = Field(default=None, ge=0)
    comment: str | None = Field(default=None, max_length=2000)

    _future = field_validator("spent_on")(_not_far_future)


class AcquisitionRowPatch(BaseModel):
    """PATCH: только присланные поля. `None` для счётчика — это «стереть» (вернуть в «не
    заполнено»), поэтому различаем «не прислали» и «прислали null» через `model_fields_set`."""

    spent_on: date | None = None
    channel: Channel | None = None
    title: str | None = Field(default=None, max_length=120)
    money_rub: int | None = Field(default=None, ge=0)
    hours: Decimal | None = Field(default=None, ge=0, le=_MAX_HOURS, decimal_places=2)
    users_came: int | None = Field(default=None, ge=0)
    reached_feed: int | None = Field(default=None, ge=0)
    items_brought: int | None = Field(default=None, ge=0)
    comment: str | None = Field(default=None, max_length=2000)

    @field_validator("spent_on")
    @classmethod
    def _future(cls, value: date | None) -> date | None:
        return None if value is None else _not_far_future(value)


class AcquisitionRowOut(BaseModel):
    id: int
    spent_on: date
    channel: Channel
    channel_title: str
    title: str | None
    money_rub: int
    hours: float | None
    users_came: int | None
    reached_feed: int | None
    items_brought: int | None
    comment: str | None
    #: `IF(users>0, money/users, "—")` — Excel `I`; целые ₽.
    rub_per_user: int | None
    #: `IF(items>0, money/items, "—")` — Excel `J`.
    rub_per_item: int | None
    created_at: datetime
    updated_at: datetime


class AcquisitionTotals(BaseModel):
    money_rub: int
    hours: float
    users_came: int
    reached_feed: int
    items_brought: int
    rub_per_user: int | None
    rub_per_item: int | None
    #: Сверх Excel: доля дошедших до ленты, % (BA 02 §1 A2 — считает бэк, лишней строки не стоит).
    feed_share_pct: float | None


class ChannelTotals(BaseModel):
    channel: Channel
    channel_title: str
    money_rub: int
    hours: float
    users_came: int
    reached_feed: int
    items_brought: int
    rub_per_user: int | None
    rub_per_item: int | None


class AcquisitionListOut(BaseModel):
    rows: list[AcquisitionRowOut]
    totals: AcquisitionTotals
    #: Ровно четыре строки в фиксированном порядке VK → Telegram → Другая → Офлайн (Excel A87:F90),
    #: даже если по каналу строк нет.
    by_channel: list[ChannelTotals]


class FixedCostIn(BaseModel):
    title: str = Field(min_length=1, max_length=120)
    period: Period
    #: Сырая сумма за период: для `yearly` — годовая целиком, делит бэк.
    amount_rub: int = Field(gt=0)
    comment: str | None = Field(default=None, max_length=2000)


class FixedCostPatch(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=120)
    period: Period | None = None
    amount_rub: int | None = Field(default=None, gt=0)
    comment: str | None = Field(default=None, max_length=2000)


class FixedCostOut(BaseModel):
    id: int
    title: str
    period: Period
    period_title: str
    amount_rub: int
    #: `amount` если monthly, иначе `round(amount / 12)` half-up — read-only производная.
    monthly_rub: int
    comment: str | None
    created_at: datetime
    updated_at: datetime


class FixedCostsListOut(BaseModel):
    rows: list[FixedCostOut]
    #: Σ `monthly_rub`. 0 при пустой таблице — и тогда `empty=true` для баннера «Постоянные не
    #: заполнены» (BA 02 §1 A3: тихий ноль недопустим).
    monthly_total_rub: int
    empty: bool


class HoursRowIn(BaseModel):
    worked_on: date
    activity: Activity
    hours: Decimal = Field(ge=0, le=_MAX_HOURS, decimal_places=2)
    items_brought: int | None = Field(default=None, ge=0)
    items_listed: int | None = Field(default=None, ge=0)
    handed_14d: int | None = Field(default=None, ge=0)
    comment: str | None = Field(default=None, max_length=2000)

    _future = field_validator("worked_on")(_not_far_future)


class HoursRowPatch(BaseModel):
    worked_on: date | None = None
    activity: Activity | None = None
    hours: Decimal | None = Field(default=None, ge=0, le=_MAX_HOURS, decimal_places=2)
    items_brought: int | None = Field(default=None, ge=0)
    items_listed: int | None = Field(default=None, ge=0)
    handed_14d: int | None = Field(default=None, ge=0)
    comment: str | None = Field(default=None, max_length=2000)

    @field_validator("worked_on")
    @classmethod
    def _future(cls, value: date | None) -> date | None:
        return None if value is None else _not_far_future(value)


class HoursRowOut(BaseModel):
    id: int
    worked_on: date
    activity: Activity
    activity_title: str
    hours: float
    items_brought: int | None
    items_listed: int | None
    handed_14d: int | None
    #: `worked_on + 14` — когда пора заполнить `handed_14d`.
    fill_after: date
    #: `fill_after <= сегодня AND handed_14d IS NULL` — плашка «заполнить после ДД.ММ».
    pending: bool
    #: `IF(handed>0, hours/handed, "—")` — построчно, дословно Excel `G` (BA 02 §1 A5).
    hours_per_handed: float | None
    comment: str | None
    created_at: datetime
    updated_at: datetime


class HoursTotals(BaseModel):
    hours: float
    items_brought: int
    items_listed: int
    #: Только заполненные строки; незаполненные — `pending_rows`.
    handed_14d: int
    pending_rows: int
    hours_per_handed: float | None
    hours_per_listed: float | None
    handed_share_pct: float | None


class HoursMonthRow(BaseModel):
    month: str  # YYYY-MM по `worked_on`
    hours: float
    items_listed: int
    handed_14d: int
    hours_per_handed: float | None
    hours_per_listed: float | None


class HoursListOut(BaseModel):
    rows: list[HoursRowOut]
    totals: HoursTotals
    by_month: list[HoursMonthRow]


class MoneySettingsOut(BaseModel):
    #: «Готовы вложить всего, ₽» — null, пока владелец не ввёл.
    capital_rub: int | None


class MoneySettingsIn(BaseModel):
    # Потолок 10 млрд ₽: без него `capital / расход` уводил `runway_until` за пределы `date`
    # (ревью 14 W-3); реальные суммы владельца — на четыре порядка меньше.
    capital_rub: int | None = Field(default=None, gt=0, le=10**10)
