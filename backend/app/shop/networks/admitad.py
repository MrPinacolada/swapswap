"""Admitad: OAuth2 client_credentials, карточка программы, файл YML по `products_xml_link`.

Разбор фида — `10-feed-first-store.md`: SKU = размер (`offer id`), модель = `group_id`,
`param` Цвет (с rgb) / Размер / Материал × N / Пол / Сезон, дерево `categories` с корнями
Женщинам / Мужчинам. `url` уже партнёрская с `erid` в query; subid дописывается в момент клика
(`shop_service.build_out_url`), не здесь.
"""

from __future__ import annotations

import base64
import logging
import re
import time
import xml.etree.ElementTree as ET
from collections.abc import AsyncIterator, Sequence
from typing import Any, ClassVar

import httpx

from app.shop.dto import ALL_FEEDS, NetworkKey, RawOffer, StoreInfo
from app.shop.networks.base import (
    HttpSession,
    NetworkAdapter,
    NetworkError,
    YmlStream,
    iter_yml_offers,
    offer_params,
    parse_bool,
    parse_int,
    parse_money,
    query_param,
    redact_url,
)

log = logging.getLogger(__name__)

API_BASE = "https://api.admitad.com"
TOKEN_URL = f"{API_BASE}/token/"
SCOPES = "public_data websites advcampaigns advcampaigns_for_website deeplink_generator"
TOKEN_SAFETY_MARGIN_S = 60

# «ООО "ФФ СТАЙЛ", ИНН: 7724660935» → (legal_name, inn). ИНН 10 (юрлицо) или 12 (ИП) цифр.
_INN_RE = re.compile(r"ИНН\s*:?\s*(\d{10,12})", re.IGNORECASE)
_SPACES_RE = re.compile(r"\s+")


def parse_legal_info(text: str | None) -> tuple[str | None, str | None]:
    if not text:
        return None, None
    m = _INN_RE.search(text)
    if not m:
        return text.strip() or None, None
    legal = text[: m.start()].strip().rstrip(",;").strip()
    return legal or None, m.group(1)


class AdmitadAdapter(NetworkAdapter):
    key: ClassVar[NetworkKey] = "admitad"

    def __init__(
        self,
        client_id: str,
        client_secret: str,
        website_id: str,
        *,
        client: httpx.AsyncClient | None = None,
        api_base: str = API_BASE,
        token_url: str = TOKEN_URL,
        session: HttpSession | None = None,
    ) -> None:
        self._client_id = client_id
        self._client_secret = client_secret
        self._website_id = website_id
        self._api_base = api_base.rstrip("/")
        self._token_url = token_url
        self._http = session or HttpSession(client)
        self._token: str | None = None
        self._token_expires_at: float = 0.0

    async def aclose(self) -> None:
        await self._http.aclose()

    # ── auth ─────────────────────────────────────────────────────────────────────────────────
    async def _access_token(self) -> str:
        """Токен кэшируется до истечения минус запас; секрет уходит только в Basic-заголовок."""
        if self._token and time.monotonic() < self._token_expires_at:
            return self._token
        basic = base64.b64encode(f"{self._client_id}:{self._client_secret}".encode()).decode()
        resp = await self._http.request(
            "POST",
            self._token_url,
            headers={"Authorization": f"Basic {basic}"},
            data={
                "grant_type": "client_credentials",
                "client_id": self._client_id,
                "scope": SCOPES,
            },
        )
        payload = _json(resp)
        token = payload.get("access_token")
        if not isinstance(token, str) or not token:
            raise NetworkError("admitad token response without access_token", url=self._token_url)
        expires_in = payload.get("expires_in")
        ttl = float(expires_in) if isinstance(expires_in, int | float) else 3600.0
        self._token = token
        self._token_expires_at = time.monotonic() + max(ttl - TOKEN_SAFETY_MARGIN_S, 30.0)
        return token

    async def _api_get(self, path: str) -> dict[str, Any]:
        token = await self._access_token()
        resp = await self._http.request(
            "GET",
            f"{self._api_base}{path}",
            headers={"Authorization": f"Bearer {token}"},
        )
        return _json(resp)

    # ── store ────────────────────────────────────────────────────────────────────────────────
    async def _campaign(self, store_external_id: str) -> dict[str, Any]:
        return await self._api_get(f"/advcampaigns/{store_external_id}/website/{self._website_id}/")

    async def fetch_store(self, store_external_id: str) -> StoreInfo:
        data = await self._campaign(store_external_id)
        legal_name, inn = parse_legal_info(_str(data.get("advertiser_legal_info")))
        return StoreInfo(
            external_id=str(data.get("id") or store_external_id),
            name=_str(data.get("name")) or store_external_id,
            legal_name=legal_name,
            inn=inn,
            site_url=_str(data.get("site_url")),
            logo_url=_str(data.get("image")),
            ad_mark_text=None,
            erid_default=None,
            tariffs=[],
            kind=None,
        )

    # ── catalog ──────────────────────────────────────────────────────────────────────────────
    async def fetch_catalog(
        self, store_external_id: str, *, feeds: Sequence[str] | None = None
    ) -> AsyncIterator[RawOffer]:
        """Офферы магазина. `feeds` — какие фиды программы читать (`StoreConnector.feed_names`):
        None — `products_xml_link`; имена — фиды из `feeds_info` с такими именами, по порядку
        имён; `ALL_FEEDS` — все фиды `feeds_info`. Фиды читаются друг за другом, повторы офферов
        между ними склеивает `sync.build_products`."""
        data = await self._campaign(store_external_id)
        for xml_link in feed_links(store_external_id, data, feeds):
            async for offer in self.iter_feed(xml_link):
                yield offer

    async def iter_feed(self, xml_url: str) -> AsyncIterator[RawOffer]:
        """Потоково скачать YML и отдать офферы. Вынесено отдельно, чтобы тесты и ручной прогон
        могли подать ссылку на файл напрямую, минуя карточку программы."""
        stream = YmlStream()
        async with self._http.stream("GET", xml_url) as resp:
            offers = iter_yml_offers(resp.aiter_bytes(), stream, source=redact_url(xml_url))
            async for elem in offers:
                raw = self.parse_offer(elem, stream)
                elem.clear()
                if raw is not None:
                    yield raw

    @staticmethod
    def parse_offer(elem: ET.Element, stream: YmlStream) -> RawOffer | None:
        offer_id = elem.get("id")
        url = (elem.findtext("url") or "").strip()
        price = parse_money(elem.findtext("price"))
        if not offer_id or not url or price is None:
            log.debug("admitad offer skipped: no id/url/price (id=%s)", offer_id)
            return None
        params, extra = offer_params(elem)
        category_id = (elem.findtext("categoryId") or "").strip() or None
        model = (elem.findtext("model") or "").strip()
        name = (elem.findtext("name") or "").strip()
        title = model or name
        attrs = dict(extra)
        # `<name>` рядом с `<model>`: у большинства магазинов это одно и то же (или `name` пусто),
        # но у SELA `<model>` — артикул («SL6806011536»), а человеческое название лежит в
        # `<name>`. Заголовок остаётся прежним (`model or name`), чтобы не менять карточки
        # остальных магазинов; коннектор, которому нужен `<name>`, берёт его из `attrs`.
        if name and name != title:
            attrs["name"] = name
        for tag, key in (("vendorCode", "vendor_code"), ("market_category", "market_category")):
            value = (elem.findtext(tag) or "").strip()
            if value:
                attrs[key] = value
        stock = parse_int(elem.findtext("count"))
        available = parse_bool(elem.get("available")) and (stock is None or stock > 0)
        description = (elem.findtext("description") or "").strip() or None
        return RawOffer(
            id=str(offer_id),
            group_key=(elem.get("group_id") or "").strip() or None,
            title=title,
            price=price,
            old_price=parse_money(elem.findtext("oldprice")),
            pictures=[p.text.strip() for p in elem.findall("picture") if p.text and p.text.strip()],
            url=url,
            destination_url=_ulp(url),
            category_id=category_id,
            category_path=stream.category_path(category_id),
            params=params,
            attrs=attrs,
            vendor=(elem.findtext("vendor") or "").strip() or None,
            erid=query_param(url, "erid"),
            available=available,
            stock=stock,
            description=description,
        )


