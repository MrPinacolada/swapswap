"""SWAP 2.0, волна 0 (docs/research/new-accent-2026-10-13/07-wave0-spec.md §1.1, §3.1): флаги.

Три флага и один allowlist решают, что живёт на проде в переходный период: ручки 2.0 открыты только
своим, линия Даром закрывается одной переменной в день релиза. Ошибка в любую сторону дорогая:
открыть 2.0 всем до релиза (платные вызовы у чужих людей) или погасить Даром раньше времени.
"""

from __future__ import annotations

import httpx
import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.api.deps import require_new_accent_enabled
from app.core.config import Settings, get_settings
from app.core.errors import AppError
from app.core.flags import new_accent_open
from app.core.security import create_access_token
from app.models.user import User

DEMO = "+79990000001"


# ── allowlist и гард настроек ────────────────────────────────────────────────────────────────


def test_allowlist_parses_ids_with_spaces_and_trailing_comma() -> None:
    s = Settings(new_accent_user_ids=" 12, 7 ,,40,")
    assert s.new_accent_user_id_set == frozenset({7, 12, 40})
    assert s.new_accent_problems == ()


@pytest.mark.parametrize("raw", ["1,abc", "0", "-3", "1.5", "٣"])
def test_allowlist_garbage_closes_2_0_without_failing_start(raw: str) -> None:
    """Мусор не роняет старт (лежащий вход дороже), но и не открывает никого: allowlist пуст."""
    s = Settings(new_accent_user_ids=raw)
    assert s.new_accent_user_id_set == frozenset()
    assert any("NEW_ACCENT_USER_IDS" in p for p in s.new_accent_problems)


def test_defaults_keep_today_untouched() -> None:
    """Дефолты = сегодняшний прод: 2.0 закрыт, Даром жив, стены нет."""
    s = Settings()
    assert s.new_accent_enabled is False
    assert s.new_accent_user_id_set == frozenset()
    assert s.new_accent_demo_enabled is False
    assert s.darom_enabled is True
    assert s.app_update_min_supported == ""


# ── кому открыт 2.0 ──────────────────────────────────────────────────────────────────────────


def test_new_accent_open_rules() -> None:
    closed = Settings(new_accent_user_ids="5", demo_login_phone=DEMO)
    assert new_accent_open(closed, user_id=5, phone="+79991112233")
    assert not new_accent_open(closed, user_id=6, phone="+79991112233")
    # демо-логин — только при отдельном флаге (на время ревью сборки 2.0)
    assert not new_accent_open(closed, user_id=6, phone=DEMO)
    demo = Settings(new_accent_demo_enabled=True, demo_login_phone=DEMO)
    assert new_accent_open(demo, user_id=6, phone=DEMO)
    # флаг демо без номера демо-логина никого не открывает
    assert not new_accent_open(Settings(new_accent_demo_enabled=True), user_id=6, phone="")
    assert new_accent_open(Settings(new_accent_enabled=True), user_id=6, phone=None)


