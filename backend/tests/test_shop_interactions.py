"""Журнал решений Shop `shop_interactions` (план ленты 25.09, S-LOG; аудит §7, шаг 0).

Приёмка из плана, тестами на эффект:
- каждое решение по карточке (сердце, снятие сердца, скип, «в гардероб») даёт ОДНУ строку с
  позицией и вниманием; повтор идемпотентной ручки и ретрай уже применённого вызова строк не
  плодят, а ретрай откатившегося пишет строку один раз; второй скип после истёкшего срока —
  второе настоящее решение;
- ухода в магазин (OUT) в таблице нет: только эфемерный счётчик Valkey без `product_id`, TTL 30 мин;
- при выключенном `feed_signals_enabled` — ноль строк и ноль счётчиков;
- удалённый аккаунт чистится после grace, сырьё живёт 90 дней, позиции — 14;
- 429 на скипе отдаётся клиенту честно и ничего не пишет.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from redis.asyncio import Redis
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core import ratelimit
from app.core.config import Settings, get_settings
from app.models.enums import ShopInteractionOutcome
from app.models.shop import ShopProduct, ShopSwipeLeft
from app.models.shop_interaction import ShopInteraction
from app.models.user import User
from app.services import legal_service, shop_profile, shop_signal_service
from app.services.storage import MemoryStorageProvider
from app.workers import retention
from tests.test_shop_api import _auth, _seed_shop, _user
from tests.test_shop_wardrobe import _category as _w_category
from tests.test_shop_wardrobe import _product as _w_product
from tests.test_shop_wardrobe import _store as _w_store

SM = async_sessionmaker[AsyncSession]


@pytest.fixture
def shop_on(monkeypatch: pytest.MonkeyPatch) -> None:
    # Память проекта: только `monkeypatch.setattr` на синглтон, никакого `cache_clear()`.
    monkeypatch.setattr(get_settings(), "shop_feed_enabled", True)


@pytest.fixture
def signals_on(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_settings(), "feed_signals_enabled", True)


async def _rows(sm: SM, uid: int | None = None) -> list[ShopInteraction]:
    async with sm() as s:
        q = select(ShopInteraction).order_by(ShopInteraction.id)
        if uid is not None:
            q = q.where(ShopInteraction.user_id == uid)
        return list(await s.scalars(q))


async def _redis() -> Redis:
    return Redis.from_url(get_settings().redis_url, decode_responses=True)


# ── Одно решение — одна строка ───────────────────────────────────────────────────────────────


async def test_each_decision_writes_one_row_with_position_and_attention(
    api: httpx.AsyncClient, sm: SM, shop_on: None, signals_on: None
) -> None:
    ids = await _seed_shop(sm)
    async with sm() as s, s.begin():
        await s.execute(
            update(ShopProduct).where(ShopProduct.id == ids["a2"]).values(attrs={"color": "Чёрный"})
        )
    uid = await _user(sm, "+79995557001")
    h = _auth(uid)

    signal = {
        "interaction_id": "heart-a2-0001",
        "dwell_ms": 3400,
        "photo_views": 9,  # кадр у карточки один — клэмп до факта
        "zoomed": True,
        "position": 3,
        "session_seq": 12,
        "explore": True,
    }
    r = await api.post(f"/shop/products/{ids['a2']}/favorite", headers=h, json=signal)
    assert r.status_code == 200, r.text
    # Повтор сердца на сохранённом — идемпотентная ручка, не второе решение.
    await api.post(f"/shop/products/{ids['a2']}/favorite", headers=h, json={"position": 4})

    rows = await _rows(sm, uid)
    assert len(rows) == 1
    heart = rows[0]
    assert heart.outcome is ShopInteractionOutcome.HEART
    assert (heart.product_id, heart.store_id, heart.lane) == (ids["a2"], ids["store_a"], "ADULT")
    assert (heart.category_key, heart.group_key, heart.color_family) == (
        "OUTERWEAR_COATS",
        "OUTERWEAR",
        "BLACK",
    )
    assert (heart.dwell_ms, heart.photo_views, heart.zoomed) == (3400, 1, True)
    assert (heart.position, heart.session_seq, heart.explore) == (3, 12, True)

    # Снятие сердца — одна строка UNHEART, повторное снятие — ничего.
    r = await api.request(
        "DELETE", f"/shop/products/{ids['a2']}/favorite", headers=h, json={"position": 0}
    )
    assert r.status_code == 200, r.text
    await api.delete(f"/shop/products/{ids['a2']}/favorite", headers=h)
    # Скип — одна строка; дабл-тап по уже скрытому — ничего.
    r = await api.post(
        f"/shop/products/{ids['a1']}/skip", headers=h, json={"position": 5, "dwell_ms": 400}
    )
    assert r.status_code == 204
    await api.post(f"/shop/products/{ids['a1']}/skip", headers=h, json={"position": 5})

    rows = await _rows(sm, uid)
    assert [r.outcome for r in rows] == [
        ShopInteractionOutcome.HEART,
        ShopInteractionOutcome.UNHEART,
        ShopInteractionOutcome.SKIP,
    ]
    assert rows[1].position == 0 and rows[2].position == 5 and rows[2].dwell_ms == 400

    # Срок скрытия истёк → товар вернулся в ленту → второй скип — второе настоящее решение.
    async with sm() as s, s.begin():
        await s.execute(
            update(ShopSwipeLeft).values(until=datetime.now(UTC) - timedelta(seconds=1))
        )
    await api.post(f"/shop/products/{ids['a1']}/skip", headers=h, json={"position": 1})
    rows = await _rows(sm, uid)
    assert [r.outcome for r in rows].count(ShopInteractionOutcome.SKIP) == 2
    assert rows[-1].position == 1


async def test_kids_product_goes_to_the_kids_lane(
    api: httpx.AsyncClient, sm: SM, shop_on: None, signals_on: None
) -> None:
    """Линия — по ТОВАРУ: детская ветка (`attrs.branch = kids`) пишется в KIDS_SHOP, и взрослый
    профиль её не увидит."""
    ids = await _seed_shop(sm)
    uid = await _user(sm, "+79995557002")
    r = await api.post(f"/shop/products/{ids['b_kids']}/favorite", headers=_auth(uid))
    assert r.status_code == 200, r.text
    rows = await _rows(sm, uid)
    assert [(r.outcome, r.lane) for r in rows] == [(ShopInteractionOutcome.HEART, "KIDS_SHOP")]


async def test_old_client_without_body_and_garbage_body_still_log(
    api: httpx.AsyncClient, sm: SM, shop_on: None, signals_on: None
) -> None:
    """Старый клиент шлёт только id — строка есть, телеметрия NULL. Мусор в довеске — клэмп, а не
    422: скип важнее телеметрии."""
    ids = await _seed_shop(sm)
    uid = await _user(sm, "+79995557003")
    assert (await api.post(f"/shop/products/{ids['a1']}/skip", headers=_auth(uid))).status_code == (
        204
    )
    r = await api.post(
        f"/shop/products/{ids['a3']}/skip",
        headers=_auth(uid),
        json={"dwell_ms": "abc", "position": -5, "explore": "yes", "interaction_id": 7},
    )
    assert r.status_code == 204, r.text
    bare, garbage = await _rows(sm, uid)
    assert (bare.dwell_ms, bare.position, bare.explore, bare.zoomed) == (None, None, None, None)
    assert (garbage.dwell_ms, garbage.position, garbage.explore) == (None, 0, None)


async def test_retry_of_an_applied_call_writes_nothing(
    api: httpx.AsyncClient, sm: SM, shop_on: None, signals_on: None
) -> None:
    """Ретрай уже применённого вызова (тот же `interaction_id`, состояние не меняется) — не
    решение: строку не даёт сама смена состояния, дедуп в Valkey для этого не нужен."""
    ids = await _seed_shop(sm)
    uid = await _user(sm, "+79995557004")
    h = _auth(uid)
    body = {"interaction_id": "same-call-0001", "position": 2}
    for _ in range(3):
        assert (
            await api.post(f"/shop/products/{ids['a1']}/favorite", headers=h, json=body)
        ).status_code == 200
        assert (
            await api.post(f"/shop/products/{ids['a3']}/skip", headers=h, json=body)
        ).status_code == 204
    assert [r.outcome for r in await _rows(sm, uid)] == [
        ShopInteractionOutcome.HEART,
        ShopInteractionOutcome.SKIP,
    ]


async def test_retry_after_a_rolled_back_attempt_is_logged_once(
    api: httpx.AsyncClient, sm: SM, shop_on: None, signals_on: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Ревью S-LOG, 2-й проход: первая попытка упала ПОСЛЕ того, как журнал начал запись, и
    транзакция откатилась (сердца нет). Ретрай с тем же `interaction_id` ставит сердце по-настоящему
    — и строка HEART обязана появиться. Прежний дедуп SET NX ставил ключ до коммита и глушил её:
    сердце в `shop_favorites` есть, в журнале — нет."""
    from app.models.shop import ShopFavorite

    ids = await _seed_shop(sm)
    uid = await _user(sm, "+79995557017")
    h = _auth(uid)
    body = {"interaction_id": "flaky-call-0001", "position": 4}
    real_load = shop_signal_service._load

    async def _boom(*_a: object, **_k: object) -> None:
        raise RuntimeError("db hiccup mid-transaction")

    monkeypatch.setattr(shop_signal_service, "_load", _boom)
    try:
        r = await api.post(f"/shop/products/{ids['a1']}/favorite", headers=h, json=body)
        assert r.status_code == 500
    except RuntimeError:
        pass  # транспорт теста пробрасывает исключение приложения — это тот же откат
    monkeypatch.setattr(shop_signal_service, "_load", real_load)
    async with sm() as s:
        assert await s.scalar(select(func.count()).select_from(ShopFavorite)) == 0

    r = await api.post(f"/shop/products/{ids['a1']}/favorite", headers=h, json=body)
    assert r.status_code == 200, r.text
    rows = await _rows(sm, uid)
    assert [(r.outcome, r.position) for r in rows] == [(ShopInteractionOutcome.HEART, 4)]


