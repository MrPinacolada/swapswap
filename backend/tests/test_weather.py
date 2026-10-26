"""Источник погоды (§3.3-owner): кэш по городу, поведение при отказе провайдера, разбор ответа.

Главное, что здесь заперто, — не «умеем ходить в API», а два свойства, без которых фича вредна:
погода НИКОГДА не роняет гардероб, и внешних вызовов ровно столько, сколько мы обещали по тарифу.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime

import pytest
from redis.asyncio import Redis

from app.core.config import get_settings
from app.services import weather
from app.services.weather import (
    OpenWeatherProvider,
    StubWeatherProvider,
    WeatherSnapshot,
    make_weather_provider,
)

CITY = "Казань"


class _Counting:
    """Провайдер-счётчик: сколько раз до него реально дошли."""

    def __init__(self, snap: WeatherSnapshot | None = None, fail: bool = False) -> None:
        self.calls = 0
        self.fail = fail
        self.snap = snap or WeatherSnapshot(
            temp_c=21.0, feels_like_c=20.0, wind_ms=2.0, condition="clear"
        )

    async def fetch(self, *, lat: float, lon: float) -> WeatherSnapshot:
        self.calls += 1
        if self.fail:
            raise RuntimeError("провайдер лёг")
        return self.snap


@pytest.fixture
async def redis() -> Redis:
    r = Redis.from_url(get_settings().redis_url, decode_responses=True)
    for pattern in ("weather:*", "stale:weather:*"):
        async for k in r.scan_iter(match=pattern):
            await r.delete(k)
    return r


async def test_second_call_within_ttl_does_not_touch_provider(redis: Redis) -> None:
    """Ради этого всё и затевалось: погода нужна и на «что надеть», и когда человек просто
    собирает образ, — обращений много, а внешних вызовов должно остаться 24 в сутки на город."""
    s = get_settings()
    p = _Counting()
    first = await weather.get(redis, p, s, CITY)
    second = await weather.get(redis, p, s, CITY)
    assert first == second
    assert p.calls == 1


async def test_provider_failure_never_breaks_the_wardrobe(redis: Redis) -> None:
    """Погода — украшение, а не условие работы: при отказе отдаём None, а не исключение."""
    s = get_settings()
    assert await weather.get(redis, _Counting(fail=True), s, CITY) is None


async def test_stale_answer_beats_no_answer(redis: Redis) -> None:
    """Провайдер лёг после успешного прогрева — отдаём протухшее. Погода часовой давности
    полезнее её отсутствия: ошибиться на градус безопаснее, чем показать шубу в июле."""
    s = get_settings()
    warm = _Counting()
    await weather.get(redis, warm, s, CITY)
    await redis.delete(f"weather:city:{CITY}")  # свежий кэш истёк, протухший остался

    got = await weather.get(redis, _Counting(fail=True), s, CITY)
    assert got is not None
    assert got.temp_c == 21.0


async def test_unknown_city_costs_nothing(redis: Redis) -> None:
    """Город не из списка запуска и пустой город не должны стоить внешнего вызова."""
    s = get_settings()
    p = _Counting()
    assert await weather.get(redis, p, s, "Урюпинск") is None
    assert await weather.get(redis, p, s, None) is None
    assert p.calls == 0


async def test_city_outside_launch_list_is_logged_once(
    redis: Redis, caplog: pytest.LogCaptureFixture
) -> None:
    """Разбор прод-логов 2026-08-29: выход «не наш город» был НЕМЫМ, и человек из города вне
    списка вечно получал подбор без погоды неотличимо от нормы. Теперь про город говорят —
    но ровно один раз за жизнь процесса: клиент гардероба дёргает /daily по пять раз в минуту."""
    weather._warned_cities.discard("Урюпинск")
    s = get_settings()
    p = _Counting()
    with caplog.at_level("WARNING", logger="swap.weather"):
        assert await weather.get(redis, p, s, "Урюпинск") is None
        assert await weather.get(redis, p, s, "Урюпинск") is None
    said = [r for r in caplog.records if "Урюпинск" in r.getMessage()]
    assert len(said) == 1, "второй вызов обязан молчать — иначе лог утонет в повторах"
    assert p.calls == 0  # наблюдаемость не стоит внешних вызовов


def test_provider_name_ignores_case() -> None:
    """Прод, перепроверка 26.10: `OpenWeather` в env — живой провайдер, а не молчаливый стаб."""
    s = get_settings().model_copy(
        update={"weather_provider": " OpenWeather ", "weather_api_key": "k"}
    )
    assert isinstance(make_weather_provider(s), OpenWeatherProvider)


async def test_stub_never_poisons_the_shared_cache(redis: Redis) -> None:
    """Гейт 26.10, прод M-3: воркер без ключа писал «+14» в общий кэш, и живой провайдер бэка
    час отдавал его за настоящую погоду. Стаб читает живое из кэша, но сам туда не пишет."""
    s = get_settings()
    stub = StubWeatherProvider(14.0)
    got = await weather.get(redis, stub, s, CITY)
    assert got is not None and got.feels_like_c == 14.0
    assert await redis.get(f"weather:city:{CITY}") is None
    assert await redis.get(f"stale:weather:city:{CITY}") is None

    live = _Counting()
    await weather.get(redis, live, s, CITY)  # живой прогрел кэш
    assert (await weather.get(redis, stub, s, CITY)) == live.snap


async def test_broken_cache_entry_is_a_miss_not_a_crash(redis: Redis) -> None:
    """Формат снимка поменяется между выкатами — старая запись не должна ронять запрос."""
    s = get_settings()
    await redis.set(f"weather:city:{CITY}", json.dumps({"нечто": "чужое"}), ex=60)
    p = _Counting()
    got = await weather.get(redis, p, s, CITY)
    assert got is not None and p.calls == 1


def test_openweather_needs_a_key_to_go_live(monkeypatch: pytest.MonkeyPatch) -> None:
    """Пустой ключ не роняет старт — молча работаем на стабе (принцип остальных провайдеров)."""
    s = get_settings()
    monkeypatch.setattr(s, "weather_provider", "openweather")
    monkeypatch.setattr(s, "weather_api_key", "")
    assert isinstance(make_weather_provider(s), StubWeatherProvider)

    monkeypatch.setattr(s, "weather_api_key", "k")
    assert isinstance(make_weather_provider(s), OpenWeatherProvider)


def test_weather_goes_direct_even_when_the_egress_proxy_is_configured(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Прокси задан ради Anthropic и fashn — погоду он забирать не должен.

    Авария 27.08: провайдер брал `egress_proxy_url` безусловно, а на проде он задан всегда. Погода
    уехала маршрутом, который ей не нужен (из РФ OpenWeather открывается напрямую), и легла на нём
    с `ProxyError` — температура пропала у всех, погодный отсев замолчал. Запасной путь, включённый
    по умолчанию, перестаёт быть запасным.
    """
    s = get_settings()
    monkeypatch.setattr(s, "weather_provider", "openweather")
    monkeypatch.setattr(s, "weather_api_key", "k")
    monkeypatch.setattr(s, "egress_proxy_url", "http://kz-node:3128")

    direct = make_weather_provider(s)
    assert isinstance(direct, OpenWeatherProvider)
    assert direct._proxy is None  # noqa: SLF001 — маршрут наружу не видно иначе

    # Рельс никуда не делся: закроют доступ — включается флагом.
    monkeypatch.setattr(s, "weather_via_proxy", True)
    via = make_weather_provider(s)
    assert isinstance(via, OpenWeatherProvider)
    assert via._proxy == "http://kz-node:3128"  # noqa: SLF001


