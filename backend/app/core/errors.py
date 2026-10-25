"""Unified error envelope: {"error": str, "message": str, "status_code": int}.

Mirrors the client `ApiError` shape (CLAUDE.md §12). Register the handlers on the
app so AppError, FastAPI HTTPException and request-validation errors all return it.

«Корешок» (2026-09-03): у конверта появился НЕОБЯЗАТЕЛЬНЫЙ ключ `details` — структурные
числа/флаги для тех ошибок, по которым клиент рисует состояние, а не показывает текст
(`insufficient_points` → need/free/committed, `already_requested` → mine). Ключ кладётся
ТОЛЬКО когда он не None: у всех остальных ошибок форма конверта
не меняется — на неё завязаны тесты, клиентский `ApiError` и CLAUDE.md п.12. До этого мобилка
выдирала числа регуляркой из русского текста тоста (mobile/src/lib/claimStub.ts), и любая
правка формулировки молча ломала разбор.
"""

from __future__ import annotations

import logging
from typing import Any

from fastapi import FastAPI, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.background import BackgroundTask
from starlette.exceptions import HTTPException as StarletteHTTPException

_log = logging.getLogger("swap.errors")


class AppError(Exception):
    """Domain error with a stable machine code + human message + HTTP status."""

    def __init__(
        self,
        error: str,
        message: str,
        status_code: int = status.HTTP_400_BAD_REQUEST,
        details: dict[str, Any] | None = None,
    ):
        self.error = error
        self.message = message
        self.status_code = status_code
        # Только JSON-скаляры/структуры без ПД: конверт уходит клиенту как есть.
        self.details = details
        super().__init__(message)


class QuotaHit(AppError):
    """Отказ по квоте ПЛАТНОЙ фичи (D-138 (draft)) — протокол «упёрлись в лимит».

    Наследники (`LookTryOnQuotaExceeded`, `NoCredits`, …) задают `feature` — ключ строки листа
    «Фичи»; `user_id` проставляет тот, кто поднимает (`_enforce_day_bucket`, `NoCredits(...)`).
    Обработчик `_app_error` ниже, увидев такой отказ с известным человеком, пишет строку в
    `feature_quota_hits` фоновой задачей ПОСЛЕ ответа и своей сессией — эндпоинты о журнале не
    знают, и ни один новый 429 его не обойдёт.

    Без `user_id` (квота по номеру до входа, по IP) — ничего не пишется: это осознанный недосчёт,
    тот же принцип, что у `sms_count` в D-136.
    """

    feature: str = ""

    def __init__(
        self,
        error: str,
        message: str,
        status_code: int = status.HTTP_429_TOO_MANY_REQUESTS,
        *,
        user_id: int | None = None,
        feature: str | None = None,
    ):
        super().__init__(error, message, status_code)
        self.user_id = user_id
        if feature is not None:
            self.feature = feature


def _envelope(
    error: str, message: str, status_code: int, details: dict[str, Any] | None = None
) -> JSONResponse:
    content: dict[str, Any] = {"error": error, "message": message, "status_code": status_code}
    if details is not None:  # ключ появляется только у ошибок, которые его несут (см. шапку)
        content["details"] = details
    return JSONResponse(status_code=status_code, content=content)


def register_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(AppError)
    async def _app_error(request: Request, exc: AppError) -> JSONResponse:
        # Bug #3: доменные ошибки не логировались ВООБЩЕ — 5xx (tryon_failed и т.п.) уходили
        # клиенту молча, «логов нет» было буквально.
        #
        # 4xx раньше молчали как «пользовательский шум», и это вышло боком (разбор логов
        # 2026-08-18): человек 11 раз подряд получил отказ на публикации вещи, ходил править
        # профиль, грузил аватар — и ушёл, а на сервере не осталось ни строчки. Теперь пишем и
        # их, но ТИШЕ (INFO) и БЕЗ значений полей: сам факт «на этом пути столько-то отказов с
        # таким кодом» и есть весь нужный сигнал, а значения — это ПД (телефон, имя, текст).
        level = _log.warning if exc.status_code >= 500 else _log.info
        level("%s %s -> %s %s", request.method, request.url.path, exc.status_code, exc.error)
        response = _envelope(exc.error, exc.message, exc.status_code, exc.details)
        retry_after = getattr(exc, "retry_after", None)  # set by RateLimited (429)
        if retry_after is not None:
            response.headers["Retry-After"] = str(retry_after)
        if isinstance(exc, QuotaHit) and exc.user_id is not None and exc.feature:
            # D-138 (draft): «упёрлись в лимит» — после ответа, своей сессией (сессия запроса
            # может быть в откате). Ленивый импорт: сервис тянет модели, а этот модуль — база.
            from app.services import quota_hits

            response.background = BackgroundTask(
                quota_hits.record_detached, exc.user_id, exc.feature
            )
        return response

    @app.exception_handler(StarletteHTTPException)
    async def _http_error(_: Request, exc: StarletteHTTPException) -> JSONResponse:
        code = "http_error"
        if exc.status_code == status.HTTP_401_UNAUTHORIZED:
            code = "unauthorized"
        elif exc.status_code == status.HTTP_403_FORBIDDEN:
            code = "forbidden"
        elif exc.status_code == status.HTTP_404_NOT_FOUND:
            code = "not_found"
        return _envelope(code, str(exc.detail), exc.status_code)

    @app.exception_handler(RequestValidationError)
    async def _validation_error(request: Request, exc: RequestValidationError) -> JSONResponse:
        errors = exc.errors()
        first = errors[0] if errors else {}
        loc = ".".join(str(p) for p in first.get("loc", []) if p != "body")
        message = f"{loc}: {first.get('msg', 'invalid request')}".strip(": ")
        # Разбор логов 2026-08-18: половина попыток опубликовать вещь падала сюда, и причина
        # не сохранялась НИГДЕ — этот обработчик не логировал вообще ничего. Пишем, какие поля
        # не прошли и с каким типом ошибки.
        #
        # ТОЛЬКО `loc` и `type`, никогда `msg` и никогда `input`: pydantic охотно вкладывает в
        # них само значение поля, а через эту ручку ходят телефон, имя и текст объявления —
        # то есть в лог уехали бы ПД. Полей берём до пяти: длинный список ничего не добавляет
        # к диагнозу, а строку раздувает.
        fields = ",".join(
            f"{'.'.join(str(p) for p in e.get('loc', []) if p != 'body')}={e.get('type', '?')}"
            for e in errors[:5]
        )
        _log.info("%s %s -> 422 validation_error [%s]", request.method, request.url.path, fields)
        return _envelope("validation_error", message, status.HTTP_422_UNPROCESSABLE_ENTITY)
