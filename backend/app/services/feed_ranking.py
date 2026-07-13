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
from datetime import datetime

from app.core.config import Settings
from app.models.enums import ItemCondition

_Z = 1.96  # 95% Wilson lower bound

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


def _photo_term(s: Settings, presentation_quality: float | None) -> float:
    """Layer-2 photo signal → bounded contribution. None (pre-Layer-2 item) → 0."""
    if presentation_quality is None:
        return 0.0
    return s.feed_w_photo * min(max(presentation_quality, 0.0), 1.0)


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
) -> float:
    age_h = (now - activated_at).total_seconds() / 3600.0 if activated_at else 0.0

    score = s.feed_w_fresh * _freshness(s, age_h)
    score += _condition_offset(s, condition)
    # Layer 2 (§3 C): photo-presentation quality (0..1 × w_photo). NULL item → 0.
    score += _photo_term(s, presentation_quality)

    # Demand: Beta-shrinkage → saturation. Free favorite is dampened (lower weight + higher prior);
    # the with-hold request is the stronger, harder-to-game signal.
    fav = _shrunk_rate(favorite_count, impressions, s.feed_fav_prior_alpha, s.feed_fav_prior_beta)
    score += s.feed_w_fav * min(fav / s.feed_fav_saturation, 1.0)
    req = _shrunk_rate(request_count, impressions, s.feed_req_prior_alpha, s.feed_req_prior_beta)
    score += s.feed_w_req * min(req / s.feed_req_saturation, 1.0)

    # Rejection: only once statistically sure (hard impressions gate + Wilson lower bound).
    if impressions >= s.feed_rej_min_impressions:
        wlb = _wilson_lb(left_count, impressions)
        score -= s.feed_w_rej * min(wlb / s.feed_rej_saturation, 1.0)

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
