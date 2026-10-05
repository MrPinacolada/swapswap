"""Тесты эффекта обучения ленты (план ленты 25.09, Ф1 «Тесты эффекта в CI», 10 сценариев) +
эффекты внимания из приёмки Ф2. Проверяется ЭФФЕКТ: как решения меняют персональную часть скора
кандидатов (уровень профиля, `feed_profile`) или порядок страницы (уровень колоды).

Статус по фазам. Волна C: пакет C1 (движок) делает зелёными (1b), (3), (4), (5), (6), (7), (8),
(10) на уровне профиля, пакет C2 (колода) — (2) и (9) на уровне колоды и (4) по ключам линий.
Волна D (Ф4): (1) — цвет Даром в скоре, из снимка `item_interactions.color_family` и
`item_features`; соседние семьи — доля кредита.
"""

# ruff: noqa: F401, F811 — фикстуры `engine_on` / `r` живут в tests.feed_profile_helpers

from __future__ import annotations

import math
from datetime import timedelta

import httpx
import pytest
from redis.asyncio import Redis

from app.core.config import Settings, get_settings
from app.core.security import create_access_token
from app.models.category import Category
from app.models.enums import (
    InteractionOutcome,
    ItemCondition,
    ItemStatus,
    ShopInteractionOutcome,
    TasteLane,
)
from app.models.item import Item
from app.models.user import User
from app.services import feed_profile
from app.services.feed_profile import CandidateFeatures
from app.workers import feed_signals
from tests.feed_profile_helpers import (
    COAT,
    DRESS,
    KIDS,
    SKIRT,
    SM,
    TSHIRT,
    darom,
    engine_on,
    now,
    profile,
    r,
    score,
    seed_categories,
    shop,
    user,
)

H = timedelta(hours=1)
D = timedelta(days=1)


def _auth(uid: int) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_access_token(uid)}"}


def _colored(cid: int, grp: str, atom: str, color: str) -> CandidateFeatures:
    return CandidateFeatures(id=cid, group=grp, atom=atom, attrs=(("color1", color),))


RED_SKIRT = _colored(20, "BOTTOMS", "BOTTOMS_SKIRTS", "RED")
WHITE_SKIRT = _colored(21, "BOTTOMS", "BOTTOMS_SKIRTS", "WHITE")
RED_TSHIRT = _colored(22, "TOPS", "TOPS_TSHIRTS", "RED")
BLUE_TSHIRT = _colored(23, "TOPS", "TOPS_TSHIRTS", "BLUE")


async def _deck_items(sm: SM, spec: list[tuple[str, str, float]]) -> list[int]:
    """Каталог колоды: (атомик, группа, intrinsic) → id вещей в районе «Москва»."""
    async with sm() as s, s.begin():
        owner = User(phone="+79990003000", district="Москва", city="Москва")
        s.add(owner)
        await s.flush()
        cats: dict[str, int] = {}
        ids: list[int] = []
        for atom, grp, sc in spec:
            if atom not in cats:
                c = Category(key=atom, name=atom, base_price_points=6, group_key=grp)
                s.add(c)
                await s.flush()
                cats[atom] = c.id
            it = Item(
                owner_id=owner.id,
                category_id=cats[atom],
                status=ItemStatus.ACTIVE,
                condition=ItemCondition.GOOD,
                price_points=7,
                photos=["items/x.jpg"],
                title="Вещь",
                district="Москва",
            )
            s.add(it)
            await s.flush()
            it.feed_score = sc
            it.impressions = 10
            ids.append(it.id)
        return ids


async def _viewer(sm: SM, phone: str) -> int:
    async with sm() as s, s.begin():
        u = User(phone=phone, district="Москва", city="Москва")
        s.add(u)
        await s.flush()
        return u.id


@pytest.fixture
def deck_on(monkeypatch: pytest.MonkeyPatch, engine_on: Settings) -> Settings:
    """Колода Даром на живом профиле: v2 + пересортировка хвоста на каждом курсоре (C2)."""
    monkeypatch.setattr(engine_on, "feed_deck_enabled", True)
    monkeypatch.setattr(engine_on, "feed_rerank_on_page", True)
    monkeypatch.setattr(engine_on, "feed_explore_epsilon", 0.0)
    return engine_on


# ── (1) обобщение цвета на другие категории ──────────────────────────────────────────────────


