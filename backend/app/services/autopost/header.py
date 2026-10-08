"""Шапка и тон бумаги постера «Образ дня» поверх картинки GPT (§16, владелец 08.10).

Модель-художник рисует фирменный знак каждый раз заново и каждый раз иначе: то разрез `S` под
углом, то малиновая полоса под всеми буквами. Поэтому зона A (верхние 17% холста) у модели
пустая бумага, а вордмарк `SWAP` с ровно разрезанной `S`, «ОБРАЗ ДНЯ» с линией и строка дня и
погоды дорисовываются здесь нашими шрифтами. Заодно строка погоды гарантированно без опечаток.

Тон бумаги модель тоже уводит: референс тёплый пудрово-розовый `#F4EBEF`, а выход холоднее и
серее (владелец 08.10). Пустая зона A — честная проба цвета бумаги: по ней считается сдвиг до
эталона и применяется только к «бумажным» пикселям (бумага и бумажные плоскости за вещами),
вещи и текст остаются как нарисованы. Побочно чуть теплеют почти белые вещи: сдвиг в единицы.

Вордмарк — тот же приём, что у генератора шаблонов (`scripts/autopost_make_templates.draw_mark`):
`SWAP` одной строкой Unbounded 800, первая `S` режется по горизонтали ровно посередине своего
bbox, низ перекрашивается с сохранением альфы. Геометрия — от холста 1024×1536 референса пака
(`assets/autopost/gpt/reference.png`), масштабируется по ширине.

Чистые функции без сети и базы; детерминированы (Pillow и numpy без случайности).
"""

from __future__ import annotations

import io

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from app.services.autopost.geometry import FONTS_DIR
from app.services.autopost.render import RenderError

#: Холст, под который заданы координаты; другой размер масштабируется по ширине.
BASE_W = 1024
#: Доля высоты, которую модель оставляет пустой (зона A промпта): здесь шапка и проба бумаги.
ZONE_A = 0.17

INK = (0x27, 0x21, 0x28)
#: Низ разрезанной `S` и линия у «ОБРАЗ ДНЯ» — розовый пака (`02_STYLE_AND_LAYOUT`), не
#: малиновый иконки: референс владелец утвердил с этим цветом.
ROSE = (0xA8, 0x45, 0x63)
#: Эталон бумаги — медиана полей референса владельца (`reference.png`, 08.10: «мой идеал»);
#: `bg` DESIGN.md `#F4EBEF` рядом, но за образец взят именно утверждённый постер.
PAPER = (0xF4, 0xEA, 0xEB)
#: «Бумажный» пиксель: не дальше этого от пробы по любому каналу (плоскости за вещами на 3–8
#: светлее бумаги — внутри); дальше `PAPER_FADE` сдвиг плавно сходит на нет, чтобы не было
#: ступеньки на границе с вещью.
PAPER_TOL = 14
PAPER_FADE = 14

MARK_FONT = "Unbounded_800ExtraBold.ttf"
TEXT_FONT = "GolosText_500Medium.ttf"
MARK_TRACKING = -0.045  # em, как у вордмарка лендинга

#: Координаты на холсте 1024 в ширину (по референсу): левое поле, верх вордмарка и его размер,
#: строка дня, «ОБРАЗ ДНЯ» справа и линия от него до правого поля.
MARGIN = 96
MARK_TOP = 52
MARK_SIZE = 100
DAY_TOP = 170
DAY_SIZE = 30
EYEBROW = "ОБРАЗ ДНЯ"
EYEBROW_SIZE = 22
EYEBROW_TRACKING = 0.18  # em
EYEBROW_RIGHT = 1024 - MARGIN
EYEBROW_CENTER_Y = 102
RULE_GAP = 16
RULE_RIGHT = 1024 - 28
RULE_WIDTH = 2


