"""Поведенческие сигналы ленты (docs/architecture/feed-signals.md, v1 + §12).

Покрытие по FR: транзакционность записи со свайпом (§4.3) · клэмпы (§4.1) · UNFAVORITE (§9 п.1)
· лесенка глубоких исходов включая сторно (§12.3) · rate-limit (§4.4) · ретеншн батчами
(§3.3/§12.1) · сырьё и агрегат — всем (D-127, договорное основание) · мастер-флаг OFF =
поля молча игнорируются (§6) · одна голова alembic.
"""

from __future__ import annotations

import logging
import math
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.core.config import get_settings
from app.core.security import create_access_token
from app.models.category import Category
from app.models.enums import TasteLane, TasteSeason, WardrobeSourceType
from app.models.user import User
from app.models.user_category_taste import UserCategoryTaste
from app.models.wardrobe_item import WardrobeItem
from app.workers.feed_signals import (
    recompute_taste,
    recompute_taste_profiles,
)


def _auth(user_id: int) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_access_token(user_id)}"}


@pytest.fixture
def signals_on(monkeypatch: pytest.MonkeyPatch) -> None:
    """Мастер-флаг §6 в тестах включается явно (дефолт False — это тоже проверяемый контракт).
    Setattr-on-singleton — паттерн conftest (никогда cache_clear)."""
    monkeypatch.setattr(get_settings(), "feed_signals_enabled", True)


async def _user(sm: async_sessionmaker, phone: str, *, opt_in: bool = False) -> int:
    async with sm() as s, s.begin():
        u = User(phone=phone, district="Хамовники", taste_profile_opt_in=opt_in)
        s.add(u)
        await s.flush()
        return u.id


async def _category(
    sm: async_sessionmaker, *, key: str = "DRESSES_DRESSES", group: str = "DRESSES"
) -> int:
    async with sm() as s, s.begin():
        c = Category(key=key, name="Платья", group_key=group)
        s.add(c)
        await s.flush()
        return c.id


# --- транзакционность: строка едет тем же коммитом, что свайп (§4.3) ---------------------


# --- клэмпы (§4.1: мусор не роняет свайп) ------------------------------------------------


# --- визибилити-гейт левого свайпа (ревью 2026-08-28) ------------------------------------


# --- мастер-флаг §6 и разделение труб ----------------------------------------------------


# --- UNFAVORITE (§9 п.1) -----------------------------------------------------------------


# --- rate-limit (§4.4) -------------------------------------------------------------------


# --- агрегат вкуса: только под opt-in + файрвол (§3.2/§6/§12.7) --------------------------


# --- лесенка §12.3 (включая сторно) ------------------------------------------------------


# --- ретеншн (§3.3 + §12.1 legal), батчами -----------------------------------------------


# --- COEC-baseline (§12.1) ---------------------------------------------------------------


# --- мастер-флаг держит ОБЕ половины петли (гейт-прогон 2026-08-30) ----------------------


# --- одна голова alembic -----------------------------------------------------------------


def test_alembic_single_head() -> None:
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    cfg = Config("alembic.ini")
    heads = ScriptDirectory.from_config(cfg).get_heads()
    assert len(heads) == 1, f"ожидалась одна голова alembic, найдено: {heads}"


# ── Лесенка ленты магазинов (21-feed-personalisation §4, построена 23.09) ─────────────────────


async def _shop_product(sm: async_sessionmaker, category_key: str = "DRESSES_DRESSES") -> int:
    """Магазин с одним товаром нужной категории."""
    from app.models.enums import ShopNetwork, ShopPlacement, ShopProductStatus
    from app.models.shop import ShopProduct, ShopStore

    async with sm() as s, s.begin():
        store = await s.scalar(select(ShopStore).limit(1))
        if store is None:
            store = ShopStore(
                connector_key="admitad_finn_flare",
                network=ShopNetwork.ADMITAD,
                external_id="115422",
                name="Магазин",
                placement=ShopPlacement.MAIN,
                ready_for_feed=True,
            )
            s.add(store)
            await s.flush()
        p = ShopProduct(
            store_id=store.id,
            external_key=f"p{datetime.now(UTC).timestamp()}",
            title="Платье",
            category_key=category_key,
            price=2990,
            pictures=[],
            out_url="https://ad.example/g/x/?subid={subid}",
            status=ShopProductStatus.ACTIVE,
        )
        s.add(p)
        await s.flush()
        return p.id