async def test_1_red_generalises_to_other_categories(
    sm: SM,
    r: Redis,
    engine_on: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Ф4: лайкает красные платья и пролистывает белые — красный это выбор ВНУТРИ платьев
    (остаток к атомику), и он переносится на другие категории: красная юбка поднимается, белая —
    опускается. Цвет — снимок семьи в строке журнала Даром (`item_interactions.color_family`)."""
    monkeypatch.setattr(engine_on, "feed_attr_features", True)
    await seed_categories(sm)
    uid = await user(sm, "+79990004001")
    at = now()
    before = score(await profile(sm, r, uid, at=at), RED_SKIRT)
    await darom(
        sm, uid, "TOPS_TSHIRTS", InteractionOutcome.SKIP, at=at - 2 * H, n=8, color_family="BLUE"
    )
    await darom(
        sm, uid, "DRESSES_DRESSES", InteractionOutcome.SKIP, at=at - H, n=4, color_family="WHITE"
    )
    await darom(
        sm,
        uid,
        "DRESSES_DRESSES",
        InteractionOutcome.FAVORITE,
        at=at - H + timedelta(minutes=5),
        n=4,
        color_family="RED",
    )
    prof = await profile(sm, r, uid, at=at)
    after = score(prof, RED_SKIRT)
    assert after > before + 1.0, (before, after)
    assert score(prof, RED_SKIRT) > score(prof, WHITE_SKIRT)
    # Соседняя семья (розовое) — часть красного кредита, но меньше самого красного.
    pink = feed_profile.explain(prof, _colored(24, "BOTTOMS", "BOTTOMS_SKIRTS", "PINK"))["color1"]
    red = feed_profile.explain(prof, RED_SKIRT)["color1"]
    assert 0 < pink < red, (pink, red)


async def test_1c_shop_color_off_by_flag_for_darom_on_for_shop(
    sm: SM,
    r: Redis,
    engine_on: Settings,
) -> None:
    """Флаги Ф4 раздельные: в скоре Shop атрибуты по умолчанию есть (SHOP_ATTR_FEATURES), в
    скоре Даром — нет (FEED_ATTR_FEATURES выкл), хотя профиль учит цвет один на обе ленты."""
    assert engine_on.shop_attr_features and not engine_on.feed_attr_features
    await seed_categories(sm)
    uid = await user(sm, "+79990004010")
    t = now() - H
    await shop(sm, uid, "DRESSES_DRESSES", ShopInteractionOutcome.SKIP, at=t, n=4, color="WHITE")
    await shop(sm, uid, "DRESSES_DRESSES", ShopInteractionOutcome.HEART, at=t, n=4, color="RED")
    shop_prof = await profile(sm, r, uid, surface="shop")
    darom_prof = await profile(sm, r, uid)
    assert feed_profile.explain(shop_prof, RED_SKIRT).get("color1", 0.0) > 0
    assert "color1" not in feed_profile.explain(darom_prof, RED_SKIRT)


# ── (1b) без ложного обобщения ───────────────────────────────────────────────────────────────


async def test_1b_red_dresses_do_not_lift_red_skirts(
    sm: SM,
    r: Redis,
    engine_on: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Лайкает ВСЕ платья, а платья попадались только красные; юбки — разных цветов и мимо.
    Красное объяснено платьями (цвет — остаток к атомику), красная юбка не поднимается над
    белой. Контроль: у «плоской» модели (цвет относительно базы) красный лифт был бы большим."""
    monkeypatch.setattr(engine_on, "feed_attr_features", True)
    await seed_categories(sm)
    uid = await user(sm, "+79990004002")
    t = now() - 3 * D
    await shop(sm, uid, "DRESSES_DRESSES", ShopInteractionOutcome.HEART, at=t, n=20, color="RED")
    for color in ("RED", "WHITE", "BLACK", "BLUE", "GREEN"):
        await shop(sm, uid, "BOTTOMS_SKIRTS", ShopInteractionOutcome.SKIP, at=t, n=2, color=color)
    await shop(sm, uid, "TOPS_TSHIRTS", ShopInteractionOutcome.SKIP, at=t, n=10)
    prof = await profile(sm, r, uid, surface="shop")
    # Вклад красного цвета в скор красной юбки — в пределах шума (вес цвета 12, «ложное
    # обобщение» дало бы ≈ 8 пунктов), и юбка остаётся ниже нейтральной (её атомик пролистан).
    red_color = feed_profile.explain(prof, RED_SKIRT)["color1"]
    assert score(prof, RED_SKIRT) < 0
    # Контроль: «плоская» модель (цвет относительно базы, без иерархии) на тех же данных.
    cell = prof.long[("color1", "RED")]
    flat = math.log2((cell[0] + prof.m) / (prof.e_hat(cell) + prof.m))
    sat = engine_on.profile_long_sat
    flat_contrib = prof.trust * engine_on.profile_w_color1 * sat * math.tanh(flat / sat)
    assert flat_contrib > 5.0
    # Остаток от сжатия m на уровнях группы и атомика есть, но это доли плоского обобщения.
    assert red_color < 0.4 * flat_contrib and red_color < 3.5, (red_color, flat_contrib)


# ── (2) 5 быстрых скипов на длинной истории ─────────────────────────────────────────────────


async def test_2_profile_five_skips_move_long_and_short_history_alike(
    sm: SM,
    r: Redis,
    engine_on: Settings,
) -> None:
    """Уровень профиля (двухшкальная модель): 5 скипов платьев в сессии сдвигают персональную
    часть платья заметно — и у новенькой, и у юзерки с историей 200 показов (сессионный остаток
    не тонет в долгом аккумуляторе)."""
    await seed_categories(sm)
    shifts = {}
    for phone, hist in (("+79990004003", 10), ("+79990004004", 200)):
        uid = await user(sm, phone)
        t = now() - 5 * D
        await darom(sm, uid, "DRESSES_DRESSES", InteractionOutcome.FAVORITE, at=t, n=hist // 2)
        await darom(sm, uid, "DRESSES_DRESSES", InteractionOutcome.SKIP, at=t, n=hist // 2)
        await darom(sm, uid, "BOTTOMS_SKIRTS", InteractionOutcome.SKIP, at=t, n=hist)
        await feed_signals.recompute_feature_taste(sm, r, settings=engine_on, now=now() - 2 * H)
        feed_profile.reset_caches()
        at = now()
        before = score(await profile(sm, r, uid, at=at), DRESS)
        await darom(
            sm,
            uid,
            "DRESSES_DRESSES",
            InteractionOutcome.SKIP,
            at=at - 5 * timedelta(minutes=1),
            n=5,
        )
        after = score(await profile(sm, r, uid, at=at), DRESS)
        shifts[hist] = after - before
    assert shifts[10] < -8 and shifts[200] < -8, shifts
    assert shifts[200] < 0.5 * shifts[10] + 0  # длинная история не глушит отклик больше чем вдвое


async def test_2_deck_share_drops_after_five_fast_skips(
    api: httpx.AsyncClient, sm: SM, r: Redis, deck_on: Settings
) -> None:
    spec = [
        ("DRESSES_DRESSES", "DRESSES", 100.0 - k)
        if k % 2 == 0
        else ("BOTTOMS_SKIRTS", "BOTTOMS", 100.0 - k)
        for k in range(60)
    ]
    ids = await _deck_items(sm, spec)
    dress_ids = {i for i, (a, _g, _s) in zip(ids, spec, strict=True) if a == "DRESSES_DRESSES"}
    uid = await _viewer(sm, "+79990004005")
    h = _auth(uid)
    page1 = [it["id"] for it in (await api.get("/items/feed?limit=10", headers=h)).json()]
    for iid in page1:
        body = {"item_id": iid, "dwell_ms": 300}
        await api.post(
            "/swipes/left" if iid in dress_ids else "/swipes/right", headers=h, json=body
        )
    page2 = [
        it["id"]
        for it in (await api.get(f"/items/feed?limit=10&cursor={page1[-1]}", headers=h)).json()
    ]
    share1 = sum(i in dress_ids for i in page1) / len(page1)
    share2 = sum(i in dress_ids for i in page2) / len(page2)
    assert share2 <= share1 * 2 / 3 and share2 > 0


# ── (3) ночь посреди сессии не меняет живой профиль ──────────────────────────────────────────


async def test_3_nightly_mid_session_keeps_live_profile(
    sm: SM,
    r: Redis,
    engine_on: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Водяной знак: ночь считает ≤ as_of, живая свёртка — > as_of; ничего не теряется и не
    считается дважды. Популяционные нормы ночь пересчитывает по определению (это отдельная
    ежесуточная перекалибровка), поэтому приор базы здесь отключён (k = 0) — проверяется именно
    перенос решений из живой дельты в подложку."""
    monkeypatch.setattr(engine_on, "taste_base_prior_n", 0.0)
    await seed_categories(sm)
    uid = await user(sm, "+79990004006")
    t0 = now()
    await darom(sm, uid, "DRESSES_DRESSES", InteractionOutcome.FAVORITE, at=t0 - 3 * D, n=6)
    await darom(sm, uid, "BOTTOMS_SKIRTS", InteractionOutcome.SKIP, at=t0 - 3 * D, n=9)
    await feed_signals.recompute_feature_taste(sm, r, settings=engine_on, now=t0 - 2 * D)
    # Сессия: началась до ночи, продолжилась после.
    await darom(
        sm, uid, "TOPS_TSHIRTS", InteractionOutcome.FAVORITE, at=t0 - 40 * timedelta(minutes=1), n=3
    )
    await darom(
        sm, uid, "DRESSES_DRESSES", InteractionOutcome.SKIP, at=t0 - 20 * timedelta(minutes=1), n=4
    )
    at = t0 + timedelta(minutes=1)
    feed_profile.reset_caches()
    before = await profile(sm, r, uid, at=at)
    await feed_signals.recompute_feature_taste(
        sm, r, settings=engine_on, now=t0 - 30 * timedelta(minutes=1)
    )
    feed_profile.reset_caches()
    after = await profile(sm, r, uid, at=at)
    assert after.as_of is not None and before.as_of is not None and after.as_of > before.as_of
    for cand in (DRESS, SKIRT, TSHIRT, COAT):
        assert math.isclose(score(after, cand), score(before, cand), rel_tol=1e-9, abs_tol=1e-9)
    assert math.isclose(after.n_lane, before.n_lane, rel_tol=1e-9)


# ── (4) файрвол линий ────────────────────────────────────────────────────────────────────────


async def test_4_lanes_are_firewalled_both_ways(sm: SM, r: Redis, engine_on: Settings) -> None:
    await seed_categories(sm)
    uid = await user(sm, "+79990004007")
    await darom(sm, uid, "DRESSES_DRESSES", InteractionOutcome.FAVORITE, at=now() - D, n=4)
    await darom(sm, uid, "BOTTOMS_SKIRTS", InteractionOutcome.SKIP, at=now() - D, n=6)
    at = now() + timedelta(minutes=1)

    async def snap() -> dict[TasteLane, tuple[float, ...]]:
        out = {}
        for lane, surface in (
            (TasteLane.ADULT, "darom"),
            (TasteLane.KIDS_DAROM, "darom"),
            (TasteLane.KIDS_SHOP, "shop"),
        ):
            prof = await profile(sm, r, uid, lane=lane, surface=surface, at=at)
            out[lane] = tuple(score(prof, c) for c in (DRESS, SKIRT, KIDS))
        return out

    s0 = await snap()
    await darom(sm, uid, "KIDS_CLOTHES", InteractionOutcome.FAVORITE, at=now(), n=10)
    s1 = await snap()
    assert s1[TasteLane.ADULT] == s0[TasteLane.ADULT]
    assert s1[TasteLane.KIDS_SHOP] == s0[TasteLane.KIDS_SHOP]
    assert s1[TasteLane.KIDS_DAROM] != s0[TasteLane.KIDS_DAROM]
    await shop(
        sm, uid, "KIDS_SHOES", ShopInteractionOutcome.HEART, at=now(), n=10, lane="KIDS_SHOP"
    )
    s2 = await snap()
    assert s2[TasteLane.ADULT] == s1[TasteLane.ADULT]
    assert s2[TasteLane.KIDS_DAROM] == s1[TasteLane.KIDS_DAROM]
    assert s2[TasteLane.KIDS_SHOP] != s1[TasteLane.KIDS_SHOP]


# ── (5) 6 из 30 на уровне её базы — lift ≈ 0 ─────────────────────────────────────────────────


async def test_5_six_of_thirty_at_her_base_rate_is_neutral(
    sm: SM,
    r: Redis,
    engine_on: Settings,
) -> None:
    await seed_categories(sm)
    uid = await user(sm, "+79990004008")
    t = now() - 4 * D
    await darom(sm, uid, "DRESSES_DRESSES", InteractionOutcome.FAVORITE, at=t, n=6)
    await darom(sm, uid, "DRESSES_DRESSES", InteractionOutcome.SKIP, at=t, n=24)
    for cat in ("BOTTOMS_SKIRTS", "TOPS_TSHIRTS"):
        await darom(sm, uid, cat, InteractionOutcome.FAVORITE, at=t, n=7)
        await darom(sm, uid, cat, InteractionOutcome.SKIP, at=t, n=28)
    prof = await profile(sm, r, uid)
    assert abs(prof.lift_long[("group", "DRESSES")]) < 0.1
    assert abs(prof.lift_long[("atom", "DRESSES_DRESSES")]) < 0.1
    assert abs(score(prof, DRESS)) < 1.0


# ── (6) свайп всей страницы — полный охват без дублей ────────────────────────────────────────


async def test_6_swiping_every_page_covers_catalog_without_duplicates(
    api: httpx.AsyncClient, sm: SM, r: Redis, deck_on: Settings
) -> None:
    ids = await _deck_items(sm, [("DRESSES_DRESSES", "DRESSES", 100.0 - k) for k in range(34)])
    uid = await _viewer(sm, "+79990004009")
    h = _auth(uid)
    seen: list[int] = []
    cursor = ""
    for _ in range(10):
        page = [
            it["id"] for it in (await api.get(f"/items/feed?limit=10{cursor}", headers=h)).json()
        ]
        if not page:
            break
        for iid in page:
            await api.post("/swipes/left", headers=h, json={"item_id": iid})
        seen.extend(page)
        cursor = f"&cursor={page[-1]}"
    assert len(seen) == len(set(seen))
    assert set(seen) == set(ids)


# ── (7) смена вкуса ──────────────────────────────────────────────────────────────────────────


async def test_7_taste_shift_takes_over_within_a_session(
    sm: SM,
    r: Redis,
    engine_on: Settings,
) -> None:
    """20 позитивов по A (платья) в прошлом, сегодня 15 скипов A и 15 позитивов B (юбки) → на
    следующей странице B выше A (к странице 2, порог — строгое превосходство)."""
    await seed_categories(sm)
    uid = await user(sm, "+79990004010")
    t = now() - 4 * D
    await darom(sm, uid, "DRESSES_DRESSES", InteractionOutcome.FAVORITE, at=t, n=20)
    await darom(sm, uid, "TOPS_TSHIRTS", InteractionOutcome.SKIP, at=t, n=30)
    await feed_signals.recompute_feature_taste(sm, r, settings=engine_on, now=now() - 3 * D)
    feed_profile.reset_caches()
    at = now()
    assert score(await profile(sm, r, uid, at=at), DRESS) > score(
        await profile(sm, r, uid, at=at), SKIRT
    )
    for k in range(15):
        ts = at - timedelta(minutes=30) + timedelta(minutes=k)
        await darom(sm, uid, "DRESSES_DRESSES", InteractionOutcome.SKIP, at=ts)
        await darom(
            sm, uid, "BOTTOMS_SKIRTS", InteractionOutcome.FAVORITE, at=ts + timedelta(seconds=20)
        )
    prof = await profile(sm, r, uid, at=at)
    assert score(prof, SKIRT) > score(prof, DRESS)


# ── (8) случайные свайпы не отравляют ленту ──────────────────────────────────────────────────


NOISE_BAND = 10.0  # четверть потолка ±40: заметно меньше свежести (35) и сдвига от 5 скипов


@pytest.mark.parametrize("attention", [False, True])
async def test_8_random_swipes_stay_in_the_noise_band(
    sm: SM,
    r: Redis,
    engine_on: Settings,
    monkeypatch: pytest.MonkeyPatch,
    attention: bool,
) -> None:
    """10 разнонаправленных решений новичка по пяти категориям → персональная часть каждого
    кандидата в шумовой полосе. BA: и с вниманием (быстрые скипы ×1,5 при мэш-тапе)."""
    monkeypatch.setattr(engine_on, "feed_attention", attention)
    await seed_categories(sm)
    uid = await user(sm, "+79990004011")
    at = now()
    cats = ["DRESSES_DRESSES", "BOTTOMS_SKIRTS", "TOPS_TSHIRTS", "OUTERWEAR_COATS", "BOTTOMS_JEANS"]
    for k in range(10):
        outcome = InteractionOutcome.FAVORITE if k % 2 == 0 else InteractionOutcome.SKIP
        await darom(
            sm,
            uid,
            cats[(k * 3) % 5],
            outcome,
            at=at - timedelta(minutes=10 - k),
            dwell_ms=300 if outcome is InteractionOutcome.SKIP else 2000,
        )
    prof = await profile(sm, r, uid, at=at)
    jeans = CandidateFeatures(id=9, group="BOTTOMS", atom="BOTTOMS_JEANS")
    scores = [score(prof, c) for c in (DRESS, SKIRT, TSHIRT, COAT, jeans)]
    assert max(abs(x) for x in scores) <= NOISE_BAND, scores


# ── (9) холодный старт ───────────────────────────────────────────────────────────────────────


async def test_9_cold_start_first_page_is_diverse(
    api: httpx.AsyncClient, sm: SM, r: Redis, deck_on: Settings
) -> None:
    spec = [("DRESSES_DRESSES", "DRESSES", 200.0 - k) for k in range(10)]
    spec += [(f"TOPS_T{k}", "TOPS", 50.0 - k) for k in range(10)]
    await _deck_items(sm, spec)
    uid = await _viewer(sm, "+79990004012")
    page = (await api.get("/items/feed?limit=10", headers=_auth(uid))).json()
    assert len({it["category_name"] for it in page}) >= 8


# ── (10) возврат через 8 дней ────────────────────────────────────────────────────────────────


async def test_10_return_after_eight_days_keeps_last_nights_taste(
    sm: SM,
    r: Redis,
    engine_on: Settings,
) -> None:
    """Сырые скипы старше 7 дней из swipe_lefts ушли (D-32), но вкус — агрегат по признакам:
    первая страница после паузы отражает подложку последней ночи (с затуханием), без скачка к
    неперсональной и без «сессии» из прошлого."""
    await seed_categories(sm)
    uid = await user(sm, "+79990004013")
    t = now() - 10 * D
    await darom(sm, uid, "DRESSES_DRESSES", InteractionOutcome.FAVORITE, at=t, n=8)
    await darom(sm, uid, "BOTTOMS_SKIRTS", InteractionOutcome.SKIP, at=t, n=16)
    night = now() - 8 * D
    await feed_signals.recompute_feature_taste(sm, r, settings=engine_on, now=night)
    feed_profile.reset_caches()
    then = await profile(sm, r, uid, at=night + timedelta(minutes=5))
    back = await profile(sm, r, uid)
    assert not back.sess  # прошлый сеанс не считается текущим
    assert score(back, DRESS) > 0.75 * score(then, DRESS) > 0
    assert score(back, SKIRT) < 0.75 * score(then, SKIRT) < 0


# ── Внимание в награде (приёмка Ф2) ──────────────────────────────────────────────────────────


async def _shop_base(sm: SM, uid: int) -> None:
    """Её обычная доля в Shop ≈ 0,1: десяток пролистанных футболок без цвета."""
    await shop(sm, uid, "TOPS_TSHIRTS", ShopInteractionOutcome.SKIP, at=now() - 3 * D, n=10)


async def test_attentive_skip_is_a_weak_plus_below_a_like(
    sm: SM,
    r: Redis,
    engine_on: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Внимательный скип красного платья поднимает красное в других категориях слабее лайка, но
    выше нуля; тот же скип без телеметрии (старый клиент) — минус."""
    monkeypatch.setattr(engine_on, "feed_attr_features", True)
    await seed_categories(sm)
    res = {}
    for phone, outcome, tele in (
        (
            "+79990004020",
            ShopInteractionOutcome.SKIP,
            {"dwell_ms": 9000, "photo_views": 3, "zoomed": True, "info_opened": True},
        ),
        ("+79990004021", ShopInteractionOutcome.HEART, {}),
        ("+79990004022", ShopInteractionOutcome.SKIP, {}),
    ):
        uid = await user(sm, phone)
        await _shop_base(sm, uid)
        await shop(
            sm,
            uid,
            "DRESSES_DRESSES",
            outcome,
            at=now() - timedelta(minutes=2),
            color="RED",
            **tele,
        )
        prof = await profile(sm, r, uid, surface="shop")
        res[phone] = score(prof, RED_TSHIRT) - score(prof, BLUE_TSHIRT)
    attentive, like, plain = res.values()
    assert 0 < attentive < like, res
    assert plain < 0, res


async def test_fast_skip_pushes_down_harder_than_plain_skip(
    sm: SM,
    r: Redis,
    engine_on: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(engine_on, "feed_attention", True)
    await seed_categories(sm)
    res = []
    for phone, tele in (("+79990004023", {}), ("+79990004024", {"dwell_ms": 300})):
        uid = await user(sm, phone)
        await darom(sm, uid, "TOPS_TSHIRTS", InteractionOutcome.FAVORITE, at=now() - 3 * D, n=5)
        await darom(sm, uid, "TOPS_TSHIRTS", InteractionOutcome.SKIP, at=now() - 3 * D, n=5)
        await darom(
            sm,
            uid,
            "DRESSES_DRESSES",
            InteractionOutcome.SKIP,
            at=now() - timedelta(minutes=3),
            n=3,
            **tele,
        )
        res.append(score(await profile(sm, r, uid), DRESS))
    plain, fast = res
    assert fast < plain < 0


async def test_shop_skip_after_reading_product_screen_is_not_a_fast_skip(
    sm: SM,
    r: Redis,
    engine_on: Settings,
) -> None:
    """Гейт 25.09 (high): в Shop описание — отдельный экран, дека на паузе, и dwell его не видит.
    Открыла товар, прочитала, скипнула с 600 мс dwell — это не быстрый скип: платье уходит вниз
    не сильнее обычного скипа без телеметрии (при быстром скипе было −13,2 против −9,7)."""
    assert get_settings().shop_attention is True
    await seed_categories(sm)
    res = []
    for phone, tele in (
        ("+79990004040", {}),
        ("+79990004041", {"dwell_ms": 600, "photo_views": 1, "info_opened": True}),
        ("+79990004042", {"dwell_ms": 600, "photo_views": 1}),
    ):
        uid = await user(sm, phone)
        await _shop_base(sm, uid)
        await shop(
            sm,
            uid,
            "DRESSES_DRESSES",
            ShopInteractionOutcome.SKIP,
            at=now() - timedelta(minutes=2),
            **tele,
        )
        res.append(score(await profile(sm, r, uid, surface="shop"), DRESS))
    plain, read_then_skip, fast = res
    assert read_then_skip >= plain, res
    # Контроль: тот же скип без экрана товара — по-прежнему быстрый и сильнее обычного.
    assert fast < plain < 0, res


async def test_like_after_zoom_moves_more_than_blind_like(
    sm: SM,
    r: Redis,
    engine_on: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(engine_on, "feed_attention", True)
    await seed_categories(sm)
    res = []
    for phone, tele in (
        ("+79990004025", {}),
        ("+79990004026", {"dwell_ms": 8000, "zoomed": True, "photo_views": 3}),
    ):
        uid = await user(sm, phone)
        await darom(sm, uid, "TOPS_TSHIRTS", InteractionOutcome.SKIP, at=now() - 3 * D, n=10)
        await darom(
            sm,
            uid,
            "DRESSES_DRESSES",
            InteractionOutcome.FAVORITE,
            at=now() - timedelta(minutes=3),
            n=2,
            **tele,
        )
        res.append(score(await profile(sm, r, uid), DRESS))
    blind, zoomed = res
    assert zoomed > blind > 0


async def test_attention_flag_off_ignores_telemetry(
    sm: SM,
    r: Redis,
    engine_on: Settings,
) -> None:
    """Даром по умолчанию без внимания (до Цели 13): быстрый скип = обычный скип."""
    assert get_settings().feed_attention is False
    await seed_categories(sm)
    res = []
    # Одно «сейчас» на обоих людей: затухание считается от времени, и на медленном полном прогоне
    # (preflight, 22 мин) разница в миллисекунды между двумя `now()` давала расхождение 1e-8.
    t0 = now()
    for phone, tele in (("+79990004027", {}), ("+79990004028", {"dwell_ms": 300})):
        uid = await user(sm, phone)
        await darom(sm, uid, "TOPS_TSHIRTS", InteractionOutcome.SKIP, at=t0 - 3 * D, n=5)
        await darom(
            sm,
            uid,
            "DRESSES_DRESSES",
            InteractionOutcome.SKIP,
            at=t0 - timedelta(minutes=3),
            n=3,
            **tele,
        )
        res.append(score(await profile(sm, r, uid, at=t0 + timedelta(minutes=1)), DRESS))
    assert math.isclose(res[0], res[1], abs_tol=1e-9)
