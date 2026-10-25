"""B-13/D-37 virtual try-on: Цель 5 point-of-use consent gate, cost-guard, delete-after-fetch,
the /tryon happy path on the stub provider, plus pure provider helpers."""

from __future__ import annotations

import io
from datetime import UTC, datetime

import httpx
import pytest
from PIL import Image
from sqlalchemy import func as safunc
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import get_settings
from app.core.security import create_access_token
from app.models.category import Category
from app.models.enums import ItemStatus
from app.models.item import Item
from app.models.tryon_credit import TryonCredit
from app.models.user import User
from app.models.user_consent import UserConsent
from app.services.storage import MemoryStorageProvider
from app.services.tryon import FashnTryOnProvider, StubTryOnProvider, fashn_category


@pytest.fixture(autouse=True)
def _welcome_1x(monkeypatch: pytest.MonkeyPatch) -> None:
    """Волна 3: приветственный грант D-55 с релизом 2.0 — 0 (владелец 20.10). Здесь проверяется
    механика кошелька 1.x, ей нужен ненулевой грант — прежние 3."""
    monkeypatch.setattr(get_settings(), "tryon_welcome_credits", 3)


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


async def _active_item(
    sm: async_sessionmaker[AsyncSession],
    mem_storage: MemoryStorageProvider,
    owner_id: int,
    *,
    status: ItemStatus = ItemStatus.ACTIVE,
    group_key: str = "DRESSES",  # D-57: fit-гейт /tryon смотрит на группу
    category_key: str = "DRESSES_TEST",
) -> int:
    async with sm() as s, s.begin():
        category = Category(
            key=category_key, name="Платья", base_price_points=9, group_key=group_key
        )
        s.add(category)
        await s.flush()
        item = Item(
            owner_id=owner_id,
            category_id=category.id,
            photos=[_GARMENT_KEY],
            title="Платье",
            status=status,
            price_points=9,
            district="Москва",
        )
        s.add(item)
        await s.flush()
        item_id = item.id
    mem_storage.store[_GARMENT_KEY] = _jpeg()  # the garment the provider reads
    return item_id


def _post_tryon(api: httpx.AsyncClient, uid: int, item_id: int) -> object:
    return api.post(
        "/tryon",
        data={"item_id": str(item_id)},
        files={"file": ("me.jpg", _jpeg((200, 180, 160)), "image/jpeg")},
        headers=_auth(uid),
    )


# --- consent gate (Цель 5) -------------------------------------------------------------------


async def test_tryon_blocked_without_consent_403(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession], mem_storage: MemoryStorageProvider
) -> None:
    uid = await _user(sm, "+79995550001")  # trans_border_consent defaults False (D-46 gate)
    item_id = await _active_item(sm, mem_storage, uid)
    r = await _post_tryon(api, uid, item_id)
    assert r.status_code == 403
    assert r.json()["error"] == "trans_border_consent_required"


