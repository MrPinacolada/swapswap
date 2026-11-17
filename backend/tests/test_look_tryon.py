"""§4.1 (D-66): примерка образа цепочкой — план, промо/квота, гейты эндпоинта, воркер/списание."""

from __future__ import annotations

import asyncio
import dataclasses
import io
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
from PIL import Image
from redis.asyncio import Redis
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.api.deps import get_look_tryon_enqueuer
from app.core.config import get_settings
from app.core.security import create_access_token
from app.main import app
from app.models.enums import (
    BgStatus,
    CreditWallet,
    LookSlot,
    TryonCreditType,
    WardrobeDisplayMode,
    WardrobeSourceType,
)
from app.models.feature_usage import FeatureUsage
from app.models.look import Look
from app.models.look_item import LookItem
from app.models.tryon_credit import TryonCredit
from app.models.user import User
from app.models.wardrobe_item import WardrobeItem
from app.services import (
    billing_service,
    budget,
    entitlements,
    fashn_credits,
    look_tryon,
    model_presets,
    tg_bot_service,
)
from app.services.storage import MemoryStorageProvider
from app.workers import look_tryon as look_tryon_worker
from app.ws.manager import manager


def _no_tariff_tryons(monkeypatch: pytest.MonkeyPatch) -> None:
    """Примерки тарифа кончились: дальше пакеты или экран оплаты (D-189)."""
    monkeypatch.setitem(
        entitlements.LIMITS,
        "free",
        dataclasses.replace(entitlements.LIMITS["free"], tryon_credits=0),
    )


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
        user_id: int,
        look_id: int,
        body_key: str,
        plan: list[dict[str, Any]],
        charge: str,
        budget_ctx: dict[str, Any] | None = None,
    ) -> None:
        calls.append((user_id, look_id, body_key, plan, charge, budget_ctx))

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
            # Обувь ВНЕ цепочки (владелец 2026-10-19, SWAP 2.0): показывается пэкшотом рядом.
            (LookSlot.FOOTWEAR, shoe),
            (LookSlot.OUTERWEAR, outer),
            (LookSlot.BOTTOM, bottom),
        ]
    )
    assert [p.slot for p in plan] == [LookSlot.BOTTOM, LookSlot.TOP, LookSlot.OUTERWEAR]
    assert [p.garment_key for p in plan] == ["k-bottom", "k-top", "k-outer"]


def test_plan_footwear_only_is_empty() -> None:
    # Обувь без одежды — не образ (tester LOW-2): бэк-гард, UI-скрытие пилюли — только зеркало.
    shoe = _wi(1, "k-shoe")
    assert look_tryon.build_plan([(LookSlot.FOOTWEAR, shoe)]) == []


def test_plan_dress_goes_over_top_and_bottom() -> None:
    """D-98: платье уживается с верхом/низом, и в цепочке идёт ПОСЛЕ них — `model_image` шага N
    это output шага N-1, поэтому платье, надетое раньше верха, оказалось бы под ним."""
    top = _wi(1, "k-top")
    bottom = _wi(1, "k-bottom")
    dress = _wi(1, "k-dress")
    plan = look_tryon.build_plan(
        [(LookSlot.DRESS, dress), (LookSlot.TOP, top), (LookSlot.BOTTOM, bottom)]
    )
    assert [p.slot for p in plan] == [LookSlot.BOTTOM, LookSlot.TOP, LookSlot.DRESS]
    assert [p.garment_key for p in plan] == ["k-bottom", "k-top", "k-dress"]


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
    assert not look_tryon.promo_active(s, user_created_at=now - timedelta(days=8), now=now)


def test_quota(monkeypatch: pytest.MonkeyPatch) -> None:
    s = get_settings()
    monkeypatch.setattr(s, "wardrobe_tryon_free_looks", 1)
    assert not look_tryon.quota_exceeded(s, used=0, promo=False)
    assert look_tryon.quota_exceeded(s, used=1, promo=False)
    assert not look_tryon.quota_exceeded(s, used=5, promo=True)  # промо обходит лимит


