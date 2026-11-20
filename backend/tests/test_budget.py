"""SWAP 2.0, волна 0 (§2.2–§2.3): допуски тарифов и бюджеты в Valkey.

Ошибиться дорого в обе стороны: недосчитать — подписка в минусе (05 §3), пересчитать — человек
упирается в стену, за которую заплатил. Тест держит числа 05 v5.3, темп по неделям только у образа
на ней, пересборку из журнала только по `funding='budget'`, откат при переборе и fail-closed.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

import pytest
from fakeredis.aioredis import FakeRedis
from redis.exceptions import ConnectionError as RedisConnectionError
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.models.feature_usage import FeatureUsage
from app.models.user import User
from app.services import budget, entitlements
from app.services.entitlements import PlanState

NOW = datetime(2026, 11, 10, 12, 0, tzinfo=UTC)
EXPIRE = NOW + timedelta(days=40)


def _paid(plan: str, start: datetime) -> PlanState:
    return PlanState(plan, start, start + timedelta(days=30), start.date().isoformat())  # type: ignore[arg-type]


FREE = PlanState("free", None, None, None)


def test_limits_match_05_v5_3() -> None:
    basic, pro, free = (entitlements.LIMITS[p] for p in ("basic", "pro", "free"))
    assert (basic.look_credits, basic.new_item_credits, basic.tryon_credits) == (20, 4, 8)
    assert (pro.look_credits, pro.new_item_credits, pro.tryon_credits) == (32, 4, 20)
    assert (basic.stylist_answers, pro.stylist_answers, free.stylist_answers) == (15, None, 5)
    # Мудборд v4 (шаг 5.3): Basic — 2 тройки за 30 дней доступа, Pro — 2 в неделю.
    assert (basic.mood_rebuild_days, pro.mood_rebuild_days, free.mood_rebuild_days) == (30, 7, 90)
    assert (basic.mood_builds_per_window, pro.mood_builds_per_window) == (2, 2)
    # Тройка входа — грант номера сверх окна; в окне 90 дней — одна пересборка (шаг 5.2).
    assert free.mood_builds_per_window == 1
    # Владелец 26.10: очередь «первыми» и видео недели у Basic сняты — в коде их нет.
    assert not pro.queue_priority and not basic.queue_priority
    assert (basic.video_per_period, pro.video_per_period, free.video_per_period) == (0, 5, 0)


def test_free_tier_grows_with_own_items() -> None:
    # SPEC-2, шаг 5: образ на фото считается неделями (штуками), примерки — окном 30 дней.
    assert (entitlements.FREE_LOOKS_PER_WEEK, entitlements.FREE_LOOK_BONUS_PER_WEEK) == (1, 1)
    assert entitlements.free_allowance("tryon", own_items_added=2) == 4  # две примерки
    assert entitlements.free_allowance("tryon", own_items_added=3) == 6  # третья вещь: +1
    # Бывшая платящая получает примерки снова; образ под знак остаётся разовым.
    assert entitlements.free_allowance("tryon", own_items_added=0, paid_ever=True) == 4
    assert entitlements.free_allowance("tryon_sign", own_items_added=0, paid_ever=True) == 0
    # Неделя — ISO, по местному дню: у 2026 года есть 53-я, она тянется до 3 января.
    assert entitlements.week_of(date(2026, 12, 28)) == entitlements.week_of(date(2027, 1, 3))
    assert entitlements.week_of(date(2026, 12, 28)) == "2026-W53"
    assert entitlements.week_of(date(2027, 1, 4)) == "2027-W01"
    late = datetime(2026, 11, 22, 21, 30, tzinfo=UTC)  # воскресенье 00:30 МСК → понедельник
    assert entitlements.look_week("Москва", late) == "2026-W48"
    assert entitlements.look_week("Калининград", late) == "2026-W47"
    assert entitlements.look_week_next("Москва", late) == date(2026, 11, 30)
    assert entitlements.look_week_next("Калининград", late) == date(2026, 11, 23)
    assert entitlements.free_allowance("tryon_sign", own_items_added=0) == 2


def test_weekly_pace_only_for_look_and_whole_calls() -> None:
    start = NOW - timedelta(days=2)  # первая неделя периода
    basic = _paid("basic", start)
    # Волна 6 (1.7): первая неделя — половина бюджета, ceil(20/2) = 10 кредитов, 5 вызовов balanced
    assert entitlements.allowance(20, part="look", state=basic, now=NOW, credits_per_call=2) == 10
    # резерв новой вещи и примерки — сразу целиком (иначе кнопка врёт «осталось 2»)
    assert entitlements.allowance(4, part="new_item", state=basic, now=NOW, credits_per_call=2) == 4
    assert entitlements.allowance(8, part="tryon", state=basic, now=NOW, credits_per_call=2) == 8
    late = _paid("basic", NOW - timedelta(days=22))  # четвёртая неделя
    assert entitlements.allowance(20, part="look", state=late, now=NOW, credits_per_call=2) == 20
    assert entitlements.allowance(12, part="look", state=FREE, now=NOW, credits_per_call=2) == 12


@pytest.mark.parametrize(
    ("plan", "total", "weeks"),
    [("basic", 20, (10, 14, 18, 20)), ("pro", 32, (16, 22, 28, 32))],
)
def test_first_week_is_a_double_portion(plan: str, total: int, weeks: tuple[int, ...]) -> None:
    """Волна 6 (1.7, решение владельца 23.10): половина бюджета в первую неделю, остальное ровно
    за три недели; итог месяца не растёт."""
    for week, expected in enumerate(weeks):
        state = _paid(plan, NOW - timedelta(days=7 * week + 1))
        got = entitlements.allowance(total, part="look", state=state, now=NOW, credits_per_call=1)
        assert got == expected, (plan, week)
    late = _paid(plan, NOW - timedelta(days=29))
    assert (
        entitlements.allowance(total, part="look", state=late, now=NOW, credits_per_call=1) == total
    )


def test_period_keys() -> None:
    reg = NOW - timedelta(days=65)
    basic = _paid("basic", NOW - timedelta(days=3))
    assert (
        entitlements.period_key(basic, "look", registered_at=reg, now=NOW)
        == basic.budget_period_key
    )
    assert entitlements.period_key(FREE, "look", registered_at=reg, now=NOW) == "life"
    # Нить — местные сутки (SPEC-0-1, шаг 2): без города по Москве, с городом по его поясу;
    # у Basic тоже сутки (лимит суточный), у Pro — период (лимита нет).
    assert entitlements.period_key(FREE, "stylist", registered_at=reg, now=NOW) == "d20261110"
    late = datetime(2026, 11, 10, 20, 30, tzinfo=UTC)  # 23:30 Москва, 06:30 завтра Владивосток
    assert entitlements.period_key(FREE, "stylist", registered_at=reg, now=late) == "d20261110"
    assert (
        entitlements.period_key(FREE, "stylist", registered_at=reg, now=late, city="Владивосток")
        == "d20261111"
    )
    assert entitlements.period_key(basic, "stylist", registered_at=reg, now=NOW) == "d20261110"
    pro = _paid("pro", NOW - timedelta(days=3))
    assert (
        entitlements.period_key(pro, "stylist", registered_at=reg, now=NOW) == pro.budget_period_key
    )
    assert entitlements.stylist_reset_at(None, late) == datetime(2026, 11, 10, 21, 0, tzinfo=UTC)
    assert entitlements.period_key(FREE, "mood", registered_at=reg, now=NOW) == "r90-0"


async def _user(sm: async_sessionmaker) -> int:
    async with sm() as s, s.begin():
        u = User(phone="+79995550701")
        s.add(u)
        await s.flush()
        return u.id


async def _charge(sm: async_sessionmaker, redis: FakeRedis, uid: int, allowance: int) -> int:
    """Как воркер: списание из бюджета, затем строка расхода с `funding='budget'`."""
    value = await budget.take(
        redis,
        sm,
        user_id=uid,
        period_key="life",
        part="look",
        credits=2,
        allowance=allowance,
        expire_at=EXPIRE,
    )
    async with sm() as s, s.begin():
        s.add(
            FeatureUsage(
                feature="daily_look",
                user_id=uid,
                calls=1,
                credits=2,
                part="look",
                period_key="life",
                funding="budget",
            )
        )
    return value


async def test_take_rebuilds_from_journal_counting_only_budget_funding(
    sm: async_sessionmaker,
) -> None:
    uid = await _user(sm)
    async with sm() as s, s.begin():
        s.add_all(
            [
                FeatureUsage(
                    feature="daily_look",
                    user_id=uid,
                    calls=1,
                    credits=2,
                    part="look",
                    period_key="life",
                    funding="budget",
                ),
                # оплачено пакетом D-55 — бюджет тарифа не съедает
                FeatureUsage(
                    feature="tryon_look",
                    user_id=uid,
                    calls=1,
                    credits=2,
                    part="look",
                    period_key="life",
                    funding="d55",
                ),
            ]
        )
    redis = FakeRedis(decode_responses=True)
    assert await _charge(sm, redis, uid, 6) == 4
    assert await _charge(sm, redis, uid, 6) == 6
    with pytest.raises(budget.BudgetExceeded):
        await _charge(sm, redis, uid, 6)
    # перебор откатан и пересчитан из журнала — ключ ровно на допуске
    assert int(await redis.get(budget.budget_key(uid, "life", "look"))) == 6
    # ключ пропал (Valkey перезапущен) — пересборка из журнала, а не «всё заново»
    await redis.delete(budget.budget_key(uid, "life", "look"))
    with pytest.raises(budget.BudgetExceeded):
        await _charge(sm, redis, uid, 6)


async def test_hanging_increment_is_healed_by_resync(sm: async_sessionmaker) -> None:
    """Процесс умер между INCRBY и DECRBY — ключ завышен. Перебор один раз пересчитывает из
    журнала, и честное списание проходит."""
    uid = await _user(sm)
    redis = FakeRedis(decode_responses=True)
    await redis.set(budget.budget_key(uid, "life", "tryon"), 2)  # висящий инкремент, в журнале 0
    assert (
        await budget.take(
            redis,
            sm,
            user_id=uid,
            period_key="life",
            part="tryon",
            credits=2,
            allowance=2,
            expire_at=EXPIRE,
        )
        == 2
    )


async def test_valkey_down_is_fail_closed(sm: async_sessionmaker) -> None:
    class _Down(FakeRedis):
        async def exists(self, *_a: object, **_k: object) -> int:  # type: ignore[override]
            raise RedisConnectionError("down")

    with pytest.raises(budget.BudgetUnavailable):
        await budget.take(
            _Down(decode_responses=True),
            sm,
            user_id=1,
            period_key="life",
            part="look",
            credits=2,
            allowance=12,
            expire_at=EXPIRE,
        )
