"""D-138 (draft): инструментовка расхода — журнал `feature_usage` и «упёрлись в лимит».

Что здесь заперто (06 §2.6, BA-гейт 02 §5 AC-8/10/11/12):

1. **Детект пишется только при реальном вызове** — без согласия ни события, ни строки.
2. **429 → одна строка на (человек, фича, день)**, сколько бы отказов ни было.
3. **402 «кончились примерки» — тоже «упёрлись»**, только в пожизненную квоту (`tryon_feed`).
4. **Проглоченный кап отрисовки образа дня** до обработчика ошибок не доходит — строка всё равно
   есть (пишет `_enqueue_renders`).
5. **Воркер пишет вызовы, а не удачные шаги**: полная цепочка — `len(plan)`, упавший у
   провайдера шаг — считается, шаг без вещи — нет; `daily_look` и `tryon_look` различаются.
6. **Показ образа дня идемпотентен**: два POST — одна строка на образ.
"""

from __future__ import annotations

import io
from datetime import UTC, datetime

import httpx
import pytest
from PIL import Image
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.api.deps import get_vision_detect_provider
from app.core.config import get_settings
from app.core.security import create_access_token
from app.main import app
from app.models.analytics_event import AnalyticsEvent
from app.models.feature_quota_hit import FeatureQuotaHit
from app.models.feature_usage import FeatureUsage
from app.models.look import Look
from app.models.user import User
from app.services import fashn_credits, quota_hits
from app.services.storage import MemoryStorageProvider
from app.services.vision_detect import VisionDetection
from app.workers import look_tryon as look_tryon_worker


def _auth(user_id: int) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_access_token(user_id)}"}


def _jpeg() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (120, 90), (90, 130, 150)).save(buf, "JPEG")
    return buf.getvalue()


async def _user(sm: async_sessionmaker[AsyncSession], phone: str, **kw: object) -> int:
    async with sm() as s, s.begin():
        u = User(phone=phone, district="Хамовники", **kw)
        s.add(u)
        await s.flush()
        return u.id


async def _usage_rows(sm: async_sessionmaker, feature: str) -> list[FeatureUsage]:
    async with sm() as s:
        return list(
            (
                await s.scalars(
                    select(FeatureUsage)
                    .where(FeatureUsage.feature == feature)
                    .order_by(FeatureUsage.id)
                )
            ).all()
        )


async def _hits(sm: async_sessionmaker) -> list[tuple[int, str, object]]:
    async with sm() as s:
        rows = (
            await s.execute(
                select(FeatureQuotaHit.user_id, FeatureQuotaHit.feature, FeatureQuotaHit.hit_on)
            )
        ).all()
        return [(int(u), str(f), d) for u, f, d in rows]


class _Provider:
    def __init__(self) -> None:
        self.calls = 0

    async def detect(self, **_: object) -> VisionDetection:
        self.calls += 1
        return VisionDetection(group_key="TOPS", title="Топ")


@pytest.fixture
def enable_wardrobe(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_settings(), "wardrobe_enabled", True)


# ── /vision/detect ───────────────────────────────────────────────────────────────────────────


async def _detect(api: httpx.AsyncClient, uid: int) -> httpx.Response:
    return await api.post(
        "/vision/detect",
        headers=_auth(uid),
        files={"photo": ("x.jpg", _jpeg(), "image/jpeg")},
        data={"flow": "feed"},
    )


@pytest.mark.asyncio
async def test_детект_пишет_событие_и_журнал_только_при_вызове(
    api: httpx.AsyncClient, sm: async_sessionmaker
) -> None:
    # AC-8: три вызова → три строки; событие без session_id (такие живут вечно).
    prov = _Provider()
    app.dependency_overrides[get_vision_detect_provider] = lambda: prov
    uid = await _user(sm, "+79997770101", trans_border_consent=True)
    for _ in range(3):
        assert (await _detect(api, uid)).status_code == 200
    assert prov.calls == 3
    rows = await _usage_rows(sm, "vision_detect")
    assert len(rows) == 3 and all(r.user_id == uid and r.calls == 1 for r in rows)
    async with sm() as s:
        events = (
            await s.execute(
                select(AnalyticsEvent.session_id).where(
                    AnalyticsEvent.event_type == "vision_detect"
                )
            )
        ).all()
    assert len(events) == 3 and all(e[0] is None for e in events)

    # Без согласия — ни вызова, ни строки: фото не покидает РФ, платить не за что.
    quiet = await _user(sm, "+79997770102", trans_border_consent=False)
    assert (await _detect(api, quiet)).status_code == 200
    assert prov.calls == 3
    assert len(await _usage_rows(sm, "vision_detect")) == 3


