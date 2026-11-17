"""Пуши «снова доступно» и молчащим (SPEC-2, шаг 9; G2, G3).

Держит: расписание молчащей (2-й, 7-й день, дальше раз в неделю по кругу, тишины нет); «снова
доступно» уходит в 10-й час по городу, не раньше возврата и не чаще раза в 3 дня; не
активированной не шлём; в день утреннего пуша второго не шлём; один пуш шага в сутки.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from fakeredis.aioredis import FakeRedis
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.models.new_accent import StylistMessage
from app.models.user import User
from app.services import nudge, push_service
from app.workers import nudge_push
from app.workers.today_push import _MARK as MORNING_MARK

SM = async_sessionmaker[AsyncSession]
#: Завтра 10:05 по Москве (Казань — тот же пояс).
NOW = datetime.now(UTC).replace(hour=7, minute=5, second=0, microsecond=0) + timedelta(days=1)
TODAY = (NOW + timedelta(hours=3)).date()


@pytest.fixture
def sent(monkeypatch: pytest.MonkeyPatch, sm: SM) -> list[tuple[int, str]]:
    out: list[tuple[int, str]] = []

    async def _notify(_sm: object, *, user_ids: list[int], event_type: str, **_k: object) -> None:
        out.extend((uid, event_type) for uid in user_ids)

    monkeypatch.setattr(push_service, "notify", _notify)
    monkeypatch.setattr(nudge_push, "SessionFactory", sm)
    return out


async def _user(sm: SM, phone: str, *, seen_days_ago: int | None = None, asked: bool = True) -> int:
    async with sm() as s, s.begin():
        u = User(
            phone=phone,
            city="Казань",
            last_app_seen_on=TODAY - timedelta(days=seen_days_ago) if seen_days_ago else None,
        )
        s.add(u)
        await s.flush()
        if asked:
            s.add(
                StylistMessage(
                    user_id=u.id, author_kind="user", kind="text", text="?", status="done"
                )
            )
        return u.id


def test_silent_schedule_never_goes_quiet() -> None:
    plan = {d: nudge.silent_event(d) for d in range(1, 50)}
    assert plan[2] == "stylist:nudge" and plan[7] == "today:nudge"
    assert [plan[d] for d in (14, 21, 28, 35, 42, 49)] == [
        "stylist:nudge_item",
        "stylist:nudge",
        "today:nudge",
        "stylist:nudge_item",
        "stylist:nudge",
        "today:nudge",
    ]
    assert {d for d, e in plan.items() if e} == {2, 7, 14, 21, 28, 35, 42, 49}


async def test_back_waits_for_the_window_and_is_rare(sm: SM, sent: list[tuple[int, str]]) -> None:
    redis = FakeRedis(decode_responses=True)
    uid = await _user(sm, "+79990900001", seen_days_ago=None)
    await nudge.mark_back(redis, "stylist", uid, NOW - timedelta(hours=10))
    # 9:05 по городу — рано: метка ждёт.
    assert await nudge_push.nudge_push({"redis": redis}, now=NOW - timedelta(hours=1)) == 0
    assert await nudge_push.nudge_push({"redis": redis}, now=NOW) == 1
    assert sent == [(uid, "stylist:back")]
    # Снова упёрлась назавтра — через день пуша нет: не чаще раза в 3 дня.
    await nudge.mark_back(redis, "stylist", uid, NOW + timedelta(hours=14))
    assert await nudge_push.nudge_push({"redis": redis}, now=NOW + timedelta(days=1)) == 0
    # Вернётся только через неделю — пока рано.
    await nudge.mark_back(redis, "tryon", uid, NOW + timedelta(days=7))
    assert await nudge_push.nudge_push({"redis": redis}, now=NOW + timedelta(days=2)) == 0
    assert len(sent) == 1


async def test_silent_activated_only_and_not_on_a_morning_day(
    sm: SM, sent: list[tuple[int, str]]
) -> None:
    redis = FakeRedis(decode_responses=True)
    active = await _user(sm, "+79990900002", seen_days_ago=2)
    await _user(sm, "+79990900003", seen_days_ago=2, asked=False)  # ничего не делала — не зовём
    morning = await _user(sm, "+79990900004", seen_days_ago=2)
    await redis.set(MORNING_MARK.format(user_id=morning, day=TODAY.isoformat()), "1")
    await _user(sm, "+79990900005", seen_days_ago=3)  # 3-й день — не её день
    assert await nudge_push.nudge_push({"redis": redis}, now=NOW) == 1
    assert sent == [(active, "stylist:nudge")]
    # Тот же день второй раз — ничего: один пуш шага в сутки.
    assert await nudge_push.nudge_push({"redis": redis}, now=NOW + timedelta(minutes=15)) == 0


async def test_back_skips_banned(sm: SM, sent: list[tuple[int, str]]) -> None:
    redis = FakeRedis(decode_responses=True)
    uid = await _user(sm, "+79990900011")
    async with sm() as s, s.begin():
        user = await s.get(User, uid)
        assert user is not None
        user.banned_until = NOW + timedelta(days=1)
    await nudge.mark_back(redis, "stylist", uid, NOW - timedelta(hours=10))
    assert await nudge_push.nudge_push({"redis": redis}, now=NOW) == 0
    assert sent == []


async def test_back_waits_out_a_morning_push_day(sm: SM, sent: list[tuple[int, str]]) -> None:
    redis = FakeRedis(decode_responses=True)
    uid = await _user(sm, "+79990900021")
    await nudge.mark_back(redis, "stylist", uid, NOW - timedelta(hours=10))
    await redis.set(MORNING_MARK.format(user_id=uid, day=TODAY.isoformat()), "1")
    assert await nudge_push.nudge_push({"redis": redis}, now=NOW) == 0
    # Назавтра утреннего нет — «снова доступно» уходит, метка не потерялась.
    assert await nudge_push.nudge_push({"redis": redis}, now=NOW + timedelta(days=1)) == 1
    assert sent == [(uid, "stylist:back")]
