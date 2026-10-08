"""Рендер креатива поста (спека tg-autopost §3.2): подложка + фото + текст → JPEG.

Чистая функция: на вход байты подложки, JSON шаблона, байты фото и строки, на выход JPEG.
Один и тот же вход даёт те же байты — ни времени, ни случайности, ни сети здесь нет, а
энкодер JPEG Pillow детерминирован. На этом держится тест и «перегенерация ничего не сдвинула».

CPU-работа синхронная; из async-кода звать через `asyncio.to_thread(render, ...)`.
"""

from __future__ import annotations

import io
from functools import lru_cache
from typing import Any

from PIL import Image, ImageDraw, ImageFont, ImageOps

from app.services.autopost.geometry import CANVAS, FONTS, FONTS_DIR

JPEG_QUALITY = 88
MAX_BYTES = 10 * 1024 * 1024
#: §15.2: своя картинка модератора ужимается до этой длинной стороны. Telegram принимает фото до
#: 10 000 по сумме сторон, 2560 хватает любому экрану и оставляет запас по байтам.
CUSTOM_MAX_SIDE = 2560
#: §15.2: меньше — Telegram покажет мыло, а в CRM это почти наверняка не та картинка.
CUSTOM_MIN_SIDE = 300
#: §15.2: Telegram отказывает фото, у которого стороны относятся больше чем 1:20.
CUSTOM_MAX_RATIO = 20
#: Потолок пикселей ДО декода (security §15 M-1): одноцветный PNG 9500×9500 весит 360 КБ и
#: проходит лимит байтов, а раскрытый в RGBA плюс копии на белом и при ресайзе съедает ~1 ГБ.
#: Ниже `images._MAX_PIXELS` (50 Мп): на выходе всё равно ≤ 2560 по стороне.
CUSTOM_MAX_PIXELS = 30_000_000
_ELLIPSIS = "…"
#: Модели в кадре магазина стоят в полный рост, голова сверху: при обрезке `cover` смещаем окно
#: чуть вверх, чтобы не резать лицо и верх вещи.
_COVER_CENTERING = (0.5, 0.4)


class RenderError(ValueError):
    pass