async def test_shop_signals_feed_the_same_taste_profile_with_smaller_weights(
    sm: async_sessionmaker, signals_on: None
) -> None:
    """Владелец 22.09: «вкус ОДИН общий на обе ленты, действия в магазинах с меньшим весом».

    До 23.09 лента магазинов вкус только ЧИТАЛА: сердце и скип по товарам никуда не попадали, и
    профиль рос исключительно от действий в Даром. Теперь сигналы магазинов попадают в тот же
    `taste_score` — сердце +1, скип −0.5, гардероб +2 — но не трогают счётчики лесенки Даром
    (`ladder_*` называют стадии сделки, которых у товара не бывает) и доли решений.
    """
    from app.models.shop import ShopFavorite, ShopSwipeLeft

    uid = await _user(sm, "+79910000301", opt_in=True)
    await _category(sm)
    liked = await _shop_product(sm)
    skipped = await _shop_product(sm)
    async with sm() as s, s.begin():
        s.add(ShopFavorite(user_id=uid, product_id=liked, saved_price=2990))
        s.add(
            ShopSwipeLeft(
                user_id=uid, product_id=skipped, until=datetime.now(UTC) + timedelta(days=7)
            )
        )
    async with sm() as s, s.begin():
        await recompute_taste(s, settings=get_settings())
    async with sm() as s:
        rows = (
            await s.scalars(select(UserCategoryTaste).where(UserCategoryTaste.user_id == uid))
        ).all()
    assert len(rows) == 1
    row = rows[0]
    # +1 за сердце, −0.5 за скип, затухание за сегодняшний день ≈ 1.
    assert row.taste_score == pytest.approx(0.5, abs=0.02)
    assert row.category_key == "DRESSES_DRESSES" and row.group_key == "DRESSES"
    # Счётчики Даром не тронуты: у товара нет ни заявки, ни сделки.
    assert row.sample_count == 0, "доли решений считаются только по сырью Даром"


async def test_shop_wardrobe_beats_heart_and_skip(sm: async_sessionmaker, signals_on: None) -> None:
    """Товар в гардеробе — самая глубокая стадия из доступных ленте магазинов (сделки там нет):
    +2 вместо +1 за сердце, и один товар считается один раз, а не дважды."""
    from app.models.shop import ShopFavorite

    uid = await _user(sm, "+79910000302", opt_in=True)
    await _category(sm)
    pid = await _shop_product(sm)
    async with sm() as s, s.begin():
        s.add(ShopFavorite(user_id=uid, product_id=pid, saved_price=2990))
        s.add(
            WardrobeItem(
                user_id=uid,
                source_type=WardrobeSourceType.SHOP_PRODUCT,
                shop_product_id=pid,
                original_photo_key="wardrobe/x.jpg",
            )
        )
    async with sm() as s, s.begin():
        await recompute_taste(s, settings=get_settings())
    async with sm() as s:
        row = await s.scalar(select(UserCategoryTaste).where(UserCategoryTaste.user_id == uid))
    assert row is not None
    assert row.taste_score == pytest.approx(2.0, abs=0.02), "гардероб, а не гардероб + сердце"


# ── Фаза B (D-0.49, 21-feed-personalisation §3а.1, построена 23.09): уход +4 и вкус по магазину ──


