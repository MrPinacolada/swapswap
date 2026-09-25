"""Волна E плана ленты (25.09, Ф7): курсор решения, «Похожие», атрибуты вещи в колоде Даром.

Что проверяется на ЭФФЕКТ:
- атрибуты вещи доезжают до сортировки Даром: выученный цвет поднимает вещи этого цвета, в
  детской линии — выученный пол ребёнка (до волны E колода их не видела: кандидат нёс только
  группу и атомик, и флаги Ф4/Ф6 в Даром ничего не меняли);
- курсор решения: заголовок X-Feed-Decision честно говорит, можно ли; замена буфера ставит
  решённое → keep → пересортированное остальное; обучение доезжает через две карточки; без
  флага, с чужим keep, у холдаута — обычная страница; показы не удваиваются; позиции лога — от
  границы замены; сессия с гонками свайпов не теряет и не дублирует карточки;
- «Похожие»: pure-подбор (тот же атомик, цвет важнее скора, круг по якорям) и API — вещь-двойник
  после лайка встаёт первой в следующей пересортировке, в логе выдачи метка `+sim`.

Нагрузочный тест (20 юзеров, курсор решения каждые два свайпа, прибавка p95 ≤ 10 мс против v1)
запускается вручную: `FEED_BENCH=1 uv run pytest tests/test_feed_wave_e.py -k load -s`.
"""

# ruff: noqa: F401, F811, S311 — фикстуры `engine_on` / `r` живут в tests.feed_profile_helpers;
# случайность — генератор сценариев, не криптография

from __future__ import annotations

import asyncio
import logging
import os
import random
import statistics
import time
from dataclasses import dataclass, field

import httpx
import pytest
from redis.asyncio import Redis
from sqlalchemy import select

from app.core.config import Settings, get_settings
from app.core.security import create_access_token
from app.models.category import Category
from app.models.enums import ItemCondition, ItemStatus
from app.models.item import Item
from app.models.item_features import ItemFeatures
from app.models.item_interaction import ItemInteraction
from app.models.user import User
from app.services import feed_deck, feed_log, feed_ranking
from app.services.feed_deck import DeckCandidate
from app.services.feed_profile import CandidateFeatures
from tests.feed_profile_helpers import SM, engine_on, r

# ── Pure: «Похожие» ──────────────────────────────────────────────────────────────────────────


def _c(iid: int, score: float, atom: str, **attrs: str) -> DeckCandidate:
    return DeckCandidate(
        id=iid, feed_score=score, group_key=atom[:1], atom=atom, attrs=tuple(attrs.items())
    )


def test_similar_same_atom_closest_first() -> None:
    """Похожая вещь — того же атомика; совпавший цвет и стиль важнее скора; вещь другого атомика
    того же цвета похожей не считается; исключённое не берётся."""
    anchor = CandidateFeatures(
        id=1, group="D", atom="D", attrs=(("color1", "RED"), ("style", "CASUAL"))
    )
    pool = [
        _c(10, 90, "D", color1="WHITE"),
        _c(11, 10, "D", color1="RED"),
        _c(12, 95, "T", color1="RED"),
        _c(13, 50, "D", color1="RED", style="CASUAL"),
    ]
    scores = {c.id: c.feed_score for c in pool}
    assert feed_deck.pick_similar([anchor], pool, scores, n=2) == [13, 11]
    assert 12 not in feed_deck.pick_similar([anchor], pool, scores, n=4)
    assert feed_deck.pick_similar([anchor], pool, scores, n=1, exclude={13}) == [11]
    assert feed_deck.pick_similar([anchor], pool, scores, n=0) == []


def test_similar_round_robin_and_no_attrs_fallback() -> None:
    """Два якоря — по одной похожей каждому; якорь без атрибутов берёт лучшую по скору вещь
    своего атомика; сам якорь в похожие не попадает."""
    a = CandidateFeatures(id=1, group="D", atom="D", attrs=(("color1", "RED"),))
    b = CandidateFeatures(id=2, group="T", atom="T")
    pool = [
        _c(1, 99, "D", color1="RED"),
        _c(20, 10, "D", color1="RED"),
        _c(21, 80, "D"),
        _c(30, 5, "T"),
        _c(31, 60, "T"),
    ]
    scores = {c.id: c.feed_score for c in pool}
    assert feed_deck.pick_similar([a, b], pool, scores, n=2) == [20, 31]
    assert feed_deck.pick_similar([b], pool, scores, n=2) == [31, 30]


def test_similar_kids_gender_before_colour() -> None:
    """Детская линия: вещь для девочки не «похожа» на вещь для мальчика даже того же цвета
    (гейт tester E, LOW-6)."""
    anchor = CandidateFeatures(
        id=1, group="K", atom="K", attrs=(("color1", "RED"), ("kid_gender", "GIRL"))
    )
    pool = [
        _c(10, 90, "K", color1="RED", kid_gender="BOY"),
        _c(11, 10, "K", color1="BLUE", kid_gender="GIRL"),
    ]
    scores = {c.id: c.feed_score for c in pool}
    assert feed_deck.pick_similar([anchor], pool, scores, n=1) == [11]


