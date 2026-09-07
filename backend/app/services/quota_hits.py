"""D-138 (draft): «упёрлись в лимит» — одна строка на (человек, фича, MSK-день).

Две точки входа:
- `record(session, …)` — в открытой сессии вызывающего (проглоченный кап отрисовки образа дня);
- `record_detached(user_id, feature)` — своей сессией, из `BackgroundTask` обработчика ошибок
  (`core/errors.py`): сессия запроса к моменту 429/402 может быть в откате, и писать в неё нельзя.

Оба — `INSERT … ON CONFLICT DO NOTHING`: человек, упёршийся трижды за день, считается один раз
(BA 02 §2.4 — метрика про людей, не про отказы). Дата — по Москве, как и вся сетка «Фичи».

Запись НИКОГДА не роняет вызывающего: это учёт, а не бизнес-действие. Сбой — в лог.
"""

from __future__ import annotations

import logging
from datetime import UTC, date, datetime
from zoneinfo import ZoneInfo

from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.models.feature_quota_hit import FeatureQuotaHit

_log = logging.getLogger("swap.quota_hits")

MSK = ZoneInfo("Europe/Moscow")

#: Фабрика сессий для detached-записи. Лениво — чтобы импорт модуля не поднимал движок БД, и
#: подменяемо — тесты подставляют свою (`monkeypatch.setattr(quota_hits, "_factory", sm)`).
_factory: async_sessionmaker[AsyncSession] | None = None


def _sm() -> async_sessionmaker[AsyncSession]:
    global _factory
    if _factory is None:
        from app.core.db import SessionFactory

        _factory = SessionFactory
    return _factory


def msk_today(now: datetime | None = None) -> date:
    return (now or datetime.now(UTC)).astimezone(MSK).date()


async def record(session: AsyncSession, *, user_id: int, feature: str) -> None:
    """Вставить строку в ОТКРЫТОЙ сессии (коммит — за вызывающим)."""
    await session.execute(
        pg_insert(FeatureQuotaHit)
        .values(user_id=user_id, feature=feature, hit_on=msk_today())
        .on_conflict_do_nothing()
    )


async def record_detached(user_id: int, feature: str) -> None:
    """Своей сессией и своей транзакцией; ошибка — только в лог."""
    try:
        async with _sm()() as session, session.begin():
            await record(session, user_id=user_id, feature=feature)
    except Exception:  # noqa: BLE001 — учёт не имеет права ломать ответ клиенту
        _log.exception("quota_hits: запись не прошла user=%s feature=%s", user_id, feature)
