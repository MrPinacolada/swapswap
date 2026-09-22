"""D-138 (draft): «Деньги» — сводка и помесячная сетка «Фичи». Второй роутер с тем же префиксом,
что `api/admin_money.py` (таблицы ввода); логика — в `services/money_monthly.py`."""

from __future__ import annotations

from fastapi import APIRouter

from app.api.deps import ModeratorUser, RedisDep, SessionDep
from app.core.config import get_settings
from app.schemas.admin_analytics import MoneyRatesOut
from app.schemas.admin_money_report import (
    DailyLookWasteOut,
    FeatureSeriesOut,
    FeatureSubSeriesOut,
    FeatureTotalsOut,
    MoneyFeaturesOut,
    MoneySummaryOut,
)
from app.services import fx, money, money_monthly

router = APIRouter(prefix="/admin/money", tags=["admin-money"])


def _rates_out(r: money.Rates) -> MoneyRatesOut:
    return MoneyRatesOut(
        usd_rub=r.usd_rub,
        usd_rub_source=r.usd_rub_source,
        usd_rub_at=r.usd_rub_at,
        usd_rub_markup_pct=r.usd_rub_markup_pct,
        sms_rub=r.sms_rub,
        fashn_call_rub=r.fashn_call_rub,
        neuro_pass_rub_est=r.neuro_pass_rub_est,
        infra_monthly_rub=r.infra_monthly_rub,
    )


@router.get("/features", response_model=MoneyFeaturesOut)
async def money_features(
    _mod: ModeratorUser,
    session: SessionDep,
    redis: RedisDep,
    months: int = 12,
    seed: bool = False,
) -> MoneyFeaturesOut:
    """Лист «Фичи»: вызовы, рубли, на активного, доля, «впустую», «упёрлись» — по календарным
    месяцам MSK, последняя колонка — текущий (неполный) месяц. `null` = нет данных."""
    s = get_settings()
    rate = await fx.usd_rub(redis, s)
    grid = await money_monthly.features_grid(session, s, rate, months=months, include_seed=seed)
    return MoneyFeaturesOut(
        months=grid.months,
        current_month=grid.current_month,
        partial_last=grid.partial_last,
        usage_since=grid.usage_since,
        tz=money_monthly.TZ,
        rates=_rates_out(grid.rates),
        features=[
            FeatureSeriesOut(
                key=f.key,
                title=f.title,
                unit_rub=f.unit_rub,
                unit_label=f.unit_label,
                calls=f.calls,
                # Сетка держит сырые значения; округление — здесь, на выдаче (ревью 14 W-8).
                rub=money_monthly.round2(f.rub),
                per_active_rub=money_monthly.round2(f.per_active_rub),
                share_pct=money_monthly.round1(f.share_pct),
                quota_hits_users=f.quota_hits_users,
                quota_hits_events=f.quota_hits_events,
                quota_hits_note=f.quota_hits_note,
                no_data_before=f.no_data_before,
                estimate_before=f.estimate_before,
                note=f.note,
                subs=[
                    FeatureSubSeriesOut(
                        key=sub.key,
                        title=sub.title,
                        calls=sub.calls,
                        rub=money_monthly.round2(sub.rub),
                        no_data_before=sub.no_data_before,
                        note=sub.note,
                    )
                    for sub in f.subs
                ],
            )
            for f in grid.features
        ],
        totals=FeatureTotalsOut(
            calls=grid.totals_calls,
            rub=money_monthly.round2(grid.totals_rub),
            per_active_rub=money_monthly.round2(grid.totals_per_active),
        ),
        active_users=grid.active_users,
        daily_look_waste=DailyLookWasteOut(
            renders=grid.waste_renders, lost_rub=money_monthly.round2(grid.waste_lost_rub)
        ),
    )


@router.get("/summary", response_model=MoneySummaryOut)
async def money_summary(
    _mod: ModeratorUser,
    session: SessionDep,
    redis: RedisDep,
    month: str | None = None,
    seed: bool = False,
) -> MoneySummaryOut:
    """Лист «Сводка». Без `month` — последний ЗАВЕРШЁННЫЙ месяц (MSK); текущий — только по явному
    выбору, с `partial=true`."""
    s = get_settings()
    rate = await fx.usd_rub(redis, s)
    out = await money_monthly.summary(session, s, rate, month=month, include_seed=seed)
    return MoneySummaryOut(
        month=out.month,
        partial=out.partial,
        last_completed_month=out.last_completed_month,
        current_month=out.current_month,
        tz=money_monthly.TZ,
        usage_since=out.usage_since,
        rates=_rates_out(out.rates),
        acquisition=out.acquisition,
        month_now=out.month_now,
        top_feature=out.top_feature,
        forecast=out.forecast,
        forecast_features_x10=out.forecast_features_x10,
        runway=out.runway,
        hours=out.hours,
        explain=out.explain,
    )