# --- One Call 3.0: один вызов, окно на 8 часов -------------------------------------------------


class _Resp:
    def __init__(self, payload: dict[str, object]) -> None:
        self._payload = payload

    def raise_for_status(self) -> None:
        return None

    def json(self) -> dict[str, object]:
        return self._payload


def _fake_onecall(
    monkeypatch: pytest.MonkeyPatch, payload: dict[str, object], seen: list[str]
) -> None:
    """Подменяет httpx на клиент, который отдаёт `payload` и записывает, куда ходили."""

    class _Client:
        def __init__(self, *a: object, **kw: object) -> None:
            pass

        async def __aenter__(self) -> _Client:
            return self

        async def __aexit__(self, *a: object) -> None:
            return None

        async def get(self, url: str, **kw: object) -> _Resp:
            seen.append(url)
            return _Resp(payload)

    monkeypatch.setattr(weather.httpx, "AsyncClient", _Client)


def _hour(ts: int, *, temp: float, feels: float, **extra: object) -> dict[str, object]:
    return {"dt": ts, "temp": temp, "feels_like": feels, **extra}


NOW = int(datetime.now(UTC).timestamp())


async def test_onecall_is_a_single_request(monkeypatch: pytest.MonkeyPatch) -> None:
    """Тариф One Call 3.0 считается ПО СУТКАМ: бесплатны первые 1000 вызовов в день. При часовом
    кэше 30 городов дают 720 — влезаем. Два вызова на город (как было со старой парой
    `/2.5/weather` + `/2.5/forecast`) дали бы 1440, то есть 440 платных вызовов КАЖДЫЙ день на
    ровном месте. Поэтому «один вызов» здесь — не стилистика, а строка расхода.
    """
    seen: list[str] = []
    _fake_onecall(
        monkeypatch,
        {
            "current": {"dt": NOW, "temp": 7.4, "feels_like": 3.1, "weather": [{"main": "Clear"}]},
            "hourly": [_hour(NOW + 3600, temp=8.0, feels=4.0)],
        },
        seen,
    )
    await OpenWeatherProvider("key", 6, None).fetch(lat=55.79, lon=49.11)
    assert len(seen) == 1
    assert seen[0].endswith("/data/3.0/onecall")


