"""ARQ task: run neuromoderation for one item."""

from __future__ import annotations

from typing import Any

from app.core.db import SessionFactory
from app.services.moderation import ModerationProvider
from app.services.moderation_service import process_item_moderation


async def moderate_item(ctx: dict[str, Any], item_id: int) -> None:
    provider: ModerationProvider = ctx["moderation_provider"]
    await process_item_moderation(SessionFactory, item_id, provider)
