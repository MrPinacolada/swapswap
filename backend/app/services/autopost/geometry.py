"""JSON шаблона креатива: что где лежит на подложке (спека tg-autopost §3.1).

Одна проверка на двоих — скрипт заливки (`scripts/upload_autopost_creatives.py`) отказывает
по ней до заливки, рендер полагается на неё и не перепроверяет каждое поле.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from app.models.enums import AutopostKind, is_look_kind

CANVAS = (1080, 1350)

ASSETS_DIR = Path(__file__).resolve().parents[3] / "assets"
FONTS_DIR = ASSETS_DIR / "fonts"
CREATIVES_DIR = ASSETS_DIR / "autopost"

#: Ключ шрифта → файл. Другие шрифты — только вместе с файлом и лицензией (спека §3.1).
FONTS: dict[str, str] = {
    "unbounded-700": "Unbounded_700Bold.ttf",
    "unbounded-800": "Unbounded_800ExtraBold.ttf",
    "golos-400": "GolosText_400Regular.ttf",
    "golos-500": "GolosText_500Medium.ttf",
    "golos-600": "GolosText_600SemiBold.ttf",
    "golos-700": "GolosText_700Bold.ttf",
}

TEXT_KEYS: dict[AutopostKind, frozenset[str]] = {
    AutopostKind.DAILY_LOOK: frozenset(
        {
            "temps",
            "temp_msk",
            "temp_kzn",
            "temp_spb",
            "weather",
            "weekday",
            "date",
            "items",
            "meta",  # «в пятницу · Москва +9° · … · облачно», только для креатива
        }
    ),
    # Дня недели у сделки нет (security L-3): юр-тексты перечисляют город, категорию и срок.
    AutopostKind.DEAL_DONE: frozenset({"city", "category", "days_text"}),
}
#: D-184: у рубрики те же ключи, что у образа дня, плюс заголовок «Образ для Скорпиона»
#: (`rubric`: на `zodiac-scene` он стоит на месте впечатанного «Образ дня») и слова знака.
TEXT_KEYS[AutopostKind.ZODIAC_LOOK] = TEXT_KEYS[AutopostKind.DAILY_LOOK] | frozenset(
    {"rubric", "sign", "sign_dates", "archetype"}
)

_COLOR_RE = re.compile(r"#[0-9A-Fa-f]{6}")
_KEY_RE = re.compile(r"[a-z0-9][a-z0-9-]{0,78}")


class GeometryError(ValueError):
    pass


def _rect(obj: dict[str, Any], where: str) -> tuple[int, int, int, int]:
    try:
        x, y, w, h = (int(obj[k]) for k in ("x", "y", "w", "h"))
    except (KeyError, TypeError, ValueError) as e:
        raise GeometryError(f"{where}: нужны целые x, y, w, h") from e
    if w <= 0 or h <= 0 or x < 0 or y < 0 or x + w > CANVAS[0] or y + h > CANVAS[1]:
        raise GeometryError(f"{where}: прямоугольник вне холста {CANVAS[0]}×{CANVAS[1]}")
    return x, y, w, h


def valid_key(key: str) -> bool:
    return bool(_KEY_RE.fullmatch(key))


def validate(geometry: dict[str, Any], *, kind: AutopostKind | None = None) -> AutopostKind:
    """Проверить JSON шаблона. Возвращает вид. Бросает `GeometryError` с понятной причиной."""
    raw_kind = geometry.get("kind")
    try:
        gkind = AutopostKind(str(raw_kind))
    except ValueError as e:
        raise GeometryError(f"kind: неизвестный вид {raw_kind!r}") from e
    if kind is not None and gkind != kind:
        raise GeometryError(f"kind: ожидался {kind.value}, в JSON {gkind.value}")
    if list(geometry.get("canvas") or []) != list(CANVAS):
        raise GeometryError(f"canvas: должен быть {list(CANVAS)}")

    layouts = geometry.get("layouts")
    scene = geometry.get("scene")
    if scene is not None:
        # §14.2: один холст под раскладку пэкшотов — только у постов-образов и вместо слотов.
        if not is_look_kind(gkind):
            raise GeometryError("scene: холст бывает только у образа дня")
        if layouts:
            raise GeometryError("scene: холст и раскладки layouts вместе не живут")
        if not isinstance(scene, dict):
            raise GeometryError("scene: ожидался объект")
        _rect(scene, "scene")
        if int(scene.get("radius", 0)) < 0:
            raise GeometryError("scene: radius не может быть отрицательным")
        if "bg" in scene and not _COLOR_RE.fullmatch(str(scene["bg"])):
            raise GeometryError("scene: bg — цвет #RRGGBB")
        layouts = {}
    elif not isinstance(layouts, dict) or not layouts:
        raise GeometryError("layouts: нужна хотя бы одна раскладка")
    for n_raw, slots in layouts.items():
        if not str(n_raw).isdigit() or int(n_raw) < 1:
            raise GeometryError(f"layouts: ключ {n_raw!r} должен быть числом вещей")
        n = int(n_raw)
        if gkind == AutopostKind.DEAL_DONE and n != 1:
            raise GeometryError("layouts: у сделки одна раскладка «1»")
        if is_look_kind(gkind) and not 2 <= n <= 4:
            raise GeometryError("layouts: образ собирается из 2–4 вещей")
        if not isinstance(slots, list) or len(slots) != n:
            raise GeometryError(f"layouts[{n}]: нужно ровно {n} фото-мест")
        for i, slot in enumerate(slots):
            where = f"layouts[{n}][{i}]"
            if not isinstance(slot, dict):
                raise GeometryError(f"{where}: ожидался объект")
            _rect(slot, where)
            if slot.get("fit", "cover") not in ("cover", "contain"):
                raise GeometryError(f"{where}: fit — cover или contain")
            if int(slot.get("radius", 0)) < 0:
                raise GeometryError(f"{where}: radius не может быть отрицательным")
            if "bg" in slot and not _COLOR_RE.fullmatch(str(slot["bg"])):
                raise GeometryError(f"{where}: bg — цвет #RRGGBB")

    texts = geometry.get("texts")
    if not isinstance(texts, list):
        raise GeometryError("texts: ожидался список")
    seen: set[str] = set()
    for i, t in enumerate(texts):
        where = f"texts[{i}]"
        if not isinstance(t, dict):
            raise GeometryError(f"{where}: ожидался объект")
        key = t.get("key")
        if key not in TEXT_KEYS[gkind]:
            raise GeometryError(f"{where}: неизвестный ключ текста {key!r}")
        seen.add(str(key))
        _rect(t, where)
        if t.get("font") not in FONTS:
            raise GeometryError(f"{where}: неизвестный шрифт {t.get('font')!r}")
        size = int(t.get("size", 0))
        min_size = int(t.get("min_size", size))
        if size <= 0 or min_size <= 0 or min_size > size:
            raise GeometryError(f"{where}: size > 0 и min_size ≤ size")
        if not _COLOR_RE.fullmatch(str(t.get("color", ""))):
            raise GeometryError(f"{where}: color — цвет #RRGGBB")
        if t.get("align", "left") not in ("left", "center", "right"):
            raise GeometryError(f"{where}: align — left, center или right")
        if int(t.get("max_lines", 1)) < 1:
            raise GeometryError(f"{where}: max_lines ≥ 1")
    return gkind


def layout_counts(geometry: dict[str, Any]) -> list[int]:
    """Числа вещей, под которые есть раскладка. У шаблона с холстом (§14) — пусто: число вещей к
    шаблону не привязано."""
    return sorted(int(n) for n in geometry.get("layouts") or {})


def is_scene(geometry: dict[str, Any]) -> bool:
    """§14.2: шаблон с одним холстом под раскладку (вместо `layouts`)."""
    return isinstance(geometry.get("scene"), dict)


def scene_rect(geometry: dict[str, Any]) -> tuple[int, int, int, int]:
    """`(x, y, w, h)` холста на подложке. Только для `is_scene`."""
    return _rect(dict(geometry["scene"]), "scene")
