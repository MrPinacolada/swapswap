"""Страница эксперимента (SPEC-2, шаг 10; E6): `services/experiment_analytics`, `limit_hits`.

Держит определения семи чисел на собранных вручную людях: ценность в первые 24 часа против
позже, свой вопрос в дни 0–2, привычка от трёх дней из 1–7, платящие до 14-го и до 30-го дня,
упор в лимит с возвратом назавтра и оплатой в 7 суток, расход за первые 7 суток. Модератор вне
счёта. Серверный `limit_hit` образа и примерки пишется раз в сутки и переживает отказ.
"""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta

import httpx
import pytest
import pytest_asyncio
from redis.asyncio import Redis
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import get_settings
from app.core.security import create_access_token
from app.models.analytics_event import AnalyticsEvent
from app.models.enums import PaymentStatus
from app.models.feature_usage import FeatureUsage
from app.models.new_accent import StylistMessage
from app.models.payment import Payment
from app.models.user import User
from app.services import (
    analytics,
    billing_service,
    experiment_analytics,
    free_guard,
    limit_hits,
    tryon_saved,
)

SM = async_sessionmaker[AsyncSession]
#: Понедельник 02.11, полдень по Москве; к NOW созрели все числа, включая 30-й день.
REG = datetime(2026, 11, 2, 9, 0, tzinfo=UTC)
NOW = datetime(2026, 12, 10, 9, 0, tzinfo=UTC)
USD_RUB = 100.0


async def _user(sm: SM, phone: str, *, moderator: bool = False, created: datetime = REG) -> int:
    async with sm() as s, s.begin():
        u = User(phone=phone, city="Казань", is_moderator=moderator, created_at=created)
        s.add(u)
        await s.flush()
        return u.id


async def _msg(sm: SM, uid: int, author: str, at: datetime) -> None:
    async with sm() as s, s.begin():
        s.add(
            StylistMessage(
                user_id=uid, author_kind=author, kind="text", text="?", status="done", created_at=at
            )
        )


async def _pay(sm: SM, uid: int, at: datetime, rub: int = 249) -> None:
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
                created_at=at,
            )
        )


async def _event(sm: SM, uid: int | None, event: str, props: dict[str, str], at: datetime) -> None:
    async with sm() as s, s.begin():
        s.add(
            AnalyticsEvent(
                event_type=event,
                props=props,
                actor_id=analytics.actor_id_for(uid) if uid else None,
                actor_kv=1 if uid else None,
                created_at=at,
            )
        )


async def test_seven_numbers(sm: SM, monkeypatch: pytest.MonkeyPatch) -> None:
    s = get_settings()
    monkeypatch.setattr(s, "analytics_actor_key", "k" * 32)
    keen = await _user(sm, "+79990600001")
    late = await _user(sm, "+79990600002")
    staff = await _user(sm, "+79990600003", moderator=True)

    # Ценность через 2 часа у одной и через 30 часов у другой.
    await _msg(sm, keen, "nit", REG + timedelta(hours=2))
    await _msg(sm, late, "nit", REG + timedelta(hours=30))
    # Свой вопрос в день 0 и действия в дни 1, 2, 3, 5: активация, возврат D1, привычка.
    for d in (0, 1, 2, 3, 5):
        await _msg(sm, keen, "user", REG + timedelta(days=d, hours=1))
    await _msg(sm, staff, "user", REG + timedelta(hours=1))  # модератор вне счёта
    # Упёрлась в Нить на 4-й день, назавтра вернулась, заплатила на 10-й (в 7 суток после упора).
    await _event(sm, keen, "limit_hit", {"part": "stylist", "plan": "free"}, REG + timedelta(4))
    await _pay(sm, keen, REG + timedelta(days=10))
    await _pay(sm, late, REG + timedelta(days=20))  # только к 30-му дню
    # Шторка: клиентские события без человека.
    await _event(sm, None, "client:limit_shown", {"part": "stylist"}, REG + timedelta(4))
    await _event(sm, None, "client:limit_choice", {"part": "stylist", "choice": "wait"}, REG)
    # Расход за первые 7 суток: $1 фактом и 2 кредита fashn по прайсу; на 8-е сутки не в счёт.
    async with sm() as session, session.begin():
        session.add_all(
            [
                FeatureUsage(
                    feature="stylist_answer",
                    user_id=keen,
                    provider="anthropic",
                    cost_usd_micro=1_000_000,
                    created_at=REG + timedelta(hours=1),
                ),
                FeatureUsage(
                    feature="tryon_look",
                    user_id=late,
                    provider="fashn",
                    credits=2,
                    created_at=REG + timedelta(days=1),
                ),
                FeatureUsage(
                    feature="tryon_look",
                    user_id=late,
                    provider="fashn",
                    credits=5,
                    created_at=REG + timedelta(days=8),
                ),
            ]
        )

    async with sm() as session:
        rep = await experiment_analytics.report(session, s, USD_RUB, weeks=8, now=NOW)
    row = next(r for r in rep.rows if r.segment == "all")
    assert row.n == 2

    def kn(share: object) -> tuple[int, int]:
        assert share is not None
        return share.k, share.n  # type: ignore[attr-defined]

    assert kn(row.first_value) == (1, 2)
    assert kn(row.activated) == (1, 2)
    assert kn(row.d1) == (1, 2)
    assert kn(row.habit) == (1, 2)
    assert kn(row.paid_14) == (1, 2) and kn(row.paid_30) == (2, 2)
    assert kn(row.limit_back) == (1, 1) and kn(row.limit_paid) == (1, 1)
    # Обе в первые 7 суток не платили — обе бесплатные.
    assert (row.free_n, row.paid_n, row.spend_paid_rub, row.revenue_rub) == (2, 0, None, 0.0)
    fashn = 2 * s.cost_fashn_credit_usd * USD_RUB
    assert row.spend_free_rub == pytest.approx((USD_RUB + fashn) / 2, abs=0.01)

    nit = next(x for x in rep.limits if x.part == "stylist")
    assert (nit.hit, nit.shown, nit.wait, nit.open_now) == (1, 1, 1, 0)
    assert next(x for x in rep.limits if x.part == "tryon").hit == 0
    assert rep.actor_bound and len(rep.stop_days) == experiment_analytics.STOP_DAYS


