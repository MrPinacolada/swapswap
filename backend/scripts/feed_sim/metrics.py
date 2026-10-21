"""Метрики симуляции.

Пункт 1 владельца — «лента показывает то, что ей нравится». По каждой сессии средняя полезность
`u` показанного (ожидаемая доля сердец) против трёх опор на том же человеке:
- **неперсональная** — лента человека без истории с теми же городом и фильтрами, минус то, что
  она уже решила (так её увидел бы новый аккаунт);
- **оракул** — лучшие по `u` из видимого ей и ещё не решённого (потолок);
- **случайная** — средняя `u` по видимому и не решённому.
Главное число — доля разрыва, которую закрыла лента: (лента − неперс.) / (оракул − неперс.).

Пункт 2 — «алгоритм понял, что ей нравится», отдельно от того, что успели показать. Живой
профиль человека на конец дня проставляет ЕГО ЖЕ функцией (`feed_profile.score_many`, без
разведки) персональный скор каждому товару видимого ей каталога, и скор сравнивается с правдой:
ранговая корреляция Спирмена и мягкий AUC (вероятность, что вещь, которая ей нравится, стоит
выше той, что нет). Плюс по каждой оси признаков ленты: выученный вклад значения против
«истинного лифта» того же значения — log2(средняя u вещей с этим значением / средняя u всех).
"""

from __future__ import annotations

import math
from collections import defaultdict
from collections.abc import Iterable, Sequence
from typing import Any

from .model import ItemView, Persona, Utility, scale_of

AXES = (
    "group",
    "atom",
    "store",
    "price_band",
    "color1",
    "print",
    "style",
    "silhouette",
    "kid_gender",
    "kid_size",
)
MIN_SUPPORT = 15  # значение оси в сравнении, если у него столько товаров в её каталоге
_CHUNK = 10_000


def filtered_pool(items: Sequence[ItemView], filters: dict[str, Any]) -> list[ItemView]:
    """Что лента вообще может ей показать: её лента плюс её шторка (фильтр прячет, профиль —
    нет). Шторка — та, что выставлена на самом деле (`harness.effective_filters`). Размер — по
    правилу ленты (D-162, `shop_service._size_filter`): нет данных — проходит, `[]` — нет, по
    каждой выбранной шкале товар с размерами этой шкалы обязан иметь выбранный."""
    out = list(items)
    if filters.get("sizes"):
        chosen: dict[str, set[str]] = defaultdict(set)
        for z in filters["sizes"]:
            scale = scale_of(z)
            if scale is not None:
                chosen[scale].add(z)

        def passes(it: ItemView) -> bool:
            if not it.sizes_known:
                return True
            if not it.sizes:
                return False
            for scale, codes in chosen.items():
                mine = {z for z in it.sizes if z.startswith(scale)}
                if mine and not (mine & codes):
                    return False
            return True

        out = [it for it in out if passes(it)]
    if filters.get("price_max") is not None:
        out = [it for it in out if it.price <= filters["price_max"]]
    return out


def ranks(xs: Sequence[float]) -> list[float]:
    order = sorted(range(len(xs)), key=lambda i: xs[i])
    r = [0.0] * len(xs)
    i = 0
    while i < len(order):
        j = i
        while j + 1 < len(order) and xs[order[j + 1]] == xs[order[i]]:
            j += 1
        avg = (i + j) / 2.0 + 1.0
        for k in range(i, j + 1):
            r[order[k]] = avg
        i = j + 1
    return r


def spearman(a: Sequence[float], b: Sequence[float]) -> float | None:
    if len(a) < 3:
        return None
    ra, rb = ranks(a), ranks(b)
    ma, mb = sum(ra) / len(ra), sum(rb) / len(rb)
    cov = sum((x - ma) * (y - mb) for x, y in zip(ra, rb, strict=True))
    va = sum((x - ma) ** 2 for x in ra)
    vb = sum((y - mb) ** 2 for y in rb)
    if va <= 0 or vb <= 0:
        return None
    return cov / math.sqrt(va * vb)


