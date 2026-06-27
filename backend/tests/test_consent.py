"""Explicit 152-ФЗ consent capture (D-28): verify gates + trans-border upload gate +
legal-document API + neuro prod-guards (D-29)."""

from __future__ import annotations

import io

import httpx
import pytest
from PIL import Image
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.core.security import create_access_token
from app.models.category import Category
from app.models.user import User


def _jpeg() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (640, 480), (120, 60, 60)).save(buf, format="JPEG")
    return buf.getvalue()


def _auth(uid: int) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_access_token(uid)}"}


def _consent_body(**over: object) -> dict[str, object]:
    base: dict[str, object] = {
        "version": "1.0",
        "phone_pd": True,
        "geo_pd": True,
        "trans_border": True,
        "age18": True,
        "tos": True,
        "platform": "android",
    }
    base.update(over)
    return base


# ───────────────────────────── verify consent gates (D-28) ─────────────────────────────


async def test_verify_without_consent_422(api: httpx.AsyncClient) -> None:
    # No `consent` field at all → Pydantic validation envelope (422).
    r = await api.post("/auth/verify", json={"phone": "+79992220001", "code": "1234"})
    assert r.status_code == 422


async def test_verify_consent_phone_pd_false_422(api: httpx.AsyncClient) -> None:
    r = await api.post(
        "/auth/verify",
        json={"phone": "+79992220002", "code": "1234", "consent": _consent_body(phone_pd=False)},
    )
    assert r.status_code == 422 and r.json()["error"] == "consent_required"


async def test_verify_consent_age_false_422(api: httpx.AsyncClient) -> None:
    r = await api.post(
        "/auth/verify",
        json={"phone": "+79992220003", "code": "1234", "consent": _consent_body(age18=False)},
    )
    assert r.status_code == 422 and r.json()["error"] == "age_required"


async def test_verify_consent_tos_false_422(api: httpx.AsyncClient) -> None:
    r = await api.post(
        "/auth/verify",
        json={"phone": "+79992220004", "code": "1234", "consent": _consent_body(tos=False)},
    )
    assert r.status_code == 422 and r.json()["error"] == "tos_required"


async def test_verify_consent_version_mismatch_422(api: httpx.AsyncClient) -> None:
    r = await api.post(
        "/auth/verify",
        json={"phone": "+79992220005", "code": "1234", "consent": _consent_body(version="0.9")},
    )
    assert r.status_code == 422 and r.json()["error"] == "consent_version_mismatch"


async def test_verify_valid_consent_succeeds(api: httpx.AsyncClient) -> None:
    # Full SMS dance: request-code (dev returns it) → verify with code + valid consent.
    phone = "+79992220006"
    rc = await api.post("/auth/request-code", json={"phone": phone})
    assert rc.status_code == 200
    code = rc.json()["dev_code"]
    assert code is not None
    r = await api.post(
        "/auth/verify", json={"phone": phone, "code": code, "consent": _consent_body()}
    )
    assert r.status_code == 200, r.text
    assert r.json()["is_new_user"] is True


# ───────────────────────────── trans-border upload gate (D-28/D-29) ─────────────────────


async def _user(sm: async_sessionmaker[AsyncSession], phone: str, *, trans_border: bool) -> int:
    async with sm() as s, s.begin():
        u = User(phone=phone, district="Хамовники", trans_border_consent=trans_border)
        s.add(u)
        await s.flush()
        return u.id


async def _category(sm: async_sessionmaker[AsyncSession]) -> int:
    async with sm() as s, s.begin():
        c = Category(key="TOPS_BOTTOMS", name="Верх и низ", base_price_points=6)
        s.add(c)
        await s.flush()
        return c.id


async def test_upload_blocked_without_trans_border_consent(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    uid = await _user(sm, "+79992220010", trans_border=False)
    cid = await _category(sm)
    r = await api.post(
        "/items",
        files=[("photos", ("a.jpg", _jpeg(), "image/jpeg"))],
        data={"category_id": str(cid), "title": "Кофта"},
        headers=_auth(uid),
    )
    assert r.status_code == 422 and r.json()["error"] == "trans_border_consent_required"


async def test_upload_allowed_with_trans_border_consent(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    uid = await _user(sm, "+79992220011", trans_border=True)
    cid = await _category(sm)
    r = await api.post(
        "/items",
        files=[("photos", ("a.jpg", _jpeg(), "image/jpeg"))],
        data={"category_id": str(cid), "title": "Кофта"},
        headers=_auth(uid),
    )
    assert r.status_code == 201, r.text


# ───────────────────────────── legal document API (D-14) ─────────────────────────────


async def test_legal_documents_list(api: httpx.AsyncClient) -> None:
    r = await api.get("/legal/documents")
    assert r.status_code == 200
    slugs = {d["slug"] for d in r.json()}
    assert {"privacy", "tos", "community-rules", "pd-consent"} <= slugs


async def test_legal_document_body(api: httpx.AsyncClient) -> None:
    r = await api.get("/legal/documents/privacy")
    assert r.status_code == 200
    body = r.json()
    assert body["version"] == "1.0" and len(body["body"]) > 200


async def test_legal_unknown_document_404(api: httpx.AsyncClient) -> None:
    r = await api.get("/legal/documents/nope")
    assert r.status_code == 404


# ───────────────────────────── neuro prod-guards (D-29) ─────────────────────────────


def _prod(**over: object) -> dict[str, object]:
    base: dict[str, object] = {
        "environment": "prod",
        "jwt_secret": "x" * 40,
        "sms_dev_mode": False,
        "phone_hash_salt": "prod-salt",  # required in prod (D-32); set so neuro guards are tested
    }
    base.update(over)
    return base


def test_prod_gemini_without_key_refuses_boot() -> None:
    with pytest.raises(ValueError, match="NEURO_API_KEY"):
        Settings(_env_file=None, **_prod(neuro_provider="gemini", neuro_api_key=""))  # type: ignore[arg-type]


def test_prod_gemini_no_train_false_refuses_boot() -> None:
    with pytest.raises(ValueError, match="NEURO_NO_TRAIN"):
        Settings(
            _env_file=None,
            **_prod(
                neuro_provider="gemini",
                neuro_api_key="k",
                neuro_endpoint="https://x",
                neuro_no_train=False,
            ),  # type: ignore[arg-type]
        )


def test_prod_stub_warns() -> None:
    with pytest.warns(UserWarning, match="auto-approve"):
        Settings(_env_file=None, **_prod(neuro_provider="stub"))  # type: ignore[arg-type]


def test_prod_gemini_configured_ok() -> None:
    s = Settings(
        _env_file=None,
        **_prod(neuro_provider="gemini", neuro_api_key="k", neuro_endpoint="https://x"),  # type: ignore[arg-type]
    )
    assert s.neuro_is_trans_border is True
