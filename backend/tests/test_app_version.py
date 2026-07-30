"""Версия Android-сборки: единственный канал «обновись» там, где нет магазина."""

from __future__ import annotations

import httpx
import pytest

from app.core.config import get_settings


@pytest.mark.asyncio
async def test_version_endpoint_is_public_and_off_by_default(api: httpx.AsyncClient) -> None:
    """Без auth (это та же информация, что на странице скачивания) и с пустым значением по
    умолчанию — kill-switch: клиенту не с чем сравнивать, баннер не показывается."""
    r = await api.get("/app/android-version")
    assert r.status_code == 200, r.text
    assert r.json() == {"latest": "", "url": ""}


@pytest.mark.asyncio
async def test_version_endpoint_reports_configured_build(
    api: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    s = get_settings()
    monkeypatch.setattr(s, "android_apk_version", "0.1.1")
    monkeypatch.setattr(s, "android_apk_url", "https://swapswap.ru/swap.apk")
    r = await api.get("/app/android-version")
    assert r.json() == {"latest": "0.1.1", "url": "https://swapswap.ru/swap.apk"}
