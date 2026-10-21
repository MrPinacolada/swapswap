"""Синтетические шкафы для регресс-снимка подбора образов (волна 3, `14-wave3-spec.md` 4.6): при
`style=None` новый `outfit_service.generate` обязан отдавать побайтно то же, что до волны."""

from __future__ import annotations

import random

from app.models.enums import WardrobeWarmth
from app.models.wardrobe_item import WardrobeItem
from app.services.weather_score import Conditions

GROUPS = ("TOPS", "BOTTOMS", "DRESSES", "OUTERWEAR", "FOOTWEAR", "BAGS", "ACCESSORIES")
WARMTH = (None, *list(WardrobeWarmth))
COLORS = ("BLACK", "WHITE", "GREY", "BEIGE", "RED", "BLUE", "PINK", "GREEN")
WEATHER = {
    "hot": Conditions(t_ref=28.0),
    "mild": Conditions(t_ref=12.0, swing_c=9.0),
    "frost": Conditions(t_ref=-15.0, snow=True),
}
SEEDS = (0, 7, 42)


def wardrobes() -> list[list[WardrobeItem]]:
    rnd = random.Random(20261021)  # noqa: S311
    out: list[list[WardrobeItem]] = []
    next_id = 1
    for _ in range(20):
        items: list[WardrobeItem] = []
        for _ in range(rnd.randint(2, 14)):
            wi = WardrobeItem()
            wi.id = next_id
            next_id += 1
            wi.group_key = rnd.choice(GROUPS)
            wi.warmth = rnd.choice(WARMTH)
            wi.visual_attrs = {"color_primary": rnd.choice(COLORS)}
            wi.title = None
            items.append(wi)
        out.append(items)
    return out


def snapshot(generate: object) -> list[list[object]]:
    rows: list[list[object]] = []
    for wi, items in enumerate(wardrobes()):
        for name, c in WEATHER.items():
            for seed in SEEDS:
                for count in (1, 3):
                    res = generate(items, c, count=count, seed=seed)  # type: ignore[operator]
                    rows.append(
                        [
                            wi,
                            name,
                            seed,
                            count,
                            [
                                [[str(s), w.id] for s, w in o.members] + [o.off_weather]
                                for o in res
                            ],
                        ]
                    )
    return rows
