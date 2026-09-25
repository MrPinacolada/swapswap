"""Ф6 плана ленты (волна D): отдельный алгоритм Kids — пол ребёнка и размер в детских линиях.

Приёмка плана: мама мальчика после скипов девичьего видит больше мальчикового; чередование BOY и
GIRL даёт положительные оба лифта (двое детей); двое детей 98 и 128 — оба размера в плюсе, и
«вырос» не приписывается младшему; размер на ступень вверх получает долю (дрейф вверх); взрослая
линия этих признаков не видит (файрвол); флаг выключен — признаков нет. Флаг по умолчанию
включён: это признаки детских вещей, с которыми взаимодействует взрослый пользователь (приложение
18+), а не данные о ребёнке (владелец 25.09).
"""

# ruff: noqa: F401, F811 — фикстуры `engine_on` / `r` живут в tests.feed_profile_helpers

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from redis.asyncio import Redis
from sqlalchemy import select

from app.core.config import Settings
from app.models.category import Category
from app.models.enums import (
    InteractionOutcome,
    ItemCondition,
    ItemStatus,
    ShopInteractionOutcome,
    ShopNetwork,
    ShopPlacement,
    ShopProductStatus,
    TasteLane,
)
from app.models.item import Item
from app.models.item_features import ItemFeatures
from app.models.shop import ShopProduct, ShopStore
from app.models.shop_product_features import SOURCE_FEED, SOURCE_SONNET, ShopProductFeatures
from app.models.user import User
from app.services import feed_profile, shop_service
from app.services.feed_profile import F_KID_GENDER, F_KID_SIZE, CandidateFeatures
from tests.feed_profile_helpers import (
    SM,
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


@pytest.fixture
def kids_on(engine_on: Settings, monkeypatch: pytest.MonkeyPatch) -> Settings:
    monkeypatch.setattr(engine_on, "feed_kids_profile", True)
    return engine_on


def _kid(cid: int, gender: str | None = None, size: str | None = None) -> CandidateFeatures:
    attrs: list[tuple[str, str]] = []
    if gender:
        attrs.append((F_KID_GENDER, gender))
    if size:
        attrs.append((F_KID_SIZE, size))
    return CandidateFeatures(id=cid, group="KIDS", atom="KIDS_CLOTHES", attrs=tuple(attrs))


_owners = iter(range(7100, 7999))


async def _kids_items(sm: SM, spec: list[tuple[str | None, str | None]]) -> list[int]:
    """Детские вещи Даром с признаками `item_features` (пол, размер)."""
    async with sm() as s, s.begin():
        owner = User(phone=f"+7999000{next(_owners)}", district="Москва", city="Москва")
        s.add(owner)
        await s.flush()
        cat = await s.scalar(select(Category).where(Category.key == "KIDS_CLOTHES"))
        assert cat is not None
        ids: list[int] = []
        for gender, size in spec:
            it = Item(
                owner_id=owner.id,
                category_id=cat.id,
                status=ItemStatus.ACTIVE,
                condition=ItemCondition.GOOD,
                price_points=7,
                photos=["items/x.jpg"],
                title="Детское",
                district="Москва",
            )
            s.add(it)
            await s.flush()
            s.add(
                ItemFeatures(
                    item_id=it.id,
                    kids_gender=gender,
                    size_code=size,
                    source="moderation",
                    version=1,
                )
            )
            ids.append(it.id)
        return ids


async def _decide(
    sm: SM, uid: int, ids: list[int], outcome: InteractionOutcome, at: datetime
) -> None:
    for k, iid in enumerate(ids):
        await darom(sm, uid, "KIDS_CLOTHES", outcome, at=at + timedelta(seconds=k), item_id=iid)


async def test_boy_mom_skips_girl_things_boy_rises(sm: SM, r: Redis, kids_on: Settings) -> None:
    await seed_categories(sm)
    girls = await _kids_items(sm, [("GIRL", None)] * 5)
    boys = await _kids_items(sm, [("BOY", None)] * 3)
    uid = await user(sm, "+79990007001")
    at = now() - H
    await _decide(sm, uid, girls, InteractionOutcome.SKIP, at)
    await _decide(sm, uid, boys, InteractionOutcome.FAVORITE, at + timedelta(minutes=5))
    prof = await profile(sm, r, uid, lane=TasteLane.KIDS_DAROM)
    assert score(prof, _kid(1, "BOY")) > score(prof, _kid(2)) > score(prof, _kid(3, "GIRL"))


async def test_two_children_both_genders_positive(sm: SM, r: Redis, kids_on: Settings) -> None:
    """Сын и дочь: лайки чередуются, а пролистывает она вещи без пола (игрушки, унисекс-мелочь).
    Лифт на каждое значение — оба пола в плюсе (argmax выбрал бы одного)."""
    await seed_categories(sm)
    boys = await _kids_items(sm, [("BOY", None)] * 3)
    girls = await _kids_items(sm, [("GIRL", None)] * 3)
    other = await _kids_items(sm, [(None, None)] * 8)
    uid = await user(sm, "+79990007002")
    at = now() - H
    await _decide(sm, uid, other, InteractionOutcome.SKIP, at)
    liked = [x for pair in zip(boys, girls, strict=True) for x in pair]
    await _decide(sm, uid, liked, InteractionOutcome.FAVORITE, at + timedelta(minutes=5))
    prof = await profile(sm, r, uid, lane=TasteLane.KIDS_DAROM)
    parts = {g: feed_profile.explain(prof, _kid(1, g))[F_KID_GENDER] for g in ("BOY", "GIRL")}
    assert parts["BOY"] > 0 and parts["GIRL"] > 0, parts


async def test_two_heights_positive_and_size_up_gets_credit(
    sm: SM, r: Redis, kids_on: Settings
) -> None:
    """Двое детей на 98 и 128: оба роста в плюсе, и 98 не получает «вырос». Рост на ступень вверх
    (104) — доля лайков 98: ребёнок растёт, лента заранее предлагает следующий размер."""
    await seed_categories(sm)
    small = await _kids_items(sm, [(None, "KIDS_H_98")] * 3)
    big = await _kids_items(sm, [(None, "KIDS_H_128")] * 3)
    misc = await _kids_items(sm, [(None, "KIDS_H_146")] * 6)
    uid = await user(sm, "+79990007003")
    at = now() - H
    await _decide(sm, uid, misc, InteractionOutcome.SKIP, at)
    await _decide(sm, uid, small + big, InteractionOutcome.FAVORITE, at + timedelta(minutes=5))
    prof = await profile(sm, r, uid, lane=TasteLane.KIDS_DAROM)

    def part(size: str) -> float:
        return feed_profile.explain(prof, _kid(1, size=size)).get(F_KID_SIZE, 0.0)

    assert part("KIDS_H_98") > 0 and part("KIDS_H_128") > 0
    assert 0 < part("KIDS_H_104") < part("KIDS_H_98")
    assert part("KIDS_H_146") < 0


async def test_adult_lane_never_sees_kid_features(sm: SM, r: Redis, kids_on: Settings) -> None:
    await seed_categories(sm)
    boys = await _kids_items(sm, [("BOY", "KIDS_H_104")] * 4)
    uid = await user(sm, "+79990007004")
    await _decide(sm, uid, boys, InteractionOutcome.FAVORITE, now() - H)
    adult = await profile(sm, r, uid)
    assert F_KID_GENDER not in adult.weights and F_KID_SIZE not in adult.weights
    assert not any(k[0] in (F_KID_GENDER, F_KID_SIZE) for k in adult.long)


async def test_flag_off_no_kid_features(
    sm: SM, r: Redis, engine_on: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert engine_on.feed_kids_profile  # по умолчанию вкл (владелец 25.09)
    monkeypatch.setattr(engine_on, "feed_kids_profile", False)
    await seed_categories(sm)
    boys = await _kids_items(sm, [("BOY", "KIDS_H_104")] * 4)
    uid = await user(sm, "+79990007005")
    await _decide(sm, uid, boys, InteractionOutcome.FAVORITE, now() - H)
    prof = await profile(sm, r, uid, lane=TasteLane.KIDS_DAROM)
    assert F_KID_GENDER not in prof.weights
    assert feed_profile.explain(prof, _kid(1, "BOY", "KIDS_H_104")).get(F_KID_GENDER) is None


async def test_shop_kids_gender_sql_equals_score_many(
    sm: SM, r: Redis, kids_on: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Детская лента магазинов: пол ребёнка в SQL-скоре — то же правило и те же числа, что
    `score_many` (уверенный Sonnet, неуверенный Sonnet → фид, UNCLEAR → фид, только фид, ничего)."""
    monkeypatch.setattr(kids_on, "shop_feed_enabled", True)
    shop_service.reset_live_caches()
    await seed_categories(sm)
    seen = datetime.now(UTC) - timedelta(days=1)
    rows: list[tuple[str, str | None, float | None, str | None, list[str]]] = [
        (SOURCE_SONNET, "BOY", 0.9, "GIRL", ["KIDS_H_104", "KIDS_H_110"]),
        (SOURCE_SONNET, "BOY", 0.3, "GIRL", ["KIDS_H_98"]),
        (SOURCE_SONNET, "UNCLEAR", 0.9, "BOY", []),
        (SOURCE_FEED, None, None, "GIRL", ["KIDS_H_128"]),
        (SOURCE_FEED, None, None, None, []),
    ]
    async with sm() as s, s.begin():
        st = ShopStore(
            connector_key="admitad_kid",
            network=ShopNetwork.ADMITAD,
            external_id="kid",
            name="Детский",
            placement=ShopPlacement.MAIN,
            ready_for_feed=True,
        )
        s.add(st)
        await s.flush()
        pids: list[int] = []
        for n, (src, sg, conf, fg, sizes) in enumerate(rows * 2):
            p = ShopProduct(
                store_id=st.id,
                external_key=f"kid-{n}",
                title=f"Детское {n}",
                category_key="KIDS_CLOTHES",
                price=1990,
                pictures=[f"https://cdn.example/k/{n}.jpg"],
                out_url="https://ad.example/?subid={subid}",
                status=ShopProductStatus.ACTIVE,
                attrs={"branch": "kids"},
                sizes_in_stock=sizes,
            )
            p.first_seen_at = seen
            s.add(p)
            await s.flush()
            s.add(
                ShopProductFeatures(
                    product_id=p.id,
                    store_id=st.id,
                    source=src,
                    kids_gender=sg,
                    attrs_confidence=conf,
                    feed_gender=fg,
                )
            )
            pids.append(p.id)
    uid = await user(sm, "+79990007006")
    at = now() - H
    # Сердца на «мальчиковом по Sonnet», скипы девичьего по фиду.
    for k, pid in enumerate(pids[:5]):
        outcome = ShopInteractionOutcome.HEART if k in (0, 2) else ShopInteractionOutcome.SKIP
        await shop(
            sm,
            uid,
            "KIDS_CLOTHES",
            outcome,
            at=at + timedelta(seconds=k),
            lane="KIDS_SHOP",
            product_id=pid,
        )
    async with sm() as s:
        prof = await feed_profile.live_profile(
            s, r, kids_on, user_id=uid, lane=TasteLane.KIDS_SHOP, surface="shop"
        )
        assert any(k[0] == F_KID_GENDER for k in prof.terms)
        terms = await shop_service._live_terms(s, prof, seed=7)
        stmt = shop_service.join_features(
            select(ShopProduct.id, terms.expr.label("p")).select_from(ShopProduct)
        )
        sql = {int(i): float(v) for i, v in (await s.execute(stmt)).all()}
        feats = await feed_profile.shop_features(s, list(sql), kids_on)
    want = feed_profile.score_many(prof, feats.values(), seed=7).scores
    for pid, v in want.items():
        assert sql[pid] == pytest.approx(v, abs=1e-9), pid
    # Правило пола: уверенный Sonnet → BOY; неуверенный → фид GIRL; UNCLEAR → фид BOY.
    genders = {pid: dict(feats[pid].attrs).get(F_KID_GENDER) for pid in pids[:5]}
    assert list(genders.values()) == ["BOY", "GIRL", "BOY", "GIRL", None], genders


async def test_kid_rows_purged_when_flag_is_off(sm: SM, r: Redis, kids_on: Settings) -> None:
    """Гейт security D, M-3: флаг Kids выключили — ночь снимает уже записанные производные данные
    о ребёнке сразу, а не через недельный полный пересчёт."""
    from app.models.user_feature_taste import UserFeatureTaste
    from app.workers import feed_signals

    await seed_categories(sm)
    boys = await _kids_items(sm, [("BOY", "KIDS_H_104")] * 4)
    uid = await user(sm, "+79990007007")
    await _decide(sm, uid, boys, InteractionOutcome.FAVORITE, now() - 3 * H)
    await feed_signals.recompute_feature_taste(sm, r, settings=kids_on, now=now())
    async with sm() as s:
        kid = await s.scalars(
            select(UserFeatureTaste.feature).where(UserFeatureTaste.feature.like("kid\\_%"))
        )
        assert set(kid) >= {"kid_gender", "kid_size"}
    kids_on.feed_kids_profile = False
    try:
        await feed_signals.recompute_feature_taste(sm, r, settings=kids_on, now=now() + H)
    finally:
        kids_on.feed_kids_profile = True
    async with sm() as s:
        left = list(
            await s.scalars(
                select(UserFeatureTaste.feature).where(UserFeatureTaste.feature.like("kid\\_%"))
            )
        )
    assert left == []


async def test_kid_size_sql_equals_score_many(sm: SM, kids_on: Settings) -> None:
    """Размер ребёнка у товара Shop в SQL — лучший вклад среди детских размеров в наличии, как у
    `score_many` (профиль синтетический: живая детская лента магазинов размеры не учит — у сердца
    размера нет; код обязан быть верным к тому дню, когда источник появится)."""
    await seed_categories(sm)
    seen = datetime.now(UTC) - timedelta(days=1)
    stock = [["KIDS_H_104", "KIDS_H_110"], ["KIDS_H_98"], [], ["APPAREL_44", "KIDS_H_128"], None]
    async with sm() as s, s.begin():
        st = ShopStore(
            connector_key="admitad_kz",
            network=ShopNetwork.ADMITAD,
            external_id="kz",
            name="Детский",
            placement=ShopPlacement.MAIN,
            ready_for_feed=True,
        )
        s.add(st)
        await s.flush()
        pids: list[int] = []
        for n, sizes in enumerate(stock):
            p = ShopProduct(
                store_id=st.id,
                external_key=f"kz-{n}",
                title=f"Детское {n}",
                category_key="KIDS_CLOTHES",
                price=1990,
                pictures=[f"https://cdn.example/kz/{n}.jpg"],
                out_url="https://ad.example/?subid={subid}",
                status=ShopProductStatus.ACTIVE,
                attrs={"branch": "kids"},
                sizes_in_stock=sizes,
            )
            p.first_seen_at = seen
            s.add(p)
            await s.flush()
            pids.append(p.id)
    prof = feed_profile.LiveProfile(
        user_id=1,
        lane=TasteLane.KIDS_SHOP,
        enabled=True,
        weights={F_KID_SIZE: 12.0},
        trust=0.8,
        terms={(F_KID_SIZE, "KIDS_H_104"): 0.9, (F_KID_SIZE, "KIDS_H_98"): -0.7},
    )
    async with sm() as s:
        terms = await shop_service._live_terms(s, prof, seed=3)
        stmt = select(ShopProduct.id, terms.expr.label("p")).where(ShopProduct.id.in_(pids))
        sql = {int(i): float(v) for i, v in (await s.execute(stmt)).all()}
        feats = await feed_profile.shop_features(s, pids, kids_on)
    want = feed_profile.score_many(prof, feats.values(), seed=3).scores
    for pid in pids:
        assert sql[pid] == pytest.approx(want[pid], abs=1e-9), pid
    assert sql[pids[0]] > 0 > sql[pids[1]] and sql[pids[2]] == 0.0 == sql[pids[3]]


async def test_skips_of_outgrown_size_do_not_drag_the_current_one(
    sm: SM, r: Redis, kids_on: Settings
) -> None:
    """Гейт tester D, находка 5: ребёнку 104, мама пролистывает 98, из которых он вырос. Доля на
    размер вверх — только от лайков: скипы 98 не опускают 104 и не поднимают его."""
    await seed_categories(sm)
    cur = await _kids_items(sm, [(None, "KIDS_H_104")] * 3)
    old = await _kids_items(sm, [(None, "KIDS_H_98")] * 6)
    uid = await user(sm, "+79990007008")
    at = now() - H
    await _decide(sm, uid, cur, InteractionOutcome.FAVORITE, at)
    before = feed_profile.explain(
        await profile(sm, r, uid, lane=TasteLane.KIDS_DAROM), _kid(1, size="KIDS_H_104")
    )[F_KID_SIZE]
    await _decide(sm, uid, old, InteractionOutcome.SKIP, at + timedelta(minutes=5))
    prof = await profile(sm, r, uid, lane=TasteLane.KIDS_DAROM)
    after = feed_profile.explain(prof, _kid(1, size="KIDS_H_104"))[F_KID_SIZE]
    assert after >= before * 0.95, (before, after)
    assert feed_profile.explain(prof, _kid(2, size="KIDS_H_98"))[F_KID_SIZE] < 0


async def test_ten_decisions_move_the_kids_top_twenty(sm: SM, r: Redis, kids_on: Settings) -> None:
    """Приёмка Ф6: после 10 решений детская лента отличается от неперсональной в топ-20 не меньше
    чем на 30 % (пол, размер и атомик работают вместе)."""
    import random

    await seed_categories(sm)
    rng = random.Random(11)  # noqa: S311 — сцена теста
    genders = ["BOY", "GIRL", "UNISEX"]
    sizes = ["KIDS_H_98", "KIDS_H_104", "KIDS_H_110", "KIDS_H_128"]
    liked = await _kids_items(sm, [("BOY", "KIDS_H_104")] * 5)
    skipped = await _kids_items(sm, [("GIRL", "KIDS_H_128")] * 5)
    uid = await user(sm, "+79990007009")
    at = now() - H
    await _decide(sm, uid, skipped, InteractionOutcome.SKIP, at)
    await _decide(sm, uid, liked, InteractionOutcome.FAVORITE, at + timedelta(minutes=5))
    prof = await profile(sm, r, uid, lane=TasteLane.KIDS_DAROM)
    cands = [_kid(100 + k, rng.choice(genders), rng.choice(sizes)) for k in range(80)]
    neutral = [c.id for c in cands[:20]]  # без профиля порядок задаёт intrinsic (здесь — id)
    scores = feed_profile.score_many(prof, cands).scores
    top = [c.id for c in sorted(cands, key=lambda c: (-scores[c.id], c.id))[:20]]
    changed = len(set(top) - set(neutral)) / 20
    assert changed >= 0.3, changed
