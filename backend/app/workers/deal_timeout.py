"""ARQ cron: deal timeouts (T1c/T5/T6) + receiver reminders. Runs every 5 minutes.

The DB transitions are the reliable deliverable — they fire server-side regardless of any
client being connected. WS fanout from here is BEST-EFFORT: the worker is a separate process
from the API, so its in-memory `manager` has no sockets in the multi-process deploy (reliable
worker→client push is the Sprint 8 Valkey pub/sub item). Mobile reconciles deal state on
screen focus (My Deals / DealChat re-fetch), which is the interim reliable path.
"""

from __future__ import annotations

from typing import Any

from app.core.config import get_settings
from app.core.db import SessionFactory
from app.core.redis import redis
from app.services import deal_service
from app.services.deal_service import DealActionView
from app.ws.manager import manager

_settings = get_settings()

# Receiver reminder ladder (docs/ux/sprint-6-microcopy.md). `{title}` = item name.
_REMINDER_TEXT: dict[int, str] = {
    # Без имени: «Маша» — UX-персона из docs/ux, и в живом напоминании она читалась как
    # посторонний человек (owner 2026-08-01). Настоящее имя сюда тоже не подставляем — пуш
    # уходит на устройство и оседает в шторке уведомлений, а это лишние ПД вне нашего контура.
    4: "Тебя ждут с подтверждением. Зайди в чат и нажми «Я забрала», когда будешь готова.",
    24: "Подтверди получение «{title}». Если что-то пошло не так — открой чат.",
    48: (
        "Сделка завершится автоматически через 24 часа. "
        "Если вещь получила — подтверди. Если нет — напиши в чат."
    ),
    71: (
        "Последний шанс подтвердить получение «{title}». "
        "Сделка закроется автоматически через ~1 час."
    ),
}


# Напоминания по AGREED — РАЗНЫЕ по ролям (owner 2026-08-03). T5 через 72 часа штрафует только
# получательницу, поэтому обещать хозяйке те же последствия было бы враньём; ей вместо этого
# говорим то, что правда её касается: вещь всё это время не видна другим.
# Порог мягкости отмены здесь не называется — ни числом, ни стадией (см. cancelCopy в мобилке).
_AGREED_REMINDER_RECEIVER: dict[int, str] = {
    24: "Вы договорились про «{title}», но ещё не встретились. Напиши пару слов в чат.",
    60: (
        "Вы так и не встретились. Если планы изменились — лучше отменить сейчас, "
        "это почти ничего не стоит. Если сделка закроется сама по времени, "
        "это отразится на твоём показателе надёжности."
    ),
}
_AGREED_REMINDER_GIVER: dict[int, str] = {
    24: "Вы договорились про «{title}», но ещё не встретились. Напиши пару слов в чат.",
    60: (
        "Вы так и не встретились. Если передумала отдавать или встретиться не выходит — "
        "отмени, сейчас это почти ничего не стоит. Ждать молча хуже всего: "
        "всё это время вещь не видна другим."
    ),
}


async def _fanout_cancelled(v: DealActionView) -> None:
    payload = {"type": "deal:cancelled", "deal_id": v.deal_id, "item_id": v.item_id}
    await manager.send_to_user(v.giver_id, payload)
    await manager.send_to_user(v.receiver_id, payload)
    for uid in v.favoriter_ids:
        await manager.send_to_user(uid, {"type": "item:available", "item_id": v.item_id})


async def _fanout_completed(v: DealActionView) -> None:
    # #13: per-recipient role + the giver's +N credit (mirrors deals._broadcast) so the T6
    # auto-settle drives the giver's «Вещь дома» ceremony deterministically.
    base = {"type": "deal:completed", "deal_id": v.deal_id, "item_id": v.item_id}
    await manager.send_to_user(v.giver_id, {**base, "role": "giver", "credit": v.credit})
    await manager.send_to_user(v.receiver_id, {**base, "role": "receiver"})


async def run_deal_timeouts(ctx: dict[Any, Any], *_args: Any, **_kwargs: Any) -> dict[str, int]:
    """Cron entry (ctx is the ARQ worker context; unused here). Returns counts for logging."""
    _ = ctx
    sm = SessionFactory
    t1c = await deal_service.sweep_request_timeouts(sm, hours=_settings.deal_request_timeout_hours)
    for v in t1c:
        await _fanout_cancelled(v)
    t5 = await deal_service.sweep_agreed_timeouts(sm, hours=_settings.deal_agreed_timeout_hours)
    for v in t5:
        await _fanout_cancelled(v)
    t6 = await deal_service.sweep_giver_confirmed_timeouts(
        sm, hours=_settings.deal_giver_confirmed_timeout_hours
    )
    for v in t6:
        await _fanout_completed(v)

    reminders = await deal_service.due_reminders(
        sm, redis, timepoints=_settings.deal_reminder_hours
    )
    for r in reminders:
        text = _REMINDER_TEXT.get(r.timepoint, "").format(title=r.item_title)
        await manager.send_to_user(
            r.receiver_id,
            {"type": "deal:reminder", "deal_id": r.deal_id, "timepoint": r.timepoint, "text": text},
        )

    agreed_reminders = await deal_service.due_agreed_reminders(
        sm, redis, timepoints=_settings.deal_agreed_reminder_hours
    )
    for a in agreed_reminders:
        for uid, table in (
            (a.receiver_id, _AGREED_REMINDER_RECEIVER),
            (a.giver_id, _AGREED_REMINDER_GIVER),
        ):
            await manager.send_to_user(
                uid,
                {
                    "type": "deal:reminder",
                    "deal_id": a.deal_id,
                    "timepoint": a.timepoint,
                    "text": table.get(a.timepoint, "").format(title=a.item_title),
                },
            )

    return {
        "request_timeouts": len(t1c),
        "agreed_timeouts": len(t5),
        "giver_confirmed_timeouts": len(t6),
        "reminders": len(reminders),
        "agreed_reminders": len(agreed_reminders),
    }
