"""Общие куски зрения и Anthropic, оставшиеся от нейромодерации вещей Даром (D-05/D-29).

Конвейер модерации вещей снят вместе с линией Даром (25.10). Здесь живёт то, чем пользуются
гардероб (`vision_detect`, `wardrobe_service`), кадры и признаки Shop (`shop_frames`,
`shop_features`), словари стиля (`style_dicts`, `fashion/vocab`), проверка фото фигуры, Нить и
автопостинг: группы и таксономия, оси визуальных атрибутов (§12.2: один источник на все вызовы),
разбор ответа модели и база Anthropic через KZ-прокси.
"""

from __future__ import annotations

import logging
from typing import Any

from app.core.config import Settings

_log = logging.getLogger("swap.moderation")


# D-44: the model classifies the photo into one of these 10 type-GROUPS, NOT the ~40 atomic
# categories — so category-mismatch is judged at group granularity (declared «Брюки» vs detected
# «Низ/BOTTOMS» → same group → not a mismatch). No DB coupling here (provider stays user-data-free);
# keep in sync with category_service.CATEGORY_GROUPS.
_GROUP_KEYS: tuple[str, ...] = (
    "TOPS",
    "BOTTOMS",
    "DRESSES",
    "OUTERWEAR",
    "FOOTWEAR",
    "BAGS",
    "ACCESSORIES",
    "UNDERWEAR_HOME",
    "SWIMWEAR",
    "KIDS",
)
_TAXONOMY = (
    "TOPS (верх: футболки, рубашки, свитеры, худи, топы), BOTTOMS (низ: джинсы, брюки, юбки, "
    "шорты, легинсы), DRESSES (платья, комбинезоны, сарафаны), OUTERWEAR (верхняя одежда: куртки, "
    "пальто, пуховики, жилеты, жакеты и пиджаки), FOOTWEAR (любая обувь), "
    "BAGS (сумки, рюкзаки, клатчи), "
    "ACCESSORIES (аксессуары: шапки, шарфы, перчатки, ремни, очки, украшения), "
    "UNDERWEAR_HOME (бельё, пижамы, домашнее), SWIMWEAR (пляжная одежда, парео — БЕЗ купальников), "
    "KIDS (детское)"
)

# ── §12.2 (feed-signals.md): визуальные атрибуты вещи ────────────────────────────────────────
# ОДИН блок осей на ДВА нейро-вызова: модерационный (Sonnet, 100% публикаций) и wardrobe-детект
# (Haiku, `vision_detect.py` импортирует отсюда). Две копии списка разъехались бы на первой же
# правке, а вкус в ленте и «блок моды» в гардеробе обязаны жить в ОДНОЙ системе координат —
# иначе цвет вещи из ленты и цвет вещи из шкафа несравнимы, и весь смысл сбора теряется.
#
# Оси описательные: они НЕ входят ни в вердикт, ни в цену, ни в допустимость. Поэтому каждая
# независима и каждая nullable — junk по одной оси не имеет права уронить остальные восемь или
# весь ответ (доктрина warmth из D-118: «пусто дешевле ошибки»).

