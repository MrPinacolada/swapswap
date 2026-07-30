"""Версия Android-сборки (owner 2026-07-30).

Приложение раздаётся APK-файлом мимо магазинов. JS прилетает по OTA сам, но НАТИВНАЯ сборка —
нет: обновление целится в конкретный runtimeVersion (= версию приложения), и как только выйдет
0.1.1, установки 0.1.0 перестают получать что-либо вообще. Магазин бы сказал «доступно
обновление» — у нас этого некому сделать, поэтому говорит приложение, сверяя свою версию с этой
ручкой.

Публично и без auth: тут нет ни ПД, ни секретов — та же информация, что на странице скачивания.
"""

from __future__ import annotations

from fastapi import APIRouter

from app.core.config import get_settings
from app.schemas.app_version import AndroidVersionOut

router = APIRouter(tags=["app"])
_settings = get_settings()


@router.get("/app/android-version", response_model=AndroidVersionOut)
async def android_version() -> AndroidVersionOut:
    s = _settings
    # Пустая версия = баннер выключен: клиент не с чем сравнивать и молчит.
    return AndroidVersionOut(latest=s.android_apk_version, url=s.android_apk_url)
