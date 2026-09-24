"""Photo processing: EXIF/GPS strip, resize, format validation, bomb guard."""

from __future__ import annotations

import ast
import io
import pathlib
import threading

import pytest
from PIL import Image

from app.services.images import FEED_EXTRA_FORMATS, InvalidImage, process_image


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


def test_webp_only_for_shop_feeds_and_always_re_encoded() -> None:
    """Партнёрский CDN отдаёт WebP, причём под расширением `.jpg` — без этого весь каталог
    магазина молча оставался без превью и без полосы стекла. Фото пользователей это послабление
    не касается, и наружу всё равно уходит наш JPEG."""
    buf = io.BytesIO()
    Image.new("RGB", (800, 600), (10, 120, 200)).save(buf, format="WEBP")
    webp = buf.getvalue()

    with pytest.raises(InvalidImage):
        process_image(webp, 1200)  # путь пользовательских фото не изменился

    data, content_type, ext = process_image(webp, 1200, extra_formats=FEED_EXTRA_FORMATS)
    assert (content_type, ext) == ("image/jpeg", "jpg"), "исходник наружу не уходит"
    assert Image.open(io.BytesIO(data)).format == "JPEG"

    # Прозрачный WebP кладётся на белое, а не на чёрное: товар снят на белом фоне.
    buf = io.BytesIO()
    Image.new("RGBA", (40, 40), (255, 0, 0, 0)).save(buf, format="WEBP")
    clean, _, _ = process_image(buf.getvalue(), 1200, extra_formats=FEED_EXTRA_FORMATS)
    assert Image.open(io.BytesIO(clean)).convert("RGB").getpixel((5, 5)) == (255, 255, 255)


# --- Регрессия «CPU на event loop» (аудит прод-логов 2026-09-01) ------------------------------
# Pillow-обработка кадра (verify → decode → LANCZOS → re-encode) вызывалась синхронно прямо из
# async-хендлеров: на время загрузки чужой вещи (до 5 кадров по 8 МБ) event loop всего процесса
# стоял, и вместе с ним лента у всех остальных. Ниже — обе половины гарантии: обёртка реально
# уходит в поток, и ни один async-код её больше не обходит.


async def test_heavy_work_runs_off_the_event_loop_thread() -> None:
    """Синхронное ядро обязано исполняться НЕ на потоке event loop'а."""
    from app.services import images

    loop_thread = threading.get_ident()
    ran_on: list[int] = []
    real = images.process_image

    def spy(
        raw: bytes,
        max_dim: int,
        *,
        extra_formats: frozenset[str] = frozenset(),
        crop: images.CropFraction | None = None,
    ) -> tuple[bytes, str, str]:
        ran_on.append(threading.get_ident())
        return real(raw, max_dim, extra_formats=extra_formats, crop=crop)

    images.process_image = spy  # type: ignore[assignment]
    try:
        await images.process_image_async(_jpeg_with_exif(1600, 900), 1200)
        result = await images.process_image_full_async(_jpeg_with_exif(1600, 900), 1200)
    finally:
        images.process_image = real  # type: ignore[assignment]

    assert len(ran_on) == 2
    assert all(t != loop_thread for t in ran_on), "Pillow крутится на event loop — баг вернулся"
    # ...и «полный» вариант по-прежнему отдаёт всё, что от него ждут вызывающие.
    assert result.content_type == "image/jpeg" and result.ext == "jpg"
    assert (result.width, result.height) == (1200, 675)


def test_no_async_caller_bypasses_the_thread_wrapper() -> None:
    """Ни одна `async def` в app/ не зовёт CPU-функции напрямую — только через *_async-обёртки.

    Проверка структурная, а не по времени: тайминговый тест на «loop не встал» флапал бы, а
    регрессия здесь ровно синтаксическая — кто-то опять пишет `process_image(...)` под await'ами.
    Синхронные вложенные функции (тело `to_thread`) и не-async вызовы законны и не считаются."""
    import app

    heavy = {"process_image", "blurhash_for", "probe_size"}
    offenders: list[str] = []

    for path in sorted(pathlib.Path(app.__file__).parent.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        scopes: list[bool] = []  # True = ближайшая объемлющая функция асинхронная

        def walk(node: ast.AST, scopes: list[bool] = scopes, path: pathlib.Path = path) -> None:
            if isinstance(node, ast.AsyncFunctionDef | ast.FunctionDef):
                scopes.append(isinstance(node, ast.AsyncFunctionDef))
                for child in ast.iter_child_nodes(node):
                    walk(child)
                scopes.pop()
                return
            if isinstance(node, ast.Call) and scopes and scopes[-1]:
                fn = node.func
                name = fn.id if isinstance(fn, ast.Name) else getattr(fn, "attr", None)
                if name in heavy:
                    offenders.append(f"{path.name}:{node.lineno} {name}()")
            for child in ast.iter_child_nodes(node):
                walk(child)

        walk(tree)

    assert not offenders, "CPU-обработка фото вызвана из async-кода напрямую: " + ", ".join(
        offenders
    )


def test_process_image_crops_by_fractions_before_resizing() -> None:
    """Кроп до рамки вещи (D-0.46, 23.09): доли ПОВЁРНУТОГО кадра, режется ДО ресайза — один
    декод, один энкод; вырожденный кроп и «весь кадр» молча не применяются."""
    import io

    from PIL import Image

    from app.services.images import process_image

    def _jpeg(size: tuple[int, int]) -> bytes:
        out = io.BytesIO()
        Image.new("RGB", size, (10, 200, 10)).save(out, format="JPEG", quality=85)
        return out.getvalue()

    def _size(data: bytes) -> tuple[int, int]:
        with Image.open(io.BytesIO(data)) as im:
            return im.size

    raw = _jpeg((200, 100))
    data, _, _ = process_image(raw, 1200, crop=(0.25, 0.1, 0.75, 0.9))
    assert _size(data) == (100, 80)
    for crop in ((0.4, 0.4, 0.42, 0.42), (0.0, 0.0, 1.0, 1.0)):
        data, _, _ = process_image(raw, 1200, crop=crop)
        assert _size(data) == (200, 100), crop
    # Сначала кроп, потом ресайз: 400×200 → половина по ширине 200×200 → max_dim 100 → 100×100.
    data, _, _ = process_image(_jpeg((400, 200)), 100, crop=(0.25, 0.0, 0.75, 1.0))
    assert _size(data) == (100, 100)
