"""Проверка фото тела перед примеркой входа (SWAP 2.0, волна 1, `08-wave1-spec.md` §2.3).

Владелец 13.10: «примерка всегда должна выходить» — до неё снимок проверяет Sonnet и отбрасывает
непригодные: нет человека, несколько людей, обрезано, фигуру закрывает сумка или телефон, темно,
зеркало под углом. Отказ — экран «Это фото не подойдёт» с причиной и обводкой того, что мешает.

Правила (license, security 19.10):
- отдельная цель согласия `body_check` (`consent_gate`), её проверяет вызывающий;
- в модель уходит только уменьшенный до 1024 px снимок без идентификаторов человека;
- промпт не спрашивает ни возраста, ни фигуры, ни эмоций, ни «кто это» — только пригодность снимка
  для примерки (правила Anthropic запрещают распознавание эмоций и деление по внешности);
- ответ — строго через инструмент, закрытым списком причин; рамки — в долях снимка [0, 1];
- сырой ответ модели не логируется;
- сбой проверки (таймаут, 5xx, выключатель) — снимок принимается с отметкой `check="skipped"`:
  примерка всё равно попробует, а человек не застревает на нашей поломке.
"""

from __future__ import annotations

import base64
import logging
from dataclasses import dataclass
from typing import Any, Literal, Protocol

from app.core.config import Settings
from app.core.egress import foreign_client
from app.services.images import process_image_async
from app.services.moderation import _extract_tool_input

_log = logging.getLogger("swap.body_photo_check")

#: Закрытый список причин отказа. Порядок — порядок показа на экране 4.
REASONS: tuple[str, ...] = ("none", "many", "crop", "cover", "dark", "mirror", "child")
#: Причины, которые «Всё равно использовать» не перекрывает никогда: без человека примерять
#: некого, а с несколькими людьми за рубеж уходят снимки посторонних (security M-3, ux 19.10).
HARD_REASONS: frozenset[str] = frozenset({"none", "many", "refused", "child"})
#: Причина только для проверки перед коллажем с лицом (волна 5, сверка 26.10): лицо на снимке
#: не видно. Для примерки лицо не нужно, поэтому в её проверку причина не входит.
FACE = "face"
#: Модель отказалась разбирать снимок (`stop_reason == "refusal"`). Это сигнал о проблемном
#: снимке, а не о недоступности сервиса: снимок не принимается и «Всё равно использовать» не
#: предлагается (security 19.10 M-3). В промпт причина не входит — её ставит только код.
REFUSED = "refused"
#: Текст причины для ручки, у которой нет своего экрана отказа (`/wardrobe/model/photo`).
REASON_TEXT: dict[str, str] = {
    "none": "На фото не видно человека.",
    "many": "В кадре несколько людей.",
    "crop": "Фигура обрезана, нужно с головы до обуви.",
    "cover": "Сумка или телефон закрывают фигуру.",
    "dark": "Темно, фигуру плохо видно.",
    "mirror": "Снимок в зеркале под углом.",
    # Волна 5 (гейт legal 22.10): фото уходит за рубеж и в коллаж с лицом — только взрослые.
    "child": "На фото ребёнок. Нужно твоё фото.",
    REFUSED: "Это фото не получится использовать. Попробуй другое.",
}
#: Сторона снимка для модели: проверке хватает, а наружу уходит меньше.
CHECK_MAX_DIM = 1024


@dataclass(frozen=True)
class BodyCheck:
    ok: bool
    reasons: tuple[str, ...] = ()
    #: Что обвести на экране 4: `{x, y, w, h}` в долях ширины и высоты снимка.
    boxes: tuple[dict[str, float], ...] = ()
    #: `done` — модель ответила; `skipped` — проверки не было (выключатель, сбой, нет ключа).
    check: Literal["done", "skipped"] = "done"


SKIPPED = BodyCheck(ok=True, check="skipped")


class BodyCheckProvider(Protocol):
    async def check(self, *, image: bytes, mime: str, face: bool = False) -> BodyCheck: ...


