"""SWAP Shop: адаптеры сетей и коннекторы магазинов на фикстурах реальных фидов (бренды заменены).

Сети нет: адаптеры ходят через `httpx.MockTransport`, который отдаёт файлы из
`tests/fixtures/shop/`. Секреты в тестах фейковые и в сообщения ошибок попадать не должны.
"""

from __future__ import annotations

import base64
import dataclasses
import re
import time
import xml.etree.ElementTree as ET
from collections.abc import AsyncIterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx
import pytest

from app.models.enums import ItemSize
from app.shop.connectors.admitad_2mood import Admitad2MoodConnector, ad_picture, waist_size
from app.shop.connectors.admitad_befree import AdmitadBefreeConnector
from app.shop.connectors.admitad_befree import full_size_picture as befree_full_size
from app.shop.connectors.admitad_ekonika import AdmitadEkonikaConnector, clean_title
from app.shop.connectors.admitad_ekonika import full_size_picture as ekonika_full_size
from app.shop.connectors.admitad_finn_flare import AdmitadFinnFlareConnector
from app.shop.connectors.admitad_gate31 import (
    AdmitadGate31Connector,
    jeans_size,
    product_slug,
    with_ru_params,
)
from app.shop.connectors.admitad_gloria_jeans import (
    AdmitadGloriaJeansConnector,
    clean_gloria_description,
    strip_brand,
    type_name,
)
from app.shop.connectors.admitad_gloria_jeans import full_size_picture as gloria_full_size
from app.shop.connectors.admitad_love_republic import (
    MAX_DESCRIPTION,
    AdmitadLoveRepublicConnector,
    clean_description,
)
from app.shop.connectors.admitad_ostin import AdmitadOstinConnector
from app.shop.connectors.admitad_sela import AdmitadSelaConnector, strip_footnote
from app.shop.connectors.admitad_sportmaster import AdmitadSportmasterConnector
from app.shop.connectors.admitad_thecultt import AdmitadTheCulttConnector, size_label
from app.shop.connectors.base import EXCLUDED_ATOMICS, StoreConnector
from app.shop.dto import ALL_FEEDS, NormalizedProduct, RawOffer
from app.shop.networks.admitad import AdmitadAdapter, feed_name_key, parse_legal_info
from app.shop.networks.base import (
    HttpSession,
    NetworkError,
    YmlStream,
    append_query,
    parse_money,
    redact_url,
)
from app.shop.registry import CONNECTORS, enabled_connectors, parse_disabled
from app.shop.sync import build_products

FIXTURES = Path(__file__).parent / "fixtures" / "shop"
ADMITAD_XML = (FIXTURES / "admitad_apparel.xml").read_bytes()
# Те же реальные фиды с заменёнными брендами: 78693 = магазин с детским (Ostin), 14725 = магазин
# с описаниями и без параметров (Love Republic).
MALL_XML = (FIXTURES / "admitad_mall.xml").read_bytes()
BOUTIQUE_XML = (FIXTURES / "admitad_boutique.xml").read_bytes()
# 14647 = магазин без дерева и без одежды в большинстве узлов (Спортмастер): ветка берётся из
# `param[Пол]`/`param[Возраст]`, незнакомый узел не импортируется.
SPORT_XML = (FIXTURES / "admitad_sport.xml").read_bytes()
# 144624 = ресейл люкса (The Cultt): плоское дерево из шести корней, английские названия «Бренд
# Модель», карточка = оффер, размер только у обуви («38,5» и «38.5» вперемешку).
CULTT_XML = (FIXTURES / "admitad_thecultt.xml").read_bytes()
# ЭКОНИКА (Admitad 8725), живой фид 26.09: 47 офферов по всем листам; бренд и магазин вымышленные
# (FIXTURE, *.example), описания нейтральные, параметры, цены, размеры и форма ссылок кадров живые.
EKONIKA_XML = (FIXTURES / "admitad_ekonika.xml").read_bytes()
# Gate31 (Admitad 22489), живой фид 28.09: 59 офферов-размеров на 39 страниц товара по всем
# узлам; бренд, магазин, ссылки и описания вымышленные, параметры, цены, размеры и пути кадров
# живые.
GATE31_XML = (FIXTURES / "admitad_gate31.xml").read_bytes()
# befree (Admitad 28532), живой фид 29.09: 38 офферов по узлам и случаям; бренд, магазин,
# ссылки и описания вымышленные, параметры, цены, дерево и пути кадров живые.
BEFREE_XML = (FIXTURES / "admitad_befree.xml").read_bytes()
# 2MOOD (Admitad 77078), живой фид 05.10: 60 офферов-размеров на 42 модели по узлам и случаям;
# бренд, магазин, ссылки и описания вымышленные, параметры, цены, дерево и пути кадров живые.
MOOD_XML = (FIXTURES / "admitad_2mood.xml").read_bytes()
# 6476 = магазин без единого `param` (SELA): заголовок из `<name>`, узел — подпуть без корня и
# пола с разрешением по префиксам, детская ветка переводом.
SELA_XML = (FIXTURES / "admitad_sela.xml").read_bytes()
# Gloria Jeans (Admitad 197406), региональный фид «москва и МО» от 06.10: 45 офферов по правилам;
# бренд, магазин, ссылки и описания вымышленные, дерево, параметры, цены и пути кадров живые.
GLORIA_XML = (FIXTURES / "admitad_gloria_jeans.xml").read_bytes()
# Другой регион той же программы (он же `products_xml_link`): один мужской оффер. Если снятие
# прочитает его вместо выбранного фида, в ленту не попадёт ничего.
GLORIA_OTHER_REGION_XML = (
    '<?xml version="1.0" encoding="utf-8"?><yml_catalog><shop><categories>'
    '<category id="5">Каталог</category><category id="1" parentId="5">Мужчины</category>'
    '</categories><offers><offer id="SIB-1" group_id="SIB" available="true">'
    "<categoryId>1</categoryId><name>Джинсы FIXTURE JEANS</name><price>999</price>"
    "<url>https://ad.admitad.example/g/sib/?erid=E</url></offer></offers></shop></yml_catalog>"
).encode()

CLIENT_ID = "test-client-id"
CLIENT_SECRET = "test-client-secret"  # noqa: S105 — фейк
# Ключ сети в query (так было у GdeSlon, выпилен 29.09): маскировка `networks/base` держится для
# любой следующей такой сети.
GS_TOKEN = "test-gs-token"  # noqa: S105 — фейк
WEBSITE_ID = "777"


async def _no_sleep(_: float) -> None:
    return None


class _Chunked(httpx.AsyncByteStream):
    """Отдаёт тело кусками, чтобы pull-парсер проверялся на границах чанков, а не одним куском."""

    def __init__(self, data: bytes, size: int = 3000) -> None:
        self._data = data
        self._size = size

    async def __aiter__(self) -> AsyncIterator[bytes]:
        for i in range(0, len(self._data), self._size):
            yield self._data[i : i + self._size]


# ── Admitad ──────────────────────────────────────────────────────────────────────────────────


def _admitad_transport(requests: list[httpx.Request]) -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        if request.url.path == "/token/":
            return httpx.Response(200, json={"access_token": "tok-abc", "expires_in": 604800})
        if request.url.path == f"/advcampaigns/115422/website/{WEBSITE_ID}/":
            assert request.headers["Authorization"] == "Bearer tok-abc"
            return httpx.Response(
                200,
                json={
                    "id": 115422,
                    "name": "Fixture Store",
                    "site_url": "https://fixture-store.example/",
                    "image": "https://cdn.example/logo.png",
                    "advertiser_legal_info": 'ООО "ФИКСТУРА СТАЙЛ", ИНН: 7724660935',
                    "products_xml_link": "https://export.example/feed.xml",
                },
            )
        if request.url.host == "export.example":
            return httpx.Response(200, stream=_Chunked(ADMITAD_XML))
        return httpx.Response(404, text="not found")

    return httpx.MockTransport(handler)


def _admitad_adapter(requests: list[httpx.Request]) -> AdmitadAdapter:
    client = httpx.AsyncClient(transport=_admitad_transport(requests))
    return AdmitadAdapter(CLIENT_ID, CLIENT_SECRET, WEBSITE_ID, client=client)


@pytest.fixture
async def admitad_offers() -> list[RawOffer]:
    adapter = _admitad_adapter([])
    try:
        return [o async for o in adapter.fetch_catalog("115422")]
    finally:
        await adapter.aclose()


def _feed_adapter(payload: bytes) -> AdmitadAdapter:
    """Адаптер, у которого любая программа отдаёт один и тот же файл фида: карточка программы
    нужна тестам коннектора только ради `products_xml_link`."""

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/token/":
            return httpx.Response(200, json={"access_token": "tok-abc", "expires_in": 600})
        if request.url.path.startswith("/advcampaigns/"):
            return httpx.Response(
                200,
                json={
                    "id": 1,
                    "name": "Fixture",
                    "products_xml_link": "https://export.example/feed.xml",
                },
            )
        return httpx.Response(200, stream=_Chunked(payload))

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    return AdmitadAdapter(CLIENT_ID, CLIENT_SECRET, WEBSITE_ID, client=client)


_NO_OVERRIDE: Any = object()


def _regional_adapter(
    feeds: dict[str, bytes],
    requests: list[httpx.Request] | None = None,
    *,
    feeds_info: Any = _NO_OVERRIDE,
) -> AdmitadAdapter:
    """Программа с несколькими фидами в `feeds_info` (Gloria Jeans: регионы). Фид i лежит по
    `https://export.example/feed-i.xml`; `products_xml_link` — первый фид, как у Admitad."""
    info = [
        {"name": name, "xml_link": f"https://export.example/feed-{i}.xml"}
        for i, name in enumerate(feeds)
    ]
    payloads = {f"/feed-{i}.xml": body for i, body in enumerate(feeds.values())}

    def handler(request: httpx.Request) -> httpx.Response:
        if requests is not None:
            requests.append(request)
        if request.url.path == "/token/":
            return httpx.Response(200, json={"access_token": "tok-abc", "expires_in": 600})
        if request.url.path.startswith("/advcampaigns/"):
            return httpx.Response(
                200,
                json={
                    "id": 197406,
                    "name": "Fixture",
                    "products_xml_link": info[0]["xml_link"] if info else None,
                    "feeds_info": info if feeds_info is _NO_OVERRIDE else feeds_info,
                },
            )
        body = payloads.get(request.url.path)
        if request.url.host == "export.example" and body is not None:
            return httpx.Response(200, stream=_Chunked(body))
        return httpx.Response(404, text="not found")

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    return AdmitadAdapter(CLIENT_ID, CLIENT_SECRET, WEBSITE_ID, client=client)


def _gloria_adapter(requests: list[httpx.Request] | None = None) -> AdmitadAdapter:
    """Как живая программа 197406: первым (и `products_xml_link`) идёт другой регион."""
    return _regional_adapter(
        {"фо сибириский": GLORIA_OTHER_REGION_XML, "москва и МО": GLORIA_XML}, requests
    )


@pytest.fixture
async def ostin_offers() -> list[RawOffer]:
    adapter = _feed_adapter(MALL_XML)
    try:
        return [o async for o in adapter.fetch_catalog("78693")]
    finally:
        await adapter.aclose()


@pytest.fixture
async def sport_offers() -> list[RawOffer]:
    adapter = _feed_adapter(SPORT_XML)
    try:
        return [o async for o in adapter.fetch_catalog("14647")]
    finally:
        await adapter.aclose()


@pytest.fixture
async def thecultt_offers() -> list[RawOffer]:
    adapter = _feed_adapter(CULTT_XML)
    try:
        return [o async for o in adapter.fetch_catalog("144624")]
    finally:
        await adapter.aclose()


@pytest.fixture
async def love_republic_offers() -> list[RawOffer]:
    adapter = _feed_adapter(BOUTIQUE_XML)
    try:
        return [o async for o in adapter.fetch_catalog("14725")]
    finally:
        await adapter.aclose()


@pytest.fixture
async def sela_offers() -> list[RawOffer]:
    adapter = _feed_adapter(SELA_XML)
    try:
        return [o async for o in adapter.fetch_catalog("6476")]
    finally:
        await adapter.aclose()


def test_admitad_parse_offer_keeps_name_beside_model() -> None:
    """`<model>` остаётся заголовком (как у всех магазинов до SELA), а `<name>`, если он есть и
    отличается, попадает в `attrs["name"]` — у SELA `<model>` это артикул."""
    stream = YmlStream()

    def offer(inner: str) -> RawOffer:
        xml = f'<offer id="1">{inner}<price>10</price><url>https://t.example/</url></offer>'
        raw = AdmitadAdapter.parse_offer(ET.fromstring(xml), stream)  # noqa: S314 — литерал теста
        assert raw is not None
        return raw

    both = offer("<model>SL6806011536</model><name>Широкие джинсовые шорты</name>")
    assert both.title == "SL6806011536"
    assert both.attrs["name"] == "Широкие джинсовые шорты"
    same = offer("<model>Худи оверсайз</model><name>Худи оверсайз</name>")
    assert same.title == "Худи оверсайз" and "name" not in same.attrs
    only_name = offer("<name>Худи оверсайз</name>")
    assert only_name.title == "Худи оверсайз" and "name" not in only_name.attrs
    only_model = offer("<model>Худи оверсайз</model>")
    assert only_model.title == "Худи оверсайз" and "name" not in only_model.attrs


def _fast(fn: Any, *args: Any, budget_s: float = 0.5) -> Any:
    started = time.perf_counter()
    result = fn(*args)
    elapsed = time.perf_counter() - started
    assert elapsed < budget_s, f"{fn.__name__} took {elapsed:.2f}s"
    return result


def test_parse_money_keeps_normal_prices() -> None:
    for text, expected in (
        ("1499", 1499),
        ("1499.00", 1499),
        ("1 499", 1499),
        ("1\xa0499,50", 1500),
        (" 2990 ", 2990),
        ("999999999", 999999999),
    ):
        assert parse_money(text) == expected, text
    assert parse_money(None) is None


def test_parse_money_rejects_hostile_and_nonsense_prices_fast() -> None:
    """Security 24.09, M-2: экспонента держала основной воркер минутами, «Infinity» роняла снятие
    магазина целиком `OverflowError`, отрицательная цена принималась. Всё это — кривой оффер."""
    for text in (
        "1e1000000",
        "1E9999999",
        "Infinity",
        "-Infinity",
        "NaN",
        "sNaN",
        "-5",
        "+5",
        "0",
        "0.00",
        "0.4",
        "",
        "   ",
        "1.2.3",
        "12abc",
        "1" * 10,
        "9" * 100_000,
        " " * 40_000 + "1",
    ):
        assert _fast(parse_money, text) is None, text[:40]


def test_admitad_offer_with_hostile_price_is_skipped_not_fatal() -> None:
    stream = YmlStream()
    for price in ("Infinity", "1e1000000", "-100", "0"):
        xml = f'<offer id="1"><price>{price}</price><url>https://t.example/</url></offer>'
        elem = ET.fromstring(xml)  # noqa: S314 — литерал теста
        assert _fast(AdmitadAdapter.parse_offer, elem, stream) is None, price
    # Кривая старая цена гасит только себя, оффер жив.
    xml = (
        '<offer id="1"><price>10</price><oldprice>Infinity</oldprice>'
        "<url>https://t.example/</url></offer>"
    )
    raw = AdmitadAdapter.parse_offer(ET.fromstring(xml), stream)  # noqa: S314 — литерал теста
    assert raw is not None and raw.price == 10 and raw.old_price is None


def test_sela_footnote_strip_is_linear_on_long_whitespace() -> None:
    """Security 24.09, M-2: ведущий `\\s*` шаблона сноски давал квадратичное время на длинной
    пробельной полосе (40k пробелов ≈ 5 с). Результат при этом не меняется."""
    assert _fast(strip_footnote, " " * 40_000).strip() == ""
    assert _fast(strip_footnote, "a" + " " * 40_000 + "b").startswith("a")
    assert _fast(strip_footnote, "*" + " " * 40_000 + "x") is not None
    assert _fast(strip_footnote, "* " * 20_000) is not None
    # Сноска на хвосте длинной полосы по-прежнему снимается вместе с пробелами перед ней.
    assert (
        _fast(strip_footnote, "Текст." + " " * 5_000 + "* Температурный режим приведен.")
        == "Текст."
    )


async def test_admitad_oauth_and_streamed_feed() -> None:
    requests: list[httpx.Request] = []
    adapter = _admitad_adapter(requests)
    try:
        offers = [o async for o in adapter.fetch_catalog("115422")]
        store = await adapter.fetch_store("115422")
    finally:
        await adapter.aclose()

    assert len(offers) == 64
    token_requests = [r for r in requests if r.url.path == "/token/"]
    assert len(token_requests) == 1, "токен кэшируется до истечения"
    basic = base64.b64encode(f"{CLIENT_ID}:{CLIENT_SECRET}".encode()).decode()
    assert token_requests[0].headers["Authorization"] == f"Basic {basic}"
    body = token_requests[0].content.decode()
    assert "grant_type=client_credentials" in body
    assert (
        "scope=public_data+websites+advcampaigns+advcampaigns_for_website+deeplink_generator"
        in body
    )

    first = offers[0]
    assert first.id == "6439001275485"
    assert first.group_key == "701343"
    assert first.category_id == "843"
    assert first.category_path == ("Женщинам", "Одежда", "Футболки и лонгсливы")
    assert first.params["Размер"] == ["XS"]
    assert first.params["Цвет"] == ["202 graphite"]
    assert first.attrs["color_rgb"] == "#A2A2A2"
    assert first.erid == "2bL9aMPo2e49hMef4piUWSWu7F"
    assert first.destination_url == (
        "https://fixture-store.example/catalog/zhenskie-futbolki/701343/2088/?SIZE=558"
    )
    assert first.stock == 25 and first.available is True
    assert len(first.pictures) == 10
    assert first.vendor == "FIXTURE"

    assert store.name == "Fixture Store"
    assert store.legal_name == 'ООО "ФИКСТУРА СТАЙЛ"'
    assert store.inn == "7724660935"
    assert store.logo_url == "https://cdn.example/logo.png"
    assert store.site_url == "https://fixture-store.example/"


def test_admitad_out_url_and_legal_parsing() -> None:
    # INFO-15 гейта 21.09: подстановка subid живёт в ОДНОМ месте — `shop_service.build_out_url`
    # (у адаптера был второй такой же метод, которого никто не звал).
    from app.models.enums import ShopNetwork
    from app.services.shop_service import build_out_url

    url = "https://track.example/g/abc/?erid=X1&ulp=https%3A%2F%2Fs.example%2Fp%2F1"
    assert build_out_url(ShopNetwork.ADMITAD, url, "sess-hash").endswith("&subid=sess-hash")
    assert build_out_url(ShopNetwork.ADMITAD, "https://track.example/g/abc/", "a b") == (
        "https://track.example/g/abc/?subid=a+b"
    )
    assert parse_legal_info('ООО "ФФ СТАЙЛ", ИНН: 7724660935') == ('ООО "ФФ СТАЙЛ"', "7724660935")
    assert parse_legal_info("ИП Иванова ИНН 772400000000") == ("ИП Иванова", "772400000000")
    assert parse_legal_info("Без ИНН") == ("Без ИНН", None)
    assert parse_legal_info(None) == (None, None)


async def test_http_session_retries_5xx_not_4xx_and_redacts_secrets() -> None:
    calls: list[str] = []
    sleeps: list[float] = []

    async def sleep(s: float) -> None:
        sleeps.append(s)

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.path)
        if request.url.path == "/flaky":
            return httpx.Response(503)
        if request.url.path == "/forbidden":
            return httpx.Response(403)
        return httpx.Response(200, text="ok")

    session = HttpSession(httpx.AsyncClient(transport=httpx.MockTransport(handler)), sleep=sleep)
    with pytest.raises(NetworkError) as exc:
        await session.request("GET", "https://api.example/flaky", params={"_gs_at": GS_TOKEN})
    assert calls.count("/flaky") == 3
    assert sleeps == [0.5, 1.0]
    assert GS_TOKEN not in str(exc.value)
    assert exc.value.url == "https://api.example/flaky"

    calls.clear()
    with pytest.raises(NetworkError) as exc:
        await session.request("GET", f"https://api.example/forbidden?_gs_at={GS_TOKEN}")
    assert calls == ["/forbidden"], "4xx без ретраев"
    assert exc.value.status == 403
    assert GS_TOKEN not in str(exc.value)
    await session.aclose()

    assert redact_url(f"https://x.example/p?_gs_at={GS_TOKEN}#f") == "https://x.example/p"
    assert (
        append_query("https://x.example/p?a=1", "subid", "z") == "https://x.example/p?a=1&subid=z"
    )


# ── Finn Flare (Admitad) ─────────────────────────────────────────────────────────────────────

