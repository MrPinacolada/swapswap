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


def test_telegram_client_uses_the_proxy_by_default(monkeypatch: pytest.MonkeyPatch) -> None:
    """Bot API ходит туннелем, если тот задан.

    `api.telegram.org` с РФ-хоста отвечает через раз: за неделю 02–09.08 проба здоровья собрала
    28 таймаутов до него, а 27.08 та же дыра съела у живого юзера просьбу оплатить примерки. Это
    ОБРАТНОЕ решение к погоде из соседнего теста, и разница не в осторожности, а в факте: погода
    из РФ открывается, Telegram — нет.
    """
    captured: dict[str, object] = {}

    class _FakeClient:
        def __init__(self, **kwargs: object) -> None:
            captured.update(kwargs)

    monkeypatch.setattr(egress.httpx, "AsyncClient", _FakeClient)
    s = get_settings()
    monkeypatch.setattr(s, "egress_proxy_url", "http://kz.example:3128")

    egress.telegram_client(10)
    assert captured["proxy"] == "http://kz.example:3128"

    # Откат одной переменной: если у прокси окажется список разрешённых хостов без телеграма,
    # `ConnectTimeout` сменится на `ProxyError`, и вернуться надо мгновенно.
    captured.clear()
    monkeypatch.setattr(s, "telegram_via_proxy", False)
    egress.telegram_client(10)
    assert captured["proxy"] is None

    # Туннеля нет вовсе (дев) — идём напрямую, флаг тут ни при чём.
    captured.clear()
    monkeypatch.setattr(s, "telegram_via_proxy", True)
    monkeypatch.setattr(s, "egress_proxy_url", "")
    egress.telegram_client(10)
    assert captured["proxy"] is None