async def test_require_new_accent_enabled_is_404_for_strangers(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    s = get_settings()
    monkeypatch.setattr(s, "new_accent_enabled", False)
    monkeypatch.setattr(s, "_new_accent_ids", frozenset({42}))
    stranger = User(id=7, phone="+79990007777")
    with pytest.raises(AppError) as exc:
        await require_new_accent_enabled(stranger)
    assert exc.value.status_code == 404
    insider = User(id=42, phone="+79990004242")
    assert await require_new_accent_enabled(insider) is insider
    monkeypatch.setattr(s, "new_accent_enabled", True)
    assert await require_new_accent_enabled(stranger) is stranger


# ── гейт Даром ───────────────────────────────────────────────────────────────────────────────


async def _user(sm: async_sessionmaker[AsyncSession], phone: str) -> dict[str, str]:
    async with sm() as s, s.begin():
        u = User(phone=phone)
        s.add(u)
        await s.flush()
        uid = u.id
    return {"Authorization": f"Bearer {create_access_token(uid)}"}


async def test_darom_flag_off_closes_darom_routes_only(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    """День релиза: линия Даром отвечает 404 целиком, а то, что живёт в 2.0, — как раньше."""
    h = await _user(sm, "+79990003131")
    darom_routes = [
        ("GET", "/points/balance"),
        ("GET", "/items/mine"),
        ("GET", "/deals"),
        ("GET", "/swipes/missed"),
        ("GET", "/favorites"),
        ("POST", "/favorites/1"),
        ("DELETE", "/favorites/1"),
        ("GET", "/users/1/items"),
        ("POST", "/promo/redeem"),
    ]
    # Флаг включён (дефолт) — списки отвечают как раньше (ручки с id без объекта и так 404).
    for path in ("/points/balance", "/items/mine", "/deals", "/swipes/missed", "/favorites"):
        assert (await api.get(path, headers=h)).status_code == 200, path

    monkeypatch.setattr(get_settings(), "darom_enabled", False)
    for method, path in darom_routes:
        r = await api.request(method, path, headers=h, json={})
        assert r.status_code == 404, (path, r.text)
        assert r.json()["error"] == "not_found"
    # публичная форма вывоза — тоже Даром, и закрыта без авторизации
    assert (await api.post("/pickup-requests", json={})).status_code == 404

    # Не Даром: профиль, анонсы, версия приложения, общее избранное — живы.
    assert (await api.get("/users/me", headers=h)).status_code == 200
    assert (await api.get("/events/active", headers=h)).status_code == 200
    assert (await api.get("/app/version", params={"platform": "ios"})).status_code == 200
    r = await api.get("/favorites/all", headers=h)
    assert r.status_code == 200 and all(e["kind"] == "product" for e in r.json())


async def test_darom_crons_are_noop_when_flag_off(monkeypatch: pytest.MonkeyPatch) -> None:
    """Кроны Даром спят при выключенном флаге, остальные — как были; имя крона не меняется."""
    from app.workers import worker

    calls: list[str] = []

    async def job(ctx: dict[str, object]) -> str:
        calls.append("ran")
        return "done"

    wrapped = worker._darom_only(job)
    assert wrapped.__qualname__ == job.__qualname__
    assert await wrapped({}) == "done"
    monkeypatch.setattr(get_settings(), "darom_enabled", False)
    assert await wrapped({}) is None
    assert calls == ["ran"]

    names = {j.name for j in worker.WorkerSettings.cron_jobs}
    assert {"cron:run_deal_timeouts", "cron:recompute_feed_scores"} <= names


# ── ПД 2.0 вне аналитики (§3.6) ──────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "key",
    [
        "birth_day",
        "birth_month",
        "birth_year",
        "birthday",
        "height_cm",
        "size_top",
        "size_bottom",
        "size_shoe",
        "sun_sign",
        "venus_sign",
        "figure",
    ],
)
def test_fit_and_birth_keys_are_forbidden_in_analytics_props(key: str) -> None:
    from app.services import analytics

    assert analytics.prop_key_forbidden(key)


def test_demo_login_in_2_0_tries_on_only_the_stock_figure(monkeypatch: pytest.MonkeyPatch) -> None:
    """Условие 19.10 (security L-7): демо-логин сторов в 2.0 — без своего фото тела. Пока 2.0
    демо не открыт (ревью 0.1.x), правила для него прежние."""
    from app.core.config import get_settings
    from app.models.user import User
    from app.services import consent_gate

    s = get_settings()
    monkeypatch.setattr(s, "demo_login_phone", "+79990000001")
    monkeypatch.setattr(s, "new_accent_enabled", False)
    monkeypatch.setattr(s, "new_accent_demo_enabled", False)
    demo = User(id=7, phone="+79990000001", trans_border_consent=True)
    own, stock = "tryon-model/a.jpg", "models/m.jpg"
    assert consent_gate.foreign_allowed(demo, "tryon_body", body_key=own)
    monkeypatch.setattr(s, "new_accent_demo_enabled", True)
    assert not consent_gate.foreign_allowed(demo, "tryon_body", body_key=own)
    assert consent_gate.foreign_allowed(demo, "tryon_body", body_key=stock)
    assert consent_gate.foreign_allowed(demo, "stylist")  # Нить демо доступна
    other = User(id=8, phone="+79990000002", trans_border_consent=True)
    monkeypatch.setattr(s, "new_accent_enabled", True)
    assert consent_gate.foreign_allowed(other, "tryon_body", body_key=own)
    assert not consent_gate.foreign_allowed(demo, "tryon_body", body_key=own)


@pytest.mark.parametrize("path", ["/users/me/fit", "/users/me/fit/history", "/users/me/birth/x"])
def test_seed_cannot_reach_fit_and_birth_subpaths(path: str) -> None:
    from app.api.deps import _seed_path_allowed

    assert not _seed_path_allowed("PUT", path)
