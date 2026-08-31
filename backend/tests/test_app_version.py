"""Плашка «Вышла новая версия»: единственный способ сказать про новую НАТИВНУЮ сборку.

Ошибиться здесь можно в обе стороны, и обе дорогие: промолчать (человек сидит на сборке,
отрезанной от OTA) или соврать про обновление на свежей сборке (доверие к плашке умирает с
первого раза). Плюс отдельный класс аварии — сломать legacy-адрес: между деплоем бэка и
применением OTA у людей работает старый JS, который ходит только туда.
"""

from __future__ import annotations

import httpx
import pytest

from app.core.config import get_settings

PLAY_URL = "https://play.google.com/store/apps/details?id=ru.swap.app"
APPSTORE_URL = "https://apps.apple.com/app/id6793574252"


@pytest.fixture(autouse=True)
def _clean_update_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    """Пустое окружение по умолчанию: тест не должен зависеть от того, что лежит в .env."""
    s = get_settings()
    for name in (
        "app_update_android_version",
        "app_update_android_url",
        "app_update_ios_version",
        "app_update_ios_url",
        "android_apk_version",
        "android_apk_url",
    ):
        monkeypatch.setattr(s, name, "")


@pytest.mark.asyncio
async def test_version_endpoint_is_public_and_off_by_default(api: httpx.AsyncClient) -> None:
    """Без auth (это та же информация, что на карточке в магазине) и с пустой версией —
    kill-switch: клиенту не с чем сравнивать, плашка не показывается."""
    for platform, store in (("android", PLAY_URL), ("ios", APPSTORE_URL)):
        r = await api.get("/app/version", params={"platform": platform})
        assert r.status_code == 200, r.text
        # Ссылка на магазин — константа, её отдаём всегда; выключателем служит только версия.
        assert r.json() == {"latest": "", "url": store}


@pytest.mark.asyncio
async def test_version_endpoint_reports_configured_build_per_platform(
    api: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Платформы разъезжаются: ревью в App Store идёт своим темпом, версии не совпадают."""
    s = get_settings()
    monkeypatch.setattr(s, "app_update_android_version", "0.1.1")
    monkeypatch.setattr(s, "app_update_android_url", "https://play.google.com/store/apps/details?id=ru.swap.app&hl=ru")
    monkeypatch.setattr(s, "app_update_ios_version", "0.1.2")
    monkeypatch.setattr(s, "app_update_ios_url", "https://apps.apple.com/ru/app/id6793574252")

    r = await api.get("/app/version", params={"platform": "android"})
    assert r.json() == {
        "latest": "0.1.1",
        "url": "https://play.google.com/store/apps/details?id=ru.swap.app&hl=ru",
    }

    r = await api.get("/app/version", params={"platform": "ios"})
    assert r.json() == {"latest": "0.1.2", "url": "https://apps.apple.com/ru/app/id6793574252"}


@pytest.mark.asyncio
async def test_version_endpoint_falls_back_to_store_url(
    api: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Версия задана, ссылка — нет: кнопке всё равно есть куда вести (иначе плашка-обманка)."""
    s = get_settings()
    monkeypatch.setattr(s, "app_update_android_version", "0.1.1")
    monkeypatch.setattr(s, "app_update_ios_version", "0.1.1")

    assert (await api.get("/app/version", params={"platform": "android"})).json() == {
        "latest": "0.1.1",
        "url": PLAY_URL,
    }
    assert (await api.get("/app/version", params={"platform": "ios"})).json() == {
        "latest": "0.1.1",
        "url": APPSTORE_URL,
    }


@pytest.mark.asyncio
async def test_version_endpoint_rejects_unknown_platform(api: httpx.AsyncClient) -> None:
    """Опечатка в платформе — 422, а не молчаливая выдача чужого магазина."""
    r = await api.get("/app/version", params={"platform": "web"})
    assert r.status_code == 422, r.text


@pytest.mark.asyncio
async def test_legacy_env_still_feeds_android(
    api: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Старые ANDROID_APK_* — запасной источник. Без этого деплой бэка погасил бы плашку у всех
    Android-установок в момент, когда новые переменные ещё не заведены руками в панели."""
    s = get_settings()
    monkeypatch.setattr(s, "android_apk_version", "0.1.1")
    monkeypatch.setattr(s, "android_apk_url", "https://swapswap.ru/swap.apk")

    assert (await api.get("/app/version", params={"platform": "android"})).json() == {
        "latest": "0.1.1",
        "url": "https://swapswap.ru/swap.apk",
    }
    # iOS legacy-переменных не имеет никогда: старая схема была только про APK.
    assert (await api.get("/app/version", params={"platform": "ios"})).json() == {
        "latest": "",
        "url": APPSTORE_URL,
    }


@pytest.mark.asyncio
async def test_new_env_wins_over_legacy(
    api: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Заведя новые переменные, владелец не обязан вычищать старые в ту же секунду."""
    s = get_settings()
    monkeypatch.setattr(s, "android_apk_version", "0.1.1")
    monkeypatch.setattr(s, "android_apk_url", "https://swapswap.ru/swap.apk")
    monkeypatch.setattr(s, "app_update_android_version", "0.1.2")
    monkeypatch.setattr(s, "app_update_android_url", PLAY_URL)

    assert (await api.get("/app/version", params={"platform": "android"})).json() == {
        "latest": "0.1.2",
        "url": PLAY_URL,
    }


@pytest.mark.asyncio
async def test_legacy_endpoint_still_serves_android_pair(
    api: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`/app/android-version` — адрес, который знает СТАРЫЙ JS (он работает у людей до второго
    холодного старта после OTA). Ломать его = отобрать сигнал «обновись» ровно у тех, кто сидит
    на старой сборке. Он обязан подхватывать и НОВЫЕ переменные тоже."""
    r = await api.get("/app/android-version")
    assert r.status_code == 200, r.text
    assert r.json() == {"latest": "", "url": PLAY_URL}

    s = get_settings()
    monkeypatch.setattr(s, "app_update_android_version", "0.1.2")
    monkeypatch.setattr(s, "app_update_android_url", PLAY_URL)
    assert (await api.get("/app/android-version")).json() == {"latest": "0.1.2", "url": PLAY_URL}

    # …и остаётся андроидным: iOS-настройки в него не протекают.
    monkeypatch.setattr(s, "app_update_ios_version", "9.9.9")
    assert (await api.get("/app/android-version")).json()["latest"] == "0.1.2"


@pytest.mark.asyncio
async def test_legacy_endpoint_still_reads_legacy_env(
    api: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Прод в момент деплоя: новых переменных ещё нет, старые есть — плашка у старого JS живёт."""
    s = get_settings()
    monkeypatch.setattr(s, "android_apk_version", "0.1.1")
    monkeypatch.setattr(s, "android_apk_url", "https://swapswap.ru/swap.apk")
    assert (await api.get("/app/android-version")).json() == {
        "latest": "0.1.1",
        "url": "https://swapswap.ru/swap.apk",
    }