@lru_cache(maxsize=64)
def _font(key: str, size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(str(FONTS_DIR / FONTS[key]), size)


def _hex(c: str) -> tuple[int, int, int]:
    c = c.lstrip("#")
    return int(c[0:2], 16), int(c[2:4], 16), int(c[4:6], 16)


def _open_photo(data: bytes) -> Image.Image:
    try:
        raw = Image.open(io.BytesIO(data))
        raw.load()
    except Exception as e:  # noqa: BLE001 — любые битые байты = отказ рендера
        raise RenderError("фото не читается") from e
    img: Image.Image = ImageOps.exif_transpose(raw)
    if img.mode in ("RGBA", "LA", "P"):
        img = img.convert("RGBA")
        bg = Image.new("RGB", img.size, (255, 255, 255))
        bg.paste(img, mask=img.getchannel("A"))
        return bg
    return img.convert("RGB")


def _place_photo(canvas: Image.Image, slot: dict[str, Any], data: bytes) -> None:
    x, y, w, h = (int(slot[k]) for k in ("x", "y", "w", "h"))
    photo = _open_photo(data)
    if slot.get("fit", "cover") == "contain":
        tile = Image.new("RGB", (w, h), _hex(str(slot.get("bg", "#FFFFFF"))))
        fitted = ImageOps.contain(photo, (w, h), Image.Resampling.LANCZOS)
        tile.paste(fitted, ((w - fitted.width) // 2, (h - fitted.height) // 2))
    else:
        tile = ImageOps.fit(photo, (w, h), Image.Resampling.LANCZOS, centering=_COVER_CENTERING)
    mask = Image.new("L", (w, h), 0)
    radius = int(slot.get("radius", 0))
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, w - 1, h - 1), radius=radius, fill=255)
    canvas.paste(tile, (x, y), mask)


def _width(font: ImageFont.FreeTypeFont, text: str) -> float:
    return font.getlength(text)


def _wrap(font: ImageFont.FreeTypeFont, text: str, width: int, max_lines: int) -> list[str]:
    """Перенос по словам до `max_lines`; не влезло — последняя строка с многоточием."""
    words = text.split()
    lines: list[str] = []
    cur = ""
    for i, word in enumerate(words):
        trial = f"{cur} {word}".strip()
        if _width(font, trial) <= width or not cur:
            cur = trial
            continue
        lines.append(cur)
        cur = word
        if len(lines) == max_lines:
            rest = " ".join(words[i:])
            lines[-1] = _truncate(font, f"{lines[-1]} {rest}", width)
            return lines
    if cur:
        lines.append(cur)
    if len(lines) > max_lines:
        lines = lines[:max_lines]
    return [_truncate(font, ln, width) for ln in lines]


def _truncate(font: ImageFont.FreeTypeFont, line: str, width: int) -> str:
    if _width(font, line) <= width:
        return line
    while line and _width(font, line + _ELLIPSIS) > width:
        line = line[:-1]
    return line.rstrip() + _ELLIPSIS


def _draw_text(canvas: Image.Image, spec: dict[str, Any], value: str) -> None:
    value = " ".join(value.split())
    if not value:
        return
    value = value[:1].upper() + value[1:]  # текстовое место всегда начинает строку (§3.1)
    x, y, w, h = (int(spec[k]) for k in ("x", "y", "w", "h"))
    size = int(spec["size"])
    min_size = int(spec.get("min_size", size))
    max_lines = int(spec.get("max_lines", 1))
    font = _font(str(spec["font"]), size)
    while size > min_size and _width(font, value) > w:
        size -= 1
        font = _font(str(spec["font"]), size)
    lines = _wrap(font, value, w, max_lines) if _width(font, value) > w else [value]
    ascent, descent = font.getmetrics()
    line_h = int((ascent + descent) * 1.1)
    block_h = line_h * len(lines)
    top = y + max(0, (h - block_h) // 2)
    draw = ImageDraw.Draw(canvas)
    color = _hex(str(spec["color"]))
    align = str(spec.get("align", "left"))
    for i, line in enumerate(lines):
        lw = _width(font, line)
        if align == "center":
            lx = x + (w - lw) / 2
        elif align == "right":
            lx = x + w - lw
        else:
            lx = x
        draw.text((lx, top + i * line_h), line, font=font, fill=color)


def _place_scene(canvas: Image.Image, spec: dict[str, Any], data: bytes) -> None:
    """§14.2: собранный холст (`scene.compose`) ложится в прямоугольник шаблона со скруглением.
    Размер холста должен совпасть с прямоугольником — иначе это чужая сцена."""
    x, y, w, h = (int(spec[k]) for k in ("x", "y", "w", "h"))
    tile = _open_photo(data)
    if tile.size != (w, h):
        raise RenderError(f"сцена {tile.size}, а холст шаблона {(w, h)}")
    mask = Image.new("L", (w, h), 0)
    radius = int(spec.get("radius", 0))
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, w - 1, h - 1), radius=radius, fill=255)
    canvas.paste(tile, (x, y), mask)


