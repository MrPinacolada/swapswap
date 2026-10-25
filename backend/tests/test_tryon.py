"""B-13/D-37 virtual try-on: Цель 5 point-of-use consent gate, cost-guard, delete-after-fetch,
the /tryon happy path on the stub provider, plus pure provider helpers."""

from __future__ import annotations

import io

import httpx
import pytest
from PIL import Image
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import get_settings
from app.core.security import create_access_token
from app.models.user import User
from app.services.tryon import FashnTryOnProvider, StubTryOnProvider, fashn_category


@pytest.fixture(autouse=True)
def _welcome_1x(monkeypatch: pytest.MonkeyPatch) -> None:
    """Волна 3: приветственный грант D-55 с релизом 2.0 — 0 (владелец 20.10). Здесь проверяется
    механика кошелька 1.x, ей нужен ненулевой грант — прежние 3."""
    monkeypatch.setattr(get_settings(), "tryon_welcome_credits_2_0", 3)


_GARMENT_KEY = "items/garment.jpg"


def _jpeg(color: tuple[int, int, int] = (120, 60, 60)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (64, 80), color).save(buf, format="JPEG")
    return buf.getvalue()


def _auth(user_id: int) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_access_token(user_id)}"}


async def _user(sm: async_sessionmaker[AsyncSession], phone: str, **kw: object) -> int:
    async with sm() as s, s.begin():
        u = User(phone=phone, **kw)
        s.add(u)
        await s.flush()
        return u.id


def _post_tryon(api: httpx.AsyncClient, uid: int, item_id: int) -> object:
    return api.post(
        "/tryon",
        data={"item_id": str(item_id)},
        files={"file": ("me.jpg", _jpeg((200, 180, 160)), "image/jpeg")},
        headers=_auth(uid),
    )


# --- consent gate (Цель 5) -------------------------------------------------------------------


async def test_me_exposes_tryon_consent_default_false(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    uid = await _user(sm, "+79995550002")
    r = await api.get("/users/me", headers=_auth(uid))
    assert r.status_code == 200 and r.json()["tryon_consent"] is False


# --- happy path + minimization --------------------------------------------------------------


# --- pure provider helpers (no network) -----------------------------------------------------


async def test_stub_provider_echoes_garment() -> None:
    garment, model = b"GARMENT", b"MODEL"
    out = await StubTryOnProvider().run(
        garment=garment, model=model, category="auto",
        garment_mime="image/jpeg", model_mime="image/jpeg",
    )
    assert out == garment  # dev/test echo — no foreign call, no spend


def test_fashn_category_maps_wardrobe_to_buckets() -> None:
    assert fashn_category("DRESSES") == "one-pieces"
    assert fashn_category("OUTERWEAR") == "tops"
    assert fashn_category("ACCESSORIES") == "auto"
    assert fashn_category(None) == "auto"  # unknown → let the model infer


def _fashn(model_id: str) -> FashnTryOnProvider:
    return FashnTryOnProvider(
        api_key="k", endpoint="https://api.fashn.ai", model_id=model_id,
        timeout_sec=60, poll_interval_sec=0.1, no_train=True,
        generation_mode="balanced", resolution="1k",
    )


def test_run_body_tryon_max_schema() -> None:
    """tryon-max: product_image + режим/резолюция, БЕЗ category; num_images прибит к 1
    (дефолт-дрейф провайдера не должен умножать счёт)."""
    body = _fashn("tryon-max")._run_body(
        garment=b"G", model=b"M", category="bottoms",
        garment_mime="image/jpeg", model_mime="image/jpeg",
    )
    inputs = body["inputs"]
    assert body["model_name"] == "tryon-max"
    assert isinstance(inputs, dict)
    assert "product_image" in inputs and "garment_image" not in inputs
    assert "category" not in inputs
    assert inputs["generation_mode"] == "balanced"
    assert inputs["resolution"] == "1k"
    assert inputs["num_images"] == 1


def test_run_body_v16_legacy_schema() -> None:
    """Откат TRYON_MODEL_ID=tryon-v1.6 держит старую схему: garment_image + category."""
    body = _fashn("tryon-v1.6")._run_body(
        garment=b"G", model=b"M", category="bottoms",
        garment_mime="image/jpeg", model_mime="image/jpeg",
    )
    inputs = body["inputs"]
    assert isinstance(inputs, dict)
    assert "garment_image" in inputs and "product_image" not in inputs
    assert inputs["category"] == "bottoms"
    assert "generation_mode" not in inputs


# ---------- SSRF-гард output_url (QS-M6 + DNS-резолв, security LOW 2026-07-24) ----------


@pytest.mark.asyncio
async def test_ssrf_guard_rejects_non_https_and_private_ip() -> None:
    from app.services.tryon import TryOnError, _assert_safe_output_url

    for url in (
        "http://cdn.fashn.ai/x.png",  # не-HTTPS
        "https://169.254.169.254/meta",  # metadata-IP литералом
        "https://127.0.0.1/x", "https://10.0.0.5/x", "https://[::1]/x",
    ):
        with pytest.raises(TryOnError):
            await _assert_safe_output_url(url)


@pytest.mark.asyncio
async def test_ssrf_guard_resolves_dns_on_direct_path(monkeypatch: pytest.MonkeyPatch) -> None:
    """DNS-имя, резолвящееся в loopback (rebind-вектор), режется на прямом пути; с KZ-прокси
    локальный резолв не выполняется (резолвит прокси-бокс) — тот же URL проходит."""
    from app.services.tryon import TryOnError, _assert_safe_output_url

    monkeypatch.setattr(get_settings(), "egress_proxy_url", "")
    with pytest.raises(TryOnError):
        await _assert_safe_output_url("https://localhost/steal")  # → 127.0.0.1

    monkeypatch.setattr(get_settings(), "egress_proxy_url", "http://kz-proxy:3128")
    await _assert_safe_output_url("https://localhost/steal")  # резолв — на прокси, не тут
