"""feed_deck — персональная колода ленты (docs/architecture/feed-deck-spec.md).

Read-path-пивот «не скрывать — сортировать» (feed-signals.md §12.6): колода = снапшот
отсортированного под юзера списка id на сессию (Valkey LIST, sliding TTL), пагинация — по
снапшоту через LPOS по прежнему id-курсору (контракт клиента не меняется, §6).

Слои файла:
- pure-часть (`deck_score`, `build_deck`, `explore_pin_positions`) — детерминированная сборка
  колоды из уже добытых кандидатов; ни БД, ни Valkey (§9 фаза 0);
- оркестрация (`build_snapshot`, `serve_page`, `merge_new_items`) — кандидат-запросы,
  снапшот с RENAME-swap, лесенка деградации §6; Valkey-шаги best-effort: недоступный
  Valkey → `None` → роутер честно падает на legacy-ветку (§6 п.5), не 500;
- аффинность Слоя 4 (переехала из api/items.py — общая механика legacy-персонализации и
  слагаемого колоды §3) и сессионный буст §12.4 сигналов (за флагом, дефолт OFF).

Инвариант спеки: intrinsic `Item.feed_score` здесь ТОЛЬКО читается (писатель — 5-мин крон);
снапшот хранит голые id без скоров (poison-field-дисциплина, §5).
"""

from __future__ import annotations

import hashlib
import json
import logging
import math
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from redis.asyncio import Redis
from sqlalchemy import ColumnElement, func, or_, select, union_all
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.models.category import Category
from app.models.deal import Deal
from app.models.enums import DealCancelReason, DealStatus, ItemCondition
from app.models.favorite import Favorite
from app.models.item import Item
from app.services import feed_log

_log = logging.getLogger(__name__)

_KIDS_GROUP = "KIDS"

# Строка ленты — та же форма кортежа, что у legacy-веток api/items.py: роутер после любой ветки
# работает с одним и тем же материалом.
FeedRow = tuple[Item, str, str | None]


# ── Valkey-ключи (§5) ───────────────────────────────────────────────────────────────────────


def deck_key(user_id: int) -> str:
    """LIST id колоды — один на юзера (не на устройство, §5 «два устройства»)."""
    return f"feed:deck:{user_id}"


def deck_tmp_key(user_id: int) -> str:
    """Сборка во временный ключ + RENAME — атомарная подмена (прецедент impressions-swap)."""
    return f"feed:deck:tmp:{user_id}"


def deck_explore_key(user_id: int) -> str:
    """SET id ε-вещей ТЕКУЩЕЙ колоды (§4/§12 п.1) — метка explore при ack свайпа. Тот же TTL,
    что у снапшота: пара (deck_position, explore) осмысленна только пока жива сама колода."""
    return f"feed:deck:explore:{user_id}"


def deck_built_at_key(user_id: int) -> str:
    """Unix-метка времени сборки — окно рантайм-вливания новых вещей (§5)."""
    return f"feed:deck:built_at:{user_id}"


def deck_scope_sig_key(user_id: int) -> str:
    """Подпись скоупа, под который собрана колода (ревью 2026-08-28, последняя находка):
    снапшот ОДИН на юзера, а фильтры — per-запросные. Второе устройство с другими фильтрами
    обязано получить пересборку под свой скоуп, а не гидрацию чужой колоды в пустоту
    («Пока всё» при живом стоке). Несовпадение подписи = ступень 3 лесенки §6."""
    return f"feed:deck:scope:{user_id}"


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


def deck_merge_lock_key(user_id: int) -> str:
    """Лок рантайм-вливания (ревью 2026-08-28): merge_new_items — check-then-act без атомарности
    (LRANGE-чек присутствия и LINSERT разделены десятками мс DB-запросов), и два конкурентных
    merge одного юзера (два устройства на границе страницы) вставляли одну свежую вещь дважды —
    ломая инвариант «дублей нет» (§5/§9). SET NX EX: не взял лок → merge просто пропускается
    (вещи придут следующей границей); TTL страхует от упавшего держателя."""
    return f"feed:deck:merge:{user_id}"


