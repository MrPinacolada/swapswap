"""Секреты не должны попадать в лог даже через ЧУЖИЕ логгеры (аудит платёжки, 30.07.2026).

Конкретный случай: httpx на INFO печатает полный URL запроса, а Telegram Bot API носит токен
прямо в пути. Логи выдаются наружу ручкой /admin/logs/dump, а бот после D-55 — касса.
"""

from __future__ import annotations

import logging

import pytest

from app.core.config import get_settings
from app.core.logging_setup import _known_secrets, setup_logging

TOKEN = "1234567890:AAH-ThisIsAFakeBotTokenForTests"


def test_bot_token_is_masked_in_httpx_log(
    caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "tg_bot_token", TOKEN)
    setup_logging()  # перечитывает секреты из настроек и вешает фильтр

    with caplog.at_level(logging.INFO, logger="httpx"):
        # Ровно то, что печатает httpx._client на каждый запрос.
        logging.getLogger("httpx").info(
            'HTTP Request: POST https://api.telegram.org/bot%s/sendMessage "HTTP/1.1 200 OK"',
            TOKEN,
        )

    text = "\n".join(r.getMessage() for r in caplog.records)
    assert TOKEN not in text, "токен бота утёк в лог через httpx"
    assert "***" in text and "api.telegram.org" in text, "маскировка не должна съедать сам URL"


def test_secrets_are_discovered_by_field_name(monkeypatch: pytest.MonkeyPatch) -> None:
    """Список секретов строится по ИМЕНИ поля — новый секрет в config.py защищён сам собой."""
    monkeypatch.setattr(get_settings(), "tg_bot_token", TOKEN)
    monkeypatch.setattr(get_settings(), "billing_webhook_path_secret", "s" * 32)

    secrets = _known_secrets()
    assert TOKEN in secrets
    assert "s" * 32 in secrets


def test_short_values_are_not_masked(monkeypatch: pytest.MonkeyPatch) -> None:
    """Короткие значения (`on`, `stub`, пустые дефолты) под маску не идут — иначе половина
    лога превратилась бы в звёздочки."""
    monkeypatch.setattr(get_settings(), "tg_bot_token", "short")
    assert "short" not in _known_secrets()
