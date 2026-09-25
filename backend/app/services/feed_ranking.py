"""Feed ranking scoring (docs/architecture/feed-algorithm.md, Layer 1). PURE functions — the single
source of truth for `feed_score`, used by the worker (batch recompute) and the lifecycle seed.

Points-budget model (NOT z-score — the alpha pool drifts every run): each signal is bounded and
multiplied by an interpretable weight. Freshness + condition + demand pull up; rejection + staleness
+ fraud pull down. Small samples are tamed by Beta-shrinkage (demand) and a Wilson lower bound +
hard impressions gate (rejection), so ranking behaves sanely BEFORE any impressions accrue. Every
parameter lives in Settings; there is no magic number here.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from datetime import datetime
from typing import TYPE_CHECKING

from app.core.config import Settings
from app.models.enums import ItemCondition

if TYPE_CHECKING:  # models/lifecycle импортирует этот модуль — рантайм-импорт модели зациклил бы
    from app.models.item import Item

_Z = 1.96  # 95% Wilson lower bound


def personalize[T](rows: list[T], weight_of: Callable[[T], float]) -> list[T]:
    """Slой 4 (§3 per-viewer): re-rank a fetched page so items in the viewer's affine groups float
    up, WITHOUT touching page membership. INVARIANT (by construction): the LAST row is left in place
    — it's the raw-fetch tail (feed_score-min) / mix_explore's ranked tail, i.e. the valid keyset
    cursor. Only rows[:-1] are reordered (by `weight_of` desc), so the next cursor stays correct and
    personalization can't drop or duplicate items across pages. No-op below 3 rows."""
    if len(rows) < 3:
        return rows
    body = sorted(rows[:-1], key=weight_of, reverse=True)
    return [*body, rows[-1]]


