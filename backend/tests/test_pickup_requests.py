"""D-78 «Заберём и выложим сами»: публичная форма заявки на вывоз (без авторизации) +
разбор в CRM + ретеншн. Плюс D-77 — контракт SmartCaptcha, включая три пути мимо проверки.

Единственный неаутентифицированный POST в проекте, поэтому проверяется не только happy-path,
но и то, что отказ ничего не рассказывает наружу: honeypot, timing и дедуп отдают такой же
201 с таким же телом, как настоящее создание.
"""

from __future__ import annotations

import json
import logging
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import get_settings
from app.core.errors import AppError
from app.core.security import create_access_token
from app.models.enums import PickupItemsEstimate, PickupRequestStatus
from app.models.pickup_request import PickupRequest
from app.models.user import User
from app.services import pickup_service
from app.services.captcha_service import CaptchaService
from app.workers.retention import purge_pickup_requests

BODY: dict[str, Any] = {
    "contact_name": "Мария",
    "phone": "+79001112233",
    "city": "Казань",
    "district": "Вахитовский",
    "items_estimate": "UP_TO_5",
    "comment": "Вещей много, лучше на машине",
    "form_open_ms": 25_000,
}


def _body(**over: Any) -> dict[str, Any]:
    return {**BODY, **over}


async def _count(sm: async_sessionmaker[AsyncSession]) -> int:
    async with sm() as s:
        return (await s.scalar(select(func.count()).select_from(PickupRequest))) or 0


async def _rows(sm: async_sessionmaker[AsyncSession]) -> list[PickupRequest]:
    async with sm() as s:
        return list((await s.scalars(select(PickupRequest).order_by(PickupRequest.id))).all())


@pytest.fixture(autouse=True)
def roomy_quotas(monkeypatch: pytest.MonkeyPatch) -> None:
    """Прод-квота 1/5мин отбила бы второй сабмит в любом сценарии с двумя заявками. Ослабляем
    по умолчанию; тесты про 429 сами закручивают нужный бюджет обратно. Мутация — setattr на
    singleton get_settings() (никаких cache_clear: затрёт чужие override)."""
    s = get_settings()
    monkeypatch.setattr(s, "pickup_ip_burst_per_window", 50)
    monkeypatch.setattr(s, "pickup_ip_per_day", 50)
    monkeypatch.setattr(s, "pickup_global_per_day", 500)
    monkeypatch.setattr(s, "pickup_ip_per_hour_no_captcha", 50)


@pytest.fixture
def captcha_on(monkeypatch: pytest.MonkeyPatch) -> None:
    s = get_settings()
    monkeypatch.setattr(s, "captcha_enabled", True)
    monkeypatch.setattr(s, "smartcaptcha_server_key", "srv-key-123")


@pytest.fixture
def yandex(api: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    """Подменяет httpx.AsyncClient на MockTransport (паттерн test_sigma_sms). Зависит от `api`,
    чтобы тестовый клиент успел собраться на настоящем классе до подмены."""
    state: dict[str, Any] = {"status": "ok", "calls": 0, "raises": None, "http_code": 200}

    def handler(request: httpx.Request) -> httpx.Response:
        state["calls"] += 1
        state["last_url"] = str(request.url)
        if state["raises"] is not None:
            raise state["raises"]
        if state["http_code"] != 200:
            return httpx.Response(state["http_code"], text="boom")
        return httpx.Response(200, json={"status": state["status"]})

    transport = httpx.MockTransport(handler)
    orig = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kw: orig(transport=transport, **kw))
    return state


# ---- создание -------------------------------------------------------------------------------