async def _store_of(sm: async_sessionmaker, product_id: int) -> int:
    from app.models.shop import ShopProduct

    async with sm() as s:
        store_id = await s.scalar(select(ShopProduct.store_id).where(ShopProduct.id == product_id))
    assert store_id is not None
    return int(store_id)


async def test_shop_out_intent_is_the_deepest_shop_stage(
    sm: async_sessionmaker, signals_on: None
) -> None:
    """Уход в магазин +4 перебивает гардероб (+2), сердце (+1) и скип (−0.5): одна пара — один
    вес, повторный уход к тому же товару пару не удваивает. Категория — снимок с намерения.
    Та же пара суммой по магазину даёт `user_store_taste` = 4."""
    from app.models.shop import ShopFavorite, ShopSwipeLeft
    from app.models.shop_out_intent import ShopOutIntent, product_token
    from app.models.user_store_taste import UserStoreTaste

    uid = await _user(sm, "+79910000303", opt_in=True)
    await _category(sm)
    pid = await _shop_product(sm)
    store_id = await _store_of(sm, pid)
    async with sm() as s, s.begin():
        s.add(ShopFavorite(user_id=uid, product_id=pid, saved_price=2990))
        s.add(
            ShopSwipeLeft(user_id=uid, product_id=pid, until=datetime.now(UTC) + timedelta(days=7))
        )
        s.add(
            WardrobeItem(
                user_id=uid,
                source_type=WardrobeSourceType.SHOP_PRODUCT,
                shop_product_id=pid,
                original_photo_key="wardrobe/x.jpg",
            )
        )
        # M-1 (24.09): у намерения нет товара, только HMAC-токен пары — склейка с сердцем, скипом
        # и гардеробом того же товара обязана пройти через него.
        token = product_token(get_settings().jwt_secret, user_id=uid, product_id=pid)
        for _ in range(2):
            s.add(
                ShopOutIntent(
                    user_id=uid,
                    product_token=token,
                    store_id=store_id,
                    category_key="DRESSES_DRESSES",
                )
            )
    async with sm() as s, s.begin():
        await recompute_taste(s, settings=get_settings())
    async with sm() as s:
        row = await s.scalar(select(UserCategoryTaste).where(UserCategoryTaste.user_id == uid))
        store_rows = (await s.scalars(select(UserStoreTaste))).all()
    assert row is not None
    assert row.taste_score == pytest.approx(4.0, abs=0.02), "уход, а не сумма стадий"
    assert row.category_key == "DRESSES_DRESSES"
    assert [(r.user_id, r.store_id) for r in store_rows] == [(uid, store_id)]
    assert store_rows[0].taste_score == pytest.approx(4.0, abs=0.02)


async def test_intent_survives_product_removal_via_its_snapshot(
    sm: async_sessionmaker, signals_on: None
) -> None:
    """Карточку сняли, а намерение своей категории и магазина (и токена пары) не теряет —
    снимок на то и снимок. Без него чистка каталога стирала бы самый сильный сигнал."""
    from app.models.shop import ShopProduct
    from app.models.shop_out_intent import ShopOutIntent, product_token
    from app.models.user_store_taste import UserStoreTaste

    uid = await _user(sm, "+79910000304", opt_in=True)
    await _category(sm)
    pid = await _shop_product(sm)
    store_id = await _store_of(sm, pid)
    token = product_token(get_settings().jwt_secret, user_id=uid, product_id=pid)
    async with sm() as s, s.begin():
        s.add(
            ShopOutIntent(
                user_id=uid, product_token=token, store_id=store_id, category_key="DRESSES_DRESSES"
            )
        )
    async with sm() as s, s.begin():
        await s.execute(ShopProduct.__table__.delete().where(ShopProduct.id == pid))
    async with sm() as s:
        intent = await s.scalar(select(ShopOutIntent).where(ShopOutIntent.user_id == uid))
    assert intent is not None and intent.product_token == token and intent.store_id == store_id

    async with sm() as s, s.begin():
        await recompute_taste(s, settings=get_settings())
    async with sm() as s:
        row = await s.scalar(select(UserCategoryTaste).where(UserCategoryTaste.user_id == uid))
        store_row = await s.scalar(select(UserStoreTaste).where(UserStoreTaste.user_id == uid))
    assert row is not None and row.taste_score == pytest.approx(4.0, abs=0.02)
    assert store_row is not None and store_row.store_id == store_id