@pytest.mark.asyncio
async def test_429_детекта_одна_строка_в_день(
    api: httpx.AsyncClient, sm: async_sessionmaker, monkeypatch: pytest.MonkeyPatch
) -> None:
    # AC-11: два отказа в один день → одна строка (user, detect, сегодня по Москве).
    monkeypatch.setattr(get_settings(), "vision_detect_max_per_day", 1)
    app.dependency_overrides[get_vision_detect_provider] = lambda: _Provider()
    uid = await _user(sm, "+79997770103", trans_border_consent=True)
    assert (await _detect(api, uid)).status_code == 200
    assert await _hits(sm) == []
    second = await _detect(api, uid)
    assert second.status_code == 429 and second.json()["error"] == "vision_detect_quota_exceeded"
    assert (await _detect(api, uid)).status_code == 429
    hits = await _hits(sm)
    assert hits == [(uid, "detect", quota_hits.msk_today())]


# ── 402: кончились примерки ──────────────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_402_примерки_это_упёрлись_в_пожизненную_квоту(
    api: httpx.AsyncClient,
    sm: async_sessionmaker,
    mem_storage: MemoryStorageProvider,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.models.category import Category
    from app.models.enums import ItemStatus
    from app.models.item import Item

    monkeypatch.setattr(get_settings(), "tryon_welcome_credits", 0)
    uid = await _user(sm, "+79997770104", trans_border_consent=True)
    async with sm() as s, s.begin():
        cat = Category(key="DRESSES_HOOK", name="Платья", base_price_points=9, group_key="DRESSES")
        s.add(cat)
        await s.flush()
        item = Item(
            owner_id=uid,
            category_id=cat.id,
            photos=["items/garment.jpg"],
            title="Платье",
            status=ItemStatus.ACTIVE,
            price_points=9,
            district="Москва",
        )
        s.add(item)
        await s.flush()
        item_id = item.id
    mem_storage.store["items/garment.jpg"] = _jpeg()
    r = await api.post(
        "/tryon",
        data={"item_id": str(item_id)},
        files={"file": ("me.jpg", _jpeg(), "image/jpeg")},
        headers=_auth(uid),
    )
    assert r.status_code == 402 and r.json()["error"] == "tryon_no_credits"
    assert await _hits(sm) == [(uid, "tryon_feed", quota_hits.msk_today())]


