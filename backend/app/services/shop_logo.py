"""Логотипы магазинов SWAP Shop: забираем к себе и готовим под свою коробку (D-0.45, 22.09).

Зачем. Логотип из партнёрской сети — это то, что магазин загрузил в кабинет сети для своих
целей: Ostin отдаёт SVG 210×80, где сам знак занимает 458×55 px внутри полей, Finn Flare —
вордмарк 1600×188 без полей. Как есть он не годится никуда. Поэтому один вид в нашем S3:

- **широкий** (`WIDE_BOX`, 240×80 pt @2x) — из логотипа сети автоматически при снятии магазина:
  обрезаем пустые поля, вписываем в коробку. Идёт в шапку экрана магазина, где рядом есть
  название и место; на светлой шапке тёмный вордмарк читается сам.

На карточке товара логотипа нет ни в каком виде (амендмент 2, владелец 22.09): вордмарки 6:1–9:1
не садятся ни в чип, ни сами по себе, магазин там — строка бренда над названием. Курируемый знак
из CRM (проба 22.09) снят.

SVG растрирует `resvg-py` (Rust, без системных библиотек; resvg Apache-2.0, обёртка MIT), растр
читает Pillow. Наружу PNG с альфой: шапка лежит на светлом, подложка логотипу не нужна.
"""

from __future__ import annotations

import asyncio
import hashlib
import io
import logging
import math
import re
import xml.etree.ElementTree as ET

from PIL import Image, ImageChops, UnidentifiedImageError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.errors import AppError
from app.models.shop import ShopStore
from app.services.shop_media import Fetch
from app.services.storage import StorageProvider

_log = logging.getLogger("swap.shop.logo")

# Коробка в px: pt @2x. Поле — доля короткой стороны коробки с каждой стороны.
WIDE_BOX = (480, 160)
PAD_FRACTION = 0.08
# Потолок исходника: логотип, а не постер. У Admitad самые тяжёлые — сотни КБ.
MAX_LOGO_BYTES = 2 * 1024 * 1024
# Ширина растра для SVG: хватает любой коробке с запасом, а resvg не тратит память на пустоту.
SVG_RASTER_WIDTH = 1600
# Пиксель считается фоном без альфы, если все каналы светлее этого (почти белый фон JPEG/PNG).
_WHITE_BG_THRESHOLD = 245
_SVG_RE = re.compile(rb"<svg[\s>]", re.IGNORECASE)

# Гард SVG до resvg (security 24.09, M-3). resvg сам ходит за `<image href="/abs/path.png">` на
# диск контейнера, а итоговый растр публичный (`shop/stores/…`), поэтому внешние ссылки режем
# все, кроме `data:` у картинки и `#id` (градиенты, `<use>` внутри файла). `<foreignObject>` и
# сущности DOCTYPE логотипу не нужны. Размер растра считаем сами: высота идёт от пропорции
# viewBox, и «0 0 1 60» при ширине 1600 давал 1600×96000 (≈ 614 МБ RGBA) до гарда Pillow.
SVG_MAX_ASPECT = 20.0
SVG_MAX_PIXELS = SVG_RASTER_WIDTH * SVG_RASTER_WIDTH
_SVG_FORBIDDEN_TAGS = frozenset({"foreignobject", "script"})
_SVG_ENTITY_RE = re.compile(rb"<!ENTITY", re.IGNORECASE)
# `url(...)` в атрибутах и `<style>`: разрешена только ссылка на свой элемент (`url(#grad)`).
_SVG_EXTERNAL_URL_RE = re.compile(r"url\(\s*['\"]?\s*(?!#)", re.IGNORECASE)
_SVG_IMPORT_RE = re.compile(r"@import", re.IGNORECASE)
_SVG_LENGTH_RE = re.compile(r"\s*(\d*\.?\d+(?:[eE][-+]?\d+)?)\s*(px|pt|pc|mm|cm|in)?\s*")
_SVG_UNIT_PX: dict[str, float] = {
    "": 1.0,
    "px": 1.0,
    "pt": 4 / 3,
    "pc": 16.0,
    "mm": 96 / 25.4,
    "cm": 96 / 2.54,
    "in": 96.0,
}


class InvalidLogo(AppError):
    def __init__(self, message: str = "Нужен PNG, JPEG, WebP или SVG.") -> None:
        super().__init__("invalid_logo", message, 422)


def looks_like_svg(raw: bytes) -> bool:
    """SVG узнаётся по содержимому, не по расширению: у Admitad `.svg`, но полагаться на имя
    файла из чужого CDN нельзя."""
    return _SVG_RE.search(raw[:4096]) is not None