async def test_fresh_cohort_shows_nothing_unripe(sm: SM) -> None:
    await _user(sm, "+79990600011", created=NOW - timedelta(hours=5))
    async with sm() as session:
        rep = await experiment_analytics.report(session, get_settings(), USD_RUB, weeks=2, now=NOW)
    row = next(r for r in rep.rows if r.segment == "all")
    assert row.first_value is None and row.activated is None and row.paid_14 is None
    assert row.spend_free_rub is None and row.limit_back is None
    assert rep.actor_bound is False  # ключа привязки нет: лимиты и «с пуша» не считаются


@pytest_asyncio.fixture
async def r() -> AsyncIterator[Redis]:
    client = Redis.from_url(get_settings().redis_url, decode_responses=True)
    day = free_guard.msk_day()
    keys = [free_guard._key(day), free_guard._notified_key(day)]
    await client.delete(*keys)
    yield client
    await client.delete(*keys)
    for k in await client.keys("rl:limit_hit:*"):
        await client.delete(k)
    await client.aclose()


async def _hits(sm: SM) -> int:
    async with sm() as s:
        return int(
            await s.scalar(select(func.count()).where(AnalyticsEvent.event_type == "limit_hit"))
            or 0
        )


async def test_tryon_refusal_writes_limit_hit_once(
    sm: SM, r: Redis, monkeypatch: pytest.MonkeyPatch
) -> None:
    s = get_settings()
    monkeypatch.setattr(s, "analytics_actor_key", "k" * 32)
    monkeypatch.setattr(s, "free_fashn_enabled", False)  # предохранитель: бюджета нет
    uid = await _user(sm, "+79990600021", created=datetime.now(UTC))
    async with sm() as session:
        user = await session.get(User, uid)
        assert user is not None
        for _ in range(2):
            with pytest.raises(billing_service.NoCredits):
                await tryon_saved.fund_look(session, r, sm, s, user)
        await session.rollback()  # отказ откатывает запрос — событие уже записано своей сессией
    assert await _hits(sm) == 1
    # Образ — своя часть: свой раз в сутки.
    async with sm() as session:
        user = await session.get(User, uid)
        assert user is not None
        await limit_hits.note(sm, r, user, "look", "free")
    assert await _hits(sm) == 2


async def test_route_for_moderators_only(api: httpx.AsyncClient, sm: SM) -> None:
    plain = await _user(sm, "+79990600031")
    mod = await _user(sm, "+79990600032", moderator=True)

    def auth(uid: int) -> dict[str, str]:
        return {"Authorization": f"Bearer {create_access_token(uid)}"}

    assert (await api.get("/admin/analytics/experiment", headers=auth(plain))).status_code == 403
    res = await api.get("/admin/analytics/experiment", headers=auth(mod))
    assert res.status_code == 200
    body = res.json()
    assert {"rows", "limits", "stop_days", "actor_bound", "stop_rub"} <= set(body)


async def test_small_source_slice_is_hidden(sm: SM) -> None:
    async with sm() as s, s.begin():
        for i in range(2):
            s.add(User(phone=f"+7999060004{i}", city="Казань", acq_source="vk", created_at=REG))
    async with sm() as session:
        rep = await experiment_analytics.report(session, get_settings(), USD_RUB, weeks=8, now=NOW)
    vk = next(r for r in rep.rows if r.segment == "source" and r.value == "vk")
    assert vk.hidden and vk.n == 2
    assert vk.first_value is None and vk.paid_30 is None and vk.spend_free_rub is None
    everyone = next(r for r in rep.rows if r.segment == "all")
    assert not everyone.hidden and everyone.first_value is not None
