"""D-74: /health/deep (композитный чек для UptimeRobot) + /admin/logs/dump (Loki-дамп)."""

from __future__ import annotations

import time

import httpx
import pytest
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import get_settings
from app.core.redis import WORKER_BEAT_KEY, WORKER_BEAT_TTL_SEC
from app.core.security import create_access_token
from app.models.user import User
from app.services import ops_service

# Настоящая проба бота: захватываем ссылку ДО автопатча (tg_probe_off), иначе юнит-тесты
# проверяли бы заглушку вместо логики.
_REAL_TG_PROBE = ops_service._tg_bot_ok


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


@pytest.fixture(autouse=True)
def tg_probe_off(monkeypatch: pytest.MonkeyPatch) -> None:
    """В .env лежит рабочий токен бота, и проба ушла бы в реальный Telegram — тесты стали бы
    зависеть от состояния прода (ловили на этом: прод отдавал no_callbacks → все зелёные
    сценарии краснели). Гасим по умолчанию; кому нужна логика — берёт _REAL_TG_PROBE."""

    async def skip(s: object) -> str:
        return "skip"

    monkeypatch.setattr(ops_service, "_tg_bot_ok", skip)


@pytest.fixture
async def mod_headers(sm: async_sessionmaker[AsyncSession]) -> dict[str, str]:
    """Security review 2026-08-19 (M-12): `checks`/`balances` в `/health/deep` теперь отдаются
    только модератору — анонимный вызов (UptimeRobot) видит один `status`. Тесты, проверяющие
    ТЕЛО ответа, должны представиться модератором; тесты, проверяющие только код (200/503),
    этот фикстур не трогают — публичный контракт для монитора не изменился."""
    uid = await _user(sm, "+79990000001", moderator=True)
    return _auth(uid)


@pytest.fixture
def http_probes_ok(monkeypatch: pytest.MonkeyPatch) -> None:
    async def ok(url: str) -> bool:
        return True

    monkeypatch.setattr(ops_service, "_http_ok", ok)


@pytest.mark.asyncio
async def test_health_deep_ok(
    api: httpx.AsyncClient, http_probes_ok: None, mod_headers: dict[str, str]
) -> None:
    r = await api.get("/health/deep", headers=mod_headers)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["status"] == "ok"
    assert set(body["checks"]) == {
        "db",
        "valkey",
        "landing",
        "admin",
        "egress",
        "neuro",
        "tryon",
        "tg_bot",
        "payments",
        "worker",
        # D-129: достижимость FCM/APNs с прод-хоста НЕ измерена ни разу, поэтому пробы приехали
        # вместе с транспортом. Мягкие (как tg_bot) и ходят тем же клиентом, что боевой трафик.
        "push_fcm",
        "push_apns",
    }
    # Вне прода молчащий воркер — норма (локально его обычно нет), иначе красный чек приучал бы
    # игнорировать ровно тот сигнал, ради которого он и заведён.
    assert body["checks"]["worker"] == "skip"
    # conftest держит провайдеров выключенными → AI-пробы неприменимы и НЕ роняют монитор.
    assert body["checks"]["neuro"] == "skip" and body["checks"]["tryon"] == "skip"
    # Касса выключена по умолчанию → чек зависших платежей неприменим (аудит 2.2).
    assert body["checks"]["payments"] == "skip"
    # push_provider=noop → доставки нет, мерить нечего (и сеть в тестах запрещена).
    assert body["checks"]["push_fcm"] == "skip" and body["checks"]["push_apns"] == "skip"


@pytest.mark.asyncio
async def test_health_deep_hides_internals_from_anonymous(
    api: httpx.AsyncClient, http_probes_ok: None, ai_probes: dict[str, object]
) -> None:
    """Security review 2026-08-19 (M-12). Аноним получает ВЕРДИКТ и больше ничего.

    `balances.fashn_credits` — это остаток платного баланса у провайдера примерки, то самое
    число, по которому калибруют cost-DoS (H-2); `checks.payments` показывает, когда сверка
    платежей не идёт. Публиковать это в открытую значит подсказывать, и сколько бюджета жечь,
    и когда именно бить. Монитору хватает статус-кода — контракт для UptimeRobot не изменился.
    """
    r = await api.get("/health/deep")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["status"] == "ok"
    assert "checks" not in body
    assert "balances" not in body


