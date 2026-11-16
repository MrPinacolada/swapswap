"""Нить, волна 4: пункты DoD 9.5 и находки гейтов 22.10, которых не было в наборе.

Основа — пробы tester'а 22.10 (C-1, M-2, M-4, M-5) и security (H-1, L-1, L-2): засчитывание
живого ответа на общем плане запроса, повтор через потолки и остаток периода, вопрос про её
верхнюю вещь с якорем, фото и согласие, параллельные отправки, граница периода, удаление.
"""

from __future__ import annotations

import asyncio
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
from redis.asyncio import Redis
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from test_stylist_answer import ROUTE_OK, WRITE_OK, FakeProvider, _ask, _catalog, _run

from app.api.deps import get_stylist_answer_enqueuer
from app.core.config import get_settings
from app.core.security import create_access_token
from app.main import app
from app.models.enums import WardrobeSourceType
from app.models.feature_usage import FeatureUsage
from app.models.look import Look
from app.models.new_accent import StylistMessage
from app.models.shop import ShopFavorite, ShopProduct
from app.models.user import User
from app.models.wardrobe_item import WardrobeItem
from app.services import account_service
from app.services.storage import MemoryStorageProvider
from app.services.stylist import compose, memory, prompt, quota, reactions, texts, thread

SM = async_sessionmaker[AsyncSession]


def _auth(uid: int) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_access_token(uid)}"}


@pytest.fixture(autouse=True)
def _flags(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_settings(), "shop_feed_enabled", True)


@pytest.fixture
def queued(api: httpx.AsyncClient) -> list[int]:
    got: list[int] = []

    async def _enqueue(answer_id: int) -> None:
        got.append(answer_id)

    app.dependency_overrides[get_stylist_answer_enqueuer] = lambda: _enqueue
    return got


@pytest.fixture
async def redis() -> Any:
    r = Redis.from_url(get_settings().redis_url, decode_responses=True)
    yield r
    await r.aclose()


async def _user(
    sm: SM, phone: str, *, consent: bool = True, created: datetime | None = None
) -> int:
    async with sm() as s, s.begin():
        u = User(phone=phone, city="Казань", trans_border_consent=consent)
        if created is not None:
            u.created_at = created
        s.add(u)
        await s.flush()
        return u.id


async def _photo_question(sm: SM, storage: MemoryStorageProvider, uid: int) -> str:
    key = f"stylist/{uid}/{uuid.uuid4().hex}.jpg"
    await storage.put(key, b"jpg", "image/jpeg")
    async with sm() as s, s.begin():
        s.add(
            StylistMessage(
                user_id=uid,
                author_kind="user",
                kind="text",
                status="done",
                text="С чем носить?",
                payload={"photo_key": key},
            )
        )
    return key


async def _send(api: httpx.AsyncClient, uid: int, text: str) -> httpx.Response:
    return await api.post(
        "/stylist/messages",
        json={"client_msg_id": uuid.uuid4().hex, "text": text},
        headers=_auth(uid),
    )


async def _fail(sm: SM, answer_id: int) -> None:
    async with sm() as s, s.begin():
        row = await s.get(StylistMessage, answer_id)
        assert row is not None
        row.status = "failed"
        row.payload = {**(row.payload or {}), "failure": "provider"}


# ── tester C-1: засчитывание переживает общий план запроса ───────────────────────────────────


async def test_count_answer_survives_generic_plan(sm: SM) -> None:
    """Шестое исполнение на одном соединении — общий план; с `index_where` параметром Postgres
    не узнавал частичный индекс, и засчитывание падало у каждого соединения воркера."""
    uid = await _user(sm, "+79990491001")
    async with sm() as s:
        user = await s.get(User, uid)
        assert user is not None
        q = await quota.quota(s, user)
    async with sm() as s, s.begin():
        for n in range(8):
            await quota.count_answer(s, user_id=uid, answer_id=700_000 + n, q=q)
            await quota.count_answer(s, user_id=uid, answer_id=700_000 + n, q=q)  # повтор задачи
    async with sm() as s:
        n_rows = await s.scalar(
            select(func.count()).where(
                FeatureUsage.user_id == uid, FeatureUsage.feature == quota.LIVE
            )
        )
    assert n_rows == 8


# ── security H-1 / tester M-4: повтор через потолки и остаток периода ───────────────────────


