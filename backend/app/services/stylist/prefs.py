"""Сказанное о вкусе словами — слой Нити в лупе (волна 4, `18-wave4-spec.md` 7.2 п. 1).

«Не ношу каблуки», «люблю зелёный», «хочу смелее» — разбор вопроса (модель А) отдаёт
`prefs: [{axis, value, polarity}]` только из закрытых словарей стиль-профиля: семьи цветов, стили,
силуэты и посадка, длины, материалы, принты, чипы «не хочу». Хранятся в `stylist_memory.facts.prefs`
с датой, не больше 20, свежее перебивает старое: последнее слово — её.

Лупу (`style_service.lens_for`) читают лента, добор, подборщик, «Сегодня» и карта знака: слой Нити
накладывается поверх мудборда, и отдельных правок в них не нужно. В ленту и подбор идут только коды
словарей — сырой текст переписки туда не попадает (7.5).
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from datetime import UTC, datetime
from typing import Any, Final

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.new_accent import StylistMemory
from app.services import shop_features, style_dicts

KEEP: Final = 20

#: Подписи — те же слова, что в CRM (`frontend-admin/src/lib/fashion.ts`, `AXIS_VALUES`).
_SILHOUETTE_RU: Final = {
    "SKINNY": "скинни",
    "STRAIGHT": "прямой силуэт",
    "WIDE": "широкий силуэт",
    "FLARE": "клёш",
    "MOM": "мом",
    "A_LINE": "трапеция",
    "PENCIL": "карандаш",
    "PUFFY": "пышный силуэт",
    "SLIM": "приталенное",
    "REGULAR": "прямая посадка",
    "LOOSE": "свободное",
    "OVERSIZE": "оверсайз",
}
_LENGTH_RU: Final = {
    "CROPPED": "укороченное",
    "SHORT": "короткое",
    "MIDI": "миди",
    "LONG": "длинное",
    "MAXI": "макси",
}
_MATERIAL_RU: Final = {
    "DENIM": "деним",
    "KNIT": "трикотаж",
    "LEATHER": "кожа",
    "SUEDE": "замша",
    "FUR": "мех",
    "LACE": "кружево",
    "SATIN": "атлас",
    "QUILTED": "стёганое",
    "PLAIN": "гладкая ткань",
}
_PRINT_RU: Final = {
    "SOLID": "однотонное",
    "STRIPES": "полоска",
    "CHECK": "клетка",
    "FLORAL": "цветы",
    "POLKA_DOT": "горох",
    "ANIMAL": "анималистичный принт",
    "GRAPHIC": "надпись или рисунок",
    "ABSTRACT": "абстракция",
}

#: Ось разбора → {код: слово}. Коды — те же, что у осей лупы (`style_dicts.AXES`, `FAMILIES`).
WORDS: Final[dict[str, dict[str, str]]] = {
    "color": {k: v for k, v in shop_features.COLOR_RU.items() if k in style_dicts.FAMILIES},
    "style": {k: v for k, v in shop_features.STYLE_RU.items() if k in style_dicts.AXES["styles"]},
    "silhouette": {
        k: v
        for k, v in _SILHOUETTE_RU.items()
        if k in style_dicts.AXES["silhouette"] | style_dicts.AXES["fit"]
    },
    "length": {k: v for k, v in _LENGTH_RU.items() if k in style_dicts.AXES["length"]},
    "material": {k: v for k, v in _MATERIAL_RU.items() if k in style_dicts.AXES["material"]},
    "print": {k: v for k, v in _PRINT_RU.items() if k in style_dicts.AXES["print"]},
    "avoid": {k: chip.label.lower() for k, chip in style_dicts.DICTS.avoid.items()},
}
#: Все коды разом — перечисление `value` в схеме разбора: модель не может вернуть слово вне
#: словарей, пару «ось — код» сверяет `normalize`.
VALUES: Final[tuple[str, ...]] = tuple(sorted({c for codes in WORDS.values() for c in codes}))
VALUES_COLOR: Final[tuple[str, ...]] = tuple(WORDS["color"])
VALUES_MATERIAL: Final[tuple[str, ...]] = tuple(WORDS["material"])


def _lens_axis(axis: str, code: str) -> str | None:
    """Ось лупы для пары разбора: силуэт и посадка у модели одной осью, в лупе — разными."""
    if axis == "style":
        return "styles"
    if axis == "silhouette":
        return "fit" if code in style_dicts.AXES["fit"] else "silhouette"
    if axis in ("length", "material", "print"):
        return axis
    return None


def dictionary_text() -> str:
    """Словарь для системного промпта: «ось: КОД слово, …». Постоянный — кэш промпта не рвёт."""
    lines = ["Словарь prefs (axis: value слово):"]
    for axis, codes in WORDS.items():
        lines.append(f"- {axis}: " + ", ".join(f"{k} {v}" for k, v in codes.items()))
    lines.append(
        "polarity: like — любит, хочет чаще; dislike — не носит, не хочет. Для avoid — всегда"
        " dislike, кроме прямого «теперь ношу»."
    )
    return "\n".join(lines)


def normalize(raw: Iterable[Any]) -> list[dict[str, str]]:
    """Ответ разбора → пары из словарей; чужое и повторы молча отбрасываются."""
    out: list[dict[str, str]] = []
    seen: set[tuple[str, str]] = set()
    for x in raw:
        if not isinstance(x, Mapping):
            continue
        axis, value, polarity = str(x.get("axis")), str(x.get("value")), str(x.get("polarity"))
        if value not in WORDS.get(axis, {}) or polarity not in ("like", "dislike"):
            continue
        if (axis, value) in seen:
            continue
        seen.add((axis, value))
        out.append({"axis": axis, "value": value, "polarity": polarity})
    return out


def merge(
    prev: Sequence[Mapping[str, Any]],
    new: Sequence[Mapping[str, str]],
    *,
    at: datetime | None = None,
) -> list[dict[str, Any]]:
    """Свежее перебивает старое: новая пара по той же оси и коду вытесняет прежнюю (и с другим
    знаком тоже), в хвосте — самые свежие, не больше `KEEP`."""
    stamp = (at or datetime.now(UTC)).date().isoformat()
    fresh = {(p["axis"], p["value"]) for p in new}
    kept = [dict(p) for p in prev if (p.get("axis"), p.get("value")) not in fresh]
    kept.extend({**p, "at": stamp} for p in new)
    return kept[-KEEP:]


def without(
    prev: Sequence[Mapping[str, Any]], axis: str | None = None, value: str | None = None
) -> list[dict[str, Any]]:
    """«Убрать» на экране «Что учитываю в образах»: одну пару или (без оси) весь слой."""
    if axis is None:
        return []
    return [dict(p) for p in prev if (p.get("axis"), p.get("value")) != (axis, value)]


def _avoid_for(axis: str, code: str) -> str | None:
    """Чип «не хочу», который ровно этот код: короткое — «Мини», оверсайз — «Оверсайз»."""
    lens_axis = _lens_axis(axis, code)
    for key, chip in style_dicts.DICTS.avoid.items():
        if chip.axis == lens_axis and chip.values == frozenset({code}):
            return key
    return None


def apply(
    lens: Mapping[str, Any] | None, prefs: Sequence[Mapping[str, Any]]
) -> dict[str, Any] | None:
    """Наложить слой Нити на лупу мудборда по порядку (свежие последними — они и решают):

    - «не хочу» — в `avoid`, «теперь ношу» — убирает чип;
    - любимый цвет — первой семьёй палитры, нелюбимый — вон из палитры;
    - стиль, силуэт, длина, материал, принт — вес 1 на своей оси или вон с оси; нелюбовь к коду,
      у которого есть свой чип (короткое — «Мини»), ещё и ставит этот чип;
    - любовь к коду снимает чип, который его запрещал («люблю цветы» снимает «Принты»).
    """
    if not prefs:
        return dict(lens) if lens else None
    families = list((lens or {}).get("families") or [])
    axes: dict[str, dict[str, float]] = {
        k: dict(v) for k, v in ((lens or {}).get("axes") or {}).items()
    }
    avoid = list((lens or {}).get("avoid") or [])
    for p in prefs:
        axis, code, like = str(p.get("axis")), str(p.get("value")), p.get("polarity") == "like"
        if code not in WORDS.get(axis, {}):
            continue
        if axis == "avoid":
            if like:
                avoid = [a for a in avoid if a != code]
            elif code not in avoid:
                avoid.append(code)
            continue
        if axis == "color":
            families = [f for f in families if f != code]
            if like:
                families.insert(0, code)
            continue
        lens_axis = _lens_axis(axis, code)
        if lens_axis is None:
            continue
        vals = axes.setdefault(lens_axis, {})
        if like:
            vals[code] = 1.0
            avoid = [
                a
                for a in avoid
                if not (
                    a in style_dicts.DICTS.avoid
                    and style_dicts.DICTS.avoid[a].axis == lens_axis
                    and code in style_dicts.DICTS.avoid[a].values
                )
            ]
        else:
            vals.pop(code, None)
            chip = _avoid_for(axis, code)
            if chip is not None and chip not in avoid:
                avoid.append(chip)
    axes = {k: v for k, v in axes.items() if v}
    if not families and not axes and not avoid:
        return None
    return {"families": families, "axes": axes, "avoid": avoid}


def label(p: Mapping[str, Any]) -> str:
    """«не предлагаю каблуки», «люблю зелёный» — строка экрана «Что учитываю в образах»."""
    word = WORDS.get(str(p.get("axis")), {}).get(str(p.get("value")), str(p.get("value")))
    if p.get("polarity") == "dislike":
        return f"не предлагаю: {word}"
    if p.get("axis") == "avoid":
        return f"снова предлагаю: {word}"
    return f"люблю: {word}"


def of(facts: Mapping[str, Any] | None) -> list[dict[str, Any]]:
    """Слой из `stylist_memory.facts`: только пары из словарей (старое не роняет чтение)."""
    raw = (facts or {}).get("prefs") or []
    return [
        dict(p)
        for p in raw
        if isinstance(p, Mapping) and str(p.get("value")) in WORDS.get(str(p.get("axis")), {})
    ]


async def layer(session: AsyncSession, user_id: int) -> list[dict[str, Any]]:
    """Слой Нити из базы: сказанное о вкусе, старое первым."""
    facts = await session.scalar(
        select(StylistMemory.facts).where(StylistMemory.user_id == user_id)
    )
    return of(facts)
