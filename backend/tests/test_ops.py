"""D-74: /health/deep (композитный чек для UptimeRobot) + /admin/logs/dump (Loki-дамп)."""

from __future__ import annotations

import httpx
import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.security import create_access_token
from app.models.user import User
from app.services import ops_service


def _auth(uid: int) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_access_token(uid)}"}


async def _user(
    sm: async_sessionmaker[AsyncSession], phone: str, *, moderator: bool = False
) -> int:
    async with sm() as s, s.begin():
        u = User(phone=phone, name="Оля", is_moderator=moderator)
        s.add(u)
        await s.flush()
        return u.id


@pytest.fixture
def http_probes_ok(monkeypatch: pytest.MonkeyPatch) -> None:
    async def ok(url: str) -> bool:
        return True

    monkeypatch.setattr(ops_service, "_http_ok", ok)


@pytest.mark.asyncio
async def test_health_deep_ok(api: httpx.AsyncClient, http_probes_ok: None) -> None:
    r = await api.get("/health/deep")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["status"] == "ok"
    assert set(body["checks"]) == {"db", "valkey", "landing", "admin", "egress", "neuro", "tryon"}
    # conftest держит провайдеров выключенными → AI-пробы неприменимы и НЕ роняют монитор.
    assert body["checks"]["neuro"] == "skip" and body["checks"]["tryon"] == "skip"


@pytest.mark.asyncio
async def test_health_deep_answers_head(api: httpx.AsyncClient, http_probes_ok: None) -> None:
    """UptimeRobot (бесплатный тариф) ходит HEAD'ом. FastAPI-роут `@get` его НЕ подхватывает и
    отдаёт 405 — монитор висел в «Ongoing: 405». Регрессия сюда больше не пройдёт."""
    r = await api.head("/health/deep")
    assert r.status_code == 200, r.text
    assert (await api.head("/health")).status_code == 200


