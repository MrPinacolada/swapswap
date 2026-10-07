"""Bot API для канала: `sendPhoto` (multipart) и `deleteMessage` (спека tg-autopost §5).

Отдельно от `tg_bot_service._api`: тот отправляет JSON и глотает исход, а здесь исход — это
статус поста, и различать надо четыре случая:

- `ok` — ушло, есть `message_id`;
- `retry_after` — 429, Telegram сам сказал, когда можно;
- `transient` — 5xx или обрыв ДО отправки (соединение не установлено): повторять безопасно;
- `unknown` — запрос ушёл, ответа нет (таймаут чтения, обрыв посередине). Ушёл ли пост —
  неизвестно, а ключей идемпотентности Telegram не знает: АВТОПОВТОРА НЕТ, иначе в канале дубль.
  Пост → `failed`, модератор смотрит канал и решает руками;
- `rejected` — 400/403 и прочие 4xx: повтор не поможет.

Тексты подписей и токен в лог не пишем.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from typing import Literal

import httpx

from app.core.config import Settings
from app.core.egress import telegram_client

_log = logging.getLogger("swap.autopost")

_TIMEOUT = 30.0

Outcome = Literal["ok", "retry_after", "transient", "unknown", "rejected"]

#: Ошибки, при которых запрос гарантированно НЕ дошёл до Telegram: соединение не установлено.
_BEFORE_SEND: tuple[type[Exception], ...] = (
    httpx.ConnectError,
    httpx.ConnectTimeout,
    httpx.ProxyError,
    httpx.PoolTimeout,
    httpx.UnsupportedProtocol,
)

#: Фабрика клиента — подменяется в тестах (живой сети в тестах нет).
client_factory = telegram_client


@dataclass(frozen=True)
class SendResult:
    outcome: Outcome
    message_id: int | None = None
    retry_after: int | None = None
    error: str | None = None


def _describe(resp: httpx.Response) -> str:
    try:
        desc = str(resp.json().get("description") or "")
    except ValueError:
        desc = ""
    return f"Telegram {resp.status_code}" + (f": {desc[:160]}" if desc else "")


async def send_photo(
    s: Settings,
    chat_id: str,
    photo: bytes,
    caption: str,
    button: tuple[str, str] | None,
) -> SendResult:
    data: dict[str, str] = {"chat_id": chat_id, "caption": caption, "parse_mode": "HTML"}
    if button is not None:
        data["reply_markup"] = json.dumps(
            {"inline_keyboard": [[{"text": button[0], "url": button[1]}]]}, ensure_ascii=False
        )
    url = f"https://api.telegram.org/bot{s.tg_bot_token}/sendPhoto"
    try:
        async with client_factory(_TIMEOUT) as client:
            resp = await client.post(
                url, data=data, files={"photo": ("post.jpg", photo, "image/jpeg")}
            )
    except _BEFORE_SEND as e:
        _log.warning("autopost sendPhoto not sent: %s", type(e).__name__)
        return SendResult("transient", error=f"сеть недоступна ({type(e).__name__})")
    except httpx.HTTPError as e:
        _log.warning("autopost sendPhoto lost response: %s", type(e).__name__)
        return SendResult(
            "unknown", error=f"неизвестно, ушёл ли пост: ответ потерян ({type(e).__name__})"
        )
    if resp.status_code == 200:
        try:
            body = resp.json()
            mid = int(body["result"]["message_id"])
        except (ValueError, KeyError, TypeError):
            return SendResult("unknown", error="неизвестно, ушёл ли пост: ответ не разобран")
        return SendResult("ok", message_id=mid)
    if resp.status_code == 429:
        try:
            after = int(resp.json().get("parameters", {}).get("retry_after") or 5)
        except (ValueError, TypeError, AttributeError):
            after = 5
        return SendResult("retry_after", retry_after=after, error=_describe(resp))
    if resp.status_code >= 500:
        return SendResult("transient", error=_describe(resp))
    _log.warning("autopost sendPhoto http %s", resp.status_code)
    return SendResult("rejected", error=_describe(resp))


DeleteOutcome = Literal["ok", "gone", "error"]


async def delete_message(s: Settings, chat_id: str, message_id: int) -> tuple[DeleteOutcome, str]:
    """`ok` — удалено; `gone` — сообщения уже нет (удалили руками) — для нас тоже «снято»;
    `error` — Telegram отказал или сеть, пост остаётся опубликованным."""
    url = f"https://api.telegram.org/bot{s.tg_bot_token}/deleteMessage"
    try:
        async with client_factory(_TIMEOUT) as client:
            resp = await client.post(url, json={"chat_id": chat_id, "message_id": message_id})
    except httpx.HTTPError as e:
        return "error", f"сеть недоступна ({type(e).__name__})"
    if resp.status_code == 200:
        return "ok", ""
    desc = _describe(resp)
    if resp.status_code == 400 and "not found" in desc.lower():
        return "gone", desc
    return "error", desc
