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
    parse_visual_attrs,
)
from app.services.vision_detect import (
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
