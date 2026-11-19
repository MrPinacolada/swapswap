"""Словари стиль-профиля (SWAP 2.0, волна 3, `14-wave3-spec.md` 3.1; просмотрены владельцем 21.10).

Мост между ответами анкеты и признаками вещей. Паспорта досок — проза, а подбор образов и лента
работают по осям детектора (`moderation._ATTR_ENUMS`, `_STYLE_TAGS`) — тем же, что у товаров
(`ShopProductFeatures`) и вещей Шкафа (`visual_attrs`): вещь и она в одной системе координат.

Файлы `assets/style/*.json` проверяются при загрузке, как профили знаков (`autopost.zodiac`):
коды только из словаря осей, первые 10 досок и 4 в «Уточнить» вместе дают все 14 ровно по разу.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Final

from app.services.moderation import _ATTR_ENUMS, _STYLE_TAGS

_DIR: Final = Path(__file__).resolve().parents[2] / "assets" / "style"

#: Оси профиля → допустимые коды (словарь детектора).
AXES: Final[dict[str, frozenset[str]]] = {
    "styles": frozenset(_STYLE_TAGS),
    "silhouette": frozenset(_ATTR_ENUMS["silhouette"]),
    "fit": frozenset(_ATTR_ENUMS["fit"]),
    "length": frozenset(_ATTR_ENUMS["length"]),
    "material": frozenset(_ATTR_ENUMS["material_look"]),
    "print": frozenset(_ATTR_ENUMS["print"]),
}
FAMILIES: Final[frozenset[str]] = frozenset(_ATTR_ENUMS["color_primary"])
#: Группы категорий, которыми чипы «не хочу» сужают правило.
_GROUPS: Final = frozenset(
    {"TOPS", "BOTTOMS", "DRESSES", "OUTERWEAR", "FOOTWEAR", "BAGS", "ACCESSORIES"}
)


class StyleDictError(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class PaletteColor:
    name: str
    hex: str
    family: str


@dataclass(frozen=True, slots=True)
class Board:
    n: int
    title: str
    img: str
    names: tuple[str, ...]
    palette: tuple[PaletteColor, ...]
    #: ось → код → вес (0..1].
    axes: dict[str, dict[str, float]]


@dataclass(frozen=True, slots=True)
class Swatch:
    key: str
    name: str
    hex: str
    family: str
    palette_name: str


@dataclass(frozen=True, slots=True)
class Word:
    key: str
    word: str
    styles: dict[str, float]


@dataclass(frozen=True, slots=True)
class AvoidChip:
    key: str
    label: str
    #: `attr` — по признаку вещи (надёжно); `stem` — по названию (не всегда).
    detect: str
    axis: str | None
    values: frozenset[str]
    stems: tuple[str, ...]
    groups: frozenset[str]
    except_stems: tuple[str, ...]
    #: Атомарные категории (анкета v4: «юбки миди» не задевают брюки той же группы).
    #: Пусто — вся группа.
    categories: frozenset[str] = frozenset()
    #: Вся вещь вида под запретом («юбки не ношу») — без оси и стемов.
    whole: bool = False


@dataclass(frozen=True, slots=True)
class VenusLine:
    sign: str
    text: str
    #: «в Весах» — строка знака на «Что учитываю в образах» и в карте знака.
    prep: str
    #: «пропорции и красивые ткани: клёш, атлас, кружево» — продолжение «Венера в … добавляет».
    adds: str
    #: То же в именительном, с заглавной — карточка выбора на границе (Z1″).
    card: str


@dataclass(frozen=True, slots=True)
class StyleDicts:
    boards: dict[int, Board]
    first: tuple[int, ...]
    refine: tuple[int, ...]
    colors: dict[str, Swatch]
    words: dict[str, Word]
    avoid: dict[str, AvoidChip]
    venus: dict[str, VenusLine]


def _read(name: str) -> Any:
    return json.loads((_DIR / name).read_text(encoding="utf-8"))


def _weights(axis: str, raw: dict[str, Any], where: str) -> dict[str, float]:
    allowed = AXES[axis]
    out: dict[str, float] = {}
    for code, w in raw.items():
        if code not in allowed:
            raise StyleDictError(f"{where}: {axis}={code} вне словаря осей")
        if not isinstance(w, int | float) or not 0 < float(w) <= 1:
            raise StyleDictError(f"{where}: вес {axis}={code} не в (0, 1]")
        out[code] = float(w)
    return out


def _family(code: str, where: str) -> str:
    if code not in FAMILIES:
        raise StyleDictError(f"{where}: семья цвета {code} вне словаря")
    return code


def load() -> StyleDicts:
    raw = _read("boards.json")
    boards: dict[int, Board] = {}
    for b in raw["boards"]:
        n = int(b["n"])
        where = f"доска {n}"
        if not b["names"]:
            raise StyleDictError(f"{where}: нет имён")
        boards[n] = Board(
            n=n,
            title=str(b["title"]),
            img=str(b["img"]),
            names=tuple(str(x) for x in b["names"]),
            palette=tuple(
                PaletteColor(str(c["name"]), str(c["hex"]), _family(str(c["family"]), where))
                for c in b["palette"]
            ),
            axes={axis: _weights(axis, b[axis], where) for axis in AXES},
        )
    first, refine = tuple(int(x) for x in raw["first"]), tuple(int(x) for x in raw["refine"])
    if len(first) != 10 or len(refine) != 4 or sorted(first + refine) != sorted(boards):
        raise StyleDictError("первые 10 и «Уточнить» 4 должны вместе дать все доски ровно по разу")

    colors = {
        str(c["key"]): Swatch(
            str(c["key"]),
            str(c["name"]),
            str(c["hex"]),
            _family(str(c["family"]), "цвет"),
            str(c["palette_name"]),
        )
        for c in _read("colors.json")["colors"]
    }
    if len(colors) != 16:
        raise StyleDictError("в веере 16 цветов")
    words = {
        str(w["key"]): Word(
            str(w["key"]), str(w["word"]), _weights("styles", w["styles"], f"слово {w['word']}")
        )
        for w in _read("moods.json")["words"]
    }
    avoid: dict[str, AvoidChip] = {}
    for c in _read("avoid.json")["chips"]:
        r = c["rule"]
        axis = r.get("axis")
        if axis is not None and axis not in ("length", "fit", "print", "color"):
            raise StyleDictError(f"«не хочу» {c['key']}: ось {axis} не узнаётся")
        values = frozenset(r.get("values") or ())
        allowed = FAMILIES if axis == "color" else AXES.get(str(axis), frozenset())
        if axis is not None and not values <= allowed:
            raise StyleDictError(f"«не хочу» {c['key']}: значения вне словаря")
        whole = bool(r.get("all"))
        if whole and not r.get("categories"):
            raise StyleDictError(f"«не хочу» {c['key']}: «весь вид» без категорий")
        groups = frozenset(r.get("groups") or ())
        if not groups <= _GROUPS:
            raise StyleDictError(f"«не хочу» {c['key']}: группы вне словаря")
        if c["detect"] not in ("attr", "stem"):
            raise StyleDictError(f"«не хочу» {c['key']}: detect")
        avoid[str(c["key"])] = AvoidChip(
            key=str(c["key"]),
            label=str(c["label"]),
            detect=str(c["detect"]),
            axis=axis,
            values=values,
            stems=tuple(r.get("stems") or ()),
            groups=groups,
            except_stems=tuple(r.get("except_stems") or ()),
            categories=frozenset(str(x) for x in r.get("categories") or ()),
            whole=whole,
        )
    venus = {
        str(v["sign"]): VenusLine(
            str(v["sign"]), str(v["text"]), str(v["prep"]), str(v["adds"]), str(v["card"])
        )
        for v in _read("venus.json")["lines"]
    }
    if len(venus) != 12:
        raise StyleDictError("строк Венеры должно быть 12")
    return StyleDicts(boards, first, refine, colors, words, avoid, venus)


DICTS: Final[StyleDicts] = load()


def avoid_hit(
    chip: AvoidChip,
    *,
    attrs: dict[str, Any] | None,
    title: str | None,
    group: str | None,
    category: str | None = None,
) -> bool:
    """Попадает ли вещь под чип «не хочу». Один матчер для её вещей, ленты и добора из каталога.

    `attr` — по признаку вещи (`length`, `fit`, `print` из детектора); `stem` — по названию,
    поэтому узнаётся не всегда («стараюсь не предлагать»). Группа сужает правило («Каблуки» —
    только обувь, «Мини» — платья и низ), исключающие стемы снимают ложное («шорты» — не мини)."""
    if chip.groups and (group or "") not in chip.groups:
        return False
    # Категория вещи неизвестна (своя вещь без атомика) — правило вида не применяем: «юбки миди»
    # не должны задеть брюки той же группы.
    if chip.categories and (category or "") not in chip.categories:
        return False
    if chip.whole:
        return True
    name = (title or "").lower()
    if any(stem in name for stem in chip.except_stems):
        return False
    if chip.axis is not None:
        key = "color_primary" if chip.axis == "color" else chip.axis
        value = (attrs or {}).get(key)
        if value in chip.values:
            return True
    return any(stem in name for stem in chip.stems)
