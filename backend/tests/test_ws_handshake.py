"""WS-рукопожатие `/ws`: те же правила жизни токена, что у REST (`deps.get_current_user`).

Сверка спеки 2026-09-30 нашла расхождение: рукопожатие проверяло только тип токена, удаление и
бан. Токен, отозванный бампом `token_version` (выход со всех устройств, отключение учётки), REST
отбивал сразу, а сокет открывал до конца TTL. Токен посевного аккаунта (D-86) после выпила Даром
не годится ни для чего — ни в REST, ни в сокете.

`ws_endpoint` зовётся напрямую с поддельным сокетом: ASGI-транспорт тестов WebSocket не держит,
а проверять здесь нужно ровно решение «пустить или закрыть с 4001».
"""

from __future__ import annotations

import pytest
from fastapi import WebSocketDisconnect
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.api import ws as ws_api
from app.core.config import get_settings
from app.core.security import create_access_token
from app.models.user import User


class _FakeWS:
    def __init__(self, token: str) -> None:
        self.headers = {"sec-websocket-protocol": f"bearer, {token}"}
        self.closed: int | None = None
        self.accepted = False

    async def close(self, code: int) -> None:
        self.closed = code

    async def accept(self, subprotocol: str | None = None) -> None:
        self.accepted = True

    async def receive_text(self) -> str:
        raise WebSocketDisconnect()  # клиент сразу ушёл — нам важно только, пустили ли


@pytest.fixture
async def redis() -> Redis:
    r = Redis.from_url(get_settings().redis_url, decode_responses=True)
    yield r  # type: ignore[misc]
    await r.aclose()


async def _handshake(
    monkeypatch: pytest.MonkeyPatch,
    sm: async_sessionmaker[AsyncSession],
    redis: Redis,
    token: str,
) -> _FakeWS:
    monkeypatch.setattr(ws_api, "SessionFactory", sm)
    fake = _FakeWS(token)
    await ws_api.ws_endpoint(fake, token=None, redis=redis)  # type: ignore[arg-type]
    return fake


async def _user(sm: async_sessionmaker[AsyncSession], phone: str, *, token_version: int = 0) -> int:
    async with sm() as s, s.begin():
        u = User(phone=phone, token_version=token_version)
        s.add(u)
        await s.flush()
        return u.id


async def _handshake(
    monkeypatch: pytest.MonkeyPatch,
    sm: async_sessionmaker[AsyncSession],
    redis: Redis,
    token: str,
) -> _FakeWS:
    monkeypatch.setattr(ws_api, "SessionFactory", sm)
    fake = _FakeWS(token)
    await ws_api.ws_endpoint(fake, token=None, redis=redis)  # type: ignore[arg-type]
    return fake


async def test_current_token_version_is_accepted(
    monkeypatch: pytest.MonkeyPatch, sm: async_sessionmaker[AsyncSession], redis: Redis
) -> None:
    uid = await _user(sm, "+79995553001", token_version=2)
    fake = await _handshake(monkeypatch, sm, redis, create_access_token(uid, token_version=2))
    assert fake.accepted and fake.closed is None


async def test_revoked_token_version_is_refused(
    monkeypatch: pytest.MonkeyPatch, sm: async_sessionmaker[AsyncSession], redis: Redis
) -> None:
    """Бамп `token_version` отзывает токен и в сокете, а не только в REST."""
    uid = await _user(sm, "+79995553002", token_version=3)
    fake = await _handshake(monkeypatch, sm, redis, create_access_token(uid, token_version=2))
    assert fake.closed == 4001 and not fake.accepted


async def test_seed_claim_is_refused(
    monkeypatch: pytest.MonkeyPatch, sm: async_sessionmaker[AsyncSession], redis: Redis
) -> None:
    """Посевной доступ из CRM (D-86) снят вместе с Даром: токен с клеймом `seed`, выданный до
    выкатки и ещё живой по сроку, сокет не открывает."""
    import time

    import jwt

    s = get_settings()
    uid = await _user(sm, "+79995553003")
    now = int(time.time())
    token = jwt.encode(
        {"sub": str(uid), "type": "access", "iat": now, "exp": now + 600, "tv": 0, "seed": 1},
        s.jwt_secret,
        algorithm=s.jwt_algorithm,
    )
    fake = await _handshake(monkeypatch, sm, redis, token)
    assert fake.closed == 4001 and not fake.accepted