# Ось 1–2 — цвет. Синий и голубой РАЗДЕЛЬНО: в русском это два базовых цвета, и «голубая
# рубашка» человеку не то же самое, что «синяя» — склеив их, мы потеряем ровно ту разницу, ради
# которой цветовая ось заводится. DENIM и METALLIC стоят в палитре не как материал, а как ответ
# на вопрос «какого цвета вещь»: «джинсовый» и «золотое» — это то, как её называет человек.
_COLORS: tuple[str, ...] = (
    "BLACK",
    "WHITE",
    "GREY",
    "BEIGE",
    "BROWN",
    "RED",
    "PINK",
    "ORANGE",
    "YELLOW",
    "GREEN",
    "BLUE",
    "LIGHT_BLUE",
    "PURPLE",
    "DENIM",
    "METALLIC",
)
# MULTI — только у ПЕРВИЧНОЙ оси: «три и больше цветов без главного» — это про вещь целиком,
# у второго по заметности цвета такого значения быть не может.
_COLORS_PRIMARY: tuple[str, ...] = (*_COLORS, "MULTI")
# Ось 3 — рисунок ткани.
_PRINTS: tuple[str, ...] = (
    "SOLID",
    "STRIPES",
    "CHECK",
    "FLORAL",
    "POLKA_DOT",
    "ANIMAL",
    "GRAPHIC",
    "ABSTRACT",
)
# Ось 4 — посадка. Для обуви, сумок и аксессуаров посадки не существует → null.
_FITS: tuple[str, ...] = ("SLIM", "REGULAR", "LOOSE", "OVERSIZE")
# Ось 5 — длина изделия.
_LENGTHS: tuple[str, ...] = ("CROPPED", "SHORT", "MIDI", "LONG", "MAXI")
# Ось 6 — силуэт низа и платьев. Категорию НЕ дублирует: «джинсы» — это категория, а скинни они
# или палаццо — это здесь, и именно эта разница решает, понравится вещь или нет.
_SILHOUETTES: tuple[str, ...] = (
    "SKINNY",
    "STRAIGHT",
    "WIDE",
    "FLARE",
    "MOM",
    "A_LINE",
    "PENCIL",
    "PUFFY",
)
# Ось 7 — как выглядит материал. Только визуально различимое: состав по пикселям не читается,
# и спрашивать «хлопок или вискоза» значит просить модель придумать.
_MATERIAL_LOOKS: tuple[str, ...] = (
    "DENIM",
    "KNIT",
    "LEATHER",
    "SUEDE",
    "FUR",
    "LACE",
    "SATIN",
    "QUILTED",
    "PLAIN",
)
# Ось 8 — стиль-архетипы, ЗЕРКАЛО вопроса 4 анкеты трендов (docs/research/
# trends-sources-2026-08-25.md): кэжуал / классика-офис / спорт / романтичный / минимализм /
# смелый. Совпадение словарей не косметика — юзер и вещь обязаны быть в одной системе координат,
# иначе «ответила ROMANTIC» и «вещь романтичная» нечем сопоставить.
_STYLE_TAGS: tuple[str, ...] = (
    "CASUAL",
    "CLASSIC",
    "SPORTY",
    "ROMANTIC",
    "MINIMAL",
    "BOLD",
)
_MAX_STYLE_TAGS = 2  # §12.2: ≤2 — третий архетип у б/у-вещи это уже не стиль, а перечисление

# Схема осей в OpenAPI-форме (как весь `_GEMINI_SCHEMA`): взрослая ветка мёржит её прямо в
# properties, а `_anthropic_input_schema` выводит из неё форс-тул. Порядок ключей — порядок
# генерации у модели, поэтому блок идёт ПОСЛЕДНИМ: describe-first (B-56) и вердиктные оси
# обязаны быть зафиксированы до того, как модель начнёт описывать оборки.
_ATTR_FIELDS: dict[str, dict[str, Any]] = {
    "color_primary": {"type": "string", "enum": list(_COLORS_PRIMARY), "nullable": True},
    "color_secondary": {"type": "string", "enum": list(_COLORS), "nullable": True},
    "print": {"type": "string", "enum": list(_PRINTS), "nullable": True},
    "fit": {"type": "string", "enum": list(_FITS), "nullable": True},
    "length": {"type": "string", "enum": list(_LENGTHS), "nullable": True},
    "silhouette": {"type": "string", "enum": list(_SILHOUETTES), "nullable": True},
    "material_look": {"type": "string", "enum": list(_MATERIAL_LOOKS), "nullable": True},
    "style_tags": {"type": "array", "items": {"type": "string", "enum": list(_STYLE_TAGS)}},
    "attrs_confidence": {"type": "number", "nullable": True},
}
# Скалярные оси и их whitelist'ы — ВЫВОДЯТСЯ из схемы, не пишутся второй копией: парсер обязан
# валидировать ровно то, что мы попросили у модели.
_ATTR_ENUMS: dict[str, tuple[str, ...]] = {
    name: tuple(spec["enum"]) for name, spec in _ATTR_FIELDS.items() if spec["type"] == "string"
}
# Промпт-довесок. Общий для обоих вызовов — ровно потому же, почему общий список осей.
# Значения намеренно НЕ перечисляются целиком: enum'ы уже едут в схеме/туле, и модель их читает
# (тот же приём, что у `category_key` в vision_detect — «из списка инструмента»). В тексте
# остаются только те коды, чьё имя без пояснения читается неоднозначно.
_ATTR_PROMPT = (
    "ВИЗУАЛЬНЫЕ АТРИБУТЫ ГЛАВНОЙ ВЕЩИ — девять НЕЗАВИСИМЫХ осей, значения только из списков "
    "инструмента. Они описательные: не двигают состояние, цену и допустимость вещи и НЕ могут "
    "быть причиной отказа.\n"
    "color_primary — основной цвет: BLUE это синий, LIGHT_BLUE голубой, DENIM джинсовый, "
    "METALLIC золото/серебро, MULTI — три и больше цветов без главного. color_secondary — "
    "второй заметный цвет (MULTI там не бывает), один цвет — null.\n"
    "print — рисунок ткани: GRAPHIC это надпись/рисунок/логотип, ABSTRACT — прочий узор.\n"
    "fit — посадка; у обуви, сумок и аксессуаров null.\n"
    "length — длина изделия, от CROPPED (укороченное) до MAXI (в пол); где длины не бывает "
    "null.\n"
    "silhouette — крой ТОЛЬКО низа и платьев: WIDE палаццо, FLARE клёш, MOM мом/бойфренд, "
    "A_LINE трапеция, PUFFY пышная; для верха, обуви и сумок null.\n"
    "material_look — как выглядит материал: QUILTED стёганое/дутое, PLAIN обычная матовая "
    "ткань; состав не угадывай.\n"
    "style_tags — не больше двух архетипов образа.\n"
    "attrs_confidence (0..1) — одна оценка на весь блок атрибутов.\n"
    "ПУСТО ДЕШЕВЛЕ ОШИБКИ: не видно — ставь null по этой оси, а не догадку. Мятая вещь в "
    "пакете, кадр со спины, тень или сбитый белый баланс — это null по крою, длине и цвету. "
    "Пустая ось не мешает остальным: заполняй каждую отдельно.\n"
)