def rasterize(raw: bytes) -> Image.Image:
    """Исходник любого поддерживаемого формата → RGBA-картинка в памяти."""
    if len(raw) > MAX_LOGO_BYTES:
        raise InvalidLogo("Логотип слишком большой (до 2 МБ).")
    if looks_like_svg(raw):
        import resvg_py

        try:
            text = raw.decode("utf-8", errors="strict")
        except UnicodeDecodeError as exc:
            raise InvalidLogo("Не получилось прочитать SVG.") from exc
        width = svg_raster_width(raw, text)  # гард M-3: ссылки и размер растра ДО resvg
        try:
            png = resvg_py.svg_to_bytes(
                svg_string=text,
                width=width,
                # Рамка и по высоте (security 24.09, перепроверка M-3): гард понимает только
                # абсолютные единицы, а на `width="1em" height="8000"` resvg меряет по атрибутам
                # и рисовал 3 ГБ. С обеими сторонами resvg вписывает картинку в квадрат
                # SVG_RASTER_WIDTH × SVG_RASTER_WIDTH с сохранением пропорций.
                height=SVG_RASTER_WIDTH,
                # Шрифты системы не грузим: SVG логотипа с `<text>` отрисуется без них, зато
                # растеризация не зависит от того, что стоит в контейнере.
                skip_system_fonts=True,
            )
        except Exception as exc:  # noqa: BLE001 — resvg отдаёт разные типы на битый SVG
            raise InvalidLogo("Не получилось прочитать SVG.") from exc
        raw = bytes(png)
    try:
        with Image.open(io.BytesIO(raw)) as probe:
            probe.verify()
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError) as exc:
        raise InvalidLogo() from exc
    img = Image.open(io.BytesIO(raw))
    if (img.format or "").upper() not in {"PNG", "JPEG", "WEBP"}:
        raise InvalidLogo()
    return img.convert("RGBA")


def _local(name: str) -> str:
    return name.rsplit("}", 1)[-1].lower()


def _svg_length(value: str | None) -> float | None:
    """Абсолютная длина атрибута `width`/`height` в px; None — нет, проценты или мусор."""
    if not value:
        return None
    m = _SVG_LENGTH_RE.fullmatch(value)
    if m is None:
        return None
    length = float(m.group(1)) * _SVG_UNIT_PX[(m.group(2) or "").lower()]
    return length if math.isfinite(length) and length > 0 else None


def _svg_aspect(root: ET.Element) -> float:
    """Ширина/высота так, как их увидит resvg: `width`+`height`, иначе viewBox, иначе 1:1 (его
    умолчание 100×100). Нулевой или отрицательный viewBox — битый логотип."""
    w, h = _svg_length(root.get("width")), _svg_length(root.get("height"))
    if w is not None and h is not None:
        return w / h
    view_box = root.get("viewBox")
    if view_box:
        try:
            parts = [float(v) for v in view_box.replace(",", " ").split()]
        except ValueError as exc:
            raise InvalidLogo("Не получилось прочитать SVG.") from exc
        if len(parts) != 4 or not all(math.isfinite(v) for v in parts):
            raise InvalidLogo("Не получилось прочитать SVG.")
        if parts[2] <= 0 or parts[3] <= 0:
            raise InvalidLogo("Не получилось прочитать SVG.")
        return parts[2] / parts[3]
    return 1.0


def svg_raster_width(raw: bytes, text: str) -> int:
    """Проверить SVG до resvg и вернуть ширину растра в px (`InvalidLogo` на отказ).

    Отказ: сущности DOCTYPE, `<foreignObject>`/`<script>`, любая внешняя ссылка (`href` не на
    `#id` и не `data:` у `<image>`, `url(...)` не на `#id`, `@import`), пропорция сильнее
    `SVG_MAX_ASPECT` в любую сторону. Ширина — `SVG_RASTER_WIDTH`, но так, чтобы площадь растра
    не превысила `SVG_MAX_PIXELS` (у высокого логотипа ширина меньше)."""
    if _SVG_ENTITY_RE.search(raw):
        raise InvalidLogo("SVG с сущностями DOCTYPE не принимаем.")
    try:
        root = ET.fromstring(text)  # noqa: S314 — сущности отсечены выше, внешние expat не грузит
    except ET.ParseError as exc:
        raise InvalidLogo("Не получилось прочитать SVG.") from exc
    if _local(root.tag) != "svg":
        raise InvalidLogo("Не получилось прочитать SVG.")
    external = InvalidLogo("SVG со ссылкой на внешний ресурс не принимаем.")
    for el in root.iter():
        tag = _local(el.tag) if isinstance(el.tag, str) else ""
        if tag in _SVG_FORBIDDEN_TAGS:
            raise InvalidLogo("SVG со встроенным HTML или скриптом не принимаем.")
        for attr, value in el.attrib.items():
            if _local(attr) == "href":
                ref = value.strip()
                if ref.startswith("#") or (tag == "image" and ref.lower().startswith("data:")):
                    continue
                raise external
            if _SVG_EXTERNAL_URL_RE.search(value):
                raise external
        if tag == "style" and el.text:
            if _SVG_EXTERNAL_URL_RE.search(el.text) or _SVG_IMPORT_RE.search(el.text):
                raise external
    aspect = _svg_aspect(root)
    if not (1 / SVG_MAX_ASPECT <= aspect <= SVG_MAX_ASPECT):
        raise InvalidLogo("Логотип слишком вытянутый.")
    # Площадь при ширине W: W × W / aspect ≤ SVG_MAX_PIXELS.
    return max(1, min(SVG_RASTER_WIDTH, math.floor(math.sqrt(SVG_MAX_PIXELS * aspect))))


