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

from PIL import Image, ImageDraw, ImageFilter, ImageFont

FONTS = Path(__file__).resolve().parents[1] / "mobile/node_modules/@expo-google-fonts"
UNBOUNDED = FONTS / "unbounded/800ExtraBold/Unbounded_800ExtraBold.ttf"
UNBOUNDED_BOLD = (
    FONTS / "unbounded/700Bold/Unbounded_700Bold.ttf"
)  # маркиза (MarqueeStrip.vue)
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
SURFACE_SUNK = (
    236,
    224,
    229,
)  # #ece0e5 — утопленная плашка (плейсхолдер, нейтральный чип)
PRIMARY_DEEP = (
    155,
    58,
    87,
)  # #9b3a57 — заливка под БЕЛЫЙ текст (пилюля баллов на карточке)
ACCENT_TINT = (243, 221, 228)  # #f3dde4 — светлая роза «беру», текст на ней ACCENT_DEEP
ACCENT = (210, 113, 142)  # #d2718e — роза «беру», заливка (маркиза), текст на ней = ink
ON_DEEP = (244, 239, 228)  # #f4efe4 — текст на глубокой розе (drenched-блок)
ON_DEEP_MUTED = (214, 185, 196)  # #d6b9c4 — приглушённый светлый на розе
ON_DEEP_ACCENT = (245, 198, 166)  # #f5c6a6 — персиковый акцент на розе, крупный/bold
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


def fit_lines(
    path: Path, lines: tuple[str, ...], max_w: int, start: int
) -> ImageFont.FreeTypeFont:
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


def mark_metrics(
    font: ImageFont.FreeTypeFont,
) -> tuple[float, int, int, int, tuple[int, int, int, int]]:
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


# ── SWAP Kids вордмарк ──────────────────────────────────────────────────────────────────────
# Зеркалит `mobile/src/components/kids/KidsIdentity.tsx` (D-83 §5.2), а не придуман заново —
# та же логика, что у основного `draw_wordmark`/лендинга. Компонент рисует ОДНУ строку
# «SWAP Kids», где КАЖДАЯ буква — свой цвет (owner-тюнинг из `KIDS_LETTERS` в компоненте, не
# подбор на глаз); пробел между «SWAP» и «Kids» без цвета. Шрифт — тот же файл, что у основного
# вордмарка (`font.display` в `theme.ts` = Unbounded 800 ExtraBold). Метрики компонента:
# `fontSize: 21`, `letterSpacing: -0.6` (→ −0.6/21 em), `lineHeight: 26` (→ 26/21 em — в постере
# не нужен, строка одна, храним для точности переноса, а не для использования).
KIDS_MARK = "SWAP Kids"
KIDS_MARK_COLORS: tuple[tuple[int, int, int] | None, ...] = (
    (199, 144, 27),  # S — горчичный #C7901B
    (244, 112, 126),  # W — лосось #F4707E
    (63, 174, 176),  # A — мята #3FAEB0
    (111, 110, 108),  # P — серый #6F6E6C
    None,  # ' ' — пробел, без цвета в компоненте
    (244, 112, 126),  # K — лосось
    (199, 144, 27),  # i — горчичный
    (63, 174, 176),  # d — мята
    (111, 110, 108),  # s — серый
)
KIDS_MARK_TRACKING = -0.6 / 21  # em — letterSpacing/fontSize компонента
KIDS_MARK_LINE_STEP = 26 / 21  # em — lineHeight/fontSize компонента (не используется, для справки)


def fit_kids_mark(max_w: int, max_h: int, start: int) -> ImageFont.FreeTypeFont:
    """Наибольший кегль, при котором «SWAP Kids» с трекингом компонента влезает в `max_w`×`max_h`."""
    size = start
    while size > 12:
        f = ImageFont.truetype(str(UNBOUNDED), size)
        w = tracked_width(f, KIDS_MARK, size * KIDS_MARK_TRACKING)
        b = f.getbbox(KIDS_MARK)
        h = b[3] - b[1]
        if w <= max_w and h <= max_h:
            return f
        size -= 1
    return ImageFont.truetype(str(UNBOUNDED), 12)


