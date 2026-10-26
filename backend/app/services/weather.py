"""Погода за сменным провайдером (§3.3-owner): подбор одежды по сезону.

Зачем это здесь и почему именно так.

**Запрашиваем по ГОРОДУ, а не по координатам человека.** Для подбора одежды разницы нет — +27 в
Казани везде +27, — а точка пользователя не уезжает наружу вовсе. В провайдера уходит центроид
города из `geo.CITY_CENTERS`: публичная константа, одинаковая для всех, кто в этом городе.

**Кэш на город, не на пользователя.** Один запрос в час на город независимо от того, сколько раз
в погоду заглянули. Владелец уточнил, что погода нужна не только на «что надеть», но и когда
человек просто собирает образ руками — то есть обращений будет много, а внешних вызовов останется
ровно 24 в сутки на город.

**Погода — украшение, а не условие работы.** Провайдер лёг, ключ протух, сеть отвалилась — гардероб
обязан открыться как обычно, просто без пересортировки. Поэтому `get()` НИКОГДА не бросает: он
отдаёт `None`, а вызывающий показывает вещи в своём обычном порядке. Отдельно: если свежий запрос
не удался, а в кэше лежит протухший ответ — отдаём протухший. Погода часовой давности бесконечно
полезнее её отсутствия, а ошибиться на градус безопаснее, чем показать шубу в июле.

**Вендор — OpenWeather** (выбран владельцем 2026-08-24). Сравнивались трое:

| | бесплатно | коммерческое использование | наш объём |
| --- | --- | --- | --- |
| Яндекс.Погода | 7 дней | дальше 50 000 ₽/мес | отклонён по цене |
| Open-Meteo | есть | **запрещено** на бесплатном; $29/мес | платили бы за лицензию, не за объём |
| **OpenWeather** | см. ниже | **разрешено** (ODbL) | влезаем в бесплатный лимит |

Кэш держит внешние вызовы на уровне 30 городов × 24 = **720 в сутки**, и они НЕ растут с числом
пользователей — поэтому решал не объём, а лицензия.

⚠️ **Тариф One Call 3.0 считается ПО ДНЯМ, а не по месяцам.** Это не тот бесплатный миллион в
месяц, что у старых эндпоинтов `/data/2.5/*`: у One Call 3.0 бесплатны первые 1000 вызовов в
СУТКИ, дальше по счётчику. Отсюда два следствия, которые легко проглядеть:

- Прежняя схема «текущая погода + прогноз» — это два вызова на город в час, 1440 в сутки, то есть
  440 платных вызовов каждый день на ровном месте. One Call отдаёт и то и другое ОДНИМ ответом:
  720 в сутки, внутри бесплатного лимита. Переход на него — не косметика, а разница между
  «бесплатно» и «счёт каждый месяц».
- Потолок по городам при часовом кэше — 1000 ÷ 24 ≈ **41 город**. Сейчас в `CITY_CENTERS` их 31
  (топ-30 + Сочи с 2026-09-15).
  Расширять географию дальше сорока — это отдельное решение по деньгам, а не молчаливый коммит в
  список городов.

  20.10 владелец расширил список до топ-50 (51 город с Сочи): раз в час это до ~1200 вызовов в
  сутки, больше бесплатных 1000. Деньги держит суточный предохранитель вызовов
  (`weather_daily_call_budget`, ~800, ворнинг на 70 %): сверх бюджета — снимок не старше 6 ч или
  образ без погоды (`_reserve_calls`, гейты PM/BA 20.10).

Владелец выставил в кабинете суточный лимит 2000 — это буфер на всплеск, а не план расхода.

⚠️ **Обязательства, принятые вместе с вендором:** ODbL требует ВИДИМОЙ атрибуции там, где виден
результат. Пока мы показываем только порядок вещей, а не погоду, — вопрос спорный; как только
выведем температуру строкой, кредит обязателен, и это правка вёрстки.

⚠️ **Достижимость из РФ.** OpenWeather — британский сервис, но из России открывается НАПРЯМУЮ
(проверено 2026-08-27). Запасной рельс на случай блокировки есть — `egress_proxy_url`
(CONNECT-прокси на KZ-узле, через него ходят Anthropic и fashn), TLS туннелируется насквозь, узел
не видит ни ключа, ни данных, — но по умолчанию он ВЫКЛЮЧЕН, флаг `weather_via_proxy`.

Почему это отдельный флаг, а не «есть прокси — значит через прокси»: именно так здесь и было, и
именно это положило погоду на проде 27.08. Прокси на проде задан всегда (он нужен Anthropic и
fashn), поэтому «запасной» рельс оказался единственным, а когда он отказал — `ProxyError` —
температура пропала у всех, погодный отсев замолчал, и ни один признак наружу не указывал на
транспорт. Запасной путь, включённый по умолчанию, перестаёт быть запасным.

**Точность.** Строгих публичных бенчмарков нет ни у кого. Яндекс сильнее по осадкам в РФ (радар +
сигналы людей), но нам это почти не важно: мы выбираем ШИРОКУЮ температурную полосу и сортируем, а
не прячем. Расхождение в полтора градуса меняет ответ только у границы полосы, и цена ошибки там —
одна ступень, а не «шуба вместо купальника».

**Окно — ближайшие 8 часов, а не сутки** (решение владельца 2026-08-24). Человек одевается на
выход, а не на календарный день: в 9 утра ему важно, что будет до вечера, а не то, что в 23:00
ударит минус. Отсюда все `window_*`-поля снимка.

⚠️ **Порог премии за слои (≥7 °C разброса, ресёрч §4.2) под это окно НЕ откалиброван.** Он
считался на разброс ПОЛНЫХ суток; за 8 часов разброс механически меньше, и на старом пороге премия
почти не будет срабатывать. Число пересчитывает ресёрч v2 — здесь оно сознательно не зашито:
источник отдаёт сырые величины, решать «холодно ли» будет таблица порогов.
"""

