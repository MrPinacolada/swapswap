"""Общие примитивы бренда для генераторов картинок (`vk_cover.py`, `direct_creatives.py`).

Вынесено из vk_cover.py, когда генераторов стало два. Причина ровно одна: метрики вордмарка —
это НЕ подобранные на глаз числа, а копия с лендинга (`HeroSection.vue`, `.mark__w`). Держать их
в двух файлах значит гарантированно однажды поправить в одном и забыть в другом, а разъехавшийся
логотип виден всем и сразу.

────────────────────────────────────────────────────────────────────────────────────────────
ВОРДМАРК — НЕ ТРОГАТЬ (owner 2026-08-03)

`SWAP` под `SWAP`, верхний — ink, нижний — accent-deep, со сдвигом вправо. Это и есть логотип,
по нему продукт узнаю́т.

    line-height 0.84 · letter-spacing −0.045em · нижняя строка margin-left 0.16em

Была попытка сделать «поинтереснее» через drenched-фон глубокой розы и перекраску вордмарка в
кремовый с персиковым — владелец отклонил: фон не тот, а логотип без пары «чёрный + роза» и без
сдвига перестаёт быть логотипом. Смелость ищем в масштабе и ритме, а не в перекраске марки.

Свечения (`primary-soft` как hero-radial) нет и не будет: на бумаге #f4ebef розовый #d29bab
ТЕМНЕЕ фона, поэтому «свет» работает грязным пятном.

Трекинг PIL не умеет сам, поэтому строка рисуется по глифам (`tracked`) — иначе вордмарк
расползается и перестаёт совпадать с лендингом.

ШИРИНУ ТЕКСТА МЕРЯЕМ ПО ШРИФТУ, а не прикидываем: именно прикидка однажды обрезала букву.
Все `fit_*` подбирают кегль под реальную доступную ширину.
"""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

FONTS = Path(__file__).resolve().parents[1] / "mobile/node_modules/@expo-google-fonts"
UNBOUNDED = FONTS / "unbounded/800ExtraBold/Unbounded_800ExtraBold.ttf"
GOLOS_BOLD = FONTS / "golos-text/700Bold/GolosText_700Bold.ttf"
GOLOS_MED = FONTS / "golos-text/500Medium/GolosText_500Medium.ttf"
GOLOS_SEMI = FONTS / "golos-text/600SemiBold/GolosText_600SemiBold.ttf"
GOLOS_REG = FONTS / "golos-text/400Regular/GolosText_400Regular.ttf"

# Токены DESIGN.md.
BG = (244, 235, 239)  # #f4ebef — пудрово-розовая бумага (НЕ крем)
SURFACE = (253, 247, 249)  # #fdf7f9
INK = (39, 33, 40)  # #272128
ACCENT_DEEP = (168, 66, 95)  # #a8425f
MUTED = (107, 94, 100)  # #6b5e64
LINE = (230, 214, 220)  # #e6d6dc
SURFACE_SUNK = (236, 224, 229)  # #ece0e5 — утопленная плашка (плейсхолдер, нейтральный чип)
PRIMARY_DEEP = (155, 58, 87)  # #9b3a57 — заливка под БЕЛЫЙ текст (пилюля баллов на карточке)
ACCENT_TINT = (243, 221, 228)  # #f3dde4 — светлая роза «беру», текст на ней ACCENT_DEEP
GIVE_DEEP = (47, 94, 78)  # #2f5e4e — зелёный ТОЛЬКО «отдаю», для текста на GIVE_TINT
GIVE_TINT = (227, 233, 227)  # #e3e9e3
WHITE = (255, 255, 255)

# Метрики вордмарка — с лендинга (.mark__w), не подбирать заново.
MARK = "SWAP"
MARK_TRACKING = -0.045  # em
MARK_LINE_STEP = 0.84  # em, line-height
MARK_OFFSET = 0.16  # em, сдвиг нижней строки вправо


def tracked_width(font: ImageFont.FreeTypeFont, text: str, tracking_px: float) -> int:
    """Ширина строки с межбуквенным интервалом. Хвостовой интервал после последнего глифа не
    считаем — иначе справа появляется фантомный отступ и марка кажется съехавшей."""
    return round(sum(font.getlength(ch) for ch in text) + tracking_px * (len(text) - 1))


def tracked(
    d: ImageDraw.ImageDraw,
    xy: tuple[int, int],
    text: str,
    font: ImageFont.FreeTypeFont,
    fill: tuple[int, int, int],
    tracking_px: float,
) -> None:
    """PIL не умеет letter-spacing — рисуем по глифам. Без этого вордмарк расползается и
    перестаёт совпадать с лендингом."""
    x, y = xy
    for ch in text:
        d.text((round(x), y), ch, font=font, fill=fill)
        x += font.getlength(ch) + tracking_px