@pytest.mark.asyncio
async def test_health_deep_rate_limited_per_ip(
    api: httpx.AsyncClient, http_probes_ok: None, ai_probes: dict[str, object]
) -> None:
    """Security review 2026-08-19 (H-2): каждый холодный вызов бил по ПЛАТНОМУ Anthropic-вызову
    внутри AI-пробы, а окна не было вовсе — шторм запросов = шторм оплаченных вызовов."""
    codes = [(await api.get("/health/deep")).status_code for _ in range(10)]
    assert 429 in codes, f"окно не сработало: {codes}"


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
    api: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch,
    mod_headers: dict[str, str],
) -> None:
    async def fail(url: str) -> bool:
        return False

    monkeypatch.setattr(ops_service, "_http_ok", fail)
    r = await api.get("/health/deep", headers=mod_headers)
    assert r.status_code == 503
    assert r.json()["checks"]["landing"] == "fail"


# ── AI-контур (D-05/D-37): KZ-туннель + Anthropic + остаток fashn ───────────────────────────


@pytest.fixture
def ai_probes(monkeypatch: pytest.MonkeyPatch) -> dict[str, object]:
    """Подменяем три сетевые пробы + считаем вызовы (для проверки кэша)."""
    state: dict[str, object] = {
        "egress": "ok", "neuro": "ok", "fashn": ("ok", 420), "calls": 0, "neuro_calls": 0,
    }

    async def egress(s: object) -> str:
        state["calls"] = int(state["calls"]) + 1  # type: ignore[call-overload]
        return str(state["egress"])

    async def neuro(s: object) -> str:
        # Отдельный счётчик: у платной канарейки свой часовой кэш, и «сколько раз сходили в
        # сеть» у неё отличается от дешёвых проб.
        state["neuro_calls"] = int(state["neuro_calls"]) + 1  # type: ignore[call-overload]
        return str(state["neuro"])

    async def fashn(s: object) -> tuple[str, int | None]:
        return state["fashn"]  # type: ignore[return-value]

    monkeypatch.setattr(ops_service, "_egress_ok", egress)
    monkeypatch.setattr(ops_service, "_neuro_ok", neuro)
    monkeypatch.setattr(ops_service, "_fashn_credits", fashn)
    return state


@pytest.mark.asyncio
async def test_health_exposes_fashn_balance(
    api: httpx.AsyncClient, http_probes_ok: None, ai_probes: dict[str, object],
    mod_headers: dict[str, str],
) -> None:
    r = await api.get("/health/deep", headers=mod_headers)
    assert r.status_code == 200, r.text
    assert r.json()["balances"]["fashn_credits"] == 420


@pytest.mark.asyncio
async def test_low_fashn_credits_alert_503(
    api: httpx.AsyncClient, http_probes_ok: None, ai_probes: dict[str, object],
    mod_headers: dict[str, str],
) -> None:
    """Остаток ниже порога = 503 заранее: у владельца один монитор, «скоро кончится» обязано
    будить, пока ещё есть запас хода."""
    ai_probes["fashn"] = ("low", 12)
    r = await api.get("/health/deep", headers=mod_headers)
    assert r.status_code == 503
    body = r.json()
    assert body["checks"]["tryon"] == "low"
    assert body["balances"]["fashn_credits"] == 12


@pytest.mark.asyncio
async def test_anthropic_out_of_credits_503(
    api: httpx.AsyncClient, http_probes_ok: None, ai_probes: dict[str, object],
    mod_headers: dict[str, str],
) -> None:
    ai_probes["neuro"] = "no_credits"
    r = await api.get("/health/deep", headers=mod_headers)
    assert r.status_code == 503
    assert r.json()["checks"]["neuro"] == "no_credits"


@pytest.mark.asyncio
async def test_kz_tunnel_down_503(
    api: httpx.AsyncClient, http_probes_ok: None, ai_probes: dict[str, object],
    mod_headers: dict[str, str],
) -> None:
    """Прокси лёг — приложение снаружи живое, но модерация и примерки мертвы → 503."""
    ai_probes["egress"] = "fail"
    r = await api.get("/health/deep", headers=mod_headers)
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


# ── Telegram-бот: не оглох ли вебхук ────────────────────────────────────────────────────────
# В альфе бот — единственный канал уведомлений (D-10: пуши отложены), а ломается он ТИХО:
# setWebhook живёт вне кода, и после смены домена/секрета апдейты просто перестают приходить.