FF_TREE: dict[str, tuple[str, ...]] = {
    "535": ("Женщинам", "Одежда", "Платья и сарафаны"),
    "1019": ("Женщинам", "Одежда", "Спортивная одежда"),
    "565": ("Женщинам", "Аксессуары", "Зонты"),
    "580": ("Женщинам", "Аксессуары", "Сумки и рюкзаки"),
    "1024": ("Женщинам", "Обувь", "Кеды и кроссовки"),
    "544": ("Женщинам", "Одежда", "Майки и топы"),
    "753": ("Женщинам", "Одежда", "Белье и пижамы"),
    "550": ("Женщинам", "Одежда", "Купальники"),
    "584": ("Мужчинам", "Одежда", "Джинсы"),
}


def _ff(
    offer_id: str,
    group: str,
    title: str,
    category_id: str,
    *,
    color: str = "200 black",
    size: str = "M",
    price: int = 1999,
    old_price: int | None = None,
    stock: int = 5,
) -> RawOffer:
    return RawOffer(
        id=offer_id,
        group_key=group,
        title=title,
        price=price,
        old_price=old_price,
        pictures=[f"https://cdn.example/{group}_{color[:3]}.jpg"],
        url=f"https://track.example/g/abc/?erid=E1&ulp=https%3A%2F%2Fs.example%2F{group}%3FSIZE%3D{size}",
        destination_url=f"https://s.example/{group}?SIZE={size}",
        category_id=category_id,
        category_path=FF_TREE[category_id],
        params={"Цвет": [color], "Размер": [size], "Материал": ["хлопок", "эластан"]},
        attrs={"color_rgb": "#000000"},
        vendor="FIXTURE",
        erid="E1",
        available=stock > 0,
        stock=stock,
    )


def _by_key(products: list[NormalizedProduct], prefix: str) -> list[NormalizedProduct]:
    return [p for p in products if p.external_key.startswith(prefix)]


def test_finn_flare_fixture_end_to_end(admitad_offers: list[RawOffer]) -> None:
    connector = CONNECTORS["admitad_finn_flare"]
    assert isinstance(connector, AdmitadFinnFlareConnector)
    products, report = build_products(connector, admitad_offers)

    # ветка: 7 мужских офферов отброшены до маппинга (D-0.19)
    assert report.offers_total == 64
    assert report.offers_dropped_branch == 7
    titles = {p.title for p in products}
    assert "Прямые брюки из футера" not in titles
    assert "Утепленная парка с капюшоном" not in titles
    assert all(p.attrs.branch == "women" for p in products)

    # исключения D-0.35 с причиной: узел «Термобелье», слово «носки»
    excluded = {p.title: p.exclusion_reason for p in products if p.exclusion_reason}
    assert excluded["Водолазка-термобелье"] == "excluded_node:Термобелье"
    assert excluded["Носки"] == "excluded_word:носки"
    assert excluded["Носки из хлопка с эластаном"] == "excluded_word:носки"
    assert report.cards_excluded == 5
    assert report.excluded_reasons == {"excluded_node:Термобелье": 1, "excluded_word:носки": 4}

    # карточка = group_id × цвет
    assert len(_by_key(products, "766884:")) == 2
    assert len(_by_key(products, "780827:")) == 4
    assert len(_by_key(products, "799401:")) == 3
    assert report.cards_total == 29
    assert report.cards_mapped == 24
    assert report.cards_unmapped == 0

    # SKU с размерами и остатками; джемпер → TOPS_SWEATERS; цена = min по SKU
    sweater = next(p for p in products if p.external_key == "766884:709 cornstalk")
    assert sweater.category_key == "TOPS_SWEATERS"
    assert sweater.group_key == "TOPS"
    assert sweater.has_sizes is True
    assert len(sweater.skus) == 6
    assert {s.size_label for s in sweater.skus} == {"XS", "S", "M", "L", "XL", "2XL"}
    by_label = {s.size_label: s for s in sweater.skus}
    assert by_label["M"].size is ItemSize.APPAREL_46
    assert by_label["2XL"].size is ItemSize.APPAREL_52
    assert all(isinstance(s.stock, int) and s.stock > 0 for s in sweater.skus)
    assert sweater.price == 4999
    assert sweater.old_price is None
    assert sweater.attrs.color == "709 cornstalk"
    assert sweater.attrs.color_rgb
    assert sweater.attrs.materials
    assert sweater.external_category_path == "Женщинам / Одежда / Джемперы, свитеры, кардиганы"
    assert sweater.erid == "2bL9aMPo2e49hMef4piUWSWu7F"
    assert "subid" not in sweater.out_url, "subid подставляется при клике, не при снятии"
    assert sweater.destination_url and sweater.destination_url.startswith(
        "https://fixture-store.example/"
    )

    # унисекс-футболка в женской ветке остаётся (по корню дерева, не по param[Пол])
    unisex = next(p for p in products if p.external_key == "701343:202 graphite")
    assert unisex.category_key == "TOPS_TSHIRTS"
    assert len(unisex.skus) == 5

    # скидка: oldprice > price → old_price, иначе None
    sale = next(p for p in products if p.title == "Футболка приталенного силуэта")
    assert (sale.price, sale.old_price) == (999, 1999)

    # шапка → ACC_HATS, размеров нет — метка без size
    hat = next(p for p in products if p.external_key == "780827:200 black")
    assert hat.category_key == "ACC_HATS"
    assert [s.size for s in hat.skus] == [None]

    # content_hash стабилен и шестнадцатеричный
    products2, _ = build_products(connector, admitad_offers)
    assert [p.content_hash for p in products] == [p.content_hash for p in products2]
    assert all(re.fullmatch(r"[0-9a-f]{64}", p.content_hash) for p in products)
    assert report.as_dict()["cards_mapped"] == 24


def test_finn_flare_price_is_min_over_skus_and_hash_tracks_stock() -> None:
    connector = CONNECTORS["admitad_finn_flare"]
    group = [
        _ff("a1", "g1", "Свитшот оверсайз", "1019", size="S", price=2999, old_price=3999),
        _ff("a2", "g1", "Свитшот оверсайз", "1019", size="M", price=2499, old_price=3999),
        _ff("a3", "g1", "Свитшот оверсайз", "1019", size="L", price=1999, old_price=1999, stock=0),
    ]
    product = connector.normalize(group)
    assert product.price == 2499, "минимум по ДОСТУПНЫМ SKU; L с нулевым остатком не считается"
    assert product.old_price == 3999
    assert [s.price for s in product.skus] == [2999, 2499, 1999]
    assert [s.available for s in product.skus] == [True, True, False]
    assert product.available is True

    bumped = [_ff("a1", "g1", "Свитшот оверсайз", "1019", size="S", price=2999, stock=1)]
    assert connector.normalize(bumped).content_hash != connector.normalize(group[:1]).content_hash


def test_finn_flare_title_refines_atomic_within_node() -> None:
    connector = CONNECTORS["admitad_finn_flare"]
    sundress = connector.normalize([_ff("s1", "g2", "Сарафан из льна", "535")])
    assert sundress.category_key == "DRESSES_SUNDRESSES"
    dress = connector.normalize([_ff("s2", "g3", "Платье-рубашка миди", "535")])
    assert dress.category_key == "DRESSES_DRESSES", "«рубашка» из другой группы не перебивает узел"
    backpack = connector.normalize([_ff("b1", "g4", "Рюкзак городской", "580")])
    assert backpack.category_key == "BAGS_BACKPACKS"
    bag = connector.normalize([_ff("b2", "g5", "Сумка-шоппер из экокожи", "580")])
    assert bag.category_key == "BAGS_BAGS"
    tank = connector.normalize([_ff("t1", "g6", "Майка в рубчик", "544")])
    assert tank.category_key == "TOPS_TSHIRTS"
    top = connector.normalize([_ff("t2", "g7", "Топ на бретелях", "544")])
    assert top.category_key == "TOPS_TOPS"


def test_finn_flare_unknown_node_is_unmapped_and_ignored_node_is_excluded() -> None:
    connector = CONNECTORS["admitad_finn_flare"]
    offers = [
        _ff("u1", "g8", "Комплект спортивный", "1019"),
        _ff("u2", "g9", "Костюм для бега", "1019", color="201 white"),
        _ff("z1", "g10", "Зонт складной", "565"),
        _ff("m1", "g11", "Джинсы прямые", "584"),
        _ff("bra", "g12", "Пижама фланелевая", "753"),
        _ff("sw", "g13", "Парео пляжное", "550"),
    ]
    products, report = build_products(connector, offers)
    unmapped = [p for p in products if p.exclusion_reason is None and p.category_key is None]
    assert {p.title for p in unmapped} == {"Комплект спортивный", "Костюм для бега"}
    assert all(p.group_key is None for p in unmapped)
    assert report.cards_unmapped == 2
    node = report.unmapped_nodes["1019"]
    assert node.path == "Женщинам / Одежда / Спортивная одежда"
    assert node.cards == 2
    assert node.examples == ["Комплект спортивный", "Костюм для бега"]

    umbrella = next(p for p in products if p.title == "Зонт складной")
    assert umbrella.exclusion_reason == "ignored_node:Женщинам / Аксессуары / Зонты"
    assert report.offers_dropped_branch == 1  # мужские джинсы
    reasons = {p.title: p.exclusion_reason for p in products}
    assert reasons["Пижама фланелевая"] == "excluded_node:Белье и пижамы"
    assert reasons["Парео пляжное"] == "excluded_node:Купальники"


def test_finn_flare_size_table() -> None:
    connector = CONNECTORS["admitad_finn_flare"]
    assert connector.map_size("XS", "TOPS_TSHIRTS", "TOPS") is ItemSize.APPAREL_42
    assert connector.map_size("3XL", "TOPS_TSHIRTS", "TOPS") is ItemSize.APPAREL_54
    assert connector.map_size(" xl ", "TOPS_TSHIRTS", "TOPS") is ItemSize.APPAREL_50
    assert connector.map_size("56", "OUTERWEAR_COATS", "OUTERWEAR") is ItemSize.APPAREL_56
    assert connector.map_size("58", "OUTERWEAR_COATS", "OUTERWEAR") is None
    assert connector.map_size("One Size", "TOPS_TSHIRTS", "TOPS") is None
    assert connector.map_size("XS/S", "TOPS_TSHIRTS", "TOPS") is None
    # у атомика без оси размера (D-52) метка остаётся текстом: «56» шапки — обхват, не APPAREL_56
    assert connector.map_size("56", "ACC_HATS", "ACCESSORIES") is None
    assert connector.map_size("35-37", "UNDER_TIGHTS", "UNDERWEAR_HOME") is None
    assert connector.map_size("38", "FOOTWEAR_SNEAKERS", "FOOTWEAR") is ItemSize.SHOE_38
    assert connector.map_size("40", "FOOTWEAR_SNEAKERS", "FOOTWEAR") is ItemSize.SHOE_40
    assert connector.map_size("40", "BOTTOMS_JEANS", "BOTTOMS") is ItemSize.APPAREL_40
    assert connector.map_size("42", "FOOTWEAR_SNEAKERS", "FOOTWEAR") is None
    # unmapped-карточка: шкала по группе, без группы — одежда
    assert connector.map_size("39", None, "FOOTWEAR") is ItemSize.SHOE_39
    assert connector.map_size("M", None, None) is ItemSize.APPAREL_46
    shoe = connector.normalize([_ff("sh1", "g20", "Кеды из замши", "1024", size="39")])
    assert shoe.category_key == "FOOTWEAR_SNEAKERS"
    assert shoe.skus[0].size is ItemSize.SHOE_39


# ── Ostin (Admitad): детская ветка и склейка цветов ──────────────────────────────────────────


def _ostin(
    offer_id: str,
    title: str,
    *,
    vendor_code: str,
    root: str = "ЖЕНЩИНЫ",
    path: tuple[str, ...] = ("ЖЕНЩИНЫ", "ОДЕЖДА"),
    group: str = "Футболки",
    color: str = "Черный",
    price: int = 999,
    pictures: tuple[str, ...] = (),
) -> RawOffer:
    return RawOffer(
        id=offer_id,
        group_key=None,  # `group_id` в фиде O'STIN нет вовсе — только артикул
        title=title,
        price=price,
        old_price=None,
        pictures=list(pictures) or [f"https://cdn.example/{vendor_code}_1.jpg"],
        url=f"https://track.example/g/abc/?erid=E1&ulp=https%3A%2F%2Fs.example%2F{offer_id}",
        destination_url=f"https://s.example/{offer_id}",
        category_id="777",
        category_path=(root, *path[1:]),
        params={"Цвет": [color], "Товарная группа": [group], "Размер": ["42,44,46,48"]},
        attrs={"vendor_code": vendor_code},
        vendor="FIXTURE",
        erid="E1",
    )


def test_ostin_fixture_end_to_end(ostin_offers: list[RawOffer]) -> None:
    connector = CONNECTORS["admitad_ostin"]
    assert isinstance(connector, AdmitadOstinConnector)
    assert connector.placement == "both", "магазин отдаёт и женское, и детское (D-0.37)"
    products, report = build_products(connector, ostin_offers)

    # ветка по корню дерева: мужское отброшено, детское осталось (D-0.19 + D-0.37)
    assert report.offers_total == 64
    assert report.offers_dropped_branch == 7
    assert {p.attrs.branch for p in products} == {"women", "kids"}
    kids = [p for p in products if p.attrs.branch == "kids"]
    assert len(kids) == 14
    assert all(p.category_key is None or p.category_key.startswith("KIDS_") for p in kids), (
        "детская ветка мапится только в атомики группы KIDS"
    )
    assert all(p.group_key in (None, "KIDS") for p in kids)

    by_title = {p.title: p for p in products}
    # одна и та же товарная группа даёт разные атомики в разных ветках
    assert by_title["Жакет с бархатным напылением"].category_key == "OUTERWEAR_BLAZERS"
    assert by_title["Кружевной лонгслив для девочек"].category_key == "KIDS_TOPS"
    assert by_title["Свитшот с бахромой и стразами для девочек"].category_key == "KIDS_TOPS"
    assert by_title["Джинсовая короткая юбка для девочек"].category_key == "KIDS_DRESSES"
    assert by_title["Шорты для мальчиков"].category_key == "KIDS_BOTTOMS"
    # пижамное и колготки у детей — «Детская одежда (другое)», а не ложный верх
    assert by_title["Шорты пижамные из поплина в полоску для девочек"].category_key == (
        "KIDS_CLOTHING"
    )

    # исключения: товарная группа целиком (бельё, купальники), узел, слово названия
    excluded = {p.title: p.exclusion_reason for p in products if p.exclusion_reason}
    assert excluded["Трусы-боксеры для мальчиков, 3 шт."] == "excluded_group:Белье"
    assert excluded["Бикини на завязках c кантами"] == "excluded_group:Плавки, купальники"
    assert excluded["Носки в рубчик с шёлком, 2 пары"] == "excluded_word:носки"
    assert excluded["Парфюмированная вода Oud Mystique, 50 мл"] == (
        "ignored_node:ЖЕНЩИНЫ / Косметика и парфюмерия"
    )
    # D-0.43: колготки, украшения и очки не наш ассортимент в магазинных лентах
    assert excluded["Гольфы 40 ден, 2 пары"] == "excluded_category:UNDER_TIGHTS"
    assert report.cards_excluded == 11

    # узел карточки — товарная группа с веткой, а не ветка дерева: решение модератора по «Футболки»
    # у женщин не должно переклеивать детские футболки
    assert by_title["Базовые широкие брюки"].external_category_id == "ЖЕНЩИНЫ|Брюки"
    assert by_title["Шорты для мальчиков"].external_category_id == "МАЛЬЧИКИ|Шорты"
    assert by_title["Базовые широкие брюки"].external_category_path == "ЖЕНЩИНЫ / Брюки"

    # размеры у магазина непригодны как SKU: строка «42,44,46,48» без остатков
    assert any(o.param("Размер") for o in ostin_offers)
    assert connector.has_sizes is False
    assert all(p.skus == [] and p.has_sizes is False for p in products)

    # D-0.17 (22.09): у жакетов появился свой атомик, очередь модератора опустела.
    # M11 (25.09): цена больше не делит подгруппы — белые джинсы по 2999 склеились с серыми,
    # синими и голубыми по 1999 (было 51 и 40).
    assert (report.cards_total, report.cards_mapped, report.cards_unmapped) == (50, 39, 0)
    # Узел «Жакеты, пиджаки» был единственным немаппленным и ушёл вместе с новым атомиком.
    assert report.unmapped_nodes == {}


def test_ostin_merges_color_variants_by_node_and_title(
    ostin_offers: list[RawOffer],
) -> None:
    """D-0.38 + M11: одна модель в нескольких цветах — одна карточка при совпадении товарной
    группы и названия без хвоста «, Цвет». Цена подгруппы больше не делит (M11): у Ostin цвета
    одной модели стоят по-разному, и ключ, зависящий от цены, пересоздавал карточку."""
    connector = CONNECTORS["admitad_ostin"]
    products, _ = build_products(connector, ostin_offers)
    jeans = sorted(_by_key(products, "OWDP01062BO02~"), key=lambda p: p.title)
    assert [(p.title, p.price, p.attrs.colors) for p in jeans] == [
        ("Широкие джинсы Wide leg с высокой посадкой", 1999, ["Серый"]),
        ("Широкие джинсы из плотного денима", 2999, ["Белый", "Серый", "Синий", "Голубой"]),
    ], "название разводит карточки, цена нет; повторный цвет в списке не двоится"
    merged = jeans[1]
    assert merged.attrs.color == "Белый", "цвет обложки — у представителя (младший код цвета)"
    assert merged.price == 2999, "цена — представителя, а не самого дешёвого цвета"
    white = next(o for o in ostin_offers if o.attrs.get("vendor_code") == "OWDP01062BO02-01")
    assert merged.out_url == white.url, "«В магазин» ведёт на цвет с обложки"
    assert len(merged.pictures) > 1, "в галерею идут кадры всех вариантов"
    assert set(merged.legacy_keys) >= {"OWDP01062BO02-01", "OWDP01062BO02-98"}, (
        "прежние ключи обеих ценовых подгрупп — чтобы снятие усыновило старые строки"
    )

    sweater = next(p for p in products if p.title == "Джемпер с декором")
    assert sweater.external_key.startswith("OWNK01036AO02~")
    assert sweater.attrs.colors == ["Красный", "Серый"]
    assert "OWNK01036AO02-14" in sweater.legacy_keys


def test_ostin_key_survives_price_change_and_min_color_change() -> None:
    """M11, критерий приёмки: смена младшего цветового артикула не создаёт новый товар, и цена
    одного цвета тоже."""
    connector = CONNECTORS["admitad_ostin"]
    base = [
        _ostin("o1", "Свитшот оверсайз, Бежевый", vendor_code="OW01-T0", color="Бежевый"),
        _ostin("o2", "Свитшот оверсайз, Черный", vendor_code="OW01-99", color="Черный"),
    ]
    groups = connector.regroup({"OW01": base})
    assert len(groups) == 1
    (key,) = groups
    one = connector.normalize(groups[key])
    assert one.title == "Свитшот оверсайз", "хвост «, Цвет» снят: карточка несёт оба цвета"
    assert one.attrs.colors == ["Черный", "Бежевый"]
    assert one.external_key == key and key.startswith("OW01~")
    assert set(one.legacy_keys) == {"OW01-99", "OW01-T0"}

    # цена одного варианта уехала — карточка та же, цвета не разъехались
    moved = [base[0], _ostin("o2", "Свитшот оверсайз, Черный", vendor_code="OW01-99", price=499)]
    assert list(connector.regroup({"OW01": moved})) == [key]

    # младший цвет (-99) ушёл из фида — ключ прежний; пришёл новый ещё младший (-01) — тоже
    assert list(connector.regroup({"OW01": [base[0]]})) == [key]
    newer = _ostin("o3", "Свитшот оверсайз, Белый", vendor_code="OW01-01", color="Белый")
    assert list(connector.regroup({"OW01": [*base, newer]})) == [key]

    # другое название той же базы артикула — другая карточка
    other = _ostin("o4", "Свитшот укороченный, Черный", vendor_code="OW01-55")
    assert len(connector.regroup({"OW01": [*base, other]})) == 2

    # название без цвета в параметрах не режется по запятой наугад
    assert connector.display_title(_ostin("o3", "Набор заколок, 2 шт.", vendor_code="OG1-S5")) == (
        "Набор заколок, 2 шт."
    )


# ── Love Republic (Admitad): описание и узлы с вертикальной чертой ────────────────────────────


def _lr(
    offer_id: str,
    title: str,
    *,
    path: tuple[str, ...] = ("ОДЕЖДА", "Корсеты | Топы"),
    description: str | None = None,
) -> RawOffer:
    return RawOffer(
        id=offer_id,
        group_key=None,
        title=title,
        price=4599,
        old_price=None,
        pictures=[f"https://cdn.example/{offer_id}.jpg"],
        url=f"https://track.example/g/abc/?erid=E9&ulp=https%3A%2F%2Flr.example%2F{offer_id}",
        destination_url=f"https://lr.example/{offer_id}",
        category_id="69",
        category_path=path,
        params={},
        attrs={},
        vendor=None,
        erid="E9",
        description=description,
    )


