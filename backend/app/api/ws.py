"""WebSocket `/ws`: JWT-authenticated per-user room. Sprint 3 pushes `interest:created`.

Auth happens at handshake: the client passes its access token as `?token=...`. An invalid
or missing token closes with 4001 (distinct from protocol-level 1008). Inbound frames are
ignored for now (typing/chat arrive in Sprint 5).
"""

from __future__ import annotations

from datetime import UTC, datetime

import jwt
from fastapi import APIRouter, Query, WebSocket, WebSocketDisconnect

from app.core.db import SessionFactory
from app.core.security import decode_token
from app.models.user import User, is_admin_phone
from app.ws.manager import manager

router = APIRouter()


@router.websocket("/ws")
async def ws_endpoint(websocket: WebSocket, token: str | None = Query(default=None)) -> None:
    # QS-M9 (B-65): prefer the token from the Sec-WebSocket-Protocol subprotocol — unlike a ?token=
    # query, it isn't captured by proxy / uvicorn access logs. The client offers ['bearer', <jwt>];
    # we extract the jwt and echo 'bearer' to complete the handshake. Query stays a compat fallback.
    subprotocol: str | None = None
    header = websocket.headers.get("sec-websocket-protocol")
    if header:
        offered = [p.strip() for p in header.split(",") if p.strip()]
        if "bearer" in offered:
            subprotocol = "bearer"
            token = next((p for p in offered if p != "bearer"), token)
    if not token:
        await websocket.close(code=4001)
        return
    try:
        user_id = decode_token(token, "access")
    except jwt.InvalidTokenError:
        await websocket.close(code=4001)
        return

    # QS-L5 (B-65): revalidate the account like REST does — a deleted/temp-banned user with a still
    # valid ≤30-min access token must not hold an open socket. (Rooms are keyed by JWT sub, so this
    # is defense-in-depth, not a room-hijack fix — no deal:{id} join primitive exists.)
    async with SessionFactory() as session:
        user = await session.get(User, user_id)
    now = datetime.now(UTC)
    if (
        user is None
        or user.deleted_at is not None
        or (user.banned_until is not None and user.banned_until > now)
        # D-139, security M-3: оператор CRM (`admin:{login}`) — не пользователь; его токен вне
        # `/admin/*` не работает и здесь (зеркало гарда в `deps.get_current_user`).
        or is_admin_phone(user.phone)
    ):
        await websocket.close(code=4001)
        return

    await manager.connect(user_id, websocket, subprotocol=subprotocol)
    try:
        while True:
            await websocket.receive_text()  # ignore inbound; keeps the socket open
    except WebSocketDisconnect:
        manager.disconnect(user_id, websocket)
