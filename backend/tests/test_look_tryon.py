"""§4.1 (D-66): примерка образа цепочкой — план, промо/квота, гейты эндпоинта, воркер/списание."""

from __future__ import annotations

import io
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
from PIL import Image
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.api.deps import get_look_tryon_enqueuer
from app.core.config import get_settings
from app.core.security import create_access_token
from app.main import app
from app.models.enums import BgStatus, LookSlot, WardrobeDisplayMode, WardrobeSourceType
from app.models.look import Look
from app.models.look_item import LookItem
from app.models.user import User
from app.models.wardrobe_item import WardrobeItem
from app.services import look_tryon
from app.services.storage import MemoryStorageProvider
from app.workers import look_tryon as look_tryon_worker
from app.ws.manager import manager


def _auth(user_id: int) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_access_token(user_id)}"}


def _jpeg() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (120, 90), (100, 140, 160)).save(buf, "JPEG")
    return buf.getvalue()


@pytest.fixture
def enable_wardrobe(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_settings(), "wardrobe_enabled", True)


@pytest.fixture
def tryon_enqueued(api: httpx.AsyncClient) -> list[tuple[Any, ...]]:
    calls: list[tuple[Any, ...]] = []

    async def _capture(
        user_id: int, look_id: int, body_key: str, plan: list[dict[str, object]], charge: bool
    ) -> None:
        calls.append((user_id, look_id, body_key, plan, charge))

    app.dependency_overrides[get_look_tryon_enqueuer] = lambda: _capture
    return calls


async def _user(sm: async_sessionmaker, phone: str, *, consent: bool = True) -> int:
    async with sm() as s, s.begin():
        u = User(phone=phone, district="Хамовники", trans_border_consent=consent)
        s.add(u)
        await s.flush()
        return u.id


def _wi(user_id: int, key: str, *, cutout: str | None = None) -> WardrobeItem:
    return WardrobeItem(
        user_id=user_id,
        source_type=WardrobeSourceType.OWN,
        original_photo_key=key,
        bg_status=BgStatus.DONE if cutout else BgStatus.PENDING,
        cutout_photo_key=cutout,
        display_mode=WardrobeDisplayMode.AUTO,  # у несохранённого объекта дефолт ещё не применён
    )


async def _look_with(
    sm: async_sessionmaker, user_id: int, slots: list[LookSlot]
) -> tuple[int, list[int]]:
    """Лук с по одной вещи в каждом слоте; ключ вещи = garment-{slot}."""
    async with sm() as s, s.begin():
        look = Look(user_id=user_id)
        s.add(look)
        await s.flush()
        item_ids: list[int] = []
        for slot in slots:
            wi = _wi(user_id, f"garment-{slot.value}")
            s.add(wi)
            await s.flush()
            s.add(LookItem(look_id=look.id, wardrobe_item_id=wi.id, slot=slot))
            item_ids.append(wi.id)
        return look.id, item_ids


# ---------- unit: план цепочки ----------


def test_plan_order_body_out() -> None:
    top = _wi(1, "k-top")
    bottom = _wi(1, "k-bottom")
    outer = _wi(1, "k-outer")
    shoe = _wi(1, "k-shoe")
    plan = look_tryon.build_plan(
        [
            (LookSlot.TOP, top),
            (LookSlot.FOOTWEAR, shoe),  # обувь в цепочке (owner 2026-07-24) — последним шагом
            (LookSlot.OUTERWEAR, outer),
            (LookSlot.BOTTOM, bottom),
        ]
    )
    assert [p.slot for p in plan] == [
        LookSlot.BOTTOM,
        LookSlot.TOP,
        LookSlot.OUTERWEAR,
        LookSlot.FOOTWEAR,
    ]
    assert [p.garment_key for p in plan] == ["k-bottom", "k-top", "k-outer", "k-shoe"]


