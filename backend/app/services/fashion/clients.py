"""Клиенты внешних сигналов моды (§17.3, D-181): Wordstat и DataForSEO.

Оба тонкие: один запрос → ряд `{понедельник недели: значение}` или `SourceError` с коротким
кодом. Ни ключей, ни тел ответов в логи и коды не попадает: заголовки и Basic auth живут только
в самом запросе, httpx их не логирует, дампы запросов не включаем.

- **Wordstat** (Yandex Search API v2, `POST /v2/wordstat/dynamics`): `Authorization: Api-Key`,
  `folderId` в теле, `PERIOD_WEEKLY`, `toDate` — конец периода (воскресенье), `count` приходит
  строкой. Хост в РФ, поэтому НАПРЯМУЮ, не через KZ-прокси. Квота 100 запросов в час: пауза
  между запросами и 429 = `RateLimited` (сбор продолжится следующим часом).
- **DataForSEO** (Google Trends explore, live): Basic auth, 5 слов в одной шкале (базовая фраза
  категории + 4 фразы), страна кодом локации. Сервис ушёл из РФ, трафик через KZ-прокси
  (`egress.foreign_client`, хост в allowlist squid). Блокировка, нет денег, нет ключа — сигнала
  нет, остальное собирается (§17.8).
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable, Sequence
from datetime import date, timedelta
from typing import Any

import httpx

from app.core.config import Settings
from app.core.egress import foreign_client

WORDSTAT_URL = "https://searchapi.api.cloud.yandex.net/v2/wordstat/dynamics"
DATAFORSEO_URL = "https://api.dataforseo.com/v3/keywords_data/google_trends/explore/live"
#: Пауза между запросами Wordstat: квота 10 в секунду, держимся с запасом.
WORDSTAT_PAUSE_SEC = 0.2
TIMEOUT_SEC = 30.0
#: Слов в одном запросе Google Trends (база + 4 фразы).
DATAFORSEO_MAX_KEYWORDS = 5


def _direct_client(timeout: float) -> httpx.AsyncClient:
    return httpx.AsyncClient(timeout=timeout)


#: Подменяются в тестах (`httpx.MockTransport`), как `stylist.client_factory`.
wordstat_client_factory: Callable[[float], httpx.AsyncClient] = _direct_client
dataforseo_client_factory: Callable[[float], httpx.AsyncClient] = foreign_client
sleep: Callable[[float], Awaitable[None]] = asyncio.sleep


class SourceError(Exception):
    """Запрос к источнику не удался; `code` — короткая причина для страницы CRM."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


class RateLimited(SourceError):
    """429: квота исчерпана, сбор продолжится позже."""


class AuthFailed(SourceError):
    """401/402/403: ключ, деньги или блокировка. Дальше в этот прогон не ходим."""


def monday(d: date) -> date:
    return d - timedelta(days=d.weekday())


def _parse_day(raw: Any) -> date | None:
    if not isinstance(raw, str) or len(raw) < 10:
        return None
    try:
        return date.fromisoformat(raw[:10])
    except ValueError:
        return None


# ── Wordstat ─────────────────────────────────────────────────────────────────────────────────


def wordstat_configured(s: Settings) -> bool:
    return bool(s.yandex_wordstat_api_key and s.yandex_cloud_folder_id)


def wordstat_body(s: Settings, phrase: str, region: str, start: date, end: date) -> dict[str, Any]:
    """Тело запроса: недели с понедельника `start` по воскресенье недели `end`."""
    first = monday(start)
    last = monday(end) + timedelta(days=6)
    return {
        "phrase": phrase,
        "period": "PERIOD_WEEKLY",
        "fromDate": f"{first.isoformat()}T00:00:00Z",
        "toDate": f"{last.isoformat()}T00:00:00Z",
        "regions": [region],
        "folderId": s.yandex_cloud_folder_id,
    }


def parse_wordstat(data: Any) -> dict[date, float]:
    """`{"results": [{"date", "count": "123", "share"}]}` → {понедельник: count}."""
    if not isinstance(data, dict) or not isinstance(data.get("results"), list):
        raise SourceError("bad_response")
    out: dict[date, float] = {}
    for row in data["results"]:
        if not isinstance(row, dict):
            continue
        day = _parse_day(row.get("date"))
        try:
            count = float(row.get("count") or 0)
        except (TypeError, ValueError):
            continue
        if day is not None and count >= 0:
            out[monday(day)] = count
    return out


def _status_error(status: int) -> SourceError:
    if status == 429:
        return RateLimited("http_429")
    if status in (401, 402, 403):
        return AuthFailed(f"http_{status}")
    return SourceError(f"http_{status}")


#: Потолок тела ответа (security L1): 2 года недельных точек — килобайты.
MAX_RESPONSE_BYTES = 2_000_000


