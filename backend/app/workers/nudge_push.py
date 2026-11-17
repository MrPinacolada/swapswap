"""Крон пушей «снова доступно» и молчащим (SPEC-2, шаг 9; правила — `services/nudge`).

Каждые 15 минут: из меток G2 берёт тех, у кого вернулось и сейчас 10-й час по городу; из давно не
заходивших — тех, у кого сегодня день пуша молчания. Один человек не роняет рассылку остальным.
"""

# ruff: noqa: S608 — SQL из констант; значения идут параметрами.

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from redis.asyncio import Redis
from sqlalchemy import text

from app.core.config import get_settings
from app.core.db import SessionFactory
from app.models.user import User
from app.services import activity, geo, nudge, push_service, today_service
from app.workers.today_push import _MARK as MORNING_MARK

_log = logging.getLogger("swap.nudge_push")
_MSK = ZoneInfo(activity.TZ)

#: Активировалась — хоть одно действие ядра (SPEC-2, шаг 9). EXISTS по индексам `user_id`, а не
#: весь `activity.ACTIONS`: запрос идёт каждые 15 минут.
_ACTIVATED = (
    "(EXISTS (SELECT 1 FROM stylist_messages m WHERE m.user_id = u.id AND m.author_kind = 'user' "
    "AND coalesce(m.payload->>'auto', '') = '') "
    "OR EXISTS (SELECT 1 FROM looks l WHERE l.user_id = u.id AND l.reacted_at IS NOT NULL) "
    # Только свои вещи: вещи магазина переносит в Шкаф и сервер (первый образ входа, «На мне»).
    "OR EXISTS (SELECT 1 FROM wardrobe_items w WHERE w.user_id = u.id "
    "AND w.source_type::text = 'OWN') "
    "OR EXISTS (SELECT 1 FROM shop_interactions i WHERE i.user_id = u.id))"
)


def _in_window(user: User, now: datetime) -> bool:
    local = geo.local_now(user.city or today_service.DEFAULT_CITY, now)
    return local.hour == nudge.PUSH_HOUR


async def _claim_day(redis: Redis, user: User, now: datetime) -> bool:
    """Сегодня ей ещё ничего не слали: ни утреннего, ни пуша шага. Занимает день."""
    day = today_service.today_of(user, get_settings(), now)
    if await redis.exists(MORNING_MARK.format(user_id=user.id, day=day.isoformat())):
        return False
    return bool(await redis.set(nudge.day_key(user.id, day), "1", nx=True, ex=2 * 86_400))


async def _send(user_id: int, event: str, now: datetime) -> None:
    await push_service.notify(
        SessionFactory,
        user_ids=[user_id],
        event_type=event,
        # Id аккаунта в конверт FCM/APNs не кладём: клиенту он не нужен, а дедуп и так по
        # человеку (security 17.11, L-2).
        entity_id=0,
        dedup=f"{event}:{now.date().isoformat()}",
        window_checked=True,  # окно по городу проверено здесь
    )


async def _back(redis: Redis, now: datetime) -> int:
    sent = 0
    for part, event in nudge.BACK_EVENTS.items():
        key = nudge.back_key(part)
        due = await redis.zrangebyscore(key, "-inf", now.timestamp(), withscores=True)
        for raw, score in due:
            uid = int(raw)
            if now.timestamp() - float(score) > nudge.BACK_STALE_SEC:
                await redis.zrem(key, raw)
                continue
            try:
                async with SessionFactory() as session:
                    user = await session.get(User, uid)
                if user is None or user.deleted_at is not None:
                    await redis.zrem(key, raw)
                    continue
                if user.banned_until is not None and user.banned_until > now:
                    continue  # бан: метка ждёт, после бана пуш ещё может уйти в своё окно
                if not _in_window(user, now):
                    continue  # ждёт своего 10-го часа
                if await redis.exists(nudge.back_rate_key(uid)):
                    await redis.zrem(key, raw)  # «снова доступно» уже было за 3 дня
                    continue
                if not await _claim_day(redis, user, now):
                    # Сегодня ушёл утренний или пуш молчащей: метка ждёт следующего утра (пока не
                    # устарела), частоту не тратим (tester и security 17.11).
                    continue
                await redis.zrem(key, raw)
                await redis.set(nudge.back_rate_key(uid), "1", ex=nudge.BACK_EVERY_DAYS * 86_400)
                await _send(uid, event, now)
                sent += 1
            except Exception:  # noqa: BLE001
                _log.warning("nudge back failed user=%s", uid, exc_info=True)
    return sent


async def _silent(redis: Redis, now: datetime) -> int:
    # Предотбор по московскому дню; точный день молчания — по её городу ниже.
    since = now.astimezone(_MSK).date() - timedelta(days=nudge.SILENT_FIRST - 1)
    async with SessionFactory() as session:
        rows = (
            await session.execute(
                text(
                    "SELECT u.id FROM users u WHERE u.deleted_at IS NULL "
                    "AND u.last_app_seen_on IS NOT NULL AND u.last_app_seen_on <= :since "
                    "AND (u.banned_until IS NULL OR u.banned_until < :now) "
                    f"AND {activity.counted_where()} AND {_ACTIVATED}"
                ),
                {"since": since, "now": now},
            )
        ).all()
    sent = 0
    for (uid,) in rows:
        try:
            async with SessionFactory() as session:
                user = await session.get(User, uid)
            if user is None or user.last_app_seen_on is None or not _in_window(user, now):
                continue
            day = today_service.today_of(user, get_settings(), now)
            event = nudge.silent_event((day - user.last_app_seen_on).days)
            if event is None or not await _claim_day(redis, user, now):
                continue
            await _send(uid, event, now)
            sent += 1
        except Exception:  # noqa: BLE001
            _log.warning("nudge silent failed user=%s", uid, exc_info=True)
    return sent


async def nudge_push(ctx: dict[str, Any], *, now: datetime | None = None) -> int:
    now = now or datetime.now(UTC)
    redis = ctx.get("redis")
    if redis is None:
        return 0
    sent = await _back(redis, now) + await _silent(redis, now)
    if sent:
        _log.info("nudge push sent=%s", sent)
    return sent
