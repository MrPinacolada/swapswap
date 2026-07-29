"""D-74: /health/deep (композитный чек для UptimeRobot) + /admin/logs/dump (Loki-дамп)."""

from __future__ import annotations

import httpx
import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.security import create_access_token
from app.models.user import User
from app.services import ops_service


def _auth(uid: int) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_access_token(uid)}"}


async def _user(
    sm: async_sessionmaker[AsyncSession], phone: str, *, moderator: bool = False
) -> int:
    async with sm() as s, s.begin():
        u = User(phone=phone, name="Оля", is_moderator=moderator)
        s.add(u)
        await s.flush()
        return u.id


@pytest.fixture
def http_probes_ok(monkeypatch: pytest.MonkeyPatch) -> None:
    async def ok(url: str) -> bool:
        return True

    monkeypatch.setattr(ops_service, "_http_ok", ok)


@pytest.mark.asyncio
async def test_health_deep_ok(api: httpx.AsyncClient, http_probes_ok: None) -> None:
    r = await api.get("/health/deep")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["status"] == "ok"
    assert set(body["checks"]) == {"db", "valkey", "landing", "admin"}


@pytest.mark.asyncio
async def test_health_deep_degraded_503(
    api: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def fail(url: str) -> bool:
        return False

    monkeypatch.setattr(ops_service, "_http_ok", fail)
    r = await api.get("/health/deep")
    assert r.status_code == 503
    assert r.json()["checks"]["landing"] == "fail"


@pytest.mark.asyncio
async def test_logs_dump_requires_moderator(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    uid = await _user(sm, "+79995551001")
    r = await api.get("/admin/logs/dump", headers=_auth(uid))
    assert r.status_code == 403
    r2 = await api.get("/admin/logs/dump")
    assert r2.status_code == 401


@pytest.mark.asyncio
async def test_logs_dump_bad_service_400(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    mod = await _user(sm, "+79995551002", moderator=True)
    r = await api.get("/admin/logs/dump", params={"service": "nope!;{}"}, headers=_auth(mod))
    assert r.status_code == 400


@pytest.mark.asyncio
async def test_logs_dump_streams_file(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    mod = await _user(sm, "+79995551003", moderator=True)

    async def ready(s: object) -> None:
        return None

    async def page(s: object, query: str, start_ns: int, end_ns: int) -> list[tuple[int, str, str]]:
        assert query == '{service="backend"}'
        return [
            (1_700_000_000_000_000_000, "backend", "первая строка"),
            (1_700_000_001_000_000_000, "backend", "вторая строка"),
        ]

    monkeypatch.setattr(ops_service, "loki_ready", ready)
    monkeypatch.setattr(ops_service, "_loki_page", page)
    r = await api.get("/admin/logs/dump", params={"service": "backend"}, headers=_auth(mod))
    assert r.status_code == 200, r.text
    assert "attachment; filename=" in r.headers["content-disposition"]
    body = r.text
    assert "первая строка" in body and "вторая строка" in body and "[backend]" in body


@pytest.mark.asyncio
async def test_logs_dump_loki_down_502(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    mod = await _user(sm, "+79995551004", moderator=True)
    # loki_url дефолтный (http://loki:3100) в тестах не резолвится → честный connect-fail → 502
    r = await api.get("/admin/logs/dump", headers=_auth(mod))
    assert r.status_code == 502
    assert r.json()["error"] == "loki_unavailable"
