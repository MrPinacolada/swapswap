"""D-138 (draft): три таблицы ввода раздела «Деньги» — CRUD, итоги, CSV.

Формулы — из Excel-дампа `swap_dengi.xlsx` (BA-гейт 02 §1), воспроизведены дословно с точностью
до паттерна `IF(x>0, a/b, "")` → `None`. Три места, где Excel НЕ образец (там — ограничение
таблиц, а не решение): текстовые даты + `RIGHT()`-группировка (у нас DATE + `strftime`), одна
колонка «В месяц» без разделения «сумма/частота» (у нас сырая сумма + период, делит бэк) и
хардкод Июл–Дек 2026 (у нас — месяцы по данным).

Округление (BA 02 §0): денежные производные — до целого ₽ half-up; «часов на вещь» — 2 знака;
проценты — 1 знак. В CSV идут те же округлённые цифры, что и на экране.
"""

from __future__ import annotations

import codecs
import csv
import io
from collections.abc import Iterable, Sequence
from datetime import UTC, date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError
from app.models.acquisition_spend import AcquisitionSpend
from app.models.fixed_cost import FixedCost
from app.models.founder_hours_log import FounderHoursLog
from app.models.money_setting import MoneySetting
from app.schemas.admin_money import (
    ACTIVITY_TITLES,
    ADS_CHANNELS,
    CHANNEL_TITLES,
    PERIOD_TITLES,
    AcquisitionListOut,
    AcquisitionRowIn,
    AcquisitionRowOut,
    AcquisitionRowPatch,
    AcquisitionTotals,
    ChannelTotals,
    FixedCostIn,
    FixedCostOut,
    FixedCostPatch,
    FixedCostsListOut,
    HoursListOut,
    HoursMonthRow,
    HoursRowIn,
    HoursRowOut,
    HoursRowPatch,
    HoursTotals,
)

#: Через сколько дней после `worked_on` пора заполнить «передано за 14 дней» (Excel H134).
HANDED_FILL_DAYS = 14
#: Цель «доля переданного от выложенного» (Excel Сводка!D50 — «цель — 30%»). Справочно.
HANDED_TARGET_SHARE_PCT = 30
CAPITAL_KEY = "capital_rub"
#: Весь раздел «Деньги» живёт по Москве (BA 02 §0); `money_monthly` берёт зону отсюда.
MSK = ZoneInfo("Europe/Moscow")
#: Ячейка, начинающаяся с одного из этих символов, в Excel исполняется как формула
#: (плюс `\t`/`\r` в начале — см. `_cell`).
_FORMULA_HEADS = ("=", "+", "-", "@")


# ── округление и деление ─────────────────────────────────────────────────────────────────────


