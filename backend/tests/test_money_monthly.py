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
from app.models.category import Category
from app.models.enums import (
    BgStatus,
    CreditWallet,
    ItemStatus,
    LookSlot,
    ShopInteractionOutcome,
    TryonCreditType,
    WardrobeSourceType,
)
from app.models.feature_quota_hit import FeatureQuotaHit
from app.models.feature_usage import FeatureUsage
from app.models.fixed_cost import FixedCost
from app.models.founder_hours_log import FounderHoursLog
from app.models.item import Item
from app.models.look import Look
from app.models.look_item import LookItem
from app.models.money_setting import MoneySetting
from app.models.shop_interaction import ShopInteraction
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
            TryOnResult(user_id=uid, item_id=None, result_key=f"t/{at.timestamp()}", created_at=at)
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


async def _item(sm: async_sessionmaker, uid: int, meta: dict | None, at: datetime) -> int:
    async with sm() as s, s.begin():
        cat = Category(key=f"C{uid}{int(at.timestamp())}", name="Платья", base_price_points=9)
        s.add(cat)
        await s.flush()
        it = Item(
            owner_id=uid,
            category_id=cat.id,
            title="Вещь",
            photos=["items/a.jpg", "items/b.jpg"],
            status=ItemStatus.ACTIVE,
            moderation_meta=meta,
            created_at=at,
        )
        s.add(it)
        await s.flush()
        return it.id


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