def trim(img: Image.Image) -> Image.Image:
    """Срезать пустые поля: по альфе, если она есть; иначе по почти-белому фону."""
    alpha = img.getchannel("A")
    lo, _hi = alpha.getextrema()
    # У одноканальной картинки экстремумы — пара чисел; `< 255` = есть хоть один прозрачный пиксель.
    bbox = alpha.getbbox() if isinstance(lo, int | float) and lo < 255 else None
    if bbox is None:
        rgb = img.convert("RGB")
        white = Image.new("RGB", rgb.size, (255, 255, 255))
        diff = ImageChops.difference(rgb, white).convert("L")
        bbox = diff.point(lambda v: 255 if v > 255 - _WHITE_BG_THRESHOLD else 0).getbbox()
    if bbox is None:
        return img  # сплошной цвет или пустота: резать нечего
    return img.crop(bbox)


def fit(img: Image.Image, box: tuple[int, int], pad: float = PAD_FRACTION) -> bytes:
    """Вписать по центру прозрачной коробки `box` с полями `pad` → PNG с альфой."""
    bw, bh = box
    inset = round(min(bw, bh) * pad)
    inner_w, inner_h = max(bw - 2 * inset, 1), max(bh - 2 * inset, 1)
    scale = min(inner_w / img.width, inner_h / img.height)
    size = (max(round(img.width * scale), 1), max(round(img.height * scale), 1))
    scaled = img.resize(size, Image.Resampling.LANCZOS)
    canvas = Image.new("RGBA", box, (0, 0, 0, 0))
    canvas.paste(scaled, ((bw - size[0]) // 2, (bh - size[1]) // 2), scaled)
    out = io.BytesIO()
    canvas.save(out, format="PNG", optimize=True)
    return out.getvalue()


def normalize_wide(raw: bytes) -> bytes:
    """Логотип сети → широкая коробка (экран магазина)."""
    return fit(trim(rasterize(raw)), WIDE_BOX)


async def normalize_wide_async(raw: bytes) -> bytes:
    """Pillow и resvg — CPU; из async-кода только через поток (аудит прод-логов 2026-09-01)."""
    return await asyncio.to_thread(normalize_wide, raw)


def logo_key(store_id: int, kind: str, data: bytes) -> str:
    """Ключ в S3 по содержимому: новый логотип — новый ключ, кэши клиентов не протухают."""
    digest = hashlib.sha256(data).hexdigest()[:12]
    return f"shop/stores/{store_id}/logo-{kind}-{digest}.png"


def needs_wide_refresh(store: ShopStore) -> bool:
    """Широкий логотип делать заново, когда сеть отдала другой адрес или его ещё не делали."""
    return bool(store.logo_url) and (
        not store.logo_wide_key or store.logo_wide_src != store.logo_url
    )


async def refresh_store_logo(
    sm: async_sessionmaker[AsyncSession],
    storage: StorageProvider,
    store_id: int,
    *,
    fetch: Fetch,
) -> bool:
    """Скачать логотип сети и положить широкий вид к нам. True — обновили.

    Идемпотентно по `logo_wide_src`: тот же адрес — ничего не качаем. Сеть и обработка вне
    транзакции; запись назад короткой транзакцией под `FOR UPDATE`, потому что параллельно мог
    прийти PATCH из CRM. Старый файл не удаляем здесь: ключ по содержимому, и на него ещё может
    ссылаться закэшированный ответ клиента; уборка осиротевших ключей — общая (D-0.45 п.3).
    """
    async with sm() as session:
        store = await session.get(ShopStore, store_id)
        if store is None or not needs_wide_refresh(store):
            return False
        src = store.logo_url
    if not src:
        return False
    raw = await fetch(src)
    if raw is None:
        return False
    try:
        wide = await normalize_wide_async(raw)
    except InvalidLogo as exc:
        _log.warning("shop logo: store %s: %s", store_id, exc.message)
        return False
    key = logo_key(store_id, "wide", wide)
    await storage.put(key, wide, "image/png")
    async with sm() as session, session.begin():
        store = await session.get(ShopStore, store_id, with_for_update=True)
        if store is None:
            return False
        store.logo_wide_key = key
        store.logo_wide_src = src
    return True
