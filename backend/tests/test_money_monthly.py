"""D-138 (draft): помесячная сетка «Фичи» и «Сводка» — календарные месяцы MSK, `null` ≠ 0.

Что здесь заперто (BA-гейт 02 §0, §2, §5 AC-1/5/6/7/9/10/11/25):

1. **Месяц — по Москве.** `2026-08-31T21:30Z` — это сентябрь. Ошибка на границе не роняет ничего,
   она тихо переносит расход из месяца в месяц.
2. **«Последний месяц» = последний завершённый.** 7 сентября — это август, не сентябрь.
3. **До инструментовки — `null`, не 0.** «Мы не считали» и «было ноль» — разные новости.
4. **Ретрай модерации — второй оплаченный проход**, `text_only` — не проход.
5. **Прогноз не растит постоянные**, деление на ноль — прочерк, при пустых данных сводка не падает.
6. **Учётки CRM не активные** — ни в сетке, ни в отчёте, независимо от `seed`. С D-183 (шаг 3а)
   активные за месяц — общее правило `services/activity.py`: модераторы и номера команды тоже
   не активные (их расход в сетке остаётся), Shop — активность, образ дня от автоподбора — нет.
7. **Граница инструментовки — день, не месяц.** До неё — боевые таблицы/события прогона, с неё —
   журнал; внутри одного месяца оба складываются. Примерка образа до границы считается по дате
   ПРОГОНА (события), а не по дате создания образа (прод 2026-09-07: 0 при 17 вызовах). Месяц с
   границей внутри — с данными, но помечен «≈», а не показан нулём (QA F-2).
8. **Образ дня до границы — из журнала, восстановленного миграцией** (амендмент D-138): живые
   образы дня → строки `daily_look` (вызовы = надеваемые вещи до капа, момент = создание
   образа), «Примерка образа» за тот же месяц — события минус эти строки, не ниже нуля;
   повторный бэкфилл — ничего; «впустую» — только с `USAGE_SINCE` (показы не восстановимы).
"""

from __future__ import annotations

import itertools
from datetime import UTC, date, datetime, timedelta

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import get_settings
from app.core.security import create_access_token
from app.models.analytics_event import AnalyticsEvent
from app.models.enums import (
    BgStatus,
    CreditWallet,
    LookSlot,
    TryonCreditType,
    WardrobeSourceType,
)
from app.models.feature_usage import FeatureUsage
from app.models.look import Look
from app.models.look_item import LookItem
from app.models.tryon_credit import TryonCredit
from app.models.tryon_result import TryOnResult
from app.models.user import User
from app.models.wardrobe_item import WardrobeItem
from app.services import feature_usage_backfill, money_monthly
from app.services.fx import FxRate

RATE = FxRate(rate=100.0, source="override", at=None, markup_pct=0.0)
#: «Сейчас» для тестов: 7 сентября 2026, 12:00 MSK — как в BA AC-6.
NOW = datetime(2026, 9, 7, 9, 0, tzinfo=UTC)


def _auth(user_id: int) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_access_token(user_id)}"}


async def _user(sm: async_sessionmaker[AsyncSession], phone: str, **kw: object) -> int:
    async with sm() as s, s.begin():
        u = User(phone=phone, **kw)
        s.add(u)
        await s.flush()
        return u.id


_SPEND_SEQ = itertools.count()


async def _tryon(sm: async_sessionmaker, uid: int, at: datetime, *, spend: bool = True) -> None:
    """Примерка как в проде: строка результата (по ней — расход fashn) и списание из журнала
    (по нему — «активный», D-183 шаг 3а). `spend=False` — только строка результата."""
    async with sm() as s, s.begin():
        s.add(
            TryOnResult(user_id=uid, result_key=f"t/{at.timestamp()}", created_at=at)
        )
        if spend:
            s.add(
                TryonCredit(
                    user_id=uid,
                    wallet=CreditWallet.TRYON,
                    type=TryonCreditType.SPEND,
                    amount=-1,
                    idempotency_key=f"mm-spend-{next(_SPEND_SEQ)}",
                    created_at=at,
                )
            )