async def test_store_taste_sums_by_store_and_drops_deleted(
    sm: async_sessionmaker, signals_on: None
) -> None:
    """`user_store_taste`: Σ по парам магазина (сердце +1, скип −0.5 → 0.5). Удалившийся выпадает
    из охвата лесенок МАГАЗИНОВ: строка сносится на первом же пересчёте (выключателя «не
    подстраивать» нет — владелец 23.09, D-0.49; удаление аккаунта — единственный выход)."""
    from app.models.shop import ShopFavorite, ShopSwipeLeft
    from app.models.user_store_taste import UserStoreTaste

    alive = await _user(sm, "+79910000305", opt_in=True)
    gone = await _user(sm, "+79910000307", opt_in=True)
    await _category(sm)  # FK `shop_products.category_key`
    liked = await _shop_product(sm)
    skipped = await _shop_product(sm)
    store_id = await _store_of(sm, liked)
    async with sm() as s, s.begin():
        for uid in (alive, gone):
            s.add(ShopFavorite(user_id=uid, product_id=liked, saved_price=2990))
            s.add(
                ShopSwipeLeft(
                    user_id=uid, product_id=skipped, until=datetime.now(UTC) + timedelta(days=7)
                )
            )

    async with sm() as s, s.begin():
        await recompute_taste(s, settings=get_settings())
    async with sm() as s:
        store_taste = (await s.scalars(select(UserStoreTaste))).all()
    rows = {(r.user_id, r.store_id): r.taste_score for r in store_taste}
    assert set(rows) == {(alive, store_id), (gone, store_id)}
    assert all(v == pytest.approx(0.5, abs=0.02) for v in rows.values()), rows

    async with sm() as s, s.begin():
        u_gone = await s.get(User, gone)
        assert u_gone is not None
        u_gone.deleted_at = datetime.now(UTC)
    async with sm() as s, s.begin():
        await recompute_taste(s, settings=get_settings())
    async with sm() as s:
        store_users = {r.user_id for r in (await s.scalars(select(UserStoreTaste))).all()}
        taste = {
            r.user_id: r.taste_score for r in (await s.scalars(select(UserCategoryTaste))).all()
        }
    assert store_users == {alive}, "удаление выводит из охвата лесенок магазинов"
    assert taste[alive] == pytest.approx(0.5, abs=0.02)
    assert gone not in taste


# ── План ленты 25.09: M16/L30 (ночная джоба), H5 (вкус долей), SEAS (сезоны), M14 (фильтр) ──


def _lift(row: UserCategoryTaste) -> float:
    """lift = log2((p + m)/(ê + m)) — как его берёт лента (`shop_service._lift_t`)."""
    m = get_settings().taste_lift_m
    return math.log2((row.p + m) / (row.e_hat + m))


async def _taste_t(
    sm: async_sessionmaker, uid: int, now: datetime, lane: TasteLane = TasteLane.ADULT
) -> dict[str, float]:
    """То, что лента Shop прибавит к скору (÷ `shop_w_taste`): T(n)·clip(lift, ±1) по атомику."""
    from app.services import shop_service

    async with sm() as s:
        q = shop_service._taste_subquery(uid, get_settings(), now, lane=lane)
        return {k: float(t) for k, t in (await s.execute(select(q))).all()}