async def test_wardrobe_add_logs_once(
    api: httpx.AsyncClient,
    sm: SM,
    mem_storage: MemoryStorageProvider,
    shop_on: None,
    signals_on: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(get_settings(), "wardrobe_enabled", True)
    async with sm() as s, s.begin():
        u = User(phone="+79995557005", name="Аня", trans_border_consent=True)
        s.add(u)
        await s.flush()
        uid = u.id
    await _w_category(sm)
    store_id = await _w_store(sm)
    pid = await _w_product(sm, mem_storage, store_id)

    body = {"entry": "feed", "position": 6, "dwell_ms": 5200}
    r = await api.post(f"/shop/products/{pid}/wardrobe", headers=_auth(uid), json=body)
    assert r.status_code == 200, r.text
    again = await api.post(f"/shop/products/{pid}/wardrobe", headers=_auth(uid), json=body)
    assert again.status_code == 200
    rows = await _rows(sm, uid)
    assert [(r.outcome, r.product_id, r.position, r.dwell_ms) for r in rows] == [
        (ShopInteractionOutcome.WARDROBE, pid, 6, 5200)
    ]


# ── Уход в магазин: не в журнал, а в эфемерный счётчик ───────────────────────────────────────


def test_out_is_not_an_outcome_of_the_journal() -> None:
    # SEARCH (поиск 02.10) — запрос как решение без товара; UNSKIP (волна 2) — снятый крестик;
    # OUT здесь по-прежнему нет (M-1/D-60).
    assert {o.value for o in ShopInteractionOutcome} == {
        "HEART",
        "UNHEART",
        "SKIP",
        "WARDROBE",
        "SEARCH",
        "UNSKIP",
    }


def _legal_section(slug: str, start: str, end: str) -> str:
    doc = legal_service.get_document(slug)
    assert doc is not None, slug
    head = doc.body.index(start)
    return doc.body[head : doc.body.index(end, head)]


def test_out_counter_on_by_default_is_described_in_goal_12() -> None:
    """Legal-гейт 25.09 (152-ФЗ ст. 5 ч. 5, достоверность описания): счётчик включён по
    умолчанию только потому, что Цель 12 его называет. Замок «флаг включён ⇒ текст есть»: каждое
    место, где legal описал счётчик (pd-consent Цель 12, privacy §3.12 и §6.7б, recsys §2.2 и §5),
    говорит про эфемерный счётчик переходов без товара, а место со сроком — тот срок, который
    на деле даёт сетка `shop_out_counter_ttl_sec` (от одного до двух шагов после ухода)."""
    s = Settings.model_fields
    if not s["shop_out_counter_enabled"].default:
        return
    step = s["shop_out_counter_ttl_sec"].default
    assert step == 1800
    # Срок в тексте выводится из дефолта, а не переписывается руками: разъедутся — тест упадёт.
    lo, hi = step // 60, 2 * step // 60
    # И он же — фактическая жизнь ключа: от ухода до конца сетки больше шага, но не больше двух.
    for now in (1_800 * 1000, 1_800 * 1000 + 1, 1_800 * 1000 + 1799.9):
        life = shop_signal_service.out_counter_expires_at(now, step) - now
        assert step < life <= 2 * step, (now, life)
    term = re.compile(rf"(от {lo} до {hi} минут|{lo}–{hi} минут)")
    no_product = re.compile(r"без (указания конкретного товара|идентификатора товара)")
    counter = re.compile(r"эфемерн\w* счётчик", re.IGNORECASE)  # любой падеж: «…ным счётчиком»

    sections = {
        "pd-consent Цель 12": _legal_section("pd-consent", "### Цель 12", "### Цель 13"),
        "privacy §3.12": _legal_section("privacy", "### 3.12.", "### 3.13."),
        "privacy §6.7б": _legal_section("privacy", "### 6.7б.", "### 6.7в."),
        "recsys §2.1": _legal_section("recsys", "### 2.1.", "### 2.2."),
        "recsys §5": _legal_section("recsys", "## 5.", "## 6."),
    }
    for where, text in sections.items():
        assert counter.search(text), where
    for where in ("pd-consent Цель 12", "privacy §3.12", "recsys §2.1", "recsys §5"):
        assert no_product.search(sections[where]), where
    for where in ("pd-consent Цель 12", "privacy §6.7б", "recsys §5"):
        assert term.search(sections[where]), where
    # Сводка автоматического удаления (privacy §6.8) называет тот же срок.
    assert term.search(_legal_section("privacy", "### 6.8.", "## 7.")), "privacy §6.8"


async def test_out_counter_switched_off_writes_nothing(
    api: httpx.AsyncClient,
    sm: SM,
    shop_on: None,
    signals_on: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Выключатель остаётся рабочим: при `shop_out_counter_enabled = False` уход не оставляет в
    Valkey ничего про человека."""
    monkeypatch.setattr(get_settings(), "shop_out_counter_enabled", False)
    ids = await _seed_shop(sm)
    uid = await _user(sm, "+79995557016")
    r = await api.post(f"/shop/products/{ids['a2']}/out", headers=_auth(uid))
    assert r.status_code == 200, r.text
    redis = await _redis()
    try:
        assert await redis.exists(shop_signal_service.out_counter_key(uid)) == 0
    finally:
        await redis.aclose()


async def test_out_bumps_an_ephemeral_counter_without_product(
    api: httpx.AsyncClient,
    sm: SM,
    shop_on: None,
    signals_on: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """M-1/D-60: уход не пишет ни строки в журнал решений; живому профилю достаётся счётчик по
    (линия, атомик, магазин, семья цвета) — без `product_id`. Срок — граница сетки 30-минутных
    окон (гейт 25.09): время ухода из него не читается."""
    monkeypatch.setattr(get_settings(), "shop_out_counter_enabled", True)
    ids = await _seed_shop(sm)
    uid = await _user(sm, "+79995557006")
    for _ in range(2):
        r = await api.post(f"/shop/products/{ids['a2']}/out", headers=_auth(uid))
        assert r.status_code == 200, r.text
    assert await _rows(sm, uid) == []

    redis = await _redis()
    try:
        key = shop_signal_service.out_counter_key(uid)
        stored = await redis.hgetall(key)
        ttl = await redis.ttl(key)
        expires_at = await redis.expiretime(key)
        await shop_profile.forget(redis, uid)
        forgotten = await redis.exists(key)
    finally:
        await redis.aclose()
    assert stored == {f"ADULT|OUTERWEAR_COATS|{ids['store_a']}|": "2"}
    # Поле — ровно (линия, атомик, магазин, семья цвета): товара в нём нет ни в какой позиции.
    assert [len(f.split("|")) for f in stored] == [4]
    step = get_settings().shop_out_counter_ttl_sec
    assert step == 1800
    assert expires_at % step == 0, expires_at
    assert step < ttl <= 2 * step
    # Удаление аккаунта снимает и этот ключ, не дожидаясь срока.
    assert forgotten == 0


def test_out_counter_expiry_does_not_encode_the_moment() -> None:
    """Любые уходы в одном окне сетки дают один и тот же срок; следующий — на шаг дальше."""
    a = shop_signal_service.out_counter_expires_at(1_800 * 1000 + 1, 1800)
    b = shop_signal_service.out_counter_expires_at(1_800 * 1000 + 1799.9, 1800)
    c = shop_signal_service.out_counter_expires_at(1_800 * 1001, 1800)
    assert a == b == 1_800 * 1002
    assert c == a + 1800


# ── Мастер-флаг D-127 ────────────────────────────────────────────────────────────────────────


async def test_nothing_is_recorded_while_signals_are_off(
    api: httpx.AsyncClient, sm: SM, shop_on: None
) -> None:
    assert get_settings().feed_signals_enabled is False  # прод по умолчанию
    ids = await _seed_shop(sm)
    uid = await _user(sm, "+79995557007")
    h = _auth(uid)
    body = {"position": 1, "dwell_ms": 900, "explore": False}
    assert (
        await api.post(f"/shop/products/{ids['a1']}/favorite", headers=h, json=body)
    ).status_code == 200
    assert (
        await api.request("DELETE", f"/shop/products/{ids['a1']}/favorite", headers=h, json=body)
    ).status_code == 200
    assert (
        await api.post(f"/shop/products/{ids['a3']}/skip", headers=h, json=body)
    ).status_code == 204
    assert (await api.post(f"/shop/products/{ids['a2']}/out", headers=h)).status_code == 200
    assert await _rows(sm) == []
    redis = await _redis()
    try:
        assert await redis.exists(shop_signal_service.out_counter_key(uid)) == 0
    finally:
        await redis.aclose()


# ── 429 на скипе (L9) ────────────────────────────────────────────────────────────────────────


async def test_rate_limited_skip_is_an_honest_429_and_writes_nothing(
    api: httpx.AsyncClient,
    sm: SM,
    shop_on: None,
    signals_on: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Волна 2: у скипа своё окно (пролистывание шлёт скип на каждую вещь).
    monkeypatch.setattr(ratelimit, "SKIP_PER_MIN", 1)
    ids = await _seed_shop(sm)
    uid = await _user(sm, "+79995557008")
    ok = await api.post(f"/shop/products/{ids['a1']}/skip", headers=_auth(uid))
    assert ok.status_code == 204
    limited = await api.post(
        f"/shop/products/{ids['a3']}/skip", headers=_auth(uid), json={"position": 2}
    )
    assert limited.status_code == 429, limited.text
    assert limited.json()["error"] == "rate_limit_exceeded"
    assert int(limited.headers["Retry-After"]) > 0
    async with sm() as s:
        hidden = list(await s.scalars(select(ShopSwipeLeft.product_id)))
    assert hidden == [ids["a1"]]
    assert [r.product_id for r in await _rows(sm, uid)] == [ids["a1"]]


# ── Ретеншн ──────────────────────────────────────────────────────────────────────────────────


async def _seed_rows(sm: SM, uid: int, product_id: int, *, ages_days: list[int]) -> None:
    async with sm() as s, s.begin():
        for age in ages_days:
            row = ShopInteraction(
                user_id=uid,
                product_id=product_id,
                outcome=ShopInteractionOutcome.SKIP,
                lane="ADULT",
                category_key="DRESSES",
                group_key="DRESSES",
                position=3,
                session_seq=7,
                explore=True,
                dwell_ms=1200,
            )
            row.created_at = datetime.now(UTC) - timedelta(days=age)
            s.add(row)


async def test_retention_raw_90_days_positions_14(sm: SM) -> None:
    ids = await _seed_shop(sm)
    uid = await _user(sm, "+79995557009")
    await _seed_rows(sm, uid, ids["a1"], ages_days=[1, 20, 100])

    nulled = await retention.null_stale_shop_positions(sm, days=14, batch=1)  # batch < объёма
    purged = await retention.purge_shop_interactions(sm, days=90, batch=1)
    assert (nulled, purged) == (2, 1)

    rows = sorted(await _rows(sm, uid), key=lambda r: r.created_at, reverse=True)
    assert len(rows) == 2
    fresh, old = rows
    assert (fresh.position, fresh.session_seq, fresh.explore) == (3, 7, True)
    # Позиции ушли, само решение и внимание — нет (они живут до 90 дней).
    assert (old.position, old.session_seq, old.explore) == (None, None, None)
    assert old.dwell_ms == 1200 and old.outcome is ShopInteractionOutcome.SKIP
    # Идемпотентно.
    assert await retention.null_stale_shop_positions(sm, days=14, batch=1) == 0
    assert await retention.purge_shop_interactions(sm, days=90, batch=1) == 0


async def test_retention_runs_even_with_signals_off(
    sm: SM, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Сбор могут выключить, а хранение сверх срока законнее от этого не станет: оба прохода в
    ежедневном ретеншне, не за мастер-флагом."""
    monkeypatch.setattr(retention, "SessionFactory", sm)
    assert get_settings().feed_signals_enabled is False
    ids = await _seed_shop(sm)
    uid = await _user(sm, "+79995557010")
    await _seed_rows(sm, uid, ids["a1"], ages_days=[30, 100])
    result = await retention.run_retention({"storage": MemoryStorageProvider()})
    # Позиции сначала (обе строки старше 14 дней), потом строка старше 90.
    assert (result["shop_interaction_positions"], result["shop_interactions"]) == (2, 1)
    assert len(await _rows(sm, uid)) == 1


async def test_deleted_account_journal_is_purged_after_grace(sm: SM) -> None:
    ids = await _seed_shop(sm)
    gone = await _user(sm, "+79995557011")
    alive = await _user(sm, "+79995557012")
    await _seed_rows(sm, gone, ids["a1"], ages_days=[1, 2])
    await _seed_rows(sm, alive, ids["a1"], ages_days=[1])
    async with sm() as s, s.begin():
        u = await s.get(User, gone)
        assert u is not None
        u.deleted_at = datetime.now(UTC) - timedelta(days=31)

    await retention.purge_deleted_user_signals(sm, batch=100, grace_days=30)
    assert await _rows(sm, gone) == []
    assert len(await _rows(sm, alive)) == 1
    async with sm() as s:
        assert await s.scalar(select(func.count()).select_from(ShopInteraction)) == 1


async def test_account_deletion_drops_the_journal_at_once(
    sm: SM, mem_storage: MemoryStorageProvider
) -> None:
    """recsys.md §6 и Цель 12: накопленное подстройкой магазинов уходит в МОМЕНТ удаления, а не
    на 31-й день grace. Чужой журнал не задет."""
    from app.services import account_service

    ids = await _seed_shop(sm)
    gone = await _user(sm, "+79995557013")
    alive = await _user(sm, "+79995557014")
    await _seed_rows(sm, gone, ids["a1"], ages_days=[1, 2])
    await _seed_rows(sm, alive, ids["a1"], ages_days=[1])

    await account_service.delete_account(sm, user_id=gone, storage=mem_storage)
    assert await _rows(sm, gone) == []
    assert len(await _rows(sm, alive)) == 1


# ── Ревью S-LOG ──────────────────────────────────────────────────────────────────────────────


async def test_same_interaction_id_on_heart_then_unheart_is_two_decisions(
    api: httpx.AsyncClient, sm: SM, shop_on: None, signals_on: None
) -> None:
    """Клиент может выдать один `interaction_id` на показ карточки: «сердце → снять сердце» на ней
    же — два решения, а не ретрай. И «сердце» ещё раз после снятия — третье."""
    ids = await _seed_shop(sm)
    uid = await _user(sm, "+79995557015")
    h = _auth(uid)
    body = {"interaction_id": "card-view-0001", "position": 2}
    assert (
        await api.post(f"/shop/products/{ids['a1']}/favorite", headers=h, json=body)
    ).status_code == 200
    r = await api.request("DELETE", f"/shop/products/{ids['a1']}/favorite", headers=h, json=body)
    assert r.status_code == 200
    assert (
        await api.post(f"/shop/products/{ids['a1']}/favorite", headers=h, json=body)
    ).status_code == 200
    assert [r.outcome for r in await _rows(sm, uid)] == [
        ShopInteractionOutcome.HEART,
        ShopInteractionOutcome.UNHEART,
        ShopInteractionOutcome.HEART,
    ]


async def test_concurrent_double_skip_is_one_fresh_decision(sm: SM) -> None:
    """Два параллельных скипа одной карточки (дабл-тап с разными `interaction_id`): второй ждёт
    первый на уникальном индексе и НЕ считается новым решением. Раньше оба читали «строки нет»
    до вставки и журнал получал две строки SKIP."""
    import asyncio

    from app.services import shop_service

    ids = await _seed_shop(sm)
    uid = await _user(sm, "+79995557016")
    async with sm() as first, sm() as second:
        _u1, fresh1 = await shop_service.skip(first, user_id=uid, product_id=ids["a1"])
        # Вторая транзакция стартует, пока первая не закоммичена: её вставка упрётся в индекс.
        pending = asyncio.create_task(shop_service.skip(second, user_id=uid, product_id=ids["a1"]))
        await asyncio.sleep(0.2)
        assert not pending.done()
        await first.commit()
        _u2, fresh2 = await pending
        await second.commit()
    assert (fresh1, fresh2) == (True, False)


async def test_colour_snapshot_follows_the_source_rule(
    api: httpx.AsyncClient, sm: SM, shop_on: None, signals_on: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Снимок цвета в журнале — по правилу источников (план ленты 25.09, Ф3) и с порогом доверия
    скора (гейт tester D): уверенный ответ Sonnet вытесняет слово фида; без Sonnet — слово фида,
    пока включён запасной путь; выключен — NULL."""
    from app.services import shop_features

    ids = await _seed_shop(sm)
    uid = await _user(sm, "+79995557020")
    h = _auth(uid)
    async with sm() as s, s.begin():
        await s.execute(
            update(ShopProduct)
            .where(ShopProduct.id.in_([ids["a1"], ids["a2"], ids["a3"]]))
            .values(attrs={"color": "Чёрный"})
        )
        prod = await s.get(ShopProduct, ids["a1"])
        assert prod is not None
        row = await shop_features.ensure_row(s, prod)
        shop_features.apply_sonnet(
            row,
            {"color_primary": "BEIGE", "color_confidence": 0.9, "style_tags": []},
            sig="x",
            cache_key=None,
            model="m",
            batch_id="b",
            version=1,
        )
    await api.post(f"/shop/products/{ids['a1']}/favorite", headers=h, json={})
    await api.post(f"/shop/products/{ids['a2']}/favorite", headers=h, json={})
    monkeypatch.setattr(get_settings(), "shop_color_feed_fallback", False)
    await api.post(f"/shop/products/{ids['a3']}/favorite", headers=h, json={})
    rows = {r.product_id: r.color_family for r in await _rows(sm, uid)}
    assert rows == {ids["a1"]: "BEIGE", ids["a2"]: "BLACK", ids["a3"]: None}
