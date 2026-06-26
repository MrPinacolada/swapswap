"""Photo processing: EXIF/GPS strip, resize, format validation, bomb guard."""

from __future__ import annotations

import io

import pytest
from PIL import Image

from app.services.images import InvalidImage, process_image


def _jpeg_with_exif(w: int, h: int) -> bytes:
    img = Image.new("RGB", (w, h), (180, 90, 90))
    exif = img.getexif()
    exif[0x0110] = "SecretCam"  # Model tag — stand-in for any EXIF (incl. GPS)
    buf = io.BytesIO()
    img.save(buf, format="JPEG", exif=exif)
    return buf.getvalue()


def test_strips_exif_and_resizes() -> None:
    raw = _jpeg_with_exif(2000, 1000)
    assert 0x0110 in Image.open(io.BytesIO(raw)).getexif()  # sanity: input HAS exif

    data, content_type, ext = process_image(raw, 1200)

    out = Image.open(io.BytesIO(data))
    assert out.size == (1200, 600)  # resized, long side capped
    assert content_type == "image/jpeg" and ext == "jpg"
    assert len(out.getexif()) == 0  # EXIF (incl. any GPS) stripped


def test_small_image_not_upscaled() -> None:
    img = Image.new("RGB", (400, 300), (0, 0, 0))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    data, content_type, ext = process_image(buf.getvalue(), 1200)
    assert Image.open(io.BytesIO(data)).size == (400, 300)
    assert content_type == "image/png" and ext == "png"


def test_rejects_non_image() -> None:
    with pytest.raises(InvalidImage):
        process_image(b"definitely not an image", 1200)


def test_rejects_disallowed_format() -> None:
    img = Image.new("RGB", (10, 10), (1, 2, 3))
    buf = io.BytesIO()
    img.save(buf, format="GIF")
    with pytest.raises(InvalidImage):
        process_image(buf.getvalue(), 1200)