def test_love_republic_fixture_end_to_end(love_republic_offers: list[RawOffer]) -> None:
    connector = CONNECTORS["admitad_love_republic"]
    assert isinstance(connector, AdmitadLoveRepublicConnector)
    products, report = build_products(connector, love_republic_offers)

    # пола в дереве нет: каталог женский целиком, карточка = оффер (склеивать нечего)
    assert report.offers_dropped_branch == 0
    assert all(p.attrs.branch == "women" for p in products)
    # D-0.17 (22.09): узел «Жакеты | Жилеты» получил атомик, очередь модератора опустела.
    assert (report.cards_total, report.cards_mapped, report.cards_unmapped) == (42, 39, 0)
    assert all(not p.skus and p.has_sizes is False for p in products)
    # D-0.43: очки у магазина есть, в ленте их нет
    assert report.excluded_reasons == {"excluded_category:ACC_GLASSES": 3}

    by_title = {p.title: p for p in products}
    # узел с вертикальной чертой: в словаре частый атомик, второй достаётся словом названия
    assert by_title["Жакет приталенного кроя"].category_key == "OUTERWEAR_BLAZERS"
    assert by_title["Укороченный трикотажный топ"].category_key == "TOPS_TOPS"
    assert by_title["Рубашка из хлопка"].category_key == "TOPS_SHIRTS"
    assert by_title["Майка с вискозой"].category_key == "TOPS_TSHIRTS"
    # корневой узел «ОБУВЬ» даёт только группу, атомик — слово названия
    assert by_title["Плетеные лоферы из натуральной замши"].category_key == "FOOTWEAR_SHOES"
    assert by_title["Ботильоны из натуральной замши"].category_key == "FOOTWEAR_BOOTS"
    assert by_title["Шуба из экомеха"].category_key == "OUTERWEAR_COATS"

    # фото — оригинал 900×1200 вместо превью 300×400 из фида: сегмент `thumb/…` снят
    top_pictures = by_title["Укороченный трикотажный топ"].pictures
    assert top_pictures == ["https://cdn.example/upload/images/61533/6153318813_41.jpg"]
    assert all("/thumb/" not in url for p in products for url in p.pictures)

    # описание есть у всех и попадает в карточку — у магазина нет ни состава, ни сезона
    assert all(p.description for p in products)
    assert all(not p.attrs.materials and not p.attrs.season for p in products)
    top = by_title["Укороченный трикотажный топ"]
    assert top.description is not None
    assert top.description.startswith("Трикотаж на основе вискозы")
    assert "\n" in top.description, "список свойств построчно, как в фиде"
    assert not top.description.startswith("\n")


def test_love_republic_full_size_picture_only_strips_thumb_segment() -> None:
    from app.shop.connectors.admitad_love_republic import full_size_picture

    assert (
        full_size_picture("https://imgcdn.loverepublic.ru/upload/images/1/thumb/300_9999/a.jpg")
        == "https://imgcdn.loverepublic.ru/upload/images/1/a.jpg"
    )
    assert (
        full_size_picture("https://imgcdn.loverepublic.ru/upload/images/1/thumb/1000_9999/a.jpg")
        == "https://imgcdn.loverepublic.ru/upload/images/1/a.jpg"
    )
    # Уже оригинал или чужой путь — как есть.
    assert full_size_picture("https://imgcdn.loverepublic.ru/upload/images/1/a.jpg") == (
        "https://imgcdn.loverepublic.ru/upload/images/1/a.jpg"
    )
    assert full_size_picture("https://cdn.example/thumbnails/a.jpg") == (
        "https://cdn.example/thumbnails/a.jpg"
    )


def test_love_republic_corset_node_keeps_tops_but_drops_corsets() -> None:
    """Имя узла «Корсеты | Топы» это 192 топа и 7 корсетов: стоп-слово D-0.35 по имени узла
    выбросило бы всё, поэтому узел в белом списке, а корсеты снимает слово названия."""
    connector = CONNECTORS["admitad_love_republic"]
    assert connector.is_excluded(_lr("l1", "Топ на бретелях")) is None
    assert connector.is_excluded(_lr("l2", "Топ-корсет на бретелях")) == "excluded_word:корсет"
    assert (
        connector.is_excluded(_lr("l3", "Боди с длинным рукавом", path=("ОДЕЖДА", "Боди")))
        == "excluded_node:Боди"
    )
    assert (
        connector.is_excluded(
            _lr("l4", "Пижама из хлопка", path=("ОДЕЖДА", "Нижнее белье | Одежда для дома"))
        )
        == "excluded_node:Нижнее белье | Одежда для дома"
    )


def test_love_republic_marketing_node_falls_back_to_title() -> None:
    """Маркетинговые корни («НОВИНКИ», «Тренды») в словаре не держим: атомик берётся словом
    названия, и решение модератора по такому узлу карточку не переклеивает."""
    connector = CONNECTORS["admitad_love_republic"]
    resolved = connector.resolve_category(_lr("l5", "Платье миди из шерсти", path=("НОВИНКИ",)))
    assert (resolved.category_key, resolved.group_key) == ("DRESSES_DRESSES", "DRESSES")
    assert resolved.node_category_key is None, "узел атомика не даёт — соседи его не наследуют"
    unknown = connector.resolve_category(_lr("l6", "Парфюмерная вода NUDE", path=("НОВИНКИ",)))
    assert unknown.category_key is None and unknown.ignored is False

    # мужское слово в названии отбрасывает карточку, хотя пола в дереве нет вовсе
    assert connector.branch_of(_lr("l7", "Мужская рубашка из хлопка")) is None
    assert connector.branch_of(_lr("l8", "Рубашка из хлопка")) == "women"

    assert clean_description("  \n\nАтлас\n\n\n  Длина миди  \n") == "Атлас\nДлина миди"
    assert clean_description("   ") is None
    assert clean_description(None) is None
    assert len(clean_description("я" * 5000) or "") == MAX_DESCRIPTION


# ── Спортмастер (Admitad): ветка из параметров, незнакомый узел не импортируем ────────────────


def _sport(
    offer_id: str,
    title: str,
    *,
    node: str = "Шорты, велосипедки",
    pol: tuple[str, ...] = ("Женщины", "женский"),
    age: str = "Взрослые",
    size: str = "42,44,46,48",
) -> RawOffer:
    return RawOffer(
        id=offer_id,
        group_key=None,  # `group_id` в фиде нет: карточка = оффер
        title=title,
        price=1999,
        old_price=None,
        pictures=[f"https://cdn.example/{offer_id}.jpg"],
        url=f"https://track.example/g/abc/?erid=E1&ulp=https%3A%2F%2Fsport.example%2F{offer_id}",
        destination_url=f"https://sport.example/{offer_id}",
        category_id="12971270299",
        category_path=(node,),  # дерева нет: у оффера ровно один узел
        params={"Пол": list(pol), "Возраст": [age], "Размер": [size], "Цвет": ["Черный"]},
        attrs={"vendor_code": f"VC{offer_id}"},
        vendor="FIXTURE",
        erid="E1",
    )


def test_sportmaster_fixture_end_to_end(sport_offers: list[RawOffer]) -> None:
    connector = CONNECTORS["admitad_sportmaster"]
    assert isinstance(connector, AdmitadSportmasterConnector)
    assert connector.placement == "both", "магазин отдаёт и женское, и детское"
    products, report = build_products(connector, sport_offers)

    # Ветка берётся из параметров, а не из дерева: дерева у этого фида нет вовсе.
    assert all(len(o.category_path) == 1 for o in sport_offers), "плоский фид — без корней"
    assert report.offers_dropped_branch == 3, "мужское отброшено"
    assert {p.attrs.branch for p in products} == {"women", "kids"}

    by_title = {p.title: p for p in products}
    assert by_title["Худи женское Carhartt Graphic, Зеленый"].category_key == "TOPS_HOODIES"
    assert by_title["Кроссовки женские Brooks Hyperion Max, Розовый"].category_key == (
        "FOOTWEAR_SNEAKERS"
    )
    # Узел даёт дефолт, слово названия уточняет внутри его группы: «Куртки» → пуховик и пальто.
    assert by_title["Пуховик женский Bask Echo, Оранжевый"].category_key == "OUTERWEAR_PUFFERS"
    assert by_title["Пальто утепленное детское Outventure, Черный"].category_key == (
        "KIDS_OUTERWEAR"
    )
    # Детская ветка — перевод взрослого атомика (`kids_atomic`), словарь один на обе.
    kids = [p for p in products if p.attrs.branch == "kids"]
    assert all(p.category_key is None or p.category_key.startswith("KIDS_") for p in kids)
    assert by_title["Футболка детская GSD, Белый"].category_key == "KIDS_TOPS"
    assert by_title["Юбка для девочек Lotto Squadra, Синий"].category_key == "KIDS_DRESSES"
    assert by_title["Кроссовки для мальчиков GSD Want 2.0, Синий"].category_key == "KIDS_FOOTWEAR"

    # Незнакомый узел = снаряжение: НЕ в очередь модератора, а мимо ленты, но поимённо в отчёте.
    excluded = {p.title: p.exclusion_reason for p in products if p.exclusion_reason}
    assert report.cards_unmapped == 0 and report.unmapped_nodes == {}
    assert excluded["Гантель Demix, 4 кг, Синий"] == "ignored_node:Женщинам / Гантели"
    assert excluded["Клюшка хоккейная подростковая Bauer Nexus Sync INT, Мультицвет"] == (
        "ignored_node:Детям / Клюшки"
    )
    # Знаем и не импортируем: спортивный костюм это не комбинезон и не верхняя одежда.
    assert excluded["Спортивный костюм для девочек Champion, Черный"] == (
        "ignored_node:Детям / Костюмы"
    )
    # D-0.35 узлом и словом названия, D-0.43 по итоговому атомику.
    assert excluded["Купальник слитный женский Sergio Tacchini, Мультицвет"] == (
        "excluded_node:Купальники, бикини"
    )
    assert excluded["Термобелье низ женское Craft, Черный"] == "excluded_node:Термобелье"
    assert excluded["Носки FILA, 2 пары, Мультицвет"] == "excluded_word:носки"
    assert excluded["Топ бра спортивный Demix ActiveMove Tech, Желтый"] == "excluded_word:бра"
    # Владелец 23.09 вычеркнул очки вместе с сумками, головными уборами и спортивной обувью не
    # для улицы: узел стоит в словаре как «знаем и не импортируем», поэтому причина узловая, а
    # не D-0.43 по итоговому атомику.
    assert excluded["Солнцезащитные очки Uvex Sportstyle 233 P, Мультицвет"] == (
        "ignored_node:Женщинам / Солнцезащитные очки"
    )

    # Узел карточки для CRM несёт ветку: «Куртки» у женщин и у детей — разные строки карты.
    assert by_title["Пуховик женский Bask Echo, Оранжевый"].external_category_id == "women|Куртки"
    assert by_title["Пальто утепленное детское Outventure, Черный"].external_category_id == (
        "kids|Куртки"
    )
    assert by_title["Пуховик женский Bask Echo, Оранжевый"].external_category_path == (
        "Женщинам / Куртки"
    )

    # Размеры в фиде одной строкой на карточку и без остатков; с 23.09 (владелец: «надо
    # распарсивать их размеры и показывать по нормальному») строка раскладывается в SKU по
    # размерам НАШЕЙ шкалы, остаток у всех неизвестен (см. `test_sportmaster_sizes_*`).
    assert any(o.param("Размер") for o in sport_offers)
    assert connector.has_sizes is True
    sized = [p for p in products if p.has_sizes]
    assert sized, "у карточек с размерами в строке должны появиться SKU"
    assert all(k.stock is None for p in sized for k in p.skus), "остатков фид не даёт"
    assert any(not p.has_sizes for p in products), "«Без размера» / «Б/р» — карточка без SKU"

    # 23.09 владелец вычеркнул целыми пластами: обувь не для улицы, сумки, головные уборы,
    # очки, шарфы и перчатки. Восемь карточек фикстуры уехали из «смаплено» в «не импортируем»;
    # в ленту от Спортмастера идёт только одежда и уличная обувь.
    assert (report.cards_total, report.cards_mapped, report.cards_excluded) == (44, 24, 20)


def test_available_false_reaches_the_skus(
    sport_offers: list[RawOffer], admitad_offers: list[RawOffer]
) -> None:
    """M10: `available="false"` фида доходит до карточки и до каждого её SKU. У Спортмастера
    остатков нет (`stock = None`), и без флага в SKU распроданное читалось «в наличии»."""
    sport, _ = build_products(CONNECTORS["admitad_sportmaster"], sport_offers)
    ghost = next(p for p in sport if p.title.startswith("Пуховик женский Mountain Hardwear"))
    assert ghost.available is False
    assert ghost.skus and all(s.available is False and s.stock is None for s in ghost.skus)
    assert all(s.available for p in sport if p is not ghost for s in p.skus)

    ff, _ = build_products(CONNECTORS["admitad_finn_flare"], admitad_offers)
    puffer = next(p for p in ff if p.title == "Стеганый пуховик с натуральным пухом")
    gone = [s for s in puffer.skus if not s.available]
    assert [s.external_id for s in gone] == ["6439001421837"], "снят один размер из пяти"
    assert puffer.available is True, "остальные размеры в продаже"
    polo = next(p for p in ff if p.title == "Легкий джемпер-поло прямого кроя")
    assert polo.available is False and all(not s.available for s in polo.skus)


def test_sportmaster_branch_reads_audience_not_cut() -> None:
    """`param[Пол]` приходит парой «аудитория + крой». Решает аудитория: у 309 мужских карточек
    живого фида крой стоит «унисекс», и по крою они уехали бы в женскую ленту."""
    connector = CONNECTORS["admitad_sportmaster"]
    assert connector.branch_of(_sport("s1", "Шорты женские", pol=("Женщины", "женский"))) == "women"
    assert connector.branch_of(_sport("s2", "Шорты", pol=("Мужчины", "унисекс"))) is None
    assert connector.branch_of(_sport("s3", "Шорты", pol=("Мужчины,Женщины", "унисекс"))) == "women"
    # Унисекс без аудитории остаётся в женской ленте — то же правило, что у шапок и носков в
    # деревьях остальных магазинов (D-0.19).
    assert connector.branch_of(_sport("s4", "Шапка", pol=("унисекс",))) == "women"
    # Дети: и девочки, и мальчики — детская лента по полу не делится.
    assert connector.branch_of(_sport("s5", "Куртка", pol=("Мальчики",), age="Дети")) == "kids"
    assert connector.branch_of(_sport("s6", "Куртка", pol=("Девочки",), age="Малыши")) == "kids"
    # Незнакомый возраст — не наш покупатель: карточка не берётся вовсе.
    assert connector.branch_of(_sport("s7", "Куртка", pol=("Женщины",), age="Подростки")) is None


def test_sportmaster_swim_shorts_are_excluded_by_title(sport_offers: list[RawOffer]) -> None:
    """D-0.35: плавательные шорты лежат в обычных «Шортах», и узловое исключение их не видит."""
    connector = CONNECTORS["admitad_sportmaster"]
    swim = _sport("s8", "Шорты плавательные женские Termit, Черный")
    assert connector.is_excluded(swim) == "excluded_word:плавательные"
    assert connector.is_excluded(_sport("s9", "Шорты женские Reebok, Оранжевый")) is None


# ── The Cultt (Admitad): ресейл люкса, плоское дерево, английские названия ────────────────────

_CULTT_ROOT_IDS = {
    "Обувь": "1",
    "Аксессуары": "2",
    "Сумки": "3",
    "Украшения": "4",
    "Ювелирные изделия": "5",
    "Часы": "6",
}


def _cultt(
    offer_id: str,
    title: str,
    *,
    root: str = "Сумки",
    pol: str | None = "женский",
    size: str | None = None,
    color: str = "черный",
    price: int = 90_000,
    old_price: int | None = None,
) -> RawOffer:
    params: dict[str, list[str]] = {"Цвет": [color]}
    if pol is not None:
        params["Пол"] = [pol]
    if size is not None:
        params["Размер"] = [size]
    return RawOffer(
        id=offer_id,
        group_key=None,  # ресейл: `group_id` нет, каждый оффер — единственный экземпляр
        title=title,
        price=price,
        old_price=old_price,
        pictures=[f"https://cdn.example/goods/{offer_id}/1.jpg"],
        url=f"https://track.example/g/abc/?erid=E1&ulp=https%3A%2F%2Fcultt.example%2FP{offer_id}",
        destination_url=f"https://cultt.example/P{offer_id}",
        category_id=_CULTT_ROOT_IDS[root],
        category_path=(root,),  # дерево плоское: у оффера ровно один узел, он же корень
        params=params,
        attrs={},
        vendor=title.split()[0],
        erid="E1",
    )


def test_thecultt_fixture_end_to_end(thecultt_offers: list[RawOffer]) -> None:
    connector = CONNECTORS["admitad_thecultt"]
    assert isinstance(connector, AdmitadTheCulttConnector)
    assert connector.placement == "main", "детской ветки у магазина нет"
    products, report = build_products(connector, thecultt_offers)

    # Плоское дерево, карточка = оффер, одно фото, остаток неизвестен (`count` в фиде нет).
    assert all(len(o.category_path) == 1 and o.group_key is None for o in thecultt_offers)
    assert all(len(o.pictures) == 1 and o.stock is None and o.available for o in thecultt_offers)
    assert report.offers_total == 49
    # Ветка по `param[Пол]`, корней по полу нет: мужские сумка, ремень и обувь 42,5 отброшены.
    assert report.offers_dropped_branch == 3
    assert report.cards_total == 46
    assert all(p.attrs.branch == "women" for p in products)
    # Ключ карточки — `offer id`, а не `id:цвет`: цвет у единственного экземпляра ничего не делит.
    assert {p.external_key for p in products} == {
        o.id for o in thecultt_offers if o.param("Пол") == "женский"
    }
    by_id = {p.external_key: p for p in products}

    # Владелец 23.09: от The Cultt идут только сумки и обувь. Аксессуары (ремни, шарфы, кепки,
    # кошельки, очки — всё вместе с корнем), украшения, часы и ювелирные изделия — узел знаем и
    # не импортируем; в очередь модератора ничего не уходит.
    assert report.excluded_reasons == {
        "ignored_node:Аксессуары": 18,
        "ignored_node:Украшения": 3,
        "ignored_node:Часы": 2,
        "ignored_node:Ювелирные изделия": 1,
    }
    assert report.cards_excluded == 24 and report.cards_unmapped == 0
    assert by_id["106362"].exclusion_reason == "ignored_node:Аксессуары"  # Sunglasses
    assert by_id["109508"].exclusion_reason == "ignored_node:Аксессуары"  # Belt
    assert by_id["99914"].exclusion_reason == "ignored_node:Аксессуары"  # Wallet
    assert by_id["109571"].exclusion_reason == "ignored_node:Украшения"
    assert by_id["109571"].category_key is None and by_id["109571"].group_key is None
    assert by_id["109390"].exclusion_reason == "ignored_node:Часы"
    assert by_id["108240"].exclusion_reason == "ignored_node:Ювелирные изделия"

    # Сумки: без слова — дефолт корня, слово уточняет; «Belt» в «Сумках» — модель сумки.
    assert by_id["95904"].category_key == "BAGS_BAGS"  # «Carre», model-only
    assert by_id["106142"].category_key == "BAGS_BAGS"  # «Ligne», model-only
    assert by_id["106843"].category_key == "BAGS_BAGS"  # Shoulder Bag
    assert by_id["108685"].category_key == "BAGS_BAGS"  # Tote
    assert by_id["95037"].category_key == "BAGS_BAGS"  # «Belt» в корне «Сумки»
    assert by_id["109086"].category_key == "BAGS_BACKPACKS"
    assert by_id["109340"].category_key == "BAGS_CLUTCHES"  # Pouch
    assert by_id["104297"].category_key == "BAGS_CLUTCHES"  # Clutch
    assert by_id["95904"].node_category_key == "BAGS_BAGS", "узел даёт атомик: узел AUTO в CRM"
    assert by_id["95904"].external_category_id == "3"
    assert by_id["95904"].external_category_path == "Сумки"

    # Обувь: дефолт туфли, слово уточняет; «Ballet Runner» — кроссовки (ballet не в лексиконе).
    assert by_id["109605"].category_key == "FOOTWEAR_SHOES"  # Shoes
    assert by_id["87356"].category_key == "FOOTWEAR_SHOES"  # «Rond», model-only
    assert by_id["79593"].category_key == "FOOTWEAR_SHOES"  # Fur Mules
    assert by_id["109517"].category_key == "FOOTWEAR_SHOES"  # Derby
    assert by_id["82278"].category_key == "FOOTWEAR_SHOES"  # Strass Ballet Flats
    assert by_id["107555"].category_key == "FOOTWEAR_SNEAKERS"  # Sneakers
    assert by_id["109493"].category_key == "FOOTWEAR_SNEAKERS"  # Trainer
    assert by_id["87734"].category_key == "FOOTWEAR_SNEAKERS"  # Flow Runner
    assert by_id["109471"].category_key == "FOOTWEAR_SNEAKERS"  # Ballet Runner

    # Размеры: один оффер = один SKU, «38,5» и «38.5» — одна метка «38.5» и SHOE_38.
    def sku(key: str) -> list[tuple[str, str, ItemSize | None, int | None]]:
        return [(k.external_id, k.size_label, k.size, k.stock) for k in by_id[key].skus]

    assert sku("109605") == [("109605", "39", ItemSize.SHOE_39, None)]
    assert sku("109403") == [("109403", "38.5", ItemSize.SHOE_38, None)]  # в фиде «38,5»
    assert sku("95498") == [("95498", "38.5", ItemSize.SHOE_38, None)]  # в фиде «38.5»
    assert sku("87734") == [("87734", "35", ItemSize.SHOE_35, None)]  # край расширенной шкалы
    assert sku("90616") == [("90616", "45", ItemSize.SHOE_45, None)]
    assert sku("100274") == [("100274", "34.5", None, None)]  # ниже шкалы: метка без size
    assert all(by_id[k].has_sizes for k in ("109605", "109403", "100274"))
    # Сумки и аксессуары без SKU, в том числе с `param[Размер] = None` («Petite»).
    assert by_id["100942"].skus == [] and by_id["100942"].has_sizes is False
    no_axis = [p for p in products if p.group_key in ("BAGS", "ACCESSORIES")]
    assert no_axis and all(not p.skus and not p.has_sizes for p in no_axis)
    assert by_id["109605"].price == by_id["109605"].skus[0].price
    assert by_id["109605"].out_url == by_id["109605"].skus[0].out_url

    # Карточка: бренд из `vendor`, название как в фиде, цвет строчными, описание не берём.
    carre = by_id["95904"]
    assert carre.vendor == "Fixture Maison"
    assert carre.title == "Fixture Maison Carre"
    assert carre.attrs.color == "черный"
    assert carre.description is None, "<description> — дубль названия"
    assert (carre.price, carre.old_price) == (165_000, 198_000)
    assert carre.pictures == ["https://cdn.example/goods/95904/1.jpg"]
    assert carre.erid == "E1"
    assert carre.destination_url == "https://fixture-cultt.example/product/P95904"
    assert carre.available is True

    assert (report.cards_mapped, report.cards_unmapped, report.cards_excluded) == (22, 0, 24)
    products2, _ = build_products(connector, thecultt_offers)
    assert [p.content_hash for p in products] == [p.content_hash for p in products2]


