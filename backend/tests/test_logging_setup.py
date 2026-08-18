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


# ── Шум воркера (разбор логов 2026-08-18) ──


def test_heartbeat_chatter_is_dropped_but_other_crons_survive() -> None:
    """Половина лога воркера за сутки (5669 строк из 11 471) была про минутный пульс — крон,
    который по определению ничего не делает. Именно он выталкивал полезные записи за кап дампа."""
    import logging as _l

    from app.workers.worker import _DropHeartbeatChatter

    f = _DropHeartbeatChatter()

    def rec(msg: str) -> _l.LogRecord:
        return _l.LogRecord("arq.worker", _l.INFO, __file__, 0, msg, None, None)

    assert not f.filter(rec("  0.1s → cron:worker_heartbeat()"))
    assert not f.filter(rec("  0.1s ← cron:worker_heartbeat ● 'on'"))
    # У остальных кронов строки старта и результата — единственный след их работы.
    assert f.filter(rec("  1.2s ← cron:run_deal_timeouts ● {'agreed_timeouts': 2}"))
    assert f.filter(rec("  0.9s → cron:recompute_feed_scores()"))


def test_arq_logger_does_not_duplicate_into_root() -> None:
    """arq ставил свой хендлер И пропагировал в корневой — каждое событие писалось дважды,
    в двух форматах. Оставлен наш: у него есть фильтр маскировки секретов.

    Проверяем ОТДЕЛЬНУЮ функцию, а не `_startup` целиком: тот поднимает хранилище, провайдеры и
    WS-издателя, то есть меняет глобальное состояние процесса и роняет соседние тесты.
    """
    import logging as _l

    from app.workers.worker import quiet_arq_logging

    arq_log = _l.getLogger("arq")
    own = _l.StreamHandler()
    arq_log.addHandler(own)  # как это делает сам arq
    try:
        quiet_arq_logging()
        assert own not in arq_log.handlers
        assert arq_log.propagate is True
        quiet_arq_logging()  # повторный вызов не должен вешать второй фильтр
        assert sum(type(f).__name__ == "_DropHeartbeatChatter" for f in arq_log.filters) == 1
    finally:
        arq_log.removeHandler(own)
        arq_log.filters = [
            f for f in arq_log.filters if type(f).__name__ != "_DropHeartbeatChatter"
        ]


def test_name_declension_debug_never_reaches_the_log() -> None:
    """`pytrovich` на DEBUG печатает по 4–6 строк на каждое склоняемое имя. Логи выдаются наружу
    ручкой дампа, поэтому это не только шум, но и чужие имена в выгрузке."""
    import logging as _l

    from app.core.logging_setup import setup_logging

    setup_logging()
    assert _l.getLogger("pytrovich").level >= _l.WARNING