def served_key(user_id: int, lane: str) -> str:
    """H6: LIST последних отданных id (feed_deck_served_keep, TTL feed_deck_served_ttl_sec) —
    на линию ленты, а не на колоду: колода протухает за 30 мин, а буфер клиента живёт, пока
    приложение в памяти. Нужен ступеням 3–4 лесенки: «с позиции 0 минус отданное»."""
    return f"feed:served:{user_id}:{lane}"


#: Линии колоды Даром для served-набора (H6). Детский режим — своя линия: у него свой буфер
#: на клиенте, и смешивать отданное двух режимов нельзя.
LANE_DAROM = "darom"
LANE_KIDS = "kids"


def lane_of(groups: Sequence[str] | None) -> str:
    return LANE_KIDS if groups is not None and list(groups) == ["KIDS"] else LANE_DAROM


def affinity_key(user_id: int) -> str:
    return f"feed:affinity:{user_id}"


def sess_key(user_id: int) -> str:
    """Hash group_key → «score|unix_ts» — эфемерное сессионное намерение (§12.4 сигналов)."""
    return f"feed:sess:{user_id}"


# ── Pure-часть: скоринг и сборка (§3, §4) ───────────────────────────────────────────────────


@dataclass(frozen=True)
class DeckCandidate:
    """Минимум, который нужен сборке: id + intrinsic + группа (+ condition для FAIR-метрики)."""

    id: int
    feed_score: float
    group_key: str | None
    condition: ItemCondition | None = None


def deck_score_v1(
    s: Settings,
    c: DeckCandidate,
    *,
    affinity: Mapping[str, float],
    session_boost: Mapping[str, float] | None = None,
) -> float:
    """Формула §3: deck_score = intrinsic + персональные слагаемые. intrinsic READ-ONLY.

    v1 — формула до движка Ф2 (план ленты 2026-09-25): остаётся нетронутой как контроль
    холдаута и удаляется после закрытия эксперимента. `deck_score` ниже — её рабочее имя."""
    score = c.feed_score
    # Слой 4: аффинность по группе (норм. 0..1, топ-группа = 1.0) × feed_w_pers. Апгрейд на
    # атомики с Beta-сжатием к группе — фаза 4 (§13.1 сигналов), не эта волна.
    score += s.feed_w_pers * affinity.get(c.group_key or "", 0.0)
    # + w_attr · attr_match — атрибутный вкус (§13.3 сигналов): данных ещё нет, honest-zero.
    #   Точка подключения фазы 4 — слагаемым ровно здесь.
    if session_boost:
        eff = session_boost.get(c.group_key or "")
        if eff is not None:
            # §12.4: + w_sess · clamp(eff/6, −0.5, 1.0); сам буст живёт за feed_sess_enabled —
            # выключенный флаг даёт пустой session_boost, слагаемое исчезает.
            score += s.feed_w_sess * min(max(eff / 6.0, -0.5), 1.0)
    # − w_anti · fast_left_rate[group] — анти-аффинность по быстрым left (§13.2 сигналов):
    #   фаза 4, honest-zero. ЕДИНСТВЕННЫЙ канал негатива: явный мьют «не моё» отменён владельцем
    #   2026-08-28 («алгоритм не должен добавлять новых действий юзеру: если он постоянно
    #   свайпает влево юбки, то ему не нравятся юбки») — негатив только поведенческий.
    return score


#: Рабочее имя формулы колоды. Холдаут Ф2 будет выбирать между v1 и v2 здесь.
deck_score = deck_score_v1

#: Страница клиента (`GET /items/feed`, limit по умолчанию) — единица «минимум 1 ε на страницу».
_PAGE = 20


