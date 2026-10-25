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
    ShopInteractionOutcome,
    ShopNetwork,
    ShopPlacement,
    ShopProductStatus,
    TasteLane,
)
from app.models.shop import ShopProduct, ShopStore
from app.models.shop_product_features import SOURCE_FEED, SOURCE_SONNET, ShopProductFeatures
from app.models.user import User
from app.services import feed_profile, shop_service
from app.services.feed_profile import F_KID_GENDER, F_KID_SIZE, CandidateFeatures
from tests.feed_profile_helpers import (
    SM,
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


