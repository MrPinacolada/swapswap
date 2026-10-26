"""WebSocket connection manager: per-user rooms `user:{id}`, with a Valkey pub/sub fanout.

Connections live in the memory of ONE process. A worker-originated event (a ready daily look, a
try-on step, an answer of Нить from the ARQ worker) would be delivered into an EMPTY room in the
worker process and never reach the socket, which is held by the web process. So `send_to_user`
PUBLISHES to a Valkey channel; every web process runs `run_fanout()`, receives, and delivers to its
own live sockets. Call sites are unchanged — they still just call `send_to_user`.

No publisher configured (tests use httpx.ASGITransport, which skips lifespan; single-process dev
without Valkey) → `send_to_user` delivers in-process directly, exactly as before. Nothing needs
Valkey to pass. (This is the Sprint-8 fanout the original docstring promised, pulled forward.)
"""

from __future__ import annotations

import contextlib
import json
import logging
from typing import Any

from redis.asyncio import Redis
from starlette.websockets import WebSocket

_FANOUT_CHANNEL = "ws:fanout"
#: Служебное событие шины: закрыть сокеты человека (клиенту не уходит).
_CLOSE = "_close"
_log = logging.getLogger("swap.ws")


class ConnectionManager:
    def __init__(self) -> None:
        self._rooms: dict[int, set[WebSocket]] = {}
        self._publisher: Redis | None = None

    def set_publisher(self, redis: Redis) -> None:
        """Enable cross-process fanout: `send_to_user` publishes to Valkey instead of touching
        only this process's sockets. Set once at process startup — the web lifespan AND the worker
        `on_startup`. The web process additionally runs `run_fanout()` to receive; the worker only
        publishes (it holds no sockets)."""
        self._publisher = redis

    async def connect(self, user_id: int, ws: WebSocket, *, subprotocol: str | None = None) -> None:
        # QS-M9 (B-65): echo the negotiated subprotocol ('bearer') when the token arrived that way,
        # so the handshake completes; None (query-token / tests) accepts exactly as before.
        await ws.accept(subprotocol=subprotocol)
        self._rooms.setdefault(user_id, set()).add(ws)

    def disconnect(self, user_id: int, ws: WebSocket) -> None:
        room = self._rooms.get(user_id)
        if room is not None:
            room.discard(ws)
            if not room:
                self._rooms.pop(user_id, None)

    async def send_to_user(self, user_id: int, message: dict[str, Any]) -> None:
        """Deliver a server→client event. With a publisher configured the message is fanned out
        through Valkey (so it reaches the socket wherever it lives, incl. from the worker);
        otherwise it is delivered to this process's sockets directly (tests / single-process)."""
        if self._publisher is not None:
            # Best effort, как и локальная доставка ниже. Вызывающие шлют событие ПОСЛЕ коммита
            # (заявка, приём, сообщение чата уже записаны), и Valkey, недоступный в эту секунду,
            # превращал бы успешное действие в 500 — клиент повторял бы запрос, а сообщение чата
            # уходило бы дважды (сверка спеки 2026-09-30). Сокет — не единственный канал: клиент
            # перечитывает состояние на фокусе и при реконнекте, ключевые события дублирует пуш.
            try:
                await self._publisher.publish(
                    _FANOUT_CHANNEL, json.dumps({"u": user_id, "m": message})
                )
            except Exception as exc:  # noqa: BLE001 — любой сбой шины не должен ронять запрос
                # Только тип события и тип ошибки: в `message` бывает текст чата.
                _log.warning(
                    "ws fanout publish failed type=%s: %s",
                    message.get("type"),
                    type(exc).__name__,
                )
        else:
            await self._deliver_local(user_id, message)

    async def close_user(self, user_id: int) -> None:
        """Закрыть все сокеты человека во всех процессах: удаление аккаунта (волна 7, 1.5, security
        L2). Токен проверяется только на рукопожатии, поэтому открытый сокет иначе жил бы дальше."""
        await self.send_to_user(user_id, {"type": _CLOSE})

    async def _deliver_local(self, user_id: int, message: dict[str, Any]) -> None:
        """Best-effort fanout to all of a user's live sockets IN THIS PROCESS. Drops dead ones."""
        if message.get("type") == _CLOSE:
            for ws in list(self._rooms.get(user_id, ())):
                with contextlib.suppress(Exception):
                    await ws.close(code=4001)
                self.disconnect(user_id, ws)
            return
        dead: list[WebSocket] = []
        for ws in list(self._rooms.get(user_id, ())):
            try:
                await ws.send_json(message)
            except Exception:  # noqa: BLE001 — a broken socket must not break the others
                dead.append(ws)
        for ws in dead:
            self.disconnect(user_id, ws)

    async def run_fanout(self, redis: Redis) -> None:
        """Web-process loop: subscribe to the fanout channel and hand each published event to the
        matching local socket. Started as a background task in the app lifespan; cancelling it
        (on shutdown) breaks `listen()` and the subscription is cleaned up in the finally."""
        pubsub = redis.pubsub()
        await pubsub.subscribe(_FANOUT_CHANNEL)
        try:
            async for frame in pubsub.listen():
                if frame.get("type") != "message":
                    continue  # skip the subscribe/unsubscribe acks
                try:
                    data = json.loads(frame["data"])
                    user_id, message = int(data["u"]), data["m"]
                except (ValueError, TypeError, KeyError):
                    continue  # ignore malformed frames — never let one kill the loop
                await self._deliver_local(user_id, message)
        finally:
            with contextlib.suppress(Exception):
                await pubsub.aclose()  # type: ignore[no-untyped-call]  # redis-py stub gap


manager = ConnectionManager()