from __future__ import annotations

import asyncio
import json
import logging
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from typing import Any, NamedTuple, Protocol

import httpx
from redis.asyncio import Redis

from app.core.config import Settings
from app.services import geo
from app.services.geo import CITY_CENTERS

_log = logging.getLogger("swap.weather")

_CACHE_KEY = "weather:city:{city}"

#: Города, о которых уже сказали «вне списка» (раз на процесс — см. `get`). Не кэш и не состояние:
#: потеря при рестарте безвредна, повторный ворнинг лишь напомнит о том же пробеле географии.
_warned_cities: set[str] = set()
_warned_no_city: set[bool] = set()

#: Версия One Call подставляется из настройки, а не зашита. Подписки у OpenWeather ВЕРСИОННЫЕ:
#: план «One Call by Call» на 4.0 не открывает 3.0 и наоборот, хотя обе версии отдают на чужой
#: план один и тот же текст 401 — по сообщению их не различить (2026-08-25). Зашитая версия
#: означала бы, что смена тарифа требует правки кода и релиза.
_ONECALL_BASE = "https://api.openweathermap.org/data"

#: Горизонт подбора: ближайшие 8 часов (решение владельца). Не настройка окружения намеренно —
#: пороги в таблице калибруются ПОД это число, и менять их порознь нельзя.
_WINDOW_HOURS = 8


@dataclass(frozen=True)
class WeatherSnapshot:
    """Погода города: «сейчас» плюс агрегаты по ближайшим 8 часам. Поля — сырые величины, без
    интерпретации: решать, что такое «холодно», будет таблица порогов, а не источник."""

    temp_c: float
    #: ОЩУЩАЕМАЯ температура — единственный корректный вход для подбора одежды. Одна и та же
    #: цифра термометра в сухой Казани с ветром и во влажном Петербурге ощущается по-разному.
    feels_like_c: float
    wind_ms: float
    #: Сырой код состояния провайдера («rain», «snow», «clear»…) — нормализуется на слое порогов.
    condition: str
    humidity: float = 0.0
    #: Осадки СЕЙЧАС, мм/ч. Порог «дождь идёт» — 0.2 (ресёрч §3).
    precip_mm_h: float = 0.0
    #: Минимум и максимум ОЩУЩАЕМОЙ температуры за окно. Нужны межсезонью, где утром +5, а днём
    #: +15: тёплые категории считаются по минимуму, лёгкие — по максимуму (ресёрч §4.1).
    window_min_feels_c: float | None = None
    window_max_feels_c: float | None = None
    #: Разброс температуры ВОЗДУХА за окно — вход премии за слои (порог пересчитывается, см. шапку).
    window_swing_c: float | None = None
    #: Сколько прогнозных часов реально попало в окно. Ноль означает «прогноза не было, всё
    #: остальное — про текущий момент»: без этого поля узкий разброс не отличить от отсутствия
    #: данных, и премия за слои тихо не сработает по неверной причине.
    window_hours: int = 0
    #: Худшее за окно. Именно ЭТО, а не «сейчас», — правильный вход для поправок на дождь и ветер:
    #: решение принимается на 8 часов вперёд, а переспросить через три часа человек не придёт
    #: (кэш часовой, да и приложение он к тому времени закроет). Сухо сейчас и ливень в 15:00 —
    #: это зонт, а не солнце. Без окна равны «сейчас».
    precip_max_mm_h: float = 0.0
    wind_max_ms: float = 0.0
    #: Волна 4 (Нить, `18-wave4-spec.md` 2.3): почасовой ход на 48 часов вперёд из ТОГО ЖЕ ответа
    #: провайдера — строки `[dt, feels, temp, precip, snow(0/1), wind]`. Окно «завтра» считается по
    #: нему и часовому поясу города (`weather_score.conditions_for_day`); дальше 48 часов прогноза
    #: нет, и Нить про погоду молчит. Пусто — у старого кэша и у провайдера без прогноза.
    hours: tuple[tuple[float, ...], ...] = ()


