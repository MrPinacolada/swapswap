"""Photo processing — validate (real image, JPEG/PNG only), strip ALL EXIF (incl. GPS,
152-ФЗ), resize to <=1200px long side, re-encode. Runs BEFORE upload (architecture §14).

Security: format is decided by Pillow decode (not the client content-type / filename);
decompression bombs are capped via MAX_IMAGE_PIXELS + an explicit pixel guard.
"""

from __future__ import annotations

import asyncio
import io
from typing import TYPE_CHECKING, NamedTuple, cast

from PIL import Image, ImageOps, UnidentifiedImageError

from app.core.errors import AppError

if TYPE_CHECKING:
    from fastapi import UploadFile


async def read_upload_capped(file: UploadFile, max_bytes: int) -> bytes:
    """Read an UploadFile with a hard RAM cap (security LOW 2026-07-24): `await file.read()`
    loaded the WHOLE body into memory before the size check — a flood of oversize uploads
    forced full reads. Reading max+1 bytes detects oversize without materialising more; the
    caller still owns the 422 copy (`if len(raw) > max_bytes`)."""
    return await file.read(max_bytes + 1)


_MAX_PIXELS = 50_000_000  # decompression-bomb ceiling
Image.MAX_IMAGE_PIXELS = _MAX_PIXELS

_ALLOWED = {"JPEG", "PNG"}
_CONTENT_TYPE = {"JPEG": "image/jpeg", "PNG": "image/png"}
_EXT = {"JPEG": "jpg", "PNG": "png"}

# Форматы, которые принимаются ДОПОЛНИТЕЛЬНО на входе у магазинных фидов (`extra_formats`).
# Фото пользователей это не касается: там по-прежнему только JPEG и PNG.
#
# Зачем: партнёрский CDN отдаёт WebP, причём под расширением `.jpg` (GdeSlon/Zarina —
# `…/big.jpg` с `content-type: image/webp`), и весь каталог магазина молча оставался без
# превью и без полосы стекла. Наружу всё равно уходит НАШ энкод (JPEG или PNG), не исходник.
FEED_EXTRA_FORMATS: frozenset[str] = frozenset({"WEBP"})


class InvalidImage(AppError):
    def __init__(self, message: str = "Нужен JPEG или PNG."):
        super().__init__("invalid_image", message, 422)


def blurhash_for(clean: bytes) -> str | None:
    """Компактный blurhash-плейсхолдер карточки (D-64 perf: мгновенная «размытая» версия фото
    до скачивания). Считается по ≤32px копии — чистопитоновый encode укладывается в миллисекунды,
    а blurhash сам по себе размытие, так что разрешение источника не влияет на результат.
    Плейсхолдер некритичен → любые ошибки глотаются, загрузку вещи не валим никогда."""
    try:
        import blurhash  # type: ignore[import-untyped]  # pure-python, стабов нет

        with Image.open(io.BytesIO(clean)) as img:
            small = img.convert("RGB")
            small.thumbnail((32, 32))
            # convert("RGB") гарантирует 3-компонентные пиксели; каст успокаивает PIL-стабы.
            pixels = [
                [
                    list(cast("tuple[int, int, int]", small.getpixel((x, y))))
                    for x in range(small.width)
                ]
                for y in range(small.height)
            ]
        return str(blurhash.encode(pixels, components_x=4, components_y=3))
    except Exception:  # noqa: BLE001 — см. докстринг: best-effort
        return None


def probe_size(clean: bytes) -> tuple[int, int]:
    """(width, height) уже обработанного кадра. Нужны, чтобы пузырь чата занял правильное место
    ДО загрузки картинки и лента не прыгала (D-80). Считается по готовым байтам, а не по
    исходнику: после ресайза размеры другие."""
    with Image.open(io.BytesIO(clean)) as img:
        return img.size


#: Кроп в долях повёрнутого кадра: (left, top, right, bottom), 0..1.
CropFraction = tuple[float, float, float, float]
#: Уже, чем столько пикселей по любой стороне, не режем: такой кроп — ошибка рамки, не вещь.
_CROP_MIN_PX = 16


def _crop_rect(size: tuple[int, int], crop: CropFraction) -> tuple[int, int, int, int] | None:
    width, height = size
    left = max(0, min(width, round(crop[0] * width)))
    top = max(0, min(height, round(crop[1] * height)))
    right = max(0, min(width, round(crop[2] * width)))
    bottom = max(0, min(height, round(crop[3] * height)))
    if right - left < _CROP_MIN_PX or bottom - top < _CROP_MIN_PX:
        return None
    if (left, top, right, bottom) == (0, 0, width, height):
        return None
    return left, top, right, bottom


