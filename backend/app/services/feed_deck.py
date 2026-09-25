"""feed_deck — персональная колода ленты (docs/architecture/feed-deck-spec.md).

Read-path-пивот «не скрывать — сортировать» (feed-signals.md §12.6): колода = снапшот
отсортированного под юзера списка id на сессию (Valkey LIST, sliding TTL), пагинация — по
снапшоту через LPOS по прежнему id-курсору (контракт клиента не меняется, §6).

Слои файла:
- pure-часть (`deck_score_v1`, `build_deck`, `explore_pin_positions`, `arrange`, `rerank_tail`) —
  детерминированная сборка и пересортировка колоды из уже добытых кандидатов; ни БД, ни Valkey;
- оркестрация (`build_snapshot`, `serve_page`, `refresh_tail`) — кандидат-запросы, снапшот с
  RENAME-swap, вливание новых вещей и пересортировка хвоста одной Lua-CAS-записью, лесенка
  деградации §6; Valkey-шаги best-effort: недоступный Valkey → `None` → роутер честно падает на
  legacy-ветку (§6 п.5), не 500;
- аффинность Слоя 4 — формула v1, контроль холдаута (удаляется после закрытия эксперимента).

Волна C, пакет C2 (план ленты 25.09, Ф2 «Даром учится на каждом курсоре»): колода по линии
(`darom` / `kids`), формула v2 = intrinsic + персональная часть живого профиля
(`services/feed_profile`), на КАЖДОМ запросе по курсору непоказанный хвост пересортировывается по
профилю на этот момент — страница N+1 видит решения страницы N. Холдаут получает v1.

Инвариант спеки: intrinsic `Item.feed_score` здесь ТОЛЬКО читается (писатель — 5-мин крон);
снапшот хранит голые id без скоров (poison-field-дисциплина, §5), скор наружу не отдаётся.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import math
import secrets
import time
from collections import Counter, OrderedDict, deque
from collections.abc import Mapping, Sequence
from collections.abc import Set as AbstractSet
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from functools import cached_property
from typing import Any

from redis.asyncio import Redis
from sqlalchemy import ColumnElement, case, func, or_, select, union_all
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.models.category import Category
from app.models.deal import Deal
from app.models.enums import DealCancelReason, DealStatus, ItemCondition, TasteLane
from app.models.favorite import Favorite
from app.models.item import Item
from app.services import feed_log, feed_profile
from app.services.feed_profile import CandidateFeatures, LiveProfile

_log = logging.getLogger(__name__)

_KIDS_GROUP = "KIDS"

# Строка ленты — та же форма кортежа, что у legacy-веток api/items.py: роутер после любой ветки
# работает с одним и тем же материалом.
FeedRow = tuple[Item, str, str | None]

#: Линии колоды Даром. Детский режим — своя линия (план §Kids п.2): своя колода, свой ε-набор,
#: своё отданное — у него свой буфер на клиенте и свой профиль (KIDS_DAROM), и смешивать их с
#: взрослой колодой нельзя.
LANE_DAROM = "darom"
LANE_KIDS = "kids"


def lane_of(groups: Sequence[str] | None) -> str:
    return LANE_KIDS if groups is not None and list(groups) == ["KIDS"] else LANE_DAROM


def taste_lane_of(lane: str) -> TasteLane:
    """Линия профиля вкуса колоды: детский режим учится в KIDS_DAROM, остальное — ADULT."""
    return TasteLane.KIDS_DAROM if lane == LANE_KIDS else TasteLane.ADULT


# ── Valkey-ключи (§5) ───────────────────────────────────────────────────────────────────────
# С волны C ключи колоды — по линии (план §Kids п.2): взрослая колода и детская живут рядом, а не
# затирают друг друга при переключении режима. На деплое у всех одна пересборка (старые ключи
# `feed:deck:{uid}` доживают TTL 30 мин и никем не читаются) — принято осознанно.


def deck_key(user_id: int, lane: str = LANE_DAROM) -> str:
    """LIST id колоды — один на юзера и линию (не на устройство, §5 «два устройства»)."""
    return f"feed:deck:{user_id}:{lane}"


def deck_tmp_key(user_id: int, lane: str = LANE_DAROM) -> str:
    """Сборка во временный ключ + RENAME — атомарная подмена (прецедент impressions-swap)."""
    return f"feed:deck:tmp:{user_id}:{lane}"


def deck_explore_key(user_id: int, lane: str = LANE_DAROM) -> str:
    """SET id ε-вещей ТЕКУЩЕЙ колоды (§4/§12 п.1) — метка explore при ack свайпа. Тот же TTL,
    что у снапшота: пара (deck_position, explore) осмысленна только пока жива сама колода."""
    return f"feed:deck:explore:{user_id}:{lane}"


def deck_built_at_key(user_id: int, lane: str = LANE_DAROM) -> str:
    """Unix-метка времени сборки — окно рантайм-вливания новых вещей (§5). Она же — версия колоды
    для CAS-записи хвоста: сборка и каждое вливание её сдвигают."""
    return f"feed:deck:built_at:{user_id}:{lane}"


def deck_born_key(user_id: int, lane: str = LANE_DAROM) -> str:
    """Unix-метка СБОРКИ колоды (волна E): в отличие от `built_at` не сдвигается вливанием и
    пересортировкой. Курсор решения считает решённым только решённое после неё: журнал решений
    только дописывается, и вещь, возвращённая из «Мимо» или снятая с лайка, несёт в нём старое
    решение, хотя по скоупу она снова в ленте (гейт tester волны E, HIGH-1)."""
    return f"feed:deck:born:{user_id}:{lane}"


def deck_shown_key(user_id: int, lane: str = LANE_DAROM) -> str:
    """SET id, уже посчитанных показом в этой сессии колоды (волна E): с курсором решения одну и
    ту же карточку отдают несколько раз (выброшенный буфер возвращается в пул), а показ в
    intrinsic должен считаться один раз. Сбрасывается полной перезагрузкой ленты; TTL как у
    колоды. Размер — не больше колоды."""
    return f"feed:deck:shown:{user_id}:{lane}"


def deck_scope_sig_key(user_id: int, lane: str = LANE_DAROM) -> str:
    """Подпись скоупа, под который собрана колода (ревью 2026-08-28, последняя находка):
    снапшот ОДИН на юзера, а фильтры — per-запросные. Второе устройство с другими фильтрами
    обязано получить пересборку под свой скоуп, а не гидрацию чужой колоды в пустоту
    («Пока всё» при живом стоке). Несовпадение подписи = ступень 3 лесенки §6."""
    return f"feed:deck:scope:{user_id}:{lane}"


def scope_signature(
    *,
    districts: Sequence[str] | None,
    category_ids: Sequence[int] | None,
    groups: Sequence[str] | None,
    conditions: Sequence[object] | None,
    sizes: Sequence[object] | None,
) -> str:
    """Стабильная подпись фильтров запроса для сверки с колодой. `include_worn` сюда НЕ входит
    сознательно: дека его игнорирует (§4), и различие по нему не должно провоцировать
    пересборку."""

    def _norm(xs: Sequence[object] | None) -> str:
        return ",".join(sorted(str(getattr(x, "value", x)) for x in xs)) if xs else ""

    raw = "|".join(
        [_norm(districts), _norm(category_ids), _norm(groups), _norm(conditions), _norm(sizes)]
    )
    return hashlib.sha256(raw.encode()).hexdigest()[:12]


def deck_merge_lock_key(user_id: int, lane: str = LANE_DAROM) -> str:
    """Лок вливания и пересортировки хвоста (ревью 2026-08-28): два запроса одного юзера на
    границе страницы (два устройства) не должны читать-считать-писать хвост одновременно. SET NX
    PX с токеном: не взяли за `feed_deck_lock_wait_ms` → страница без вливания и пересортировки
    (вещи придут следующей границей); TTL страхует от упавшего держателя."""
    return f"feed:deck:merge:{user_id}:{lane}"


def served_key(user_id: int, lane: str) -> str:
    """H6: LIST последних отданных id (feed_deck_served_keep, TTL feed_deck_served_ttl_sec) —
    на линию ленты, а не на колоду: колода протухает за 30 мин, а буфер клиента живёт, пока
    приложение в памяти. Нужен ступеням 3–4 лесенки: «с позиции 0 минус отданное»."""
    return f"feed:served:{user_id}:{lane}"


def affinity_key(user_id: int) -> str:
    return f"feed:affinity:{user_id}"


def sess_key(user_id: int) -> str:
    """Hash group_key → «score|unix_ts» — эфемерное сессионное намерение (§12.4 сигналов).

    С волны C его не пишет и не читает никто (C2 — колода Даром, C3 — лента магазинов): сессию
    учит живой профиль. Ключ остался для тестов «не пишется» и для `forget` (хвост после деплоя
    живёт не дольше TTL 30 мин)."""
    return f"feed:sess:{user_id}"


def page_size(s: Settings) -> int:
    """Страница ленты Даром (`feed_live_page_size`, 0 — прежние 20)."""
    return s.feed_live_page_size if s.feed_live_page_size > 0 else 20


# ── Pure-часть: скоринг и сборка (§3, §4) ───────────────────────────────────────────────────


@dataclass(frozen=True)
class DeckCandidate:
    """Минимум, который нужен сборке: id + intrinsic + группа (+ condition для FAIR-метрики).
    `atom` (ключ категории) и `color` (семья цвета для квоты окна) — признаки живого профиля и
    квот. `attrs` — атрибуты вещи из `item_features` (цвет, принт, стиль, силуэт, пол и размер
    детской вещи; волна E): до неё колода Даром их не видела, и выученный профилем цвет или
    размер ребёнка в сортировку Даром не доезжал. Вес каждого в скоре решает флаг ленты
    (`feed_profile.weights_for`), «Похожим» они нужны для близости."""

    id: int
    feed_score: float
    group_key: str | None
    condition: ItemCondition | None = None
    atom: str | None = None
    color: str | None = None
    attrs: tuple[tuple[str, str], ...] = ()

    def features(self) -> CandidateFeatures:
        return self._features

    @cached_property
    def _features(self) -> CandidateFeatures:
        # Один раз на объект: кандидат живёт в кэше процесса минуту, а скор v2 считает признаки
        # всего хвоста на каждой странице (волна E, задержка).
        return CandidateFeatures(
            id=self.id,
            group=self.group_key,
            atom=self.atom,
            attrs=self.attrs or ((("color1", self.color),) if self.color else ()),
        )


def deck_score_v1(s: Settings, c: DeckCandidate, *, affinity: Mapping[str, float]) -> float:
    """Формула §3 до движка Ф2: deck_score = intrinsic + 12·аффинность группы. intrinsic
    READ-ONLY.

    v1 — контроль холдаута (план ленты 25.09: «холдаут получает deck_score_v1 — affinity_by_group
    плюс исправления Ф0») и формула всех, пока FEED_PROFILE_V2 не `on`. Удаляется после закрытия
    эксперимента. Сессионного буста §12.4 в ней больше нет (волна C): флаг был выключен, и v1
    остаётся ровно той выдачей, что жила на проде."""
    # Слой 4: аффинность по группе (норм. 0..1, топ-группа = 1.0) × feed_w_pers. Негатив только
    # поведенческий: явный мьют «не моё» отменён владельцем 2026-08-28.
    return c.feed_score + s.feed_w_pers * affinity.get(c.group_key or "", 0.0)


#: Прежнее рабочее имя формулы колоды (тесты и shadow-ветка роутера).
def deck_score(s: Settings, c: DeckCandidate, *, affinity: Mapping[str, float]) -> float:
    return deck_score_v1(s, c, affinity=affinity)


def explore_pin_positions(s: Settings, deck_len: int | None = None) -> list[int]:
    """§4: принудительные ε-слоты — позиции 5, 12, 19, … (шаг ⌈1/ε⌉ = 7 при ε = 0.15,
    сегодняшняя плотность 3/20 сохраняется). Формула start = step − 2 воспроизводит ряд спеки
    для любого шага ≥ 2.

    L10 (аудит 2026-09-25): пины идут на всю глубину колоды (`feed_deck_explore_depth = 0`), а
    не до 60, и шаг не шире страницы — при любом ε на каждой странице есть хотя бы один слот.
    Глубина не меньше одной страницы: у короткой колоды лишние пины клэмпятся в её конец."""
    if s.feed_explore_epsilon <= 0:
        return []
    page = page_size(s)
    step = min(max(math.ceil(1.0 / s.feed_explore_epsilon), 2), page)
    if s.feed_deck_explore_depth > 0:
        depth = s.feed_deck_explore_depth
    else:
        depth = max(deck_len or 0, page)
    return list(range(max(step - 2, 0), depth, step))


@dataclass(frozen=True)
class Quotas:
    """Жадная расстановка хвоста (план ленты 25.09, Ф2): в первых `window` ячейках — в любых
    `block` подряд не больше `atom_cap` вещей одного атомика и `color_cap` одного цвета; в первых
    `distinct_len` ячейках (первая страница новичка) — сначала `distinct` разных атомиков, дальше
    MMR: скор минус `mmr_penalty` за каждый уже стоящий на странице тот же атомик. Выбор идёт
    среди `scan` лучших оставшихся — квота не тащит наверх вещь из глубины."""

    window: int
    block: int
    atom_cap: int
    color_cap: int
    distinct: int = 0
    distinct_len: int = 0
    mmr_penalty: float = 0.0
    scan: int = 60


def quotas_for(s: Settings, *, cold: bool) -> Quotas:
    page = page_size(s)
    return Quotas(
        window=s.feed_rerank_window,
        block=s.feed_quota_block,
        atom_cap=s.feed_quota_atom,
        color_cap=s.feed_quota_color,
        distinct=min(s.feed_cold_distinct_atoms, page) if cold else 0,
        distinct_len=page if cold else 0,
        mmr_penalty=s.feed_cold_mmr_penalty if cold else 0.0,
    )


def arrange(
    ranked: Sequence[DeckCandidate],
    *,
    pins: Mapping[int, DeckCandidate],
    start: int,
    context: Sequence[DeckCandidate],
    q: Quotas,
    scores: Mapping[int, float] | None = None,
) -> list[DeckCandidate]:
    """Расставить ранжированные вещи по ячейкам start, start+1, … вокруг ε-пинов.

    Квота, которую пулом не выполнить (в районе два атомика), ячейку не держит: когда нарушают
    все, идёт лучшая вещь. Пока хоть одна вещь квоту держит, встаёт она, даже ниже по скору, —
    так отвергнутый атомик в бедном пуле сохраняет до `atom_cap` показов на `block` («не
    скрывать — сортировать», §12.6), а любимый не занимает страницу целиком.

    `ranked` — вещи без пинов, по убыванию скора; `pins` — абсолютная позиция → ε-вещь (стоит на
    своём месте, что бы ни было); `context` — последние уже отданные карточки перед `start`:
    квоты окна считаются через границу страницы. Ничего не теряет и не дублирует: на выходе ровно
    `ranked` ∪ `pins` (пин с позицией вне хвоста — в конец, по возрастанию позиции)."""
    rest = list(ranked)
    total = len(rest) + len(pins)
    out: list[DeckCandidate] = []
    keep = max(q.block - 1, 0)
    recent: deque[DeckCandidate] = deque(maxlen=keep) if keep else deque(maxlen=0)
    atoms: Counter[str] = Counter()
    colors: Counter[str] = Counter()

    def push(c: DeckCandidate) -> None:
        out.append(c)
        if not keep:
            return
        if len(recent) == keep:
            old = recent[0]
            if old.atom:
                atoms[old.atom] -= 1
            if old.color:
                colors[old.color] -= 1
        recent.append(c)
        if c.atom:
            atoms[c.atom] += 1
        if c.color:
            colors[c.color] += 1

    for c in list(context)[-keep:] if keep else []:
        recent.append(c)
        if c.atom:
            atoms[c.atom] += 1
        if c.color:
            colors[c.color] += 1

    def ok(c: DeckCandidate) -> bool:
        return (c.atom is None or atoms[c.atom] < q.atom_cap) and (
            c.color is None or colors[c.color] < q.color_cap
        )

    fresh_atoms: Counter[str] = Counter()  # атомики первой страницы новичка (холодный старт)

    def score(c: DeckCandidate) -> float:
        return scores.get(c.id, c.feed_score) if scores is not None else c.feed_score

    def choose(k: int) -> int:
        lim = min(len(rest), max(q.scan, 1))
        if k < q.distinct_len:
            if len(fresh_atoms) < q.distinct:
                for i in range(lim):
                    c = rest[i]
                    if c.atom and c.atom not in fresh_atoms and ok(c):
                        return i
                for i in range(lim):  # новый атомик важнее квоты цвета
                    c = rest[i]
                    if c.atom and c.atom not in fresh_atoms:
                        return i
            if q.mmr_penalty > 0:
                # MMR: разнообразие страницы новичка ценой скора, а не квотой окна — иначе в
                # бедном пуле первая страница перекашивалась бы в атомик, которому повезло с
                # Thompson-сэмплом, и следующей странице нечему было бы учиться.
                return max(
                    range(lim),
                    key=lambda i: (
                        score(rest[i]) - q.mmr_penalty * fresh_atoms[rest[i].atom or ""],
                        -i,
                    ),
                )
        for i in range(lim):
            if ok(rest[i]):
                return i
        return 0  # квоту нечем выполнить — идёт лучшая вещь, ячейка не пустеет

    placed_pins: set[int] = set()
    j = 0  # указатель в `rest` за окном (там вещи идут подряд, pop не нужен)
    for k in range(total):
        pos = start + k
        pin = pins.get(pos)
        if pin is not None:
            pick = pin
            placed_pins.add(pos)
        elif k < q.window:
            if not rest:
                continue
            pick = rest.pop(choose(k))
        else:
            if j >= len(rest):
                continue
            pick = rest[j]
            j += 1
        if k < q.distinct_len and pick.atom:
            fresh_atoms[pick.atom] += 1
        push(pick)
    out.extend(rest[j:])  # непусто, только если пин стоял вне хвоста и занял чужой счёт
    for pos in sorted(pins):
        if pos not in placed_pins:
            out.append(pins[pos])
    return out


def pin_slots(n_rest: int, placed: Sequence[tuple[int, DeckCandidate]]) -> dict[int, DeckCandidate]:
    """Абсолютные позиции пинов после вставки по возрастанию (как `list.insert` с клэмпом в конец
    короткой колоды) — те же индексы, что давала прежняя сборка."""
    slots: list[DeckCandidate | None] = [None] * n_rest
    for pos, c in sorted(placed, key=lambda pc: pc[0]):
        slots.insert(min(pos, len(slots)), c)
    return {i: c for i, c in enumerate(slots) if c is not None}


@dataclass(frozen=True)
class BuiltDeck:
    """Результат pure-сборки + метрики, которые спека велит считать при КАЖДОЙ сборке (§9)."""

    ids: list[int]
    explore_ids: frozenset[int]  # что реально встало в ε-пины (→ deck_explore_key)
    herfindahl20: float  # концентрация групп в топ-20 (монитор пузыря, алерт > 0.60)
    fair_share20: float  # FAIR-доля@20 (страховка растворённого FAIR-гейта, §4)


def build_deck(
    s: Settings,
    candidates: Sequence[DeckCandidate],
    *,
    affinity: Mapping[str, float] | None = None,
    explore: Sequence[DeckCandidate] = (),
    scores: Mapping[int, float] | None = None,
    quotas: Quotas | None = None,
) -> BuiltDeck:
    """Pure-сборка (§9 фаза 0): сортировка по скору + ε-пины перестановкой.

    Скор — `scores` (v2: intrinsic + персональная часть, считает вызывающий) или v1 по
    `affinity`. `quotas` — расстановка v2 (квоты окна, холодный старт); None — чистая сортировка
    v1. Ничего не выкидывает: len(deck) == len(candidates ∪ explore) — «не скрывать —
    сортировать» (§12.6). ε-кандидаты, не попавшие в кэп (из полного пула), ВЛИВАЮТСЯ в снапшот
    (§2 п.1); пины — перестановка членов, поэтому дублей нет по построению (§4)."""
    by_id: dict[int, DeckCandidate] = {}
    pool: list[DeckCandidate] = []
    for c in candidates:
        if c.id not in by_id:
            by_id[c.id] = c
            pool.append(c)
    for c in explore:  # за-кэпные ε-кандидаты входят в колоду при сборке
        if c.id not in by_id:
            by_id[c.id] = c
            pool.append(c)

    aff = affinity or {}

    def _score(c: DeckCandidate) -> float:
        if scores is not None:
            return scores.get(c.id, c.feed_score)
        return deck_score_v1(s, c, affinity=aff)

    ordered = sorted(pool, key=lambda c: (_score(c), c.id), reverse=True)

    positions = explore_pin_positions(s, deck_len=len(ordered))
    natural = {c.id: i for i, c in enumerate(ordered)}
    last = len(ordered) - 1
    placed: list[tuple[int, DeckCandidate]] = []
    used: set[int] = set()
    # Слоты заполняются С САМОГО ГЛУБОКОГО (ревью L10): кандидат, годный в глубокий слот, годен
    # и во все мельче, наоборот — нет. При обходе сверху мелкий слот съедал редкую «глубокую»
    # вещь, и хвост колоды оставался без разведки — ровно то, что чинит L10. Слоты за концом
    # короткой колоды (клэмп в её конец) — в последнюю очередь, настоящих они не обкрадывают.
    for pos in sorted(positions, key=lambda p: (p > last, -p)):
        # Порядок `explore` — порядок случайной выборки БД. L10: пин только ПОДНИМАЕТ вещь —
        # кандидат, чья естественная позиция выше слота, в него не ставится (иначе ε утаскивал
        # хорошую вещь вглубь, до позиции 54 на проде). Слот без подходящего кандидата пуст.
        slot = min(pos, last)
        pick = next((c for c in explore if c.id not in used and natural[c.id] >= slot), None)
        if pick is None:
            continue
        used.add(pick.id)
        placed.append((pos, pick))
    pinned = [c for _pos, c in placed]
    if placed or quotas is not None:
        rest = [c for c in ordered if c.id not in used]
        slots = pin_slots(len(rest), placed)
        if quotas is None:
            for i in sorted(slots):  # вставка по возрастающим позициям → ровно индексы 5, 12, 19…
                rest.insert(i, slots[i])
            ordered = rest
        else:
            ordered = arrange(rest, pins=slots, start=0, context=(), q=quotas, scores=scores)

    top = ordered[:20]
    herfindahl = 0.0
    fair_share = 0.0
    if top:
        counts: dict[str, int] = {}
        for c in top:
            counts[c.group_key or ""] = counts.get(c.group_key or "", 0) + 1
        herfindahl = sum((n / len(top)) ** 2 for n in counts.values())
        fair_share = sum(1 for c in top if c.condition == ItemCondition.FAIR) / len(top)
    return BuiltDeck(
        ids=[c.id for c in ordered],
        explore_ids=frozenset(c.id for c in pinned),
        herfindahl20=herfindahl,
        fair_share20=fair_share,
    )


def rerank_tail(
    tail: Sequence[DeckCandidate],
    *,
    explore_ids: frozenset[int] | set[int],
    start: int,
    context: Sequence[DeckCandidate],
    scores: Mapping[int, float],
    q: Quotas,
) -> list[DeckCandidate]:
    """Пересортировка непоказанного хвоста (Ф2): ε-вещи остаются на своих абсолютных позициях,
    остальные сортируются по скору живого профиля и расставляются с квотами в окне. Длина та же,
    дублей и потерь нет (property-тест на 1000 сессий)."""
    pins: dict[int, DeckCandidate] = {}
    ranked: list[DeckCandidate] = []
    seen: set[int] = set()
    for c in tail:
        if c.id in seen:
            continue  # дубль в LIST (гонка прошлых версий) — первая копия
        if c.id in explore_ids:
            pins[start + len(seen)] = c
        else:
            ranked.append(c)
        seen.add(c.id)
    ranked.sort(key=lambda c: (scores.get(c.id, c.feed_score), c.id), reverse=True)
    return arrange(ranked, pins=pins, start=start, context=context, q=q, scores=scores)


def kendall_tau(before: Sequence[int], after: Sequence[int]) -> float:
    """Kendall τ между двумя порядками одного набора id (по общим id), O(n log n): 1 — порядок не
    тронут, 0 — случайная перестановка, −1 — развёрнут. Меньше двух общих id — 1."""
    pos = {x: i for i, x in enumerate(before)}
    seq = [pos[x] for x in after if x in pos]
    n = len(seq)
    if n < 2:
        return 1.0

    def inversions(xs: list[int]) -> tuple[list[int], int]:
        if len(xs) < 2:
            return xs, 0
        mid = len(xs) // 2
        left, a = inversions(xs[:mid])
        right, b = inversions(xs[mid:])
        merged: list[int] = []
        inv = a + b
        i = k = 0
        while i < len(left) and k < len(right):
            if left[i] <= right[k]:
                merged.append(left[i])
                i += 1
            else:
                merged.append(right[k])
                inv += len(left) - i
                k += 1
        merged.extend(left[i:])
        merged.extend(right[k:])
        return merged, inv

    _sorted, inv = inversions(seq)
    return 1.0 - 4.0 * inv / (n * (n - 1))


#: Близость «Похожих» сверх общего атомика: в детской линии сначала пол и размер детской вещи
#: (вещь для мальчика не «похожа» на вещь для девочки, даже того же цвета; гейт tester E), дальше
#: основной цвет, стиль, принт.
_SIMILAR_W: dict[str, float] = {
    feed_profile.F_KID_GENDER: 4.0,
    feed_profile.F_KID_SIZE: 1.5,
    "color1": 2.0,
    "style": 1.0,
    "print": 1.0,
    "silhouette": 0.5,
    "color2": 0.5,
}


def pick_similar(
    anchors: Sequence[CandidateFeatures],
    pool: Sequence[DeckCandidate],
    scores: Mapping[int, float],
    *,
    n: int,
    exclude: frozenset[int] | set[int] = frozenset(),
) -> list[int]:
    """«Похожие» (M17, волна E): к каждому якорю (лайк или заявка, новые первыми) — ближайшие
    вещи пула того же атомика: совпавший цвет, стиль, принт, силуэт, дальше скор профиля. Якоря
    берутся по кругу, пока не набрано `n`: один лайк даёт до двух похожих, два лайка — по одной.
    Вещь другого атомика похожей не считается, даже того же цвета: «ещё такое же» — про вещь."""
    if n <= 0 or not anchors:
        return []
    per_anchor: list[list[int]] = []
    for a in anchors:
        if not a.atom:
            per_anchor.append([])
            continue
        mine = dict(a.attrs)
        near = [
            c
            for c in pool
            if c.atom == a.atom
            and c.id != a.id
            and c.id not in exclude
            and c.feed_score > -math.inf
        ]

        def closeness(c: DeckCandidate, mine: dict[str, str] = mine) -> float:
            theirs = dict(c.attrs)
            return sum(w for f, w in _SIMILAR_W.items() if mine.get(f) and mine[f] == theirs.get(f))

        near.sort(key=lambda c: (-closeness(c), -scores.get(c.id, c.feed_score), c.id))
        per_anchor.append([c.id for c in near])
    queues = [iter(ids) for ids in per_anchor]
    out: list[int] = []
    taken: set[int] = set()
    while len(out) < n:
        progressed = False
        for q in queues:  # круг: каждый якорь отдаёт свою следующую ещё не взятую вещь
            iid = next((i for i in q if i not in taken), None)
            if iid is None:
                continue
            out.append(iid)
            taken.add(iid)
            progressed = True
            if len(out) >= n:
                break
        if not progressed:
            break
    return out


# ── Аффинность Слоя 4 (формула v1 — контроль холдаута) ──────────────────────────────────────


async def affinity_by_group(session: AsyncSession, user_id: int) -> dict[str, float]:
    """Slой 4: аффинность зрителя к группам из его собственного энгейджмента (favorites +
    requests), нормированная так, что самая живая группа = 1.0. Пусто до первых действий
    (cold-start получает неперсонализированную выдачу).

    M2/M3 (аудит 2026-09-25):
    - заявка, отозванная самой получательницей (RECEIVER_WITHDRAW), в плюс не идёт — ровно как
      в ночном пересчёте `request_count`: два тапа «забрать → отменить» не намерение;
    - KIDS нормируется отдельно и в пик взрослых групп не входит: детская лента сидит своим
      скоупом, и десяток детских лайков не имеет права сжимать взрослые бусты."""
    engaged = union_all(
        select(Favorite.item_id.label("item_id")).where(Favorite.user_id == user_id),
        select(Deal.item_id.label("item_id")).where(
            Deal.receiver_id == user_id,
            ~(
                (Deal.status == DealStatus.CANCELLED)
                & (Deal.cancel_reason == DealCancelReason.RECEIVER_WITHDRAW)
            ),
        ),
    ).subquery()
    rows = (
        await session.execute(
            select(Category.group_key, func.count())
            .select_from(engaged)
            .join(Item, Item.id == engaged.c.item_id)
            .join(Category, Category.id == Item.category_id)
            .group_by(Category.group_key)
        )
    ).all()
    counts = {group: count for group, count in rows if group}
    if not counts:
        return {}
    adult = {g: n for g, n in counts.items() if g != _KIDS_GROUP}
    out: dict[str, float] = {}
    peak = max(adult.values()) if adult else 0
    if adult:
        out = {g: n / peak for g, n in adult.items()}
    kids = counts.get(_KIDS_GROUP, 0)
    if kids:
        # В детской линии KIDS — единственная группа, и её значение порядок не двигает. Там,
        # где детское смешано со взрослым явным фильтром groups, KIDS меряется взрослым пиком с
        # потолком 1 (ревью M3): жёсткая 1.0 от одного детского лайка ставила бы детское
        # вровень с самой живой взрослой группой.
        out[_KIDS_GROUP] = min(kids / peak, 1.0) if peak else 1.0
    return out


async def invalidate_affinity(redis: Redis, user_id: int) -> None:
    """M2: лайк, заявка и их отмена сбрасывают кэш аффинности — следующая свежая колода видит
    действие сразу, а не через feed_pers_cache_ttl. Best-effort: кэш и так живёт ≤ TTL."""
    try:
        await redis.delete(affinity_key(user_id))
    except Exception:  # noqa: BLE001 — сброс кэша не важнее действия юзера
        _log.warning("feed-deck: affinity invalidate failed (user %s)", user_id)


async def affinity_cached(
    session: AsyncSession, redis: Redis, s: Settings, user_id: int
) -> dict[str, float]:
    """Best-effort Valkey-кэш карты аффинности (recompute на miss). Никогда не роняет ленту —
    хиккап кэша/запроса просто пропускает персонализацию этого запроса."""
    key = affinity_key(user_id)
    try:
        cached = await redis.get(key)
        if cached is not None:
            return {str(k): float(v) for k, v in json.loads(cached).items()}
    except Exception:  # noqa: BLE001, S110 — кэш best-effort; проваливаемся в пересчёт
        pass
    affinity = await affinity_by_group(session, user_id)
    if not affinity:
        # M2: пустой профиль не кэшируется — иначе первый лайк новичка не действовал 120 с.
        # Пересчёт у пустого профиля дешёвый: у юзера нет ни лайков, ни заявок.
        return affinity
    try:
        await redis.set(key, json.dumps(affinity), ex=s.feed_pers_cache_ttl)
    except Exception:  # noqa: BLE001, S110 — запись кэша best-effort; ленту не блокирует
        pass
    return affinity


# ── Политика колоды: v1 / v2, пересортировка, shadow ────────────────────────────────────────


@dataclass(frozen=True)
class DeckPolicy:
    """Как колода ранжирует этот запрос. Решает роутер: плечо холдаута + флаги.

    - `live` — формула v2 (intrinsic + персональная часть живого профиля): сборка, вливание,
      пересортировка хвоста. False — v1 (`deck_score_v1`), в том числе у холдаута;
    - `rerank` — на запросе по курсору пересортировать непоказанный хвост (FEED_RERANK_ON_PAGE);
    - `shadow` — профиль считается, пересортировка только пишется в лог rerank, выдачу не
      меняет (FEED_PROFILE_V2=shadow)."""

    live: bool = False
    rerank: bool = False
    shadow: bool = False
    lane: str = LANE_DAROM

    @property
    def needs_profile(self) -> bool:
        return self.live or (self.shadow and self.rerank)


def deck_policy(s: Settings, *, variant: str, lane: str) -> DeckPolicy:
    """Политика плеча. Холдаут (v1) не получает ни v2, ни пересортировки, ни shadow-расчёта."""
    live = feed_log.uses_live_profile(feed_log.SURFACE_DAROM, variant, s)
    shadow = (
        not live
        and s.feed_signals_enabled
        and s.feed_profile_v2 == "shadow"
        and variant != feed_log.VARIANT_HOLDOUT
    )
    return DeckPolicy(
        live=live,
        rerank=s.feed_rerank_on_page and (live or shadow),
        shadow=shadow,
        lane=lane,
    )


def _v2_scores(
    prof: LiveProfile, cands: Sequence[DeckCandidate], seed: int | None
) -> dict[int, float]:
    """deck_score_v2 = intrinsic + 40·tanh(x/40) (персональная часть движка, Thompson по сиду)."""
    res = feed_profile.score_many(prof, [c.features() for c in cands], seed=seed)
    return {c.id: c.feed_score + res.scores.get(c.id, 0.0) for c in cands}


def _seed(at: float) -> int:
    """Сид Thompson-разведки: от времени ранжирования, пишется в лог — выборка восстановима."""
    return int(at * 1000) % (2**31)


# ── Оркестрация: сборка снапшота (§5) ───────────────────────────────────────────────────────

Scope = Sequence[ColumnElement[bool]]

_CAND_COLS = (Item.id, Item.feed_score, Category.group_key, Item.condition, Category.key)

# Кэш процесса «id → кандидат» (intrinsic, группа, атомик): пересортировка на каждой странице
# читает признаки всего хвоста (~300 id), а соседние страницы делят один и тот же хвост. План:
# «признаки вещей и intrinsic — в кэше процесса, запросов за признаками на странице нет». TTL
# 60 с — intrinsic пересчитывается кроном раз в 5 мин, смена категории ACTIVE-вещи (D-107)
# доезжает за минуту; статус вещи кэш не решает — его проверяет гидрация по скоупу.
_CAND_TTL_SEC = 60.0
_CAND_MAX = 100_000
_cand_cache: OrderedDict[int, tuple[float, DeckCandidate]] = OrderedDict()


def reset_caches() -> None:
    """Сброс кэша процесса (тесты: id вещей повторяются между тестами)."""
    _cand_cache.clear()
    _attr_cache.clear()


def _cache_put(cands: Sequence[DeckCandidate]) -> None:
    at = time.monotonic()
    for c in cands:
        _cand_cache[c.id] = (at, c)
        _cand_cache.move_to_end(c.id)
    while len(_cand_cache) > _CAND_MAX:
        _cand_cache.popitem(last=False)


def _cand(r: Any) -> DeckCandidate:
    return DeckCandidate(id=r[0], feed_score=r[1], group_key=r[2], condition=r[3], atom=r[4])


def _cands_of(rows: Sequence[Any]) -> list[DeckCandidate]:
    out = [_cand(r) for r in rows]
    _cache_put(out)
    return out


def _attrs_on(s: Settings, lane: str) -> bool:
    """Нужны ли кандидатам колоды атрибуты вещи: их вес в скоре Даром (FEED_ATTR_FEATURES),
    пол и размер детской вещи в детской линии (FEED_KIDS_PROFILE) или «Похожие» (FEED_SIMILAR).
    Всё выключено — ни запросов, ни кэша атрибутов."""
    return s.feed_attr_features or s.feed_similar or (lane == LANE_KIDS and s.feed_kids_profile)


# Кандидат с атрибутами по id: (исходный кандидат, цвет для квоты включён?, итог). Итог годен,
# пока исходный — тот же объект из `_cand_cache` (intrinsic не обновлялся) и флаг тот же: хвост
# страницы соседних запросов общий, и собирать ~300 объектов на каждом незачем (волна E).
_attr_cache: OrderedDict[int, tuple[DeckCandidate, bool, DeckCandidate]] = OrderedDict()


async def _with_attrs(
    session: AsyncSession, s: Settings, lane: str, cands: Mapping[int, DeckCandidate]
) -> dict[int, DeckCandidate]:
    """Кандидаты с атрибутами вещи (волна E). Цвет для квоты окна — только при весе атрибутов
    в скоре: без FEED_ATTR_FEATURES квоты работают как до волны E."""
    if not cands or not _attrs_on(s, lane):
        return dict(cands)
    color_on = s.feed_attr_features
    out: dict[int, DeckCandidate] = {}
    miss: list[int] = []
    for iid, c in cands.items():
        hit = _attr_cache.get(iid)
        if hit is not None and hit[0] is c and hit[1] == color_on:
            out[iid] = hit[2]
        else:
            miss.append(iid)
    if not miss:
        return out
    got = await feed_profile.darom_attrs(session, miss)
    for iid in miss:
        c = cands[iid]
        a = got.get(iid, ())
        enriched = (
            DeckCandidate(
                id=c.id,
                feed_score=c.feed_score,
                group_key=c.group_key,
                condition=c.condition,
                atom=c.atom,
                color=dict(a).get("color1") if color_on else c.color,
                attrs=a,
            )
            if a
            else c
        )
        out[iid] = enriched
        _attr_cache[iid] = (c, color_on, enriched)
        _attr_cache.move_to_end(iid)
    while len(_attr_cache) > _CAND_MAX:
        _attr_cache.popitem(last=False)
    return out


async def _candidates(session: AsyncSession, s: Settings, scope: Scope) -> list[DeckCandidate]:
    """§2: кандидат-пул = intrinsic-топ по кэпу (0 = весь пул; на альфе кэп не-binding)."""
    stmt = (
        select(*_CAND_COLS)
        .join(Category, Category.id == Item.category_id)
        .where(*scope)
        .order_by(Item.feed_score.desc(), Item.id.desc())
    )
    if s.feed_deck_candidate_cap > 0:
        stmt = stmt.limit(s.feed_deck_candidate_cap)
    return _cands_of((await session.execute(stmt)).all())


async def _explore_candidates(
    session: AsyncSession,
    s: Settings,
    scope: Scope,
    n: int,
    *,
    exclude: Sequence[int] = (),
) -> list[DeckCandidate]:
    """§4: ε-кандидаты МИМО кандидат-кэпа — у каждой ACTIVE-вещи остаётся путь к показу.

    L10 (аудит 2026-09-25): две половины, чередуются через одну —
    - холодные (impressions < ceiling): разведка малопоказанного, как было;
    - из полного пула без потолка показов: несмещённая выборка для оценки сортировки.
    `exclude` — топ-N по intrinsic: свежий верх колоды ε не трогает. Каждой половины берётся до
    n штук — запас на слоты, куда кандидат не встаёт (пин только поднимает, см. build_deck)."""
    if n <= 0:
        return []

    def _stmt(*extra: ColumnElement[bool]) -> Any:
        return (
            select(*_CAND_COLS)
            .join(Category, Category.id == Item.category_id)
            .where(*scope, *extra, *([Item.id.notin_(exclude)] if exclude else []))
            .order_by(func.random())
            .limit(n)
        )

    cold_rows = (await session.execute(_stmt(Item.impressions < s.feed_explore_impr_ceiling))).all()
    cold_ids = [r[0] for r in cold_rows]
    any_rows = (
        await session.execute(_stmt(*([Item.id.notin_(cold_ids)] if cold_ids else [])))
    ).all()
    out: list[DeckCandidate] = []
    for k in range(max(len(cold_rows), len(any_rows))):
        for rows in (cold_rows, any_rows):
            if k < len(rows):
                out.append(_cand(rows[k]))
    _cache_put(out)
    return out


async def _profile_slice(
    session: AsyncSession,
    s: Settings,
    scope: Scope,
    prof: LiveProfile,
    *,
    exclude: Sequence[int],
) -> list[DeckCandidate]:
    """Пул города больше кэпа: срез топ-N вещей тех атомиков, что профиль ставит в плюс, по
    intrinsic + персональной части атомика. Кэп по intrinsic остаётся, срез только ДОБАВЛЯЕТ —
    любимая категория из-за кэпа не выпадает из колоды целиком."""
    if s.feed_deck_profile_slice <= 0 or not prof.enabled:
        return []
    groups = await feed_profile.category_groups(session)
    probe = [
        CandidateFeatures(id=k, group=g, atom=a) for k, (a, g) in enumerate(sorted(groups.items()))
    ]
    res = feed_profile.score_many(prof, probe, seed=None)
    plus = {c.atom: res.scores[c.id] for c in probe if c.atom and res.scores.get(c.id, 0.0) > 0}
    if not plus:
        return []
    bonus = case(plus, value=Category.key, else_=0.0)
    stmt = (
        select(*_CAND_COLS)
        .join(Category, Category.id == Item.category_id)
        .where(*scope, Category.key.in_(list(plus)), Item.id.notin_(list(exclude)))
        .order_by((Item.feed_score + bonus).desc(), Item.id.desc())
        .limit(s.feed_deck_profile_slice)
    )
    return _cands_of((await session.execute(stmt)).all())


#: Минимальный размер колоды, при котором Herfindahl-топ-20 читается как сигнал пузыря, а не как
#: следствие того, что карточек меньше двадцати.
_BUBBLE_MIN_DECK = 20


@dataclass(frozen=True)
class BuildResult:
    ids: list[int]
    explore_ids: frozenset[int]
    herfindahl20: float
    fair_share20: float
    build_ms: float
    # Ф1 (серверный лог выдачи): вероятность, что вещь ε-пула встала в пин, n_pins / |пул|.
    # Пул разведки — колода минус свежий верх по intrinsic (L10), он в пины не идёт.
    explore_propensity: float | None = None


@dataclass(frozen=True)
class DeckLogCtx:
    """Что записать в серверный лог выдачи (`feed_log`) при отдаче страницы колоды: плечо
    холдаута, метка формулы и вариант холодного старта. Плечо и формулу считает роутер — у него
    человек; вариант холодного старта ставит `serve_page`, когда профиль посчитан."""

    variant: str
    policy: str
    cold_start_variant: str | None = None


def build_metrics_line(
    *, user_id: int, result: BuildResult, overlap: tuple[int, int] | None = None
) -> str:
    """Единственное место, где живёт формат строки техметрик сборки (§9 фаза 1 / §12 п.4).

    Namespace: `feed-deck <слово>:` — префикс С ПРОБЕЛОМ после `feed-deck` носят ТОЛЬКО
    строки метрик, а все warning'и модуля — `feed-deck:` (двоеточие вплотную). Поэтому
    `grep 'feed-deck '` собирает shadow-эру и боевую в одну выборку, не цепляя аварийные
    логи; поля идут одним и тем же `ключ=значение` в одном и том же порядке, так что
    выгрузки «до флипа» и «после» парсятся одним скриптом (владелец сравнивает именно
    грепом — правка 2026-09-01).

    `overlap` (пересечение топ-20 с legacy-выдачей) существует ТОЛЬКО в shadow: в боевом
    режиме legacy-запрос не выполняется и сравнивать не с чем. Он же и различает префикс —
    `feed-deck shadow:` (формат не менялся с начала shadow-фазы, старые выгрузки остаются
    валидными) против `feed-deck build:` в бою.
    """
    tail = (
        f"herfindahl20={result.herfindahl20:.3f} fair20={result.fair_share20:.2f} "
        f"deck={len(result.ids)}"
    )
    if overlap is not None:
        hit, total = overlap
        return (
            f"feed-deck shadow: user={user_id} build_ms={result.build_ms:.1f} "
            f"overlap@20={hit}/{total} {tail}"
        )
    return f"feed-deck build: user={user_id} build_ms={result.build_ms:.1f} {tail}"


async def build_snapshot(
    session: AsyncSession,
    redis: Redis,
    s: Settings,
    *,
    user_id: int,
    scope: Scope,
    scope_sig: str = "",
    log_metrics: bool = True,
    lane: str = LANE_DAROM,
    profile: LiveProfile | None = None,
) -> BuildResult | None:
    """Собрать колоду и записать снапшот (RENAME-swap, §5). None — Valkey недоступен
    (сборка не сохранилась → роутер уходит на legacy, §6 п.5).

    `profile` — живой профиль линии (политика v2): скор v2, квоты окна, холодный старт на ≥ 8
    атомиков, срез по профилю при пуле больше кэпа. None или выключенный профиль — v1.

    `log_metrics=False` — только для shadow-ветки `api/items.py`: она печатает СВОЮ строку
    того же формата плюс overlap@20, и без этого гашения на одну сборку выходило бы две
    строки метрик (правка 2026-09-01)."""
    t0 = time.perf_counter()
    mark = time.time()  # метка сборки берётся ДО кандидат-запроса — окно вливания без дыр (§5)
    candidates = await _candidates(session, s, scope)
    live = profile is not None and profile.enabled
    if (
        live
        and profile is not None
        and s.feed_deck_candidate_cap > 0
        and len(candidates) >= s.feed_deck_candidate_cap
    ):
        candidates += await _profile_slice(
            session, s, scope, profile, exclude=[c.id for c in candidates]
        )
    pins = explore_pin_positions(s, deck_len=len(candidates))
    # L10: верх по intrinsic (не больше половины пула — иначе на альфе ε исчезла бы совсем)
    # в ε-кандидаты не попадает. `_candidates` уже отсортирован по intrinsic.
    skip_top = min(max(s.feed_deck_explore_skip_top, 0), len(candidates) // 2)
    explore = await _explore_candidates(
        session, s, scope, len(pins), exclude=[c.id for c in candidates[:skip_top]]
    )
    if live and profile is not None:
        pool = await _with_attrs(session, s, lane, {c.id: c for c in (*candidates, *explore)})
        candidates = [pool[c.id] for c in candidates]
        explore = [pool[c.id] for c in explore]
        deck = build_deck(
            s,
            candidates,
            explore=explore,
            scores=_v2_scores(profile, list(pool.values()), _seed(mark)),
            quotas=quotas_for(s, cold=feed_profile.cold_start_label(profile) == "cold"),
        )
    else:
        affinity = await affinity_cached(session, redis, s, user_id)
        deck = build_deck(s, candidates, affinity=affinity, explore=explore)
    # §9/§12 п.4: Herfindahl топ-20 — при КАЖДОЙ сборке, и в бою тоже (монитор пузыря).
    # Но только когда топ-20 есть: на колоде из одной-двух карточек H = 1.0 по арифметике, а не
    # по пузырю, и за 03–17.09 такой warning сработал 112 раз на `deck=1` (разбор 2026-09-17),
    # заглушив монитор, ради которого он заведён. Метрика в строке техметрик пишется всегда.
    if deck.herfindahl20 > 0.60 and len(deck.ids) >= _BUBBLE_MIN_DECK:
        _log.warning(
            "feed-deck: herfindahl20=%.3f > 0.60 (user %s, deck=%d) — пузырь топ-20",
            deck.herfindahl20,
            user_id,
            len(deck.ids),
        )
    try:
        tmp = deck_tmp_key(user_id, lane)
        key = deck_key(user_id, lane)
        pipe = redis.pipeline(transaction=True)
        pipe.delete(tmp)
        if deck.ids:
            pipe.rpush(tmp, *[str(i) for i in deck.ids])
            pipe.rename(tmp, key)  # атомарная подмена — пагинация соседа цела
            pipe.expire(key, s.feed_deck_ttl_sec)
        else:
            pipe.delete(key)  # пустой пул — нечего отдавать и нечего RENAME'ить
        pipe.delete(deck_explore_key(user_id, lane))
        if deck.explore_ids:
            pipe.sadd(deck_explore_key(user_id, lane), *[str(i) for i in deck.explore_ids])
            pipe.expire(deck_explore_key(user_id, lane), s.feed_deck_ttl_sec)
        pipe.set(deck_built_at_key(user_id, lane), f"{mark:.3f}", ex=s.feed_deck_ttl_sec)
        pipe.set(deck_born_key(user_id, lane), f"{mark:.3f}", ex=s.feed_deck_ttl_sec)
        pipe.set(deck_scope_sig_key(user_id, lane), scope_sig, ex=s.feed_deck_ttl_sec)
        await pipe.execute()
    except Exception:  # noqa: BLE001 — Valkey лёг: снапшота нет, честный фолбэк на legacy
        _log.warning("feed-deck: snapshot write failed (user %s) — falling back to legacy", user_id)
        return None
    explore_pool = max(len(deck.ids) - skip_top, 1)
    result = BuildResult(
        ids=deck.ids,
        explore_ids=deck.explore_ids,
        herfindahl20=deck.herfindahl20,
        fair_share20=deck.fair_share20,
        build_ms=(time.perf_counter() - t0) * 1000.0,
        explore_propensity=(len(deck.explore_ids) / explore_pool) if deck.explore_ids else 0.0,
    )
    if log_metrics:
        # Техметрики — из САМОЙ сборки, а не из вызывающей ветки: до 2026-09-01 строку писала
        # только shadow-ветка (`api/items.py`), и её условие `not deck_mode` погасило бы поток
        # ровно в момент флипа `feed_deck_enabled` — новый алгоритм поехал бы вслепую.
        # Точка эмиссии — после записи снапшота: build_ms тогда покрывает и Valkey-шаг, как в
        # четырёхдневной shadow-выгрузке (сравнимость «до/после флипа»). Сборка, не доехавшая
        # до снапшота, строки не даёт — тоже как в shadow (там `built is None` молчал).
        _log.info("%s", build_metrics_line(user_id=user_id, result=result))
    return result


# ── Вливание новых вещей и пересортировка хвоста: одна CAS-запись под локом ─────────────────

# Запись колоды целиком, если с момента чтения её не пересобрали (built_at) и не тронули длину
# (LREM отданного на ступенях 3–4 идёт мимо лока). KEYS: колода, built_at, ε-набор, подпись.
# ARGV: ожидаемый built_at, ожидаемая длина, новый built_at, TTL, id… (порциями по 500 — стек Lua).
_CAS_WRITE = """
if redis.call('GET', KEYS[2]) ~= ARGV[1] then return 0 end
if redis.call('LLEN', KEYS[1]) ~= tonumber(ARGV[2]) then return 0 end
local ttl = tonumber(ARGV[4])
local n = #ARGV
if n >= 5 then
  redis.call('DEL', KEYS[1])
  for i = 5, n, 500 do
    redis.call('RPUSH', KEYS[1], unpack(ARGV, i, math.min(i + 499, n)))
  end
