"""Волна 3 (`14-wave3-spec.md` 4.1, 4.6): стиль-профиль в подборе образов.

Главный замок — регресс: без лупы профиля `generate` побайтно повторяет снимок до волны (20
шкафов × 3 погоды × 3 seed × слейт 1 и 3, `fixtures/outfit_golden.json`, снят с кода до правки).
"""

from __future__ import annotations

import json
from pathlib import Path

from app.models.wardrobe_item import WardrobeItem
from app.services import outfit_service, style_dicts
from app.services.outfit_service import generate, style_bucket
from app.services.weather_score import Conditions
from tests.outfit_golden_cases import snapshot

MILD = Conditions(t_ref=18.0)
_ids = iter(range(10_000, 20_000))


def _item(group: str, *, title: str | None = None, **attrs: object) -> WardrobeItem:
    wi = WardrobeItem()
    wi.id = next(_ids)
    wi.group_key = group
    wi.warmth = None
    wi.title = title
    wi.visual_attrs = dict(attrs)
    return wi


def test_without_style_the_result_is_byte_for_byte_the_old_one() -> None:
    golden = json.loads((Path(__file__).parent / "fixtures" / "outfit_golden.json").read_text())
    assert json.loads(json.dumps(snapshot(outfit_service.generate))) == golden


def test_style_reorders_only_among_equal_weather() -> None:
    grey_top = _item("TOPS", color_primary="GREY")
    red_top = _item("TOPS", color_primary="RED")
    bottom = _item("BOTTOMS", color_primary="BLACK")
    items = [red_top, grey_top, bottom]
    lens = {"families": ["GREY", "BLACK"], "axes": {}, "avoid": []}
    for seed in range(5):
        first = generate(items, MILD, count=1, seed=seed, style=lens)[0]
        assert grey_top.id in first.item_ids  # её палитра впереди при равной погоде
    # Погода главнее: лупа не пересиливает погодный балл.
    out = generate(items, MILD, count=3, seed=1, style=lens)
    assert [o.weather_score for o in out] == sorted((o.weather_score for o in out), reverse=True)


def test_avoid_demotes_her_item_but_never_empties_the_slate() -> None:
    mini = _item("BOTTOMS", length="SHORT", color_primary="BLACK")
    top = _item("TOPS", color_primary="WHITE")
    lens = {"families": [], "axes": {}, "avoid": ["mini"]}
    out = generate([mini, top], MILD, count=1, seed=3, style=lens)
    assert out and mini.id in out[0].item_ids  # единственный низ: вниз, но не вон
    assert style_bucket(out[0], lens) == -1


def test_same_seed_same_result_with_style() -> None:
    items = [_item("TOPS", color_primary=c) for c in ("GREY", "RED", "BLUE")] + [
        _item("BOTTOMS", color_primary=c) for c in ("BLACK", "BEIGE")
    ]
    lens = {"families": ["BLUE"], "axes": {"fit": {"SLIM": 1.0}}, "avoid": []}
    a = generate(items, MILD, count=3, seed=11, style=lens)
    b = generate(items, MILD, count=3, seed=11, style=lens)
    assert [o.item_ids for o in a] == [o.item_ids for o in b]


def test_avoid_matcher_rules() -> None:
    d = style_dicts.DICTS.avoid
    hit = style_dicts.avoid_hit
    assert hit(d["mini"], attrs={"length": "SHORT"}, title="Юбка", group="BOTTOMS")
    assert not hit(d["mini"], attrs={"length": "SHORT"}, title="Шорты джинсовые", group="BOTTOMS")
    assert not hit(d["mini"], attrs={"length": "SHORT"}, title="Топ", group="TOPS")
    assert hit(d["heels"], attrs={}, title="Туфли на каблуке", group="FOOTWEAR")
    assert not hit(d["heels"], attrs={}, title="Каблук-рюмочка брелок", group="ACCESSORIES")
    assert hit(d["prints"], attrs={"print": "FLORAL"}, title=None, group="DRESSES")
    assert not hit(d["prints"], attrs={"print": "SOLID"}, title=None, group="DRESSES")
    assert hit(d["rhinestones"], attrs={}, title="Платье с пайетками", group="DRESSES")