def test_candidate_features_carry_attrs() -> None:
    """Кандидат колоды отдаёт скору все атрибуты вещи; старый путь (только `color`) цел."""
    c = _c(1, 0, "D", color1="RED", style="CASUAL")
    assert c.features().attrs == (("color1", "RED"), ("style", "CASUAL"))
    legacy = DeckCandidate(id=2, feed_score=0, group_key="D", atom="D", color="BLUE")
    assert legacy.features().attrs == (("color1", "BLUE"),)


async def test_record_page_position_start_and_policy_by_id(r: Redis, engine_on: Settings) -> None:
    """Замена буфера переставляет счёт позиций на свою границу; своя метка формулы у «Похожих»."""
    await feed_log.record_page(
        r, engine_on, user_id=7, stream="darom", ids=[1, 2, 3], reset=True, variant="v2", policy="p"
    )
    await feed_log.record_page(
        r,
        engine_on,
        user_id=7,
        stream="darom",
        ids=[4, 5],
        reset=False,
        variant="v2",
        policy="p",
        policy_by_id={5: "p+sim"},
        position_start=2,
    )
    m4 = await feed_log.lookup(r, user_id=7, stream="darom", item_id=4)
    m5 = await feed_log.lookup(r, user_id=7, stream="darom", item_id=5)
    assert m4 is not None and m5 is not None
    assert (m4.page_seq, m4.deck_position, m4.policy_version) == (2, 2, "p")
    assert (m5.deck_position, m5.policy_version) == (3, "p+sim")
    await feed_log.record_page(
        r, engine_on, user_id=7, stream="darom", ids=[6], reset=False, variant="v2", policy="p"
    )
    m6 = await feed_log.lookup(r, user_id=7, stream="darom", item_id=6)
    assert m6 is not None and m6.deck_position == 4  # продолжение считает от границы замены


def test_score_many_equals_sum_of_feature_parts() -> None:
    """Быстрый цикл `score_many` (волна E, задержка) даёт то же, что сумма `_feature_parts`
    (explain): случайные профили, признаки с атрибутами, несколькими размерами детской вещи и
    множителем веса атрибутов."""
    import math as _math

    from app.models.enums import TasteLane
    from app.services import feed_profile as fp

    rng = random.Random(11)
    feats = [
        "group",
        "atom",
        "store",
        "price_band",
        *fp.ATTR_FEATURES,
        fp.F_KID_GENDER,
        fp.F_KID_SIZE,
    ]
    for _ in range(200):
        vals = {f: [f"{f}{k}" for k in range(3)] for f in feats}
        prof = fp.LiveProfile(
            user_id=1,
            lane=TasteLane.KIDS_DAROM,
            enabled=True,
            weights={f: rng.choice([0.0, rng.uniform(1, 20)]) for f in feats},
            trust=rng.random(),
            terms={(f, v): rng.uniform(-2, 2) for f in feats for v in vals[f]},
        )
        cands = []
        for i in range(30):
            attrs = tuple((f, rng.choice(vals[f])) for f in fp.ATTR_FEATURES if rng.random() < 0.6)
            attrs += tuple((fp.F_KID_SIZE, v) for v in vals[fp.F_KID_SIZE] if rng.random() < 0.5)
            cands.append(
                CandidateFeatures(
                    id=i,
                    group=rng.choice(vals["group"]),
                    atom=rng.choice(vals["atom"]),
                    store=rng.choice([None, 1]),
                    attrs=attrs,
                    attr_weight=rng.choice([1.0, 0.6]),
                )
            )
        got = fp.score_many(prof, cands, seed=None).scores
        for c in cands:
            x = prof.trust * sum(fp._feature_parts(prof, c).values())
            assert got[c.id] == pytest.approx(prof.cap * _math.tanh(x / prof.cap), abs=1e-9)


# ── API: помощники ───────────────────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class Spec:
    atom: str
    group: str
    score: float
    color: str | None = None
    style: str | None = None
    kids_gender: str | None = None


def _auth(uid: int) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_access_token(uid)}"}


async def _catalog(sm: SM, spec: list[Spec], *, owner_phone: str = "+79990007000") -> list[int]:
    """Вещи в «Москве» по спецификации; цвет, стиль и пол ребёнка — строка item_features
    (уверенность 0,9, как у ответа нейромодерации)."""
    async with sm() as s, s.begin():
        owner = User(phone=owner_phone, district="Москва", city="Москва")
        s.add(owner)
        await s.flush()
        cats = {
            c.key: c.id for c in (await s.execute(select(Category))).scalars() if c.key is not None
        }
        ids: list[int] = []
        for sp in spec:
            if sp.atom not in cats:
                c = Category(key=sp.atom, name=sp.atom, base_price_points=6, group_key=sp.group)
                s.add(c)
                await s.flush()
                cats[sp.atom] = c.id
            it = Item(
                owner_id=owner.id,
                category_id=cats[sp.atom],
                status=ItemStatus.ACTIVE,
                condition=ItemCondition.GOOD,
                price_points=7,
                photos=["items/x.jpg"],
                title="Вещь",
                district="Москва",
            )
            s.add(it)
            await s.flush()
            it.feed_score = sp.score
            it.impressions = 10
            if sp.color or sp.style or sp.kids_gender:
                s.add(
                    ItemFeatures(
                        item_id=it.id,
                        color_primary=sp.color,
                        color_confidence=0.9 if sp.color else None,
                        style_tags=[sp.style] if sp.style else [],
                        kids_gender=sp.kids_gender,
                        attrs_confidence=0.9,
                        source="neuro",
                        version=1,
                    )
                )
            ids.append(it.id)
        return ids