end
redis.call('SET', KEYS[2], ARGV[3], 'EX', ttl)
for i = 1, #KEYS do redis.call('EXPIRE', KEYS[i], ttl) end
return 1
"""

# Снять лок только своим токеном: держатель, переживший TTL, не снимает чужой.
_UNLOCK = """
if redis.call('GET', KEYS[1]) == ARGV[1] then return redis.call('DEL', KEYS[1]) end
return 0
"""

_LOCK_TTL_MS = 5000
_LOCK_POLL_SEC = 0.01


async def _lock(redis: Redis, key: str, token: str, wait_ms: int) -> float | None:
    """Взять лок, ожидая до `wait_ms`. Возвращает, сколько ждали (мс), или None — не взяли."""
    t0 = time.perf_counter()
    while True:
        if await redis.set(key, token, nx=True, px=_LOCK_TTL_MS):
            return (time.perf_counter() - t0) * 1000.0
        waited = (time.perf_counter() - t0) * 1000.0
        if waited >= wait_ms:
            return None
        await asyncio.sleep(_LOCK_POLL_SEC)


@dataclass(frozen=True)
class TailRefresh:
    """Итог вливания/пересортировки. `shift` — на сколько позиций сдвинулась показанная зона
    (L26: вернувшиеся в ACTIVE вещи переезжают из неё в непоказанную); `ids` — колода целиком
    после записи (None — читать из Valkey как есть)."""

    shift: int = 0
    ids: list[int] | None = None
    conflict: bool = False  # CAS не прошёл: колоду пересобрали, позиция курсора устарела
    # Метрики лога пересортировки — пишутся ПОСЛЕ снятия лока колоды (τ по всему хвосту стоит
    # O(n log n), держать им лок незачем; волна D, задержка).
    rerank_log: dict[str, Any] | None = None
    # Курсор решения (волна E): колода переложена под буфер клиента, страница — с `start`;
    # `kept` — карточки клиента, оставленные на экране (с ними страница и есть его буфер).
    replaced: bool = False
    start: int = 0
    kept: tuple[int, ...] = ()
    # Лок не взят за `feed_deck_lock_wait_ms`: второй попыткой ждать его незачем (гейт E, LOW-3).
    lock_busy: bool = False
    # «Похожие», поднятые этой пересортировкой (метка формулы в логе выдачи).
    similar: frozenset[int] = frozenset()


@dataclass
class _Rank:
    """Контекст ранжирования одного запроса: политика + лениво посчитанные профиль/аффинность."""

    policy: DeckPolicy
    profile: LiveProfile | None = None
    affinity: Mapping[str, float] | None = None

    @property
    def v2(self) -> bool:
        return self.policy.live and self.profile is not None and self.profile.enabled


async def _deck_cands(session: AsyncSession, ids: Sequence[int]) -> dict[int, DeckCandidate]:
    """Кандидаты для id колоды (intrinsic, группа, атомик): кэш процесса, промахи — одним
    запросом. Полностью удалённых строк нет — вызывающий держит их на месте хвоста с −∞
    (гидрация их всё равно не отдаст)."""
    out: dict[int, DeckCandidate] = {}
    miss: list[int] = []
    now = time.monotonic()
    for i in set(ids):
        hit = _cand_cache.get(i)
        if hit is not None and now - hit[0] <= _CAND_TTL_SEC:
            out[i] = hit[1]
        else:
            miss.append(i)
    if miss:
        rows = (
            await session.execute(
                select(*_CAND_COLS)
                .join(Category, Category.id == Item.category_id)
                .where(Item.id.in_(miss))
            )
        ).all()
        for c in _cands_of(rows):
            out[c.id] = c
    return out


def _gone(iid: int) -> DeckCandidate:
    return DeckCandidate(id=iid, feed_score=float("-inf"), group_key=None)


async def refresh_tail(
    session: AsyncSession,
    redis: Redis,
    s: Settings,
    *,
    user_id: int,
    scope: Scope,
    unseen_from: int,
    lane: str = LANE_DAROM,
    rank: _Rank | None = None,
    keep: Sequence[int] | None = None,
    served: AbstractSet[int] = frozenset(),
) -> TailRefresh:
    """Граница страницы (§5 + Ф2): под локом линии влить вещи, активированные после метки сборки,
    и — при политике с пересортировкой — пересортировать весь непоказанный хвост по живому
    профилю. Результат пишется ОДНОЙ Lua-CAS-записью по built_at: RENAME-swap пересборки
    (второе устройство) между чтением и записью → запись не проходит, страница идёт по новой
    колоде. Лок не взят за `feed_deck_lock_wait_ms` → страница без вливания и пересортировки.
    Best-effort целиком: сбой не трогает отдачу страницы.

    `keep` — курсор решения (волна E): карточки, которые клиент оставляет на экране. Колода
    перекладывается так: решённое → `keep` → пересортированное всё остальное (включая отданные,
    но не показанные карточки буфера). Граница — по решениям из журнала, а не по позиции курсора:
    порядок на клиенте может разойтись с колодой (свайп во время запроса), и позиционная граница
    тогда теряла бы карточки. Решённое — только после сборки колоды (`deck_born_key`). В `keep`
    идут лишь карточки колоды, которые сервер отдавал (`served`, гейт security волны E): чужие id
    и неотданные вещи колоду не переложат. Ни одной годной карточки `keep` → `replaced=False`,
    колода не тронута (вызывающий идёт обычным путём)."""
    rank = rank or _Rank(policy=DeckPolicy(lane=lane))
    lock = deck_merge_lock_key(user_id, lane)
    token = secrets.token_hex(8)
    try:
        waited = await _lock(redis, lock, token, s.feed_deck_lock_wait_ms)
    except Exception:  # noqa: BLE001 — Valkey хиккап: вливание best-effort
        return TailRefresh()
    if waited is None:
        _log.info(
            "feed-deck lock: user=%s lane=%s deck_merge_lock_wait=%d taken=0",
            user_id,
            lane,
            s.feed_deck_lock_wait_ms,
        )
        return TailRefresh(lock_busy=True)
    try:
        res = await _refresh_locked(
            session,
            redis,
            s,
            user_id=user_id,
            scope=scope,
            unseen_from=unseen_from,
            lane=lane,
            rank=rank,
            lock_wait_ms=waited,
            keep=keep,
            served=served,
        )
    except Exception:  # noqa: BLE001 — вливание/пересортировка не важнее отдачи страницы
        _log.warning("feed-deck: tail refresh failed (user %s)", user_id, exc_info=True)
        return TailRefresh()
    finally:
        try:
            await redis.eval(_UNLOCK, 1, lock, token)  # type: ignore[misc]
        except Exception:  # noqa: BLE001, S110 — TTL лока доснимет сам
            pass
    if res.rerank_log is not None:
        try:
            m = res.rerank_log
            _log.info(
                "feed-deck rerank: user=%s lane=%s mode=%s tail=%d kendall_tau=%.3f "
                "top10_changed=%d staleness=%d rank_ms=%.2f ms=%.2f lock_wait_ms=%.1f seed=%d "
                "similar=%d",
                user_id,
                lane,
                m["mode"],
                len(m["after"]),
                # τ — метрика анализа, не выдачи: на каждой N-й странице (по сиду), на остальных −9
                # («не считали»), чтобы O(n log n) по хвосту не шло в каждую страницу.
                kendall_tau(m["before"], m["after"])
                if m["seed"] % s.feed_rerank_tau_every == 0
                else -9.0,
                m["top_changed"],
                m["staleness"],
                m["rank_ms"],
                m["ms"],
                waited,
                m["seed"],
                len(res.similar),
            )
        except Exception:  # noqa: BLE001 — лог не важнее страницы (гейт D, L-3)
            _log.warning("feed-deck: rerank log failed (user %s)", user_id)
    return res


async def _refresh_locked(
    session: AsyncSession,
    redis: Redis,
    s: Settings,
    *,
    user_id: int,
    scope: Scope,
    unseen_from: int,
    lane: str,
    rank: _Rank,
    lock_wait_ms: float,
    keep: Sequence[int] | None = None,
    served: AbstractSet[int] = frozenset(),
) -> TailRefresh:
    t0 = time.perf_counter()
    key = deck_key(user_id, lane)
    built_key = deck_built_at_key(user_id, lane)
    raw_mark = await redis.get(built_key)
    if raw_mark is None:
        return TailRefresh()  # метки нет — вливать некуда, page-1 пересоберёт
    mark = float(raw_mark)
    new_mark = time.time()  # ДО запроса: активированное во время запроса поймает след. граница
    since = datetime.fromtimestamp(mark, UTC)
    rerank = rank.policy.rerank and rank.profile is not None and rank.profile.enabled
    # Курсор решения — только там, где пересортировка меняет выдачу (живой профиль, не shadow и
    # не холдаут). Иначе колода не трогается, и вызывающий идёт обычным путём по курсору.
    replace_mode = keep is not None and rerank and rank.policy.live
    if keep is not None and not replace_mode:
        return TailRefresh()
    ttl = s.feed_deck_ttl_sec
    deck_ids: list[int] = []
    kept: list[int] = []
    decided: set[int] = set()
    if replace_mode and rank.profile is not None:
        # Курсор решения проверяет, годится ли `keep`, ДО запросов в базу (гейт security E,
        # LOW-2): чужой или устаревший `keep` не должен стоить SQL, после которого всё равно
        # обычный путь.
        raw_born = await redis.get(deck_born_key(user_id, lane))
        if raw_born is None:
            return TailRefresh()  # колода собрана до волны E — метки сборки нет, обычный путь
        deck_ids = [int(x) for x in await redis.lrange(key, 0, -1)]  # type: ignore[misc]
        present = set(deck_ids)
        kept = list(dict.fromkeys(k for k in keep or () if k in present and k in served))
        if not kept:
            return TailRefresh()  # буфер клиента не из этой колоды (пересобрана) — обычный путь
        decided = rank.profile.decided_since(datetime.fromtimestamp(float(raw_born), UTC))
    fresh_rows = (
        await session.execute(
            select(*_CAND_COLS, Item.reactivated_at)
            .join(Category, Category.id == Item.category_id)
            .where(
                *scope,
                # L26: и первая активация, и возврат в ACTIVE (отказ хозяйки, таймаут заявки,
                # ручное одобрение) — вернувшаяся вещь вливается, а не ждёт пересборки.
                or_(Item.activated_at > since, Item.reactivated_at > since),
            )
        )
    ).all()
    if not fresh_rows and not rerank:
        # Боевой путь по умолчанию (v1, флаги Ф2 выключены): вливать нечего, пересортировки нет —
        # колоду целиком не читаем (ревью C2: LRANGE ~300 id на каждой странице был чистой
        # прибавкой к p95). Метка сдвигается, только пока колода жива — иначе её пересоберут.
        if await redis.exists(key):
            await redis.set(built_key, f"{new_mark:.3f}", ex=ttl)
        return TailRefresh()
    if not replace_mode:
        deck_ids = [int(x) for x in await redis.lrange(key, 0, -1)]  # type: ignore[misc]
    if not deck_ids:
        # Ревью 2026-08-28: ключ истёк (пустой LIST в Valkey не существует — пусто значит умер).
        # Запись ниже воскресила бы колоду из одних свежих id — пропускаем, лесенка §6 пересоберёт.
        return TailRefresh()
    expected_len = len(deck_ids)
    changed = False
    shift = 0
    fresh: list[DeckCandidate] = []
    if replace_mode:
        # Курсор решения: решённое после сборки колоды → то, что клиент оставляет на экране →
        # всё остальное, включая отданные, но не показанные карточки его буфера: они
        # возвращаются в пул и встают по профилю на этот момент.
        present = set(deck_ids)
        kept_set = set(kept)
        head = [i for i in deck_ids if i in decided and i not in kept_set] + kept
        tail = [i for i in deck_ids if i not in decided and i not in kept_set]
        fresh = [_cand(r) for r in fresh_rows if r[0] not in present]
        _cache_put(fresh)
    else:
        if fresh_rows:
            # L26 (ревью): вещь, вернувшаяся в ACTIVE, могла остаться в колоде ВЫШЕ курсора —
            # колоду собрали, пока она была ACTIVE, потом её попросили (PENDING_ACCEPTANCE), и
            # гидрация её пропустила. Такие вещи переезжают в непоказанную зону — кроме отданных
            # (H6: они лежат в буфере клиента, повтор = дубль).
            seen_zone = set(deck_ids[:unseen_from])
            back = {
                r[0] for r in fresh_rows if r[0] in seen_zone and r[5] is not None and r[5] > since
            }
            if back:
                back -= await _served_ids(redis, user_id, lane)
            if back:
                deck_ids = [i for i in deck_ids if i not in back]
                shift = len(back)
                unseen_from -= shift
                changed = True
            present = set(deck_ids)
            fresh = [_cand(r) for r in fresh_rows if r[0] not in present]
            _cache_put(fresh)
        head, tail = deck_ids[:unseen_from], deck_ids[unseen_from:]

    rerank_log: dict[str, Any] | None = None
    similar: frozenset[int] = frozenset()
    if fresh or rerank:
        q = quotas_for(s, cold=False)
        ctx_ids = head[-(q.block - 1) :] if q.block > 1 else []
        cands = await _deck_cands(session, [*tail, *ctx_ids])
        for c in fresh:
            cands[c.id] = c
        if rerank or rank.v2:
            # Волна E: скор v2 видит атрибуты вещи (цвет, стиль, пол и размер детской вещи).
            cands = await _with_attrs(session, s, lane, cands)
            fresh = [cands[c.id] for c in fresh]
        tail_c = [cands.get(i) or _gone(i) for i in tail]
        seed = _seed(new_mark)
        if rerank and rank.profile is not None:
            before = [*tail, *(c.id for c in fresh)]
            t_rank = time.perf_counter()
            pool = [*tail_c, *fresh]
            v2 = _v2_scores(rank.profile, pool, seed)
            explore = await _explore_ids(redis, user_id, lane)
            apply = rank.policy.live
            if apply and s.feed_similar:
                similar = await _boost_similar(
                    session, s, rank.profile, pool, v2, since=since, exclude=explore
                )
            new_tail = rerank_tail(
                pool,
                explore_ids=explore,
                start=len(head),
                context=[cands[i] for i in ctx_ids if i in cands],
                scores=v2,
                q=q,
            )
            rank_ms = (time.perf_counter() - t_rank) * 1000.0
            after = [c.id for c in new_tail]
            if apply:
                tail = after
                changed = True
            elif fresh:
                tail = await _insert_fresh(session, redis, s, user_id, rank, tail_c, fresh, seed)
                changed = True
            n_page = page_size(s)
            rerank_log = {
                "mode": "replace" if replace_mode else ("on" if apply else "shadow"),
                "before": before,
                "after": after,
                "top_changed": len(set(after[:n_page]) - set(before[:n_page])),
                # Решений Даром этой линии с прошлого ранжирования: живой профиль их уже загрузил
                # (запросом событий этой же страницы) — отдельный COUNT в базу не нужен.
                "staleness": rank.profile.decisions_since(since),
                "rank_ms": rank_ms,
                "seed": seed,
            }
        else:
            tail = await _insert_fresh(session, redis, s, user_id, rank, tail_c, fresh, seed)
            changed = True
    if rerank_log is not None:
        rerank_log["ms"] = (time.perf_counter() - t0) * 1000.0
    if not changed:
        # Метка сдвигается ВСЕГДА (и при пустом до-запросе) — окно не должно расти.
        await redis.set(built_key, f"{new_mark:.3f}", ex=ttl)
        return TailRefresh(shift=shift, rerank_log=rerank_log)
    new_ids = [*head, *tail]
    ok = await redis.eval(  # type: ignore[misc]
        _CAS_WRITE,
        4,
        key,
        built_key,
        deck_explore_key(user_id, lane),
        deck_scope_sig_key(user_id, lane),
        str(raw_mark),
        str(expected_len),
        f"{new_mark:.3f}",
        str(ttl),
        *[str(i) for i in new_ids],
    )
    if not ok:
        # Колоду пересобрали (второе устройство) или LREM отданного прошёл мимо лока: наша запись
        # устарела. Страница идёт по тому, что лежит в Valkey.
        _log.info(
            "feed-deck lock: user=%s lane=%s cas=conflict ms=%.1f",
            user_id,
            lane,
            (time.perf_counter() - t0) * 1000.0,
        )
        return TailRefresh(conflict=True, rerank_log=rerank_log)
    return TailRefresh(
        shift=shift,
        ids=new_ids,
        rerank_log=rerank_log,
        replaced=replace_mode,
        start=len(head) if replace_mode else 0,
        kept=tuple(kept),
        similar=similar,
    )


async def _boost_similar(
    session: AsyncSession,
    s: Settings,
    prof: LiveProfile,
    pool: Sequence[DeckCandidate],
    scores: dict[int, float],
    *,
    since: datetime,
    exclude: set[int],
) -> frozenset[int]:
    """«Похожие» (M17): лайки и заявки с прошлого ранжирования (новые первыми, не больше
    `feed_similar_n`) — якоря; ближайшие к ним вещи пула получают скор выше всего хвоста, и
    расстановка ставит их первыми, насколько пускают квоты окна. ε-вещи не трогаются: у них своё
    место. Буст разовый — на следующем ранжировании вещь стоит по своему скору."""
    anchor_ids = list(dict.fromkeys(i for ts, i in reversed(prof.darom_likes) if ts > since))
    anchor_ids = anchor_ids[: s.feed_similar_n]
    if not anchor_ids:
        return frozenset()
    feats = await feed_profile.darom_features(session, anchor_ids)
    anchors = [feats[i] for i in anchor_ids if i in feats]
    picked = pick_similar(anchors, pool, scores, n=s.feed_similar_n, exclude=exclude)
    if not picked:
        return frozenset()
    top = max(scores.values(), default=0.0)
    for k, iid in enumerate(picked):
        scores[iid] = top + float(len(picked) - k)
    return frozenset(picked)


async def _insert_fresh(
    session: AsyncSession,
    redis: Redis,
    s: Settings,
    user_id: int,
    rank: _Rank,
    tail: Sequence[DeckCandidate],
    fresh: Sequence[DeckCandidate],
    seed: int,
) -> list[int]:
    """Без пересортировки: свежие вещи встают в непоказанный хвост по своему скору (перед первой
    вещью с меньшим), порядок остального хвоста не трогается (§5)."""
    if rank.v2 and rank.profile is not None:
        scores = _v2_scores(rank.profile, [*tail, *fresh], seed)
    else:
        if rank.affinity is None:
            rank.affinity = await affinity_cached(session, redis, s, user_id)
        aff = rank.affinity
        scores = {c.id: deck_score_v1(s, c, affinity=aff) for c in [*tail, *fresh]}
    out = [(c.id, scores.get(c.id, c.feed_score)) for c in tail]
    for c in fresh:
        sc = scores[c.id]
        idx = next((k for k, (_i, us) in enumerate(out) if us < sc), None)
        if idx is None:
            out.append((c.id, sc))
        else:
            out.insert(idx, (c.id, sc))
    return [i for i, _sc in out]


async def merge_new_items(
    session: AsyncSession,
    redis: Redis,
    s: Settings,
    *,
    user_id: int,
    scope: Scope,
    unseen_from: int,
    lane: str = LANE_DAROM,
) -> int:
    """§5: инкрементальная до-сборка на границе страницы без пересортировки (политика v1).
    Возвращает сдвиг показанной зоны (L26) — вызывающий уменьшает на него свой `start`."""
    res = await refresh_tail(
        session, redis, s, user_id=user_id, scope=scope, unseen_from=unseen_from, lane=lane
    )
    return res.shift


# ── Отдача страницы: лесенка §6 + hydration с добором ───────────────────────────────────────


async def _tail_ids(redis: Redis, user_id: int, start: int, lane: str) -> list[int] | None:
    try:
        raw = await redis.lrange(deck_key(user_id, lane), start, -1)  # type: ignore[misc]
    except Exception:  # noqa: BLE001
        return None
    return [int(x) for x in raw]


async def _explore_ids(redis: Redis, user_id: int, lane: str) -> set[int]:
    raw = await redis.smembers(deck_explore_key(user_id, lane))  # type: ignore[misc]
    return {int(x) for x in raw}


async def _hydrate(
    session: AsyncSession, scope: Scope, ids: Sequence[int], limit: int
) -> list[FeedRow]:
    """§5-инвалидация: страница = следующие id из снапшота → SELECT … AND ACTIVE + все
    анти-джойны + фильтры D-42 (весь scope); выпавшие не отдаются, добор — следующими id до
    limit или конца колоды. Порядок — порядок колоды (IN его не гарантирует). Дедуп seen-сетом
    (ревью 2026-08-28): «дублей нет по построению» держит pure-сборка, но LIST живёт дольше
    сборки — если гонка вливания всё же оставила дубль, до экрана он не доезжает."""
    rows: list[FeedRow] = []
    seen: set[int] = set()
    offset = 0
    chunk_size = max(limit, 20)
    while len(rows) < limit and offset < len(ids):
        chunk = list(ids[offset : offset + chunk_size])
        offset += len(chunk)
        fetched = (
            await session.execute(
                select(Item, Category.name, Category.group_key)
                .join(Category, Category.id == Item.category_id)
                .where(Item.id.in_(chunk), *scope)
            )
        ).all()
        by_id: dict[int, FeedRow] = {item.id: (item, name, group) for item, name, group in fetched}
        for i in chunk:
            if i in seen:
                continue
            seen.add(i)
            row = by_id.get(i)
            if row is not None:
                rows.append(row)
    return rows[:limit]


async def _served_ids(redis: Redis, user_id: int, lane: str) -> set[int]:
    """H6: отданное за последние сутки (последние feed_deck_served_keep id). Хиккап Valkey →
    пусто: хуже станет лишь страховка от дублей, не сама страница."""
    try:
        raw = await redis.lrange(served_key(user_id, lane), 0, -1)  # type: ignore[misc]
    except Exception:  # noqa: BLE001
        return set()
    return {int(x) for x in raw}


async def _drop_from_deck(redis: Redis, user_id: int, lane: str, ids: set[int]) -> None:
    """H6: вынуть отданные id из колоды (LREM). Best-effort: страницу и так чистит `exclude`."""
    try:
        pipe = redis.pipeline(transaction=False)
        for iid in ids:
            pipe.lrem(deck_key(user_id, lane), 0, str(iid))
        await pipe.execute()
    except Exception:  # noqa: BLE001
        _log.warning("feed-deck: served drop failed (user %s)", user_id)


async def _new_impressions(
    redis: Redis,
    s: Settings,
    *,
    user_id: int,
    lane: str,
    ids: Sequence[int],
    reset: bool,
    counted: AbstractSet[int] = frozenset(),
) -> list[int]:
    """Какие карточки страницы впервые отданы в этой сессии колоды (`deck_shown_key`), и отметить
    их. `reset` — полная перезагрузка: счёт заново. `counted` — уже посчитанное показом раньше
    (буфер клиента на замене): флаг курсора включили посреди сессии — множество ещё пустое, а
    эти карточки уже посчитаны (гейт tester E, LOW). Одна транзакция: SMISMEMBER видит состояние
    до SADD страницы. Valkey недоступен — вся страница (как до волны E)."""
    key = deck_shown_key(user_id, lane)
    try:
        pipe = redis.pipeline(transaction=True)
        if reset:
            pipe.delete(key)
        if counted:
            pipe.sadd(key, *[str(i) for i in counted])
        if ids:
            members = [str(i) for i in ids]
            pipe.smismember(key, members)
            pipe.sadd(key, *members)
            pipe.expire(key, s.feed_deck_ttl_sec)
        res = await pipe.execute()
    except Exception:  # noqa: BLE001 — счёт показов не важнее страницы
        return list(ids)
    if not ids:
        return []
    seen = res[int(reset) + int(bool(counted))]
    return [i for i, was in zip(ids, seen, strict=True) if not was]


async def _remember_served(
    redis: Redis, s: Settings, *, user_id: int, lane: str, ids: Sequence[int], reset: bool
) -> None:
    """H6: записать отданную страницу. `reset` — первая страница (полный reload): буфер клиента
    заменён целиком, прежнее отданное к нему больше не относится. Храним не меньше самой
    страницы (limit бывает до 50), TTL — на каждой записи. Best-effort."""
    if not ids and not reset:
        return
    key = served_key(user_id, lane)
    keep = max(s.feed_deck_served_keep, len(ids))
    try:
        pipe = redis.pipeline(transaction=True)
        if reset:
            pipe.delete(key)
        if ids:
            pipe.rpush(key, *[str(i) for i in ids])
            pipe.ltrim(key, -keep, -1)
            pipe.expire(key, s.feed_deck_served_ttl_sec)
        await pipe.execute()
    except Exception:  # noqa: BLE001 — страховка от дублей не важнее отданной страницы
        _log.warning("feed-deck: served write failed (user %s)", user_id)


@dataclass(frozen=True)
class ServedPage:
    """Страница колоды для роутера.

    - `decision` — курсор решения доступен этому запросу (флаг + живой профиль с
      пересортировкой): клиент узнаёт это из заголовка X-Feed-Decision каждой страницы;
    - `replaced` — страница заменяет буфер клиента за его `keep` (X-Feed-Replace);
    - `impression_ids` — что считать показом в intrinsic (None — всю страницу): при курсоре
      решения карточка, уже отданная в этой сессии колоды, второй раз не считается, как бы её ни
      возвращали замены (иначе частые замены занижали бы CTR опущенных вещей)."""

    rows: list[FeedRow]
    decision: bool = False
    replaced: bool = False
    impression_ids: list[int] | None = None


async def serve_page(
    session: AsyncSession,
    redis: Redis,
    s: Settings,
    *,
    user_id: int,
    scope: Scope,
    scope_sig: str = "",
    cursor: int | None,
    limit: int,
    lane: str = LANE_DAROM,
    log: DeckLogCtx | None = None,
    policy: DeckPolicy | None = None,
    keep: Sequence[int] | None = None,
) -> ServedPage | None:
    """Страница deck-ветки по лесенке §6. None = Valkey недоступен → роутер идёт на legacy
    (ступень 5); внутри лесенки 500 не бывает.

    `policy` — v1/v2 и пересортировка (Ф2, `deck_policy`). С пересортировкой каждый запрос по
    курсору пересобирает порядок всего непоказанного хвоста по живому профилю на этот момент.

    `keep` — курсор решения (волна E, FEED_DECISION_CURSOR): карточки, которые клиент оставляет
    на экране; страница тогда — замена всего его буфера за ними, пересортированная с учётом
    решений до этой секунды (`refresh_tail`). Не вышло (колода пересобрана, лок занят, флаг
    выключен) — обычная страница по курсору, `replaced=False`.

    `log` — серверный лог выдачи (Ф1, `feed_log.record_page`): номер страницы считается от сборки
    колоды (свежая сборка сбрасывает счёт), позиция — сквозная среди отданного.

    H6 (аудит 2026-09-25): когда курсор в колоде не найден (ступени 3 и 4), страница идёт с
    позиции 0 колоды МИНУС отданное (`served_key`). Раньше ступень 3 искала курсор в новой
    колоде и продолжала после него: последняя карточка первой страницы почти всегда ε-пин
    (позиция 19), в новой колоде он глубоко — и юзер листал хвост ранжирования, а
    отданные-но-не-свайпнутые карточки из буфера клиента приходили второй раз."""
    policy = policy or DeckPolicy(lane=lane)
    rank = _Rank(policy=policy)
    if policy.needs_profile:
        # Профиль линии на ЭТОТ момент: одна подложка (кэш процесса) + один UNION ALL событий.
        try:
            rank.profile = await feed_profile.live_profile(
                session,
                redis,
                s,
                user_id=user_id,
                lane=taste_lane_of(lane),
                surface=feed_profile.SRC_DAROM,
            )
        except Exception:  # noqa: BLE001 — сбой движка не роняет главный экран (ревью C2)
            # Страница уходит по v1 без пересортировки, и лог выдачи честно пишет v1: строки
            # решений этой страницы не должны числиться за формулой, которая её не собирала.
            _log.warning("feed-deck: live profile failed (user %s) — v1", user_id, exc_info=True)
            policy = DeckPolicy(lane=lane)
            rank = _Rank(policy=policy)
            if log is not None:
                log = replace(
                    log, policy=feed_log.policy_version(feed_log.SURFACE_DAROM, live=False, s=s)
                )
        if log is not None and rank.profile is not None:
            log = replace(log, cold_start_variant=feed_profile.cold_start_label(rank.profile))
    decision = bool(
        s.feed_decision_cursor
        and policy.live
        and policy.rerank
        and rank.profile is not None
        and rank.profile.enabled
    )
    build_profile = rank.profile if rank.v2 else None
    start = 0
    exclude: set[int] = set()
    fresh_ids: list[int] | None = None  # ids только что собранной колоды (вливание не нужно)
    built_prop: float | None = None  # пропенсити ε свежей сборки (лог выдачи)
    swap: TailRefresh | None = None  # замена буфера по курсору решения
    served_before: set[int] = set()  # отданное до замены: годный keep (буфер клиента)
    lock_busy = False  # замене лок не достался — обычная страница без второго ожидания
    if cursor is None:
        # Ступень 1: полный reload → свежая колода (RENAME-swap поверх старой). Троттлинг
        # пересборок (feed_deck_min_rebuild_sec, дефолт 0 = выкл) — рычаг на refresh-спам.
        throttled = False
        if s.feed_deck_min_rebuild_sec > 0:
            try:
                raw = await redis.get(deck_built_at_key(user_id, lane))
                throttled = (
                    raw is not None
                    and time.time() - float(raw) < s.feed_deck_min_rebuild_sec
                    and bool(await redis.exists(deck_key(user_id, lane)))
                )
            except Exception:  # noqa: BLE001
                return None
        if throttled:
            # Колода та же, но буфер клиента новый: всё, что в ней решено до этой минуты, скоуп
            # и так не отдаст, а вернувшееся из «Мимо» должно снова считаться нерешённым (гейт
            # tester E). Best-effort: без метки курсор решения просто не включится.
            try:
                await redis.set(
                    deck_born_key(user_id, lane), f"{time.time():.3f}", ex=s.feed_deck_ttl_sec
                )
            except Exception:  # noqa: BLE001, S110
                pass
        else:
            built = await build_snapshot(
                session,
                redis,
                s,
                user_id=user_id,
                scope=scope,
                scope_sig=scope_sig,
                lane=lane,
                profile=build_profile,
            )
            if built is None:
                return None
            fresh_ids = built.ids
            built_prop = built.explore_propensity
    else:
        try:
            # Ревью 2026-08-28: колода одна на юзера, а фильтры — per-запросные. Подпись скоупа
            # не совпала (второе устройство пересобрало колоду под другие фильтры) → это
            # ступень 3, а не гидрация чужой колоды в пустоту («Пока всё» при живом стоке).
            sig_ok = (await redis.get(deck_scope_sig_key(user_id, lane))) == scope_sig
            pos = (
                await redis.lpos(deck_key(user_id, lane), str(cursor))  # type: ignore[misc]
                if sig_ok
                else None
            )
            alive = sig_ok and (
                pos is not None or bool(await redis.exists(deck_key(user_id, lane)))
            )
        except Exception:  # noqa: BLE001
            return None
        if decision and keep and alive:
            # Курсор решения: граница — по решениям журнала, а не по позиции курсора, поэтому
            # ступени 3–4 (вынуть отданное) сюда не идут: отданное и есть буфер, который меняем.
            served_before = await _served_ids(redis, user_id, lane)
            res = await refresh_tail(
                session,
                redis,
                s,
                user_id=user_id,
                scope=scope,
                unseen_from=0,
                lane=lane,
                rank=rank,
                keep=keep,
                served=served_before,
            )
            if res.replaced and res.ids is not None:
                swap = res
            lock_busy = res.lock_busy
        if swap is None and pos is not None:
            start = int(pos) + 1  # ступень 2: ключ жив, id найден → продолжение
        elif swap is None:
            if not alive:
                # Ступень 3: ключ протух / Valkey рестартнул / скоуп чужой → пересборка.
                built = await build_snapshot(
                    session,
                    redis,
                    s,
                    user_id=user_id,
                    scope=scope,
                    scope_sig=scope_sig,
                    lane=lane,
                    profile=build_profile,
                )
                if built is None:
                    return None
                fresh_ids = built.ids
                built_prop = built.explore_propensity
            # Ступени 3 и 4 (колода жива, но курсорной вещи в ней нет): верх колоды без
            # отданного — первая карточка = лучшая из ещё не отданных, дублей нет.
            exclude = await _served_ids(redis, user_id, lane)
            if exclude:
                # Ревью H6: отданное вынимается из самой колоды, а не только из этой страницы.
                # Иначе отданная карточка с низким скором (ε-пин прошлой страницы) лежит глубже
                # и приходит страницей-двумя позже — при потерянном ack свайпа это дубль.
                await _drop_from_deck(redis, user_id, lane, exclude)
                if fresh_ids is not None:
                    fresh_ids = [i for i in fresh_ids if i not in exclude]
    similar: frozenset[int] = frozenset()
    if swap is not None and swap.ids is not None:
        start = swap.start
        tail: list[int] | None = swap.ids[start:]
        similar = swap.similar
    elif fresh_ids is None and lock_busy:
        # Замене лок не достался (второе устройство держит колоду): второй раз его не ждём —
        # страница по курсору как есть, без вливания и пересортировки (гейт tester E, LOW-3).
        tail = await _tail_ids(redis, user_id, start, lane)
    elif fresh_ids is None:
        # Живём по существующему снапшоту → на границе страницы вливаем новые вещи (§5) и, по
        # политике, пересортировываем непоказанный хвост по живому профилю (Ф2).
        refreshed = await refresh_tail(
            session,
            redis,
            s,
            user_id=user_id,
            scope=scope,
            unseen_from=start,
            lane=lane,
            rank=rank,
        )
        start -= refreshed.shift
        similar = refreshed.similar
        if refreshed.conflict and cursor is not None:
            # Колоду пересобрали между нашим чтением и записью (второе устройство): позиция
            # курсора считана по старой. Ищем курсор в новой; нет его — ступень 4 (верх минус
            # отданное).
            try:
                pos = await redis.lpos(deck_key(user_id, lane), str(cursor))  # type: ignore[misc]
            except Exception:  # noqa: BLE001
                return None
            if pos is not None:
                start = int(pos) + 1
            else:
                start = 0
                exclude = await _served_ids(redis, user_id, lane)
        if refreshed.ids is not None:
            tail = refreshed.ids[start:]
        else:
            tail = await _tail_ids(redis, user_id, start, lane)
    else:
        tail = fresh_ids[start:]
    if tail is None:
        return None
    if exclude:
        tail = [i for i in tail if i not in exclude]
    # Sliding TTL на каждой отданной странице (§5). Best-effort: страница уже на руках.
    try:
        pipe = redis.pipeline(transaction=False)
        for key in (
            deck_key(user_id, lane),
            deck_explore_key(user_id, lane),
            deck_built_at_key(user_id, lane),
            deck_born_key(user_id, lane),
            deck_scope_sig_key(user_id, lane),
        ):
            pipe.expire(key, s.feed_deck_ttl_sec)
        await pipe.execute()
    except Exception:  # noqa: BLE001, S110 — продление TTL не важнее отдачи страницы
        pass
    rows = await _hydrate(session, scope, tail, limit)
    page_ids = [item.id for item, _n, _g in rows]
    impression_ids: list[int] | None = None
    if decision:
        # С курсором решения одну карточку отдают не раз: показ — один на сессию колоды (гейт
        # tester E, MEDIUM). Без него повторов нет, и лишний запрос в Valkey ни к чему.
        impression_ids = await _new_impressions(
            redis,
            s,
            user_id=user_id,
            lane=lane,
            ids=page_ids,
            reset=cursor is None,
            counted=served_before,
        )
    if swap is not None:
        # Отданное после замены — ровно буфер клиента: оставленное на экране и эта страница.
        # Выброшенные карточки он не видел, и ступени 3–4 не должны их прятать (гейт tester E,
        # LOW-5). Дедуп дублей у клиентов с курсором решения свой, а старые keep не шлют.
        await _remember_served(
            redis, s, user_id=user_id, lane=lane, ids=[*swap.kept, *page_ids], reset=True
        )
    else:
        await _remember_served(
            redis, s, user_id=user_id, lane=lane, ids=page_ids, reset=cursor is None
        )
    if log is not None:
        # ε по карточке ставит свайп (SISMEMBER по ε-набору колоды) — здесь поле пустое.
        # «Похожие» пишутся своей меткой формулы: доля лайков у вставок против ранжированных
        # слотов считается по журналу решений (приёмка M17).
        sim_policy = f"{log.policy}+sim"[:24]
        await feed_log.record_page(
            redis,
            s,
            user_id=user_id,
            stream=lane,
            ids=page_ids,
            reset=built_prop is not None,
            variant=log.variant,
            policy=log.policy,
            explore_propensity=built_prop,
            cold_start_variant=log.cold_start_variant,
            policy_by_id={i: sim_policy for i in page_ids if i in similar} or None,
            position_start=start if swap is not None else None,
        )
    return ServedPage(
        rows=rows,
        decision=decision,
        replaced=swap is not None,
        impression_ids=impression_ids,
    )


# ── Обогащение сигнала при ack свайпа (§12 пп.1-2) ─────────────────────────────────────────


async def swipe_deck_marks(
    redis: Redis, *, user_id: int, item_id: int, lanes: Sequence[str] = (LANE_DAROM,)
) -> tuple[int | None, bool | None]:
    """§12: (deck_position, explore) для строки item_interactions — сервер, одним LPOS в момент
    ack (вещь ещё в снапшоте) + SISMEMBER по ε-набору. Пара осмысленна вместе: нет позиции
    (колода протухла/вещь влита не была) → оба NULL. Best-effort: хиккап Valkey → NULL.

    `lanes` — в каком порядке искать колоду: свайп не знает, из какого режима отдана карточка
    (детская вещь бывает и во взрослой колоде под явным фильтром групп), первая найденная пара
    и есть показ.

    Осознанный шум (ревью 2026-08-28, accepted-risk, НЕ чинить): LPOS/SISMEMBER идут по
    ТЕКУЩЕМУ состоянию ключей — если между показом карточки и ack колода пересобрана
    (RENAME-swap page-1 второго устройства), пара берётся уже из НОВОЙ колоды и может не
    совпадать с показанным. Пересортировка хвоста (Ф2) этот шум не добавляет: она трогает только
    непоказанную зону, а отданная карточка стоит в показанной."""
    try:
        for lane in lanes:
            pos = await redis.lpos(deck_key(user_id, lane), str(item_id))  # type: ignore[misc]
            if pos is None:
                continue
            explore = bool(
                await redis.sismember(deck_explore_key(user_id, lane), str(item_id))  # type: ignore[misc]
            )
            return int(pos), explore
        return None, None
    except Exception:  # noqa: BLE001 — телеметрия не важнее свайпа
        _log.warning("feed-deck: swipe deck-marks failed (user %s, item %s)", user_id, item_id)
        return None, None


async def forget(redis: Redis, user_id: int) -> None:
    """Удаление аккаунта: колоды обеих линий, отданное и кэш аффинности — сразу, не по TTL
    (отданное — это какие вещи ей показывали). Best-effort."""
    keys = [affinity_key(user_id), sess_key(user_id)]
    for lane in (LANE_DAROM, LANE_KIDS):
        keys += [
            deck_key(user_id, lane),
            deck_tmp_key(user_id, lane),
            deck_explore_key(user_id, lane),
            deck_built_at_key(user_id, lane),
            deck_born_key(user_id, lane),
            deck_shown_key(user_id, lane),
            deck_scope_sig_key(user_id, lane),
            served_key(user_id, lane),
        ]
    try:
        await redis.delete(*keys)
    except Exception:  # noqa: BLE001
        _log.warning("feed-deck: forget failed (user %s)", user_id)


__all__ = [  # noqa: RUF022 — сгруппировано по слоям, не по алфавиту
    "FeedRow",
    "DeckCandidate",
    "BuiltDeck",
    "BuildResult",
    "DeckLogCtx",
    "DeckPolicy",
    "Quotas",
    "TailRefresh",
    "ServedPage",
    "deck_key",
    "deck_tmp_key",
    "deck_explore_key",
    "deck_built_at_key",
    "deck_born_key",
    "deck_shown_key",
    "deck_scope_sig_key",
    "deck_merge_lock_key",
    "sess_key",
    "affinity_key",
    "served_key",
    "lane_of",
    "taste_lane_of",
    "page_size",
    "LANE_DAROM",
    "LANE_KIDS",
    "deck_score",
    "deck_score_v1",
    "deck_policy",
    "explore_pin_positions",
    "quotas_for",
    "arrange",
    "pin_slots",
    "build_deck",
    "rerank_tail",
    "pick_similar",
    "kendall_tau",
    "affinity_by_group",
    "affinity_cached",
    "invalidate_affinity",
    "build_metrics_line",
    "build_snapshot",
    "refresh_tail",
    "merge_new_items",
    "serve_page",
    "swipe_deck_marks",
    "forget",
    "reset_caches",
]
