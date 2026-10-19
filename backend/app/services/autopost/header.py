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

Выход — 4:5, не 2:3 (владелец 09.10): Telegram растягивает фото на всю ширину пузыря, только
если оно не уже 4:5, а 2:3 показывает узкой полосой с размытыми боками. Модель по-прежнему
рисует 2:3 по референсу; коллаж между её шапкой и подвалом обрезается по вещам и подписям и
вписывается в середину холста 4:5 между нашей шапкой и подвалом, края растворяются в бумагу.

Тон (D-184, владелец 16.10: картинка рубрики знака должна отличаться от образа дня и быть
«похожей на креатив по гороскопу»): у образа дня `LIGHT` (нынешние константы), у рубрики знака
`NIGHT` (ночная чернильно-синяя бумага, кремовый текст, розовый иконки для линии и низа `S`).
`Tone` протянут через шапку, подвал, сдвиг бумаги и обрезку коллажа; без аргумента всё как
было, байт в байт.
"""

from __future__ import annotations

import io
from dataclasses import dataclass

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
#: Границы закраски подстраиваются под то, что нарисовала модель (владелец 08.10: «наш хедер
#: немного перекрывает креатив»): низ шапки — первая чистая полоса бумаги под её строкой погоды
#: в окне [ZONE_A_MIN, ZONE_A], верх подвала — последняя чистая полоса над её линией в окне
#: [ZONE_C_MIN, ZONE_C_MAX]. Чистой полосы нет — ZONE_A / ZONE_C_TOP как запас. Своя строка дня
#: кончается около 0,134 высоты, поэтому ниже ZONE_A_MIN закраска не поднимается.
ZONE_A_MIN = 0.135
#: Чистой полосы под строкой погоды модели нет (подложки за вещами другого тона сливаются со
#: строкой) — режем здесь, а не по `ZONE_A`: строка погоды модели во всех разобранных
#: генерациях кончается на 0,134 высоты, а вещи бывают и выше 0,17 (10.10: срезало верх куртки).
ZONE_A_FALLBACK = 0.138
ZONE_C_MIN = 0.80
ZONE_C_MAX = 0.835
PAPER_RUN_ROWS = 6
PAPER_ROW_SHARE = 0.995
#: Верх подвала модели (владелец 10.10: подвал срезал сапоги). Модель часто ставит вещи до
#: 84–86% высоты, а свой подвал (линию или заголовок) — на 83–92%; окно [ZONE_C_MIN, ZONE_C_MAX]
#: такие вещи резало. Подвал модели узнаём по виду: после пустой полосы (`FOOTER_GAP_ROWS`
#: строк почти без чернил в средней части) идёт широкая строка (`FOOTER_ROW_SHARE` средней
#: части), и её блок начинается у левого поля (`FOOTER_LEFT` ширины) — так стоят линия и
#: заголовок, а подписи к вещам начинаются правее.
FOOTER_SEARCH_BOTTOM = 0.95
FOOTER_GAP_ROWS = 6
FOOTER_GAP_SHARE = 0.065
FOOTER_ROW_SHARE = 0.2
FOOTER_LEFT = 0.12
FOOTER_BLOCK_ROWS = 24
#: Выносные элементы букв заголовка (Й, б, д) торчат над его широкой строкой (до ~6% средней
#: части, поэтому порог «пустой» полосы не ноль): начало блока поднимаем по строкам с
#: чернилами не выше этого.
FOOTER_ASCENT_ROWS = 14
FOOTER_ASCENT_SHARE = 0.004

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


@dataclass(frozen=True)
class Tone:
    """Цвета бумаги холста, текста и линий шапки и подвала (D-184). `cut` это низ разрезанной `S`
    вордмарка: у светлого тона он же `rose` (розовый пака), у ночного оба берут малиновый
    иконки: на тёмном он читается лучше."""

    paper: tuple[int, int, int]
    ink: tuple[int, int, int]
    muted: tuple[int, int, int]
    rose: tuple[int, int, int]
    cut: tuple[int, int, int]


#: Образ дня: пудровая бумага, сливовые чернила, розовый пака. Это нынешние константы, поэтому
#: `overlay` без `tone` даёт прежние байты.
LIGHT = Tone(paper=PAPER, ink=INK, muted=MUTED, rose=ROSE, cut=ROSE)
#: Рубрика знака (владелец 16.10): ночная бумага. Глубокое индиго со сливовым сдвигом
#: (`R = G < B`, в семье чернил `INK`), а не чёрный и не навью: `#151A2B` в тёмной теме Telegram
#: сливался с пузырём `#182533` и читался как дыра в экране, `#1F2140` уходил в банковский
#: синий. Текст кремовый (бумага образа дня, 14,1:1 на ночной), приглушённый `#B9AFB7` (7,8:1),
#: линии и низ `S` малиновый иконки `#D7406B` (3,8:1 для линии и крупного знака; у `ROSE` было
#: бы 2,9:1).
NIGHT = Tone(
    paper=(0x1C, 0x1B, 0x36),
    ink=PAPER,
    muted=(0xB9, 0xAF, 0xB7),
    rose=(0xD7, 0x40, 0x6B),
    cut=(0xD7, 0x40, 0x6B),
)

MARK_FONT = "Unbounded_800ExtraBold.ttf"
SERIF_FONT = "PlayfairDisplay[wght].ttf"
SERIF_ITALIC_FONT = "PlayfairDisplay-Italic[wght].ttf"
#: D-184: глифы знаков зодиака (U+2648..U+2653) — подмножество Noto Sans Symbols (OFL,
#: `assets/fonts/OFL-NotoSansSymbols.txt`). У Playfair этих символов нет.
GLYPH_FONT = "NotoSansSymbols-Zodiac.ttf"
#: Зазор между глифом знака и надписью (на холсте 1024).
GLYPH_GAP = 10
MARK_TRACKING = -0.045  # em, как у вордмарка лендинга

#: Шапка на холсте 1024 в ширину (по референсу): левое поле, верх вордмарка и его размер,
#: строка дня, «ОБРАЗ ДНЯ» справа и линия от него до правого поля.
MARGIN = 96
MARK_TOP = 52
MARK_SIZE = 100
DAY_TOP = 168
DAY_SIZE = 31
DAY_MIN_SIZE = 22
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
#: Подпись правит модератор (владелец 12.10): длинная ужимается до этого кегля, дальше многоточие.
SUBTITLE_MIN_SIZE = 22
SUBTITLE_GAP = 14
FOOTER_BOTTOM = 1536 - 40

#: Холст поста 4:5 (на ширине 1024 — 1280 в высоту). Шапка стоит как на референсе, подвал
#: прижат к низу (сдвиг `BUBBLE_H - BASE_H`), коллаж — в окне между ними: сверху под строкой
#: дня, снизу над линией подвала, по бокам `BODY_SIDE` (подписи модели у краёв, поэтому уже
#: полей текста). Коллаж только уменьшается, края растворяются в бумагу на `BODY_FEATHER`.
BASE_H = 1536
BUBBLE_W, BUBBLE_H = 4, 5
BODY_TOP = 216
BODY_BOTTOM_GAP = 12
BODY_SIDE = 24
BODY_PAD = 20
BODY_FEATHER = 16  # не шире `BODY_PAD`: растворяется бумага вокруг вещей, не сами вещи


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


def draw_mark(im: Image.Image, x: int, y: int, size: int, *, tone: Tone = LIGHT) -> int:
    """`SWAP` чернилами тона, первая `S` разрезана пополам: верх чернила, низ `tone.cut`. `y` —
    верх глифов. Возвращает правый край строки."""
    f = _font(MARK_FONT, size)
    track = size * MARK_TRACKING
    top = int(y - f.getbbox("SWAP")[1])
    d = ImageDraw.Draw(im)

    s_box = f.getbbox("S")
    layer = Image.new("RGBA", im.size, (0, 0, 0, 0))
    ImageDraw.Draw(layer).text((x, top), "S", font=f, fill=tone.ink + (255,))
    cut = int(top + s_box[1] + (s_box[3] - s_box[1]) // 2)
    bottom = layer.crop((0, cut, im.width, im.height))
    _r, _g, _b, a = bottom.split()
    bottom = Image.merge("RGBA", (*[Image.new("L", bottom.size, c) for c in tone.cut], a))
    layer.paste(bottom, (0, cut), bottom)
    im.paste(layer, (0, 0), layer)

    cx = x + f.getlength("S") + track
    for ch in "WAP":
        d.text((round(cx), top), ch, font=f, fill=tone.ink)
        cx += f.getlength(ch) + track
    return round(cx - track)


def _draw_tracked_right(
    d: ImageDraw.ImageDraw,
    right: int,
    center_y: int,
    text: str,
    f: ImageFont.FreeTypeFont,
    fill: tuple[int, int, int] = INK,
) -> int:
    """Разреженные заглавные, прижатые к правому краю; возвращает левый край текста."""
    track = f.size * EYEBROW_TRACKING
    width = sum(f.getlength(ch) for ch in text) + track * (len(text) - 1)
    ascent, descent = f.getmetrics()
    top = center_y - (ascent - descent) / 2
    x = right - width
    cx = x
    for ch in text:
        _text(d, (cx, top), ch, f, fill)
        cx += f.getlength(ch) + track
    return round(x)


def _draw_glyph(
    d: ImageDraw.ImageDraw,
    glyph: str,
    *,
    right: int,
    center_y: int,
    f_eye: ImageFont.FreeTypeFont,
    k: float,
    fill: tuple[int, int, int] = INK,
) -> None:
    """Глиф знака слева от надписи (D-184): в высоту заглавной буквы надписи, тем же цветом, с
    зазором `GLYPH_GAP`. Кегль подбирается по высоте глифа, а не берётся как у текста: у
    символьного шрифта знаки выше капители антиквы."""
    cap = f_eye.getbbox("О", anchor="ls")
    target = max(1, -cap[1])  # высота заглавной над базовой линией
    probe = _font(GLYPH_FONT, int(f_eye.size))
    probe_h = max(1, -probe.getbbox(glyph, anchor="ls")[1])
    f_glyph = _font(GLYPH_FONT, max(1, round(int(f_eye.size) * target / probe_h)))
    b = f_glyph.getbbox(glyph, anchor="ls")
    ascent, descent = f_eye.getmetrics()
    baseline = center_y - (ascent - descent) / 2 + ascent
    x = right - round(GLYPH_GAP * k) - b[2]
    d.text((x, baseline), glyph, font=f_glyph, fill=fill, anchor="ls")


def draw_header(
    im: Image.Image,
    day_line: str,
    *,
    eyebrow: str = EYEBROW,
    glyph: str | None = None,
    tone: Tone = LIGHT,
) -> None:
    """Шапка на месте: вордмарк, «ОБРАЗ ДНЯ» с линией, строка дня и погоды (`day_line` уже
    собрана как «В четверг · Москва +12° · …»). Координаты масштабируются от ширины холста.

    D-184: у рубрики вместо «ОБРАЗ ДНЯ» имя знака прописными (`eyebrow`) и его глиф слева
    (`glyph`); линия как была; цвета из `tone` (ночная бумага рубрики). Без этих аргументов
    шапка образа дня прежняя, байт в байт."""
    k = im.width / BASE_W
    d = ImageDraw.Draw(im)
    draw_mark(im, round(MARGIN * k), round(MARK_TOP * k), max(1, round(MARK_SIZE * k)), tone=tone)
    if day_line:
        # С погодой по городам строка длиннее: кегль ужимается до `DAY_MIN_SIZE`, чтобы строка
        # уместилась между полями (верх строки на месте, низ только поднимается).
        width = im.width - 2 * round(MARGIN * k)
        size = DAY_SIZE
        f_day = _font(SERIF_FONT, max(1, round(size * k)))
        while f_day.getlength(day_line) > width and size > DAY_MIN_SIZE:
            size -= 1
            f_day = _font(SERIF_FONT, max(1, round(size * k)))
        _text(d, (round(MARGIN * k), round(DAY_TOP * k)), day_line, f_day, tone.ink)
    f_eye = _font(SERIF_FONT, max(1, round(EYEBROW_SIZE * k)), variation="Medium")
    left = _draw_tracked_right(
        d, round(EYEBROW_RIGHT * k), round(EYEBROW_CENTER_Y * k), eyebrow, f_eye, tone.ink
    )
    if glyph:
        _draw_glyph(
            d,
            glyph,
            right=left,
            center_y=round(EYEBROW_CENTER_Y * k),
            f_eye=f_eye,
            k=k,
            fill=tone.ink,
        )
    rule_x0 = round(EYEBROW_RIGHT * k) + round(RULE_GAP * k)
    rule_x1 = round(RULE_RIGHT * k)
    if rule_x1 > rule_x0 and left > 0:
        y = round(EYEBROW_CENTER_Y * k)
        d.line((rule_x0, y, rule_x1, y), fill=tone.rose, width=max(1, round(RULE_WIDTH * k)))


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


def footer_shift(im: Image.Image) -> int:
    """Сдвиг подвала по вертикали: подвал референса прижат к низу холста любой высоты."""
    return im.height - round(BASE_H * im.width / BASE_W)


def draw_footer(im: Image.Image, title: str, subtitle: str | None, *, tone: Tone = LIGHT) -> None:
    """Подвал у низа холста: линия тона между полями, заголовок антиквой, подпись курсивом."""
    k = im.width / BASE_W
    dy = footer_shift(im)
    d = ImageDraw.Draw(im)
    x0, x1 = round(MARGIN * k), im.width - round(MARGIN * k)
    y = round(FOOTER_RULE_Y * k) + dy
    d.line((x0, y, x1, y), fill=tone.rose, width=max(1, round(RULE_WIDTH * k)))
    top = round(TITLE_TOP * k) + dy
    if title:
        f, lines = title_lines(title, x1 - x0, k)
        # Интерлиньяж от кегля, не от метрик: у Playfair ascent+descent ≈ 1,33 em, и две
        # строки по метрикам выталкивали подпись за нижнее поле.
        line_h = round(f.size * TITLE_LINE_HEIGHT)
        for i, line in enumerate(lines):
            _text(d, (x0, top + i * line_h), line, f, tone.ink)
        top += line_h * len(lines) + round(SUBTITLE_GAP * k)
    if subtitle:
        width = x1 - x0
        size = SUBTITLE_SIZE
        f_sub = _font(SERIF_ITALIC_FONT, max(1, round(size * k)))
        while f_sub.getlength(subtitle) > width and size > SUBTITLE_MIN_SIZE:
            size -= 1
            f_sub = _font(SERIF_ITALIC_FONT, max(1, round(size * k)))
        line = subtitle
        while line and f_sub.getlength(line + "…") > width and f_sub.getlength(line) > width:
            line = line[:-1]
        if line != subtitle:
            line = line.rstrip() + "…"
        asc, desc = f_sub.getmetrics()
        if top + asc + desc <= round(FOOTER_BOTTOM * k) + dy:
            _text(d, (x0, top), line, f_sub, tone.muted)


def paper_sample(im: Image.Image) -> tuple[int, int, int]:
    """Проба цвета бумаги — медиана зоны A: текст и линия шапки модели там в меньшинстве, медиана
    их не замечает."""
    arr = np.asarray(im.convert("RGB"))
    zone = arr[: max(1, int(im.height * ZONE_A)), :, :].reshape(-1, 3)
    r, g, b = (int(v) for v in np.median(zone, axis=0))
    return r, g, b


def footer_top(im: Image.Image, sample: tuple[int, int, int]) -> int | None:
    """Верх подвала модели (её линии или заголовка) в пикселях или `None`, если не узнан.
    Ищется от `ZONE_C_MIN` вниз до `FOOTER_SEARCH_BOTTOM` (см. `FOOTER_*`)."""
    arr = np.asarray(im.convert("RGB")).astype(np.int16)
    ink = np.abs(arr - np.asarray(sample, dtype=np.int16)).max(axis=2) > PAPER_TOL
    w, h = im.width, im.height
    share = ink[:, int(w * 0.12) : int(w * 0.88)].mean(axis=1)
    lo = max(int(h * ZONE_C_MIN), FOOTER_GAP_ROWS)
    for y in range(lo, int(h * FOOTER_SEARCH_BOTTOM)):
        if share[y] < FOOTER_ROW_SHARE:
            continue
        if not bool((share[y - FOOTER_GAP_ROWS : y] <= FOOTER_GAP_SHARE).all()):
            continue
        cols = np.nonzero(ink[y : y + FOOTER_BLOCK_ROWS].sum(axis=0) >= 2)[0]
        if not cols.size or cols[0] > w * FOOTER_LEFT:
            continue
        top = y
        while top > lo and y - top < FOOTER_ASCENT_ROWS and share[top - 1] > FOOTER_ASCENT_SHARE:
            top -= 1
        return top
    return None


def zone_bounds(im: Image.Image, sample: tuple[int, int, int]) -> tuple[int, int]:
    """`(низ закраски шапки, верх закраски подвала)` в пикселях. Строка «бумажная», если почти
    все её пиксели не дальше `PAPER_TOL` от пробы (плоскости за вещами тоже бумага); чистая
    полоса — `PAPER_RUN_ROWS` таких строк подряд. Нет полосы в окне — запасная доля."""
    arr = np.asarray(im.convert("RGB")).astype(np.int16)
    base = np.asarray(sample, dtype=np.int16)
    paper_row = (np.abs(arr - base).max(axis=2) <= PAPER_TOL).mean(axis=1) >= PAPER_ROW_SHARE
    h = im.height
    a_bottom = int(h * ZONE_A_FALLBACK)
    for y in range(int(h * ZONE_A_MIN), int(h * ZONE_A) - PAPER_RUN_ROWS + 1):
        if bool(paper_row[y : y + PAPER_RUN_ROWS].all()):
            a_bottom = y + 2
            break
    footer = footer_top(im, sample)
    if footer is not None:
        return a_bottom, footer - 2
    c_top = int(h * ZONE_C_TOP)
    for y in range(int(h * ZONE_C_MAX), int(h * ZONE_C_MIN) + PAPER_RUN_ROWS - 1, -1):
        if bool(paper_row[y - PAPER_RUN_ROWS : y].all()):
            c_top = y - 2
            break
    return a_bottom, c_top


def warm_paper(im: Image.Image, sample: tuple[int, int, int], *, tone: Tone = LIGHT) -> Image.Image:
    """Бумага к эталону `tone.paper`: сдвиг от пробы — только у пикселей, близких к пробе
    (бумага, плоскости за вещами), с плавным спадом к границе вещей."""
    arr = np.asarray(im.convert("RGB")).astype(np.int16)
    base = np.asarray(sample, dtype=np.int16)
    delta = np.asarray(tone.paper, dtype=np.int16) - base
    if int(np.abs(delta).max()) < 2:
        return im
    dist = np.abs(arr - base).max(axis=2)
    weight = np.clip(1.0 - (dist - PAPER_TOL) / PAPER_FADE, 0.0, 1.0)[..., None]
    out = np.clip(arr + delta * weight, 0, 255).astype(np.uint8)
    return Image.fromarray(out, "RGB")


def body_box(canvas: Image.Image) -> tuple[int, int, int, int]:
    """Окно коллажа на холсте поста: под строкой дня, над линией подвала, с боковыми полями."""
    k = canvas.width / BASE_W
    side = round(BODY_SIDE * k)
    top = round(BODY_TOP * k)
    bottom = round(FOOTER_RULE_Y * k) + footer_shift(canvas) - round(BODY_BOTTOM_GAP * k)
    return side, top, canvas.width - side, bottom


def place_body(canvas: Image.Image, band: Image.Image, *, tone: Tone = LIGHT) -> None:
    """Коллаж модели (полоса между её шапкой и подвалом, бумага уже эталонная `tone.paper`) — в
    окно `body_box`: обрезка по вещам и подписям (строки и столбцы, где не меньше трёх
    «небумажных» пикселей: одиночное зерно рамку не раздувает), только уменьшение, по центру
    окна, края растворяются в бумагу. Плоскости за вещами — бумага по допуску, их края не дают
    ступеньку благодаря растворению."""
    k = canvas.width / BASE_W
    arr = np.asarray(band).astype(np.int16)
    ink = np.abs(arr - np.asarray(tone.paper, dtype=np.int16)).max(axis=2) > PAPER_TOL
    rows = np.nonzero(ink.sum(axis=1) >= 3)[0]
    cols = np.nonzero(ink.sum(axis=0) >= 3)[0]
    if rows.size == 0 or cols.size == 0:
        return
    pad = round(BODY_PAD * k)
    x0, x1 = max(0, int(cols[0]) - pad), min(band.width, int(cols[-1]) + 1 + pad)
    y0, y1 = max(0, int(rows[0]) - pad), min(band.height, int(rows[-1]) + 1 + pad)
    body = band.crop((x0, y0, x1, y1))
    bx0, by0, bx1, by1 = body_box(canvas)
    scale = min(1.0, (bx1 - bx0) / body.width, (by1 - by0) / body.height)
    if scale < 1.0:
        size = (max(1, round(body.width * scale)), max(1, round(body.height * scale)))
        body = body.resize(size, Image.Resampling.LANCZOS)
    feather = max(1, round(BODY_FEATHER * k))
    yy = np.arange(body.height)[:, None]
    xx = np.arange(body.width)[None, :]
    edge = np.minimum(np.minimum(yy, body.height - 1 - yy), np.minimum(xx, body.width - 1 - xx))
    mask = Image.fromarray((np.clip(edge / feather, 0.0, 1.0) * 255).astype(np.uint8), "L")
    x = bx0 + (bx1 - bx0 - body.width) // 2
    y = by0 + (by1 - by0 - body.height) // 2
    canvas.paste(body, (x, y), mask)


def overlay(
    png: bytes,
    *,
    day_line: str,
    title: str,
    subtitle: str | None,
    eyebrow: str = EYEBROW,
    glyph: str | None = None,
    tone: Tone = LIGHT,
) -> bytes:
    """PNG картинки GPT (2:3) → PNG поста 4:5: бумага эталонного тона, наша шапка, коллаж модели
    в середине, наш подвал внизу. Шапку и подвал модели не берём: она рисует их как на
    референсе, чтобы держать место (с пустой зоной она клала туда вещи), а граница коллажа —
    `zone_bounds`. Тот же вход — те же байты. Нечитаемые байты — `RenderError`, как у
    `render.prepare_custom_image`. `eyebrow`/`glyph` задают шапку рубрики знака, `tone` её ночную
    бумагу (D-184); без них образ дня как был."""
    try:
        im = Image.open(io.BytesIO(png))
        im.load()
    except Exception as e:  # noqa: BLE001 — любые битые байты = не картинка
        raise RenderError("это не картинка: ответ модели не читается") from e
    rgb = im.convert("RGB")
    sample = paper_sample(rgb)
    a_bottom, c_top = zone_bounds(rgb, sample)
    band = warm_paper(rgb, sample, tone=tone).crop(
        (0, a_bottom, rgb.width, max(a_bottom + 1, c_top))
    )
    canvas = Image.new("RGB", (rgb.width, round(rgb.width * BUBBLE_H / BUBBLE_W)), tone.paper)
    place_body(canvas, band, tone=tone)
    draw_header(canvas, day_line, eyebrow=eyebrow, glyph=glyph, tone=tone)
    draw_footer(canvas, title, subtitle, tone=tone)
    buf = io.BytesIO()
    canvas.save(buf, "PNG", optimize=False)
    return buf.getvalue()


def overlay_header(png: bytes, day_line: str) -> bytes:
    """Только шапка (без подвала): для тестов и совместимости; картинка поста идёт через
    `overlay`."""
    return overlay(png, day_line=day_line, title="", subtitle=None)
