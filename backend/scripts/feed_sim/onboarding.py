"""Старт по образам (владелец 28.09): вместо анкеты человек оценивает 10 образов, и лента
начинает не с нуля. Здесь — симуляция, чтобы понять, окупается ли это, ДО экрана и гейтов.

Образ — 2–3 вещи каталога одного стиля (верх + низ + обувь/сумка, платье + обувь/верхний слой;
в детской ленте — детские атомики). Персона оценивает образ по своему скрытому вкусу: ценность
образа — средний «зацепило взглядом» (`Utility.interest`) его вещей.

Варианты ответа:
- `slider` / `slider-random`: ползунок 0…1 на 10 образах — подобранных под разнообразие / случайных.
  Ползунок каждый двигает по-своему: у персоны свой сдвиг шкалы и шум, как у живых людей;
- `pairs`: 10 пар «что ближе?» из 20 подобранных образов, в паре — самые непохожие.

Ответы ложатся в журнал решений (`shop_signal_service.record_decision`) решениями по вещам
образа: высокая оценка / выбранный в паре — сердце, средняя — долгий взгляд без сердца, низкая /
отвергнутый — быстрый скип. Это грубая модель того, как настоящая фича подала бы ответы ленте
(там у них будет свой вес), но для «окупается или нет» её достаточно.
"""

from __future__ import annotations

import math
import random
import statistics as st
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from .model import ItemView, Persona, Utility

LOOKS = 10
POOL_LOOKS = 400

# Шаблоны образа: слоты по группе (взрослая лента) или атомику (детская); «|» — любой из.
_MAIN: tuple[tuple[str, ...], ...] = (
    ("TOPS", "BOTTOMS", "FOOTWEAR|BAGS"),
    ("DRESSES", "FOOTWEAR|BAGS|OUTERWEAR"),
    ("OUTERWEAR", "TOPS", "BOTTOMS"),
)
_KIDS: tuple[tuple[str, ...], ...] = (
    ("KIDS_TOPS", "KIDS_BOTTOMS", "KIDS_FOOTWEAR|KIDS_OUTERWEAR|KIDS_ACCESSORIES"),
    ("KIDS_DRESSES", "KIDS_FOOTWEAR|KIDS_ACCESSORIES|KIDS_OUTERWEAR"),
    ("KIDS_OUTERWEAR", "KIDS_TOPS", "KIDS_BOTTOMS"),
)


@dataclass(frozen=True)
class Look:
    items: tuple[int, ...]
    feats: frozenset[tuple[str, str]]


def _key(it: ItemView, kids: bool) -> str | None:
    return it.atom if kids else it.group


def _feats(items: Sequence[ItemView]) -> frozenset[tuple[str, str]]:
    out: set[tuple[str, str]] = set()
    for it in items:
        if it.atom:
            out.add(("atom", it.atom))
        if it.colors:
            out.add(("color", it.colors[0]))
        for s in it.styles[:1]:
            out.add(("style", s))
        if it.print:
            out.add(("print", it.print))
        if it.silhouette:
            out.add(("silhouette", it.silhouette))
        out.add(("store", it.store))
    return frozenset(out)


def build_pool(items: Sequence[ItemView], kids: bool, rng: random.Random) -> list[Look]:
    """Образы одного стиля: якорь — случайная вещь первого слота, остальные слоты — вещи того
    же первого стиль-тега, если такие есть."""
    by_key: dict[str, list[ItemView]] = {}
    for it in items:
        k = _key(it, kids)
        if k:
            by_key.setdefault(k, []).append(it)
    templates = _KIDS if kids else _MAIN
    pool: list[Look] = []
    seen: set[tuple[int, ...]] = set()
    for _ in range(POOL_LOOKS * 4):
        if len(pool) >= POOL_LOOKS:
            break
        tpl = rng.choice(templates)
        first = by_key.get(tpl[0]) or []
        if not first:
            continue
        anchor = rng.choice(first)
        style = anchor.styles[0] if anchor.styles else None
        chosen = [anchor]
        for slot in tpl[1:]:
            cands = [it for k in slot.split("|") for it in by_key.get(k, [])]
            same = [it for it in cands if style and it.styles and it.styles[0] == style]
            pick_from = same or cands
            if pick_from:
                chosen.append(rng.choice(pick_from))
        if len(chosen) < 2:
            continue
        key = tuple(sorted(it.id for it in chosen))
        if key in seen:
            continue
        seen.add(key)
        pool.append(Look(items=key, feats=_feats(chosen)))
    return pool