class _FakeResp:
    def __init__(self, status: int, payload: dict[str, object] | None = None) -> None:
        self.status_code = status
        self._payload = payload or {}

    def json(self) -> dict[str, object]:
        return self._payload


def _fake_tg(monkeypatch: pytest.MonkeyPatch, resp: _FakeResp) -> None:
    class _Client:
        def __init__(self, *a: object, **kw: object) -> None: ...
        async def __aenter__(self) -> _Client:
            return self

        async def __aexit__(self, *a: object) -> bool:
            return False

        async def get(self, url: str, **kw: object) -> _FakeResp:
            return resp

    monkeypatch.setattr(ops_service.httpx, "AsyncClient", _Client)


@pytest.fixture
def tg_on(monkeypatch: pytest.MonkeyPatch) -> str:
    """Включаем бота в настройках и возвращаем секрет пути вебхука."""
    s = get_settings()
    for field, value in (
        ("tg_bot_token", "123:ABC"),
        ("tg_bot_username", "swapbot"),
        ("tg_webhook_path_secret", "PATHSECRET"),
        ("tg_webhook_header_secret", "HDRSECRET"),
    ):
        monkeypatch.setattr(s, field, value)
    return "PATHSECRET"


@pytest.mark.asyncio
async def test_tg_probe_skipped_when_bot_disabled(monkeypatch: pytest.MonkeyPatch) -> None:
    """Пустой токен = бота нет (kill-switch) → чек не будит монитор. Гасим явно: в локальном
    .env лежит рабочий токен, и без этого проба ушла бы в реальный Telegram."""
    monkeypatch.setattr(get_settings(), "tg_bot_token", "")
    assert await _REAL_TG_PROBE(get_settings()) == "skip"


@pytest.mark.asyncio
async def test_tg_probe_message_only_webhook_is_red(
    monkeypatch: pytest.MonkeyPatch, tg_on: str
) -> None:
    """Инцидент 30.07: setWebhook был с allowed_updates=["message"] — команды бота работали,
    а кнопки пакетов молчали (callback_query не доставлялся). Касса бота была мертва."""
    _fake_tg(
        monkeypatch,
        _FakeResp(
            200,
            {
                "result": {
                    "url": f"https://api.swapswap.ru/tg/webhook/{tg_on}",
                    "allowed_updates": ["message"],
                }
            },
        ),
    )
    assert await _REAL_TG_PROBE(get_settings()) == "no_callbacks"


@pytest.mark.asyncio
async def test_tg_probe_default_allowed_updates_is_ok(
    monkeypatch: pytest.MonkeyPatch, tg_on: str
) -> None:
    """Поля нет → дефолтный набор Telegram, callback_query в нём есть. Не паникуем."""
    _fake_tg(
        monkeypatch,
        _FakeResp(200, {"result": {"url": f"https://api.swapswap.ru/tg/webhook/{tg_on}"}}),
    )
    assert await _REAL_TG_PROBE(get_settings()) == "ok"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("payload", "expected"),
    [
        ({"result": {"url": ""}}, "not_set"),
        ({"result": {"url": "https://api.swapswap.ru/tg/webhook/STALE"}}, "mismatch"),
        ({"result": {"url": "https://api.swapswap.ru/tg/webhook/PATHSECRET"}}, "ok"),
        (
            {"result": {"url": ".../PATHSECRET", "pending_update_count": 99}},
            "backlog",
        ),
    ],
)
async def test_tg_probe_states(
    monkeypatch: pytest.MonkeyPatch, tg_on: str, payload: dict[str, object], expected: str
) -> None:
    _fake_tg(monkeypatch, _FakeResp(200, payload))
    assert await _REAL_TG_PROBE(get_settings()) == expected


@pytest.mark.asyncio
async def test_tg_probe_fresh_delivery_error(monkeypatch: pytest.MonkeyPatch, tg_on: str) -> None:
    """Telegram стучится, но получает ошибку — бот жив «на бумаге» и мёртв на деле."""
    _fake_tg(
        monkeypatch,
        _FakeResp(
            200,
            {
                "result": {
                    "url": f"https://api.swapswap.ru/tg/webhook/{tg_on}",
                    "last_error_date": int(time.time()) - 30,
                    "last_error_message": "Wrong response from the webhook: 500",
                }
            },
        ),
    )
    assert await _REAL_TG_PROBE(get_settings()) == "errors"


