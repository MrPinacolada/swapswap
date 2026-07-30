"""Пол уровня для шумных сторонних логгеров (owner-инцидент 2026-07-30: 16 МБ логов за сутки).

LOG_LEVEL двигает КОРНЕВОЙ логгер, поэтому DEBUG для отладки «swap.*» тянул за собой побайтовый
httpcore, подписи SigV4 из botocore и EXIF-теги из PIL. Отладка своего кода не должна стоить
дампа, который не влезает в кап выгрузки.
"""

from __future__ import annotations

import logging

import pytest

from app.core.config import get_settings
from app.core.logging_setup import setup_logging


@pytest.fixture(autouse=True)
def _restore_levels() -> None:
    """Тест крутит глобальное состояние logging — возвращаем как было."""
    names = ["", "botocore", "httpcore", "httpx", "PIL", "urllib3", "arq", "swap.tryon"]
    saved = {n: logging.getLogger(n).level for n in names}
    yield
    for n, lvl in saved.items():
        logging.getLogger(n).setLevel(lvl)


def test_debug_keeps_app_verbose_but_muzzles_third_party(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_settings(), "log_level", "DEBUG")
    setup_logging()

    # Свои логгеры реально уходят в DEBUG — иначе отладка в проде невозможна.
    assert logging.getLogger("swap.tryon").isEnabledFor(logging.DEBUG)
    # А чужой шум — нет: именно он и надувал лог до 16 МБ.
    for noisy in ("botocore", "httpcore", "PIL", "urllib3"):
        assert not logging.getLogger(noisy).isEnabledFor(logging.DEBUG), noisy
    # httpx на INFO полезен (строка на запрос), но не на DEBUG.
    assert logging.getLogger("httpx").isEnabledFor(logging.INFO)
    assert not logging.getLogger("httpx").isEnabledFor(logging.DEBUG)


def test_info_level_is_untouched(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_settings(), "log_level", "INFO")
    setup_logging()
    assert logging.getLogger("swap.tryon").isEnabledFor(logging.INFO)
    assert not logging.getLogger("swap.tryon").isEnabledFor(logging.DEBUG)