def feed_name_key(name: str) -> str:
    """Имя фида для сравнения: «Москва и МО» = «москва и  мо» = «МОСКВА И МО»."""
    return _SPACES_RE.sub(" ", name.strip().lower().replace("ё", "е"))


def feed_links(
    store_external_id: str, campaign: dict[str, Any], feeds: Sequence[str] | None
) -> list[str]:
    """Ссылки на YML по выбору коннектора (см. `fetch_catalog`). Нечего читать — `NetworkError`:
    снятие не должно молча взять другой регион или пустоту. В тексте ошибки только имена фидов,
    ссылок нет (в них партнёрские параметры)."""
    if feeds is None:
        xml_link = _str(campaign.get("products_xml_link"))
        if not xml_link:
            raise NetworkError(
                f"admitad campaign {store_external_id} has no products_xml_link "
                "(программа не подключена или фид не выдан)"
            )
        return [xml_link]
    if not feeds:
        raise NetworkError(f"admitad campaign {store_external_id}: empty feed selection")
    info = campaign.get("feeds_info")
    entries = [e for e in info if isinstance(e, dict)] if isinstance(info, list) else []
    if not entries:
        raise NetworkError(
            f"admitad campaign {store_external_id} has no feeds_info "
            f"(коннектор ждёт фиды {list(feeds)})"
        )
    if tuple(feeds) == ALL_FEEDS:
        chosen = entries
    else:
        by_name: dict[str, dict[str, Any]] = {}
        for entry in entries:
            by_name.setdefault(feed_name_key(_str(entry.get("name")) or ""), entry)
        missing = [n for n in feeds if feed_name_key(n) not in by_name]
        if missing:
            known = [_str(e.get("name")) for e in entries]
            raise NetworkError(
                f"admitad campaign {store_external_id}: feeds {missing} not in feeds_info "
                f"(есть: {known})"
            )
        chosen = [by_name[feed_name_key(n)] for n in feeds]
    links: list[str] = []
    for entry in chosen:
        link = _str(entry.get("xml_link"))
        if not link:
            raise NetworkError(
                f"admitad campaign {store_external_id}: feed {_str(entry.get('name'))!r} "
                "has no xml_link"
            )
        if link not in links:
            links.append(link)
    return links


def _ulp(url: str) -> str | None:
    """`ulp=` в партнёрской ссылке Admitad — страница товара у магазина (уже url-decoded)."""
    return query_param(url, "ulp")


def _json(resp: httpx.Response) -> dict[str, Any]:
    try:
        payload = resp.json()
    except ValueError:
        raise NetworkError("admitad: non-JSON response", url=redact_url(resp.url)) from None
    if not isinstance(payload, dict):
        raise NetworkError("admitad: unexpected JSON shape", url=redact_url(resp.url))
    return payload


def _str(value: object) -> str | None:
    if isinstance(value, str):
        value = value.strip()
        return value or None
    return None
