"""GdeSlon (ООО «Рафинад»): ключ `_gs_at` в query, магазины из `users/shops.xml`, каталог
постраничным поиском `search.xml?m=<mid>&l=100&p=N` (разбор — `18-gdeslon-zarina.md`).

Файла-фида у сети нет; `param` в офферах нет (ни размеров, ни материала), одно фото.
`url` уже партнёрская (`…/cm/<key>/?mid=&goto=<url>&erid=`), конечный адрес магазина в
`destination-url-do-not-send-traffic`. Пометка «Реклама» готовым текстом в `tagging_ads/info`.

TODO(shop): имя query-параметра SubID у сети не документировано; до ответа поддержки ссылка
уходит как есть, без subid (18-gdeslon-zarina.md §5). Место подстановки одно —
`shop_service.build_out_url`, там же и лежит это правило.
"""

from __future__ import annotations

import asyncio
import logging
import re
import xml.etree.ElementTree as ET
from collections.abc import AsyncIterator
from typing import ClassVar

import httpx

from app.shop.dto import NetworkKey, RawOffer, StoreInfo, StoreTariff
from app.shop.networks.base import (
    MAX_FEED_BYTES,
    HttpSession,
    NetworkAdapter,
    NetworkError,
    SleepFn,
    YmlStream,
    parse_bool,
    parse_money,
    query_param,
)

log = logging.getLogger(__name__)

API_BASE = "https://www.gdeslon.ru"
PAGE_SIZE = 100
PAGE_PAUSE_S = 0.3
MAX_PAGES = 500  # 50 000 офферов; у Zarina 15 страниц, потолок только от зацикливания

# «… ИНН 0000000000, https://… erid 2SDnjXXXXXX» → erid; ИНН 10/12 цифр; рекламодатель до ИНН.
_ERID_RE = re.compile(r"\berid\s*:?\s*([A-Za-z0-9]+)")
_ADVERTISER_RE = re.compile(r"Рекламодатель\s+(.+?)\s*,?\s+ИНН\s*:?\s*(\d{10,12})", re.IGNORECASE)


def parse_erid(text: str | None) -> str | None:
    if not text:
        return None
    m = _ERID_RE.search(text)
    return m.group(1) if m else None


def parse_advertiser(text: str | None) -> tuple[str | None, str | None]:
    if not text:
        return None, None
    m = _ADVERTISER_RE.search(text)
    if not m:
        return None, None
    return m.group(1).strip().rstrip(",") or None, m.group(2)