def attr_props_anthropic() -> dict[str, dict[str, Any]]:
    """Те же оси в нативной Anthropic-форме (см. `_anthropic_input_schema`). Нужна
    `vision_detect`'у: у него нет гемини-схемы, из которой выводится тул, а своя копия списка осей
    ему заведомо запрещена — §12.2 требует ОДИН источник на оба вызова."""
    return dict(_anthropic_input_schema({"properties": _ATTR_FIELDS, "required": []})["properties"])


def _anthropic_input_schema(schema: dict[str, Any]) -> dict[str, Any]:
    """Схема как валидный JSON Schema для тула Claude: OpenAPI'шный `nullable: true` становится
    union `["<type>", "null"]`. Выводится из переданной схемы, так что взрослая и детская пары
    «схема ↔ тул» не могут разъехаться.

    У nullable-поля с enum'ом `None` дописывается В САМ enum. Без этого поле формально разрешает
    null типом и тут же запрещает его перечислением — и модель, читающая тул буквально, вместо
    честного «не видно» выбирает ближайшее значение из списка. Ровно то, что доктрина «пусто
    дешевле ошибки» (§12.2, warmth D-118) запрещает; `vision_detect._DETECT_TOOL` пишет `None` в
    enum руками с самого начала именно поэтому."""
    props: dict[str, Any] = {}
    for name, raw in schema["properties"].items():
        spec = dict(raw)
        if spec.pop("nullable", None) and isinstance(spec.get("type"), str):
            spec["type"] = [spec["type"], "null"]
            if isinstance(spec.get("enum"), list):
                spec["enum"] = [*spec["enum"], None]
        props[name] = spec
    return {"type": "object", "properties": props, "required": list(schema["required"])}


def _as_float(value: Any) -> float | None:
    try:
        return float(value) if value is not None else None
    except (TypeError, ValueError):
        return None


def _clamp01(value: float | None) -> float | None:
    """Clamp a model-emitted 0..1 score into range (a hallucinated 1.3 / -0.2 can't distort the
    feed). None (field absent / unparseable) stays None → no photo contribution."""
    return None if value is None else max(0.0, min(value, 1.0))


