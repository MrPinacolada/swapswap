"""SWAP 2.0, волна 1, шаг 2: онбординг на сервере (`08-wave1-spec.md` §2).

Состояние и переходы, колода из вещей с пэкшотом, фото с проверкой и «Всё равно использовать» по
тикету, примерка входа (идемпотентно, один грант на номер, повторы после сбоя), задача воркера
(две вещи на ней в quality, третья пэкшотом), завершение версией 3.
"""

from __future__ import annotations

import io
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
from PIL import Image
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.api.deps import get_body_check_provider, get_onboarding_tryon_enqueuer
from app.core.config import get_settings
from app.core.security import create_access_token
from app.main import app
from app.models.category import Category
from app.models.enums import ShopNetwork, ShopPlacement, ShopProductStatus
from app.models.feature_usage import FeatureUsage
from app.models.look import Look
from app.models.look_item import LookItem
from app.models.shop import ShopFavorite, ShopProduct, ShopStore
from app.models.user import User
from app.models.wardrobe_item import WardrobeItem
from app.services import free_grants
from app.services.body_photo_check import BodyCheck
from app.services.storage import MemoryStorageProvider
from app.ws.manager import manager

SM = async_sessionmaker[AsyncSession]


def _auth(uid: int) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_access_token(uid)}"}