async def _viewer(sm: SM, phone: str) -> int:
    async with sm() as s, s.begin():
        u = User(phone=phone, district="Москва", city="Москва", name="Аня")
        s.add(u)
        await s.flush()
        return u.id


async def _get(api: httpx.AsyncClient, uid: int, qs: str = "") -> httpx.Response:
    resp = await api.get(f"/items/feed?limit=10{qs}", headers=_auth(uid))
    assert resp.status_code == 200, resp.text
    return resp


def _ids(resp: httpx.Response) -> list[int]:
    return [it["id"] for it in resp.json()]


async def _swipe(api: httpx.AsyncClient, uid: int, iid: int, *, like: bool) -> None:
    path = "/swipes/right" if like else "/swipes/left"
    resp = await api.post(path, headers=_auth(uid), json={"item_id": iid, "dwell_ms": 300})
    assert resp.status_code == 204, resp.text


def _keep_qs(cursor: int, keep: list[int], limit: int = 6) -> str:
    return f"&cursor={cursor}" + "".join(f"&keep={k}" for k in keep) + f"&limit={limit}"


async def _deck(r: Redis, uid: int, lane: str = feed_deck.LANE_DAROM) -> list[int]:
    return [int(x) for x in await r.lrange(feed_deck.deck_key(uid, lane), 0, -1)]  # type: ignore[misc]


@pytest.fixture
def deck_v2(monkeypatch: pytest.MonkeyPatch, engine_on: Settings) -> Settings:
    monkeypatch.setattr(engine_on, "feed_deck_enabled", True)
    monkeypatch.setattr(engine_on, "feed_rerank_on_page", True)
    monkeypatch.setattr(engine_on, "feed_explore_epsilon", 0.0)
    return engine_on


@pytest.fixture
def decision_on(monkeypatch: pytest.MonkeyPatch, deck_v2: Settings) -> Settings:
    monkeypatch.setattr(deck_v2, "feed_decision_cursor", True)
    return deck_v2


def _red_white(n: int = 40) -> list[Spec]:
    """Платья через одно красное и белое, intrinsic убывает: без обучения цвета они чередуются."""
    return [
        Spec("DRESSES_DRESSES", "DRESSES", 100.0 - k, color="RED" if k % 2 == 0 else "WHITE")
        for k in range(n)
    ]


# ── API: атрибуты вещи в колоде Даром ────────────────────────────────────────────────────────


@pytest.mark.parametrize("attrs_on", [True, False])
async def test_learned_colour_reaches_darom_deck(
    api: httpx.AsyncClient,
    sm: SM,
    r: Redis,
    deck_v2: Settings,
    monkeypatch: pytest.MonkeyPatch,
    attrs_on: bool,
) -> None:
    """Лайки красных, скипы белых на странице 1 → на странице 2 красные впереди, если вес
    атрибутов включён (FEED_ATTR_FEATURES). Без флага цвета колода не видит, чередуются."""
    monkeypatch.setattr(deck_v2, "feed_attr_features", attrs_on)
    ids = await _catalog(sm, _red_white())
    red = set(ids[::2])
    uid = await _viewer(sm, "+79990007001")
    page1 = _ids(await _get(api, uid))
    assert {i in red for i in page1} == {True, False}
    for iid in page1:
        await _swipe(api, uid, iid, like=iid in red)
    page2 = _ids(await _get(api, uid, f"&cursor={page1[-1]}"))
    top = [i in red for i in page2[:4]]
    if attrs_on:
        assert all(top), page2
    else:
        assert not all(top), page2


@pytest.mark.parametrize("kids_on", [True, False])
async def test_learned_kid_gender_reaches_kids_deck(
    api: httpx.AsyncClient,
    sm: SM,
    r: Redis,
    deck_v2: Settings,
    monkeypatch: pytest.MonkeyPatch,
    kids_on: bool,
) -> None:
    """Детская линия Даром: лайки вещей для девочек, скипы для мальчиков → на следующей странице
    впереди вещи для девочек (FEED_KIDS_PROFILE). Без флага пол ребёнка в сортировку не идёт."""
    monkeypatch.setattr(deck_v2, "feed_kids_profile", kids_on)
    monkeypatch.setattr(deck_v2, "feed_attr_features", False)
    spec = [
        Spec("KIDS_CLOTHES", "KIDS", 100.0 - k, kids_gender="GIRL" if k % 2 == 0 else "BOY")
        for k in range(40)
    ]
    ids = await _catalog(sm, spec)
    girl = set(ids[::2])
    uid = await _viewer(sm, "+79990007002")
    page1 = _ids(await _get(api, uid, "&groups=KIDS"))
    for iid in page1:
        await _swipe(api, uid, iid, like=iid in girl)
    page2 = _ids(await _get(api, uid, f"&groups=KIDS&cursor={page1[-1]}"))
    top = [i in girl for i in page2[:4]]
    if kids_on:
        assert all(top), page2
    else:
        assert not all(top), page2


