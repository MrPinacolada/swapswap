"""§12.2 (docs/architecture/feed-signals.md) — визуальные атрибуты вещи из ОБОИХ нейро-вызовов.

Что здесь проверяется и почему именно это:
- парсинг осей — валидные значения, junk → None ПО СВОЕЙ оси, отсутствие полей у старых ответов;
- ОДИН источник списка осей на два вызова (модерация + wardrobe-детект) — разъехавшиеся копии
  дали бы два разных «MIDI» и несопоставимые данные в ленте и гардеробе;
- существующие контракты не тронуты: `VisionDetection.group_key/warmth/category_key` и вердикт
  модерации ведут себя ровно как до §12.2 (атрибуты — довесок, а не участник решения).
"""

from __future__ import annotations

from typing import Any

import pytest

from app.models.enums import WardrobeWarmth
from app.services import vision_detect
from app.services.moderation import (
    _ANTHROPIC_TOOL,
    _ATTR_FIELDS,
    _ATTR_PROMPT,
    _GEMINI_PROMPT,
    _GEMINI_SCHEMA,
    _KIDS_PROMPT,
    _KIDS_SCHEMA,
    _KIDS_TOOL,
    RejectionReason,
    _parse_gemini_payload,
    attr_props_anthropic,
    parse_visual_attrs,
)
from app.services.moderation_service import _audit_meta
from app.services.vision_detect import (
    _DETECT_PROMPT,
    _DETECT_TOOL,
    AnthropicVisionDetectProvider,
    VisionDetection,
)

_AXES = (
    "color_primary",
    "color_secondary",
    "print",
    "fit",
    "length",
    "silhouette",
    "material_look",
    "style_tags",
    "attrs_confidence",
)
# Полный правдоподобный блок: синие широкие джинсы в клетку — по одной оси каждого типа.
_FULL: dict[str, Any] = {
    "color_primary": "BLUE",
    "color_secondary": "WHITE",
    "print": "CHECK",
    "fit": "LOOSE",
    "length": "LONG",
    "silhouette": "WIDE",
    "material_look": "DENIM",
    "style_tags": ["CASUAL", "MINIMAL"],
    "attrs_confidence": 0.8,
}


# ── список осей: один источник на два вызова ─────────────────────────────────────────────────


def test_axis_set_matches_the_spec() -> None:
    """§12.2 фиксирует ДЕВЯТЬ осей и мощность словарей. Числа здесь — не украшение: 16 значений
    первичного цвета это русская базовая палитра, где синий и голубой РАЗНЫЕ, и склеив их мы
    потеряем ровно ту разницу, ради которой ось заводилась."""
    assert tuple(_ATTR_FIELDS) == _AXES
    props = _GEMINI_SCHEMA["properties"]
    assert len(props["color_primary"]["enum"]) == 16
    assert "MULTI" in props["color_primary"]["enum"]
    assert {"BLUE", "LIGHT_BLUE"} <= set(props["color_primary"]["enum"])
    # MULTI бывает только у первичной оси: «три и больше цветов без главного» — это про вещь
    # целиком, у ВТОРОГО по заметности цвета такого значения быть не может.
    assert len(props["color_secondary"]["enum"]) == 15
    assert "MULTI" not in props["color_secondary"]["enum"]
    assert len(props["print"]["enum"]) == 8
    assert len(props["fit"]["enum"]) == 4
    assert props["length"]["enum"] == ["CROPPED", "SHORT", "MIDI", "LONG", "MAXI"]
    assert len(props["silhouette"]["enum"]) == 8
    assert len(props["material_look"]["enum"]) == 9
    # Зеркало вопроса 4 анкеты трендов: юзер и вещь обязаны быть в одной системе координат.
    assert props["style_tags"]["items"]["enum"] == [
        "CASUAL", "CLASSIC", "SPORTY", "ROMANTIC", "MINIMAL", "BOLD",
    ]


def test_both_calls_share_one_axis_source() -> None:
    """Оси в модерационном туле и в туле детекта — БАЙТ-В-БАЙТ одни и те же объекты по значению.
    Две ручные копии разъехались бы на первой правке, и «синий» из ленты перестал бы совпадать с
    «синим» из гардероба — это тихая потеря всего смысла сбора, а не косметика."""
    mod_props = _ANTHROPIC_TOOL["input_schema"]["properties"]
    det_props = _DETECT_TOOL["input_schema"]["properties"]
    for axis in _AXES:
        assert det_props[axis] == mod_props[axis] == attr_props_anthropic()[axis], axis
    # Общий и промпт-довесок: своими словами переписанное определение «MIDI» — те же две копии.
    assert _ATTR_PROMPT in _GEMINI_PROMPT
    assert _ATTR_PROMPT in _DETECT_PROMPT


