"""Central logging config (bug: «на бэке логи только инфо/логов нет»).

Nothing ever configured the ROOT logger — uvicorn/arq only configure THEIR OWN loggers, so every
app logger («swap.*», e.g. swap.moderation/swap.tryon) fell through to Python's default: WARNING+
via the last-resort stderr handler, and all `_log.info(...)` vanished. `setup_logging()` is called
from BOTH entrypoints (API `main.py` import + ARQ worker startup); `LOG_LEVEL` env tunes verbosity
(prod debugging: LOG_LEVEL=DEBUG + redeploy — no code change).
"""

from __future__ import annotations

import logging

from app.core.config import get_settings

_FORMAT = "%(asctime)s %(levelname)-7s %(name)s: %(message)s"

# LOG_LEVEL двигает КОРНЕВОЙ логгер, поэтому на DEBUG в лог валились сторонние библиотеки:
# botocore расписывает каждую подпись SigV4, httpcore — побайтовый обмен, PIL — все EXIF-теги.
# За сутки это дало 16 МБ и упёрло дамп в кап 100k строк (owner, 2026-07-30). Пол уровня для
# шумных чужих логгеров: свои «swap.*» уходят в DEBUG, чужие остаются читаемыми.
_NOISE_FLOOR_WARNING = (
    "botocore",
    "boto3",
    "s3transfer",
    "urllib3",
    "httpcore",
    "PIL",
    "asyncio",
    "aiobotocore",
    # Склонятель имён: на DEBUG печатает по 4–6 строк на КАЖДОЕ склоняемое имя («выбрано
    # правило для 'Рина'…»). В проде это чужие имена в логе, который выдаётся наружу ручкой
    # дампа, — то есть не только шум, но и лишние ПД (найдено при разборе логов 2026-08-18).
    "pytrovich",
)
# Эти на INFO полезны (одна строка на запрос: «HTTP Request: POST … 200»), но не в DEBUG.
_NOISE_FLOOR_INFO = ("httpx", "arq")
# Уровень не трогаем, но маскировать ОБЯЗАНЫ (security review 2026-08-19, M-1). У `uvicorn.access`
# СВОЙ хендлер и `propagate = False`, поэтому ни корневой фильтр, ни списки выше до него не
# дотягивались — а он пишет строку запроса целиком, вместе с путём. Секрет вебхука у нас живёт
# ИМЕННО в пути (`/billing/webhook/<secret>`, `/tg/webhook/<secret>`), так что оба уезжали в лог
# дословно, оттуда в Loki, а оттуда их выдаёт наружу `GET /admin/logs/dump`.
_REDACT_ONLY = ("uvicorn.access", "uvicorn.error", "uvicorn")

# Имена настроек, значения которых НИКОГДА не должны попасть в лог (подстрока в имени поля).
_SECRET_FIELD_HINTS = ("token", "secret", "password", "api_key", "_key")
# Короткие значения не маскируем: "on"/"off"/дефолты дали бы ложные срабатывания по всему логу.
_MIN_SECRET_LEN = 12


class _RedactSecrets(logging.Filter):
    """Чужие логгеры не знают, что в URL лежит секрет.

    httpx на INFO печатает полный URL запроса, а Telegram Bot API кладёт токен прямо в путь:
    `https://api.telegram.org/bot<ТОКЕН>/sendMessage`. После D-55 бот — это касса (кнопки с
    ценами и ссылка на оплату), то есть токен в логах = возможность разослать привязанным
    пользователям «оплати» со своей ссылкой. Логи при этом выдаются наружу через
    `/admin/logs/dump` за общим паролем. Свои логгеры аккуратны — течёт именно чужой.

    Поэтому маскируем на выходе, а не полагаемся на дисциплину вызовов: фильтр подменяет любое
    секретное значение из настроек на `***`, вне зависимости от того, кто его напечатал.
    """

    def __init__(self, secrets: tuple[str, ...]) -> None:
        super().__init__()
        self._secrets = secrets

    def filter(self, record: logging.LogRecord) -> bool:
        if not self._secrets:
            return True
        message = record.getMessage()
        if not any(secret in message for secret in self._secrets):
            return True
        for secret in self._secrets:
            message = message.replace(secret, "***")
        record.msg = message
        record.args = ()
        return True


def _known_secrets() -> tuple[str, ...]:
    """Значения секретных настроек — по имени поля, а не по списку: новый секрет в config.py
    попадает под маскировку сам, без правки этого файла."""
    values: set[str] = set()
    for name, value in get_settings().model_dump().items():
        if not isinstance(value, str) or len(value) < _MIN_SECRET_LEN:
            continue
        if any(hint in name.lower() for hint in _SECRET_FIELD_HINTS):
            values.add(value)
    return tuple(values)


def setup_logging() -> None:
    level = getattr(logging, get_settings().log_level.upper(), logging.INFO)
    # Root gets a handler only if it has none (uvicorn's own loggers keep their handlers/format).
    logging.basicConfig(level=level, format=_FORMAT)
    logging.getLogger().setLevel(level)
    # Noise floor: SQLAlchemy engine echoes at INFO are too chatty even for DEBUG sessions.
    logging.getLogger("sqlalchemy.engine").setLevel(max(level, logging.WARNING))
    for name in _NOISE_FLOOR_WARNING:
        logging.getLogger(name).setLevel(max(level, logging.WARNING))
    for name in _NOISE_FLOOR_INFO:
        logging.getLogger(name).setLevel(max(level, logging.INFO))
    # Маскировка — и на корневых хендлерах (наш формат), и на самих шумных логгерах: у uvicorn
    # свои хендлеры, до них корневой фильтр не дотянется, а фильтр логгера срабатывает раньше
    # распространения записи.
    redact = _RedactSecrets(_known_secrets())
    for handler in logging.getLogger().handlers:
        handler.addFilter(redact)
    for name in (*_NOISE_FLOOR_INFO, *_NOISE_FLOOR_WARNING, *_REDACT_ONLY):
        logging.getLogger(name).addFilter(redact)
    _log_effective_providers()


def _log_effective_providers() -> None:
    """Одна строка на старте: какие kill-switch'и реально подняты. Фича, молча выключенная в
    проде, — повторяющийся класс инцидента (D-67 авто-детект сутки отдавал пустоту, потому что
    VISION_DETECT_PROVIDER остался дефолтным `stub`, а снаружи это выглядело как «определяет
    странно»). Секретов не печатаем — только имена провайдеров и флаги."""
    s = get_settings()
    logging.getLogger("swap.startup").info(
        "providers: neuro=%s vision_detect=%s tryon=%s sms=%s storage=%s | billing=%s tg_bot=%s",
        s.neuro_provider,
        s.vision_detect_provider,
        s.tryon_provider,
        s.sms_provider,
        s.storage_backend,
        "on" if s.billing_enabled else "off",
        "on" if s.tg_bot_token else "off",
    )