def fit_mark(max_w: int, max_h: int, start: int) -> ImageFont.FreeTypeFont:
    """Наибольший кегль, при котором ЛОКАП вордмарка (две строки + сдвиг + трекинг) влезает."""
    size = start
    while size > 12:
        f = ImageFont.truetype(str(UNBOUNDED), size)
        w = tracked_width(f, MARK, size * MARK_TRACKING) + round(size * MARK_OFFSET)
        b = f.getbbox(MARK)
        h = round(size * MARK_LINE_STEP) + (b[3] - b[1])
        if w <= max_w and h <= max_h:
            return f
        size -= 1
    return ImageFont.truetype(str(UNBOUNDED), 12)


def fit(path: Path, text: str, max_w: int, start: int) -> ImageFont.FreeTypeFont:
    """Наибольший кегль, при котором строка влезает в `max_w`."""
    size = start
    while size > 10:
        f = ImageFont.truetype(str(path), size)
        b = f.getbbox(text)
        if b[2] - b[0] <= max_w:
            return f
        size -= 1
    return ImageFont.truetype(str(path), 10)


def fit_lines(path: Path, lines: tuple[str, ...], max_w: int, start: int) -> ImageFont.FreeTypeFont:
    """Наибольший кегль, при котором В ПИКСЕЛЯХ влезают ВСЕ строки.

    Не `fit(..., max(lines, key=len))`: «Заберём вещи,» и «которые жалко» — по 13 знаков, но
    вторая заметно шире, и кегль, подобранный по первой, роняет вторую за край. Ассерт это
    ловил, но лечить надо здесь, а не подгонкой переносов.
    """
    size = start
    while size > 10:
        f = ImageFont.truetype(str(path), size)
        if all(f.getbbox(t)[2] - f.getbbox(t)[0] <= max_w for t in lines):
            return f
        size -= 1
    return ImageFont.truetype(str(path), 10)


def mark_metrics(font: ImageFont.FreeTypeFont) -> tuple[float, int, int, int, tuple[int, int, int, int]]:
    """(трекинг px, сдвиг px, ширина локапа, высота локапа, bbox) для данного кегля."""
    ms = font.size
    track = ms * MARK_TRACKING
    offset = round(ms * MARK_OFFSET)
    bbox = font.getbbox(MARK)
    width = tracked_width(font, MARK, track) + offset
    line_step = round(ms * MARK_LINE_STEP)
    height = line_step + (bbox[3] - bbox[1])
    return track, offset, width, height, bbox


def draw_wordmark(
    d: ImageDraw.ImageDraw,
    font: ImageFont.FreeTypeFont,
    x: int,
    y: int,
    *,
    top: tuple[int, int, int] = INK,
    bottom: tuple[int, int, int] = ACCENT_DEEP,
) -> None:
    """Логотип: ink сверху, accent-deep снизу со сдвигом вправо. `y` — верх локапа."""
    track, offset, _, _, bbox = mark_metrics(font)
    line_step = round(font.size * MARK_LINE_STEP)
    tracked(d, (x, y - bbox[1]), MARK, font, top, track)
    tracked(d, (x + offset, y + line_step - bbox[1]), MARK, font, bottom, track)


# ── Примитивы карточки ленты ────────────────────────────────────────────────────────────────
# Жили в vk_howto.py, вынесены, когда карточка понадобилась второму генератору (direct_app.py).
# Причина та же, по которой сюда переехал вордмарк: карточка ленты — узнаваемый объект продукта,
# и две её копии однажды разъедутся скруглением или пилюлей баллов. После переноса SHA-256
# картинок ВК сверены — не изменились.


def font(path: Path, size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(str(path), size)


def rounded_photo(src: Path, box: tuple[int, int], radius: int) -> Image.Image:
    """Фото, обрезанное по центру под box и скруглённое. Обрезаем, а не жмём: вещь на растянутом
    кадре читается как чужой сток."""
    im = Image.open(src).convert("RGB")
    tw, th = box
    scale = max(tw / im.width, th / im.height)
    im = im.resize((round(im.width * scale), round(im.height * scale)), Image.LANCZOS)
    left = (im.width - tw) // 2
    top = (im.height - th) // 2
    im = im.crop((left, top, left + tw, top + th))
    mask = Image.new("L", box, 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, tw - 1, th - 1), radius=radius, fill=255)
    out = Image.new("RGB", box, SURFACE)
    out.paste(im, (0, 0), mask)
    return out


def chip(
    d: ImageDraw.ImageDraw,
    xy: tuple[int, int],
    text: str,
    fnt: ImageFont.FreeTypeFont,
    bg: tuple[int, int, int],
    fg: tuple[int, int, int],
    *,
    padx: int = 34,
    pady: int = 20,
    anchor: str = "center",
) -> tuple[int, int]:
    """Пилюля. anchor="center" — xy это центр, "lt" — левый верхний угол."""
    b = fnt.getbbox(text)
    tw, th = b[2] - b[0], b[3] - b[1]
    w, h = tw + padx * 2, th + pady * 2
    x, y = (xy[0], xy[1]) if anchor == "lt" else (xy[0] - w // 2, xy[1] - h // 2)
    d.rounded_rectangle((x, y, x + w, y + h), radius=h // 2, fill=bg)
    d.text((x + padx - b[0], y + pady - b[1]), text, font=fnt, fill=fg)
    return w, h