async def _usage(
    sm: async_sessionmaker,
    feature: str,
    uid: int | None,
    at: datetime,
    calls: int = 1,
    ref_id: int | None = None,
) -> None:
    async with sm() as s, s.begin():
        s.add(FeatureUsage(feature=feature, user_id=uid, calls=calls, ref_id=ref_id, created_at=at))


async def _event(
    sm: async_sessionmaker, event_type: str, at: datetime, props: dict | None = None
) -> None:
    async with sm() as s, s.begin():
        s.add(AnalyticsEvent(event_type=event_type, props=props, created_at=at))


def _by_key(grid: money_monthly.FeaturesGrid, key: str) -> money_monthly.FeatureSeries:
    return next(f for f in grid.features if f.key == key)


# ── чистые функции месяцев ───────────────────────────────────────────────────────────────────


class TestMonths:
    def test_последний_месяц_это_завершённый(self) -> None:
        # AC-6: 7 сентября → август.
        assert money_monthly.current_month(NOW) == "2026-09"
        assert money_monthly.last_completed_month(NOW) == "2026-08"
        # 1 января 00:30 MSK (= 31 декабря 21:30 UTC) — уже январь, последний — декабрь.
        new_year = datetime(2025, 12, 31, 21, 30, tzinfo=UTC)
        assert money_monthly.current_month(new_year) == "2026-01"
        assert money_monthly.last_completed_month(new_year) == "2025-12"

    def test_границы_месяца_в_utc(self) -> None:
        start, end = money_monthly.month_bounds_utc("2026-09")
        assert start == datetime(2026, 8, 31, 21, 0, tzinfo=UTC)
        assert end == datetime(2026, 9, 30, 21, 0, tzinfo=UTC)

    def test_окно_месяцев(self) -> None:
        assert money_monthly.months_window(3, "2026-09") == ["2026-07", "2026-08", "2026-09"]
        assert money_monthly.months_window(1, "2026-01") == ["2026-01"]
        assert money_monthly.months_window(0, "2026-01") == ["2026-01"]

    def test_мусор_в_месяце_422(self) -> None:
        from app.core.errors import AppError

        with pytest.raises(AppError) as exc:
            money_monthly.parse_month("сентябрь")
        assert exc.value.status_code == 422

    def test_год_за_границами_422_а_не_500(self) -> None:
        # Ревью 14 W-3 / security L-2: `0001-01` ронял `astimezone` OverflowError'ом, `9999-12`
        # + месяц — ValueError; оба — 500 на всей Сводке. Теперь 422 `invalid_month`.
        from app.core.errors import AppError

        for bad in ("0001-01", "1969-12", "2101-01", "9999-12"):
            with pytest.raises(AppError) as exc:
                money_monthly.month_bounds_utc(bad)
            assert exc.value.status_code == 422 and exc.value.error == "invalid_month", bad
        assert money_monthly.parse_month("1970-01") == date(1970, 1, 1)
        assert money_monthly.parse_month("2100-12") == date(2100, 12, 1)


# ── сетка «Фичи» ─────────────────────────────────────────────────────────────────────────────


# ── бэкфилл образа дня (миграция d5e6f7a8b9c0) ───────────────────────────────────────────────

SINCE_UTC = money_monthly._since_utc(money_monthly.USAGE_SINCE)
# Бэкфилл восстанавливает ИСТОРИЮ, когда кап был 4 (обувь в цепочке): миграция передаёт свою
# константу, а не текущую настройку — с 2026-10-19 (SWAP 2.0) кап 3 и обувь вне цепочки.
CAP = 4


