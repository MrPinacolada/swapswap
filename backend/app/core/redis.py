"""Valkey connection (speaks the Redis protocol; redis-py client).

Used for: SMS code TTL + rate-limit, swipe rate-limit (Sprint 3),
ARQ broker (Sprint 2), ephemeral typing (Sprint 5).
"""

from __future__ import annotations

from redis.asyncio import Redis

from app.core.config import get_settings

settings = get_settings()

# decode_responses=True → str in/out (we only store small text/counters here).
redis: Redis = Redis.from_url(settings.redis_url, decode_responses=True)

# ── Отпечаток ARQ-воркера ───────────────────────────────────────────────────────────────────
# Живёт здесь, а не у одного из двух пользователей: пишет воркер (workers/heartbeat.py), читает
# API (services/ops_service.py). Разъехавшиеся строковые литералы в разных слоях сломали бы
# проверку молча — ровно тем же способом, каким молча разъехались env бэкенда и воркера.
#
# Зачем вообще. 09.08 воркер два часа крутился в краш-петле (прод-гард требовал
# BILLING_WEBHOOK_PATH_SECRET, которого ему не выдали) — 121 перезапуск, и всё это время стояли
# модерация, ранжирование ленты и таймауты сделок. Снаружи приложение выглядело живым: у
# фонового слоя не было НИ ОДНОГО чека. Значение — состояние кассы у воркера («on»/«off»), оно
# же ловит расхождение конфигов с API.
WORKER_BEAT_KEY = "ops:worker:billing"
# Крон бьётся раз в минуту; 10 минут = десять пропусков подряд. Достаточно редко, чтобы
# перезапуск при выкатке не будил монитор, и достаточно часто, чтобы мёртвый воркер не простоял
# полдня незамеченным.
WORKER_BEAT_TTL_SEC = 600
