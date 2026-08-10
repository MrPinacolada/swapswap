"""Изображения для объявлений Яндекс.Директа на ПРИЛОЖЕНИЕ (кампания в Telegram-каналах Казани).

    cd marketing && ../backend/.venv/bin/python direct_app.py

Два объявления × пять пропорций → в `direct-app/`.

────────────────────────────────────────────────────────────────────────────────────────────
ПОЧЕМУ НЕ ТИПОГРАФИКА, КАК В `direct_creatives.py`

Тот набор (посадочная /zaberem) сознательно сделан плоским: кампания шла ТОЛЬКО на Поиске, где
изображение показывается редко и мелко, и вкладываться в кадр было незачем. Здесь инвентарь
другой — Telegram-каналы, то есть РСЯ: картинка и есть объявление, человек ничего не искал, и
остановить его должен кадр, а не строка. В README это записано заранее: «когда дойдёт до РСЯ —
вернуться к фото, там оно решает».

КРЕАТИВ — ЭТО КАРТОЧКА ЛЕНТЫ, А НЕ ПЛАКАТ. Принцип №4 из DESIGN.md: «свайп-карточка с реальной
вещью, районом и баллами объясняет продукт за 1 секунду лучше абзаца текста». Человек видит не
рекламу приложения, а вещь, которую можно забрать — и заодно понимает механику. Анатомия
карточки взята из `brand.py` (общая с `vk_howto.py`), а не нарисована заново.

ЖИВОСТЬ ДАЮТ ТРИ ВЕЩИ, и ни одна из них не декоративная: настоящая фактура ткани вместо заливки;
наклон с мягкой тенью — объект в пространстве, а не надпись на бумаге; уходящий край второй
карточки — намёк, что за этой вещью есть следующая.

────────────────────────────────────────────────────────────────────────────────────────────
ПРАВА НА КАДРЫ (проверено 2026-08-10)

Оба снимка — Unsplash License (свободно, в том числе коммерчески) и БЕЗ ЛЮДЕЙ В КАДРЕ. Второе
важнее первого: лицензия даёт права на снимок, но НЕ даёт model release, поэтому узнаваемая
натура в платном объявлении — это ст. 152.1 ГК, отдельное согласие человека. Кадр без людей
этого вопроса не создаёт вовсе.

Так отвалились два очевидных кандидата: платье из колоды лендинга (`items.ts`, photo-1496747611176
— руки, ноги, волосы) и уже лежавший локально `photos/sweater.jpg` (свитер держат руками). На
лендинге это принятый владельцем риск, в платной рекламе — нет.

Детей в кадре нет и быть не может: детское объявление показывает ВЕЩЬ на вешалке.

ФАЙЛЫ ЛЕЖАТ РЯДОМ, а не тянутся по сети — генератор обязан отрабатывать офлайн (то же правило,
что у шрифтов и у `vk_howto.py`).

────────────────────────────────────────────────────────────────────────────────────────────
ЧИСЛА НА КАРТОЧКЕ СЧИТАНЫ ФОРМУЛОЙ D-02, А НЕ ПОСТАВЛЕНЫ НА ГЛАЗ

`price_points = round(base × condition_factor)` (`backend/app/services/pricing.py`):
  • Платья — база 9, «почти новое» LIKE_NEW = 27/20 → round(9 × 1.35) = 12 баллов.
  • Детская одежда — база 6, то же состояние      → round(6 × 1.35) = 8 баллов.
Районы Казани и расстояния — из колоды лендинга (`items.ts`), не выдуманы.

⚠️ В самой колоде лендинга при этом расхождение: «Летнее платье · почти новое · 14 баллов», а
14 — это цена состояния NEW (round(9 × 1.6)). Здесь взята пара, которая сходится.

ПРОПОРЦИИ ДИРЕКТА (сверять в справке перед правкой — их меняют):
  • 1:1, 4:3, 3:4 — сторона от 450 до 5000 px;  • 16:9 — от 1080×607.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

import brand
from brand import (
    ACCENT_DEEP,
    BG,
    GOLOS_BOLD,
    GOLOS_MED,
    GOLOS_REG,
    GOLOS_SEMI,
    INK,
    LINE,
    MUTED,
    PRIMARY_DEEP,
    SURFACE,
    WHITE,
    draw_wordmark,
    fit,
    fit_lines,
    fit_mark,
    mark_metrics,
)

HERE = Path(__file__).parent
PHOTOS = HERE / "photos"
OUT = HERE / "direct-app"

# Доля кадра, внутри которой держим всё смысловое: Директ подрезает картинку под пропорции
# конкретного блока, и прижатое к краю теряется первым.
SAFE = 0.88

# ── Геометрия карточки ──────────────────────────────────────────────────────────────────────
# Доли от ширины карточки, снятые с эталона 470×600 в `vk_howto.swipe_card` (он, в свою очередь,
# с `SwipeCard.tsx`). Держим долями, а не числами: карточка здесь крупнее в три раза, и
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
# «сделай чип поменьше»). В приложении она 30pt с полями 34/20 при ширине 470, и это верно для
# экрана, где карточка на весь экран. Здесь карточка — объект в кадре, и та же доля превращает
# баллы во второй заголовок, спорящий с настоящим. Уменьшено примерно на четверть.
PILL_PT = 23 / 470
PILL_PADX = 25 / 470
PILL_PADY = 14 / 470

TILT = -5.0  # наклон верхней карточки, градусы
GHOST_TILT = 7.0  # вторая карточка колоды — в другую сторону, иначе стопка читается как брак


@dataclass(frozen=True)
class Ad:
    slug: str
    photo: str
    title: str
    meta: str
    points: str
    head: tuple[str, ...]
    sub: str


# Переносы заголовка заданы РУКАМИ: строки должны рваться по смыслу, а не по остатку ширины.
#
# ЗАГОЛОВОК ОБЯЗАН ДАВАТЬ ХОД, А НЕ НАБЛЮДЕНИЕ (owner 2026-08-10). Первая версия у взрослого
# сюжета была «Надела один раз» — владелец забраковал: «как будто ни о чём не говорит». И верно:
# вещь уже показала карточка, и повторять её словами незачем, строка должна сказать, ЧТО с этим
# делать. «Отдай лишнее, забери нужное» — сжатый core pitch из PRODUCT.md («Отдай, что не носишь.
# Забери, что понравится»).
#
# ДЛИНА СТРОК — ЧАСТЬ РЕШЕНИЯ, а не стилистика. Полный core pitch (по 20+ знаков в строке) в
# горизонтальных форматах ужимался до ~56pt при 133pt у короткого варианта: правая колонка там
# всего ~590px, и заголовок переставал быть заголовком. Держим строки в пределах 14 знаков.
ADS = (
    Ad(
        slug="dress",
        photo="dress.jpg",
        title="Платье",
        meta="Вахитовский · 600 м",
        points="12 баллов",
        head=("Отдай лишнее,", "забери нужное"),
        sub="Бесплатно · Казань",
    ),
    Ad(
        slug="kids",
        photo="kids-dress.jpg",
        title="Детское платье",
        meta="Рост 98 · Ново-Савиновский",
        points="8 баллов",
        head=("Вырастают", "из всего"),
        sub="Детское даром · Казань",
    ),
)


def render_card(cw: int, ad: Ad) -> Image.Image:
    """Карточка ленты как отдельный слой RGBA — её потом наклоняют, поэтому фон прозрачный."""
    ch = round(cw * CARD_RATIO)
    card = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
    d = ImageDraw.Draw(card)
    d.rounded_rectangle((0, 0, cw - 1, ch - 1), radius=round(cw * CARD_RADIUS), fill=(*SURFACE, 255))

    inset = round(cw * CARD_INSET)
    photo = brand.rounded_photo(
        PHOTOS / ad.photo,
        (cw - 2 * inset, ch - round(ch * PHOTO_STRIP)),
        round(cw * PHOTO_RADIUS),
    )
    card.paste(photo, (inset, inset))

    # Пилюля баллов — primary-deep под белый текст, ровно как на карточке в приложении.
    brand.chip(
        d,
        (round(cw * PILL_XY), round(cw * PILL_XY)),
        ad.points,
        brand.font(GOLOS_BOLD, round(cw * PILL_PT)),
        PRIMARY_DEEP,
        WHITE,
        padx=round(cw * PILL_PADX),
        pady=round(cw * PILL_PADY),
        anchor="lt",
    )

    tx = round(cw * TEXT_X)
    title = brand.font(GOLOS_SEMI, round(cw * TITLE_PT))
    meta = brand.font(GOLOS_REG, round(cw * META_PT))
    d.text((tx, ch - round(ch * TITLE_UP)), ad.title, font=title, fill=INK)
    d.text((tx, ch - round(ch * META_UP)), ad.meta, font=meta, fill=MUTED)

    # Подпись под фото НЕ переносится и не ужимается — она должна совпадать с карточкой в
    # приложении. Значит единственная защита от вылета за край это упасть здесь: длинное имя
    # района иначе молча уедет под скругление, и заметить это можно только глазами на готовом
    # объявлении. Тот же урок, что с обрезанной буквой в вордмарке (README).
    limit = cw - 2 * tx
    for fnt, text, what in ((title, ad.title, "название"), (meta, ad.meta, "подпись")):
        b = fnt.getbbox(text)
        assert b[2] - b[0] <= limit, f"{ad.slug}: {what} «{text}» шире карточки ({b[2] - b[0]} > {limit})"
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


def place(base: Image.Image, layer: Image.Image, angle: float, cx: int, cy: int) -> tuple[int, int, int, int]:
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


def deck(base: Image.Image, cw: int, ad: Ad, cx: int, cy: int) -> tuple[int, int, int, int]:
    """Колода: призрак позади, карточка поверх. Возвращает общий bbox — по нему считаем вылеты."""
    gw = round(cw * 0.93)
    g = place(base, render_ghost(gw), GHOST_TILT, cx - round(cw * 0.13), cy - round(cw * 0.06))
    c = place(base, render_card(cw, ad), TILT, cx, cy)
    return min(g[0], c[0]), min(g[1], c[1]), max(g[2], c[2]), max(g[3], c[3])


def _text_block(
    d: ImageDraw.ImageDraw, ad: Ad, x: int, y: int, col: int, start: int
) -> tuple[int, int, int]:
    """Заголовок + подпись от точки (x, y). Возвращает (низ блока, ширина, кегль заголовка)."""
    head = fit_lines(GOLOS_BOLD, ad.head, col, start)
    step = round(head.size * 1.14)
    for i, line in enumerate(ad.head):
        b = head.getbbox(line)
        # Последняя строка — розой: тот же приём, что в direct_creatives, он держит связь с
        # вордмарком, у которого нижняя строка тоже accent-deep.
        d.text((x - b[0], y + i * step - b[1]), line, font=head, fill=ACCENT_DEEP if i == len(ad.head) - 1 else INK)
    bottom = y + step * (len(ad.head) - 1) + head.size

    sub = fit(GOLOS_MED, ad.sub, col, max(12, round(head.size * 0.38)))
    gap = round(head.size * 0.52)
    sb = sub.getbbox(ad.sub)
    d.text((x - sb[0], bottom + gap - sb[1]), ad.sub, font=sub, fill=MUTED)

    width = max(head.getbbox(t)[2] - head.getbbox(t)[0] for t in ad.head)
    return bottom + gap + sub.size, max(width, sb[2] - sb[0]), head.size


def render_tall(
    w: int, h: int, ad: Ad, name: str, *, card: float, cy: float, head: float
) -> None:
    """Вертикаль и квадрат: марка сверху слева, колода справа, заголовок внизу слева.

    Диагональ, а не колонка: в ленте Telegram кадр видят боковым зрением полсекунды, и по
    диагонали взгляд проходит и через вещь, и через текст. Колонка «марка → карточка → текст»
    выглядит аккуратнее, но читается как баннер, который пролистывают.
    """
    base = Image.new("RGBA", (w, h), (*BG, 255))
    pad = round(min(w, h) * (1 - SAFE) / 2)

    mark = fit_mark(round(w * 0.24), round(h * 0.1), round(h * 0.062))
    _, _, mark_w, mark_h, _ = mark_metrics(mark)

    cw = round(w * card)
    box = deck(base, cw, ad, round(w * 0.64), round(h * cy))

    d = ImageDraw.Draw(base)
    draw_wordmark(d, mark, pad, pad)

    col = w - 2 * pad
    y = box[3] + round(h * 0.045)
    # Кегль ограничиваем не только шириной (это делает fit_lines), но и ОСТАТКОМ ВЫСОТЫ под
    # колодой. Иначе в квадрате, где карточка и текст делят одну высоту, заголовок уезжает за
    # нижний край — и лечится это подгонкой констант под каждый формат, то есть никогда.
    # 3.05 — высота блока в кеглях заголовка при двух строках: 1.14 (шаг) + 1 + 0.52 + 0.38.
    lines = len(ad.head)
    room = int((h - pad - y) / (1.14 * (lines - 1) + 1 + 0.52 + 0.38))
    bottom, text_w, head_pt = _text_block(d, ad, pad, y, col, min(round(h * head), room))

    assert box[0] > -pad, f"{name}: колода вылезла влево ({box[0]})"
    assert box[2] < w + pad, f"{name}: колода вылезла вправо"
    # Пересечение с вордмарком считаем по ОБЕИМ осям. Проверка «карточка ниже марки» была бы
    # ложной тревогой: марка слева, колода справа, по вертикали они соседствуют штатно.
    assert not (box[0] < pad + mark_w and box[1] < pad + mark_h), f"{name}: колода накрыла вордмарк"
    assert pad + text_w <= w - pad, f"{name}: заголовок шире безопасной зоны"
    assert bottom <= h - pad, f"{name}: текст вылез вниз ({bottom} > {h - pad})"
    _save(base, name, w, h, head_pt)


def render_wide(w: int, h: int, ad: Ad, name: str) -> None:
    """Горизонталь: колода слева, справа марка над заголовком.

    Карточка вертикальная, поэтому в широком кадре она сама задаёт высоту, а правая колонка
    иначе осталась бы пустой — той же логикой построен широкий вариант в direct_creatives.
    """
    base = Image.new("RGBA", (w, h), (*BG, 255))
    pad = round(h * (1 - SAFE) / 2)

    cw = round(h * 0.70 / CARD_RATIO)
    box = deck(base, cw, ad, round(w * 0.27), h // 2)

    d = ImageDraw.Draw(base)
    x0 = box[2] + round(w * 0.045)
    col = w - pad - x0

    mark = fit_mark(round(col * 0.34), round(h * 0.16), round(h * 0.085))
    _, _, mark_w, mark_h, _ = mark_metrics(mark)

    head = fit_lines(GOLOS_BOLD, ad.head, col, round(h * 0.155))
    block_h = mark_h + round(h * 0.06) + round(head.size * 1.14) + head.size + round(head.size * 0.52) + round(head.size * 0.38)
    y = (h - block_h) // 2

    draw_wordmark(d, mark, x0, y)
    bottom, text_w, head_pt = _text_block(d, ad, x0, y + mark_h + round(h * 0.06), col, round(h * 0.155))

    assert box[0] > -pad, f"{name}: колода вылезла влево"
    assert x0 + text_w <= w - pad, f"{name}: заголовок вылез вправо"
    assert x0 + mark_w <= w - pad, f"{name}: вордмарк вылез вправо"
    assert bottom <= h - pad, f"{name}: текст вылез вниз"
    assert y >= pad, f"{name}: блок вылез вверх"
    _save(base, name, w, h, head_pt)


def _save(img: Image.Image, name: str, w: int, h: int, head_pt: int) -> None:
    OUT.mkdir(exist_ok=True)
    out = OUT / name
    img.convert("RGB").save(out, "PNG", optimize=True)
    print(f"{name}: {w}×{h} · {out.stat().st_size // 1024} КБ · заголовок {head_pt}pt")


for _ad in ADS:
    # Квадрат — самый тесный формат: колода и заголовок делят одну высоту, поэтому карточка
    # там мельче, а кегль ниже. Вертикаль 3:4 даёт запас, и обе величины растут.
    render_tall(1080, 1080, _ad, f"{_ad.slug}-1x1.png", card=0.44, cy=0.36, head=0.082)
    render_tall(1080, 1440, _ad, f"{_ad.slug}-3x4.png", card=0.50, cy=0.36, head=0.095)
    render_wide(1440, 1080, _ad, f"{_ad.slug}-4x3.png")
    render_wide(1920, 1080, _ad, f"{_ad.slug}-16x9.png")
    render_wide(2400, 1350, _ad, f"{_ad.slug}-16x9-big.png")
