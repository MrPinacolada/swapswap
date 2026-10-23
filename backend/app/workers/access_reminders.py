"""ARQ cron: напоминания о конце доступа (SWAP 2.0, волна 6, `24-wave6-spec.md` 2.6).

Раз в час, только днём по Москве (тихие часы 22:00–09:00 держит и `push_service`, но бот их не
знает). Два напоминания на срок, если следующий не оплачен:

- за 3 дня: пуш `access:ending` и бот «Доступ Basic до 12 ноября» с кнопкой «Продлить»;
- в день окончания: пуш `access:ended` и бот «Доступ Basic закончился…».

Тексты служебные, без цены и призыва (legal: так это не реклама и подходит для iOS); тарифы в боте —
только по кнопке, как ответ на её нажатие. Дедуп — `access:ending:{period_id}` и
`access:ended:{period_id}` в Valkey. Ручные периоды (`comp`: демо для ревью) не напоминают.
"""

from __future__ import annotations

import contextlib
import logging
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import exists, select
from sqlalchemy.orm import aliased

from app.core.config import get_settings
from app.core.db import SessionFactory
from app.core.redis import redis
from app.models.new_accent import AccessPeriod
from app.services import access, access_money, analytics, push_service, tg_bot_service

_log = logging.getLogger("swap.billing")

_DAY_START, _DAY_END = 9, 22  # часы по Москве, когда напоминаем
_DEDUP_TTL = 6 * 86400  # дольше окна «3 дня до конца + сутки после»


async def _due(now: datetime) -> list[tuple[str, AccessPeriod]]:
    """Сроки, о которых пора напомнить: кончаются в ближайшие 3 дня или кончились за сутки, и
    после них нет другого живого срока (стык, переход на Pro, новая покупка)."""
    later = aliased(AccessPeriod)
    successor = exists().where(
        later.user_id == AccessPeriod.user_id,
        later.revoked_at.is_(None),
        later.ends_at > AccessPeriod.ends_at,
    )
    base = (
        select(AccessPeriod)
        .where(
            AccessPeriod.user_id.is_not(None),
            AccessPeriod.revoked_at.is_(None),
            AccessPeriod.converted_into_id.is_(None),
            AccessPeriod.source != "comp",
            ~successor,
        )
        .order_by(AccessPeriod.ends_at)
    )
    async with SessionFactory() as session:
        ending = (
            await session.scalars(
                base.where(
                    AccessPeriod.ends_at > now, AccessPeriod.ends_at <= now + access.ENDING_SOON
                )
            )
        ).all()
        ended = (
            await session.scalars(
                base.where(
                    AccessPeriod.ends_at <= now, AccessPeriod.ends_at > now - timedelta(days=1)
                )
            )
        ).all()
    return [("ending", p) for p in ending] + [("ended", p) for p in ended]


async def access_reminders(ctx: dict[Any, Any], *_args: Any, **_kwargs: Any) -> int:
    """ARQ cron. Возвращает, сколько напоминаний ушло."""
    del ctx
    s = get_settings()
    if not s.access_periods_enabled:
        return 0  # продажи нет — «Продлить» вести некуда
    now = datetime.now(UTC)
    if not _DAY_START <= now.astimezone(access.MSK).hour < _DAY_END:
        return 0
    sent = 0
    for kind, period in await _due(now):
        if period.user_id is None:
            continue
        if not await redis.set(f"access:{kind}:{period.id}", "1", ex=_DEDUP_TTL, nx=True):
            continue
        await push_service.notify(
            SessionFactory,
            user_ids=[period.user_id],
            event_type=f"access:{kind}",
            entity_id=period.id,
        )
        bot = False
        with contextlib.suppress(Exception):
            bot = await tg_bot_service.notify_access_reminder(
                SessionFactory,
                s,
                period.user_id,
                kind=kind,
                plan=period.plan,
                ends_at=period.ends_at,
            )
        with contextlib.suppress(Exception):
            async with SessionFactory() as session, session.begin():
                analytics.emit(
                    session,
                    "access_reminder_sent",
                    props={"kind": kind, "channel": "push_bot" if bot else "push"},
                )
        sent += 1
    if sent:
        _log.info("access: напоминаний о конце срока: %s", sent)
    return sent


async def access_npd_check(ctx: dict[Any, Any], *_args: Any, **_kwargs: Any) -> int:
    """Раз в сутки: доход года против лимита самозанятого 2,4 млн ₽ (5.5, гейт 10). На каждом
    пороге (75 %, 90 %) — одно служебное сообщение владельцу за год. Без ПД: только суммы."""
    del ctx
    s = get_settings()
    year = datetime.now(UTC).astimezone(access.MSK).year
    async with SessionFactory() as session:
        income = await access_money.year_income(session, year)
    pct = income * 100 / access_money.NPD_LIMIT_RUB
    sent = 0
    for threshold in access_money.NPD_WARN_PCT:
        if pct < threshold:
            continue
        if not await redis.set(f"npd:warn:{year}:{threshold}", "1", ex=400 * 86400, nx=True):
            continue
        with contextlib.suppress(Exception):
            await tg_bot_service.notify_ops(
                s,
                f"Доход по НПД за {year}: {income:,} ₽, это {pct:.0f} % годового лимита "
                f"{access_money.NPD_LIMIT_RUB:,} ₽.".replace(",", " "),
            )
        sent += 1
    return sent