def test_axes_are_required_but_nullable_in_both_tools() -> None:
    """Необязательное поле форс-тул молча пропускает — блок заполнялся бы через раз. Требуем
    ОТВЕТ по каждой оси, а ответом «не видно» остаётся null: `None` обязан быть И в типе, И в
    самом enum'е, иначе поле разрешает null типом и тут же запрещает перечислением, а модель,
    читающая тул буквально, выбирает ближайшее значение вместо честного молчания."""
    for axis in _AXES:
        assert axis in _GEMINI_SCHEMA["required"], axis
        assert axis in _DETECT_TOOL["input_schema"]["required"], axis
    for axis in ("color_primary", "print", "fit", "length", "silhouette", "material_look"):
        spec = _ANTHROPIC_TOOL["input_schema"]["properties"][axis]
        assert spec["type"] == ["string", "null"], axis
        assert None in spec["enum"], axis


def test_kids_branch_excludes_every_axis() -> None:
    """§12.2 прямым текстом: детская ветка — в exclusion-набор (прецедент `_TRYON_FIELDS`).
    У плюшевого мишки нет ни посадки, ни длины, ни стиль-архетипа; мёртвая ось это токены на
    КАЖДОМ детском вызове и приглашение модели что-нибудь про них придумать."""
    for axis in _AXES:
        assert axis not in _KIDS_SCHEMA["properties"], axis
        assert axis not in _KIDS_SCHEMA["required"], axis
        assert axis not in _KIDS_TOOL["input_schema"]["properties"], axis
    assert _ATTR_PROMPT not in _KIDS_PROMPT


# ── парсинг ──────────────────────────────────────────────────────────────────────────────────


def test_parses_a_full_block() -> None:
    assert parse_visual_attrs(_FULL) == {**_FULL, "style_tags": ["CASUAL", "MINIMAL"]}


def test_missing_block_is_empty_not_nine_nulls() -> None:
    """Старый ответ / детская ветка / обрезанный вывод — `{}`. Девять null'ов в JSONB читались бы
    как «спросили и не разглядела», а это ДРУГОЕ событие: мерить их вместе нельзя."""
    assert parse_visual_attrs({}) == {}
    assert parse_visual_attrs({"is_clothing": True, "condition": "GOOD"}) == {}
    # Одна уверенность без единой описательной оси — тоже пусто: мерить нечего.
    assert parse_visual_attrs({"attrs_confidence": 0.9}) == {}


@pytest.mark.parametrize(
    ("axis", "junk"),
    [
        ("color_primary", "СИНИЙ"),  # русское слово вместо кода
        ("color_secondary", "MULTI"),  # валидно у первичной оси, но НЕ у вторичной
        ("print", "PLAID"),  # правдоподобная галлюцинация вне словаря
        ("fit", "SKINNY"),  # значение соседней оси
        ("length", 3),  # не строка
        ("silhouette", None),
        ("material_look", ["DENIM"]),  # список вместо строки
    ],
)
def test_junk_kills_only_its_own_axis(axis: str, junk: Any) -> None:
    """Оси НЕЗАВИСИМЫ. Мусор в одной не имеет права ни обнулить остальные восемь, ни тем более
    отменить ответ модели: атрибуты — описательный довесок, а не участник вердикта."""
    parsed = parse_visual_attrs({**_FULL, axis: junk})
    assert parsed[axis] is None
    for other in _AXES:
        if other != axis:
            assert parsed[other] == _FULL[other], other


def test_style_tags_are_whitelisted_deduped_and_capped_at_two() -> None:
    """≤2 режем МЫ, а не доверяем модели соблюсти ограничение в промпте."""
    parsed = parse_visual_attrs(
        {**_FULL, "style_tags": ["BOLD", "BOLD", "ГЛАМУР", 7, "SPORTY", "CLASSIC"]}
    )
    assert parsed["style_tags"] == ["BOLD", "SPORTY"]
    assert parse_visual_attrs({**_FULL, "style_tags": "CASUAL"})["style_tags"] == []


