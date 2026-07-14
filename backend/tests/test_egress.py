"""Egress proxy wiring (D-05/D-37): foreign_client routes foreign provider calls through
settings.egress_proxy_url (the KZ CONNECT proxy) when set, and goes direct when empty."""

from __future__ import annotations

import pytest

from app.core import egress
from app.core.config import get_settings


def test_foreign_client_uses_egress_proxy_when_set(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: dict[str, object] = {}

    class _FakeClient:
        def __init__(self, **kwargs: object) -> None:
            captured.update(kwargs)

    monkeypatch.setattr(egress.httpx, "AsyncClient", _FakeClient)

    monkeypatch.setattr(get_settings(), "egress_proxy_url", "http://kz.example:3128")
    egress.foreign_client(5, follow_redirects=False)
    assert captured["proxy"] == "http://kz.example:3128"  # routed through the KZ box
    assert captured["follow_redirects"] is False

    captured.clear()
    monkeypatch.setattr(get_settings(), "egress_proxy_url", "")
    egress.foreign_client(5)
    assert captured["proxy"] is None  # empty → direct (dev / RF-reachable provider)
