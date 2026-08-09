"""D-60: клиентский канал аналитики + admin-раздел + новые серверные события.

Батч: структурная невалидность = 422 на запрос; бизнес-невалидность одного события = тихий дроп
+ 204; dedup по client_event_id; session_id считает сервер; PD-ключ в props → дроп, не 500.
Admin: moderator-only, lower()-нормализация регистровой коллизии, воронки/summary/liquidity.
"""

from __future__ import annotations

import hashlib

import httpx
import pytest
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.security import create_access_token
from app.models.analytics_event import AnalyticsEvent
from app.models.user import User
from app.services import analytics
from app.workers.retention import purge_session_analytics


async def _user(sm: async_sessionmaker, phone: str, *, moderator: bool = False) -> int:
    async with sm() as s, s.begin():
        u = User(phone=phone, district="Хамовники", is_moderator=moderator)
        s.add(u)
        await s.flush()
        return u.id


def _auth(user_id: int) -> tuple[dict[str, str], str]:
    token = create_access_token(user_id)
    return {"Authorization": f"Bearer {token}"}, token


async def _rows(sm: async_sessionmaker, event_type: str) -> list[AnalyticsEvent]:
    async with sm() as s:
        return list(
            (
                await s.scalars(
                    select(AnalyticsEvent).where(AnalyticsEvent.event_type == event_type)
                )
            ).all()
        )


async def test_batch_accepts_and_stamps_session_and_launch(
    api: httpx.AsyncClient, sm: async_sessionmaker
) -> None:
    uid = await _user(sm, "+79996001001")
    headers, token = _auth(uid)
    r = await api.post(
        "/analytics/batch",
        json={
            "launch_id": "launch-0001-aaaa",
            "platform": "android",
            "events": [
                {
                    "type": "client:session_end",
                    "client_event_id": "evt-0001-aaaa",
                    "props": {"swipes_take": 3, "swipes_skip": 7, "duration_sec": 61},
                },
                {"type": "client:feed_opened", "client_event_id": "evt-0002-aaaa"},
            ],
        },
        headers=headers,
    )
    assert r.status_code == 204, r.text
    rows = await _rows(sm, "client:session_end")
    assert len(rows) == 1
    row = rows[0]
    # session_id считает СЕРВЕР из bearer (закрытие carry-over S9+); launch_id домержен в props.
    assert row.session_id == hashlib.sha256(token.encode()).hexdigest()[:16]
    assert row.props is not None
    assert row.props["launch_id"] == "launch-0001-aaaa"
    assert row.props["swipes_take"] == 3 and row.props["platform"] == "android"
    assert len(await _rows(sm, "client:feed_opened")) == 1


async def test_batch_dedups_and_drops_business_invalid(
    api: httpx.AsyncClient, sm: async_sessionmaker
) -> None:
    uid = await _user(sm, "+79996001002")
    headers, _token = _auth(uid)
    body = {
        "launch_id": "launch-0002-bbbb",
        "events": [
            {"type": "client:deck_exhausted", "client_event_id": "evt-dedup-0001"},
            # не в allowlist → тихий дроп, батч всё равно 204
            {"type": "client:totally_unknown", "client_event_id": "evt-unknown-01"},
            # screen вне enum → дроп
            {
                "type": "client:screen_view",
                "client_event_id": "evt-screen-0001",
                "props": {"screen": "SuperSecretScreen"},
            },
            # незнакомая версия схемы → дроп (BA-gate: старые/новые APK не роняют батч)
            {
                "type": "client:undo",
                "client_event_id": "evt-schema-0001",
                "props": {"schema_v": 99},
            },
            # ПД-подобный ключ в props → дроп события, не 500
            {
                "type": "client:tap",
                "client_event_id": "evt-pd-000001",
                "props": {"target": "upload_start", "photo_url": "s3://oops"},
            },
        ],
    }
    assert (await api.post("/analytics/batch", json=body, headers=headers)).status_code == 204
    # Ретрай того же батча (сеть моргнула) → dedup по client_event_id, второй строки нет.
    assert (await api.post("/analytics/batch", json=body, headers=headers)).status_code == 204
    assert len(await _rows(sm, "client:deck_exhausted")) == 1
    for t in ("client:totally_unknown", "client:screen_view", "client:undo", "client:tap"):
        assert await _rows(sm, t) == []