class StubBodyCheckProvider:
    """Выключатель и дефолт без ключа: проверки нет, снимок принимается."""

    async def check(self, *, image: bytes, mime: str, face: bool = False) -> BodyCheck:
        return SKIPPED


_TOOL: dict[str, Any] = {
    "name": "report_body_photo",
    "description": "Пригоден ли снимок человека в полный рост для виртуальной примерки одежды.",
    "input_schema": {
        "type": "object",
        "properties": {
            "ok": {"type": "boolean"},
            "reasons": {"type": "array", "items": {"type": "string", "enum": list(REASONS)}},
            "boxes": {
                "type": "array",
                "maxItems": 4,
                "items": {
                    "type": "object",
                    "properties": {
                        "x": {"type": "number"},
                        "y": {"type": "number"},
                        "w": {"type": "number"},
                        "h": {"type": "number"},
                    },
                    "required": ["x", "y", "w", "h"],
                },
            },
        },
        "required": ["ok", "reasons", "boxes"],
    },
}

_PROMPT = (
    "Проверь снимок для виртуальной примерки одежды. Снимок годится, если на нём ровно один "
    "человек, он виден целиком с головы до обуви, стоит прямо, фигуру не закрывают сумка, "
    "телефон или другие предметы, света достаточно и снимок не сделан в зеркале под углом.\n"
    "Оценивай только пригодность снимка для примерки. Не оценивай внешность, фигуру и эмоции и "
    "не определяй, кто на снимке. Возраст — только чтобы отметить ребёнка по явным видимым "
    "признакам.\n"
    "Причины отказа (только из этого списка):\n"
    "none — на снимке нет человека;\n"
    "many — людей больше одного;\n"
    "crop — человек обрезан: не видна голова или обувь;\n"
    "cover — фигуру закрывает сумка, телефон или другой предмет;\n"
    "dark — слишком темно или пересвечено, одежду не разобрать;\n"
    "mirror — селфи в зеркале под углом, фигура искажена;\n"
    "child — на снимке ребёнок или подросток.\n"
    "boxes — рамки того, что мешает (для cover и mirror), в долях ширины и высоты снимка: "
    "x и y — левый верхний угол, w и h — размер, все числа от 0 до 1. "
    "Для остальных причин boxes пустой.\n"
    "Если снимок годится — ok=true, reasons и boxes пустые. Если нет — ok=false и хотя бы одна "
    "причина. Отвечай только через инструмент."
)


#: Перед коллажем: те же причины и ещё «лицо не видно» — фото уходит рисовать её лицо.
FACE_REASONS: tuple[str, ...] = (*REASONS, FACE)
_FACE_TOOL: dict[str, Any] = {
    **_TOOL,
    "input_schema": {
        **_TOOL["input_schema"],
        "properties": {
            **_TOOL["input_schema"]["properties"],
            "reasons": {"type": "array", "items": {"type": "string", "enum": list(FACE_REASONS)}},
        },
    },
}
_FACE_PROMPT = _PROMPT.replace(
    "child — на снимке ребёнок или подросток.\n",
    "child — на снимке ребёнок или подросток;\n"
    "face — лица не видно: оно закрыто, отвёрнуто, в тени или слишком мелкое, чтобы разобрать "
    "черты.\n",
)


def parse(payload: dict[str, Any] | None, allowed: tuple[str, ...] = REASONS) -> BodyCheck:
    """Ответ модели → `BodyCheck`. Всё вне закрытого списка отбрасывается; рамки зажимаются в
    [0, 1]. Нет ответа — считаем, что проверки не было (снимок принимается)."""
    if payload is None:
        return SKIPPED
    reasons = tuple(
        r for r in allowed if r in {str(x) for x in payload.get("reasons") or [] if x is not None}
    )
    boxes: list[dict[str, float]] = []
    for raw in payload.get("boxes") or []:
        if not isinstance(raw, dict):
            continue
        try:
            box = {k: min(1.0, max(0.0, float(raw[k]))) for k in ("x", "y", "w", "h")}
        except (KeyError, TypeError, ValueError):
            continue
        if box["w"] > 0 and box["h"] > 0:
            boxes.append(box)
    ok = bool(payload.get("ok")) and not reasons
    return BodyCheck(ok=ok, reasons=reasons, boxes=tuple(boxes[:4]) if not ok else ())


