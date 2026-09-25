"""ARQ cron: recompute Item.feed_score for the ranked feed (docs/architecture/feed-algorithm.md).
Runs every 5 minutes. Two steps: (1) drain the Valkey impression buffer into Item.impressions,
(2) rescore every ACTIVE item with the pure `feed_ranking.compute_feed_score`. Single writer of
feed_score — no incremental writes elsewhere, so there's no two-writer race on the column.

Idempotent: the score is a pure function of stable state + `now()`, so a replay (ARQ retry) just
recomputes the same values (modulo clock drift). The impression flush is atomic (RENAME swap), so a
crash mid-flush at worst loses a few minutes of impressions (a non-financial signal — acceptable).
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import UTC, datetime, timedelta
from typing import Any, NamedTuple, cast

from redis.asyncio import Redis
from sqlalchemy import CursorResult, func, or_, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.db import SessionFactory
from app.core.redis import redis
from app.models.category import Category
from app.models.deal import Deal
from app.models.enums import InteractionOutcome, ItemStatus
from app.models.item import Item
from app.models.item_interaction import ItemInteraction
from app.models.user import User
from app.services import feed_ranking


async def flush_impressions(session: AsyncSession, r: Redis) -> int:
    """Atomically swap the pending impression hash aside and add its deltas to Item.impressions.
    Returns the count touched. New impressions accrue in a fresh `pending` while we drain."""
    if not await r.exists(feed_ranking.IMPRESSIONS_PENDING):
        return 0
    await r.rename(feed_ranking.IMPRESSIONS_PENDING, feed_ranking.IMPRESSIONS_FLUSHING)
    counts: dict[str, str] = await r.hgetall(feed_ranking.IMPRESSIONS_FLUSHING)  # type: ignore[misc]
    for item_id, delta in counts.items():
        await session.execute(
            update(Item)
            .where(Item.id == int(item_id))
            .values(impressions=Item.impressions + int(delta))
        )
    await r.delete(feed_ranking.IMPRESSIONS_FLUSHING)
    return len(counts)


_DECISIONS = (InteractionOutcome.FAVORITE, InteractionOutcome.SKIP)


class Decisions(NamedTuple):
    """M6: решения по вещи из item_interactions (FAVORITE/SKIP — «показ = решение»).

    - `total` — все решения: знаменатель СПРОСА. Лайки ручное одобрение не обнуляет, значит и
      их знаменатель обнулять нельзя — иначе 30 лайков делились бы на 30 и вещь после
      одобрения получала долю спроса 100 % (ревью M5/M6);
    - `crowd` — только после `feed_reset_at`: знаменатель ОТКАЗОВ (M5: одобрение начинает
      отсчёт толпы «мимо» заново)."""

    total: int
    crowd: int


async def _decisions_by_item(session: AsyncSession) -> dict[int, Decisions]:
    """M6: решения по ACTIVE-вещам одним проходом (см. `Decisions`)."""
    after_reset = or_(Item.feed_reset_at.is_(None), ItemInteraction.created_at > Item.feed_reset_at)
    rows = (
        await session.execute(
            select(
                ItemInteraction.item_id,
                func.count(),
                func.count().filter(after_reset),
            )
            .join(Item, Item.id == ItemInteraction.item_id)
            .where(Item.status == ItemStatus.ACTIVE, ItemInteraction.outcome.in_(_DECISIONS))
            .group_by(ItemInteraction.item_id)
        )
    ).all()
    return {
        int(item_id): Decisions(int(total), int(crowd))
        for item_id, total, crowd in rows
        if item_id is not None
    }


def _seen_pair(
    d: Decisions | None, *, favorite_count: int, left_count: int, reset: bool
) -> tuple[int, int]:
    """(знаменатель спроса, знаменатель отказов). После сброса толпы лайки в нижнюю границу
    знаменателя отказов не идут: они копились до сброса, а «мимо» — только после."""
    total, crowd = d if d is not None else (0, 0)
    return (
        feed_ranking.seen_denominator(total, favorite_count, left_count),
        feed_ranking.seen_denominator(crowd, 0 if reset else favorite_count, left_count),
    )


def _pool_baseline(s: Any, seen_left: list[tuple[int, int]]) -> float:
    """Доля «мимо» среди решений по всему ACTIVE-пулу (M6), сжатая к приору."""
    return feed_ranking.rejection_baseline(
        s, sum(left for _seen, left in seen_left), sum(seen for seen, _left in seen_left)
    )


async def rescore(
    session: AsyncSession,
    *,
    now: datetime | None = None,
    decisions: Mapping[int, Decisions] | None = None,
) -> int:
    """Recompute feed_score for every ACTIVE item. Returns the count scored. Caller commits.

    M6 (аудит ленты 2026-09-25): спрос и отказы — на решениях, а не на отданных страницах;
    `Item.impressions` (отдано) остаётся только потолком ε-разведки. `decisions` — уже снятый
    в этом тике `_decisions_by_item` (крон делит один запрос с автоскрытием)."""
    settings = get_settings()
    at = now or datetime.now(UTC)
    rows = (
        await session.execute(
            select(
                Item.id,
                Item.condition,
                Item.activated_at,
                Item.favorite_count,
                Item.left_count,
                Item.request_count,
                Item.presentation_quality,
                Item.feed_reset_at,
                Item.owner_id,
                User.rating,
                User.banned_until,
                Category.group_key,  # сезонность (owner 2026-07-24)
                Category.key.label("category_key"),  # сезон детской верхней одежды (Ф6)
            )
            .join(User, User.id == Item.owner_id)
            .join(Category, Category.id == Item.category_id)
            .where(Item.status == ItemStatus.ACTIVE)
        )
    ).all()
    if not rows:
        return 0
    if decisions is None:
        decisions = await _decisions_by_item(session)
    seen = {
        row.id: _seen_pair(
            decisions.get(row.id),
            favorite_count=row.favorite_count,
            left_count=row.left_count,
            reset=row.feed_reset_at is not None,
        )
        for row in rows
    }
    baseline = _pool_baseline(settings, [(seen[row.id][1], row.left_count) for row in rows])
    owner_ids = {row.owner_id for row in rows}
    # D-13 denominator per owner: deals that reached AGREED (accepted_at set) with them as a party.
    denom_rows = (
        await session.execute(
            select(User.id, func.count(Deal.id))
            .join(
                Deal,
                or_(Deal.giver_id == User.id, Deal.receiver_id == User.id)
                & Deal.accepted_at.isnot(None),
            )
            .where(User.id.in_(owner_ids))
            .group_by(User.id)
        )
    ).all()
    denom = {owner_id: count for owner_id, count in denom_rows}

    updates = [
        {
            "id": row.id,
            "feed_score": feed_ranking.compute_feed_score(
                settings,
                now=at,
                condition=row.condition,
                activated_at=row.activated_at,
                favorite_count=row.favorite_count,
                left_count=row.left_count,
                request_count=row.request_count,
                impressions=seen[row.id][0],
                rej_impressions=seen[row.id][1],
                owner_rating=row.rating,
                owner_deal_denom=denom.get(row.owner_id, 0),
                owner_banned_until=row.banned_until,
                presentation_quality=row.presentation_quality,
                group_key=row.group_key,
                category_key=row.category_key,
                rej_baseline=baseline,
            ),
        }
        for row in rows
    ]
    await session.execute(update(Item), updates)  # bulk UPDATE by primary key (one round-trip)
    return len(updates)


async def _report_count(r: Redis | None, item_id: int) -> int:
    """Число разных жалобщиков из Valkey-сета `/items/{id}/report` (окно report_dedup_ttl_sec).
    Нет клиента или Valkey лёг → 0: без жалобы вещь не скрывается — осторожная сторона."""
    if r is None:
        return 0
    try:
        return int(await r.scard(feed_ranking.report_reporters_key(item_id)))  # type: ignore[misc]
    except Exception:  # noqa: BLE001
        return 0


async def autohide_rejected(
    session: AsyncSession,
    *,
    settings: Any = None,
    r: Redis | None = None,
    decisions: Mapping[int, Decisions] | None = None,
) -> int:
    """§5: the crowd self-moderates junk. Flip ACTIVE items with a high, statistically-sure
    left-rate → NEEDS_REVIEW (out of the deck, into the moderator queue). Returns the count
    hidden. Silent to the owner (ux hard-rule §3: never surface «тебя много скипают»).
    Idempotent — a hidden item isn't ACTIVE anymore, so it won't re-trigger.

    Гейт (M5/M6, аудит ленты 2026-09-25) — ВСЁ сразу:
    - решений (`seen_denominator`, после `feed_reset_at`) ≥ feed_rej_min_impressions;
    - уникальных «мимо» ≥ feed_autohide_min_unique;
    - Wilson-LB доли «мимо» среди решений ≥ max(feed_autohide_wlb, base + excess·(1 − base)),
      где base — доля «мимо» по пулу: обычная для свайп-колоды доля хламом не считается;
    - явный хлам: дефекты от нейромодуля ИЛИ ≥ feed_autohide_min_reports жалоб. Нишевая вещь,
      которую просто мало берут, не скрывается — она уходит вниз сортировкой (§12.6).
    После ручного одобрения `feed_reset_at` обнуляет толпу — вещь не скрывается повторно на
    тех же данных.

    Про «уникальных»: `left_count` дедуплицирован 1/юзер уникальным ключом `swipe_lefts`, и
    слагаемое `left_count_archived` это свойство ПОЧТИ сохраняет — архивные строки были дедуплю
    ровно так же. Единственная щель: человек, чью строку унёс ретеншн, увидит вещь снова и может
    скипнуть её второй раз — тогда один человек даст +2. Щель узкая (нужна вещь, прожившая в ленте
    больше недели И повторно показанная тому же человеку) и работает в сторону БОЛЬШЕЙ строгости."""
    s = settings or get_settings()
    rows = (
        await session.execute(
            select(
                Item.id,
                Item.left_count,
                Item.favorite_count,
                Item.defect_flags,
                Item.feed_reset_at,
            ).where(Item.status == ItemStatus.ACTIVE)
        )
    ).all()
    if not rows:
        return 0
    if decisions is None:
        decisions = await _decisions_by_item(session)
    seen = {
        row.id: _seen_pair(
            decisions.get(row.id),
            favorite_count=row.favorite_count,
            left_count=row.left_count,
            reset=row.feed_reset_at is not None,
        )[1]
        for row in rows
    }
    base = _pool_baseline(s, [(seen[row.id], row.left_count) for row in rows])
    bar = max(s.feed_autohide_wlb, base + s.feed_autohide_excess * (1.0 - base))
    hide_ids: list[int] = []
    for row in rows:
        n = seen[row.id]
        if n < s.feed_rej_min_impressions or row.left_count < s.feed_autohide_min_unique:
            continue
        if feed_ranking._wilson_lb(row.left_count, n) < bar:
            continue
        if not row.defect_flags and await _report_count(r, row.id) < s.feed_autohide_min_reports:
            continue
        hide_ids.append(row.id)
    if hide_ids:
        await session.execute(
            # Предикат по статусу в САМОМ UPDATE обязателен: выборка выше — снимок, и заявка,
            # закоммиченная между SELECT и UPDATE, иначе была бы затёрта (PENDING_ACCEPTANCE →
            # NEEDS_REVIEW при живой сделке). Дальше по этой лжи ехало всё: resubmit пускал вещь
            # по статусу и обнулял ей цену под замороженными баллами получательницы.
            update(Item)
            .where(Item.id.in_(hide_ids), Item.status == ItemStatus.ACTIVE)
            .values(status=ItemStatus.NEEDS_REVIEW)
        )
    return len(hide_ids)


# §8 counter-healing (nightly): recompute the denormalized signal counters from the source tables so
# any drift in the fast-path increments is bounded to a day. Scoped to non-terminal items (the only
# ones the feed/score touch). The favorite recompute folds in the §5 dampener: a favorite from a
# brand-new AND unproven account (younger than cutoff AND with no accepted deal) counts `:damp`
# (fake-farm guard — an aged account, or a new one that completed a real deal, counts full); round()
# keeps favorite_count an integer. request_count is a plain source count; left_count adds the
# retention accumulator to the live rows (см. комментарий у _HEAL_LEFT_SQL).
# Форма «CTE со значением → UPDATE только расходящихся строк» (2026-08-29). Прежняя редакция
# переписывала ВСЕ нетерминальные строки каждую ночь и возвращала размер scope, поэтому метрика
# `counters_healed: 91` читалась как «починили 91», хотя дрейфа могло не быть вовсе (разбор
# прод-логов). Теперь `IS DISTINCT FROM` оставляет в записи только реально разошедшиеся строки:
# rowcount становится ЧЕСТНЫМ числом починок, а ночной прогон перестаёт трогать диск впустую.
# `left_count` = архив + живые строки, а НЕ одни живые (аудит прод-логов 2026-09-01). Пересчёт
# идёт в 03:15, ретеншн сносит `swipe_lefts` старше 7 суток в 03:00, и до правки эта пара честно
# обнуляла числитель штрафа каждую неделю — при знаменателе `impressions`, который не режется
# ничем и растёт вечно. Слагаемое `left_count_archived` кладёт туда то, что ретеншн уже унёс
# (см. `retention.cleanup_swipe_lefts`): оно неперсонально и append-only, поэтому пересчёт из
# источника остаётся честным, а окно хранения строк с `user_id` не сдвигается ни на час.
# M5: «мимо» до ручного одобрения (`feed_reset_at`) не считаются — одобрение обнулило толпу.
_HEAL_LEFT_SQL = text(
    "WITH c AS (SELECT i.id, i.left_count_archived + COALESCE("
    "(SELECT count(*) FROM swipe_lefts sl WHERE sl.item_id = i.id "
    "AND (i.feed_reset_at IS NULL OR sl.created_at > i.feed_reset_at)), 0) AS v "
    "FROM items i WHERE i.status IN ('ACTIVE', 'NEEDS_REVIEW')) "
    "UPDATE items i SET left_count = c.v FROM c "
    "WHERE c.id = i.id AND i.left_count IS DISTINCT FROM c.v"
)
# Отозванные самим получателем заявки (CANCELLED + RECEIVER_WITHDRAW) — НЕ спрос: `withdraw()`
# откатывает +1, который дал `request()`, и пересчёт обязан считать так же, иначе ночью дрейф
# «цементировался» бы обратно (security-ревью «Корешок» 2026-09-03: цикл «забрать → отменить» из
# корешка — два тапа, накрутка своей вещи к верху ленты через feed_w_req). Отказ хозяйки, таймаут
# и все прочие исходы считаются как раньше — там намерение забрать было настоящим.
_HEAL_REQUEST_SQL = text(
    "WITH c AS (SELECT i.id, COALESCE("
    "(SELECT count(*) FROM deals d WHERE d.item_id = i.id "
    "AND NOT (d.status = 'CANCELLED' AND d.cancel_reason = 'RECEIVER_WITHDRAW')), 0) AS v "
    "FROM items i WHERE i.status IN ('ACTIVE', 'NEEDS_REVIEW')) "
    "UPDATE items i SET request_count = c.v FROM c "
    "WHERE c.id = i.id AND i.request_count IS DISTINCT FROM c.v"
)
_HEAL_FAVORITE_SQL = text(
    "WITH c AS (SELECT i.id, COALESCE((SELECT round(sum(CASE "
    "WHEN u.created_at > :cutoff AND NOT EXISTS ("
    "SELECT 1 FROM deals d WHERE (d.giver_id = u.id OR d.receiver_id = u.id) "
    "AND d.accepted_at IS NOT NULL) THEN :damp ELSE 1.0 END)) "
    "FROM favorites f JOIN users u ON u.id = f.user_id WHERE f.item_id = i.id), 0) AS v "
    "FROM items i WHERE i.status IN ('ACTIVE', 'NEEDS_REVIEW')) "
    "UPDATE items i SET favorite_count = c.v FROM c "
    "WHERE c.id = i.id AND i.favorite_count IS DISTINCT FROM c.v"
)


async def heal_feed_counters(
    session: AsyncSession, *, now: datetime | None = None, settings: Any = None
) -> tuple[int, int]:
    """§8: set-based recompute of favorite/left/request counters from source, so the fast-path +1s
    can stay dumb. Idempotent (pure recompute).

    Returns `(fixed, scope)`: `fixed` — число реально исправленных счётчиков (0 = дрейфа не было,
    быстрый путь считает верно), `scope` — сколько нетерминальных вещей проверено. Раньше отдавался
    ОДИН scope под именем «healed», и метрика ночного крона всегда равнялась размеру каталога —
    сказать по ней, есть ли дрейф, было невозможно (разбор прод-логов 2026-08-29)."""
    s = settings or get_settings()
    at = now or datetime.now(UTC)
    cutoff = at - timedelta(hours=s.feed_heal_young_hours)

    def _n(res: Any) -> int:
        return cast("CursorResult[Any]", res).rowcount or 0

    fixed = _n(await session.execute(_HEAL_LEFT_SQL))
    fixed += _n(await session.execute(_HEAL_REQUEST_SQL))
    fixed += _n(
        await session.execute(
            _HEAL_FAVORITE_SQL, {"cutoff": cutoff, "damp": s.feed_favorite_young_damp}
        )
    )
    scope = await session.scalar(
        select(func.count())
        .select_from(Item)
        .where(Item.status.in_([ItemStatus.ACTIVE, ItemStatus.NEEDS_REVIEW]))
    )
    return fixed, scope or 0


async def heal_feed_counters_cron(
    ctx: dict[Any, Any], *_args: Any, **_kwargs: Any
) -> dict[str, int]:
    """Nightly cron entry (ctx unused). Bounds counter drift to 24h + applies the §5 dampener."""
    _ = ctx
    async with SessionFactory() as session, session.begin():
        fixed, scope = await heal_feed_counters(session)
    # Два числа, а не одно: «сколько починили» без «сколько проверили» нечитаемо, а одно только
    # scope и было прежней ложью («counters_healed: 91» при нулевом дрейфе).
    return {"counters_fixed": fixed, "items_checked": scope}


async def recompute_feed_scores(ctx: dict[Any, Any], *_args: Any, **_kwargs: Any) -> dict[str, int]:
    """Cron entry (ctx unused). Flush impressions → auto-hide crowd-rejected → rescore the rest.
    Order matters: flush first so the auto-hide gate sees current impressions; hide before rescore
    so we don't waste a score on an item leaving the deck this tick."""
    _ = ctx
    async with SessionFactory() as session, session.begin():
        flushed = await flush_impressions(session, redis)
        # M6: решения по вещам — один запрос на тик; скрытые автоскрытием выпадут из rescore
        # сами (он берёт только ACTIVE), лишние ключи словаря ему не мешают.
        decisions = await _decisions_by_item(session)
        hidden = await autohide_rejected(session, r=redis, decisions=decisions)
        scored = await rescore(session, decisions=decisions)
    return {"impressions_flushed": flushed, "auto_hidden": hidden, "scored": scored}