def test_plan_dress_solo_and_cutout_preference() -> None:
    dress = _wi(1, "k-orig", cutout="k-cutout")
    plan = look_tryon.build_plan([(LookSlot.DRESS, dress)])
    assert len(plan) == 1
    assert plan[0].fashn_category == "one-pieces"
    assert plan[0].garment_key == "k-cutout"  # cutout-если-DONE (§4.1)


# ---------- unit: промо и квота ----------


def _promo_settings(
    monkeypatch: pytest.MonkeyPatch, *, enabled: bool, after: str, days: int = 7
) -> None:
    s = get_settings()
    monkeypatch.setattr(s, "wardrobe_tryon_promo_enabled", enabled)
    monkeypatch.setattr(s, "wardrobe_tryon_promo_new_after", after)
    monkeypatch.setattr(s, "wardrobe_tryon_promo_days", days)


def test_promo_windows(monkeypatch: pytest.MonkeyPatch) -> None:
    s = get_settings()
    now = datetime(2026, 7, 24, tzinfo=UTC)
    fresh = now - timedelta(days=1)
    old = datetime(2026, 6, 1, tzinfo=UTC)

    _promo_settings(monkeypatch, enabled=False, after="2026-07-01")
    assert not look_tryon.promo_active(s, user_created_at=fresh, now=now)

    _promo_settings(monkeypatch, enabled=True, after="")
    assert not look_tryon.promo_active(s, user_created_at=fresh, now=now)

    _promo_settings(monkeypatch, enabled=True, after="кривая-дата")
    assert not look_tryon.promo_active(s, user_created_at=fresh, now=now)

    _promo_settings(monkeypatch, enabled=True, after="2026-07-01")
    assert look_tryon.promo_active(s, user_created_at=fresh, now=now)
    assert not look_tryon.promo_active(s, user_created_at=old, now=now)  # старый юзер
    # окно истекло
    assert not look_tryon.promo_active(
        s, user_created_at=now - timedelta(days=8), now=now
    )


def test_quota(monkeypatch: pytest.MonkeyPatch) -> None:
    s = get_settings()
    monkeypatch.setattr(s, "wardrobe_tryon_free_looks", 1)
    assert not look_tryon.quota_exceeded(s, used=0, promo=False)
    assert look_tryon.quota_exceeded(s, used=1, promo=False)
    assert not look_tryon.quota_exceeded(s, used=5, promo=True)  # промо обходит лимит


# ---------- endpoint ----------


@pytest.mark.asyncio
async def test_tryon_requires_consent(
    api: httpx.AsyncClient, sm: async_sessionmaker, enable_wardrobe: None
) -> None:
    uid = await _user(sm, "+79990001001", consent=False)
    look_id, _ = await _look_with(sm, uid, [LookSlot.TOP])
    r = await api.post(
        f"/wardrobe/looks/{look_id}/tryon",
        headers=_auth(uid),
        files={"file": ("me.jpg", _jpeg(), "image/jpeg")},
    )
    assert r.status_code == 403


@pytest.mark.asyncio
async def test_tryon_quota_preflight(
    api: httpx.AsyncClient, sm: async_sessionmaker, enable_wardrobe: None,
    tryon_enqueued: list[tuple[Any, ...]],
) -> None:
    uid = await _user(sm, "+79990001002")
    async with sm() as s, s.begin():
        u = await s.get(User, uid)
        assert u is not None
        u.wardrobe_tryon_used = get_settings().wardrobe_tryon_free_looks
    look_id, _ = await _look_with(sm, uid, [LookSlot.TOP])
    r = await api.post(
        f"/wardrobe/looks/{look_id}/tryon",
        headers=_auth(uid),
        files={"file": ("me.jpg", _jpeg(), "image/jpeg")},
    )
    assert r.status_code == 429
    assert tryon_enqueued == []  # pre-flight: ноль foreign-вызовов


