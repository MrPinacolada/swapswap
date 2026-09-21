"""SWAP Shop: адаптеры сетей и коннекторы магазинов на фикстурах реальных фидов (бренды заменены).

Сети нет: адаптеры ходят через `httpx.MockTransport`, который отдаёт файлы из
`tests/fixtures/shop/`. Секреты в тестах фейковые и в сообщения ошибок попадать не должны.
"""

from __future__ import annotations

import base64
import re
import xml.etree.ElementTree as ET
from collections.abc import AsyncIterator
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest

from app.models.enums import ItemSize
from app.shop.connectors.admitad_finn_flare import AdmitadFinnFlareConnector
from app.shop.connectors.base import StoreConnector
from app.shop.connectors.gdeslon_zarina import GdeSlonZarinaConnector
from app.shop.dto import NormalizedProduct, RawOffer
from app.shop.networks.admitad import AdmitadAdapter, parse_legal_info
from app.shop.networks.base import HttpSession, NetworkError, append_query, redact_url
from app.shop.networks.gdeslon import GdeSlonAdapter, parse_advertiser, parse_erid
from app.shop.registry import CONNECTORS, enabled_connectors, parse_disabled
from app.shop.sync import build_products

FIXTURES = Path(__file__).parent / "fixtures" / "shop"
ADMITAD_XML = (FIXTURES / "admitad_apparel.xml").read_bytes()
GDESLON_PAGE = (FIXTURES / "gdeslon_apparel_page1.xml").read_bytes()
GDESLON_SHOPS = (FIXTURES / "gdeslon_shops.xml").read_bytes()

CLIENT_ID = "test-client-id"
CLIENT_SECRET = "test-client-secret"  # noqa: S105 — фейк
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


# ── GdeSlon ──────────────────────────────────────────────────────────────────────────────────


def _yml_page(offers: list[ET.Element], total: int) -> bytes:
    root = ET.Element("yml_catalog", {"date": "2026-09-20 12:38:13"})
    info = ET.SubElement(root, "info")
    ET.SubElement(info, "documents_number").text = str(total)
    container = ET.SubElement(root, "offers")
    container.extend(offers)
    return bytes(ET.tostring(root, encoding="utf-8", xml_declaration=True))


def _gdeslon_transport(
    requests: list[httpx.Request], *, page_size: int | None = None
) -> httpx.MockTransport:
    all_offers = list(ET.fromstring(GDESLON_PAGE).iter("offer"))  # noqa: S314 — фикстура

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        assert (
            request.url.params.get("_gs_at") == GS_TOKEN
            or request.url.params.get("api_token") == GS_TOKEN
        ), "ключ сети в query"
        if request.url.path == "/api/users/shops.xml":
            return httpx.Response(200, content=GDESLON_SHOPS)
        if request.url.path == "/api/search.xml":
            assert request.url.params["m"] == "110385"
            page = int(request.url.params["p"])
            if page_size is None:
                body = GDESLON_PAGE if page == 1 else _yml_page([], len(all_offers))
            else:
                chunk = all_offers[(page - 1) * page_size : page * page_size]
                body = _yml_page(chunk, len(all_offers))
            return httpx.Response(200, content=body)
        return httpx.Response(404)

    return httpx.MockTransport(handler)


def _gdeslon_adapter(
    requests: list[httpx.Request], *, page_size: int = 100, sleeps: list[float] | None = None
) -> GdeSlonAdapter:
    async def sleep(s: float) -> None:
        if sleeps is not None:
            sleeps.append(s)

    client = httpx.AsyncClient(
        transport=_gdeslon_transport(requests, page_size=None if page_size == 100 else page_size)
    )
    return GdeSlonAdapter(GS_TOKEN, client=client, page_size=page_size, sleep=sleep)


@pytest.fixture
async def zarina_offers() -> list[RawOffer]:
    adapter = _gdeslon_adapter([])
    try:
        return [o async for o in adapter.fetch_catalog("110385")]
    finally:
        await adapter.aclose()


