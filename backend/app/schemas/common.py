"""Shared response shapes."""

from __future__ import annotations

from pydantic import BaseModel


class ErrorResponse(BaseModel):
    """Unified error envelope (see app.core.errors). Documented on error responses."""

    error: str
    message: str
    status_code: int