async def _shop_decisions(
    sm: async_sessionmaker,
    uid: int,
    category_key: str,
    *,
    hearts: int = 0,
    skips: int = 0,
    filtered: bool | None = None,
    branch: str | None = None,
) -> list[int]:
    """Товары категории: `hearts` сохранённых и `skips` скрытых этим человеком."""
    from app.models.shop import ShopFavorite, ShopProduct, ShopSwipeLeft

    ids = [await _shop_product(sm, category_key) for _ in range(hearts + skips)]
    async with sm() as s, s.begin():
        if branch is not None:
            await s.execute(
                update(ShopProduct).where(ShopProduct.id.in_(ids)).values(attrs={"branch": branch})
            )
        for i, pid in enumerate(ids):
            if i < hearts:
                s.add(ShopFavorite(user_id=uid, product_id=pid, saved_price=2990))
            else:
                s.add(
                    ShopSwipeLeft(
                        user_id=uid,
                        product_id=pid,
                        until=datetime.now(UTC) + timedelta(days=7),
                        filtered=filtered,
                    )
                )
    return ids


def test_m16_batches_shrink_with_row_width() -> None:
    """M16: 1000 строк — потолок, а не константа. Добавь в срез ещё колонок, и 1000 строк × 40
    колонок снова вышли бы за 32 767 параметров; батч обязан сжаться по ширине строки."""
    from app.workers.feed_signals import _batches

    narrow = _batches([{"a": 1, "b": 2}] * 2500)
    assert [len(b) for b in narrow] == [1000, 1000, 500]
    wide = _batches([{f"c{i}": 0 for i in range(40)}] * 2000)
    assert all(len(b) * 40 <= 32_767 for b in wide)
    assert sum(len(b) for b in wide) == 2000
    assert _batches([]) == []


