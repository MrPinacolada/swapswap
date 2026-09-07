"""D-138 (draft): таблицы ввода раздела «Деньги» — CRUD, формулы Excel, CSV.

Что здесь заперто (BA-гейт 02 §1, §5 AC-2/3/4/13/14/15):

1. **Деление на ноль — прочерк, не ноль и не 500.** Excel `IF(x>0, a/b, "")` — единый паттерн.
2. **Годовую сумму делит бэк**, а не владелец в уме: `{yearly, 12000}` → 1000 в месяц.
3. **По каналам — четыре строки всегда**, две записи VK суммируются в одну строку, а не в две.
4. **Часы: `handed_14d` заполняется через две недели** — до того `null`, и строка помечена
   «заполнить после ДД.ММ».
5. **CSV = экран**: те же округлённые числа, BOM + `;` + CRLF, чтобы русский Excel открыл сразу.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import httpx
import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.security import create_access_token
from app.models.fixed_cost import FixedCost
from app.models.founder_hours_log import FounderHoursLog
from app.models.user import User
from app.services import money_tables


def _auth(user_id: int) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_access_token(user_id)}"}


async def _moderator(sm: async_sessionmaker[AsyncSession], phone: str) -> int:
    async with sm() as s, s.begin():
        u = User(phone=phone, is_moderator=True)
        s.add(u)
        await s.flush()
        return u.id


async def _user(sm: async_sessionmaker[AsyncSession], phone: str) -> int:
    async with sm() as s, s.begin():
        u = User(phone=phone)
        s.add(u)
        await s.flush()
        return u.id


# ── чистые формулы ───────────────────────────────────────────────────────────────────────────


class TestRounding:
    def test_рубли_округляются_по_школьному(self) -> None:
        # Python `round(2.5)` = 2 (banker's); владелец ждёт 3.
        assert money_tables.rub(2.5) == 3
        assert money_tables.rub(Decimal("333.333")) == 333
        assert money_tables.rub(None) is None

    def test_деление_на_ноль_прочерк(self) -> None:
        assert money_tables.div_rub(4000, 0) is None
        assert money_tables.div_rub(4000, None) is None
        assert money_tables.div_rub(4000, 12) == 333
        assert money_tables.div2(3, 0) is None
        assert money_tables.div2(6, 40) == 0.15
        assert money_tables.pct(7, 12) == 58.3
        assert money_tables.pct(7, 0) is None

    def test_годовая_сумма_делится_бэком(self) -> None:
        # AC-2: {yearly, 12000} → 1000; half-up на некруглых.
        assert money_tables.monthly_equiv_rub("yearly", 12000) == 1000
        assert money_tables.monthly_equiv_rub("yearly", 1000) == 83
        assert money_tables.monthly_equiv_rub("monthly", 2200) == 2200

    def test_срок_заполнения_плюс_14(self) -> None:
        assert money_tables.fill_after(date(2026, 8, 30)) == date(2026, 9, 13)


# ── «Реклама и офлайн» ───────────────────────────────────────────────────────────────────────


@pytest.mark.asyncio
class TestAcquisition:
    async def test_crud_и_производные(self, api: httpx.AsyncClient, sm: async_sessionmaker) -> None:
        mod = await _moderator(sm, "+79990000101")
        r = await api.post(
            "/admin/money/acquisition",
            headers=_auth(mod),
            json={
                "spent_on": "2026-08-30",
                "channel": "offline_event",
                "title": "Расхламление в Хамовниках",
                "money_rub": 4000,
                "hours": 6,
                "users_came": 12,
                "reached_feed": 7,
                "items_brought": 40,
            },
        )
        assert r.status_code == 201, r.text
        row = r.json()
        assert row["rub_per_user"] == 333  # 4000/12 = 333.33 → целые ₽
        assert row["rub_per_item"] == 100
        assert row["channel_title"] == "Офлайн-событие"

        # PATCH: только присланные поля; `null` для счётчика — «стереть».
        p = await api.patch(
            f"/admin/money/acquisition/{row['id']}",
            headers=_auth(mod),
            json={"money_rub": 5000, "items_brought": None},
        )
        assert p.status_code == 200, p.text
        assert p.json()["money_rub"] == 5000
        assert p.json()["items_brought"] is None
        assert p.json()["rub_per_item"] is None
        assert p.json()["users_came"] == 12  # не трогали

        lst = (await api.get("/admin/money/acquisition", headers=_auth(mod))).json()
        assert [x["id"] for x in lst["rows"]] == [row["id"]]
        assert lst["totals"]["money_rub"] == 5000
        assert lst["totals"]["feed_share_pct"] == 58.3

        d = await api.delete(f"/admin/money/acquisition/{row['id']}", headers=_auth(mod))
        assert d.status_code == 204
        assert (await api.get("/admin/money/acquisition", headers=_auth(mod))).json()["rows"] == []
        gone = await api.delete(f"/admin/money/acquisition/{row['id']}", headers=_auth(mod))
        assert gone.status_code == 404

    async def test_ноль_вещей_даёт_прочерк_а_не_ноль(
        self, api: httpx.AsyncClient, sm: async_sessionmaker
    ) -> None:
        # AC-3: `items_brought=0` — деление на ноль → null, HTTP 201, не 500.
        mod = await _moderator(sm, "+79990000102")
        r = await api.post(
            "/admin/money/acquisition",
            headers=_auth(mod),
            json={
                "spent_on": "2026-08-22",
                "channel": "vk_ads",
                "money_rub": 900,
                "items_brought": 0,
                "users_came": 0,
            },
        )
        assert r.status_code == 201, r.text
        assert r.json()["rub_per_item"] is None
        assert r.json()["rub_per_user"] is None

    async def test_по_каналам_две_строки_vk_в_одну(
        self, api: httpx.AsyncClient, sm: async_sessionmaker
    ) -> None:
        # AC-4: SUMIF по каналу, порядок VK → Telegram → Другая → Офлайн всегда четыре строки.
        mod = await _moderator(sm, "+79990000103")
        for money, users in ((1000, 4), (500, 2)):
            r = await api.post(
                "/admin/money/acquisition",
                headers=_auth(mod),
                json={
                    "spent_on": "2026-08-01",
                    "channel": "vk_ads",
                    "money_rub": money,
                    "users_came": users,
                    "items_brought": 3,
                },
            )
            assert r.status_code == 201
        lst = (await api.get("/admin/money/acquisition", headers=_auth(mod))).json()
        channels = lst["by_channel"]
        assert [c["channel"] for c in channels] == [
            "vk_ads",
            "telegram_seeding",
            "other_ads",
            "offline_event",
        ]
        vk = channels[0]
        assert vk["money_rub"] == 1500 and vk["users_came"] == 6 and vk["items_brought"] == 6
        assert vk["rub_per_user"] == 250 and vk["rub_per_item"] == 250
        # Пустой канал — строка есть, деления нет.
        assert channels[3]["money_rub"] == 0 and channels[3]["rub_per_user"] is None

    async def test_валидация(self, api: httpx.AsyncClient, sm: async_sessionmaker) -> None:
        mod = await _moderator(sm, "+79990000104")
        base = {"spent_on": "2026-08-01", "channel": "vk_ads", "money_rub": 10}
        bad_channel = await api.post(
            "/admin/money/acquisition", headers=_auth(mod), json={**base, "channel": "radio"}
        )
        assert bad_channel.status_code == 422
        negative = await api.post(
            "/admin/money/acquisition", headers=_auth(mod), json={**base, "money_rub": -1}
        )
        assert negative.status_code == 422
        future = (datetime.now(UTC).date() + timedelta(days=5)).isoformat()
        far = await api.post(
            "/admin/money/acquisition", headers=_auth(mod), json={**base, "spent_on": future}
        )
        assert far.status_code == 422
        too_many_hours = await api.post(
            "/admin/money/acquisition", headers=_auth(mod), json={**base, "hours": 1000}
        )
        assert too_many_hours.status_code == 422

    async def test_фильтр_по_датам(self, api: httpx.AsyncClient, sm: async_sessionmaker) -> None:
        mod = await _moderator(sm, "+79990000105")
        for day in ("2026-07-15", "2026-08-15"):
            await api.post(
                "/admin/money/acquisition",
                headers=_auth(mod),
                json={"spent_on": day, "channel": "other_ads", "money_rub": 1},
            )
        lst = (
            await api.get(
                "/admin/money/acquisition",
                headers=_auth(mod),
                params={"from": "2026-08-01", "to": "2026-08-31"},
            )
        ).json()
        assert [x["spent_on"] for x in lst["rows"]] == ["2026-08-15"]

    async def test_только_модератор(self, api: httpx.AsyncClient, sm: async_sessionmaker) -> None:
        uid = await _user(sm, "+79990000106")
        assert (await api.get("/admin/money/acquisition", headers=_auth(uid))).status_code == 403
        assert (await api.get("/admin/money/settings", headers=_auth(uid))).status_code == 403


# ── «Постоянные» ─────────────────────────────────────────────────────────────────────────────


@pytest.mark.asyncio
class TestFixedCosts:
    async def test_годовая_сумма_и_итог(
        self, api: httpx.AsyncClient, sm: async_sessionmaker
    ) -> None:
        # AC-2.
        mod = await _moderator(sm, "+79990000111")
        r = await api.post(
            "/admin/money/fixed-costs",
            headers=_auth(mod),
            json={"title": "Домен", "period": "yearly", "amount_rub": 12000},
        )
        assert r.status_code == 201, r.text
        assert r.json()["monthly_rub"] == 1000 and r.json()["amount_rub"] == 12000
        assert r.json()["period_title"] == "ежегодно"
        lst = (await api.get("/admin/money/fixed-costs", headers=_auth(mod))).json()
        assert lst["monthly_total_rub"] == 1000 and lst["empty"] is False

        p = await api.patch(
            f"/admin/money/fixed-costs/{r.json()['id']}",
            headers=_auth(mod),
            json={"period": "monthly"},
        )
        assert p.status_code == 200 and p.json()["monthly_rub"] == 12000

    async def test_пустая_таблица_это_явно_пусто(
        self, api: httpx.AsyncClient, sm: async_sessionmaker
    ) -> None:
        # AC-1: нет тихого перехода на env-скаляр — `empty=true` для баннера.
        mod = await _moderator(sm, "+79990000112")
        lst = (await api.get("/admin/money/fixed-costs", headers=_auth(mod))).json()
        assert lst == {"rows": [], "monthly_total_rub": 0, "empty": True}
        async with sm() as s:
            assert await money_tables.fixed_costs_monthly_total(s) is None

    async def test_сумма_в_месяц_для_отчёта(self, sm: async_sessionmaker) -> None:
        async with sm() as s, s.begin():
            s.add(FixedCost(title="Timeweb", period="monthly", amount_rub=2200))
            s.add(FixedCost(title="Apple", period="yearly", amount_rub=1200))
        async with sm() as s:
            assert await money_tables.fixed_costs_monthly_total(s) == 2300.0

    async def test_валидация(self, api: httpx.AsyncClient, sm: async_sessionmaker) -> None:
        mod = await _moderator(sm, "+79990000113")
        zero = await api.post(
            "/admin/money/fixed-costs",
            headers=_auth(mod),
            json={"title": "x", "period": "monthly", "amount_rub": 0},
        )
        assert zero.status_code == 422
        weekly = await api.post(
            "/admin/money/fixed-costs",
            headers=_auth(mod),
            json={"title": "x", "period": "weekly", "amount_rub": 10},
        )
        assert weekly.status_code == 422


# ── «Часы» ───────────────────────────────────────────────────────────────────────────────────


@pytest.mark.asyncio
class TestHours:
    async def test_строка_без_переданного(
        self, api: httpx.AsyncClient, sm: async_sessionmaker
    ) -> None:
        # AC-13/14: `handed_14d=null` → прочерк + срок заполнения; 15 дней назад → pending.
        mod = await _moderator(sm, "+79990000121")
        worked = datetime.now(UTC).date() - timedelta(days=15)
        r = await api.post(
            "/admin/money/hours",
            headers=_auth(mod),
            json={
                "worked_on": worked.isoformat(),
                "activity": "pickup_trip",
                "hours": 3,
                "items_brought": 15,
                "items_listed": 12,
            },
        )
        assert r.status_code == 201, r.text
        row = r.json()
        assert row["handed_14d"] is None and row["hours_per_handed"] is None
        assert row["fill_after"] == (worked + timedelta(days=14)).isoformat()
        assert row["pending"] is True
        assert row["activity_title"] == "Выезд за вещами"

        # Заполнили нулём — это уже не pending, и деление на ноль по-прежнему прочерк (AC-14).
        p = await api.patch(
            f"/admin/money/hours/{row['id']}", headers=_auth(mod), json={"handed_14d": 0}
        )
        assert p.status_code == 200
        assert p.json()["pending"] is False and p.json()["hours_per_handed"] is None

        p2 = await api.patch(
            f"/admin/money/hours/{row['id']}", headers=_auth(mod), json={"handed_14d": 2}
        )
        assert p2.json()["hours_per_handed"] == 1.5

    async def test_свежая_строка_не_pending(
        self, api: httpx.AsyncClient, sm: async_sessionmaker
    ) -> None:
        mod = await _moderator(sm, "+79990000122")
        r = await api.post(
            "/admin/money/hours",
            headers=_auth(mod),
            json={
                "worked_on": datetime.now(UTC).date().isoformat(),
                "activity": "other",
                "hours": 0.25,
            },
        )
        assert r.status_code == 201 and r.json()["pending"] is False
        assert r.json()["hours"] == 0.25

    async def test_итоги_и_по_месяцам(self, api: httpx.AsyncClient, sm: async_sessionmaker) -> None:
        mod = await _moderator(sm, "+79990000123")
        async with sm() as s, s.begin():
            s.add(
                FounderHoursLog(
                    worked_on=date(2026, 7, 10),
                    activity="pickup_trip",
                    hours=Decimal("3.0"),
                    items_listed=12,
                    handed_14d=2,
                )
            )
            s.add(
                FounderHoursLog(
                    worked_on=date(2026, 8, 3),
                    activity="shoot_publish",
                    hours=Decimal("6.0"),
                    items_listed=35,
                    handed_14d=None,
                )
            )
            s.add(
                FounderHoursLog(
                    worked_on=date(2026, 8, 20),
                    activity="moderation",
                    hours=Decimal("1.0"),
                    items_listed=5,
                    handed_14d=1,
                )
            )
        lst = (await api.get("/admin/money/hours", headers=_auth(mod))).json()
        t = lst["totals"]
        assert t["hours"] == 10.0 and t["items_listed"] == 52 and t["handed_14d"] == 3
        assert t["pending_rows"] == 1
        assert t["hours_per_handed"] == 3.33
        assert t["hours_per_listed"] == 0.19
        assert t["handed_share_pct"] == 5.8
        # По месяцам — от старого к новому, месяц по дате строки, а не по тексту.
        assert [m["month"] for m in lst["by_month"]] == ["2026-07", "2026-08"]
        aug = lst["by_month"][1]
        assert aug["hours"] == 7.0 and aug["items_listed"] == 40 and aug["handed_14d"] == 1
        assert aug["hours_per_handed"] == 7.0 and aug["hours_per_listed"] == 0.18

    async def test_валидация(self, api: httpx.AsyncClient, sm: async_sessionmaker) -> None:
        mod = await _moderator(sm, "+79990000124")
        bad = await api.post(
            "/admin/money/hours",
            headers=_auth(mod),
            json={"worked_on": "2026-08-01", "activity": "sleeping", "hours": 1},
        )
        assert bad.status_code == 422
        neg = await api.post(
            "/admin/money/hours",
            headers=_auth(mod),
            json={"worked_on": "2026-08-01", "activity": "other", "hours": -1},
        )
        assert neg.status_code == 422


# ── настройки ────────────────────────────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_капитал_с_потолком(api: httpx.AsyncClient, sm: async_sessionmaker) -> None:
    # Ревью 14 W-3: без потолка `capital / расход` уводил срок жизни за пределы `date` → 500.
    mod = await _moderator(sm, "+79990000151")
    too_much = await api.put(
        "/admin/money/settings", headers=_auth(mod), json={"capital_rub": 10**12}
    )
    assert too_much.status_code == 422
    ok = await api.put("/admin/money/settings", headers=_auth(mod), json={"capital_rub": 10**10})
    assert ok.status_code == 200 and ok.json()["capital_rub"] == 10**10


@pytest.mark.asyncio
async def test_настройки_капитал(api: httpx.AsyncClient, sm: async_sessionmaker) -> None:
    mod = await _moderator(sm, "+79990000131")
    assert (await api.get("/admin/money/settings", headers=_auth(mod))).json() == {
        "capital_rub": None
    }
    put = await api.put("/admin/money/settings", headers=_auth(mod), json={"capital_rub": 300000})
    assert put.status_code == 200 and put.json()["capital_rub"] == 300000
    assert (await api.get("/admin/money/settings", headers=_auth(mod))).json()[
        "capital_rub"
    ] == 300000
    # Повторный PUT — обновление, не вторая строка; null — очистка.
    put2 = await api.put("/admin/money/settings", headers=_auth(mod), json={"capital_rub": None})
    assert put2.json()["capital_rub"] is None
    bad = await api.put("/admin/money/settings", headers=_auth(mod), json={"capital_rub": 0})
    assert bad.status_code == 422


# ── CSV ──────────────────────────────────────────────────────────────────────────────────────


@pytest.mark.asyncio
class TestCsv:
    async def test_формат_и_числа_как_на_экране(
        self, api: httpx.AsyncClient, sm: async_sessionmaker
    ) -> None:
        # AC-15: в файле те же округлённые цифры, что на экране; BOM + `;` + CRLF.
        mod = await _moderator(sm, "+79990000141")
        await api.post(
            "/admin/money/acquisition",
            headers=_auth(mod),
            json={
                "spent_on": "2026-08-30",
                "channel": "offline_event",
                "title": "КультТорг",
                "money_rub": 4000,
                "users_came": 12,
                "items_brought": 40,
            },
        )
        r = await api.get("/admin/money/acquisition/export.csv", headers=_auth(mod))
        assert r.status_code == 200
        assert r.headers["content-type"].startswith("text/csv")
        assert 'attachment; filename="swap-acquisition.csv"' in r.headers["content-disposition"]
        raw = r.content
        assert raw.startswith(b"\xef\xbb\xbf")
        text = raw.decode("utf-8-sig")
        lines = text.split("\r\n")
        assert lines[0].startswith("Дата;Канал;Название;Деньгами, ₽;")
        assert lines[1] == "2026-08-30;Офлайн-событие;КультТорг;4000;;12;;40;333;100;"
        assert lines[2].startswith("ИТОГО;;;4000;")

    async def test_три_выгрузки_доступны(
        self, api: httpx.AsyncClient, sm: async_sessionmaker
    ) -> None:
        mod = await _moderator(sm, "+79990000142")
        for path, name in (
            ("fixed-costs", "swap-fixed-costs.csv"),
            ("hours", "swap-hours.csv"),
        ):
            r = await api.get(f"/admin/money/{path}/export.csv", headers=_auth(mod))
            assert r.status_code == 200 and name in r.headers["content-disposition"]
            assert r.content.startswith(b"\xef\xbb\xbf")

    def test_пустая_ячейка_для_прочерка(self) -> None:
        body = money_tables.csv_bytes(["a", "b"], [[1, None], ["x", date(2026, 1, 2)]])
        assert body == "﻿a;b\r\n1;\r\nx;2026-01-02\r\n".encode()

    def test_формулы_экранируются_апострофом(self) -> None:
        # Security M-1 (CWE-1236): строка, начинающаяся с `= + - @ \t \r`, в Excel исполняется
        # как формула. Апостроф впереди — текст. Числа (в т.ч. отрицательные) не трогаем.
        rows = [["=1+1"], ["+1"], ["-1"], ["@SUM(A1)"], ["  =x"], ["\tcmd"], ["обычный"], [-5]]
        text = money_tables.csv_bytes(["a"], rows).decode("utf-8-sig")
        assert text.split("\r\n")[1:-1] == [
            "'=1+1",
            "'+1",
            "'-1",
            "'@SUM(A1)",
            "'  =x",
            "'\tcmd",
            "обычный",
            "-5",
        ]

    async def test_экспорт_нейтрализует_формулу_в_названии(
        self, api: httpx.AsyncClient, sm: async_sessionmaker
    ) -> None:
        mod = await _moderator(sm, "+79990000143")
        r = await api.post(
            "/admin/money/acquisition",
            headers=_auth(mod),
            json={
                "spent_on": "2026-08-30",
                "channel": "vk_ads",
                "title": '=HYPERLINK("https://evil/?"&A1;"x")',
                "money_rub": 10,
                "comment": "+1+1",
            },
        )
        assert r.status_code == 201, r.text
        csv_text = (
            await api.get("/admin/money/acquisition/export.csv", headers=_auth(mod))
        ).content.decode("utf-8-sig")
        row = csv_text.split("\r\n")[1]
        assert "'=HYPERLINK" in row and ";'+1+1" in row
        assert ";=HYPERLINK" not in row and ";+1+1" not in row


class TestMskToday:
    def test_сегодня_по_москве(self) -> None:
        # Ревью 14 N-1: 22:30 UTC — это уже завтра по Москве; плашка «заполнить после» живёт
        # теми же часами, что весь раздел.
        assert money_tables.today_msk(datetime(2026, 9, 7, 22, 30, tzinfo=UTC)) == date(2026, 9, 8)
        assert money_tables.today_msk(datetime(2026, 9, 7, 20, 30, tzinfo=UTC)) == date(2026, 9, 7)

    def test_pending_по_умолчанию_считает_по_москве(self) -> None:
        row = FounderHoursLog(
            worked_on=money_tables.today_msk() - timedelta(days=money_tables.HANDED_FILL_DAYS),
            activity="other",
            hours=Decimal(1),
            handed_14d=None,
        )
        assert money_tables.is_pending(row) is True
        row.worked_on = row.worked_on + timedelta(days=1)
        assert money_tables.is_pending(row) is False

    def test_c51_последний_месяц_с_передачей(self) -> None:
        # Сводка!C51 дословно: «передано > 0», а не «есть строки».
        rows = [
            FounderHoursLog(worked_on=date(2026, 7, 3), activity="other", hours=4, handed_14d=2),
            FounderHoursLog(worked_on=date(2026, 8, 3), activity="other", hours=3, handed_14d=0),
            FounderHoursLog(worked_on=date(2026, 9, 3), activity="other", hours=1, handed_14d=None),
        ]
        by_month = money_tables.hours_by_month(rows)
        assert [m.month for m in by_month] == ["2026-07", "2026-08", "2026-09"]
        assert money_tables.hours_per_handed_last_month(by_month) == 2.0
        assert money_tables.hours_per_handed_last_month([]) is None
