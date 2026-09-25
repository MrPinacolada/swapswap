"""Колода Даром учится на каждом курсоре (план ленты 25.09, Ф2; волна C, пакет C2).

Что проверяется на ЭФФЕКТ:
- pure: пересортировка хвоста не теряет и не дублирует карточки, ε стоят на своих абсолютных
  позициях (property на 1000 сессий), квоты окна держатся, холодный старт даёт ≥ 8 атомиков,
  Kendall τ считается верно, микробенчмарк rerank ≤ 5 мс на хвосте 300;
- API: страница режется до 10; по умолчанию (Даром живой) ничего не пересортировывается;
  холдаут получает v1; shadow только пишет лог; занятый лок → страница без пересортировки;
  пересборка между чтением и записью (CAS) не затирается; линии колоды раздельные; срез по
  профилю при пуле больше кэпа; удаление аккаунта сносит ключи колоды.

Нагрузочный тест (20 одновременных юзеров в одной локации, прибавка p95 страницы ≤ 10 мс)
запускается вручную: `FEED_BENCH=1 uv run pytest tests/test_feed_deck_c2.py -k load`.
"""

# ruff: noqa: F401, F811, S311 — фикстуры `engine_on` / `r` живут в tests.feed_profile_helpers;
# случайность здесь — генератор сценариев, не криптография

from __future__ import annotations

import asyncio
import logging
import os
import random
import statistics
import time
from datetime import timedelta

import httpx
import pytest
from redis.asyncio import Redis
from sqlalchemy import select

from app.core.config import Settings, get_settings
from app.core.security import create_access_token
from app.models.category import Category
from app.models.enums import InteractionOutcome, ItemCondition, ItemStatus, TasteLane
from app.models.item import Item
from app.models.item_interaction import ItemInteraction
from app.models.user import User
from app.services import feed_deck, feed_log
from app.services.feed_deck import DeckCandidate, Quotas
from app.services.feed_profile import LiveProfile
from tests.feed_profile_helpers import SM, darom, engine_on, now, r, seed_categories

# ── Pure: пересортировка хвоста ──────────────────────────────────────────────────────────────


def _cands(rng: random.Random, n: int, n_atoms: int, *, colors: int = 0) -> list[DeckCandidate]:
    return [
        DeckCandidate(
            id=i + 1,
            feed_score=rng.uniform(0, 100),
            group_key=f"G{rng.randrange(3)}",
            atom=f"A{rng.randrange(n_atoms)}",
            color=f"C{rng.randrange(colors)}" if colors else None,
        )
        for i in range(n)
    ]


def test_rerank_property_1000_sessions() -> None:
    """1000 сессий по несколько страниц: на каждой границе хвост пересортировывается по новым
    (случайным) скорам. Колода не меняет длину, id не теряются и не дублируются, ε-вещи стоят на
    своих абсолютных позициях всю сессию, показанная зона не трогается."""
    rng = random.Random(20260925)
    s = get_settings()
    for _session in range(1000):
        n = rng.randrange(0, 90)
        deck = _cands(rng, n, rng.randrange(1, 12), colors=rng.choice([0, 3, 8]))
        by_id = {c.id: c for c in deck}
        explore = {c.id for c in deck if rng.random() < 0.15}
        eps_pos = {i: c.id for i, c in enumerate(deck) if c.id in explore}
        ids = [c.id for c in deck]
        q = Quotas(
            window=rng.choice([0, 10, 40, 200]),
            block=rng.choice([2, 5, 10]),
            atom_cap=rng.randrange(1, 4),
            color_cap=rng.randrange(1, 5),
            distinct=rng.choice([0, 8]),
            distinct_len=rng.choice([0, 10]),
        )
        start = 0
        while start < len(ids):
            scores = {i: rng.uniform(-40, 140) for i in ids}
            tail = [by_id[i] for i in ids[start:]]
            context = [by_id[i] for i in ids[max(0, start - 9) : start]]
            new_tail = feed_deck.rerank_tail(
                tail, explore_ids=explore, start=start, context=context, scores=scores, q=q
            )
            new_ids = ids[:start] + [c.id for c in new_tail]
            assert len(new_ids) == len(ids)
            assert sorted(new_ids) == sorted(ids)
            assert new_ids[:start] == ids[:start]
            for pos, iid in eps_pos.items():
                assert new_ids[pos] == iid
            ids = new_ids
            start += rng.choice([1, 5, 10])
    assert s.feed_quota_atom == 3 and s.feed_quota_color == 4  # дефолты плана