class WeatherProvider(Protocol):
    async def _fetch_v3(
        self, client: httpx.AsyncClient, params: dict[str, str | float]
    ) -> tuple[dict[str, Any], list[dict[str, Any]]]:
        """One Call 3.0: «сейчас» и почасовой ход ОДНИМ вызовом, оба в корне ответа."""
        resp = await client.get(
            f"{_ONECALL_BASE}/3.0/onecall",
            # Всё, чем мы не пользуемся: посекундные осадки, восемь дней вперёд и предупреждения
            # МЧС. Ответ без них втрое короче, а лимит считается по вызовам, не по байтам.
            params={**params, "exclude": "minutely,daily,alerts"},
        )
        resp.raise_for_status()
        data = resp.json()
        return data.get("current") or {}, data.get("hourly") or []

    async def _fetch_v4(
        self, client: httpx.AsyncClient, params: dict[str, str | float]
    ) -> tuple[dict[str, Any], list[dict[str, Any]]]:
        """One Call 4.0: тот же набор полей, но ДРУГАЯ форма адреса и ДВА вызова вместо одного.

        Голого `/data/4.0/onecall` не существует — API разбит на подресурсы (`/current`,
        `/timeline/1h`, `/timeline/15min`, `/alert/{id}`). Промах по этому пути 2026-08-26 стоил
        полутора часов диагностики: старый адрес отдавал `404 Internal error`, неотличимый от
        ответа на выдуманный путь, а до подписки тот же адрес отвечал 401 «нужна подписка» —
        и это читалось как «подписка не проросла», хотя маршрута там не было изначально.

        Имена полей внутри строк совпадают с 3.0 (`temp`, `feels_like`, `wind_speed`, `humidity`,
        `weather[0].main`), поэтому разбор ниже общий; отличается только конверт: и «сейчас», и
        почасовой ход лежат в `data`.

        ⚠️ **Два вызова вместо одного удваивают расход квоты.** Потолок географии из D-116 (41
        город при 1000 вызовах в сутки) на 4.0 становится вдвое ниже — около 20 городов.
        """
        cur_resp, hour_resp = await asyncio.gather(
            client.get(f"{_ONECALL_BASE}/4.0/onecall/current", params=params),
            client.get(f"{_ONECALL_BASE}/4.0/onecall/timeline/1h", params=params),
        )
        cur_resp.raise_for_status()
        hour_resp.raise_for_status()
        rows = cur_resp.json().get("data") or [{}]
        return rows[0] if rows else {}, hour_resp.json().get("data") or []

    async def fetch(self, *, lat: float, lon: float) -> WeatherSnapshot:
        """Погода в точке. Бросает при отказе — обработка выше, в `get()`."""
        ...