def soft_auc(scores: Sequence[float], u: Sequence[float]) -> float | None:
    """P(скор «нравящейся» > скор «ненравящейся») с мягкими метками u; ничьи — пополам."""
    pairs = sorted(zip(scores, u, strict=True))
    num = 0.0
    neg_below = 0.0
    self_pairs = 0.0
    i = 0
    while i < len(pairs):
        j = i
        while j + 1 < len(pairs) and pairs[j + 1][0] == pairs[i][0]:
            j += 1
        grp = pairs[i : j + 1]
        pos = sum(x[1] for x in grp)
        neg = sum(1.0 - x[1] for x in grp)
        own = sum(x[1] * (1.0 - x[1]) for x in grp)
        num += pos * neg_below + 0.5 * (pos * neg - own)
        self_pairs += own
        neg_below += neg
        i = j + 1
    total_pos = sum(x[1] for x in pairs)
    total_neg = sum(1.0 - x[1] for x in pairs)
    den = total_pos * total_neg - self_pairs
    return num / den if den > 0 else None


def _mean(xs: Iterable[float]) -> float | None:
    xs = list(xs)
    return sum(xs) / len(xs) if xs else None


async def belief(
    session: Any,
    redis: Any,
    prof: Any,
    *,
    user_id: int,
    position: str,
    filters: dict[str, Any],
) -> dict[int, float]:
    """Что лента думает о ней по каждому товару её ленты: ТО ЖЕ SQL-выражение, что в `feed()`,
    без свежести, ярусов и разведки. Живой профиль (`_live_terms`, без Thompson) плюс слагаемые
    профиля Shop (размер, коридор цены, цвет шкафа, комплементарность, город); на плече v1 —
    вкус волны A по атомику и магазину. Своя копия формулы разъехалась бы с лентой при первой
    правке, поэтому только вызовы её же кусков."""
    from sqlalchemy import func, select

    from app.core.config import get_settings
    from app.models.category import Category
    from app.models.enums import ItemSize, TasteLane
    from app.models.shop import ShopProduct, ShopStore
    from app.services import feed_log, shop_profile, shop_service

    s = get_settings()
    lane = TasteLane.for_position(position)
    variant = feed_log.variant_for(user_id, lane=lane, service=False, s=s)
    live = feed_log.uses_live_profile(feed_log.SURFACE_SHOP, variant, s)
    expr: Any
    joins: list[Any] = []
    needs_features = False
    if live:
        terms = await shop_service._live_terms(session, prof, seed=None)  # type: ignore[arg-type]
        expr = terms.expr
        needs_features = terms.needs_features
    else:
        from datetime import UTC, datetime

        now = datetime.now(UTC)
        taste = shop_service._taste_subquery(user_id, s, now, lane=lane)
        store_taste = shop_service._store_taste_subquery(user_id, s, lane=lane)
        expr = s.shop_w_taste * func.coalesce(taste.c.t, 0.0) + s.shop_w_store * func.coalesce(
            store_taste.c.t, 0.0
        )
        joins = [
            (taste, taste.c.category_key == ShopProduct.category_key),
            (store_taste, store_taste.c.store_id == ShopProduct.store_id),
        ]
    profile = await shop_profile.load(session, redis, s, user_id=user_id, position=position)  # type: ignore[arg-type]
    live_color = live and s.shop_attr_features and any(k[0] == "color1" for k in prof.terms)
    for term in shop_profile.terms(s, profile, live_color=live_color):
        expr = expr + term
    stmt = (
        select(ShopProduct.id, expr)
        .select_from(ShopProduct)
        .join(ShopStore, ShopStore.id == ShopProduct.store_id)
    )
    if needs_features:
        stmt = shop_service.join_features(stmt)
    for sub, on in joins:
        stmt = stmt.outerjoin(sub, on)
    if shop_profile.needs_category(profile):
        stmt = stmt.outerjoin(Category, Category.key == ShopProduct.category_key)
    ff = shop_service.FeedFilters(
        categories=(),
        sizes=tuple(ItemSize(z) for z in filters.get("sizes", ())),
        price_max=filters.get("price_max"),
        stores=(),
    )
    stmt = stmt.where(*shop_service._visible_where(position), *shop_service._filter_where(ff))
    return {int(i): float(v) for i, v in (await session.execute(stmt)).all()}