@pytest.mark.asyncio
class TestFeaturesGrid:
    async def test_граница_месяца_по_москве(self, sm: async_sessionmaker) -> None:
        # 31 августа 21:30 UTC = 1 сентября 00:30 MSK → сентябрь, и активный он тоже в сентябре.
        uid = await _user(sm, "+79990000201")
        await _tryon(sm, uid, datetime(2026, 8, 31, 21, 30, tzinfo=UTC))
        await _tryon(sm, uid, datetime(2026, 8, 31, 20, 30, tzinfo=UTC))  # ещё август
        async with sm() as s:
            grid = await money_monthly.features_grid(s, get_settings(), RATE, months=2, now=NOW)
        assert grid.months == ["2026-08", "2026-09"]
        assert _by_key(grid, "tryon_feed").calls == [1, 1]
        assert grid.active_users == [1, 1]
        assert grid.partial_last is True

    async def test_ретрай_модерации_второй_проход_а_text_only_не_проход(
        self, sm: async_sessionmaker
    ) -> None:
        # AC-9.
        uid = await _user(sm, "+79990000202")
        aug = datetime(2026, 8, 10, 12, 0, tzinfo=UTC)
        meta = {
            "attempts": [
                {"pass": "text_only", "at": "2026-08-10T12:00:00+00:00"},
                {"pass": "vision", "at": "2026-08-10T12:00:05+00:00"},
                {"pass": "vision", "at": "2026-08-12T09:00:00+00:00"},  # переотправка
            ]
        }
        await _item(sm, uid, meta, aug)
        async with sm() as s:
            grid = await money_monthly.features_grid(s, get_settings(), RATE, months=2, now=NOW)
        f = _by_key(grid, "item_upload")
        assert f.calls == [2, 0]
        assert f.rub[0] is not None and f.rub[0] > 0
        assert f.rub[1] == 0.0

    async def test_проход_без_даты_ложится_по_дате_вещи(self, sm: async_sessionmaker) -> None:
        uid = await _user(sm, "+79990000203")
        jul = datetime(2026, 7, 20, 12, 0, tzinfo=UTC)
        await _item(sm, uid, {"attempts": [{"n": 0}]}, jul)  # старая строка без `at`
        async with sm() as s:
            grid = await money_monthly.features_grid(s, get_settings(), RATE, months=3, now=NOW)
        assert grid.months == ["2026-07", "2026-08", "2026-09"]
        assert _by_key(grid, "item_upload").calls == [1, 0, 0]

    async def test_null_до_инструментовки(self, sm: async_sessionmaker) -> None:
        # AC: до `USAGE_SINCE` daily_look — null, а не 0; в сентябре — уже число. Детект до границы
        # — оценка по добавленным вещам (тут их нет → честный 0, эндпоинт с июля существовал).
        await _user(sm, "+79990000204")
        async with sm() as s, s.begin():
            # Событие — за границей: как у пэкшота/примерки, до неё считают таблицы, после — учёт.
            after = datetime(2026, 9, 10, 12, 0, tzinfo=UTC)
            s.add(AnalyticsEvent(event_type="vision_detect", created_at=after))
        async with sm() as s:
            grid = await money_monthly.features_grid(s, get_settings(), RATE, months=2, now=NOW)
        detect = _by_key(grid, "detect")
        assert detect.calls == [0, 1]
        assert detect.rub[0] == 0.0 and detect.no_data_before is None
        assert detect.estimate_before == "2026-09-08"
        daily = _by_key(grid, "daily_look")
        assert daily.calls == [None, 0]
        # Полная дата, не месяц: фронт печатает «нет данных с 08.09.2026», сентябрь — смешанный.
        assert daily.no_data_before == "2026-09-08" and daily.estimate_before == "2026-09-08"
        assert "уже вычищены" in daily.note and "Примерке образа" in daily.note
        assert daily.quota_hits_users == [None, 0]
        assert _by_key(grid, "login_code").quota_hits_users == [None, None]
        assert grid.waste_renders == [None, 0]
        # Итог за август — по тем фичам, что считались; за сентябрь — с детектом.
        assert grid.totals_calls[0] == 0 and grid.totals_calls[1] == 1

    async def test_детект_до_инструментовки_оценка_по_добавленным_вещам(
        self, sm: async_sessionmaker
    ) -> None:
        # Владелец 2026-09-07: история до `USAGE_SINCE` — из существующих таблиц, на лету.
        # Детект зовётся по разу на свою вещь гардероба (OWN) и на выкладку в ленту; FEED_ITEM в
        # гардеробе, строки до появления эндпоинта (D-67, 2026-07-22) и строки после границы
        # (там уже события) — мимо.
        uid = await _user(sm, "+79990000240")
        seed = await _user(sm, "+79990000241", is_seed=True)
        jul_before_endpoint = datetime(2026, 7, 10, 12, 0, tzinfo=UTC)
        aug = datetime(2026, 8, 5, 12, 0, tzinfo=UTC)
        sep_before = datetime(2026, 9, 5, 12, 0, tzinfo=UTC)
        sep_after = datetime(2026, 9, 10, 12, 0, tzinfo=UTC)

        def own(owner: int, at: datetime, src: WardrobeSourceType) -> WardrobeItem:
            return WardrobeItem(
                user_id=owner,
                source_type=src,
                original_photo_key="w.jpg",
                bg_status=BgStatus.DONE,
                created_at=at,
            )

        async with sm() as s, s.begin():
            s.add(own(uid, jul_before_endpoint, WardrobeSourceType.OWN))  # эндпоинта не было
            s.add(own(uid, aug, WardrobeSourceType.OWN))
            s.add(own(uid, aug, WardrobeSourceType.FEED_ITEM))  # из ленты — без детекта
            s.add(own(seed, aug, WardrobeSourceType.OWN))  # посев — вне счёта
            s.add(own(uid, sep_before, WardrobeSourceType.OWN))
            s.add(own(uid, sep_after, WardrobeSourceType.OWN))  # после границы — по событиям
            s.add(AnalyticsEvent(event_type="vision_detect", created_at=sep_after))
        await _item(sm, uid, None, aug)  # выкладка в ленту — детект на первом кадре
        async with sm() as s:
            grid = await money_monthly.features_grid(s, get_settings(), RATE, months=3, now=NOW)
        assert grid.months == ["2026-07", "2026-08", "2026-09"]
        detect = _by_key(grid, "detect")
        assert detect.calls == [0, 2, 2]
        assert detect.rub[1] == pytest.approx(2 * detect.unit_rub, abs=0.01)
        assert detect.no_data_before is None
        assert detect.estimate_before == money_monthly.USAGE_SINCE.isoformat()
        assert "оценка" in detect.note and "по событиям" in detect.note
        # «≈» стоит там, где числа до границы — оценка (детект), смесь с образом дня (примерка
        # образа) или дни до включения счётчика внутри месяца (образ дня, пэкшот). Примерка из
        # ленты и код входа считаются по строкам своих вызовов всё время — без пометки.
        marked = {f.key: f.estimate_before for f in grid.features if f.estimate_before}
        assert marked == {
            "detect": "2026-09-08",
            "tryon_look": "2026-09-08",
            "daily_look": "2026-09-08",
            "wardrobe_add": "2026-09-07",
        }

    async def test_упёрлись_событиями_до_журнала(self, sm: async_sessionmaker) -> None:
        # До `USAGE_SINCE` людей в «упёрлись» нет (журнал не писался), но есть анонимные 402
        # «кошелёк пуст». Отдаются СОБЫТИЯМИ отдельным рядом — не подмешиваются к людям; до
        # первого события (2026-08-16) — прочерк; после границы — прочерк (там люди).
        await _user(sm, "+79990000242")
        jul = datetime(2026, 7, 20, 12, 0, tzinfo=UTC)
        aug = datetime(2026, 8, 20, 12, 0, tzinfo=UTC)
        sep_after = datetime(2026, 9, 10, 12, 0, tzinfo=UTC)
        async with sm() as s, s.begin():
            s.add(AnalyticsEvent(event_type="tryon_no_credits", created_at=jul))  # до событий
            s.add(AnalyticsEvent(event_type="tryon_no_credits", created_at=aug))
            s.add(AnalyticsEvent(event_type="tryon_no_credits", created_at=aug))
            s.add(AnalyticsEvent(event_type="look_tryon_no_credits", created_at=aug))
            s.add(AnalyticsEvent(event_type="tryon_no_credits", created_at=sep_after))
        async with sm() as s:
            grid = await money_monthly.features_grid(s, get_settings(), RATE, months=3, now=NOW)
        feed = _by_key(grid, "tryon_feed")
        look = _by_key(grid, "tryon_look")
        assert feed.quota_hits_events == [None, 2, None]
        assert look.quota_hits_events == [None, 1, None]
        assert feed.quota_hits_users == [None, None, 0]  # людей до журнала по-прежнему нет
        assert "не людей" in feed.quota_hits_note and "не людей" in look.quota_hits_note
        detect = _by_key(grid, "detect")
        assert detect.quota_hits_events == [None, None, None] and detect.quota_hits_note == ""

    async def test_посевные_и_учётки_crm(self, sm: async_sessionmaker) -> None:
        # AC-25: учётка CRM — никогда; посев — по флагу.
        seed = await _user(sm, "+79990000205", is_seed=True)
        mod = await _user(sm, "admin:anya", is_moderator=True)
        human = await _user(sm, "+79990000206")
        # Ревью 14 W-1: вызовы владельца-модератора с реальным телефоном — настоящие деньги, в
        # расходе остаются (критерий расхода — префикс `admin:`, не флаг). Но активным он не
        # считается: D-183, шаг 3а, решение владельца 12.10 — «модераторы пользователями не
        # считаются нигде» (активных считает `services/activity.py`).
        owner = await _user(sm, "+79990000208", is_moderator=True)
        aug = datetime(2026, 8, 5, 12, 0, tzinfo=UTC)
        for uid in (seed, mod, human, owner):
            await _tryon(sm, uid, aug)
        async with sm() as s:
            plain = await money_monthly.features_grid(
                s, get_settings(), RATE, months=1, end_month="2026-08", now=NOW
            )
            withseed = await money_monthly.features_grid(
                s, get_settings(), RATE, months=1, end_month="2026-08", include_seed=True, now=NOW
            )
        assert _by_key(plain, "tryon_feed").calls == [2] and plain.active_users == [1]
        assert _by_key(withseed, "tryon_feed").calls == [3] and withseed.active_users == [2]

    async def test_активные_за_месяц_по_общему_правилу(self, sm: async_sessionmaker) -> None:
        # D-183, шаг 3а: помесячные активные — те же действия и те же люди, что «активные» во
        # всей CRM (`services/activity.py`), окно — календарный месяц по Москве. Считаются:
        # свайп Shop (раньше Shop не было вовсе) и примерка по списанию из журнала. Не
        # считаются: модератор с обычным номером, номер команды, строка результата примерки без
        # списания (раньше считалась), образ дня от автоподбора (раньше считался).
        from app.services import activity

        aug = datetime(2026, 8, 5, 12, 0, tzinfo=UTC)
        shopper = await _user(sm, "+79990000260")
        spender = await _user(sm, "+79990000261")
        result_only = await _user(sm, "+79990000262")
        daily = await _user(sm, "+79990000263")
        owner = await _user(sm, "+79990000264", is_moderator=True)
        team = await _user(sm, activity.TEAM_PHONES[0])
        border = await _user(sm, "+79990000265")
        await _tryon(sm, spender, aug)
        await _tryon(sm, result_only, aug, spend=False)
        async with sm() as s, s.begin():
            s.add(
                ShopInteraction(
                    user_id=shopper,
                    outcome=ShopInteractionOutcome.HEART,
                    lane="ADULT",
                    created_at=aug,
                )
            )
            s.add(
                Look(
                    user_id=daily,
                    title="Образ дня",
                    daily_on=aug.date(),
                    kind="daily",
                    created_at=aug,
                )
            )
            for uid in (owner, team):
                s.add(
                    ShopInteraction(
                        user_id=uid,
                        outcome=ShopInteractionOutcome.SKIP,
                        lane="ADULT",
                        created_at=aug,
                    )
                )
                s.add(Look(user_id=uid, title="Свой", created_at=aug))
            # 31 августа 21:30 UTC = 1 сентября 00:30 MSK: это сентябрь, не август.
            s.add(
                ShopInteraction(
                    user_id=border,
                    outcome=ShopInteractionOutcome.SKIP,
                    lane="ADULT",
                    created_at=datetime(2026, 8, 31, 21, 30, tzinfo=UTC),
                )
            )
        async with sm() as s:
            grid = await money_monthly.features_grid(
                s, get_settings(), RATE, months=2, end_month="2026-09", now=NOW
            )
        assert grid.months == ["2026-08", "2026-09"]
        assert grid.active_users == [2, 1]  # август: shopper, spender; сентябрь: border
        # Расход по-прежнему видит обе строки результата: деньги за них потрачены.
        assert _by_key(grid, "tryon_feed").calls == [2, 0]

    async def test_гардероб_и_примерка_из_ленты_после_инструментовки_по_журналу(
        self, sm: async_sessionmaker
    ) -> None:
        # Ревью 14 W-4: до `USAGE_SINCE` — по боевым таблицам (они худеют задним числом), после —
        # только по журналу `feature_usage`. Строка таблицы после границы без журнала не считается.
        uid = await _user(sm, "+79990000209")
        before = datetime(2026, 9, 5, 12, 0, tzinfo=UTC)
        after = datetime(2026, 9, 10, 12, 0, tzinfo=UTC)
        async with sm() as s, s.begin():
            for at in (before, after):
                s.add(
                    WardrobeItem(
                        user_id=uid,
                        source_type=WardrobeSourceType.OWN,
                        original_photo_key="w.jpg",
                        bg_status=BgStatus.DONE,
                        bg_packshot=True,
                        created_at=at,
                    )
                )
        await _tryon(sm, uid, before)
        await _tryon(sm, uid, after)
        await _usage(sm, "wardrobe_add", uid, after, ref_id=7)
        await _usage(sm, "tryon_feed", uid, after, ref_id=8)
        async with sm() as s:
            grid = await money_monthly.features_grid(s, get_settings(), RATE, months=1, now=NOW)
        wardrobe = _by_key(grid, "wardrobe_add")
        feed = _by_key(grid, "tryon_feed")
        # 1 из таблицы (до границы) + 1 из журнала (после); строка таблицы после границы — мимо.
        assert wardrobe.calls == [2] and feed.calls == [2]
        assert "по журналу" in wardrobe.note and "по журналу" in feed.note

    async def test_пэкшоты_товаров_магазина_видны_разрезом_внутри_строки(
        self, sm: async_sessionmaker
    ) -> None:
        # Владелец 22.09: каталог чужой, и «сколько мы платим за товары магазинов» — другой
        # вопрос, чем «сколько платим за вещи людей». Разрез — ЧАСТЬ строки, а не восьмая фича:
        # иначе один и тот же пэкшот попал бы в месячный расход дважды.
        uid = await _user(sm, "+79990000275")
        after = datetime(2026, 9, 10, 12, 0, tzinfo=UTC)
        await _usage(sm, "wardrobe_add", uid, after, ref_id=1)
        await _usage(sm, "wardrobe_add_shop", uid, after, ref_id=2)
        await _usage(sm, "wardrobe_add_shop", uid, after, ref_id=3)
        async with sm() as s:
            grid = await money_monthly.features_grid(s, get_settings(), RATE, months=1, now=NOW)
        wardrobe = _by_key(grid, "wardrobe_add")
        assert wardrobe.calls == [3], "строка обязана считать ОБА источника вместе"
        sub = wardrobe.subs[0]
        assert sub.key == "wardrobe_add_shop" and sub.calls == [2]
        assert sub.rub == [pytest.approx(2 * wardrobe.unit_rub, abs=0.01)]
        # Разрез в тоталы не входит — иначе тот же расход лёг бы в месяц дважды.
        assert grid.totals_calls[0] == sum(
            f.calls[0] or 0 for f in grid.features if f.calls[0] is not None
        )
        # Прочерк, а не ноль, до дня, когда товары магазина вообще появились в шкафу.
        before = money_monthly.month_key(
            money_monthly.add_months(money_monthly.SHOP_WARDROBE_SINCE, -1)
        )
        async with sm() as s:
            past = await money_monthly.features_grid(
                s, get_settings(), RATE, months=1, end_month=before, now=NOW
            )
        assert _by_key(past, "wardrobe_add").subs[0].calls == [None]

    async def test_примерка_образа_до_границы_по_дате_прогона_а_не_создания_образа(
        self, sm: async_sessionmaker
    ) -> None:
        # Прод 2026-09-07: «Примерка образа» за сентябрь — 0 при семи прогонах и 17 вызовах fashn
        # за 1–7 сентября. Строка `looks` держит дату СОЗДАНИЯ образа и только последний кадр:
        # прогоны сентября на августовском образе ложились в август, повторные прогоны терялись
        # вовсе. Источник до `USAGE_SINCE` — события прогона (дата прогона × шагов); журнал пуст
        # (сегодня 07.09, граница 08.09). Образ, созданный 03.09 и прогнанный в тот же день, —
        # в сентябре; событие после границы — мимо (там считает журнал).
        uid = await _user(sm, "+79990000260")
        aug5 = datetime(2026, 8, 5, 12, 0, tzinfo=UTC)
        aug20 = datetime(2026, 8, 20, 12, 0, tzinfo=UTC)
        sep3 = datetime(2026, 9, 3, 12, 0, tzinfo=UTC)
        sep5 = datetime(2026, 9, 5, 12, 0, tzinfo=UTC)
        sep10 = datetime(2026, 9, 10, 12, 0, tzinfo=UTC)
        async with sm() as s, s.begin():
            w = WardrobeItem(
                user_id=uid,
                source_type=WardrobeSourceType.FEED_ITEM,
                original_photo_key="w.jpg",
                bg_status=BgStatus.DONE,
                created_at=aug5,
            )
            s.add(w)
            await s.flush()
            old = Look(user_id=uid, title="Август", tryon_result_key="tryon/a.jpg", created_at=aug5)
            new = Look(
                user_id=uid, title="Сентябрь", tryon_result_key="tryon/b.jpg", created_at=sep3
            )
            s.add_all([old, new])
            await s.flush()
            old_id = old.id
            # Состав образов НЕ источник: по нему прежний код дал бы август 2 / сентябрь 3.
            s.add_all(
                [
                    LookItem(look_id=old.id, wardrobe_item_id=w.id, slot=LookSlot.TOP),
                    LookItem(look_id=old.id, wardrobe_item_id=w.id, slot=LookSlot.BOTTOM),
                    LookItem(look_id=new.id, wardrobe_item_id=w.id, slot=LookSlot.TOP),
                    LookItem(look_id=new.id, wardrobe_item_id=w.id, slot=LookSlot.BOTTOM),
                    LookItem(look_id=new.id, wardrobe_item_id=w.id, slot=LookSlot.FOOTWEAR),
                ]
            )
        steps = {"steps_total": 3, "duration_sec": 40.0}
        await _event(sm, "look_tryon_succeeded", aug5, {"steps_done": 2, **steps})  # первый прогон
        await _event(sm, "look_tryon_failed", aug20, {"steps_done": 0})  # упал на 1-м шаге → 1
        await _event(sm, "look_tryon_succeeded", sep3, {"steps_done": 2, **steps})  # повтор старого
        await _event(sm, "look_tryon_succeeded", sep3, {"steps_done": 3, **steps})  # образ от 03.09
        await _event(
            sm, "look_tryon_partial", sep5, {"steps_done": 1, **steps}
        )  # упавший шаг — вызов
        await _event(sm, "look_tryon_succeeded", sep10, {"steps_done": 5, **steps})  # после границы
        await _usage(sm, "tryon_look", uid, sep10, calls=3, ref_id=old_id)  # …считает журнал
        async with sm() as s:
            grid = await money_monthly.features_grid(s, get_settings(), RATE, months=2, now=NOW)
        assert grid.months == ["2026-08", "2026-09"]
        look = _by_key(grid, "tryon_look")
        assert look.calls == [2 + 1, 2 + 3 + (1 + 1) + 3]
        assert look.rub[1] == pytest.approx(10 * look.unit_rub, abs=0.01)
        assert look.no_data_before is None and look.estimate_before == "2026-09-08"
        assert "по событиям прогона" in look.note and "образ дня" in look.note

    async def test_граница_внутри_месяца_помечена_смешанным_а_не_нулём(
        self, sm: async_sessionmaker
    ) -> None:
        # QA F-2: счётчики образа дня и пэкшота включены ВНУТРИ сентября (08.09 и 07.09), а
        # `no_data_before` был месяцем — и «0» за 1–7 сентября читался как «было ноль». Теперь
        # граница — полная дата (фронт печатает «нет данных с 08.09.2026»), сентябрь — с данными,
        # но смешанный: «≈» через `estimate_before`. `_has_data` сравнивает по месяцу.
        assert money_monthly._has_data("2026-09", "2026-09-08") is True
        assert money_monthly._has_data("2026-08", "2026-09-08") is False
        assert money_monthly._has_data("2026-09", "2026-09") is True
        async with sm() as s:
            grid = await money_monthly.features_grid(s, get_settings(), RATE, months=2, now=NOW)
        wardrobe = _by_key(grid, "wardrobe_add")
        daily = _by_key(grid, "daily_look")
        look = _by_key(grid, "tryon_look")
        assert wardrobe.no_data_before == "2026-09-07" and wardrobe.estimate_before == "2026-09-07"
        assert daily.no_data_before == "2026-09-08" and daily.estimate_before == "2026-09-08"
        assert look.no_data_before is None and look.estimate_before == "2026-09-08"
        assert wardrobe.calls == [None, 0] and daily.calls == [None, 0] and look.calls == [0, 0]
        # Куда делись рендеры образа дня до границы — сказано в обеих подписях.
        assert "Примерке образа" in daily.note and "образа дня" in look.note
        assert _by_key(grid, "tryon_feed").estimate_before is None
        assert _by_key(grid, "login_code").estimate_before is None

    async def test_впустую_судится_по_суткам_от_рендера(self, sm: async_sessionmaker) -> None:
        # Волна 0 SWAP 2.0 (§3.3): окно показа — МЕСТНЫЕ сутки города, рендер делается в них же,
        # значит окно закрыто не позже чем через 24 часа в любом поясе. Рендер 20 ч назад ещё НЕ
        # «впустую» (во Владивостоке его можно открыть), 25 ч назад — уже да. Строка расхода
        # пишется на каждый шаг: три шага одного образа — один рендер впустую, не три
        # (tester MINOR-3). Даты — после `USAGE_SINCE` (п. 8).
        uid = await _user(sm, "+79990000210")
        now = datetime(2026, 9, 13, 21, 30, tzinfo=UTC)
        await _usage(sm, "daily_look", uid, now - timedelta(hours=20), ref_id=201)
        for _ in range(3):
            await _usage(sm, "daily_look", uid, now - timedelta(hours=25), ref_id=202)
        async with sm() as s:
            grid = await money_monthly.features_grid(s, get_settings(), RATE, months=1, now=now)
        assert grid.months == ["2026-09"]
        assert grid.waste_renders == [1]

    async def test_рендер_впустую(self, sm: async_sessionmaker) -> None:
        # AC-10: рендер за прошедший день без показа — впустую; с показом — нет; сегодняшний —
        # ещё не считается (окно показа открыто). «Сейчас» — после `USAGE_SINCE`: до неё показы
        # не восстановимы, и рендер без пары «впустую» не считается (п. 8).
        uid = await _user(sm, "+79990000207")
        now = datetime(2026, 9, 14, 9, 0, tzinfo=UTC)
        yesterday = now - timedelta(days=1, hours=1)
        await _usage(sm, "daily_look", uid, yesterday, calls=3, ref_id=101)  # впустую
        await _usage(sm, "daily_look", uid, yesterday, calls=2, ref_id=102)
        await _usage(sm, "daily_look_revealed", uid, yesterday, calls=0, ref_id=102)  # показан
        await _usage(sm, "daily_look", uid, now, calls=2, ref_id=103)  # сегодня — рано судить
        # Восстановленный рендер до границы без показа — НЕ впустую (показ не восстановим).
        await _usage(sm, "daily_look", uid, datetime(2026, 9, 3, 12, 0, tzinfo=UTC), 2, ref_id=100)
        async with sm() as s:
            grid = await money_monthly.features_grid(s, get_settings(), RATE, months=1, now=now)
        assert grid.waste_renders == [1]
        # Волна 0 SWAP 2.0: вызов примерки — кредиты режима (balanced = 2), не один кредит.
        assert grid.waste_lost_rub == [round(3 * grid.rates.tryon_call_rub, 2)]
        assert _by_key(grid, "daily_look").calls == [9]
        # Журнал начинается 03.09 — «нет данных с 03.09.2026», не с 08.09.
        assert _by_key(grid, "daily_look").no_data_before == "2026-09-03"

    async def test_упёрлись_считает_людей_а_не_разы(self, sm: async_sessionmaker) -> None:
        # AC-11: PK (user, feature, день) — один человек трижды за день = 1; два дня = всё равно 1.
        uid = await _user(sm, "+79990000208")
        other = await _user(sm, "+79990000209")
        async with sm() as s, s.begin():
            s.add(FeatureQuotaHit(user_id=uid, feature="wardrobe_add", hit_on=date(2026, 9, 2)))
            s.add(FeatureQuotaHit(user_id=uid, feature="wardrobe_add", hit_on=date(2026, 9, 3)))
            s.add(FeatureQuotaHit(user_id=other, feature="wardrobe_add", hit_on=date(2026, 9, 3)))
            s.add(FeatureQuotaHit(user_id=uid, feature="tryon_look_day", hit_on=date(2026, 9, 3)))
            s.add(
                FeatureQuotaHit(
                    user_id=other, feature="tryon_look_credits", hit_on=date(2026, 9, 4)
                )
            )
        async with sm() as s:
            grid = await money_monthly.features_grid(s, get_settings(), RATE, months=1, now=NOW)
        assert _by_key(grid, "wardrobe_add").quota_hits_users == [2]
        # Примерка образа: дневной кап + пустой кошелёк — сумма источников.
        assert _by_key(grid, "tryon_look").quota_hits_users == [2]
        assert _by_key(grid, "detect").quota_hits_users == [0]

    async def test_заголовки_как_в_прайс_листе(self, sm: async_sessionmaker) -> None:
        from app.services import money

        async with sm() as s:
            grid = await money_monthly.features_grid(s, get_settings(), RATE, months=1, now=NOW)
        expected = [f.title for f in money.features(get_settings(), RATE)]
        # Расход сервиса без человека (пэкшоты автопостинга, §12.1) — строки сверх прайс-листа.
        extra = list(money_monthly.SERVICE_FEATURE_TITLES.values())
        assert [f.title for f in grid.features] == expected + extra
        assert expected[0] == "Вещь в ленту" and expected[-1] == "Код входа"

    async def test_пэкшоты_автопостинга_отдельной_строкой(self, sm: async_sessionmaker) -> None:
        """§12.1 tg-autopost: оплаченный пэкшот образа — строка журнала без человека; в сетке
        своя строка по ставке пэкшота."""
        from app.services import money

        oct_now = datetime(2026, 10, 20, 9, 0, tzinfo=UTC)
        async with sm() as s, s.begin():
            for _ in range(3):
                s.add(
                    FeatureUsage(
                        feature="autopost_packshot",
                        user_id=None,
                        calls=1,
                        ref_id=1,
                        created_at=datetime(2026, 10, 8, 9, 0, tzinfo=UTC),
                    )
                )
        async with sm() as s:
            grid = await money_monthly.features_grid(s, get_settings(), RATE, months=2, now=oct_now)
        row = _by_key(grid, "autopost_packshot")
        r = money.rates(get_settings(), RATE)
        # Сентябрь — до выката §12: прочерк, а не ноль.
        assert row.title == "Пэкшоты автопостинга" and row.calls == [None, 3]
        assert row.rub == [None, pytest.approx(3 * r.packshot_rub)]

    async def test_стилист_автопостинга_по_токенам(self, sm: async_sessionmaker) -> None:
        """§13.5 tg-autopost: вызов Opus — строка журнала без человека с токенами; рубли строки —
        по ФАКТУ токенов (`cost_opus_*`), а не «вызовы × ставка»; в прогноз «×10» не идёт."""
        from app.services import money

        oct_now = datetime(2026, 10, 20, 9, 0, tzinfo=UTC)
        async with sm() as s, s.begin():
            for tok_in, tok_out in ((3000, 500), (1000, 100)):
                s.add(
                    FeatureUsage(
                        feature="autopost_stylist",
                        user_id=None,
                        calls=1,
                        ref_id=7,
                        input_tokens=tok_in,
                        output_tokens=tok_out,
                        created_at=datetime(2026, 10, 8, 9, 0, tzinfo=UTC),
                    )
                )
        async with sm() as s:
            grid = await money_monthly.features_grid(s, get_settings(), RATE, months=2, now=oct_now)
            summ = await money_monthly.summary(s, get_settings(), RATE, now=oct_now)
        row = _by_key(grid, "autopost_stylist")
        s_ = get_settings()
        want = (4000 * s_.cost_opus_in_usd_mtok + 600 * s_.cost_opus_out_usd_mtok) / 1e6 * RATE.rate
        assert row.title == "Стилист автопостинга" and row.calls == [None, 2]
        assert row.rub == [None, pytest.approx(want)]
        assert row.no_data_before == "2026-10-07"
        assert row.unit_rub == pytest.approx(
            round(money.stylist_call_rub_est(s_, RATE), 2), abs=0.01
        )
        assert "autopost_stylist" not in {f["key"] for f in summ.forecast_features_x10}

    async def test_картинки_gpt_автопостинга_по_токенам_и_оценке(
        self, sm: async_sessionmaker
    ) -> None:
        """§16.2 tg-autopost: картинка OpenAI — строка журнала без человека; рубли — по факту
        токенов (`cost_gpt_image_*`, весь вход по ставке картинок), строка без `usage` —
        оценкой за картинку по качеству; в прогноз «×10» не идёт."""
        from app.services import money

        oct_now = datetime(2026, 10, 20, 9, 0, tzinfo=UTC)
        async with sm() as s, s.begin():
            for tok_in, tok_out in ((12000, 6240), (9000, 6240), (None, None)):
                s.add(
                    FeatureUsage(
                        feature="autopost_gpt_image",
                        user_id=None,
                        calls=1,
                        ref_id=9,
                        input_tokens=tok_in,
                        output_tokens=tok_out,
                        created_at=datetime(2026, 10, 9, 9, 0, tzinfo=UTC),
                    )
                )
        async with sm() as s:
            grid = await money_monthly.features_grid(s, get_settings(), RATE, months=2, now=oct_now)
            summ = await money_monthly.summary(s, get_settings(), RATE, now=oct_now)
        row = _by_key(grid, "autopost_gpt_image")
        s_ = get_settings()
        exact = 21000 * s_.cost_gpt_image_in_usd_mtok + 12480 * s_.cost_gpt_image_out_usd_mtok
        want = exact / 1e6 * RATE.rate + money.gpt_image_call_rub_est(s_, RATE)
        assert row.title == "Картинки GPT автопостинга" and row.calls == [None, 3]
        assert row.rub == [None, pytest.approx(want)]
        assert row.no_data_before == "2026-10-08"
        assert row.unit_rub == pytest.approx(
            round(money.gpt_image_call_rub_est(s_, RATE), 2), abs=0.01
        )
        # Оценка по качеству: high ≈ 6240 выходных токенов, medium ≈ 1568, чужое — как high.
        high = money.gpt_image_call_rub_est(s_, RATE)
        assert high == pytest.approx(
            (3000 * s_.cost_gpt_image_in_usd_mtok + 6240 * s_.cost_gpt_image_out_usd_mtok)
            / 1e6
            * RATE.rate
        )
        s_.autopost_gpt_image_quality = "medium"
        try:
            assert money.gpt_image_call_rub_est(s_, RATE) < high
            s_.autopost_gpt_image_quality = "xhigh"
            assert money.gpt_image_call_rub_est(s_, RATE) == pytest.approx(high)
        finally:
            s_.autopost_gpt_image_quality = "high"
        assert "autopost_gpt_image" not in {f["key"] for f in summ.forecast_features_x10}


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


