"""Гейт 25.09 (A04): потолок чтения ленты Даром `GET /items/feed`, как у `/shop/feed`.

Эффект, а не «не падает»: запрос сверх минутного потолка получает 429 с единой формой ошибки,
а упавший Valkey ленту не роняет (лимитер best-effort)."""

from __future__ import annotations

import time
from collections.abc import AsyncIterator

import httpx
import pytest
import pytest_asyncio
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.api.deps import get_redis
from app.core import ratelimit
from app.core.config import get_settings
from app.core.security import create_access_token
from app.main import app
from app.models.user import User

SM = async_sessionmaker[AsyncSession]


async def _user(sm: SM) -> int:
    async with sm() as s, s.begin():
        u = User(phone="+79990031001", name="Аня", district="Москва", city="Москва")
        s.add(u)
        await s.flush()
        return u.id


def _auth(uid: int) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_access_token(uid)}"}


async def test_feed_over_the_minute_cap_gets_429(
    api: httpx.AsyncClient, sm: SM, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "feed_read_rate_per_min", 3)
    # Часы прибиты к середине будущей минуты: 4 запроса не должны попасть на стык окон
    # (будущей — иначе EXPIREAT погасит ключ на реальном стыке; повторный гейт 25.09, L-5).
    fixed = (time.time() // 60 + 1) * 60 + 30
    monkeypatch.setattr(ratelimit, "_clock", lambda: fixed)
    uid = await _user(sm)
    for _ in range(3):
        ok = await api.get("/items/feed", headers=_auth(uid))
        assert ok.status_code == 200, ok.text
    hit = await api.get("/items/feed", headers=_auth(uid))
    assert hit.status_code == 429, hit.text
    assert hit.json()["error"] == "rate_limit_exceeded"
    # Потолок свой у каждого: другой человек листает спокойно.
    async with sm() as s, s.begin():
        other = User(phone="+79990031002", name="Оля", district="Москва", city="Москва")
        s.add(other)
        await s.flush()
        other_id = other.id
    assert (await api.get("/items/feed", headers=_auth(other_id))).status_code == 200


@pytest_asyncio.fixture
async def dead_valkey(api: httpx.AsyncClient) -> AsyncIterator[None]:
    broken = Redis.from_url(
        "redis://127.0.0.1:1/0", decode_responses=True, socket_connect_timeout=0.2
    )
    app.dependency_overrides[get_redis] = lambda: broken
    yield
    await broken.aclose()


async def test_feed_survives_valkey_down(
    api: httpx.AsyncClient, sm: SM, dead_valkey: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "feed_read_rate_per_min", 1)
    uid = await _user(sm)
    for _ in range(3):
        resp = await api.get("/items/feed", headers=_auth(uid))
        assert resp.status_code == 200, resp.text
