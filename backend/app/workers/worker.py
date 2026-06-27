"""ARQ worker settings. Run with: arq app.workers.worker.WorkerSettings"""

from __future__ import annotations

from typing import Any

from arq import cron
from arq.connections import RedisSettings

from app.core.config import get_settings
from app.services.moderation import make_moderation_provider
from app.services.storage import make_storage
from app.workers.deal_timeout import run_deal_timeouts
from app.workers.moderation import moderate_item

_settings = get_settings()


async def _startup(ctx: dict[str, Any]) -> None:
    # The real provider (D-29) reads photo bytes via storage; built once here. Flip
    # NEURO_PROVIDER=stub + restart to revert to auto-approve (kill-switch).
    ctx["moderation_provider"] = make_moderation_provider(_settings, make_storage(_settings))


class WorkerSettings:
    redis_settings = RedisSettings.from_dsn(_settings.redis_url)
    functions = [moderate_item]
    # Deal timeouts (T1c/T5/T6) + reminders, every 5 minutes (D-20/D-26).
    cron_jobs = [cron(run_deal_timeouts, minute=set(range(0, 60, 5)))]
    on_startup = _startup
