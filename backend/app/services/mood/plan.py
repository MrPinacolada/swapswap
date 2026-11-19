"""Замысел трёх мудбордов (`SPEC.md` шаг 2.2): текст запроса, JSON-схема ответа и её разбор.

Первый вызов беседы — текст 1 теста 4 (`style_v4.plan_text`) с просьбой ответить двумя частями:
`plan` — что модель написала бы в чате (идёт ассистентской репликой во все вызовы рисования) и
`boards` — те же три мудборда структурой: вещи образов в закрытых списках каталога, вход мостика
(шаг 3). Плюс `photos`: годится ли каждое её фото — отдельной проверки фото в v4 нет (шаг 4.1).

О ней в структуре ни поля: категории, цвета и признаки вещей — те же словари, что у товаров.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any, Final

from app.services import style_v4
from app.services.category_service import ATOMIC_TO_GROUP
from app.services.moderation import _ATTR_ENUMS

#: Группы, вещи которых бывают на мудборде: детского, домашнего и пляжного нет.
_PLAN_GROUPS: Final = ("TOPS", "BOTTOMS", "DRESSES", "OUTERWEAR", "FOOTWEAR", "BAGS", "ACCESSORIES")
CATEGORIES: Final[tuple[str, ...]] = tuple(
    k for k, g in ATOMIC_TO_GROUP.items() if g in _PLAN_GROUPS and k != "FOOTWEAR_HOME"
)
COLORS: Final[tuple[str, ...]] = tuple(_ATTR_ENUMS["color_primary"])
#: Признак вещи → допустимые коды (оси каталога).
ITEM_AXES: Final[dict[str, tuple[str, ...]]] = {
    "length": tuple(_ATTR_ENUMS["length"]),
    "fit": tuple(_ATTR_ENUMS["fit"]),
    "silhouette": tuple(_ATTR_ENUMS["silhouette"]),
    "material": tuple(_ATTR_ENUMS["material_look"]),
    "print": tuple(_ATTR_ENUMS["print"]),
}
#: Вердикт по её фото. Негодное в рисование не идёт (шаг 4.1).
PHOTO_VERDICTS: Final = ("ok", "not_alone", "no_face", "no_figure", "minor", "unclear")
TITLE_MAX: Final = 60
LINE_MAX: Final = 240
PLAN_MAX: Final = 4000
ITEMS_MAX: Final = 8


def _nullable_enum(values: Sequence[str]) -> dict[str, Any]:
    return {"type": ["string", "null"], "enum": [*values, None]}


def _obj(props: dict[str, Any]) -> dict[str, Any]:
    # Строгая схема OpenAI: все поля обязательны, лишних нет; «неважно» — null.
    return {
        "type": "object",
        "additionalProperties": False,
        "required": list(props),
        "properties": props,
    }


_ITEM: Final = _obj(
    {
        "category": {"type": "string", "enum": list(CATEGORIES)},
        "color": {"type": "string", "enum": list(COLORS)},
        **{axis: _nullable_enum(codes) for axis, codes in ITEM_AXES.items()},
    }
)
_LOOK: Final = _obj({"items": {"type": "array", "items": _ITEM}})
_BOARD: Final = _obj(
    {
        "title": {"type": "string"},
        "line": {"type": "string"},
        "palette": {"type": "array", "items": {"type": "string"}},
        "looks": {"type": "array", "items": _LOOK},
    }
)
_PHOTO: Final = _obj(
    {
        "slot": {"type": "string", "enum": list(style_v4.PHOTO_SLOTS)},
        "verdict": {"type": "string", "enum": list(PHOTO_VERDICTS)},
    }
)
SCHEMA: Final[dict[str, Any]] = _obj(
    {
        "plan": {"type": "string"},
        "boards": {"type": "array", "items": _BOARD},
        "photos": {"type": "array", "items": _PHOTO},
    }
)
#: Замысел отдаётся вызовом функции, а не JSON-форматом ответа: формат меняет начало запроса, и
#: кэш токенов замысла не доставался картинкам (прогон 19.11: `cached=0`, тройка $0.45). С одним
#: списком инструментов у всех четырёх вызовов картинка берёт из кэша её фото и текст 1 (5,5k).
TOOL_NAME: Final = "save_plan"
TOOL: Final[dict[str, Any]] = {
    "type": "function",
    "name": TOOL_NAME,
    "strict": True,
    "description": "Сохранить замысел трёх мудбордов.",
    "parameters": SCHEMA,
}

_STRUCTURE: Final = (
    "Ответь вызовом save_plan.\n"
    "plan — то, что ты написал бы мне в чате, обращаясь ко мне: коротко, в 2–3 строки на "
    "каждый, какие три мудборда ты придумал.\n"
    "boards — те же три мудборда по порядку, для подбора вещей в магазинах: title — название в "
    "2–4 слова, line — одна фраза о настроении, palette — 3–5 цветов словами, looks — три образа "
    "этого мудборда; в образе — вещи на мне (категория, основной цвет; длина, посадка, силуэт, "
    "материал, принт — null, если неважно).\n"
)
_PHOTOS_CHECK: Final = (
    "photos — по каждому моему фото: ok, если на нём главная — я, взрослая, и видно то, что нужно "
    "(лицо — на фото лица, фигура целиком — на фото в рост); люди далеко на фоне не мешают. Иначе "
    "not_alone (рядом со мной крупно другой человек), minor (похоже на ребёнка или подростка), "
    "no_face, no_figure или unclear."
)
_NO_PHOTOS: Final = "photos — пустой список: фото я не прикладываю."


def request_text(answers: Mapping[str, Any], slots: Sequence[str]) -> str:
    """Текст первого вызова: текст 1 (три мудборда, пока без рисования) + как ответить."""
    tail = _PHOTOS_CHECK if slots else _NO_PHOTOS
    return f"{style_v4.plan_text(answers, tuple(slots))}\n{_STRUCTURE}{tail}\n"


def try_request_text(answers: Mapping[str, Any]) -> str:
    """«Ещё три направления» (текст 2) — продолжение той же беседы, тоже пока без рисования."""
    text = style_v4.try_text(answers).replace(
        "Сначала коротко напиши замысел трёх, потом сразу сгенерируй первый. "
        "Следующий — когда я напишу «дальше».",
        "Сначала коротко напиши замысел трёх. Пока ничего не рисуй: рисовать будешь по моей "
        "команде, каждый мудборд отдельно.",
    )
    return f"{text}\n{_STRUCTURE}photos — тот же список, что в прошлый раз.\n"


def draw_text(answers: Mapping[str, Any], n: int) -> str:
    """Команда рисования: «Нарисуй мудборд N.» + её границы одной строкой (прогон 18.11)."""
    bounds = style_v4.bounds_line(answers)
    return f"Нарисуй мудборд {n}." + (f" {bounds}" if bounds else "")


class PlanError(ValueError):
    pass


def _s(raw: Any, limit: int) -> str:
    return " ".join(str(raw or "").split())[:limit]


def _item(raw: Any) -> dict[str, Any] | None:
    if not isinstance(raw, Mapping):
        return None
    cat, color = raw.get("category"), raw.get("color")
    if cat not in CATEGORIES or color not in COLORS:
        return None
    out: dict[str, Any] = {"category": cat, "group": ATOMIC_TO_GROUP[str(cat)], "color": color}
    for axis, codes in ITEM_AXES.items():
        v = raw.get(axis)
        out[axis] = v if v in codes else None
    return out


def parse(raw: Mapping[str, Any], slots: Sequence[str]) -> dict[str, Any]:
    """Ответ модели → наша структура. Ровно три мудборда с названием, иначе `PlanError`: рисовать
    по неполному замыслу — платить за картинку без опоры. Вещи вне словарей молча отбрасываются;
    вердикт по фото, которого нет в ответе, — `unclear` (не идёт в рисование)."""
    text = str(raw.get("plan") or "").strip()[:PLAN_MAX]
    boards_raw = raw.get("boards")
    if not text or not isinstance(boards_raw, list) or len(boards_raw) < 3:
        raise PlanError("plan_shape")
    boards: list[dict[str, Any]] = []
    for b in boards_raw[:3]:
        if not isinstance(b, Mapping) or not _s(b.get("title"), TITLE_MAX):
            raise PlanError("plan_board")
        looks = []
        for look in (b.get("looks") or [])[:3]:
            items = [
                it for it in (_item(x) for x in ((look or {}).get("items") or [])[:ITEMS_MAX]) if it
            ]
            looks.append({"items": items})
        boards.append(
            {
                "title": _s(b.get("title"), TITLE_MAX),
                "line": _s(b.get("line"), LINE_MAX),
                "palette": [_s(c, 30) for c in (b.get("palette") or [])[:5] if _s(c, 30)],
                "looks": looks,
            }
        )
    got = {
        str(p.get("slot")): str(p.get("verdict"))
        for p in raw.get("photos") or []
        if isinstance(p, Mapping) and p.get("verdict") in PHOTO_VERDICTS
    }
    photos = {s: got.get(s, "unclear") for s in slots}
    return {"text": text, "boards": boards, "photos": photos}


def good_slots(plan: Mapping[str, Any]) -> list[str]:
    """Слоты, которые идут в рисование: вердикт `ok`, порядок слотов прежний."""
    photos = plan.get("photos") or {}
    return [s for s in style_v4.PHOTO_SLOTS if photos.get(s) == "ok"]


def titles(plan: Mapping[str, Any] | None) -> list[str]:
    return [str(b.get("title") or "") for b in (plan or {}).get("boards") or []][:3]
