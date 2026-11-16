"""Возврат по действию и платящие по источнику (SPEC-0-1, 1.2 и 1.3): `services/cohort_analytics`.

Данные собраны так, чтобы правила нельзя было перепутать: действие на 7-й местный день против
действия на 5-й, местный день Владивостока против московского, несозревшая когорта, команда и
модератор вне счёта, возврат «с пуша» против «сама», платёж без повода и с возвратом части денег.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import get_settings
from app.core.security import create_access_token
from app.models.analytics_event import AnalyticsEvent
from app.models.enums import PaymentStatus
from app.models.new_accent import StylistMessage
from app.models.payment import Payment
from app.models.user import User
from app.services import analytics, cohort_analytics

SM = async_sessionmaker[AsyncSession]
#: Понедельник, полдень по Москве: когорта «неделя с 02.11» созрела к NOW и для дня 8.
REG = datetime(2026, 11, 2, 9, 0, tzinfo=UTC)
NOW = datetime(2026, 11, 16, 9, 0, tzinfo=UTC)


async def _user(
    sm: SM,
    phone: str,
    *,
    created: datetime = REG,
    city: str | None = None,
    source: str | None = None,
    platform: str | None = "android",
    moderator: bool = False,
) -> int:
    async with sm() as s, s.begin():
        u = User(
            phone=phone,
            district="Хамовники",
            city=city,
            acq_source=source,
            last_platform=platform,
            is_moderator=moderator,
            created_at=created,
        )
        s.add(u)
        await s.flush()
        return u.id


async def _ask(sm: SM, uid: int, at: datetime) -> None:
    async with sm() as s, s.begin():
        s.add(
            StylistMessage(
                user_id=uid,
                author_kind="user",
                kind="text",
                text="С чем носить?",
                status="done",
                created_at=at,
            )
        )


async def _push(sm: SM, uid: int, at: datetime) -> None:
    async with sm() as s, s.begin():
        s.add(
            AnalyticsEvent(
                event_type="client:push_opened",
                props={"event_type": "today:ready"},
                actor_id=analytics.actor_id_for(uid),
                actor_kv=1,
                created_at=at,
            )
        )


def _row(
    rows: list[cohort_analytics.RetentionRow], segment: str, value: str
) -> cohort_analytics.RetentionRow:
    return next(r for r in rows if r.segment == segment and r.value == value)


def test_wilson_interval() -> None:
    s = cohort_analytics.wilson(20, 400)
    assert (s.k, s.n, s.small) == (20, 400, False)
    assert 0.032 < s.low < 0.034 and 0.075 < s.high < 0.077
    assert cohort_analytics.wilson(1, 10).small is True
    zero = cohort_analytics.wilson(0, 0)
    assert (zero.low, zero.high, zero.small) == (0.0, 0.0, True)


async def test_retention_counts_actions_on_local_days(
    sm: SM, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "analytics_actor_key", "k" * 32)
    seventh = await _user(sm, "+79990500001", source="vk")
    fifth = await _user(sm, "+79990500002", source="vk")
    silent = await _user(sm, "+79990500003", platform="ios")
    await _user(sm, "+79990500004", moderator=True)  # вне счёта
    await _ask(sm, seventh, REG + timedelta(days=1))
    await _ask(sm, seventh, REG + timedelta(days=7))
    await _push(sm, seventh, REG + timedelta(days=7, hours=-1))
    await _ask(sm, fifth, REG + timedelta(days=5))  # не день 1, не 7 и не окно 6–8
    assert silent

    async with sm() as s:
        rows = await cohort_analytics.retention(s, weeks=4, now=NOW)
    everyone = _row(rows, "all", "all")
    assert everyone.cohort.isoformat() == "2026-11-02" and everyone.n == 3
    assert everyone.d1 is not None and (everyone.d1.k, everyone.d1.n) == (1, 3)
    assert everyone.d7 is not None and everyone.d7.k == 1
    assert everyone.window is not None and everyone.window.k == 1
    # Из одной вернувшейся в окне одна открывала пуш в тот же день.
    assert everyone.window_push is not None
    assert (everyone.window_push.k, everyone.window_push.n) == (1, 1)
    assert _row(rows, "source", "vk").n == 2 and _row(rows, "source", "organic").n == 1
    assert _row(rows, "platform", "ios").n == 1
    assert everyone.d7.small is True  # три человека — «мало»


async def test_retention_uses_city_day_and_hides_immature_cohorts(sm: SM) -> None:
    # Владивосток (+10): регистрация 02.11 20:00 UTC — местное 03.11. Действие 09.11 15:00 UTC —
    # местное 10.11, то есть 7-й день; по Москве это был бы 6-й.
    far = await _user(
        sm, "+79990500011", city="Владивосток", created=datetime(2026, 11, 2, 20, 0, tzinfo=UTC)
    )
    await _ask(sm, far, datetime(2026, 11, 9, 15, 0, tzinfo=UTC))
    fresh = await _user(sm, "+79990500012", created=NOW - timedelta(days=3))
    await _ask(sm, fresh, NOW - timedelta(days=2))

    async with sm() as s:
        rows = await cohort_analytics.retention(s, weeks=4, now=NOW)
    old = next(r for r in rows if r.segment == "all" and r.cohort.isoformat() == "2026-11-02")
    assert old.d7 is not None and old.d7.k == 1
    assert old.window_push is None  # ключа привязки нет — «с пуша» не считаем
    new = next(r for r in rows if r.segment == "all" and r.cohort.isoformat() == "2026-11-09")
    assert new.d1 is not None and new.d1.k == 1  # день 1 уже закончился
    assert new.d7 is None and new.window is None  # до 7-го дня когорта не дожила


async def test_payers_by_source_campaign_and_trigger(sm: SM) -> None:
    async def pay(uid: int, rub: int, trigger: str | None, *, refunded_kop: int = 0) -> None:
        async with sm() as s, s.begin():
            s.add(
                Payment(
                    id=str(uuid.uuid4()),
                    user_id=uid,
                    product_key="access_basic",
                    amount_rub=rub,
                    credits=0,
                    status=PaymentStatus.SUCCEEDED,
                    channel="app",
                    trigger=trigger,
                    refunded_kop=refunded_kop,
                )
            )

    async with sm() as s, s.begin():
        buyer = User(phone="+79990500021", district="Хамовники", acq_source="vk", acq_campaign="c1")
        looker = User(phone="+79990500022", district="Хамовники", acq_source="vk")
        organic = User(phone="+79990500023", district="Хамовники")
        staff = User(phone="+79990500024", district="Хамовники", is_moderator=True)
        s.add_all([buyer, looker, organic, staff])
        await s.flush()
        ids = (buyer.id, organic.id, staff.id)
    await pay(ids[0], 249, "stylist")
    await pay(ids[0], 249, "stylist", refunded_kop=4900)
    await pay(ids[1], 599, None)
    await pay(ids[2], 890, "wall")  # модератор — вне счёта

    async with sm() as s:
        res = await cohort_analytics.payers(s, days=30)
    assert [
        (r.source, r.campaign, r.trigger, r.payers, r.payments, r.revenue_rub) for r in res.rows
    ] == [
        ("organic", "", "unknown", 1, 1, 599),
        ("vk", "c1", "stylist", 1, 2, 449),
    ]
    by = {r.source: r for r in res.sources}
    assert (by["vk"].share.k, by["vk"].share.n, by["vk"].revenue_rub) == (1, 2, 449)
    assert (by["organic"].share.k, by["organic"].share.n) == (1, 1)


async def test_routes_are_for_moderators_only(api: httpx.AsyncClient, sm: SM) -> None:
    plain = await _user(sm, "+79990500031")
    mod = await _user(sm, "+79990500032", moderator=True)

    def auth(uid: int) -> dict[str, str]:
        return {"Authorization": f"Bearer {create_access_token(uid)}"}

    for path in ("/admin/analytics/retention", "/admin/analytics/payers"):
        assert (await api.get(path, headers=auth(plain))).status_code == 403
        r = await api.get(path, headers=auth(mod))
        assert r.status_code == 200, r.text
    assert (await api.get("/admin/analytics/payers?days=7", headers=auth(mod))).json()["days"] == 7
