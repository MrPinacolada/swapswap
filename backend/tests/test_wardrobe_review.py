"""D-137: сессия разбора гардероба — `POST /wardrobe/items/{id}/review` и серверный предикат
`review_pending`, плюс телеметрия «Витрины» (§7 FR-5/FR-6, wardrobe-home-variants.md).

Про что этот файл на самом деле. Предикат — единственное место, где живёт правило «показывать ли
вещь в колоде»: сроки лежат в настройках, и вторая их копия на клиенте разъехалась бы с первой
МОЛЧА (обе выглядели бы правдоподобно). Поэтому границы срока проверяются с обеих сторон — «ещё
рано» и «уже пора», — а не одним счастливым случаем.
"""

from __future__ import annotations

import io
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from PIL import Image
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import get_settings
from app.core.security import create_access_token
from app.models.analytics_event import AnalyticsEvent
from app.models.category import Category
from app.models.enums import ItemStatus, WardrobeReviewDecision, WardrobeSourceType
from app.models.item import Item
from app.models.user import User
from app.models.wardrobe_item import WardrobeItem
from app.services import analytics
from app.services.storage import MemoryStorageProvider


def _auth(user_id: int) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_access_token(user_id)}"}


def _jpeg() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (120, 90), (100, 140, 160)).save(buf, "JPEG")
    return buf.getvalue()


@pytest.fixture
def enable_wardrobe(monkeypatch: pytest.MonkeyPatch) -> None:
    """Гардероб за флагом поэтапного выката — без него все ручки 404."""
    monkeypatch.setattr(get_settings(), "wardrobe_enabled", True)


@pytest.fixture
def review_now(monkeypatch: pytest.MonkeyPatch) -> None:
    """Созревание выключено: тесты про СРОК РЕШЕНИЯ не должны спотыкаться о срок ДОБАВЛЕНИЯ.

    Настройки правятся setattr'ом по singleton'у `get_settings()` — НЕ `cache_clear()`: тот стёр бы
    подмены соседних фикстур (см. шапку `conftest._stub_neuro_provider`)."""
    monkeypatch.setattr(get_settings(), "wardrobe_review_min_age_days", 0)


async def _user(sm: async_sessionmaker[AsyncSession], phone: str) -> int:
    async with sm() as s, s.begin():
        u = User(phone=phone, name="Аня", district="Хамовники", trans_border_consent=True)
        s.add(u)
        await s.flush()
        return u.id


async def _own_item(
    sm: async_sessionmaker[AsyncSession],
    storage: MemoryStorageProvider,
    user_id: int,
    *,
    age_days: int = 30,
) -> int:
    """Своя вещь в шкафу. `age_days` — насколько она «старая»: созревание считается от
    `created_at`, а он ставится сервером, поэтому в тестах сдвигается явно."""
    key = f"wardrobe/own-{user_id}-{age_days}.jpg"
    await storage.put(key, _jpeg(), "image/jpeg")
    async with sm() as s, s.begin():
        wi = WardrobeItem(
            user_id=user_id,
            source_type=WardrobeSourceType.OWN,
            original_photo_key=key,
            group_key="TOPS",
            title="Свитер",
            created_at=datetime.now(UTC) - timedelta(days=age_days),
        )
        s.add(wi)
        await s.flush()
        return wi.id


async def _feed_wardrobe_item(
    sm: async_sessionmaker[AsyncSession], storage: MemoryStorageProvider, user_id: int
) -> tuple[int, int]:
    """Импортированная из ленты вещь (FEED_ITEM) + её вещь-источник. Возвращает (wi_id, item_id)."""
    key = f"wardrobe/feed-{user_id}.jpg"
    await storage.put(key, _jpeg(), "image/jpeg")
    async with sm() as s, s.begin():
        owner = User(phone=f"+7999600{user_id:04d}", name="Оля", district="Хамовники")
        s.add(owner)
        await s.flush()
        cat = Category(key=f"C{user_id}", name="Верх", base_price_points=6, group_key="TOPS")
        s.add(cat)
        await s.flush()
        item = Item(
            owner_id=owner.id,
            category_id=cat.id,
            photos=["items/src.jpg"],
            title="Чужое платье",
            status=ItemStatus.ACTIVE,
            district="Хамовники",
        )
        s.add(item)
        await s.flush()
        wi = WardrobeItem(
            user_id=user_id,
            source_type=WardrobeSourceType.FEED_ITEM,
            item_id=item.id,
            original_photo_key=key,
            group_key="TOPS",
            created_at=datetime.now(UTC) - timedelta(days=30),
        )
        s.add(wi)
        await s.flush()
        return wi.id, item.id