async def test_l30_missing_flag_in_worker_env_is_logged_loudly(
    sm: async_sessionmaker, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """L30: Coolify задаёт переменные backend и worker раздельно. Не заданный у воркера
    `FEED_SIGNALS_ENABLED` молча равен False — ни вкуса, ни ретеншна. Такой случай — ошибка в
    логе джобы; явно выключенный флаг — нет (это решение, а не забытая переменная)."""
    monkeypatch.setattr("app.workers.feed_signals.SessionFactory", sm)
    missing = get_settings().model_copy(update={"feed_signals_enabled": False})
    missing.__pydantic_fields_set__.discard("feed_signals_enabled")
    monkeypatch.setattr("app.workers.feed_signals.get_settings", lambda: missing)
    with caplog.at_level(logging.ERROR, logger="app.workers.feed_signals"):
        out = await recompute_taste_profiles({})
    assert out == {"taste_upserted": 0, "profile_rows": 0}
    assert any("FEED_SIGNALS_ENABLED" in r.getMessage() for r in caplog.records)

    caplog.clear()
    explicit = get_settings().model_copy(update={"feed_signals_enabled": False})
    explicit.__pydantic_fields_set__.add("feed_signals_enabled")
    monkeypatch.setattr("app.workers.feed_signals.get_settings", lambda: explicit)
    with caplog.at_level(logging.ERROR, logger="app.workers.feed_signals"):
        await recompute_taste_profiles({})
    assert not caplog.records


async def test_h5_six_hearts_of_thirty_at_base_rate_is_neutral(
    sm: async_sessionmaker, signals_on: None
) -> None:
    """H5: 6 сердец из 30 показов при её обычной доле 0,2 — это НЕ нелюбовь. Сумма «+1 / −0,5»
    давала −6 (и лента уводила от того, что она сохраняет); доля против базы даёт ≈0."""
    uid = await _user(sm, "+79910002201")
    await _category(sm)
    await _shop_decisions(sm, uid, "DRESSES_DRESSES", hearts=6, skips=24)
    now = datetime.now(UTC)
    async with sm() as s, s.begin():
        await recompute_taste(s, settings=get_settings(), now=now)
    async with sm() as s:
        row = await s.scalar(select(UserCategoryTaste).where(UserCategoryTaste.user_id == uid))
    assert row is not None
    assert row.taste_score == pytest.approx(-6.0, abs=0.05), "legacy-сумма та же, что до правки"
    assert (row.p, row.e, row.n) == pytest.approx((6.0, 30.0, 30.0), abs=0.01)
    assert row.e_hat == pytest.approx(6.0, abs=0.05), "ожидание = 30 показов × база 0,2"
    assert abs(_lift(row)) < 0.1
    assert abs((await _taste_t(sm, uid, now))["DRESSES_DRESSES"]) < 0.1


async def test_h5_many_skips_are_negative_but_capped_and_unseen_is_zero(
    sm: async_sessionmaker, signals_on: None
) -> None:
    """H5: 50 скипов категории — вкус отрицательный, но не глубже потолка (клип ±1 × доверие);
    ни разу не показанная категория — 0 (строки нет), а не «выше пролистанной суммой»."""
    uid = await _user(sm, "+79910002202")
    await _category(sm)
    await _category(sm, key="TOPS_TSHIRTS", group="TOPS")
    await _shop_decisions(sm, uid, "TOPS_TSHIRTS", hearts=10)
    await _shop_decisions(sm, uid, "DRESSES_DRESSES", skips=50)
    now = datetime.now(UTC)
    async with sm() as s, s.begin():
        await recompute_taste(s, settings=get_settings(), now=now)
    t = await _taste_t(sm, uid, now)
    trust = 50 / (50 + get_settings().taste_trust_k)
    assert -1.0 <= t["DRESSES_DRESSES"] < 0
    assert t["DRESSES_DRESSES"] == pytest.approx(-trust, abs=0.01), "упёрлось в клип −1"
    assert t["TOPS_TSHIRTS"] > 0.5
    assert "BOTTOMS_JEANS" not in t


async def test_h5_lanes_isolate_kids_shop_from_adult(
    sm: async_sessionmaker, signals_on: None
) -> None:
    """K-LEAK в таблицах вкуса: сердца на детских товарах (ветка kids) пишут линию KIDS_SHOP — и
    срез атомика, и вкус по магазину. Взрослая лента их не видит, детская видит."""
    from app.models.user_store_taste import UserStoreTaste

    uid = await _user(sm, "+79910002203")
    await _category(sm, key="KIDS_TOPS", group="KIDS")
    await _category(sm, key="TOPS_TSHIRTS", group="TOPS")
    await _shop_decisions(sm, uid, "KIDS_TOPS", hearts=10, branch="kids")
    await _shop_decisions(sm, uid, "TOPS_TSHIRTS", skips=10)
    now = datetime.now(UTC)
    async with sm() as s, s.begin():
        await recompute_taste(s, settings=get_settings(), now=now)
    async with sm() as s:
        lanes = {
            (r.category_key, r.lane) for r in (await s.scalars(select(UserCategoryTaste))).all()
        }
        store_lanes = {r.lane for r in (await s.scalars(select(UserStoreTaste))).all()}
    assert lanes == {("KIDS_TOPS", TasteLane.KIDS_SHOP), ("TOPS_TSHIRTS", TasteLane.ADULT)}
    assert store_lanes == {TasteLane.KIDS_SHOP, TasteLane.ADULT}
    adult = await _taste_t(sm, uid, now)
    kids = await _taste_t(sm, uid, now, TasteLane.KIDS_SHOP)
    assert "KIDS_TOPS" not in adult and "TOPS_TSHIRTS" not in kids
    assert "KIDS_TOPS" in kids


async def test_m14_skips_under_active_filter_weigh_half(
    sm: async_sessionmaker, signals_on: None
) -> None:
    """M14: под фильтром «Низ» она листает низ — лента не должна выучить «низ не нравится» так же
    сильно, как от свободной ленты. Скип под фильтром весит `taste_filtered_skip_w` = 0,5."""
    await _category(sm)
    await _category(sm, key="BOTTOMS_JEANS", group="BOTTOMS")
    free = await _user(sm, "+79910002301")
    under_filter = await _user(sm, "+79910002302")
    for uid, filtered in ((free, False), (under_filter, True)):
        await _shop_decisions(sm, uid, "DRESSES_DRESSES", hearts=5)
        await _shop_decisions(sm, uid, "BOTTOMS_JEANS", skips=20, filtered=filtered)
    now = datetime.now(UTC)
    async with sm() as s, s.begin():
        await recompute_taste(s, settings=get_settings(), now=now)
    async with sm() as s:
        rows = {
            r.user_id: r
            for r in (
                await s.scalars(
                    select(UserCategoryTaste).where(
                        UserCategoryTaste.category_key == "BOTTOMS_JEANS"
                    )
                )
            ).all()
        }
    assert rows[under_filter].e == pytest.approx(rows[free].e * 0.5, rel=0.01)
    assert rows[under_filter].n == pytest.approx(rows[free].n * 0.5, rel=0.01)
    t_free = (await _taste_t(sm, free, now))["BOTTOMS_JEANS"]
    t_filter = (await _taste_t(sm, under_filter, now))["BOTTOMS_JEANS"]
    assert t_free < t_filter < 0


def _seas_row(
    uid: int, key: str, season: TasteSeason, year: int, p: float, e_hat: float, n: float
) -> UserCategoryTaste:
    return UserCategoryTaste(
        user_id=uid,
        category_key=key,
        season=season,
        season_year=year,
        group_key=key.split("_")[0],
        favorite_rate=0.0,
        skip_rate=0.0,
        zoom_rate=0.0,
        p=p,
        e=n,
        e_hat=e_hat,
        n=n,
    )


async def test_seas_unhearted_only_signal_leaves_no_slice(
    sm: async_sessionmaker, signals_on: None
) -> None:
    """SEAS (LOW аудита): срезы только апсертились, и снятое сердце — единственный сигнал
    категории — оставляло плюс навсегда. Живой заход теперь собирается целиком: сигнала нет —
    среза нет."""
    from app.models.shop import ShopFavorite

    uid = await _user(sm, "+79910002402")
    await _category(sm)
    (pid,) = await _shop_decisions(sm, uid, "DRESSES_DRESSES", hearts=1)
    async with sm() as s, s.begin():
        await recompute_taste(s, settings=get_settings())
    async with sm() as s:
        assert await s.scalar(select(func.count()).select_from(UserCategoryTaste)) == 1
    async with sm() as s, s.begin():
        await s.execute(ShopFavorite.__table__.delete().where(ShopFavorite.product_id == pid))
    async with sm() as s, s.begin():
        await recompute_taste(s, settings=get_settings())
    async with sm() as s:
        assert await s.scalar(select(func.count()).select_from(UserCategoryTaste)) == 0


async def test_seas_repeat_shop_skip_refreshes_its_time(
    sm: async_sessionmaker, signals_on: None
) -> None:
    """SEAS (LOW аудита): повторный скип двигал только срок скрытия, а время отказа оставалось от
    первого скипа — ночной вкус гасил свежий отказ как месячной давности."""
    from app.models.shop import ShopSwipeLeft
    from app.services import shop_service

    uid = await _user(sm, "+79910002403")
    await _category(sm)
    pid = await _shop_product(sm)
    old = datetime.now(UTC) - timedelta(days=40)
    async with sm() as s, s.begin():
        s.add(ShopSwipeLeft(user_id=uid, product_id=pid, until=old, created_at=old))
    async with sm() as s, s.begin():
        await shop_service.skip(s, user_id=uid, product_id=pid, filtered=True)
    async with sm() as s:
        row = await s.scalar(select(ShopSwipeLeft).where(ShopSwipeLeft.user_id == uid))
    assert row is not None
    assert row.created_at > datetime.now(UTC) - timedelta(minutes=5)
    assert row.filtered is True
