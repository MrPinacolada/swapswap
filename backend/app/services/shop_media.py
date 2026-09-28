"""Медиа товара SWAP Shop: оригинал с CDN магазина → превью + пред-размытая нижняя полоса (D-0.20).

Полоса — это само фото под тёмным стеклом: нижние 144/720 высоты карточки, гауссов блюр 3 pt,
скрим `rgba(39,33,40,0.10)`, верхняя кромка мягкая 40 pt (альфа 0 → 1). Считается на бэке один
раз на картинку, потому что на линиях 0.1.0/0.1.1 нет `expo-blur`, а при 3 px и 10 % живой блюр
в колоде и не нужен (00-roadmap, запись 2026-09-19). Размеры в pt заданы в масштабе карточки
высотой 720; превью выше — множитель `H / 720`.

Ключи S3 публичные (`shop/…`, см. `storage._PUBLIC_PREFIXES`): товарные фото магазина — не ПД.
Ключ картинки — `shop/{store_id}/{product_id}/{digest(src)}.{ext}`: `storage.put` ставит
`immutable`-кэш на год, поэтому индексный ключ (`0.jpg`) при смене первой картинки отдавал бы
старую на всех клиентах до конца жизни установки. Дайджест `src` — это и есть идемпотентность
«по src».

Скачивание: только http(s), не IP-литералы приватных диапазонов (фид — полудоверенный источник:
ссылку в нём пишет магазин), только `image/*`, потоково с потолком `max_photo_bytes` (8 МБ, как у
вещей). Провал одной картинки не роняет карточку: элемент остаётся необработанным (строкой) и
подбирается следующим запуском.
"""

from __future__ import annotations

import asyncio
import hashlib
import io
import ipaddress
import logging
import socket
import time
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from typing import Any, Literal
from urllib.parse import urlsplit

import httpx
from PIL import Image, ImageFilter
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import get_settings
from app.models.shop import ShopProduct
from app.services.images import FEED_EXTRA_FORMATS, InvalidImage, process_image_full_async
from app.services.shop_sync_service import media_fails, picture_src
from app.services.storage import StorageProvider

_log = logging.getLogger("swap.shop.media")

# Геометрия карточки (D-0.20) в pt. Опора 600: живая карточка колоды на телефоне 390 pt ≈ 598 pt
# (SwipeDeck: flex с paddingBottom 38), а клиент выравнивает полосу с фото, не тянет её на 144
# (при блюре 3 pt шов двоился бы). Итого 144/600 = 24 % превью → ровно 144 pt на живой карточке.
CARD_HEIGHT_PT = 600
BAND_HEIGHT_PT = 144
BAND_BLUR_PT = 3.0
BAND_EDGE_PT = 40
BAND_SCRIM_RGB = (39, 33, 40)
BAND_SCRIM_ALPHA = 0.10

DOWNLOAD_TIMEOUT_SEC = 20.0
# Сколько живёт положительный вердикт резолва хоста (прод 24.09: на импорте нового магазина DNS
# за 4 минуты отказал 10 946 раз — тысячи одинаковых getaddrinfo на один CDN). Держим только
# «адреса публичные»; отказ не кэшируется. Минута не ослабляет гард: между нашей проверкой и
# соединением httpx резолвит имя заново и без кэша, это окно у проверки было всегда.
RESOLVE_OK_TTL_SEC = 60.0
# Параллельных скачиваний на одну карточку: CDN магазина — не наш, и пачка из пяти картинок
# по одной карточке не должна выглядеть как скан.
DOWNLOADS_PER_PRODUCT = 3


class TransientFetchError(Exception):
    """Кадр не скачался по причине, которая ничего не говорит о самой ссылке: DNS не ответил,
    таймаут, обрыв, 5xx/408/429 от CDN. Такой провал не засчитывается в `MEDIA_DEAD_AFTER`:
    иначе сбой сети на импорте крупного магазина хоронил бы живые кадры навсегда."""


