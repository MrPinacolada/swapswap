"""WebSocket `/ws`: JWT-authenticated per-user room. Sprint 3 pushes `interest:created`.

Auth happens at handshake: the client passes its access token as `?token=...`. An invalid
or missing token closes with 4001 (distinct from protocol-level 1008). Inbound frames are
ignored for now (typing/chat arrive in Sprint 5).
"""

from __future__ import annotations

import time
from datetime import UTC, datetime

import jwt
from fastapi import APIRouter, Depends, Query, WebSocket, WebSocketDisconnect
from redis.asyncio import Redis

from app.api.deps import check_seed_token_state, get_redis
from app.core.db import SessionFactory
from app.core.errors import AppError
from app.core.security import decode_access_claims, decode_access_payload
from app.models.user import User, is_admin_phone
from app.services import presence
from app.ws.manager import manager

#: Пинг присутствия чаще не пишем (см. цикл сокета).
PRESENCE_MIN_GAP_SEC = 10.0

router = APIRouter()


@router.websocket("/ws")
async def ws_endpoint(
    websocket: WebSocket,
    token: str | None = Query(default=None),
    redis: Redis = Depends(get_redis),
) -> None:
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
        payload = decode_access_payload(token)
        user_id, tv = decode_access_claims(token)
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
        # QS-L1 — зеркало `deps.get_current_user`: токен, отозванный бампом `token_version`
        # (выход со всех устройств, отключение учётки), REST отбивает сразу, а сокет раньше
        # открывал до конца TTL — до 30 минут событий сделок и чата (сверка спеки 2026-09-30).
        or (tv is not None and tv != user.token_version)
        or (user.banned_until is not None and user.banned_until > now)
        # D-139, security M-3: оператор CRM (`admin:{login}`) — не пользователь; его токен вне
        # `/admin/*` не работает и здесь (зеркало гарда в `deps.get_current_user`).
        or is_admin_phone(user.phone)
    ):
        await websocket.close(code=4001)
        return
    # D-86: посевной токен из CRM — те же правила жизни, что в REST (вытеснен, пауза, не посев).
    if payload.get("seed") is not None:
        try:
            await check_seed_token_state(redis, user, payload)
        except AppError:
            await websocket.close(code=4001)
            return

    await manager.connect(user_id, websocket, subprotocol=subprotocol)
    marked_at = view_at = mood_at = 0.0
    viewing = mood_viewing = False
    try:
        while True:
            # Входящее не читается, кроме пинга «на переднем плане» (волна 3, `presence`): по нему
            # пуш о готовой примерке не уходит, пока она в приложении. Только короткий литерал —
            # без разбора JSON от клиента. Не чаще раза в 10 с на сокет: клиент шлёт раз в 30 с,
            # а сокет, засыпающий сервер пингами, иначе писал бы в Valkey на каждый (security
            # 21.10, L-3).
            text = await websocket.receive_text()
            if len(text) > 32:
                continue
            # Волна 4 (1.6): экран Нити — свой короткий литерал, тот же потолок частоты.
            # Уход — только после отмеченного входа: иначе поток «leave» писал бы в Valkey на
            # каждый кадр (security L-5, 22.10).
            if presence.STYLIST_LEAVE_MESSAGE in text:
                if viewing:
                    viewing = False
                    await presence.clear_stylist_view(redis, user_id)
            elif presence.STYLIST_VIEW_MESSAGE in text:
                tick = time.monotonic()
                if tick - view_at >= PRESENCE_MIN_GAP_SEC:
                    view_at = tick
                    viewing = True
                    await presence.mark_stylist_view(redis, user_id)
            # Волна 5 (9.1): экран сборки коллажа — те же правила, что у Нити.
            elif presence.MOOD_LEAVE_MESSAGE in text:
                if mood_viewing:
                    mood_viewing = False
                    await presence.clear_mood_view(redis, user_id)
            elif presence.MOOD_VIEW_MESSAGE in text:
                tick = time.monotonic()
                if tick - mood_at >= PRESENCE_MIN_GAP_SEC:
                    mood_at = tick
                    mood_viewing = True
                    await presence.mark_mood_view(redis, user_id)
            elif presence.FG_MESSAGE in text:
                tick = time.monotonic()
                if tick - marked_at >= PRESENCE_MIN_GAP_SEC:
                    marked_at = tick
                    await presence.mark(redis, user_id)
    except WebSocketDisconnect:
        manager.disconnect(user_id, websocket)
        await presence.clear(redis, user_id)
        await presence.clear_stylist_view(redis, user_id)
        await presence.clear_mood_view(redis, user_id)