async def test_gdeslon_search_pages_until_documents_number() -> None:
    requests: list[httpx.Request] = []
    sleeps: list[float] = []
    adapter = _gdeslon_adapter(requests, sleeps=sleeps)
    try:
        offers = [o async for o in adapter.fetch_catalog("110385")]
    finally:
        await adapter.aclose()
    assert len(offers) == 38
    assert [r.url.params["p"] for r in requests] == ["1"], "38 ≤ documents_number: вторая не нужна"
    assert sleeps == []

    first = offers[0]
    assert first.id == "11568664644605706000"
    assert first.attrs["article"] == "FX2603122808-38"
    assert first.category_id == "1116"
    assert first.category_path == ()
    assert first.params == {}
    assert first.erid == "2SDnjXXXXXX"
    assert "goto=" in first.url
    assert first.destination_url == "https://fixture.example/catalog/product/FX2603122808-38"
    assert first.pictures == ["https://cdn.example/commodities/x/big.jpg"]
    assert first.attrs["original_picture"] == "https://cdn.example/orig/x.webp"
    assert first.stock is None and first.available is True
    assert (first.price, first.old_price) == (1799, 1799)

    # постранично: 20 + 18, пауза между страницами одна, третьей страницы нет
    requests.clear()
    sleeps.clear()
    adapter = _gdeslon_adapter(requests, page_size=20, sleeps=sleeps)
    try:
        paged = [o async for o in adapter.fetch_catalog("110385")]
    finally:
        await adapter.aclose()
    assert len(paged) == 38
    assert [r.url.params["p"] for r in requests] == ["1", "2"]
    assert sleeps == [0.3]

    # 19 + 19 = ровно documents_number: останавливаемся по счётчику, не ходим за пустой третьей
    requests.clear()
    adapter = _gdeslon_adapter(requests, page_size=19)
    try:
        assert len([o async for o in adapter.fetch_catalog("110385")]) == 38
    finally:
        await adapter.aclose()
    assert [r.url.params["p"] for r in requests] == ["1", "2"]


async def test_gdeslon_token_never_reaches_httpx_log(caplog: pytest.LogCaptureFixture) -> None:
    requests: list[httpx.Request] = []
    adapter = _gdeslon_adapter(requests)
    with caplog.at_level("INFO", logger="httpx"):
        try:
            await adapter.fetch_store("110385")
            _ = [o async for o in adapter.fetch_catalog("110385")]
        finally:
            await adapter.aclose()
    httpx_lines = [r.getMessage() for r in caplog.records if r.name == "httpx"]
    assert httpx_lines, "httpx пишет строку на запрос — на ней и проверяем маску"
    assert all(GS_TOKEN not in line for line in httpx_lines), httpx_lines
    assert any("_gs_at=***" in line for line in httpx_lines)
    assert any("api_token=***" in line for line in httpx_lines)


async def test_gdeslon_fetch_store_from_shops_xml() -> None:
    requests: list[httpx.Request] = []
    adapter = _gdeslon_adapter(requests)
    try:
        store = await adapter.fetch_store("110385")
        with pytest.raises(NetworkError):
            await adapter.fetch_store("999999")
    finally:
        await adapter.aclose()
    assert store.external_id == "110385"
    assert store.name == "fixture.example"
    assert store.site_url == "https://fixture.example/"
    assert store.logo_url == "https://cdn.example/logos/big.png"
    assert store.kind == "Физическое лицо"
    assert store.ad_mark_text
    assert store.ad_mark_text.startswith("Реклама. Рекламодатель АО «ФИКСТУРА»")
    assert store.erid_default == "2SDnjXXXXXX"
    assert (store.legal_name, store.inn) == ("АО «ФИКСТУРА»", "0000000000")
    assert [(t.id, t.title, t.rate) for t in store.tariffs][:2] == [
        ("1898", "Оплаченный заказ", "8.0"),
        ("1899", "Оплаченный заказ с применением промокода", "2.0"),
    ]
    from app.models.enums import ShopNetwork
    from app.services.shop_service import build_out_url

    assert build_out_url(ShopNetwork.GDESLON, "https://af.example/cm/k/?mid=1&goto=x", "sess") == (
        "https://af.example/cm/k/?mid=1&goto=x"
    ), "имя SubID-параметра у сети не выяснено: ссылка как есть"
    assert parse_erid("… https://fixture.example/ erid 2SDnjAbC") == "2SDnjAbC"
    assert parse_advertiser("Реклама. Рекламодатель ООО «Ромашка» ИНН 7700000000, x") == (
        "ООО «Ромашка»",
        "7700000000",
    )


