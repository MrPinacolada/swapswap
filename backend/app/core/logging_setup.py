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


def setup_logging() -> None:
    level = getattr(logging, get_settings().log_level.upper(), logging.INFO)
    # Root gets a handler only if it has none (uvicorn's own loggers keep their handlers/format).
    logging.basicConfig(level=level, format=_FORMAT)
    logging.getLogger().setLevel(level)
    # Noise floor: SQLAlchemy engine echoes at INFO are too chatty even for DEBUG sessions.
    logging.getLogger("sqlalchemy.engine").setLevel(max(level, logging.WARNING))