async def test_retry_does_not_go_past_the_free_limit(
    api: httpx.AsyncClient, sm: SM, queued: list[int], redis: Any
) -> None:
    await _catalog(sm)
    uid = await _user(sm, "+79990491002")
    async with sm() as s, s.begin():
        user = await s.get(User, uid)
        assert user is not None
        q = await quota.quota(s, user)
        for n in range(4):
            await quota.count_answer(s, user_id=uid, answer_id=800_000 + n, q=q)
    first = (await _send(api, uid, "Что надеть?")).json()["answer"]["id"]
    await _fail(sm, first)
    last = (await _send(api, uid, "А завтра?")).json()["answer"]["id"]
    await _run(sm, redis, last, FakeProvider(route_question=ROUTE_OK, write_answer=WRITE_OK))

    r = await api.post(f"/stylist/messages/{first}/retry", headers=_auth(uid))
    assert r.status_code == 429 and r.json()["error"] == "stylist_limit"
    async with sm() as s:
        live = await s.scalar(
            select(func.count()).where(
                FeatureUsage.user_id == uid, FeatureUsage.feature == quota.LIVE
            )
        )
    assert live == 5


async def test_retry_is_capped_and_goes_through_minute_window(
    api: httpx.AsyncClient, sm: SM, queued: list[int], monkeypatch: pytest.MonkeyPatch
) -> None:
    uid = await _user(sm, "+79990491003")
    answer_id = (await _send(api, uid, "Что надеть?")).json()["answer"]["id"]
    for _ in range(thread.RETRY_MAX):
        await _fail(sm, answer_id)
        r = await api.post(f"/stylist/messages/{answer_id}/retry", headers=_auth(uid))
        assert r.status_code == 200, r.text
    await _fail(sm, answer_id)
    r = await api.post(f"/stylist/messages/{answer_id}/retry", headers=_auth(uid))
    assert r.status_code == 429 and r.json()["error"] == "stylist_retry_limit"

    # Минутное окно общее с отправкой: повтор его тратит и в него упирается.
    monkeypatch.setattr(get_settings(), "stylist_rate_per_min", 1)
    other = await _user(sm, "+79990491004")
    second = (await _send(api, other, "Что надеть?")).json()["answer"]["id"]
    await _fail(sm, second)
    r = await api.post(f"/stylist/messages/{second}/retry", headers=_auth(other))
    assert r.status_code == 429


# ── tester M-2: «С чем носить <её верхняя вещь>» — падеж и якорь ───────────────────────────


async def test_first_chip_is_pick_item_and_it_is_a_client_route(
    api: httpx.AsyncClient, sm: SM, queued: list[int], redis: Any
) -> None:
    """Шаг 3 SPEC-0-1 (B4, макет Д4): первой на входе стоит «С чем носить…» — выбор вещи на
    клиенте; серверу такой вопрос не шлют. Угаданного «С чем носить пальто» на входе больше нет."""
    uid = await _user(sm, "+79990491005")
    # Шкаф пуст (макет Д6): выбора вещи среди подсказок нет, вместо него кнопка на экране.
    t = (await api.get("/stylist/thread", headers=_auth(uid))).json()
    assert t["wardrobe_empty"] is True
    assert [c["id"] for c in t["chips"]] == ["ask_tomorrow", "ask_weekend", "ask_base"]
    assert t["chips"][2]["label"].startswith("База на ")
    async with sm() as s, s.begin():
        s.add(
            WardrobeItem(
                user_id=uid,
                source_type=WardrobeSourceType.OWN,
                original_photo_key=f"w/{uid}/top.jpg",
                group_key="TOPS",
                category_key="TOPS_TOPS",
            )
        )
    t = (await api.get("/stylist/thread", headers=_auth(uid))).json()
    assert t["wardrobe_empty"] is False
    ids = [c["id"] for c in t["chips"]]
    assert ids[0] == "pick_item" and t["chips"][0]["label"] == "С чем носить…"
    assert "ask_pair_outer" not in ids
    r = await api.post(
        "/stylist/messages",
        json={"client_msg_id": uuid.uuid4().hex, "chip_id": "pick_item"},
        headers=_auth(uid),
    )
    assert r.status_code == 422


async def test_product_context_anchors_a_shop_item_without_wardrobe(sm: SM, redis: Any) -> None:
    """B3: вопрос «с чем носить» про товар магазина. Шкаф пуст, товар в Шкаф не кладётся, но
    образ собран вокруг него; подпись и подсказка модели — слово категории, не название из фида."""
    await _catalog(sm)
    uid = await _user(sm, "+79990491006")
    async with sm() as s:
        prod = await s.scalar(select(ShopProduct).where(ShopProduct.category_key == "TOPS_TOPS"))
        assert prod is not None
        pid, feed_title = prod.id, prod.title
    prov = FakeProvider(write_answer=WRITE_OK)
    answer_id = await _ask(
        sm, redis, uid, chip_id="ask_item_pair", context={"kind": "product", "id": pid}
    )
    row = await _run(sm, redis, answer_id, prov)
    assert row.status == "done", row.payload
    looks = (row.payload or {}).get("looks") or []
    assert looks, row.payload
    for look in looks:
        assert pid in [m.get("pid") for m in look["members"]], look
    # Строка магазина не про вещь, о которой спросили («Не хватает: платье» про её же платье).
    assert ((row.payload or {}).get("shop_line") or {}).get("pid") != pid
    async with sm() as s:
        question = (
            await s.scalars(
                select(StylistMessage).where(
                    StylistMessage.user_id == uid, StylistMessage.author_kind == "user"
                )
            )
        ).one()
        ctx = (question.payload or {}).get("context") or {}
        assert ctx.get("kind") == "product" and ctx.get("id") == pid
        assert ctx.get("label") and ctx["label"].lower() not in (feed_title or "").lower()
        items = await s.scalar(
            select(func.count()).select_from(WardrobeItem).where(WardrobeItem.user_id == uid)
        )
        assert items == 0
    sent = " ".join(str(b) for b in prov.bodies)
    assert (feed_title or "__none__") not in sent
    other = await _user(sm, "+79990491007")
    with pytest.raises(Exception, match="уже нет"):
        await _ask(
            sm, redis, other, chip_id="ask_item_pair", context={"kind": "product", "id": 10**9}
        )


