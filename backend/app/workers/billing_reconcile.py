"""ARQ cron: добрать платежи, по которым не доехал вебхук ЮKassa (аудит 2.2).

Вебхук был единственной точкой зачисления. Любая из трёх обычных бед — ротация
`BILLING_WEBHOOK_PATH_SECRET` без обновления URL в кабинете, лежащий бэкенд дольше окна
ретраев, недоступный `api.yookassa.ru` — означала «деньги списаны, примерки не начислены»
навсегда и молча, потому что подобрать зависший платёж было некому.

Крон повторяет ровно тот же путь зачисления, что и вебхук (одна функция на двоих), и
идемпотентен по `purchase:{payment_id}` — гонка крона с доехавшим вебхуком безопасна.
"""

from __future__ import annotations

import contextlib
import logging
from typing import Any

from app.core.config import get_settings
from app.core.db import SessionFactory
from app.services import access, access_notify, billing_service, tg_bot_service
from app.ws.manager import manager

_log = logging.getLogger("swap.billing")


async def reconcile_payments(ctx: dict[Any, Any], *_args: Any, **_kwargs: Any) -> int:
    """ARQ cron. ctx не используется (сессии и Valkey берём сами), но имя параметра фиксировано
    протоколом arq.WorkerCoroutine — переименование ломает проверку типов.

    Видно ли монитору, что эта сверка живая, отвечает не она сама, а `workers/heartbeat` — крон,
    который бьётся раз в минуту и НЕ умеет выйти раньше по чужому флагу. Пульс внутри сверки был
    бы честным ровно до первого раза, когда она сама не запустится.
    """
    del ctx
    s = get_settings()
    if not (s.billing_enabled and s.yookassa_shop_id and s.yookassa_secret_key):
        return 0
    sm = SessionFactory
    credited = await billing_service.reconcile_pending_payments(sm, s)
    for item in credited:
        # Волна 6: периоды — свой набор уведомлений; пакеты — кортеж (user_id, credits, key).
        if isinstance(item, access.Granted | access.Refused):
            outcome = billing_service.outcome_of(item)
            if outcome is not None:
                with contextlib.suppress(Exception):
                    await access_notify.dispatch(sm, s, outcome)
            continue
        user_id, credits, product_key = item
        wallet = billing_service.wallet_of(product_key)
        balance = await billing_service.get_balance(sm, s, user_id, wallet)
        # Тот же набор уведомлений, что и на пути вебхука: человек не должен догадываться,
        # что его платёж подобрали сверкой, — он просто видит зачисление.
        #
        # `suppress` — как в цикле возвратов ниже (security review 2026-08-19, tester-gate):
        # зачисление УЖЕ закоммичено к этой строке, отменять его на упавшем уведомлении нечего.
        # Без suppress один сбойный WS/telegram обрывал ЦИКЛ — платёж дозачислялся, а все
        # ОСТАЛЬНЫЕ юзеры этого батча оставались молча неуведомлены (и на повторной сверке платёж
        # уже SUCCEEDED, второй попытки не будет).
        with contextlib.suppress(Exception):
            await manager.send_to_user(
                user_id,
                {
                    "type": "billing:credited",
                    "credits": credits,
                    "balance": balance,
                    "wallet": wallet.value.lower(),
                },
            )
        with contextlib.suppress(Exception):
            await tg_bot_service.notify_credited(sm, s, user_id, credits, balance, wallet)
    if credited:
        _log.warning("billing: сверка дозачислила платежей: %s", len(credited))

    # Возвраты — зеркальный отказ: деньги у пользователя, примерки тоже. Уведомление могло не
    # доехать по тем же причинам, а сверка по PENDING такое не видит (платёж-то SUCCEEDED).
    refunded = await billing_service.reconcile_refunds(sm, s)
    for r in refunded:
        if isinstance(r, access.Revoked):
            with contextlib.suppress(Exception):
                await access_notify.revoked(sm, s, r)
            continue
        with contextlib.suppress(Exception):
            await manager.send_to_user(
                r.user_id,
                {
                    "type": "billing:refunded",
                    "credits": r.credits,
                    "balance": r.balance,
                    "wallet": r.wallet.value.lower(),
                },
            )
    if refunded:
        _log.warning("billing: сверка обработала возвратов: %s", len(refunded))
    return len(credited) + len(refunded)