def test_thecultt_sizes_one_offer_one_sku() -> None:
    """Размер только у обуви и одно значение на оффер; запятая и точка равноправны, половинка
    — нижний целый (как у Спортмастера), «None» и пусто — размера нет; таблица обуви — вся
    шкала SHOE (35…46), у сумок и аксессуаров оси размера нет (D-52)."""
    connector = CONNECTORS["admitad_thecultt"]
    assert size_label("38,5") == "38.5"
    assert size_label("38.5") == "38.5"
    assert size_label(" 40,5 ") == "40.5"
    assert size_label("39") == "39"
    assert size_label("None") is None
    assert size_label("") is None
    assert size_label(None) is None

    shoe = ("FOOTWEAR_SHOES", "FOOTWEAR")
    assert connector.map_size("38.5", *shoe) is ItemSize.SHOE_38
    assert connector.map_size("38,5", *shoe) is ItemSize.SHOE_38
    assert connector.map_size("39", *shoe) is ItemSize.SHOE_39
    assert connector.map_size("35", *shoe) is ItemSize.SHOE_35
    assert connector.map_size("46", *shoe) is ItemSize.SHOE_46
    assert connector.map_size("34.5", *shoe) is None
    assert connector.map_size("47", *shoe) is None
    assert connector.map_size("38", "BAGS_BAGS", "BAGS") is None
    assert connector.map_size("57/16/140", None, "ACCESSORIES") is None  # «размер очков»
    # unmapped-обувь (атомика нет, группа есть) — по группе, как у Finn Flare
    assert connector.map_size("38,5", None, "FOOTWEAR") is ItemSize.SHOE_38

    products, _ = build_products(
        connector, [_cultt("s1", "Fixture Maison Shoes", root="Обувь", size="42,5")]
    )
    assert [(k.external_id, k.size_label, k.size, k.stock) for k in products[0].skus] == [
        ("s1", "42.5", ItemSize.SHOE_42, None)
    ]
    assert products[0].has_sizes is True
    products, _ = build_products(connector, [_cultt("b1", "Fixture Maison Carre", size="None")])
    assert products[0].skus == [] and products[0].has_sizes is False
    products, _ = build_products(connector, [_cultt("b2", "Fixture Maison Carre")])
    assert products[0].skus == [] and products[0].has_sizes is False


def test_thecultt_lexicon_refines_only_inside_bags_and_shoes() -> None:
    """Английский лексикон уточняет дефолт корня только внутри его группы («Belt» в «Сумках» —
    модель сумки). Корень «Аксессуары» с 23.09 не импортируется целиком (владелец): ни слово,
    ни очередь модератора его не спасают."""
    connector = CONNECTORS["admitad_thecultt"]

    def atomic(title: str, root: str = "Сумки") -> str | None:
        return connector.normalize([_cultt("x", title, root=root)]).category_key

    assert atomic("Fixture Atelier Belt") == "BAGS_BAGS"
    assert atomic("Fixture Maison Wallet") == "BAGS_CLUTCHES"
    assert atomic("Fixture Maison Backpack") == "BAGS_BACKPACKS"
    for title in ("Fixture Atelier Belt", "Fixture Maison Wallet", "Fixture Maison Sunglasses"):
        p = connector.normalize([_cultt("a", title, root="Аксессуары")])
        assert (p.category_key, p.exclusion_reason) == (None, "ignored_node:Аксессуары")

    # Обувь: дефолт туфли; «ballet» намеренно не в лексиконе, «Ballet Runner» — кроссовки.
    assert atomic("Fixture Maison Rond", "Обувь") == "FOOTWEAR_SHOES"
    assert atomic("Fixture Maison Ballet Runner", "Обувь") == "FOOTWEAR_SNEAKERS"
    assert atomic("Fixture Maison Strass Ballet Flats", "Обувь") == "FOOTWEAR_SHOES"
    assert atomic("Fixture Maison Trainer", "Обувь") == "FOOTWEAR_SNEAKERS"
    assert atomic("Fixture Maison Ankle Boots", "Обувь") == "FOOTWEAR_BOOTS"
    assert atomic("Fixture Maison Slides", "Обувь") == "FOOTWEAR_SANDALS"
    assert atomic("Fixture Maison Loafer", "Обувь") == "FOOTWEAR_SHOES"

    # Ветка по `param[Пол]`: только женское; без параметра не берём.
    assert connector.branch_of(_cultt("1", "X", pol="женский")) == "women"
    assert connector.branch_of(_cultt("2", "X", pol="Женский")) == "women"
    assert connector.branch_of(_cultt("3", "X", pol="мужской")) is None
    assert connector.branch_of(_cultt("4", "X", pol=None)) is None
    # Ключ карточки — `offer id`.
    assert connector.product_key(_cultt("5", "X")) == "5"
    # Часы и ювелирные изделия — узел знаем и не импортируем.
    watch = connector.normalize([_cultt("t", "Fixture Maison Watch", root="Часы")])
    assert watch.exclusion_reason == "ignored_node:Часы"


# ── ЭКОНИКА (Admitad 8725): лист = тип, заголовок из <name>, битые превью, размеры списком ────


@pytest.fixture
async def ekonika_offers() -> list[RawOffer]:
    adapter = _feed_adapter(EKONIKA_XML)
    try:
        return [o async for o in adapter.fetch_catalog("8725")]
    finally:
        await adapter.aclose()


def test_ekonika_fixture_end_to_end(ekonika_offers: list[RawOffer]) -> None:
    connector = CONNECTORS["admitad_ekonika"]
    assert isinstance(connector, AdmitadEkonikaConnector)
    assert connector.placement == "main", "детского у магазина нет"
    products, report = build_products(connector, ekonika_offers)

    # Карточка = оффер (модель × цвет), `group_id` нет; мужская коллаборация отброшена словом.
    assert all(o.group_key is None for o in ekonika_offers)
    assert report.offers_total == 47
    assert report.offers_dropped_branch == 1  # «мужские демисезонные казаки … × GOTLEB»
    assert report.cards_total == 46
    assert all(p.attrs.branch == "women" for p in products)
    assert {p.external_key for p in products} == {o.id for o in ekonika_offers} - {"259296"}
    by_id = {p.external_key: p for p in products}

    # Владелец 26.09: украшения, очки, ремни (с цепями на пояс), сабо и мюли не берём; плюс вещи
    # для волос, брелоки, визитницы, косметички. Всё поимённо, в очередь модератора ничего.
    assert report.excluded_reasons == {
        "ignored_node:Обувь / Сабо": 1,
        "ignored_node:Обувь / Мюли": 1,
        "ignored_node:Аксессуары / Ремень": 1,
        "ignored_node:Аксессуары / Цепь на пояс": 1,
        "ignored_node:Аксессуары / Серьги": 1,
        "ignored_node:Аксессуары / Кольцо": 2,
        "ignored_node:Аксессуары / Очки": 1,
        "ignored_node:Аксессуары / Брелок": 1,
        "ignored_node:Аксессуары / Резинка для волос": 1,
        "ignored_node:Аксессуары / Визитница": 1,
        "ignored_node:Сумки / Косметичка": 1,
    }
    assert (report.cards_mapped, report.cards_unmapped, report.cards_excluded) == (34, 0, 12)
    assert by_id["235323"].category_key is None  # сабо: узел знаем, карточки нет
    assert by_id["246515"].category_key is None  # мюли — так же

    # Узел = лист дерева, он и даёт атомик.
    assert by_id["261475"].category_key == "FOOTWEAR_BOOTS"  # Ботильоны
    assert by_id["244175"].category_key == "FOOTWEAR_BOOTS"  # Челси
    assert by_id["243396"].category_key == "FOOTWEAR_BOOTS"  # Угги
    assert by_id["234847"].category_key == "FOOTWEAR_SHOES"  # Лодочки
    assert by_id["246753"].category_key == "FOOTWEAR_SHOES"  # Лоферы
    assert by_id["261077"].category_key == "FOOTWEAR_SHOES", "полуботинки — туфли, не ботинки"
    assert by_id["239557"].category_key == "FOOTWEAR_SANDALS"  # Босоножки
    assert by_id["261635"].category_key == "FOOTWEAR_SNEAKERS"  # Кеды
    assert by_id["244939"].category_key == "BAGS_BAGS"  # Сумка-багет
    assert by_id["251277"].category_key == "BAGS_BAGS"  # Кисет
    assert by_id["262280"].category_key == "BAGS_CLUTCHES"
    assert by_id["262376"].category_key == "ACC_GLOVES"
    assert by_id["245227"].category_key == "ACC_HATS"
    assert by_id["258848"].category_key == "ACC_SCARVES"  # Платок
    assert by_id["261475"].node_category_key == "FOOTWEAR_BOOTS", "узел даёт атомик: AUTO в CRM"
    assert by_id["261475"].external_category_path == "Обувь / Ботильоны"

    # Заголовок из `<name>` без «женские» и бренда; артикул в заголовок не попадает.
    assert by_id["261475"].title == "Демисезонные ботильоны"
    assert by_id["234847"].title == "Туфли"
    assert by_id["244175"].title == "Демисезонные ботинки с эластичными вставками"
    assert by_id["237326"].title == "Шоппер и кошелек (комплект)"
    assert all(
        "FIXTURE" not in p.title and not p.title.lower().startswith("женск") for p in products
    )
    assert (by_id["261475"].vendor, by_id["234847"].vendor) == ("FIXTURE PREMIUM", "FIXTURE")

    # Кадры: оригиналы вместо битых `resize/w300`, повтор первого кадра снят по имени файла.
    assert all("/resize/" not in u for p in products for u in p.pictures)
    assert len(by_id["234847"].pictures) == 6  # в фиде 7: `_1.jpg` дважды
    assert by_id["234847"].pictures[:2] == [
        "https://cdn.fixture-shoes.example/upload/iblock/9d2/xn71gj2nnz1zdmjfq5u30ykxfdrcunc6/FX00853CN_04_pink_25S_1.jpg?v=1",
        "https://cdn.fixture-shoes.example/upload/iblock/bab/2lmang84ocpjczuceelhhe43m4tg6n4x/FX00853CN_04_pink_25S_2.jpg?v=1",
    ]
    for p in products:
        names = [u.split("?", 1)[0].rsplit("/", 1)[-1] for u in p.pictures]
        assert len(names) == len(set(names)), p.external_key

    # Размеры: SKU на каждое значение `param[Размер]`; половинка — нижний целый, 33 и 34 ниже
    # шкалы — метка без size; у перчаток оси размера нет (D-52) — метки текстом.
    def sku(key: str) -> list[tuple[str, str, ItemSize | None]]:
        return [(k.external_id, k.size_label, k.size) for k in by_id[key].skus]

    assert sku("234847")[:4] == [
        ("234847:34", "34", None),
        ("234847:35", "35", ItemSize.SHOE_35),
        ("234847:36", "36", ItemSize.SHOE_36),
        ("234847:36.5", "36.5", ItemSize.SHOE_36),
    ]
    assert len(by_id["234847"].skus) == 12
    assert sku("240453")[:3] == [
        ("240453:33", "33", None),
        ("240453:34", "34", None),
        ("240453:35", "35", ItemSize.SHOE_35),
    ]
    assert sku("262376") == [(f"262376:{s}", s, None) for s in ("6.5", "7", "7.5", "8", "8.5")]
    assert by_id["262376"].has_sizes is True
    assert by_id["244939"].skus == [] and by_id["244939"].has_sizes is False  # сумка
    # M10: остатков по размерам нет — наличие SKU = `available` оффера.
    assert by_id["239557"].available is False
    assert all(s.available is False for s in by_id["239557"].skus)
    assert all(s.available for s in by_id["234847"].skus)

    # Карточка: цена и скидка, цвет и сезон из параметров, описание магазина показываем.
    card = by_id["234847"]
    assert (card.price, card.old_price) == (14_990, 27_990)
    assert (card.attrs.color, card.attrs.season) == ("Розовый", "летняя")
    # «Состав» — из «Материал верха»: `param[Материал]` у магазина нет.
    assert card.attrs.materials == ["натуральная кожа"]
    assert all(p.attrs.materials for p in products if p.exclusion_reason is None)
    assert card.description == "Описание модели 24. Натуральные материалы, аккуратная посадка."
    assert by_id["261475"].old_price is None

    products2, _ = build_products(connector, ekonika_offers)
    assert [p.content_hash for p in products] == [p.content_hash for p in products2]


def test_ekonika_title_pictures_branch_key() -> None:
    """Заголовок из `<name>`, переписывание превью, мужское слово, ключ карточки."""
    connector = CONNECTORS["admitad_ekonika"]
    assert (
        clean_title("женские демисезонные ботильоны EKONIKA", "EKONIKA") == "Демисезонные ботильоны"
    )
    assert clean_title("женская сумка-багет EKONIKA PREMIUM", "EKONIKA PREMIUM") == "Сумка-багет"
    assert clean_title("женский ремень ekonika", "EKONIKA") == "Ремень", "бренд без учёта регистра"
    # Бренд не в конце и «женские» не первым словом — не трогаем.
    assert clean_title("туфли EKONIKA классика", "EKONIKA") == "Туфли EKONIKA классика"
    assert clean_title("очень женские туфли", None) == "Очень женские туфли"
    assert clean_title("женские", None) == "Женские", "одно слово не срезаем в пустоту"
    assert clean_title(None, "EKONIKA") is None
    assert clean_title("EKONIKA", "EKONIKA") == "EKONIKA"

    assert (
        ekonika_full_size("https://cdn.x.example/resize/w300/upload/iblock/9d2/a/X_1.jpg?t=1")
        == "https://cdn.x.example/upload/iblock/9d2/a/X_1.jpg?t=1"
    )
    assert (
        ekonika_full_size("https://cdn.x.example/resize/w600/upload/a/X_2.jpg")
        == "https://cdn.x.example/upload/a/X_2.jpg"
    ), "любая ширина превью"
    assert ekonika_full_size("https://cdn.x.example/upload/a/X_3.jpg") == (
        "https://cdn.x.example/upload/a/X_3.jpg"
    )

    def offer(offer_id: str, name: str, root: str = "Обувь", leaf: str = "Лоферы") -> RawOffer:
        return RawOffer(
            id=offer_id,
            group_key=None,
            title=f"FX{offer_id}-01-black-26S",  # `<model>` — артикул
            price=9990,
            old_price=None,
            pictures=[],
            url="https://ad.example/x",
            destination_url=None,
            category_id="1",
            category_path=(root, leaf),
            attrs={"name": name},
            vendor="FIXTURE",
        )

    assert connector.branch_of(offer("1", "женские лоферы FIXTURE")) == "women"
    assert connector.branch_of(offer("2", "мужские лоферы FIXTURE × X")) is None
    assert connector.branch_of(offer("3", "женская сумка", root="Сумки", leaf="Клатч")) == "women"
    assert connector.branch_of(offer("4", "женские лоферы", root="Мужчинам")) is None
    assert connector.product_key(offer("5", "женские лоферы")) == "5"
    # Без `<name>` заголовок — артикул фида, а не пустая строка.
    bare = offer("6", "")
    bare.attrs.clear()
    assert connector.display_title(bare) == "FX6-01-black-26S"

    # «Состав»: «Материал верха» делится по «/», повторы и лишние пробелы снимаются; подкладка
    # и подошва не берутся; параметра нет — пусто.
    shoe = offer("7", "женские лоферы")
    shoe.params.update(
        {
            "Материал верха": ["натуральная кожа (велюр)/натуральная кожа", "натуральная  кожа"],
            "Материал подкладки": ["текстиль"],
            "Материал подошвы": ["резина"],
        }
    )
    assert connector.materials_of(shoe) == ["натуральная кожа (велюр)", "натуральная кожа"]
    scarf = offer("8", "женский шарф", root="Аксессуары", leaf="Шарф")
    scarf.params["Материал верха"] = ["шерсть 70%/кашемир 30%"]
    assert connector.materials_of(scarf) == ["шерсть 70%", "кашемир 30%"]
    assert connector.materials_of(offer("9", "женские лоферы")) == []
    # У прочих магазинов «Состав» по-прежнему из `param[Материал]` (дефолт базы).
    other = CONNECTORS["admitad_love_republic"]
    assert other.materials_of(shoe) == []
    shoe.params["Материал"] = ["хлопок", "хлопок"]
    assert other.materials_of(shoe) == ["хлопок"]


# ── SELA (Admitad): заголовок из <name>, узел = подпуть без корня и пола, префиксы ───────────


def _sela(
    offer_id: str,
    name: str,
    path: tuple[str, ...],
    *,
    description: str | None = None,
    with_name: bool = True,
) -> RawOffer:
    return RawOffer(
        id=offer_id,
        group_key=None,  # `group_id` в фиде нет: карточка = оффер
        title=f"SL{offer_id}",  # `<model>` — артикул, слова живут в `attrs["name"]`
        price=1999,
        old_price=None,
        pictures=[f"https://cdn.example/sela/{offer_id}/1.jpg"],
        url=f"https://track.example/g/abc/?erid=E1&ulp=https%3A%2F%2Ffixture-sela.example%2Fp%2F{offer_id}%2F",
        destination_url=f"https://fixture-sela.example/p/{offer_id}/",
        category_id="1",
        category_path=path,
        params={},  # ни пола, ни размера, ни цвета
        attrs={"name": name} if with_name else {},
        vendor=None,
        erid="E1",
        description=description,
    )