def _font(name: str, size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(str(FONTS_DIR / name), size)


def draw_mark(im: Image.Image, x: int, y: int, size: int) -> int:
    """`SWAP` чернилами, первая `S` разрезана пополам: верх чернила, низ розовый. `y` — верх
    глифов. Возвращает правый край строки."""
    f = _font(MARK_FONT, size)
    track = size * MARK_TRACKING
    top = int(y - f.getbbox("SWAP")[1])
    d = ImageDraw.Draw(im)

    s_box = f.getbbox("S")
    layer = Image.new("RGBA", im.size, (0, 0, 0, 0))
    ImageDraw.Draw(layer).text((x, top), "S", font=f, fill=INK + (255,))
    cut = int(top + s_box[1] + (s_box[3] - s_box[1]) // 2)
    bottom = layer.crop((0, cut, im.width, im.height))
    _r, _g, _b, a = bottom.split()
    bottom = Image.merge("RGBA", (*[Image.new("L", bottom.size, c) for c in ROSE], a))
    layer.paste(bottom, (0, cut), bottom)
    im.paste(layer, (0, 0), layer)

    cx = x + f.getlength("S") + track
    for ch in "WAP":
        d.text((round(cx), top), ch, font=f, fill=INK)
        cx += f.getlength(ch) + track
    return round(cx - track)


def _draw_tracked_right(
    d: ImageDraw.ImageDraw, right: int, center_y: int, text: str, f: ImageFont.FreeTypeFont
) -> int:
    """Разреженные заглавные, прижатые к правому краю; возвращает левый край текста."""
    track = f.size * EYEBROW_TRACKING
    width = sum(f.getlength(ch) for ch in text) + track * (len(text) - 1)
    ascent, descent = f.getmetrics()
    top = center_y - (ascent - descent) / 2
    x = right - width
    cx = x
    for ch in text:
        d.text((cx, top), ch, font=f, fill=INK)
        cx += f.getlength(ch) + track
    return round(x)


def draw_header(im: Image.Image, day_line: str) -> None:
    """Шапка на месте: вордмарк, «ОБРАЗ ДНЯ» с линией, строка дня и погоды (`day_line` уже
    собрана как «В четверг · Москва +12° · …»). Координаты масштабируются от ширины холста."""
    k = im.width / BASE_W
    d = ImageDraw.Draw(im)
    draw_mark(im, round(MARGIN * k), round(MARK_TOP * k), max(1, round(MARK_SIZE * k)))
    if day_line:
        f_day = _font(TEXT_FONT, max(1, round(DAY_SIZE * k)))
        d.text((round(MARGIN * k), round(DAY_TOP * k)), day_line, font=f_day, fill=INK)
    f_eye = _font(TEXT_FONT, max(1, round(EYEBROW_SIZE * k)))
    left = _draw_tracked_right(
        d, round(EYEBROW_RIGHT * k), round(EYEBROW_CENTER_Y * k), EYEBROW, f_eye
    )
    rule_x0 = round(EYEBROW_RIGHT * k) + round(RULE_GAP * k)
    rule_x1 = round(RULE_RIGHT * k)
    if rule_x1 > rule_x0 and left > 0:
        y = round(EYEBROW_CENTER_Y * k)
        d.line((rule_x0, y, rule_x1, y), fill=ROSE, width=max(1, round(RULE_WIDTH * k)))


def paper_sample(im: Image.Image) -> tuple[int, int, int]:
    """Проба цвета бумаги — медиана зоны A: текст и линия шапки модели там в меньшинстве, медиана
    их не замечает."""
    arr = np.asarray(im.convert("RGB"))
    zone = arr[: max(1, int(im.height * ZONE_A)), :, :].reshape(-1, 3)
    r, g, b = (int(v) for v in np.median(zone, axis=0))
    return r, g, b


def clear_zone_a(im: Image.Image, sample: tuple[int, int, int]) -> None:
    """Закрасить шапку модели её же бумагой: зона A целиком в цвет пробы. Модель рисует свою
    шапку как на референсе, чтобы держать место (с пустой зоной она клала туда вещи), а нашу
    рисуем поверх."""
    ImageDraw.Draw(im).rectangle((0, 0, im.width, int(im.height * ZONE_A)), fill=sample)


def warm_paper(im: Image.Image, sample: tuple[int, int, int]) -> Image.Image:
    """Бумага к эталону `PAPER`: сдвиг от пробы — только у пикселей, близких к пробе (бумага,
    плоскости за вещами), с плавным спадом к границе вещей."""
    arr = np.asarray(im.convert("RGB")).astype(np.int16)
    base = np.asarray(sample, dtype=np.int16)
    delta = np.asarray(PAPER, dtype=np.int16) - base
    if int(np.abs(delta).max()) < 2:
        return im
    dist = np.abs(arr - base).max(axis=2)
    weight = np.clip(1.0 - (dist - PAPER_TOL) / PAPER_FADE, 0.0, 1.0)[..., None]
    out = np.clip(arr + delta * weight, 0, 255).astype(np.uint8)
    return Image.fromarray(out, "RGB")


def overlay_header(png: bytes, day_line: str) -> bytes:
    """PNG картинки GPT → PNG с бумагой эталонного тона и нашей шапкой. Тот же вход — те же
    байты. Нечитаемые байты — `RenderError`, как у `render.prepare_custom_image`."""
    try:
        im = Image.open(io.BytesIO(png))
        im.load()
    except Exception as e:  # noqa: BLE001 — любые битые байты = не картинка
        raise RenderError("это не картинка: ответ модели не читается") from e
    rgb = im.convert("RGB")
    sample = paper_sample(rgb)
    clear_zone_a(rgb, sample)
    rgb = warm_paper(rgb, sample)
    draw_header(rgb, day_line)
    buf = io.BytesIO()
    rgb.save(buf, "PNG", optimize=False)
    return buf.getvalue()
