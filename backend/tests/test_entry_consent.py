"""SWAP 2.0, волна 1, шаг 1: вход с двумя галками и версия согласий отдельным полем.

Спека `08-wave1-spec.md` §1.1–§1.3. Галки экрана номера пишутся при успешном verify, той же
транзакцией, что и пользователь, только человеку 2.0 и только когда согласие ему нужно. Хэши
документов считает сервер. Старый клиент без галок идёт прежним путём (гейт после входа).
"""

from __future__ import annotations

import httpx
import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import get_settings
from app.models.user import User
from app.models.user_consent import UserConsent
from app.services import legal_service

SM = async_sessionmaker[AsyncSession]


@pytest.fixture(autouse=True)
def _skip_sms(monkeypatch: pytest.MonkeyPatch) -> None:
    """Тесты про согласие, а не про код: сверку кода обходим, как в `test_reactivation_flow`."""
    import app.api.auth as auth_api

    async def _ok(*_a: object, **_k: object) -> None:
        return None

    monkeypatch.setattr(auth_api.SmsService, "verify_code", _ok)


@pytest.fixture
def accent_on(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_settings(), "new_accent_enabled", True)


def _consent(**over: object) -> dict[str, object]:
    body: dict[str, object] = {
        "version": get_settings().consent_version,
        "pd": True,
        "terms": True,
        "platform": "ios",
    }
    body.update(over)
    return body


async def _verify(api: httpx.AsyncClient, phone: str, consent: object = None) -> httpx.Response:
    payload: dict[str, object] = {"phone": phone, "code": "1234"}
    if consent is not None:
        payload["consent"] = consent
    return await api.post("/auth/verify", json=payload)


async def _rows(sm: SM, phone: str) -> list[UserConsent]:
    async with sm() as s:
        uid = await s.scalar(select(User.id).where(User.phone == phone))
        return list((await s.scalars(select(UserConsent).where(UserConsent.user_id == uid))).all())


async def test_both_boxes_on_2_0_are_stored_at_login(
    api: httpx.AsyncClient, sm: SM, accent_on: None
) -> None:
    r = await _verify(api, "+79990070001", _consent())
    assert r.status_code == 200 and r.json()["consent_required"] is False
    rows = await _rows(sm, "+79990070001")
    assert len(rows) == 1
    row = rows[0]
    # Одна галка ПД — три цели отдельными флагами (отзыв каждой отключает своё).
    assert (row.phone_pd, row.geo_pd, row.trans_border, row.age18, row.tos) == (True,) * 5
    assert row.platform == "ios"
    # Хэши — серверные, клиент их не присылал.
    assert row.doc_hash_pp == legal_service.document_hash("privacy")
    assert row.doc_hash_tos == legal_service.document_hash("tos")
    async with sm() as s:
        u = await s.scalar(select(User).where(User.phone == "+79990070001"))
        assert u is not None and u.trans_border_consent and u.geo_consent
        assert u.consent_version == get_settings().consent_version


async def test_second_login_does_not_add_a_row(
    api: httpx.AsyncClient, sm: SM, accent_on: None
) -> None:
    """Согласие пишется, только когда оно нужно: иначе каждый вход 2.0 рос бы журнал."""
    await _verify(api, "+79990070002", _consent())
    r = await _verify(api, "+79990070002", _consent())
    assert r.json()["consent_required"] is False
    assert len(await _rows(sm, "+79990070002")) == 1


@pytest.mark.parametrize(
    "consent",
    [
        _consent(pd=False),
        _consent(terms=False),
        {"version": "0.0-old", "pd": True, "terms": True, "platform": "ios"},
    ],
)
async def test_missing_box_or_stale_version_leaves_the_gate(
    api: httpx.AsyncClient, sm: SM, accent_on: None, consent: dict[str, object]
) -> None:
    """Вход проходит всегда (422 на verify не бывает), но без обеих галок и актуальной версии
    согласия нет — клиент покажет гейт после входа."""
    r = await _verify(api, "+79990070003", consent)
    assert r.status_code == 200 and r.json()["consent_required"] is True
    assert await _rows(sm, "+79990070003") == []


async def test_outside_2_0_the_boxes_are_ignored(api: httpx.AsyncClient, sm: SM) -> None:
    """Сборку 2.0 могут поставить и люди вне allowlist: им одна галка не превращается в три
    цели, они идут прежним гейтом на четыре галки."""
    r = await _verify(api, "+79990070004", _consent())
    assert r.json()["consent_required"] is True
    assert await _rows(sm, "+79990070004") == []


async def test_old_client_without_boxes_keeps_the_old_path(
    api: httpx.AsyncClient, sm: SM, accent_on: None
) -> None:
    r = await _verify(api, "+79990070005")
    assert r.status_code == 200 and r.json()["consent_required"] is True
    assert await _rows(sm, "+79990070005") == []


async def test_client_cannot_send_document_hashes(
    api: httpx.AsyncClient, sm: SM, accent_on: None
) -> None:
    """Хэши документов считает сервер: присланный клиентом хэш позволил бы подделать журнал."""
    r = await _verify(api, "+79990070006", _consent(doc_hash_pp="x" * 64))
    assert r.status_code == 422
    async with sm() as s:
        assert await s.scalar(select(func.count()).select_from(UserConsent)) == 0


async def test_consent_version_endpoint_matches_what_the_server_accepts(
    api: httpx.AsyncClient, sm: SM, accent_on: None
) -> None:
    """Замок §1.3: версия из `GET /legal/consent-version` — ровно та, что примут и галки входа,
    и `POST /users/me/consent`. Иначе бамп версии в день релиза запер бы вход."""
    r = await api.get("/legal/consent-version")
    assert r.status_code == 200
    version = r.json()["version"]
    assert version == get_settings().consent_version
    ok = await _verify(api, "+79990070007", _consent(version=version))
    assert ok.json()["consent_required"] is False