def test_confidence_is_clamped_and_survives_below_the_aggregate_threshold() -> None:
    """Галлюцинированные 1.9 / -0.2 не искажают агрегаты. Низкая уверенность ХРАНИТСЯ (§12.2:
    <0.5 не идёт в агрегаты, но лежит) — иначе не измерить, как часто модель сама себе не верит,
    а это главный вопрос к качеству этих осей."""
    assert parse_visual_attrs({**_FULL, "attrs_confidence": 1.9})["attrs_confidence"] == 1.0
    assert parse_visual_attrs({**_FULL, "attrs_confidence": -0.2})["attrs_confidence"] == 0.0
    assert parse_visual_attrs({**_FULL, "attrs_confidence": 0.3})["attrs_confidence"] == 0.3
    assert parse_visual_attrs({**_FULL, "attrs_confidence": "высокая"})["attrs_confidence"] is None


# ── вызов 1: модерация ───────────────────────────────────────────────────────────────────────

_APPROVED = {"is_clothing": True, "condition": "GOOD", "category_confidence": 0.9}


def test_moderation_verdict_carries_the_block() -> None:
    r = _parse_gemini_payload("m", {**_APPROVED, **_FULL})
    assert r.approved is True
    assert r.visual_attrs["color_primary"] == "BLUE"
    assert r.visual_attrs["silhouette"] == "WIDE"


def test_moderation_axes_ride_rejected_verdicts_too() -> None:
    """Та же логика, что у пола и повреждения (D-104/D-105): отбитая вещь тоже была вещью. Без её
    цвета и стиля нельзя проверить, не косит ли модель систематически именно там, где не пустили."""
    r = _parse_gemini_payload("m", {"prohibited": True, **_FULL})
    assert r.approved is False and r.reason is RejectionReason.PROHIBITED
    assert r.visual_attrs["color_primary"] == "BLUE"

    r = _parse_gemini_payload("m", {"is_clothing": False, **_FULL})
    assert r.approved is False and r.reason is RejectionReason.WRONG_CATEGORY
    assert r.visual_attrs["material_look"] == "DENIM"

    # UNUSABLE → unpriceable-ветка (вердикт «approved, но цены нет») — блок и здесь на месте.
    r = _parse_gemini_payload("m", {"is_clothing": True, "condition": "UNUSABLE", **_FULL})
    assert r.unpriceable is True and r.visual_attrs["print"] == "CHECK"


def test_old_verdict_shape_still_parses_and_leaves_attrs_empty() -> None:
    """Ответ без блока атрибутов (провайдер до §12.2, детская ветка, обрезанный вывод) обязан
    парситься ровно как раньше: вердикт целиком, `visual_attrs == {}`, ничего не падает."""
    r = _parse_gemini_payload("m", {**_APPROVED, "presentation_quality": 0.7})
    assert r.approved is True and r.condition is not None
    assert r.presentation_quality == 0.7
    assert r.visual_attrs == {}


def test_attrs_never_change_the_verdict() -> None:
    """Атрибуты описательные. Один и тот же вердикт с блоком и без — идентичен по КАЖДОМУ
    решающему полю; если это перестанет быть так, цвет вещи начнёт двигать цену."""
    decisive = (
        "approved", "condition", "reason", "confidence_category", "confidence_condition",
        "needs_manual_review", "unpriceable", "presentation_quality", "flags", "photo_issues",
        "target_gender", "tear_kind", "detected_group", "declared_match",
    )
    base = {**_APPROVED, "needs_review": False, "defect_flags": ["pilling"]}
    without = _parse_gemini_payload("m", base)
    with_attrs = _parse_gemini_payload("m", {**base, **_FULL})
    for name in decisive:
        assert getattr(without, name) == getattr(with_attrs, name), name


def test_audit_meta_writes_the_block_into_moderation_meta() -> None:
    """Хранение — та же дорога, что у пола и повреждения: `moderation_meta`, который
    `_apply_verdict` мёржит поверх прошлого прохода. Пустой блок НЕ пишем: `{}` и «оси не
    заполнились» — разные события, и различать их обязана уже запись, а не читатель."""
    filled = _audit_meta(_parse_gemini_payload("m", {**_APPROVED, **_FULL}))
    assert filled["visual_attrs"]["color_primary"] == "BLUE"
    empty = _audit_meta(_parse_gemini_payload("m", _APPROVED))
    assert "visual_attrs" not in empty


# ── вызов 2: wardrobe-детект ─────────────────────────────────────────────────────────────────


class _FakeResp:
    def __init__(self, payload: dict[str, Any]) -> None:
        self._payload = payload

    def raise_for_status(self) -> None:
        return None

    def json(self) -> dict[str, Any]:
        return self._payload