class AnthropicBodyCheckProvider:
    def __init__(self, *, api_key: str, endpoint: str, model_id: str, timeout_sec: int) -> None:
        self._api_key = api_key
        self._endpoint = endpoint.rstrip("/")
        self._model_id = model_id
        self._timeout = timeout_sec

    async def check(self, *, image: bytes, mime: str, face: bool = False) -> BodyCheck:
        tool, prompt = (_FACE_TOOL, _FACE_PROMPT) if face else (_TOOL, _PROMPT)
        try:
            small, small_mime, _ext = await process_image_async(image, CHECK_MAX_DIM)
        except Exception:  # noqa: BLE001 — не картинка для Pillow: решит примерка, не мы
            return SKIPPED
        body = {
            "model": self._model_id,
            "max_tokens": 300,
            "tools": [tool],
            "tool_choice": {"type": "tool", "name": tool["name"]},
            "messages": [
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": prompt},
                        {
                            "type": "image",
                            "source": {
                                "type": "base64",
                                "media_type": small_mime,
                                "data": base64.b64encode(small).decode(),
                            },
                        },
                    ],
                }
            ],
        }
        headers = {
            "x-api-key": self._api_key,
            "anthropic-version": "2023-06-01",
            "content-type": "application/json",
        }
        try:
            async with foreign_client(self._timeout) as client:
                resp = await client.post(
                    f"{self._endpoint}/v1/messages", headers=headers, json=body
                )
                resp.raise_for_status()
                data = resp.json()
                if isinstance(data, dict) and data.get("stop_reason") == "refusal":
                    return BodyCheck(ok=False, reasons=(REFUSED,))
                payload = _extract_tool_input(data)
        except Exception:  # noqa: BLE001 — сбой проверки не держит человека на экране фото
            _log.warning("body photo check failed → skipped")
            return SKIPPED
        return parse(payload, FACE_REASONS if face else REASONS)


class DevRejectBodyCheckProvider:
    """Дев: отказ с мягкими причинами и рамками — экран отказа без платного вызова."""

    async def check(self, *, image: bytes, mime: str, face: bool = False) -> BodyCheck:
        return BodyCheck(
            ok=False,
            reasons=("cover", "mirror"),
            boxes=(
                {"x": 0.16, "y": 0.41, "w": 0.45, "h": 0.36},
                {"x": 0.58, "y": 0.03, "w": 0.2, "h": 0.25},
            ),
        )


def make_body_check_provider(settings: Settings) -> BodyCheckProvider:
    """Единая точка выбора. Живой — при включённой проверке и ключе модерации Anthropic (тот же
    аккаунт, что у модерации и автодетекта); иначе — без проверки."""
    if settings.environment == "dev" and settings.body_photo_check_dev_fake == "reject":
        return DevRejectBodyCheckProvider()
    if not (settings.body_photo_check_enabled and settings.neuro_api_key):
        return StubBodyCheckProvider()
    if settings.neuro_provider != "anthropic" and settings.vision_detect_provider != "anthropic":
        return StubBodyCheckProvider()
    endpoint = settings.neuro_endpoint
    if not endpoint or "googleapis.com" in endpoint:
        endpoint = "https://api.anthropic.com"
    model = settings.body_photo_check_model_id
    if not model:
        model = settings.neuro_model_id
        if not model or model.startswith("gemini"):
            model = "claude-sonnet-5"
    return AnthropicBodyCheckProvider(
        api_key=settings.neuro_api_key,
        endpoint=endpoint,
        model_id=model,
        timeout_sec=settings.body_photo_check_timeout_sec,
    )
