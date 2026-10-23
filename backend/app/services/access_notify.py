"""Уведомления о доступе на 30 дней (SWAP 2.0, волна 6, `24-wave6-spec.md` 2.5, 2.6, 5.3).

Одна точка на три пути — вебхук ЮKassa, крон-сверку и напоминания, — чтобы каналы не разъехались
(тот же довод, что у `tg_bot_service.notify_credited`). Порядок на каждом событии: WS в личную
комнату (приложение открыто — тост и закрытие экрана оплаты), затем бот, а если бота нет — пуш.
В пуше только константа по типу события (D-129): тариф и дату несут тост и бот.

Всё здесь зовётся ПОСЛЕ коммита: выдача уже в базе, и упавший канал не повод её отменять. Каждый
канал — в своём `suppress`: сбой Telegram не съедает пуш, сбой сокета не съедает бота.
"""

from __future__ import annotations

import contextlib
import logging
from typing import TYPE_CHECKING

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.services import access, push_service, tg_bot_service
from app.ws.manager import manager

if TYPE_CHECKING:
    from app.services.billing_service import WebhookOutcome

_log = logging.getLogger("swap.billing")

_REFUSED_RU = {
    "deleted": "аккаунт удалён",
    "paid_ahead": "следующий срок уже оплачен",
}


async def granted(sm: async_sessionmaker[AsyncSession], s: Settings, g: access.Granted) -> None:
    with contextlib.suppress(Exception):
        await manager.send_to_user(
            g.user_id,
            {
                "type": "access:granted",
                "plan": g.plan,
                "starts_at": g.starts_at.isoformat(),
                "period_end": g.ends_at.isoformat(),
                "stacked": g.stacked,
                "upgrade": g.upgrade,
            },
        )
    sent = False
    with contextlib.suppress(Exception):
        sent = await tg_bot_service.notify_access_granted(sm, s, g)
    if not sent:
        await push_service.notify(
            sm,
            user_ids=[g.user_id],
            event_type="access:granted",
            entity_id=g.period_id,
            skip_active=True,  # она в приложении — хватит тоста по сокету
        )


async def refused(s: Settings, r: access.Refused) -> None:
    """Деньги пришли, срок не выдан: служебный сигнал оператору (номер платежа — не ПД)."""
    with contextlib.suppress(Exception):
        await tg_bot_service.notify_ops(
            s,
            f"Оплата доступа {r.payment_id}: период не выдан ({_REFUSED_RU[r.reason]}). "
            "Нужен возврат в кабинете ЮKassa.",
        )


async def revoked(sm: async_sessionmaker[AsyncSession], s: Settings, r: access.Revoked) -> None:
    with contextlib.suppress(Exception):
        await manager.send_to_user(r.user_id, {"type": "access:revoked", "plan": r.plan})
    sent = False
    with contextlib.suppress(Exception):
        sent = await tg_bot_service.notify_access_revoked(sm, s, r)
    if not sent:
        await push_service.notify(
            sm, user_ids=[r.user_id], event_type="access:revoked", entity_id=r.period_id
        )


async def dispatch(
    sm: async_sessionmaker[AsyncSession], s: Settings, outcome: WebhookOutcome
) -> None:
    """Всё, что касается доступа, из итога вебхука или сверки."""
    if outcome.access is not None:
        await granted(sm, s, outcome.access)
    if outcome.refused is not None:
        await refused(s, outcome.refused)
    if outcome.revoked is not None:
        await revoked(sm, s, outcome.revoked)
