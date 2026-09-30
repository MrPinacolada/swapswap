"""Автодокументация FastAPI в проде выключена (сверка спеки 2026-09-30).

По умолчанию `/docs`, `/redoc` и `/openapi.json` открыты всем, и на проде полная схема API
была доступна без авторизации.
"""

from __future__ import annotations

import pytest

from app.core.config import get_settings
from app.main import docs_routes


@pytest.mark.parametrize("env", ["prod", "production", "Production"])
def test_prod_has_no_docs_routes(monkeypatch: pytest.MonkeyPatch, env: str) -> None:
    s = get_settings()
    monkeypatch.setattr(s, "environment", env)
    assert docs_routes(s) == {"docs_url": None, "redoc_url": None, "openapi_url": None}


def test_dev_keeps_docs_routes(monkeypatch: pytest.MonkeyPatch) -> None:
    s = get_settings()
    monkeypatch.setattr(s, "environment", "dev")
    routes = docs_routes(s)
    assert routes["docs_url"] == "/docs" and routes["openapi_url"] == "/openapi.json"
