"""ARQ cron: deal timeouts (T1c/T6) + receiver reminders. Runs every 5 minutes.

ЗДЕСЬ ЖИВУТ САМЫЕ ЦЕННЫЕ ПУШИ, и это не совпадение: пуш нужен ровно тогда, когда приложение
закрыто, а закрытому приложению пишет именно воркер (D-129). До 2026-08-31 `push_service` не
импортировал НИ ОДИН воркер — отмена по таймауту, авто-закрытие T6 и вся лестница напоминаний
уходили в сокет, которого в этом процессе нет.

The DB transitions are the reliable deliverable — they fire server-side regardless of any
client being connected. WS fanout from here is BEST-EFFORT: the worker is a separate process
from the API, so its in-memory `manager` has no sockets in the multi-process deploy (reliable
worker→client push is the Sprint 8 Valkey pub/sub item). Mobile reconciles deal state on
screen focus (My Deals / DealChat re-fetch), which is the interim reliable path.
"""

from __future__ import annotations

import logging
from typing import Any

from app.core.config import get_settings
from app.core.db import SessionFactory
from app.core.redis import redis
from app.services import deal_service, push_service
from app.services.deal_service import DealActionView
from app.ws.manager import manager

_settings = get_settings()
_log = logging.getLogger("swap.push")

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


# Напоминания по AGREED — РАЗНЫЕ по ролям (owner 2026-08-03). Авто-закрытия по времени больше
# нет (D-141), поэтому ни одной стороне ничего не «грозит» — говорим то, что правда её касается:
# хозяйке — вещь всё это время не видна другим, получательнице — её баллы висят в холде.
# Порог мягкости отмены здесь не называется — ни числом, ни стадией (см. cancelCopy в мобилке).
_AGREED_REMINDER_RECEIVER: dict[int, str] = {
    24: "Вы договорились про «{title}», но ещё не встретились. Напиши пару слов в чат.",
    60: (
        "Вы так и не встретились. Если планы изменились — лучше отменить сейчас, "
        "это почти ничего не стоит, а баллы вернутся сразу. Сама сделка не закроется."
    ),
}
# Пушим НЕ каждую ступень лестницы (D-129 A6). Ступень 24 не несёт нового смысла против 4, а 48
# против 71: обе говорят «всё ещё жду», и человек, получивший четыре одинаковых уведомления по
# одной сделке, глушит не ступень, а весь продукт. WS-напоминания при этом идут все — они видны
# только внутри приложения и ничего не стоят.
_PUSH_REMINDER_TIMEPOINTS = frozenset({4, 71})
# По AGREED пушим только 60: одного пуша на сделку достаточно, чтобы напомнить про «Отменить».
_PUSH_AGREED_TIMEPOINTS = frozenset({60})

# D-142 (владелец 2026-09-09): после часовой лестницы напоминание уходит РАЗ В СУТКИ и бессрочно —
# пушем в том числе. Решение принято с озвученным риском: сделка, о которой обе стороны забыли,
# будет напоминать о себе на телефон каждый день, пока кто-нибудь не нажмёт «Отменить».
#
# Текст суточной фазы отличается от лестничного и говорит правду: сделка сама не закроется. Обещать
# обратное было бы враньём — авто-отмену сняли решением D-141.
_AGREED_DAILY_RECEIVER = (
    "Сделка по «{title}» всё ещё открыта, и твои баллы в ней заморожены. "
    "Если планы изменились — отмени, они вернутся сразу."
)
_AGREED_DAILY_GIVER = (
    "Сделка по «{title}» всё ещё открыта, и вещь всё это время не видна другим. "
    "Если встретиться не выходит — отмени, это почти ничего не стоит."
)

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
    # ОБЕИМ: инициатора здесь нет — сделку закрыло время, и обе стороны узнают об этом впервые.
    # Это самая тихая и самая обидная ветка из всех: до D-129 человек, чья заявка сгорела ночью,
    # не получал ничего вообще.
    await push_service.notify(
        SessionFactory,
        user_ids=[v.giver_id, v.receiver_id],
        event_type="deal:cancelled",
        entity_id=v.deal_id,
    )
    # Избранщикам пуша нет: «вещь снова свободна» — вовлекающий сигнал, то есть категория
    # «Подборки», которой в релизе 1 не существует.


async def _fanout_completed(v: DealActionView) -> None:
    # #13: per-recipient role + the giver's +N credit (mirrors deals._broadcast) so the T6
    # auto-settle drives the giver's «Вещь дома» ceremony deterministically.
    base = {"type": "deal:completed", "deal_id": v.deal_id, "item_id": v.item_id}
    await manager.send_to_user(v.giver_id, {**base, "role": "giver", "credit": v.credit})
    await manager.send_to_user(v.receiver_id, {**base, "role": "receiver"})
    # ОБЕИМ, в отличие от REST-пути: там закрытие инициировал получатель и смотрит на ответ
    # запроса, здесь — автоматика, и никто ничего не нажимал.
    await push_service.notify(
        SessionFactory,
        user_ids=[v.giver_id, v.receiver_id],
        event_type="deal:completed",
        entity_id=v.deal_id,
    )


