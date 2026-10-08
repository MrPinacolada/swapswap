"""Шапка, подвал и тон бумаги постера «Образ дня» поверх картинки GPT (§16, владелец 08.10).

Модель-художник рисует фирменный знак каждый раз заново и каждый раз иначе, текст подвала
клеит к левому краю, кириллицу пишет с ошибками. Поэтому модель рисует шапку и подвал как на
референсе только чтобы держать место, а здесь обе зоны закрашиваются её же бумагой и
рисуются заново нашими шрифтами: вордмарк `SWAP` (Unbounded, `S` разрезана по горизонтали),
«ОБРАЗ ДНЯ» с линией и строка дня и погоды в шапке; линия, заголовок и подпись стилиста в
подвале. Поля у подвала те же, что у шапки.

Шрифты: логотип Unbounded 800 (как в генераторе шаблонов); всё остальное Playfair Display
(OFL, `assets/fonts/OFL-PlayfairDisplay.txt`): журнальная высококонтрастная антиква с
кириллицей, как заголовок референса (владелец 08.10: «что-то более фэшн, не Unbounded»).
Переменный шрифт: начертание выбирается по имени (`set_variation_by_name`).

Тон бумаги модель тоже уводит: референс тёплый пудрово-розовый `PAPER`, а выход холоднее и
серее. Проба цвета бумаги — медиана зоны A (текст шапки модели там в меньшинстве); сдвиг до
эталона применяется только к «бумажным» пикселям (бумага и плоскости за вещами), вещи и
подписи остаются как нарисованы. Побочно чуть теплеют почти белые вещи: сдвиг в единицы.

Геометрия задана на холсте 1024×1536 референса и масштабируется по ширине. Чистые функции без
сети и базы; детерминированы (Pillow и numpy без случайности).
"""

from __future__ import annotations

import io

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from app.services.autopost.geometry import FONTS_DIR
from app.services.autopost.render import RenderError

#: Холст, под который заданы координаты; другой размер масштабируется по ширине.
BASE_W = 1024
#: Доли высоты, которые модель рисует только как место: шапка сверху, подвал снизу. Обе зоны
#: закрашиваются и рисуются заново.
ZONE_A = 0.17
ZONE_C_TOP = 0.815

INK = (0x27, 0x21, 0x28)
MUTED = (0x6B, 0x5E, 0x64)
#: Низ разрезанной `S` и линии — розовый пака (`02_STYLE_AND_LAYOUT`), не малиновый иконки:
#: референс владелец утвердил с этим цветом.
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
SERIF_FONT = "PlayfairDisplay[wght].ttf"
SERIF_ITALIC_FONT = "PlayfairDisplay-Italic[wght].ttf"
MARK_TRACKING = -0.045  # em, как у вордмарка лендинга

#: Шапка на холсте 1024 в ширину (по референсу): левое поле, верх вордмарка и его размер,
#: строка дня, «ОБРАЗ ДНЯ» справа и линия от него до правого поля.
MARGIN = 96
MARK_TOP = 52
MARK_SIZE = 100
DAY_TOP = 168
DAY_SIZE = 31
EYEBROW = "ОБРАЗ ДНЯ"
EYEBROW_SIZE = 22
EYEBROW_TRACKING = 0.22  # em
EYEBROW_RIGHT = 1024 - MARGIN
EYEBROW_CENTER_Y = 102
RULE_GAP = 16
RULE_RIGHT = 1024 - 28
RULE_WIDTH = 2

#: Подвал: линия, заголовок (антиква, до двух строк, ужимается до `TITLE_MIN_SIZE`), подпись
#: стилиста курсивом; те же поля, что у шапки (владелец 08.10: у модели текст подвала был
#: приклеен к левому краю).
FOOTER_RULE_Y = 1276
TITLE_TOP = 1300
TITLE_SIZE = 64
TITLE_MIN_SIZE = 44
TITLE_LINE_HEIGHT = 1.1
TITLE_MAX_LINES = 2
SUBTITLE_SIZE = 30
SUBTITLE_GAP = 14
FOOTER_BOTTOM = 1536 - 40


def _font(name: str, size: int, *, variation: str | None = None) -> ImageFont.FreeTypeFont:
    f = ImageFont.truetype(str(FONTS_DIR / name), size)
    if variation is not None:
        try:
            f.set_variation_by_name(variation)
        except OSError:  # FreeType без поддержки вариаций: начертание по умолчанию
            pass
    return f


#: Маюскульные (выровненные по высоте заглавных) цифры антиквы: у Playfair по умолчанию
#: минускульные, и «+11°» в строке погоды читалось строчным. Нужен движок raqm; без него
#: (`OSError`/`KeyError` у Pillow) — цифры как есть.
_FEATURES = ["lnum"]


def _text(
    d: ImageDraw.ImageDraw,
    xy: tuple[float, float],
    text: str,
    f: ImageFont.FreeTypeFont,
    fill: tuple[int, int, int],
) -> None:
    try:
        d.text(xy, text, font=f, fill=fill, features=_FEATURES)
    except (OSError, KeyError):
        d.text(xy, text, font=f, fill=fill)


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
        _text(d, (cx, top), ch, f, INK)
        cx += f.getlength(ch) + track
    return round(x)