# ── API: курсор решения ──────────────────────────────────────────────────────────────────────


async def test_decision_header_tells_client_when_it_may_send_keep(
    api: httpx.AsyncClient,
    sm: SM,
    r: Redis,
    deck_v2: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """X-Feed-Decision: 1 — только при флаге и живом профиле с пересортировкой; без флага, в
    shadow, у холдаута — 0; legacy-ветка заголовка не шлёт."""
    await _catalog(sm, _red_white(20))
    uid = await _viewer(sm, "+79990007003")
    assert (await _get(api, uid)).headers["x-feed-decision"] == "0"
    monkeypatch.setattr(deck_v2, "feed_decision_cursor", True)
    assert (await _get(api, uid)).headers["x-feed-decision"] == "1"
    monkeypatch.setattr(deck_v2, "feed_profile_v2", "shadow")
    assert (await _get(api, uid)).headers["x-feed-decision"] == "0"
    monkeypatch.setattr(deck_v2, "feed_profile_v2", "on")
    monkeypatch.setattr(deck_v2, "feed_rerank_on_page", False)
    assert (await _get(api, uid)).headers["x-feed-decision"] == "0"
    monkeypatch.setattr(deck_v2, "feed_rerank_on_page", True)
    monkeypatch.setattr(deck_v2, "feed_holdout_pct", 100)
    assert (await _get(api, uid)).headers["x-feed-decision"] == "0"
    monkeypatch.setattr(deck_v2, "feed_holdout_pct", 0)
    monkeypatch.setattr(deck_v2, "feed_deck_enabled", False)
    assert "x-feed-decision" not in (await _get(api, uid)).headers


async def test_replace_lays_out_decided_keep_then_reranked(
    api: httpx.AsyncClient, sm: SM, r: Redis, decision_on: Settings
) -> None:
    """Два решения, keep = следующие две карточки: колода = решённое → keep → остальное;
    страница — замена буфера (X-Feed-Replace), в ней нет ни решённого, ни keep, зато есть
    отданные раньше, но не показанные карточки."""
    await _catalog(sm, _red_white(30))
    uid = await _viewer(sm, "+79990007004")
    page1 = _ids(await _get(api, uid))
    await _swipe(api, uid, page1[0], like=True)
    await _swipe(api, uid, page1[1], like=False)
    resp = await _get(api, uid, _keep_qs(page1[-1], page1[2:4]))
    assert resp.headers["x-feed-replace"] == "1"
    page = _ids(resp)
    assert len(page) == 6
    assert not set(page) & set(page1[:4])
    assert set(page) & set(page1[4:])  # выброшенный буфер вернулся в пул
    deck = await _deck(r, uid)
    assert set(deck[:2]) == set(page1[:2]) and deck[2:4] == page1[2:4]
    assert deck[4:10] == page
    assert sorted(deck) == sorted(set(deck))  # без дублей


async def test_replace_learns_within_two_cards(
    api: httpx.AsyncClient,
    sm: SM,
    r: Redis,
    decision_on: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Главная приёмка курсора решения: лайк красного и скип белого на первых двух карточках —
    и уже третья карточка после keep красная, хотя в выброшенном буфере шло чередование."""
    monkeypatch.setattr(decision_on, "feed_attr_features", True)
    ids = await _catalog(sm, _red_white(40))
    red = set(ids[::2])
    uid = await _viewer(sm, "+79990007005")
    page1 = _ids(await _get(api, uid))
    assert [i in red for i in page1[4:8]] == [True, False, True, False]
    await _swipe(api, uid, page1[0], like=page1[0] in red)
    await _swipe(api, uid, page1[1], like=page1[1] in red)
    page = _ids(await _get(api, uid, _keep_qs(page1[-1], page1[2:4])))
    assert all(i in red for i in page[:3]), page


@pytest.mark.parametrize("case", ["flag_off", "foreign_keep", "holdout"])
async def test_replace_falls_back_to_plain_page(
    api: httpx.AsyncClient,
    sm: SM,
    r: Redis,
    decision_on: Settings,
    monkeypatch: pytest.MonkeyPatch,
    case: str,
) -> None:
    """Без флага, с keep не из колоды, у холдаута — обычная страница по курсору: без
    X-Feed-Replace, продолжение после курсора, колода не переложена под keep."""
    ids = await _catalog(sm, _red_white(40))
    uid = await _viewer(sm, "+79990007006")
    if case == "holdout":
        monkeypatch.setattr(decision_on, "feed_holdout_pct", 100)
    page1 = _ids(await _get(api, uid))
    await _swipe(api, uid, page1[0], like=True)
    await _swipe(api, uid, page1[1], like=False)
    if case == "flag_off":
        monkeypatch.setattr(decision_on, "feed_decision_cursor", False)
    keep = [max(ids) + 100, max(ids) + 101] if case == "foreign_keep" else page1[2:4]
    resp = await _get(api, uid, _keep_qs(page1[-1], keep))
    assert "x-feed-replace" not in resp.headers
    page = _ids(resp)
    assert page and not set(page) & set(page1)
    deck = await _deck(r, uid)
    assert deck[:10] == page1


async def test_replace_does_not_double_count_impressions(
    api: httpx.AsyncClient, sm: SM, r: Redis, decision_on: Settings
) -> None:
    """Карточка, отданная страницей 1 и вернувшаяся заменой буфера, второй раз показом не
    считается; новая — считается один раз."""
    await r.delete(feed_ranking.IMPRESSIONS_PENDING)
    await _catalog(sm, _red_white(30))
    uid = await _viewer(sm, "+79990007007")
    page1 = _ids(await _get(api, uid))
    await _swipe(api, uid, page1[0], like=True)
    await _swipe(api, uid, page1[1], like=False)
    page = _ids(await _get(api, uid, _keep_qs(page1[-1], page1[2:4], limit=10)))
    raw = await r.hgetall(feed_ranking.IMPRESSIONS_PENDING)  # type: ignore[misc]
    pending = {int(k): int(v) for k, v in raw.items()}
    assert set(page) - set(page1) and set(page) & set(page1)  # и новые, и отданные раньше
    assert all(pending[i] == 1 for i in page), pending


async def test_replace_log_positions_start_at_boundary(
    api: httpx.AsyncClient, sm: SM, r: Redis, decision_on: Settings
) -> None:
    """Лог выдачи: замена — страница 2, позиции с границы (решённое + keep = 4); свайп по
    карточке замены пишет в журнал эти page_seq и позицию."""
    await _catalog(sm, _red_white(30))
    uid = await _viewer(sm, "+79990007008")
    page1 = _ids(await _get(api, uid))
    await _swipe(api, uid, page1[0], like=True)
    await _swipe(api, uid, page1[1], like=False)
    page = _ids(await _get(api, uid, _keep_qs(page1[-1], page1[2:4])))
    meta = await feed_log.lookup(r, user_id=uid, stream="darom", item_id=page[0])
    assert meta is not None and (meta.page_seq, meta.deck_position) == (2, 4)
    await _swipe(api, uid, page[0], like=False)
    async with ReadRows(sm) as rows:
        row = next(x for x in rows if x.item_id == page[0])
    assert (row.page_seq, row.deck_position) == (2, 4)


class ReadRows:
    """Строки журнала решений (async with → list)."""

    def __init__(self, sm: SM) -> None:
        self.sm = sm

    async def __aenter__(self) -> list[ItemInteraction]:
        async with self.sm() as db:
            return list((await db.execute(select(ItemInteraction))).scalars().all())

    async def __aexit__(self, *exc: object) -> None:
        return None


@dataclass
class _Client:
    """Питон-зеркало клиента (`mobile/src/lib/feedPaging.ts`): буфер, курсор решения каждые два
    свайпа с keep = две карточки на экране, замена хвоста за keep, догрузка по курсору."""

    items: list[int] = field(default_factory=list)
    idx: int = 0
    shown: list[int] = field(default_factory=list)

    def apply_replace(self, keep: list[int], page: list[int]) -> None:
        last_keep = max((self.items.index(k) for k in keep if k in self.items), default=-1)
        keep_end = min(max(last_keep + 1, self.idx + 2), len(self.items))
        kept = self.items[:keep_end]
        self.items = kept + [i for i in page if i not in set(kept)]

    def append(self, page: list[int]) -> int:
        fresh = [i for i in page if i not in set(self.items)]
        self.items += fresh
        return len(fresh)


async def _session(api: httpx.AsyncClient, uid: int, *, seed: int = 25) -> list[int]:
    """Сессия до конца каталога с курсором решения каждые два свайпа и гонками (свайп одной–трёх
    карточек, пока летит замена). Возвращает показанное по порядку."""
    rng = random.Random(seed)
    cl = _Client(items=_ids(await _get(api, uid)))
    since = 0
    for _step in range(400):
        if cl.idx >= len(cl.items):
            page = _ids(await _get(api, uid, f"&cursor={cl.items[-1]}"))
            if not page or not cl.append(page):
                break
            continue
        iid = cl.items[cl.idx]
        await _swipe(api, uid, iid, like=rng.random() < 0.5)
        cl.shown.append(iid)
        cl.idx += 1
        since += 1
        if since >= 2 and len(cl.items) - cl.idx > 2:
            since = 0
            keep = cl.items[cl.idx : cl.idx + 2]
            resp = await _get(api, uid, _keep_qs(cl.items[-1], keep))
            page = _ids(resp)
            for _race in range(rng.choice([0, 0, 1, 3])):
                if cl.idx < len(cl.items):
                    raced = cl.items[cl.idx]
                    await _swipe(api, uid, raced, like=rng.random() < 0.5)
                    cl.shown.append(raced)
                    cl.idx += 1
            if resp.headers.get("x-feed-replace") == "1":
                cl.apply_replace(keep, page)
            else:
                cl.append(page)
    return cl.shown


async def test_decision_cursor_session_no_dupes_no_loss(
    api: httpx.AsyncClient, sm: SM, r: Redis, decision_on: Settings
) -> None:
    """Сессия до конца каталога с курсором решения и гонками: ни одна карточка не показана
    дважды, ни одна не потеряна."""
    ids = await _catalog(sm, _red_white(45))
    uid = await _viewer(sm, "+79990007009")
    shown = await _session(api, uid)
    assert len(shown) == len(set(shown)), "карточка показана дважды"
    assert set(shown) == set(ids), set(ids) - set(shown)


async def test_session_counts_each_impression_once(
    api: httpx.AsyncClient,
    sm: SM,
    r: Redis,
    decision_on: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Гейт tester E, MEDIUM: карточку, выброшенную заменой и отданную снова через несколько замен,
    показ считает один раз за сессию колоды. Сценарий, где это случается: сильное предпочтение
    красного опускает белые глубоко, и они возвращаются в выдачу не сразу. Иначе опущенные вещи
    копили бы лишние показы и теряли CTR у всех."""
    monkeypatch.setattr(decision_on, "feed_attr_features", True)
    await r.delete(feed_ranking.IMPRESSIONS_PENDING)
    ids = await _catalog(sm, _red_white(80))
    red = set(ids[::2])
    uid = await _viewer(sm, "+79990007015")
    rng = random.Random(3)
    cl = _Client(items=_ids(await _get(api, uid)))
    since = 0
    for _ in range(40):
        if cl.idx >= len(cl.items):
            cl.append(_ids(await _get(api, uid, f"&cursor={cl.items[-1]}")))
        iid = cl.items[cl.idx]
        await _swipe(api, uid, iid, like=(iid in red) == (rng.random() < 0.8))
        cl.shown.append(iid)
        cl.idx += 1
        since += 1
        if since >= 2 and len(cl.items) - cl.idx > 2:
            since = 0
            keep = cl.items[cl.idx : cl.idx + 2]
            resp = await _get(api, uid, _keep_qs(cl.items[-1], keep))
            if resp.headers.get("x-feed-replace") == "1":
                cl.apply_replace(keep, _ids(resp))
            else:
                cl.append(_ids(resp))
    raw = await r.hgetall(feed_ranking.IMPRESSIONS_PENDING)  # type: ignore[misc]
    pending = {int(k): int(v) for k, v in raw.items()}
    assert len(cl.shown) == len(set(cl.shown))
    assert pending and max(pending.values()) == 1, {k: v for k, v in pending.items() if v > 1}


async def test_decision_flag_on_mid_session_counts_once(
    api: httpx.AsyncClient,
    sm: SM,
    r: Redis,
    deck_v2: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Флаг курсора включили посреди сессии: карточки, отданные до включения и возвращённые первой
    заменой, второй раз показом не считаются (гейт tester E, LOW)."""
    await r.delete(feed_ranking.IMPRESSIONS_PENDING)
    await _catalog(sm, _red_white(30))
    uid = await _viewer(sm, "+79990007017")
    page1 = _ids(await _get(api, uid))
    monkeypatch.setattr(deck_v2, "feed_decision_cursor", True)
    await _swipe(api, uid, page1[0], like=True)
    await _swipe(api, uid, page1[1], like=False)
    resp = await _get(api, uid, _keep_qs(page1[-1], page1[2:4], limit=10))
    assert resp.headers["x-feed-replace"] == "1"
    page = _ids(resp)
    assert set(page) & set(page1)
    raw = await r.hgetall(feed_ranking.IMPRESSIONS_PENDING)  # type: ignore[misc]
    assert all(int(v) == 1 for v in raw.values()), raw


async def test_throttled_page_one_moves_born_mark(
    api: httpx.AsyncClient,
    sm: SM,
    r: Redis,
    decision_on: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Перезагрузка без пересборки (FEED_DECK_MIN_REBUILD_SEC) — буфер клиента новый: метка сборки
    для курсора решения сдвигается, колода та же (гейт tester E)."""
    monkeypatch.setattr(decision_on, "feed_deck_min_rebuild_sec", 600)
    await _catalog(sm, _red_white(30))
    uid = await _viewer(sm, "+79990007016")
    await _get(api, uid)
    deck = await _deck(r, uid)
    born = float(await r.get(feed_deck.deck_born_key(uid, "darom")))
    await asyncio.sleep(0.01)
    await _get(api, uid)
    assert await _deck(r, uid) == deck
    assert float(await r.get(feed_deck.deck_born_key(uid, "darom"))) > born


@pytest.mark.parametrize("how", ["reclaim", "unfavorite"])
async def test_returned_item_is_served_again(
    api: httpx.AsyncClient, sm: SM, r: Redis, decision_on: Settings, how: str
) -> None:
    """Гейт tester E, HIGH-1: вещь, возвращённая из «Мимо» или снятая с лайка до сборки
    колоды, несёт в журнале старое решение — курсор решения не должен считать её решённой и
    прятать в голову колоды. Решённое — только после сборки."""
    ids = await _catalog(sm, _red_white(24))
    z = ids[-1]  # низкий intrinsic — в колоде глубоко, дойдёт до неё только после замен
    uid = await _viewer(sm, "+79990007011")
    if how == "reclaim":
        await _swipe(api, uid, z, like=False)
        resp = await api.post(f"/swipes/missed/{z}/reclaim", headers=_auth(uid))
    else:
        await _swipe(api, uid, z, like=True)
        resp = await api.delete(f"/favorites/{z}", headers=_auth(uid))
    assert resp.status_code == 204, resp.text
    shown = await _session(api, uid)
    assert z in shown
    assert set(shown) == set(ids)


async def test_keep_must_be_served_cards(
    api: httpx.AsyncClient, sm: SM, r: Redis, decision_on: Settings
) -> None:
    """Гейт security E, LOW-3: keep из колоды, но не отданный клиенту, колоду не перекладывает."""
    await _catalog(sm, _red_white(40))
    uid = await _viewer(sm, "+79990007012")
    page1 = _ids(await _get(api, uid))
    await _swipe(api, uid, page1[0], like=True)
    await _swipe(api, uid, page1[1], like=False)
    deck = await _deck(r, uid)
    unserved = [i for i in deck if i not in page1][-2:]
    resp = await _get(api, uid, _keep_qs(page1[-1], unserved))
    assert "x-feed-replace" not in resp.headers
    assert (await _deck(r, uid))[:10] == page1


async def test_replace_rewrites_served_to_client_buffer(
    api: httpx.AsyncClient, sm: SM, r: Redis, decision_on: Settings
) -> None:
    """Гейт tester E, LOW-5: после замены «отданное» — ровно буфер клиента (оставленное на
    экране и страница замены): выброшенные невиданные карточки ступени 3–4 не прячут."""
    await _catalog(sm, _red_white(40))
    uid = await _viewer(sm, "+79990007013")
    page1 = _ids(await _get(api, uid))
    await _swipe(api, uid, page1[0], like=True)
    await _swipe(api, uid, page1[1], like=False)
    page = _ids(await _get(api, uid, _keep_qs(page1[-1], page1[2:4])))
    served = [int(x) for x in await r.lrange(feed_deck.served_key(uid, "darom"), 0, -1)]  # type: ignore[misc]
    assert served == [*page1[2:4], *page]


async def test_replace_lock_busy_waits_once(
    api: httpx.AsyncClient,
    sm: SM,
    r: Redis,
    decision_on: Settings,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Гейт tester E, LOW-3: лок колоды занят (второе устройство) — замена не удалась, и обычная
    страница по курсору второй раз лок не ждёт."""
    await _catalog(sm, _red_white(40))
    uid = await _viewer(sm, "+79990007014")
    page1 = _ids(await _get(api, uid))
    await _swipe(api, uid, page1[0], like=True)
    await _swipe(api, uid, page1[1], like=False)
    await r.set(feed_deck.deck_merge_lock_key(uid, "darom"), "other", px=5000)
    with caplog.at_level(logging.INFO):
        resp = await _get(api, uid, _keep_qs(page1[-1], page1[2:4]))
    assert "x-feed-replace" not in resp.headers
    assert _ids(resp)[0] not in page1  # продолжение после курсора
    busy = [x for x in caplog.messages if "feed-deck lock:" in x and "taken=0" in x]
    assert len(busy) == 1, busy


# ── API: «Похожие» ───────────────────────────────────────────────────────────────────────────


@pytest.mark.parametrize(("similar_on", "via_keep"), [(True, True), (True, False), (False, True)])
async def test_similar_twin_follows_like(
    api: httpx.AsyncClient,
    sm: SM,
    r: Redis,
    decision_on: Settings,
    monkeypatch: pytest.MonkeyPatch,
    similar_on: bool,
    via_keep: bool,
) -> None:
    """Лайк красного платья → его двойник (то же платье, тот же цвет, intrinsic на дне колоды)
    встаёт первой карточкой следующей пересортировки — и по курсору решения, и по обычной
    странице; в логе выдачи метка `+sim`. Без FEED_SIMILAR двойника впереди нет."""
    monkeypatch.setattr(decision_on, "feed_similar", similar_on)
    tops = [Spec("TOPS_TSHIRTS", "TOPS", 80.0 - k, color="BLUE") for k in range(30)]
    whites = [Spec("DRESSES_DRESSES", "DRESSES", 20.0 - k, color="WHITE") for k in range(5)]
    spec = [
        Spec("DRESSES_DRESSES", "DRESSES", 95.0, color="RED", style="ROMANTIC"),
        *tops,
        *whites,
        Spec("DRESSES_DRESSES", "DRESSES", 1.0, color="RED", style="ROMANTIC"),
    ]
    ids = await _catalog(sm, spec)
    anchor, twin = ids[0], ids[-1]
    uid = await _viewer(sm, "+79990007010")
    page1 = _ids(await _get(api, uid))
    assert page1[0] == anchor
    await _swipe(api, uid, anchor, like=True)
    await _swipe(api, uid, page1[1], like=False)
    if via_keep:
        page = _ids(await _get(api, uid, _keep_qs(page1[-1], page1[2:4])))
    else:
        for iid in page1[2:]:
            await _swipe(api, uid, iid, like=False)
        page = _ids(await _get(api, uid, f"&cursor={page1[-1]}"))
    if not similar_on:
        assert page[0] != twin
        return
    assert page[0] == twin, page
    policy = f"darom-v2-{decision_on.feed_policy_rev}"
    metas = [await feed_log.lookup(r, user_id=uid, stream="darom", item_id=i) for i in page]
    tags = [m.policy_version if m else None for m in metas]
    assert tags[0] == f"{policy}+sim"
    assert tags.count(f"{policy}+sim") == decision_on.feed_similar_n  # один лайк — две похожих
    assert tags.count(policy) == len(page) - decision_on.feed_similar_n


# ── Нагрузка (вручную) ───────────────────────────────────────────────────────────────────────


@pytest.mark.skipif(not os.environ.get("FEED_BENCH"), reason="нагрузочный, запускается вручную")
async def test_load_decision_cursor_p95_increment(
    api: httpx.AsyncClient,
    sm: SM,
    r: Redis,
    engine_on: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """20 одновременных юзеров в одной локации (300 вещей с атрибутами), свайп раз в 0,2–0,6 с.
    v1: догрузка по курсору каждые 7 карточек. Волна E (v2 + пересортировка + атрибуты + «Похожие»
    + курсор решения): замена буфера каждые два свайпа и догрузка, когда буфер кончается.
    Прибавка p95 запроса ленты по курсору против v1 — ≤ 10 мс (гейт задержки волны)."""
    monkeypatch.setattr(engine_on, "feed_deck_enabled", True)
    colors = ["RED", "WHITE", "BLACK", "BLUE", "GREEN", "BEIGE"]
    styles = ["CASUAL", "ROMANTIC", "CLASSIC", "SPORT"]
    atoms = [(f"ATOM_{k}", f"G{k % 5}") for k in range(25)]
    await _catalog(
        sm,
        [
            Spec(*atoms[k % 25], 300.0 - k, color=colors[k % 6], style=styles[k % 4])
            for k in range(300)
        ],
    )
    rng = random.Random(5)

    async def v1_run(uid: int, lat: list[float]) -> None:
        await asyncio.sleep(rng.uniform(0, 0.3))
        items = _ids(await _get(api, uid))
        for _ in range(4):
            for iid in items[-10:]:
                await asyncio.sleep(rng.uniform(0.2, 0.6))
                await _swipe(api, uid, iid, like=rng.random() < 0.4)
            t0 = time.perf_counter()
            items = _ids(await _get(api, uid, f"&cursor={items[-1]}"))
            lat.append((time.perf_counter() - t0) * 1000.0)

    async def e_run(uid: int, lat: list[float]) -> None:
        await asyncio.sleep(rng.uniform(0, 0.3))
        cl = _Client(items=_ids(await _get(api, uid)))
        since = 0
        for _ in range(40):
            if cl.idx >= len(cl.items) - 3:
                t0 = time.perf_counter()
                page = _ids(await _get(api, uid, f"&cursor={cl.items[-1]}"))
                lat.append((time.perf_counter() - t0) * 1000.0)
                if not page:
                    break
                cl.append(page)
            await asyncio.sleep(rng.uniform(0.2, 0.6))
            await _swipe(api, uid, cl.items[cl.idx], like=rng.random() < 0.4)
            cl.idx += 1
            since += 1
            if since >= 2 and len(cl.items) - cl.idx > 2:
                since = 0
                keep = cl.items[cl.idx : cl.idx + 2]
                t0 = time.perf_counter()
                resp = await _get(api, uid, _keep_qs(cl.items[-1], keep))
                lat.append((time.perf_counter() - t0) * 1000.0)
                if resp.headers.get("x-feed-replace") == "1":
                    cl.apply_replace(keep, _ids(resp))
                else:
                    cl.append(_ids(resp))

    res: dict[str, float] = {}
    for mode, base in (("v1", 17000), ("E", 18000)):
        on = mode == "E"
        monkeypatch.setattr(engine_on, "feed_profile_v2", "on" if on else "off")
        monkeypatch.setattr(engine_on, "feed_rerank_on_page", on)
        monkeypatch.setattr(engine_on, "feed_decision_cursor", on)
        monkeypatch.setattr(engine_on, "feed_attr_features", on)
        monkeypatch.setattr(engine_on, "feed_similar", on)
        uids = [await _viewer(sm, f"+7999{base + k:07d}") for k in range(20)]
        lat: list[float] = []
        run = e_run if on else v1_run
        await asyncio.gather(*(run(u, lat) for u in uids))
        res[mode] = statistics.quantiles(lat, n=20)[18]
        print(f"{mode}: n={len(lat)} p50={statistics.median(lat):.1f} p95={res[mode]:.1f} ms")  # noqa: T201
    assert res["E"] - res["v1"] <= 10.0, res