def explore_pin_positions(s: Settings, deck_len: int | None = None) -> list[int]:
    """§4: принудительные ε-слоты — позиции 5, 12, 19, … (шаг ⌈1/ε⌉ = 7 при ε = 0.15,
    сегодняшняя плотность 3/20 сохраняется). Формула start = step − 2 воспроизводит ряд спеки
    для любого шага ≥ 2.

    L10 (аудит 2026-09-25): пины идут на всю глубину колоды (`feed_deck_explore_depth = 0`), а
    не до 60, и шаг не шире страницы — при любом ε на каждой странице есть хотя бы один слот.
    Глубина не меньше одной страницы: у короткой колоды лишние пины клэмпятся в её конец."""
    if s.feed_explore_epsilon <= 0:
        return []
    step = min(max(math.ceil(1.0 / s.feed_explore_epsilon), 2), _PAGE)
    if s.feed_deck_explore_depth > 0:
        depth = s.feed_deck_explore_depth
    else:
        depth = max(deck_len or 0, _PAGE)
    return list(range(max(step - 2, 0), depth, step))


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
    affinity: Mapping[str, float],
    explore: Sequence[DeckCandidate] = (),
    session_boost: Mapping[str, float] | None = None,
) -> BuiltDeck:
    """Pure-сборка (§9 фаза 0): сортировка по deck_score + ε-пины перестановкой.

    Ничего не выкидывает: len(deck) == len(candidates ∪ explore) — «не скрывать — сортировать»
    (§12.6). ε-кандидаты, не попавшие в кэп (из полного пула), ВЛИВАЮТСЯ в снапшот (§2 п.1);
    пины — перестановка членов, поэтому дублей нет по построению (§4)."""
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

    def _score(c: DeckCandidate) -> float:
        return deck_score(s, c, affinity=affinity, session_boost=session_boost)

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
    placed.sort(key=lambda pc: pc[0])
    pinned = [c for _pos, c in placed]
    if placed:
        rest = [c for c in ordered if c.id not in used]
        # Вставка по возрастающим абсолютным позициям даёт ровно индексы 5, 12, 19, … в итоге.
        for pos, c in placed:
            rest.insert(min(pos, len(rest)), c)
        ordered = rest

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


# ── Аффинность Слоя 4 (переехала из api/items.py — общая для legacy и колоды) ──────────────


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


# ── Сессионный буст (feed-signals §12.4, за флагом feed_sess_enabled, дефолт OFF) ──────────

# События §12.4. Классификация «быстрый left» идёт по dwell_ms НА ЗАПИСИ (так §12.4 определяет
# само событие); файрвол «читает только outcome × group_key» — про хранимое и читаемое в
# ранжирование: в hash лежат ТОЛЬКО group_key → счёт, никакой телеметрии.
SESS_FAVORITE_DELTA = 2.0
SESS_REQUEST_DELTA = 4.0
SESS_FAST_LEFT_DELTA = -1.0
SESS_FAST_LEFT_MS = 1200  # «быстрый left (<1.2с)» — §12.4
_SESS_CLAMP_MIN, _SESS_CLAMP_MAX = -6.0, 8.0  # клэмп [−6, +8] — §12.4
_SESS_DECAY_HALFLIFE_MIN = 15.0  # lazy-decay 2^(−Δмин/15) на чтении — §12.4


def _sess_decayed(value: float, then: float, now: float) -> float:
    return float(value * 2.0 ** (-max(now - then, 0.0) / 60.0 / _SESS_DECAY_HALFLIFE_MIN))


async def session_bump_for_item(
    session: AsyncSession,
    redis: Redis,
    s: Settings,
    *,
    user_id: int,
    item_id: int,
    delta: float,
) -> None:
    """§12.4: событие сессии (favorite +2 / заявка +4 / быстрый left −1) → hash по group_key.
    За флагом (OFF → no-op, ни запроса, ни ключа); best-effort целиком — эфемерная функция
    ленты не важнее бизнес-действия, в чьей транзакции нас позвали."""
    if not s.feed_sess_enabled:
        return
    try:
        group = await session.scalar(
            select(Category.group_key)
            .join(Item, Item.category_id == Category.id)
            .where(Item.id == item_id)
        )
        if not group:
            return
        await session_bump_group(redis, s, user_id=user_id, group=group, delta=delta)
    except Exception:  # noqa: BLE001 — сигнал не важнее свайпа/заявки
        _log.warning("feed-deck: session bump failed (user %s)", user_id)


