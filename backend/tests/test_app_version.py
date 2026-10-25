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


def _no_wall(r: httpx.Response) -> dict[str, str]:
    """Тело ответа без поля стены, с проверкой, что стены нет: у этих тестов `min_supported`
    не задан, а форма `{latest, url}` — то, что читает старый JS (SWAP 2.0, волна 0, §1.3)."""
    body = dict(r.json())
    assert body.pop("min_supported") == ""
    return body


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
        "app_update_min_supported",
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
        assert _no_wall(r) == {"latest": "", "url": store}


@pytest.mark.asyncio
async def test_version_endpoint_reports_configured_build_per_platform(
    api: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Платформы разъезжаются: ревью в App Store идёт своим темпом, версии не совпадают."""
    s = get_settings()
    monkeypatch.setattr(s, "app_update_android_version", "0.1.1")
    monkeypatch.setattr(
        s,
        "app_update_android_url",
        "https://play.google.com/store/apps/details?id=ru.swap.app&hl=ru",
    )
    monkeypatch.setattr(s, "app_update_ios_version", "0.1.2")
    monkeypatch.setattr(s, "app_update_ios_url", "https://apps.apple.com/ru/app/id6793574252")

    r = await api.get("/app/version", params={"platform": "android"})
    assert _no_wall(r) == {
        "latest": "0.1.1",
        "url": "https://play.google.com/store/apps/details?id=ru.swap.app&hl=ru",
    }

    r = await api.get("/app/version", params={"platform": "ios"})
    assert _no_wall(r) == {"latest": "0.1.2", "url": "https://apps.apple.com/ru/app/id6793574252"}


@pytest.mark.asyncio
async def test_version_endpoint_falls_back_to_store_url(
    api: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Версия задана, ссылка — нет: кнопке всё равно есть куда вести (иначе плашка-обманка)."""
    s = get_settings()
    monkeypatch.setattr(s, "app_update_android_version", "0.1.1")
    monkeypatch.setattr(s, "app_update_ios_version", "0.1.1")

    assert _no_wall(await api.get("/app/version", params={"platform": "android"})) == {
        "latest": "0.1.1",
        "url": PLAY_URL,
    }
    assert _no_wall(await api.get("/app/version", params={"platform": "ios"})) == {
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

    assert _no_wall(await api.get("/app/version", params={"platform": "android"})) == {
        "latest": "0.1.1",
        "url": "https://swapswap.ru/swap.apk",
    }
    # iOS legacy-переменных не имеет никогда: старая схема была только про APK.
    assert _no_wall(await api.get("/app/version", params={"platform": "ios"})) == {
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

    assert _no_wall(await api.get("/app/version", params={"platform": "android"})) == {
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
    assert _no_wall(r) == {"latest": "", "url": PLAY_URL}

    s = get_settings()
    monkeypatch.setattr(s, "app_update_android_version", "0.1.2")
    monkeypatch.setattr(s, "app_update_android_url", PLAY_URL)
    assert _no_wall(await api.get("/app/android-version")) == {"latest": "0.1.2", "url": PLAY_URL}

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
    assert _no_wall(await api.get("/app/android-version")) == {
        "latest": "0.1.1",
        "url": "https://swapswap.ru/swap.apk",
    }


# ── SWAP 2.0, волна 0 (§1.3): стена обновления ──────────────────────────────────────────────


@pytest.mark.asyncio
async def test_wall_is_served_on_both_addresses_when_not_newer_than_latest(
    api: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """День релиза: `latest=2.0.0`, стена `2.0.0` — клиенты ниже видят незакрываемый экран.
    Legacy-адрес отдаёт её тоже (старый JS её не читает, но форма у ручек одна)."""
    s = get_settings()
    monkeypatch.setattr(s, "app_update_android_version", "2.0.0")
    monkeypatch.setattr(s, "app_update_ios_version", "2.0.0")
    monkeypatch.setattr(s, "app_update_min_supported", "2.0.0")
    for platform in ("android", "ios"):
        r = await api.get("/app/version", params={"platform": platform})
        assert r.json()["min_supported"] == "2.0.0"
    assert (await api.get("/app/android-version")).json()["min_supported"] == "2.0.0"


@pytest.mark.asyncio
async def test_wall_newer_than_latest_is_switched_off(
    api: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """Опечатка в одну цифру (`2.0.1` при `latest=2.0.0`) иначе ставила бы стену всем, включая
    только что обновившихся, и снималась бы только редеплоем (security 19.10)."""
    from app.api import app_version

    s = get_settings()
    monkeypatch.setattr(s, "app_update_android_version", "2.0.0")
    monkeypatch.setattr(s, "app_update_min_supported", "2.0.1")
    # Ругань в лог — одна на пару за процесс; чужой тест с той же парой не должен её съесть.
    monkeypatch.setattr(app_version, "_reported", set())
    with caplog.at_level("ERROR"):
        r = await api.get("/app/version", params={"platform": "android"})
    assert r.json()["min_supported"] == ""
    assert any("APP_UPDATE_MIN_SUPPORTED" in rec.getMessage() for rec in caplog.records)


@pytest.mark.asyncio
async def test_wall_without_latest_is_switched_off(
    api: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Плашка платформы выключена (`latest` пуст) — вести стеной некуда, стены нет."""
    s = get_settings()
    monkeypatch.setattr(s, "app_update_ios_version", "")
    monkeypatch.setattr(s, "app_update_min_supported", "2.0.0")
    r = await api.get("/app/version", params={"platform": "ios"})
    assert r.json()["min_supported"] == ""


def test_wall_setting_rejects_garbage_without_failing_start() -> None:
    """Мусор в `APP_UPDATE_MIN_SUPPORTED` не роняет старт: стены нет, ошибка в строке флагов."""
    from app.core.config import Settings

    s = Settings(app_update_min_supported="2.0")
    assert s.app_update_min_supported == ""
    assert any("APP_UPDATE_MIN_SUPPORTED" in p for p in s.update_wall_problems)
    assert Settings(app_update_min_supported=" 2.0.0 ").app_update_min_supported == "2.0.0"