class UrlRejected(httpx.RequestError):
    """Гард отверг адрес перехода по редиректу. `verdict` — почему (см. `url_verdict`)."""

    def __init__(self, verdict: str, *, request: httpx.Request) -> None:
        super().__init__(f"url rejected ({verdict})", request=request)
        self.verdict = verdict


Fetch = Callable[[str], Awaitable[bytes | None]]
#: Загрузка с меткой версии: (байты, ETag или Last-Modified) — чтобы позже понять, сменился ли
#: кадр под тем же адресом (роадмап Shop §7 п.7 «ETag-проверка», построено 23.09).
FetchMeta = Callable[[str], Awaitable[tuple[bytes, str | None] | None]]
#: HEAD-запрос: текущая метка версии кадра по адресу, None — не узнать (сеть, нет заголовка).
Head = Callable[[str], Awaitable[str | None]]

# Сколько ПЕРВЫХ кадров карточки готовить при снятии фида (владелец 21.09): те, что человек
# видит сразу; остальные — по сигналу из ленты (`POST /shop/products/{id}/photos`). Мобилка
# зеркалит числом `SHOP_PREFETCH_FRAMES` в `lib/shopCard.ts`. Жило в `workers/shop.py`; переехало
# сюда, потому что теперь нужно и `shop_frames` (какие кадры досылать после перестановки), а
# сервисам импортировать воркер нельзя.
FEED_PREFETCH_FRAMES = 3


# ── Полоса ───────────────────────────────────────────────────────────────────────────────────


def band_geometry(height: int) -> tuple[int, float, int]:
    """(высота полосы px, радиус блюра px, высота мягкой кромки px) для превью высотой `height`."""
    scale = height / CARD_HEIGHT_PT
    band_h = max(1, round(BAND_HEIGHT_PT * scale))
    radius = BAND_BLUR_PT * scale
    edge = min(band_h, max(1, round(BAND_EDGE_PT * scale)))
    return band_h, radius, edge


def make_band_png(preview: bytes) -> bytes:
    """PNG с альфой: нижняя полоса превью, размытая, под скримом, с мягкой верхней кромкой.

    Блюр считается по области чуть выше полосы и потом обрезается: иначе у верхнего края полосы
    гаусс смешивался бы с пустотой и давал светлую линию ровно там, где кромка должна быть
    незаметной.
    """
    with Image.open(io.BytesIO(preview)) as src:
        img = src.convert("RGB")
    width, height = img.size
    band_h, radius, edge = band_geometry(height)
    margin = int(radius * 3) + 1
    top = max(0, height - band_h - margin)
    region = img.crop((0, top, width, height))
    if radius > 0:
        region = region.filter(ImageFilter.GaussianBlur(radius))
    band = region.crop((0, region.height - band_h, width, region.height))

    scrim = Image.new("RGB", band.size, BAND_SCRIM_RGB)
    band = Image.blend(band, scrim, BAND_SCRIM_ALPHA)

    # Маска: 0 на самом верху, линейно до 255 на высоте кромки, ниже — сплошная.
    mask = Image.new("L", (width, band_h), 255)
    ramp = Image.new("L", (1, edge))
    ramp.putdata([round(255 * y / (edge - 1)) if edge > 1 else 0 for y in range(edge)])
    mask.paste(ramp.resize((width, edge), Image.Resampling.NEAREST), (0, 0))
    band.putalpha(mask)

    out = io.BytesIO()
    band.save(out, format="PNG", optimize=True)
    return out.getvalue()


# ── Скачивание ───────────────────────────────────────────────────────────────────────────────