def test_sela_fixture_end_to_end(sela_offers: list[RawOffer]) -> None:
    connector = CONNECTORS["admitad_sela"]
    assert isinstance(connector, AdmitadSelaConnector)
    assert connector.placement == "both", "магазин отдаёт и женское, и детское"
    products, report = build_products(connector, sela_offers)

    # Ветка по корню дерева (D-0.19): «Мужчины» и «Дом» отброшены до маппинга, «Девушки»
    # (линейка SELA Young) — женская лента, «Дети / *» — детская (D-0.37).
    assert report.offers_total == 57
    assert report.offers_dropped_branch == 4
    titles = {p.title for p in products}
    assert "Джинсы прямого кроя со средней посадкой" not in titles
    assert "Детская кружка из майолики с крышкой" not in titles
    assert {p.attrs.branch for p in products} == {"women", "kids"}
    by_title = {p.title: p for p in products}
    assert by_title["Топ-халтер из линейки SELA Young"].attrs.branch == "women"
    assert by_title["Трикотажные брюки клеш из линейки SELA Young"].category_key == "BOTTOMS_PANTS"

    # Заголовок из `<name>`, не из `<model>`-артикула; карточка = оффер, цвета и размеров нет.
    # `<model>` — артикул («SL6806011536», у части каталога только цифры), не название.
    assert all(re.fullmatch(r"[A-Z0-9]+", o.title) for o in sela_offers)
    assert not any(re.fullmatch(r"[A-Z0-9]+", t) for t in titles)
    shorts = by_title["Широкие джинсовые шорты с тонким ремешком"]
    assert shorts.external_key == "212475"
    assert shorts.attrs.color is None and shorts.attrs.colors == []
    assert all(not p.skus and p.has_sizes is False for p in products)
    assert (shorts.price, shorts.old_price) == (1999, 2999)
    assert shorts.erid == "E1" and shorts.out_url.startswith("https://track.example/")

    # Коллизия листьев: «Джинсовые» под разными родителями — разные атомики.
    assert shorts.category_key == "BOTTOMS_SHORTS"
    assert shorts.node_category_key == "BOTTOMS_SHORTS"
    assert by_title["Джинсовая рубашка оверсайз"].category_key == "TOPS_SHIRTS"
    assert by_title["Джинсовые шорты с аппликацией для девочек"].category_key == "KIDS_BOTTOMS"
    assert by_title["Джинсовая мини юбка в складку для девочек"].category_key == "KIDS_DRESSES"
    # Узел для CRM — сетевой `categoryId`: у женских и детских «Шорты / Джинсовые» он разный.
    assert shorts.external_category_id == "432"
    assert by_title["Джинсовые шорты с аппликацией для девочек"].external_category_id == "281"
    assert shorts.external_category_path == "Женщины / Шорты / Джинсовые"

    # Префиксное наследование: модификатор («Широкие», «Наборы», «На молнии», «Багги») берёт
    # атомик родителя, и это атомик УЗЛА (соседи по узлу его наследуют).
    wide = by_title["Широкие джинсы с высокой посадкой"]
    assert (wide.category_key, wide.node_category_key) == ("BOTTOMS_JEANS", "BOTTOMS_JEANS")
    assert by_title["Набор из 2 лонгсливов для девочек"].category_key == "KIDS_TOPS"
    assert by_title["Флисовая толстовка для мальчиков"].category_key == "KIDS_TOPS"
    assert by_title["Джинсы багги для мальчиков из коллекции SELA × КХЛ"].category_key == (
        "KIDS_BOTTOMS"
    )

    # Слово названия уточняет внутри группы узла — по `<name>`, а не по артикулу.
    parka = by_title["Утепленная парка на кулиске"]
    assert (parka.category_key, parka.node_category_key) == (
        "OUTERWEAR_PUFFERS",
        "OUTERWEAR_JACKETS",
    )
    assert by_title["Вязаное поло из смесового лиоцелла с содержанием шелка"].category_key == (
        "TOPS_TSHIRTS"
    )
    skort = by_title["Мини юбка-шорты с завязками"]
    assert (skort.category_key, skort.node_category_key) == ("BOTTOMS_SKIRTS", "BOTTOMS_SHORTS")
    boots = by_title["Полусапоги из натуральной замши"]  # голый узел «Обувь» даёт только группу
    assert (boots.category_key, boots.node_category_key) == ("FOOTWEAR_BOOTS", None)
    assert by_title["Полуботинки из натуральной замши со шнуровкой"].category_key == (
        "FOOTWEAR_BOOTS"
    )
    # Владелец 23.09: спорт, ремни, сумки, очки и украшения от SELA не берём (явный None в
    # словаре); модификаторы под ними наследуют None по тому же правилу префиксов.
    for title, node in (
        ("Спортивные велосипедки в рубчик", "Женщины / Спорт / Леггинсы и велосипедки"),
        ("Очки без диоптрий", "Женщины / Аксессуары / Солнцезащитные очки"),
        ("Мини сумка-хобо с мехом из линейки SELA Young", "Девушки / Аксессуары / Сумки и брелоки"),
        ("Кольцо с декором для девочек", "Дети / Девочки / Аксессуары / Украшения / Кольца"),
    ):
        assert by_title[title].exclusion_reason == f"ignored_node:{node}", title

    # Детская ветка — перевод взрослого атомика (D-0.40), словарь один на обе.
    kids = [p for p in products if p.attrs.branch == "kids"]
    assert all(p.category_key is None or p.category_key.startswith("KIDS_") for p in kids)
    assert by_title["Зимний растущий комбинезон seladrytex® для девочек"].category_key == (
        "KIDS_OUTERWEAR"
    )
    # Голый «Верхняя одежда» у малышей — атомик, а не группа: «комбинезон» не слово OUTERWEAR.
    assert by_title["Демисезонный комбинезон seladrytex® для малышей"].category_key == (
        "KIDS_OUTERWEAR"
    )
    assert by_title["Школьный сарафан из твида для девочек"].category_key == "KIDS_DRESSES"
    assert by_title["Пижама в рубчик для малышей"].category_key == "KIDS_CLOTHING"
    assert by_title["Школьный приталенный пиджак для мальчиков"].category_key == "KIDS_OUTERWEAR"
    assert by_title["Комбинированные кроссовки для девочек"].category_key == "KIDS_FOOTWEAR"
    # Открытые вопросы владельцу (см. 22-feed-sela.md): зафиксировано текущее поведение.
    assert by_title["Утепленные комбинезон из мембраны seladrytex® для малышей"].category_key == (
        "KIDS_DRESSES"
    )
    ski_pants = "Горнолыжные брюки из технологичной мембранной ткани seladrytex® для девочек"
    assert by_title[ski_pants].category_key == "KIDS_BOTTOMS"

    # Исключения: узлами D-0.35 (бельё, боди, носки токеном узла — у SELA они в своих узлах),
    # знаем-и-не-импортируем (мерч, для волос, домашняя одежда без пижам, комплекты), D-0.43
    # по итоговому атомику (очки, кольцо у девочек — по взрослому атомику до перевода).
    assert report.excluded_reasons == {
        "excluded_node:Боди": 1,
        "excluded_node:Нижнее белье": 2,
        "excluded_node:Носки": 1,
        "excluded_node:Носки и колготки": 2,
        "ignored_node:Девушки / Аксессуары / Сумки и брелоки": 1,
        "ignored_node:Дети / Девочки / Аксессуары / Термонаклейки и стикеры": 1,
        "ignored_node:Дети / Девочки / Аксессуары / Украшения / Кольца": 1,
        "ignored_node:Дети / Малыши / Комплекты": 1,
        "ignored_node:Дети / Мальчики / Аксессуары / Вселенная Вигге": 1,
        "ignored_node:Женщины / Аксессуары / Для волос / Заколки": 1,
        "ignored_node:Женщины / Аксессуары / Солнцезащитные очки": 1,
        "ignored_node:Женщины / Домашняя одежда / Рубашки": 1,
        "ignored_node:Женщины / Комплекты / Трикотажные": 1,
        "ignored_node:Женщины / Спорт / Леггинсы и велосипедки": 1,
    }
    excluded = {p.title: p.exclusion_reason for p in products if p.exclusion_reason}
    assert excluded["Набор из 3 пар носков с принтом из коллекции SELA × КХЛ."] == (
        "excluded_node:Носки и колготки"
    )
    assert excluded["Набор из 3 пар базовых детских носков"] == "excluded_node:Носки"
    assert by_title["Пижама из рубашки и брюк SELA × Маленький принц"].category_key == (
        "UNDER_SLEEPWEAR"
    )
    # Оффер прямо в корне «Дети / Мальчики» (наклейки) — в очередь модератора по `categoryId`.
    assert list(report.unmapped_nodes) == ["41"]
    assert report.unmapped_nodes["41"].path == "Дети / Мальчики"
    counts = (report.cards_total, report.cards_mapped, report.cards_unmapped, report.cards_excluded)
    assert counts == (53, 36, 1, 16)

    # Описание настоящее и без сноски про температурный режим (D-0.42, §6 шапки модуля).
    assert all(p.description for p in products if p.category_key)
    puffer = by_title["Зимний стеганый пуховик для мальчиков"]
    assert puffer.description is not None
    assert puffer.description.endswith("На ребенке представлен размер 140.")
    assert "*" not in puffer.description
    assert "температурный режим до -30 градусов" in puffer.description


def test_sela_node_key_is_subpath_without_root_and_gender() -> None:
    """Ключ узла — подпуть после корня и (у детей) после пола: одни «Шорты / Джинсовые» у женщин
    и у девочек. Оффер прямо в корне ключа не имеет."""
    connector = CONNECTORS["admitad_sela"]
    assert isinstance(connector, AdmitadSelaConnector)
    women = _sela("1", "Шорты", ("Женщины", "Шорты", "Джинсовые"))
    girls = _sela("2", "Шорты", ("Дети", "Девочки", "Шорты", "Джинсовые"))
    assert connector.node_key(women) == "шорты / джинсовые"
    assert connector.node_key(girls) == "шорты / джинсовые"
    assert connector.node_key(_sela("3", "Брюки", ("Дети", "Малыши", "Брюки"))) == "брюки"
    assert connector.node_key(_sela("4", "Брюки", ("Девушки", "Брюки"))) == "брюки"
    assert connector.node_key(_sela("5", "Наклейки", ("Дети", "Мальчики"))) is None
    assert connector.node_key(_sela("6", "Наклейки", ("Женщины",))) is None
    # ветка: по корню, «Девушки» — женская, «Мужчины» и «Дом» — мимо
    assert connector.branch_of(women) == "women"
    assert connector.branch_of(girls) == "kids"
    assert connector.branch_of(_sela("7", "Брюки", ("Девушки", "Брюки"))) == "women"
    assert connector.branch_of(_sela("8", "Джинсы", ("Мужчины", "Джинсы"))) is None
    assert connector.branch_of(_sela("9", "Кружка", ("Дом", "Посуда"))) is None


def test_sela_resolves_unknown_subpath_by_longest_known_prefix() -> None:
    """Модификатор наследует родителя; `None` родителя тоже наследуется; узел без единого
    известного префикса — `unmapped`."""
    connector = CONNECTORS["admitad_sela"]
    assert isinstance(connector, AdmitadSelaConnector)
    assert connector.lookup("шорты / джинсовые / наборы") == ("шорты", "BOTTOMS_SHORTS")
    assert connector.lookup("домашняя одежда / рубашки") == ("домашняя одежда", None)
    assert connector.lookup("домашняя одежда / пижамы") == (
        "домашняя одежда / пижамы",
        "UNDER_SLEEPWEAR",
    )
    assert connector.lookup("спорт") is None
    assert connector.lookup("спорт / футболки") is None

    big = connector.resolve_category(
        _sela("1", "Широкие джинсы с высокой посадкой", ("Женщины", "Джинсы", "Большие размеры"))
    )
    assert (big.category_key, big.node_category_key, big.ignored) == (
        "BOTTOMS_JEANS",
        "BOTTOMS_JEANS",
        False,
    )
    home = connector.resolve_category(
        _sela("2", "Домашние шорты", ("Женщины", "Домашняя одежда", "Брюки и шорты"))
    )
    assert home.ignored is True
    unknown = connector.resolve_category(_sela("3", "Футболка", ("Женщины", "Спорт", "Футболки")))
    assert unknown == (None, None, None, False)
    # Тот же лист под разными родителями — разные атомики (коллизия «Джинсовые»).
    for path, atomic in (
        (("Женщины", "Шорты", "Джинсовые"), "BOTTOMS_SHORTS"),
        (("Женщины", "Юбки", "Джинсовые"), "BOTTOMS_SKIRTS"),
        (("Женщины", "Рубашки и блузки", "Джинсовые"), "TOPS_SHIRTS"),
        (("Женщины", "Верхняя одежда", "Джинсовые куртки"), "OUTERWEAR_JACKETS"),
    ):
        assert connector.resolve_category(_sela("4", "Вещь", path)).category_key == atomic
    # Детская ветка — перевод того же значения.
    assert (
        connector.resolve_category(
            _sela("5", "Вещь", ("Дети", "Мальчики", "Шорты", "Джинсовые"))
        ).category_key
        == "KIDS_BOTTOMS"
    )


def test_sela_matches_words_in_name_not_in_article() -> None:
    """Стоп-слова D-0.35 и уточнение атомика работают по `<name>`; заголовок карточки — тоже
    `<name>`, без него остаётся артикул."""
    connector = CONNECTORS["admitad_sela"]
    assert isinstance(connector, AdmitadSelaConnector)
    top = _sela("1", "Топ-халтер из линейки SELA Young", ("Девушки", "Топы и боди"))
    body = _sela("2", "Боди с длинным рукавом", ("Девушки", "Топы и боди"))
    assert connector.is_excluded(top) is None, "узел «Топы и боди» в белом списке (D-0.41)"
    assert connector.is_excluded(body) == "excluded_word:боди"
    socks = _sela("3", "Набор из 3 пар носков", ("Дети", "Мальчики", "Носки"))
    assert connector.is_excluded(socks) == "excluded_node:Носки", "у SELA носки — свой узел"
    assert connector.display_title(top) == "Топ-халтер из линейки SELA Young"
    assert connector.display_title(_sela("4", "x", ("Женщины", "Топы"), with_name=False)) == "SL4"
    assert connector.resolve_category(top).category_key == "TOPS_TOPS"


def test_sela_description_strips_temperature_footnote() -> None:
    """Сноска «* Рекомендованный температурный режим приведен без учета…» снимается вместе со
    звёздочкой-маркером; звёздочка-умножение в размерах остаётся."""
    footnote = (
        "Утеплитель из синтепона весом 150 гр. Рекомендованный температурный режим*: "
        "+15/+10 градусов. На ребенке представлен размер 140.  \n"
        "* Рекомендованный температурный режим приведен без учета ветра, влажности, соблюдения "
        "принципов многослойности в одежде и температурных особенностей организма."
    )
    assert strip_footnote(footnote) == (
        "Утеплитель из синтепона весом 150 гр. Рекомендованный температурный режим: "
        "+15/+10 градусов. На ребенке представлен размер 140."
    )
    assert (
        strip_footnote(
            "Рекомендованный температурный режим* — до –20 градусов.\n"
            "* Температурный режим приведен без учета ветра и влажности."
        )
        == "Рекомендованный температурный режим — до –20 градусов."
    )
    assert strip_footnote("Шарф с содержанием шерсти. Размер: 200*50 см.") == (
        "Шарф с содержанием шерсти. Размер: 200*50 см."
    )
    assert strip_footnote(None) is None
    connector = CONNECTORS["admitad_sela"]
    assert connector.description_of(_sela("1", "Куртка", ("Женщины",), description=footnote)) == (
        "Утеплитель из синтепона весом 150 гр. Рекомендованный температурный режим: "
        "+15/+10 градусов. На ребенке представлен размер 140."
    )
    assert connector.description_of(_sela("2", "Куртка", ("Женщины",), description="  ")) is None


# ── Gate31 (Admitad 22489): оффер = размер, параметры по-английски, категория из названия ─────


@pytest.fixture
async def gate31_offers() -> list[RawOffer]:
    adapter = _feed_adapter(GATE31_XML)
    try:
        return [o async for o in adapter.fetch_catalog("22489")]
    finally:
        await adapter.aclose()


def test_gate31_fixture_end_to_end(gate31_offers: list[RawOffer]) -> None:
    connector = CONNECTORS["admitad_gate31"]
    assert isinstance(connector, AdmitadGate31Connector)
    assert connector.placement == "main", "детского у магазина нет"
    products, report = build_products(connector, gate31_offers)

    # Оффер = размер, `group_id` нет; карточка = страница товара (slug из `ulp`). Мужское
    # (`param[gender] = male`, только в «Новинках») отброшено до карточек.
    assert all(o.group_key is None for o in gate31_offers)
    assert report.offers_total == 59
    assert report.offers_dropped_branch == 3
    assert report.cards_total == 37
    assert all(p.attrs.branch == "women" for p in products)
    by_id = {p.external_key: p for p in products}
    assert len(by_id) == 37

    # Аксессуары не берём (владелец 28.09): узлы целиком и манишки из узлов одежды;
    # сертификаты — не вещь, носки снимает D-0.35. В очередь модератора ничего.
    assert report.excluded_reasons == {
        "ignored_node:ЖЕНСКОЕ / АКСЕССУАРЫ": 1,
        "ignored_node:ЖЕНСКОЕ / АКСЕССУАРЫ / ШАПКИ И ШАРФЫ": 2,
        "ignored_node:ЖЕНСКОЕ / АКСЕССУАРЫ / СУМКИ И ПОРТМОНЕ": 1,
        "ignored_node:ЖЕНСКОЕ / АКСЕССУАРЫ / ДРУГОЕ": 2,
        "ignored_node:КОЛЛЕКЦИИ / СЕРТИФИКАТ": 1,
        "excluded_word:носки": 1,
        "excluded_word:манишка": 3,
    }
    assert (report.cards_mapped, report.cards_unmapped, report.cards_excluded) == (26, 0, 11)
    # Узел «не импортируем» сильнее слова: перчатки, шапка, сумка, ремень не проходят.
    for key in (
        "perchatki-nyu-york-poluprozrachnye",
        "shapka-anzhe-s-kozyrkom-3",
        "sumka-fixture-travel-s-karmanami",
        "remen-s-ovalnoy-pryazhkoy-2",
    ):
        assert by_id[key].category_key is None and by_id[key].exclusion_reason, key

    # Слово названия перебивает узел, узел остаётся атомиком для карты CRM (AUTO, не очередь).
    def cat(key: str) -> tuple[str | None, str | None]:
        return by_id[key].category_key, by_id[key].node_category_key

    assert cat("trench-vermont-s-vorotnikom-stoykoy") == ("OUTERWEAR_RAINCOATS",) * 2
    assert cat("parka-parma-so-semnym-kapyushonom-2") == (
        "OUTERWEAR_PUFFERS",
        "OUTERWEAR_RAINCOATS",
    )
    assert cat("dzhinsy-emma-s-vysokoy-posadkoy") == ("BOTTOMS_JEANS", "BOTTOMS_PANTS")
    assert cat("top-asimmetrichnyy-base-slim") == ("TOPS_TOPS", "TOPS_TSHIRTS")
    assert cat("zhaket-kardigan-edinburg-2") == ("OUTERWEAR_BLAZERS", "OUTERWEAR_COATS")
    # Корсеты и боди магазина — топы, стоп-слова D-0.35 для них сняты (владелец 28.09).
    assert cat("korset-stella-so-skoshennym-kraem-borta-2") == ("TOPS_TOPS", "OUTERWEAR_BLAZERS")
    assert cat("korset-melinda-s-asimmetrichnoy-zastezhkoy-2") == ("TOPS_TOPS", "TOPS_TSHIRTS")
    assert cat("bodi-kira-so-sborkoy-speredi-3") == ("TOPS_TOPS", "TOPS_TSHIRTS")
    assert cat("palto-reyms-uteplennoe") == ("OUTERWEAR_COATS",) * 2, "без `gender` — женское"
    # «Новинки коллекции» типа не дают: атомик только из названия.
    assert cat("platie-mayki-iz-mohera") == ("DRESSES_DRESSES", None)
    assert cat("dzhemper-luiz-s-kashemirom-2") == ("TOPS_SWEATERS", None)

    # Одинаковые название и цвет на двух страницах — два переиздания, две карточки.
    sapporo = [p for p in products if p.title == "Куртка Саппоро со сборкой"]
    assert {p.external_key for p in sapporo} == {
        "kurtka-sapporo-so-sborkoy",
        "kurtka-sapporo-so-sborkoy-2",
    }

    # Размеры: офферы страницы → SKU, буквы по таблице магазина, ONE SIZE — метка.
    def sku(key: str) -> list[tuple[str, str, ItemSize | None]]:
        return [(k.external_id, k.size_label, k.size) for k in by_id[key].skus]

    assert sku("bryuki-ivi-s-zavyazkami-fe9440") == [
        ("787338763", "S", ItemSize.APPAREL_44),
        ("787338764", "M", ItemSize.APPAREL_46),
        ("787338762", "XS", ItemSize.APPAREL_42),
        ("787338761", "XXS", ItemSize.APPAREL_40),
    ]
    assert sku("trench-vermont-s-vorotnikom-stoykoy")[1] == ("830365387", "XL", ItemSize.APPAREL_50)
    # Джинсы W25…W29 — нашей шкалой (владелец 28.09: «W27L30» не показываем): два W на шаг,
    # сошедшиеся склеены, по шкале. Остались W28 (44) и W25 (42) — первые в фиде.
    assert sku("dzhinsy-emma-s-vysokoy-posadkoy") == [
        ("710892025", "42", ItemSize.APPAREL_42),
        ("710892035", "44", ItemSize.APPAREL_44),
        ("2306112681", "46", ItemSize.APPAREL_46),
    ]
    assert not any(k.size_label.startswith("W") for p in products for k in p.skus)
    assert sku("rubashka-rey-e8ee9e") == [("765873361", "ONE SIZE", None)]
    assert by_id["rubashka-rey-e8ee9e"].has_sizes is True

    # Карточка: цвет из `param[color]`, описание магазина, ссылки и erid оффера-представителя.
    card = by_id["trench-vermont-s-vorotnikom-stoykoy"]
    assert (card.price, card.old_price) == (28_990, None)
    assert (card.attrs.color, card.attrs.colors) == ("Черный", ["Черный"])
    assert by_id["hudi-lima-ukorochennoe"].attrs.color == "Серый меланж"
    assert card.vendor is None and card.attrs.materials == []
    assert card.description == (
        "Тренч Вермонт с воротником-стойкой: описание модели для фикстуры.\n"
        "Тренч из фикстуры, вторая строка."
    )
    assert card.erid == "FxErid000"
    assert card.destination_url == (
        "https://www.fixture-wear.example/product/trench-vermont-s-vorotnikom-stoykoy"
        "?variant_id=830365381"
    )
    # Кадры: 10 в фиде → потолок 8, адреса как есть (кириллица в имени файла закодирована).
    assert len(card.pictures) == 8
    assert card.pictures[:2] == [
        "https://cdn.fixture-wear.example/images/products/1/897/3195290497/2207_FX_8102.webp",
        "https://cdn.fixture-wear.example/images/products/1/601/3195290201/51656JK_"
        "%D0%A2%D1%80%D0%B5%D0%BD%D1%87_%D0%92%D0%B5%D1%80%D0%BC%D0%BE%D0%BD%D1%82_%D1%81_"
        "%D0%B2%D0%BE%D1%80%D0%BE%D1%82%D0%BD%D0%B8%D0%BA%D0%BE%D0%BC-%D1%81%D1%82%D0%BE"
        "%D0%B8%CC%86%D0%BA%D0%BE%D0%B8%CC%86_%D0%A7%D0%B5%D1%80%D0%BD%D1%8B%D0%B8%CC%86.webp",
    ]
    # Русские синонимы параметров живут только внутри нормализации: сырой оффер не тронут.
    assert all("Цвет" not in o.params and "size" in o.params for o in gate31_offers)

    products2, _ = build_products(connector, gate31_offers)
    assert [p.content_hash for p in products] == [p.content_hash for p in products2]