async def _clear_inflight(user_id: int) -> None:
    """Снять лок «цепочка уже идёт» (TTL 15 мин), чтобы следующий запрос в тесте упёрся в
    проверяемый гейт, а не в него. Свой клиент к тому же Valkey — как в conftest."""
    from redis.asyncio import Redis

    r = Redis.from_url(get_settings().redis_url, decode_responses=True)
    await r.delete(look_tryon.inflight_key(user_id))
    await r.aclose()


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
    api: httpx.AsyncClient,
    sm: async_sessionmaker,
    enable_wardrobe: None,
    tryon_enqueued: list[tuple[Any, ...]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _no_tariff_tryons(monkeypatch)
    uid = await _user(sm, "+79990001002")
    look_id, _ = await _look_with(sm, uid, [LookSlot.TOP])
    r = await api.post(
        f"/wardrobe/looks/{look_id}/tryon",
        headers=_auth(uid),
        files={"file": ("me.jpg", _jpeg(), "image/jpeg")},
    )
    # D-189: нечем платить → 402 до фото, клиент открывает экран доступа.
    assert r.status_code == 402 and r.json()["error"] == "tryon_no_credits"
    assert tryon_enqueued == []  # pre-flight: ноль foreign-вызовов


@pytest.mark.asyncio
async def test_look_paywall_nudges_bot_with_look_wallet(
    api: httpx.AsyncClient,
    sm: async_sessionmaker,
    enable_wardrobe: None,
    tryon_enqueued: list[tuple[Any, ...]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Owner 2026-07-30: «открыл гардероб, луки кончились — бот ничего не написал». Нудж жил
    только в одиночной примерке; путь образов кидал 402 молча. Проверяем и сам вызов, и КОШЕЛЁК —
    сообщение с пакетами примерок вместо пакетов образов было бы такой же поломкой."""
    calls: list[CreditWallet] = []

    async def fake_notify(
        sm_: Any, redis: Any, s: Any, user_id: int, wallet: CreditWallet = CreditWallet.TRYON
    ) -> bool:
        calls.append(wallet)
        return True

    monkeypatch.setattr(tg_bot_service, "notify_no_credits", fake_notify)
    _no_tariff_tryons(monkeypatch)

    uid = await _user(sm, "+79990001012")
    look_id, _ = await _look_with(sm, uid, [LookSlot.TOP])
    r = await api.post(
        f"/wardrobe/looks/{look_id}/tryon",
        headers=_auth(uid),
        files={"file": ("me.jpg", _jpeg(), "image/jpeg")},
    )
    assert r.status_code == 402 and r.json()["error"] == "tryon_no_credits"
    assert calls == [CreditWallet.TRYON]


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
    """Пять надеваемых — отказ. Это слоистый образ D-98 (платье поверх верха и низа, плюс верхняя
    одежда и обувь), и кап в четыре вещи его не берёт (owner 2026-08-26).

    Четыре — берёт, и это второй assert: гард, отвергающий на единицу раньше, в тесте с одним
    случаем неотличим от правильного, а на проде это «холодный комплект примерить нельзя»."""
    uid = await _user(sm, "+79990001004")
    look_id, _ = await _look_with(
        sm,
        uid,
        [
            LookSlot.TOP,
            LookSlot.BOTTOM,
            LookSlot.DRESS,
            LookSlot.OUTERWEAR,
            LookSlot.FOOTWEAR,
        ],
    )
    r = await api.post(
        f"/wardrobe/looks/{look_id}/tryon",
        headers=_auth(uid),
        files={"file": ("me.jpg", _jpeg(), "image/jpeg")},
    )
    assert r.status_code == 422
    assert r.json()["error"] == "look_tryon_too_many"

    ok_id, _ = await _look_with(
        sm, uid, [LookSlot.TOP, LookSlot.BOTTOM, LookSlot.OUTERWEAR, LookSlot.FOOTWEAR]
    )
    r = await api.post(
        f"/wardrobe/looks/{ok_id}/tryon",
        headers=_auth(uid),
        files={"file": ("me.jpg", _jpeg(), "image/jpeg")},
    )
    assert r.json().get("error") != "look_tryon_too_many", (
        "верх+низ+верхняя одежда+обувь отвергнуты — кап режет самый частый холодный комплект"
    )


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
    (e_uid, e_look, e_body_key, e_plan, e_charge, e_ctx) = tryon_enqueued[0]
    # D-189: образ из двух вещей идёт из тарифа одной примеркой.
    assert (e_uid, e_look, e_charge) == (uid, look_id, "budget")
    assert e_ctx is not None and e_ctx["part"] == "tryon" and e_ctx["per_run"] is True
    assert [p["slot"] for p in e_plan] == ["BOTTOM", "TOP"]
    assert e_body_key in mem_storage.store  # фото тела записано RF-first до постановки


@pytest.mark.asyncio
async def test_tryon_inflight_lock_second_post_rejected(
    api: httpx.AsyncClient,
    sm: async_sessionmaker,
    enable_wardrobe: None,
    tryon_enqueued: list[tuple[Any, ...]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Одна живая цепочка на юзера: второй POST при незавершённой первой — 429, без enqueue
    (закрывает и промо-безлимит: лок ставится ДО резерва и не зависит от квоты)."""
    monkeypatch.setattr(get_settings(), "wardrobe_tryon_free_looks", 5)
    uid = await _user(sm, "+79990001006")
    look_id, _ = await _look_with(sm, uid, [LookSlot.TOP])
    files = {"file": ("me.jpg", _jpeg(), "image/jpeg")}
    r1 = await api.post(f"/wardrobe/looks/{look_id}/tryon", headers=_auth(uid), files=files)
    assert r1.status_code == 202
    r2 = await api.post(f"/wardrobe/looks/{look_id}/tryon", headers=_auth(uid), files=files)
    assert r2.status_code == 429
    assert r2.json()["error"] == "look_tryon_in_progress"
    assert len(tryon_enqueued) == 1  # вторая цепочка не поставлена


@pytest.mark.asyncio
async def test_tryon_lock_released_on_plan_error(
    api: httpx.AsyncClient, sm: async_sessionmaker, enable_wardrobe: None
) -> None:
    """Фейл ПОСЛЕ взятия лока (план 422) обязан снять лок — иначе юзер залипает до TTL."""
    uid = await _user(sm, "+79990001007")
    look_id, _ = await _look_with(sm, uid, [LookSlot.ACCESSORY])
    files = {"file": ("me.jpg", _jpeg(), "image/jpeg")}
    for _ in range(2):  # второй заход упирается в 422 плана, а не в 429 in_progress
        r = await api.post(f"/wardrobe/looks/{look_id}/tryon", headers=_auth(uid), files=files)
        assert r.status_code == 422
        assert r.json()["error"] == "look_tryon_nothing_wearable"


@pytest.mark.asyncio
async def test_look_read_presigns_tryon_result(
    api: httpx.AsyncClient,
    sm: async_sessionmaker,
    mem_storage: MemoryStorageProvider,
    enable_wardrobe: None,
) -> None:
    """Персист (tester coverage-gap #7): GET лука с заполненным tryon_result_key отдаёт
    свежеподписанный tryon_result_url + failed_slot."""
    uid = await _user(sm, "+79990001009")
    look_id, _ = await _look_with(sm, uid, [LookSlot.TOP])
    async with sm() as s, s.begin():
        look = await s.get(Look, look_id)
        assert look is not None
        look.tryon_result_key = "tryon/abc.png"
        look.tryon_failed_slot = "TOP"
    r = await api.get(f"/wardrobe/looks/{look_id}", headers=_auth(uid))
    assert r.status_code == 200
    assert r.json()["tryon_result_url"] == mem_storage.url("tryon/abc.png")
    assert r.json()["tryon_failed_slot"] == "TOP"


@pytest.mark.asyncio
async def test_delete_look_purges_tryon_result(
    api: httpx.AsyncClient,
    sm: async_sessionmaker,
    mem_storage: MemoryStorageProvider,
    enable_wardrobe: None,
) -> None:
    """Security MEDIUM: удаление лука уносит и примерочный композит (лицо юзера) из storage."""
    uid = await _user(sm, "+79990001010")
    look_id, _ = await _look_with(sm, uid, [LookSlot.TOP])
    mem_storage.store["tryon/gone.png"] = b"composite"
    async with sm() as s, s.begin():
        look = await s.get(Look, look_id)
        assert look is not None
        look.tryon_result_key = "tryon/gone.png"
    r = await api.delete(f"/wardrobe/looks/{look_id}", headers=_auth(uid))
    assert r.status_code == 204
    assert "tryon/gone.png" not in mem_storage.store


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


async def _set_used(sm: async_sessionmaker, uid: int, used: int) -> None:
    """Симуляция уже сделанного эндпоинтом атомарного резерва (charge="quota" → used=1)."""
    async with sm() as s, s.begin():
        u = await s.get(User, uid)
        assert u is not None
        u.wardrobe_tryon_used = used


@pytest.mark.asyncio
async def test_worker_full_chain_charges(
    sm: async_sessionmaker, ws_events: list[dict[str, Any]], monkeypatch: pytest.MonkeyPatch
) -> None:
    # Тест про цепочку `tryon-max`: путь по умолчанию теперь образ одним запросом (SPEC-2, шаг 11).
    monkeypatch.setattr(get_settings(), "tryon_look_mode", "chain")
    uid = await _seed_worker_user(sm)
    look_id = await _bare_look(sm, uid)
    await _set_used(sm, uid, 1)  # эндпоинт уже зарезервировал
    storage = MemoryStorageProvider()
    storage.store["body.jpg"] = b"body-bytes"
    storage.store["garment-BOTTOM"] = b"g1"
    storage.store["garment-TOP"] = b"g2"
    await look_tryon_worker.process_look_tryon(
        sm,
        storage,
        user_id=uid,
        look_id=look_id,
        body_key="body.jpg",
        plan=_plan_dicts("BOTTOM", "TOP"),
        charge="quota",
    )
    types = [e["type"] for e in ws_events]
    assert types == ["look:tryon_step", "look:tryon_step", "look:tryon_done"]
    assert "body.jpg" not in storage.store  # delete-after-fetch
    assert any(k.startswith("tryon/") for k in storage.store)  # результат сохранён
    async with sm() as s:
        u = await s.get(User, uid)
        # Полный успех: резерв эндпоинта ОСТАЁТСЯ списанным, воркер не двигает счётчик.
        assert u is not None and u.wardrobe_tryon_used == 1
        look = await s.get(Look, look_id)
        # Персист результата (§4.1): указатель на кадр в луке, полный успех → failed_slot NULL.
        assert look is not None and look.tryon_result_key is not None
        assert look.tryon_result_key.startswith("tryon/")
        assert look.tryon_failed_slot is None
        assert look.render_state == "ready"  # волна 1: статус в базе, а не только метка в Valkey


@pytest.mark.asyncio
async def test_worker_promo_no_charge(
    sm: async_sessionmaker, ws_events: list[dict[str, Any]]
) -> None:
    uid = await _seed_worker_user(sm)
    storage = MemoryStorageProvider()
    storage.store["body.jpg"] = b"body"
    storage.store["garment-TOP"] = b"g"
    await look_tryon_worker.process_look_tryon(
        sm,
        storage,
        user_id=uid,
        look_id=7,
        body_key="body.jpg",
        plan=_plan_dicts("TOP"),
        charge="",
    )
    assert ws_events[-1]["type"] == "look:tryon_done"
    async with sm() as s:
        u = await s.get(User, uid)
        assert u is not None and u.wardrobe_tryon_used == 0  # промо: резерва не было и нет


@pytest.mark.asyncio
async def test_worker_partial_after_deleted_garment_keeps_the_charge(
    sm: async_sessionmaker, ws_events: list[dict[str, Any]]
) -> None:
    """HR5 2026-10-19 (auth M-2): вещь удалили посреди цепочки — частичный кадр отдаётся, но
    списание остаётся. Раньше возврат делал примерку бесплатной ручным «удалить вещь». Отказ
    провайдера по-прежнему возвращает списание (`test_worker_provider_exception_partial`)."""
    uid = await _seed_worker_user(sm)
    look_id = await _bare_look(sm, uid)
    await _set_used(sm, uid, 1)  # резерв эндпоинта
    storage = MemoryStorageProvider()
    storage.store["body.jpg"] = b"body"
    storage.store["garment-BOTTOM"] = b"g1"
    # garment-TOP отсутствует (вещь удалили) → шаг 2 не дошёл до провайдера → частичный кадр
    await look_tryon_worker.process_look_tryon(
        sm,
        storage,
        user_id=uid,
        look_id=look_id,
        body_key="body.jpg",
        plan=_plan_dicts("BOTTOM", "TOP"),
        charge="quota",
    )
    assert ws_events[-1]["type"] == "look:tryon_partial"
    assert ws_events[-1]["steps_done"] == 1
    assert ws_events[-1]["failed_slot"] == "TOP"
    assert "body.jpg" not in storage.store
    async with sm() as s:
        u = await s.get(User, uid)
        assert u is not None and u.wardrobe_tryon_used == 1  # резерв не возвращён
        look = await s.get(Look, look_id)
        # Частичный кадр тоже персистится — с пометкой, какой слот не сел.
        assert look is not None and look.tryon_result_key is not None
        assert look.tryon_failed_slot == "TOP"
        assert look.render_state == "partial"


@pytest.mark.asyncio
async def test_worker_first_step_failure(
    sm: async_sessionmaker, ws_events: list[dict[str, Any]]
) -> None:
    uid = await _seed_worker_user(sm)
    # Луку нужен реальный ряд: маркер идемпотентности возврата квоты живёт на нём (аудит 2.9).
    look_id = await _bare_look(sm, uid)
    await _set_used(sm, uid, 1)  # резерв эндпоинта
    storage = MemoryStorageProvider()
    storage.store["body.jpg"] = b"body"
    # ни одного garment-ключа → полный провал первого шага → резерв возвращён
    await look_tryon_worker.process_look_tryon(
        sm,
        storage,
        user_id=uid,
        look_id=look_id,
        body_key="body.jpg",
        plan=_plan_dicts("BOTTOM"),
        charge="quota",
    )
    assert ws_events[-1]["type"] == "look:tryon_failed"
    assert "body.jpg" not in storage.store  # тело удалено и на провале
    assert not any(k.startswith("tryon/") for k in storage.store)
    async with sm() as s:
        u = await s.get(User, uid)
        assert u is not None and u.wardrobe_tryon_used == 0  # рефанд резерва
        look = await s.get(Look, look_id)
        assert look is not None and look.render_state == "failed"  # волна 1: провал виден в базе


class _ExplodingProvider:
    """Стаб, падающий на втором вызове — покрывает ветку provider-исключения в цепочке
    (tester coverage-gap #3: раньше тесты били только пропавший garment-ключ)."""

    def __init__(self) -> None:
        self.calls = 0

    async def run(self, **_: Any) -> bytes:
        self.calls += 1
        if self.calls >= 2:
            raise RuntimeError("fashn down")
        return b"frame-1"


@pytest.mark.asyncio
async def test_worker_provider_exception_partial(
    sm: async_sessionmaker, ws_events: list[dict[str, Any]], monkeypatch: pytest.MonkeyPatch
) -> None:
    uid = await _seed_worker_user(sm)
    look_id = await _bare_look(sm, uid)
    await _set_used(sm, uid, 1)
    monkeypatch.setattr(look_tryon_worker, "make_tryon_provider", lambda _s: _ExplodingProvider())
    storage = MemoryStorageProvider()
    storage.store["body.jpg"] = b"body"
    storage.store["garment-BOTTOM"] = b"g1"
    storage.store["garment-TOP"] = b"g2"
    await look_tryon_worker.process_look_tryon(
        sm,
        storage,
        user_id=uid,
        look_id=look_id,
        body_key="body.jpg",
        plan=_plan_dicts("BOTTOM", "TOP"),
        charge="quota",
    )
    assert ws_events[-1]["type"] == "look:tryon_partial"
    assert ws_events[-1]["failed_slot"] == "TOP"
    async with sm() as s:
        u = await s.get(User, uid)
        assert u is not None and u.wardrobe_tryon_used == 0  # provider-фейл — бесплатно


async def test_tryon_paid_from_look_wallet_and_refund_on_failure(
    api: httpx.AsyncClient,
    sm: async_sessionmaker,
    mem_storage: MemoryStorageProvider,
    enable_wardrobe: None,
    tryon_enqueued: list[tuple[Any, ...]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """D-55: бесплатный лук исчерпан, в кошельке LOOK есть кредит → 202 с charge="spend:<key>";
    полный провал цепочки в воркере возвращает LOOK-кредит (SPEND_REVERT). Кошелёк TRYON
    не участвует (балансы независимы)."""
    from app.models.enums import CreditWallet
    from app.services import billing_service
    from app.workers.look_tryon import process_look_tryon

    _no_tariff_tryons(monkeypatch)
    s = get_settings()
    uid = await _user(sm, "+79990001042")
    # зачисляем 1 LOOK-кредит напрямую через ledger (как PURCHASE)
    from sqlalchemy.dialects.postgresql import insert as pg_insert

    from app.models.enums import TryonCreditType
    from app.models.tryon_credit import TryonCredit

    async with sm() as db, db.begin():
        await db.execute(
            pg_insert(TryonCredit).values(
                user_id=uid,
                wallet=CreditWallet.LOOK,
                type=TryonCreditType.PURCHASE,
                amount=1,
                idempotency_key=f"test:lookcredit:{uid}",
            )
        )
    look_id, _ = await _look_with(sm, uid, [LookSlot.TOP])
    r = await api.post(
        f"/wardrobe/looks/{look_id}/tryon",
        headers=_auth(uid),
        files={"file": ("me.jpg", _jpeg(), "image/jpeg")},
    )
    assert r.status_code == 202, r.text
    charge = tryon_enqueued[-1][4]
    assert isinstance(charge, str) and charge.startswith("spend:")
    # LOOK-кредит списан; TRYON-кошелёк не тронут
    assert await billing_service.get_balance(sm, s, uid, CreditWallet.LOOK) == 0
    assert await billing_service.get_balance(sm, s, uid, CreditWallet.TRYON) == (
        s.tryon_welcome_credits_2_0
    )

    # полный провал цепочки (нет garment в сторадже) → воркер возвращает LOOK-кредит
    body_key = tryon_enqueued[-1][2]
    await process_look_tryon(
        sm,
        mem_storage,
        user_id=uid,
        look_id=look_id,
        body_key=body_key,
        plan=[
            {
                "wardrobe_item_id": 1,
                "slot": "TOP",
                "fashn_category": "tops",
                "garment_key": "missing/none.jpg",
            }
        ],
        charge=charge,
    )
    assert await billing_service.get_balance(sm, s, uid, CreditWallet.LOOK) == 1


# ---------- аудит 2.5 / 2.9: компенсация вне цикла шагов + идемпотентность возврата ----------


@pytest.mark.asyncio
async def test_worker_refunds_when_result_upload_fails(
    sm: async_sessionmaker, ws_events: list[dict[str, Any]], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Цепочка прошла целиком, но заливка результата упала: списание обязано вернуться.

    Раньше `_refund` звался только в двух ветках (ноль шагов / частичный успех), а падение
    здесь уносило оплаченный лук молча — и события клиенту тоже не было.
    """
    uid = await _seed_worker_user(sm)
    look_id = await _bare_look(sm, uid)
    await _set_used(sm, uid, 1)
    storage = MemoryStorageProvider()
    storage.store["body.jpg"] = b"body"
    storage.store["garment-TOP"] = b"g"

    async def boom(key: str, data: bytes, content_type: str) -> None:
        raise RuntimeError("S3 down")

    monkeypatch.setattr(storage, "put", boom)
    # Задача завершается штатно: списание возвращено, клиент уведомлён — пробрасывать наружу
    # нечего, ретрай ARQ всё равно не найдёт удалённое фото тела.
    await look_tryon_worker.process_look_tryon(
        sm,
        storage,
        user_id=uid,
        look_id=look_id,
        body_key="body.jpg",
        plan=_plan_dicts("TOP"),
        charge="quota",
    )

    async with sm() as s:
        u = await s.get(User, uid)
        assert u is not None and u.wardrobe_tryon_used == 0  # квота вернулась
    assert ws_events[-1]["type"] == "look:tryon_failed"  # клиент не висит в спиннере


@pytest.mark.asyncio
async def test_worker_refunds_when_body_photo_missing(
    sm: async_sessionmaker, ws_events: list[dict[str, Any]]
) -> None:
    """Фото тела не читается (ретрай задачи после delete-after-fetch) — списание возвращается."""
    uid = await _seed_worker_user(sm)
    look_id = await _bare_look(sm, uid)
    await _set_used(sm, uid, 1)
    storage = MemoryStorageProvider()  # body.jpg отсутствует

    await look_tryon_worker.process_look_tryon(
        sm,
        storage,
        user_id=uid,
        look_id=look_id,
        body_key="body.jpg",
        plan=_plan_dicts("TOP"),
        charge="quota",
    )
    async with sm() as s:
        u = await s.get(User, uid)
        assert u is not None and u.wardrobe_tryon_used == 0
    assert ws_events[-1]["type"] == "look:tryon_failed"


@pytest.mark.asyncio
async def test_quota_refund_is_idempotent_across_retries(
    sm: async_sessionmaker, ws_events: list[dict[str, Any]]
) -> None:
    """ARQ ретраит задачу (max_tries=2). Второй прогон не должен вернуть квоту ВТОРОЙ раз —
    иначе юзер получает лишний бесплатный лук на каждом сбое (аудит 2.9)."""
    uid = await _seed_worker_user(sm)
    look_id = await _bare_look(sm, uid)
    await _set_used(sm, uid, 1)
    storage = MemoryStorageProvider()  # оба прогона падают на чтении фото тела

    for _ in range(2):
        await look_tryon_worker.process_look_tryon(
            sm,
            storage,
            user_id=uid,
            look_id=look_id,
            body_key="body.jpg",
            plan=_plan_dicts("TOP"),
            charge="quota",
        )

    async with sm() as s:
        u = await s.get(User, uid)
        assert u is not None and u.wardrobe_tryon_used == 0  # ровно один возврат, не −1


@pytest.mark.asyncio
async def test_step_event_failure_does_not_kill_paid_chain(
    sm: async_sessionmaker, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Моргнувший Valkey на прогресс-событии не повод терять оплаченную цепочку."""
    uid = await _seed_worker_user(sm)
    look_id = await _bare_look(sm, uid)
    await _set_used(sm, uid, 1)

    async def flaky_send(user_id: int, message: dict[str, Any]) -> None:
        if message["type"] == "look:tryon_step":
            raise RuntimeError("valkey blip")

    monkeypatch.setattr(manager, "send_to_user", flaky_send)
    storage = MemoryStorageProvider()
    storage.store["body.jpg"] = b"body"
    storage.store["garment-TOP"] = b"g"
    await look_tryon_worker.process_look_tryon(
        sm,
        storage,
        user_id=uid,
        look_id=look_id,
        body_key="body.jpg",
        plan=_plan_dicts("TOP"),
        charge="quota",
    )
    async with sm() as s:
        u = await s.get(User, uid)
        assert u is not None and u.wardrobe_tryon_used == 1  # списание осталось: лук получен
        look = await s.get(Look, look_id)
        assert look is not None and look.tryon_result_key is not None


@pytest.mark.asyncio
async def test_new_run_of_same_look_refunds_again(
    sm: async_sessionmaker, ws_events: list[dict[str, Any]]
) -> None:
    """Маркер возврата — на ЗАПУСК, а не на всю жизнь лука. Иначе первый неудачный прогон
    выставлял флаг навсегда, и второй провал того же лука квоту уже не возвращал (ревью D-76).
    Сброс делает эндпоинт при новом резерве — здесь воспроизводим его явно.
    """
    uid = await _seed_worker_user(sm)
    look_id = await _bare_look(sm, uid)
    storage = MemoryStorageProvider()  # фото тела нет → провал на первом шаге

    for _ in range(2):
        await _set_used(sm, uid, 1)  # эндпоинт зарезервировал квоту
        async with sm() as s, s.begin():  # …и сбросил маркер прошлого прогона
            look = await s.get(Look, look_id)
            assert look is not None
            look.tryon_charge_refunded = False
        await look_tryon_worker.process_look_tryon(
            sm,
            storage,
            user_id=uid,
            look_id=look_id,
            body_key="body.jpg",
            plan=_plan_dicts("TOP"),
            charge="quota",
        )
        async with sm() as s:
            u = await s.get(User, uid)
            assert u is not None and u.wardrobe_tryon_used == 0  # вернули оба раза


@pytest.mark.asyncio
async def test_look_tryon_daily_cap_holds_even_under_promo(
    api: httpx.AsyncClient,
    sm: async_sessionmaker,
    enable_wardrobe: None,
    tryon_enqueued: list[tuple[Any, ...]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Security review 2026-08-19 (MED-3): цепочка образа — до 3 ПЛАТНЫХ вызовов fashn (~36 ₽)
    против ~12 ₽ у одиночной примерки, у которой `tryon_daily_cap` есть с самого начала. Дешёвый
    путь тормозился, дорогой — нет.

    Промо здесь обязательно: `promo_active()` заставляет `quota_exceeded` вернуть False
    безусловно, снимая последний ограничитель — после него оставался только in-flight лок, а его
    воркер отпускает в `finally`. Кап обязан держать и в этом режиме: промо убирает квоту
    КОШЕЛЬКА, а деньги провайдеру платятся всё те же.
    """
    _promo_settings(monkeypatch, enabled=True, after="2020-01-01")
    monkeypatch.setattr(get_settings(), "look_tryon_daily_cap", 2)
    uid = await _user(sm, "+79990001099")
    look_id, _ = await _look_with(sm, uid, [LookSlot.TOP])

    codes = []
    for _ in range(3):
        r = await api.post(
            f"/wardrobe/looks/{look_id}/tryon",
            headers=_auth(uid),
            files={"file": ("me.jpg", _jpeg(), "image/jpeg")},
        )
        codes.append(r.status_code)
        # In-flight лок держится 15 минут — снимаем, иначе 2-й запрос упрётся в него, а не в кап.
        await _clear_inflight(uid)

    assert codes[:2] == [202, 202], codes
    assert codes[2] == 429
    assert len(tryon_enqueued) == 2, "третья цепочка всё-таки ушла провайдеру"


@pytest.mark.asyncio
async def test_worker_refunds_when_the_job_is_cancelled_mid_chain(
    sm: async_sessionmaker, ws_events: list[dict[str, Any]], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Security review 2026-08-19 (M-8): обработчик ловил `Exception`, а `CancelledError`
    наследуется от `BaseException` и проходил мимо него.

    Это не экзотика: так задачу убивает `job_timeout` ARQ и так же выглядит редеплой Coolify
    посреди цепочки — то есть штатные события, а не авария. Оплаченный лук исчезал молча:
    кредит списан, картинки нет, `look:tryon_failed` клиенту не уходит, человек смотрит в
    спиннер до перезапуска приложения. Синхронный путь (`api/tryon.py`) ловит `BaseException`
    ровно по этой причине — сюда правку не донесли.
    """
    uid = await _seed_worker_user(sm)
    look_id = await _bare_look(sm, uid)
    await _set_used(sm, uid, 1)
    storage = MemoryStorageProvider()
    storage.store["body.jpg"] = b"body"
    storage.store["garment-TOP"] = b"g"

    async def cancelled(*_a: Any, **_kw: Any) -> None:
        raise asyncio.CancelledError()

    monkeypatch.setattr(look_tryon_worker, "_process_look_tryon", cancelled)

    with pytest.raises(asyncio.CancelledError):
        # Отмену НЕ глотаем — пробросить её обязаны (иначе сломаем механику отмены asyncio),
        # но компенсация к этому моменту уже должна была случиться.
        await look_tryon_worker.process_look_tryon(
            sm,
            storage,
            user_id=uid,
            look_id=look_id,
            body_key="body.jpg",
            plan=_plan_dicts("TOP"),
            charge="quota",
        )

    async with sm() as s:
        u = await s.get(User, uid)
        assert u is not None and u.wardrobe_tryon_used == 0, "оплаченный лук потерян при отмене"


async def test_a_persistent_model_survives_the_chain(
    sm: async_sessionmaker, ws_events: list[dict[str, Any]]
) -> None:
    """§3.3: образ дня рендерится на ВЫБРАННОЙ модели, которая живёт между прогонами.

    Ручная примерка загружает кадр под каждый прогон и обязана удалить его после — «фото тела не
    живёт дольше одной задачи». Для образа дня то же поведение было бы разрушительным: своё фото
    человек выбрал один раз, а готовая фигура вообще ОБЩАЯ — удалив `models/m.jpg`, мы сломали бы
    выбор сразу у всех, кто её выбрал.
    """
    uid = await _seed_worker_user(sm)
    look_id = await _bare_look(sm, uid)
    storage = MemoryStorageProvider()
    storage.store["models/m.jpg"] = b"figure-bytes"
    storage.store["garment-TOP"] = b"g1"
    await look_tryon_worker.process_look_tryon(
        sm,
        storage,
        user_id=uid,
        look_id=look_id,
        body_key="models/m.jpg",
        plan=_plan_dicts("TOP"),
        charge="",
        persist_model=True,
    )
    assert "models/m.jpg" in storage.store, "общая фигура удалена — сломана у всех, кто её выбрал"


async def test_a_one_shot_body_photo_is_still_deleted(
    sm: async_sessionmaker, ws_events: list[dict[str, Any]]
) -> None:
    """Обратная половина: у ручной примерки поведение не изменилось. Иначе правка §3.3 тихо
    оставляла бы снимки тела в хранилище навсегда (ст.18 ч.5 / D-37)."""
    uid = await _seed_worker_user(sm)
    look_id = await _bare_look(sm, uid)
    storage = MemoryStorageProvider()
    storage.store["tryon-src/one.jpg"] = b"body"
    storage.store["garment-TOP"] = b"g1"
    await look_tryon_worker.process_look_tryon(
        sm,
        storage,
        user_id=uid,
        look_id=look_id,
        body_key="tryon-src/one.jpg",
        plan=_plan_dicts("TOP"),
        charge="",
    )
    assert "tryon-src/one.jpg" not in storage.store


# ── §3.3: смена фигуры посреди цепочки ────────────────────────────────────────────────────────
# Цепочка образа дня идёт минуты, а фигура меняется одним тапом. Отменить уже поставленную задачу
# нечем — значит устаревшая цепочка обязана сама понять, что рисует не то.


async def _set_model(sm: async_sessionmaker, uid: int, preset_id: str) -> str:
    key = model_presets.key_of(preset_id)
    assert key is not None
    async with sm() as s, s.begin():
        u = await s.get(User, uid)
        assert u is not None
        u.tryon_model_key = key
    return key


async def test_the_current_figure_still_gets_its_frame(
    sm: async_sessionmaker, ws_events: list[dict[str, Any]]
) -> None:
    """Контроль к предыдущему: сверка фигуры не должна ронять НОРМАЛЬНЫЙ рендер.

    Гард, который выбрасывает всё подряд, выглядит в тестах точно так же, как гард, который
    выбрасывает только устаревшее, — но на проде это «образ дня перестал рисоваться у всех».
    """
    uid = await _seed_worker_user(sm)
    look_id = await _bare_look(sm, uid)
    xl_key = await _set_model(sm, uid, "xl")
    storage = MemoryStorageProvider()
    storage.store[xl_key] = b"figure-xl"
    storage.store["garment-TOP"] = b"g"

    await look_tryon_worker.process_look_tryon(
        sm,
        storage,
        user_id=uid,
        look_id=look_id,
        body_key=xl_key,
        plan=_plan_dicts("TOP"),
        charge="",
        persist_model=True,
    )

    async with sm() as s:
        look = await s.get(Look, look_id)
        assert look is not None and look.tryon_result_key is not None
    assert ws_events[-1]["type"] == "look:tryon_done"
    assert xl_key in storage.store, "постоянную фигуру удалили как одноразовое фото тела"


async def _set_own_photo(sm: async_sessionmaker, uid: int, key: str) -> str:
    async with sm() as s, s.begin():
        u = await s.get(User, uid)
        assert u is not None
        u.tryon_model_key = key
    return key


@pytest.mark.asyncio
async def test_a_withdrawn_consent_stops_the_chain_on_the_persons_own_photo(
    sm: async_sessionmaker, ws_events: list[dict[str, Any]], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Согласие пропало, пока цепочка шла, — следующий шаг своё фото за границу уже не отправит.

    Сверка фигуры перед каждым шагом появилась вторым кругом починки, и согласие обязано читаться
    там же и по той же причине: между постановкой задачи и её шагами проходят минуты
    (`run_daily_look_render` умеет откладывать задачу на 20 секунд двадцать четыре раза), а решать
    по снимку состояния на момент постановки — значит отправить наружу то, на что разрешения уже
    нет.

    Отзыва отдельной кнопкой в продукте нет, но `POST /users/me/consent` перезаписывает все цели
    разом, и на бампе версии согласий человек может снять галочку. Один SELECT против
    двадцатисекундного платного вызова — цена, которую не обсуждают.
    """
    uid = await _user(sm, "+79990002099")
    look_id = await _bare_look(sm, uid)
    own_key = await _set_own_photo(sm, uid, "tryon-model/mine.jpg")

    class _WithdrawsConsentMidChain:
        def __init__(self) -> None:
            self.calls = 0

        async def run(self, **_: Any) -> bytes:
            self.calls += 1
            if self.calls == 1:
                async with sm() as s, s.begin():
                    u = await s.get(User, uid)
                    assert u is not None
                    u.trans_border_consent = False
            return b"frame"

    provider = _WithdrawsConsentMidChain()
    monkeypatch.setattr(look_tryon_worker, "make_tryon_provider", lambda _s: provider)
    storage = MemoryStorageProvider()
    storage.store[own_key] = b"my-body"
    for slot in ("BOTTOM", "TOP", "OUTERWEAR"):
        storage.store[f"garment-{slot}"] = b"g"

    await look_tryon_worker.process_look_tryon(
        sm,
        storage,
        user_id=uid,
        look_id=look_id,
        body_key=own_key,
        plan=_plan_dicts("BOTTOM", "TOP", "OUTERWEAR"),
        charge="",
        persist_model=True,
    )

    assert provider.calls == 1, (
        f"после снятия согласия своё фото уехало ещё {provider.calls - 1} раз(а)"
    )
    async with sm() as s:
        look = await s.get(Look, look_id)
        assert look is not None and look.tryon_result_key is None, (
            "кадр со своего фото записан после снятия согласия"
        )
    assert not [k for k in storage.store if k.startswith("tryon/")], (
        "кадр остался лежать в хранилище — это ПД, на которую разрешения уже нет"
    )


@pytest.mark.asyncio
async def test_a_stock_figure_chain_runs_without_any_consent(
    sm: async_sessionmaker, ws_events: list[dict[str, Any]]
) -> None:
    """Контроль к предыдущему: на СТОКОВОЙ фигуре согласие цепочку не держит (D-122).

    Гард, который останавливает всё подряд, в тестах неотличим от гарда, который останавливает
    только запрещённое, — а на проде это «образ дня перестал рисоваться у всех, кто не поставил
    галочку», то есть ровно тот дефект, который D-122 и снимал.
    """
    uid = await _user(sm, "+79990002098", consent=False)
    look_id = await _bare_look(sm, uid)
    m_key = await _set_model(sm, uid, "m")
    storage = MemoryStorageProvider()
    storage.store[m_key] = b"figure-m"
    storage.store["garment-TOP"] = b"g"

    await look_tryon_worker.process_look_tryon(
        sm,
        storage,
        user_id=uid,
        look_id=look_id,
        body_key=m_key,
        plan=_plan_dicts("TOP"),
        charge="",
        persist_model=True,
    )

    async with sm() as s:
        look = await s.get(Look, look_id)
        assert look is not None and look.tryon_result_key is not None, (
            "стоковую фигуру не дорисовали, хотя согласия она не требует"
        )
    assert ws_events[-1]["type"] == "look:tryon_done"


@pytest.mark.asyncio
async def test_worker_usage_part_and_funding_for_onboarding(
    sm: async_sessionmaker, ws_events: list[dict[str, Any]]
) -> None:
    """SWAP 2.0, волна 1 (§2.4 п. 5): вход пишет строки расхода своей частью и источником оплаты —
    иначе «Деньги» записали бы примерку входа как образ на ней за D-55."""
    from sqlalchemy import select

    from app.models.feature_usage import FeatureUsage

    uid = await _seed_worker_user(sm)
    look_id = await _bare_look(sm, uid)
    storage = MemoryStorageProvider()
    storage.store["body.jpg"] = b"body"
    storage.store["garment-BOTTOM"] = b"g1"
    storage.store["garment-TOP"] = b"g2"
    await look_tryon_worker.process_look_tryon(
        sm,
        storage,
        user_id=uid,
        look_id=look_id,
        body_key="body.jpg",
        plan=_plan_dicts("BOTTOM", "TOP"),
        charge="",
        kind="onboarding_look",
        generation_mode="quality",
        usage={"part": "onboarding", "funding": "free"},
    )
    async with sm() as s:
        rows = (await s.scalars(select(FeatureUsage).where(FeatureUsage.user_id == uid))).all()
    assert [(r.feature, r.part, r.funding, r.credits) for r in rows] == [
        ("onboarding_look", "onboarding", "free", 3),
        ("onboarding_look", "onboarding", "free", 3),
    ]


@pytest.mark.asyncio
async def test_onboarding_frame_push_in_quiet_hours_goes_out_in_the_morning(
    sm: async_sessionmaker, ws_events: list[dict[str, Any]], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Сверка 26.10: пуш о кадре входа в тихие часы отбрасывался и терялся. Теперь — задача на
    утро; без `defer_quiet` (прочие примерки) по-прежнему ничего не ставится."""
    from app.services import push_service
    from app.workers import enqueue

    later: list[tuple[int, str, int, int]] = []

    async def quiet_notify(*_a: Any, **_kw: Any) -> push_service.NotifyResult:
        return push_service.NotifyResult(quiet=1, quiet_retry_after_sec=3600)

    async def record(user_id: int, event_type: str, look_id: int, defer_sec: int) -> None:
        later.append((user_id, event_type, look_id, defer_sec))

    monkeypatch.setattr(push_service, "notify", quiet_notify)
    monkeypatch.setattr(enqueue, "enqueue_look_push_later", record)
    uid = await _seed_worker_user(sm)
    storage = MemoryStorageProvider()
    storage.store["body.jpg"] = b"body"
    storage.store["garment-BOTTOM"] = b"g1"
    storage.store["garment-TOP"] = b"g2"
    for defer in (False, True):
        look_id = await _bare_look(sm, uid)
        await look_tryon_worker.process_look_tryon(
            sm,
            storage,
            user_id=uid,
            look_id=look_id,
            body_key="body.jpg",
            plan=_plan_dicts("BOTTOM", "TOP"),
            charge="",
            persist_model=True,
            kind="onboarding_look",
            quiet_if_active=True,
            defer_quiet=defer,
        )
    assert later == [(uid, "look:tryon_done", look_id, 3600)]


@pytest.mark.asyncio
async def test_morning_push_is_dropped_when_the_frame_changed_overnight(
    sm: async_sessionmaker, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Tester 26.10 (LOW-1): ночью «не вышла», потом удачный повтор — утром «не вышла» не шлём."""
    from sqlalchemy import update

    from app.models.look import Look
    from app.services import push_service

    sent: list[str] = []

    async def record(*_a: Any, **kw: Any) -> push_service.NotifyResult:
        sent.append(kw["event_type"])
        return push_service.NotifyResult()

    monkeypatch.setattr(push_service, "notify", record)
    uid = await _seed_worker_user(sm)
    look_id = await _bare_look(sm, uid)
    async with sm() as s, s.begin():
        await s.execute(update(Look).where(Look.id == look_id).values(render_state="ready"))
    ctx = {"sm": sm}
    await look_tryon_worker.push_look_later(ctx, uid, "look:tryon_failed", look_id)
    await look_tryon_worker.push_look_later(ctx, uid, "look:tryon_done", look_id)
    assert sent == ["look:tryon_done"]


# ---------- D-189: образ = одна примерка ----------


async def test_look_costs_one_tryon_however_many_garments(
    sm: async_sessionmaker,
    ws_events: list[dict[str, Any]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Три вещи, три вызова fashn: из бюджета одна примерка, расход в журнале весь."""
    # Тест про цепочку `tryon-max`: путь по умолчанию теперь образ одним запросом (SPEC-2, шаг 11).
    monkeypatch.setattr(get_settings(), "tryon_look_mode", "chain")
    r = Redis.from_url(get_settings().redis_url, decode_responses=True)
    monkeypatch.setattr(look_tryon_worker, "_budget_redis", r)
    uid = await _seed_worker_user(sm)
    look_id = await _bare_look(sm, uid)
    storage = MemoryStorageProvider()
    storage.store["body.jpg"] = b"body-bytes"
    for slot in ("BOTTOM", "TOP", "OUTERWEAR"):
        storage.store[f"garment-{slot}"] = slot.encode()
    period = f"t-{uid}"
    cpc = fashn_credits.credits_for(None, get_settings())
    ctx = {
        "part": "tryon",
        "period_key": period,
        "plan": "free",
        "allowance": cpc,  # хватает ровно на одну примерку
        "expire_at": (datetime.now(UTC) + timedelta(days=1)).isoformat(),
        "per_run": True,
    }
    await look_tryon_worker.process_look_tryon(
        sm,
        storage,
        user_id=uid,
        look_id=look_id,
        body_key="body.jpg",
        plan=_plan_dicts("BOTTOM", "TOP", "OUTERWEAR"),
        charge=look_tryon_worker.BUDGET_CHARGE,
        budget_ctx=ctx,
    )
    assert [e["type"] for e in ws_events][-1] == "look:tryon_done"
    async with sm() as s:
        assert await budget.spent_in_db(s, user_id=uid, period_key=period, part="tryon") == cpc
        rows = (await s.scalars(select(FeatureUsage).where(FeatureUsage.ref_id == look_id))).all()
    assert sorted(u.funding or "" for u in rows) == ["budget", "incl", "incl"]
    await r.delete(budget.budget_key(uid, period, "tryon"))
    await r.aclose()


async def test_look_in_one_request_takes_its_real_price_from_the_budget(
    sm: async_sessionmaker,
    ws_events: list[dict[str, Any]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Образ одним запросом (SPEC-2, шаг 11): один вызов, из бюджета берётся его настоящая цена,
    а не цена шага цепочки; второй раз за образ бюджет не трогается."""
    assert get_settings().tryon_look_mode == "agent"
    r = Redis.from_url(get_settings().redis_url, decode_responses=True)
    monkeypatch.setattr(look_tryon_worker, "_budget_redis", r)
    uid = await _seed_worker_user(sm)
    look_id = await _bare_look(sm, uid)
    storage = MemoryStorageProvider()
    storage.store["body.jpg"] = b"body-bytes"
    for slot in ("BOTTOM", "TOP", "OUTERWEAR"):
        storage.store[f"garment-{slot}"] = slot.encode()
    period = f"t-{uid}"
    cpc = fashn_credits.credits_for(None, get_settings())
    ctx = {
        "part": "tryon",
        "period_key": period,
        "plan": "free",
        "allowance": cpc,  # хватает ровно на одну примерку
        "expire_at": (datetime.now(UTC) + timedelta(days=1)).isoformat(),
        "per_run": True,
    }
    await look_tryon_worker.process_look_tryon(
        sm,
        storage,
        user_id=uid,
        look_id=look_id,
        body_key="body.jpg",
        plan=_plan_dicts("BOTTOM", "TOP", "OUTERWEAR"),
        charge=look_tryon_worker.BUDGET_CHARGE,
        budget_ctx=ctx,
    )
    assert [e["type"] for e in ws_events][-1] == "look:tryon_done"
    async with sm() as s:
        assert await budget.spent_in_db(s, user_id=uid, period_key=period, part="tryon") == 1
        rows = (await s.scalars(select(FeatureUsage).where(FeatureUsage.ref_id == look_id))).all()
    assert [(u.funding, u.model, u.calls, u.credits) for u in rows] == [
        ("budget", "agent-images", 1, 1)
    ]
    await r.delete(budget.budget_key(uid, period, "tryon"))
    await r.aclose()


async def test_pack_is_spent_when_tariff_is_out_and_before_old_look_pack(
    api: httpx.AsyncClient,
    sm: async_sessionmaker,
    enable_wardrobe: None,
    tryon_enqueued: list[tuple[Any, ...]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _no_tariff_tryons(monkeypatch)
    s = get_settings()
    uid = await _user(sm, "+79990001077")
    async with sm() as db, db.begin():
        for wallet, amount in ((CreditWallet.TRYON, 1), (CreditWallet.LOOK, 1)):
            await db.execute(
                pg_insert(TryonCredit).values(
                    user_id=uid,
                    wallet=wallet,
                    type=TryonCreditType.PURCHASE,
                    amount=amount,
                    idempotency_key=f"test:pack:{uid}:{wallet.value}",
                )
            )
    look_id, _ = await _look_with(sm, uid, [LookSlot.TOP, LookSlot.BOTTOM])
    r = await api.post(
        f"/wardrobe/looks/{look_id}/tryon",
        headers=_auth(uid),
        files={"file": ("me.jpg", _jpeg(), "image/jpeg")},
    )
    assert r.status_code == 202, r.text
    assert str(tryon_enqueued[-1][4]).startswith("spend:tryon:")
    assert await billing_service.get_balance(sm, s, uid, CreditWallet.TRYON) == 0  # одна, не две
    assert await billing_service.get_balance(sm, s, uid, CreditWallet.LOOK) == 1


class _DownProvider:
    async def run(self, **_: Any) -> bytes:
        raise RuntimeError("fashn down")


async def test_paid_daily_look_failure_returns_the_volume(
    sm: async_sessionmaker,
    ws_events: list[dict[str, Any]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Образ дня платной идёт с `charge=""` и бюджетом: упал — объём вернулся (оферта 2.2, п. 2.3;
    security 17.11, H-2)."""
    del ws_events
    monkeypatch.setattr(get_settings(), "tryon_look_mode", "chain")
    monkeypatch.setattr(look_tryon_worker, "make_tryon_provider", lambda _s: _DownProvider())
    r = Redis.from_url(get_settings().redis_url, decode_responses=True)
    monkeypatch.setattr(look_tryon_worker, "_budget_redis", r)
    uid = await _seed_worker_user(sm)
    look_id = await _bare_look(sm, uid)
    storage = MemoryStorageProvider()
    storage.store["body.jpg"] = b"body-bytes"
    storage.store["garment-TOP"] = b"g"
    period = f"d-{uid}"
    ctx = {
        "part": "look",
        "period_key": period,
        "plan": "basic",
        "allowance": 20,
        "expire_at": (datetime.now(UTC) + timedelta(days=1)).isoformat(),
    }
    await look_tryon_worker.process_look_tryon(
        sm,
        storage,
        user_id=uid,
        look_id=look_id,
        body_key="body.jpg",
        plan=_plan_dicts("TOP"),
        charge="",
        persist_model=True,
        kind="daily_look",
        budget_ctx=ctx,
    )
    async with sm() as s:
        assert await budget.spent_in_db(s, user_id=uid, period_key=period, part="look") == 0
        look = await s.get(Look, look_id)
        assert look is not None and look.tryon_charge_refunded
    await r.delete(budget.budget_key(uid, period, "look"))
    await r.aclose()


async def test_agent_switches_off_after_a_series_of_failures(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Пять отказов образа одним запросом за окно — способ пропускаем, владельцу одно сообщение
    (security 17.11, M-1)."""
    from fakeredis.aioredis import FakeRedis

    from app.services import tg_bot_service

    told: list[str] = []

    async def notify(_s: object, text: str) -> None:
        told.append(text)

    monkeypatch.setattr(tg_bot_service, "notify_ops", notify)
    monkeypatch.setattr(look_tryon_worker, "_budget_redis", FakeRedis(decode_responses=True))
    for _ in range(look_tryon_worker.AGENT_FAILS - 1):
        await look_tryon_worker._agent_fail_note()
    assert not await look_tryon_worker._agent_off()
    await look_tryon_worker._agent_fail_note()
    assert await look_tryon_worker._agent_off()
    await look_tryon_worker._agent_fail_note()
    assert len(told) == 1