async def session_bump_group(
    redis: Redis, s: Settings, *, user_id: int, group: str, delta: float
) -> None:
    """Сам hash-бамп по уже известной группе. Вынесен из `session_bump_for_item` 23.09, когда
    сессионное намерение начала писать и лента магазинов (`shop_service`): у товара группа
    берётся иначе (по `category_key`), а арифметика клэмпа, затухания и TTL обязана быть одной
    — иначе два писателя одного hash'а разъехались бы на первом же правиле. Гейт по флагу — у
    вызывающих; исключения — тоже их (best-effort решает тот, кто знает контекст)."""
    key = sess_key(user_id)
    now = time.time()
    value = 0.0
    raw = await redis.hget(key, group)  # type: ignore[misc]
    if raw:
        try:
            prev, ts = str(raw).split("|", 1)
            value = _sess_decayed(float(prev), float(ts), now)
        except ValueError:
            value = 0.0  # битое поле — начинаем группу заново
    value = min(max(value + delta, _SESS_CLAMP_MIN), _SESS_CLAMP_MAX)
    pipe = redis.pipeline(transaction=False)
    pipe.hset(key, group, f"{value:.4f}|{now:.3f}")
    pipe.expire(key, s.feed_sess_ttl_sec)  # sliding 30 мин (клэмп legal-черновиком, config)
    await pipe.execute()


async def session_boost(redis: Redis, s: Settings, *, user_id: int) -> dict[str, float]:
    """Чтение сессионного намерения в сборку: group_key → eff (после lazy-decay).
    Флаг OFF или хиккап Valkey → {} — слагаемое §3 просто исчезает."""
    if not s.feed_sess_enabled:
        return {}
    try:
        raw: dict[str, str] = await redis.hgetall(sess_key(user_id))  # type: ignore[misc]
    except Exception:  # noqa: BLE001
        return {}
    now = time.time()
    out: dict[str, float] = {}
    for group, packed in raw.items():
        try:
            prev, ts = packed.split("|", 1)
            out[group] = _sess_decayed(float(prev), float(ts), now)
        except ValueError:
            continue
    return out


# ── Оркестрация: сборка снапшота (§5) ───────────────────────────────────────────────────────

Scope = Sequence[ColumnElement[bool]]