@pytest.mark.asyncio
async def test_tg_probe_stale_error_is_ok(monkeypatch: pytest.MonkeyPatch, tg_on: str) -> None:
    """Ошибка недельной давности — след прошлого инцидента, монитор будить не за что."""
    _fake_tg(
        monkeypatch,
        _FakeResp(
            200,
            {
                "result": {
                    "url": f"https://api.swapswap.ru/tg/webhook/{tg_on}",
                    "last_error_date": int(time.time()) - 7 * 86400,
                    "last_error_message": "old",
                }
            },
        ),
    )
    assert await _REAL_TG_PROBE(get_settings()) == "ok"


@pytest.mark.asyncio
async def test_tg_probe_revoked_token(monkeypatch: pytest.MonkeyPatch, tg_on: str) -> None:
    _fake_tg(monkeypatch, _FakeResp(401))
    assert await _REAL_TG_PROBE(get_settings()) == "auth"


@pytest.mark.asyncio
async def test_deaf_bot_turns_monitor_red(
    api: httpx.AsyncClient, http_probes_ok: None, monkeypatch: pytest.MonkeyPatch,
    mod_headers: dict[str, str],
) -> None:
    """Вебхук не зарегистрирован → 503, а не тихое «всё хорошо»."""

    async def not_set(s: object) -> str:
        return "not_set"

    monkeypatch.setattr(ops_service, "_tg_bot_ok", not_set)
    r = await api.get("/health/deep", headers=mod_headers)
    assert r.status_code == 503
    assert r.json()["checks"]["tg_bot"] == "not_set"


# ── Грейс на мигание чужих хостов ───────────────────────────────────────────────────────────
# За неделю 02–09.08 `/health/deep` отдал 59 пятьсот-третьих, и ни один не значил, что SWAP
# лежит: 29 таймаутов до api.telegram.org и один до fashn. Монитор, который врёт четыре раза
# в сутки, перестают читать — и вместе с ложными тревогами теряется настоящая.


def _flap_client() -> Redis:
    """Свой клиент: у фикстуры `api` он спрятан внутри, а тесту нужно потрогать метку обрыва."""
    return Redis.from_url(get_settings().redis_url, decode_responses=True)


@pytest.fixture
def tg_unreachable(monkeypatch: pytest.MonkeyPatch) -> None:
    async def unreachable(s: object) -> str:
        return "unreachable"

    monkeypatch.setattr(ops_service, "_tg_bot_ok", unreachable)


@pytest.mark.asyncio
async def test_tg_blip_does_not_page(
    api: httpx.AsyncClient,
    http_probes_ok: None,
    ai_probes: dict[str, object],
    tg_unreachable: None,
    mod_headers: dict[str, str],
) -> None:
    """Свежий обрыв до Telegram — код 200, но в теле честное `unreachable`: деградацию видно,
    монитор не будим."""
    r = await api.get("/health/deep", headers=mod_headers)
    assert r.status_code == 200, r.text
    assert r.json()["checks"]["tg_bot"] == "unreachable"


@pytest.mark.asyncio
async def test_tg_held_unreachable_pages(
    api: httpx.AsyncClient,
    http_probes_ok: None,
    ai_probes: dict[str, object],
    tg_unreachable: None,
) -> None:
    """Держится дольше грейса — это уже авария, а не сетевое мигание."""
    r = _flap_client()
    try:
        await r.set(
            ops_service._FLAP_KEY.format(check="tg_bot"),
            int(time.time()) - ops_service._FLAP_GRACE_SEC - 1,
        )
        assert (await api.get("/health/deep")).status_code == 503
    finally:
        await r.aclose()


