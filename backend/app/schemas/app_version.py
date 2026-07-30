"""Контракт версии Android-сборки (owner 2026-07-30)."""

from __future__ import annotations

from pydantic import BaseModel


class AndroidVersionOut(BaseModel):
    """GET /app/android-version.

    `latest` — версия последней НАТИВНОЙ сборки ("0.1.1"); клиент сравнивает её со своим
    runtimeVersion. Пустая строка = баннер выключен. `url` — куда вести за APK.
    """

    latest: str
    url: str