def render(
    template_png: bytes,
    geometry: dict[str, Any],
    photos: list[bytes],
    texts: dict[str, str | None],
    *,
    scene: bytes | None = None,
) -> bytes:
    """Собрать креатив. У шаблона со слотами число фото выбирает раскладку (нет — `RenderError`);
    у шаблона с холстом (§14) фото не кладутся, вместо них `scene` — уже собранный холст."""
    scene_spec = geometry.get("scene")
    layout: list[dict[str, Any]] = []
    if isinstance(scene_spec, dict):
        if scene is None:
            raise RenderError("у шаблона холст, а сцена не собрана")
        if photos:
            raise RenderError("у шаблона с холстом фото кладутся только через сцену")
    else:
        layout = (geometry.get("layouts") or {}).get(str(len(photos))) or []
        if not layout:
            raise RenderError(f"у шаблона нет раскладки под {len(photos)} фото")
    try:
        base = Image.open(io.BytesIO(template_png))
        base.load()
    except Exception as e:  # noqa: BLE001
        raise RenderError("подложка не читается") from e
    canvas = base.convert("RGB")
    if canvas.size != CANVAS:
        raise RenderError(f"подложка {canvas.size}, нужна {CANVAS}")
    if isinstance(scene_spec, dict) and scene is not None:
        _place_scene(canvas, scene_spec, scene)
    for slot, data in zip(layout, photos, strict=True):
        _place_photo(canvas, slot, data)
    for spec in geometry.get("texts") or []:
        value = texts.get(str(spec.get("key")))
        if value:
            _draw_text(canvas, spec, value)
    return _encode_jpeg(canvas)


def _encode_jpeg(canvas: Image.Image) -> bytes:
    """JPEG под лимит фото Telegram (`MAX_BYTES`): качество `JPEG_QUALITY`, не влезло — ступенями
    по 10 вниз до 50. Общий хвост у рендера креатива и у своей картинки (§15.2)."""
    quality = JPEG_QUALITY
    while True:
        buf = io.BytesIO()
        canvas.save(buf, "JPEG", quality=quality, optimize=False, progressive=False)
        out = buf.getvalue()
        if len(out) <= MAX_BYTES or quality <= 50:
            return out
        quality -= 10


def prepare_custom_image(raw: bytes) -> bytes:
    """§15.2: своя картинка модератора → JPEG для канала. Тем же путём, что фото в рендере
    (`_open_photo`: EXIF-поворот и срез, альфа на белое), длинная сторона ≤ `CUSTOM_MAX_SIDE`,
    качество и лимит байтов как у креатива. Чистая функция: тот же вход — те же байты.

    Отказы `RenderError` с причиной для CRM: не JPEG/PNG; сторона меньше `CUSTOM_MIN_SIDE`;
    стороны относятся больше чем 1:`CUSTOM_MAX_RATIO` (такое не примет и Telegram)."""
    try:
        with Image.open(io.BytesIO(raw)) as probe:
            fmt, (pw, ph) = probe.format, probe.size  # заголовок, пиксели ещё не раскрыты
    except Exception as e:  # noqa: BLE001 — любые битые байты = не картинка
        raise RenderError("это не картинка: нужен JPEG или PNG") from e
    if fmt not in ("JPEG", "PNG"):
        raise RenderError(f"формат {fmt or 'неизвестен'}: нужен JPEG или PNG")
    if pw * ph > CUSTOM_MAX_PIXELS:
        raise RenderError(
            f"картинка {pw}×{ph}: больше {CUSTOM_MAX_PIXELS // 1_000_000} Мп, уменьши её"
        )
    try:
        img = _open_photo(raw)
    except RenderError as e:
        raise RenderError("картинка не читается: нужен целый JPEG или PNG") from e
    # COM-маркер JPEG (строка редактора или автора) Pillow переносит в выход вместе с `info`;
    # EXIF, XMP и ICC при `convert` уже отпали (security §15 L-1).
    img.info.pop("comment", None)
    w, h = img.size
    if min(w, h) < CUSTOM_MIN_SIDE:
        raise RenderError(f"картинка {w}×{h}: сторона меньше {CUSTOM_MIN_SIDE} px")
    if max(w, h) > CUSTOM_MAX_RATIO * min(w, h):
        raise RenderError(f"картинка {w}×{h}: стороны относятся больше чем 1:{CUSTOM_MAX_RATIO}")
    if max(w, h) > CUSTOM_MAX_SIDE:
        # `ImageOps.contain` и увеличивает, поэтому только когда картинка больше потолка.
        img = ImageOps.contain(img, (CUSTOM_MAX_SIDE, CUSTOM_MAX_SIDE), Image.Resampling.LANCZOS)
    return _encode_jpeg(img)
