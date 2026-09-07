"""D-138 (draft): раздел «Деньги» в CRM — три таблицы ввода + настройки + CSV.

Тонкий роутер: формулы и итоги — в `services/money_tables.py`. Все ручки за `ModeratorUser`.
Аудит CRUD в `admin_audit_log` не пишем (07-decisions): это не деньги пользователей и
необратимости нет — `created_by`/`updated_at` в строке достаточно.

Сводка и сетка «Фичи» — второй роутер с тем же префиксом (`api/admin_money_report.py`).
"""

from __future__ import annotations

from datetime import date

from fastapi import APIRouter, Query, Response, status

from app.api.deps import ModeratorUser, SessionDep
from app.models.acquisition_spend import AcquisitionSpend
from app.models.fixed_cost import FixedCost
from app.models.founder_hours_log import FounderHoursLog
from app.schemas.admin_money import (
    AcquisitionListOut,
    AcquisitionRowIn,
    AcquisitionRowOut,
    AcquisitionRowPatch,
    FixedCostIn,
    FixedCostOut,
    FixedCostPatch,
    FixedCostsListOut,
    HoursListOut,
    HoursRowIn,
    HoursRowOut,
    HoursRowPatch,
    MoneySettingsIn,
    MoneySettingsOut,
)
from app.services import money_tables

router = APIRouter(prefix="/admin/money", tags=["admin-money"])


def _csv(body: bytes, filename: str) -> Response:
    return Response(
        content=body,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


# ── «Реклама и офлайн» ───────────────────────────────────────────────────────────────────────


@router.get("/acquisition", response_model=AcquisitionListOut)
async def list_acquisition(
    _mod: ModeratorUser,
    session: SessionDep,
    from_: date | None = Query(default=None, alias="from"),
    to: date | None = None,
) -> AcquisitionListOut:
    return await money_tables.acquisition_list_out(session, since=from_, until=to)


@router.get("/acquisition/export.csv")
async def export_acquisition(_mod: ModeratorUser, session: SessionDep) -> Response:
    out = await money_tables.acquisition_list_out(session)
    return _csv(money_tables.acquisition_csv(out), "swap-acquisition.csv")


@router.post("/acquisition", response_model=AcquisitionRowOut, status_code=status.HTTP_201_CREATED)
async def create_acquisition(
    mod: ModeratorUser, session: SessionDep, data: AcquisitionRowIn
) -> AcquisitionRowOut:
    row = await money_tables.create_acquisition(session, data, created_by=mod.id)
    return money_tables.acquisition_row_out(row)


@router.patch("/acquisition/{row_id}", response_model=AcquisitionRowOut)
async def patch_acquisition(
    _mod: ModeratorUser, session: SessionDep, row_id: int, data: AcquisitionRowPatch
) -> AcquisitionRowOut:
    row = await money_tables.patch_acquisition(session, row_id, data)
    return money_tables.acquisition_row_out(row)


@router.delete("/acquisition/{row_id}", status_code=204, response_class=Response)
async def delete_acquisition(_mod: ModeratorUser, session: SessionDep, row_id: int) -> Response:
    await money_tables.delete_row(session, AcquisitionSpend, row_id)
    return Response(status_code=204)


# ── «Постоянные» ─────────────────────────────────────────────────────────────────────────────


@router.get("/fixed-costs", response_model=FixedCostsListOut)
async def list_fixed_costs(_mod: ModeratorUser, session: SessionDep) -> FixedCostsListOut:
    return await money_tables.fixed_costs_list_out(session)


@router.get("/fixed-costs/export.csv")
async def export_fixed_costs(_mod: ModeratorUser, session: SessionDep) -> Response:
    out = await money_tables.fixed_costs_list_out(session)
    return _csv(money_tables.fixed_costs_csv(out), "swap-fixed-costs.csv")


@router.post("/fixed-costs", response_model=FixedCostOut, status_code=status.HTTP_201_CREATED)
async def create_fixed_cost(
    _mod: ModeratorUser, session: SessionDep, data: FixedCostIn
) -> FixedCostOut:
    return money_tables.fixed_cost_out(await money_tables.create_fixed_cost(session, data))


@router.patch("/fixed-costs/{row_id}", response_model=FixedCostOut)
async def patch_fixed_cost(
    _mod: ModeratorUser, session: SessionDep, row_id: int, data: FixedCostPatch
) -> FixedCostOut:
    return money_tables.fixed_cost_out(await money_tables.patch_fixed_cost(session, row_id, data))


@router.delete("/fixed-costs/{row_id}", status_code=204, response_class=Response)
async def delete_fixed_cost(_mod: ModeratorUser, session: SessionDep, row_id: int) -> Response:
    await money_tables.delete_row(session, FixedCost, row_id)
    return Response(status_code=204)


# ── «Часы» ───────────────────────────────────────────────────────────────────────────────────


@router.get("/hours", response_model=HoursListOut)
async def list_hours(
    _mod: ModeratorUser,
    session: SessionDep,
    from_: date | None = Query(default=None, alias="from"),
    to: date | None = None,
) -> HoursListOut:
    return await money_tables.hours_list_out(session, since=from_, until=to)


@router.get("/hours/export.csv")
async def export_hours(_mod: ModeratorUser, session: SessionDep) -> Response:
    out = await money_tables.hours_list_out(session)
    return _csv(money_tables.hours_csv(out), "swap-hours.csv")


@router.post("/hours", response_model=HoursRowOut, status_code=status.HTTP_201_CREATED)
async def create_hours(mod: ModeratorUser, session: SessionDep, data: HoursRowIn) -> HoursRowOut:
    return money_tables.hours_row_out(
        await money_tables.create_hours(session, data, created_by=mod.id)
    )


@router.patch("/hours/{row_id}", response_model=HoursRowOut)
async def patch_hours(
    _mod: ModeratorUser, session: SessionDep, row_id: int, data: HoursRowPatch
) -> HoursRowOut:
    return money_tables.hours_row_out(await money_tables.patch_hours(session, row_id, data))


@router.delete("/hours/{row_id}", status_code=204, response_class=Response)
async def delete_hours(_mod: ModeratorUser, session: SessionDep, row_id: int) -> Response:
    await money_tables.delete_row(session, FounderHoursLog, row_id)
    return Response(status_code=204)


# ── настройки («Готовы вложить всего») ───────────────────────────────────────────────────────


@router.get("/settings", response_model=MoneySettingsOut)
async def get_settings_(_mod: ModeratorUser, session: SessionDep) -> MoneySettingsOut:
    return MoneySettingsOut(capital_rub=await money_tables.get_capital_rub(session))


@router.put("/settings", response_model=MoneySettingsOut)
async def put_settings(
    _mod: ModeratorUser, session: SessionDep, data: MoneySettingsIn
) -> MoneySettingsOut:
    return MoneySettingsOut(
        capital_rub=await money_tables.set_capital_rub(session, data.capital_rub)
    )