def kids_mark_metrics(
    font: ImageFont.FreeTypeFont,
) -> tuple[float, int, tuple[int, int, int, int]]:
    """(трекинг px, ширина строки, bbox) — однострочный аналог `mark_metrics` без сдвига/лесенки."""
    track = font.size * KIDS_MARK_TRACKING
    width = tracked_width(font, KIDS_MARK, track)
    bbox = font.getbbox(KIDS_MARK)
    return track, width, bbox


def draw_kids_mark(d: ImageDraw.ImageDraw, font: ImageFont.FreeTypeFont, x: int, y: int) -> None:
    """«SWAP Kids», буква-в-букву раскраска из `KIDS_MARK_COLORS`. `y` — верх строки (top bbox)."""
    track, _, bbox = kids_mark_metrics(font)
    cx = x
    for ch, color in zip(KIDS_MARK, KIDS_MARK_COLORS):
        d.text((round(cx), y - bbox[1]), ch, font=font, fill=color or INK)
        cx += font.getlength(ch) + track


# ── Официальные знаки сторов ────────────────────────────────────────────────────────────────
# `mark-apple.png`/`mark-google-play.png` — вырезки из официальных бейджей (см.
# `post_tinder_zaberem.py`, скачаны 2026-09-02), с прозрачными полями у google-варианта.
def store_badge(path: Path, target_h: int) -> Image.Image:
    """Знак стора, обрезанный по альфе и отмасштабированный под высоту строки текста.

    Не тонируем: `mark-apple.png` уже белый (проверено — `(255,255,255)` внутри alpha-bbox,
    годится на тёмную плашку как есть), `mark-google-play.png` — цветной треугольник."""
    im = Image.open(path).convert("RGBA")
    im = im.crop(im.split()[3].getbbox())
    return im.resize((round(im.width * target_h / im.height), target_h), Image.LANCZOS)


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
    ImageDraw.Draw(mask).rounded_rectangle(
        (0, 0, tw - 1, th - 1), radius=radius, fill=255
    )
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


# ── Колода карточек (наклонённая карточка + призрак + тень) ─────────────────────────────────
# Жила в direct_app.py, вынесена, когда колода понадобилась второму генератору (booklet.py).
# Тот же прецедент, что с вордмарком и chip/rounded_photo: две копии наклона и тени однажды
# разъедутся, а колода — узнаваемый объект бренда. После переноса SHA-256 картинок direct-app
# сверены — не изменились.
#
# Геометрия — доли от ширины карточки, снятые с эталона 470×600 в `vk_howto.swipe_card` (он, в
# свою очередь, с `SwipeCard.tsx`). Держим долями: карточка в кадрах разного размера, и
# скругление, пересчитанное «на глаз», сразу перестаёт быть той же карточкой.
CARD_RATIO = 600 / 470  # высота / ширина
CARD_RADIUS = 36 / 470
CARD_INSET = 14 / 470
PHOTO_RADIUS = 26 / 470
PHOTO_STRIP = 0.25  # доля ВЫСОТЫ карточки, которую фото не занимает (150/600)
TITLE_UP = 118 / 600  # отступ базовой линии заголовка от низа карточки
META_UP = 68 / 600
TEXT_X = 28 / 470
PILL_XY = 40 / 470
TITLE_PT = 34 / 470
META_PT = 27 / 470
# Пилюля баллов — ЕДИНСТВЕННОЕ намеренное отступление от эталона карточки (owner 2026-08-10:
# «сделай чип поменьше»): в приложении 30pt/34/20 при ширине 470 — верно для карточки на весь
# экран, но в кадре, где карточка — объект, та же доля делает баллы вторым заголовком.
PILL_PT = 23 / 470
PILL_PADX = 25 / 470
PILL_PADY = 14 / 470

TILT = -5.0  # наклон верхней карточки, градусы
GHOST_TILT = (
    7.0  # вторая карточка колоды — в другую сторону, иначе стопка читается как брак
)