async def _defer_guard(key: str, result: push_service.NotifyResult) -> None:
    """Тихие часы заглушили ВСЕХ получателей — укорачиваем одноразовый гард до конца окна.

    Зачем вообще. Гарды напоминаний ставятся в `deal_service.due_*` НА СЕМЬ СУТОК и до отправки:
    иначе одно напоминание уходило бы каждые пять минут. Но пуш, попавший в 22:00–09:00,
    отбрасывается (D-129 п.3) — и гард сгорал вхолостую, то есть напоминание не приходило уже
    никогда. Тихие часы — это «не будить ночью», а не «удалить сообщение».

    Ключ не удаляем, а переставляем на срок до утра: удаление вернуло бы попытку через пять
    минут, и она снова упёрлась бы в тихие часы — сто тридцать бессмысленных проходов за ночь.

    ⚠️ К `deal:request_expiring` это НЕ применяется, и это не забывчивость: предупреждение живёт
    в часовом окне перед сгоранием заявки (`hard_cutoff` в `due_request_expiry_warnings`), к
    девяти утра заявки уже нет, и досылать нечего. Ночные заявки действительно теряют это
    предупреждение — но чинится это только заморозкой самого окна ответа, а она осталась
    открытым вопросом D-129 п.3 за владельцем."""
    if result.sent or not result.quiet_retry_after_sec:
        return
    try:
        await redis.set(key, "1", ex=result.quiet_retry_after_sec)
    except Exception:  # noqa: BLE001 — крон не падает из-за Valkey
        _log.warning("push: failed to defer reminder guard %s", key, exc_info=True)


async def run_deal_timeouts(ctx: dict[Any, Any], *_args: Any, **_kwargs: Any) -> dict[str, int]:
    """Cron entry (ctx is the ARQ worker context; unused here). Returns counts for logging."""
    _ = ctx
    sm = SessionFactory
    t1c = await deal_service.sweep_request_timeouts(sm, hours=_settings.deal_request_timeout_hours)
    for v in t1c:
        await _fanout_cancelled(v)
    # T5 (авто-отмена AGREED через 72 ч) снят по D-141: сделку до «Я отдала» закрывает только
    # «Отменить» одной из сторон.
    t6 = await deal_service.sweep_giver_confirmed_timeouts(
        sm, hours=_settings.deal_giver_confirmed_timeout_hours
    )
    for v in t6:
        await _fanout_completed(v)

    warnings = await deal_service.due_request_expiry_warnings(
        sm, redis, timeout_hours=_settings.deal_request_timeout_hours
    )
    for w in warnings:
        # Только ОТДАЮЩЕЙ и только пушем: у заявки нет своего WS-события, а окно ответа истекает
        # молча. Час — последний момент, когда ответ ещё что-то меняет.
        await push_service.notify(
            sm,
            user_ids=[w.giver_id],
            event_type="deal:request_expiring",
            entity_id=w.deal_id,
        )

    reminders = await deal_service.due_reminders(
        sm, redis, timepoints=_settings.deal_reminder_hours
    )
    for r in reminders:
        text = _REMINDER_TEXT.get(r.timepoint, "").format(title=r.item_title)
        await manager.send_to_user(
            r.receiver_id,
            {"type": "deal:reminder", "deal_id": r.deal_id, "timepoint": r.timepoint, "text": text},
        )
        if r.timepoint in _PUSH_REMINDER_TIMEPOINTS:
            outcome = await push_service.notify(
                sm,
                user_ids=[r.receiver_id],
                event_type="deal:reminder",
                entity_id=r.deal_id,
                dedup=str(r.timepoint),
            )
            await _defer_guard(deal_service.reminder_guard_key(r.deal_id, r.timepoint), outcome)

    agreed_reminders = await deal_service.due_agreed_reminders(
        sm, redis, timepoints=_settings.deal_agreed_reminder_hours
    )
    for a in agreed_reminders:
        daily = a.day is not None
        for uid, table, daily_text in (
            (a.receiver_id, _AGREED_REMINDER_RECEIVER, _AGREED_DAILY_RECEIVER),
            (a.giver_id, _AGREED_REMINDER_GIVER, _AGREED_DAILY_GIVER),
        ):
            text = (
                daily_text.format(title=a.item_title)
                if daily
                else table.get(a.timepoint, "").format(title=a.item_title)
            )
            await manager.send_to_user(
                uid,
                {
                    "type": "deal:reminder",
                    "deal_id": a.deal_id,
                    "timepoint": a.timepoint,
                    "text": text,
                },
            )
        if daily or a.timepoint in _PUSH_AGREED_TIMEPOINTS:
            # `dedup` включает сутки: без этого второй суточный пуш по той же сделке схлопнулся бы
            # с первым, и «раз в сутки» превратилось бы в «один раз за всё время».
            outcome = await push_service.notify(
                sm,
                user_ids=[a.receiver_id, a.giver_id],
                event_type="deal:reminder",
                entity_id=a.deal_id,
                dedup=f"agreed:day{a.day}" if daily else f"agreed:{a.timepoint}",
            )
            guard = (
                deal_service.agreed_daily_guard_key(a.deal_id, a.day)
                if daily and a.day is not None
                else deal_service.agreed_reminder_guard_key(a.deal_id, a.timepoint)
            )
            await _defer_guard(guard, outcome)

    return {
        "request_expiry_warnings": len(warnings),
        "request_timeouts": len(t1c),
        "giver_confirmed_timeouts": len(t6),
        "reminders": len(reminders),
        "agreed_reminders": len(agreed_reminders),
    }