@pytest.mark.asyncio
async def test_tg_recovery_resets_grace(
    api: httpx.AsyncClient,
    http_probes_ok: None,
    ai_probes: dict[str, object],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Успешная проба стирает отсчёт, и следующий обрыв начинает грейс заново.

    Без этого давняя метка однажды покраснела бы монитор на ровном месте: сеть моргнула утром,
    моргнула вечером — и вечерний обрыв считался бы «держится двенадцать часов»."""
    state = {"tg": "unreachable"}

    async def probe(s: object) -> str:
        return state["tg"]

    monkeypatch.setattr(ops_service, "_tg_bot_ok", probe)
    r = _flap_client()
    key = ops_service._FLAP_KEY.format(check="tg_bot")
    try:
        assert (await api.get("/health/deep")).status_code == 200
        # Состарим метку: без восстановления следующий же запрос дал бы 503.
        await r.set(key, int(time.time()) - ops_service._FLAP_GRACE_SEC - 1)

        state["tg"] = "ok"
        await r.delete(ops_service._CACHE_KEY)  # чеки кэшируются 20с — иначе прочтём старое
        assert (await api.get("/health/deep")).status_code == 200
        assert await r.get(key) is None, "восстановление обязано стереть отсчёт"

        state["tg"] = "unreachable"
        await r.delete(ops_service._CACHE_KEY)
        assert (await api.get("/health/deep")).status_code == 200
    finally:
        await r.aclose()


@pytest.mark.asyncio
async def test_revoked_token_pages_immediately(
    api: httpx.AsyncClient,
    http_probes_ok: None,
    ai_probes: dict[str, object],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Грейс — только для `unreachable`. Отозванный токен сам не починится, ждать его нечего."""

    async def auth(s: object) -> str:
        return "auth"

    monkeypatch.setattr(ops_service, "_tg_bot_ok", auth)
    assert (await api.get("/health/deep")).status_code == 503


@pytest.mark.asyncio
async def test_tryon_blip_does_not_page(
    api: httpx.AsyncClient, http_probes_ok: None, ai_probes: dict[str, object],
    mod_headers: dict[str, str],
) -> None:
    """fashn за тем же туннелем и мигает так же — один ReadTimeout за неделю уже стоил тревоги."""
    ai_probes["fashn"] = ("unreachable", None)
    r = await api.get("/health/deep", headers=mod_headers)
    assert r.status_code == 200, r.text
    assert r.json()["checks"]["tryon"] == "unreachable"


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
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    mod = await _user(sm, "+79995551002", moderator=True)
    monkeypatch.setattr(get_settings(), "admin_user_id", mod)  # R-42: дамп — супер-only
    r = await api.get("/admin/logs/dump", params={"service": "nope!;{}"}, headers=_auth(mod))
    assert r.status_code == 400


@pytest.mark.asyncio
async def test_logs_dump_streams_file(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    mod = await _user(sm, "+79995551003", moderator=True)
    monkeypatch.setattr(get_settings(), "admin_user_id", mod)  # R-42: дамп — супер-only

    async def ready(s: object) -> None:
        return None

    async def page(s: object, query: str, start_ns: int, end_ns: int) -> list[tuple[int, str, str]]:
        # Подстрока, а не строгое равенство (2026-08-18): на проде метка — ID контейнера Coolify,
        # и точное имя из докстринга («backend») не совпадало НИ С ЧЕМ — ручка молча отдавала
        # пустой файл с кодом 200.
        assert query == '{service=~".*backend.*"}'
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
    api: httpx.AsyncClient,
    sm: async_sessionmaker[AsyncSession],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Loki не отвечает → 502 ДО начала стрима (заголовки уже не отозвать).

    Недоступность изображаем явно, а не тем, что `loki_url` (`http://loki:3100`) не резолвится с
    машины разработчика. Так тест жил раньше и сломался о гард «живая сеть в тестах запрещена»
    (conftest): гард поднимает `RuntimeError`, а `loki_ready` ловит только `httpx.HTTPError` — и
    вместо 502 приезжало 500. Причём гард прав: полагаться на то, что чужое имя НЕ разрешится,
    нельзя — в чужой сети оно однажды разрешится, и тест начнёт ходить наружу по-настоящему.

    Перекрываем транспорт своим отказом: сокета всё так же нет, зато сбой ровно того типа, на
    который рассчитан обработчик.
    """
    mod = await _user(sm, "+79995551004", moderator=True)
    monkeypatch.setattr(get_settings(), "admin_user_id", mod)  # R-42: дамп — супер-only

    async def _refused(self: httpx.AsyncHTTPTransport, request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("loki недоступен", request=request)

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", _refused)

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


@pytest.mark.asyncio
async def test_paid_canary_survives_cheap_probe_refresh(
    api: httpx.AsyncClient, http_probes_ok: None, ai_probes: dict[str, object]
) -> None:
    """Дешёвые пробы перепрашиваются каждое окно, платная канарейка — нет.

    Замер с прода 2026-08-20: 116 опросов монитора за 10 часов дали 116 оплаченных вызовов
    Anthropic, потому что UptimeRobot ходит раз в ~309с, а общий кэш жил 300с и не попадал
    НИ РАЗУ. Туннель при этом обязан проверяться с прежней частотой — он падает внезапно.
    """
    from redis.asyncio import Redis

    from app.core.config import get_settings
    from app.services.ops_service import _AI_CACHE_KEY

    r = Redis.from_url(get_settings().redis_url, decode_responses=True)
    try:
        for _ in range(3):
            assert (await api.get("/health/deep")).status_code == 200
            # Истечение общего 300с-окна: следующий запрос идёт в сеть заново.
            await r.delete(_AI_CACHE_KEY)

        assert ai_probes["calls"] == 3, "туннель обязан перепрашиваться каждое окно"
        assert ai_probes["neuro_calls"] == 1, "канарейка обязана сидеть в своём часовом кэше"
    finally:
        await r.aclose()


@pytest.mark.asyncio
async def test_failed_canary_not_pinned_for_an_hour(
    api: httpx.AsyncClient, http_probes_ok: None, ai_probes: dict[str, object]
) -> None:
    """Час — только для «ok». Отказ живёт 30с, иначе один сетевой чих сделал бы монитор
    красным на час после того, как контур давно поднялся."""
    from redis.asyncio import Redis

    from app.core.config import get_settings
    from app.services.ops_service import _AI_CACHE_KEY, _NEURO_CACHE_KEY

    r = Redis.from_url(get_settings().redis_url, decode_responses=True)
    try:
        ai_probes["neuro"] = "no_credits"
        assert (await api.get("/health/deep")).status_code == 503
        fail_ttl = await r.ttl(_NEURO_CACHE_KEY)
        assert 0 < fail_ttl <= 30, fail_ttl

        # Оба кэша: общий после отказа живёт 30с и иначе перехватит запрос до проб.
        await r.delete(_NEURO_CACHE_KEY, _AI_CACHE_KEY)
        ai_probes["neuro"] = "ok"
        assert (await api.get("/health/deep")).status_code in (200, 503)
        ok_ttl = await r.ttl(_NEURO_CACHE_KEY)
        assert ok_ttl > 300, ok_ttl  # здоровая канарейка — на час, а не на общие 300с
    finally:
        await r.aclose()


@pytest.mark.asyncio
async def test_health_deep_flags_stuck_payments(
    api: httpx.AsyncClient, http_probes_ok: None, monkeypatch: pytest.MonkeyPatch,
    mod_headers: dict[str, str],
) -> None:
    """Зависший платёж = деньги списаны, примерки нет. Монитор обязан позвать владельца до
    того, как истечёт обещанный офертой час (аудит 2.2)."""
    s = get_settings()
    monkeypatch.setattr(s, "billing_enabled", True)
    monkeypatch.setattr(s, "yookassa_shop_id", "shop-test")

    async def stuck(_sm: object, older_than_min: int = 30) -> int:
        return 3

    monkeypatch.setattr(ops_service.billing_service, "stale_pending_count", stuck)
    r = await api.get("/health/deep", headers=mod_headers)
    assert r.status_code == 503
    assert r.json()["checks"]["payments"] == "stuck:3"


# ── Касса в API против кассы в воркере ──────────────────────────────────────────────────────
# 02–09.08 конфиги разъехались во всех десяти рестартах недели: API поднимался с `billing=on`,
# воркер — с `billing=off`. Деньги принимались, а сверка зависших платежей не работала. Увидеть
# это можно было только вручную сличив две строки старта в логах — теперь видит монитор.


@pytest.fixture
def billing_on(monkeypatch: pytest.MonkeyPatch) -> None:
    s = get_settings()
    monkeypatch.setattr(s, "billing_enabled", True)
    monkeypatch.setattr(s, "yookassa_shop_id", "shop-test")


@pytest.mark.asyncio
async def test_worker_billing_off_turns_monitor_red(
    api: httpx.AsyncClient, http_probes_ok: None, ai_probes: dict[str, object], billing_on: None,
    mod_headers: dict[str, str],
) -> None:
    """Приём денег включён, страховка выключена — это 503, даже пока ничего не зависло."""
    r = _flap_client()
    try:
        await r.set(WORKER_BEAT_KEY, "off")
        resp = await api.get("/health/deep", headers=mod_headers)
        assert resp.status_code == 503
        assert resp.json()["checks"]["payments"] == "no_reconcile"
        assert resp.json()["checks"]["worker"] == "ok"  # пульс есть, дело в конфиге
    finally:
        await r.aclose()


@pytest.mark.asyncio
async def test_worker_billing_on_is_green(
    api: httpx.AsyncClient, http_probes_ok: None, ai_probes: dict[str, object], billing_on: None,
    mod_headers: dict[str, str],
) -> None:
    """Конфиги сошлись, зависших нет — монитор молчит."""
    r = _flap_client()
    try:
        await r.set(WORKER_BEAT_KEY, "on")
        resp = await api.get("/health/deep", headers=mod_headers)
        assert resp.status_code == 200, resp.text
        assert resp.json()["checks"]["payments"] == "ok"
    finally:
        await r.aclose()


# ── Пульс воркера ───────────────────────────────────────────────────────────────────────────
# 09.08 воркер два часа крутился в краш-петле (прод-гард требовал переменную, которой ему не
# выдали) — 121 перезапуск, стоят модерация, ранжирование ленты и таймауты сделок. Монитор был
# зелёным: у фонового слоя не было ни одного чека, а снаружи API отвечает.


@pytest.mark.asyncio
async def test_dead_worker_turns_monitor_red_in_prod(
    api: httpx.AsyncClient,
    http_probes_ok: None,
    ai_probes: dict[str, object],
    monkeypatch: pytest.MonkeyPatch,
    mod_headers: dict[str, str],
) -> None:
    """Молчащий воркер в проде — авария сама по себе, независимо от кассы (она тут выключена)."""
    monkeypatch.setattr(get_settings(), "environment", "production")
    resp = await api.get("/health/deep", headers=mod_headers)
    assert resp.status_code == 503
    body = resp.json()
    assert body["checks"]["worker"] == "fail"
    assert body["checks"]["payments"] == "skip"  # касса off → сверке нечего сверять


@pytest.mark.asyncio
async def test_live_worker_is_green_in_prod(
    api: httpx.AsyncClient,
    http_probes_ok: None,
    ai_probes: dict[str, object],
    monkeypatch: pytest.MonkeyPatch,
    mod_headers: dict[str, str],
) -> None:
    monkeypatch.setattr(get_settings(), "environment", "production")
    r = _flap_client()
    try:
        await r.set(WORKER_BEAT_KEY, "off")  # значение неважно, важен сам факт пульса
        resp = await api.get("/health/deep", headers=mod_headers)
        assert resp.status_code == 200, resp.text
        assert resp.json()["checks"]["worker"] == "ok"
    finally:
        await r.aclose()


@pytest.mark.asyncio
async def test_heartbeat_cron_writes_beat() -> None:
    """Пульс ставится БЕЗУСЛОВНО: у крона нет ранних выходов, иначе он однажды соврёт молча."""
    from app.workers.heartbeat import worker_heartbeat

    assert await worker_heartbeat({}) == "off"  # касса в тестах выключена
    r = _flap_client()
    try:
        assert await r.get(WORKER_BEAT_KEY) == "off"
        assert 0 < await r.ttl(WORKER_BEAT_KEY) <= WORKER_BEAT_TTL_SEC
    finally:
        await r.aclose()


async def test_logs_services_lists_real_labels(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Без этой ручки дамп по сервису был неюзабелен: имена в докстринге на проде не существуют,
    а спросить, какие есть, было негде."""
    mod = await _user(sm, "+79995551009", moderator=True)
    monkeypatch.setattr(get_settings(), "admin_user_id", mod)  # R-42: список меток — супер-only

    async def ready(s: object) -> None:
        return None

    async def labels(s: object, frm: object, to: object) -> list[str]:
        return ["dfk3s7x1t86ed3xdc0x4p8fi", "postgres"]

    monkeypatch.setattr(ops_service, "loki_ready", ready)
    monkeypatch.setattr(ops_service, "list_log_services", labels)
    r = await api.get("/admin/logs/services", headers=_auth(mod))
    assert r.status_code == 200, r.text
    assert r.json() == ["dfk3s7x1t86ed3xdc0x4p8fi", "postgres"]

    plain = await _user(sm, "+79995551010")
    assert (await api.get("/admin/logs/services", headers=_auth(plain))).status_code == 403
