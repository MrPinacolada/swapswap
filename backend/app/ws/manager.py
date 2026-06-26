"""In-process WebSocket connection manager: per-user rooms `user:{id}`.

Server → client events (Sprint 3): `interest:created` to a giver. Persisted nothing;
WS is the realtime transport, REST is the source of truth (clients reconcile on connect).

Single-process fanout only — fine for the alpha's single backend container. Multi-worker
scaling moves this to a Valkey pub/sub fanout (Sprint 8); the call sites won't change.
"""

from __future__ import annotations

from typing import Any

from starlette.websockets import WebSocket


class ConnectionManager:
    def __init__(self) -> None:
        self._rooms: dict[int, set[WebSocket]] = {}

    async def connect(self, user_id: int, ws: WebSocket) -> None:
        await ws.accept()
        self._rooms.setdefault(user_id, set()).add(ws)

    def disconnect(self, user_id: int, ws: WebSocket) -> None:
        room = self._rooms.get(user_id)
        if room is not None:
            room.discard(ws)
            if not room:
                self._rooms.pop(user_id, None)

    async def send_to_user(self, user_id: int, message: dict[str, Any]) -> None:
        """Best-effort fanout to all of a user's live sockets. Drops dead ones."""
        dead: list[WebSocket] = []
        for ws in list(self._rooms.get(user_id, ())):
            try:
                await ws.send_json(message)
            except Exception:  # noqa: BLE001 — a broken socket must not break the others
                dead.append(ws)
        for ws in dead:
            self.disconnect(user_id, ws)


manager = ConnectionManager()