@pytest.mark.asyncio
async def test_ручная_корректировка_не_пишет_упёрлись(
    sm: async_sessionmaker, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Ревью 14 W-5: модератор списал через `adjust` больше баланса → 402 ему, а НЕ строка
    # «упёрлись» человеку, который ни в какой paywall не упирался. `user_id` в `NoCredits`
    # несёт только `spend()`.
    from app.services import billing_service

    monkeypatch.setattr(get_settings(), "tryon_welcome_credits", 0)
    uid = await _user(sm, "+79997770111")
    with pytest.raises(billing_service.NoCredits) as adjust_exc:
        await billing_service.admin_adjust(
            sm, get_settings(), user_id=uid, amount=-5, ticket="t-1", moderator_id=None
        )
    assert adjust_exc.value.user_id is None
    with pytest.raises(billing_service.NoCredits) as spend_exc:
        await billing_service.spend(sm, get_settings(), uid, "req-1")
    assert spend_exc.value.user_id == uid and spend_exc.value.feature == "tryon_feed"


@pytest.mark.asyncio
async def test_429_гардероба_и_образа_идут_через_обработчик(
    api: httpx.AsyncClient,
    sm: async_sessionmaker,
    enable_wardrobe: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Ревью 14 N-10: путь `_enforce_day_bucket` → обработчик ошибок → строка для `wardrobe_add`
    # и `tryon_look_day` (до этого покрыты были только detect, 402 и проглоченный daily_look).
    monkeypatch.setattr(get_settings(), "wardrobe_own_uploads_max_per_day", 1)
    monkeypatch.setattr(get_settings(), "look_tryon_daily_cap", 1)
    uid = await _user(sm, "+79997770112", trans_border_consent=True)
    await _add_wardrobe(api, uid, "TOPS")
    second = await api.post(
        "/wardrobe/items",
        headers=_auth(uid),
        files={"photo": ("x.jpg", _jpeg(), "image/jpeg")},
        data={"group_key": "TOPS"},
    )
    assert second.status_code == 429 and second.json()["error"] == "wardrobe_upload_quota_exceeded"
    # Кап цепочек стоит ДО поиска образа: первый вызов тратит бакет и падает дальше по пути
    # (образа нет), второй — 429 по капу.
    files = {"file": ("me.jpg", _jpeg(), "image/jpeg")}
    first = await api.post("/wardrobe/looks/999999/tryon", files=files, headers=_auth(uid))
    assert first.status_code != 429, first.text
    capped = await api.post("/wardrobe/looks/999999/tryon", files=files, headers=_auth(uid))
    assert capped.status_code == 429 and capped.json()["error"] == "look_tryon_quota_exceeded"
    today = quota_hits.msk_today()
    assert sorted(await _hits(sm)) == [(uid, "tryon_look_day", today), (uid, "wardrobe_add", today)]


# ── проглоченный кап отрисовки образа дня ────────────────────────────────────────────────────


async def _add_wardrobe(api: httpx.AsyncClient, uid: int, group: str) -> None:
    r = await api.post(
        "/wardrobe/items",
        headers=_auth(uid),
        files={"photo": ("x.jpg", _jpeg(), "image/jpeg")},
        data={"group_key": group},
    )
    assert r.status_code == 201, r.text


@pytest.mark.asyncio
async def test_проглоченный_кап_рендера_всё_равно_в_журнале(
    api: httpx.AsyncClient,
    sm: async_sessionmaker,
    enable_wardrobe: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # AC-12: `DailyLookRenderQuotaExceeded` гасится в `_enqueue_renders` и наружу не выходит —
    # строка «упёрлись» пишется там же. Кап 0: первое же открытие упирается.
    monkeypatch.setattr(get_settings(), "daily_look_renders_max_per_day", 0)
    uid = await _user(sm, "+79997770105")
    await _add_wardrobe(api, uid, "TOPS")
    await _add_wardrobe(api, uid, "TOPS")
    await _add_wardrobe(api, uid, "BOTTOMS")
    r = await api.get("/wardrobe/daily", headers=_auth(uid))
    assert r.status_code == 200, r.text
    assert r.json()["tryon_quota_reached"] is True, "кап не сработал — проверять нечего"
    assert await _hits(sm) == [(uid, "daily_look", quota_hits.msk_today())]
    # Повторное открытие в тот же день — та же одна строка.
    await api.get("/wardrobe/daily", headers=_auth(uid))
    assert len(await _hits(sm)) == 1


# ── показ образа дня ─────────────────────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_показ_образа_дня_идемпотентен(
    api: httpx.AsyncClient, sm: async_sessionmaker, enable_wardrobe: None
) -> None:
    uid = await _user(sm, "+79997770106")
    today = datetime.now(UTC).date()
    async with sm() as s, s.begin():
        today_look = Look(
            user_id=uid, daily_on=today, kind="daily", tryon_result_key="tryon/ready.jpg"
        )
        saved = Look(user_id=uid, title="мой")  # сохранённый образ — не образ дня
        s.add_all([today_look, saved])
        await s.flush()
        look_id = today_look.id
    assert (await api.post("/wardrobe/daily/revealed", headers=_auth(uid))).status_code == 204
    assert (await api.post("/wardrobe/daily/revealed", headers=_auth(uid))).status_code == 204
    rows = await _usage_rows(sm, "daily_look_revealed")
    assert [(r.ref_id, r.calls, r.user_id) for r in rows] == [(look_id, 0, uid)]
    async with sm() as s:
        u = await s.get(User, uid)
        assert u is not None and u.daily_look_revealed_on == today


@pytest.mark.asyncio
async def test_показ_образа_дня_параллельно_одна_строка(
    api: httpx.AsyncClient, sm: async_sessionmaker, enable_wardrobe: None
) -> None:
    # Ревью 14 N-6: read-then-insert инвариант не держал — два параллельных POST давали две
    # строки. Теперь partial unique index + `ON CONFLICT DO NOTHING`.
    import asyncio

    uid = await _user(sm, "+79997770113")
    today = datetime.now(UTC).date()
    async with sm() as s, s.begin():
        look = Look(user_id=uid, daily_on=today, kind="daily", tryon_result_key="tryon/ready.jpg")
        s.add(look)
        await s.flush()
        look_id = look.id
    r1, r2 = await asyncio.gather(
        api.post("/wardrobe/daily/revealed", headers=_auth(uid)),
        api.post("/wardrobe/daily/revealed", headers=_auth(uid)),
    )
    assert (r1.status_code, r2.status_code) == (204, 204)
    rows = await _usage_rows(sm, "daily_look_revealed")
    assert [(r.ref_id, r.calls) for r in rows] == [(look_id, 0)]


# ── воркер цепочки ───────────────────────────────────────────────────────────────────────────


def _plan(*slots: str) -> list[dict[str, object]]:
    return [
        {"wardrobe_item_id": i + 1, "slot": s, "fashn_category": "tops", "garment_key": f"g-{s}"}
        for i, s in enumerate(slots)
    ]


async def _look(sm: async_sessionmaker, uid: int) -> int:
    async with sm() as s, s.begin():
        look = Look(user_id=uid)
        s.add(look)
        await s.flush()
        return look.id


@pytest.mark.asyncio
async def test_воркер_пишет_полную_цепочку_по_виду(sm: async_sessionmaker) -> None:
    uid = await _user(sm, "+79997770107", trans_border_consent=True)
    look_id = await _look(sm, uid)
    storage = MemoryStorageProvider()
    storage.store["body.jpg"] = b"body"
    storage.store["g-BOTTOM"] = b"g1"
    storage.store["g-TOP"] = b"g2"
    await look_tryon_worker.process_look_tryon(
        sm,
        storage,
        user_id=uid,
        look_id=look_id,
        body_key="body.jpg",
        plan=_plan("BOTTOM", "TOP"),
        charge="",
        kind="daily_look",
    )
    # Волна 0 SWAP 2.0 (§2.1): строка на КАЖДЫЙ вызов, с кредитами режима и частью бюджета.
    rows = await _usage_rows(sm, "daily_look")
    assert [(r.user_id, r.calls, r.ref_id) for r in rows] == [(uid, 1, look_id), (uid, 1, look_id)]
    credits = fashn_credits.credits_for(None, get_settings())
    assert all(
        (r.provider, r.credits, r.part, r.funding) == ("fashn", credits, "look", "free")
        and r.cost_usd_micro == fashn_credits.cost_usd_micro(credits, get_settings())
        for r in rows
    )
    assert await _usage_rows(sm, "tryon_look") == []

    # По умолчанию — ручная примерка.
    look2 = await _look(sm, uid)
    storage.store["body2.jpg"] = b"body"
    await look_tryon_worker.process_look_tryon(
        sm,
        storage,
        user_id=uid,
        look_id=look2,
        body_key="body2.jpg",
        plan=_plan("TOP"),
        charge="",
    )
    rows = await _usage_rows(sm, "tryon_look")
    assert [(r.calls, r.ref_id) for r in rows] == [(1, look2)]


@pytest.mark.asyncio
async def test_воркер_считает_вызовы_а_не_удачные_шаги(sm: async_sessionmaker) -> None:
    # Второй шаг падает на чтении вещи ДО провайдера — вызов один, а не два.
    uid = await _user(sm, "+79997770108", trans_border_consent=True)
    look_id = await _look(sm, uid)
    storage = MemoryStorageProvider()
    storage.store["body.jpg"] = b"body"
    storage.store["g-BOTTOM"] = b"g1"  # g-TOP отсутствует
    await look_tryon_worker.process_look_tryon(
        sm,
        storage,
        user_id=uid,
        look_id=look_id,
        body_key="body.jpg",
        plan=_plan("BOTTOM", "TOP"),
        charge="",
    )
    rows = await _usage_rows(sm, "tryon_look")
    assert [(r.calls, r.ref_id) for r in rows] == [(1, look_id)]


@pytest.mark.asyncio
async def test_воркер_пишет_и_при_отозванном_согласии(sm: async_sessionmaker) -> None:
    # stale: согласие сняли между шагами — кадр выброшен, но вызов провайдеру уже был.
    uid = await _user(sm, "+79997770109", trans_border_consent=True)
    look_id = await _look(sm, uid)
    storage = MemoryStorageProvider()
    storage.store["body.jpg"] = b"body"
    storage.store["g-BOTTOM"] = b"g1"
    storage.store["g-TOP"] = b"g2"
    real = look_tryon_worker._render_still_permitted
    seen = {"n": 0}

    async def flaky(sm_: async_sessionmaker, user_id: int, body_key: str) -> bool:
        seen["n"] += 1
        if seen["n"] >= 2:
            async with sm_() as s, s.begin():
                u = await s.get(User, user_id)
                assert u is not None
                u.trans_border_consent = False
        return await real(sm_, user_id, body_key)

    look_tryon_worker._render_still_permitted = flaky  # type: ignore[assignment]
    try:
        await look_tryon_worker.process_look_tryon(
            sm,
            storage,
            user_id=uid,
            look_id=look_id,
            body_key="body.jpg",
            plan=_plan("BOTTOM", "TOP"),
            charge="",
        )
    finally:
        look_tryon_worker._render_still_permitted = real  # type: ignore[assignment]
    rows = await _usage_rows(sm, "tryon_look")
    assert [(r.calls, r.ref_id) for r in rows] == [(1, look_id)]
    async with sm() as s:
        look = await s.get(Look, look_id)
        assert look is not None and look.tryon_result_key is None  # кадра нет — а расход есть


@pytest.mark.asyncio
async def test_журнал_пишется_и_при_вылете_цепочки(
    sm: async_sessionmaker, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Ревью 14 W-7: `_record_usage` в `finally` — БД упала между шагами (или CancelledError по
    # job_timeout) после первого вызова провайдера: цепочка вылетает, а строка с calls=1 есть.
    uid = await _user(sm, "+79997770114", trans_border_consent=True)
    look_id = await _look(sm, uid)
    storage = MemoryStorageProvider()
    storage.store["body.jpg"] = b"body"
    storage.store["g-BOTTOM"] = b"g1"
    storage.store["g-TOP"] = b"g2"
    real = look_tryon_worker._render_still_permitted
    seen = {"n": 0}

    async def boom(sm_: async_sessionmaker, user_id: int, body_key: str) -> bool:
        seen["n"] += 1
        if seen["n"] >= 2:
            raise RuntimeError("БД упала между шагами")
        return await real(sm_, user_id, body_key)

    monkeypatch.setattr(look_tryon_worker, "_render_still_permitted", boom)
    # Внешняя обёртка `process_look_tryon` ловит BaseException, компенсирует и не пробрасывает
    # (аудит 2.5) — наружу тихо; проверяем именно журнал.
    await look_tryon_worker.process_look_tryon(
        sm,
        storage,
        user_id=uid,
        look_id=look_id,
        body_key="body.jpg",
        plan=_plan("BOTTOM", "TOP"),
        charge="",
    )
    rows = await _usage_rows(sm, "tryon_look")
    assert [(r.calls, r.ref_id) for r in rows] == [(1, look_id)]
    assert "body.jpg" not in storage.store  # delete-after-fetch тоже отработал


@pytest.mark.asyncio
async def test_сбой_журнала_не_роняет_цепочку(
    sm: async_sessionmaker, monkeypatch: pytest.MonkeyPatch
) -> None:
    uid = await _user(sm, "+79997770110", trans_border_consent=True)
    look_id = await _look(sm, uid)
    storage = MemoryStorageProvider()
    storage.store["body.jpg"] = b"body"
    storage.store["g-TOP"] = b"g"

    class Boom(FeatureUsage):  # конструктор, который падает
        def __init__(self, **_: object) -> None:
            raise RuntimeError("журнал недоступен")

    monkeypatch.setattr(look_tryon_worker, "FeatureUsage", Boom)
    await look_tryon_worker.process_look_tryon(
        sm,
        storage,
        user_id=uid,
        look_id=look_id,
        body_key="body.jpg",
        plan=_plan("TOP"),
        charge="",
    )
    async with sm() as s:
        look = await s.get(Look, look_id)
        assert look is not None and look.tryon_result_key is not None  # кадр сохранён
        n = await s.scalar(select(func.count()).select_from(FeatureUsage))
        assert n == 0


@pytest.mark.asyncio
async def test_строка_расхода_пишется_до_вызова_и_переживает_отмену(
    sm: async_sessionmaker, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Волна 0 SWAP 2.0 (§2.1, урок 2026-08-25): редеплой или `CancelledError` посреди вызова
    fashn — кредит уже списан провайдером. Строка расхода пишется ДО вызова, поэтому отмена её
    не теряет, и досверка в `finally` не пишет вторую."""
    import asyncio

    uid = await _user(sm, "+79997770119", trans_border_consent=True)
    look_id = await _look(sm, uid)
    storage = MemoryStorageProvider()
    storage.store["body.jpg"] = b"body"
    storage.store["g-BOTTOM"] = b"g1"

    class _Hangs:
        async def run(self, **_: object) -> bytes:
            raise asyncio.CancelledError

    monkeypatch.setattr(look_tryon_worker, "make_tryon_provider", lambda _s: _Hangs())
    with pytest.raises(asyncio.CancelledError):
        await look_tryon_worker._process_look_tryon(
            sm,
            storage,
            user_id=uid,
            look_id=look_id,
            body_key="body.jpg",
            plan=_plan("BOTTOM"),
            charge="spend:abc",
        )
    rows = await _usage_rows(sm, "tryon_look")
    assert [(r.calls, r.funding) for r in rows] == [(1, "d55")]