async def _wardrobe_item(sm: async_sessionmaker, uid: int) -> int:
    async with sm() as s, s.begin():
        w = WardrobeItem(
            user_id=uid,
            source_type=WardrobeSourceType.OWN,
            original_photo_key="w.jpg",
            bg_status=BgStatus.DONE,
        )
        s.add(w)
        await s.flush()
        return w.id


async def _look(
    sm: async_sessionmaker,
    uid: int,
    wid: int,
    *,
    at: datetime,
    slots: tuple[LookSlot, ...],
    daily: bool = True,
    key: str | None = "tryon/x.jpg",
    failed_slot: str | None = None,
) -> int:
    async with sm() as s, s.begin():
        lk = Look(
            user_id=uid,
            daily_on=at.date() if daily else None,
            tryon_result_key=key,
            tryon_failed_slot=failed_slot,
            created_at=at,
        )
        s.add(lk)
        await s.flush()
        s.add_all([LookItem(look_id=lk.id, wardrobe_item_id=wid, slot=slot) for slot in slots])
        return lk.id


async def _journal(sm: async_sessionmaker, feature: str) -> list[tuple[int | None, int, datetime]]:
    async with sm() as s:
        rows = await s.execute(
            select(FeatureUsage.ref_id, FeatureUsage.calls, FeatureUsage.created_at)
            .where(FeatureUsage.feature == feature)
            .order_by(FeatureUsage.ref_id)
        )
        return [(r, c, at) for r, c, at in rows.all()]