def test_quota_window_caps_one_atom_in_rich_catalog() -> None:
    """Профиль тянет один атомик наверх, но в окне 40 в любых 10 подряд его не больше 3 (≤ 4 по
    цвету); за окном — чистая сортировка по скору."""
    rng = random.Random(7)
    s = get_settings()
    tail = _cands(rng, 120, 10, colors=6)
    scores = {c.id: (200.0 if c.atom == "A0" else 0.0) + c.feed_score for c in tail}
    q = feed_deck.quotas_for(s, cold=False)
    out = feed_deck.rerank_tail(tail, explore_ids=set(), start=0, context=(), scores=scores, q=q)
    win = out[: q.window]
    for k in range(len(win) - q.block + 1):
        block = win[k : k + q.block]
        assert sum(c.atom == "A0" for c in block) <= q.atom_cap
        for color in {c.color for c in block}:
            assert sum(c.color == color for c in block) <= q.color_cap
    beyond = [scores[c.id] for c in out[q.window :]]
    assert beyond == sorted(beyond, reverse=True)
    # Любимый атомик остаётся первым: квота разбавляет, но не топит.
    assert out[0].atom == "A0"


def test_quota_respects_previous_page_as_context() -> None:
    """Квота считается через границу страницы: три юбки в конце отданной страницы → первая ячейка
    хвоста не юбка, хоть у юбок скор выше."""
    ctx = [DeckCandidate(id=100 + k, feed_score=0, group_key="B", atom="SKIRT") for k in range(3)]
    tail = [
        DeckCandidate(id=1, feed_score=90, group_key="B", atom="SKIRT"),
        DeckCandidate(id=2, feed_score=10, group_key="T", atom="TEE"),
    ]
    out = feed_deck.rerank_tail(
        tail,
        explore_ids=set(),
        start=3,
        context=ctx,
        scores={1: 90.0, 2: 10.0},
        q=feed_deck.quotas_for(get_settings(), cold=False),
    )
    assert [c.id for c in out] == [2, 1]


def test_cold_start_first_page_reaches_eight_atoms() -> None:
    """Холодный старт (MMR среди топа): при восьми и больше атомиках в топе первая страница из 10
    — не меньше 8 разных, хотя по скору верх занят одним атомиком."""
    s = get_settings()
    cands = [
        DeckCandidate(id=k, feed_score=500 - k, group_key="D", atom="DRESS") for k in range(20)
    ]
    cands += [
        DeckCandidate(id=100 + k, feed_score=50 - k, group_key="T", atom=f"T{k}") for k in range(9)
    ]
    deck = feed_deck.build_deck(
        s,
        cands,
        scores={c.id: c.feed_score for c in cands},
        quotas=feed_deck.quotas_for(s, cold=True),
    )
    atom = {c.id: c.atom for c in cands}
    first = deck.ids[: feed_deck.page_size(s)]
    assert len({atom[i] for i in first}) >= 8
    assert first[0] == 0  # лучшая вещь остаётся первой
    assert sorted(deck.ids) == sorted(c.id for c in cands)


def test_cold_page_in_two_atom_pool_is_balanced_despite_thompson() -> None:
    """Бедный пул (два атомика, intrinsic через один): Thompson даёт атомику до ±5, но MMR первой
    страницы новичка держит её ровной 5/5 — иначе следующей странице нечему учиться."""
    s = get_settings()
    rng = random.Random(1)
    for _ in range(200):
        cands = [
            DeckCandidate(
                id=k,
                feed_score=100.0 - k,
                group_key="G",
                atom="DRESS" if k % 2 == 0 else "TEE",
            )
            for k in range(60)
        ]
        luck = {"DRESS": rng.uniform(-5, 5), "TEE": rng.uniform(-5, 5)}
        deck = feed_deck.build_deck(
            s,
            cands,
            scores={c.id: c.feed_score + luck[c.atom or ""] for c in cands},
            quotas=feed_deck.quotas_for(s, cold=True),
        )
        assert sum(i % 2 == 0 for i in deck.ids[:10]) == 5


