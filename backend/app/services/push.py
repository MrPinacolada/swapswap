"""Push notifications behind a swappable interface (D-10/D-30).

The payload that leaves РФ to RuStore/FCM is `{event_type, entity_id}` ONLY — no PD (the
mobile pulls the human-readable content from the RF backend by entity_id). `PushPayload`'s
fixed schema is the structural no-PD guarantee. `NoopPushProvider` is the dev/test default
and the kill-switch; the real RuStore Universal (+ FCM data-only fallback) provider lands
behind this same interface once the owner provisions credentials. Push is ADDITIVE to the WS
fanout and best-effort (a delivery failure never blocks the DB transaction).
"""

from __future__ import annotations

import logging
from typing import Protocol

from pydantic import BaseModel, ConfigDict

from app.core.config import Settings

_log = logging.getLogger("swap.push")


class PushPayload(BaseModel):
    # extra="forbid" makes the no-PD boundary structural: no name/phone/title/text can be
    # attached even by accident — the model rejects unknown fields at construction.
    model_config = ConfigDict(extra="forbid")

    event_type: str  # e.g. "deal:requested", "deal:accepted", "item:moderated"
    entity_id: int  # deal_id or item_id — opaque to the carrier, no PD


class PushProvider(Protocol):
    async def send(self, *, token: str, platform: str, payload: PushPayload) -> None: ...


class NoopPushProvider:
    """No delivery. Records sends in memory for test assertions. Dev/test default + kill-switch."""

    def __init__(self) -> None:
        self.sent: list[tuple[str, str, PushPayload]] = []

    async def send(self, *, token: str, platform: str, payload: PushPayload) -> None:
        self.sent.append((token, platform, payload))


def make_push_provider(settings: Settings) -> PushProvider:
    # Only the noop provider for now; the RuStore Universal + FCM-data-only provider lands
    # behind this same interface once the owner provisions RuStore/Firebase credentials.
    if settings.push_provider == "rustore":
        _log.warning("push_provider=rustore not yet wired (owner credentials pending) → noop")
    return NoopPushProvider()