def draw_header(im: Image.Image, day_line: str) -> None:
    """Шапка на месте: вордмарк, «ОБРАЗ ДНЯ» с линией, строка дня и погоды (`day_line` уже
    собрана как «В четверг · Москва +12° · …»). Координаты масштабируются от ширины холста."""
    k = im.width / BASE_W
    d = ImageDraw.Draw(im)
    draw_mark(im, round(MARGIN * k), round(MARK_TOP * k), max(1, round(MARK_SIZE * k)))
    if day_line:
        f_day = _font(SERIF_FONT, max(1, round(DAY_SIZE * k)))
        _text(d, (round(MARGIN * k), round(DAY_TOP * k)), day_line, f_day, INK)
    f_eye = _font(SERIF_FONT, max(1, round(EYEBROW_SIZE * k)), variation="Medium")
    left = _draw_tracked_right(
        d, round(EYEBROW_RIGHT * k), round(EYEBROW_CENTER_Y * k), EYEBROW, f_eye
    )
    rule_x0 = round(EYEBROW_RIGHT * k) + round(RULE_GAP * k)
    rule_x1 = round(RULE_RIGHT * k)
    if rule_x1 > rule_x0 and left > 0:
        y = round(EYEBROW_CENTER_Y * k)
        d.line((rule_x0, y, rule_x1, y), fill=ROSE, width=max(1, round(RULE_WIDTH * k)))


def _wrap(f: ImageFont.FreeTypeFont, text: str, width: int) -> list[str]:
    """Перенос по словам; слово шире строки остаётся на своей строке целиком."""
    lines: list[str] = []
    cur = ""
    for word in text.split():
        trial = f"{cur} {word}".strip()
        if f.getlength(trial) <= width or not cur:
            cur = trial
        else:
            lines.append(cur)
            cur = word
    if cur:
        lines.append(cur)
    return lines


def title_lines(title: str, width: int, k: float) -> tuple[ImageFont.FreeTypeFont, list[str]]:
    """Заголовок не длиннее `TITLE_MAX_LINES` строк: кегль ужимается от `TITLE_SIZE` до
    `TITLE_MIN_SIZE`; не влезло и так — последняя строка с многоточием."""
    size = TITLE_SIZE
    while True:
        f = _font(SERIF_FONT, max(1, round(size * k)))
        lines = _wrap(f, title, width)
        if len(lines) <= TITLE_MAX_LINES or size <= TITLE_MIN_SIZE:
            break
        size -= 2
    if len(lines) > TITLE_MAX_LINES:
        lines = lines[:TITLE_MAX_LINES]
        last = lines[-1]
        while last and f.getlength(last + "…") > width:
            last = last[:-1]
        lines[-1] = last.rstrip() + "…"
    return f, lines


def draw_footer(im: Image.Image, title: str, subtitle: str | None) -> None:
    """Подвал на месте: розовая линия между полями, заголовок антиквой, подпись курсивом."""
    k = im.width / BASE_W
    d = ImageDraw.Draw(im)
    x0, x1 = round(MARGIN * k), im.width - round(MARGIN * k)
    y = round(FOOTER_RULE_Y * k)
    d.line((x0, y, x1, y), fill=ROSE, width=max(1, round(RULE_WIDTH * k)))
    top = round(TITLE_TOP * k)
    if title:
        f, lines = title_lines(title, x1 - x0, k)
        # Интерлиньяж от кегля, не от метрик: у Playfair ascent+descent ≈ 1,33 em, и две
        # строки по метрикам выталкивали подпись за нижнее поле.
        line_h = round(f.size * TITLE_LINE_HEIGHT)
        for i, line in enumerate(lines):
            _text(d, (x0, top + i * line_h), line, f, INK)
        top += line_h * len(lines) + round(SUBTITLE_GAP * k)
    if subtitle:
        f_sub = _font(SERIF_ITALIC_FONT, max(1, round(SUBTITLE_SIZE * k)))
        asc, desc = f_sub.getmetrics()
        if top + asc + desc <= round(FOOTER_BOTTOM * k):
            _text(d, (x0, top), subtitle, f_sub, MUTED)


def paper_sample(im: Image.Image) -> tuple[int, int, int]:
    """Проба цвета бумаги — медиана зоны A: текст и линия шапки модели там в меньшинстве, медиана
    их не замечает."""
    arr = np.asarray(im.convert("RGB"))
    zone = arr[: max(1, int(im.height * ZONE_A)), :, :].reshape(-1, 3)
    r, g, b = (int(v) for v in np.median(zone, axis=0))
    return r, g, b


def clear_zones(im: Image.Image, sample: tuple[int, int, int]) -> None:
    """Закрасить шапку и подвал модели её же бумагой: зоны A и C целиком в цвет пробы. Модель
    рисует их как на референсе, чтобы держать место (с пустой зоной она клала туда вещи), а наши
    рисуются поверх."""
    d = ImageDraw.Draw(im)
    d.rectangle((0, 0, im.width, int(im.height * ZONE_A)), fill=sample)
    d.rectangle((0, int(im.height * ZONE_C_TOP), im.width, im.height), fill=sample)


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


def overlay(png: bytes, *, day_line: str, title: str, subtitle: str | None) -> bytes:
    """PNG картинки GPT → PNG с бумагой эталонного тона, нашей шапкой и нашим подвалом. Тот же
    вход — те же байты. Нечитаемые байты — `RenderError`, как у `render.prepare_custom_image`."""
    try:
        im = Image.open(io.BytesIO(png))
        im.load()
    except Exception as e:  # noqa: BLE001 — любые битые байты = не картинка
        raise RenderError("это не картинка: ответ модели не читается") from e
    rgb = im.convert("RGB")
    sample = paper_sample(rgb)
    clear_zones(rgb, sample)
    rgb = warm_paper(rgb, sample)
    draw_header(rgb, day_line)
    draw_footer(rgb, title, subtitle)
    buf = io.BytesIO()
    rgb.save(buf, "PNG", optimize=False)
    return buf.getvalue()


def overlay_header(png: bytes, day_line: str) -> bytes:
    """Только шапка (без подвала): для тестов и совместимости; картинка поста идёт через
    `overlay`."""
    return overlay(png, day_line=day_line, title="", subtitle=None)
