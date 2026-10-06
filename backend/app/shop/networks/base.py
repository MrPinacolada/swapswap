"""Общее для адаптеров сетей: контракт `NetworkAdapter`, HTTP с ретраями, потоковый YML.

Секреты сетей (client_secret Admitad, ключи в query) НИКОГДА не должны попадать в логи и
тексты исключений. httpx кладёт полный URL (с query!) в сообщение `HTTPStatusError`, поэтому
все ошибки транспорта здесь заворачиваются в `NetworkError` с URL без query и БЕЗ цепочки
`from exc` — иначе трейсбек напечатает исходное сообщение вместе с токеном.
"""

from __future__ import annotations

import asyncio
import logging
import re
import xml.etree.ElementTree as ET
from abc import ABC, abstractmethod
from collections.abc import AsyncIterator, Awaitable, Callable, Mapping, Sequence
from contextlib import asynccontextmanager
from decimal import Decimal, InvalidOperation
from typing import ClassVar
from urllib.parse import parse_qs, quote, urlsplit, urlunsplit

import httpx

from app.shop.dto import NetworkKey, RawOffer, StoreInfo

log = logging.getLogger(__name__)

DEFAULT_TIMEOUT = httpx.Timeout(30.0, connect=10.0)
RETRIES = 3
BACKOFF_BASE_S = 0.5

# Потолок одного снятия по байтам (security 21.09, L-2). Файл Finn Flare — десятки МБ, каталог
# Zarina постранично — единицы МБ; 256 МБ это «сеть отдаёт бесконечный поток», а не большой фид.
# Без потолка такой ответ держал бы задачу до `SYNC_JOB_TIMEOUT_SEC` и растил дерево в памяти.
MAX_FEED_BYTES = 256 * 1024 * 1024

SleepFn = Callable[[float], Awaitable[None]]

# Ключи сетей, которые живут В QUERY (так было у GdeSlon, выпилен 29.09; маскировку держим для
# любой следующей сети с ключом в адресе: `_gs_at` / `api_token`). httpx на INFO печатает
# полный URL запроса; центральный `_RedactSecrets` (logging_setup) маскирует только значения из
# `Settings`, а этот слой получает секреты в конструктор и от имени поля в конфиге не зависит —
# поэтому маскируем по имени параметра, вторым рубежом.
_QUERY_SECRET_RE = re.compile(r"((?:^|[?&])(?:_gs_at|api_token)=)[^&\s\"'#]+")