@pytest.mark.asyncio
async def test_health_deep_head_reports_degraded(
    api: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """У HEAD нет тела — статус-код обязан нести вердикт сам, иначе монитор не увидит аварию."""

    async def fail(url: str) -> bool:
        return False

    monkeypatch.setattr(ops_service, "_http_ok", fail)
    assert (await api.head("/health/deep")).status_code == 503


@pytest.mark.asyncio
async def test_health_deep_degraded_503(
    api: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def fail(url: str) -> bool:
        return False

    monkeypatch.setattr(ops_service, "_http_ok", fail)
    r = await api.get("/health/deep")
    assert r.status_code == 503
    assert r.json()["checks"]["landing"] == "fail"


# ── AI-контур (D-05/D-37): KZ-туннель + Anthropic + остаток fashn ───────────────────────────


@pytest.fixture
def ai_probes(monkeypatch: pytest.MonkeyPatch) -> dict[str, object]:
    """Подменяем три сетевые пробы + считаем вызовы (для проверки кэша)."""
    state: dict[str, object] = {"egress": "ok", "neuro": "ok", "fashn": ("ok", 420), "calls": 0}

    async def egress(s: object) -> str:
        state["calls"] = int(state["calls"]) + 1  # type: ignore[call-overload]
        return str(state["egress"])

    async def neuro(s: object) -> str:
        return str(state["neuro"])

    async def fashn(s: object) -> tuple[str, int | None]:
        return state["fashn"]  # type: ignore[return-value]

    monkeypatch.setattr(ops_service, "_egress_ok", egress)
    monkeypatch.setattr(ops_service, "_neuro_ok", neuro)
    monkeypatch.setattr(ops_service, "_fashn_credits", fashn)
    return state


@pytest.mark.asyncio
async def test_health_exposes_fashn_balance(
    api: httpx.AsyncClient, http_probes_ok: None, ai_probes: dict[str, object]
) -> None:
    r = await api.get("/health/deep")
    assert r.status_code == 200, r.text
    assert r.json()["balances"]["fashn_credits"] == 420


@pytest.mark.asyncio
async def test_low_fashn_credits_alert_503(
    api: httpx.AsyncClient, http_probes_ok: None, ai_probes: dict[str, object]
) -> None:
    """Остаток ниже порога = 503 заранее: у владельца один монитор, «скоро кончится» обязано
    будить, пока ещё есть запас хода."""
    ai_probes["fashn"] = ("low", 12)
    r = await api.get("/health/deep")
    assert r.status_code == 503
    body = r.json()
    assert body["checks"]["tryon"] == "low"
    assert body["balances"]["fashn_credits"] == 12


@pytest.mark.asyncio
async def test_anthropic_out_of_credits_503(
    api: httpx.AsyncClient, http_probes_ok: None, ai_probes: dict[str, object]
) -> None:
    ai_probes["neuro"] = "no_credits"
    r = await api.get("/health/deep")
    assert r.status_code == 503
    assert r.json()["checks"]["neuro"] == "no_credits"


@pytest.mark.asyncio
async def test_kz_tunnel_down_503(
    api: httpx.AsyncClient, http_probes_ok: None, ai_probes: dict[str, object]
) -> None:
    """Прокси лёг — приложение снаружи живое, но модерация и примерки мертвы → 503."""
    ai_probes["egress"] = "fail"
    r = await api.get("/health/deep")
    assert r.status_code == 503
    assert r.json()["checks"]["egress"] == "fail"


@pytest.mark.asyncio
async def test_ai_probes_cached_across_requests(
    api: httpx.AsyncClient, http_probes_ok: None, ai_probes: dict[str, object]
) -> None:
    """Публичная ручка не должна быть усилителем расхода токенов: AI-пробы бьют по сети один
    раз на окно кэша, сколько бы раз монитор (или кто угодно) ни дёрнул эндпоинт."""
    for _ in range(3):
        assert (await api.get("/health/deep")).status_code == 200
    assert ai_probes["calls"] == 1


@pytest.mark.asyncio
async def test_logs_dump_requires_moderator(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    uid = await _user(sm, "+79995551001")
    r = await api.get("/admin/logs/dump", headers=_auth(uid))
    assert r.status_code == 403
    r2 = await api.get("/admin/logs/dump")
    assert r2.status_code == 401


@pytest.mark.asyncio
async def test_logs_dump_bad_service_400(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    mod = await _user(sm, "+79995551002", moderator=True)
    r = await api.get("/admin/logs/dump", params={"service": "nope!;{}"}, headers=_auth(mod))
    assert r.status_code == 400


@pytest.mark.asyncio
async def test_logs_dump_streams_file(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    mod = await _user(sm, "+79995551003", moderator=True)

    async def ready(s: object) -> None:
        return None

    async def page(s: object, query: str, start_ns: int, end_ns: int) -> list[tuple[int, str, str]]:
        assert query == '{service="backend"}'
        return [
            (1_700_000_000_000_000_000, "backend", "первая строка"),
            (1_700_000_001_000_000_000, "backend", "вторая строка"),
        ]

    monkeypatch.setattr(ops_service, "loki_ready", ready)
    monkeypatch.setattr(ops_service, "_loki_page", page)
    r = await api.get("/admin/logs/dump", params={"service": "backend"}, headers=_auth(mod))
    assert r.status_code == 200, r.text
    assert "attachment; filename=" in r.headers["content-disposition"]
    body = r.text
    assert "первая строка" in body and "вторая строка" in body and "[backend]" in body


@pytest.mark.asyncio
async def test_logs_dump_loki_down_502(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    mod = await _user(sm, "+79995551004", moderator=True)
    # loki_url дефолтный (http://loki:3100) в тестах не резолвится → честный connect-fail → 502
    r = await api.get("/admin/logs/dump", headers=_auth(mod))
    assert r.status_code == 502
    assert r.json()["error"] == "loki_unavailable"


@pytest.mark.asyncio
async def test_failed_ai_probe_cached_briefly_not_five_minutes(
    api: httpx.AsyncClient, http_probes_ok: None, ai_probes: dict[str, object]
) -> None:
    """Упавшая проба живёт в кэше ~30с, а не 300с. Иначе монитор красный ровно пять минут даже
    после того, как KZ-бокс ожил, — и по этому сигналу владелец диагностировал «падает на 5
    минут», хотя длительность была артефактом кэша."""
    from redis.asyncio import Redis

    from app.core.config import get_settings
    from app.services.ops_service import _AI_CACHE_KEY

    r = Redis.from_url(get_settings().redis_url, decode_responses=True)
    try:
        ai_probes["egress"] = "fail"
        assert (await api.get("/health/deep")).status_code == 503
        fail_ttl = await r.ttl(_AI_CACHE_KEY)
        assert 0 < fail_ttl <= 30, fail_ttl

        await r.delete(_AI_CACHE_KEY)
        ai_probes["egress"] = "ok"
        assert (await api.get("/health/deep")).status_code == 200
        ok_ttl = await r.ttl(_AI_CACHE_KEY)
        assert ok_ttl > 30, ok_ttl  # здоровый результат по-прежнему держится долго
    finally:
        await r.aclose()
