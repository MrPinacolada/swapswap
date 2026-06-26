"""Enqueue ARQ jobs from the API side (lazy, cached pool)."""

from __future__ import annotations

from typing import Any

from arq import create_pool
from arq.connections import RedisSettings

from app.core.config import get_settings

_settings = get_settings()
_pool: Any = None


async def enqueue_moderation(item_id: int) -> None:
    global _pool
    if _pool is None:
        _pool = await create_pool(RedisSettings.from_dsn(_settings.redis_url))
    await _pool.enqueue_job("moderate_item", item_id)