@pytest.mark.asyncio
async def test_tryon_nothing_wearable(
    api: httpx.AsyncClient, sm: async_sessionmaker, enable_wardrobe: None
) -> None:
    uid = await _user(sm, "+79990001003")
    look_id, _ = await _look_with(sm, uid, [LookSlot.ACCESSORY])
    r = await api.post(
        f"/wardrobe/looks/{look_id}/tryon",
        headers=_auth(uid),
        files={"file": ("me.jpg", _jpeg(), "image/jpeg")},
    )
    assert r.status_code == 422
    assert r.json()["error"] == "look_tryon_nothing_wearable"


@pytest.mark.asyncio
async def test_tryon_chain_cap(
    api: httpx.AsyncClient, sm: async_sessionmaker, enable_wardrobe: None
) -> None:
    uid = await _user(sm, "+79990001004")
    look_id, _ = await _look_with(
        sm, uid, [LookSlot.TOP, LookSlot.BOTTOM, LookSlot.OUTERWEAR, LookSlot.FOOTWEAR]
    )
    r = await api.post(
        f"/wardrobe/looks/{look_id}/tryon",
        headers=_auth(uid),
        files={"file": ("me.jpg", _jpeg(), "image/jpeg")},
    )
    assert r.status_code == 422
    assert r.json()["error"] == "look_tryon_too_many"


@pytest.mark.asyncio
async def test_tryon_accepted_enqueues_chain(
    api: httpx.AsyncClient,
    sm: async_sessionmaker,
    mem_storage: MemoryStorageProvider,
    enable_wardrobe: None,
    tryon_enqueued: list[tuple[Any, ...]],
) -> None:
    uid = await _user(sm, "+79990001005")
    look_id, _ = await _look_with(sm, uid, [LookSlot.TOP, LookSlot.BOTTOM])
    r = await api.post(
        f"/wardrobe/looks/{look_id}/tryon",
        headers=_auth(uid),
        files={"file": ("me.jpg", _jpeg(), "image/jpeg")},
    )
    assert r.status_code == 202
    body = r.json()
    assert body["steps"] == ["BOTTOM", "TOP"]  # от тела наружу
    assert body["total"] == 2
    assert body["promo"] is False
    assert len(tryon_enqueued) == 1
    (e_uid, e_look, e_body_key, e_plan, e_charge) = tryon_enqueued[0]
    assert (e_uid, e_look, e_charge) == (uid, look_id, True)
    assert [p["slot"] for p in e_plan] == ["BOTTOM", "TOP"]
    assert e_body_key in mem_storage.store  # фото тела записано RF-first до постановки


# ---------- worker: цепочка, списание, delete-after-fetch ----------


@pytest.fixture
def ws_events(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, Any]]:
    events: list[dict[str, Any]] = []

    async def _capture(user_id: int, message: dict[str, Any]) -> None:
        events.append(message)

    monkeypatch.setattr(manager, "send_to_user", _capture)
    return events


def _plan_dicts(*slots: str) -> list[dict[str, Any]]:
    return [
        {
            "wardrobe_item_id": i + 1,
            "slot": s,
            "fashn_category": "tops",
            "garment_key": f"garment-{s}",
        }
        for i, s in enumerate(slots)
    ]


async def _seed_worker_user(sm: async_sessionmaker) -> int:
    return await _user(sm, "+79990002001")


async def _bare_look(sm: async_sessionmaker, user_id: int) -> int:
    """Пустой лук — воркеру нужен реальный ряд, чтобы проверить персист tryon_result_key."""
    async with sm() as s, s.begin():
        look = Look(user_id=user_id)
        s.add(look)
        await s.flush()
        return look.id