def mix_explore[T](ranked: list[T], explore: list[T], limit: int) -> list[T]:
    """§7 ε-greedy: blend low-impression `explore` rows into the ranked page for discovery (page-1
    only, caller-enforced). Interleaves at even spacing. INVARIANT (by construction): the LAST item
    is always a ranked row, so the client's next cursor (= last item id) stays a valid keyset
    position — an explore row (any feed_score) never becomes the cursor and can't corrupt paging."""
    ranked = ranked[:limit]
    if not explore or len(ranked) < 2 or limit < 2:
        return ranked
    k = min(len(explore), limit - 1, len(ranked) - 1)  # reserve ≥1 ranked tail, stay on the page
    if k <= 0:
        return ranked
    picks = list(explore[:k])
    body = list(ranked[: len(ranked) - k])
    tail = body.pop()  # the guaranteed-ranked last item (cursor anchor); body may now be empty
    merged: list[T] = []
    total = len(body) + len(picks)
    step = max(total // len(picks), 1)
    bi = ei = 0
    for pos in range(total):
        if ((pos % step == step - 1) and ei < len(picks)) or bi >= len(body):
            if ei < len(picks):
                merged.append(picks[ei])
                ei += 1
            elif bi < len(body):
                merged.append(body[bi])
                bi += 1
        else:
            merged.append(body[bi])
            bi += 1
    merged.append(tail)
    return merged[:limit]


# Valkey buffer keys for impression counts: feed() HINCRBYs `pending`; the worker atomically
# RENAMEs it to `flushing`, drains it into Item.impressions, then deletes it (new impressions keep
# accruing in a fresh `pending` meanwhile).
IMPRESSIONS_PENDING = "feed:impressions:pending"
IMPRESSIONS_FLUSHING = "feed:impressions:flushing"


def _condition_offset(s: Settings, condition: ItemCondition | None) -> float:
    if condition == ItemCondition.NEW:
        return s.feed_cond_new
    if condition == ItemCondition.LIKE_NEW:
        return s.feed_cond_like_new
    if condition == ItemCondition.FAIR:
        return s.feed_cond_fair
    return 0.0  # GOOD (or unknown) = baseline


def _freshness(s: Settings, age_h: float) -> float:
    return float(2.0 ** (-max(age_h, 0.0) / s.feed_fresh_halflife_h))


def _staleness(s: Settings, age_h: float) -> float:
    span = s.feed_stale_full_h - s.feed_stale_start_h
    if span <= 0:
        return 0.0
    return min(max((age_h - s.feed_stale_start_h) / span, 0.0), 1.0)


def _shrunk_rate(count: int, impressions: int, alpha: float, beta: float) -> float:
    """Beta posterior mean: (count + α) / (impressions + α + β). Unknown item → the prior."""
    return (count + alpha) / (impressions + alpha + beta)


def _wilson_lb(successes: int, impressions: int) -> float:
    """95% Wilson lower bound of the rate — conservative, so a rejection penalty only counts what
    we're statistically sure of (penalizing harms the giver)."""
    if impressions <= 0:
        return 0.0
    p = successes / impressions
    n = float(impressions)
    centre = p + _Z * _Z / (2 * n)
    margin = _Z * math.sqrt((p * (1 - p) + _Z * _Z / (4 * n)) / n)
    return max(0.0, (centre - margin) / (1 + _Z * _Z / n))


def seen_denominator(decisions: int, favorite_count: int, left_count: int) -> int:
    """M6 (аудит ленты 2026-09-25): знаменатель спроса и отказов — решения по карточке
    (item_interactions FAVORITE/SKIP, «показ = решение»), а не отданные страницы: отданная, но
    не долистанная карточка ничего не говорит о вещи. Снизу — сами счётчики лайков и «мимо»:
    каждый из них тоже решение, а сырьё решений живёт 90 дней и пишется только при включённом
    сборе сигналов — без этой подстраховки доля «мимо» могла бы уйти за 1."""
    return max(decisions, favorite_count + left_count, 0)


def rejection_baseline(s: Settings, total_left: int, total_seen: int) -> float:
    """Общая доля «мимо» среди решений по пулу, сжатая к приору (feed_rej_baseline_*). Среди
    решений свайп-колоды «мимо» — норма, поэтому штраф и автоскрытие меряют ПРЕВЫШЕНИЕ над ней."""
    k = max(s.feed_rej_baseline_strength, 0.0)
    if total_seen + k <= 0:
        return s.feed_rej_baseline_prior
    return (total_left + s.feed_rej_baseline_prior * k) / (total_seen + k)


def rejection_excess(wlb: float, baseline: float) -> float:
    """0..1: насколько нижняя граница доли «мимо» выше базы пула (0 — на уровне или ниже)."""
    if baseline >= 1.0:
        return 0.0
    return max(wlb - baseline, 0.0) / (1.0 - baseline)


def report_reporters_key(item_id: int) -> str:
    """Valkey-сет разных жалобщиков на вещь (`POST /items/{id}/report`, окно
    report_dedup_ttl_sec). Читает его и автоскрытие M5: без жалобы или дефекта вещь не скрыть."""
    return f"report:reporters:{item_id}"


def reset_crowd(item: Item, now: datetime) -> None:
    """M5 (аудит ленты 2026-09-25): человек посмотрел вещь и вернул её в ленту (ручное одобрение
    из очереди, восстановление после снятия) — толпа считается заново. Без сброса автоскрытие
    срабатывало через 5 минут на тех же «мимо». Показы (отдано) тоже с нуля: вещь снова получает
    ε-разведку. Спрос (лайки, заявки) настоящий и не трогается. `feed_reset_at` держит ночной
    пересчёт, ретеншн и знаменатель решений. Жалобы в Valkey сбрасывает вызывающий роутер."""
    item.left_count = 0
    item.left_count_archived = 0
    item.impressions = 0
    item.feed_reset_at = now


def _photo_term(s: Settings, presentation_quality: float | None) -> float:
    """Layer-2 photo signal → bounded contribution. None (pre-Layer-2 item) → 0."""
    if presentation_quality is None:
        return 0.0
    return s.feed_w_photo * min(max(presentation_quality, 0.0), 1.0)


# Owner 2026-07-24: «сильно несезонные — в конец ленты, сезон по календарю». Месяцы (сев.
# полушарие, гео MVP — РФ), в которые группа СИЛЬНО не в сезон. Консервативно: только два
# однозначных случая — купальники зимой и верхняя одежда (пальто/пуховики) в разгар лета;
# межсезонье не штрафуем (куртка в мае — норма). Тюнинг — правкой таблицы, веса — env.
_OFF_SEASON_MONTHS: dict[str, frozenset[int]] = {
    "SWIMWEAR": frozenset({10, 11, 12, 1, 2, 3, 4}),
    "OUTERWEAR": frozenset({6, 7, 8}),
}
# Детское — одна группа KIDS (D-83), поэтому сезон детской верхней одежды — по атомику
# (Ф6 плана ленты, аудит 25.09: детские пуховики летом не опускались).
_OFF_SEASON_ATOMS: dict[str, frozenset[int]] = {
    "KIDS_OUTERWEAR": _OFF_SEASON_MONTHS["OUTERWEAR"],
}


def season_penalty(
    s: Settings, group_key: str | None, month: int, category_key: str | None = None
) -> float:
    """Штраф «сильно не сезон» — размером с полный позитивный бюджет (feed_w_season=100 ≈ сумма
    всех плюсовых термов), чтобы вещь гарантированно уехала в хвост, но осталась в ленте."""
    if group_key is not None and month in _OFF_SEASON_MONTHS.get(group_key, frozenset()):
        return s.feed_w_season
    if category_key is not None and month in _OFF_SEASON_ATOMS.get(category_key, frozenset()):
        return s.feed_w_season
    return 0.0


def freshness_seed(
    s: Settings, condition: ItemCondition | None, presentation_quality: float | None = None
) -> float:
    """Initial feed_score at activation: full freshness + condition + photo presentation, no accrued
    demand signals yet. Puts a new item near the top immediately (freshness = top weight); the
    worker refines it within one cron tick. Also Layer 1's new-item visibility (explicit
    exploration is Layer 2). presentation_quality is known at activation (the neuro pass ran)."""
    return s.feed_w_fresh + _condition_offset(s, condition) + _photo_term(s, presentation_quality)


def compute_feed_score(
    s: Settings,
    *,
    now: datetime,
    condition: ItemCondition | None,
    activated_at: datetime | None,
    favorite_count: int,
    left_count: int,
    request_count: int,
    impressions: int,
    owner_rating: float,
    owner_deal_denom: int,
    owner_banned_until: datetime | None,
    presentation_quality: float | None = None,
    group_key: str | None = None,  # сезонность (owner 2026-07-24); None → без штрафа
    category_key: str | None = None,  # сезон детской верхней одежды (Ф6)
    rej_baseline: float = 0.0,
    rej_impressions: int | None = None,
) -> float:
    """`impressions` — знаменатель спроса (и отказов, если `rej_impressions` не задан). Воркер
    передаёт сюда РЕШЕНИЯ (`seen_denominator`, M6), в `rej_impressions` — решения после сброса
    толпы (M5), а `rej_baseline` — долю «мимо» по пулу (`rejection_baseline`): штраф считается
    от превышения над ней. 0 — прежняя абсолютная шкала."""
    age_h = (now - activated_at).total_seconds() / 3600.0 if activated_at else 0.0

    score = s.feed_w_fresh * _freshness(s, age_h)
    score -= season_penalty(s, group_key, now.month, category_key)
    score += _condition_offset(s, condition)
    # Layer 2 (§3 C): photo-presentation quality (0..1 × w_photo). NULL item → 0.
    score += _photo_term(s, presentation_quality)

    # Demand: Beta-shrinkage → saturation. Free favorite is dampened (lower weight + higher prior);
    # the with-hold request is the stronger, harder-to-game signal.
    fav = _shrunk_rate(favorite_count, impressions, s.feed_fav_prior_alpha, s.feed_fav_prior_beta)
    score += s.feed_w_fav * min(fav / s.feed_fav_saturation, 1.0)
    req = _shrunk_rate(request_count, impressions, s.feed_req_prior_alpha, s.feed_req_prior_beta)
    score += s.feed_w_req * min(req / s.feed_req_saturation, 1.0)

    # Rejection: only once statistically sure (hard impressions gate + Wilson lower bound). M6:
    # от превышения над базой пула — обычная для свайп-колоды доля «мимо» штрафа не даёт.
    rej_n = impressions if rej_impressions is None else rej_impressions
    if rej_n >= s.feed_rej_min_impressions:
        wlb = _wilson_lb(left_count, rej_n)
        excess = rejection_excess(wlb, rej_baseline)
        score -= s.feed_w_rej * min(excess / s.feed_rej_saturation, 1.0)

    # Reputation: newcomer-floored (0 until enough deals; never negative — bad givers sink by
    # opportunity cost, not a penalty). Gate on deal COUNT, not rating (rating defaults 5.0).
    if owner_deal_denom >= s.feed_rep_min_deals:
        norm = max(0.0, min((owner_rating - 1.0) / 4.0, 1.0))
        trust = owner_deal_denom / (owner_deal_denom + 3.0)
        score += s.feed_w_rep * norm * trust

    score -= s.feed_w_stale * _staleness(s, age_h)

    if owner_banned_until is not None and owner_banned_until > now:
        score -= s.feed_fraud_penalty  # confirmed-fraud giver (D-21/D-22 ban window)

    return score