def _jpeg(color: tuple[int, int, int] = (180, 170, 170), size: tuple[int, int] = (60, 90)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", size, color).save(buf, "JPEG")
    return buf.getvalue()


@pytest.fixture
def accent_on(monkeypatch: pytest.MonkeyPatch) -> None:
    s = get_settings()
    monkeypatch.setattr(s, "shop_feed_enabled", True)
    monkeypatch.setattr(s, "wardrobe_enabled", True)


@pytest.fixture
def onb_enqueued(api: httpx.AsyncClient) -> list[tuple[int, int, list[list[object]]]]:
    calls: list[tuple[int, int, list[list[object]]]] = []

    async def _enqueue(user_id: int, look_id: int, members: list[list[object]]) -> None:
        calls.append((user_id, look_id, members))

    app.dependency_overrides[get_onboarding_tryon_enqueuer] = lambda: _enqueue
    return calls


class _Checker:
    def __init__(self, *results: BodyCheck) -> None:
        self.results = list(results)

    async def check(self, *, image: bytes, mime: str, face: bool = False) -> BodyCheck:
        return self.results.pop(0) if len(self.results) > 1 else self.results[0]


def _checker(*results: BodyCheck) -> _Checker:
    c = _Checker(*results)
    app.dependency_overrides[get_body_check_provider] = lambda: c
    return c


async def _user(sm: SM, phone: str, **kw: Any) -> int:
    kw.setdefault("trans_border_consent", True)
    async with sm() as s, s.begin():
        u = User(phone=phone, city="Казань", **kw)
        s.add(u)
        await s.flush()
        return u.id


async def _catalog(
    sm: SM, storage: MemoryStorageProvider, groups: list[tuple[str, str]]
) -> list[int]:
    """Товары с пэкшот-кадром (`packshot_fit` 3) по одному на (категория, группа)."""
    async with sm() as s, s.begin():
        for key, group in {(k, g) for k, g in groups}:
            if await s.scalar(select(Category).where(Category.key == key)) is None:
                s.add(Category(key=key, name=key, group_key=group))
        st = ShopStore(
            connector_key="admitad_a",
            network=ShopNetwork.ADMITAD,
            ready_for_feed=True,
            external_id="1",
            name="Магазин",
            placement=ShopPlacement.MAIN,
            enabled=True,
        )
        s.add(st)
        await s.flush()
        store_id = st.id
    ids: list[int] = []
    for i, (cat, _group) in enumerate(groups):
        pkey = f"shop/{store_id}/p{i}/0.jpg"
        await storage.put(pkey, _jpeg((20 + i * 10, 60, 60)), "image/jpeg")
        src = f"https://cdn.example/p{i}.jpg"
        async with sm() as s, s.begin():
            p = ShopProduct(
                store_id=store_id,
                external_key=f"p{i}",
                title=f"Вещь {i}",
                category_key=cat,
                price=2990,
                pictures=[{"src": src, "preview_key": pkey}],
                out_url="https://ad.example/g/?subid={subid}",
                status=ShopProductStatus.ACTIVE,
                available=True,
                attrs={"color": f"c{i}"},
                frame_analysis={
                    "v": 1,
                    "order": [src],
                    "confidence": 0.9,
                    "frames": {src: {"packshot_fit": 3, "tryon_fit": 1}},
                },
            )
            s.add(p)
            await s.flush()
            ids.append(p.id)
    return ids


WARDROBE = [
    ("TOPS_TOPS", "TOPS"),
    ("BOTTOMS_JEANS", "BOTTOMS"),
    ("OUTERWEAR_COATS", "OUTERWEAR"),
]


async def test_state_and_client_transitions(
    api: httpx.AsyncClient, sm: SM, accent_on: None
) -> None:
    uid = await _user(sm, "+79990080002")
    r = await api.get("/onboarding/state", headers=_auth(uid))
    assert r.status_code == 200
    body = r.json()
    assert (body["step"], body["required"], body["has_body_photo"], body["tryon"]) == (
        "deck",
        True,
        False,
        None,
    )
    ok = await api.put(
        "/onboarding/state", headers=_auth(uid), json={"step": "photo", "deck_done": True}
    )
    assert ok.status_code == 204
    again = await api.put("/onboarding/state", headers=_auth(uid), json={"step": "photo"})
    assert again.status_code == 409 and again.json()["error"] == "onboarding_step"
    # Серверные поля клиенту недоступны (security M-6).
    bad = await api.put(
        "/onboarding/state", headers=_auth(uid), json={"step": "done", "look_id": 1}
    )
    assert bad.status_code == 422
    done = await api.put(
        "/onboarding/state", headers=_auth(uid), json={"step": "done", "photo_skipped": True}
    )
    assert done.status_code == 204
    body = (await api.get("/onboarding/state", headers=_auth(uid))).json()
    assert (body["step"], body["deck_done"], body["photo_skipped"]) == ("done", True, True)


async def test_deck_takes_only_packshots_and_is_stable(
    api: httpx.AsyncClient, sm: SM, mem_storage: MemoryStorageProvider, accent_on: None
) -> None:
    ids = await _catalog(sm, mem_storage, WARDROBE)
    async with sm() as s, s.begin():
        model = await s.get(ShopProduct, ids[2])
        assert model is not None
        src = model.pictures[0]["src"]
        model.frame_analysis = {
            "v": 1,
            "order": [src],
            "frames": {src: {"packshot_fit": 0, "tryon_fit": 3}},
        }
    uid = await _user(sm, "+79990080003")
    first = (await api.get("/onboarding/deck", headers=_auth(uid))).json()
    assert sorted(c["id"] for c in first) == sorted(ids[:2])  # кадр на модели — не в колоду
    second = (await api.get("/onboarding/deck", headers=_auth(uid))).json()
    assert [c["id"] for c in second] == [c["id"] for c in first]


async def test_photo_ok_becomes_the_model(
    api: httpx.AsyncClient, sm: SM, mem_storage: MemoryStorageProvider, accent_on: None
) -> None:
    _checker(BodyCheck(ok=True))
    uid = await _user(sm, "+79990080004")
    r = await api.post(
        "/onboarding/photo", headers=_auth(uid), files={"photo": ("me.jpg", _jpeg(), "image/jpeg")}
    )
    assert r.status_code == 200 and r.json()["ok"] is True
    async with sm() as s:
        u = await s.get(User, uid)
        assert u is not None and str(u.tryon_model_key).startswith("tryon-model/")
        # Платный вызов проверки — строкой расхода (§2.3 п. 3, tester 19.10 M-6).
        rows = (await s.scalars(select(FeatureUsage).where(FeatureUsage.user_id == uid))).all()
        assert [(r.feature, r.part, r.funding) for r in rows] == [
            ("body_check", "onboarding", "free")
        ]


async def test_photo_needs_consent(api: httpx.AsyncClient, sm: SM, accent_on: None) -> None:
    _checker(BodyCheck(ok=True))
    uid = await _user(sm, "+79990080005", trans_border_consent=False)
    r = await api.post(
        "/onboarding/photo", headers=_auth(uid), files={"photo": ("me.jpg", _jpeg(), "image/jpeg")}
    )
    assert r.status_code == 403 and r.json()["error"] == "consent_required"


async def test_soft_reject_then_use_anyway_by_ticket(
    api: httpx.AsyncClient, sm: SM, mem_storage: MemoryStorageProvider, accent_on: None
) -> None:
    """Со второго отказа по «мягкой» причине — тикет «Всё равно использовать»; флаг клиента без
    тикета не принимается, тикет одноразовый."""
    _checker(
        BodyCheck(ok=False, reasons=("cover",), boxes=({"x": 0.1, "y": 0.2, "w": 0.3, "h": 0.2},))
    )
    uid = await _user(sm, "+79990080006")
    files = {"photo": ("me.jpg", _jpeg(), "image/jpeg")}
    first = (await api.post("/onboarding/photo", headers=_auth(uid), files=files)).json()
    assert (first["ok"], first["allow_anyway"], first["check_id"]) == (False, False, None)
    assert first["boxes"] == [{"x": 0.1, "y": 0.2, "w": 0.3, "h": 0.2}]
    second = (await api.post("/onboarding/photo", headers=_auth(uid), files=files)).json()
    assert second["allow_anyway"] is True and second["check_id"]
    forged = await api.post(
        "/onboarding/photo/accept", headers=_auth(uid), json={"check_id": "x" * 24}
    )
    assert forged.status_code == 410
    ok = await api.post(
        "/onboarding/photo/accept", headers=_auth(uid), json={"check_id": second["check_id"]}
    )
    assert ok.status_code == 200 and ok.json()["ok"] is True
    async with sm() as s:
        u = await s.get(User, uid)
        assert u is not None and str(u.tryon_model_key).startswith("tryon-model/")
    replay = await api.post(
        "/onboarding/photo/accept", headers=_auth(uid), json={"check_id": second["check_id"]}
    )
    assert replay.status_code == 410
    assert not [k for k in mem_storage.store if k.startswith("tryon-check/")]


async def test_body_photo_from_today_is_checked_too(
    api: httpx.AsyncClient,
    sm: SM,
    mem_storage: MemoryStorageProvider,
    accent_on: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """security 19.10 M-3: у человека 2.0 фото тела через `/wardrobe/model/photo` («Сегодня»,
    профиль) проходит ту же проверку: с чужими людьми снимок моделью не становится."""
    monkeypatch.setattr(get_settings(), "wardrobe_enabled", True)
    _checker(BodyCheck(ok=False, reasons=("many",)))
    uid = await _user(sm, "+79990080041")
    files = {"photo": ("me.jpg", _jpeg(), "image/jpeg")}
    r = await api.post("/wardrobe/model/photo", headers=_auth(uid), files=files)
    assert r.status_code == 422 and r.json()["error"] == "photo_check_failed"
    async with sm() as s:
        u = await s.get(User, uid)
        assert u is not None and u.tryon_model_key is None
    _checker(BodyCheck(ok=True))
    ok = await api.post("/wardrobe/model/photo", headers=_auth(uid), files=files)
    assert ok.status_code == 200, ok.text


@pytest.mark.parametrize("reasons", [("many",), ("crop",), ()])
async def test_anyway_only_for_soft_reasons(
    api: httpx.AsyncClient, sm: SM, accent_on: None, reasons: tuple[str, ...]
) -> None:
    """«Всё равно использовать» — только dark, mirror, cover (§2.3 п. 5, security 19.10 L-1):
    без человека или с чужими людьми — никогда, обрезанное и отказ без причин — тоже."""
    _checker(BodyCheck(ok=False, reasons=reasons))
    uid = await _user(sm, f"+7999008007{len(reasons)}")
    files = {"photo": ("me.jpg", _jpeg(), "image/jpeg")}
    for _ in range(3):
        body = (await api.post("/onboarding/photo", headers=_auth(uid), files=files)).json()
        assert body["allow_anyway"] is False and body["check_id"] is None


async def _ready_for_tryon(
    sm: SM, storage: MemoryStorageProvider, phone: str
) -> tuple[int, list[int]]:
    ids = await _catalog(sm, storage, WARDROBE)
    await storage.put("tryon-model/me.jpg", _jpeg(), "image/jpeg")
    uid = await _user(
        sm,
        phone,
        tryon_model_key="tryon-model/me.jpg",
        onboarding_state={"step": "photo", "deck_ids": ids},
    )
    async with sm() as s, s.begin():
        for pid in ids:
            s.add(ShopFavorite(user_id=uid, product_id=pid, saved_price=2990))
    return uid, ids


async def test_tryon_starts_once_and_moves_to_wait(
    api: httpx.AsyncClient,
    sm: SM,
    mem_storage: MemoryStorageProvider,
    accent_on: None,
    onb_enqueued: list[tuple[int, int, list[list[object]]]],
) -> None:
    uid, ids = await _ready_for_tryon(sm, mem_storage, "+79990080008")
    r = await api.post("/onboarding/tryon", headers=_auth(uid))
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["status"] == "queued" and body["look_id"] and body["all_hearted"] is True
    assert len(onb_enqueued) == 1
    _uid, look_id, members = onb_enqueued[0]
    slots = [m[0] for m in members]
    assert {"TOP", "BOTTOM"} <= set(slots) and len(members) <= 3
    assert {int(str(m[1])) for m in members} <= set(ids)
    async with sm() as s:
        look = await s.get(Look, look_id)
        assert look is not None and look.kind == "onboarding"
        u = await s.get(User, uid)
        assert u is not None and (u.onboarding_state or {})["step"] == "wait"
    again = (await api.post("/onboarding/tryon", headers=_auth(uid))).json()
    assert again["look_id"] == look_id and len(onb_enqueued) == 1  # идемпотентно

    # Готовый кадр — шаг раскрытия: выводится из статуса примерки, в состояние его не пишут.
    state = (await api.get("/onboarding/state", headers=_auth(uid))).json()
    assert (state["step"], state["poll_after_ms"] is not None) == ("wait", True)
    # Кадр готов, видео ещё снимается — всё ещё ожидание, опрос идёт (владелец 26.10: видео —
    # эффект входа, раскрытие ждёт его).
    async with sm() as s, s.begin():
        look = await s.get(Look, look_id)
        assert look is not None
        look.render_state = "ready"
        look.video_state = "rendering"
    state = (await api.get("/onboarding/state", headers=_auth(uid))).json()
    assert state["step"] == "wait" and state["poll_after_ms"] is not None
    async with sm() as s, s.begin():
        look = await s.get(Look, look_id)
        assert look is not None
        look.video_state = "ready"
    state = (await api.get("/onboarding/state", headers=_auth(uid))).json()
    assert (state["step"], state["poll_after_ms"]) == ("reveal", None)


async def test_used_grant_gives_no_render(
    api: httpx.AsyncClient,
    sm: SM,
    mem_storage: MemoryStorageProvider,
    accent_on: None,
    onb_enqueued: list[tuple[int, int, list[list[object]]]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Номер уже проходил вход (удалил аккаунт и вернулся) — второй бесплатной примерки нет."""
    monkeypatch.setattr(get_settings(), "phone_hash_salt", "s" * 32)
    uid, _ids = await _ready_for_tryon(sm, mem_storage, "+79990080009")
    async with sm() as s, s.begin():
        assert await free_grants.claim(s, get_settings(), phone="+79990080009", kind="onboarding")
    body = (await api.post("/onboarding/tryon", headers=_auth(uid))).json()
    assert (body["reason"], body["look_id"]) == ("grant_used", None)
    assert onb_enqueued == []


async def test_failed_tryon_retries_twice_without_a_new_grant(
    api: httpx.AsyncClient,
    sm: SM,
    mem_storage: MemoryStorageProvider,
    accent_on: None,
    onb_enqueued: list[tuple[int, int, list[list[object]]]],
) -> None:
    uid, _ids = await _ready_for_tryon(sm, mem_storage, "+79990080010")
    look_id = (await api.post("/onboarding/tryon", headers=_auth(uid))).json()["look_id"]
    for attempt in (1, 2):
        async with sm() as s, s.begin():
            look = await s.get(Look, look_id)
            assert look is not None
            look.render_state = "failed"
        body = (await api.post("/onboarding/tryon", headers=_auth(uid))).json()
        assert (body["status"], body["attempts"]) == ("queued", attempt)
    async with sm() as s, s.begin():
        look = await s.get(Look, look_id)
        assert look is not None
        look.render_state = "failed"
    body = (await api.post("/onboarding/tryon", headers=_auth(uid))).json()
    assert (body["status"], body["can_retry"]) == ("failed", False)
    assert len(onb_enqueued) == 3  # первый запуск и два повтора


async def test_stuck_tryon_is_a_failure_and_retry_keeps_the_composition(
    api: httpx.AsyncClient,
    sm: SM,
    mem_storage: MemoryStorageProvider,
    accent_on: None,
    onb_enqueued: list[tuple[int, int, list[list[object]]]],
) -> None:
    """tester 19.10 M-2, M-4: примерка без движения 30 минут — сбой с повтором, шаг остаётся
    «ожиданием», повтор ставит тот же состав, а не пустой список."""
    uid, _ids = await _ready_for_tryon(sm, mem_storage, "+79990080031")
    first = (await api.post("/onboarding/tryon", headers=_auth(uid))).json()
    look_id = first["look_id"]
    members = onb_enqueued[0][2]
    async with sm() as s, s.begin():
        await s.execute(
            update(Look)
            .where(Look.id == look_id)
            .values(updated_at=datetime.now(UTC) - timedelta(minutes=40))
        )
    state = (await api.get("/onboarding/state", headers=_auth(uid))).json()
    assert state["tryon"]["status"] == "failed" and state["tryon"]["can_retry"] is True
    assert state["step"] == "wait"  # с правом на повтор — ещё не раскрытие
    again = (await api.post("/onboarding/tryon", headers=_auth(uid))).json()
    assert (again["status"], again["attempts"]) == ("queued", 1)
    assert len(onb_enqueued) == 2 and onb_enqueued[1][2] == members


async def test_deck_skips_cards_already_decided(
    api: httpx.AsyncClient, sm: SM, mem_storage: MemoryStorageProvider, accent_on: None
) -> None:
    """Возобновление входа: уже отмеченные и отброшенные карточки второй раз не показываются."""
    uid, ids = await _ready_for_tryon(sm, mem_storage, "+79990080032")
    deck = (await api.get("/onboarding/deck", headers=_auth(uid))).json()
    assert all(card["id"] not in ids for card in deck)  # все карточки колоды уже с сердцем


async def test_no_body_photo_no_tryon(
    api: httpx.AsyncClient, sm: SM, accent_on: None, onb_enqueued: list[Any]
) -> None:
    uid = await _user(sm, "+79990080011", tryon_model_key="models/m.jpg")
    body = (await api.post("/onboarding/tryon", headers=_auth(uid))).json()
    assert body["reason"] == "no_photo" and onb_enqueued == []


class _Fashn:
    def __init__(self) -> None:
        self.calls = 0

    async def run(self, *, garment: bytes, model: bytes, **_: object) -> bytes:
        self.calls += 1
        return _jpeg((10 * self.calls, 10, 10))


async def test_worker_renders_two_on_her_and_writes_onboarding_usage(
    sm: SM, mem_storage: MemoryStorageProvider, accent_on: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.workers import look_tryon as chain
    from app.workers import onboarding as worker

    async def _quiet(*_a: object, **_k: object) -> None:
        return None

    monkeypatch.setattr(manager, "send_to_user", _quiet)
    videos: list[int] = []

    async def _video(user_id: int, look_id: int) -> None:
        videos.append(look_id)

    monkeypatch.setattr(worker.enqueue, "enqueue_look_video", _video)
    fashn = _Fashn()
    monkeypatch.setattr(chain, "make_tryon_provider", lambda _s: fashn)
    monkeypatch.setattr(worker, "SessionFactory", sm)
    monkeypatch.setattr(chain, "SessionFactory", sm)
    uid, ids = await _ready_for_tryon(sm, mem_storage, "+79990080012")
    async with sm() as s, s.begin():
        look = Look(user_id=uid, kind="onboarding", render_state="queued")
        s.add(look)
        await s.flush()
        look_id = look.id
    members = [["TOP", ids[0]], ["BOTTOM", ids[1]], ["OUTERWEAR", ids[2]]]
    await worker.process_onboarding_tryon(mem_storage, uid, look_id, members)
    assert fashn.calls == 2  # две вещи на ней, верхний слой — пэкшотом в полосе
    async with sm() as s:
        look = await s.get(Look, look_id)
        assert look is not None and look.render_state == "ready" and look.tryon_result_key
        items = (await s.scalars(select(LookItem).where(LookItem.look_id == look_id))).all()
        assert len(items) == 3
        wardrobe = (await s.scalars(select(WardrobeItem).where(WardrobeItem.user_id == uid))).all()
        assert {w.shop_product_id for w in wardrobe} == set(ids)
        usage = (await s.scalars(select(FeatureUsage).where(FeatureUsage.ref_id == look_id))).all()
    assert [(u.feature, u.part, u.funding, u.credits) for u in usage] == [
        ("onboarding_look", "onboarding", "free", 3)
    ] * 2
    assert videos == [look_id]  # видео первого образа поставлено (владелец 19.10)
    async with sm() as s:
        look = await s.get(Look, look_id)
        assert look is not None and look.video_state == "queued"


async def test_worker_without_photo_gives_up_and_returns_the_grant(
    sm: SM, mem_storage: MemoryStorageProvider, accent_on: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.workers import onboarding as worker

    monkeypatch.setattr(get_settings(), "phone_hash_salt", "s" * 32)
    monkeypatch.setattr(worker, "SessionFactory", sm)
    uid = await _user(sm, "+79990080013", tryon_model_key=None)
    async with sm() as s, s.begin():
        assert await free_grants.claim(s, get_settings(), phone="+79990080013", kind="onboarding")
        look = Look(user_id=uid, kind="onboarding", render_state="queued")
        s.add(look)
        await s.flush()
        look_id = look.id
    await worker.process_onboarding_tryon(mem_storage, uid, look_id, [])
    async with sm() as s:
        look = await s.get(Look, look_id)
        assert look is not None and look.render_state == "failed"
        assert not await free_grants.was_granted(
            s, get_settings(), phone="+79990080013", kind="onboarding"
        )


async def test_complete_sets_version_3(api: httpx.AsyncClient, sm: SM, accent_on: None) -> None:
    uid = await _user(sm, "+79990080014")
    me = (await api.get("/users/me", headers=_auth(uid))).json()
    assert me["features"]["onboarding2_required"] is True
    assert (await api.post("/onboarding/complete", headers=_auth(uid))).status_code == 204
    me = (await api.get("/users/me", headers=_auth(uid))).json()
    assert me["features"]["onboarding2_required"] is False
    async with sm() as s:
        u = await s.get(User, uid)
        assert u is not None and u.onboarding_version == 3


def test_check_parse_keeps_only_the_closed_list_and_clamps_boxes() -> None:
    """Ответ модели — данные: чужие причины отбрасываются, рамки зажимаются в [0, 1], пустой ответ
    — проверки не было (снимок принимается, а не роняет вход)."""
    from app.services import body_photo_check as bpc

    parsed = bpc.parse(
        {
            "ok": True,  # противоречит причинам — побеждают причины
            "reasons": ["cover", "age", None, "dark"],
            "boxes": [{"x": -0.5, "y": 0.2, "w": 2, "h": 0.3}, {"x": 0.1}, "junk"],
        }
    )
    assert (parsed.ok, parsed.reasons) == (False, ("cover", "dark"))
    assert parsed.boxes == ({"x": 0.0, "y": 0.2, "w": 1.0, "h": 0.3},)
    assert bpc.parse({"ok": True, "reasons": [], "boxes": []}) == bpc.BodyCheck(ok=True)
    assert bpc.parse(None).check == "skipped"


class _Video:
    def __init__(self, *, fail: bool = False, ready_after: int = 0) -> None:
        self.submits = 0
        self.fetches = 0
        self.fail = fail
        self.ready_after = ready_after

    async def submit(self, *, image: bytes, mime: str) -> str:
        self.submits += 1
        return "job-1"

    async def fetch(self, job_id: str) -> bytes | None:
        from app.services.tryon import TryOnError

        self.fetches += 1
        if self.fail:
            raise TryOnError()
        return b"mp4" if self.fetches > self.ready_after else None


async def _onboarding_look_with_frame(
    sm: SM, storage: MemoryStorageProvider, phone: str
) -> tuple[int, int]:
    await storage.put("tryon/onb.jpg", _jpeg(), "image/jpeg")
    uid = await _user(sm, phone, tryon_model_key="tryon-model/me.jpg")
    async with sm() as s, s.begin():
        look = Look(
            user_id=uid,
            kind="onboarding",
            render_state="ready",
            tryon_result_key="tryon/onb.jpg",
            video_state="queued",
        )
        s.add(look)
        await s.flush()
        return uid, look.id


async def test_video_lands_in_private_storage_with_usage_before_call(
    sm: SM, mem_storage: MemoryStorageProvider, accent_on: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    from fakeredis.aioredis import FakeRedis

    from app.workers import look_video

    monkeypatch.setattr(look_video, "SessionFactory", sm)
    uid, look_id = await _onboarding_look_with_frame(sm, mem_storage, "+79990080015")
    video = _Video()
    await look_video.process_look_video(
        mem_storage, FakeRedis(decode_responses=True), video, uid, look_id, poll_sec=0
    )
    async with sm() as s:
        look = await s.get(Look, look_id)
        assert look is not None and look.video_state == "ready"
        assert (
            str(look.video_key).startswith("tryon-video/") and look.video_key in mem_storage.store
        )
        usage = (await s.scalars(select(FeatureUsage).where(FeatureUsage.ref_id == look_id))).all()
    assert [(u.feature, u.part, u.funding, u.credits) for u in usage] == [
        ("onboarding_video", "video", "free", 3)
    ]


async def test_video_retry_continues_the_same_job_without_paying_again(
    sm: SM, mem_storage: MemoryStorageProvider, accent_on: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """id задачи fashn пишется ДО опроса: повтор после обрыва продолжает опрос (architect 11)."""
    from fakeredis.aioredis import FakeRedis

    from app.workers import look_video

    monkeypatch.setattr(look_video, "SessionFactory", sm)
    uid, look_id = await _onboarding_look_with_frame(sm, mem_storage, "+79990080016")
    redis = FakeRedis(decode_responses=True)
    slow = _Video(ready_after=100)
    await look_video.process_look_video(
        mem_storage, redis, slow, uid, look_id, poll_sec=0, budget_sec=0.01
    )
    await look_video.process_look_video(mem_storage, redis, _Video(), uid, look_id, poll_sec=0)
    assert slow.submits == 1
    async with sm() as s:
        look = await s.get(Look, look_id)
        assert look is not None and look.video_state == "ready"
        usage = (await s.scalars(select(FeatureUsage).where(FeatureUsage.ref_id == look_id))).all()
    assert len(usage) == 1  # второй прогон не платит


async def test_video_switch_off_and_provider_failure(
    sm: SM, mem_storage: MemoryStorageProvider, accent_on: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.workers import look_video

    monkeypatch.setattr(look_video, "SessionFactory", sm)
    uid, look_id = await _onboarding_look_with_frame(sm, mem_storage, "+79990080017")
    await look_video.process_look_video(
        mem_storage, None, _Video(fail=True), uid, look_id, poll_sec=0
    )
    async with sm() as s:
        look = await s.get(Look, look_id)
        assert look is not None and look.video_state == "failed" and look.video_key is None
    monkeypatch.setattr(get_settings(), "onboarding_video_enabled", False)
    await look_video.process_look_video(mem_storage, None, _Video(), uid, look_id, poll_sec=0)
    async with sm() as s:
        look = await s.get(Look, look_id)
        assert look is not None and look.video_state == "off"
