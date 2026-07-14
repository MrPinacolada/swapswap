"""Bug #1: канал мобильных логов — auth-only, rate-limited, пишет в серверный логгер."""

from __future__ import annotations

import logging

import httpx
import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.security import create_access_token
from app.models.user import User


def _auth(user_id: int) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_access_token(user_id)}"}


async def _user(sm: async_sessionmaker[AsyncSession], phone: str) -> int:
    async with sm() as s, s.begin():
        u = User(phone=phone)
        s.add(u)
        await s.flush()
        return u.id


async def test_client_logs_land_in_server_logger(
    api: httpx.AsyncClient,
    sm: async_sessionmaker[AsyncSession],
    caplog: pytest.LogCaptureFixture,
) -> None:
    uid = await _user(sm, "+79994450001")
    with caplog.at_level(logging.ERROR, logger="swap.client"):
        r = await api.post(
            "/client-logs",
            json={
                "events": [{"level": "error", "msg": "FATAL TypeError: boom\nstack..."}],
                "platform": "android",
            },
            headers=_auth(uid),
        )
    assert r.status_code == 204
    assert any("FATAL TypeError: boom" in rec.getMessage() for rec in caplog.records)
    # перенос строки схлопнут (одна строка на событие — грепается в Coolify)
    joined = " ".join(rec.getMessage() for rec in caplog.records)
    assert "⏎" in joined and f"user={uid}" in joined


async def test_client_logs_require_auth(api: httpx.AsyncClient) -> None:
    r = await api.post("/client-logs", json={"events": [{"level": "info", "msg": "x"}]})
    assert r.status_code == 401


async def test_client_logs_validate_shape(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    uid = await _user(sm, "+79994450002")
    r = await api.post(
        "/client-logs",
        json={"events": [{"level": "nuke", "msg": "x"}]},  # level вне enum
        headers=_auth(uid),
    )
    assert r.status_code == 422
    too_many = [{"level": "info", "msg": "x"}] * 21  # > _MAX_EVENTS
    r2 = await api.post("/client-logs", json={"events": too_many}, headers=_auth(uid))
    assert r2.status_code == 422