class GdeSlonAdapter(NetworkAdapter):
    key: ClassVar[NetworkKey] = "gdeslon"

    def __init__(
        self,
        api_token: str,
        *,
        client: httpx.AsyncClient | None = None,
        api_base: str = API_BASE,
        page_size: int = PAGE_SIZE,
        page_pause_s: float = PAGE_PAUSE_S,
        sleep: SleepFn = asyncio.sleep,
        session: HttpSession | None = None,
    ) -> None:
        self._token = api_token
        self._api_base = api_base.rstrip("/")
        self._page_size = page_size
        self._page_pause = page_pause_s
        self._sleep = sleep
        self._http = session or HttpSession(client, sleep=sleep)

    async def aclose(self) -> None:
        await self._http.aclose()

    # ── store ────────────────────────────────────────────────────────────────────────────────
    async def fetch_store(self, store_external_id: str) -> StoreInfo:
        resp = await self._http.request(
            "GET",
            f"{self._api_base}/api/users/shops.xml",
            params={"api_token": self._token},
        )
        root = parse_xml(resp.content)
        for shop in root.iter("shop"):
            if (shop.findtext("id") or "").strip() == str(store_external_id):
                return self.parse_shop(shop)
        raise NetworkError(f"gdeslon: shop {store_external_id} not in users/shops.xml")

    @staticmethod
    def parse_shop(shop: ET.Element) -> StoreInfo:
        ad_mark = (shop.findtext("tagging_ads") or "").strip() or None
        affiliate = (shop.findtext("affiliate-link") or "").strip()
        legal_name, inn = parse_advertiser(ad_mark)
        tariffs = [
            StoreTariff(
                id=(t.get("id") or "").strip(),
                title=(t.get("title") or "").strip(),
                rate_type=(t.get("rate_type") or "").strip() or None,
                rate=(t.text or "").strip(),
            )
            for t in shop.findall("tariffs/tariff")
        ]
        return StoreInfo(
            external_id=(shop.findtext("id") or "").strip(),
            name=(shop.findtext("name") or "").strip(),
            legal_name=legal_name,
            inn=inn,
            site_url=(shop.findtext("url") or "").strip() or None,
            logo_url=(shop.findtext("logo-file-name") or "").strip() or None,
            ad_mark_text=ad_mark,
            erid_default=query_param(affiliate, "erid") or parse_erid(ad_mark),
            tariffs=tariffs,
            kind=(shop.findtext("kind") or "").strip() or None,
        )

    # ── catalog ──────────────────────────────────────────────────────────────────────────────
    async def fetch_catalog(self, store_external_id: str) -> AsyncIterator[RawOffer]:
        """Листает `search.xml` до пустой страницы или до `info/documents_number`; между
        страницами пауза, чтобы не долбить поиск сети. Сумма байт страниц ограничена
        `MAX_FEED_BYTES` (L-2): сеть, отдающая бесконечный поиск, не должна держать задачу до
        `SYNC_JOB_TIMEOUT_SEC`."""
        fetched = 0
        read_bytes = 0
        total: int | None = None
        for page in range(1, MAX_PAGES + 1):
            if page > 1:
                await self._sleep(self._page_pause)
            resp = await self._http.request(
                "GET",
                f"{self._api_base}/api/search.xml",
                params={
                    "m": str(store_external_id),
                    "l": str(self._page_size),
                    "p": str(page),
                    "_gs_at": self._token,
                },
            )
            read_bytes += len(resp.content)
            if read_bytes > MAX_FEED_BYTES:
                raise NetworkError(
                    f"gdeslon: catalog {store_external_id} exceeds {MAX_FEED_BYTES} bytes, aborted",
                    url=f"{self._api_base}/api/search.xml",
                )
            stream = YmlStream()
            try:
                offers = stream.feed(resp.content) + stream.close()
            except ET.ParseError as exc:
                raise NetworkError(
                    f"gdeslon: malformed XML on search page {page}: {exc}",
                    url=f"{self._api_base}/api/search.xml",
                ) from None
            if total is None:
                total = _int_or_none(stream.info.get("documents_number"))
            if not offers:
                break
            for elem in offers:
                raw = self.parse_offer(elem)
                elem.clear()
                if raw is not None:
                    yield raw
            fetched += len(offers)
            if total is not None and fetched >= total:
                break
            if len(offers) < self._page_size:
                break
        else:
            log.warning(
                "gdeslon: catalog %s hit MAX_PAGES=%d (fetched %d, documents_number=%s)",
                store_external_id,
                MAX_PAGES,
                fetched,
                total,
            )

    @staticmethod
    def parse_offer(elem: ET.Element) -> RawOffer | None:
        offer_id = elem.get("id")
        url = (elem.findtext("url") or "").strip()
        price = parse_money(elem.findtext("price"))
        if not offer_id or not url or price is None:
            log.debug("gdeslon offer skipped: no id/url/price (id=%s)", offer_id)
            return None
        tagging = (elem.findtext("tagging_ads/info") or "").strip()
        attrs: dict[str, str] = {}
        for src, key in (
            ("article", "article"),
            ("merchant_id", "merchant_id"),
        ):
            value = (elem.get(src) or "").strip()
            if value:
                attrs[key] = value
        for tag, key in (
            ("original_picture", "original_picture"),
            ("thumbnail", "thumbnail"),
            ("description", "description"),
        ):
            value = (elem.findtext(tag) or "").strip()
            if value:
                attrs[key] = value
        if tagging:
            attrs["tagging_ads"] = tagging
        picture = (elem.findtext("picture") or "").strip()
        category_id = (elem.get("gs_category_id") or "").strip() or None
        return RawOffer(
            id=str(offer_id),
            group_key=attrs.get("article"),
            title=(elem.findtext("name") or "").strip(),
            price=price,
            old_price=parse_money(elem.findtext("oldprice")),
            pictures=[picture] if picture else [],
            url=url,
            destination_url=(elem.findtext("destination-url-do-not-send-traffic") or "").strip()
            or None,
            category_id=category_id,
            category_path=(),
            params={},
            attrs=attrs,
            vendor=(elem.findtext("vendor") or "").strip() or None,
            erid=parse_erid(tagging) or query_param(url, "erid"),
            available=parse_bool(elem.get("available")),
            stock=None,
        )

def parse_xml(data: bytes) -> ET.Element:
    """Разобрать небольшой XML целиком тем же pull-парсером, что и потоковый YML (без
    `ET.fromstring`: один путь разбора на весь слой, тот же expat с защитой от entity-бомб)."""
    parser = ET.XMLPullParser(events=("end",))
    try:
        parser.feed(data)
        parser.close()
    except ET.ParseError as exc:
        raise NetworkError(f"gdeslon: malformed XML: {exc}") from None
    root: ET.Element | None = None
    for item in parser.read_events():
        elem = item[1] if len(item) > 1 else None
        if isinstance(elem, ET.Element):
            root = elem  # последнее событие end — корень
    if root is None:
        raise NetworkError("gdeslon: empty XML response")
    return root


def _int_or_none(text: str | None) -> int | None:
    if text is None:
        return None
    try:
        return int(text)
    except ValueError:
        return None