@pytest.mark.asyncio
class TestSummary:
    async def test_по_умолчанию_завершённый_месяц(self, sm: async_sessionmaker) -> None:
        # AC-6.
        async with sm() as s:
            out = await money_monthly.summary(s, get_settings(), RATE, now=NOW)
            cur = await money_monthly.summary(s, get_settings(), RATE, month="2026-09", now=NOW)
        assert out.month == "2026-08" and out.partial is False
        assert out.last_completed_month == "2026-08" and out.current_month == "2026-09"
        assert cur.month == "2026-09" and cur.partial is True

    async def test_будущий_месяц_422(self, sm: async_sessionmaker) -> None:
        from app.core.errors import AppError

        async with sm() as s:
            with pytest.raises(AppError) as exc:
                await money_monthly.summary(s, get_settings(), RATE, month="2026-10", now=NOW)
        assert exc.value.status_code == 422

    async def test_пусто_везде_и_не_падает(self, sm: async_sessionmaker) -> None:
        # AC-1 + AC-5 + AC-7: пустые «Постоянные» — 0 и флаг; ни одной фичи — прочерки; капитал
        # без расхода — прочерк, а не ∞.
        async with sm() as s, s.begin():
            s.add(MoneySetting(key="capital_rub", value_int=50000))
        async with sm() as s:
            out = await money_monthly.summary(s, get_settings(), RATE, month="2026-08", now=NOW)
        assert out.month_now["fixed_rub"] == 0 and out.month_now["fixed_costs_empty"] is True
        # Август: daily_look — null, остальные (детект — оценкой) — 0 → переменные = 0, не null.
        assert out.month_now["variable_rub"] == 0.0 and out.month_now["total_rub"] == 0.0
        assert out.month_now["active_users"] == 0
        assert out.month_now["per_active_rub"] is None  # делить не на что
        assert out.runway["capital_rub"] == 50000 and out.runway["runway_months"] is None
        # 08 п.10: при всех нулях — ПЕРВАЯ фича с rub=0 (Excel INDEX/MATCH), а не «нет блока».
        assert out.top_feature is not None
        assert out.top_feature["key"] == "item_upload" and out.top_feature["rub"] == 0.0
        assert out.hours["hours_per_handed"] is None and out.hours["target_share_pct"] == 30
        assert set(out.explain) >= {"month_now.per_active_rub", "runway.runway_months", "null"}

    async def test_прогноз_не_растит_постоянные(self, sm: async_sessionmaker) -> None:
        a = await _user(sm, "+79990000221")
        b = await _user(sm, "+79990000222")
        aug = datetime(2026, 8, 5, 12, 0, tzinfo=UTC)
        for _ in range(3):
            await _tryon(sm, a, aug)
        await _tryon(sm, b, aug)
        async with sm() as s, s.begin():
            s.add(FixedCost(title="Timeweb", period="monthly", amount_rub=2200))
            s.add(FixedCost(title="VDS", period="monthly", amount_rub=600))
            s.add(MoneySetting(key="capital_rub", value_int=300000))
        async with sm() as s:
            out = await money_monthly.summary(s, get_settings(), RATE, month="2026-08", now=NOW)
        fashn = out.rates.tryon_call_rub  # вызов примерки = кредиты режима (волна 0)
        m = out.month_now
        assert m["fixed_rub"] == 2800 and m["fixed_costs_empty"] is False
        assert m["variable_rub"] == pytest.approx(4 * fashn, abs=0.02)
        assert m["active_users"] == 2
        assert m["variable_per_active_rub"] == pytest.approx(2 * fashn, abs=0.02)
        assert m["per_active_rub"] == pytest.approx((2800 + 4 * fashn) / 2, abs=0.02)
        assert m["fixed_share_pct"] == pytest.approx(2800 / (2800 + 4 * fashn) * 100, abs=0.1)
        # Прогноз: постоянные + (на активного × активных × k); постоянные не растут.
        by_k = {row["k"]: row for row in out.forecast}
        assert set(by_k) == {2, 5, 10, 50}
        for k, row in by_k.items():
            assert row["fixed_rub"] == 2800 and row["active_users"] == 2 * k
            assert row["variable_rub"] == pytest.approx(4 * fashn * k, abs=0.05)
            assert row["total_rub"] == pytest.approx(2800 + 4 * fashn * k, abs=0.05)
        # Самая дорогая — примерка из ленты, доля 100%.
        assert out.top_feature is not None
        assert out.top_feature["key"] == "tryon_feed" and out.top_feature["share_pct"] == 100.0
        x10 = {f["key"]: f for f in out.forecast_features_x10}
        assert x10["tryon_feed"]["calls"] == 40
        assert x10["tryon_feed"]["rub"] == pytest.approx(4 * fashn * 10, abs=0.05)
        assert x10["detect"]["calls"] == 0  # август детекта — оценка по вещам; вещей нет → 0
        assert x10["daily_look"]["calls"] is None  # августа для образа дня не существует
        # Срок жизни: капитал ÷ всего в месяц (Excel C43), месяц окончания — от выбранного.
        assert out.runway["runway_months"] == pytest.approx(300000 / (2800 + 4 * fashn), abs=0.01)
        assert out.runway["runway_until"] == money_monthly.month_key(
            money_monthly.add_months(date(2026, 8, 1), int(out.runway["runway_months"]))
        )

    async def test_прогноз_на_сыром_на_активного_как_в_excel(
        self, sm: async_sessionmaker, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        # Ревью 14 W-8: Excel C27–C30 = C14 + C18×C17×N на НЕокруглённом C18. Один вызов fashn
        # по 7.31 ₽ на 7 активных: «на активного» = 1.0442857…, на экране 1.04; ×50 по сырому —
        # 2800 + 365.5, по округлённому было бы 2800 + 364.0.
        monkeypatch.setattr(get_settings(), "cost_fashn_credit_usd", 0.0731)
        aug = datetime(2026, 8, 5, 12, 0, tzinfo=UTC)
        users = [await _user(sm, f"+7999000024{i}") for i in range(7)]
        await _tryon(sm, users[0], aug)
        async with sm() as s, s.begin():
            for uid in users[1:]:
                # Активен, но платных вызовов нет: вещь из ленты в гардеробе — без пэкшота и без
                # детекта (выкладка `Item` в августе теперь считалась бы оценкой детекта).
                s.add(
                    WardrobeItem(
                        user_id=uid,
                        source_type=WardrobeSourceType.FEED_ITEM,
                        original_photo_key="w.jpg",
                        bg_status=BgStatus.DONE,
                        created_at=aug,
                    )
                )
        async with sm() as s, s.begin():
            s.add(FixedCost(title="Timeweb", period="monthly", amount_rub=2200))
            s.add(FixedCost(title="VDS", period="monthly", amount_rub=600))
        async with sm() as s:
            out = await money_monthly.summary(s, get_settings(), RATE, month="2026-08", now=NOW)
        assert out.rates.fashn_call_rub == pytest.approx(7.31)
        assert out.month_now["active_users"] == 7
        # Вызов примерки на balanced — два кредита (волна 0 SWAP 2.0): 14.62 ₽ на семерых.
        assert out.rates.tryon_call_rub == pytest.approx(14.62)
        assert out.month_now["variable_per_active_rub"] == 2.09  # на экране — 2 знака
        by_k = {row["k"]: row for row in out.forecast}
        excel_x50 = 2800 + 14.62 / 7 * 7 * 50  # = 2800 + 731
        assert by_k[50]["total_rub"] == pytest.approx(excel_x50, abs=0.005)
        assert by_k[50]["total_rub"] != pytest.approx(2800 + 2.09 * 350, abs=0.1)
        assert by_k[50]["variable_rub"] == pytest.approx(731.0, abs=0.005)
        x10 = {f["key"]: f for f in out.forecast_features_x10}
        assert x10["tryon_feed"]["rub"] == pytest.approx(146.2, abs=0.005)  # не 145.6

    async def test_срок_жизни_за_горизонтом_не_ломает_сводку(self, sm: async_sessionmaker) -> None:
        # Ревью 14 W-3: fixed=0, один вызов за месяц, капитал 10 млрд → runway ≈ 10⁹ месяцев,
        # `add_months` ушёл бы в `date(…)` → ValueError → 500. Теперь `runway_until=None`.
        uid = await _user(sm, "+79990000250")
        await _tryon(sm, uid, datetime(2026, 8, 5, 12, 0, tzinfo=UTC))
        async with sm() as s, s.begin():
            s.add(MoneySetting(key="capital_rub", value_int=10**10))
        async with sm() as s:
            out = await money_monthly.summary(s, get_settings(), RATE, month="2026-08", now=NOW)
        assert out.runway["runway_months"] is not None
        assert out.runway["runway_months"] > money_monthly.RUNWAY_MONTHS_CAP
        assert out.runway["runway_until"] is None

    async def test_часов_на_переданную_за_последний_месяц_с_передачей(
        self, sm: async_sessionmaker
    ) -> None:
        # Сводка!C51: последний месяц, где «передано» > 0, — а не последний месяц с данными.
        async with sm() as s, s.begin():
            s.add_all(
                [
                    FounderHoursLog(
                        worked_on=date(2026, 7, 10), activity="pickup_trip", hours=4, handed_14d=2
                    ),
                    FounderHoursLog(
                        worked_on=date(2026, 8, 10), activity="pickup_trip", hours=3, handed_14d=0
                    ),
                    FounderHoursLog(worked_on=date(2026, 9, 1), activity="other", hours=1),
                ]
            )
        async with sm() as s:
            out = await money_monthly.summary(s, get_settings(), RATE, month="2026-08", now=NOW)
        assert out.hours["last_month_with_handed"] == "2026-07"
        assert out.hours["hours_per_handed_last_month"] == 2.0
        assert [m.month for m in out.hours["by_month"]] == ["2026-07", "2026-08", "2026-09"]

    async def test_привлечение_реклама_без_офлайна(self, sm: async_sessionmaker) -> None:
        from app.models.acquisition_spend import AcquisitionSpend

        async with sm() as s, s.begin():
            s.add(
                AcquisitionSpend(
                    spent_on=date(2026, 8, 1), channel="vk_ads", money_rub=1000, users_came=4
                )
            )
            s.add(
                AcquisitionSpend(
                    spent_on=date(2026, 8, 22),
                    channel="offline_event",
                    money_rub=4000,
                    users_came=60,
                    items_brought=40,
                )
            )
            s.add(
                AcquisitionSpend(
                    spent_on=date(2026, 9, 1),
                    channel="telegram_seeding",
                    money_rub=500,
                    users_came=1,
                )
            )
        async with sm() as s:
            out = await money_monthly.summary(s, get_settings(), RATE, month="2026-08", now=NOW)
        a = out.acquisition
        assert a["ads_total_rub"] == 1500 and a["offline_total_rub"] == 4000
        assert a["total_rub"] == 5500
        assert a["rub_per_user_ads"] == 300  # 1500 / 5, офлайн не входит
        assert a["rub_per_user_offline"] == 67 and a["rub_per_item_offline"] == 100
        assert out.month_now["acq_rub"] == 5000  # только строки августа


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
