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


WEBHOOK_SECRET = "whsec-0123456789abcdef"


class _Capture(logging.Handler):
    """Свой хендлер прямо на логгере — как у uvicorn. `caplog` тут не годится: он ловит записи,
    ДОШЕДШИЕ до корня, а весь смысл находки в том, что у `uvicorn.access` стоит
    `propagate = False` и до корня (с его фильтром) запись не доходит вообще."""

    def __init__(self) -> None:
        super().__init__()
        self.lines: list[str] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.lines.append(record.getMessage())


def _emit_via_uvicorn_access(path: str) -> str:
    """Записать строку доступа ровно так, как это делает uvicorn, в его же изоляции."""
    logger = logging.getLogger("uvicorn.access")
    cap = _Capture()
    prev_propagate = logger.propagate
    logger.propagate = False  # как настраивает сам uvicorn
    logger.addHandler(cap)
    try:
        logger.info('%s - "%s %s HTTP/1.1" %d', "10.0.0.1", "POST", path, 200)
    finally:
        logger.removeHandler(cap)
        logger.propagate = prev_propagate
    return "\n".join(cap.lines)


def test_webhook_path_secret_is_masked_in_uvicorn_access_log(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Security review 2026-08-19 (M-1): у `uvicorn.access` СВОЙ хендлер и `propagate = False`.

    Ни корневой фильтр, ни списки шумных логгеров до него не дотягивались, а он печатает строку
    запроса целиком — вместе с путём. Секрет вебхука у нас живёт ИМЕННО в пути
    (`/billing/webhook/<secret>`), поэтому он уезжал в лог дословно, оттуда в Loki, а оттуда его
    выдаёт наружу `GET /admin/logs/dump`. То есть секрет кассы читал любой, кто может скачать логи.
    """
    monkeypatch.setattr(get_settings(), "billing_webhook_path_secret", WEBHOOK_SECRET)
    setup_logging()

    text = _emit_via_uvicorn_access(f"/billing/webhook/{WEBHOOK_SECRET}")
    assert WEBHOOK_SECRET not in text, "секрет вебхука уехал в access-лог как есть"
    assert "/billing/webhook/" in text  # сам факт запроса виден — маскируется только значение


def test_tg_webhook_secret_is_masked_in_uvicorn_access_log(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Второй вебхук того же класса: через него идёт OTP-фолбэк, и путь — половина его защиты."""
    tg_secret = "tgsec-0123456789abcdef"
    monkeypatch.setattr(get_settings(), "tg_webhook_path_secret", tg_secret)
    setup_logging()

    assert tg_secret not in _emit_via_uvicorn_access(f"/tg/webhook/{tg_secret}")
