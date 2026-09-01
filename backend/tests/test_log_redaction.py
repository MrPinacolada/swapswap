"""Секреты не должны попадать в лог даже через ЧУЖИЕ логгеры (аудит платёжки, 30.07.2026).

Конкретный случай: httpx на INFO печатает полный URL запроса, а Telegram Bot API носит токен
прямо в пути. Логи выдаются наружу ручкой /admin/logs/dump, а бот после D-55 — касса.
"""

from __future__ import annotations

import logging

import pytest
from uvicorn.config import LOGGING_CONFIG
from uvicorn.logging import AccessFormatter

from app.core.config import get_settings
from app.core.logging_setup import _known_secrets, _RedactSecrets, setup_logging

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


# --- Форма записи: маскировка не должна ломать чужие форматтеры -------------------------------
# Аудит прод-логов 2026-09-01. Фильтр схлопывал запись с секретом в готовую строку и обнулял
# `record.args`, а `AccessFormatter` uvicorn распаковывает РОВНО пять аргументов и на пустом
# кортеже падает: `ValueError: not enough values to unpack (expected 5, got 0)`. Вместо строки
# доступа в поток уезжал 85-строчный «--- Logging error ---», то есть запроса в access-логе не
# было вообще — 55 раз за 21.08–30.08.2026, и ровно на двух путях, где секрет лежит в URL:
# `POST /billing/webhook/*` (касса) и `POST /tg/webhook/*` (вход через бота).
#
# Тесты ниже обязаны прогонять запись через НАСТОЯЩИЙ форматтер: само по себе обнуление args
# ошибки не даёт, падает именно форматирование, и старые тесты (они смотрят `getMessage()`)
# эту поломку не видели.

# Формат берём у самого uvicorn, чтобы тест не разъехался с его дефолтом.
_ACCESS_FMT: str = LOGGING_CONFIG["formatters"]["access"]["fmt"]


def _uvicorn_access_record(path: str) -> logging.LogRecord:
    """Запись ровно той формы, которую делает `uvicorn.protocols.http`: пять аргументов —
    client_addr, method, full_path, http_version, status_code."""
    return logging.LogRecord(
        name="uvicorn.access",
        level=logging.INFO,
        pathname=__file__,
        lineno=1,
        msg='%s - "%s %s HTTP/%s" %d',
        args=("77.75.154.206:0", "POST", path, "1.1", 200),
        exc_info=None,
    )


def test_access_record_still_formats_after_redaction(monkeypatch: pytest.MonkeyPatch) -> None:
    """Регрессия: строка доступа к вебхуку кассы должна доезжать до access-лога, не в трейс."""
    monkeypatch.setattr(get_settings(), "billing_webhook_path_secret", WEBHOOK_SECRET)
    setup_logging()

    record = _uvicorn_access_record(f"/billing/webhook/{WEBHOOK_SECRET}")
    # `Logger.filter` прогоняет все фильтры логгера — то есть проверяем и проводку из
    # `setup_logging()`, а не только сам класс. С 3.12 он возвращает саму запись, не True.
    assert logging.getLogger("uvicorn.access").filter(record), "запись отсеялась фильтром"

    assert isinstance(record.args, tuple), "args схлопнулись — AccessFormatter такое не переживёт"
    assert len(record.args) == 5, f"AccessFormatter ждёт 5 аргументов, получил {record.args!r}"
    assert record.args[4] == 200, "статус-код — int, маскировка не должна делать из него строку"

    line = AccessFormatter(_ACCESS_FMT, use_colors=False).format(record)
    assert WEBHOOK_SECRET not in line, "секрет вебхука уехал в access-лог как есть"
    assert "/billing/webhook/***" in line
    assert "POST" in line and "77.75.154.206:0" in line, "строка доступа должна остаться целой"


def test_access_record_without_secrets_is_untouched(monkeypatch: pytest.MonkeyPatch) -> None:
    """Быстрый путь: в записи секрета нет — фильтр не трогает ни msg, ни args."""
    monkeypatch.setattr(get_settings(), "billing_webhook_path_secret", WEBHOOK_SECRET)
    setup_logging()

    record = _uvicorn_access_record("/items/feed")
    before = (record.msg, record.args)
    assert logging.getLogger("uvicorn.access").filter(record), "запись отсеялась фильтром"
    assert (record.msg, record.args) == before


def test_secret_in_msg_without_args_is_masked() -> None:
    """Второй канал утечки: секрет бывает не в args, а прямо в готовом `msg` (f-строка)."""
    msg = f"webhook set: /tg/webhook/{WEBHOOK_SECRET}"
    record = logging.LogRecord("swap.tg", logging.INFO, __file__, 1, msg, None, None)
    assert _RedactSecrets((WEBHOOK_SECRET,)).filter(record) is True
    assert WEBHOOK_SECRET not in record.getMessage()
    assert "/tg/webhook/***" in record.getMessage()


def test_dict_args_keep_their_shape() -> None:
    """logging разрешает `%(name)s` с маппингом вместо кортежа — форму держим и здесь."""
    record = logging.LogRecord(
        "swap.tg",
        logging.INFO,
        __file__,
        1,
        "path=%(path)s status=%(code)d",
        {"path": f"/tg/webhook/{WEBHOOK_SECRET}", "code": 200},
        None,
    )
    assert _RedactSecrets((WEBHOOK_SECRET,)).filter(record) is True
    assert isinstance(record.args, dict)
    assert set(record.args) == {"path", "code"}
    assert record.args["code"] == 200
    assert record.getMessage() == "path=/tg/webhook/*** status=200"


def test_secret_hidden_inside_non_string_arg_still_never_leaks() -> None:
    """Последний рубеж: секрет приехал внутри объекта (`%s` от списка), точечная маскировка до
    него не достаёт. Тогда запись схлопывается по-старому — утёкший секрет дороже формы."""
    record = logging.LogRecord(
        "swap.x", logging.INFO, __file__, 1, "payload=%s ok=%s", ([WEBHOOK_SECRET], True), None
    )
    assert _RedactSecrets((WEBHOOK_SECRET,)).filter(record) is True
    assert WEBHOOK_SECRET not in record.getMessage()


def test_secret_with_percent_inside_does_not_raise_into_caller() -> None:
    """Секрет с `%` внутри может сбить число подстановок при маскировке `msg`. Исключение из
    фильтра прилетело бы в код, который всего лишь позвал `logger.info(...)`, — ловим и
    схлопываем."""
    weird = "ab%sef-0123456789"
    record = logging.LogRecord(
        "swap.x", logging.INFO, __file__, 1, f"%s /{weird}", (weird, "X"), None
    )
    assert _RedactSecrets((weird,)).filter(record) is True
    assert weird not in record.getMessage()
