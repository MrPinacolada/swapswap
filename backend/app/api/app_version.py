"""Версия последней нативной сборки — плашка «Вышла новая версия».

Owner 2026-07-30 (Android-APK) → 2026-08-31 (обе платформы, ведём В МАГАЗИН).

Зачем это вообще есть. Изначально — потому что APK раздавался мимо магазинов и про новую
НАТИВНУЮ сборку сказать было некому: OTA целится в конкретный runtimeVersion (= версию
приложения), поэтому в момент выпуска 0.1.1 установки 0.1.0 отрезаны от обновлений навсегда и
молча. Теперь APK с лендинга снят (ключ подписи APK и ключ Google Play оказались одним и тем
же — Play видит установку с лендинга как свою), но плашка осталась: автообновление у людей
бывает выключено или ограничено Wi-Fi, а на iOS обновление ждёт, пока человек сам откроет
App Store. Плашка теперь ведёт в магазин, а не на файл.

Публично и без auth: тут нет ни ПД, ни секретов — та же информация, что на странице приложения
в магазине.
"""

from __future__ import annotations

import logging
from typing import Literal

from fastapi import APIRouter, Query

from app.core.config import get_settings
from app.schemas.app_version import AppVersionOut

router = APIRouter(tags=["app"])
_settings = get_settings()
_log = logging.getLogger(__name__)
# Какие пары (стена, latest) уже отругали в лог: ручка публичная и частая, одна ошибка на пару.
_reported: set[tuple[str, str]] = set()

UpdatePlatform = Literal["android", "ios"]

# Куда вести, если ссылка не задана в окружении. Дефолт, а не обязательная переменная: адреса
# карточек в магазинах постоянны (они привязаны к bundle id / package name), и заставлять
# владельца вбивать их на каждом релизе — лишний способ ошибиться. Клиент тоже держит эти
# ссылки у себя: ответ бэка может доехать пустым, а кнопке всё равно надо куда-то вести.
_STORE_URL: dict[str, str] = {
    "android": "https://play.google.com/store/apps/details?id=ru.swap.app",
    "ios": "https://apps.apple.com/app/id6793574252",
}


def _version_tuple(value: str) -> tuple[int, ...] | None:
    """`"0.1.4"` → `(0, 1, 4)`; всё, что не цифры через точку, → `None`."""
    parts = value.split(".")
    if not all(p.isascii() and p.isdigit() for p in parts):
        return None
    return tuple(int(p) for p in parts)


def _min_supported(latest: str) -> str:
    """Стена обновления (волна 0, §1.3) — только если она не новее `latest` этой платформы.

    `APP_UPDATE_MIN_SUPPORTED=2.0.1` при `latest=2.0.0` — опечатка в одну цифру — поставила бы
    незакрываемую стену всем, включая только что обновившихся, и снять её можно было бы только
    редеплоем (security 19.10). Поэтому такая пара гасится здесь с ошибкой в лог. Пустой `latest`
    (плашка платформы выключена) тоже гасит стену: вести стеной некуда.
    """
    wall = _settings.app_update_min_supported
    if not wall:
        return ""
    wall_v, latest_v = _version_tuple(wall), _version_tuple(latest)
    if wall_v is not None and latest_v is not None and wall_v <= latest_v:
        return wall
    if (wall, latest) not in _reported:
        _reported.add((wall, latest))
        _log.error(
            "app_version: APP_UPDATE_MIN_SUPPORTED=%s is newer than latest=%r — update wall OFF",
            wall,
            latest,
        )
    return ""


def _resolve(platform: UpdatePlatform) -> AppVersionOut:
    """Версия и ссылка для платформы: новые переменные → legacy → дефолтный магазин.

    Legacy-ступень (`ANDROID_APK_*`) нужна ровно на время выката: бэк уезжает на прод раньше,
    чем владелец заведёт новые переменные в панели, и без неё деплой мгновенно погасил бы плашку
    у всех Android-установок.
    """
    s = _settings
    if platform == "ios":
        latest = s.app_update_ios_version
        return AppVersionOut(
            latest=latest,
            url=s.app_update_ios_url or _STORE_URL["ios"],
            min_supported=_min_supported(latest),
        )
    latest = s.app_update_android_version or s.android_apk_version
    return AppVersionOut(
        latest=latest,
        url=s.app_update_android_url or s.android_apk_url or _STORE_URL["android"],
        min_supported=_min_supported(latest),
    )


@router.get("/app/version", response_model=AppVersionOut)
async def app_version(platform: UpdatePlatform = Query(...)) -> AppVersionOut:
    # Пустая версия = плашка выключена: клиенту не с чем сравнивать и он молчит.
    return _resolve(platform)


@router.get("/app/android-version", response_model=AppVersionOut)
async def android_version() -> AppVersionOut:
    """Legacy-адрес той же информации. НЕ УДАЛЯТЬ И НЕ ЛОМАТЬ.

    Между деплоем бэка и применением OTA (второй холодный старт, см. docs/operations/releasing.md)
    у людей работает СТАРЫЙ JS, который умеет ходить только сюда. Сломать эту ручку = отобрать
    сигнал «обновись» ровно у тех, кто сидит на старой сборке, то есть у единственных, кому он
    нужен. Отдаёт андроидную пару — по тому же правилу, что и `/app/version?platform=android`,
    поэтому владельцу достаточно завести новые переменные: старые клиенты увидят их тоже.
    """
    return _resolve("android")
