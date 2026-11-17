"""SWAP 2.0, волна 3, шаг 5 (`14-wave3-spec.md` 5.2–5.9): примерка одной вещи фоном и деньги.

- идемпотентность по `req_id` — одно списание;
- порядок оплаты: под знак (раз на номер) → бюджет `tryon` → D-55 TRYON → 402; у платных под знак
  идёт в `tryon`;
- возврат: бюджет компенсирующей строкой, бесплатная под знак — маркером не больше двух раз,
  D-55 — в кошелёк, откуда списали; предохранитель — без списания; пересборка бюджета без гонки;
- результат: `Look(kind='tryon')`, строка Шкафа, `TryOnResult`; скип примеренной не пишется;
- свип зависших возвращает; «Удалить моё фото» чистит фото и кадры, образы целы;
- приветственный грант D-55 новым — 0.
"""

from __future__ import annotations

import io
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
import pytest_asyncio
from PIL import Image
from redis.asyncio import Redis
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.api.deps import get_tryon_saved_enqueuer
from app.core.config import get_settings
from app.core.security import create_access_token
from app.main import app
from app.models.category import Category
from app.models.enums import (
    CreditWallet,
    ShopNetwork,
    ShopPlacement,
    ShopProductStatus,
    TryonCreditType,
    WardrobeSourceType,
)
from app.models.feature_usage import FeatureUsage
from app.models.look import Look
from app.models.new_accent import AccessPeriod
from app.models.shop import ShopProduct, ShopStore, ShopSwipeLeft
from app.models.tryon_credit import TryonCredit
from app.models.tryon_result import TryOnResult
from app.models.user import User
from app.models.wardrobe_item import WardrobeItem
from app.services import (
    billing_service,
    budget,
    free_grants,
    presence,
    push_copy,
    push_service,
    tryon_saved,
)
from app.services.storage import MemoryStorageProvider
from app.workers import look_tryon as chain

SM = async_sessionmaker[AsyncSession]
PRESET_S = "models/s.jpg"


def _looks_total(home: dict[str, Any]) -> int:
    """`looks_total` из ответа «Шкафа 2.0», где бы он ни лежал."""
    if "looks_total" in home:
        return int(home["looks_total"])
    for v in home.values():
        if isinstance(v, dict) and "looks_total" in v:
            return int(v["looks_total"])
    raise AssertionError("looks_total не найден")


def _auth(uid: int) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_access_token(uid)}"}


def _jpeg() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (64, 80), (200, 60, 60)).save(buf, "JPEG")
    return buf.getvalue()


@pytest.fixture(autouse=True)
def _flags(monkeypatch: pytest.MonkeyPatch) -> None:
    s = get_settings()
    monkeypatch.setattr(s, "shop_feed_enabled", True)
    monkeypatch.setattr(s, "wardrobe_enabled", True)
    monkeypatch.setattr(s, "phone_hash_salt", "test-salt")
    # Один вызов на часть: и под знак, и `tryon` у бесплатного — по 2 кредита (balanced = 2).
    monkeypatch.setattr(s, "tryon_generation_mode_preset", "balanced")


@pytest_asyncio.fixture
async def jobs(api: httpx.AsyncClient) -> AsyncIterator[list[tuple[Any, ...]]]:
    got: list[tuple[Any, ...]] = []

    async def _enqueue(*args: Any) -> None:
        got.append(args)

    app.dependency_overrides[get_tryon_saved_enqueuer] = lambda: _enqueue
    yield got