async def test_me_exposes_tryon_consent_default_false(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    uid = await _user(sm, "+79995550002")
    r = await api.get("/users/me", headers=_auth(uid))
    assert r.status_code == 200 and r.json()["tryon_consent"] is False


async def test_grant_tryon_consent_flips_gate_and_writes_audit(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    uid = await _user(
        sm,
        "+79995550003",
        trans_border_consent=True,
        geo_consent=True,
        # Волна 7 (M1): выдача цели требует базового согласия — у пользователей оно есть.
        consent_given_at=datetime.now(UTC),
        consent_version=get_settings().consent_version,
    )
    r = await api.post("/users/me/tryon-consent", json={"platform": "android"}, headers=_auth(uid))
    assert r.status_code == 200 and r.json()["tryon_consent"] is True
    async with sm() as s:
        u = await s.get(User, uid)
        assert u is not None and u.tryon_consent is True
        rows = (
            await s.execute(select(UserConsent).where(UserConsent.user_id == uid))
        ).scalars().all()
        assert len(rows) == 1
        # The grant carries the user's current flags forward + records the new tryon purpose.
        assert rows[0].tryon is True
        assert rows[0].trans_border is True and rows[0].geo_pd is True


# --- happy path + minimization --------------------------------------------------------------


async def test_tryon_succeeds_and_deletes_body_photo(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession], mem_storage: MemoryStorageProvider
) -> None:
    uid = await _user(sm, "+79995550004", trans_border_consent=True)
    item_id = await _active_item(sm, mem_storage, uid)
    r = await _post_tryon(api, uid, item_id)
    assert r.status_code == 200
    body = r.json()
    assert body["result_url"].startswith(("memory://tryon/", "tryon/"))
    assert body["remaining_today"] == get_settings().tryon_welcome_credits - 1
    # delete-after-fetch: the raw body shot is gone; only the generated result is retained (D-37).
    assert not any(k.startswith("tryon-src/") for k in mem_storage.store)
    assert any(k.startswith("tryon/") for k in mem_storage.store)
    # D-138 (ревью 14 W-4): вызов fashn — строка журнала расхода рядом с результатом; сетка
    # «Фичи» после USAGE_SINCE считает примерки из ленты по ней, а не по `tryon_results`.
    from app.models.feature_usage import FeatureUsage
    from app.models.tryon_result import TryOnResult

    async with sm() as s:
        result_id = await s.scalar(select(TryOnResult.id).where(TryOnResult.user_id == uid))
        usage = (
            await s.scalars(select(FeatureUsage).where(FeatureUsage.feature == "tryon_feed"))
        ).all()
    assert [(u.user_id, u.calls, u.ref_id) for u in usage] == [(uid, 1, result_id)]


async def test_tryon_item_must_be_active_404(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession], mem_storage: MemoryStorageProvider
) -> None:
    uid = await _user(sm, "+79995550005", trans_border_consent=True)
    item_id = await _active_item(sm, mem_storage, uid, status=ItemStatus.RESERVED)
    r = await _post_tryon(api, uid, item_id)
    assert r.status_code == 404 and r.json()["error"] == "item_unavailable"


async def test_tryon_welcome_credits_exhaust_then_402(
    api: httpx.AsyncClient,
    sm: async_sessionmaker[AsyncSession],
    mem_storage: MemoryStorageProvider,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """D-55: welcome-грант — lifetime (ledger tryon_credits); пустой баланс → 402."""
    monkeypatch.setattr(get_settings(), "tryon_welcome_credits", 2)
    uid = await _user(sm, "+79995550006", trans_border_consent=True)
    item_id = await _active_item(sm, mem_storage, uid)
    assert (await _post_tryon(api, uid, item_id)).status_code == 200
    second = await _post_tryon(api, uid, item_id)
    assert second.status_code == 200 and second.json()["remaining_today"] == 0
    third = await _post_tryon(api, uid, item_id)
    assert third.status_code == 402 and third.json()["error"] == "tryon_no_credits"
    # Баланс живёт в БД-журнале (переживает рестарты Valkey и смену суток — не сбрасывается).
    async with sm() as s:
        total = await s.scalar(
            select(safunc.coalesce(safunc.sum(TryonCredit.amount), 0)).where(
                TryonCredit.user_id == uid
            )
        )
        assert int(total or 0) == 0


async def test_tryon_rejects_non_fit_group_422(
    api: httpx.AsyncClient,
    sm: async_sessionmaker[AsyncSession],
    mem_storage: MemoryStorageProvider,
) -> None:
    """D-57: детское (и любые не-fit группы) нельзя примерять — серверный гейт, не только UI."""
    uid = await _user(sm, "+79995550007", trans_border_consent=True)
    item_id = await _active_item(
        sm, mem_storage, uid, group_key="KIDS", category_key="KIDS_CLOTHING_TEST"
    )
    r = await _post_tryon(api, uid, item_id)
    assert r.status_code == 422 and r.json()["error"] == "tryon_not_available"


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


def test_tryon_photo_ok_is_strict_bool_from_meta() -> None:
    """PM-gate: наружу выходит только честный bool из меты; мусор/легаси → None (клиент молчит)."""
    from app.services.item_service import tryon_photo_ok

    assert tryon_photo_ok(Item(moderation_meta={"tryon_available": True})) is True
    assert tryon_photo_ok(Item(moderation_meta={"tryon_available": False})) is False
    assert tryon_photo_ok(Item(moderation_meta={"tryon_available": "yes"})) is None
    assert tryon_photo_ok(Item(moderation_meta=None)) is None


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
