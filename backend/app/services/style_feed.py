"""Стиль-профиль и знак в ленте магазинов (SWAP 2.0, волна 3, `14-wave3-spec.md` 4.3).

Своё слагаемое скора ВНЕ доверия вкуса: персональная часть живого профиля умножается на
T(n) = n/(n+k) (`feed_profile._finalize`), и у новенькой без решений она 0. Положи профиль туда —
заявленное словами обнулилось бы на холодном старте, ровно там, где оно нужнее всего. Вес убывает
с её решениями, но с полом (`style_feed_floor`).

- Совпадение товара с лупой — среднее по известным признакам, в [0, 1], как у её вещей
  (`outfit_service.item_style_score`): палитра, посадка, силуэт, длина, вид материала, принт,
  главный стиль. Товар без признаков — 0, не минус.
- «Не хочу»: по уверенному признаку (`attr` — длина, посадка, принт по слову магазина или
  уверенному Sonnet) — исключение; по названию (`stem`) — штраф: узнаётся не всегда.
- Знак — свой член, слабее: основной цвет товара в фирменных цветах знака. На карточке ярлыков
  «по знаку» нет.
- «В твоём направлении» (тап по строке на результате мудборда) — вес ×`focus_mult`, «не хочу»
  целиком фильтром.

Все выражения читают только `ShopProduct` и `ShopProductFeatures` (LEFT JOIN): группа чипа
раскрывается в атомики по кэшу справочника, поэтому джойн категорий не нужен ни колоде, ни
ε-подмесу, ни счёту границы стадии.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import Float, case, false, func, literal, null, or_, true
from sqlalchemy.sql.elements import ColumnElement

from app.core.config import Settings
from app.models.category import Category
from app.models.shop import ShopProduct
from app.models.shop_product_features import SOURCE_SONNET, ShopProductFeatures
from app.services import shop_attr_lexicon as lex
from app.services import shop_features, style_dicts
from app.services.autopost import zodiac
from app.services.fashion import vocab as fashion_vocab

#: Цвета палитры профиля: первые — её главные (как `outfit_service._STYLE_TOP_FAMILIES`).
TOP_FAMILIES = 3
#: Совпадение цвета со второстепенной семьёй палитры.
SECOND_FAMILY = 0.6


#: Все виды принта, кроме однотона: чип «Принты» узнаёт любой принт, и общее «с принтом» тоже.
_ALL_PRINTS: frozenset[str] = style_dicts.AXES["print"] - {lex.PRINT_SOLID}


#: Метасимволы регулярных выражений Postgres (ARE): в стемах их нет, но экранируем на случай
#: правки словаря.
_RE_META = frozenset("\\.^$|?*+()[]{}")


def _stems_hit(title: ColumnElement[Any], stems: Iterable[str]) -> ColumnElement[bool]:
    """Название содержит любой из стемов — одним регулярным выражением: `lower(title)` и проход по
    строке один раз на чип, а не на каждый стем (бенч ленты 21.10)."""
    alts = ("".join(f"\\{c}" if c in _RE_META else c for c in stem.lower()) for stem in stems)
    return title.op("~")("|".join(alts))


def avoid_sql(
    keys: Iterable[str],
    *,
    detect: str | None = None,
    atom_groups: Mapping[str, str] | None = None,
) -> ColumnElement[bool] | None:
    """Товар попадает под её «не хочу» — SQL-близнец `style_dicts.avoid_hit` для каталога.

    Признак — по правилу оси (`shop_features.axis_value_sql`: слово магазина, уверенный Sonnet);
    стем — по названию. Запросу нужен LEFT JOIN `ShopProductFeatures` и, без `atom_groups`,
    `Category`; с `atom_groups` (атомик → группа, `feed_profile.category_groups`) группа чипа
    раскрывается в атомики, и джойн категорий не нужен. `detect` — только чипы этого способа
    (`attr` | `stem`). NULL-признак не попадание: строка без признаков проходит. Нет известных
    чипов — `None`."""
    hits: list[ColumnElement[bool]] = []
    title = func.lower(ShopProduct.title)
    for key in keys:
        chip = style_dicts.DICTS.avoid.get(key)
        if chip is None or (detect is not None and chip.detect != detect):
            continue
        parts: list[ColumnElement[bool]] = []
        if chip.whole:
            parts.append(true())
        elif chip.axis == "color":
            parts.append(shop_features.effective_color_sql().in_(sorted(chip.values)))
        elif chip.axis == "print":
            parts.append(
                shop_features.has_print_sql()
                if chip.values >= _ALL_PRINTS
                else shop_features.print_value_sql().in_(sorted(chip.values))
            )
        elif chip.axis is not None:
            parts.append(shop_features.axis_value_sql(chip.axis).in_(sorted(chip.values)))
        if chip.stems:
            parts.append(_stems_hit(title, chip.stems))
        hit = or_(*parts)
        if chip.categories:
            # Вид вещи точнее группы: «юбки миди» — только юбки, не брюки той же группы.
            hit = hit & ShopProduct.category_key.in_(sorted(chip.categories))
        elif chip.groups and atom_groups is not None:
            atoms = sorted(a for a, g in atom_groups.items() if g in chip.groups)
            hit = hit & ShopProduct.category_key.in_(atoms or [""])
        elif chip.groups:
            hit = hit & Category.group_key.in_(sorted(chip.groups))
        if chip.except_stems:
            hit = hit & ~func.coalesce(_stems_hit(title, chip.except_stems), false())
        hits.append(func.coalesce(hit, false()))
    return or_(*hits) if hits else None


@dataclass(frozen=True)
class StyleTerm:
    """Слагаемое скора (или `None`) и условия «не показывать» для каталога ленты."""

    score: ColumnElement[Any] | None = None
    exclude: list[ColumnElement[bool]] = field(default_factory=list)

    @property
    def active(self) -> bool:
        return self.score is not None or bool(self.exclude)


NONE = StyleTerm()


def decay(s: Settings, n_decisions: float) -> float:
    """Доля веса: 1 на холодном старте, ½ на `half_n` решениях, не ниже пола."""
    k = s.style_feed_half_n
    return max(k / (k + max(n_decisions, 0.0)), s.style_feed_floor)


def weight(s: Settings, n_decisions: float, *, focus: bool = False) -> float:
    """Вес профиля с убыванием; в «В твоём направлении» — усиленный."""
    return s.style_feed_w * (s.style_feed_focus_mult if focus else 1.0) * decay(s, n_decisions)


def _weight_of(table: Mapping[str, float], value: ColumnElement[Any]) -> ColumnElement[Any]:
    """Вес значения признака для числителя среднего: не в профиле или неизвестен — 0.

    Простой `CASE value WHEN … THEN …` вычисляет `value` один раз, а NULL сам падает в `ELSE`:
    выражение признака (слово магазина, уверенный Sonnet) — несколько CASE над строкой признаков,
    и на ~12 тыс. строк каталога каждое лишнее вычисление видно в задержке страницы (бенч 21.10:
    прежний `CASE WHEN v IS NULL … ELSE jsonb ->> v` считал признак 4–6 раз, +26 мс на странице)."""
    return case(
        {str(k): float(w) for k, w in table.items()}, value=value, else_=literal(0.0, Float)
    )


def _known(value: ColumnElement[Any]) -> ColumnElement[Any]:
    """Признак известен — входит в знаменатель среднего."""
    return case((value.is_(None), literal(0.0, Float)), else_=literal(1.0, Float))


def _sure_sonnet(col: Any) -> ColumnElement[Any]:
    f = ShopProductFeatures
    return case(
        (
            (f.source == SOURCE_SONNET)
            & (f.attrs_confidence >= shop_features.SCORE_MIN_CONFIDENCE),
            col,
        ),
        else_=null(),
    )


def _value_exprs() -> dict[str, ColumnElement[Any]]:
    """Значения признаков товара для совпадения: цвет и оси по их правилам источников."""
    f = ShopProductFeatures
    return {
        "color": shop_features.effective_color_sql(),
        "fit": shop_features.axis_value_sql(lex.AXIS_FIT),
        "silhouette": shop_features.axis_value_sql(lex.AXIS_SILHOUETTE),
        "length": shop_features.axis_value_sql(lex.AXIS_LENGTH),
        "print": shop_features.print_value_sql(),
        "material": _sure_sonnet(f.material_look),
        "styles": _sure_sonnet(f.style_tags[1]),
    }


def match_sql(lens: Mapping[str, Any]) -> ColumnElement[Any] | None:
    """Совпадение товара с лупой, [0, 1]: среднее по известным признакам. Пустая лупа — `None`.

    Неизвестный признак в среднее не входит, известный, но не из профиля, — входит нулём.
    Запросу нужен LEFT JOIN `ShopProductFeatures`."""
    cols = _value_exprs()
    pairs: list[tuple[ColumnElement[Any], ColumnElement[Any]]] = []
    families = [str(x) for x in lens.get("families") or ()]
    if families:
        palette = {f: 1.0 if i < TOP_FAMILIES else SECOND_FAMILY for i, f in enumerate(families)}
        pairs.append((_weight_of(palette, cols["color"]), _known(cols["color"])))
    axes: Mapping[str, Mapping[str, float]] = lens.get("axes") or {}
    for axis in ("fit", "silhouette", "length", "print", "material", "styles"):
        table = axes.get(axis)
        if table:
            pairs.append((_weight_of(table, cols[axis]), _known(cols[axis])))
    if not pairs:
        return None
    num: ColumnElement[Any] = pairs[0][0]
    den: ColumnElement[Any] = pairs[0][1]
    for w, k in pairs[1:]:
        num = num + w
        den = den + k
    return num / func.greatest(den, literal(1.0, Float))


def sign_rank_sql(p: zodiac.Profile) -> ColumnElement[Any]:
    """Грубый скор вещи под знак, 0…1 — `zodiac.score` в SQL по одному совпадению на ось: стиль
    0.5, вид материала 0.3, цвет 0.2. Общий у ленты «В духе знака» и добора автопостинга
    (`autopost.service._zodiac_rank_sql`)."""

    def any_of(axis: str, values: Iterable[str]) -> ColumnElement[bool]:
        conds = [fashion_vocab.matches_sql(axis, v) for v in sorted(values)]
        return or_(*conds) if conds else false()

    weighted = (
        (0.5, fashion_vocab.AXIS_STYLE, p.styles),
        (0.3, fashion_vocab.AXIS_MATERIAL, p.materials),
        (0.2, fashion_vocab.AXIS_COLOR, p.colors),
    )
    total: ColumnElement[Any] = literal(0.0)
    for w, axis, values in weighted:
        total = total + case((any_of(axis, values), literal(w)), else_=literal(0.0))
    return total


def sign_avoid_sql(p: zodiac.Profile) -> ColumnElement[bool] | None:
    """Вещь из «не подходит» знака (цвет, принт, вид материала, стиль). Признак неизвестен — не
    попадание: без `coalesce` NULL выкинул бы из ленты всё без признаков."""
    pairs = [
        *((fashion_vocab.AXIS_COLOR, v) for v in sorted(p.avoid.colors)),
        *((fashion_vocab.AXIS_PRINT, v) for v in sorted(p.avoid.prints)),
        *((fashion_vocab.AXIS_MATERIAL, v) for v in sorted(p.avoid.materials)),
        *((fashion_vocab.AXIS_STYLE, v) for v in sorted(p.avoid.styles)),
    ]
    if not pairs:
        return None
    return func.coalesce(or_(*(fashion_vocab.matches_sql(a, v) for a, v in pairs)), false())


def build(
    s: Settings,
    lens: Mapping[str, Any] | None,
    sign_key: str | None,
    *,
    n_decisions: float,
    atom_groups: Mapping[str, str],
    focus: bool = False,
    sign_focus: bool = False,
) -> StyleTerm:
    """Слагаемое ленты по лупе профиля и знаку. Флаг выключен или ничего нет — `NONE`.

    `sign_focus` — лента «В духе знака» (кнопка на карте знака): наверху вещи по профилю знака
    (стиль, материал, цвет) с весом режима «В твоём направлении», «не подходит» знака и её «не
    хочу» — фильтром. Мудборд в этом режиме не участвует: лента про знак."""
    if not s.style_feed_enabled:
        return NONE
    lens = lens or {}
    if sign_focus:
        sign_p = zodiac.by_key(sign_key)
        if sign_p is None:
            return NONE
        exclude_s: list[ColumnElement[bool]] = []
        hers = avoid_sql([str(k) for k in lens.get("avoid") or ()], atom_groups=atom_groups)
        if hers is not None:
            exclude_s.append(~hers)
        theirs = sign_avoid_sql(sign_p)
        if theirs is not None:
            exclude_s.append(~theirs)
        w_focus = s.style_feed_w * s.style_feed_focus_mult
        return StyleTerm(score=w_focus * sign_rank_sql(sign_p), exclude=exclude_s)
    score: ColumnElement[Any] | None = None
    exclude: list[ColumnElement[bool]] = []
    avoid = [str(k) for k in lens.get("avoid") or ()]
    sure = avoid_sql(avoid, detect=None if focus else "attr", atom_groups=atom_groups)
    if sure is not None:
        exclude.append(~sure)
    if not focus:
        soft = avoid_sql(avoid, detect="stem", atom_groups=atom_groups)
        if soft is not None:
            score = -s.style_feed_avoid_penalty * case((soft, 1.0), else_=0.0)
    w = weight(s, n_decisions, focus=focus)
    match = match_sql(lens)
    if match is not None and w > 0:
        part = w * match
        score = part if score is None else score + part
    sign = zodiac.by_key(sign_key)
    if sign is not None and s.style_feed_w_sign > 0 and sign.colors:
        # Знак слабее профиля и убывает так же.
        w_sign = s.style_feed_w_sign * decay(s, n_decisions)
        color = shop_features.effective_color_sql()
        part = w_sign * case((color.in_(sorted(sign.colors)), 1.0), else_=0.0)
        score = part if score is None else score + part
    return StyleTerm(score=score, exclude=exclude)