async def _candidates(session: AsyncSession, s: Settings, scope: Scope) -> list[DeckCandidate]:
    """§2: кандидат-пул = intrinsic-топ по кэпу (0 = весь пул; на альфе кэп не-binding)."""
    stmt = (
        select(Item.id, Item.feed_score, Category.group_key, Item.condition)
        .join(Category, Category.id == Item.category_id)
        .where(*scope)
        .order_by(Item.feed_score.desc(), Item.id.desc())
    )
    if s.feed_deck_candidate_cap > 0:
        stmt = stmt.limit(s.feed_deck_candidate_cap)
    rows = (await session.execute(stmt)).all()
    return [DeckCandidate(id=r[0], feed_score=r[1], group_key=r[2], condition=r[3]) for r in rows]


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
            select(Item.id, Item.feed_score, Category.group_key, Item.condition)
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
                r = rows[k]
                out.append(DeckCandidate(id=r[0], feed_score=r[1], group_key=r[2], condition=r[3]))
    return out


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
    холдаута, метка формулы и вариант холодного старта. Считает роутер — у него человек."""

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
) -> BuildResult | None:
    """Собрать колоду и записать снапшот (RENAME-swap, §5). None — Valkey недоступен
    (сборка не сохранилась → роутер уходит на legacy, §6 п.5).

    `log_metrics=False` — только для shadow-ветки `api/items.py`: она печатает СВОЮ строку
    того же формата плюс overlap@20, и без этого гашения на одну сборку выходило бы две
    строки метрик (правка 2026-09-01)."""
    t0 = time.perf_counter()
    mark = time.time()  # метка сборки берётся ДО кандидат-запроса — окно вливания без дыр (§5)
    candidates = await _candidates(session, s, scope)
    pins = explore_pin_positions(s, deck_len=len(candidates))
    # L10: верх по intrinsic (не больше половины пула — иначе на альфе ε исчезла бы совсем)
    # в ε-кандидаты не попадает. `_candidates` уже отсортирован по intrinsic.
    skip_top = min(max(s.feed_deck_explore_skip_top, 0), len(candidates) // 2)
    explore = await _explore_candidates(
        session, s, scope, len(pins), exclude=[c.id for c in candidates[:skip_top]]
    )
    affinity = await affinity_cached(session, redis, s, user_id)
    boost = await session_boost(redis, s, user_id=user_id)
    deck = build_deck(s, candidates, affinity=affinity, explore=explore, session_boost=boost)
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
        tmp = deck_tmp_key(user_id)
        pipe = redis.pipeline(transaction=True)
        pipe.delete(tmp)
        if deck.ids:
            pipe.rpush(tmp, *[str(i) for i in deck.ids])
            pipe.rename(tmp, deck_key(user_id))  # атомарная подмена — пагинация соседа цела
            pipe.expire(deck_key(user_id), s.feed_deck_ttl_sec)
        else:
            pipe.delete(deck_key(user_id))  # пустой пул — нечего отдавать и нечего RENAME'ить
        pipe.delete(deck_explore_key(user_id))
        if deck.explore_ids:
            pipe.sadd(deck_explore_key(user_id), *[str(i) for i in deck.explore_ids])
            pipe.expire(deck_explore_key(user_id), s.feed_deck_ttl_sec)
        pipe.set(deck_built_at_key(user_id), f"{mark:.3f}", ex=s.feed_deck_ttl_sec)
        pipe.set(deck_scope_sig_key(user_id), scope_sig, ex=s.feed_deck_ttl_sec)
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


# ── Рантайм-вливание новых вещей (§5, owner 2026-08-28) ─────────────────────────────────────


async def _scored_ids(
    session: AsyncSession,
    s: Settings,
    ids: Sequence[int],
    *,
    affinity: Mapping[str, float],
    boost: Mapping[str, float],
) -> list[tuple[int, float]]:
    """deck_score для живущих в снапшоте id (в порядке деки). Полностью удалённые строки
    пропускаются — пивотом не станут, hydration их всё равно не отдаст."""
    if not ids:
        return []
    rows = (
        await session.execute(
            select(Item.id, Item.feed_score, Category.group_key)
            .join(Category, Category.id == Item.category_id)
            .where(Item.id.in_(ids))
        )
    ).all()
    by_id = {r[0]: r for r in rows}
    out: list[tuple[int, float]] = []
    for i in ids:
        r = by_id.get(i)
        if r is None:
            continue
        cand = DeckCandidate(id=i, feed_score=r[1], group_key=r[2])
        out.append((i, deck_score(s, cand, affinity=affinity, session_boost=boost)))
    return out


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
    """§5: инкрементальная до-сборка на границе страницы — вещи, активированные после метки
    сборки (на альфе — единицы строк), скорятся персонально и LINSERT'ятся в НЕПОКАЗАННУЮ зону
    (глубже курсора) по своему скору; метка сдвигается. Дублей нет: вставка только глубже
    курсора + чек присутствия в колоде ПОД ЛОКОМ (`deck_merge_lock_key`, ревью 2026-08-28) —
    конкурентный merge второго устройства пропускается, а не гоняется с этим. Изменившиеся
    intrinsic УЖЕ РОЗДАННЫХ позиций ждут пересборки (≤ TTL). Best-effort целиком: сбой
    вливания (и невзятый лок) не трогает отдачу страницы.

    Возвращает, на сколько позиций сдвинулась показанная зона (L26: вернувшиеся в ACTIVE вещи
    переезжают из неё в непоказанную) — вызывающий уменьшает на это свой `start`."""
    lock = deck_merge_lock_key(user_id)
    try:
        if not await redis.set(lock, "1", nx=True, ex=5):
            return 0  # конкурентный merge уже в полёте — его вставки покроют это же окно
    except Exception:  # noqa: BLE001 — Valkey хиккап: вливание best-effort
        return 0
    try:
        return await _merge_new_items_locked(
            session, redis, s, user_id=user_id, scope=scope, unseen_from=unseen_from, lane=lane
        )
    finally:
        try:
            await redis.delete(lock)
        except Exception:  # noqa: BLE001, S110 — TTL лока доснимет сам
            pass


async def _merge_new_items_locked(
    session: AsyncSession,
    redis: Redis,
    s: Settings,
    *,
    user_id: int,
    scope: Scope,
    unseen_from: int,
    lane: str = LANE_DAROM,
) -> int:
    """Тело merge — только под локом `deck_merge_lock_key` (см. merge_new_items). Возвращает
    сдвиг показанной зоны (число вещей, переехавших из неё в непоказанную)."""
    shift = 0
    try:
        raw = await redis.get(deck_built_at_key(user_id))
        if raw is None or not await redis.exists(deck_key(user_id)):
            return 0  # метки/колоды нет — вливать некуда, page-1 пересоберёт
        mark = float(raw)
    except Exception:  # noqa: BLE001
        return 0
    new_mark = time.time()  # ДО запроса: активированное во время запроса поймает след. граница
    since = datetime.fromtimestamp(mark, UTC)
    fresh_rows = (
        await session.execute(
            select(Item.id, Item.feed_score, Category.group_key, Item.reactivated_at)
            .join(Category, Category.id == Item.category_id)
            .where(
                *scope,
                # L26: и первая активация, и возврат в ACTIVE (отказ хозяйки, таймаут заявки,
                # ручное одобрение) — вернувшаяся вещь вливается, а не ждёт пересборки.
                or_(Item.activated_at > since, Item.reactivated_at > since),
            )
        )
    ).all()
    try:
        key = deck_key(user_id)
        if fresh_rows:
            deck_ids = [int(x) for x in await redis.lrange(key, 0, -1)]  # type: ignore[misc]
            if not deck_ids:
                # Ревью 2026-08-28: ключ истёк между гардом выше и LRANGE (пустой LIST в Valkey
                # не существует — пусто значит умер). RPUSH ниже воскресил бы колоду из одних
                # свежих id — пропускаем, лесенка §6 пересоберёт её честно.
                return 0
            # L26 (ревью): вещь, вернувшаяся в ACTIVE, могла остаться в колоде ВЫШЕ курсора —
            # колоду собрали, пока она была ACTIVE, потом её попросили (PENDING_ACCEPTANCE), и
            # гидрация её пропустила. Чек присутствия ниже не пускал её назад до пересборки.
            # Такие вещи переезжают в непоказанную зону — кроме отданных (H6: они лежат в
            # буфере клиента, повтор = дубль).
            seen_zone = set(deck_ids[:unseen_from])
            back = {
                r[0] for r in fresh_rows if r[0] in seen_zone and r[3] is not None and r[3] > since
            }
            if back:
                back -= await _served_ids(redis, user_id, lane)
            if back:
                pipe = redis.pipeline(transaction=False)
                for iid in back:
                    pipe.lrem(key, 0, str(iid))
                await pipe.execute()
                shift = len(back)
                deck_ids = [i for i in deck_ids if i not in back]
                unseen_from -= shift
            present = set(deck_ids)
            fresh = [r for r in fresh_rows if r[0] not in present]
            if fresh:
                affinity = await affinity_cached(session, redis, s, user_id)
                boost = await session_boost(redis, s, user_id=user_id)
                # Скоры непоказанной зоны — чтобы найти место вставки (снапшот скоров не хранит).
                unseen = await _scored_ids(
                    session, s, deck_ids[unseen_from:], affinity=affinity, boost=boost
                )
                try:
                    for r in fresh:
                        cand = DeckCandidate(id=r[0], feed_score=r[1], group_key=r[2])
                        score = deck_score(s, cand, affinity=affinity, session_boost=boost)
                        idx = next((k for k, (_uid, us) in enumerate(unseen) if us < score), None)
                        if idx is None:
                            await redis.rpush(key, str(cand.id))  # type: ignore[misc]
                            unseen.append((cand.id, score))
                        else:
                            await redis.linsert(  # type: ignore[misc]
                                key, "BEFORE", str(unseen[idx][0]), str(cand.id)
                            )
                            unseen.insert(idx, (cand.id, score))
                finally:
                    # Ревью 2026-08-28: RPUSH/LINSERT могли пересоздать ключ, чей TTL истёк уже
                    # внутри окна merge, — без EXPIRE он жил бы вечно рядом с ARQ-брокером
                    # (риск-таблица спеки: утечка deck-ключей = рост до OOM; eviction включать
                    # нельзя). Поэтому TTL здесь безусловный, а не только best-effort-пайплайн
                    # serve_page ниже по течению.
                    pipe = redis.pipeline(transaction=False)
                    for k in (key, deck_explore_key(user_id), deck_built_at_key(user_id)):
                        pipe.expire(k, s.feed_deck_ttl_sec)
                    await pipe.execute()
        # Метка сдвигается ВСЕГДА (и при пустом до-запросе) — окно не должно расти.
        await redis.set(deck_built_at_key(user_id), f"{new_mark:.3f}", ex=s.feed_deck_ttl_sec)
    except Exception:  # noqa: BLE001 — вливание не важнее отдачи страницы
        _log.warning("feed-deck: runtime merge failed (user %s)", user_id)
    return shift


# ── Отдача страницы: лесенка §6 + hydration с добором ───────────────────────────────────────


async def _tail_ids(redis: Redis, user_id: int, start: int) -> list[int] | None:
    try:
        raw = await redis.lrange(deck_key(user_id), start, -1)  # type: ignore[misc]
    except Exception:  # noqa: BLE001
        return None
    return [int(x) for x in raw]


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


async def _drop_from_deck(redis: Redis, user_id: int, ids: set[int]) -> None:
    """H6: вынуть отданные id из колоды (LREM). Best-effort: страницу и так чистит `exclude`."""
    try:
        pipe = redis.pipeline(transaction=False)
        for iid in ids:
            pipe.lrem(deck_key(user_id), 0, str(iid))
        await pipe.execute()
    except Exception:  # noqa: BLE001
        _log.warning("feed-deck: served drop failed (user %s)", user_id)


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
) -> list[FeedRow] | None:
    """Страница deck-ветки по лесенке §6. None = Valkey недоступен → роутер идёт на legacy
    (ступень 5); внутри лесенки 500 не бывает.

    `log` — серверный лог выдачи (Ф1, `feed_log.record_page`): номер страницы считается от сборки
    колоды (свежая сборка сбрасывает счёт), позиция — сквозная среди отданного.

    H6 (аудит 2026-09-25): когда курсор в колоде не найден (ступени 3 и 4), страница идёт с
    позиции 0 колоды МИНУС отданное (`served_key`). Раньше ступень 3 искала курсор в новой
    колоде и продолжала после него: последняя карточка первой страницы почти всегда ε-пин
    (позиция 19), в новой колоде он глубоко — и юзер листал хвост ранжирования, а
    отданные-но-не-свайпнутые карточки из буфера клиента приходили второй раз."""
    start = 0
    exclude: set[int] = set()
    fresh_ids: list[int] | None = None  # ids только что собранной колоды (вливание не нужно)
    built_prop: float | None = None  # пропенсити ε свежей сборки (лог выдачи)
    if cursor is None:
        # Ступень 1: полный reload → свежая колода (RENAME-swap поверх старой). Троттлинг
        # пересборок (feed_deck_min_rebuild_sec, дефолт 0 = выкл) — рычаг на refresh-спам.
        throttled = False
        if s.feed_deck_min_rebuild_sec > 0:
            try:
                raw = await redis.get(deck_built_at_key(user_id))
                throttled = (
                    raw is not None
                    and time.time() - float(raw) < s.feed_deck_min_rebuild_sec
                    and bool(await redis.exists(deck_key(user_id)))
                )
            except Exception:  # noqa: BLE001
                return None
        if not throttled:
            built = await build_snapshot(
                session, redis, s, user_id=user_id, scope=scope, scope_sig=scope_sig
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
            sig_ok = (await redis.get(deck_scope_sig_key(user_id))) == scope_sig
            pos = (
                await redis.lpos(deck_key(user_id), str(cursor))  # type: ignore[misc]
                if sig_ok
                else None
            )
            alive = sig_ok and (pos is not None or bool(await redis.exists(deck_key(user_id))))
        except Exception:  # noqa: BLE001
            return None
        if pos is not None:
            start = int(pos) + 1  # ступень 2: ключ жив, id найден → продолжение
        else:
            if not alive:
                # Ступень 3: ключ протух / Valkey рестартнул / скоуп чужой → пересборка.
                built = await build_snapshot(
                    session, redis, s, user_id=user_id, scope=scope, scope_sig=scope_sig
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
                await _drop_from_deck(redis, user_id, exclude)
                if fresh_ids is not None:
                    fresh_ids = [i for i in fresh_ids if i not in exclude]
    if fresh_ids is None:
        # Живём по существующему снапшоту → на границе страницы вливаем новые вещи (§5).
        start -= await merge_new_items(
            session, redis, s, user_id=user_id, scope=scope, unseen_from=start, lane=lane
        )
        tail = await _tail_ids(redis, user_id, start)
        if tail is None:
            return None
    else:
        tail = fresh_ids[start:]
    if exclude:
        tail = [i for i in tail if i not in exclude]
    # Sliding TTL на каждой отданной странице (§5). Best-effort: страница уже на руках.
    try:
        pipe = redis.pipeline(transaction=False)
        for key in (
            deck_key(user_id),
            deck_explore_key(user_id),
            deck_built_at_key(user_id),
            deck_scope_sig_key(user_id),
        ):
            pipe.expire(key, s.feed_deck_ttl_sec)
        await pipe.execute()
    except Exception:  # noqa: BLE001, S110 — продление TTL не важнее отдачи страницы
        pass
    rows = await _hydrate(session, scope, tail, limit)
    page_ids = [item.id for item, _n, _g in rows]
    await _remember_served(redis, s, user_id=user_id, lane=lane, ids=page_ids, reset=cursor is None)
    if log is not None:
        # ε по карточке ставит свайп (SISMEMBER по ε-набору колоды) — здесь поле пустое.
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
        )
    return rows


# ── Обогащение сигнала при ack свайпа (§12 пп.1-2) ─────────────────────────────────────────


async def swipe_deck_marks(
    redis: Redis, *, user_id: int, item_id: int
) -> tuple[int | None, bool | None]:
    """§12: (deck_position, explore) для строки item_interactions — сервер, одним LPOS в момент
    ack (вещь ещё в снапшоте) + SISMEMBER по ε-набору. Пара осмысленна вместе: нет позиции
    (колода протухла/вещь влита не была) → оба NULL. Best-effort: хиккап Valkey → NULL.

    Осознанный шум (ревью 2026-08-28, accepted-risk, НЕ чинить): LPOS/SISMEMBER идут по
    ТЕКУЩЕМУ состоянию ключей — если между показом карточки и ack колода пересобрана
    (RENAME-swap page-1 второго устройства), пара берётся уже из НОВОЙ колоды и может не
    совпадать с показанным. Дёшево: промах LPOS и так честно NULL-ится, окно живёт до
    ближайшей пересборки/TTL и самолечится, а честный фикс (снапшот пары В МОМЕНТ показа)
    требовал бы нового клиент-контракта ради малой доли строк на альфа-объёмах."""
    try:
        pos = await redis.lpos(deck_key(user_id), str(item_id))  # type: ignore[misc]
        if pos is None:
            return None, None
        explore = bool(await redis.sismember(deck_explore_key(user_id), str(item_id)))  # type: ignore[misc]
        return int(pos), explore
    except Exception:  # noqa: BLE001 — телеметрия не важнее свайпа
        _log.warning("feed-deck: swipe deck-marks failed (user %s, item %s)", user_id, item_id)
        return None, None


__all__ = [  # noqa: RUF022 — сгруппировано по слоям, не по алфавиту
    "FeedRow",
    "DeckCandidate",
    "BuiltDeck",
    "BuildResult",
    "DeckLogCtx",
    "deck_key",
    "deck_explore_key",
    "deck_built_at_key",
    "deck_merge_lock_key",
    "sess_key",
    "affinity_key",
    "served_key",
    "lane_of",
    "LANE_DAROM",
    "LANE_KIDS",
    "deck_score",
    "deck_score_v1",
    "explore_pin_positions",
    "build_deck",
    "affinity_by_group",
    "affinity_cached",
    "invalidate_affinity",
    "session_bump_for_item",
    "session_boost",
    "build_metrics_line",
    "build_snapshot",
    "merge_new_items",
    "serve_page",
    "swipe_deck_marks",
    "SESS_FAVORITE_DELTA",
    "SESS_REQUEST_DELTA",
    "SESS_FAST_LEFT_DELTA",
    "SESS_FAST_LEFT_MS",
]