async def test_window_reads_the_next_eight_hours_and_stops(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Главное свойство окна: горизонт ровно тот, под который калибруются пороги.

    Раньше диапазон брался за календарные сутки, и вечерний запрос тащил в подбор ночной минимум,
    до которого человек уже дома. Владелец сузил окно до восьми часов (2026-08-24) — значит точка
    на +12 ч не имеет права попасть в минимум, даже если она самая холодная в ответе.

    Заодно проверяем, что взята ОЩУЩАЕМАЯ температура, а разброс — по воздуху (ресёрч §4.2:
    премия за слои считается на градусах термометра, а не на ощущении).
    """
    seen: list[str] = []
    _fake_onecall(
        monkeypatch,
        {
            "current": {
                "dt": NOW,
                "temp": 5.0,
                "feels_like": 1.0,
                "humidity": 81,
                "wind_speed": 6.2,
                "weather": [{"main": "Rain"}],
                "rain": {"1h": 0.7},
            },
            "hourly": [
                _hour(NOW + 3600, temp=9.0, feels=6.0),
                _hour(NOW + 8 * 3600, temp=14.0, feels=11.0),  # на самой границе — участвует
                _hour(NOW + 12 * 3600, temp=-4.0, feels=-9.0),  # за горизонтом — не участвует
            ],
        },
        seen,
    )
    snap = await OpenWeatherProvider("key", 6, None).fetch(lat=55.79, lon=49.11)

    assert snap.feels_like_c == 1.0  # ощущаемая, а не показания термометра
    assert snap.wind_ms == 6.2
    assert snap.condition == "rain"
    assert snap.humidity == 81
    assert snap.precip_mm_h == 0.7

    assert snap.window_min_feels_c == 1.0
    assert snap.window_max_feels_c == 11.0  # не 6.0: граничный час входит в окно
    assert snap.window_swing_c == 9.0  # 14.0 − 5.0, ночные −4 за горизонтом
    assert snap.window_hours == 2


async def test_window_sees_rain_that_has_not_started_yet(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Ради этого окно и заводилось. Сейчас сухо, через три часа льёт — это зонт и куртка, а не
    солнце. Переспросить человек не придёт: кэш часовой, а приложение он закроет через минуту.
    Поэтому поправки на дождь и ветер считаются по ХУДШЕМУ за окно, а не по текущему моменту.
    """
    seen: list[str] = []
    _fake_onecall(
        monkeypatch,
        {
            "current": {
                "dt": NOW,
                "temp": 18.0,
                "feels_like": 17.0,
                "wind_speed": 2.0,
                "weather": [{"main": "Clear"}],
            },
            "hourly": [
                _hour(NOW + 3600, temp=17.0, feels=16.0, wind_speed=4.0),
                _hour(
                    NOW + 3 * 3600,
                    temp=15.0,
                    feels=13.0,
                    wind_speed=11.0,
                    rain={"1h": 1.2},
                    snow={"1h": 0.2},  # мокрый снег: провайдер шлёт оба, складываем
                ),
            ],
        },
        seen,
    )
    snap = await OpenWeatherProvider("key", 6, None).fetch(lat=55.79, lon=49.11)

    assert snap.precip_mm_h == 0.0  # сейчас действительно сухо
    assert snap.precip_max_mm_h == pytest.approx(1.4)  # но через три часа — нет
    assert snap.wind_max_ms == 11.0
    assert snap.condition == "clear"  # состояние — про «сейчас», интерпретация выше по стеку


async def test_snapshot_without_hourly_is_honest_about_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Прогноз не пришёл — подбор всё ещё работает по текущей погоде, но окно помечено пустым.

    Это не придирка: нулевой разброс на одной точке НЕОТЛИЧИМ от настоящего ровного дня, а
    решения у них разные. `window_hours == 0` — единственный способ отличить «данных нет» от
    «данные есть, погода ровная», и без него премия за слои тихо не сработает по неверной причине.
    """
    seen: list[str] = []
    _fake_onecall(
        monkeypatch,
        {
            "current": {
                "dt": NOW,
                "temp": 7.4,
                "feels_like": 3.1,
                "wind_speed": 5.0,
                "weather": [{"main": "Clear"}],
                "rain": {"1h": 0.3},
            }
        },
        seen,
    )
    snap = await OpenWeatherProvider("key", 6, None).fetch(lat=55.79, lon=49.11)

    assert snap.feels_like_c == 3.1
    assert snap.window_min_feels_c is None
    assert snap.window_max_feels_c is None
    assert snap.window_swing_c is None
    assert snap.window_hours == 0
    # Без окна «худшее за окно» равно «сейчас» — потребителю не нужно знать про эту развилку.
    assert snap.precip_max_mm_h == 0.3
    assert snap.wind_max_ms == 5.0


async def test_window_slice_holds_the_horizon_on_an_exact_hour(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Если `current.dt` пришёлся ровно на начало часа, в окно влезает и текущая точка `hourly`, и
    восемь следующих — девять вместо восьми. Срез обрезает хвост, иначе горизонт плавает от того,
    в какую секунду человек открыл приложение.
    """
    seen: list[str] = []
    _fake_onecall(
        monkeypatch,
        {
            "current": {
                "dt": NOW,
                "temp": 10.0,
                "feels_like": 10.0,
                "weather": [{"main": "Clear"}],
            },
            "hourly": [_hour(NOW + i * 3600, temp=10.0, feels=10.0) for i in range(9)],
        },
        seen,
    )
    snap = await OpenWeatherProvider("key", 6, None).fetch(lat=55.79, lon=49.11)
    assert snap.window_hours == 8


async def test_onecall_v4_uses_its_own_paths_not_the_v3_one(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """One Call 4.0 живёт по ДРУГИМ адресам, и это стоило полутора часов диагностики 2026-08-26.

    Голого `/data/4.0/onecall` не существует вовсе: API разбит на подресурсы. Коварство в том, что
    несуществующий путь отдаёт `404 Internal error`, ровно как выдуманный, а ДО подписки тот же
    адрес отвечал 401 «нужна подписка» — и это читалось как «подписка не проросла», хотя маршрута
    там не было изначально. Тест запирает адреса, чтобы следующий читатель не пошёл тем же кругом.
    """
    seen: list[str] = []
    by_url: dict[str, dict[str, object]] = {
        "https://api.openweathermap.org/data/4.0/onecall/current": {
            "data": [{"dt": NOW, "temp": 7.4, "feels_like": 3.1, "weather": [{"main": "Clear"}]}]
        },
        "https://api.openweathermap.org/data/4.0/onecall/timeline/1h": {
            "data": [
                _hour(NOW + 3600 * i, temp=7.0, feels=2.0 + i, wind_speed=3.0) for i in range(8)
            ]
        },
    }

    class _Client:
        def __init__(self, *a: object, **kw: object) -> None:
            pass

        async def __aenter__(self) -> _Client:
            return self

        async def __aexit__(self, *a: object) -> None:
            return None

        async def get(self, url: str, **kw: object) -> object:
            seen.append(url)
            return _Resp(by_url[url])

    monkeypatch.setattr(weather.httpx, "AsyncClient", _Client)

    prov = OpenWeatherProvider("k", 6, None, version="4.0")
    snap = await prov.fetch(lat=55.75, lon=37.61)

    assert sorted(seen) == sorted(by_url), f"пошли не туда: {seen}"
    # Конверт другой, поля внутри строк — те же, поэтому разбор общий с 3.0.
    assert snap.feels_like_c == 3.1 and snap.condition == "clear"
    assert snap.window_hours > 0, "почасовой ход не разобрался — окно осталось пустым"


async def test_onecall_v3_stays_a_single_call(monkeypatch: pytest.MonkeyPatch) -> None:
    """Версия — настройка, и 3.0 обязана продолжать ходить одним вызовом по своему адресу: у неё
    вдвое дешевле квота, и переключение версии не должно менять поведение задним числом."""
    seen: list[str] = []
    _fake_onecall(
        monkeypatch,
        {
            "current": {"dt": NOW, "temp": 7.4, "feels_like": 3.1, "weather": [{"main": "Clear"}]},
            "hourly": [_hour(NOW + 3600 * i, temp=7.0, feels=2.0) for i in range(8)],
        },
        seen,
    )
    await OpenWeatherProvider("k", 6, None, version="3.0").fetch(lat=55.75, lon=37.61)
    assert seen == ["https://api.openweathermap.org/data/3.0/onecall"]


async def test_daily_budget_serves_fresh_stale_then_nothing(
    redis: Redis, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Топ-50 (20.10): раз в час на город это больше бесплатных 1000 вызовов в сутки. Сверх
    бюджета провайдер не трогаем: снимок не старше 6 ч, иначе образ без погоды."""
    s = get_settings()
    # Ровно одно обновление: на 4.0 оно стоит два вызова (`current` и `timeline`).
    monkeypatch.setattr(s, "weather_daily_call_budget", weather._calls_per_fetch(s))
    async for k in redis.scan_iter(match="weather:calls:*"):
        await redis.delete(k)
    p = _Counting()
    assert await weather.get(redis, p, s, CITY) is not None  # единственное обновление бюджета
    await redis.delete(f"weather:city:{CITY}")  # свежий кэш истёк

    got = await weather.get(redis, p, s, CITY)
    assert got is not None and p.calls == 1  # снимок, а не провайдер

    # Снимок старше 6 ч — честнее без погоды, чем «Дождь и +8» вчерашним утром.
    await redis.expire(f"stale:weather:city:{CITY}", weather._stale_keep_sec(s) - 7 * 3600)
    assert await weather.get(redis, p, s, CITY) is None
    assert p.calls == 1