@pytest.mark.asyncio
class TestDailyLookBackfill:
    async def test_рендер_образа_дня_переезжает_из_примерки_в_образ_дня(
        self, sm: async_sessionmaker
    ) -> None:
        # Прод 2026-09-07: образ дня 03.09 (3 надеваемые вещи + аксессуар) прогнан цепочкой —
        # событие `look_tryon_succeeded` со `steps_done=3`; 05.09 — ручная примерка на 2 шага.
        # До бэкфилла всё сидит в «Примерке образа» (5), «Образ дня» — «нет данных с 08.09».
        uid = await _user(sm, "+79990000270")
        wid = await _wardrobe_item(sm, uid)
        sep3 = datetime(2026, 9, 3, 12, 0, tzinfo=UTC)
        sep5 = datetime(2026, 9, 5, 12, 0, tzinfo=UTC)
        sep6 = datetime(2026, 9, 6, 12, 0, tzinfo=UTC)
        daily = await _look(
            sm,
            uid,
            wid,
            at=sep3,
            slots=(LookSlot.TOP, LookSlot.BOTTOM, LookSlot.FOOTWEAR, LookSlot.ACCESSORY),
        )
        # Образ, который воркер УЖЕ записал (журнал включили вечером накануне границы): его
        # бэкфилл не трогает, а откат — не удаляет (created_at строки ≠ created_at образа).
        worker_logged = await _look(sm, uid, wid, at=sep6, slots=(LookSlot.TOP, LookSlot.BOTTOM))
        await _usage(sm, "daily_look", uid, sep6 + timedelta(seconds=40), 2, ref_id=worker_logged)
        steps = {"steps_total": 3, "duration_sec": 40.0}
        await _event(sm, "look_tryon_succeeded", sep3, {"steps_done": 3, **steps})  # образ дня
        await _event(sm, "look_tryon_succeeded", sep5, {"steps_done": 2, **steps})  # руками
        await _event(sm, "look_tryon_succeeded", sep6, {"steps_done": 2, **steps})  # образ дня

        async with sm() as s:
            before = await money_monthly.features_grid(s, get_settings(), RATE, months=2, now=NOW)
        assert _by_key(before, "tryon_look").calls == [0, 7 - 2]  # строка воркера уже вычтена
        assert _by_key(before, "daily_look").calls == [None, 2]
        assert _by_key(before, "daily_look").no_data_before == "2026-09-06"

        async with sm() as s, s.begin():
            inserted = await feature_usage_backfill.backfill_daily_look_usage(
                s, since=SINCE_UTC, cap=CAP
            )
        assert inserted == 1
        assert await _journal(sm, "daily_look") == [
            (daily, 3, sep3),  # аксессуар в fashn не уходит: 3, не 4; момент — создание образа
            (worker_logged, 2, sep6 + timedelta(seconds=40)),
        ]

        async with sm() as s:
            grid = await money_monthly.features_grid(s, get_settings(), RATE, months=2, now=NOW)
        assert grid.months == ["2026-08", "2026-09"]
        look = _by_key(grid, "tryon_look")
        daily_row = _by_key(grid, "daily_look")
        assert look.calls == [0, 2]  # 7 по событиям − 3 − 2 из журнала
        assert daily_row.calls == [None, 5]
        assert daily_row.rub[1] == pytest.approx(5 * daily_row.unit_rub, abs=0.01)
        assert grid.totals_calls == [0, 7]  # вызов не лёг в обе строки
        # Граница данных — первая строка журнала, не `USAGE_SINCE`; сентябрь помечен смешанным.
        assert daily_row.no_data_before == "2026-09-03"
        assert daily_row.estimate_before == "2026-09-03"
        assert "2026-09-03" in daily_row.note and "восстановлены" in daily_row.note
        assert "минус рендеры" in look.note and "образ дня" in look.note
        # Показов до границы нет и не будет — восстановленный рендер не «впустую».
        assert grid.waste_renders == [None, 0]

        # Идемпотентность: второй прогон не вставляет ничего.
        async with sm() as s, s.begin():
            assert (
                await feature_usage_backfill.backfill_daily_look_usage(s, since=SINCE_UTC, cap=CAP)
                == 0
            )
        assert len(await _journal(sm, "daily_look")) == 2

        # Откат удаляет только вставленное бэкфиллом; строка воркера остаётся.
        async with sm() as s, s.begin():
            removed = await feature_usage_backfill.rollback_daily_look_usage(s, since=SINCE_UTC)
        assert removed == 1
        assert [r for r, _, _ in await _journal(sm, "daily_look")] == [worker_logged]

    async def test_без_кадра_ручные_и_после_границы_мимо_кап_и_частичный_по_коду(
        self, sm: async_sessionmaker
    ) -> None:
        uid = await _user(sm, "+79990000271")
        wid = await _wardrobe_item(sm, uid)
        sep2 = datetime(2026, 9, 2, 12, 0, tzinfo=UTC)
        sep4 = datetime(2026, 9, 4, 12, 0, tzinfo=UTC)
        sep10 = datetime(2026, 9, 10, 12, 0, tzinfo=UTC)
        two = (LookSlot.TOP, LookSlot.BOTTOM)
        await _look(sm, uid, wid, at=sep2, slots=two, key=None)  # кадра нет — вызовов не было
        await _look(sm, uid, wid, at=sep2, slots=two, daily=False)  # ручной образ — не образ дня
        await _look(sm, uid, wid, at=sep10, slots=two)  # после границы — пишет воркер
        # Слоистый образ (D-98): 5 надеваемых шагов при капе 4 — пятый режется, как в
        # `_enqueue_renders`.
        layered = await _look(
            sm,
            uid,
            wid,
            at=sep2,
            slots=(
                LookSlot.BOTTOM,
                LookSlot.TOP,
                LookSlot.DRESS,
                LookSlot.OUTERWEAR,
                LookSlot.FOOTWEAR,
            ),
        )
        # Частичный кадр: упал шаг OUTERWEAR — шаги до него включительно оплачены (06 §2.6),
        # обувь после упавшего шага не запускалась.
        partial = await _look(
            sm,
            uid,
            wid,
            at=sep4,
            slots=(LookSlot.FOOTWEAR, LookSlot.OUTERWEAR, LookSlot.TOP, LookSlot.BOTTOM),
            failed_slot="OUTERWEAR",
        )
        # Событий меньше, чем восстановленных вызовов (события анонимны и могли не дойти) —
        # «Примерка образа» не уходит в минус.
        await _event(sm, "look_tryon_succeeded", sep2, {"steps_done": 2, "steps_total": 2})

        async with sm() as s, s.begin():
            inserted = await feature_usage_backfill.backfill_daily_look_usage(
                s, since=SINCE_UTC, cap=CAP
            )
        assert inserted == 2
        assert [(r, c) for r, c, _ in await _journal(sm, "daily_look")] == [
            (layered, 4),
            (partial, 3),
        ]
        async with sm() as s:
            grid = await money_monthly.features_grid(s, get_settings(), RATE, months=1, now=NOW)
        assert _by_key(grid, "tryon_look").calls == [0]
        assert _by_key(grid, "daily_look").calls == [7]
        assert _by_key(grid, "daily_look").no_data_before == "2026-09-02"

    async def test_пустая_база_и_пустой_журнал(self, sm: async_sessionmaker) -> None:
        async with sm() as s, s.begin():
            assert (
                await feature_usage_backfill.backfill_daily_look_usage(s, since=SINCE_UTC, cap=CAP)
                == 0
            )
            assert await feature_usage_backfill.rollback_daily_look_usage(s, since=SINCE_UTC) == 0
        async with sm() as s:
            grid = await money_monthly.features_grid(s, get_settings(), RATE, months=2, now=NOW)
        # Без журнала граница образа дня — по-прежнему `USAGE_SINCE`.
        assert _by_key(grid, "daily_look").no_data_before == "2026-09-08"
        assert _by_key(grid, "daily_look").calls == [None, 0]


