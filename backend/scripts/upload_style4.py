#!/usr/bin/env python3
"""Заливка картинок 28 стилей анкеты v4 в ПУБЛИЧНЫЙ бакет (`style4/T01.jpg` … `style4/T28.jpg`).

Картинки — наши (владелец 18.11), исходники лежат в `docs/research/moodboard-v4-2026-11-18/style4/`.
Публичный префикс `style4/` (см. `storage.py`): стабильный адрес без подписи, меняются без OTA.
Ключи фиксированные — на них ссылается каталог `assets/style/v4.json`.

Кредов не спрашивает: те же переменные окружения, что у бэкенда (`make_storage(get_settings())`).

    # dev, MinIO
    cd backend && STORAGE_BACKEND=s3 .venv/bin/python scripts/upload_style4.py
    # prod — с набором env бэкенда из Coolify
    STORAGE_BACKEND=s3 S3_ENDPOINT=... S3_ACCESS_KEY=... S3_SECRET_KEY=... S3_PUBLIC_BUCKET=... \\
        S3_PUBLIC_URL_BASE=... python scripts/upload_style4.py

Идемпотентен: повторный запуск перезаписывает те же ключи.
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.core.config import get_settings  # noqa: E402
from app.services import style_v4  # noqa: E402
from app.services.storage import make_storage  # noqa: E402

SRC = Path(__file__).resolve().parents[2] / "docs/research/moodboard-v4-2026-11-18/style4"


async def main() -> int:
    storage = make_storage(get_settings())
    missing = [s.id for s in style_v4.CATALOG.styles.values() if not (SRC / f"{s.id}.jpg").exists()]
    if missing:
        print("нет файлов:", ", ".join(missing))
        return 1
    for s in style_v4.CATALOG.styles.values():
        data = (SRC / f"{s.id}.jpg").read_bytes()
        await storage.put(s.img, data, "image/jpeg")  # type: ignore[attr-defined]
        print("ok", s.img, len(data) // 1024, "KB", storage.url(s.img))
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