def process_image(
    raw: bytes,
    max_dim: int,
    *,
    extra_formats: frozenset[str] = frozenset(),
    crop: CropFraction | None = None,
) -> tuple[bytes, str, str]:
    """Returns (clean_bytes, content_type, ext). Raises InvalidImage on anything off.

    `extra_formats` — форматы, принимаемые НА ВХОДЕ сверх JPEG/PNG (см. `FEED_EXTRA_FORMATS`).
    На выходе всё равно наш энкод: PNG остаётся PNG, всё остальное становится JPEG.
    `crop` — доли ПОВЁРНУТОГО кадра (после EXIF-ориентации), режется до ресайза: один декод и
    один энкод. Вырожденный кроп (уже `_CROP_MIN_PX` или весь кадр) молча не применяется."""
    try:
        with Image.open(io.BytesIO(raw)) as probe:
            probe.verify()  # catches truncated / corrupt files
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError) as exc:
        raise InvalidImage("Не получилось открыть фото. Нужен JPEG или PNG.") from exc

    img: Image.Image = Image.open(io.BytesIO(raw))  # reopen — verify() left it unusable
    fmt = (img.format or "").upper()
    if fmt not in _ALLOWED | extra_formats:
        raise InvalidImage()

    width, height = img.size
    if width * height > _MAX_PIXELS:
        raise InvalidImage("Фото слишком большое.")

    img = ImageOps.exif_transpose(img) or img  # bake orientation, then drop the tag
    img.info.pop("exif", None)

    if crop is not None:
        rect = _crop_rect(img.size, crop)
        if rect is not None:
            img = img.crop(rect)
    width, height = img.size  # после поворота и кропа — по ним и ресайз

    if max(width, height) > max_dim:
        scale = max_dim / max(width, height)
        new_size = (max(round(width * scale), 1), max(round(height * scale), 1))
        img = img.resize(new_size, Image.Resampling.LANCZOS)

    out = io.BytesIO()
    out_fmt = "PNG" if fmt == "PNG" else "JPEG"
    if out_fmt == "JPEG":
        if img.mode in ("RGBA", "LA", "P"):
            # Прозрачность у WebP из фида встречается; `convert("RGB")` подложил бы ЧЁРНЫЙ,
            # а товар снят на белом — кладём на белое.
            img = img.convert("RGBA")
            flat = Image.new("RGB", img.size, (255, 255, 255))
            flat.paste(img, mask=img.split()[-1])
            img = flat
        elif img.mode not in ("RGB", "L"):
            img = img.convert("RGB")
        img.save(out, format="JPEG", quality=85, optimize=True)  # no exif= → stripped
    else:
        img.save(out, format="PNG", optimize=True)
    return out.getvalue(), _CONTENT_TYPE[out_fmt], _EXT[out_fmt]


class ProcessedImage(NamedTuple):
    """Готовый кадр + всё, что считается по нему же: размеры (D-80) и blurhash (D-64)."""

    data: bytes
    content_type: str
    ext: str
    width: int
    height: int
    blurhash: str | None


async def process_image_async(raw: bytes, max_dim: int) -> tuple[bytes, str, str]:
    """`process_image` из async-кода — только так (аудит прод-логов 2026-09-01).

    Pillow тут CPU-bound целиком: verify → decode → LANCZOS-ресайз → re-encode с optimize.
    На кадре в 8 МБ это десятки-сотни миллисекунд, и внутри `async def` они шли синхронно, то
    есть держали event loop ВСЕГО процесса: пока один человек грузит вещь (до 5 кадров), у
    остальных стоит лента. Приём тот же, что в `storage.py` и `bg_removal.py` — там он был с
    самого начала, про картинки просто забыли.

    Контракт не меняется: `InvalidImage` прилетает из `await` и ловится теми же `except`."""
    return await asyncio.to_thread(process_image, raw, max_dim)


async def process_image_full_async(
    raw: bytes,
    max_dim: int,
    *,
    extra_formats: frozenset[str] = frozenset(),
    crop: CropFraction | None = None,
) -> ProcessedImage:
    """То же + размеры и blurhash, ОДНИМ прыжком в поток.

    Не три `to_thread` подряд: всё считается по одним и тем же байтам, разрывать нечего, а три
    пары переключений контекста ничего не выигрывают. `blurhash_for` остаётся best-effort (сам
    глотает ошибки), `probe_size` читает заголовок уже НАШЕГО энкода — упасть там нечему."""

    def _run() -> ProcessedImage:
        data, content_type, ext = process_image(
            raw, max_dim, extra_formats=extra_formats, crop=crop
        )
        width, height = probe_size(data)
        return ProcessedImage(data, content_type, ext, width, height, blurhash_for(data))

    return await asyncio.to_thread(_run)
