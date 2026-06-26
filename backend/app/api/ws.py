"""WebSocket `/ws`: JWT-authenticated per-user room. Sprint 3 pushes `interest:created`.

Auth happens at handshake: the client passes its access token as `?token=...`. An invalid
or missing token closes with 4001 (distinct from protocol-level 1008). Inbound frames are
ignored for now (typing/chat arrive in Sprint 5).
"""

from __future__ import annotations

import jwt
from fastapi import APIRouter, Query, WebSocket, WebSocketDisconnect

from app.core.security import decode_token
from app.ws.manager import manager

router = APIRouter()


@router.websocket("/ws")
async def ws_endpoint(websocket: WebSocket, token: str | None = Query(default=None)) -> None:
    if not token:
        await websocket.close(code=4001)
        return
    try:
        user_id = decode_token(token, "access")
    except jwt.InvalidTokenError:
        await websocket.close(code=4001)
        return

    await manager.connect(user_id, websocket)
    try:
        while True:
            await websocket.receive_text()  # ignore inbound; keeps the socket open
    except WebSocketDisconnect:
        manager.disconnect(user_id, websocket)