class StubWeatherProvider:
    """Dev/тесты/kill-switch. Детерминированный ответ: тест на сортировку не должен зависеть от
    того, какая сегодня на улице погода.

    Температура настраивается (`WEATHER_STUB_TEMP_C`, по умолчанию прежние +14) — иначе погодный
    подбор в деве не посмотреть глазами: все его правила срабатывают на краях шкалы, а +14 стоит
    ровно посередине, где не срабатывает ни одно. Окно строится вокруг заданной точки с тем же
    разбросом ±3 °C, что был зашит: разброс кормит премию за слои, и обнулять его значило бы
    выключить ещё одно правило заодно.
    """

    def __init__(self, feels_like_c: float = 14.0) -> None:
        self._feels = feels_like_c

    async def _fetch_v3(
        self, client: httpx.AsyncClient, params: dict[str, str | float]
    ) -> tuple[dict[str, Any], list[dict[str, Any]]]:
        """One Call 3.0: «сейчас» и почасовой ход ОДНИМ вызовом, оба в корне ответа."""
        resp = await client.get(
            f"{_ONECALL_BASE}/3.0/onecall",
            # Всё, чем мы не пользуемся: посекундные осадки, восемь дней вперёд и предупреждения
            # МЧС. Ответ без них втрое короче, а лимит считается по вызовам, не по байтам.
            params={**params, "exclude": "minutely,daily,alerts"},
        )
        resp.raise_for_status()
        data = resp.json()
        return data.get("current") or {}, data.get("hourly") or []

    async def _fetch_v4(
        self, client: httpx.AsyncClient, params: dict[str, str | float]
    ) -> tuple[dict[str, Any], list[dict[str, Any]]]:
        """One Call 4.0: тот же набор полей, но ДРУГАЯ форма адреса и ДВА вызова вместо одного.

        Голого `/data/4.0/onecall` не существует — API разбит на подресурсы (`/current`,
        `/timeline/1h`, `/timeline/15min`, `/alert/{id}`). Промах по этому пути 2026-08-26 стоил
        полутора часов диагностики: старый адрес отдавал `404 Internal error`, неотличимый от
        ответа на выдуманный путь, а до подписки тот же адрес отвечал 401 «нужна подписка» —
        и это читалось как «подписка не проросла», хотя маршрута там не было изначально.

        Имена полей внутри строк совпадают с 3.0 (`temp`, `feels_like`, `wind_speed`, `humidity`,
        `weather[0].main`), поэтому разбор ниже общий; отличается только конверт: и «сейчас», и
        почасовой ход лежат в `data`.

        ⚠️ **Два вызова вместо одного удваивают расход квоты.** Потолок географии из D-116 (41
        город при 1000 вызовах в сутки) на 4.0 становится вдвое ниже — около 20 городов.
        """
        cur_resp, hour_resp = await asyncio.gather(
            client.get(f"{_ONECALL_BASE}/4.0/onecall/current", params=params),
            client.get(f"{_ONECALL_BASE}/4.0/onecall/timeline/1h", params=params),
        )
        cur_resp.raise_for_status()
        hour_resp.raise_for_status()
        rows = cur_resp.json().get("data") or [{}]
        return rows[0] if rows else {}, hour_resp.json().get("data") or []

    async def fetch(self, *, lat: float, lon: float) -> WeatherSnapshot:
        f = self._feels
        start = float(int(datetime.now(UTC).timestamp()) // 3600 * 3600)
        return WeatherSnapshot(
            temp_c=f + 1.0,
            feels_like_c=f,
            wind_ms=3.0,
            condition="clear",
            humidity=60.0,
            window_min_feels_c=f - 2.0,
            window_max_feels_c=f + 4.0,
            window_swing_c=5.0,
            window_hours=_WINDOW_HOURS,
            precip_max_mm_h=0.0,
            wind_max_ms=3.0,
            # Ровный ход вокруг заданной точки: «завтра» на деве видно так же, как «сегодня».
            hours=tuple((start + 3600.0 * i, f, f + 1.0, 0.0, 0.0, 3.0) for i in range(1, 49)),
        )


class OpenWeatherProvider:
    """OpenWeather One Call 3.0: «сейчас» и почасовой прогноз ОДНИМ вызовом. Зарубежный сервис, но
    из РФ открывается напрямую, поэтому ходим БЕЗ прокси; KZ-рельс (`egress_proxy_url`, D-05/D-37)
    включается флагом `weather_via_proxy` — разбор в шапке модуля и у настройки.

    **Один вызов на город в час.** Раньше их было два (`/2.5/weather` + `/2.5/forecast`), потому
    что текущая погода не несёт дневного хода. One Call отдаёт `current` и `hourly` вместе, и на
    суточном тарифе (см. шапку модуля) это ровно разница между бесплатным лимитом и счётом.

    ⚠️ ЛОВУШКА, из-за которой здесь вообще есть окно: `main.temp_min` / `main.temp_max` в старом
    current-weather — это НЕ дневные минимум и максимум, а разброс температуры ПО ТЕРРИТОРИИ города
    в текущий момент. В межсезонье они дают почти одинаковые числа и создают ложное ощущение, что
    разброс учтён. В One Call этих полей нет вовсе, и соблазна больше не будет — но ошибку стоит
    помнить: диапазон берётся только из почасового прогноза.

    ⚠️ Вторая ловушка того же рода: `hourly` смотрит ТОЛЬКО ВПЕРЁД (48 часов от текущего). Это не
    «сутки вокруг», и утренний минимум в вечернем запросе оттуда не достать. Для подбора на выход
    так и надо — но это осознанное свойство, а не недосмотр.

    Ощущаемую температуру НЕ считаем сами. Ресёрч предлагал формулы NWS/MSC 2001 и Rothfusz, но
    провайдер отдаёт `feels_like` готовым и по своей модели с учётом ветра и влажности. Своя
    реализация означала бы два разных определения одной величины в одном продукте — и расхождение
    ровно там, где мы принимаем решение. Окно тоже считаем в `feels_like`, а не в градусах воздуха:
    пороги заданы в ощущаемой. Разброс — исключение, он про воздух (ресёрч §4.2).
    """

    def __init__(
        self,
        api_key: str,
        timeout_sec: int,
        proxy: str | None,
        window_hours: int = _WINDOW_HOURS,
        version: str = "3.0",
    ) -> None:
        self._key = api_key
        self._timeout = timeout_sec
        self._proxy = proxy or None
        self._window_hours = window_hours
        self._version = version

    async def _fetch_v3(
        self, client: httpx.AsyncClient, params: dict[str, str | float]
    ) -> tuple[dict[str, Any], list[dict[str, Any]]]:
        """One Call 3.0: «сейчас» и почасовой ход ОДНИМ вызовом, оба в корне ответа."""
        resp = await client.get(
            f"{_ONECALL_BASE}/3.0/onecall",
            # Всё, чем мы не пользуемся: посекундные осадки, восемь дней вперёд и предупреждения
            # МЧС. Ответ без них втрое короче, а лимит считается по вызовам, не по байтам.
            params={**params, "exclude": "minutely,daily,alerts"},
        )
        resp.raise_for_status()
        data = resp.json()
        return data.get("current") or {}, data.get("hourly") or []

    async def _fetch_v4(
        self, client: httpx.AsyncClient, params: dict[str, str | float]
    ) -> tuple[dict[str, Any], list[dict[str, Any]]]:
        """One Call 4.0: тот же набор полей, но ДРУГАЯ форма адреса и ДВА вызова вместо одного.

        Голого `/data/4.0/onecall` не существует — API разбит на подресурсы (`/current`,
        `/timeline/1h`, `/timeline/15min`, `/alert/{id}`). Промах по этому пути 2026-08-26 стоил
        полутора часов диагностики: старый адрес отдавал `404 Internal error`, неотличимый от
        ответа на выдуманный путь, а до подписки тот же адрес отвечал 401 «нужна подписка» —
        и это читалось как «подписка не проросла», хотя маршрута там не было изначально.

        Имена полей внутри строк совпадают с 3.0 (`temp`, `feels_like`, `wind_speed`, `humidity`,
        `weather[0].main`), поэтому разбор ниже общий; отличается только конверт: и «сейчас», и
        почасовой ход лежат в `data`.

        ⚠️ **Два вызова вместо одного удваивают расход квоты.** Потолок географии из D-116 (41
        город при 1000 вызовах в сутки) на 4.0 становится вдвое ниже — около 20 городов.
        """
        cur_resp, hour_resp = await asyncio.gather(
            client.get(f"{_ONECALL_BASE}/4.0/onecall/current", params=params),
            client.get(f"{_ONECALL_BASE}/4.0/onecall/timeline/1h", params=params),
        )
        cur_resp.raise_for_status()
        hour_resp.raise_for_status()
        rows = cur_resp.json().get("data") or [{}]
        return rows[0] if rows else {}, hour_resp.json().get("data") or []

    async def fetch(self, *, lat: float, lon: float) -> WeatherSnapshot:
        params: dict[str, str | float] = {
            "lat": lat,
            "lon": lon,
            "appid": self._key,
            "units": "metric",
            "lang": "ru",
        }
        async with httpx.AsyncClient(timeout=self._timeout, proxy=self._proxy) as client:
            if self._version.startswith("4"):
                cur, hourly = await self._fetch_v4(client, params)
            else:
                cur, hourly = await self._fetch_v3(client, params)

        weather = (cur.get("weather") or [{}])[0]
        temp = _num(cur, "temp") or 0.0
        feels = _num(cur, "feels_like")
        wind_now = _num(cur, "wind_speed") or 0.0
        precip_now = _precip(cur)

        win = _window(cur, hourly, self._window_hours)
        return WeatherSnapshot(
            temp_c=temp,
            feels_like_c=feels if feels is not None else temp,
            wind_ms=wind_now,
            # `main` — крупная группа (Rain/Snow/Clear/Clouds); нормализация на слое порогов.
            condition=str(weather.get("main", "")).lower(),
            humidity=_num(cur, "humidity") or 0.0,
            precip_mm_h=precip_now,
            window_min_feels_c=win.min_feels if win else None,
            window_max_feels_c=win.max_feels if win else None,
            window_swing_c=win.swing if win else None,
            window_hours=win.hours if win else 0,
            precip_max_mm_h=win.max_precip if win else precip_now,
            wind_max_ms=win.max_wind if win else wind_now,
            hours=_hours(hourly),
        )


class _Window(NamedTuple):
    min_feels: float
    max_feels: float
    swing: float
    max_precip: float
    max_wind: float
    hours: int


def _num(row: dict[str, Any], key: str) -> float | None:
    """Число или ничего. `bool` — тоже `int` в питоне, но в ответе погоды его быть не может, и
    городить проверку ради этого не за чем."""
    v = row.get(key)
    return float(v) if isinstance(v, int | float) else None


def _precip(row: dict[str, Any]) -> float:
    """Осадки, мм/ч. Дождь и снег СКЛАДЫВАЕМ: при мокром снеге провайдер присылает оба, и человеку
    важно, сколько на него льётся суммарно, а не что из этого чего больше.

    Отсутствующий ключ — это «данных нет», а не «ноль»: провайдер не присылает `rain`, когда
    дождя нет, но не присылает его и когда просто нечего сказать. Для подбора одежды разница
    несущественна (обе ситуации значат «зонт не нужен»), поэтому оба случая сводим к нулю
    сознательно, а не по недосмотру.
    """
    total = 0.0
    for kind in ("rain", "snow"):
        block = row.get(kind)
        if isinstance(block, dict):
            total += _num(block, "1h") or 0.0
    return total


def _snapshot_from_json(raw: str | bytes) -> WeatherSnapshot:
    """Снимок из кэша: JSON отдаёт почасовой ход списками — приводим к кортежам, иначе снимок из
    кэша не равен свежему (и `frozen`-датакласс перестаёт быть хешируемым)."""
    data = json.loads(raw)
    data["hours"] = tuple(tuple(float(v) for v in row) for row in data.get("hours") or ())
    return WeatherSnapshot(**data)


def _hours(hourly: list[Any]) -> tuple[tuple[float, ...], ...]:
    """Почасовой ход для «завтра» (волна 4): только числа, по порядку времени, не больше 48."""
    out: list[tuple[float, ...]] = []
    for row in hourly:
        if not isinstance(row, dict):
            continue
        ts, feels = _num(row, "dt"), _num(row, "feels_like")
        if ts is None or feels is None:
            continue
        temp = _num(row, "temp")
        out.append(
            (
                ts,
                feels,
                temp if temp is not None else feels,
                _precip(row),
                1.0 if isinstance(row.get("snow"), dict) else 0.0,
                _num(row, "wind_speed") or 0.0,
            )
        )
    out.sort(key=lambda r: r[0])
    return tuple(out[:48])


def _window(current: dict[str, Any], hourly: list[Any], hours: int) -> _Window | None:
    """Агрегаты по ближайшим `hours` часам, включая текущий момент.

    Отсчитываем от `current.dt` — часов провайдера, а не наших. Разница обычно в секунды, но
    привязка к чужому времени делает выборку воспроизводимой и не зависящей от того, насколько
    съехали часы контейнера.

    `None` значит «прогноза не было» — и это ЧЕСТНЕЕ, чем свести окно к текущему моменту: нулевой
    разброс на одной точке неотличим от настоящего ровного дня, а решения у них разные.
    """
    anchor = _num(current, "dt")
    if anchor is None:
        anchor = datetime.now(UTC).timestamp()
    horizon = anchor + hours * 3600

    ahead: list[tuple[float, dict[str, Any]]] = []
    for row in hourly:
        if not isinstance(row, dict):
            continue
        ts = _num(row, "dt")
        if ts is None or ts < anchor or ts > horizon:
            continue
        ahead.append((ts, row))
    # Порядок в ответе гарантирован, но лишний час на границе часа — нет: если `current.dt`
    # попал ровно в начало часа, в окно влезает и текущая точка `hourly`, и восемь следующих.
    # Срез держит горизонт ровно тем, под который считались пороги.
    ahead.sort(key=lambda pair: pair[0])
    rows = [current] + [row for _, row in ahead[:hours]]
    if len(rows) < 2:
        return None

    feels = [v for v in (_num(r, "feels_like") for r in rows) if v is not None]
    if not feels:
        return None
    temps = [v for v in (_num(r, "temp") for r in rows) if v is not None]
    return _Window(
        min_feels=min(feels),
        max_feels=max(feels),
        swing=(max(temps) - min(temps)) if temps else 0.0,
        max_precip=max(_precip(r) for r in rows),
        max_wind=max((_num(r, "wind_speed") or 0.0) for r in rows),
        hours=len(rows) - 1,
    )


def make_weather_provider(s: Settings) -> WeatherProvider:
    """Живой провайдер только когда явно выбран И есть ключ. Пустой ключ — не повод падать на
    старте: молча работаем на стабе и пишем об этом в лог (принцип остальных провайдеров —
    фича выключается, приложение живёт)."""
    kind = s.weather_provider.strip().lower()  # `OpenWeather` — то же (прод, перепроверка 26.10)
    if kind == "openweather" and s.weather_api_key:
        return OpenWeatherProvider(
            s.weather_api_key,
            s.weather_timeout_sec,
            # НАПРЯМУЮ, если не попросили иначе. Раньше здесь стоял `s.egress_proxy_url` голым, и
            # погода уезжала через KZ-узел всегда, потому что на проде он задан ради Anthropic и
            # fashn. Разбор — у `weather_via_proxy` в `core/config.py`.
            s.egress_proxy_url if s.weather_via_proxy else "",
            version=s.weather_onecall_version,
        )
    if kind != "stub":
        _log.warning(
            "weather: провайдер %r без ключа или неизвестен — работаем на стабе", s.weather_provider
        )
    elif s.is_prod and not _warned_prod_stub:
        # Гейт 26.10, прод M-3: env у бэка и воркера раздельный, и воркеру погоду забывали. Образ
        # дня и утренний пуш собираются в воркере — без этой строки их «+14 всегда» не видно.
        _warned_prod_stub.add(True)
        _log.error("weather: на проде стаб — образ дня и Нить подбирают без погоды")
    return StubWeatherProvider(s.weather_stub_temp_c)


_warned_prod_stub: set[bool] = set()


async def get(
    redis: Redis, provider: WeatherProvider, s: Settings, city: str | None
) -> WeatherSnapshot | None:
    """Погода города из кэша, иначе из провайдера. НИКОГДА не бросает.

    `None` значит «погоды нет» — и это штатное состояние: город не указан, город не из списка
    запуска, провайдер лёг. Вызывающий в этом случае просто не пересортировывает.
    """
    if not city:
        # ЖИВАЯ ветка (в отличие от соседней): пустой город бывает у служебных аккаунтов и у тех,
        # кто прошёл онбординг до D-49 (district проставлен, city — нет). Подбор им идёт без
        # погодного отсева, то есть ровно то, за что чинили B-77, — молчать об этом нельзя.
        if not _warned_no_city:
            _warned_no_city.add(True)
            _log.warning("weather: профиль без города — подбор идёт БЕЗ погоды (проверить D-49)")
        return None
    center = CITY_CENTERS.get(city)
    if center is None:
        # Не наш город — гадать по названию нечего, погоды не будет. В норме ветка НЕДОСТИЖИМА:
        # ручной выбор валидируется против SUPPORTED_CITIES, а GPS-путь либо ставит ближайший
        # город из CITY_CENTERS, либо не трогает поле вовсе (`resolve_city → None`). Живой она
        # становится в день, когда город УБЕРУТ из списка, а у людей он уже в профиле — тогда эта
        # строка единственная отличит «сузили географию» от «погода молчит непонятно почему»
        # (уточнение владельца к разбору прод-логов 2026-08-29). Ворнинг РАЗ НА ГОРОД за жизнь
        # процесса: клиент гардероба дёргает /daily по пять раз за минуту.
        if city not in _warned_cities:
            _warned_cities.add(city)
            _log.warning(
                "weather: город %r вне CITY_CENTERS — подбор идёт БЕЗ погоды (расширить географию "
                "или закрыть онбордингом)",
                city,
            )
        return None

    key = _CACHE_KEY.format(city=city)
    try:
        cached = await redis.get(key)
    except Exception:  # noqa: BLE001 — кэш недоступен, это не повод ломать гардероб
        cached = None
    if cached:
        try:
            return _snapshot_from_json(cached)
        except (ValueError, TypeError):
            pass  # формат поменялся между выкатами — считаем промахом кэша

    if isinstance(provider, StubWeatherProvider):
        # Стаб в общий кэш не пишет (гейт 26.10, прод M-3): кэш у бэка и воркера один, и «+14» из
        # процесса без ключа час выдавался живому провайдеру соседа за настоящую погоду, а сутки
        # лежал в `stale:`. Читать живое из кэша стабу можно — выше. «Никогда не бросает» — и тут.
        try:
            return await provider.fetch(lat=center[0], lon=center[1])
        except Exception as e:  # noqa: BLE001 — тот же договор, что у живого провайдера ниже
            _log.warning("weather: %s недоступна (%s)", city, type(e).__name__)
            return None
    calls = _calls_per_fetch(s)
    if not await _reserve_calls(redis, s, calls):
        return await _stale(redis, key, s, max_age_sec=_BUDGET_STALE_MAX_SEC)
    try:
        lat, lon = center
        snap = await provider.fetch(lat=lat, lon=lon)
    except Exception as e:  # noqa: BLE001 — любой отказ провайдера
        # Код ответа, а не только тип исключения. 2026-08-27: у ключа кончилась суточная квота,
        # погода пропала у всех, и в логе стояло только `HTTPStatusError` — неотличимо от протухшего
        # ключа, чужой версии подписки и упавшего egress-прокси. Четыре разные причины с четырьмя
        # разными действиями, и ни одна не читалась. 401 — ключ или версия, 429 — квота.
        code = e.response.status_code if isinstance(e, httpx.HTTPStatusError) else None
        _log.warning(
            "weather: %s недоступна (%s%s)",
            city,
            type(e).__name__,
            f" {code}" if code is not None else "",
        )
        return await _stale(redis, key, s)

    try:
        # Кэш переживает TTL: `stale:` хранится дольше и подстилает соломку, когда провайдер лёг.
        payload = json.dumps(asdict(snap))
        await redis.set(key, payload, ex=s.weather_cache_ttl_sec)
        await redis.set(f"stale:{key}", payload, ex=_stale_keep_sec(s))
    except Exception as e:  # noqa: BLE001 — не записали в кэш, но ответ у нас на руках
        # Не молча: незаписанный кэш означает лишний внешний вызов на каждое обращение, а это
        # уже деньги по тарифу — такое обязано быть видно в логах.
        _log.warning("weather: кэш %s не записан (%s)", city, type(e).__name__)
    return snap


#: Сверх суточного бюджета показываем снимок не старше 6 ч: дальше «Дождь и +8» перестаёт быть
#: правдой про сегодня, и честнее образ без погоды (PM-гейт 20.10).
_BUDGET_STALE_MAX_SEC = 6 * 3600
_CALLS_KEY = "weather:calls:{day}"
_WARN_FRACTION = 0.7


def _stale_keep_sec(s: Settings) -> int:
    return s.weather_cache_ttl_sec * 24


def _calls_per_fetch(s: Settings) -> int:
    """Внешних вызовов на одно обновление: 3.0 — один `onecall`, 4.0 — `current` и `timeline`."""
    return 2 if s.weather_onecall_version.startswith("4") else 1


async def _reserve_calls(redis: Redis, s: Settings, calls: int) -> bool:
    """Занять `calls` из суточного бюджета (московские сутки). `False` — бюджет исчерпан, идти к
    провайдеру нельзя. Счётчик недоступен — пропускаем: без Valkey и кэша нет, и это авария
    другого масштаба, чем перерасход."""
    day = geo.local_day("Москва", datetime.now(UTC)).isoformat()
    key = _CALLS_KEY.format(day=day)
    try:
        used = int(await redis.incrby(key, calls))
        if used == calls:
            await redis.expire(key, 2 * 86400)
        if used > s.weather_daily_call_budget:
            await redis.decrby(key, calls)
            if await redis.set(f"{key}:over", "1", nx=True, ex=2 * 86400):
                _log.warning(
                    "weather: суточный бюджет %d вызовов исчерпан — дальше снимки до 6 ч или без "
                    "погоды",
                    s.weather_daily_call_budget,
                )
            return False
        if used >= s.weather_daily_call_budget * _WARN_FRACTION and await redis.set(
            f"{key}:warn", "1", nx=True, ex=2 * 86400
        ):
            _log.warning(
                "weather: израсходовано %d из %d вызовов за сутки (70 %%)",
                used,
                s.weather_daily_call_budget,
            )
    except Exception:  # noqa: BLE001
        return True
    return True


async def _stale(
    redis: Redis, key: str, s: Settings, *, max_age_sec: int | None = None
) -> WeatherSnapshot | None:
    """Протухший ответ, когда живой не получен. Погода часовой давности полезнее её отсутствия.
    С `max_age_sec` — только если снимок не старше (возраст — по остатку срока хранения)."""
    try:
        raw = await redis.get(f"stale:{key}")
        if raw and max_age_sec is not None:
            left = int(await redis.ttl(f"stale:{key}"))
            if left < 0 or _stale_keep_sec(s) - left > max_age_sec:
                return None
    except Exception:  # noqa: BLE001
        return None
    if not raw:
        return None
    try:
        return _snapshot_from_json(raw)
    except (ValueError, TypeError):
        return None