def render_card(
    cw: int, photo_path: Path, title: str, meta: str, points: str
) -> Image.Image:
    """Карточка ленты как отдельный слой RGBA — её потом наклоняют, поэтому фон прозрачный."""
    ch = round(cw * CARD_RATIO)
    card = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
    d = ImageDraw.Draw(card)
    d.rounded_rectangle(
        (0, 0, cw - 1, ch - 1), radius=round(cw * CARD_RADIUS), fill=(*SURFACE, 255)
    )

    inset = round(cw * CARD_INSET)
    photo = rounded_photo(
        photo_path,
        (cw - 2 * inset, ch - round(ch * PHOTO_STRIP)),
        round(cw * PHOTO_RADIUS),
    )
    card.paste(photo, (inset, inset))

    # Пилюля баллов — primary-deep под белый текст, ровно как на карточке в приложении.
    chip(
        d,
        (round(cw * PILL_XY), round(cw * PILL_XY)),
        points,
        font(GOLOS_BOLD, round(cw * PILL_PT)),
        PRIMARY_DEEP,
        WHITE,
        padx=round(cw * PILL_PADX),
        pady=round(cw * PILL_PADY),
        anchor="lt",
    )

    tx = round(cw * TEXT_X)
    title_f = font(GOLOS_SEMI, round(cw * TITLE_PT))
    meta_f = font(GOLOS_REG, round(cw * META_PT))
    d.text((tx, ch - round(ch * TITLE_UP)), title, font=title_f, fill=INK)
    d.text((tx, ch - round(ch * META_UP)), meta, font=meta_f, fill=MUTED)

    # Подпись под фото НЕ переносится и не ужимается — она должна совпадать с карточкой в
    # приложении. Значит единственная защита от вылета за край это упасть здесь: длинное имя
    # района иначе молча уедет под скругление, и заметить это можно только глазами на готовой
    # картинке. Тот же урок, что с обрезанной буквой в вордмарке (README).
    limit = cw - 2 * tx
    for fnt, text, what in ((title_f, title, "название"), (meta_f, meta, "подпись")):
        b = fnt.getbbox(text)
        assert b[2] - b[0] <= limit, (
            f"{what} «{text}» шире карточки ({b[2] - b[0]} > {limit})"
        )
    return card


def render_ghost(cw: int) -> Image.Image:
    """Пустая карточка «следующей в колоде». Только силуэт с контуром: любое содержимое на ней
    спорит с верхней за взгляд, а нужна она ровно для одного — сказать, что вещь не последняя."""
    ch = round(cw * CARD_RATIO)
    ghost = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
    ImageDraw.Draw(ghost).rounded_rectangle(
        (0, 0, cw - 1, ch - 1),
        radius=round(cw * CARD_RADIUS),
        fill=(*SURFACE, 255),
        outline=(*LINE, 255),
        width=max(2, round(cw * 0.004)),
    )
    return ghost


def place(
    base: Image.Image, layer: Image.Image, angle: float, cx: int, cy: int
) -> tuple[int, int, int, int]:
    """Кладёт слой с наклоном и мягкой тенью, центром в (cx, cy). Возвращает bbox наклонённого.

    Тень рисуется по АЛЬФЕ повёрнутого слоя, а не прямоугольником: у наклонённой карточки углы
    уходят за габарит, и прямоугольная тень торчала бы из-под неё уголками.
    """
    rot = layer.rotate(angle, resample=Image.BICUBIC, expand=True)
    blur = max(6, round(layer.width * 0.045))
    m = blur * 3  # поле под размытие: без него тень обрезается по краю своего холста
    drop = round(layer.width * 0.028)

    shadow = Image.new("RGBA", (rot.width + 2 * m, rot.height + 2 * m), (0, 0, 0, 0))
    shadow.paste(Image.new("RGBA", rot.size, (58, 40, 48, 78)), (m, m), rot.split()[3])
    shadow = shadow.filter(ImageFilter.GaussianBlur(blur))

    x0, y0 = cx - rot.width // 2, cy - rot.height // 2
    base.alpha_composite(shadow, (x0 - m, y0 - m + drop))
    base.alpha_composite(rot, (x0, y0))
    return x0, y0, x0 + rot.width, y0 + rot.height