def test_zarina_fixture_end_to_end(zarina_offers: list[RawOffer]) -> None:
    connector = CONNECTORS["gdeslon_zarina"]
    assert isinstance(connector, GdeSlonZarinaConnector)
    products, report = build_products(connector, zarina_offers)

    assert report.offers_total == 38
    assert report.offers_duplicate == 5, "дубли на границах страниц считаются один раз"
    assert report.offers_dropped_branch == 0
    assert report.cards_total == 25

    # бельё исключено по словам
    excluded = {p.external_key: p.exclusion_reason for p in products if p.exclusion_reason}
    assert excluded == {
        "FX2605122606": "excluded_word:бюстгальтер",
        "FX2605121908": "excluded_word:трусы",
        "BRAZ5L26": "excluded_word:трусы",
        "FX2605121902": "excluded_word:трусы",
        "MICRO5L26": "excluded_word:бюстгальтер",
    }
    assert report.cards_excluded == 5

    # варианты одного артикула → одна карточка, без размеров
    pants = next(p for p in products if p.external_key == "FX2603122808")
    assert pants.has_sizes is False
    assert pants.skus == []
    assert pants.title == "Домашние брюки из ажурного хлопка"
    assert pants.price == 1299, "минимум по вариантам"
    assert pants.old_price == 1799
    assert pants.category_key == "BOTTOMS_PANTS"
    assert pants.erid == "2SDnjXXXXXX"
    assert "goto=" in pants.out_url
    assert pants.destination_url == "https://fixture.example/catalog/product/FX2603122808-20"
    assert "af.example" not in pants.destination_url
    assert len(pants.pictures) == 1
    assert pants.attrs.branch == "women"
    assert pants.attrs.color is None
    assert pants.external_category_id == "1116"
    assert len([p for p in products if p.external_key == "TOP0326"]) == 1

    # атомик из слова названия, а не из gs_category_id
    by_title = {p.title: p.category_key for p in products}
    assert by_title["Джинсы широкие с высокой посадкой"] == "BOTTOMS_JEANS"
    assert by_title["Юбка миди из искусственной замши"] == "BOTTOMS_SKIRTS"
    assert by_title["Куртка оверсайз из пальтовой ткани"] == "OUTERWEAR_JACKETS"
    assert by_title["Толстовка с вышивкой на груди"] == "TOPS_HOODIES"
    assert by_title["Жилет утепленный"] == "OUTERWEAR_VESTS"
    assert by_title["Джинсовая рубашка"] == "TOPS_SHIRTS"
    assert by_title["Базовая майка из хлопка"] == "TOPS_TSHIRTS"
    assert by_title["Джоггеры с контрастными деталями"] == "BOTTOMS_PANTS"
    assert report.cards_mapped == 20
    assert report.cards_unmapped == 0


def test_zarina_mens_dropped_and_unmapped_gets_group_hint() -> None:
    connector = CONNECTORS["gdeslon_zarina"]

    def gs(offer_id: str, article: str, title: str, gs_category: str) -> RawOffer:
        return RawOffer(
            id=offer_id,
            group_key=article,
            title=title,
            price=999,
            old_price=None,
            pictures=["https://cdn.example/x.jpg"],
            url="https://af.example/cm/k/?mid=110385&goto=x&erid=E",
            destination_url="https://fixture.example/p",
            category_id=gs_category,
            category_path=(),
            attrs={"article": article, "tagging_ads": "Реклама erid E"},
            erid="E",
        )

    offers = [
        gs("1", "M1-1", "Футболка мужская базовая", "1924"),
        gs("2", "K1-1", "Комплект из двух предметов", "1924"),
        gs("3", "K1-2", "Комплект из двух предметов", "1924"),
        gs("4", "X1-1", "Нечто без имени", "4242"),
    ]
    products, report = build_products(connector, offers)
    assert report.offers_dropped_branch == 1
    assert {p.external_key for p in products} == {"K1", "X1"}
    kit = next(p for p in products if p.external_key == "K1")
    assert (kit.category_key, kit.group_key, kit.exclusion_reason) == (None, "TOPS", None)
    other = next(p for p in products if p.external_key == "X1")
    assert (other.category_key, other.group_key) == (None, None)
    assert report.cards_unmapped == 2
    assert report.unmapped_nodes["1924"].group_key == "TOPS"
    assert report.unmapped_nodes["4242"].group_key is None
    nodes = report.as_dict()["unmapped_nodes"]
    assert isinstance(nodes, list)
    assert nodes[0]["examples"] == ["Комплект из двух предметов"]