@pytest.mark.asyncio
async def test_worker_full_chain_charges(
    sm: async_sessionmaker, ws_events: list[dict[str, Any]]
) -> None:
    uid = await _seed_worker_user(sm)
    look_id = await _bare_look(sm, uid)
    storage = MemoryStorageProvider()
    storage.store["body.jpg"] = b"body-bytes"
    storage.store["garment-BOTTOM"] = b"g1"
    storage.store["garment-TOP"] = b"g2"
    await look_tryon_worker.process_look_tryon(
        sm, storage, user_id=uid, look_id=look_id, body_key="body.jpg",
        plan=_plan_dicts("BOTTOM", "TOP"), charge=True,
    )
    types = [e["type"] for e in ws_events]
    assert types == ["look:tryon_step", "look:tryon_step", "look:tryon_done"]
    assert "body.jpg" not in storage.store  # delete-after-fetch
    assert any(k.startswith("tryon/") for k in storage.store)  # результат сохранён
    async with sm() as s:
        u = await s.get(User, uid)
        assert u is not None and u.wardrobe_tryon_used == 1  # списан 1 лук
        look = await s.get(Look, look_id)
        # Персист результата (§4.1): указатель на кадр в луке, полный успех → failed_slot NULL.
        assert look is not None and look.tryon_result_key is not None
        assert look.tryon_result_key.startswith("tryon/")
        assert look.tryon_failed_slot is None


@pytest.mark.asyncio
async def test_worker_promo_no_charge(
    sm: async_sessionmaker, ws_events: list[dict[str, Any]]
) -> None:
    uid = await _seed_worker_user(sm)
    storage = MemoryStorageProvider()
    storage.store["body.jpg"] = b"body"
    storage.store["garment-TOP"] = b"g"
    await look_tryon_worker.process_look_tryon(
        sm, storage, user_id=uid, look_id=7, body_key="body.jpg",
        plan=_plan_dicts("TOP"), charge=False,
    )
    assert ws_events[-1]["type"] == "look:tryon_done"
    async with sm() as s:
        u = await s.get(User, uid)
        assert u is not None and u.wardrobe_tryon_used == 0  # промо бесплатно


@pytest.mark.asyncio
async def test_worker_partial_no_charge(
    sm: async_sessionmaker, ws_events: list[dict[str, Any]]
) -> None:
    uid = await _seed_worker_user(sm)
    look_id = await _bare_look(sm, uid)
    storage = MemoryStorageProvider()
    storage.store["body.jpg"] = b"body"
    storage.store["garment-BOTTOM"] = b"g1"
    # garment-TOP отсутствует → шаг 2 падает → частичный результат, БЕЗ списания (§4.1)
    await look_tryon_worker.process_look_tryon(
        sm, storage, user_id=uid, look_id=look_id, body_key="body.jpg",
        plan=_plan_dicts("BOTTOM", "TOP"), charge=True,
    )
    assert ws_events[-1]["type"] == "look:tryon_partial"
    assert ws_events[-1]["steps_done"] == 1
    assert ws_events[-1]["failed_slot"] == "TOP"
    assert "body.jpg" not in storage.store
    async with sm() as s:
        u = await s.get(User, uid)
        assert u is not None and u.wardrobe_tryon_used == 0
        look = await s.get(Look, look_id)
        # Частичный кадр тоже персистится — с пометкой, какой слот не сел.
        assert look is not None and look.tryon_result_key is not None
        assert look.tryon_failed_slot == "TOP"


@pytest.mark.asyncio
async def test_worker_first_step_failure(
    sm: async_sessionmaker, ws_events: list[dict[str, Any]]
) -> None:
    uid = await _seed_worker_user(sm)
    storage = MemoryStorageProvider()
    storage.store["body.jpg"] = b"body"
    # ни одного garment-ключа → полный провал первого шага
    await look_tryon_worker.process_look_tryon(
        sm, storage, user_id=uid, look_id=7, body_key="body.jpg",
        plan=_plan_dicts("BOTTOM"), charge=True,
    )
    assert ws_events[-1]["type"] == "look:tryon_failed"
    assert "body.jpg" not in storage.store  # тело удалено и на провале
    assert not any(k.startswith("tryon/") for k in storage.store)
    async with sm() as s:
        u = await s.get(User, uid)
        assert u is not None and u.wardrobe_tryon_used == 0
