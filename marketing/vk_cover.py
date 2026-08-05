"""Обложка сообщества ВК.

    ../backend/.venv/bin/python vk_cover.py

Почему генератор, а не правка картинки руками: обложку придётся пересобирать (слоган, набор
платформ), а каждая ручная пересборка — это шанс снова обрезать вордмарк или уехать мимо палитры.
Цвета и метрики берутся из тех же источников, что продукт (DESIGN.md, HeroSection.vue).

────────────────────────────────────────────────────────────────────────────────────────────
ВОРДМАРК — НЕ ТРОГАТЬ (owner 2026-08-03)

`SWAP` под `SWAP`, верхний — ink, нижний — accent-deep, со сдвигом вправо. Это и есть логотип, по
нему продукт узнаю́т. Метрики скопированы с лендинга (`HeroSection.vue`, `.mark__w`), не подобраны
на глаз:

    line-height 0.84 · letter-spacing −0.045em · нижняя строка margin-left 0.16em

Была попытка сделать обложку «поинтереснее» через drenched-фон глубокой розы и перекраску
вордмарка в кремовый с персиковым — владелец отклонил: фон не тот, а логотип без пары
«чёрный + роза» и без сдвига перестаёт быть логотипом. Смелость ищем в масштабе и ритме, а не в
перекраске марки и не в фоне.

Свечения (`primary-soft` как hero-radial) здесь тоже нет, и это тоже вывод из попытки: на бумаге
#f4ebef розовый #d29bab ТЕМНЕЕ фона, поэтому «свет» работает грязным пятном — ровно тот
градиентный налёт, из-за которого фон и забраковали.

Трекинг PIL не умеет сам, поэтому строка рисуется по глифам (`_tracked`) — иначе вордмарк
расползается и перестаёт совпадать с лендингом.

────────────────────────────────────────────────────────────────────────────────────────────
ЧТО ПОЧИНЕНО ПО ЗАМЕЧАНИЯМ И ОСТАЁТСЯ В СИЛЕ

  • фон — точный токен `bg` #f4ebef, а не почти-белое с градиентом;
  • ширина МЕРЯЕТСЯ по шрифту (с учётом трекинга), кегль подбирается под место — прикидка и
    обрезала букву; в конце проверки на вылет: скрипт падает, а не отдаёт битую картинку;
  • упоминаний городов нет;
  • у ВК обложка на мобиле обрезается до центральной зоны — всё смысловое внутри SAFE_RATIO,
    иначе прижатый к краю вордмарк на телефоне просто исчезает.

ТЕКСТ. Про вещи пишем «отдать», а не «обменять»: продукт про дарение (ст. 572 ГК), «обмен» — и не
про то, и юридически другое слово, а обложка публичная.
"""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

HERE = Path(__file__).parent
FONTS = Path("/Users/bob/work/swapswap/mobile/node_modules/@expo-google-fonts")
UNBOUNDED = FONTS / "unbounded/800ExtraBold/Unbounded_800ExtraBold.ttf"
GOLOS_BOLD = FONTS / "golos-text/700Bold/GolosText_700Bold.ttf"
GOLOS_MED = FONTS / "golos-text/500Medium/GolosText_500Medium.ttf"

# Токены DESIGN.md.
BG = (244, 235, 239)  # #f4ebef — пудрово-розовая бумага (НЕ крем)
INK = (39, 33, 40)  # #272128
ACCENT_DEEP = (168, 66, 95)  # #a8425f
MUTED = (107, 94, 100)  # #6b5e64

# Метрики вордмарка — с лендинга (.mark__w), не подбирать заново.
MARK = "SWAP"
MARK_TRACKING = -0.045  # em
MARK_LINE_STEP = 0.84  # em, line-height
MARK_OFFSET = 0.16  # em, сдвиг нижней строки вправо

HEAD = ("Отдай, что не носишь.", "Забери, что понравится.")
SUB = "Бесплатное приложение · Android и iPhone"

# Доля ширины, которую ВК гарантированно показывает на мобиле (центральная часть кадра).
SAFE_RATIO = 1196 / 1590


def _tracked_width(font: ImageFont.FreeTypeFont, text: str, tracking_px: float) -> int:
    """Ширина строки с межбуквенным интервалом. Хвостовой интервал после последнего глифа не
    считаем — иначе справа появляется фантомный отступ и марка кажется съехавшей."""
    return round(sum(font.getlength(ch) for ch in text) + tracking_px * (len(text) - 1))