def test_gate31_slug_params_branch_category() -> None:
    """Ключ из страницы товара, синонимы параметров, мужское по `gender`, порядок категории."""
    assert product_slug("https://www.x.example/product/bryuki-ivi?variant_id=1") == "bryuki-ivi"
    assert product_slug("https://www.x.example/collection/new/product/Top-A/") == "top-a"
    assert product_slug("https://www.x.example/page/about") is None
    assert product_slug("https://www.x.example/product") is None
    assert product_slug(None) is None

    assert [jeans_size(f"W{w}L32") for w in (24, 25, 26, 27, 28, 29, 30, 31, 32)] == [
        ItemSize.APPAREL_40,
        ItemSize.APPAREL_42,
        ItemSize.APPAREL_42,
        ItemSize.APPAREL_44,
        ItemSize.APPAREL_44,
        ItemSize.APPAREL_46,
        ItemSize.APPAREL_46,
        ItemSize.APPAREL_48,
        ItemSize.APPAREL_48,
    ]
    assert jeans_size(" w27 ") == ItemSize.APPAREL_44, "без длины и в любом регистре"
    assert jeans_size("W20L30") is None, "ниже шкалы"
    assert (jeans_size("M"), jeans_size("ONE SIZE"), jeans_size("42-45")) == (None, None, None)

    connector = CONNECTORS["admitad_gate31"]

    def offer(
        title: str,
        path: tuple[str, ...] = ("ЖЕНСКОЕ", "ПЛАТЬЯ"),
        params: dict[str, list[str]] | None = None,
        dest: str | None = "https://www.x.example/product/model-1?variant_id=7",
    ) -> RawOffer:
        return RawOffer(
            id="7",
            group_key=None,
            title=title,
            price=9990,
            old_price=None,
            pictures=[],
            url="https://ad.example/x",
            destination_url=dest,
            category_id="1",
            category_path=path,
            params={"size": ["S"], "color": ["Черный"], "gender": ["female"]}
            if params is None
            else params,
        )

    raw = offer("Платье Ника")
    ru = with_ru_params(raw)
    assert (ru.param("Размер"), ru.param("Цвет"), ru.param("Пол")) == ("S", "Черный", "female")
    assert ru.param("size") == "S", "исходные имена остаются"
    own = offer("Платье", params={"color": ["Черный"], "Цвет": ["Белый"]})
    assert with_ru_params(own).param("Цвет") == "Белый", "русское имя магазина не перетирается"
    bare = offer("Платье", params={})
    assert with_ru_params(bare) is bare

    assert connector.product_key(raw) == "model-1"
    assert connector.product_key(offer("Платье", dest=None)) == "7", "без страницы — id оффера"

    assert connector.branch_of(raw) == "women"
    assert connector.branch_of(offer("Лонгслив", params={"gender": ["male"]})) is None
    assert connector.branch_of(offer("Лонгслив", params={"gender": [" Male "]})) is None
    assert connector.branch_of(offer("Сертификат", ("КОЛЛЕКЦИИ", "СЕРТИФИКАТ"), {})) == "women"
    assert connector.branch_of(offer("Платье", ("МУЖСКОЕ", "ПЛАТЬЯ"))) is None

    # Исключение D-0.35 только для этого магазина: у прочих корсет и боди по-прежнему снимаются.
    assert connector.is_excluded(offer("Корсет Стелла")) is None
    assert connector.is_excluded(offer("Боди Кира")) is None
    assert connector.is_excluded(offer("Манишка Гилберт")) == "excluded_word:манишка"
    assert connector.is_excluded(offer("Носки в рубчик")) == "excluded_word:носки"
    finn = CONNECTORS["admitad_finn_flare"]
    assert finn.is_excluded(offer("Корсет Стелла")) == "excluded_word:корсет"
    assert finn.is_excluded(offer("Боди Кира")) == "excluded_word:боди"

    def resolve(title: str, path: tuple[str, ...]) -> tuple[str | None, str | None, bool]:
        r = connector.resolve_category(offer(title, path))
        return r.category_key, r.node_category_key, r.ignored

    # Слово по всему лексикону, даже вне группы узла; без слова — атомик узла.
    assert resolve("Корсет Стелла", ("ЖЕНСКОЕ", "ЖАКЕТЫ И ЖИЛЕТЫ")) == (
        "TOPS_TOPS",
        "OUTERWEAR_BLAZERS",
        False,
    )
    assert resolve("Стеганая Нарва", ("ЖЕНСКОЕ", "ВЕРХНЯЯ ОДЕЖДА", "КУРТКИ")) == (
        "OUTERWEAR_JACKETS",
        "OUTERWEAR_JACKETS",
        False,
    )
    # Узел «не импортируем» сильнее слова.
    assert resolve("Сумка Рига миди", ("ЖЕНСКОЕ", "АКСЕССУАРЫ", "СУМКИ И ПОРТМОНЕ")) == (
        None,
        None,
        True,
    )
    # Узла нет в словаре («Новинки»): слово — атомик без узла, без слова — очередь модератора.
    assert resolve("Юбка Палермо", ("КОЛЛЕКЦИИ", "НОВИНКИ КОЛЛЕКЦИИ")) == (
        "BOTTOMS_SKIRTS",
        None,
        False,
    )
    assert resolve("Сет Киран", ("КОЛЛЕКЦИИ", "НОВИНКИ КОЛЛЕКЦИИ")) == (None, None, False)


# ── befree (Admitad 28532): плоское дерево, пол в параметре, размер в фиде не набор ───────────


@pytest.fixture
async def befree_offers() -> list[RawOffer]:
    adapter = _feed_adapter(BEFREE_XML)
    try:
        return [o async for o in adapter.fetch_catalog("28532")]
    finally:
        await adapter.aclose()


def test_befree_fixture_end_to_end(befree_offers: list[RawOffer]) -> None:
    connector = CONNECTORS["admitad_befree"]
    assert isinstance(connector, AdmitadBefreeConnector)
    assert connector.placement == "main"
    products, report = build_products(connector, befree_offers)

    # Мужское (`param[Пол]` и узел «… мужские») отброшено; карточка = оффер (артикул / цвет).
    assert (report.offers_total, report.offers_dropped_branch, report.cards_total) == (38, 2, 36)
    assert {p.external_key for p in products} == {
        o.id for o in befree_offers if o.param("Пол") == "female"
    }
    assert all(p.attrs.branch == "women" for p in products)
    by_id = {p.external_key: p for p in products}

    # Бельё, купальники, носки, колготки, украшения, для волос, для дома, домашнее и спорт — мимо;
    # перчатки, ремни, шопперы, поясные сумки, рюкзаки — тоже (владелец 29.09); галстук в «Шарфах»
    # — словом. В очередь модератора ничего.
    assert report.excluded_reasons == {
        "excluded_node:Бюстгальтеры": 1,
        "excluded_node:Трусы": 1,
        "excluded_word:галстук": 1,
        "excluded_word:корсет": 1,
        "excluded_word:лиф": 1,
        "excluded_word:носки": 1,
        "ignored_node:Аксессуары для волос": 1,
        "ignored_node:Колготки": 1,
        "ignored_node:Украшения": 1,
        "ignored_node:Товары для дома": 1,
        "ignored_node:Домашние шорты": 1,
        "ignored_node:Спортивные брюки": 1,
        "ignored_node:Перчатки": 1,
        "ignored_node:Ремни": 2,
    }
    assert (report.cards_mapped, report.cards_unmapped, report.cards_excluded) == (21, 0, 15)

    # Слово названия перебивает узел, в том числе вне его группы (`title_first`); узел остаётся
    # атомиком для карты CRM.
    def cat(key: str) -> tuple[str | None, str | None]:
        return by_id[key].category_key, by_id[key].node_category_key

    assert cat("Mom15/103") == ("BOTTOMS_JEANS",) * 2
    assert cat("BF2622121011/66") == ("TOPS_TOPS", "TOPS_TSHIRTS")  # «Топ» в «Майках»
    assert cat("BF2631526056/23") == ("OUTERWEAR_VESTS", "TOPS_SWEATERS")  # жилет в «Джемперах»
    assert cat("BF2631414046/50") == ("DRESSES_DRESSES", "TOPS_SHIRTS")  # платье в «Блузках»
    assert cat("BF2641601097/37") == ("OUTERWEAR_PUFFERS", "OUTERWEAR_JACKETS")
    assert cat("BF2626683019/9") == ("FOOTWEAR_SHOES", "FOOTWEAR_SANDALS")  # «Туфли-мюли»
    # Узел «не импортируем» сильнее слова: парео в «Ремнях» не становится пляжной вещью.
    assert by_id["BF2625346047/99"].exclusion_reason == "ignored_node:Ремни"
    # Слова магазина: джортсы, кепи, чепчик.
    assert cat("BF2532211004/1")[0] == "BOTTOMS_SHORTS"
    assert cat("BF2635340025/62")[0] == "ACC_HATS"
    assert cat("BF2645340032/60")[0] == "ACC_HATS"
    # «Кросс-боди» — сумки: стоп-слово «боди» в имени узла для него снято.
    assert cat("BF2645457020/13") == ("BAGS_BAGS",) * 2

    # Размеров нет: в фиде один случайный размер на цвет, а на сайте их больше.
    assert all(p.skus == [] and p.has_sizes is False for p in products)

    card = by_id["Mom15/103"]
    assert card.title == "Джинсы мом с высокой посадкой"
    assert (card.price, card.old_price) == (999, 3299)
    assert card.attrs.color == "голубой" and card.vendor == "FIXTURE"
    assert card.description == (
        "- Джинсы мом с высокой посадкой: описание модели для фикстуры\n"
        "- Вторая строка описания, без бренда"
    )
    assert card.erid == "FyErid000"
    assert card.destination_url == "https://fixture-young.example/zhenskaya/product/Mom15/103"
    # Кадры 1024 вместо превью 400, порядок фида, в том числе `_100` последним.
    assert len(card.pictures) == 8
    assert all("/rest/V1/images/1024/" in u for p in products for u in p.pictures)
    assert card.pictures[0] == (
        "https://img.fixture-young.example/rest/V1/images/1024/product/images/Mom15/Mom15_103_1.jpg"
    )
    assert card.pictures[-1].endswith("/Mom15_103_100.jpg")
    # Строчный `<model>` — берём `<name>` с заглавной.
    assert by_id["BF2611120010MEL/33"].title == "Футболка базовая плотная"
    assert by_id["BF2641120029/1"].pictures and len(by_id["BF2641120029/1"].pictures) == 1

    products2, _ = build_products(connector, befree_offers)
    assert [p.content_hash for p in products] == [p.content_hash for p in products2]


def test_befree_branch_title_and_pictures() -> None:
    connector = CONNECTORS["admitad_befree"]

    def offer(node: str, title: str, gender: str = "female", name: str | None = None) -> RawOffer:
        return RawOffer(
            id="A1/1",
            group_key="1",
            title=title,
            price=999,
            old_price=None,
            pictures=[],
            url="https://ad.example/g/x",
            destination_url=None,
            category_id="1",
            category_path=(node,),
            params={"Пол": [gender]},
            attrs={"name": name} if name else {},
        )

    assert connector.branch_of(offer("Футболки", "Футболка")) == "women"
    assert connector.branch_of(offer("Футболки", "Футболка", gender="male")) is None
    assert connector.branch_of(offer("Кроссовки мужские", "Кеды")) is None, "узел «мужские»"
    no_tree = offer("Футболки", "Футболка")
    no_tree.category_path = ()
    assert connector.branch_of(no_tree) is None

    assert connector.display_title(offer("Футболки", "футболка базовая")) == "Футболка базовая"
    assert connector.display_title(offer("Футболки", "футболка", name="Футболка из хлопка")) == (
        "Футболка из хлопка"
    )
    assert connector.product_key(offer("Футболки", "Футболка")) == "A1/1"

    assert befree_full_size(
        "https://cdn.x.example/rest/V1/images/400/product/images/A/A_1.jpg"
    ) == ("https://cdn.x.example/rest/V1/images/1024/product/images/A/A_1.jpg")
    assert befree_full_size("https://cdn.x.example/rest/V1/images/32/p/A_2.jpg") == (
        "https://cdn.x.example/rest/V1/images/1024/p/A_2.jpg"
    ), "любая ширина"
    assert befree_full_size("https://cdn.x.example/p/A_3.jpg") == "https://cdn.x.example/p/A_3.jpg"

    # Узел «не импортируем» сильнее слова: сумка-брелок в «Товарах для дома» не становится сумкой
    # и не попадает в очередь модератора.
    home = connector.normalize([offer("Товары для дома", "Сумка-брелок")])
    assert home.exclusion_reason == "ignored_node:Товары для дома"


# ── 2MOOD (Admitad 77078): оффер = размер, `<model>` — размер, второй кадр в параметре ────────


@pytest.fixture
async def mood_offers() -> list[RawOffer]:
    adapter = _feed_adapter(MOOD_XML)
    try:
        return [o async for o in adapter.fetch_catalog("77078")]
    finally:
        await adapter.aclose()


# ── Gloria Jeans (Admitad 197406): региональный фид, глубокое дерево с полом в именах ───────────


@pytest.fixture
async def gloria_offers() -> list[RawOffer]:
    adapter = _gloria_adapter()
    try:
        feeds = CONNECTORS["admitad_gloria_jeans"].feed_names
        return [o async for o in adapter.fetch_catalog("197406", feeds=feeds)]
    finally:
        await adapter.aclose()


def test_2mood_fixture_end_to_end(mood_offers: list[RawOffer]) -> None:
    connector = CONNECTORS["admitad_2mood"]
    assert isinstance(connector, Admitad2MoodConnector)
    assert connector.placement == "main", "детского у магазина нет"
    products, report = build_products(connector, mood_offers)

    # Оффер = размер, карточка = `group_id` (модель × цвет); мужского нет, ветка по корню.
    assert (report.offers_total, report.offers_dropped_branch, report.cards_total) == (60, 0, 42)
    assert {p.external_key for p in products} == {o.group_key for o in mood_offers}
    assert all(p.attrs.branch == "women" for p in products)
    by_id = {p.external_key: p for p in products}

    # Косметика, бельё, носки и гольфы, спорт (узлы, в том числе подузел) — мимо; перчатки,
    # митенки, ремни (владелец 29.09), повязки, термобутылки, пропитка — словом; боди — D-0.35.
    assert report.excluded_reasons == {
        "excluded_node:Нижнее белье": 1,
        "excluded_word:боди": 1,
        "excluded_word:гольфы": 1,
        "excluded_word:митенки": 1,
        "excluded_word:носки": 1,
        "excluded_word:перчатки": 1,
        "excluded_word:повязка": 1,
        "excluded_word:пропитка": 1,
        "excluded_word:ремень": 1,
        "excluded_word:термобутылка": 1,
        "ignored_node:Аксессуары / Прочие": 1,
        "ignored_node:Аксессуары / Теплые аксессуары": 3,
        "ignored_node:Косметика": 1,
        "ignored_node:Обувь / Сандалии и мюли": 2,
        "ignored_node:Одежда / Спортивная одежда": 1,
        "ignored_node:Одежда / Спортивная одежда / Свитшоты и худи": 1,
    }
    assert (report.cards_mapped, report.cards_unmapped, report.cards_excluded) == (23, 0, 19)

    # Слово названия перебивает узел, узел остаётся атомиком для карты CRM.
    def cat(key: str) -> tuple[str | None, str | None]:
        return by_id[key].category_key, by_id[key].node_category_key

    assert cat("194618") == ("BOTTOMS_SHORTS", "BOTTOMS_SKIRTS")  # «Шорты» в «Юбках и шортах»
    assert cat("194616") == ("BOTTOMS_SHORTS", "BOTTOMS_SKIRTS")  # «Бермуды» — слово магазина
    assert cat("194647") == ("BOTTOMS_PANTS", "BOTTOMS_SKIRTS")  # «Капри»
    assert cat("215510") == ("TOPS_TSHIRTS", "TOPS_SWEATERS")  # футболка в «Джемперах»
    assert cat("187570") == ("TOPS_TSHIRTS", "TOPS_TOPS")  # майка в «Майках, боди и топах»
    assert cat("203114") == ("OUTERWEAR_RAINCOATS", "OUTERWEAR_JACKETS")
    assert cat("221306") == ("OUTERWEAR_COATS", "OUTERWEAR_JACKETS")
    assert cat("182859") == ("OUTERWEAR_BLAZERS",) * 2  # «Кейп»
    # Халат лежит в «Платьях» — это платье-халат, а не домашняя одежда.
    assert cat("194230") == ("DRESSES_DRESSES",) * 2
    # Подузел по материалу берёт решение предка; корень «Деним» — джинсы.
    assert cat("180021") == ("BOTTOMS_PANTS",) * 2
    assert cat("211741") == ("TOPS_SHIRTS",) * 2
    assert cat("187929") == ("BOTTOMS_JEANS",) * 2
    # «Комплекты» типа не дают: атомик только из слова.
    assert cat("189940") == ("OUTERWEAR_JACKETS", None)  # анорак
    # «Теплые аксессуары», «Прочие», «Сандалии и мюли» не берём (владелец 06.10).
    for key in ("212195", "214173", "195376"):
        assert by_id[key].exclusion_reason is not None, key
    assert cat("188628") == ("BAGS_BAGS",) * 2  # сумка в «Кожаных» остаётся

    # Размеры: буквы по таблице; талия «24/32» — нашей шкалой, сошедшиеся склеены (24/32 и
    # 24/34 → 40, 25/32 и 26/32 → 42), в наличии побеждает доступный; распроданный 30/32 — 46.
    def sku(key: str) -> list[tuple[str, str, ItemSize | None, bool]]:
        return [(k.external_id, k.size_label, k.size, k.available) for k in by_id[key].skus]

    assert sku("196551") == [
        ("4660543673633", "40", ItemSize.APPAREL_40, True),
        ("4660543673640", "42", ItemSize.APPAREL_42, True),
        ("4660543673695", "46", ItemSize.APPAREL_46, False),
    ]
    assert not any("/" in k.size_label for p in products for k in p.skus)
    assert [k.size for k in by_id["194618"].skus] == [ItemSize.APPAREL_40, ItemSize.APPAREL_42]
    assert sku("194647") == [
        ("4660543692764", "XXS", ItemSize.APPAREL_40, True),
        ("4660543692771", "XS", ItemSize.APPAREL_42, True),
    ]
    # Обувь: половинка → нижний целый.
    assert [(k.size_label, k.size) for k in by_id["188350"].skus] == [
        ("37", ItemSize.SHOE_37),
        ("36", ItemSize.SHOE_36),
        ("38", ItemSize.SHOE_38),
        ("38,5", ItemSize.SHOE_38),
    ]
    assert sku("188628") == [("4660543665348", "OS", None, True)]
    # Остаток — параметром: 0 без `available` в фиде — не в наличии (как `<count>`).
    shuba = by_id["221306"]
    assert shuba.available is False
    assert all(k.stock == 0 and not k.available for k in shuba.skus)
    assert [k.stock for k in by_id["196551"].skus] == [4, 6, 0]

    # Карточка: название из `<name>`, цвет и состав из своих параметров, описание магазина.
    card = by_id["196551"]
    assert card.title == "Джинсы клеш FL200"
    assert (card.price, card.old_price, card.vendor) == (14_980, None, None)
    assert (card.attrs.color, card.attrs.materials) == ("синий", ["деним"])
    assert by_id["201015"].attrs.color == "винный"
    assert card.description == (
        "Джинсы клеш FL200: описание модели для фикстуры.\nВторая строка описания, без бренда."
    )
    assert card.erid == "FmErid000"
    assert card.destination_url == (
        "https://fixture-mood.example/collection/dzhinsy/dzhinsy_flare_fl200_golubogo_tsveta/"
    )
    # Кадры: `<picture>` + `adpicture`, приведённый к виду первого; совпадающий не повторяется.
    assert card.pictures == [
        "https://img.fixture-mood.example/upload/iblock/b85/01ofuz4fj0ocy1kva2r4kxdtnzdzilbb.jpg",
        "https://img.fixture-mood.example/upload/iblock/e38/t8xqqb8zaoevy3gfq0a1zebeceiruibp.jpg",
    ]
    assert card.attrs.head_frames == 2
    assert by_id["180021"].pictures == [
        "https://img.fixture-mood.example/upload/iblock/724/est94cjt7rkbmwtx3wn2230269wwp3yh.jpg"
    ]
    # Сырой оффер не тронут: синонимы, остаток и второй кадр живут только в нормализации.
    assert all("Цвет" not in o.params and len(o.pictures) == 1 for o in mood_offers)

    products2, _ = build_products(connector, mood_offers)
    assert [p.content_hash for p in products] == [p.content_hash for p in products2]