def rub(value: float | Decimal | None) -> int | None:
    """Целые рубли, half-up. `round()` Python — banker's, а владелец ждёт школьного округления."""
    if value is None:
        return None
    return int(Decimal(str(value)).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def div_rub(num: float | Decimal | int, den: float | Decimal | int | None) -> int | None:
    """`IF(den>0, num/den, "")` в целых ₽."""
    if den is None or den <= 0:
        return None
    return rub(Decimal(str(num)) / Decimal(str(den)))


def div2(num: float | Decimal | int, den: float | Decimal | int | None) -> float | None:
    """`IF(den>0, num/den, "")` с двумя знаками — часы на вещь, ₽ на активного и т.п."""
    if den is None or den <= 0:
        return None
    return float((Decimal(str(num)) / Decimal(str(den))).quantize(Decimal("0.01"), ROUND_HALF_UP))


def pct(num: float | Decimal | int, den: float | Decimal | int | None) -> float | None:
    """`IF(den>0, num/den×100, "")`, один знак."""
    if den is None or den <= 0:
        return None
    return float((Decimal(str(num)) / Decimal(str(den)) * 100).quantize(Decimal("0.1")))


def _f(value: Decimal | float | None) -> float | None:
    return None if value is None else float(value)


def today_msk(now: datetime | None = None) -> date:
    """Сегодня по Москве. Раньше здесь была UTC-дата, и в окне 00:00–03:00 МСК плашка «заполнить
    после» появлялась на день позже, чем весь остальной раздел (ревью 14 N-1)."""
    return (now or datetime.now(UTC)).astimezone(MSK).date()


# ── acquisition_spend («Реклама и офлайн») ───────────────────────────────────────────────────


def acquisition_row_out(row: AcquisitionSpend) -> AcquisitionRowOut:
    return AcquisitionRowOut(
        id=row.id,
        spent_on=row.spent_on,
        channel=row.channel,
        channel_title=CHANNEL_TITLES.get(row.channel, row.channel),
        title=row.title,
        money_rub=row.money_rub,
        hours=_f(row.hours),
        users_came=row.users_came,
        reached_feed=row.reached_feed,
        items_brought=row.items_brought,
        comment=row.comment,
        rub_per_user=div_rub(row.money_rub, row.users_came),
        rub_per_item=div_rub(row.money_rub, row.items_brought),
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


def acquisition_totals(rows: Sequence[AcquisitionSpend]) -> AcquisitionTotals:
    """ИТОГО (Excel A83:J83): суммы + `IF(Σ>0, Σmoney/Σ, "")`. NULL-счётчики идут как 0."""
    money = sum(r.money_rub for r in rows)
    hours = sum((r.hours or Decimal(0)) for r in rows)
    users = sum(r.users_came or 0 for r in rows)
    feed = sum(r.reached_feed or 0 for r in rows)
    items = sum(r.items_brought or 0 for r in rows)
    return AcquisitionTotals(
        money_rub=money,
        hours=float(hours),
        users_came=users,
        reached_feed=feed,
        items_brought=items,
        rub_per_user=div_rub(money, users),
        rub_per_item=div_rub(money, items),
        feed_share_pct=pct(feed, users),
    )


def by_channel(rows: Sequence[AcquisitionSpend]) -> list[ChannelTotals]:
    """«По каналам» (Excel A87:F90): SUMIF по каждому из четырёх каналов, порядок фиксированный.
    Строка есть всегда, даже без данных — иначе таблица прыгала бы при первом вводе."""
    out: list[ChannelTotals] = []
    for key, title in CHANNEL_TITLES.items():
        sub = [r for r in rows if r.channel == key]
        money = sum(r.money_rub for r in sub)
        users = sum(r.users_came or 0 for r in sub)
        items = sum(r.items_brought or 0 for r in sub)
        out.append(
            ChannelTotals(
                channel=key,
                channel_title=title,
                money_rub=money,
                hours=float(sum((r.hours or Decimal(0)) for r in sub)),
                users_came=users,
                reached_feed=sum(r.reached_feed or 0 for r in sub),
                items_brought=items,
                rub_per_user=div_rub(money, users),
                rub_per_item=div_rub(money, items),
            )
        )
    return out


def ads_totals(channels: Sequence[ChannelTotals]) -> tuple[int, int]:
    """(Реклама всего, пользователей из рекламы) = SUM(B87:B89), SUM(C87:C89) — БЕЗ офлайна."""
    ads = [c for c in channels if c.channel in ADS_CHANNELS]
    return sum(c.money_rub for c in ads), sum(c.users_came for c in ads)


async def list_acquisition(
    session: AsyncSession, *, since: date | None = None, until: date | None = None
) -> list[AcquisitionSpend]:
    q = select(AcquisitionSpend).order_by(AcquisitionSpend.spent_on.desc(), AcquisitionSpend.id)
    if since is not None:
        q = q.where(AcquisitionSpend.spent_on >= since)
    if until is not None:
        q = q.where(AcquisitionSpend.spent_on <= until)
    return list((await session.scalars(q)).all())


async def acquisition_list_out(
    session: AsyncSession, *, since: date | None = None, until: date | None = None
) -> AcquisitionListOut:
    rows = await list_acquisition(session, since=since, until=until)
    return AcquisitionListOut(
        rows=[acquisition_row_out(r) for r in rows],
        totals=acquisition_totals(rows),
        by_channel=by_channel(rows),
    )


async def create_acquisition(
    session: AsyncSession, data: AcquisitionRowIn, *, created_by: int | None
) -> AcquisitionSpend:
    row = AcquisitionSpend(**data.model_dump(), created_by=created_by)
    session.add(row)
    await session.commit()
    await session.refresh(row)
    return row


async def _get_or_404[RowT: (AcquisitionSpend, FixedCost, FounderHoursLog)](
    session: AsyncSession, model: type[RowT], row_id: int
) -> RowT:
    row = await session.get(model, row_id)
    if row is None:
        raise AppError("not_found", "Строки нет.", 404)
    return row


async def patch_acquisition(
    session: AsyncSession, row_id: int, data: AcquisitionRowPatch
) -> AcquisitionSpend:
    row = await _get_or_404(session, AcquisitionSpend, row_id)
    for key, value in data.model_dump(exclude_unset=True).items():
        if key in ("spent_on", "channel", "money_rub") and value is None:
            continue  # обязательные поля стереть нельзя — молча пропускаем
        setattr(row, key, value)
    await session.commit()
    await session.refresh(row)
    return row


async def delete_row[RowT: (AcquisitionSpend, FixedCost, FounderHoursLog)](
    session: AsyncSession, model: type[RowT], row_id: int
) -> None:
    row = await _get_or_404(session, model, row_id)
    await session.delete(row)
    await session.commit()


# ── fixed_costs («Постоянные») ───────────────────────────────────────────────────────────────


def monthly_equiv_rub(period: str, amount_rub: int) -> int:
    """`amount` если ежемесячно, иначе `round(amount/12)` half-up (BA 02 §1 A3)."""
    if period == "yearly":
        return rub(Decimal(amount_rub) / 12) or 0
    return amount_rub


def fixed_cost_out(row: FixedCost) -> FixedCostOut:
    return FixedCostOut(
        id=row.id,
        title=row.title,
        period=row.period,
        period_title=PERIOD_TITLES.get(row.period, row.period),
        amount_rub=row.amount_rub,
        monthly_rub=monthly_equiv_rub(row.period, row.amount_rub),
        comment=row.comment,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


async def list_fixed_costs(session: AsyncSession) -> list[FixedCost]:
    return list((await session.scalars(select(FixedCost).order_by(FixedCost.id))).all())


async def fixed_costs_monthly_total(session: AsyncSession) -> float | None:
    """Σ месячных эквивалентов (Excel Постоянные!C27). `None`, если строк нет ВООБЩЕ — тогда
    `money.report()` берёт фолбэк `cost_infra_monthly_rub`, а раздел «Деньги» показывает баннер
    «Постоянные не заполнены» вместо тихого нуля."""
    rows = await list_fixed_costs(session)
    if not rows:
        return None
    return float(sum(monthly_equiv_rub(r.period, r.amount_rub) for r in rows))


async def fixed_costs_list_out(session: AsyncSession) -> FixedCostsListOut:
    rows = await list_fixed_costs(session)
    return FixedCostsListOut(
        rows=[fixed_cost_out(r) for r in rows],
        monthly_total_rub=sum(monthly_equiv_rub(r.period, r.amount_rub) for r in rows),
        empty=not rows,
    )


async def create_fixed_cost(session: AsyncSession, data: FixedCostIn) -> FixedCost:
    row = FixedCost(**data.model_dump())
    session.add(row)
    await session.commit()
    await session.refresh(row)
    return row


async def patch_fixed_cost(session: AsyncSession, row_id: int, data: FixedCostPatch) -> FixedCost:
    row = await _get_or_404(session, FixedCost, row_id)
    for key, value in data.model_dump(exclude_unset=True).items():
        if key != "comment" and value is None:
            continue
        setattr(row, key, value)
    await session.commit()
    await session.refresh(row)
    return row


# ── founder_hours_log («Часы») ───────────────────────────────────────────────────────────────


def fill_after(worked_on: date) -> date:
    return worked_on + timedelta(days=HANDED_FILL_DAYS)


def is_pending(row: FounderHoursLog, today: date | None = None) -> bool:
    """Две недели прошли, а «передано» не заполнено — плашка на строке (Excel H134)."""
    return row.handed_14d is None and fill_after(row.worked_on) <= (today or today_msk())


def hours_row_out(row: FounderHoursLog, today: date | None = None) -> HoursRowOut:
    return HoursRowOut(
        id=row.id,
        worked_on=row.worked_on,
        activity=row.activity,
        activity_title=ACTIVITY_TITLES.get(row.activity, row.activity),
        hours=float(row.hours),
        items_brought=row.items_brought,
        items_listed=row.items_listed,
        handed_14d=row.handed_14d,
        fill_after=fill_after(row.worked_on),
        pending=is_pending(row, today),
        hours_per_handed=div2(row.hours, row.handed_14d),
        comment=row.comment,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


def hours_totals(rows: Sequence[FounderHoursLog], today: date | None = None) -> HoursTotals:
    """ИТОГО (Excel C123:G123) + доля переданного (Сводка!C50)."""
    hours = sum((r.hours for r in rows), Decimal(0))
    listed = sum(r.items_listed or 0 for r in rows)
    handed = sum(r.handed_14d or 0 for r in rows)
    return HoursTotals(
        hours=float(hours),
        items_brought=sum(r.items_brought or 0 for r in rows),
        items_listed=listed,
        handed_14d=handed,
        pending_rows=sum(1 for r in rows if is_pending(r, today)),
        hours_per_handed=div2(hours, handed),
        hours_per_listed=div2(hours, listed),
        handed_share_pct=pct(handed, listed),
    )


def hours_by_month(rows: Sequence[FounderHoursLog]) -> list[HoursMonthRow]:
    """«По месяцам» (Excel B127:F132), месяц — по `worked_on`, диапазон — по данным, а не
    Июл–Дек. Порядок — от старого к новому."""
    buckets: dict[str, list[FounderHoursLog]] = {}
    for r in rows:
        buckets.setdefault(r.worked_on.strftime("%Y-%m"), []).append(r)
    out: list[HoursMonthRow] = []
    for month in sorted(buckets):
        sub = buckets[month]
        hours = sum((r.hours for r in sub), Decimal(0))
        listed = sum(r.items_listed or 0 for r in sub)
        handed = sum(r.handed_14d or 0 for r in sub)
        out.append(
            HoursMonthRow(
                month=month,
                hours=float(hours),
                items_listed=listed,
                handed_14d=handed,
                hours_per_handed=div2(hours, handed),
                hours_per_listed=div2(hours, listed),
            )
        )
    return out


def hours_per_handed_last_month(by_month: Sequence[HoursMonthRow]) -> float | None:
    """Сводка!C51: последний месяц, где `Σпередано > 0` — условие именно на «передано», а не на
    «есть любые данные» (BA 02 §1 A1, сохранить дословно)."""
    for m in reversed(list(by_month)):
        if m.handed_14d > 0:
            return m.hours_per_handed
    return None


async def list_hours(
    session: AsyncSession, *, since: date | None = None, until: date | None = None
) -> list[FounderHoursLog]:
    q = select(FounderHoursLog).order_by(FounderHoursLog.worked_on.desc(), FounderHoursLog.id)
    if since is not None:
        q = q.where(FounderHoursLog.worked_on >= since)
    if until is not None:
        q = q.where(FounderHoursLog.worked_on <= until)
    return list((await session.scalars(q)).all())


async def hours_list_out(
    session: AsyncSession, *, since: date | None = None, until: date | None = None
) -> HoursListOut:
    rows = await list_hours(session, since=since, until=until)
    today = today_msk()
    return HoursListOut(
        rows=[hours_row_out(r, today) for r in rows],
        totals=hours_totals(rows, today),
        by_month=hours_by_month(rows),
    )


async def create_hours(
    session: AsyncSession, data: HoursRowIn, *, created_by: int | None
) -> FounderHoursLog:
    row = FounderHoursLog(**data.model_dump(), created_by=created_by)
    session.add(row)
    await session.commit()
    await session.refresh(row)
    return row


async def patch_hours(session: AsyncSession, row_id: int, data: HoursRowPatch) -> FounderHoursLog:
    row = await _get_or_404(session, FounderHoursLog, row_id)
    for key, value in data.model_dump(exclude_unset=True).items():
        if key in ("worked_on", "activity", "hours") and value is None:
            continue
        setattr(row, key, value)
    await session.commit()
    await session.refresh(row)
    return row


# ── money_settings ───────────────────────────────────────────────────────────────────────────


async def get_capital_rub(session: AsyncSession) -> int | None:
    row = await session.get(MoneySetting, CAPITAL_KEY)
    return None if row is None or row.value_int is None else int(row.value_int)


async def set_capital_rub(session: AsyncSession, value: int | None) -> int | None:
    row = await session.get(MoneySetting, CAPITAL_KEY)
    if row is None:
        row = MoneySetting(key=CAPITAL_KEY, value_int=value)
        session.add(row)
    else:
        row.value_int = value
    await session.commit()
    return value


# Дневной бюджет на порядок кадров от нейронки (D-0.46, владелец 23.09: «в админке поставлю
# 10 баксов в сутки — и максимум в сутки прогонится кадров на 10 баксов, и так каждый день, пока
# есть что прогонять»). В ЦЕНТАХ, потому что колонка целая; семантику читает
# `shop_frames.is_active` / `submit_batch`: None — не задан (работает env-флаг и потолок позиций),
# 0 — остановлено, > 0 — бюджет в долларах на московские сутки.
FRAMES_BUDGET_KEY = "frames_budget_cents"


async def get_frames_budget_cents(session: AsyncSession) -> int | None:
    row = await session.get(MoneySetting, FRAMES_BUDGET_KEY)
    return None if row is None or row.value_int is None else int(row.value_int)


async def set_frames_budget_cents(session: AsyncSession, value: int | None) -> int | None:
    """Ставит бюджет и КОММИТИТ (как `set_capital_rub`): роутер тонкий, транзакцией владеет
    сервис."""
    row = await session.get(MoneySetting, FRAMES_BUDGET_KEY)
    if row is None:
        row = MoneySetting(key=FRAMES_BUDGET_KEY, value_int=value)
        session.add(row)
    else:
        row.value_int = value
    await session.commit()
    return value


# ── CSV ──────────────────────────────────────────────────────────────────────────────────────


def _cell(value: Any) -> str:
    if value is None:
        return ""  # прочерк на экране = пустая ячейка в файле (Excel-идиома `""`)
    if isinstance(value, bool):
        return "да" if value else "нет"
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, str):
        # CSV-инъекция (CWE-1236, security M-1): `title`/`comment` — свободный текст модератора,
        # а файл открывают двойным кликом в Excel, где `=HYPERLINK(...)`, `+1+1`, `@SUM(...)`
        # исполняются как формулы. Апостроф впереди — стандартная нейтрализация: Excel показывает
        # текст как есть. Числа (`int`/`float`) сюда не заходят, отрицательные суммы целы.
        # Ведущие пробелы Excel игнорирует (`  =x` — формула), а `\t`/`\r` сами триггеры.
        if value and (value[0] in "\t\r" or value.lstrip()[:1] in _FORMULA_HEADS):
            return "'" + value
        return value
    return str(value)


def csv_bytes(headers: Sequence[str], rows: Iterable[Sequence[Any]]) -> bytes:
    """UTF-8 с BOM, разделитель `;`, CRLF — русский Excel открывает двойным кликом без мастера
    импорта (06 §1.2). Числа — уже округлённые (те же, что на экране)."""
    buf = io.StringIO()
    writer = csv.writer(buf, delimiter=";", lineterminator="\r\n")
    writer.writerow(list(headers))
    for row in rows:
        writer.writerow([_cell(v) for v in row])
    return codecs.BOM_UTF8 + buf.getvalue().encode("utf-8")


def acquisition_csv(out: AcquisitionListOut) -> bytes:
    headers = [
        "Дата",
        "Канал",
        "Название",
        "Деньгами, ₽",
        "Часов",
        "Пришло пользователей",
        "Дошли до ленты",
        "Привезли вещей",
        "₽ за пользователя",
        "₽ за вещь",
        "Комментарий",
    ]
    body: list[list[Any]] = [
        [
            r.spent_on,
            r.channel_title,
            r.title,
            r.money_rub,
            r.hours,
            r.users_came,
            r.reached_feed,
            r.items_brought,
            r.rub_per_user,
            r.rub_per_item,
            r.comment,
        ]
        for r in out.rows
    ]
    t = out.totals
    body.append(
        [
            "ИТОГО",
            "",
            "",
            t.money_rub,
            t.hours,
            t.users_came,
            t.reached_feed,
            t.items_brought,
            t.rub_per_user,
            t.rub_per_item,
            "",
        ]
    )
    return csv_bytes(headers, body)


def fixed_costs_csv(out: FixedCostsListOut) -> bytes:
    headers = ["Что", "Как часто", "Сумма, ₽", "В месяц, ₽", "Комментарий"]
    body: list[list[Any]] = [
        [r.title, r.period_title, r.amount_rub, r.monthly_rub, r.comment] for r in out.rows
    ]
    body.append(["ИТОГО в месяц", "", "", out.monthly_total_rub, ""])
    return csv_bytes(headers, body)


def hours_csv(out: HoursListOut) -> bytes:
    headers = [
        "Дата",
        "Что делали",
        "Часов",
        "Вещей привезли",
        "Вещей выложили",
        "Из них передано за 14 дней",
        "Часов на переданную вещь",
        "Заполнить после",
        "Комментарий",
    ]
    body: list[list[Any]] = [
        [
            r.worked_on,
            r.activity_title,
            r.hours,
            r.items_brought,
            r.items_listed,
            r.handed_14d,
            r.hours_per_handed,
            r.fill_after,
            r.comment,
        ]
        for r in out.rows
    ]
    t = out.totals
    body.append(
        [
            "ИТОГО",
            "",
            t.hours,
            t.items_brought,
            t.items_listed,
            t.handed_14d,
            t.hours_per_handed,
            "",
            "",
        ]
    )
    return csv_bytes(headers, body)
