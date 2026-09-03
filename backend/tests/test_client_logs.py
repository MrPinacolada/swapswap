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


async def test_client_logs_keep_whole_stack(
    api: httpx.AsyncClient,
    sm: async_sessionmaker[AsyncSession],
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Стек доезжает целиком: обрезка по 500 стоила дня разбора 02.09.2026 (виновный кадр был
    девятым). Маркер — В КОНЦЕ сообщения, иначе тест зелёный при любой обрезке."""
    uid = await _user(sm, "+79994450003")
    frames = "\n".join(f"    at frame{i} (index.android.bundle:1:{100000 + i})" for i in range(60))
    msg = f"TypeError: boom\n{frames}\n    at CULPRIT (LegalLink.tsx:17:9)"
    assert 500 < len(msg) <= 4000
    with caplog.at_level(logging.ERROR, logger="swap.client"):
        r = await api.post(
            "/client-logs",
            json={"events": [{"level": "error", "msg": msg}], "platform": "android"},
            headers=_auth(uid),
        )
    assert r.status_code == 204
    assert any("at CULPRIT (LegalLink.tsx:17:9)" in rec.getMessage() for rec in caplog.records)


async def test_client_logs_batch_budget(
    api: httpx.AsyncClient,
    sm: async_sessionmaker[AsyncSession],
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Кап одного события × 20 не должен превращаться в 80k символов лога за POST: батч ограничен
    бюджетом, а отброшенные события считаются вслух."""
    uid = await _user(sm, "+79994450004")
    events = [{"level": "error", "msg": f"{i:04d}" + "x" * 3996} for i in range(20)]
    with caplog.at_level(logging.WARNING, logger="swap.client"):
        r = await api.post(
            "/client-logs", json={"events": events, "platform": "ios"}, headers=_auth(uid)
        )
    assert r.status_code == 204
    logged = [rec.getMessage() for rec in caplog.records]
    assert sum(len(line) for line in logged) < 20_000  # против 80k без бюджета
    assert any("event(s) dropped" in line for line in logged)
    assert any(line.endswith("x" * 100) for line in logged)  # первое событие — целиком


async def test_client_logs_meta_cannot_forge_log_lines(
    api: httpx.AsyncClient,
    sm: async_sessionmaker[AsyncSession],
    caplog: pytest.LogCaptureFixture,
) -> None:
    """`app_version`/`platform` — данные из запроса. С переносом строки внутри они дорисовывали
    бы в лог поддельные строки (лог читают глазами и отдают наружу через /admin/logs/dump)."""
    uid = await _user(sm, "+79994450005")
    with caplog.at_level(logging.INFO, logger="swap.client"):
        r = await api.post(
            "/client-logs",
            json={
                "events": [{"level": "info", "msg": "ok"}],
                "app_version": "0.1.1\nCRITICAL fake",
                "platform": "and roid",
            },
            headers=_auth(uid),
        )
    assert r.status_code == 204
    line = " ".join(rec.getMessage() for rec in caplog.records)
    assert "\n" not in line and "CRITICAL fake" not in line
    assert "v=0.1.1_" in line


async def test_client_logs_accept_versioned_client(
    api: httpx.AsyncClient,
    sm: async_sessionmaker[AsyncSession],
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Ровно то, что шлёт `mobile/src/lib/clientLog.ts`: runtimeVersion + префикс updateId."""
    uid = await _user(sm, "+79994450006")
    with caplog.at_level(logging.ERROR, logger="swap.client"):
        r = await api.post(
            "/client-logs",
            json={
                "events": [{"level": "error", "msg": "FATAL boom"}],
                "app_version": "0.1.1+a1b2c3d4",
                "platform": "ios",
            },
            headers=_auth(uid),
        )
    assert r.status_code == 204
    assert any("v=0.1.1+a1b2c3d4 ios" in rec.getMessage() for rec in caplog.records)
