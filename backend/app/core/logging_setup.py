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
    "botocore", "boto3", "s3transfer", "urllib3", "httpcore", "PIL", "asyncio", "aiobotocore",
)
# Эти на INFO полезны (одна строка на запрос: «HTTP Request: POST … 200»), но не в DEBUG.
_NOISE_FLOOR_INFO = ("httpx", "arq")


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