def parse_visual_attrs(payload: dict[str, Any]) -> dict[str, Any]:
    """§12.2: блок визуальных осей из ответа модели → провалидированный словарь.

    Оси НЕЗАВИСИМЫ: значение вне whitelist, не-строка или отсутствие поля дают None ИМЕННО по
    своей оси и не трогают остальные восемь. Это не мягкость, а требование §12.2: атрибуты —
    описательный довесок к вердикту, и мусор в одной оси не имеет права ни отменить блок
    целиком, ни тем более отменить ответ модели.

    Пустой блок отдаётся как `{}` — ни одной описательной оси модель не заполнила (старый
    вердикт, детская ветка, обрезанный вывод). Девять null'ов в JSONB выглядели бы как
    «спросили и не разглядела», а это другое событие, и мерить их вместе нельзя.

    Общая для обоих вызовов — `vision_detect` зовёт ЭТУ функцию, а не свою копию."""
    out: dict[str, Any] = {}
    for name, allowed in _ATTR_ENUMS.items():
        raw = payload.get(name)
        out[name] = raw if isinstance(raw, str) and raw in allowed else None
    tags: list[str] = []
    raw_tags = payload.get("style_tags")
    if isinstance(raw_tags, list):
        for tag in raw_tags:
            if isinstance(tag, str) and tag in _STYLE_TAGS and tag not in tags:
                tags.append(tag)
                if len(tags) >= _MAX_STYLE_TAGS:
                    break  # §12.2: ≤2 — режем МЫ, а не доверяем модели соблюсти ограничение
    out["style_tags"] = tags
    # Одно число на весь блок; <0.5 в агрегаты не идёт (§12.2), но ХРАНИТСЯ — иначе не измерить,
    # как часто модель сама себе не верит, а это главный вопрос к качеству этих осей.
    out["attrs_confidence"] = _clamp01(_as_float(payload.get("attrs_confidence")))
    if not tags and not any(out[name] for name in _ATTR_ENUMS):
        return {}
    return out


def _extract_tool_input(data: dict[str, Any]) -> dict[str, Any] | None:
    """Pull the forced tool_use input (the structured verdict) out of a Messages response."""
    for block in data.get("content", []):
        if isinstance(block, dict) and block.get("type") == "tool_use":
            payload = block.get("input")
            if isinstance(payload, dict):
                return payload
    return None


# ── B-40: text moderation (title/description) ────────────────────────────────────────────────
# A cheap Haiku screen of the listing TEXT for prohibited goods, contacts-to-bypass-the-app,
# toxicity, and selling-for-money (the platform is give-away only). Separate from photo moderation
# and run FIRST, so a prohibited listing is rejected before the pricier vision call. Anthropic-only
# for now (owner's Claude key); stub/gemini skip (approve). Fail-open on transport error — photos
# stay the primary gate, an upload must never be blocked by a text-check hiccup. Data-minimisation:
# only title + description leave РФ (no user id/phone/geo); trans-border like the photo path (D-05).
_TEXT_MODEL = "claude-haiku-4-5-20251001"
# Дешёвая Haiku — она же канарейка здоровья провайдера (ops_service): 1 токен на пробу.
CANARY_MODEL = _TEXT_MODEL


def anthropic_base(settings: Settings) -> str:
    """База Anthropic API. `neuro_endpoint` держит гемини-дефолт из конфига — если он остался
    (или пуст), резолвим в боевой хост; заданный вручную (напр. KZ-прокси) уважаем как есть."""
    endpoint = settings.neuro_endpoint
    if not endpoint or "googleapis.com" in endpoint:
        return "https://api.anthropic.com"
    return endpoint


# ── B-53: text↔items disambiguation (Haiku, nonce-fenced) ────────────────────────────────────
# When the photo confidently shows several items, this cheap TEXT-ONLY call checks whether the
# user's title/description already names exactly one of the model-detected labels — if so, the
# item passes with a focused re-assess instead of a reject. Security: the user text is fenced
# with a per-request random nonce and framed as DATA; worst case an injection here can only
# suppress the user's own multi-item reject (prohibited stays photo-only + monotonic), which is
# just the pre-B-53 status quo. Fail-closed to None: an error means «текст не уточняет» — the
# recoverable one-tap reject path, never a silent approve of an ambiguous listing.

# ── PR-2 (spec §4.3): text → type-group corroboration (Haiku, nonce-fenced) ──────────────────
# When M0 catches a zero-match but the photo confidence is too low to SHOW a suggestion chip,
# this cheap TEXT-ONLY call asks which group the listing text itself names. Photo+text agreeing
# → confident chip; text backing the DECLARED group → the reject copy flips to photo-first
# («пересними»), not category-first. Same security posture as match_item_in_text: nonce-fenced
# DATA, enum-validated output, fail-closed to None — worst case an injection only affects the
# suggestion chip on an ALREADY-decided reject, never the verdict itself.