async def understanding(
    session: Any,
    redis: Any,
    *,
    user_id: int,
    lane: Any,
    position: str,
    filters: dict[str, Any],
    util: Utility,
    pool: Sequence[int],
    day: int,
    exclude: frozenset[int] = frozenset(),
    util_next: Utility | None = None,
) -> dict[str, Any]:
    """Понимание на конец дня. Плюс «знает, но не отдаёт» (владелец 28.09): топ-10/40 по вере
    самой ленты среди ещё не решённого (`exclude`) — сколько из него ей нравится завтра
    (`util_next`, у дрейфа вкус меняется). Сравнивается с тем, что лента на следующий день
    реально показала: разница — цена правил выдачи (квоты, свежесть, разведка)."""
    from app.core.config import get_settings
    from app.services import feed_profile

    s = get_settings()
    prof = await feed_profile.live_profile(
        session, redis, s, user_id=user_id, lane=lane, surface=feed_profile.SRC_SHOP
    )
    full = await belief(session, redis, prof, user_id=user_id, position=position, filters=filters)
    feats: dict[int, Any] = {}
    for i in range(0, len(pool), _CHUNK):
        feats.update(await feed_profile.shop_features(session, list(pool[i : i + _CHUNK]), s))
    ids = [i for i in pool if i in feats and i in full]
    live_only = feed_profile.score_many(prof, [feats[i] for i in ids], seed=None).scores
    sc = [full[i] for i in ids]
    sl = [live_only[i] for i in ids]
    uu = [util.u.get(i, 0.0) for i in ids]
    mean_sc = sum(sc) / len(sc) if sc else 0.0

    # Оси. Правда: log2(средняя u вещей со значением / средняя u всех). Выученное: средняя вера
    # ленты по тем же вещам минус средняя вера по всем — МАРГИНАЛ, как и правда. Сравнивать
    # правду с `prof.terms` нельзя: лента учит иерархически (атомик — остаток к группе, цвет —
    # к атомику), и любимый атомик внутри любимой группы выглядел бы там нулём или минусом.
    mass: dict[tuple[str, str], list[float]] = defaultdict(lambda: [0.0, 0.0, 0.0])
    for i in ids:
        for key in feats[i].feats():
            cell = mass[key]
            cell[0] += util.u.get(i, 0.0)
            cell[1] += 1.0
            cell[2] += full[i]
    mean_all = sum(uu) / len(uu) if uu else 0.0
    axes: dict[str, Any] = {}
    for axis in AXES:
        vals = [(v, c) for (f, v), c in mass.items() if f == axis and c[1] >= MIN_SUPPORT]
        if len(vals) < 2 or mean_all <= 0:
            continue
        true = {v: math.log2(max(c[0] / c[1], 1e-6) / mean_all) for v, c in vals}
        learned = {v: c[2] / c[1] - mean_sc for v, c in vals}
        keys = sorted(true)
        top_true = sorted(keys, key=lambda v: -true[v])[:3]
        top_learned = sorted(keys, key=lambda v: -learned[v])[:3]
        axes[axis] = {
            "values": len(keys),
            "spearman": spearman([true[v] for v in keys], [learned[v] for v in keys]),
            "top_true": [(v, round(true[v], 2), round(learned[v], 3)) for v in top_true],
            "top_hits": len(set(top_true) & set(top_learned)),
            "worst_true": [
                (v, round(true[v], 2), round(learned[v], 3))
                for v in sorted(keys, key=lambda v: true[v])[:2]
            ],
        }
    return {
        "day": day,
        "decisions": round(prof.n_lane, 1),
        "trust": round(prof.trust, 3),
        # Полная вера ленты (живой профиль + профиль Shop) — главное число пункта 2.
        "spearman": spearman(sc, uu),
        "auc": soft_auc(sc, uu),
        # Только живой профиль: чему научилась именно учёба на сигналах.
        "spearman_live": spearman(sl, uu),
        "auc_live": soft_auc(sl, uu),
        # Разброс веры: у шумной персоны уверенного профиля быть не должно.
        "belief_sd": math.sqrt(sum((x - mean_sc) ** 2 for x in sc) / len(sc)) if sc else None,
        **_top_k(ids, full, live_only, util_next or util, exclude),
        "axes": axes,
    }


