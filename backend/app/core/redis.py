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