async def test_create_happy_path(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    r = await api.post("/pickup-requests", json=_body())
    assert r.status_code == 201, r.text
    assert set(r.json()) == {"ok", "ticket"}
    assert r.json()["ok"] is True and len(r.json()["ticket"]) == 8
    rows = await _rows(sm)
    assert len(rows) == 1
    row = rows[0]
    assert row.public_ref == r.json()["ticket"]
    assert row.contact_name == "Мария" and row.city == "Казань"
    assert row.district == "Вахитовский"
    assert row.items_estimate is PickupItemsEstimate.UP_TO_5
    assert row.status is PickupRequestStatus.NEW
    assert row.captcha_unavailable is False
    assert row.resolved_at is None and row.contacted_at is None


async def test_create_needs_no_auth_and_normalizes_phone(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    # Ни одного заголовка Authorization — форма публичная by design.
    r = await api.post("/pickup-requests", json=_body(phone="8 900 111-22-33"))
    assert r.status_code == 201, r.text
    assert (await _rows(sm))[0].phone == "+79001112233"


async def test_optional_fields_blank_become_null(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    r = await api.post("/pickup-requests", json=_body(district="   ", comment=""))
    assert r.status_code == 201, r.text
    row = (await _rows(sm))[0]
    assert row.district is None and row.comment is None


@pytest.mark.parametrize(
    "bad",
    [
        {"contact_name": "   "},
        {"city": "  "},
        {"phone": "не телефон"},
        {"phone": "123"},
        {"comment": "x" * 501},
        {"contact_name": "и" * 81},
        {"items_estimate": "A_LOT"},
    ],
)
async def test_invalid_body_422_and_costs_no_quota(
    api: httpx.AsyncClient,
    sm: async_sessionmaker[AsyncSession],
    monkeypatch: pytest.MonkeyPatch,
    bad: dict[str, Any],
) -> None:
    """Валидация идёт ДО квоты: бюджет в один сабмит переживает кривое тело."""
    monkeypatch.setattr(get_settings(), "pickup_ip_burst_per_window", 1)
    assert (await api.post("/pickup-requests", json=_body(**bad))).status_code == 422
    assert (await api.post("/pickup-requests", json=_body())).status_code == 201
    assert await _count(sm) == 1


# ---- тихие дропы ----------------------------------------------------------------------------


async def test_honeypot_silently_dropped(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    r = await api.post("/pickup-requests", json=_body(hp_website="https://spam.example"))
    assert r.status_code == 201, r.text
    assert set(r.json()) == {"ok", "ticket"} and len(r.json()["ticket"]) == 8
    assert await _count(sm) == 0  # ответ неотличим от успеха, но строки нет


async def test_too_fast_submit_silently_dropped(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    r = await api.post("/pickup-requests", json=_body(form_open_ms=900))
    assert r.status_code == 201, r.text
    assert await _count(sm) == 0


async def test_missing_form_open_ms_is_not_a_drop(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    """Поле необязательное: старый кэш лендинга не должен молча терять живые заявки."""
    body = _body()
    del body["form_open_ms"]
    assert (await api.post("/pickup-requests", json=body)).status_code == 201
    assert await _count(sm) == 1


# ---- дедуп ----------------------------------------------------------------------------------


async def test_dedup_same_phone_returns_first_ticket(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    first = await api.post("/pickup-requests", json=_body())
    second = await api.post("/pickup-requests", json=_body(contact_name="Маша"))
    assert first.status_code == 201 and second.status_code == 201
    assert second.json()["ticket"] == first.json()["ticket"]
    assert await _count(sm) == 1


async def test_dedup_window_expires(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    """Старше окна — это уже новая заявка, а не ретрай (окно в БД, переживает рестарт кэша)."""
    assert (await api.post("/pickup-requests", json=_body())).status_code == 201
    async with sm() as s, s.begin():
        row = (await s.scalars(select(PickupRequest))).one()
        row.created_at = datetime.now(UTC) - timedelta(hours=48)
    r = await api.post("/pickup-requests", json=_body())
    assert r.status_code == 201
    assert await _count(sm) == 2


# ---- квоты ----------------------------------------------------------------------------------


async def test_ip_burst_quota_429(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "pickup_ip_burst_per_window", 1)
    assert (await api.post("/pickup-requests", json=_body())).status_code == 201
    r = await api.post("/pickup-requests", json=_body(phone="+79002223344"))
    assert r.status_code == 429
    assert r.json()["error"] == "rate_limit_exceeded"
    assert await _count(sm) == 1


async def test_global_daily_cap_429(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "pickup_global_per_day", 1)
    assert (await api.post("/pickup-requests", json=_body())).status_code == 201
    r = await api.post("/pickup-requests", json=_body(phone="+79002223344"))
    assert r.status_code == 429
    assert await _count(sm) == 1


# ---- капча (D-77) ---------------------------------------------------------------------------


async def test_captcha_disabled_never_calls_yandex(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession], yandex: dict[str, Any]
) -> None:
    r = await api.post("/pickup-requests", json=_body(captcha_token="tok"))
    assert r.status_code == 201, r.text
    assert yandex["calls"] == 0  # выключено → проверка не применяется вовсе
    assert await _count(sm) == 1


async def test_captcha_enabled_without_server_key_skips(
    api: httpx.AsyncClient,
    sm: async_sessionmaker[AsyncSession],
    yandex: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Безопасный мерж: флаг подняли, ключ ещё не завели — форма продолжает работать."""
    monkeypatch.setattr(get_settings(), "captcha_enabled", True)
    monkeypatch.setattr(get_settings(), "smartcaptcha_server_key", "")
    r = await api.post("/pickup-requests", json=_body(captcha_token="tok"))
    assert r.status_code == 201, r.text
    assert yandex["calls"] == 0
    assert await _count(sm) == 1


async def test_captcha_ok_passes_and_sends_token(
    api: httpx.AsyncClient,
    sm: async_sessionmaker[AsyncSession],
    captcha_on: None,
    yandex: dict[str, Any],
) -> None:
    r = await api.post("/pickup-requests", json=_body(captcha_token="tok-abc"))
    assert r.status_code == 201, r.text
    assert yandex["calls"] == 1
    assert "token=tok-abc" in yandex["last_url"] and "secret=srv-key-123" in yandex["last_url"]
    assert await _count(sm) == 1


async def test_captcha_failed_status_422(
    api: httpx.AsyncClient,
    sm: async_sessionmaker[AsyncSession],
    captcha_on: None,
    yandex: dict[str, Any],
) -> None:
    yandex["status"] = "failed"
    r = await api.post("/pickup-requests", json=_body(captcha_token="tok"))
    assert r.status_code == 422
    assert r.json()["error"] == "captcha_failed"
    assert await _count(sm) == 0


async def test_captcha_no_token_no_flag_422(
    api: httpx.AsyncClient,
    sm: async_sessionmaker[AsyncSession],
    captcha_on: None,
    yandex: dict[str, Any],
) -> None:
    r = await api.post("/pickup-requests", json=_body())
    assert r.status_code == 422 and r.json()["error"] == "captcha_failed"
    assert yandex["calls"] == 0  # нечего валидировать — до Яндекса не ходим
    assert await _count(sm) == 0


async def test_captcha_unavailable_flag_passes_and_marks_row(
    api: httpx.AsyncClient,
    sm: async_sessionmaker[AsyncSession],
    captcha_on: None,
    yandex: dict[str, Any],
) -> None:
    r = await api.post("/pickup-requests", json=_body(captcha_unavailable=True))
    assert r.status_code == 201, r.text
    row = (await _rows(sm))[0]
    assert row.captcha_unavailable is True  # бейдж модератору: проверка была ослабленной


async def test_captcha_unavailable_path_has_its_own_hard_quota(
    api: httpx.AsyncClient,
    sm: async_sessionmaker[AsyncSession],
    captcha_on: None,
    yandex: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Обход капчи стоит дороже, чем её прохождение: 1 заявка в час на IP."""
    monkeypatch.setattr(get_settings(), "pickup_ip_per_hour_no_captcha", 1)
    assert (
        await api.post("/pickup-requests", json=_body(captcha_unavailable=True))
    ).status_code == 201
    r = await api.post(
        "/pickup-requests", json=_body(phone="+79002223344", captcha_unavailable=True)
    )
    assert r.status_code == 429
    assert await _count(sm) == 1


async def test_captcha_service_outage_fails_open(
    api: httpx.AsyncClient,
    sm: async_sessionmaker[AsyncSession],
    captcha_on: None,
    yandex: dict[str, Any],
    caplog: pytest.LogCaptureFixture,
) -> None:
    yandex["raises"] = httpx.ConnectTimeout("timeout")
    with caplog.at_level(logging.WARNING, logger="swap.captcha"):
        r = await api.post("/pickup-requests", json=_body(captcha_token="tok"))
    assert r.status_code == 201, r.text  # чужая авария не блокирует живых людей
    assert "pickup_captcha_failopen" in caplog.text  # счётчик §4.7 — виден в Loki
    assert await _count(sm) == 1


async def test_captcha_5xx_fails_open(
    api: httpx.AsyncClient,
    sm: async_sessionmaker[AsyncSession],
    captcha_on: None,
    yandex: dict[str, Any],
) -> None:
    yandex["http_code"] = 502
    assert (await api.post("/pickup-requests", json=_body(captcha_token="tok"))).status_code == 201
    assert await _count(sm) == 1


# ---- CRM: очередь ---------------------------------------------------------------------------


async def _seed(
    sm: async_sessionmaker[AsyncSession],
    *,
    phone: str,
    city: str = "Казань",
    status: PickupRequestStatus = PickupRequestStatus.NEW,
    resolved_at: datetime | None = None,
) -> int:
    async with sm() as s, s.begin():
        row = PickupRequest(
            public_ref=pickup_service.generate_public_ref(),
            contact_name="Мария",
            phone=phone,
            city=city,
            items_estimate=PickupItemsEstimate.UP_TO_5,
            status=status,
            resolved_at=resolved_at,
        )
        s.add(row)
        await s.flush()
        return row.id


async def test_list_defaults_to_open_queue(sm: async_sessionmaker[AsyncSession]) -> None:
    await _seed(sm, phone="+79001110001")
    await _seed(sm, phone="+79001110002", status=PickupRequestStatus.CONTACTED)
    await _seed(sm, phone="+79001110003", status=PickupRequestStatus.SCHEDULED)
    await _seed(
        sm,
        phone="+79001110004",
        status=PickupRequestStatus.COMPLETED,
        resolved_at=datetime.now(UTC),
    )
    await _seed(
        sm,
        phone="+79001110005",
        status=PickupRequestStatus.DECLINED,
        resolved_at=datetime.now(UTC),
    )
    rows = await pickup_service.list_requests(sm, status=None, city=None, limit=20, offset=0)
    assert [r.status for r in rows] == [
        PickupRequestStatus.SCHEDULED,
        PickupRequestStatus.CONTACTED,
        PickupRequestStatus.NEW,
    ]  # newest-first, терминальные скрыты


async def test_list_filters_status_and_city(sm: async_sessionmaker[AsyncSession]) -> None:
    await _seed(sm, phone="+79001110001", city="Казань")
    await _seed(sm, phone="+79001110002", city="Москва")
    await _seed(sm, phone="+79001110003", city="Казань", status=PickupRequestStatus.CONTACTED)
    by_city = await pickup_service.list_requests(sm, status=None, city="казань", limit=20, offset=0)
    assert {r.phone for r in by_city} == {"+79001110001", "+79001110003"}
    by_status = await pickup_service.list_requests(
        sm, status=PickupRequestStatus.NEW, city=None, limit=20, offset=0
    )
    assert {r.phone for r in by_status} == {"+79001110001", "+79001110002"}


async def test_list_matches_user_by_phone(sm: async_sessionmaker[AsyncSession]) -> None:
    async with sm() as s, s.begin():
        s.add(User(phone="+79001110001", name="Мария"))
    await _seed(sm, phone="+79001110001")
    await _seed(sm, phone="+79009990009")
    rows = await pickup_service.list_requests(sm, status=None, city=None, limit=20, offset=0)
    matched = {r.phone: r.matched_user_name for r in rows}
    assert matched["+79001110001"] == "Мария"
    assert matched["+79009990009"] is None  # заявку подают и без аккаунта — это норма


# ---- CRM: статусная машина ------------------------------------------------------------------


async def test_status_forward_path(sm: async_sessionmaker[AsyncSession]) -> None:
    rid = await _seed(sm, phone="+79001110001")
    await pickup_service.set_status(sm, request_id=rid, status=PickupRequestStatus.CONTACTED)
    # Дата ОТ ТЕКУЩЕГО ВРЕМЕНИ, а не литерал. Здесь стояло `datetime(2026, 8, 5, 12, 0)`, и
    # 2026-08-05 в 12:00 UTC тест начал падать сам по себе: сервис запрещает назначать визит в
    # прошлом (`visit_date_past`). Мина срабатывает молча и выглядит как поломка соседней правки.
    when = datetime.now(UTC).replace(microsecond=0) + timedelta(days=3)
    await pickup_service.set_status(
        sm, request_id=rid, status=PickupRequestStatus.SCHEDULED, scheduled_for=when
    )
    await pickup_service.set_status(sm, request_id=rid, status=PickupRequestStatus.COMPLETED)
    async with sm() as s:
        row = await s.get(PickupRequest, rid)
    assert row is not None
    assert row.status is PickupRequestStatus.COMPLETED
    assert row.contacted_at is not None and row.scheduled_for == when
    assert row.resolved_at is not None  # якорь ретеншна проставлен


async def test_status_backwards_409(sm: async_sessionmaker[AsyncSession]) -> None:
    rid = await _seed(sm, phone="+79001110001", status=PickupRequestStatus.SCHEDULED)
    with pytest.raises(AppError) as exc:
        await pickup_service.set_status(sm, request_id=rid, status=PickupRequestStatus.CONTACTED)
    assert exc.value.status_code == 409 and exc.value.error == "invalid_transition"


async def test_status_same_value_409(sm: async_sessionmaker[AsyncSession]) -> None:
    rid = await _seed(sm, phone="+79001110001", status=PickupRequestStatus.CONTACTED)
    with pytest.raises(AppError) as exc:
        await pickup_service.set_status(sm, request_id=rid, status=PickupRequestStatus.CONTACTED)
    assert exc.value.status_code == 409


async def test_status_from_terminal_409(sm: async_sessionmaker[AsyncSession]) -> None:
    rid = await _seed(
        sm,
        phone="+79001110001",
        status=PickupRequestStatus.COMPLETED,
        resolved_at=datetime.now(UTC),
    )
    with pytest.raises(AppError) as exc:
        await pickup_service.set_status(sm, request_id=rid, status=PickupRequestStatus.DECLINED)
    assert exc.value.status_code == 409


async def test_decline_from_scheduled(sm: async_sessionmaker[AsyncSession]) -> None:
    rid = await _seed(sm, phone="+79001110001", status=PickupRequestStatus.SCHEDULED)
    await pickup_service.set_status(
        sm,
        request_id=rid,
        status=PickupRequestStatus.DECLINED,
        decline_reason="Не выходит на связь",
    )
    async with sm() as s:
        row = await s.get(PickupRequest, rid)
    assert row is not None
    assert row.status is PickupRequestStatus.DECLINED
    assert row.decline_reason == "Не выходит на связь" and row.resolved_at is not None


async def test_decline_without_reason_422(sm: async_sessionmaker[AsyncSession]) -> None:
    rid = await _seed(sm, phone="+79001110001")
    for reason in (None, "   "):
        with pytest.raises(AppError) as exc:
            await pickup_service.set_status(
                sm, request_id=rid, status=PickupRequestStatus.DECLINED, decline_reason=reason
            )
        assert exc.value.status_code == 422 and exc.value.error == "decline_reason_required"
    async with sm() as s:
        row = await s.get(PickupRequest, rid)
    assert row is not None and row.status is PickupRequestStatus.NEW  # ничего не сдвинулось


async def test_status_not_found_404(sm: async_sessionmaker[AsyncSession]) -> None:
    with pytest.raises(AppError) as exc:
        await pickup_service.set_status(
            sm, request_id=424_242, status=PickupRequestStatus.CONTACTED
        )
    assert exc.value.status_code == 404


# ---- CRM: HTTP-ручки /admin/pickup-requests -------------------------------------------------
#
# Выше сервис проверен напрямую; здесь — ровно то, что добавляет HTTP-слой: гард модератора,
# clamp'ы пагинации, маппинг AppError в коды и форма JSON-ответа (телефон в CRM отдаётся, а
# matched_user живёт ТОЛЬКО здесь — в таблице такой колонки нет).


def _auth(uid: int) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_access_token(uid)}"}


async def _user(
    sm: async_sessionmaker[AsyncSession],
    phone: str,
    *,
    name: str = "Аня",
    moderator: bool = False,
) -> int:
    async with sm() as s, s.begin():
        u = User(phone=phone, name=name, is_moderator=moderator)
        s.add(u)
        await s.flush()
        return u.id


async def test_admin_list_requires_moderator(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    assert (await api.get("/admin/pickup-requests")).status_code == 401
    uid = await _user(sm, "+79002220001")
    # Телефоны заявителей — самые чувствительные данные в проекте: обычный залогиненный юзер
    # не должен видеть очередь вообще.
    assert (await api.get("/admin/pickup-requests", headers=_auth(uid))).status_code == 403


async def test_admin_status_requires_moderator(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    uid = await _user(sm, "+79002220002")
    rid = await _seed(sm, phone="+79001110001")
    r = await api.post(
        f"/admin/pickup-requests/{rid}/status", json={"status": "CONTACTED"}, headers=_auth(uid)
    )
    assert r.status_code == 403
    async with sm() as s:
        row = await s.get(PickupRequest, rid)
    assert row is not None and row.status is PickupRequestStatus.NEW


async def test_admin_list_defaults_to_open_queue(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    mod = await _user(sm, "+79002220003", moderator=True)
    await _seed(sm, phone="+79001110001")
    await _seed(sm, phone="+79001110002", status=PickupRequestStatus.CONTACTED)
    await _seed(
        sm,
        phone="+79001110003",
        status=PickupRequestStatus.COMPLETED,
        resolved_at=datetime.now(UTC),
    )
    r = await api.get("/admin/pickup-requests", headers=_auth(mod))
    assert r.status_code == 200, r.text
    body = r.json()
    assert [row["status"] for row in body] == ["CONTACTED", "NEW"]  # newest-first, без закрытых
    done = await api.get("/admin/pickup-requests?status=COMPLETED", headers=_auth(mod))
    assert [row["status"] for row in done.json()] == ["COMPLETED"]


async def test_admin_list_row_shape(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    mod = await _user(sm, "+79002220004", moderator=True)
    assert (await api.post("/pickup-requests", json=_body())).status_code == 201
    row = (await api.get("/admin/pickup-requests", headers=_auth(mod))).json()[0]
    assert row["contact_name"] == "Мария"
    assert row["phone"] == "+79001112233"  # телефон в CRM есть — по нему перезванивают
    assert row["city"] == "Казань" and row["district"] == "Вахитовский"
    assert row["items_estimate"] == "UP_TO_5"
    assert row["comment"] == "Вещей много, лучше на машине"
    assert row["status"] == "NEW" and row["captcha_unavailable"] is False
    assert len(row["public_ref"]) == 8 and row["matched_user"] is None
    assert row["contacted_at"] is None and row["scheduled_for"] is None
    assert row["resolved_at"] is None and row["decline_reason"] is None


async def test_admin_list_matched_user_by_phone(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    mod = await _user(sm, "+79002220005", moderator=True)
    applicant = await _user(sm, "+79001110001", name="Мария")
    await _seed(sm, phone="+79001110001")
    await _seed(sm, phone="+79009990009")  # заявку подают и без аккаунта — это норма
    by_phone = {row["phone"]: row["matched_user"] for row in
                (await api.get("/admin/pickup-requests", headers=_auth(mod))).json()}
    assert by_phone["+79001110001"] == {"id": applicant, "name": "Мария"}
    assert by_phone["+79009990009"] is None


async def test_admin_list_city_filter_is_case_insensitive(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    mod = await _user(sm, "+79002220006", moderator=True)
    await _seed(sm, phone="+79001110001", city="Казань")
    await _seed(sm, phone="+79001110002", city="Москва")
    r = await api.get("/admin/pickup-requests?city=казань", headers=_auth(mod))
    assert [row["city"] for row in r.json()] == ["Казань"]


async def test_admin_list_pagination_and_limit_clamp(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    mod = await _user(sm, "+79002220007", moderator=True)
    for n in range(1, 4):
        await _seed(sm, phone=f"+7900111000{n}")
    page1 = await api.get("/admin/pickup-requests?limit=1&page=1", headers=_auth(mod))
    page2 = await api.get("/admin/pickup-requests?limit=1&page=2", headers=_auth(mod))
    assert [r["phone"] for r in page1.json()] == ["+79001110003"]
    assert [r["phone"] for r in page2.json()] == ["+79001110002"]
    # limit=0 и limit=999 — не 500 и не пустая выдача: clamp 1..50 (limit=0 → 1).
    assert len((await api.get("/admin/pickup-requests?limit=0", headers=_auth(mod))).json()) == 1
    assert len((await api.get("/admin/pickup-requests?limit=999", headers=_auth(mod))).json()) == 3
    # page=0 не должен уводить offset в минус (Postgres на OFFSET -1 падает).
    assert len((await api.get("/admin/pickup-requests?page=0", headers=_auth(mod))).json()) == 3


async def test_admin_status_forward_path(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    mod = await _user(sm, "+79002220008", moderator=True)
    rid = await _seed(sm, phone="+79001110001")
    url = f"/admin/pickup-requests/{rid}/status"
    assert (
        await api.post(url, json={"status": "CONTACTED"}, headers=_auth(mod))
    ).status_code == 204
    # Не литерал — см. комментарий у test_status_forward_path: визит в прошлом отбивается 422.
    visit_at = datetime.now(UTC).replace(microsecond=0) + timedelta(days=3)
    visit = visit_at.isoformat()
    assert (
        await api.post(
            url, json={"status": "SCHEDULED", "scheduled_for": visit}, headers=_auth(mod)
        )
    ).status_code == 204
    assert (
        await api.post(url, json={"status": "COMPLETED"}, headers=_auth(mod))
    ).status_code == 204
    async with sm() as s:
        row = await s.get(PickupRequest, rid)
    assert row is not None and row.status is PickupRequestStatus.COMPLETED
    assert row.scheduled_for == visit_at
    assert row.contacted_at is not None and row.resolved_at is not None
    # Закрытая заявка уходит из открытой очереди сама, без отдельного фильтра.
    assert (await api.get("/admin/pickup-requests", headers=_auth(mod))).json() == []


async def test_admin_status_non_forward_409(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    mod = await _user(sm, "+79002220009", moderator=True)
    rid = await _seed(sm, phone="+79001110001", status=PickupRequestStatus.SCHEDULED)
    url = f"/admin/pickup-requests/{rid}/status"
    back = await api.post(url, json={"status": "CONTACTED"}, headers=_auth(mod))
    assert back.status_code == 409 and back.json()["error"] == "invalid_transition"
    same = await api.post(url, json={"status": "SCHEDULED"}, headers=_auth(mod))
    assert same.status_code == 409  # повторный тап по кнопке ничего не переоткрывает


async def test_admin_status_from_terminal_409(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    mod = await _user(sm, "+79002220010", moderator=True)
    rid = await _seed(
        sm,
        phone="+79001110001",
        status=PickupRequestStatus.DECLINED,
        resolved_at=datetime.now(UTC),
    )
    r = await api.post(
        f"/admin/pickup-requests/{rid}/status",
        json={"status": "CONTACTED"},
        headers=_auth(mod),
    )
    assert r.status_code == 409


async def test_admin_decline_requires_reason(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    mod = await _user(sm, "+79002220011", moderator=True)
    rid = await _seed(sm, phone="+79001110001", status=PickupRequestStatus.CONTACTED)
    url = f"/admin/pickup-requests/{rid}/status"
    blank = await api.post(url, json={"status": "DECLINED", "decline_reason": "  "},
                           headers=_auth(mod))
    assert blank.status_code == 422 and blank.json()["error"] == "decline_reason_required"
    assert (await api.post(url, json={"status": "DECLINED"}, headers=_auth(mod))).status_code == 422
    ok = await api.post(
        url, json={"status": "DECLINED", "decline_reason": "Вещи не подошли"}, headers=_auth(mod)
    )
    assert ok.status_code == 204
    async with sm() as s:
        row = await s.get(PickupRequest, rid)
    assert row is not None and row.status is PickupRequestStatus.DECLINED
    assert row.decline_reason == "Вещи не подошли" and row.resolved_at is not None


async def test_admin_status_not_found_404(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    mod = await _user(sm, "+79002220012", moderator=True)
    r = await api.post(
        "/admin/pickup-requests/424242/status", json={"status": "CONTACTED"}, headers=_auth(mod)
    )
    assert r.status_code == 404


# ---- ретеншн --------------------------------------------------------------------------------


async def test_purge_only_old_terminal_rows(sm: async_sessionmaker[AsyncSession]) -> None:
    old = datetime.now(UTC) - timedelta(days=91)
    fresh = datetime.now(UTC) - timedelta(days=10)
    stale_done = await _seed(
        sm, phone="+79001110001", status=PickupRequestStatus.COMPLETED, resolved_at=old
    )
    stale_declined = await _seed(
        sm, phone="+79001110002", status=PickupRequestStatus.DECLINED, resolved_at=old
    )
    recent_done = await _seed(
        sm, phone="+79001110003", status=PickupRequestStatus.COMPLETED, resolved_at=fresh
    )
    open_row = await _seed(sm, phone="+79001110004", status=PickupRequestStatus.SCHEDULED)

    purged = await purge_pickup_requests(sm, days=90, max_age_days=180)
    assert purged == 2
    async with sm() as s:
        assert await s.get(PickupRequest, stale_done) is None
        assert await s.get(PickupRequest, stale_declined) is None
        assert await s.get(PickupRequest, recent_done) is not None
        assert await s.get(PickupRequest, open_row) is not None  # живую заявку не трогаем


async def test_purge_backstop_removes_forgotten_open_row(
    sm: async_sessionmaker[AsyncSession],
) -> None:
    """Ревью D-78: у незакрытой заявки нет resolved_at, поэтому без абсолютного потолка она
    жила бы вечно — с чужим именем и телефоном в публичной форме без авторизации."""
    forgotten = await _seed(sm, phone="+79001110005", status=PickupRequestStatus.NEW)
    fresh = await _seed(sm, phone="+79001110006", status=PickupRequestStatus.NEW)
    async with sm() as s, s.begin():
        await s.execute(
            update(PickupRequest)
            .where(PickupRequest.id == forgotten)
            .values(created_at=datetime.now(UTC) - timedelta(days=200))
        )

    purged = await purge_pickup_requests(sm, days=90, max_age_days=180)
    assert purged == 1
    async with sm() as s:
        assert await s.get(PickupRequest, forgotten) is None
        assert await s.get(PickupRequest, fresh) is not None


# ---- Ревью D-78: находки состязательного ревью, закреплённые тестами -------------------------


async def test_repeat_tap_returns_same_ticket_on_prod_quotas(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Повторный тап «Отправить» обязан вернуть ТОТ ЖЕ тикет, а не 429.

    Раньше квота стояла до дедупа, и на прод-дефолтах (бурст 1 запрос / 5 минут) второй тап с
    того же IP ловил «слишком часто» — человек с оборванной сетью не знал, ушла ли заявка.
    Прежний тест этого не ловил: autouse-фикстура поднимает бурст до 50.
    """
    s = get_settings()
    monkeypatch.setattr(s, "pickup_ip_burst_per_window", 1)
    monkeypatch.setattr(s, "pickup_ip_burst_window_sec", 300)

    first = await api.post("/pickup-requests", json=BODY)
    second = await api.post("/pickup-requests", json=BODY)
    assert first.status_code == 201 and second.status_code == 201
    assert first.json()["ticket"] == second.json()["ticket"]
    async with sm() as session:
        assert await session.scalar(select(func.count()).select_from(PickupRequest)) == 1


async def test_resubmit_after_decline_creates_new_row(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    """Отклонённая заявка не должна глушить следующую: человек исправил город и подал заново."""
    first = await api.post("/pickup-requests", json=BODY)
    assert first.status_code == 201
    async with sm() as session:
        row_id = await session.scalar(select(PickupRequest.id))
    assert row_id is not None
    await pickup_service.set_status(
        sm, request_id=row_id, status=PickupRequestStatus.DECLINED, decline_reason="Не наш город"
    )

    second = await api.post("/pickup-requests", json={**BODY, "city": "Москва"})
    assert second.status_code == 201
    assert second.json()["ticket"] != first.json()["ticket"]
    async with sm() as session:
        assert await session.scalar(select(func.count()).select_from(PickupRequest)) == 2


async def test_visit_can_be_rescheduled(sm: async_sessionmaker[AsyncSession]) -> None:
    """Дата визита — данные, а не статус: перенос обязан работать без новой заявки."""
    rid = await _seed(sm, phone="+79001110007", status=PickupRequestStatus.CONTACTED)
    first = datetime.now(UTC) + timedelta(days=1)
    later = datetime.now(UTC) + timedelta(days=3)
    await pickup_service.set_status(
        sm, request_id=rid, status=PickupRequestStatus.SCHEDULED, scheduled_for=first
    )
    await pickup_service.set_status(
        sm, request_id=rid, status=PickupRequestStatus.SCHEDULED, scheduled_for=later
    )
    async with sm() as s:
        row = await s.get(PickupRequest, rid)
        assert row is not None and row.scheduled_for is not None
        assert abs((row.scheduled_for - later).total_seconds()) < 2


async def test_scheduled_requires_future_date(sm: async_sessionmaker[AsyncSession]) -> None:
    rid = await _seed(sm, phone="+79001110008", status=PickupRequestStatus.CONTACTED)
    with pytest.raises(AppError) as no_date:
        await pickup_service.set_status(
            sm, request_id=rid, status=PickupRequestStatus.SCHEDULED
        )
    assert no_date.value.status_code == 422
    with pytest.raises(AppError) as past:
        await pickup_service.set_status(
            sm,
            request_id=rid,
            status=PickupRequestStatus.SCHEDULED,
            scheduled_for=datetime(1999, 1, 1, tzinfo=UTC),
        )
    assert past.value.status_code == 422


async def test_captcha_4xx_fails_closed(monkeypatch: pytest.MonkeyPatch) -> None:
    """4xx от Яндекса — это НАШ неверный ключ, а не его авария. Пропускать по нему любой токен
    опаснее всего: форма выглядит защищённой и принимает мусор."""
    s = get_settings()
    monkeypatch.setattr(s, "captcha_enabled", True)
    monkeypatch.setattr(s, "smartcaptcha_server_key", "wrong-key")

    async def fake_get(self: Any, url: str, **kw: Any) -> httpx.Response:
        return httpx.Response(403, request=httpx.Request("GET", url), json={"message": "forbidden"})

    monkeypatch.setattr(httpx.AsyncClient, "get", fake_get)
    assert await CaptchaService(s).verify("token", "1.2.3.4") is False


async def test_captcha_5xx_still_fails_open(monkeypatch: pytest.MonkeyPatch) -> None:
    """А вот 5xx — их авария: живых людей не блокируем."""
    s = get_settings()
    monkeypatch.setattr(s, "captcha_enabled", True)
    monkeypatch.setattr(s, "smartcaptcha_server_key", "key")

    async def fake_get(self: Any, url: str, **kw: Any) -> httpx.Response:
        return httpx.Response(503, request=httpx.Request("GET", url), text="oops")

    monkeypatch.setattr(httpx.AsyncClient, "get", fake_get)
    assert await CaptchaService(s).verify("token", "1.2.3.4") is True


# ---- сигнал владельцу о новой заявке ---------------------------------------------------------


@pytest.fixture
def tg_ops(api: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch) -> list[dict[str, Any]]:
    """Настроенный служебный чат + перехват Bot API. Зависит от `api`, чтобы тестовый клиент
    успел собраться на настоящем httpx.AsyncClient до подмены (паттерн фикстуры `yandex`)."""
    s = get_settings()
    # Бот включён целиком, как в `test_tg_bot.bot_on`: с 2026-08-10 `ops_notify.send` гейтится на
    # `bot_enabled`, которому нужны username и оба секрета вебхука, а не только токен. Одним
    # токеном тест проходил только там, где остальное подтягивалось из локального `.env`, и
    # падал в CI, где `.env` нет.
    for field, value in (
        ("tg_bot_token", "tok-123"),
        ("tg_bot_username", "swap_test_bot"),
        ("tg_webhook_path_secret", "pathsecret-16chars"),
        ("tg_webhook_header_secret", "headsecret-16chars"),
        ("tg_ops_chat_id", "555"),
    ):
        monkeypatch.setattr(s, field, value)
    sent: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        sent.append(json.loads(request.content))
        return httpx.Response(200, json={"ok": True})

    transport = httpx.MockTransport(handler)
    orig = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kw: orig(transport=transport, **kw))
    return sent


async def test_new_request_pings_owner_without_a_byte_of_pd(
    api: httpx.AsyncClient, tg_ops: list[dict[str, Any]]
) -> None:
    """Владелец узнаёт о заявке, не открывая CRM, — иначе оплаченный лид лежит до тех пор, пока
    о нём не вспомнят. Но Telegram зарубежный, поэтому в сообщении не должно быть ни имени, ни
    телефона, ни района, ни комментария, ни даже города: город — свободный текст из публичной
    формы, и туда физически можно вписать адрес."""
    r = await api.post("/pickup-requests", json=_body())
    assert r.status_code == 201, r.text
    assert len(tg_ops) == 1
    assert tg_ops[0]["chat_id"] == "555"
    text = tg_ops[0]["text"]
    assert r.json()["ticket"] in text
    assert "до 5 вещей" in text  # объём — закрытый enum, пользовательских байтов в нём нет
    for pd in ("Мария", "9001112233", "Вахитовский", "Вещей много", "Казань"):
        assert pd not in text, f"ПД «{pd}» уехали в Telegram"


async def test_silent_drops_and_dedup_stay_silent(
    api: httpx.AsyncClient, tg_ops: list[dict[str, Any]]
) -> None:
    """Honeypot, тайминг и дедуп отдают такой же 201 — но будить владельца им нечем. Иначе бот
    становится усилителем ровно того спама, от которого эти пути и отбиваются."""
    assert (await api.post("/pickup-requests", json=_body(hp_website="x"))).status_code == 201
    assert (await api.post("/pickup-requests", json=_body(form_open_ms=10))).status_code == 201
    assert tg_ops == []

    await api.post("/pickup-requests", json=_body())  # настоящая — один пинг
    await api.post("/pickup-requests", json=_body())  # повторный тап того же номера — тишина
    assert len(tg_ops) == 1


async def test_no_ops_chat_configured_means_no_telegram_call(
    api: httpx.AsyncClient, tg_ops: list[dict[str, Any]], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Пустой TG_OPS_CHAT_ID — не «отправить в никуда», а не ходить в Telegram вовсе."""
    monkeypatch.setattr(get_settings(), "tg_ops_chat_id", "")
    assert (await api.post("/pickup-requests", json=_body())).status_code == 201
    assert tg_ops == []


async def test_dead_telegram_does_not_cost_the_request(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Заявка уже в базе к моменту отправки сигнала. Упавший Telegram не повод отдать человеку
    ошибку и заставить его жать «Отправить» второй раз."""
    s = get_settings()
    monkeypatch.setattr(s, "tg_bot_token", "tok-123")
    monkeypatch.setattr(s, "tg_ops_chat_id", "555")

    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("no route to telegram")

    transport = httpx.MockTransport(handler)
    orig = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kw: orig(transport=transport, **kw))

    r = await api.post("/pickup-requests", json=_body())
    assert r.status_code == 201, r.text
    assert await _count(sm) == 1


# ---- D-84: серверная выгрузка конверсий в Метрику ---------------------------------------------


@pytest.fixture
def metrika_on(monkeypatch: pytest.MonkeyPatch) -> None:
    s = get_settings()
    monkeypatch.setattr(s, "metrika_offline_conversions_enabled", True)
    monkeypatch.setattr(s, "metrika_counter_id", "111239095")
    monkeypatch.setattr(s, "metrika_oauth_token", "tok-secret")
    monkeypatch.setattr(s, "metrika_conversion_target", "pickup_request_server")


async def test_client_id_stored_and_garbage_dropped(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    """ClientID сохраняется; мусор молча превращается в NULL, а НЕ роняет заявку 422.

    Значение приходит от неаутентифицированного клиента и едет в CSV стороннего API — запятая
    или перевод строки дорисовали бы в выгрузку лишнюю колонку. Но заявка важнее аналитики,
    поэтому кривой идентификатор просто отбрасывается."""
    r = await api.post("/pickup-requests", json=_body(ym_client_id="1785949533265"))
    assert r.status_code == 201, r.text
    bad = await api.post(
        "/pickup-requests",
        json=_body(phone="+79002223344", ym_client_id="17859,evil\nrow"),
    )
    assert bad.status_code == 201, bad.text

    rows = await _rows(sm)
    assert rows[0].ym_client_id == "1785949533265"
    assert rows[1].ym_client_id is None
    assert all(r.conversion_uploaded_at is None for r in rows)


async def test_upload_sends_csv_and_stamps_rows(
    api: httpx.AsyncClient,
    sm: async_sessionmaker[AsyncSession],
    monkeypatch: pytest.MonkeyPatch,
    metrika_on: None,
) -> None:
    await api.post("/pickup-requests", json=_body(ym_client_id="111"))
    await api.post("/pickup-requests", json=_body(phone="+79002223355", ym_client_id="222"))
    await api.post("/pickup-requests", json=_body(phone="+79002223366"))  # без ClientID

    seen: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["auth"] = request.headers.get("Authorization")
        seen["body"] = request.content.decode()
        return httpx.Response(200, json={"uploading": {"id": 1}})

    transport = httpx.MockTransport(handler)
    orig = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kw: orig(transport=transport, **kw))

    from app.workers.metrika_conversions import upload_pickup_conversions

    assert await upload_pickup_conversions(sm) == 2

    assert "counter/111239095/offline_conversions/upload" in seen["url"]
    assert "client_id_type=CLIENT_ID" in seen["url"]
    assert seen["auth"] == "OAuth tok-secret"
    body = seen["body"]
    assert "ClientId,Target,DateTime,Price,Currency" in body
    assert "111,pickup_request_server," in body
    assert "222,pickup_request_server," in body

    rows = await _rows(sm)
    stamped = [r for r in rows if r.conversion_uploaded_at is not None]
    assert len(stamped) == 2
    # Заявка без ClientID остаётся неотправленной навсегда — выгружать её нечем.
    assert [r for r in rows if r.ym_client_id is None][0].conversion_uploaded_at is None


async def test_upload_is_idempotent_second_run_sends_nothing(
    api: httpx.AsyncClient,
    sm: async_sessionmaker[AsyncSession],
    monkeypatch: pytest.MonkeyPatch,
    metrika_on: None,
) -> None:
    """Штамп `conversion_uploaded_at` — единственная защита от повторной оплаты конверсии."""
    await api.post("/pickup-requests", json=_body(ym_client_id="333"))
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        return httpx.Response(200, json={})

    transport = httpx.MockTransport(handler)
    orig = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kw: orig(transport=transport, **kw))

    from app.workers.metrika_conversions import upload_pickup_conversions

    assert await upload_pickup_conversions(sm) == 1
    assert await upload_pickup_conversions(sm) == 0
    assert calls["n"] == 1


async def test_upload_failure_leaves_rows_in_queue(
    api: httpx.AsyncClient,
    sm: async_sessionmaker[AsyncSession],
    monkeypatch: pytest.MonkeyPatch,
    metrika_on: None,
) -> None:
    """Сбой Метрики НЕ штампует строку: конверсия уедет следующим прогоном, а не потеряется."""
    await api.post("/pickup-requests", json=_body(ym_client_id="444"))

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, text="oops")

    transport = httpx.MockTransport(handler)
    orig = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kw: orig(transport=transport, **kw))

    from app.workers.metrika_conversions import upload_pickup_conversions

    assert await upload_pickup_conversions(sm) == 0

    def ok(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={})

    monkeypatch.setattr(
        httpx, "AsyncClient", lambda **kw: orig(transport=httpx.MockTransport(ok), **kw)
    )
    assert await upload_pickup_conversions(sm) == 1


async def test_upload_disabled_by_default_never_calls_yandex(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Флаг выключен → в Яндекс не ходим вовсе. Включать только после проверки тарификации."""
    await api.post("/pickup-requests", json=_body(ym_client_id="555"))
    called = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        called["n"] += 1
        return httpx.Response(200, json={})

    transport = httpx.MockTransport(handler)
    orig = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kw: orig(transport=transport, **kw))

    from app.workers.metrika_conversions import upload_pickup_conversions

    assert await upload_pickup_conversions(sm) == 0
    assert called["n"] == 0


async def test_dedup_branch_costs_the_same_daily_budget_no_phone_oracle(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Security review 2026-08-19 (M-9): ветка дедупа была БЕСПЛАТНОЙ, и разница в расходе
    бюджета превращала публичную ручку в оракул по чужим телефонам.

    Атака: отправить заявку на ЧУЖОЙ номер, затем на свой. Если свой прошёл — у чужого открытой
    заявки не было (бюджет не тратился); если упёрся в 429 — была. Плюс в ответ на первый запрос
    приезжал `public_ref` того человека — номер, который оператор называет при обратном звонке.

    Проверяем именно неразличимость: обе ветки списывают одно и то же суточное окно, поэтому
    наблюдаемого различия не остаётся.
    """
    monkeypatch.setattr(get_settings(), "pickup_ip_per_day", 2)

    # 1-я: создание — тратит суточную единицу (1/2).
    assert (await api.post("/pickup-requests", json=_body())).status_code == 201
    # 2-я: тот же номер → ветка дедупа. Раньше была бесплатной, теперь тратит (2/2).
    dup = await api.post("/pickup-requests", json=_body(contact_name="Маша"))
    assert dup.status_code == 201
    # 3-я: бюджет исчерпан ОБЕИМИ ветками одинаково → 429 независимо от того, какой номер.
    assert (await api.post("/pickup-requests", json=_body(phone="+79990000123"))).status_code == 429

    # Дедуп по-прежнему не плодит строк в очереди модератора.
    assert await _count(sm) == 1


async def test_repeat_tap_within_burst_window_still_returns_the_ticket(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Контроль к тесту выше — защита фикса D-78, который и поставил дедуп перед квотами.

    Человек тапнул «Отправить», ответ потерялся в сети, он тапнул ещё раз. Прод-бурст — 1 запрос
    на 5 минут, и если бы ветка дедупа списывала ЕГО, повторный тап получал бы 429 вместо тикета:
    человек не знал бы, ушла заявка или нет. Списываем только суточное окно, бурст не трогаем.
    """
    monkeypatch.setattr(get_settings(), "pickup_ip_burst_per_window", 1)  # как в проде
    monkeypatch.setattr(get_settings(), "pickup_ip_per_day", 10)

    first = await api.post("/pickup-requests", json=_body())
    assert first.status_code == 201
    second = await api.post("/pickup-requests", json=_body())
    assert second.status_code == 201, "повторный тап снова ловит 429 — регресс D-78"
    assert second.json()["ticket"] == first.json()["ticket"]
    assert await _count(sm) == 1
