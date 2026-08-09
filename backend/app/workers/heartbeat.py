"""ARQ cron: отпечаток живого воркера для монитора.

Инцидент 09.08, из-за которого это появилось. Воркеру выставили `BILLING_ENABLED=true`, но не
выдали `BILLING_WEBHOOK_PATH_SECRET`, а прод-гард в `core/config.py` требует его от любого
процесса с включённой кассой. Настройки не проходили валидацию — процесс падал ДО старта, 121
перезапуск за два часа. Всё это время стояли модерация новых вещей, ранжирование ленты,
таймауты сделок и истечение заявок, а `/health/deep` был зелёным: у фонового слоя не было ни
одного чека. Снаружи приложение выглядело живым, вещи просто копились в PENDING.

Почему отдельный крон, а не пометка внутри существующего. Отпечаток обязан ставиться
БЕЗУСЛОВНО и раз в минуту. Все прочие кроны либо ходят раз в 5–30 минут, либо умеют выйти
раньше по своему флагу — то есть в роли пульса каждый из них однажды соврёт, и соврёт молча.

Значение — состояние кассы у воркера, потому что одним ключом закрываются обе беды разом:
пропал ключ = воркера нет, значение `off` при включённой кассе в API = сверка платежей не
работает (та самая, что подбирает платежи с недоехавшим вебхуком).
"""

from __future__ import annotations

import logging
from typing import Any

from app.core.config import get_settings
from app.core.redis import WORKER_BEAT_KEY, WORKER_BEAT_TTL_SEC, redis

_log = logging.getLogger("swap.ops")


async def worker_heartbeat(ctx: dict[Any, Any], *_args: Any, **_kwargs: Any) -> str:
    """Отметиться в Valkey. Возвращает записанное значение — чтобы тест не лез в хранилище."""
    del ctx  # имя параметра фиксировано протоколом arq.WorkerCoroutine
    s = get_settings()
    # Тот же предикат, по которому решает сама сверка (workers/billing_reconcile): монитор
    # должен видеть не голый флаг, а «сверка реально может работать».
    ready = bool(s.billing_enabled and s.yookassa_shop_id and s.yookassa_secret_key)
    value = "on" if ready else "off"
    try:
        await redis.set(WORKER_BEAT_KEY, value, ex=WORKER_BEAT_TTL_SEC)
    except Exception:  # noqa: BLE001 — недоступный Valkey уже краснит свой чек
        _log.warning("worker heartbeat failed")
    return value