def test_warm_build_keeps_score_order_but_quotas_hold() -> None:
    """Тёплый профиль: без холодного старта верх — по скору, с квотой ≤ 3 на атомик в окне."""
    s = get_settings()
    cands = [
        DeckCandidate(id=k, feed_score=500 - k, group_key="D", atom="DRESS") for k in range(20)
    ]
    cands += [
        DeckCandidate(id=100 + k, feed_score=50 - k, group_key="T", atom=f"T{k % 4}")
        for k in range(20)
    ]
    deck = feed_deck.build_deck(
        s,
        cands,
        scores={c.id: c.feed_score for c in cands},
        quotas=feed_deck.quotas_for(s, cold=False),
    )
    first = deck.ids[:10]
    assert first[:3] == [0, 1, 2]
    assert sum(i < 100 for i in first) <= 3


def test_kendall_tau_matches_bruteforce() -> None:
    rng = random.Random(3)
    for n in (0, 1, 2, 5, 37):
        before = list(range(n))
        after = before[:]
        rng.shuffle(after)
        pos = {x: i for i, x in enumerate(after)}
        conc = disc = 0
        for i in range(n):
            for j in range(i + 1, n):
                if pos[before[i]] < pos[before[j]]:
                    conc += 1
                else:
                    disc += 1
        expect = (conc - disc) / (n * (n - 1) / 2) if n >= 2 else 1.0
        assert abs(feed_deck.kendall_tau(before, after) - expect) < 1e-9
    assert feed_deck.kendall_tau([1, 2, 3], [1, 2, 3]) == 1.0
    assert feed_deck.kendall_tau([1, 2, 3], [3, 2, 1]) == -1.0


def test_rerank_microbenchmark_under_5ms() -> None:
    """Микробенчмарк плана: персональная часть + сортировка + квоты на хвосте 300 ≤ 5 мс
    (медиана 30 прогонов)."""
    rng = random.Random(11)
    s = get_settings()
    tail = _cands(rng, 300, 40)
    atoms = {c.atom for c in tail if c.atom}
    prof = LiveProfile(
        user_id=1,
        lane=TasteLane.ADULT,
        enabled=True,
        weights={"group": 8.0, "atom": 20.0},
        trust=0.8,
        terms={("atom", a): rng.uniform(-1.5, 1.5) for a in atoms}
        | {("group", f"G{k}"): rng.uniform(-1, 1) for k in range(3)},
        r_u={"darom": 0.2},
    )
    explore = {c.id for c in tail if rng.random() < 0.15}
    q = feed_deck.quotas_for(s, cold=False)
    ctx = tail[:9]
    runs = []
    for k in range(30):
        t0 = time.perf_counter()
        scores = feed_deck._v2_scores(prof, tail, seed=k)
        feed_deck.rerank_tail(tail, explore_ids=explore, start=9, context=ctx, scores=scores, q=q)
        runs.append((time.perf_counter() - t0) * 1000.0)
    assert statistics.median(runs) <= 5.0, runs


# ── API ──────────────────────────────────────────────────────────────────────────────────────


def _auth(uid: int) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_access_token(uid)}"}


async def _catalog(sm: SM, spec: list[tuple[str, str, float]]) -> list[int]:
    """(атомик, группа, intrinsic) → id вещей в «Москве». Категории создаются по атомику."""
    async with sm() as s, s.begin():
        owner = User(phone="+79990005000", district="Москва", city="Москва")
        s.add(owner)
        await s.flush()
        cats = {
            c.key: c.id for c in (await s.execute(select(Category))).scalars() if c.key is not None
        }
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
        u = User(phone=phone, district="Москва", city="Москва", name="Аня")
        s.add(u)
        await s.flush()
        return u.id