class _MaskQuerySecrets(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        try:
            rendered = record.getMessage()
        except Exception:  # noqa: S110 — чужая запись с битым форматом: не наша забота
            return True
        if _QUERY_SECRET_RE.search(rendered):
            record.msg = _QUERY_SECRET_RE.sub(r"\1***", rendered)
            record.args = ()
        return True


_httpx_mask_installed = False


def ensure_httpx_query_mask() -> None:
    """Повесить маску на логгер `httpx` один раз на процесс (идемпотентно)."""
    global _httpx_mask_installed
    if _httpx_mask_installed:
        return
    logging.getLogger("httpx").addFilter(_MaskQuerySecrets())
    _httpx_mask_installed = True


class NetworkError(Exception):
    """Сбой сети/HTTP после ретраев или 4xx без ретраев. `url` уже без query (см. докстринг
    модуля)."""

    def __init__(self, message: str, *, url: str | None = None, status: int | None = None) -> None:
        super().__init__(message)
        self.url = url
        self.status = status


def redact_url(url: str | httpx.URL) -> str:
    """URL без query и fragment: там живут ключи сетей с токеном в адресе. У Admitad ничего
    секретного, но правило одно на всех, чтобы не думать каждый раз."""
    parts = urlsplit(str(url))
    return urlunsplit((parts.scheme, parts.netloc, parts.path, "", ""))


def query_param(url: str, name: str) -> str | None:
    """Первое значение параметра query, None если нет. Нужен для `erid` из партнёрской ссылки."""
    try:
        values = parse_qs(urlsplit(url).query).get(name)
    except ValueError:
        return None
    return values[0] if values else None


def append_query(url: str, name: str, value: str) -> str:
    """Дописать `name=value` к query, не трогая остальное (erid, ulp у Admitad уже в ссылке)."""
    sep = "&" if urlsplit(url).query else "?"
    return f"{url}{sep}{name}={quote(value, safe='')}"


# Формат цены ДО перевода в число (security 24.09, M-2): до миллиарда рублей, дробная часть до
# шести знаков. Экспонента («1e1000000» — минуты CPU на `to_integral_value`, а снятие идёт на
# основном воркере синхронно), «Infinity»/«NaN» (`OverflowError`/`ValueError` на `int`) и знак
# сюда не проходят вообще. Длина входа тоже ограничена: регэкспу не за что зацепиться квадратично.
_MONEY_RE = re.compile(r"\d{1,9}(?:\.\d{1,6})?")
_MONEY_MAX_LEN = 64


def parse_money(text: str | None) -> int | None:
    """Цена фида → целые рубли (в проекте все цены целые). «1499», «1499.00», «1 499» → 1499.

    Кривая цена — None, то есть кривой оффер (адаптер его пропускает), а не упавшее снятие всего
    магазина. Ноль и отрицательные — тоже кривые: бесплатный товар в партнёрском фиде это ошибка
    выгрузки, а не акция."""
    if text is None or len(text) > _MONEY_MAX_LEN:
        return None
    cleaned = text.replace("\xa0", "").replace(" ", "").replace(",", ".").strip()
    if not _MONEY_RE.fullmatch(cleaned):
        return None
    try:
        value = int(Decimal(cleaned).to_integral_value())
    except (InvalidOperation, ValueError, OverflowError):
        return None
    return value if value > 0 else None


def parse_int(text: str | None) -> int | None:
    if text is None:
        return None
    try:
        return int(text.strip())
    except ValueError:
        return None


def parse_bool(text: str | None, *, default: bool = True) -> bool:
    if text is None:
        return default
    return text.strip().lower() in {"true", "1", "yes"}


class HttpSession:
    """Тонкая обёртка над `httpx.AsyncClient`: таймауты, 3 ретрая с экспоненциальным backoff на
    5xx / таймаут / обрыв соединения, без ретраев на 4xx. Клиент можно подать снаружи
    (тесты: `httpx.MockTransport`; прод: один клиент на снятие)."""

    def __init__(
        self,
        client: httpx.AsyncClient | None = None,
        *,
        retries: int = RETRIES,
        backoff_base_s: float = BACKOFF_BASE_S,
        sleep: SleepFn = asyncio.sleep,
    ) -> None:
        self._client = client
        self._own_client = client is None
        self._retries = retries
        self._backoff = backoff_base_s
        self._sleep = sleep
        ensure_httpx_query_mask()

    @property
    def client(self) -> httpx.AsyncClient:
        if self._client is None:
            self._client = httpx.AsyncClient(timeout=DEFAULT_TIMEOUT, follow_redirects=True)
        return self._client

    async def aclose(self) -> None:
        if self._own_client and self._client is not None:
            await self._client.aclose()
            self._client = None

    async def request(
        self,
        method: str,
        url: str,
        *,
        params: Mapping[str, str] | None = None,
        headers: Mapping[str, str] | None = None,
        data: Mapping[str, str] | None = None,
    ) -> httpx.Response:
        """Запрос с ретраями. Возвращает только 2xx; всё остальное — `NetworkError`."""
        safe_url = redact_url(url)
        last_error: str = "unknown"
        for attempt in range(1, self._retries + 1):
            try:
                resp = await self.client.request(
                    method, url, params=params, headers=headers, data=data
                )
            except (httpx.TimeoutException, httpx.TransportError) as exc:
                last_error = type(exc).__name__
                log.warning(
                    "shop.network transport error %s on %s %s (attempt %d/%d)",
                    last_error,
                    method,
                    safe_url,
                    attempt,
                    self._retries,
                )
            else:
                if resp.is_success:
                    return resp
                if 500 <= resp.status_code < 600:
                    last_error = f"HTTP {resp.status_code}"
                    log.warning(
                        "shop.network %s on %s %s (attempt %d/%d)",
                        last_error,
                        method,
                        safe_url,
                        attempt,
                        self._retries,
                    )
                else:
                    raise NetworkError(
                        f"{method} {safe_url} -> HTTP {resp.status_code}",
                        url=safe_url,
                        status=resp.status_code,
                    ) from None
            if attempt < self._retries:
                await self._sleep(self._backoff * (2 ** (attempt - 1)))
        raise NetworkError(
            f"{method} {safe_url} failed after {self._retries} attempts: {last_error}",
            url=safe_url,
        ) from None

    @asynccontextmanager
    async def stream(
        self,
        method: str,
        url: str,
        *,
        params: Mapping[str, str] | None = None,
        headers: Mapping[str, str] | None = None,
    ) -> AsyncIterator[httpx.Response]:
        """Потоковый GET (файл фида Admitad, ~3 МБ). Ретраи только на установление соединения и
        статус: обрыв посреди потока возобновить нельзя, он уходит наверх `NetworkError`."""
        safe_url = redact_url(url)
        last_error: str = "unknown"
        for attempt in range(1, self._retries + 1):
            try:
                req = self.client.build_request(method, url, params=params, headers=headers)
                resp = await self.client.send(req, stream=True)
            except (httpx.TimeoutException, httpx.TransportError) as exc:
                last_error = type(exc).__name__
                log.warning(
                    "shop.network transport error %s on stream %s (attempt %d/%d)",
                    last_error,
                    safe_url,
                    attempt,
                    self._retries,
                )
            else:
                if resp.is_success:
                    try:
                        yield resp
                    except (httpx.TimeoutException, httpx.TransportError) as exc:
                        raise NetworkError(
                            f"stream {safe_url} broke mid-way: {type(exc).__name__}",
                            url=safe_url,
                        ) from None
                    finally:
                        await resp.aclose()
                    return
                await resp.aclose()
                if 500 <= resp.status_code < 600:
                    last_error = f"HTTP {resp.status_code}"
                    log.warning(
                        "shop.network %s on stream %s (attempt %d/%d)",
                        last_error,
                        safe_url,
                        attempt,
                        self._retries,
                    )
                else:
                    raise NetworkError(
                        f"stream {safe_url} -> HTTP {resp.status_code}",
                        url=safe_url,
                        status=resp.status_code,
                    ) from None
            if attempt < self._retries:
                await self._sleep(self._backoff * (2 ** (attempt - 1)))
        raise NetworkError(
            f"stream {safe_url} failed after {self._retries} attempts: {last_error}",
            url=safe_url,
        ) from None


class YmlStream:
    """Потоковый разбор YML (`yml_catalog/shop/{categories, offers}`) через `XMLPullParser`:
    файл в 3 МБ не собирается в дерево целиком, каждый `<offer>` отдаётся по завершении и
    очищается. Дерево `categories` и `info` копятся по ходу: в YML они
    идут ДО офферов, к первому `<offer>` путь узла уже собирается.

    Источник — партнёрские сети по договору, не пользовательский ввод; expat ≥ 2.4 держит защиту
    от billion laughs включённой по умолчанию, отдельного defusedxml в зависимостях нет."""

    def __init__(self) -> None:
        self._parser = ET.XMLPullParser(events=("start", "end"))
        self.categories: dict[str, tuple[str, str | None]] = {}  # id → (name, parent_id)
        self.info: dict[str, str] = {}
        self._depth_stack: list[str] = []

    def feed(self, chunk: bytes) -> list[ET.Element]:
        """Скормить кусок байтов, вернуть завершённые `<offer>` (уже отвязанные от дерева)."""
        self._parser.feed(chunk)
        return self._drain()

    def close(self) -> list[ET.Element]:
        self._parser.close()
        return self._drain()

    def _drain(self) -> list[ET.Element]:
        offers: list[ET.Element] = []
        for item in self._parser.read_events():
            # typeshed: union кортежей под все виды событий; нам нужны только (start|end, Element)
            event = item[0]
            elem = item[1] if len(item) > 1 else None
            if not isinstance(elem, ET.Element):
                continue
            tag = _local(elem.tag)
            if event == "start":
                self._depth_stack.append(tag)
                continue
            self._depth_stack.pop()
            if tag == "offer":
                offers.append(elem)
            elif tag == "category":
                cid = elem.get("id")
                if cid:
                    self.categories[cid] = ((elem.text or "").strip(), elem.get("parentId"))
                elem.clear()
            elif "info" in self._depth_stack and tag != "info":
                self.info[tag] = (elem.text or "").strip()
        return offers

    def category_path(self, category_id: str | None) -> tuple[str, ...]:
        """Имена узлов от корня к листу; неизвестный id → пустой кортеж. Защита от цикла в
        parentId — ограничение глубины."""
        path: list[str] = []
        cur = category_id
        seen: set[str] = set()
        while cur and cur in self.categories and cur not in seen:
            seen.add(cur)
            name, parent = self.categories[cur]
            path.append(name)
            cur = parent
        return tuple(reversed(path))


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


async def iter_yml_offers(
    chunks: AsyncIterator[bytes],
    stream: YmlStream,
    *,
    source: str,
    max_bytes: int = MAX_FEED_BYTES,
) -> AsyncIterator[ET.Element]:
    """Пройти по байтам, отдавая `<offer>` по мере готовности. `stream` подаётся снаружи, чтобы
    вызывающий видел `categories`/`info` после прохода. Битый XML (HTML-заглушка сети с кодом
    200) — `NetworkError`, `source` уже без query. Поток длиннее `max_bytes` — тоже `NetworkError`
    (L-2): снятие одного магазина не должно висеть до таймаута задачи."""
    read = 0
    try:
        async for chunk in chunks:
            read += len(chunk)
            if read > max_bytes:
                raise NetworkError(
                    f"feed from {source} exceeds {max_bytes} bytes, aborted", url=source
                )
            for offer in stream.feed(chunk):
                yield offer
        for offer in stream.close():
            yield offer
    except ET.ParseError as exc:
        raise NetworkError(f"malformed XML from {source}: {exc}", url=source) from None


def offer_params(elem: ET.Element) -> tuple[dict[str, list[str]], dict[str, str]]:
    """`<param name=… rgb=…>` → ({name: [values]}, {extra attrs, e.g. color_rgb})."""
    params: dict[str, list[str]] = {}
    extra: dict[str, str] = {}
    for p in elem.findall("param"):
        name = (p.get("name") or "").strip()
        value = (p.text or "").strip()
        if not name or not value:
            continue
        params.setdefault(name, []).append(value)
        rgb = p.get("rgb")
        if rgb and name.lower() == "цвет" and "color_rgb" not in extra:
            extra["color_rgb"] = rgb.strip()
    return params, extra


class NetworkAdapter(ABC):
    """Контракт сети: снять каталог магазина и снять карточку магазина. Секреты приходят в
    конструктор, в `settings` адаптер не лезет.

    Подстановки subid здесь НЕТ намеренно (INFO-15 гейта 21.09): ссылка собирается в момент
    клика, в `shop_service.build_out_url`, где есть и сеть товара, и хэш сессии. Второй такой
    же метод на адаптере никто не звал, а правило, записанное в двух местах, разъезжается молча.
    """

    key: ClassVar[NetworkKey]

    @abstractmethod
    def fetch_catalog(
        self, store_external_id: str, *, feeds: Sequence[str] | None = None
    ) -> AsyncIterator[RawOffer]:
        """Async-генератор сырых офферов магазина. `feeds` — выбор фидов программы
        (`StoreConnector.feed_names`): None — основной фид сети, имена — фиды с такими именами,
        `dto.ALL_FEEDS` — все."""

    @abstractmethod
    async def fetch_store(self, store_external_id: str) -> StoreInfo: ...

    async def aclose(self) -> None:
        """Закрыть свой HTTP-клиент; адаптеры с клиентом переопределяют."""
        return None