class _FakeClient:
    def __init__(self, payload: dict[str, Any]) -> None:
        self._payload = payload

    async def __aenter__(self) -> _FakeClient:
        return self

    async def __aexit__(self, *_: object) -> bool:
        return False

    async def post(self, *_: object, **__: object) -> _FakeResp:
        return _FakeResp(self._payload)


def _tool_use(inp: dict[str, Any]) -> dict[str, Any]:
    return {"content": [{"type": "tool_use", "input": inp}]}


def _provider() -> AnthropicVisionDetectProvider:
    return AnthropicVisionDetectProvider(
        api_key="k",
        endpoint="https://api.anthropic.com",
        model_id="claude-haiku-4-5",
        timeout_sec=6,
    )


async def test_detect_returns_attrs_without_touching_the_old_contract(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Существующие оси детекта (группа / warmth / атомик / название) ведут себя ровно как до
    §12.2 — атрибуты приезжают РЯДОМ, а не вместо."""
    payload = _tool_use(
        {
            "group_key": "BOTTOMS",
            "title": "Синие джинсы",
            "warmth": "MID",
            "category_key": "BOTTOMS_JEANS",
            **_FULL,
        }
    )
    monkeypatch.setattr(vision_detect, "foreign_client", lambda _t: _FakeClient(payload))
    det = await _provider().detect(image=b"i", mime="image/jpeg")
    assert det.group_key == "BOTTOMS"
    assert det.warmth is WardrobeWarmth.MID
    assert det.category_key == "BOTTOMS_JEANS"
    assert det.title == "Синие джинсы"
    assert det.visual_attrs["color_primary"] == "BLUE"
    assert det.visual_attrs["style_tags"] == ["CASUAL", "MINIMAL"]


async def test_detect_attrs_are_independent_of_the_group(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Гейта «нет группы → нет атрибутов» здесь СОЗНАТЕЛЬНО нет. Он есть у `category_key` (атомик
    без группы двигает погодный балл в никуда), а цвет и принт ничего не двигают: junk по группе
    роняет группу, и только её."""
    payload = _tool_use({"group_key": "NOT_A_GROUP", "title": "Топ", **_FULL})
    monkeypatch.setattr(vision_detect, "foreign_client", lambda _t: _FakeClient(payload))
    det = await _provider().detect(image=b"i", mime="image/jpeg")
    assert det.group_key is None
    assert det.visual_attrs["print"] == "CHECK"


async def test_detect_without_attrs_stays_backward_compatible(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Ответ без блока (Haiku промолчала, обрезанный вывод) — пустой dict, не падение и не мусор."""
    payload = _tool_use({"group_key": "TOPS", "title": "Свитер", "warmth": "WARM"})
    monkeypatch.setattr(vision_detect, "foreign_client", lambda _t: _FakeClient(payload))
    det = await _provider().detect(image=b"i", mime="image/jpeg")
    assert det.visual_attrs == {}
    assert det.group_key == "TOPS" and det.warmth is WardrobeWarmth.WARM


def test_empty_detection_default_is_still_fully_empty() -> None:
    """Fail-to-empty остался fail-to-empty: новая ось не должна протащить в «фича выключена»
    непустое значение."""
    assert VisionDetection() == VisionDetection(visual_attrs={})
    assert VisionDetection().visual_attrs == {}


async def test_detect_call_body_reserves_room_for_the_block(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """§12.2: `max_tokens` 200 → 400. Обрезанный по лимиту tool_use не парсится ВООБЩЕ — потерялись
    бы и группа с названием, ради которых вызов и делается. Заодно фиксируем, что оси уехали в
    тело запроса и что блок стоит ПОСЛЕДНИМ: порядок ключей это порядок генерации, и группа с
    названием обязаны быть зафиксированы до описания оборок."""
    seen: dict[str, Any] = {}

    class _Recorder(_FakeClient):
        async def post(self, *_: object, **kw: Any) -> _FakeResp:
            seen.update(kw["json"])
            return _FakeResp(_tool_use({"group_key": "TOPS", "title": "Топ"}))

    monkeypatch.setattr(vision_detect, "foreign_client", lambda _t: _Recorder({}))
    await _provider().detect(image=b"i", mime="image/jpeg")
    assert seen["max_tokens"] == 400
    props = list(seen["tools"][0]["input_schema"]["properties"])
    assert props[:4] == ["group_key", "title", "warmth", "category_key"]
    assert props[-len(_AXES) :] == list(_AXES)
