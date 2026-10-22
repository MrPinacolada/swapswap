"""Провайдер модели Нити (волна 4, `18-wave4-spec.md` 1.7, 2.2).

Интерфейс один вызов — «запрос → вход инструмента и токены»: будущий российский провайдер реализует
то же самое. `stub` — выключатель и дев-режим: готовые ответы без единого внешнего вызова (на проде
гард конфига делает Нить `unavailable`, `stub` там не отвечает). `anthropic` — через KZ-прокси
(`egress.foreign_client`), как автопостинг: один повтор на сеть, 429 и 5xx; 4xx — сразу сбой.

В логи — только коды причин, ни тела запроса, ни ключа."""

from __future__ import annotations

import hashlib
import hmac
from asyncio import sleep
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any, Protocol

import httpx

from app.core.config import Settings
from app.core.egress import foreign_client
from app.services.moderation import anthropic_base
from app.services.stylist import prompt

RETRY_PAUSE_SEC = 1.5
_RETRYABLE = frozenset({429, 500, 502, 503, 504, 529})
client_factory: Callable[[float], httpx.AsyncClient] = foreign_client


class ProviderError(Exception):
    """Ответа нет: `reason` — код для логов и `failed(provider)`."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


@dataclass(frozen=True)
class CallResult:
    tool_input: dict[str, Any]
    model: str
    input_tokens: int | None
    output_tokens: int | None


class StylistProvider(Protocol):
    async def call(
        self, body: Mapping[str, Any], *, tool: str, timeout_sec: float
    ) -> CallResult: ...


def user_hash(settings: Settings, user_id: int) -> str:
    """`user_id` для провайдера — HMAC своим ключом (1.7). На деве без ключа — постоянный дев-ключ:
    сырой id наружу не уходит никогда."""
    key = (settings.stylist_uid_hmac_key or "dev-only-stylist-key").encode()
    return hmac.new(key, str(user_id).encode(), hashlib.sha256).hexdigest()[:32]


def parse_tool(data: Mapping[str, Any], tool: str) -> dict[str, Any]:
    """Вход инструмента из ответа. Отказ модели — `stop_reason: refusal`; ответ без инструмента
    (текст, обрезка по `max_tokens`) — тоже сбой."""
    if data.get("stop_reason") == "refusal":
        raise ProviderError("refusal")
    for block in data.get("content") or []:
        if (
            isinstance(block, dict)
            and block.get("type") == "tool_use"
            and block.get("name") == tool
            and isinstance(block.get("input"), dict)
        ):
            return dict(block["input"])
    raise ProviderError("no_tool_use")


def _usage(data: Mapping[str, Any]) -> tuple[int | None, int | None]:
    """Вход — в пересчёте на обычные токены по цене: `input_tokens` у Anthropic не включает
    кэш системного промпта, а он платный — запись ×1,25, чтение ×0,1. Без этого «Деньги» и
    потолок eval занижали бы траты."""
    raw = data.get("usage")
    if not isinstance(raw, dict):
        return None, None
    try:
        tin = int(raw.get("input_tokens") or 0)
        tin += round(int(raw.get("cache_creation_input_tokens") or 0) * 1.25)
        tin += round(int(raw.get("cache_read_input_tokens") or 0) * 0.1)
        return tin, int(raw.get("output_tokens") or 0)
    except (TypeError, ValueError):
        return None, None


class AnthropicStylistProvider:
    def __init__(self, settings: Settings) -> None:
        self._s = settings

    async def call(self, body: Mapping[str, Any], *, tool: str, timeout_sec: float) -> CallResult:
        url = f"{anthropic_base(self._s)}/v1/messages"
        headers = {
            "x-api-key": self._s.neuro_api_key,
            "anthropic-version": "2023-06-01",
            "content-type": "application/json",
        }
        reason = "transport"
        for attempt in range(2):
            if attempt:
                await sleep(RETRY_PAUSE_SEC)
            try:
                async with client_factory(timeout_sec) as client:
                    resp = await client.post(url, headers=headers, json=dict(body))
            except httpx.TransportError as exc:
                reason = f"transport:{type(exc).__name__}"
                continue
            except httpx.HTTPError as exc:
                raise ProviderError(f"bad_response:{type(exc).__name__}") from exc
            if resp.status_code in _RETRYABLE:
                reason = f"http_{resp.status_code}"
                continue
            if resp.status_code >= 400:
                raise ProviderError(f"http_{resp.status_code}")
            try:
                data = resp.json()
            except ValueError as exc:
                raise ProviderError("malformed_json") from exc
            if not isinstance(data, dict):
                raise ProviderError("malformed_json")
            tin, tout = _usage(data)
            # Строгий режим держит типы и словари, но не пределы: их держит `clip` (prompt.wire).
            got = parse_tool(data, tool)
            schema = prompt.SCHEMAS.get(tool)
            return CallResult(
                prompt.clip(schema, got) if schema else got,
                str(data.get("model") or body.get("model")),
                tin,
                tout,
            )
        raise ProviderError(reason)


class StubStylistProvider:
    """Дев и выключатель: без внешних вызовов. Разбор — «образ на сегодня», только из своего по
    прямой просьбе; ответ — нейтральная реплика по собранным образам. Этого хватает, чтобы собрать
    мобилку и прогнать сценарии без денег."""

    async def call(self, body: Mapping[str, Any], *, tool: str, timeout_sec: float) -> CallResult:
        _ = timeout_sec
        text = ""
        for msg in body.get("messages") or []:
            for block in msg.get("content") or []:
                if isinstance(block, dict) and block.get("type") == "text":
                    text += str(block.get("text") or "")
        if tool == "route_question":
            low = text.lower()
            return CallResult(
                {
                    "scope": "style",
                    "task": "outfit",
                    "occasion": None,
                    "day": "tomorrow" if "завтра" in low else "today",
                    "shift": "dressier" if "наряд" in low else "none",
                    "anchor_refs": [],
                    "exclude_refs": [],
                    "exclude_slots": [],
                    "looks_wanted": 2,
                    "own_only": "только из моего" in low or "без магазин" in low,
                    "prefs": [],
                },
                "stub",
                None,
                None,
            )
        if tool == "write_memory":
            return CallResult(
                {"summary": "", "likes": [], "dislikes": [], "occasions": []}, "stub", None, None
            )
        if tool == "read_photo":
            # Без зрения: на фото «свитер» без цвета — хватает, чтобы прогнать сценарий фото.
            return CallResult(
                {
                    "items": [
                        {
                            "group": "TOPS",
                            "category_word": "свитер",
                            "color": None,
                            "material": None,
                            "warmth": "WARM",
                        }
                    ],
                    "person_present": False,
                    "child_present": False,
                    "not_clothing": False,
                },
                "stub",
                None,
                None,
            )
        mentions = sorted({tok.strip() for tok in _refs(text)})[:6]
        return CallResult(
            {
                "bubbles": ["Собираю из того, что вижу. Вот пара вариантов на выбор."],
                "mentions": mentions,
                "shop_line": None,
                "chips": ["more", "simpler"],
            },
            "stub",
            None,
            None,
        )


def _refs(text: str) -> list[str]:
    """Ссылки вещей из блока образов (для заглушки)."""
    start = text.find("<looks>")
    if start < 0:
        return []
    block = text[start : text.find("</looks>", start)]
    out: list[str] = []
    for word in block.replace("+", " ").replace(":", " ").split():
        if len(word) > 1 and word[0] in "wsc" and word[1:].isdigit():
            out.append(word)
    return out


def make_provider(settings: Settings) -> StylistProvider:
    if settings.stylist_provider == "anthropic" and settings.neuro_api_key:
        return AnthropicStylistProvider(settings)
    return StubStylistProvider()
