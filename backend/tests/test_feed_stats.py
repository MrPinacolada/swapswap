"""SWAP 2.0, волна 0 (§3.10): дневная сводка ленты магазинов без людей — база колоды.

Сводка переживает 14-дневное обнуление позиций и ε и служит базой сравнения колоды с вертикальной
лентой после релиза. Ошибиться можно в знаменателе (что считать показом) и в дне (Москва, не UTC).
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.models.analytics_event import AnalyticsEvent
from app.models.enums import ShopInteractionOutcome as O
from app.models.new_accent import FeedDailyStat
from app.models.shop import ShopOutClick
from app.models.shop_interaction import ShopInteraction
from app.models.user import User
from app.workers import feed_stats

DAY = date(2026, 10, 18)
# 10:00 МСК 18.10 и 23:30 МСК 17.10 (= 20:30 UTC 17.10): второе — вчера по Москве.
IN_DAY = datetime(2026, 10, 18, 7, 0, tzinfo=UTC)
DAY_BEFORE = datetime(2026, 10, 17, 20, 30, tzinfo=UTC)
# 01:00 МСК 19.10 = 22:00 UTC 18.10: по UTC это ещё 18-е, по Москве уже 19-е.
NEXT_MSK_DAY = datetime(2026, 10, 18, 22, 0, tzinfo=UTC)


def _si(uid: int, outcome: O, **kw: object) -> ShopInteraction:
    return ShopInteraction(user_id=uid, outcome=outcome, lane="ADULT", **kw)  # type: ignore[arg-type]


async def test_build_day_counts_views_by_moscow_day_without_people(
    sm: async_sessionmaker,
) -> None:
    async with sm() as s, s.begin():
        u = User(phone="+79995550401")
        s.add(u)
        await s.flush()
        uid = u.id
        s.add_all(
            [
                # показ: ε, верх колоды, увидела 2 с
                _si(
                    uid,
                    O.SKIP,
                    explore=True,
                    deck_position=3,
                    page_seq=1,
                    dwell_ms=2000,
                    created_at=IN_DAY,
                ),
                # быстрое пролистывание, но ≥ 0,5 с — показ и «быстрый»
                _si(
                    uid,
                    O.SKIP,
                    explore=True,
                    deck_position=4,
                    page_seq=1,
                    dwell_ms=700,
                    created_at=IN_DAY,
                ),
                # пролёт быстрее 0,5 с — не показ
                _si(
                    uid,
                    O.SKIP,
                    explore=True,
                    deck_position=5,
                    page_seq=1,
                    dwell_ms=200,
                    created_at=IN_DAY,
                ),
                # сердце без времени — показ (его видели)
                _si(uid, O.HEART, explore=True, deck_position=6, page_seq=1, created_at=IN_DAY),
                # ранжированный показ глубже в колоде
                _si(
                    uid,
                    O.WARDROBE,
                    explore=False,
                    deck_position=40,
                    page_seq=3,
                    dwell_ms=900,
                    created_at=IN_DAY,
                ),
                # поиск и снятое сердце — не показы
                _si(uid, O.SEARCH, created_at=IN_DAY),
                _si(uid, O.UNHEART, explore=True, deck_position=3, page_seq=1, created_at=IN_DAY),
                # другие сутки по Москве
                _si(uid, O.HEART, explore=True, deck_position=1, page_seq=1, created_at=DAY_BEFORE),
                _si(
                    uid, O.HEART, explore=True, deck_position=1, page_seq=1, created_at=NEXT_MSK_DAY
                ),
            ]
        )
        s.add_all(
            [
                ShopOutClick(subid="x", created_at=IN_DAY),
                ShopOutClick(subid="y", created_at=IN_DAY),
                ShopOutClick(subid="z", created_at=NEXT_MSK_DAY),
            ]
        )
        s.add_all(
            [
                AnalyticsEvent(
                    event_type="client:deck_end", props={"feed": "shop"}, created_at=IN_DAY
                ),
                AnalyticsEvent(
                    event_type="client:deck_end", props={"feed": "free"}, created_at=IN_DAY
                ),
            ]
        )
    async with sm() as s, s.begin():
        written = await feed_stats.build_day(s, DAY)
    assert written == 3  # две группы решений + строка-сентинел

    async with sm() as s:
        rows = {
            (r.ui, r.explore, r.depth_bucket, r.page_seq): r
            for r in (await s.scalars(select(FeedDailyStat).where(FeedDailyStat.day == DAY))).all()
        }
    top = rows[("deck", True, "1-10", 1)]
    assert (top.shows, top.hearts, top.skips, top.wardrobe) == (3, 1, 2, 0)
    assert top.dwell_fast_count == 1 and top.dwell_ms_sum == 2700
    deep = rows[("deck", False, "31-60", 3)]
    assert (deep.shows, deep.wardrobe) == (1, 1)
    sentinel = rows[("all", False, "all", 0)]
    assert (sentinel.out_clicks, sentinel.exhausted_shows, sentinel.shows) == (2, 1, 0)

    # Пересчёт идемпотентен: строки дня перезаписываются, а не копятся.
    async with sm() as s, s.begin():
        await feed_stats.build_day(s, DAY)
    async with sm() as s:
        n = len((await s.scalars(select(FeedDailyStat).where(FeedDailyStat.day == DAY))).all())
    assert n == 3


async def test_first_run_backfills_fourteen_days_then_only_yesterday(
    sm: async_sessionmaker,
) -> None:
    today = date(2026, 10, 19)
    out = await feed_stats.run(sm, today=today)
    assert out["days"] == feed_stats.BACKFILL_DAYS
    async with sm() as s:
        days = sorted({r.day for r in (await s.scalars(select(FeedDailyStat))).all()})
    assert days[0] == today - timedelta(days=14) and days[-1] == today - timedelta(days=1)
    again = await feed_stats.run(sm, today=today + timedelta(days=1))
    assert again["days"] == 1