def _tracked(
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
        w = _tracked_width(f, MARK, size * MARK_TRACKING) + round(size * MARK_OFFSET)
        b = f.getbbox(MARK)
        h = round(size * MARK_LINE_STEP) + (b[3] - b[1])
        if w <= max_w and h <= max_h:
            return f
        size -= 1
    return ImageFont.truetype(str(UNBOUNDED), 12)


def fit(path: Path, text: str, max_w: int, start: int) -> ImageFont.FreeTypeFont:
    size = start
    while size > 10:
        f = ImageFont.truetype(str(path), size)
        b = f.getbbox(text)
        if b[2] - b[0] <= max_w:
            return f
        size -= 1
    return ImageFont.truetype(str(path), 10)


def render(w: int, h: int, name: str) -> None:
    img = Image.new("RGB", (w, h), BG).convert("RGBA")

    safe_w = int(w * SAFE_RATIO)
    safe_x0 = (w - safe_w) // 2
    safe_x1 = safe_x0 + safe_w
    gutter = int(safe_w * 0.06)

    # Вордмарк — правая колонка, как в присланном макете. Крупный: display-шрифт в DESIGN.md
    # заведён «ТОЛЬКО под вордмарк и мега-слова», мельчить его тут нечем.
    mark_font = fit_mark(int(safe_w * 0.34), int(h * 0.62), int(h * 0.46))
    ms = mark_font.size
    track = ms * MARK_TRACKING
    offset = round(ms * MARK_OFFSET)
    mb = mark_font.getbbox(MARK)
    mark_w = _tracked_width(mark_font, MARK, track) + offset
    line_step = round(ms * MARK_LINE_STEP)
    mark_h = line_step + (mb[3] - mb[1])

    # Левая колонка — обещание. Кегль задаётся ОТНОШЕНИЕМ к вордмарку, а не «по остатку места»:
    # при выключке по остатку блок распирало ровно по краям безопасной зоны (запас 1px), и поля
    # исчезали. Ширина после этого — что получится, лишь бы влезло.
    text_col = safe_w - mark_w - gutter
    head_font = fit(GOLOS_BOLD, max(HEAD, key=len), text_col, int(ms * 0.55))
    head_w = max(head_font.getbbox(x)[2] - head_font.getbbox(x)[0] for x in HEAD)
    sub_font = fit(GOLOS_MED, SUB, text_col, max(12, int(head_font.size * 0.42)))

    # Обе колонки центрируем в безопасной зоне: при выключке по краям справа зияла дыра
    # шириной в четверть кадра, и композиция читалась незаконченной.
    block_w = head_w
    total = block_w + gutter + mark_w
    x0 = safe_x0 + (safe_w - total) // 2
    mark_x = x0 + block_w + gutter

    d = ImageDraw.Draw(img)

    # ── обещание ──
    head_step = int(head_font.size * 1.26)
    gap = int(sub_font.size * 1.6)
    block_h = head_step * (len(HEAD) - 1) + head_font.size + gap + sub_font.size
    y = (h - block_h) // 2
    head_top = y
    for i, line in enumerate(HEAD):
        lb = head_font.getbbox(line)
        d.text((x0 - lb[0], y - lb[1]), line, font=head_font, fill=INK if i == 0 else ACCENT_DEEP)
        y += head_step
    head_bottom = y - head_step + head_font.size  # низ последней строки обещания
    y += gap
    sb = sub_font.getbbox(SUB)
    d.text((x0 - sb[0], y - sb[1]), SUB, font=sub_font, fill=MUTED)

    # ── вордмарк: ink сверху, accent-deep снизу со сдвигом вправо (это и есть логотип) ──
    # Центрируем его по ПАРЕ СТРОК ОБЕЩАНИЯ, а не по холсту. По холсту он вставал заметно ниже:
    # текстовый блок включает подпись и тянет свой центр вниз, поэтому основная масса текста
    # оказывалась выше марки, и лого читалось провисшим (owner 2026-08-03).
    head_center = (head_top + head_bottom) // 2
    mark_y = head_center - mark_h // 2
    _tracked(d, (mark_x, mark_y - mb[1]), MARK, mark_font, INK, track)
    _tracked(d, (mark_x + offset, mark_y + line_step - mb[1]), MARK, mark_font, ACCENT_DEEP, track)

    # Страховка от того самого дефекта: ничего не вылезает за безопасную зону и за холст.
    assert safe_x0 >= 0 and safe_x1 <= w, "безопасная зона вне холста"
    assert x0 >= safe_x0, "обещание вылезло за безопасную зону слева"
    assert mark_x + mark_w <= safe_x1, "вордмарк вылез за безопасную зону справа"
    assert x0 + head_w <= mark_x, "обещание налезает на вордмарк"
    assert mark_y >= 0 and mark_y + mark_h <= h, "вордмарк не помещается по высоте"

    out = HERE / name
    img.convert("RGB").save(out, "PNG", optimize=True)
    print(
        f"{out.name}: {w}×{h} · {out.stat().st_size // 1024} КБ · "
        f"вордмарк {ms}pt (трекинг {track:.1f}px, сдвиг {offset}px), "
        f"обещание {head_font.size}pt · запас справа {safe_x1 - (mark_x + mark_w)}px"
    )


render(1590, 400, "vk-cover-1590x400.png")  # официальный размер обложки сообщества
render(1920, 768, "vk-cover-1920x768.png")  # пропорция присланного макета