async def _page(api: httpx.AsyncClient, uid: int, qs: str = "") -> list[int]:
    resp = await api.get(f"/items/feed?limit=10{qs}", headers=_auth(uid))
    assert resp.status_code == 200, resp.text
    return [it["id"] for it in resp.json()]


async def _deck(r: Redis, uid: int, lane: str = feed_deck.LANE_DAROM) -> list[int]:
    return [int(x) for x in await r.lrange(feed_deck.deck_key(uid, lane), 0, -1)]  # type: ignore[misc]


def _mixed(n: int = 60) -> list[tuple[str, str, float]]:
    return [
        ("DRESSES_DRESSES", "DRESSES", 100.0 - k)
        if k % 2 == 0
        else ("TOPS_TSHIRTS", "TOPS", 100.0 - k)
        for k in range(n)
    ]


async def _swipe_page(api: httpx.AsyncClient, uid: int, page: list[int], left: set[int]) -> None:
    for iid in page:
        path = "/swipes/left" if iid in left else "/swipes/right"
        resp = await api.post(path, headers=_auth(uid), json={"item_id": iid, "dwell_ms": 300})
        assert resp.status_code == 204


@pytest.fixture
def deck_v2(monkeypatch: pytest.MonkeyPatch, engine_on: Settings) -> Settings:
    monkeypatch.setattr(engine_on, "feed_deck_enabled", True)
    monkeypatch.setattr(engine_on, "feed_rerank_on_page", True)
    monkeypatch.setattr(engine_on, "feed_explore_epsilon", 0.0)
    return engine_on


def _rerank_lines(caplog: pytest.LogCaptureFixture) -> list[str]:
    return [r.getMessage() for r in caplog.records if "feed-deck rerank:" in r.getMessage()]


