"""WS Valkey pub/sub fanout — the bridge that lets a worker-originated event (item:moderated,
deal timeouts) reach the socket held by the web process. Two properties:

  1. No publisher configured (tests / single-process) → send_to_user delivers in-process directly.
     This keeps every OTHER WS test passing under httpx.ASGITransport (which skips lifespan).
  2. With a publisher + a running run_fanout(), a message published by one manager instance (the
     worker) reaches a socket registered on ANOTHER instance (the web process).
"""

from __future__ import annotations

import asyncio
import contextlib
from typing import Any

from redis.asyncio import Redis

from app.core.config import get_settings
from app.ws.manager import ConnectionManager


class _FakeWS:
    """Minimal stand-in for a Starlette WebSocket the manager can hold + push to."""

    def __init__(self) -> None:
        self.sent: list[dict[str, Any]] = []

    async def accept(self, subprotocol: str | None = None) -> None:  # manager.connect calls this
        return None

    async def send_json(self, message: dict[str, Any]) -> None:
        self.sent.append(message)


async def test_no_publisher_delivers_in_process() -> None:
    """The tests-safe fallback: with no publisher set, send_to_user reaches this process's sockets
    directly — so WS delivery works without Valkey (and every ASGITransport WS test stays green)."""
    mgr = ConnectionManager()
    ws = _FakeWS()
    await mgr.connect(42, ws)  # type: ignore[arg-type]
    await mgr.send_to_user(42, {"type": "item:moderated", "item_id": 1, "status": "ACTIVE"})
    assert ws.sent == [{"type": "item:moderated", "item_id": 1, "status": "ACTIVE"}]
    # a user with no socket is a silent no-op, never an error
    await mgr.send_to_user(999, {"type": "x"})


async def test_fanout_delivers_cross_instance() -> None:
    """The real fix: a message PUBLISHED by one manager (the worker has no sockets) is delivered by
    a second manager's run_fanout() to a socket registered there (the web process)."""
    redis = Redis.from_url(get_settings().redis_url, decode_responses=True)

    web = ConnectionManager()  # holds the socket + runs the subscriber
    web.set_publisher(redis)
    worker = ConnectionManager()  # only publishes (as the ARQ worker does)
    worker.set_publisher(redis)

    ws = _FakeWS()
    await web.connect(7, ws)  # type: ignore[arg-type]
    task = asyncio.create_task(web.run_fanout(redis))
    try:
        payload = {"type": "item:moderated", "item_id": 3, "status": "ACTIVE", "price_points": 9}
        # Publish until the subscriber is up and delivers (pub/sub has no backlog → tolerate the
        # subscribe race by retrying; the first frame that lands after subscribe is asserted).
        for _ in range(40):
            await worker.send_to_user(7, payload)
            await asyncio.sleep(0.05)
            if ws.sent:
                break
        assert ws.sent, "fanout never delivered the published event"
        assert ws.sent[0] == payload
        # a different user's socket must not receive it
        other = _FakeWS()
        await web.connect(8, other)  # type: ignore[arg-type]
        await worker.send_to_user(7, payload)
        await asyncio.sleep(0.1)
        assert other.sent == []
    finally:
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task
        await redis.aclose()


class _DeadPublisher:
    async def publish(self, channel: str, data: str) -> int:
        raise ConnectionError("valkey is down")


async def test_publish_failure_does_not_break_the_caller() -> None:
    """Сверка спеки 2026-09-30: публикацию звали ПОСЛЕ коммита (заявка, приём, сообщение чата),
    и недоступный Valkey превращал успешное действие в 500 — клиент повторял запрос, сообщение
    уходило дважды. Сокет — best effort, как и локальная доставка."""
    mgr = ConnectionManager()
    mgr.set_publisher(_DeadPublisher())  # type: ignore[arg-type]
    await mgr.send_to_user(7, {"type": "deal:message", "text": "секрет"})  # не бросает