def designed(pool: Sequence[Look], k: int) -> list[Look]:
    """Набор под разнообразие: жадно берём образ с наибольшей суммой 1/(1 + уже покрыто) по его
    признакам — каждый следующий показывает то, чего в наборе ещё нет."""
    counts: dict[tuple[str, str], int] = {}
    left = list(pool)
    out: list[Look] = []
    while left and len(out) < k:
        best = max(left, key=lambda lk: sum(1.0 / (1 + counts.get(f, 0)) for f in lk.feats))
        left.remove(best)
        out.append(best)
        for f in best.feats:
            counts[f] = counts.get(f, 0) + 1
    return out


def pairs(looks: Sequence[Look]) -> list[tuple[Look, Look]]:
    """Пары из самых непохожих образов (меньше общих признаков)."""
    left = list(looks)
    out: list[tuple[Look, Look]] = []
    while len(left) >= 2:
        a = left.pop(0)
        b = min(left, key=lambda lk: len(a.feats & lk.feats))
        left.remove(b)
        out.append((a, b))
    return out


def _value(look: Look, util: Utility) -> float:
    return st.mean(util.interest.get(i, 0.0) for i in look.items)


@dataclass(frozen=True)
class Answer:
    """Решение по вещи образа для журнала: сердце или скип с вниманием."""

    product_id: int
    heart: bool
    dwell_ms: int
    info: bool


def _decisions(look: Look, level: str) -> list[Answer]:
    if level == "high":
        return [Answer(i, True, 6000, True) for i in look.items]
    if level == "mid":
        return [Answer(i, False, 5000, True) for i in look.items]
    return [Answer(i, False, 700, False) for i in look.items]


def answer(
    p: Persona, util: Utility, pool: Sequence[Look], mode: str, rng: random.Random
) -> tuple[list[Answer], dict[str, Any]]:
    """Ответы персоны на старт в режиме `mode` и сводка (что показали, что ответила)."""
    if mode == "pairs":
        shown = designed(pool, 2 * LOOKS)
        out: list[Answer] = []
        chosen_values: list[float] = []
        for a, b in pairs(shown):
            va, vb = _value(a, util), _value(b, util)
            # Брэдли — Терри по разнице «зацепило»: при близких образах выбор почти монетка.
            prob_a = 1.0 / (1.0 + math.exp(-8.0 * (va - vb)))
            win, lose = (a, b) if rng.random() < prob_a else (b, a)
            chosen_values.append(max(va, vb))
            out += _decisions(win, "high") + _decisions(lose, "low")
        return out, {"mode": mode, "looks": 2 * LOOKS, "answers": len(chosen_values)}
    looks = designed(pool, LOOKS) if mode == "slider" else rng.sample(list(pool), LOOKS)
    values = [_value(lk, util) for lk in pool]
    mu, sd = st.mean(values), (st.pstdev(values) or 1.0)
    bias = rng.gauss(0.0, 0.15)  # у каждого своя манера двигать ползунок
    out = []
    ratings: list[float] = []
    for lk in looks:
        z = (_value(lk, util) - mu) / sd
        r = min(max(0.5 + 0.2 * z + bias + rng.gauss(0.0, 0.08), 0.0), 1.0)
        ratings.append(r)
        level = "high" if r >= 0.65 else "mid" if r >= 0.45 else "low"
        out += _decisions(lk, level)
    return out, {"mode": mode, "looks": LOOKS, "ratings": [round(r, 2) for r in ratings]}


async def apply(session: Any, redis: Any, user_id: int, answers: Sequence[Answer]) -> None:
    """Ответы — в журнал решений тем же путём, что сердца и скипы ленты."""
    from app.models.enums import ShopInteractionOutcome
    from app.schemas.shop import ShopDecisionIn
    from app.services import shop_signal_service

    for a in answers:
        body = ShopDecisionIn(
            dwell_ms=a.dwell_ms, photo_views=1, zoomed=False, info_opened=a.info, position=0
        )
        await shop_signal_service.record_decision(
            session,
            user_id=user_id,
            product_id=a.product_id,
            outcome=ShopInteractionOutcome.HEART if a.heart else ShopInteractionOutcome.SKIP,
            body=body,
            redis=redis,
        )
    await session.commit()