def deck(
    base: Image.Image,
    cw: int,
    cx: int,
    cy: int,
    photo_path: Path,
    title: str,
    meta: str,
    points: str,
    back: tuple[Path, str, str, str] | None = None,
    back_offset: float = 0.13,
) -> tuple[int, int, int, int]:
    """Колода: вторая карточка позади, основная поверх. Возвращает общий bbox (для вылетов).

    По умолчанию сзади призрак-силуэт (так в direct-app: содержимое второй карточки спорило бы
    с верхней за взгляд). `back=(фото, название, подпись, баллы)` кладёт назад НАСТОЯЩУЮ
    карточку — из неё видны угол фото и чип баллов, и колода читается как живая лента
    (owner 2026-08-11, буклет). `back_offset` — сдвиг задней влево в долях ширины: живой
    карточке нужен больший, чем призраку, иначе её чип баллов режется фронтовой пополам и
    выглядит браком, а не выглядывающей вещью.
    """
    gw = round(cw * 0.93)
    layer = render_ghost(gw) if back is None else render_card(gw, *back)
    g = place(
        base, layer, GHOST_TILT, cx - round(cw * back_offset), cy - round(cw * 0.06)
    )
    c = place(base, render_card(cw, photo_path, title, meta, points), TILT, cx, cy)
    return min(g[0], c[0]), min(g[1], c[1]), max(g[2], c[2]), max(g[3], c[3])


# ── Маркиза (лента слов, как MarqueeStrip на лендинге) ──────────────────────────────────────
# Жила в booklet.py, вынесена, когда понадобилась второму генератору (direct_tg.py).
# «Рядом с домом» снято 2026-09-07: с 2026-09-02 запрещены все формулировки близости («рядом»,
# «в твоём районе», не только «сосед»), а лента успела уехать в живой VK-креатив ads-zero-1080x607
# (marketing/ads/2026-09-07-plan/verify.md). Замена «Из рук в руки» - про способ передачи, не про
# территорию; тот же оборот уже стоит в текстах VK. Готовые PNG в выходных папках до перегенерации
# несут старую ленту.
# SWAP 2.0 (owner 2026-10-26, гейты content-marketer + ux 26.10): лента — разделы приложения.
# Прежние слова («Даром», «Своп», «Без денег») — линия Даром, удалённая 25.10, и «своп» теперь в
# запретах positioning §3. Готовые PNG в выходных папках до перегенерации несут старую ленту.
MARQUEE = (
    "Образ на сегодня",
    "Шкаф",
    "Магазины",
    "Нить",
    "Стиль",
    "Звёзды",
)


