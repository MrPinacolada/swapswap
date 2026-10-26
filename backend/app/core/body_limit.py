"""Потолок тела обычных (не multipart) запросов — гейт 26.10, security M-2.

Starlette и FastAPI не ограничивают размер тела: JSON разбирается целиком в память до любых
зависимостей ручки, а лимиты по IP срабатывают уже после разбора. Тело в 100 МБ на `/auth/refresh`
раздувало процесс на ~200 МБ, несколько параллельных — роняли бы API и сокеты (uvicorn один).

Загрузки (multipart) — со своим потолком: все они в проекте — один кадр до `max_photo_bytes` плюс
поля формы. Пропускать их мимо было нельзя (перепроверка 26.10): заголовок `multipart/` на ручке с
JSON-телом FastAPI всё равно читает тело целиком, и 200 МБ на `/auth/refresh` снова раздували
процесс. Механика та же, что у `moodboard.PhotoBodyLimitMiddleware`: `Content-Length` больше
потолка — сразу 413 без чтения тела; без длины (chunked) — счёт байтов по мере чтения и обрыв.
"""

from __future__ import annotations

import logging
from typing import Final

from starlette.datastructures import Headers
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.core.config import get_settings

_log = logging.getLogger("swap.body_limit")

#: Потолок JSON и форм. Самое большое законное тело — пачка аналитики и тексты CRM, им хватает.
JSON_BODY_MAX_BYTES: Final = 1_000_000
#: Сверх кадра (`max_photo_bytes`) на multipart: граница, заголовки частей и поля формы.
MULTIPART_OVERHEAD_BYTES: Final = 2 * 1024 * 1024


class _BodyTooLarge(Exception):
    pass


class JsonBodyLimitMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope.get("method") in ("GET", "HEAD", "OPTIONS"):
            await self.app(scope, receive, send)
            return
        headers = Headers(scope=scope)
        if headers.get("content-type", "").lower().startswith("multipart/"):
            limit = get_settings().max_photo_bytes + MULTIPART_OVERHEAD_BYTES
        else:
            limit = JSON_BODY_MAX_BYTES
        declared = headers.get("content-length")
        if declared is not None and declared.isdigit() and int(declared) > limit:
            await _reject(scope, receive, send)
            return

        received = 0
        too_large = False
        started = False

        async def limited_receive() -> Message:
            nonlocal received, too_large
            message = await receive()
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                if received > limit:
                    too_large = True
                    raise _BodyTooLarge
            return message

        async def guarded_send(message: Message) -> None:
            nonlocal started
            if too_large and not started:
                return  # ответ на оборванное тело заменяется нашим 413 ниже
            started = True
            await send(message)

        try:
            await self.app(scope, limited_receive, guarded_send)
        except Exception:
            if not too_large or started:
                raise
        if too_large and not started:
            await _reject(scope, receive, send)


async def _reject(scope: Scope, receive: Receive, send: Send) -> None:
    _log.info("json_body_too_large path=%s", scope.get("path"))
    response = JSONResponse(
        {"error": "body_too_large", "message": "Слишком большой запрос.", "status_code": 413},
        status_code=413,
        headers={"Connection": "close"},
    )
    await response(scope, receive, send)