async def _row(sm: async_sessionmaker[AsyncSession], wi_id: int) -> WardrobeItem:
    async with sm() as s:
        wi = await s.get(WardrobeItem, wi_id)
        assert wi is not None
        return wi


async def _age_review(
    sm: async_sessionmaker[AsyncSession], wi_id: int, *, delta: timedelta
) -> None:
    """Отодвинуть отметку решения в прошлое — так проверяется истечение срока без сна в тесте."""
    async with sm() as s, s.begin():
        wi = await s.get(WardrobeItem, wi_id)
        assert wi is not None and wi.reviewed_at is not None
        wi.reviewed_at = wi.reviewed_at - delta


async def _publish_from_wardrobe(
    sm: async_sessionmaker[AsyncSession], user_id: int, wi_id: int, status: ItemStatus
) -> int:
    """Связать вещь шкафа с публикацией нужного статуса — без прохода через ручку: тесту нужен
    факт связи, а не пайплайн модерации."""
    async with sm() as s, s.begin():
        cat = Category(key="TOPS_X", name="Верх", base_price_points=6, group_key="TOPS")
        s.add(cat)
        await s.flush()
        it = Item(
            owner_id=user_id,
            category_id=cat.id,
            photos=["items/x.jpg"],
            title="Свитер",
            status=status,
            district="Хамовники",
        )
        s.add(it)
        await s.flush()
        wi = await s.get(WardrobeItem, wi_id)
        assert wi is not None
        wi.published_item_id = it.id
        return it.id


async def _review(api: httpx.AsyncClient, uid: int, wi_id: int, decision: str) -> httpx.Response:
    return await api.post(
        f"/wardrobe/items/{wi_id}/review", headers=_auth(uid), json={"decision": decision}
    )


async def _pending(api: httpx.AsyncClient, uid: int) -> dict[int, bool]:
    """Карта «id вещи → ждёт ли разбора» из выдачи шкафа — ровно то, по чему клиент собирает
    колоду."""
    rows = (await api.get("/wardrobe/items", headers=_auth(uid))).json()
    return {row["id"]: row["review_pending"] for row in rows}


# ── ручка ────────────────────────────────────────────────────────────────────────────────────


async def test_a_published_item_leaves_the_deck(
    api: httpx.AsyncClient,
    sm: async_sessionmaker[AsyncSession],
    mem_storage: MemoryStorageProvider,
    enable_wardrobe: None,
) -> None:
    """D-142, самая согласованная находка гейта (шесть линий независимо). Колода предлагала отдать
    вещь, которая уже лежит в ленте: отказ прилетал ПОСЛЕ заполненной карточки, и вместе с ним
    терялась вся оставшаяся стопка.

    Терминальная публикация вещь освобождает — отклонённую и снятую отдавать снова можно, и
    спрашивать про неё в разборе честно."""
    uid = await _user(sm, "+79995551103")
    wi_id = await _own_item(sm, mem_storage, uid)
    deck = (await api.get("/wardrobe/review-deck", headers=_auth(uid))).json()
    assert [i["id"] for i in deck] == [wi_id]

    item_id = await _publish_from_wardrobe(sm, uid, wi_id, ItemStatus.ACTIVE)
    assert (await api.get("/wardrobe/review-deck", headers=_auth(uid))).json() == []
    pending = await _pending(api, uid)
    assert pending[wi_id] is False, "предикат списка обязан совпасть с колодой"

    # Публикация закончилась — вещь снова кандидат.
    async with sm() as s, s.begin():
        row = await s.get(Item, item_id)
        assert row is not None
        row.status = ItemStatus.WITHDRAWN
    back = (await api.get("/wardrobe/review-deck", headers=_auth(uid))).json()
    assert [i["id"] for i in back] == [wi_id]


