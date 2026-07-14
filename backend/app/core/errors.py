"""Unified error envelope: {"error": str, "message": str, "status_code": int}.

Mirrors the client `ApiError` shape (CLAUDE.md §12). Register the handlers on the
app so AppError, FastAPI HTTPException and request-validation errors all return it.
"""

from __future__ import annotations

import logging

from fastapi import FastAPI, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

_log = logging.getLogger("swap.errors")


class AppError(Exception):
    """Domain error with a stable machine code + human message + HTTP status."""

    def __init__(self, error: str, message: str, status_code: int = status.HTTP_400_BAD_REQUEST):
        self.error = error
        self.message = message
        self.status_code = status_code
        super().__init__(message)


def _envelope(error: str, message: str, status_code: int) -> JSONResponse:
    return JSONResponse(
        status_code=status_code,
        content={"error": error, "message": message, "status_code": status_code},
    )


def register_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(AppError)
    async def _app_error(request: Request, exc: AppError) -> JSONResponse:
        # Bug #3: доменные ошибки не логировались ВООБЩЕ — 5xx (tryon_failed и т.п.) уходили
        # клиенту молча, «логов нет» было буквально. 4xx оставляем тихими (пользовательский шум).
        if exc.status_code >= 500:
            _log.warning(
                "%s %s -> %s %s", request.method, request.url.path, exc.status_code, exc.error
            )
        response = _envelope(exc.error, exc.message, exc.status_code)
        retry_after = getattr(exc, "retry_after", None)  # set by RateLimited (429)
        if retry_after is not None:
            response.headers["Retry-After"] = str(retry_after)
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
    async def _validation_error(_: Request, exc: RequestValidationError) -> JSONResponse:
        first = exc.errors()[0] if exc.errors() else {}
        loc = ".".join(str(p) for p in first.get("loc", []) if p != "body")
        message = f"{loc}: {first.get('msg', 'invalid request')}".strip(": ")
        return _envelope("validation_error", message, status.HTTP_422_UNPROCESSABLE_ENTITY)