def test_2mood_title_sizes_pictures_and_nodes() -> None:
    connector = CONNECTORS["admitad_2mood"]

    def offer(
        path: tuple[str, ...],
        name: str,
        size: str = "S",
        params: dict[str, list[str]] | None = None,
    ) -> RawOffer:
        return RawOffer(
            id="1",
            group_key="g1",
            title=size,
            price=4980,
            old_price=None,
            pictures=["https://x.example/upload/a.jpg"],
            url="https://ad.example/g/x",
            destination_url=None,
            category_id="1",
            category_path=path,
            params={"size": [size], "Цвет товара": ["черный"], **(params or {})},
            attrs={"name": name},
        )

    # `<model>` — размер: слова и заголовок из `<name>`, хвост бренда снят.
    flip = offer(("Обувь", "Сандалии и мюли"), "Вьетнамки 2MOOD", "36")
    assert connector.display_title(flip) == "Вьетнамки"
    # HR5 2026-10-19 (M-2): хвост снимается линейно — полоса пробелов в названии из фида больше
    # не вешает воркер (раньше `\s+2mood$` на 200 тыс. пробелов = ~1 мин на один оффер).
    import time

    t0 = time.perf_counter()
    long_gap = offer(("Одежда",), "a" + " " * 200_000 + "b")
    assert connector.display_title(long_gap) == "A b"
    assert time.perf_counter() - t0 < 0.5
    assert connector.display_title(offer(("Одежда",), "Платье   миди\t 2mood")) == "Платье миди"
    assert connector.display_title(offer(("Одежда",), "топ на бретелях")) == "Топ на бретелях"
    assert connector.product_key(flip) == "g1"
    assert connector.branch_of(flip) == "women"
    assert connector.branch_of(offer(("Одежда", "Брюки"), "Брюки мужские")) is None
    assert connector.branch_of(offer(("Дом",), "Плед")) is None

    # Незнакомый подузел — решение ближайшего предка; спорт — и в подузле.
    def resolve(path: tuple[str, ...], name: str) -> tuple[str | None, str | None, bool]:
        r = connector.resolve_category(offer(path, name))
        return r.category_key, r.node_category_key, r.ignored

    assert resolve(("Одежда", "Брюки", "Шерсть"), "Брюки прямые") == (
        "BOTTOMS_PANTS",
        "BOTTOMS_PANTS",
        False,
    )
    assert resolve(("Одежда", "Спортивная одежда", "Легинсы"), "Леггинсы") == (None, None, True)
    assert resolve(("Аксессуары", "Теплые аксессуары"), "Снуд-капюшон") == (None, None, True)
    # «Боди и топы» узлом не снимаются, сами боди — словом.
    tops = ("Одежда", "Майки, боди и топы", "Боди и топы")
    assert connector.is_excluded(offer(tops, "Топ-халтер")) is None
    assert connector.is_excluded(offer(tops, "Боди с рукавом")) == "excluded_word:боди"
    # Неизвестный узел без слова — очередь модератора.
    unknown = connector.normalize([offer(("Аксессуары", "Новое"), "Гетры", "OS")])
    assert (unknown.category_key, unknown.exclusion_reason) == (None, None)

    assert [waist_size(s) for s in ("24/32", "25/30", "26", "27/34", "31", "33/32")] == [
        ItemSize.APPAREL_40,
        ItemSize.APPAREL_42,
        ItemSize.APPAREL_42,
        ItemSize.APPAREL_44,
        ItemSize.APPAREL_48,
        ItemSize.APPAREL_50,
    ]
    assert (waist_size("S"), waist_size("44"), waist_size("23-25"), waist_size("OS")) == (
        None,
        None,
        None,
        None,
    )

    assert ad_picture("https://www.x.example//upload/iblock/1/a.jpg") == (
        "https://x.example/upload/iblock/1/a.jpg"
    )
    assert ad_picture("https://x.example/upload/a.jpg") == "https://x.example/upload/a.jpg"
    assert ad_picture("") is None and ad_picture("not a url") is None

    # Второй кадр — и в `head_frames`: он кадр представителя, а не чужого цвета.
    two = connector.normalize(
        [
            offer(
                ("Одежда", "Платья"),
                "Платье мини",
                params={
                    "adpicture": ["https://www.x.example//upload/b.jpg"],
                    "Остаток товара": ["3"],
                },
            )
        ]
    )
    assert two.pictures == ["https://x.example/upload/a.jpg", "https://x.example/upload/b.jpg"]
    assert two.attrs.head_frames == 2 and two.skus[0].stock == 3 and two.available
    same = connector.normalize(
        [
            offer(
                ("Одежда", "Платья"),
                "Платье",
                params={"adpicture": ["https://www.x.example//upload/a.jpg"]},
            )
        ]
    )
    assert same.pictures == ["https://x.example/upload/a.jpg"]

    # HR5 2026-10-19 (L-1): кривой остаток («²», 5000 цифр) — остаток неизвестен, а не падение
    # снятия всего магазина.
    for junk in ("²", "①", "9" * 5000):
        odd = connector.normalize(
            [offer(("Одежда", "Платья"), "Платье", params={"Остаток товара": [junk]})]
        )
        assert odd.skus[0].stock is None and odd.available


def test_gloria_fixture_end_to_end(gloria_offers: list[RawOffer]) -> None:
    connector = CONNECTORS["admitad_gloria_jeans"]
    assert isinstance(connector, AdmitadGloriaJeansConnector)
    assert connector.placement == "both"
    assert connector.feed_names == ("москва и МО",)
    assert not any(o.id == "SIB-1" for o in gloria_offers), "прочитан не тот регион"
    products, report = build_products(connector, gloria_offers)

    # Мужчины, «Парни» и косметика — веткой; карточка = оффер (модель × цвет).
    assert (report.offers_total, report.offers_dropped_branch, report.cards_total) == (45, 3, 42)
    by_id = {p.external_key: p for p in products}
    assert "BJN016874-1" not in by_id and "BSU000493-1" not in by_id
    assert "GBU000014-2" not in by_id

    # Бельё и боди — стоп-словом узла (D-0.35), носки и брелоки — словом; спорт, пижамы, перчатки,
    # ремни, украшения, для волос, колготки — узлом. В очередь модератора ничего.
    assert report.excluded_reasons == {
        "excluded_node:Женские боди": 1,
        "excluded_node:Женское нижнее бельё": 1,
        "excluded_word:брелок": 2,
        "excluded_word:носки": 2,
        "ignored_node:Каталог / Дети / Мальчики / Спортивная одежда для мальчиков / "
        "Спортивные брюки для мальчиков": 1,
        "ignored_node:Каталог / Женщины / Женская спортивная одежда / Женские спортивные брюки": 1,
        "ignored_node:Каталог / Женщины / Женские аксессуары / Женские перчатки и варежки / "
        "Женские перчатки": 1,
        "ignored_node:Каталог / Женщины / Женские аксессуары / Женские ремни": 1,
        "ignored_node:Каталог / Женщины / Женские аксессуары / Женские сумки, рюкзаки и кошельки / "
        "Женские сумки": 1,
        "ignored_node:Каталог / Женщины / Женские аксессуары / Женские шарфы и платки / "
        "Женские шарфы": 1,
        "ignored_node:Каталог / Женщины / Женские аксессуары / Женские украшения / "
        "Женские серьги": 1,
        "ignored_node:Каталог / Женщины / Женские пижамы и сорочки / Женские пижамы": 1,
        "ignored_node:Каталог / Подростки / Девочки-подростки / Аксессуары для девочек-подростков"
        " / Аксессуары для волос для девочек-подростков / Заколки для девочек-подростков": 1,
        "ignored_node:Каталог / Подростки / Девочки-подростки / Носки и колготки для "
        "девочек-подростков / Колготки для девочек-подростков": 1,
    }
    assert (report.cards_mapped, report.cards_unmapped, report.cards_excluded) == (26, 0, 16)
    feed = [p for p in products if p.exclusion_reason is None]
    assert sum(p.attrs.branch == "women" for p in feed) == 17
    assert sum(p.attrs.branch == "kids" for p in feed) == 9

    def cat(key: str) -> tuple[str | None, str | None]:
        return by_id[key].category_key, by_id[key].node_category_key

    # Узел решает по префиксу подпути без пола; слово уточняет внутри группы.
    assert cat("GJN037681-1") == ("BOTTOMS_JEANS",) * 2
    assert cat("GTN004740-1") == ("TOPS_TOPS",) * 2  # «топ» в «Женских майках»
    assert cat("GOW004814-1") == ("OUTERWEAR_COATS",) * 2
    assert cat("GFW003852-2") == ("FOOTWEAR_SHOES",) * 2
    # Бомбер в «Женских толстовках» спортивной одежды — куртка: там слово сильнее узла.
    assert cat("GAC025255-2") == ("OUTERWEAR_JACKETS", "TOPS_HOODIES")
    assert cat("GAC025379-1") == ("TOPS_HOODIES",) * 2
    # «Девушки» — взрослая линейка, в женскую ленту.
    assert by_id["GPT011609-1"].attrs.branch == "women"
    assert cat("GPT011609-1") == ("BOTTOMS_PANTS",) * 2

    # Подростки и дети — SWAP Kids с полом вещи; зимний комбинезон остаётся верхней одеждой,
    # школьная юбка — «платья и юбки», наушники-ушки лежат в шапках.
    kids = {p.external_key: p for p in feed if p.attrs.branch == "kids"}
    assert {k: (p.category_key, p.attrs.audience) for k, p in kids.items()} == {
        "BJN017064-1": ("KIDS_BOTTOMS", "BOY"),
        "GJN037254-2": ("KIDS_BOTTOMS", "GIRL"),
        "GAS019787-1": ("KIDS_ACCESSORIES", "GIRL"),
        "GSU001451-1": ("KIDS_DRESSES", "GIRL"),
        "BSU000487-1": ("KIDS_TOPS", "BOY"),
        "BAC015192-2": ("KIDS_OUTERWEAR", "BOY"),  # куртка в «Толстовках»
        "GDR029820-1": ("KIDS_DRESSES", "GIRL"),
        "GAC026399-2": ("KIDS_BOTTOMS", "GIRL"),  # «Легинсы для девочек» — не спортивный узел
        "BOW002620-1": ("KIDS_OUTERWEAR", "BOY"),
    }

    # Две карточки одной модели (`group_id`) двух цветов — разные карточки со своей ценой.
    assert by_id["GJN037681-2"].price == 3199 and by_id["GJN037681-2"].old_price is None

    # Размеров в фиде нет.
    assert all(p.skus == [] and p.has_sizes is False for p in products)
    # Цвет — у каждой карточки ленты, и словарь семей его знает.
    from app.services.shop_color_map import color_family

    assert all(color_family(p.attrs.color) for p in feed), [
        p.attrs.color for p in feed if not color_family(p.attrs.color)
    ]

    card = by_id["GJN037681-1"]
    assert card.title == "Пыльно-розовые широкие джинсы", "хвост бренда снят"
    assert (card.price, card.old_price) == (1999, 3199)
    assert card.vendor == "FIXTURE JEANS" and card.attrs.color == "пыльно-розовый"
    assert card.attrs.materials == ["100% хлопок"]
    assert card.description == (
        "Пыльно-розовые широкие джинсы — описание модели для фикстуры. Вторая фраза без бренда."
    ), "сущности раскрыты, дисклеймер снят"
    assert card.erid == "GjErid000"
    assert card.destination_url == "https://fixture-jeans.example/product/GJN037681-1/item-0"
    # Кадры пресета 1200 вместо 515, порядок фида, потолок 8.
    assert len(card.pictures) == 8
    assert all(u.endswith("_1200Wx1200H.jpg") for p in products for u in p.pictures)
    assert card.pictures[0] == (
        "https://img.fixture-jeans.example/pictures/"
        "Pylno-rozovye-shirokie-dzhinsy_GJN037681-1_01_1200Wx1200H.jpg"
    )
    # Дисклеймер, вклеенный между фразами без пробела, тоже снят.
    assert by_id["BJN017064-1"].description == (
        "Зауженные джинсы для мальчика: описание модели для фикстуры.\n"
        "Вторая фраза после дисклеймера."
    )
    # `<model>` — посадка («oversize»), заголовок из `<name>`.
    assert by_id["GAC023442-2"].title == "Молочное худи из шерпы с вышивкой"

    products2, _ = build_products(connector, gloria_offers)
    assert [p.content_hash for p in products] == [p.content_hash for p in products2]


def _gj_offer(
    path: tuple[str, ...], title: str, *, name: str | None = None, vendor: str | None = None
) -> RawOffer:
    return RawOffer(
        id="GX1-1",
        group_key="GX1",
        title=title,
        price=999,
        old_price=None,
        pictures=["https://cdn.x.example/pictures/A_GX1-1_01_515Wx515H.jpg"],
        url="https://ad.example/g/x/?erid=E",
        destination_url=None,
        category_id="1",
        category_path=path,
        params={"Цвет": ["черный"]},
        attrs={"name": name} if name else {},
        vendor=vendor,
    )


def test_gloria_branch_node_title_and_pictures() -> None:
    connector = CONNECTORS["admitad_gloria_jeans"]
    cat = ("Каталог",)

    def branch(*path: str) -> tuple[str | None, str | None]:
        offer = _gj_offer(cat + path, "Брюки")
        return connector.branch_of(offer), connector.audience_of(offer)

    assert branch("Женщины", "Женские брюки") == ("women", None)
    assert branch("Девушки и парни", "Девушки", "Брюки для девушек") == ("women", None)
    assert branch("Девушки и парни", "Парни", "Брюки для парней") == (None, None)
    assert branch("Мужчины", "Мужские джинсы") == (None, None)
    assert branch("Косметика", "Губы") == (None, None)
    assert branch("Дом", "Кухня и столовая ") == (None, None)
    assert branch("Подростки", "Девочки-подростки", "Брюки для девочек-подростков") == (
        "kids",
        "GIRL",
    )
    assert branch("Подростки", "Мальчики-подростки") == ("kids", "BOY")
    assert branch("Дети", "Девочки", "Легинсы для девочек") == ("kids", "GIRL")
    assert branch("Дети", "Мальчики") == ("kids", "BOY")
    assert branch("Подростки") == (None, None)
    assert connector.branch_of(_gj_offer((), "Брюки")) is None

    # Имя узла без пола; ключ узла — подпуть после сегмента.
    assert type_name("Женские джинсы Клёш") == "джинсы клеш"
    assert type_name("Брюки для девочек-подростков") == "брюки"
    assert type_name("Шапки для мальчиков") == "шапки"
    assert type_name("Другие женские аксессуары") == "другие женские аксессуары"
    teen = _gj_offer(
        cat
        + (
            "Подростки",
            "Девочки-подростки",
            "Брюки для девочек-подростков",
            "Широкие брюки для девочек-подростков",
        ),
        "Брюки",
    )
    assert connector.node_key(teen) == "брюки / широкие брюки"
    assert connector.normalize([teen]).category_key == "KIDS_BOTTOMS"
    assert connector.node_key(_gj_offer(cat + ("Дети", "Мальчики"), "Брюки")) is None

    # Узла нет в словаре ни одним префиксом — атомик по слову; нет слова — очередь модератора.
    novel = cat + ("Подростки", "Девочки-подростки", "Новая ветка")
    rescued = connector.normalize([_gj_offer(novel, "Платье в клетку")])
    assert (rescued.category_key, rescued.node_category_key) == ("KIDS_DRESSES", None)
    queued = connector.normalize([_gj_offer(novel, "Набор наклеек")])
    assert (queued.exclusion_reason, queued.category_key) == (None, None)
    # Голые «Аксессуары»: игрушка-антистресс — стоп-слово, а не детская игрушка в очереди.
    toy = connector.normalize([_gj_offer(cat + ("Женщины", "Женские аксессуары"), "Игрушка")])
    assert toy.exclusion_reason == "excluded_word:игрушка"

    # Заголовок: `<name>`, хвост бренда снят (кириллицей или как `<vendor>`).
    assert strip_brand("Синие джинсы клёш Глория Джинс", "Gloria Jeans") == "Синие джинсы клёш"
    assert strip_brand("синие джинсы  FIXTURE JEANS", "FIXTURE JEANS") == "Синие джинсы"
    assert strip_brand("Глория Джинс", None) == "Глория Джинс", "в пустоту не срезаем"
    assert strip_brand("Джинсы Глория", None) == "Джинсы Глория"
    junk_model = _gj_offer(
        cat + ("Женщины", "Женские футболки и лонгсливы"),
        "oversize",
        name="Футболка оверсайз Глория Джинс",
    )
    assert connector.display_title(junk_model) == "Футболка оверсайз"
    assert connector.product_key(junk_model) == "GX1-1"

    # Кадры: пресет 1200 вместо 515, адрес без пресета не трогается.
    assert gloria_full_size("https://cdn.x.example/pictures/A_B-1_01_515Wx515H.jpg") == (
        "https://cdn.x.example/pictures/A_B-1_01_1200Wx1200H.jpg"
    )
    assert gloria_full_size("https://cdn.x.example/pictures/A.jpg") == (
        "https://cdn.x.example/pictures/A.jpg"
    )

    # Описание: сущности, все редакции дисклеймера, пустое.
    assert clean_gloria_description(
        "Брюки &mdash; на резинке.&nbsp;Карманы.Цвет товара может незначительно отличаться от "
        "реального цвета из‑за особенностей вашего экрана.Хлопок."
    ) == ("Брюки — на резинке. Карманы.\nХлопок.")
    assert (
        clean_gloria_description(
            "Цвет товара может незначительно отличаться от реального оттенка из-за "
            "особенностей экрана."
        )
        is None
    )
    assert clean_gloria_description(None) is None


# ── Выбор фидов программы (`feed_names` / `fetch_catalog(feeds=…)`, 06.10) ─────────────────────


async def _ids(adapter: AdmitadAdapter, feeds: Any = None) -> list[str]:
    try:
        if feeds is None:
            return [o.id async for o in adapter.fetch_catalog("197406")]
        return [o.id async for o in adapter.fetch_catalog("197406", feeds=feeds)]
    finally:
        await adapter.aclose()


async def test_admitad_reads_only_the_named_regional_feed() -> None:
    requests: list[httpx.Request] = []
    ids = await _ids(_gloria_adapter(requests), feeds=("  МОСКВА и  мо ",))
    assert len(ids) == 45 and "SIB-1" not in ids
    fetched = [r.url.path for r in requests if r.url.host == "export.example"]
    assert fetched == ["/feed-1.xml"], "соседний регион не скачивается"


async def test_admitad_without_feed_choice_reads_products_xml_link() -> None:
    assert await _ids(_gloria_adapter()) == ["SIB-1"]


async def test_admitad_all_feeds_in_order_and_sync_dedupes_repeats() -> None:
    ids = await _ids(_gloria_adapter(), feeds=ALL_FEEDS)
    assert ids[0] == "SIB-1" and len(ids) == 46
    # Один каталог в двух фидах: повторы склеивает `build_products`, первый побеждает.
    adapter = _regional_adapter({"фо южный": GLORIA_XML, "фо уральский": GLORIA_XML})
    try:
        raw = [o async for o in adapter.fetch_catalog("197406", feeds=ALL_FEEDS)]
    finally:
        await adapter.aclose()
    _, report = build_products(CONNECTORS["admitad_gloria_jeans"], raw)
    assert (report.offers_total, report.offers_duplicate, report.cards_total) == (90, 45, 42)


