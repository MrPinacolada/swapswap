"""D-138 (draft): контракты сводки и помесячной сетки «Фичи» раздела «Деньги».

Зеркалятся в `frontend-admin/src/types.ts`. `null` везде означает «нет данных» / «делить не на
что» и рисуется прочерком; 0 — честный ноль. Под каждой цифрой сводки — `explain`: формула
словами (серые комментарии Excel), фронт печатает как есть.
"""

from __future__ import annotations

from pydantic import BaseModel

from app.schemas.admin_analytics import MoneyRatesOut
from app.schemas.admin_money import ChannelTotals, HoursMonthRow


class FeatureSubSeriesOut(BaseModel):
    """Разрез внутри строки фичи — ЧАСТЬ её вызовов, не строка сверх. Рисуется подстрокой под
    своей фичей и в `totals` не входит: иначе один и тот же расход лёг бы в месяц дважды."""

    key: str
    title: str
    calls: list[int | None]
    rub: list[float | None]
    #: `YYYY-MM-DD`: до этой даты разреза не существовало — прочерк, а не ноль.
    no_data_before: str | None
    note: str


class FeatureSeriesOut(BaseModel):
    key: str
    #: Заголовок как в `money.features()` (он же в Excel «Фичи»!A8:A14).
    title: str
    unit_rub: float
    unit_label: str
    #: По месяцам, параллельно `months`. `null` — нет данных за месяц (до инструментовки).
    calls: list[int | None]
    rub: list[float | None]
    per_active_rub: list[float | None]
    share_pct: list[float | None]
    #: «Упёрлись в лимит» — ЛЮДЕЙ за месяц (DISTINCT). `null` — не считается (код входа: квота
    #: по номеру до входа) либо до появления журнала.
    quota_hits_users: list[int | None]
    #: «Упёрлись» СОБЫТИЯМИ за месяц (анонимные 402 «кошелёк пуст» до появления журнала) — не
    #: люди, один человек может упереться много раз. Только у `tryon_feed`/`tryon_look` и только
    #: в месяцы до `usage_since`; иначе `null`. Подпись — `quota_hits_note`.
    quota_hits_events: list[int | None] = []
    quota_hits_note: str = ""
    #: YYYY-MM, с которого по этой фиче есть данные; до него — `null` и подпись «нет данных с …».
    no_data_before: str | None
    #: `YYYY-MM-DD`: до этой даты числа фичи — оценка по косвенным строкам (детект — по добавленным
    #: вещам), фронт ставит «≈» рядом с числом. `null` — оценкой не помечается.
    estimate_before: str | None = None
    #: Подпись к точности: у нейромодерации рубли — оценка по кадрам, у остальных — по строкам.
    note: str
    #: Разрезы строки (у «Вещь в гардероб» — «из них товары магазинов», 22.09). Пусто у фич,
    #: которые не делятся; старый фронт поле просто не читает.
    subs: list[FeatureSubSeriesOut] = []


class FeatureTotalsOut(BaseModel):
    calls: list[int | None]
    rub: list[float | None]
    per_active_rub: list[float | None]


class DailyLookWasteOut(BaseModel):
    """«Образ дня: рендеров для тех, кто не заходил» (Excel A54:H57)."""

    renders: list[int | None]
    lost_rub: list[float | None]


class MoneyFeaturesOut(BaseModel):
    months: list[str]
    current_month: str
    #: Текущий месяц ещё идёт — подпись «неполный» у последней колонки.
    partial_last: bool
    usage_since: str
    tz: str
    rates: MoneyRatesOut
    features: list[FeatureSeriesOut]
    totals: FeatureTotalsOut
    active_users: list[int]
    daily_look_waste: DailyLookWasteOut


class SummaryAcquisitionOut(BaseModel):
    """Сводка!B5:C11 — по ВСЕМ строкам «Реклама и офлайн» (лист не режется по месяцу)."""

    ads_total_rub: int
    offline_total_rub: int
    total_rub: int
    hours: float
    users_came: int
    reached_feed: int
    items_brought: int
    #: Реклама / пользователи из рекламы (без офлайна) — Сводка!C9.
    rub_per_user_ads: int | None
    #: Из строки канала «Офлайн-событие» — Сводка!C10/C11.
    rub_per_user_offline: int | None
    rub_per_item_offline: int | None
    #: Сверх Excel: по всем каналам вместе.
    rub_per_user: int | None
    rub_per_item: int | None
    feed_share_pct: float | None
    by_channel: list[ChannelTotals]


class SummaryMonthOut(BaseModel):
    """Сводка «В месяц сейчас» (C14:C19) за выбранный месяц."""

    fixed_rub: int
    #: Таблица «Постоянные» пуста — баннер «не заполнены» (BA AC-1), а не тихий ноль.
    fixed_costs_empty: bool
    variable_rub: float | None
    total_rub: float | None
    active_users: int
    per_active_rub: float | None
    variable_per_active_rub: float | None
    fixed_share_pct: float | None
    #: Строки «Реклама и офлайн» с датой в этом месяце.
    acq_rub: int


class TopFeatureOut(BaseModel):
    key: str
    title: str
    rub: float
    share_pct: float | None
    calls: int


class ForecastRowOut(BaseModel):
    k: int
    active_users: int
    fixed_rub: int
    variable_rub: float | None
    total_rub: float | None
    per_active_rub: float | None


class ForecastFeatureOut(BaseModel):
    key: str
    title: str
    calls: int | None
    rub: float | None
    share_pct: float | None


class RunwayOut(BaseModel):
    capital_rub: int | None
    monthly_total_rub: float | None
    #: Excel Сводка!C43: `Готовы вложить / Всего в месяц`; `null` при нуле или без суммы.
    runway_months: float | None
    runway_until: str | None


class SummaryHoursOut(BaseModel):
    hours_total: float
    items_brought: int
    items_listed: int
    handed_14d: int
    pending_rows: int
    hours_per_handed: float | None
    hours_per_listed: float | None
    handed_share_pct: float | None
    target_share_pct: int
    hours_per_handed_at_target: float | None
    #: Сводка!C51: последний месяц, где передано > 0.
    hours_per_handed_last_month: float | None
    last_month_with_handed: str | None
    by_month: list[HoursMonthRow]


class MoneySummaryOut(BaseModel):
    month: str
    #: Месяц ещё идёт — все цифры «В месяц сейчас» неполные.
    partial: bool
    last_completed_month: str
    current_month: str
    tz: str
    usage_since: str
    rates: MoneyRatesOut
    acquisition: SummaryAcquisitionOut
    month_now: SummaryMonthOut
    top_feature: TopFeatureOut | None
    forecast: list[ForecastRowOut]
    forecast_features_x10: list[ForecastFeatureOut]
    runway: RunwayOut
    hours: SummaryHoursOut
    explain: dict[str, str]