# ── общее ────────────────────────────────────────────────────────────────────────────────────


def test_registry_disabled_connectors() -> None:
    assert set(CONNECTORS) == {"admitad_finn_flare", "gdeslon_zarina"}
    assert all(isinstance(c, StoreConnector) for c in CONNECTORS.values())
    assert parse_disabled(" Gdeslon_Zarina ,, ") == {"gdeslon_zarina"}
    assert parse_disabled(None) == frozenset()
    enabled = enabled_connectors(SimpleNamespace(shop_disabled_connectors="gdeslon_zarina"))
    assert [c.key for c in enabled] == ["admitad_finn_flare"]
    assert [c.key for c in enabled_connectors(object())] == ["admitad_finn_flare", "gdeslon_zarina"]
    assert [c.key for c in enabled_connectors(SimpleNamespace(shop_disabled_connectors=None))] == [
        "admitad_finn_flare",
        "gdeslon_zarina",
    ]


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

    adapter = GdeSlonAdapter(
        GS_TOKEN, client=httpx.AsyncClient(transport=httpx.MockTransport(handler)), sleep=_no_sleep
    )
    try:
        with pytest.raises(NetworkError) as exc:
            _ = [o async for o in adapter.fetch_catalog("110385")]
        assert GS_TOKEN not in str(exc.value)
        with pytest.raises(NetworkError):
            await adapter.fetch_store("110385")
    finally:
        await adapter.aclose()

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


def test_adapter_for_builds_gdeslon_from_settings() -> None:
    from app.shop.networks.gdeslon import GdeSlonAdapter
    from app.shop.registry import CONNECTORS, adapter_for

    a = adapter_for(CONNECTORS["gdeslon_zarina"], _S(gdeslon_api_token="t"))
    assert isinstance(a, GdeSlonAdapter)


def test_adapter_for_refuses_without_credentials() -> None:
    import pytest

    from app.shop.registry import CONNECTORS, NetworkNotConfigured, adapter_for

    with pytest.raises(NetworkNotConfigured):
        adapter_for(CONNECTORS["admitad_finn_flare"], _S(admitad_client_id="id"))
    with pytest.raises(NetworkNotConfigured):
        adapter_for(CONNECTORS["gdeslon_zarina"], _S())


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


# ── QA 21.09, дефект 2: след происхождения категории ─────────────────────────────────────────


def test_node_category_key_marks_where_the_atomic_came_from(
    admitad_offers: list[RawOffer], zarina_offers: list[RawOffer]
) -> None:
    """У Finn Flare атомик даёт узел дерева (`node_category_key` заполнен), у Zarina —
    слово названия (`node_category_key` пуст, и слой данных не клеит узел к атомику)."""
    ff, _r = build_products(CONNECTORS["admitad_finn_flare"], admitad_offers)
    mapped = [p for p in ff if p.category_key]
    assert mapped and all(p.node_category_key for p in mapped)

    zar, _r2 = build_products(CONNECTORS["gdeslon_zarina"], zarina_offers)
    by_title = {p.title: p for p in zar if p.category_key}
    jeans = by_title["Джинсы широкие с высокой посадкой"]
    assert jeans.category_key == "BOTTOMS_JEANS" and jeans.node_category_key is None
