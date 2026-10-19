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
    names = [
        "",
        "botocore",
        "httpcore",
        "httpx",
        "PIL",
        "urllib3",
        "arq",
        "swap.tryon",
        "hpack",
        "h2",
    ]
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
    # `hpack`/`h2` — HTTP/2 под APNs: на DEBUG печатают каждый заголовок, включая токен устройства
    # в `:path` (разбор логов 2026-09-17: 55 % объёма дампа).
    for noisy in ("botocore", "httpcore", "PIL", "urllib3", "hpack", "h2"):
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
    который по определению ничего не делает. Именно он выталкивал полезные записи за кап дампа.

    Проверяем СКВОЗЬ ХЕНДЛЕР, а не вызовом `filter()` напрямую. Первая версия теста звала предикат
    в лоб, зеленела — и при этом фильтр в реальности не работал вообще: он висел на логгере `arq`,
    а фильтр логгера применяется только к записям, залогированным ЧЕРЕЗ ЭТОТ логгер. Пульс пишет
    дочерний `arq.worker`, его записи идут через ХЕНДЛЕРЫ предков, но не через их фильтры.
    Поймано только на живом воркере, поэтому тест теперь повторяет реальный путь записи.
    """
    import logging as _l

    from app.workers.worker import _DropHeartbeatChatter

    seen: list[str] = []

    class _Collect(_l.Handler):
        def emit(self, record: _l.LogRecord) -> None:
            seen.append(record.getMessage())

    handler = _Collect()
    handler.addFilter(_DropHeartbeatChatter())
    log = _l.getLogger("arq.worker")  # именно ДОЧЕРНИЙ логгер, как в arq
    log.addHandler(handler)
    log.setLevel(_l.INFO)
    try:
        log.info("  0.1s → cron:worker_heartbeat()")
        log.info("  0.1s ← cron:worker_heartbeat ● 'on'")
        # У остальных кронов строки старта и результата — единственный след их работы.
        log.info("  1.2s ← cron:run_deal_timeouts ● {'giver_confirmed_timeouts': 2}")
        log.info("  0.9s → cron:recompute_feed_scores()")
    finally:
        log.removeHandler(handler)

    assert not any("worker_heartbeat" in m for m in seen)
    assert len(seen) == 2, seen


def test_heartbeat_filter_ignores_non_arq_records() -> None:
    """Фильтр висит на КОРНЕВОМ хендлере и видит каждую строку процесса. Проверка имени логгера
    стоит первой, чтобы не платить `getMessage()` (это %-форматирование) на всём логе."""
    import logging as _l

    from app.workers.worker import _DropHeartbeatChatter

    f = _DropHeartbeatChatter()
    foreign = _l.LogRecord("swap.sms", _l.INFO, __file__, 0, "worker_heartbeat", None, None)
    assert f.filter(foreign)  # чужая строка не наше дело, даже со словом внутри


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
    root = _l.getLogger()
    try:
        quiet_arq_logging()
        assert own not in arq_log.handlers
        assert arq_log.propagate is True
        quiet_arq_logging()  # повторный вызов не должен вешать второй фильтр
        for h in root.handlers:
            assert sum(type(f).__name__ == "_DropHeartbeatChatter" for f in h.filters) == 1
    finally:
        arq_log.removeHandler(own)
        for h in root.handlers:
            h.filters = [f for f in h.filters if type(f).__name__ != "_DropHeartbeatChatter"]


def test_name_declension_debug_never_reaches_the_log() -> None:
    """`pytrovich` на DEBUG печатает по 4–6 строк на каждое склоняемое имя. Логи выдаются наружу
    ручкой дампа, поэтому это не только шум, но и чужие имена в выгрузке."""
    import logging as _l

    from app.core.logging_setup import setup_logging

    setup_logging()
    assert _l.getLogger("pytrovich").level >= _l.WARNING


def test_access_log_drops_query_values_but_keeps_shape() -> None:
    """HR5 2026-10-19 (data M-7): телефон из поиска CRM не уезжает в access-лог и дамп Loki."""
    from app.core.logging_setup import _StripAccessQuery

    record = logging.LogRecord(
        "uvicorn.access",
        logging.INFO,
        __file__,
        1,
        '%s - "%s %s HTTP/%s" %d',
        ("10.0.0.1:5555", "GET", "/admin/users?q=%2B79991234567&page=2", "1.1", 200),
        None,
    )
    assert _StripAccessQuery().filter(record)
    assert record.args == ("10.0.0.1:5555", "GET", "/admin/users?q=*&page=*", "1.1", 200)
    assert "7999" not in record.getMessage()
    plain = logging.LogRecord(
        "uvicorn.access", logging.INFO, __file__, 1, "%s", ("a", "GET", "/x", "1.1", 200), None
    )
    _StripAccessQuery().filter(plain)
    assert plain.args == ("a", "GET", "/x", "1.1", 200)


@pytest.mark.parametrize(
    ("path", "masked"),
    [
        # Кусок без `=` — целиком звёздочка (security L-6): `?+7999…` иначе уезжал как есть.
        ("/admin/users?+79991234567", "/admin/users?*"),
        ("/admin/users?q=1&+79991234567&q=2", "/admin/users?q=*&*&q=*"),
        ("/x?", "/x?*"),
    ],
)
def test_access_log_masks_valueless_and_repeated_query_parts(path: str, masked: str) -> None:
    from app.core.logging_setup import _StripAccessQuery

    record = logging.LogRecord(
        "uvicorn.access", logging.INFO, __file__, 1, "%s", ("a", "GET", path, "1.1", 200), None
    )
    _StripAccessQuery().filter(record)
    assert record.args == ("a", "GET", masked, "1.1", 200)


def test_access_query_filter_is_attached_by_setup() -> None:
    from app.core.logging_setup import _StripAccessQuery, setup_logging

    setup_logging()
    assert any(
        isinstance(f, _StripAccessQuery) for f in logging.getLogger("uvicorn.access").filters
    )