async def test_kids_layer_and_consent_gate_are_accepted(
    api: httpx.AsyncClient, sm: async_sessionmaker
) -> None:
    """Разъезд списков — не гипотеза, а факт из логов прода 02–09.08: шесть открытий слоя Kids
    и заход на экран согласий выброшены с `unknown_*`. Мобилка шлёт их сама, значит принимать
    обязан бэк — иначе метрики по свежей фиче нет вообще, а её отсутствие читается как «фичей
    не пользуются»."""
    uid = await _user(sm, "+79996001007")
    headers, _token = _auth(uid)
    body = {
        "launch_id": "launch-0007-gggg",
        "events": [
            {
                "type": "client:tap",
                "client_event_id": "evt-kids-000001",
                "props": {"target": "kids_layer_open"},
            },
            {
                "type": "client:screen_view",
                "client_event_id": "evt-consent-0001",
                "props": {"screen": "ConsentGate"},
            },
        ],
    }
    assert (await api.post("/analytics/batch", json=body, headers=headers)).status_code == 204
    assert len(await _rows(sm, "client:tap")) == 1
    assert len(await _rows(sm, "client:screen_view")) == 1


async def test_batch_structural_invalid_is_422(
    api: httpx.AsyncClient, sm: async_sessionmaker
) -> None:
    uid = await _user(sm, "+79996001003")
    headers, _token = _auth(uid)
    r = await api.post(
        "/analytics/batch",
        json={
            "launch_id": "launch-0003-cccc",
            "events": [{"type": "deal_completed", "client_event_id": "evt-forge-0001"}],
        },
        headers=headers,
    )
    assert r.status_code == 422  # подделка серверного события не проходит структурный уровень


async def test_admin_analytics_moderator_only_and_normalizes_case(
    api: httpx.AsyncClient, sm: async_sessionmaker
) -> None:
    uid = await _user(sm, "+79996001004")
    mod = await _user(sm, "+79996001005", moderator=True)
    async with sm() as s, s.begin():
        analytics.emit(s, "item_moderated:NEEDS_REVIEW", item_id=11)  # легаси-регистр в БД
        analytics.emit(s, "item_moderated:needs_review", item_id=12)
        analytics.emit(s, "item_uploaded", item_id=11)

    headers, _t = _auth(uid)
    assert (await api.get("/admin/analytics/summary", headers=headers)).status_code == 403

    mh, _t = _auth(mod)
    summary = (await api.get("/admin/analytics/summary", headers=mh)).json()
    assert summary["tz"] == "Europe/Moscow" and "dau_today" in summary

    funnels = (await api.get("/admin/analytics/funnels", headers=mh)).json()
    needs = next(s for s in funnels["items"] if s["key"] == "needs_review")
    assert needs["count"] == 2  # оба регистра слились после lower()

    ts = (await api.get("/admin/analytics/timeseries?days=7", headers=mh)).json()
    assert {r["event_type"] for r in ts} >= {"item_moderated:needs_review", "item_uploaded"}

    events = (await api.get("/admin/analytics/events?event_type=ITEM_UPLOADED", headers=mh)).json()
    assert len(events) == 1 and events[0]["item_id"] == 11

    assert (await api.get("/admin/analytics/liquidity", headers=mh)).status_code == 200


async def test_sms_sent_and_feed_loaded_emitted(
    api: httpx.AsyncClient, sm: async_sessionmaker, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Тест про аналитику, не про доставку кода: провайдер и Valkey-квоты тут только мешают.
    # Патчим КЛАСС, а не экземпляр: SmsService строится на каждый запрос (см. auth._sms_service).
    from app.api import auth as auth_api

    async def _fake_request_code(_self: object, phone: str) -> tuple[str, int]:
        return "123456", 60

    monkeypatch.setattr(auth_api.SmsService, "request_code", _fake_request_code)
    assert (await api.post("/auth/request-code", json={"phone": "+79996001006"})).status_code == 200
    assert len(await _rows(sm, "sms_sent")) == 1

    uid = await _user(sm, "+79996001007")
    headers, token = _auth(uid)
    assert (await api.get("/items/feed", headers=headers)).status_code == 200
    rows = await _rows(sm, "feed_loaded")
    assert len(rows) == 1
    assert rows[0].session_id == hashlib.sha256(token.encode()).hexdigest()[:16]
    assert rows[0].props is not None and rows[0].props["feed_mode"] == "all"
    # Пагинация (cursor) НЕ считается новым открытием ленты.
    assert (await api.get("/items/feed?cursor=999999", headers=headers)).status_code == 200
    assert len(await _rows(sm, "feed_loaded")) == 1


async def test_retention_purges_only_session_rows(sm: async_sessionmaker[AsyncSession]) -> None:
    async with sm() as s, s.begin():
        analytics.emit(s, "client:session_end", session_id="abcd1234abcd1234", props={"x": 1})
        analytics.emit(s, "item_uploaded", item_id=1)
    async with sm() as s, s.begin():
        await s.execute(
            text("UPDATE analytics_events SET created_at = now() - interval '400 days'")
        )
    purged = await purge_session_analytics(sm, days=365)
    assert purged == 1
    async with sm() as s:
        left = list((await s.scalars(select(AnalyticsEvent.event_type))).all())
    assert left == ["item_uploaded"]  # агрегатная строка живёт (D-34), псевдонимная — упокоена