async def test_page_is_cut_to_ten(
    api: httpx.AsyncClient, sm: SM, r: Redis, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Сервер режет страницу до `feed_live_page_size` (10) и в колоде, и в legacy; меньший
    `limit` клиента уважается; 0 — без обрезки."""
    s = get_settings()
    assert s.feed_live_page_size == 10
    await _catalog(sm, _mixed(30))
    uid = await _viewer(sm, "+79990005001")
    h = _auth(uid)
    for deck_mode in (False, True):
        monkeypatch.setattr(s, "feed_deck_enabled", deck_mode)
        assert len((await api.get("/items/feed?limit=20", headers=h)).json()) == 10
        assert len((await api.get("/items/feed", headers=h)).json()) == 10
        assert len((await api.get("/items/feed?limit=5", headers=h)).json()) == 5
    monkeypatch.setattr(s, "feed_live_page_size", 0)
    assert len((await api.get("/items/feed?limit=20", headers=h)).json()) == 20


async def test_defaults_keep_live_darom_on_v1(
    api: httpx.AsyncClient,
    sm: SM,
    r: Redis,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Даром живой: по умолчанию (FEED_PROFILE_V2=off, FEED_RERANK_ON_PAGE=off) колода не
    пересортировывается и отдаёт по v1, даже со включённым сбором сигналов."""
    s = get_settings()
    assert s.feed_profile_v2 == "off" and s.feed_rerank_on_page is False
    monkeypatch.setattr(s, "feed_deck_enabled", True)
    monkeypatch.setattr(s, "feed_signals_enabled", True)
    monkeypatch.setattr(s, "feed_explore_epsilon", 0.0)
    ids = await _catalog(sm, _mixed())
    dresses = set(ids[::2])
    uid = await _viewer(sm, "+79990005002")
    page1 = await _page(api, uid)
    deck_before = await _deck(r, uid)
    await _swipe_page(api, uid, page1, dresses)
    with caplog.at_level(logging.INFO):
        page2 = await _page(api, uid, f"&cursor={page1[-1]}")
    assert not _rerank_lines(caplog)
    assert await _deck(r, uid) == deck_before
    assert page2 == [i for i in deck_before[10:] if i not in page1][:10]
    async with sm() as db:
        rows = (await db.execute(select(ItemInteraction))).scalars().all()
    assert rows and all(row.policy_version == f"darom-v1-{s.feed_policy_rev}" for row in rows)


async def test_rerank_learns_from_previous_page(
    api: httpx.AsyncClient,
    sm: SM,
    r: Redis,
    deck_v2: Settings,
    caplog: pytest.LogCaptureFixture,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Страница N+1 видит решения страницы N: скипы платьев и лайки футболок на странице 1 →
    платьев на странице 2 меньше; лог rerank несёт kendall_tau, top10_changed, staleness."""
    monkeypatch.setattr(deck_v2, "feed_rerank_tau_every", 1)
    ids = await _catalog(sm, _mixed())
    dresses = set(ids[::2])
    uid = await _viewer(sm, "+79990005003")
    page1 = await _page(api, uid)
    await _swipe_page(api, uid, page1, dresses)
    with caplog.at_level(logging.INFO):
        page2 = await _page(api, uid, f"&cursor={page1[-1]}")
    share1 = sum(i in dresses for i in page1) / len(page1)
    share2 = sum(i in dresses for i in page2) / len(page2)
    assert share2 < share1
    lines = _rerank_lines(caplog)
    assert len(lines) == 1
    line = lines[0]
    assert f"user={uid} lane=darom mode=on" in line
    assert "staleness=10" in line  # десять решений с прошлого ранжирования
    tau = float(line.split("kendall_tau=")[1].split()[0])
    assert -1.0 <= tau < 1.0  # порядок реально сдвинулся
    async with sm() as db:
        rows = (await db.execute(select(ItemInteraction))).scalars().all()
    assert all(row.policy_version == f"darom-v2-{deck_v2.feed_policy_rev}" for row in rows)
    assert all(row.cold_start_variant == "cold" for row in rows)


async def test_holdout_gets_v1_without_rerank(
    api: httpx.AsyncClient,
    sm: SM,
    r: Redis,
    deck_v2: Settings,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Холдаут (v1) при включённом движке: колода по v1, хвост не пересортировывается, лог —
    `darom-v1`, плечо `v1`."""
    monkeypatch.setattr(deck_v2, "feed_holdout_pct", 50)
    ids = await _catalog(sm, _mixed())
    dresses = set(ids[::2])
    uid = await _viewer(sm, "+79990005004")
    while feed_log.holdout_bucket(uid) >= 50:
        uid = await _viewer(sm, f"+7999000{uid + 6000:04d}")
    # Страница режется до 10 независимо от плеча (BA-гейт): холдаут просит 20 — получает 10.
    resp = await api.get("/items/feed?limit=20", headers=_auth(uid))
    page1 = [it["id"] for it in resp.json()]
    assert len(page1) == 10
    deck_before = await _deck(r, uid)
    await _swipe_page(api, uid, page1, dresses)
    with caplog.at_level(logging.INFO):
        await _page(api, uid, f"&cursor={page1[-1]}")
    assert not _rerank_lines(caplog)
    assert await _deck(r, uid) == deck_before
    # v1 = чистая сортировка по intrinsic (аффинности у новичка нет) — без квот холодного старта.
    assert page1 == ids[:10]
    async with sm() as db:
        rows = (await db.execute(select(ItemInteraction))).scalars().all()
    assert rows and all(row.variant == "v1" for row in rows)
    assert all(row.policy_version == f"darom-v1-{deck_v2.feed_policy_rev}" for row in rows)


async def test_shadow_logs_rerank_but_keeps_order(
    api: httpx.AsyncClient,
    sm: SM,
    r: Redis,
    deck_v2: Settings,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    monkeypatch.setattr(deck_v2, "feed_profile_v2", "shadow")
    ids = await _catalog(sm, _mixed())
    uid = await _viewer(sm, "+79990005005")
    page1 = await _page(api, uid)
    deck_before = await _deck(r, uid)
    await _swipe_page(api, uid, page1, set(ids[::2]))
    with caplog.at_level(logging.INFO):
        await _page(api, uid, f"&cursor={page1[-1]}")
    lines = _rerank_lines(caplog)
    assert len(lines) == 1 and "mode=shadow" in lines[0]
    assert await _deck(r, uid) == deck_before


async def test_busy_lock_serves_page_without_rerank(
    api: httpx.AsyncClient,
    sm: SM,
    r: Redis,
    deck_v2: Settings,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Лок занят (второе устройство) дольше 100 мс → страница уходит без пересортировки, в лог
    — `deck_merge_lock_wait`; чужой лок мы не снимаем."""
    ids = await _catalog(sm, _mixed())
    uid = await _viewer(sm, "+79990005006")
    page1 = await _page(api, uid)
    deck_before = await _deck(r, uid)
    await _swipe_page(api, uid, page1, set(ids[::2]))
    await r.set(feed_deck.deck_merge_lock_key(uid), "other", ex=30)
    t0 = time.perf_counter()
    with caplog.at_level(logging.INFO):
        page2 = await _page(api, uid, f"&cursor={page1[-1]}")
    assert (time.perf_counter() - t0) >= deck_v2.feed_deck_lock_wait_ms / 1000.0
    assert len(page2) == 10
    assert not _rerank_lines(caplog)
    assert any("deck_merge_lock_wait" in rec.getMessage() for rec in caplog.records)
    assert await _deck(r, uid) == deck_before
    assert await r.get(feed_deck.deck_merge_lock_key(uid)) == "other"


async def test_cas_does_not_overwrite_a_rebuilt_deck(
    api: httpx.AsyncClient,
    sm: SM,
    r: Redis,
    deck_v2: Settings,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Пересборка (RENAME-swap второго устройства) между чтением колоды и записью хвоста: CAS по
    built_at не проходит, в Valkey остаётся пересобранная колода, страница идёт по ней."""
    ids = await _catalog(sm, _mixed())
    uid = await _viewer(sm, "+79990005007")
    page1 = await _page(api, uid)
    await _swipe_page(api, uid, page1, set(ids[::2]))
    rebuilt = list(reversed(await _deck(r, uid)))
    real = feed_deck._deck_cands

    async def racing(session, want):  # type: ignore[no-untyped-def]
        pipe = r.pipeline(transaction=True)
        pipe.delete(feed_deck.deck_key(uid))
        pipe.rpush(feed_deck.deck_key(uid), *[str(i) for i in rebuilt])
        pipe.set(feed_deck.deck_built_at_key(uid), "1.000")
        await pipe.execute()
        return await real(session, want)

    monkeypatch.setattr(feed_deck, "_deck_cands", racing)
    with caplog.at_level(logging.INFO):
        page2 = await _page(api, uid, f"&cursor={page1[-1]}")
    assert await _deck(r, uid) == rebuilt
    assert any("cas=conflict" in rec.getMessage() for rec in caplog.records)
    pos = rebuilt.index(page1[-1])
    expect = [i for i in rebuilt[pos + 1 :] if i not in set(page1)][:10]
    assert page2 == expect


async def test_cas_rejects_write_when_deck_length_changed(
    api: httpx.AsyncClient,
    sm: SM,
    r: Redis,
    deck_v2: Settings,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """LREM отданного (ступень 4 второго устройства) идёт мимо лока: колода короче, чем была при
    чтении, — CAS по длине не проходит, вынутая карточка не воскресает в хвосте."""
    ids = await _catalog(sm, _mixed())
    uid = await _viewer(sm, "+79990005013")
    page1 = await _page(api, uid)
    await _swipe_page(api, uid, page1, set(ids[::2]))
    victim = (await _deck(r, uid))[-1]
    real = feed_deck._deck_cands

    async def racing(session, want):  # type: ignore[no-untyped-def]
        await r.lrem(feed_deck.deck_key(uid), 0, str(victim))  # type: ignore[misc]
        return await real(session, want)

    monkeypatch.setattr(feed_deck, "_deck_cands", racing)
    with caplog.at_level(logging.INFO):
        page2 = await _page(api, uid, f"&cursor={page1[-1]}")
    assert any("cas=conflict" in rec.getMessage() for rec in caplog.records)
    deck = await _deck(r, uid)
    assert victim not in deck and len(deck) == len(ids) - 1
    assert len(page2) == 10 and not set(page2) & set(page1)


async def test_profile_failure_serves_v1_and_logs_v1(
    api: httpx.AsyncClient,
    sm: SM,
    r: Redis,
    deck_v2: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Сбой движка профиля не роняет ленту: страница по v1 без пересортировки, а строки решений
    честно помечены v1 — не формулой, которая страницу не собирала."""
    ids = await _catalog(sm, _mixed())
    uid = await _viewer(sm, "+79990005014")

    async def broken(*_a: object, **_k: object) -> LiveProfile:
        raise RuntimeError("engine bug")

    monkeypatch.setattr(feed_deck.feed_profile, "live_profile", broken)
    page1 = await _page(api, uid)
    assert page1 == ids[:10]  # v1: чистая сортировка по intrinsic, без MMR холодного старта
    await _swipe_page(api, uid, page1, set())
    async with sm() as db:
        rows = (await db.execute(select(ItemInteraction))).scalars().all()
    assert rows and all(row.policy_version == f"darom-v1-{deck_v2.feed_policy_rev}" for row in rows)


async def test_v1_page_without_fresh_items_advances_mark_only(
    api: httpx.AsyncClient, sm: SM, r: Redis, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Боевой путь по умолчанию: вливать нечего, пересортировки нет — колода не трогается, а
    метка окна вливания сдвигается (окно не растёт)."""
    s = get_settings()
    monkeypatch.setattr(s, "feed_deck_enabled", True)
    monkeypatch.setattr(s, "feed_explore_epsilon", 0.0)
    await _catalog(sm, _mixed(30))
    uid = await _viewer(sm, "+79990005015")
    page1 = await _page(api, uid)
    deck_before = await _deck(r, uid)
    mark_before = float(await r.get(feed_deck.deck_built_at_key(uid)) or 0)
    await asyncio.sleep(0.01)
    page2 = await _page(api, uid, f"&cursor={page1[-1]}")
    assert page2 == deck_before[10:20]
    assert await _deck(r, uid) == deck_before
    assert float(await r.get(feed_deck.deck_built_at_key(uid)) or 0) > mark_before


async def test_lanes_have_separate_decks_and_kids_likes_leave_adult_order(
    api: httpx.AsyncClient,
    sm: SM,
    r: Redis,
    deck_v2: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """(4) на уровне колоды: взрослая и детская колоды — разные ключи; лайки в детской колоде
    (линия KIDS_DAROM) не меняют пересортировку взрослой. Сравниваются две юзерки с одинаковой
    взрослой историей; Thompson выключен, чтобы порядок был детерминированным."""
    monkeypatch.setattr(deck_v2, "profile_thompson_cap", 0.0)
    spec = _mixed()
    spec += [("KIDS_CLOTHES", "KIDS", 50.0 - k) for k in range(12)]
    ids = await _catalog(sm, spec)
    adult = ids[:60]
    kids = ids[60:]
    dresses = set(adult[::2])
    pages = {}
    for phone, likes_kids in (("+79990005008", False), ("+79990005009", True)):
        uid = await _viewer(sm, phone)
        if likes_kids:
            kpage = await _page(api, uid, "&groups=KIDS")
            assert set(kpage) <= set(kids)
            await _swipe_page(api, uid, kpage, set())
            async with sm() as db:
                marks = (await db.execute(select(ItemInteraction.deck_position))).scalars().all()
            assert marks and all(m is not None for m in marks)  # позиция из детской колоды
        page1 = await _page(api, uid)
        await _swipe_page(api, uid, page1, dresses)
        pages[likes_kids] = (page1, await _page(api, uid, f"&cursor={page1[-1]}"))
        assert await r.exists(feed_deck.deck_key(uid, feed_deck.LANE_DAROM))
        assert bool(await r.exists(feed_deck.deck_key(uid, feed_deck.LANE_KIDS))) is likes_kids
    assert pages[True] == pages[False]


async def test_profile_slice_adds_liked_atom_beyond_cap(
    api: httpx.AsyncClient,
    sm: SM,
    r: Redis,
    deck_v2: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Пул больше кэпа: кэп по intrinsic отрезал бы платья, которые она любит; срез по профилю
    их добавляет. У v1 (движок выключен) их в колоде нет."""
    monkeypatch.setattr(deck_v2, "feed_deck_candidate_cap", 5)
    await seed_categories(sm)
    spec = [("TOPS_TSHIRTS", "TOPS", 100.0 - k) for k in range(8)]
    spec += [("DRESSES_DRESSES", "DRESSES", 10.0 - k) for k in range(3)]
    ids = await _catalog(sm, spec)
    dresses = set(ids[8:])
    for phone, mode in (("+79990005010", "on"), ("+79990005011", "off")):
        monkeypatch.setattr(deck_v2, "feed_profile_v2", mode)
        uid = await _viewer(sm, phone)
        t = now() - timedelta(days=2)
        await darom(sm, uid, "DRESSES_DRESSES", InteractionOutcome.FAVORITE, at=t, n=8)
        await darom(sm, uid, "TOPS_TSHIRTS", InteractionOutcome.SKIP, at=t, n=12)
        await _page(api, uid)
        deck = set(await _deck(r, uid))
        if mode == "on":
            assert dresses <= deck
        else:
            assert not (dresses & deck) and len(deck) == 5


async def test_account_delete_forgets_deck_keys(
    api: httpx.AsyncClient, sm: SM, r: Redis, deck_v2: Settings
) -> None:
    await _catalog(sm, _mixed(20))
    uid = await _viewer(sm, "+79990005012")
    await _page(api, uid)
    await _page(api, uid, "&groups=KIDS")
    assert await r.exists(feed_deck.deck_key(uid), feed_deck.served_key(uid, "darom"))
    await feed_deck.forget(r, uid)
    assert not await r.keys(f"feed:deck:*{uid}*")
    assert not await r.exists(feed_deck.served_key(uid, "darom"))


# ── Нагрузка (вручную) ───────────────────────────────────────────────────────────────────────


@pytest.mark.skipif(not os.environ.get("FEED_BENCH"), reason="нагрузочный, запускается вручную")
async def test_load_20_users_same_location_p95_increment(
    api: httpx.AsyncClient,
    sm: SM,
    r: Redis,
    engine_on: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """20 одновременных юзеров в одной локации (общий каталог 300 вещей), у каждой 4 страницы со
    свайпами. Юзерки листают в темпе человека: свайп раз в 0,2–0,6 с (быстрая юзерка), так
    что сессии перекрываются, но процесс не превращается в очередь из 20 запросов в одну
    миллисекунду (в тестовом харнессе клиент, свайпы и сервер делят ОДИН event loop — без пауз
    мерилась бы суммарная загрузка CPU, а не задержка страницы). Прибавка p95 страницы по
    курсору (живой профиль + вливание + пересортировка + CAS) против v1 — ≤ 10 мс."""
    monkeypatch.setattr(engine_on, "feed_deck_enabled", True)
    atoms = [f"ATOM_{k}" for k in range(25)]
    await _catalog(sm, [(atoms[k % 25], f"G{k % 5}", 300.0 - k) for k in range(300)])
    rng = random.Random(5)

    async def session_run(uid: int, lat: list[float]) -> None:
        await asyncio.sleep(rng.uniform(0, 0.3))
        page = await _page(api, uid)
        for _ in range(4):
            for iid in page:
                await asyncio.sleep(rng.uniform(0.2, 0.6))
                await _swipe_page(api, uid, [iid], set(page[::2]))
            t0 = time.perf_counter()
            page = await _page(api, uid, f"&cursor={page[-1]}")
            lat.append((time.perf_counter() - t0) * 1000.0)

    res: dict[bool, float] = {}
    for rerank, base in ((False, 7000), (True, 8000)):
        monkeypatch.setattr(engine_on, "feed_rerank_on_page", rerank)
        monkeypatch.setattr(engine_on, "feed_profile_v2", "on" if rerank else "off")
        uids = [await _viewer(sm, f"+7999{base + k:07d}") for k in range(20)]
        lat: list[float] = []
        await asyncio.gather(*(session_run(u, lat) for u in uids))
        res[rerank] = statistics.quantiles(lat, n=20)[18]
    print(f"p95 v1={res[False]:.1f} ms, v2+rerank={res[True]:.1f} ms")  # noqa: T201
    assert res[True] - res[False] <= 10.0, res