async def test_admitad_feed_choice_fails_loudly_without_leaking_links() -> None:
    with pytest.raises(NetworkError) as exc:
        await _ids(_gloria_adapter(), feeds=("москва и МО", "фо уральский"))
    message = str(exc.value)
    assert "фо уральский" in message and "export.example" not in message
    assert CLIENT_SECRET not in message
    with pytest.raises(NetworkError, match="no feeds_info"):
        await _ids(_regional_adapter({"a": GLORIA_XML}, feeds_info=None), feeds=ALL_FEEDS)
    with pytest.raises(NetworkError, match="has no xml_link"):
        await _ids(
            _regional_adapter({"a": GLORIA_XML}, feeds_info=[{"name": "москва и МО"}]),
            feeds=("москва и МО",),
        )
    with pytest.raises(NetworkError, match="empty feed selection"):
        await _ids(_gloria_adapter(), feeds=())
    assert feed_name_key(" Москва и  МО ") == feed_name_key("москва и мо") == "москва и мо"
    assert feed_name_key("Ёлки") == "елки"


def test_only_regional_stores_choose_feeds() -> None:
    """До Gloria Jeans все магазины читали `products_xml_link`; выбор фидов у них не появился."""
    chosen = {k: c.feed_names for k, c in CONNECTORS.items() if c.feed_names is not None}
    assert chosen == {"admitad_gloria_jeans": ("москва и МО",)}


# ── общее ────────────────────────────────────────────────────────────────────────────────────


ALL_CONNECTORS = [
    "admitad_finn_flare",
    "admitad_ostin",
    "admitad_love_republic",
    "admitad_sportmaster",
    "admitad_thecultt",
    "admitad_sela",
    "admitad_ekonika",
    "admitad_gate31",
    "admitad_befree",
    "admitad_2mood",
    "admitad_gloria_jeans",
]


def test_registry_disabled_connectors() -> None:
    assert list(CONNECTORS) == ALL_CONNECTORS
    assert all(isinstance(c, StoreConnector) for c in CONNECTORS.values())
    assert parse_disabled(" Admitad_Sportmaster ,, ") == {"admitad_sportmaster"}
    assert parse_disabled(None) == frozenset()
    enabled = enabled_connectors(
        SimpleNamespace(shop_disabled_connectors="admitad_sportmaster,ostin")
    )
    assert [c.key for c in enabled] == [k for k in ALL_CONNECTORS if k != "admitad_sportmaster"]
    assert [c.key for c in enabled_connectors(object())] == ALL_CONNECTORS
    assert [
        c.key for c in enabled_connectors(SimpleNamespace(shop_disabled_connectors=None))
    ] == ALL_CONNECTORS


def test_jewelry_glasses_and_tights_are_out_of_every_shop_feed() -> None:
    """D-0.43 (владелец 21.09): магазинные ленты это одежда и её аксессуары. Проверяется по
    ИТОГОВОМУ атомику, поэтому правило ловит и узел словаря, и слово названия, и детскую ветку,
    где атомик переводится в KIDS_*."""
    assert EXCLUDED_ATOMICS == {"ACC_JEWELRY", "ACC_GLASSES", "UNDER_TIGHTS"}

    ostin = CONNECTORS["admitad_ostin"]
    women = ostin.normalize(
        [_ostin("w1", "Серьги-кольца, Золотой", vendor_code="LW1-S0", group="Украшения")]
    )
    assert women.exclusion_reason == "excluded_category:ACC_JEWELRY"
    assert women.category_key is None, "категория снимается вместе с карточкой"
    assert women.group_key is None, "иначе узел уехал бы в очередь модератора"

    # детская ветка: без проверки по взрослому атомику серьги стали бы KIDS_ACCESSORIES
    kids = ostin.normalize(
        [
            _ostin(
                "k1",
                "Серьги для девочек, 5 пар, Серебряный",
                vendor_code="OG1-S1",
                root="ДЕВОЧКИ",
                path=("ДЕВОЧКИ", "АКСЕССУАРЫ"),
                group="Украшения",
            )
        ]
    )
    assert kids.exclusion_reason == "excluded_category:ACC_JEWELRY"
    tights = ostin.normalize(
        [
            _ostin(
                "k2",
                "Колготки для девочек, Синий",
                vendor_code="GN1-68",
                root="ДЕВОЧКИ",
                path=("ДЕВОЧКИ", "АКСЕССУАРЫ"),
                group="Носки, колготки",
            )
        ]
    )
    assert tights.exclusion_reason == "excluded_category:UNDER_TIGHTS"

    # слово названия (Gate31, «Новинки коллекции»: у узла типа нет, атомик — из названия)
    gate = CONNECTORS["admitad_gate31"]

    def novelty(offer_id: str, title: str) -> RawOffer:
        return RawOffer(
            id=offer_id,
            group_key=None,
            title=title,
            price=999,
            old_price=None,
            pictures=["https://cdn.example/x.jpg"],
            url="https://ad.example/g/x/?erid=E",
            destination_url=f"https://fixture.example/product/{offer_id}",
            category_id="novelties",
            category_path=("КОЛЛЕКЦИИ", "НОВИНКИ КОЛЛЕКЦИИ"),
            params={"gender": ["female"]},
        )

    assert gate.normalize([novelty("z1", "Серьги с подвесками")]).exclusion_reason == (
        "excluded_category:ACC_JEWELRY"
    )
    assert gate.normalize([novelty("z2", "Солнцезащитные очки")]).exclusion_reason == (
        "excluded_category:ACC_GLASSES"
    )
    # а ремни, сумки, перчатки, шапки и шарфы остаются: это аксессуары одежды
    for title, atomic in (
        ("Ремень из экокожи", "ACC_BELTS"),
        ("Перчатки из шерсти", "ACC_GLOVES"),
        ("Сумка через плечо", "BAGS_BAGS"),
        ("Шапка бини", "ACC_HATS"),
        ("Шарф из шерсти", "ACC_SCARVES"),
    ):
        keep = gate.normalize([novelty("z3", title)])
        assert (keep.exclusion_reason, keep.category_key) == (None, atomic), title


def test_exclusion_tokens_are_exact_not_prefix() -> None:
    connector = CONNECTORS["admitad_finn_flare"]
    assert connector.is_excluded(_ff("j1", "g30", "Браслет из бисера", "580")) is None
    assert connector.is_excluded(_ff("j2", "g31", "Бра без косточек", "544")) == "excluded_word:бра"
    assert connector.is_excluded(_ff("j3", "g32", "Колготки 40 den", "544")) is None
    assert connector.is_excluded(_ff("j4", "g33", "Лонгслив-термобельё", "544")) == (
        "excluded_word:термобелье"
    )


async def test_malformed_xml_becomes_network_error_without_secret() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text="<html>Service temporarily unavailable</html><<<")

    admitad = AdmitadAdapter(
        CLIENT_ID,
        CLIENT_SECRET,
        WEBSITE_ID,
        client=httpx.AsyncClient(transport=httpx.MockTransport(handler)),
    )
    try:
        with pytest.raises(NetworkError) as exc:
            _ = [o async for o in admitad.iter_feed("https://export.example/feed.xml?sig=abc")]
        assert "sig=abc" not in str(exc.value)
    finally:
        await admitad.aclose()


# ── registry.adapter_for: адаптер сети из кредов Settings (стык коннекторов и конфига) ──────────
class _S:
    def __init__(self, **kw: object) -> None:
        self.__dict__.update(kw)


def test_adapter_for_builds_admitad_from_settings() -> None:
    from app.shop.networks.admitad import AdmitadAdapter
    from app.shop.registry import CONNECTORS, adapter_for

    a = adapter_for(
        CONNECTORS["admitad_finn_flare"],
        _S(admitad_client_id="id", admitad_client_secret="s", admitad_website_id=2995110),
    )
    assert isinstance(a, AdmitadAdapter)


def test_adapter_for_refuses_without_credentials() -> None:
    import pytest

    from app.shop.registry import CONNECTORS, NetworkNotConfigured, adapter_for

    with pytest.raises(NetworkNotConfigured):
        adapter_for(CONNECTORS["admitad_finn_flare"], _S(admitad_client_id="id"))
    with pytest.raises(NetworkNotConfigured):
        adapter_for(CONNECTORS["admitad_gate31"], _S())


# ── L-2 (security 21.09): потолки на размер фида и число фото ────────────────────────────────


async def test_endless_feed_stream_is_aborted_by_byte_cap() -> None:
    """Сеть отдаёт поток без конца: разбор обязан оборваться `NetworkError`, а не держать
    задачу до `SYNC_JOB_TIMEOUT_SEC`, растя дерево не-offer элементов."""
    from app.shop.networks.base import YmlStream, iter_yml_offers

    async def endless():  # type: ignore[no-untyped-def]  # AsyncIterator[bytes]
        yield b"<yml_catalog><shop><offers>"
        while True:
            yield b"<junk>" + b"x" * 1024 + b"</junk>"

    got: list[object] = []
    with pytest.raises(NetworkError) as exc:
        async for offer in iter_yml_offers(
            endless(), YmlStream(), source="https://feed.example/f.xml", max_bytes=64 * 1024
        ):
            got.append(offer)
    assert "exceeds" in str(exc.value) and got == []


def test_normalized_card_keeps_at_most_eight_pictures() -> None:
    """`<picture>` пишет магазин, и каждая ссылка — скачивание в медиа-воркере: у карточки их
    не больше восьми (в фикстуре Admitad их десять)."""
    from app.shop.connectors.base import MAX_PICTURES

    connector = CONNECTORS["admitad_finn_flare"]
    raw = RawOffer(
        id="1",
        group_key="g1",
        title="Пальто шерстяное",
        price=9990,
        old_price=None,
        pictures=[f"https://cdn.example/{i}.jpg" for i in range(12)],
        url="https://ad.example/g/1/",
        destination_url=None,
        category_id="c1",
        category_path=("Женщинам", "Одежда", "Пальто"),
        params={"Размер": ["44"]},
    )
    card = connector.normalize([raw])
    assert len(card.pictures) == MAX_PICTURES == 8
    assert card.pictures[0] == "https://cdn.example/0.jpg"
    # Без склейки все кадры — кадры представителя.
    assert card.attrs.head_frames == 8


def test_merged_card_records_colour_boundary_for_frame_order() -> None:
    """D-0.46 × D-0.38: у склеенной карточки галерея = кадры представителя, затем по кадру
    других цветов; `attrs.head_frames` — сколько первых кадров свои. Нейронка переставляет
    только внутри них, иначе первым мог бы встать другой цвет, чем откроет «В магазин»."""
    from app.shop.connectors.base import head_frames

    def _o(oid: str, color: str, pics: list[str]) -> RawOffer:
        return RawOffer(
            id=oid,
            group_key="g",
            title="Платье",
            price=2990,
            old_price=None,
            pictures=pics,
            url=f"https://ad.example/g/{oid}/",
            destination_url=None,
            category_id="c1",
            category_path=("Женщинам", "Платья"),
            params={"Цвет": [color]},
        )

    head = _o("1", "Бежевый", ["https://cdn.example/b1.jpg", "https://cdn.example/b2.jpg"])
    grey = _o("2", "Серый", ["https://cdn.example/g1.jpg", "https://cdn.example/g2.jpg"])
    connector = CONNECTORS["admitad_finn_flare"]
    pictures = connector.gallery([head, grey])
    assert pictures == [
        "https://cdn.example/b1.jpg",
        "https://cdn.example/b2.jpg",
        "https://cdn.example/g1.jpg",
    ]
    assert head_frames(pictures, head) == 2
    # Совпавший кадр у другого цвета в галерею не попадает и границу не двигает.
    same = _o("3", "Чёрный", ["https://cdn.example/b1.jpg"])
    assert head_frames(connector.gallery([head, same]), head) == 2


# ── QA 21.09, дефект 2: след происхождения категории ─────────────────────────────────────────


def test_node_category_key_marks_where_the_atomic_came_from(
    admitad_offers: list[RawOffer], gate31_offers: list[RawOffer]
) -> None:
    """У Finn Flare атомик даёт узел дерева (`node_category_key` заполнен), у «Новинок» Gate31 —
    слово названия (`node_category_key` пуст, и слой данных не клеит узел к атомику)."""
    ff, _r = build_products(CONNECTORS["admitad_finn_flare"], admitad_offers)
    mapped = [p for p in ff if p.category_key]
    assert mapped and all(p.node_category_key for p in mapped)

    gate, _r2 = build_products(CONNECTORS["admitad_gate31"], gate31_offers)
    by_key = {p.external_key: p for p in gate if p.category_key}
    dress = by_key["platie-mayki-iz-mohera"]
    assert dress.category_key == "DRESSES_DRESSES" and dress.node_category_key is None


def _sport_skus(
    size: str, *, node: str = "Шорты, велосипедки", **kw: Any
) -> list[tuple[str, str | None]]:
    """(метка, код) SKU одной карточки Спортмастера со строкой размеров `size`."""
    connector = CONNECTORS["admitad_sportmaster"]
    products, _report = build_products(
        connector, [_sport("s1", "Шорты женские", node=node, size=size, **kw)]
    )
    assert len(products) == 1
    return [(k.size_label, k.size.value if k.size else None) for k in products[0].skus]


def test_sportmaster_sizes_are_parsed_into_our_scale() -> None:
    """Владелец 23.09: «надо распарсивать их размеры и показывать по нормальному». Диапазон
    раскладывается по членам шкалы, граница вне шкалы отпадает, диапазон целиком вне шкалы и
    незнакомый токен остаются меткой без `size` (видно, не фильтруется); «Без размера» — без SKU."""
    assert _sport_skus("42,44,46,48") == [
        ("42", "APPAREL_42"),
        ("44", "APPAREL_44"),
        ("46", "APPAREL_46"),
        ("48", "APPAREL_48"),
    ]
    assert _sport_skus("44-46,48-50,56-58") == [
        ("44", "APPAREL_44"),
        ("46", "APPAREL_46"),
        ("48", "APPAREL_48"),
        ("50", "APPAREL_50"),
        ("56", "APPAREL_56"),
    ]
    assert _sport_skus("S,M,L") == [("S", "APPAREL_44"), ("M", "APPAREL_46"), ("L", "APPAREL_48")]
    assert _sport_skus("46/R,48/R,54/32") == [
        ("46/R", "APPAREL_46"),
        ("48/R", "APPAREL_48"),
        ("54/32", "APPAREL_54"),
    ]
    assert _sport_skus("58,60-62,GXL") == [("58", None), ("60-62", None), ("GXL", None)]
    # Повтор размера из двух токенов («40-42,42-44») — один SKU на размер.
    assert _sport_skus("40-42,42-44") == [
        ("40", "APPAREL_40"),
        ("42", "APPAREL_42"),
        ("44", "APPAREL_44"),
    ]
    connector = CONNECTORS["admitad_sportmaster"]
    products, _ = build_products(connector, [_sport("s2", "Шорты женские", size="Без размера")])
    assert products[0].skus == [] and products[0].has_sizes is False
    products, _ = build_products(connector, [_sport("s3", "Шорты женские", size="Б/р")])
    assert products[0].skus == [] and products[0].has_sizes is False
    # Ключ SKU — оффер + метка: уникален на карточку, стабилен между снятиями.
    products, _ = build_products(connector, [_sport("s4", "Шорты женские", size="44,46")])
    assert [k.external_id for k in products[0].skus] == ["s4:44", "s4:46"]
    assert all(k.stock is None and k.out_url for k in products[0].skus)


def test_sportmaster_shoe_halves_and_kids_ranges() -> None:
    """Обувь: половинка остаётся меткой «42.5», `size` — нижний целый (SHOE_42). Детская
    ветка: рост-диапазон «146-152» раскладывается по шкале роста; «158-164» после расширения
    шкалы (владелец 23.09) даёт и 158, и 164, а «176-182» — только 176."""
    assert _sport_skus("39,40,42.5,43.5", node="Кроссовки") == [
        ("39", "SHOE_39"),
        ("40", "SHOE_40"),
        ("42.5", "SHOE_42"),
        ("43.5", "SHOE_43"),
    ]
    kids = _sport_skus(
        "98-104,146-152,158-164,176-182",
        node="Куртки",
        pol=("Девочки", "женский"),
        age="Дети",
    )
    assert kids == [
        ("98", "KIDS_H_98"),
        ("104", "KIDS_H_104"),
        ("146", "KIDS_H_146"),
        ("152", "KIDS_H_152"),
        ("158", "KIDS_H_158"),
        ("164", "KIDS_H_164"),
        ("176", "KIDS_H_176"),
    ]
    # Детская обувь в сантиметрах стельки: одна дробь не «.5» — и вся строка остаётся метками
    # без размера, включая целые: «19» там 19 см, а не размер 19 (в цифрах не отличить).
    assert _sport_skus(
        "15.2,16.5,19,20.3", node="Кроссовки", pol=("Мальчики", "унисекс"), age="Дети"
    ) == [("15.2", None), ("16.5", None), ("19", None), ("20.3", None)]
    # Целые детские размеры без сантиметров — по шкале детской обуви.
    assert _sport_skus("28,29", node="Кроссовки", pol=("Мальчики", "унисекс"), age="Дети") == [
        ("28", "KIDS_S_28"),
        ("29", "KIDS_S_29"),
    ]


def test_ostin_old_price_is_the_representatives() -> None:
    """M11: цвета склеенной карточки одной цены могут нести разные `oldprice`. Перечёркнутая
    цена — того цвета, чьи цена и ссылка на карточке (представитель в продаже), а не соседнего:
    младший цвет распродан, его скидка к карточке отношения уже не имеет."""
    from dataclasses import replace

    connector = CONNECTORS["admitad_ostin"]
    gone = replace(
        _ostin("o1", "Свитшот, Бежевый", vendor_code="OW09-01", color="Бежевый", price=1999),
        old_price=2999,
        available=False,
    )
    live = _ostin("o2", "Свитшот, Черный", vendor_code="OW09-99", color="Черный", price=1999)
    (group,) = connector.regroup({"OW09": [live, gone]}).values()
    card = connector.normalize(group)
    assert card.price == 1999 and card.out_url == live.url
    assert card.old_price is None, "скидка распроданного цвета не рисуется на живом"


# ── Пол детской вещи по сегменту фида (план ленты 25.09, Ф3) ─────────────────────────────────


@pytest.mark.parametrize(
    ("connector", "fixture"),
    [
        (AdmitadOstinConnector, "ostin_offers"),
        (AdmitadSelaConnector, "sela_offers"),
        (AdmitadSportmasterConnector, "sport_offers"),
        (AdmitadGloriaJeansConnector, "gloria_offers"),
    ],
)
def test_kids_cards_keep_the_feed_segment_as_audience(
    connector: type[StoreConnector], fixture: str, request: pytest.FixtureRequest
) -> None:
    """До 25.09 коннекторы выбрасывали «Девочки / Мальчики». Теперь детская карточка несёт пол
    вещи в `attrs.audience`, а у взрослой ключа нет вовсе — её `content_hash` не меняется, и
    снятие не переписывает взрослый каталог."""
    offers = request.getfixturevalue(fixture)
    products, _ = build_products(connector(), offers)
    kids = [p for p in products if p.attrs.branch == "kids"]
    adult = [p for p in products if p.attrs.branch == "women"]
    assert kids and adult
    audiences = {p.attrs.as_dict().get("audience") for p in kids}
    assert {"GIRL", "BOY"} <= audiences
    assert audiences <= {"GIRL", "BOY", "UNISEX", None}
    assert all("audience" not in p.attrs.as_dict() for p in adult)


def test_sportmaster_both_kids_audiences_is_unisex() -> None:
    conn = AdmitadSportmasterConnector()

    def offer(pol: str) -> RawOffer:
        return RawOffer(
            id="1",
            group_key=None,
            title="Куртка",
            price=100,
            old_price=None,
            pictures=[],
            url="https://x.example/",
            destination_url=None,
            category_id=None,
            category_path=(),
            params={"Пол": [pol], "Возраст": ["Дети"]},
        )

    assert conn.audience_of(offer("Мальчики,Девочки")) == "UNISEX"
    assert conn.audience_of(offer("Девочки")) == "GIRL"
    assert conn.audience_of(offer("Мальчики")) == "BOY"
    assert conn.audience_of(offer("унисекс")) is None


def test_pictures_without_http_scheme_never_reach_the_card() -> None:
    """Security 07.10, L-1: строку без схемы `storage.url()` принял бы за ключ нашего бакета."""
    connector = CONNECTORS["admitad_gloria_jeans"]
    offer = _gj_offer(("Каталог", "Женщины", "Женские брюки"), "Брюки")
    offer = dataclasses.replace(
        offer,
        pictures=["tryon/abc.jpg", "javascript:alert(1)", "HTTPS://cdn.x.example/a_515Wx515H.jpg"],
    )
    assert connector.normalize([offer]).pictures == ["HTTPS://cdn.x.example/a_1200Wx1200H.jpg"]
