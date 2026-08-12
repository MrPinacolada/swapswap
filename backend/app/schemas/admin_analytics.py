"""D-60: контракты раздела «Аналитика» в CRM (зеркалятся в frontend-admin/src/types.ts)."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel


class DayCount(BaseModel):
    day: str  # YYYY-MM-DD, Europe/Moscow (BA-gate: карточки читает владелец в Москве)
    count: int


class SummaryOut(BaseModel):
    tz: str  # "Europe/Moscow" — явный маркер расхождения с UTC-бакетом liquidity-когорты
    dau_today: int
    dau_yesterday: int
    wau_7d: int
    dau_series: list[DayCount]  # 14 дней, для спарклайна
    swipes_7d_take: int
    swipes_7d_skip: int
    deals_7d_requested: int
    deals_7d_accepted: int
    deals_7d_completed: int
    items_7d_uploaded: int
    liquidity_14d_activated: int
    liquidity_14d_handed_over_72h: int
    liquidity_14d_pct: float | None


class AcquisitionRow(BaseModel):
    """Одна UTM-связка: сколько кликов «скачать» она дала за 14 дней и сколько регистраций
    сматчилось с ней (IP-мост, окно 72ч — атрибуция примерная). source=None = без метки."""

    source: str | None
    medium: str | None
    campaign: str | None
    content: str | None
    clicks_14d: int
    users_total: int
    users_14d: int


class AudienceOut(BaseModel):
    """Люди и адопция гардероба/примерки. «Пользователь» здесь = живой обычный аккаунт:
    без посевных (is_seed), без модераторов, без удалённых и без демо-аккаунта Apple-ревью."""

    users_total: int
    users_new_today: int
    users_new_7d: int
    users_series: list[DayCount]  # регистрации по дням, 14 дней, MSK
    tryon_item_users: int  # людей с ≥1 примеркой вещи
    tryon_item_total: int  # всего примерок вещей (SPEND − SPEND_REVERT, кошелёк TRYON)
    tryon_look_users: int  # людей с ≥1 примеркой образа
    tryon_look_total: int  # образов с сохранённым результатом примерки
    tryon_paid_users: int  # людей, купивших хотя бы один пакет (PURCHASE)
    wardrobe_users: int  # людей с ≥1 вещью в гардеробе
    wardrobe_items_total: int
    look_users: int  # людей, собравших ≥1 образ
    looks_total: int
    acquisition: list[AcquisitionRow]  # разбивка «откуда пришли», клики + регистрации
    users_unattributed: int  # регистраций без опознанного источника


class TimeseriesRow(BaseModel):
    day: str  # YYYY-MM-DD (MSK)
    event_type: str  # уже lower()-нормализован
    count: int


class FunnelStage(BaseModel):
    key: str
    label: str
    count: int


class FunnelsOut(BaseModel):
    days: int
    # Entity-joined воронки (честный per-record dropoff по item_id/deal_id) —
    # ВИЗУАЛЬНО отличать от агрегатных ratio ниже (BA-gate).
    items: list[FunnelStage]
    deals: list[FunnelStage]
    deals_attrition: list[FunnelStage]  # declined/cancelled/disputed — контекст отвала
    # Агрегатные ratio (НЕ per-record: sms — pre-auth без коррелятора; feed — страница из N вещей).
    sms_sent: int
    sms_verified: int
    feed_loaded: int
    swipe_right: int


class LiquidityRow(BaseModel):
    city: str | None
    cohort_day: str  # YYYY-MM-DD (UTC — как в liquidity_cohort_sql, метрика №1 не трогается)
    items_activated: int
    handed_over_72h: int
    liquidity_pct: float | None


class EventRow(BaseModel):
    id: int
    created_at: datetime
    event_type: str
    session_id: str | None
    item_id: int | None
    deal_id: int | None
    props: dict[str, Any] | None
