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
from app.core.redis import redis
from app.services import billing_service, tg_bot_service
from app.ws.manager import manager

_log = logging.getLogger("swap.billing")

# Отпечаток для монитора (читает ops_service._payments_ok — держать имена в паре). TTL 30 минут
# при кроне раз в 5: шесть пропусков подряд означают, что воркера нет.
_WORKER_BILLING_KEY = "ops:worker:billing"
_WORKER_BILLING_TTL_SEC = 1800


async def _mark_config(enabled: bool) -> None:
    """Сообщить монитору, как касса настроена ЗДЕСЬ, в воркере.

    Конфиг API и воркера задаётся раздельно, и 02–09.08 они разъехались: все десять рестартов
    недели дали `billing=on` в API и `billing=off` в воркере. То есть деньги принимались, а
    сверка зависших платежей — единственное, что спасает при потерянном вебхуке, — не работала.
    Заметить это можно было только вручную сравнив две строки старта в логах.

    Пишем ДО раннего выхода: именно выключенный воркер и надо уметь увидеть.
    """
    with contextlib.suppress(Exception):  # монитор не повод ронять крон
        await redis.set(_WORKER_BILLING_KEY, "on" if enabled else "off", ex=_WORKER_BILLING_TTL_SEC)


async def reconcile_payments(ctx: dict[Any, Any], *_args: Any, **_kwargs: Any) -> int:
    """ARQ cron. ctx не используется (сессии и Valkey берём сами), но имя параметра фиксировано
    протоколом arq.WorkerCoroutine — переименование ломает проверку типов."""
    del ctx
    s = get_settings()
    enabled = bool(s.billing_enabled and s.yookassa_shop_id and s.yookassa_secret_key)
    await _mark_config(enabled)
    if not enabled:
        return 0
    sm = SessionFactory
    credited = await billing_service.reconcile_pending_payments(sm, s)
    for user_id, credits, product_key in credited:
        wallet = billing_service.wallet_of(product_key)
        balance = await billing_service.get_balance(sm, s, user_id, wallet)
        # Тот же набор уведомлений, что и на пути вебхука: человек не должен догадываться,
        # что его платёж подобрали сверкой, — он просто видит зачисление.
        await manager.send_to_user(
            user_id,
            {
                "type": "billing:credited",
                "credits": credits,
                "balance": balance,
                "wallet": wallet.value.lower(),
            },
        )
        await tg_bot_service.notify_credited(sm, s, user_id, credits, balance, wallet)
    if credited:
        _log.warning("billing: сверка дозачислила платежей: %s", len(credited))

    # Возвраты — зеркальный отказ: деньги у пользователя, примерки тоже. Уведомление могло не
    # доехать по тем же причинам, а сверка по PENDING такое не видит (платёж-то SUCCEEDED).
    refunded = await billing_service.reconcile_refunds(sm, s)
    for r in refunded:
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