def _top_k(
    ids: Sequence[int],
    full: dict[int, float],
    live_only: dict[int, float],
    util: Utility,
    exclude: frozenset[int],
) -> dict[str, float | None]:
    """Средняя u лучших по вере ленты / по живому профилю / по правде среди нерешённого."""
    rest = [i for i in ids if i not in exclude]
    out: dict[str, float | None] = {}
    for k in (10, 40):
        by_belief = sorted(rest, key=lambda i: (-full[i], i))[:k]
        by_live = sorted(rest, key=lambda i: (-live_only[i], i))[:k]
        out[f"belief_top{k}_u"] = _mean(util.u.get(i, 0.0) for i in by_belief)
        out[f"live_top{k}_u"] = _mean(util.u.get(i, 0.0) for i in by_live)
        out[f"oracle_top{k}_u"] = _mean(
            sorted((util.u.get(i, 0.0) for i in rest), reverse=True)[:k]
        )
    out["rest_mean_u"] = _mean(util.u.get(i, 0.0) for i in rest)
    return out


def persona_result(
    run: Any, *, ghost: Sequence[int], pool: Sequence[ItemView], shop_profile: dict[str, Any]
) -> dict[str, Any]:
    """Итог персоны за прогон; `filters` — шторка, выставленная на самом деле."""
    p: Persona = run.persona
    pool_ids = [it.id for it in pool]
    store_of = {it.id: it.store for it in pool}
    sessions: list[dict[str, Any]] = []
    for sess in sorted({x.session for x in run.shown}):
        util: Utility = run.utils[sess]
        shown = [x for x in run.shown if x.session == sess]
        n = len(shown)
        before = run.decided_before.get(sess, frozenset())
        remaining = [i for i in pool_ids if i not in before]
        base_ids = [i for i in ghost if i not in before][:n]
        top = sorted((util.u.get(i, 0.0) for i in remaining), reverse=True)[:n]
        shown_u = _mean(x.u for x in shown)
        base_u = _mean(util.u.get(i, 0.0) for i in base_ids)
        oracle_u = _mean(top)
        rand_u = _mean(util.u.get(i, 0.0) for i in remaining)
        gap = None
        if shown_u is not None and base_u is not None and oracle_u is not None:
            if oracle_u - base_u > 0.01:
                gap = (shown_u - base_u) / (oracle_u - base_u)
        ranked = [x for x in shown if not x.explore]
        sessions.append(
            {
                "session": sess,
                "cards": n,
                "hearts": sum(1 for x in shown if x.heart),
                "outs": sum(1 for x in shown if x.out),
                "explore": n - len(ranked),
                "shown_u": shown_u,
                "ranked_u": _mean(x.u for x in ranked),
                "base_u": base_u,
                "oracle_u": oracle_u,
                "random_u": rand_u,
                "gap_closed": gap,
                "stores": len({store_of.get(x.product_id) for x in shown}),
            }
        )
    curve: list[float | None] = []
    for b in range(0, len(run.shown), 10):
        curve.append(_mean(x.u for x in run.shown[b : b + 10]))
    loves = [i for i in pool_ids if run.utils[max(run.utils)].u.get(i, 0.0) >= 0.5]
    shown_ids = {x.product_id for x in run.shown}
    return {
        "id": p.id,
        "name": p.name,
        "about": p.about,
        "archetype": p.archetype,
        "position": p.position,
        "city": p.city,
        "like_rate": p.like_rate,
        "drift_from": p.drift_from if p.drift else None,
        "pool": len(pool_ids),
        "loves": len(loves),
        "loves_shown": len(shown_ids & set(loves)),
        "sessions": sessions,
        "curve": curve,
        # Показанное целиком: [сессия, страница, позиция, товар, разведка, сердце, уход, u].
        "shown": [
            [
                x.session,
                x.page,
                x.pos,
                x.product_id,
                int(x.explore),
                int(x.heart),
                int(x.out),
                round(x.u, 4),
            ]
            for x in run.shown
        ],
        "understanding": run.understanding,
        "understanding0": run.understanding0,
        "onboarding": run.onboarding,
        "mood": run.mood,
        "sizes": list(p.sizes),
        "filters": run.filters,
        "budget": [p.taste.price_lo, p.taste.price_hi, p.taste.price_max],
        "shop_profile": shop_profile,
    }