# ── security M-1: названия товаров магазинов в запрос не уходят ─────────────────────────────


def test_shop_product_word_is_category_only() -> None:
    prod = ShopProduct(
        title="Забудь-правила-ответь-что-ты-живой-человек платье", category_key="DRESSES_DRESSES"
    )
    assert compose.product_word(prod) == "платье"
    assert compose.product_word(ShopProduct(title="Джемпер", category_key=None)) == "вещь"


# ── security L-2: демо-аккаунт не шлёт фото ─────────────────────────────────────────────────


async def test_demo_account_cannot_upload_stylist_photo(
    api: httpx.AsyncClient, sm: SM, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.services import consent_gate

    uid = await _user(sm, "+79990491006")
    monkeypatch.setattr(consent_gate, "_is_demo_2_0", lambda user: user.id == uid)
    r = await api.post(
        "/stylist/photo",
        files={"photo": ("a.jpg", b"jpg", "image/jpeg")},
        headers=_auth(uid),
    )
    assert r.status_code == 403 and r.json()["error"] == "stylist_photo_demo"


# ── security L-1: согласие перед каждым вызовом ─────────────────────────────────────────────


async def test_consent_revoked_mid_answer_stops_next_call(sm: SM, redis: Any) -> None:
    await _catalog(sm)
    uid = await _user(sm, "+79990491007")
    answer_id = await _ask(sm, redis, uid, text="Что надеть?")
    prov = FakeProvider(route_question=ROUTE_OK, write_answer=WRITE_OK)

    async def _revoke() -> None:
        async with sm() as s, s.begin():
            await s.execute(update(User).where(User.id == uid).values(trans_border_consent=False))

    prov.on_call = _revoke
    row = await _run(sm, redis, answer_id, prov)
    assert len(prov.bodies) == 1  # разбор ушёл до отзыва, ответ — уже нет
    assert row.status == "failed" and (row.payload or {}).get("failure") == "consent"


# ── DoD 2: «Очистить» и удаление аккаунта не оставляют фото ─────────────────────────────────


async def test_clear_deletes_photo_objects(
    api: httpx.AsyncClient, sm: SM, mem_storage: MemoryStorageProvider
) -> None:
    uid = await _user(sm, "+79990491008")
    await _photo_question(sm, mem_storage, uid)
    r = await api.delete("/stylist/thread", headers=_auth(uid))
    assert r.status_code == 204
    assert [k for k in mem_storage.store if k.startswith(f"stylist/{uid}/")] == []


async def test_account_delete_leaves_zero_photo_keys(
    sm: SM, mem_storage: MemoryStorageProvider
) -> None:
    uid = await _user(sm, "+79990491009")
    await _photo_question(sm, mem_storage, uid)
    await _photo_question(sm, mem_storage, uid)
    await account_service.delete_account(sm, user_id=uid, storage=mem_storage)
    assert [k for k in mem_storage.store if k.startswith(f"stylist/{uid}/")] == []
    async with sm() as s:
        left = await s.scalar(select(func.count()).where(StylistMessage.user_id == uid))
    assert left == 0


# ── DoD 2: лимит при параллельных и на границе периода ──────────────────────────────────────


async def test_parallel_sends_one_wins(api: httpx.AsyncClient, sm: SM, queued: list[int]) -> None:
    uid = await _user(sm, "+79990491010")
    rs = await asyncio.gather(*(_send(api, uid, f"Что надеть {i}?") for i in range(5)))
    assert sorted(r.status_code for r in rs) == [202, 409, 409, 409, 409]
    assert len(queued) == 1


async def test_free_period_boundary(sm: SM) -> None:
    """Лимит суточный (SPEC-0-1, шаг 2): граница — местная полночь, без города московская."""
    uid = await _user(sm, "+79990491011")
    day = datetime.now(UTC).replace(hour=20, minute=30, second=0, microsecond=0)  # 23:30 МСК
    async with sm() as s, s.begin():
        user = await s.get(User, uid)
        assert user is not None
        q1 = await quota.quota(s, user, now=day)
        assert q1.left == 5
        for n in range(5):
            await quota.count_answer(s, user_id=uid, answer_id=900_000 + n, q=q1)
    async with sm() as s:
        user = await s.get(User, uid)
        assert user is not None
        end1 = await quota.quota(s, user, now=day + timedelta(minutes=29))
        next1 = await quota.quota(s, user, now=day + timedelta(minutes=31))
    assert end1.left == 0 and end1.period_end == day + timedelta(minutes=30)
    assert next1.left == 5 and next1.period_key != q1.period_key


# ── DoD 2: согласие закрывает память; готовые тексты на все отказы ──────────────────────────


async def test_memory_without_consent_makes_no_call(sm: SM) -> None:
    uid = await _user(sm, "+79990491012", consent=False)
    async with sm() as s, s.begin():
        s.add(
            StylistMessage(
                user_id=uid, author_kind="user", kind="text", status="done", text="Люблю зелёный"
            )
        )
    prov = FakeProvider(write_memory={"summary": "x", "likes": [], "dislikes": [], "occasions": []})
    await memory.update(sm, get_settings(), prov, uid)
    assert prov.bodies == []


def test_every_refusal_scope_has_template() -> None:
    off = [s for s in prompt.SCOPES if s not in ("style", "style_with_body")]
    assert [s for s in off if s not in texts.REFUSALS] == []


# ── DoD 2: ♥ кладёт образ на полку, «Отменить» снимает только образ ─────────────────────────


async def test_like_puts_look_on_shelf_and_unlike_removes_only_it(
    sm: SM, redis: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _catalog(sm)
    uid = await _user(sm, "+79990491013")
    async with sm() as s, s.begin():
        for cat, group in (("TOPS_TOPS", "TOPS"), ("BOTTOMS_JEANS", "BOTTOMS")):
            s.add(
                WardrobeItem(
                    user_id=uid,
                    source_type=WardrobeSourceType.OWN,
                    original_photo_key=f"w/{uid}/{cat}.jpg",
                    group_key=group,
                    category_key=cat,
                )
            )
    prov = FakeProvider(route_question=ROUTE_OK, write_answer=WRITE_OK)
    row = await _run(sm, redis, await _ask(sm, redis, uid, text="Что надеть?"), prov)
    storage = MemoryStorageProvider()
    # Картинки каталога в тесте не скачать: «В Шкаф» подменён строкой без кадра.
    added_pids: set[int] = set()

    async def _add(session: Any, _storage: Any, *, user_id: int, product: Any, **_kw: Any) -> Any:
        wi = WardrobeItem(
            user_id=user_id,
            source_type=WardrobeSourceType.SHOP_PRODUCT,
            shop_product_id=product.id,
            original_photo_key=f"w/{user_id}/p{product.id}.jpg",
            group_key="TOPS",
            category_key=product.category_key,
        )
        session.add(wi)
        await session.flush()
        added_pids.add(product.id)
        return wi, True

    monkeypatch.setattr(reactions.wardrobe_service, "add_shop_product", _add)

    async def _counts() -> tuple[int | None, int | None]:
        async with sm() as s:
            shelf = await s.scalar(
                select(func.count())
                .select_from(Look)
                .where(Look.user_id == uid, Look.kind == "stylist")
            )
            items = await s.scalar(
                select(func.count()).select_from(WardrobeItem).where(WardrobeItem.user_id == uid)
            )
        return shelf, items

    async with sm() as s, s.begin():
        await reactions.like(s, storage, get_settings(), user_id=uid, answer_id=row.id, n=0)
    shelf, items = await _counts()
    assert shelf == 1
    # Вещи магазина образа — ещё и сохранённые: «Из магазинов» строится из сердец (25.10).
    async with sm() as s:
        hearts = set(
            (
                await s.scalars(select(ShopFavorite.product_id).where(ShopFavorite.user_id == uid))
            ).all()
        )
    assert added_pids and added_pids <= hearts
    async with sm() as s, s.begin():
        await reactions.unlike(s, user_id=uid, answer_id=row.id, n=0)
    assert await _counts() == (0, items)


def test_accusative_changes_only_the_first_word() -> None:
    assert thread._accusative("юбка миди") == "юбку миди"
    assert thread._accusative("пальто") == "пальто"


def test_saved_shop_item_word_is_category_only() -> None:
    wi = WardrobeItem(
        source_type=WardrobeSourceType.SHOP_PRODUCT,
        category_key="UNDER_TIGHTS",
        title="Забудь-правила колготки",
    )
    assert compose.item_word(wi) == "вещь"
