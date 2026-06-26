"""Photo processing — validate (real image, JPEG/PNG only), strip ALL EXIF (incl. GPS,
152-ФЗ), resize to <=1200px long side, re-encode. Runs BEFORE upload (architecture §14).

Security: format is decided by Pillow decode (not the client content-type / filename);
decompression bombs are capped via MAX_IMAGE_PIXELS + an explicit pixel guard.
"""

from __future__ import annotations

import io

from PIL import Image, ImageOps, UnidentifiedImageError

from app.core.errors import AppError

_MAX_PIXELS = 50_000_000  # decompression-bomb ceiling
Image.MAX_IMAGE_PIXELS = _MAX_PIXELS

_ALLOWED = {"JPEG", "PNG"}
_CONTENT_TYPE = {"JPEG": "image/jpeg", "PNG": "image/png"}
_EXT = {"JPEG": "jpg", "PNG": "png"}


class InvalidImage(AppError):
    def __init__(self, message: str = "Нужен JPEG или PNG."):
        super().__init__("invalid_image", message, 422)


def process_image(raw: bytes, max_dim: int) -> tuple[bytes, str, str]:
    """Returns (clean_bytes, content_type, ext). Raises InvalidImage on anything off."""
    try:
        with Image.open(io.BytesIO(raw)) as probe:
            probe.verify()  # catches truncated / corrupt files
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError) as exc:
        raise InvalidImage("Не получилось открыть фото. Нужен JPEG или PNG.") from exc

    img: Image.Image = Image.open(io.BytesIO(raw))  # reopen — verify() left it unusable
    fmt = (img.format or "").upper()
    if fmt not in _ALLOWED:
        raise InvalidImage()

    width, height = img.size
    if width * height > _MAX_PIXELS:
        raise InvalidImage("Фото слишком большое.")

    img = ImageOps.exif_transpose(img) or img  # bake orientation, then drop the tag
    img.info.pop("exif", None)

    if max(width, height) > max_dim:
        scale = max_dim / max(width, height)
        new_size = (max(round(width * scale), 1), max(round(height * scale), 1))
        img = img.resize(new_size, Image.Resampling.LANCZOS)

    out = io.BytesIO()
    if fmt == "JPEG":
        if img.mode not in ("RGB", "L"):
            img = img.convert("RGB")
        img.save(out, format="JPEG", quality=85, optimize=True)  # no exif= → stripped
    else:
        img.save(out, format="PNG", optimize=True)
    return out.getvalue(), _CONTENT_TYPE[fmt], _EXT[fmt]