def _ip_forbidden(ip: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    return (
        ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_multicast
        or ip.is_reserved
        or ip.is_unspecified
    )


def url_allowed(url: str) -> bool:
    """Синхронная часть SSRF-гарда: http(s), хост с точкой (не «127.1», не «2130706433»,
    не hex), не localhost, IP-литерал не внутренний. Резолв имени — в `url_verdict`."""
    try:
        parts = urlsplit(url)
    except ValueError:
        return False
    if parts.scheme not in ("http", "https") or not parts.hostname:
        return False
    host = parts.hostname.lower().rstrip(".")
    if host == "localhost" or host.endswith(".localhost"):
        return False
    try:
        return not _ip_forbidden(ipaddress.ip_address(host))
    except ValueError:
        pass
    # Не IP-литерал: только доменные имена с точкой; «127.1», «0x7f000001», «2130706433» и
    # прочие сокращения, которые getaddrinfo сам развернёт в loopback (security 21.09, M-1).
    if "." not in host or host.replace(".", "").isdigit() or host.startswith("0x"):
        return False
    return True


#: ok — можно качать; blocked — адрес или его резолв внутренний, либо не http(s);
#: no_such_host — имени нет (мёртвый домен в фиде, это ответ); dns_failed — DNS не ответил
#: (временно, повтор имеет смысл).
UrlVerdict = Literal["ok", "blocked", "no_such_host", "dns_failed"]
_NO_SUCH_HOST = {
    code
    for name in ("EAI_NONAME", "EAI_NODATA", "EAI_ADDRFAMILY")
    if (code := getattr(socket, name, None)) is not None
}
_resolve_ok_until: dict[str, float] = {}


async def url_verdict(url: str) -> UrlVerdict:
    """`url_allowed` плюс резолв: все адреса имени должны быть публичными (DNS на 10.x /
    169.254.x / ::1 отвергается). Резолв в thread-pool через `getaddrinfo`. Положительный
    ответ по хосту кэшируется на `RESOLVE_OK_TTL_SEC`."""
    if not url_allowed(url):
        return "blocked"
    host = urlsplit(url).hostname or ""
    try:
        ipaddress.ip_address(host)
        return "ok"  # литерал уже проверен
    except ValueError:
        pass
    now = time.monotonic()
    if _resolve_ok_until.get(host, 0.0) > now:
        return "ok"
    try:
        infos = await asyncio.get_running_loop().getaddrinfo(host, None, type=socket.SOCK_STREAM)
    except socket.gaierror as exc:
        return "no_such_host" if exc.errno in _NO_SUCH_HOST else "dns_failed"
    except OSError:
        return "dns_failed"
    addrs = {info[4][0] for info in infos}
    if not addrs:
        return "no_such_host"
    for raw in addrs:
        try:
            if _ip_forbidden(ipaddress.ip_address(raw.split("%", 1)[0])):
                return "blocked"
        except ValueError:
            return "blocked"
    if len(_resolve_ok_until) > 1024:  # хостов у нас десятки; потолок — от мусорного фида
        _resolve_ok_until.clear()
    _resolve_ok_until[host] = now + RESOLVE_OK_TTL_SEC
    return "ok"


async def url_allowed_resolved(url: str) -> bool:
    return await url_verdict(url) == "ok"


def _transient_status(code: int) -> bool:
    return code >= 500 or code in (408, 425, 429)


async def guard_request(request: httpx.Request) -> None:
    """Event hook httpx на КАЖДЫЙ запрос, включая переходы по редиректу: CDN магазина (или
    открытый редирект на нём) не должен уводить нас на внутренний хост (security 24.09, M-1).
    `download_image*` проверяет только первый адрес, остальное — этот хук."""
    verdict = await url_verdict(str(request.url))
    if verdict != "ok":
        raise UrlRejected(verdict, request=request)


def guarded_client(
    timeout: float, *, transport: httpx.AsyncBaseTransport | None = None
) -> httpx.AsyncClient:
    """Клиент для скачивания медиа магазина: редиректы разрешены, но каждый переход проходит
    SSRF-гард (`guard_request`). Единственный способ качать по ссылке из фида — и в воркерах,
    и в API. `transport` — только для тестов (MockTransport)."""
    return httpx.AsyncClient(
        timeout=timeout,
        follow_redirects=True,
        event_hooks={"request": [guard_request]},
        transport=transport,
    )


def version_tag(headers: Any) -> str | None:
    """Метка версии кадра из заголовков: ETag, иначе Last-Modified, иначе None. Слабый ETag
    (`W/"…"`) годится — нам нужна не байтовая идентичность, а «поменялось ли»."""
    etag = headers.get("etag") if headers is not None else None
    if etag:
        return str(etag).strip()
    lm = headers.get("last-modified") if headers is not None else None
    return str(lm).strip() if lm else None


async def download_image_meta(
    client: httpx.AsyncClient, url: str, *, max_bytes: int, raise_transient: bool = False
) -> tuple[bytes, str | None] | None:
    """Байты картинки и метка версии, или None (не image/*, больше потолка, не 200, сетевой
    сбой). Причина — в лог без URL: ссылка CDN сама по себе не секрет, но в логах ей делать
    нечего.

    `raise_transient` — временный сбой (DNS не ответил, таймаут, обрыв, 5xx/408/429) бросает
    `TransientFetchError` вместо None. Нужен обработке кадров магазина, которая считает попытки
    до «мёртвого» кадра; остальным вызывающим разница не важна."""
    verdict = await url_verdict(url)
    if verdict != "ok":
        _log.warning("shop media: url rejected (%s)", verdict)
        if raise_transient and verdict == "dns_failed":
            raise TransientFetchError(verdict)
        return None
    try:
        async with client.stream("GET", url) as resp:
            if resp.status_code != 200:
                _log.warning("shop media: http %s", resp.status_code)
                if raise_transient and _transient_status(resp.status_code):
                    raise TransientFetchError(f"http {resp.status_code}")
                return None
            ctype = resp.headers.get("content-type", "").split(";", 1)[0].strip().lower()
            if not ctype.startswith("image/"):
                _log.warning("shop media: not an image (%s)", ctype or "no content-type")
                return None
            declared = resp.headers.get("content-length")
            if declared and declared.isdigit() and int(declared) > max_bytes:
                _log.warning("shop media: content-length over cap")
                return None
            buf = bytearray()
            async for chunk in resp.aiter_bytes():
                buf += chunk
                if len(buf) > max_bytes:
                    _log.warning("shop media: body over cap")
                    return None
            return bytes(buf), version_tag(resp.headers)
    except UrlRejected as exc:  # редирект увёл на запрещённый адрес — ответ, а не сбой
        _log.warning("shop media: redirect rejected (%s)", exc.verdict)
        if raise_transient and exc.verdict == "dns_failed":
            raise TransientFetchError(exc.verdict) from exc
        return None
    except httpx.HTTPError as exc:
        _log.warning("shop media: download failed (%s)", type(exc).__name__)
        # Сетевые сбои временные; петля редиректов и чужая схема — свойство ссылки.
        if (
            raise_transient
            and isinstance(exc, httpx.TransportError)
            and not isinstance(exc, httpx.UnsupportedProtocol)
        ):
            raise TransientFetchError(type(exc).__name__) from exc
        return None


async def download_image(client: httpx.AsyncClient, url: str, *, max_bytes: int) -> bytes | None:
    """Прежний контракт — только байты. Тонкая обёртка над `download_image_meta`."""
    got = await download_image_meta(client, url, max_bytes=max_bytes)
    return got[0] if got is not None else None


async def head_version(client: httpx.AsyncClient, url: str) -> str | None:
    """HEAD за меткой версии. Ничего не качает; None — не узнать (CDN без ETag/Last-Modified,
    не 200, сеть). «Не узнать» трактуется как «не менялось»: перекачивать весь каталог из-за
    молчаливого CDN нельзя."""
    if await url_verdict(url) != "ok":
        return None
    try:
        resp = await client.head(url)
    except httpx.HTTPError as exc:
        _log.warning("shop media: head failed (%s)", type(exc).__name__)
        return None
    if resp.status_code != 200:
        return None
    return version_tag(resp.headers)


def make_fetch(client: httpx.AsyncClient, *, max_bytes: int) -> Fetch:
    async def _fetch(url: str) -> bytes | None:
        return await download_image(client, url, max_bytes=max_bytes)

    return _fetch


def make_fetch_meta(client: httpx.AsyncClient, *, max_bytes: int) -> FetchMeta:
    """Скачиватель обработки кадров магазина: временный сбой — `TransientFetchError`, чтобы он
    не засчитывался в попытки до «мёртвого» кадра (`process_product_media`)."""

    async def _fetch(url: str) -> tuple[bytes, str | None] | None:
        return await download_image_meta(client, url, max_bytes=max_bytes, raise_transient=True)

    return _fetch


def make_head(client: httpx.AsyncClient) -> Head:
    async def _head(url: str) -> str | None:
        return await head_version(client, url)

    return _head


# ── Обработка карточки ───────────────────────────────────────────────────────────────────────


def picture_key(store_id: int, product_id: int, src: str, ext: str) -> str:
    digest = hashlib.sha256(src.encode("utf-8")).hexdigest()[:16]
    return f"shop/{store_id}/{product_id}/{digest}.{ext}"


def band_key_for(picture_key_: str) -> str:
    stem = picture_key_.rsplit(".", 1)[0]
    return f"{stem}-band.png"


def is_processed(entry: Any) -> bool:
    return isinstance(entry, dict) and bool(entry.get("preview_key")) and bool(entry.get("src"))


def failed_entry(entry: Any, src: str) -> dict[str, Any]:
    """Необработанный кадр после неудачной попытки: тот же `src`, счётчик на единицу больше."""
    return {
        "src": src,
        "fails": media_fails(entry) + 1,
        "failed_at": datetime.now(UTC).isoformat(timespec="seconds"),
    }


async def process_one_picture(
    src: str,
    *,
    store_id: int,
    product_id: int,
    fetch: Fetch,
    storage: StorageProvider,
    max_dim: int,
    fetch_meta: FetchMeta | None = None,
) -> dict[str, Any] | None:
    etag: str | None = None
    if fetch_meta is not None:
        got = await fetch_meta(src)
        raw = got[0] if got is not None else None
        etag = got[1] if got is not None else None
    else:
        raw = await fetch(src)
    if raw is None:
        return None
    try:
        # Магазинный CDN отдаёт и WebP (иногда под расширением `.jpg`) — на входе принимаем,
        # наружу кладём свой JPEG/PNG (`FEED_EXTRA_FORMATS`).
        img = await process_image_full_async(raw, max_dim, extra_formats=FEED_EXTRA_FORMATS)
    except InvalidImage as exc:
        _log.warning("shop media: product %s: %s", product_id, exc.message)
        return None
    preview_key = picture_key(store_id, product_id, src, img.ext)
    await storage.put(preview_key, img.data, img.content_type)
    entry: dict[str, Any] = {
        "src": src,
        "preview_key": preview_key,
        "blurhash": img.blurhash,
        "w": img.width,
        "h": img.height,
        # Метка версии исходника (ETag / Last-Modified): по ней перепроверка узнаёт, что кадр
        # под тем же адресом подменили. None — CDN метки не даёт, перепроверять нечем.
        "etag": etag,
    }
    # Полоса под подписью — только по флагу (`shop_media_bands`, выключен с 28.09: стекла под
    # текстом на карточке больше нет).
    if get_settings().shop_media_bands:
        band = await asyncio.to_thread(make_band_png, img.data)
        band_key = band_key_for(preview_key)
        await storage.put(band_key, band, "image/png")
        entry["band_key"] = band_key
        # Высота полосы в px превью: клиент выравнивает её с фото по этому числу, а не по доле.
        entry["band_h"] = band_geometry(img.height)[0]
    return entry


async def process_product_media(
    sm: async_sessionmaker[AsyncSession],
    storage: StorageProvider,
    product_id: int,
    *,
    fetch: Fetch,
    max_dim: int,
    limit: int | None = None,
    recheck: bool = False,
    head: Head | None = None,
    fetch_meta: FetchMeta | None = None,
) -> int:
    """Обработать необработанные элементы `pictures` карточки. Возвращает число обработанных.

    `recheck` (роадмап Shop §7 п.7, 23.09): магазин обновил карточку в фиде, а адреса кадров те
    же — кадр под тем же адресом мог быть подменён. Тогда у КАЖДОЙ обработанной записи с меткой
    версии спрашиваем HEAD, и если метка сменилась, запись считается необработанной и
    перекачивается; старые объекты в бакете уберёт ночная уборка сирот. Запись без метки (CDN
    её не даёт) не перепроверяется: перекачивать каталог из-за молчаливого CDN нельзя.

    `limit` — сколько ПЕРВЫХ необработанных кадров взять (владелец 21.09): снятие фида просит
    только первые кадры, которые человек видит сразу, а остальные обрабатываются, когда он
    тапнул по фото во второй раз (сигнал «этот скорее всего пролистает все»). None — все.

    Идемпотентно по `src`: элементы-словари с `preview_key` не трогаются. Сеть и Pillow — вне
    транзакции; запись назад — короткой транзакцией под `FOR UPDATE` со слиянием по `src`,
    потому что снятие фида могло поменять список, пока качались картинки.
    """
    async with sm() as session:
        product = await session.get(ShopProduct, product_id)
        if product is None:
            return 0
        store_id = product.store_id
        # В порядке ПОКАЗА (D-0.46): первые кадры — те, что человек увидит, а после перестановки
        # нейронкой это не обязательно первые кадры магазина. Импорт здесь, а не в шапке:
        # `shop_frames` сам импортирует этот модуль.
        from app.services.shop_frames import ordered_pictures

        entries = ordered_pictures(product)
        # Потолок считается по ПЕРВЫМ кадрам карточки, а не по первым необработанным: иначе
        # каждое ночное снятие доедало бы ещё по три кадра, и ленивая обработка растаяла бы сама.
        if limit is not None:
            entries = entries[:limit]
        todo = [
            src
            for entry in entries
            if not is_processed(entry) and (src := picture_src(entry)) is not None
        ]
        stale_candidates = (
            [
                (src, str(entry["etag"]))
                for entry in entries
                if is_processed(entry)
                and entry.get("etag")
                and (src := picture_src(entry)) is not None
            ]
            if recheck and head is not None
            else []
        )
    if head is not None:
        for src, known in stale_candidates:
            current = await head(src)
            if current is not None and current != known:
                todo.append(src)
    if not todo:
        return 0

    sem = asyncio.Semaphore(DOWNLOADS_PER_PRODUCT)

    async def _one(src: str) -> tuple[str, dict[str, Any] | None, bool]:
        """(src, готовая запись или None, был ли провал временным)."""
        async with sem:
            try:
                entry = await process_one_picture(
                    src,
                    store_id=store_id,
                    product_id=product_id,
                    fetch=fetch,
                    storage=storage,
                    max_dim=max_dim,
                    fetch_meta=fetch_meta,
                )
            except TransientFetchError:
                return src, None, True
            return src, entry, False

    results = await asyncio.gather(*(_one(src) for src in todo))
    done = {src: entry for src, entry, _transient in results if entry is not None}
    # Временный сбой (сеть, DNS, 5xx CDN) кадр не трогает: ни попытки в счётчик, ни отметки.
    failed = {src for src, entry, transient in results if entry is None and not transient}
    if not done and not failed:
        return 0

    async with sm() as session, session.begin():
        product = await session.get(ShopProduct, product_id, with_for_update=True)
        if product is None:
            return 0
        merged: list[Any] = []
        for entry in product.pictures or []:
            src = picture_src(entry)
            # Перепроверка заменяет и УЖЕ обработанную запись: раз она попала в `done`, метка
            # версии у неё сменилась, и старое превью — от другого кадра.
            if src is not None and src in done and (recheck or not is_processed(entry)):
                merged.append(done[src])
            elif src is not None and src in failed and not is_processed(entry):
                # Не скачался: запись остаётся необработанной, но со счётчиком попыток — после
                # `MEDIA_DEAD_AFTER` снятие перестаёт её гонять, а CRM показывает числом (хвост
                # D-0.48). Обработанную запись, которую перепроверка не смогла перекачать, не
                # трогаем: старое превью лучше пустого.
                merged.append(failed_entry(entry, src))
            else:
                merged.append(entry)
        product.pictures = merged
        first = next((e for e in ordered_pictures(product) if is_processed(e)), None)
        band = first.get("band_key") if first else None
        product.picture_blur = str(band) if band else None
    return len(done)
