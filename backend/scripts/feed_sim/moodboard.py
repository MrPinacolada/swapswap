"""Мудборд за персону (волна 3, подстройка `STYLE_FEED_*`, владелец 21.10).

Персона «проходит» прежнюю анкету (профиль тем же расчётом, ручки сняты шагом 7 мудборда v4), а
ответы берутся из её скрытого вкуса —
той же правды, по которой считаются метрики. Доска для неё — это совпадение осей доски (стиль,
силуэт, посадка, длина, материал, принт) и её палитры с её вкусом, плюс шум: живой человек
отвечает неточно, и «пока не знаю» бывает часто. Цвета — её любимые семьи, «не хочу» — только то,
что она явно не носит (мини, оверсайз, принты): чипов со стразами и рюшами в её вкусе нет.

Знак (`--signs random`) — случайный: у синтетического человека знак со вкусом не связан, как и в
жизни, поэтому прогон показывает, во что обходится слагаемое знака как шум.
"""

from __future__ import annotations

import random
from typing import Any

from app.services.autopost import zodiac
from app.services.style_dicts import DICTS

from .model import Persona

#: Ось доски → ось вкуса персоны.
AXIS_MAP = {
    "styles": "style",
    "silhouette": "silhouette",
    "fit": "fit",
    "length": "length",
    "material": "material",
    "print": "print",
}
LIKE_AT = 0.35
ME_AT = 1.0
NOISE = 0.5
COLOR_AT = 0.8
AVOID_AT = -1.5
NON_SOLID = ("FLORAL", "GRAPHIC", "ANIMAL", "POLKA_DOT")


def board_affinity(p: Persona, n: int) -> float:
    """Насколько доска «её», в шкале вкуса: по каждой оси, где у неё есть вкус, — среднее её
    весов по кодам доски (с весами доски), оси складываются, цвета палитры — ещё одной осью.
    Сумма, а не среднее: доску «узнают» по тому, что в ней есть её, остальное не мешает."""
    t = p.taste_at(1)
    b = DICTS.boards[n]
    total = 0.0
    for axis, table in b.axes.items():
        mine = AXIS_MAP.get(axis)
        if mine is None or not t.prefs.get(mine) or not table:
            continue
        total += sum(w * t.w(mine, code) for code, w in table.items()) / sum(table.values())
    fams = [c.family for c in b.palette]
    if fams and t.prefs.get("color"):
        total += sum(t.w("color", f) for f in fams) / len(fams)
    return total


def answer(p: Persona, deck: list[int], rng: random.Random) -> dict[str, Any]:
    t = p.taste_at(1)
    boards: dict[str, str] = {}
    status: dict[str, str] = {}
    for n in deck:
        a = board_affinity(p, n) + rng.gauss(0.0, NOISE)
        verdict = "like" if a > LIKE_AT else "no" if a < -LIKE_AT else "unsure"
        boards[str(n)] = verdict
        if verdict == "like":
            status[str(n)] = "me" if a > ME_AT else "pretty"
    loved = sorted(
        ((w, fam) for fam, w in t.prefs.get("color", {}).items() if w >= COLOR_AT), reverse=True
    )
    colors: list[str] = []
    for _w, fam in loved:
        key = next(
            (k for k, sw in DICTS.colors.items() if sw.family == fam and k not in colors), None
        )
        if key is not None:
            colors.append(key)
        if len(colors) == 3:
            break
    avoid: list[str] = []
    if t.w("length", "SHORT") <= AVOID_AT:
        avoid.append("mini")
    if t.w("fit", "OVERSIZE") <= AVOID_AT:
        avoid.append("oversize")
    prints = [t.w("print", x) for x in NON_SOLID]
    if prints and sum(prints) / len(prints) <= AVOID_AT / 2 and min(prints) <= AVOID_AT:
        avoid.append("prints")
    out: dict[str, Any] = {"boards": boards, "status": status, "colors": colors}
    if avoid:
        out["avoid"] = avoid
    return out


async def apply(sm: Any, user_id: int, answers: dict[str, Any]) -> dict[str, Any]:
    """Профиль из ответов — тем же расчётом, что у прошедших прежнюю анкету (её ручки сняты шагом 7
    мудборда v4); → лупа профиля (для отчёта)."""
    from app.services import style_service

    async with sm() as session, session.begin():
        row = await style_service.seed_legacy_profile(session, None, user_id, answers)
        words = list(row.words or [])
    return {
        "liked": sum(1 for v in answers["boards"].values() if v == "like"),
        "no": sum(1 for v in answers["boards"].values() if v == "no"),
        "colors": answers.get("colors", []),
        "avoid": answers.get("avoid", []),
        "words": words,
    }


def deck() -> list[int]:
    """Доски первой колоды прежней анкеты — из словаря."""
    return list(DICTS.first)


def random_sign(rng: random.Random) -> str:
    return rng.choice([p.key for p in zodiac.profiles()])
