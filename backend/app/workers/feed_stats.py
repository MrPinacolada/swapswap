"""Дневная сводка ленты магазинов без людей (SWAP 2.0, волна 0, §3.10; решение 9).

Зачем. После релиза 2.0 колода свайпов уступает вертикальной ленте, и сказать «стало лучше или
хуже» можно только против базы нынешней колоды. А ε-показы и позиции в `shop_interactions`
обнуляются через 14 дней (`POSITION_COLUMNS`), то есть база теряется ежедневно. Сводка их
переживает: одна строка на (день МСК, ui, ε, бакет глубины, страница), без `user_id` по
построению (04-feed-vertical-signals.md §6–§7).

Что считается показом. Строка решения, которую человек видел ≥ 0,5 с (`dwell_ms ≥ 500` — порог
«просмотра» для сравнения колоды и вертикальной ленты), либо любое не-скип решение (сердце,
«в шкаф»: его видели, даже если клиент не прислал время). Строки поиска и снятого сердца —
не показы.

Уходы в магазин и «выдача кончилась» не знают ни позиции, ни ε: они лежат строкой-сентинелом
(`ui='all'`, `explore=false`, `depth_bucket='all'`, `page_seq=0`). Отношение к ε по уходам
недоступно (у `shop_out_clicks` нет признака ε) — принято. «С фильтром / без» у колоды не
различается (`client:deck_end` несёт только ленту), различать начнёт вертикальная лента.

Идемпотентно: пересчёт дня перезаписывает его строки. Первый запуск на пустой таблице добирает
последние 14 дней — всё, что ещё живо в журнале.
"""

from __future__ import annotations

import logging
from datetime import UTC, date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import delete, func, select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.db import SessionFactory
from app.models.new_accent import FEED_STATS_ALL, FeedDailyStat

_log = logging.getLogger("swap.feed_stats")

MSK = ZoneInfo("Europe/Moscow")
#: Сколько дней добирает первый запуск: позиции и ε живут 14 дней.
BACKFILL_DAYS = 14
#: Порог «просмотра» и «быстрого пролистывания» (04 §7).
VIEW_MS = 500
FAST_MS = 1200

_DECISIONS_SQL = text(
    """
    SELECT
      coalesce(si.ui, 'deck') AS ui,
      coalesce(si.explore, false) AS explore,
      CASE
        WHEN si.deck_position IS NULL THEN 'na'
        WHEN si.deck_position <= 10 THEN '1-10'
        WHEN si.deck_position <= 30 THEN '11-30'
        WHEN si.deck_position <= 60 THEN '31-60'
        ELSE '61+'
      END AS depth_bucket,
      coalesce(si.page_seq, 0) AS page_seq,
      count(*) AS shows,
      count(*) FILTER (WHERE si.outcome = 'HEART') AS hearts,
      count(*) FILTER (WHERE si.outcome = 'SKIP') AS skips,
      count(*) FILTER (WHERE si.outcome = 'WARDROBE') AS wardrobe,
      count(*) FILTER (WHERE si.dwell_ms < :fast_ms) AS dwell_fast_count,
      coalesce(sum(si.dwell_ms), 0) AS dwell_ms_sum
    FROM shop_interactions si
    WHERE si.created_at >= :start AND si.created_at < :end
      AND si.outcome IN ('HEART', 'SKIP', 'WARDROBE')
      AND (si.dwell_ms >= :view_ms OR si.outcome <> 'SKIP')
    GROUP BY 1, 2, 3, 4
    """
)
_OUT_SQL = text(
    "SELECT count(*) FROM shop_out_clicks WHERE created_at >= :start AND created_at < :end"
)
_DECK_END_SQL = text(
    """
    SELECT count(*) FROM analytics_events
    WHERE event_type = 'client:deck_end' AND props->>'feed' IN ('shop', 'kids')
      AND created_at >= :start AND created_at < :end
    """
)


def _bounds(day: date) -> tuple[datetime, datetime]:
    """Сутки по Москве в UTC: отчёты проекта живут по московскому дню."""
    start = datetime(day.year, day.month, day.day, tzinfo=MSK).astimezone(UTC)
    return start, start + timedelta(days=1)


async def build_day(session: AsyncSession, day: date) -> int:
    """Пересчитать строки одного дня. Возвращает число записанных строк."""
    start, end = _bounds(day)
    params: dict[str, Any] = {
        "start": start,
        "end": end,
        "view_ms": VIEW_MS,
        "fast_ms": FAST_MS,
    }
    rows = (await session.execute(_DECISIONS_SQL, params)).mappings().all()
    out_clicks = int(await session.scalar(_OUT_SQL, params) or 0)
    deck_ends = int(await session.scalar(_DECK_END_SQL, params) or 0)
    await session.execute(delete(FeedDailyStat).where(FeedDailyStat.day == day))
    for r in rows:
        session.add(FeedDailyStat(day=day, **{k: r[k] for k in r.keys()}))  # noqa: SIM118
    session.add(
        FeedDailyStat(
            day=day,
            ui=FEED_STATS_ALL,
            explore=False,
            depth_bucket=FEED_STATS_ALL,
            page_seq=0,
            out_clicks=out_clicks,
            exhausted_shows=deck_ends,
        )
    )
    return len(rows) + 1


async def run(sm: async_sessionmaker[AsyncSession], *, today: date | None = None) -> dict[str, int]:
    """Вчерашний день по Москве; на пустой таблице — последние `BACKFILL_DAYS` дней."""
    msk_today = today or datetime.now(MSK).date()
    async with sm() as session:
        empty = await session.scalar(select(func.count()).select_from(FeedDailyStat)) == 0
    days = (
        [msk_today - timedelta(days=d) for d in range(BACKFILL_DAYS, 0, -1)]
        if empty
        else [msk_today - timedelta(days=1)]
    )
    written = 0
    for day in days:
        async with sm() as session, session.begin():
            written += await build_day(session, day)
    _log.info("feed_stats: days=%s rows=%s backfill=%s", len(days), written, empty)
    return {"days": len(days), "rows": written}


async def feed_stats_daily(ctx: dict[Any, Any], *_args: Any, **_kwargs: Any) -> dict[str, int]:
    """Крон 00:33 UTC (03:33 МСК): сводка за вчера."""
    _ = ctx
    return await run(SessionFactory)