@pytest_asyncio.fixture
async def vk(monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[Redis]:
    """Valkey воркера (бюджет, предохранитель) — клиент этого цикла событий."""
    r = Redis.from_url(get_settings().redis_url, decode_responses=True)
    monkeypatch.setattr(chain, "_budget_redis", r)
    await r.delete(chain.BREAKER_KEY, chain.BREAKER_USERS_KEY)
    yield r
    await r.delete(chain.BREAKER_KEY, chain.BREAKER_USERS_KEY)
    await r.aclose()


class _Ok:
    async def run(self, **_: Any) -> bytes:
        return _jpeg()


class _Down:
    async def run(self, **_: Any) -> bytes:
        raise RuntimeError("fashn down")


async def _user(sm: SM, phone: str, **kw: Any) -> int:
    async with sm() as s, s.begin():
        u = User(phone=phone, city="Казань", **{"size_top": "APPAREL_44", **kw})
        s.add(u)
        await s.flush()
        return u.id


async def _product(sm: SM, storage: MemoryStorageProvider, *, group: str = "DRESSES") -> int:
    async with sm() as s, s.begin():
        cat = await s.scalar(select(Category).where(Category.key == f"{group}_{group}"))
        if cat is None:
            s.add(Category(key=f"{group}_{group}", name=group, group_key=group))
        st = await s.scalar(select(ShopStore).where(ShopStore.connector_key == "admitad_a"))
        if st is None:
            st = ShopStore(
                connector_key="admitad_a",
                network=ShopNetwork.ADMITAD,
                ready_for_feed=True,
                external_id="1",
                name="SELA",
                placement=ShopPlacement.MAIN,
                enabled=True,
            )
            s.add(st)
            await s.flush()
        n = await s.scalar(select(func.count()).select_from(ShopProduct)) or 0
        key = f"shop/{st.id}/p{n}/0.jpg"
        await storage.put(key, _jpeg(), "image/jpeg")
        src = f"https://cdn.example/p{n}.jpg"
        p = ShopProduct(
            store_id=st.id,
            external_key=f"p{n}",
            title="Платье",
            category_key=f"{group}_{group}",
            price=4990,
            pictures=[{"src": src, "preview_key": key}],
            out_url="https://ad.example/g/?subid={subid}",
            status=ShopProductStatus.ACTIVE,
            available=True,
            frame_analysis={
                "v": 1,
                "order": [src],
                "confidence": 0.9,
                "frames": {src: {"packshot_fit": 3, "tryon_fit": 3}},
            },
        )
        s.add(p)
        await s.flush()
        return p.id


async def _post(
    api: httpx.AsyncClient, uid: int, pid: int, surface: str = "feed", req: str | None = None
) -> httpx.Response:
    return await api.post(
        "/tryon/saved",
        headers=_auth(uid),
        json={
            "req_id": req or str(uuid.uuid4()),
            "target": {"product_id": pid},
            "surface": surface,
        },
    )


async def _run(sm: SM, storage: MemoryStorageProvider, vk: Redis, job: tuple[Any, ...]) -> None:
    await chain.run_tryon_saved({"storage": storage, "redis": vk, "sm": sm}, *job)


async def _wallet(sm: SM, uid: int, amount: int, key: str) -> None:
    async with sm() as s, s.begin():
        s.add(
            TryonCredit(
                user_id=uid,
                wallet=CreditWallet.TRYON,
                type=TryonCreditType.ADMIN_ADJUST,
                amount=amount,
                idempotency_key=key,
            )
        )


# ── Порядок оплаты и идемпотентность ──────────────────────────────────────────────────────────


async def test_ladder_sign_then_budget_then_d55_then_402(
    api: httpx.AsyncClient,
    sm: SM,
    mem_storage: MemoryStorageProvider,
    jobs: list[tuple[Any, ...]],
    vk: Redis,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(chain, "make_tryon_provider", lambda _s: _Ok())
    await mem_storage.put(PRESET_S, _jpeg(), "image/jpeg")
    uid = await _user(sm, "+79990096001")
    pid = await _product(sm, mem_storage)

    req = str(uuid.uuid4())
    first = await _post(api, uid, pid, "stars", req)
    assert first.status_code == 202, first.text
    assert first.json()["funding"] == "free" and first.json()["state"] == "queued"
    again = await _post(api, uid, pid, "stars", req)
    assert again.status_code == 200 and again.json()["look_id"] == first.json()["look_id"]
    assert len(jobs) == 1  # повтор ничего не поставил и не списал
    await _run(sm, mem_storage, vk, jobs[-1])

    # Каждая ступень — другая вещь: ту же на той же фигуре второй раз не примеряем (26.10).
    second = await _post(api, uid, await _product(sm, mem_storage), "stars")
    assert second.status_code == 202 and second.json()["funding"] == "budget"
    await _run(sm, mem_storage, vk, jobs[-1])

    # SPEC-2, шаг 5: у бесплатной две примерки за 30 дней — вторая тоже из бюджета.
    more = await _post(api, uid, await _product(sm, mem_storage), "feed")
    assert more.status_code == 202 and more.json()["funding"] == "budget"
    await _run(sm, mem_storage, vk, jobs[-1])

    third = await _product(sm, mem_storage)
    broke = await _post(api, uid, third, "feed")
    assert broke.status_code == 402  # приветственного гранта нет, кошелёк пуст

    await _wallet(sm, uid, 1, "adj-1")
    paid = await _post(api, uid, third, "feed")
    assert paid.status_code == 202 and paid.json()["funding"] == "d55"
    assert jobs[-1][4].startswith("spend:tryon:")  # кошелёк в токене списания


async def test_paid_plan_has_no_free_sign_and_uses_tryon(
    api: httpx.AsyncClient, sm: SM, mem_storage: MemoryStorageProvider, jobs: list[Any]
) -> None:
    uid = await _user(sm, "+79990096002")
    now = datetime.now(UTC)
    async with sm() as s, s.begin():
        s.add(
            AccessPeriod(
                user_id=uid,
                plan="basic",
                starts_at=now - timedelta(days=1),
                ends_at=now + timedelta(days=29),
                source="payment",
            )
        )
    pid = await _product(sm, mem_storage)
    r = await _post(api, uid, pid, "stars")
    assert r.status_code == 202 and r.json()["funding"] == "budget"
    assert jobs[-1][5]["part"] == "tryon"


async def test_sign_grant_is_once_per_number(
    api: httpx.AsyncClient, sm: SM, mem_storage: MemoryStorageProvider, jobs: list[Any]
) -> None:
    """Перерегистрация на тот же номер: бюджет новый, маркер прежний — бесплатной нет."""
    uid = await _user(sm, "+79990096003")
    async with sm() as s, s.begin():
        await free_grants.claim(s, get_settings(), phone="+79990096003", kind="tryon_sign")
    pid = await _product(sm, mem_storage)
    r = await _post(api, uid, pid, "stars")
    assert r.status_code == 202 and r.json()["funding"] == "budget"


# ── Входные проверки ──────────────────────────────────────────────────────────────────────────


async def test_gates_before_any_charge(
    api: httpx.AsyncClient,
    sm: SM,
    mem_storage: MemoryStorageProvider,
    jobs: list[Any],
    vk: Redis,
) -> None:
    pid = await _product(sm, mem_storage)
    bag = await _product(sm, mem_storage, group="BAGS")
    nobody = await _user(sm, "+79990096004", size_top=None)
    assert (await _post(api, nobody, pid)).json()["error"] == "model_required"
    own = await _user(sm, "+79990096005", tryon_model_key="tryon-models/own.jpg")
    assert (await _post(api, own, pid)).status_code == 403  # своё фото без согласия
    uid = await _user(sm, "+79990096006")
    assert (await _post(api, uid, bag)).status_code == 422
    await vk.set(chain.saved_lock_key(uid), "77")
    busy = await _post(api, uid, pid)
    assert busy.status_code == 429 and busy.json()["details"] == {"look_id": 77}
    await vk.delete(chain.saved_lock_key(uid))
    await vk.set(chain.BREAKER_KEY, chain.BREAKER_FAILS)
    await vk.sadd(chain.BREAKER_USERS_KEY, "1")  # type: ignore[misc]
    # Серия сбоев одного человека предохранитель не открывает (гейты 21.10, L-6 / L-4).
    assert (await _post(api, uid, bag)).status_code == 422
    await vk.sadd(chain.BREAKER_USERS_KEY, "2", "3")  # type: ignore[misc]
    assert (await _post(api, uid, pid)).status_code == 503  # предохранитель
    async with sm() as s:
        assert await s.scalar(select(func.count()).select_from(Look)) == 0
        assert await s.scalar(select(func.count()).select_from(FeatureUsage)) == 0
    assert jobs == []


# ── Результат, сигналы, восстановление ────────────────────────────────────────────────────────


async def test_result_is_a_tryon_look_with_wardrobe_row_and_result(
    api: httpx.AsyncClient,
    sm: SM,
    mem_storage: MemoryStorageProvider,
    jobs: list[tuple[Any, ...]],
    vk: Redis,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(chain, "make_tryon_provider", lambda _s: _Ok())
    await mem_storage.put(PRESET_S, _jpeg(), "image/jpeg")
    uid = await _user(sm, "+79990096007")
    pid = await _product(sm, mem_storage)
    r = await _post(api, uid, pid)
    look_id = r.json()["look_id"]
    assert r.json()["word"] == "платье" and r.json()["store"] == "SELA"
    assert r.json()["on_you"] == "в платье"  # «ты в платье SELA», а не винительный (25.10)
    assert tryon_saved._on_you("BOTTOMS_SKIRTS") == "в юбке"
    await _run(sm, mem_storage, vk, jobs[-1])
    assert await vk.get(chain.saved_lock_key(uid)) is None  # лок снят своей цепочкой

    async with sm() as s:
        look = await s.get(Look, look_id)
        assert look is not None and look.kind == "tryon" and look.render_state == "ready"
        wi = await s.scalar(
            select(WardrobeItem).where(
                WardrobeItem.user_id == uid, WardrobeItem.shop_product_id == pid
            )
        )
        assert wi is not None and wi.source_type == WardrobeSourceType.SHOP_PRODUCT
        assert await s.scalar(
            select(func.count())
            .select_from(TryOnResult)
            .where(TryOnResult.user_id == uid, TryOnResult.shop_product_id == pid)
        )
    h = _auth(uid)
    pend = (await api.get("/tryon/saved/pending", headers=h)).json()
    assert [p["look_id"] for p in pend] == [look_id] and pend[0]["result_url"]
    assert (await api.post(f"/tryon/saved/{look_id}/seen", headers=h)).status_code == 204
    assert (await api.get("/tryon/saved/pending", headers=h)).json() == []

    # Пролистнутая примеренная — не отказ; крестик — отказ.
    await api.post(f"/shop/products/{pid}/skip", headers=h, json={"gesture": "scroll"})
    async with sm() as s:
        assert not await s.scalar(select(func.count()).select_from(ShopSwipeLeft))
    await api.post(f"/shop/products/{pid}/skip", headers=h, json={"gesture": "dismiss"})
    async with sm() as s:
        assert await s.scalar(select(func.count()).select_from(ShopSwipeLeft)) == 1


async def test_same_item_on_same_figure_is_not_tried_twice(
    api: httpx.AsyncClient,
    sm: SM,
    mem_storage: MemoryStorageProvider,
    jobs: list[tuple[Any, ...]],
    vk: Redis,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Владелец 26.10: три тапа «Примерить» на одну вещь давали три платных примерки и три образа.
    Вторая — та же примерка (идущая или готовая), без списания и без нового образа."""
    monkeypatch.setattr(chain, "make_tryon_provider", lambda _s: _Ok())
    await mem_storage.put(PRESET_S, _jpeg(), "image/jpeg")
    uid = await _user(sm, "+79990096017")
    pid = await _product(sm, mem_storage)
    first = (await _post(api, uid, pid)).json()
    running = (await _post(api, uid, pid)).json()  # ещё идёт — та же, а не «уже примеряю»
    assert running["look_id"] == first["look_id"] and running["reused"] is True
    assert len(jobs) == 1
    await _run(sm, mem_storage, vk, jobs[-1])
    again = await _post(api, uid, pid)
    assert again.status_code == 200, again.text
    body = again.json()
    assert body["look_id"] == first["look_id"] and body["reused"] is True
    assert body["state"] == "ready" and body["funding"] is None
    assert len(jobs) == 1
    async with sm() as s:
        n = await s.scalar(
            select(func.count()).select_from(Look).where(Look.user_id == uid, Look.kind == "tryon")
        )
    assert n == 1


async def test_lock_is_released_with_the_workers_bytes_client(
    api: httpx.AsyncClient,
    sm: SM,
    mem_storage: MemoryStorageProvider,
    jobs: list[tuple[Any, ...]],
    vk: Redis,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Коннект ARQ отдаёт байты: лок, поставленный API строкой, всё равно снимается своей
    цепочкой — иначе следующая примерка 15 минут ловила бы 429 (смоук на деве 21.10)."""
    monkeypatch.setattr(chain, "make_tryon_provider", lambda _s: _Ok())
    await mem_storage.put(PRESET_S, _jpeg(), "image/jpeg")
    uid = await _user(sm, "+79990096017")
    pid = await _product(sm, mem_storage)
    assert (await _post(api, uid, pid)).status_code == 202
    raw = Redis.from_url(get_settings().redis_url)  # без decode_responses, как у ARQ
    try:
        assert await raw.get(chain.saved_lock_key(uid)) is not None
        await chain.run_tryon_saved({"storage": mem_storage, "redis": raw, "sm": sm}, *jobs[-1])
        assert await raw.get(chain.saved_lock_key(uid)) is None
    finally:
        await raw.aclose()
    # Следующая вещь запускается сразу, без 429 (бюджет потрачен — платит кошелёк D-55).
    await _wallet(sm, uid, 1, "lock-bytes")
    pid2 = await _product(sm, mem_storage)
    assert (await _post(api, uid, pid2)).status_code == 202


# ── Возвраты ──────────────────────────────────────────────────────────────────────────────────


async def test_failed_sign_tryon_is_refunded_at_most_twice(
    api: httpx.AsyncClient,
    sm: SM,
    mem_storage: MemoryStorageProvider,
    jobs: list[tuple[Any, ...]],
    vk: Redis,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(chain, "make_tryon_provider", lambda _s: _Down())
    await mem_storage.put(PRESET_S, _jpeg(), "image/jpeg")
    phone = "+79990096008"
    uid = await _user(sm, phone)
    pid = await _product(sm, mem_storage)
    s_ = get_settings()
    for attempt in range(3):
        r = await _post(api, uid, pid, "stars")
        assert r.json()["funding"] == ("free" if attempt < 3 else "budget"), attempt
        job = jobs[-1]
        await _run(sm, mem_storage, vk, job)
        ctx = job[5]
        async with sm() as s:
            spent = await budget.spent_in_db(
                s, user_id=uid, period_key=ctx["period_key"], part="tryon_sign"
            )
            granted = await free_grants.was_granted(s, s_, phone=phone, kind="tryon_sign")
        assert spent == 0  # компенсирующая строка обнулила списание
        assert await vk.get(budget.budget_key(uid, ctx["period_key"], "tryon_sign")) in (None, "0")
        assert granted is (attempt >= 2)  # после двух возвратов маркер остаётся занятым
    # Третья попытка отработала на маркере, вернувшемся во второй раз; четвёртой бесплатной нет.
    assert (await _post(api, uid, pid, "stars")).json()["funding"] == "budget"


async def test_d55_refund_goes_back_to_the_tryon_wallet(sm: SM) -> None:
    uid = await _user(sm, "+79990096009")
    await _wallet(sm, uid, 1, "adj-2")
    s = get_settings()
    key = uuid.uuid4().hex
    await billing_service.spend(sm, s, uid, key, CreditWallet.TRYON)
    async with sm() as ss, ss.begin():
        look = Look(user_id=uid, kind="tryon", render_state="queued")
        ss.add(look)
        await ss.flush()
        look_id = look.id
    await chain._refund(sm, uid, look_id, chain.spend_token(CreditWallet.TRYON, key))
    await chain._refund(sm, uid, look_id, chain.spend_token(CreditWallet.TRYON, key))  # идемп.
    assert await billing_service.get_balance(sm, s, uid, CreditWallet.TRYON) == 1
    assert await billing_service.get_balance(sm, s, uid, CreditWallet.LOOK) == 0
    assert chain._spent_from("spend:abc") == (CreditWallet.LOOK, "abc")  # старые токены — LOOK


async def test_forced_rebuild_never_erases_a_parallel_take(
    sm: SM, vk: Redis, monkeypatch: pytest.MonkeyPatch
) -> None:
    """L-1: пока пересборка читает журнал, чужая цепочка списала — `EXEC` обрывается."""
    key = budget.budget_key(1, "life", "tryon")
    await vk.set(key, 4)

    async def _racing(*_a: Any, **_k: Any) -> int:
        await vk.incrby(key, 2)  # параллельное списание, ещё не в журнале
        return 0

    monkeypatch.setattr(budget, "spent_in_db", _racing)
    await budget._rebuild(vk, sm, key, user_id=1, period_key="life", part="tryon", force=True)
    assert int(await vk.get(key) or 0) == 6
    await vk.delete(key)


async def test_sweep_fails_stuck_and_returns_the_grant(
    api: httpx.AsyncClient,
    sm: SM,
    mem_storage: MemoryStorageProvider,
    jobs: list[tuple[Any, ...]],
    vk: Redis,
) -> None:
    phone = "+79990096010"
    uid = await _user(sm, phone)
    pid = await _product(sm, mem_storage)
    r = await _post(api, uid, pid, "stars")
    look_id = r.json()["look_id"]
    async with sm() as s, s.begin():
        await s.execute(
            update(Look)
            .where(Look.id == look_id)
            .values(updated_at=datetime.now(UTC) - timedelta(hours=1))
        )
    assert await chain.sweep_stuck_tryon_saved({"sm": sm, "redis": vk}) == 1
    async with sm() as s:
        look = await s.get(Look, look_id)
        assert look is not None and look.render_state == "failed"
        assert not await free_grants.was_granted(s, get_settings(), phone=phone, kind="tryon_sign")


async def test_a_failed_and_refunded_run_is_never_revived(
    api: httpx.AsyncClient,
    sm: SM,
    mem_storage: MemoryStorageProvider,
    jobs: list[tuple[Any, ...]],
    vk: Redis,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Гейты 21.10 (security M-1, tester M-8): свип вернул деньги и пометил «не вышло», а задача
    потом всё же запустилась (очередь стояла, ARQ повторил после отмены) — кадра нет, провайдер
    не зовётся, лок снят."""
    calls: list[int] = []

    class _Count:
        async def run(self, **_: Any) -> bytes:
            calls.append(1)
            return _jpeg()

    monkeypatch.setattr(chain, "make_tryon_provider", lambda _s: _Count())
    await mem_storage.put(PRESET_S, _jpeg(), "image/jpeg")
    uid = await _user(sm, "+79990096018")
    pid = await _product(sm, mem_storage)
    look_id = (await _post(api, uid, pid)).json()["look_id"]
    async with sm() as s, s.begin():
        await s.execute(
            update(Look)
            .where(Look.id == look_id)
            .values(updated_at=datetime.now(UTC) - timedelta(hours=1))
        )
    assert await chain.sweep_stuck_tryon_saved({"sm": sm, "redis": vk}) == 1
    await _run(sm, mem_storage, vk, jobs[-1])
    async with sm() as s:
        look = await s.get(Look, look_id)
        assert look is not None and look.render_state == "failed" and look.tryon_result_key is None
    assert calls == []
    assert await vk.get(chain.saved_lock_key(uid)) is None
    # И на полке «Образы» пустой проваленной примерки нет (гейт tester 21.10, M-7).
    shelf = (await api.get("/wardrobe/looks", headers=_auth(uid))).json()
    assert look_id not in [lk["id"] for lk in shelf]
    # И счётчик «Все N ›» в Шкафу её не считает (гейт tester 21.10, L-A).
    home = (await api.get("/wardrobe/home", headers=_auth(uid))).json()
    assert _looks_total(home) == len(shelf)


async def test_a_failed_run_sends_no_push_and_waits_in_pending(
    api: httpx.AsyncClient,
    sm: SM,
    mem_storage: MemoryStorageProvider,
    jobs: list[tuple[Any, ...]],
    vk: Redis,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Гейт tester 21.10 (M-9; ux-гейт волны 3, п. 4): у фоновой примерки пуша о сбое нет —
    «Не получилось примерить» встаёт вставкой в ленте, когда она вернётся (`pending`); показали —
    больше не возвращается."""
    pushed: list[str] = []

    async def fake_notify(_sm: Any, **kw: Any) -> push_service.NotifyResult:
        pushed.append(str(kw.get("event_type")))
        return push_service.NotifyResult(sent=1)

    monkeypatch.setattr(push_service, "notify", fake_notify)
    monkeypatch.setattr(chain, "make_tryon_provider", lambda _s: _Down())
    await mem_storage.put(PRESET_S, _jpeg(), "image/jpeg")
    uid = await _user(sm, "+79990096019")
    pid = await _product(sm, mem_storage)
    look_id = (await _post(api, uid, pid)).json()["look_id"]
    await _run(sm, mem_storage, vk, jobs[-1])
    assert "look:tryon_failed" not in pushed
    pend = (await api.get("/tryon/saved/pending", headers=_auth(uid))).json()
    assert [(r["look_id"], r["state"]) for r in pend] == [(look_id, "failed")]
    assert (await api.post(f"/tryon/saved/{look_id}/seen", headers=_auth(uid))).status_code == 204
    assert (await api.get("/tryon/saved/pending", headers=_auth(uid))).json() == []


async def test_an_old_deck_swipe_on_a_tried_item_is_still_a_refusal(
    api: httpx.AsyncClient, sm: SM, mem_storage: MemoryStorageProvider
) -> None:
    """Гейт tester 21.10 (L-3): «примеряла — не отказ» только для пролистывания (`scroll`).
    Свайп колоды 1.x жеста не шлёт — это явный отказ, его пишем."""
    uid = await _user(sm, "+79990096020")
    pid = await _product(sm, mem_storage)
    async with sm() as s, s.begin():
        s.add(TryOnResult(user_id=uid, shop_product_id=pid, result_key="tryon/x.jpg"))
    r = await api.post(f"/shop/products/{pid}/skip", headers=_auth(uid))
    assert r.status_code in (200, 204)
    async with sm() as s:
        rows = await s.scalar(
            select(func.count()).select_from(ShopSwipeLeft).where(ShopSwipeLeft.user_id == uid)
        )
    assert rows == 1


# ── Фото, пуш, грант ──────────────────────────────────────────────────────────────────────────


async def test_delete_own_photo_wipes_frames_but_keeps_looks(
    api: httpx.AsyncClient, sm: SM, mem_storage: MemoryStorageProvider
) -> None:
    own = "tryon-models/own.jpg"
    frame = "tryon/frame-own.jpg"
    preset_frame = "tryon/frame-preset.jpg"
    for k in (own, frame, preset_frame):
        await mem_storage.put(k, _jpeg(), "image/jpeg")
    uid = await _user(sm, "+79990096011", tryon_model_key=own, trans_border_consent=True)
    async with sm() as s, s.begin():
        a = Look(user_id=uid, kind="tryon", tryon_result_key=frame, rendered_on_preset=False)
        b = Look(user_id=uid, kind="daily", tryon_result_key=preset_frame, rendered_on_preset=True)
        s.add_all([a, b])
        await s.flush()
        s.add(TryOnResult(user_id=uid, result_key=frame))
        ids = (a.id, b.id)
    r = await api.delete("/wardrobe/model", headers=_auth(uid))
    assert r.status_code == 200
    assert own not in mem_storage.store and frame not in mem_storage.store
    assert preset_frame in mem_storage.store  # готовая фигура — не её тело
    async with sm() as s:
        a2, b2 = await s.get(Look, ids[0]), await s.get(Look, ids[1])
        assert a2 is not None and a2.tryon_result_key is None  # образ цел, кадра нет
        assert b2 is not None and b2.tryon_result_key == preset_frame
        u = await s.get(User, uid)
        assert u is not None and u.tryon_model_key == PRESET_S  # готовая по размеру
        assert not await s.scalar(select(func.count()).select_from(TryOnResult))


async def test_presence_and_push_copy(vk: Redis) -> None:
    await presence.mark(vk, 501)
    assert await presence.active(vk, [501, 502]) == {501}
    await presence.clear(vk, 501)
    assert await presence.active(vk, [501]) == set()
    copy = push_copy.copy_for("look:tryon_saved_ready")
    assert (copy.title, copy.body) == ("Примерка готова", "Посмотри, как сидит на тебе.")


async def test_new_accounts_get_no_welcome_tryons(sm: SM) -> None:
    uid = await _user(sm, "+79990096012")
    assert await billing_service.get_balance(sm, get_settings(), uid, CreditWallet.TRYON) == 0


async def test_photo_deleted_mid_chain_stops_with_refund(
    api: httpx.AsyncClient,
    sm: SM,
    mem_storage: MemoryStorageProvider,
    jobs: list[tuple[Any, ...]],
    vk: Redis,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """ux 20.10: «Удалить моё фото» останавливает идущую примерку с возвратом; кадр её тела, что
    успел нарисоваться, не сохраняется."""
    own = "tryon-models/own-mid.jpg"
    await mem_storage.put(own, _jpeg(), "image/jpeg")
    uid = await _user(sm, "+79990096013", tryon_model_key=own, trans_border_consent=True)
    pid = await _product(sm, mem_storage)

    class _DeletedWhileRunning:
        async def run(self, **_: Any) -> bytes:
            await vk.set(chain.FORGOTTEN_KEY.format(key=own), "1")
            return _jpeg()

    monkeypatch.setattr(chain, "make_tryon_provider", lambda _s: _DeletedWhileRunning())
    r = await _post(api, uid, pid)
    look_id = r.json()["look_id"]
    job = jobs[-1]
    before = set(mem_storage.store)
    await _run(sm, mem_storage, vk, job)
    async with sm() as s:
        look = await s.get(Look, look_id)
        assert look is not None and look.render_state == "failed"
        assert look.tryon_result_key is None
        spent = await budget.spent_in_db(
            s, user_id=uid, period_key=job[5]["period_key"], part="tryon"
        )
    assert spent == 0  # возврат компенсирующей строкой
    assert {k for k in set(mem_storage.store) - before if k.startswith("tryon/")} == set()


async def test_photo_deleted_right_after_the_frame_is_written_still_wipes_it(
    api: httpx.AsyncClient,
    sm: SM,
    mem_storage: MemoryStorageProvider,
    jobs: list[tuple[Any, ...]],
    vk: Redis,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Гейты 21.10 (security L-2 / tester L-7): метка «фото удалено» пришла после последней
    проверки, но до конца записи — воркер перепроверяет после записи и стирает свой кадр с
    возвратом."""
    own = "tryon-models/own-late.jpg"
    await mem_storage.put(own, _jpeg(), "image/jpeg")
    uid = await _user(sm, "+79990096021", tryon_model_key=own, trans_border_consent=True)
    pid = await _product(sm, mem_storage)
    monkeypatch.setattr(chain, "make_tryon_provider", lambda _s: _Ok())
    real = chain._body_forgotten
    calls = {"n": 0}

    async def late(key: str) -> bool:
        calls["n"] += 1
        if calls["n"] == 3:  # шаг, перед записью — нет; после записи — уже да
            await vk.set(chain.FORGOTTEN_KEY.format(key=own), "1")
        return await real(key)

    monkeypatch.setattr(chain, "_body_forgotten", late)
    look_id = (await _post(api, uid, pid)).json()["look_id"]
    job = jobs[-1]
    before = set(mem_storage.store)
    await _run(sm, mem_storage, vk, job)
    assert calls["n"] == 3  # шаг, перед записью и после — сработала именно проверка после записи
    async with sm() as s:
        look = await s.get(Look, look_id)
        assert look is not None and look.render_state == "failed" and look.tryon_result_key is None
        spent = await budget.spent_in_db(
            s, user_id=uid, period_key=job[5]["period_key"], part="tryon"
        )
    assert spent == 0
    assert {k for k in set(mem_storage.store) - before if k.startswith("tryon/")} == set()


async def test_delete_photo_wipes_frames_on_it_even_after_switching_to_a_preset(
    api: httpx.AsyncClient, sm: SM, mem_storage: MemoryStorageProvider
) -> None:
    """Гейт tester 21.10 (L-7): фигура уже готовая, а кадры на её прежнем фото живы — «Удалить
    моё фото» стирает и их (legal 20.10: на них её тело)."""
    uid = await _user(sm, "+79990096022", tryon_model_key=PRESET_S)
    await mem_storage.put("tryon/own-old.jpg", _jpeg(), "image/jpeg")
    async with sm() as s, s.begin():
        lk = Look(
            user_id=uid,
            kind="tryon",
            render_state="ready",
            tryon_result_key="tryon/own-old.jpg",
            rendered_on_preset=False,
        )
        s.add(lk)
        await s.flush()
        look_id = lk.id
    assert (await api.delete("/wardrobe/model", headers=_auth(uid))).status_code == 200
    async with sm() as s:
        look = await s.get(Look, look_id)
        assert look is not None and look.tryon_result_key is None
    assert "tryon/own-old.jpg" not in mem_storage.store


async def test_enqueue_failure_refunds_and_does_not_come_back_from_pending(
    api: httpx.AsyncClient, sm: SM, mem_storage: MemoryStorageProvider
) -> None:
    """Очередь не приняла задачу: 503, списанное вернулось, и вставкой «Не получилось» эта
    примерка потом не встаёт — ошибку она уже видела (гейт tester 21.10, L-B)."""

    async def _down(*_a: Any, **_k: Any) -> None:
        raise RuntimeError("queue down")

    app.dependency_overrides[get_tryon_saved_enqueuer] = lambda: _down
    uid = await _user(sm, "+79990096023")
    pid = await _product(sm, mem_storage)
    r = await _post(api, uid, pid)
    assert r.status_code == 503 and r.json()["error"] == "tryon_enqueue_failed"
    assert (await api.get("/tryon/saved/pending", headers=_auth(uid))).json() == []
    async with sm() as s:
        failed = await s.scalar(
            select(func.count())
            .select_from(Look)
            .where(Look.user_id == uid, Look.render_state == "failed")
        )
    assert failed == 1


# ── SPEC-2, шаг 12: образ Нити «На мне» ───────────────────────────────────────────────────────


async def _nit_answer(sm: SM, storage: MemoryStorageProvider, uid: int, looks: int = 2) -> int:
    """Готовый ответ Нити с образами из её вещей (верх и низ в каждом)."""
    from app.models.new_accent import StylistMessage

    async with sm() as s, s.begin():
        payload_looks = []
        for n in range(looks):
            members = []
            for slot, group in (("TOP", "TOPS"), ("BOTTOM", "BOTTOMS")):
                key = f"wardrobe/{uid}/{n}-{slot}.jpg"
                await storage.put(key, _jpeg(), "image/jpeg")
                wi = WardrobeItem(
                    user_id=uid,
                    source_type=WardrobeSourceType.OWN,
                    original_photo_key=key,
                    group_key=group,
                    category_key=f"{group}_{group}",
                )
                s.add(wi)
                await s.flush()
                members.append({"slot": slot, "role": "own", "wid": wi.id, "word": "вещь"})
            payload_looks.append({"n": n, "members": members})
        row = StylistMessage(
            user_id=uid,
            author_kind="nit",
            kind="look",
            status="done",
            text="Вот пара вариантов.",
            payload={"looks": payload_looks},
        )
        s.add(row)
        await s.flush()
        return row.id


async def _on_me(api: httpx.AsyncClient, uid: int, answer_id: int, n: int) -> httpx.Response:
    return await api.post(f"/stylist/messages/{answer_id}/looks/{n}/on-me", headers=_auth(uid))


async def _nit_look(api: httpx.AsyncClient, uid: int, n: int) -> dict[str, Any]:
    thread = (await api.get("/stylist/thread", headers=_auth(uid))).json()
    return dict(thread["messages"][-1]["looks"][n])


async def test_nit_look_on_me_spends_the_free_week_once(
    api: httpx.AsyncClient,
    sm: SM,
    mem_storage: MemoryStorageProvider,
    jobs: list[tuple[Any, ...]],
    vk: Redis,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(chain, "make_tryon_provider", lambda _s: _Ok())
    await mem_storage.put(PRESET_S, _jpeg(), "image/jpeg")
    phone = "+79990096101"
    uid = await _user(sm, phone)
    answer = await _nit_answer(sm, mem_storage, uid)
    assert (await _nit_look(api, uid, 0))["on_me"] is None

    first = await _on_me(api, uid, answer, 0)
    assert first.status_code == 202, first.text
    assert first.json()["look"]["on_me"] == "pending"
    again = await _on_me(api, uid, answer, 0)  # второй тап вторую отрисовку не ставит
    assert again.status_code == 202 and len(jobs) == 1
    assert jobs[0][6] == "stylist" and len(jobs[0][3]) == 2  # верх и низ одним образом

    # Образ не на полке, пока его не отметили: Шкаф его не показывает.
    home = (await api.get("/wardrobe/home", headers=_auth(uid))).json()
    assert _looks_total(home) == 0

    await _run(sm, mem_storage, vk, jobs[0])
    look = await _nit_look(api, uid, 0)
    assert look["on_me"] == "ready" and look["on_me_url"]
    # Готовый кадр потратил образ недели: второй образ ответа уже не примерить.
    more = await _on_me(api, uid, answer, 1)
    assert more.status_code == 402 and more.json()["error"] == "stylist_on_me_limit"
    assert more.json()["details"]["next_at"] is not None
    assert len(jobs) == 1

    # ♥ кладёт на полку тот же образ, уже с кадром.
    liked = await api.post(f"/stylist/messages/{answer}/looks/0/like", headers=_auth(uid))
    assert liked.status_code == 200, liked.text
    async with sm() as s:
        shelf = await s.get(Look, liked.json()["look"]["look_id"])
        assert shelf is not None and shelf.hidden_at is None and shelf.tryon_result_key
        assert shelf.reaction == "like"


async def test_nit_look_on_me_failure_costs_nothing_and_returns_the_tile(
    api: httpx.AsyncClient,
    sm: SM,
    mem_storage: MemoryStorageProvider,
    jobs: list[tuple[Any, ...]],
    vk: Redis,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(chain, "make_tryon_provider", lambda _s: _Down())
    await mem_storage.put(PRESET_S, _jpeg(), "image/jpeg")
    uid = await _user(sm, "+79990096102")
    answer = await _nit_answer(sm, mem_storage, uid)
    assert (await _on_me(api, uid, answer, 0)).status_code == 202
    await _run(sm, mem_storage, vk, jobs[-1])
    assert (await _nit_look(api, uid, 0))["on_me"] is None  # плитка снова раскладкой

    # Сбой неделю не потратил: можно ещё раз, и другой образ тоже.
    monkeypatch.setattr(chain, "make_tryon_provider", lambda _s: _Ok())
    retry = await _on_me(api, uid, answer, 0)
    assert retry.status_code == 202 and len(jobs) == 2
    await _run(sm, mem_storage, vk, jobs[-1])
    assert (await _nit_look(api, uid, 0))["on_me"] == "ready"


async def test_nit_look_on_me_paid_takes_the_look_budget_and_pro_auto_is_capped(
    api: httpx.AsyncClient,
    sm: SM,
    mem_storage: MemoryStorageProvider,
    jobs: list[tuple[Any, ...]],
    vk: Redis,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.services.stylist import on_me

    class _OkLook(_Ok):
        async def run_look(self, **_: Any) -> bytes:  # образ одним запросом, как в бою
            return _jpeg()

    monkeypatch.setattr(chain, "make_tryon_provider", lambda _s: _OkLook())
    await mem_storage.put(PRESET_S, _jpeg(), "image/jpeg")
    uid = await _user(sm, "+79990096103")
    now = datetime.now(UTC)
    async with sm() as s, s.begin():
        s.add(
            AccessPeriod(
                user_id=uid,
                plan="pro",
                starts_at=now - timedelta(days=1),
                ends_at=now + timedelta(days=29),
                source="payment",
            )
        )
    answer = await _nit_answer(sm, mem_storage, uid, looks=3)
    for n in range(2):  # у платной недельного счёта нет: второй образ тоже можно
        r = await _on_me(api, uid, answer, n)
        assert r.status_code == 202, r.text
        assert jobs[-1][4] == chain.BUDGET_CHARGE and jobs[-1][5]["part"] == "look"
        await _run(sm, mem_storage, vk, jobs[-1])
    async with sm() as s:
        spent = await s.scalar(
            select(func.coalesce(func.sum(FeatureUsage.credits), 0)).where(
                FeatureUsage.user_id == uid,
                FeatureUsage.part == "look",
                FeatureUsage.funding == "budget",
            )
        )
        # Образ одним запросом: по кредиту за образ, а не по два за вещь.
        assert int(spent or 0) == 2
        user = await s.get(User, uid)
        assert user is not None
        allowed = [await on_me.auto_allowed(s, vk, get_settings(), user) for _ in range(4)]
    assert allowed == [True, True, True, False]  # сам — не больше трёх в сутки
    await vk.delete(on_me._auto_key(user, get_settings(), now))


async def test_pro_auto_look_keeps_the_mornings_of_the_week(sm: SM, vk: Redis) -> None:
    """Юр-гейт шага 7 (16.11): автообраз Нити у Pro не съедает утренние образы «Сегодня» до конца
    недельной части; кнопка «На мне» тратит объём как раньше."""
    from app.core.errors import AppError
    from app.services import entitlements
    from app.services.stylist import on_me

    uid = await _user(sm, "+79990096104")
    now = datetime.now(UTC)
    start = now - timedelta(days=1, hours=1)
    async with sm() as s, s.begin():
        s.add(
            AccessPeriod(
                user_id=uid,
                plan="pro",
                starts_at=start,
                ends_at=start + timedelta(days=30),
                source="payment",
            )
        )
    async with sm() as s:
        user = await s.get(User, uid)
        assert user is not None
        state = await entitlements.plan_of(s, uid, now)
        key = entitlements.period_key(state, "look", registered_at=user.created_at, now=now)
    reserve = 5  # до конца первой недели срока осталось 5 полных суток
    async with sm() as s:
        assert await on_me._morning_reserve(s, user, now) == reserve
    # Первая неделя открывает половину объёма Pro (16). Тратим так, чтобы осталось 5: на автообраз
    # с запасом в 5 утр не хватает, на кнопку хватает.
    async with sm() as s, s.begin():
        s.add(
            FeatureUsage(
                feature="daily_look",
                user_id=uid,
                calls=1,
                credits=16 - reserve,
                part="look",
                period_key=key,
                funding="budget",
            )
        )
    settings = get_settings()
    async with sm() as s:
        user = await s.get(User, uid)
        assert user is not None
        _charge, ctx = await on_me._funding(s, vk, settings, user, 3, now)
        assert ctx is not None and ctx["part"] == "look"
        with pytest.raises(AppError) as err:
            await on_me._funding(s, vk, settings, user, 3, now, auto=True)
        assert err.value.status_code == 402


async def test_nit_look_on_me_counts_the_week_checked_at_start(
    api: httpx.AsyncClient,
    sm: SM,
    mem_storage: MemoryStorageProvider,
    jobs: list[tuple[Any, ...]],
    vk: Redis,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Город сменили, пока кадр рисуется: образ засчитывается в неделю, проверенную при запуске,
    а не в неделю нового города (security 17.11, остаток H-1)."""
    from datetime import date

    from app.services import entitlements

    monkeypatch.setattr(chain, "make_tryon_provider", lambda _s: _Ok())
    await mem_storage.put(PRESET_S, _jpeg(), "image/jpeg")
    phone = "+79990096104"
    uid = await _user(sm, phone)
    answer = await _nit_answer(sm, mem_storage, uid)
    assert (await _on_me(api, uid, answer, 0)).status_code == 202
    pinned = date.fromisoformat(str(await vk.get(chain.on_me_day_key(jobs[0][1]))))
    # Кадр готов, а «сегодня» по новому городу — уже следующая неделя.
    monkeypatch.setattr(chain, "today_service_day", lambda _u, _s: pinned + timedelta(days=7))
    await _run(sm, mem_storage, vk, jobs[0])
    s = get_settings()
    async with sm() as session:
        week = entitlements.week_of(pinned)
        later = entitlements.week_of(pinned + timedelta(days=7))
        assert (await free_grants.week_look(session, s, phone=phone, week=week))[0] == 1
        assert (await free_grants.week_look(session, s, phone=phone, week=later))[0] == 0