async def wordstat_dynamics(
    s: Settings, phrase: str, region: str, start: date, end: date
) -> dict[date, float]:
    """Один ряд Wordstat. Сеть и 5xx — `SourceError` (задание повторится следующим часом)."""
    if not wordstat_configured(s):
        raise AuthFailed("no_key")
    body = wordstat_body(s, phrase, region, start, end)
    headers = {"Authorization": f"Api-Key {s.yandex_wordstat_api_key}"}
    try:
        async with wordstat_client_factory(TIMEOUT_SEC) as client:
            resp = await client.post(WORDSTAT_URL, headers=headers, json=body)
    except httpx.HTTPError as exc:
        raise SourceError(f"transport:{type(exc).__name__}") from exc
    if resp.status_code >= 400:
        raise _status_error(resp.status_code)
    if len(resp.content) > MAX_RESPONSE_BYTES:
        raise SourceError("too_large")
    try:
        data = resp.json()
    except ValueError as exc:
        raise SourceError("malformed_json") from exc
    return parse_wordstat(data)


# ── DataForSEO ───────────────────────────────────────────────────────────────────────────────


def dataforseo_configured(s: Settings) -> bool:
    return bool(s.dataforseo_login and s.dataforseo_password)


def dataforseo_body(
    keywords: Sequence[str], location_code: int, start: date, end: date
) -> list[dict[str, Any]]:
    return [
        {
            "keywords": list(keywords)[:DATAFORSEO_MAX_KEYWORDS],
            "location_code": location_code,
            "date_from": start.isoformat(),
            "date_to": end.isoformat(),
            "type": "web",
        }
    ]


#: Коды задач DataForSEO, после которых в этот прогон дальше не ходим: ключ, деньги, блокировка.
_DFS_FATAL = frozenset({40100, 40101, 40104, 40200, 40201, 40202, 40203, 40204, 40210, 40211})


def parse_dataforseo(data: Any, keywords: Sequence[str]) -> dict[str, dict[date, float]]:
    """Ответ explore → {слово: {понедельник: индекс}}. Неделя Google начинается в воскресенье,
    наша — в понедельник: берём неделю, в которую попадает понедельник после `date_from`."""
    if not isinstance(data, dict):
        raise SourceError("bad_response")
    top = data.get("status_code")
    if isinstance(top, int) and top != 20000:
        raise (AuthFailed if top in _DFS_FATAL else SourceError)(f"dfs_{top}")
    tasks = data.get("tasks")
    if not isinstance(tasks, list) or not tasks or not isinstance(tasks[0], dict):
        raise SourceError("bad_response")
    task = tasks[0]
    code = task.get("status_code")
    if isinstance(code, int) and code != 20000:
        raise (AuthFailed if code in _DFS_FATAL else SourceError)(f"dfs_{code}")
    out: dict[str, dict[date, float]] = {k: {} for k in keywords}
    for res in task.get("result") or []:
        if not isinstance(res, dict):
            continue
        for item in res.get("items") or []:
            if not isinstance(item, dict) or not str(item.get("type", "")).endswith("_graph"):
                continue
            raw_words = item.get("keywords")
            words: Sequence[Any] = raw_words if isinstance(raw_words, list) else keywords
            for row in item.get("data") or []:
                if not isinstance(row, dict) or row.get("missing_data"):
                    continue
                day = _parse_day(row.get("date_from"))
                values = row.get("values")
                if day is None or not isinstance(values, list):
                    continue
                week = monday(day + timedelta(days=1))
                for word, v in zip(words, values, strict=False):
                    if word in out and isinstance(v, int | float) and not isinstance(v, bool):
                        out[word][week] = float(v)
    return out


async def dataforseo_explore(
    s: Settings, keywords: Sequence[str], location_code: int, start: date, end: date
) -> dict[str, dict[date, float]]:
    if not dataforseo_configured(s):
        raise AuthFailed("no_key")
    body = dataforseo_body(keywords, location_code, start, end)
    auth = httpx.BasicAuth(s.dataforseo_login, s.dataforseo_password)
    try:
        async with dataforseo_client_factory(TIMEOUT_SEC) as client:
            resp = await client.post(DATAFORSEO_URL, auth=auth, json=body)
    except httpx.HTTPError as exc:
        raise SourceError(f"transport:{type(exc).__name__}") from exc
    if resp.status_code >= 400:
        raise _status_error(resp.status_code)
    if len(resp.content) > MAX_RESPONSE_BYTES:
        raise SourceError("too_large")
    try:
        data = resp.json()
    except ValueError as exc:
        raise SourceError("malformed_json") from exc
    return parse_dataforseo(data, list(body[0]["keywords"]))
