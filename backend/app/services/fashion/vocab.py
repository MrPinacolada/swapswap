"""Словари моды (§17.2, D-181): оси, значения, категории, регионы — и как значение оси читается
у товара (в Python для ответа стилиста, в SQL для каталога, наших сигналов и добора в пул).

Значения осей — ТОЛЬКО коды из словарей разметки (`moderation._ATTR_ENUMS`, `_STYLE_TAGS`): один
словарь на ленту, разметку кадров, поиск и моду. Код в верхнем регистре, как хранит
`shop_product_features` (`MIDI`, `SATIN`, `LIGHT_BLUE`); стилисту он уходит строчными, как цвет и
принт вещи в его payload.

Значение оси у товара — по тем же правилам источников, что у ленты и поиска
(`shop_features.effective_color_sql`, `print_value_sql`, `axis_value_sql`): слово магазина
первым, уверенный Sonnet добирает молчащих. Вид материала и стиль есть только у Sonnet.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Final

from sqlalchemy import and_, case, literal
from sqlalchemy.sql.elements import ColumnElement

from app.models.shop_product_features import SOURCE_SONNET, ShopProductFeatures
from app.services import shop_attr_lexicon as lex
from app.services import shop_features
from app.services.category_service import _ATOMICS
from app.services.moderation import _ATTR_ENUMS, _STYLE_TAGS

AXIS_COLOR: Final = "color"
AXIS_PRINT: Final = "print"
AXIS_FIT: Final = "fit"
AXIS_SILHOUETTE: Final = "silhouette"
AXIS_LENGTH: Final = "length"
AXIS_MATERIAL: Final = "material_look"
AXIS_STYLE: Final = "style"

#: Оси словаря фраз и трендов, в порядке страницы CRM.
AXES: Final[tuple[str, ...]] = (
    AXIS_COLOR,
    AXIS_PRINT,
    AXIS_FIT,
    AXIS_SILHOUETTE,
    AXIS_LENGTH,
    AXIS_MATERIAL,
    AXIS_STYLE,
)

#: Допустимые значения по оси — выводятся из словарей разметки, второй копии нет. `MULTI` у
#: цвета не тренд (это «три цвета без главного»), его в словаре моды нет.
VALUES: Final[dict[str, tuple[str, ...]]] = {
    AXIS_COLOR: tuple(c for c in _ATTR_ENUMS["color_primary"] if c != "MULTI"),
    AXIS_PRINT: _ATTR_ENUMS["print"],
    AXIS_FIT: _ATTR_ENUMS["fit"],
    AXIS_SILHOUETTE: _ATTR_ENUMS["silhouette"],
    AXIS_LENGTH: _ATTR_ENUMS["length"],
    AXIS_MATERIAL: _ATTR_ENUMS["material_look"],
    AXIS_STYLE: _STYLE_TAGS,
}

#: Атомик → название раздела («Юбки»): категории тренда в payload стилиста словами, как он
#: видит категории вещей.
CATEGORY_NAMES: Final[dict[str, str]] = {
    key: name for atoms in _ATOMICS.values() for key, name, _p, _s in atoms
}

#: Регионы Wordstat (§17.3): Россия, Москва, Питер, Казань. Ключ — поле сигнала на странице.
WORDSTAT_REGIONS: Final[dict[str, str]] = {"ru": "225", "msk": "213", "spb": "2", "kzn": "43"}

#: Коды стран → `location_code` Google Trends у DataForSEO.
DATAFORSEO_LOCATIONS: Final[dict[str, int]] = {
    "GB": 2826,
    "DE": 2276,
    "FR": 2250,
    "IT": 2380,
    "ES": 2724,
    "US": 2840,
    "NL": 2528,
    "PL": 2616,
}

#: Базовые фразы категорий по странам (знаменатель доли внутри категории для DataForSEO).
#: Ключ — `baseline_ru` фразы словаря; фраза с базой, которой здесь нет, идёт в глобальный
#: сигнал без доли (сырой индекс, сравнение с прошлым годом всё равно снимает сезон).
GLOBAL_BASELINES: Final[dict[str, dict[str, str]]] = {
    "свитер": {"GB": "jumper", "DE": "pullover", "FR": "pull", "IT": "maglione", "ES": "jersey"},
    "кардиган": {
        "GB": "cardigan",
        "DE": "strickjacke",
        "FR": "gilet femme",
        "IT": "cardigan",
        "ES": "cárdigan",
    },
    "блузка": {"GB": "blouse", "DE": "bluse", "FR": "chemisier", "IT": "camicetta", "ES": "blusa"},
    "рубашка женская": {
        "GB": "womens shirt",
        "DE": "hemdbluse damen",
        "FR": "chemise femme",
        "IT": "camicia donna",
        "ES": "camisa mujer",
    },
    "худи женское": {
        "GB": "womens hoodie",
        "DE": "hoodie damen",
        "FR": "sweat à capuche femme",
        "IT": "felpa con cappuccio donna",
        "ES": "sudadera con capucha mujer",
    },
    "юбка": {"GB": "skirt", "DE": "rock damen", "FR": "jupe", "IT": "gonna", "ES": "falda"},
    "джинсы женские": {
        "GB": "womens jeans",
        "DE": "jeans damen",
        "FR": "jean femme",
        "IT": "jeans donna",
        "ES": "vaqueros mujer",
    },
    "брюки женские": {
        "GB": "womens trousers",
        "DE": "damenhose",
        "FR": "pantalon femme",
        "IT": "pantaloni donna",
        "ES": "pantalones mujer",
    },
    "платье": {"GB": "dress", "DE": "kleid", "FR": "robe", "IT": "vestito", "ES": "vestido"},
    "пальто": {"GB": "coat", "DE": "mantel", "FR": "manteau", "IT": "cappotto", "ES": "abrigo"},
    "тренч": {
        "GB": "trench coat",
        "DE": "trenchcoat",
        "FR": "trench",
        "IT": "trench",
        "ES": "gabardina",
    },
    "куртка женская": {
        "GB": "womens jacket",
        "DE": "damenjacke",
        "FR": "veste femme",
        "IT": "giacca donna",
        "ES": "chaqueta mujer",
    },
    "пуховик": {
        "GB": "puffer jacket",
        "DE": "daunenjacke",
        "FR": "doudoune",
        "IT": "piumino",
        "ES": "plumífero",
    },
    "жакет женский": {
        "GB": "womens blazer",
        "DE": "blazer damen",
        "FR": "blazer femme",
        "IT": "blazer donna",
        "ES": "blazer mujer",
    },
    "сапоги женские": {
        "GB": "womens boots",
        "DE": "damenstiefel",
        "FR": "bottes femme",
        "IT": "stivali donna",
        "ES": "botas mujer",
    },
    "ботинки женские": {
        "GB": "womens ankle boots",
        "DE": "stiefeletten damen",
        "FR": "bottines femme",
        "IT": "stivaletti donna",
        "ES": "botines mujer",
    },
    "кроссовки женские": {
        "GB": "womens trainers",
        "DE": "sneaker damen",
        "FR": "baskets femme",
        "IT": "sneakers donna",
        "ES": "zapatillas mujer",
    },
    "лоферы женские": {
        "GB": "womens loafers",
        "DE": "loafer damen",
        "FR": "mocassins femme",
        "IT": "mocassini donna",
        "ES": "mocasines mujer",
    },
}


def valid(axis: str, value: str) -> bool:
    return value in VALUES.get(axis, ())


def countries(raw: str) -> list[str]:
    """`FASHION_GLOBAL_COUNTRIES` → коды стран, которые знает DataForSEO, без дублей."""
    out: list[str] = []
    for part in raw.split(","):
        code = part.strip().upper()
        if code in DATAFORSEO_LOCATIONS and code not in out:
            out.append(code)
    return out


# ── значение оси у товара: Python ─────────────────────────────────────────────────────────────


def _sure(feat: ShopProductFeatures) -> bool:
    conf = feat.attrs_confidence
    return (
        feat.source == SOURCE_SONNET
        and conf is not None
        and conf >= (shop_features.SCORE_MIN_CONFIDENCE)
    )


def item_values(feat: ShopProductFeatures | None) -> set[tuple[str, str]]:
    """Все значения осей, которые можно честно приписать вещи: и по правилу источников, и то, что
    видит стилист в своём payload (Sonnet без порога, слово магазина). Нужно для проверки ответа
    стилиста: акцент засчитывается, если значение есть у выбранной вещи хоть в одном источнике
    (мягкая проверка, ошибиться тут дешевле, чем отбросить верный акцент)."""
    if feat is None:
        return set()
    out: set[tuple[str, str]] = set()
    pairs: list[tuple[str, Any]] = [
        (AXIS_COLOR, feat.color_primary if feat.source == SOURCE_SONNET else feat.feed_color),
        (AXIS_PRINT, feat.print),
        (AXIS_PRINT, feat.text_print),
        (AXIS_FIT, feat.fit),
        (AXIS_FIT, feat.text_fit),
        (AXIS_SILHOUETTE, feat.silhouette),
        (AXIS_SILHOUETTE, feat.text_silhouette),
        (AXIS_LENGTH, feat.length),
        (AXIS_LENGTH, feat.text_length),
        (AXIS_MATERIAL, feat.material_look),
    ]
    pairs += [(AXIS_STYLE, t) for t in feat.style_tags or []]
    for axis, value in pairs:
        if isinstance(value, str) and valid(axis, value.upper()):
            out.add((axis, value.upper()))
    return out


# ── значение оси у товара: SQL (поверх LEFT JOIN `shop_product_features`) ───────────────────


def _sure_sql() -> ColumnElement[bool]:
    f = ShopProductFeatures
    return and_(f.source == SOURCE_SONNET, f.attrs_confidence >= shop_features.SCORE_MIN_CONFIDENCE)


def axis_sql(axis: str) -> ColumnElement[Any]:
    """Значение скалярной оси выражением SQL; для `style` — массив тегов (сравнивать `.any`)."""
    f = ShopProductFeatures
    if axis == AXIS_COLOR:
        return shop_features.effective_color_sql()
    if axis == AXIS_PRINT:
        return shop_features.print_value_sql()
    if axis in (AXIS_FIT, AXIS_SILHOUETTE, AXIS_LENGTH):
        return shop_features.axis_value_sql(
            {AXIS_FIT: lex.AXIS_FIT, AXIS_SILHOUETTE: lex.AXIS_SILHOUETTE}.get(
                axis, lex.AXIS_LENGTH
            )
        )
    if axis == AXIS_MATERIAL:
        return case((_sure_sql(), f.material_look), else_=literal(None))
    if axis == AXIS_STYLE:
        return case((_sure_sql(), f.style_tags), else_=literal(None))
    raise ValueError(axis)


def matches_sql(axis: str, value: str) -> ColumnElement[bool]:
    """«У товара значение `value` по оси `axis`»."""
    expr = axis_sql(axis)
    if axis == AXIS_STYLE:
        return and_(_sure_sql(), ShopProductFeatures.style_tags.contains([value]))
    return expr == value


def category_words(keys: Mapping[str, Any] | list[str]) -> list[str]:
    return [CATEGORY_NAMES.get(k, k) for k in keys]