def marquee_band(
    base: Image.Image,
    y0: int,
    bh: int,
    bg: tuple[int, int, int],
    fg: tuple[int, int, int],
    *,
    fpx: int,
    gap: int,
    text_cy: int | None = None,
    active: str | None = None,
) -> None:
    """Лента слов: Unbounded Bold, капс, разделитель «/». Полоса на всю ширину холста и
    стартует за левым краем: маркиза — движущаяся лента, обрезанные по краям слова говорят
    «она продолжается». `fpx` — кегль, `gap` — зазор вокруг разделителя (старт = −2·gap).
    `text_cy` — центр текста по ВИДИМОЙ части полосы (у полосы с вылетом под нож
    геометрический центр ниже линии реза).

    `active` (impeccable 26.10, «маркиза как карта разделов»): это слово ставится первым от
    левого поля цветом `fg`, остальные — приглушённым; лента читается как «где мы» в приложении.
    Без `active` — прежняя ровная текстура."""
    W = base.width
    d = ImageDraw.Draw(base)
    d.rectangle((0, y0, W, y0 + bh), fill=bg)
    hair = tuple(round(i * 0.12 + b_ * 0.88) for i, b_ in zip(INK, bg))
    d.rectangle((0, y0, W, y0 + 2), fill=hair)
    d.rectangle((0, y0 + bh - 2, W, y0 + bh), fill=hair)

    f = font(UNBOUNDED_BOLD, fpx)
    sep_fill = tuple(round(a * 0.55 + b_ * 0.45) for a, b_ in zip(fg, bg))
    words = [w.upper() for w in MARQUEE]
    x, i = -2 * gap, 0
    if active is not None:
        i = words.index(active.upper())
        x = gap * 2  # активное слово целиком от левого поля, без обрезки
    cy = text_cy if text_cy is not None else y0 + bh // 2
    while x < W:
        w = words[i % len(words)]
        bb = f.getbbox(w)
        fill = fg if active is None or w == active.upper() else sep_fill
        d.text((x, cy - (bb[3] - bb[1]) // 2 - bb[1]), w, font=f, fill=fill)
        x += bb[2] - bb[0] + gap
        sb = f.getbbox("/")
        d.text((x, cy - (sb[3] - sb[1]) // 2 - sb[1]), "/", font=f, fill=sep_fill)
        x += sb[2] - sb[0] + gap
        i += 1


# ── Настоящая карточка ленты из скриншота ───────────────────────────────────────────────────
# Жила в event_poster.py, вынесена, когда понадобилась второму генератору (banner.py). Тот же
# прецедент, что с вордмарком, chip/rounded_photo, колодой и маркизой: две копии скана однажды
# разъедутся, а карточка приложения — узнаваемый объект продукта. После переноса SHA-256 готового
# плаката сверен — не изменился.
#
# ПОЧЕМУ НЕ `render_card`. Тот рисует НАШУ упрощённую карточку (фото, имя, цена). Когда креатив
# показывает САМО ПРИЛОЖЕНИЕ, нужна настоящая — с «Примерить», автором, размером и состоянием;
# дорисовать это в примитив значило бы завести вторую копию экрана ленты, которая начнёт
# расходиться со `SwipeCard.tsx` с первой же правки (owner 2026-08-17: «прям как в апке»).

# Мерки, снятые с эталонного кадра iPhone 16e @3x (1170×2532): карточка 1097×1791, радиус 72px
# (`radius.xl` = 24pt из mobile/src/theme.ts × 3), кнопки деки начинаются за 91px до её низа.
# Держим ДОЛЯМИ от ширины карточки: скриншоты приходят по-разному обрезанными и отмасштабированными
# (владелец шлёт то весь экран в 62%, то одну карточку), абсолютные числа подошли бы к одному кадру.
CARD_RATIO_SHOT = 1791 / 1097  # им же проверяем, что скан нашёл именно карточку
CARD_R_RATIO = 72 / 1097
# Низ вырезки ВЫШЕ настоящего низа карточки: круглые кнопки «мимо»/«беру» лежат ПОВЕРХ кромки,
# половиной на фоне страницы, и вырезка по настоящему краю тащит их верхние половинки — полукруги,
# которые читаются как брак печати.
CARD_CUT = 1693 / 1791


def find_card(im: Image.Image) -> tuple[int, int, int, int]:
    """Границы карточки в кадре — сканом по фону `#f4ebef`, а не отмеренные на глаз.

    По горизонтали хватает одной строки на 40% высоты: там гарантированно фото вещи. По вертикали
    сложнее — в кадр попадают то шапка «Лента», то таб-бар, поэтому берём не первый и последний
    не-фоновый пиксель, а САМЫЙ ДЛИННЫЙ непрерывный блок: карточка выше любого другого элемента.
    """
    px = im.load()
    bg = BG

    def near(p: tuple[int, ...]) -> bool:
        return all(abs(a - b) <= 12 for a, b in zip(p[:3], bg))

    row = int(im.height * 0.40)
    xs = [x for x in range(im.width) if not near(px[x, row])]
    assert xs, "в кадре не нашлось карточки: строка на 40% высоты вся фоновая"
    left, right = xs[0], xs[-1]

    col = (left + right) // 2
    ys = [y for y in range(im.height) if not near(px[col, y])]
    runs, start = [], ys[0]
    for a, b in zip(ys, ys[1:]):
        if b - a > 15:
            runs.append((start, a))
            start = b
    runs.append((start, ys[-1]))
    top, bottom = max(runs, key=lambda r: r[1] - r[0])
    return left, top, right, bottom


def _rounded_card(card: Image.Image, cw: int, r_ratio: float) -> Image.Image:
    """Ресайз + скругление по радиусу — общий хвост для всех источников карточки
    (вынесено при добавлении kids-варианта, чтобы не копировать resize/маску во второй раз)."""
    scale = cw / card.width
    card = card.resize((cw, round(card.height * scale)), Image.LANCZOS)
    out = Image.new("RGBA", card.size, (0, 0, 0, 0))
    mask = Image.new("L", card.size, 0)
    ImageDraw.Draw(mask).rounded_rectangle(
        (0, 0, card.width - 1, card.height - 1),
        radius=round(r_ratio * cw),
        fill=255,
    )
    out.paste(card, (0, 0), mask)
    return out


def card_from_shot(path: Path, cw: int) -> Image.Image:
    """Карточка ленты, вырезанная из скриншота и скруглённая по радиусу приложения."""
    shot = Image.open(path).convert("RGB")
    left, top, right, bottom = find_card(shot)
    w, h = right - left, bottom - top
    # Соотношение сторон — единственная проверка, что скан нашёл именно карточку. Без неё кривой
    # кадр молча уехал бы в макет обрезком.
    assert abs(h / w - CARD_RATIO_SHOT) < 0.06, (
        f"{path.name}: найден блок {w}x{h} (соотн {h / w:.3f}), а у карточки "
        f"{CARD_RATIO_SHOT:.3f} — скан зацепил не карточку"
    )
    card = shot.crop((left, top, right, top + round(h * CARD_CUT)))
    return _rounded_card(card, cw, CARD_R_RATIO)


# ── SWAP Kids (Android, 1080×2400) — фикс-бокс вместо скана ─────────────────────────────────
# `find_card` не работает на этих кадрах: скан ищет первый пиксель, отличный от фона
# `#f4ebef` (BG), а у kids-скриншотов фон белый с конфетти-паттерном (цветные треугольники) —
# при сканe строки на 40% высоты «не-фоновым» оказывается почти весь кадр (шапка и таб-бар тоже
# в конфетти), и «самый длинный вертикальный блок» через раз ловит не карточку, а разрыв на
# белом тексте поверх фото (замерено при добавлении kids-варианта 2026-09-08: колонка через центр
# карточки даёт разрыв на y≈1819 вместо настоящего низа ≈2095 — заголовок «Детское платье с
# цветами» белым по фото рвёт «самый длинный run»).
#
# Экран у всех 5 kids-кадров ОДИН И ТОТ ЖЕ (различается только фото/текст внутри карточки), поэтому
# вместо скана — фиксированный бокс, снятый питон-скриптом (поиск максимума градиента яркости по
# строкам/столбцам) на `kids-1.app.jpg` и сверенный побайтно на kids-2..5 — левый/верхний/правый
# край совпали день в день (33, 317, 1046 px), кнопки деки («мимо»/«беру») начинаются на
# y≈1999-2010 (сердце выше крестика). Низ режем на y=1990 — тот же принцип, что CARD_CUT для
# айфон-кадра (кнопки лежат ПОВЕРХ нижней кромки, резать нужно выше них, иначе вырезка тащит их
# верхние половины).
KIDS_SHOT_SIZE = (1080, 2400)
KIDS_CARD_BOX = (33, 317, 1046, 1990)  # left, top, right, bottom(уже с обрезкой под кнопки)
KIDS_CARD_RATIO_CUT = (KIDS_CARD_BOX[3] - KIDS_CARD_BOX[1]) / (
    KIDS_CARD_BOX[2] - KIDS_CARD_BOX[0]
)  # 1673/1013 ≈ 1.652 — соотношение ГОТОВОЙ (уже обрезанной) карточки, аналог CARD_RATIO_SHOT*CARD_CUT
# Радиус скругления замерить точно градиентом не вышло — угол попадает на узор платья на фото
# (шум глушит сигнал), оценки по разным углам разошлись 20-45px. Взят не «средний», а
# ПРОВЕРЕННЫЙ: наименьший радиус, при котором на всех 4 углах не остаётся клина фона конфетти
# (проверено визуально мозаикой по каждому углу после маски) — 70px раньше давал клин, 70px чистый.
KIDS_CARD_R_RATIO = 70 / (KIDS_CARD_BOX[2] - KIDS_CARD_BOX[0])


def card_from_shot_kids(path: Path, cw: int) -> Image.Image:
    """Карточка SWAP Kids — вырезка ФИКСИРОВАННЫМ боксом `KIDS_CARD_BOX`, не сканом.

    Ассерт на размер кадра — вместо ассерта на соотношение (тот у `card_from_shot` проверяет,
    что скан нашёл именно карточку; здесь скана нет, зато бокс мерян под конкретное разрешение
    экрана, и кадр другого размера тем же боксом резать нельзя)."""
    shot = Image.open(path).convert("RGB")
    assert shot.size == KIDS_SHOT_SIZE, (
        f"{path.name}: кадр {shot.size}, а KIDS_CARD_BOX снят под {KIDS_SHOT_SIZE} — "
        "бокс для другого разрешения не годится"
    )
    card = shot.crop(KIDS_CARD_BOX)
    return _rounded_card(card, cw, KIDS_CARD_R_RATIO)