# ── сводка ───────────────────────────────────────────────────────────────────────────────────


# ── ручки ────────────────────────────────────────────────────────────────────────────────────


@pytest.mark.asyncio
class TestEndpoints:
    async def test_features_и_summary_модераторские(
        self, api: httpx.AsyncClient, sm: async_sessionmaker
    ) -> None:
        mod = await _user(sm, "+79990000231", is_moderator=True)
        plain = await _user(sm, "+79990000232")
        assert (await api.get("/admin/money/features", headers=_auth(plain))).status_code == 403
        assert (await api.get("/admin/money/summary", headers=_auth(plain))).status_code == 403

        r = await api.get("/admin/money/features", headers=_auth(mod), params={"months": 3})
        assert r.status_code == 200, r.text
        body = r.json()
        assert len(body["months"]) == 3 and body["months"][-1] == body["current_month"]
        assert body["tz"] == "Europe/Moscow" and body["usage_since"] == "2026-09-08"
        assert [f["key"] for f in body["features"]] == list(money_monthly.FEATURE_KEYS)
        assert len(body["active_users"]) == 3
        assert body["rates"]["fashn_call_rub"] > 0

        s = await api.get("/admin/money/summary", headers=_auth(mod))
        assert s.status_code == 200, s.text
        summary = s.json()
        assert summary["month"] == summary["last_completed_month"] and summary["partial"] is False
        assert summary["explain"]["month_now.per_active_rub"]
        assert {row["k"] for row in summary["forecast"]} == {2, 5, 10, 50}
        assert len(summary["acquisition"]["by_channel"]) == 4

        bad = await api.get("/admin/money/summary", headers=_auth(mod), params={"month": "2100-01"})
        assert bad.status_code == 422 and bad.json()["error"] == "month_in_future"
        # За границей года — `invalid_month` (W-3), а не 500 и не «ещё не наступил».
        far = await api.get("/admin/money/summary", headers=_auth(mod), params={"month": "2999-01"})
        assert far.status_code == 422 and far.json()["error"] == "invalid_month"
        old = await api.get("/admin/money/summary", headers=_auth(mod), params={"month": "0001-01"})
        assert old.status_code == 422 and old.json()["error"] == "invalid_month"
        junk = await api.get("/admin/money/summary", headers=_auth(mod), params={"month": "авг"})
        assert junk.status_code == 422
