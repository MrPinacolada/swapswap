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
from app.models.enums import ShopInteractionOutcome, TasteLane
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


# ── (3) ночь посреди сессии не меняет живой профиль ──────────────────────────────────────────


# ── (4) файрвол линий ────────────────────────────────────────────────────────────────────────


# ── (5) 6 из 30 на уровне её базы — lift ≈ 0 ─────────────────────────────────────────────────


# ── (6) свайп всей страницы — полный охват без дублей ────────────────────────────────────────


# ── (7) смена вкуса ──────────────────────────────────────────────────────────────────────────


# ── (8) случайные свайпы не отравляют ленту ──────────────────────────────────────────────────


NOISE_BAND = 10.0  # четверть потолка ±40: заметно меньше свежести (35) и сдвига от 5 скипов


# ── (9) холодный старт ───────────────────────────────────────────────────────────────────────


# ── (10) возврат через 8 дней ────────────────────────────────────────────────────────────────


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