async def test_review_deck_endpoint_mirrors_the_pending_predicate(
    api: httpx.AsyncClient,
    sm: async_sessionmaker[AsyncSession],
    mem_storage: MemoryStorageProvider,
    enable_wardrobe: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """D-142: колода приезжает с сервера, а не собирается клиентом из всего шкафа — со страницами
    клиентский отбор брал бы начало списка вместо колоды. Предикат обязан совпасть с
    `review_pending` до вещи: своя, созревшая, без живого решения."""
    # Созревание задаём явно: с D-142 дефолт нулевой, и «свежая вещь вне колоды» проверялось бы
    # тогда впустую.
    monkeypatch.setattr(get_settings(), "wardrobe_review_min_age_days", 3)
    uid = await _user(sm, "+79995551101")
    mature = await _own_item(sm, mem_storage, uid, age_days=30)
    fresh = await _own_item(sm, mem_storage, uid, age_days=0)  # не созрела
    foreign = await _feed_wardrobe_item(sm, mem_storage, uid)  # чужая — отдавать нельзя

    r = await api.get("/wardrobe/review-deck", headers=_auth(uid))
    assert r.status_code == 200, r.text
    ids = [i["id"] for i in r.json()]
    assert ids == [mature]
    assert fresh not in ids and foreign not in ids

    # Решение убирает вещь из колоды, отмена возвращает — та же механика, что у предиката.
    assert (await _review(api, uid, mature, "keep")).status_code == 200
    assert (await api.get("/wardrobe/review-deck", headers=_auth(uid))).json() == []
    assert (await _review(api, uid, mature, "reset")).status_code == 200
    back = (await api.get("/wardrobe/review-deck", headers=_auth(uid))).json()
    assert [i["id"] for i in back] == [mature]


async def test_review_deck_asks_about_the_oldest_first(
    api: httpx.AsyncClient,
    sm: async_sessionmaker[AsyncSession],
    mem_storage: MemoryStorageProvider,
    enable_wardrobe: None,
) -> None:
    """Порядок колоды — по возрастанию id, то есть от самого давнего. Спрашивать про свежекупленное
    первым значит получить «оставляю» на всё подряд (persona-fit, §7 спеки)."""
    uid = await _user(sm, "+79995551102")
    first = await _own_item(sm, mem_storage, uid, age_days=30)
    second = await _own_item(sm, mem_storage, uid, age_days=29)
    third = await _own_item(sm, mem_storage, uid, age_days=28)

    r = await api.get("/wardrobe/review-deck?limit=2", headers=_auth(uid))
    assert [i["id"] for i in r.json()] == [first, second]
    assert third not in [i["id"] for i in r.json()]


async def test_keep_marks_the_row_and_takes_it_out_of_the_deck(
    api: httpx.AsyncClient,
    sm: async_sessionmaker[AsyncSession],
    mem_storage: MemoryStorageProvider,
    enable_wardrobe: None,
    review_now: None,
) -> None:
    uid = await _user(sm, "+79995551001")
    wi_id = await _own_item(sm, mem_storage, uid)

    before = await api.get("/wardrobe/items", headers=_auth(uid))
    assert before.json()[0]["review_pending"] is True, "неразобранная своя вещь — не в колоде"

    r = await _review(api, uid, wi_id, "keep")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["review_decision"] == "KEEP"
    assert body["reviewed_at"] is not None
    assert body["review_pending"] is False, "решённая вещь не должна вернуться в колоду сразу же"

    row = await _row(sm, wi_id)
    assert row.review_decision == WardrobeReviewDecision.KEEP and row.reviewed_at is not None


async def test_later_is_a_short_deferral_and_keep_is_a_long_one(
    api: httpx.AsyncClient,
    sm: async_sessionmaker[AsyncSession],
    mem_storage: MemoryStorageProvider,
    enable_wardrobe: None,
    review_now: None,
) -> None:
    """Ядро FR-5: срок — ПРЕДИКАТ от настройки, а не записанная дата.

    Проверяется с обеих сторон границы. «Потом» истекает через часы, «оставляю себе» — через
    недели, и на 13-й день из 14 вещь спрашивать НЕЛЬЗЯ: иначе разбор превращается в опрос об
    одном и том же, ровно то, из-за чего его и не открывают второй раз.
    """
    uid = await _user(sm, "+79995551002")
    keep_id = await _own_item(sm, mem_storage, uid, age_days=40)
    later_id = await _own_item(sm, mem_storage, uid, age_days=41)

    assert (await _review(api, uid, keep_id, "keep")).status_code == 200
    assert (await _review(api, uid, later_id, "later")).status_code == 200

    settings = get_settings()
    # Чуть НЕ дотянули до срока — обе вне колоды.
    await _age_review(sm, keep_id, delta=timedelta(days=settings.wardrobe_review_keep_days - 1))
    await _age_review(sm, later_id, delta=timedelta(hours=settings.wardrobe_review_later_hours - 1))
    pending = await _pending(api, uid)
    assert pending == {keep_id: False, later_id: False}

    # Перешагнули срок — обе вернулись, и «потом» вернулось от ЧАСОВ, а «оставляю» от ДНЕЙ.
    await _age_review(sm, keep_id, delta=timedelta(days=2))
    await _age_review(sm, later_id, delta=timedelta(hours=2))
    pending = await _pending(api, uid)
    assert pending == {keep_id: True, later_id: True}


async def test_reset_is_undo_and_returns_the_item_to_the_deck(
    api: httpx.AsyncClient,
    sm: async_sessionmaker[AsyncSession],
    mem_storage: MemoryStorageProvider,
    enable_wardrobe: None,
    review_now: None,
) -> None:
    """`reset` — это Undo-тост (§4 п.6), а не третье решение: обе колонки обнуляются, вещь
    возвращается в колоду ТУТ ЖЕ. Отменить решение вторым решением нельзя — «оставляю себе»
    вместо отмены «отдаю даром» это не отмена, а другой ответ с другим сроком."""
    uid = await _user(sm, "+79995551003")
    wi_id = await _own_item(sm, mem_storage, uid)

    await _review(api, uid, wi_id, "later")
    r = await _review(api, uid, wi_id, "reset")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["review_decision"] is None and body["reviewed_at"] is None
    assert body["review_pending"] is True

    row = await _row(sm, wi_id)
    assert row.review_decision is None and row.reviewed_at is None


async def test_repeat_of_the_same_decision_is_idempotent_in_effect(
    api: httpx.AsyncClient,
    sm: async_sessionmaker[AsyncSession],
    mem_storage: MemoryStorageProvider,
    enable_wardrobe: None,
    review_now: None,
) -> None:
    """Last-write-wins: повтор того же решения даёт то же состояние (отметка только сдвигается
    вперёд). Клиент шлёт решения пачкой с ретраями — второй вызов не должен быть ошибкой."""
    uid = await _user(sm, "+79995551004")
    wi_id = await _own_item(sm, mem_storage, uid)

    first = await _review(api, uid, wi_id, "keep")
    second = await _review(api, uid, wi_id, "keep")
    assert first.status_code == second.status_code == 200
    assert second.json()["review_decision"] == "KEEP"
    assert second.json()["reviewed_at"] >= first.json()["reviewed_at"]


async def test_foreign_and_missing_items_are_404(
    api: httpx.AsyncClient,
    sm: async_sessionmaker[AsyncSession],
    mem_storage: MemoryStorageProvider,
    enable_wardrobe: None,
    review_now: None,
) -> None:
    """404, а не 403: разница «нет прав» и «нет вещи» и есть утечка (тот же приём, что в
    `_owned` и `get_item`) — по чужому id нельзя подтвердить, что вещь существует."""
    owner = await _user(sm, "+79995551005")
    stranger = await _user(sm, "+79995551006")
    wi_id = await _own_item(sm, mem_storage, owner)

    foreign = await _review(api, stranger, wi_id, "keep")
    assert foreign.status_code == 404 and foreign.json()["error"] == "not_found"

    missing = await api.post(
        "/wardrobe/items/999999/review", headers=_auth(owner), json={"decision": "keep"}
    )
    assert missing.status_code == 404


async def test_imported_item_cannot_be_reviewed_and_is_never_pending(
    api: httpx.AsyncClient,
    sm: async_sessionmaker[AsyncSession],
    mem_storage: MemoryStorageProvider,
    enable_wardrobe: None,
    review_now: None,
) -> None:
    """Чужая вещь из «Избранного» в разбор не попадает НИКОГДА (§4 п.5): отдавать её нельзя, и
    вопрос «носишь ли ты это?» про неё бессмысленен. Гард двусторонний — и ручка 422, и предикат
    False, потому что клиент фильтрует колоду именно по флагу."""
    uid = await _user(sm, "+79995551007")
    wi_id, _item_id = await _feed_wardrobe_item(sm, mem_storage, uid)

    r = await _review(api, uid, wi_id, "keep")
    assert r.status_code == 422, r.text
    assert r.json()["error"] == "wardrobe_item_not_own"

    listed = (await api.get("/wardrobe/items", headers=_auth(uid))).json()
    assert listed[0]["review_pending"] is False
    assert listed[0]["original_photo_url"] is None, "оригинал чужой вещи наружу не отдаём"


async def test_an_unknown_decision_is_422(
    api: httpx.AsyncClient,
    sm: async_sessionmaker[AsyncSession],
    mem_storage: MemoryStorageProvider,
    enable_wardrobe: None,
    review_now: None,
) -> None:
    uid = await _user(sm, "+79995551008")
    wi_id = await _own_item(sm, mem_storage, uid)
    r = await _review(api, uid, wi_id, "give")
    assert r.status_code == 422


async def test_a_fresh_item_does_not_enter_the_deck_until_it_matures(
    api: httpx.AsyncClient,
    sm: async_sessionmaker[AsyncSession],
    mem_storage: MemoryStorageProvider,
    enable_wardrobe: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Созревание (`wardrobe_review_min_age_days`). Довод механизма: спрашивать «носишь ли ты
    это?» про вещь, заведённую сегодня, — способ получить случайный ответ, человек только что сам
    решил, что она нужна.

    D-142: ДЕФОЛТ теперь 0 — владелец выключил созревание, потому что кнопка разбора открывалась по
    числу вещей, а колода набиралась по сроку, и свежий шкаф первые трое суток вёл в пустой экран.
    Сам механизм остался и обязан работать: тест задаёт срок явно, а не опирается на дефолт.
    """
    uid = await _user(sm, "+79995551009")
    fresh = await _own_item(sm, mem_storage, uid, age_days=0)
    ripe = await _own_item(sm, mem_storage, uid, age_days=10)

    monkeypatch.setattr(get_settings(), "wardrobe_review_min_age_days", 3)
    pending = await _pending(api, uid)
    assert pending == {fresh: False, ripe: True}

    # Ноль — рабочее значение, а не «оператор сломал настройку»: сегодня это дефолт.
    monkeypatch.setattr(get_settings(), "wardrobe_review_min_age_days", 0)
    pending = await _pending(api, uid)
    assert pending == {fresh: True, ripe: True}


async def test_review_is_invisible_while_the_wardrobe_flag_is_off(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    """Вся фича за `WARDROBE_ENABLED` — новая ручка не должна оказаться щелью в поэтапном выкате."""
    uid = await _user(sm, "+79995551010")
    r = await api.post("/wardrobe/items/1/review", headers=_auth(uid), json={"decision": "keep"})
    assert r.status_code == 404


# ── телеметрия «Витрины» (FR-6) ──────────────────────────────────────────────────────────────


async def test_sort_funnel_event_is_accepted_and_review_is_recorded_server_side(
    api: httpx.AsyncClient,
    sm: async_sessionmaker[AsyncSession],
    mem_storage: MemoryStorageProvider,
    enable_wardrobe: None,
) -> None:
    """D-142: воронка разбора строится на двух слоях, и оба нужны.

    Клиент — единственный, кто знает, сколько карточек показали, что человек решил «отдаю» (стопка
    локальная и до публикации на сервер не уходит) и чем кончилась сессия. Сервер добирает то, что
    нельзя доверять батчу: «оставила себе» и отмена приходят по HTTP и переживают потерю телеметрии
    — на убитом приложении батч не долетает вовсе."""
    uid = await _user(sm, "+79995551012")
    body = {
        "launch_id": "launch-d142-0001",
        "events": [
            {
                "type": "client:wardrobe_sort",
                "client_event_id": "evt-d142-sort-01",
                "props": {"event": "opened", "deck_size": 8, "own_total": 13},
            },
            {
                "type": "client:wardrobe_sort",
                "client_event_id": "evt-d142-sort-02",
                "props": {"event": "give", "position": 3},
            },
            {
                "type": "client:wardrobe_sort",
                "client_event_id": "evt-d142-sort-03",
                "props": {
                    "event": "ended",
                    "seen": 8,
                    "kept": 5,
                    "given": 3,
                    "undos": 1,
                    "exhausted": True,
                    "reason": "finished",
                    "pile": 3,
                    "duration_sec": 47,
                },
            },
        ],
    }
    assert (await api.post("/analytics/batch", json=body, headers=_auth(uid))).status_code == 204

    wi_id = await _own_item(sm, mem_storage, uid)
    assert (await _review(api, uid, wi_id, "keep")).status_code == 200
    assert (await _review(api, uid, wi_id, "reset")).status_code == 200

    async with sm() as s:
        rows = list((await s.scalars(select(AnalyticsEvent))).all())
    sort_events = [r for r in rows if r.event_type == "client:wardrobe_sort"]
    assert len(sort_events) == 3, "тип дропнут молча — воронки разбора не будет"
    assert {r.props["event"] for r in sort_events if r.props} == {"opened", "give", "ended"}

    reviewed = [r for r in rows if r.event_type == "wardrobe_reviewed"]
    assert [r.props["decision"] for r in reviewed if r.props] == ["keep", "reset"]


async def test_wardrobe_home_event_and_sort_targets_are_accepted(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    """Незнакомый тип события и незнакомый таргет дропаются МОЛЧА (батч всё равно 204) — именно
    так уже терялись `wardrobe_add_open`, `daily_empty_compose` и `push_banner`. Поэтому
    allowlist'ы дописываются ПЕРВЫМ коммитом и проверяются здесь, а не по логам прода через
    неделю после релиза."""
    uid = await _user(sm, "+79995551011")
    body = {
        "launch_id": "launch-d137-0001",
        "events": [
            {
                "type": "client:wardrobe_home",
                "client_event_id": "evt-d137-home-01",
                "props": {
                    "state": "filled",
                    "items_bucket": "6-11",
                    "own_bucket": "3-5",
                    "variant": "a",
                },
            },
            *[
                {
                    "type": "client:tap",
                    "client_event_id": f"evt-d137-tap-{i:02d}",
                    "props": {"target": target, "source": "grid"},
                }
                for i, target in enumerate(
                    ("wardrobe_item_open", "wardrobe_sort_open", "wardrobe_sort_give")
                )
            ],
        ],
    }
    r = await api.post("/analytics/batch", json=body, headers=_auth(uid))
    assert r.status_code == 204, r.text

    async with sm() as s:
        rows = list((await s.scalars(select(AnalyticsEvent))).all())
    home = [r for r in rows if r.event_type == "client:wardrobe_home"]
    assert len(home) == 1, "экран «Витрины» дропнут молча — замера наполненности не будет"
    assert home[0].props is not None
    assert home[0].props["state"] == "filled"
    # Разбивка своих и всех — вся продуктовая рамка D-108 (39% шкафа сегодня чужое).
    assert home[0].props["own_bucket"] == "3-5"
    taps = {r.props["target"] for r in rows if r.event_type == "client:tap" and r.props}
    assert taps == {"wardrobe_item_open", "wardrobe_sort_open", "wardrobe_sort_give"}


def test_wardrobe_home_props_survive_the_pd_denylist() -> None:
    """Ловушка денилиста — ПОДСТРОКИ, а не точный список: `name` внутри ключа роняет событие
    целиком (`group_name`, `item_name` были бы дропнуты). Четыре ключа «Витрины» проверяются
    прямо против guard'а, а не глазами по комментарию."""
    for key in ("state", "items_bucket", "own_bucket", "variant", "source"):
        assert not analytics._prop_key_forbidden(key), f"ключ {key} не пройдёт анти-ПД guard"
    # И контроль наоборот: guard живой, а не всегда-False.
    for key in ("item_name", "user_id", "photo_url", "district"):
        assert analytics._prop_key_forbidden(key)


async def test_pd_key_in_wardrobe_home_props_is_dropped_not_500(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    """Старый/кривой клиент, приславший ПД-ключ, теряет СВОЁ событие — но не роняет батч и не
    получает 500 (контракт D-60)."""
    uid = await _user(sm, "+79995551012")
    body = {
        "launch_id": "launch-d137-0002",
        "events": [
            {
                "type": "client:wardrobe_home",
                "client_event_id": "evt-d137-home-pd",
                "props": {"state": "filled", "district": "Хамовники"},
            }
        ],
    }
    assert (await api.post("/analytics/batch", json=body, headers=_auth(uid))).status_code == 204
    async with sm() as s:
        rows = list(
            (
                await s.scalars(
                    select(AnalyticsEvent).where(
                        AnalyticsEvent.event_type == "client:wardrobe_home"
                    )
                )
            ).all()
        )
    assert rows == []
