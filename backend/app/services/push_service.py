"""Push fanout (D-10/D-30). Additive to the WS fanout — fires a no-PD push to a user's
registered device tokens, best-effort (a delivery failure never propagates). The provider is
a module singleton (NoopPushProvider by default = kill-switch; tests assert `_provider.sent`)."""

from __future__ import annotations

import logging
from collections.abc import Iterable

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import get_settings
from app.models.device_token import DeviceToken
from app.services.push import PushPayload, make_push_provider

_log = logging.getLogger("swap.push")
_provider = make_push_provider(get_settings())


async def notify(
    sm: async_sessionmaker[AsyncSession],
    *,
    user_ids: Iterable[int],
    event_type: str,
    entity_id: int,
) -> None:
    ids = [uid for uid in dict.fromkeys(user_ids)]  # de-dup, preserve order
    if not ids:
        return
    payload = PushPayload(event_type=event_type, entity_id=entity_id)  # no-PD by schema
    async with sm() as session:
        tokens = (
            await session.scalars(
                select(DeviceToken).where(DeviceToken.user_id.in_(ids))
            )
        ).all()
    for tok in tokens:
        try:
            await _provider.send(token=tok.token, platform=tok.platform, payload=payload)
        except Exception:  # noqa: BLE001 — push is best-effort; never break the request
            _log.warning("push send failed for platform %s", tok.platform)
