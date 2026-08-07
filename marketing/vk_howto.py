"""Две картинки к посту «Как это работает» в обсуждениях сообщества ВК.

Кадр 3 — «Разбираем шкаф»: плакат с пустым полем под число. Тут нечего показывать из
интерфейса, работа кадра ровно одна — сделать просьбу очевидной и дешёвой: поле с курсором
читается как «твоя очередь», а не как реклама. Намеренно типографский, без фото и UI: четыре
одинаковых по приёму картинки читались бы шаблоном.

Кадр 0 — шкала состояния для темы «Вопросы и сомнения»: отвечает разом на два самых громких
сомнения («негигиенично» и «а вдруг вещь хуже, чем на фото»). Подписи скопированы из
`mobile/src/lib/itemText.ts` (conditionOptions) — на картинке и в форме отдачи обязан стоять
один текст, иначе человек видит на входе одно, а в приложении другое.

Кадр 1 — механика свайпа: карточка ленты, как в приложении, и два чипа «← мимо» / «→ беру»
(формулировки взяты у StepsSection лендинга, не выдуманы).
Кадр 2 — экран баланса: тот же леджер, что в PointsSection лендинга и в онбординге приложения
(+20 бонус, +15 отдала пальто, −7 взяла кофту = 28). Числа обязаны совпадать со всеми тремя
поверхностями, иначе четвёртая версия одной и той же картинки начнёт врать.

Обе 1080×1080: в сетке ВК из двух фото половинки встают одной высоты, разный аспект даёт
рваный край.

Запуск:  cd marketing && ../backend/.venv/bin/python vk_howto.py
"""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

import brand
from brand import (
    ACCENT_TINT,
    GIVE_DEEP,
    GIVE_TINT,
    PRIMARY_DEEP,
    SURFACE_SUNK,
    WHITE,
)

HERE = Path(__file__).parent
OUT = HERE / "vk"
# Товарный кадр лежит РЯДОМ, а не тянется по сети: генератор обязан отрабатывать без интернета
# (то же правило, что у вендоренных шрифтов). Источник — Unsplash, тот же снимок, что стоит
# свитером в колоде лендинга (frontend-landing/src/data/items.ts).
PHOTOS = HERE / "photos"

GOLOS_SEMI = brand.FONTS / "golos-text/600SemiBold/GolosText_600SemiBold.ttf"
GOLOS_REG = brand.FONTS / "golos-text/400Regular/GolosText_400Regular.ttf"

S = 1080  # квадрат: в сетке ВК из двух фото обе половины одинаковой высоты
PAD = 72


def f(path: Path, size: int) -> ImageFont.FreeTypeFont:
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
    out = Image.new("RGB", box, brand.SURFACE)
    out.paste(im, (0, 0), mask)
    return out


def chip(
    d: ImageDraw.ImageDraw,
    xy: tuple[int, int],
    text: str,
    font: ImageFont.FreeTypeFont,
    bg: tuple[int, int, int],
    fg: tuple[int, int, int],
    *,
    padx: int = 34,
    pady: int = 20,
    anchor: str = "center",
) -> tuple[int, int]:
    """Пилюля. anchor="center" — xy это центр, "lt" — левый верхний угол."""
    b = font.getbbox(text)
    tw, th = b[2] - b[0], b[3] - b[1]
    w, h = tw + padx * 2, th + pady * 2
    x, y = (xy[0], xy[1]) if anchor == "lt" else (xy[0] - w // 2, xy[1] - h // 2)
    d.rounded_rectangle((x, y, x + w, y + h), radius=h // 2, fill=bg)
    d.text((x + padx - b[0], y + pady - b[1]), text, font=font, fill=fg)
    return w, h


def mark(d: ImageDraw.ImageDraw, x: int, y: int, size: int) -> None:
    """Вордмарк локапом, метрики только из brand — перерисовывать по глазам запрещено."""
    brand.draw_wordmark(d, f(brand.UNBOUNDED, size), x, y)


# ─────────────────────────── Кадр 1: механика свайпа ───────────────────────────


def swipe_card() -> Image.Image:
    img = Image.new("RGB", (S, S), brand.BG)
    d = ImageDraw.Draw(img)

    head = f(brand.GOLOS_BOLD, 60)
    d.text((PAD, PAD), "Свайп влево - мимо,", font=head, fill=brand.INK)
    d.text((PAD, PAD + 74), "вправо - беру", font=head, fill=brand.INK)

    # Карточка ленты: пропорции и скругления с SwipeCard приложения.
    cw, ch = 470, 600
    cx, cy = (S - cw) // 2, 250
    d.rounded_rectangle((cx, cy, cx + cw, cy + ch), radius=36, fill=brand.SURFACE)

    photo = rounded_photo(PHOTOS / "sweater.jpg", (cw - 28, ch - 150), 26)
    img.paste(photo, (cx + 14, cy + 14))

    # Пилюля с баллами — та же, что лежит на карточке в ленте (primaryDeep + белый текст).
    chip(
        d, (cx + 40, cy + 40), "7 баллов", f(brand.GOLOS_BOLD, 30), PRIMARY_DEEP, WHITE, anchor="lt"
    )

    title = f(GOLOS_SEMI, 34)
    meta = f(GOLOS_REG, 27)
    d.text((cx + 28, cy + ch - 118), "Вязаный свитер", font=title, fill=brand.INK)
    d.text((cx + 28, cy + ch - 68), "Ново-Савиновский · 1,2 км", font=meta, fill=brand.MUTED)

    # Чипы под карточкой: словарь из StepsSection лендинга.
    cf = f(GOLOS_SEMI, 36)
    row_y = cy + ch + 84
    chip(d, (S // 2 - 150, row_y), "← мимо", cf, SURFACE_SUNK, brand.MUTED)
    chip(d, (S // 2 + 150, row_y), "→ беру", cf, ACCENT_TINT, brand.ACCENT_DEEP)

    mark(d, PAD, S - PAD - 60, 40)
    return img


# ─────────────────── Кадр 0: шкала состояния (тема «Вопросы») ───────────────────

# Дословно conditionOptions из mobile/src/lib/itemText.ts. Не переписывать «покрасивее»:
# честность формулировок тут и есть весь смысл кадра.
CONDITIONS = [
    ("Новое", "Не надевали, с бирками или без"),
    ("Почти новое", "Надевали пару раз, без следов носки"),
    ("Хорошее", "Носили аккуратно, дефектов нет"),
    ("С историей", "Есть лёгкие следы: катышки, потёртости, выцветание"),
]


def condition_scale() -> Image.Image:
    img = Image.new("RGB", (S, S), brand.BG)
    d = ImageDraw.Draw(img)

    head = f(brand.GOLOS_BOLD, 58)
    d.text((PAD, PAD), "Состояние вещи видно", font=head, fill=brand.INK)
    d.text((PAD, PAD + 72), "до встречи", font=head, fill=brand.INK)

    sub = f(GOLOS_REG, 30)
    d.text((PAD, PAD + 162), "Ставит хозяйка, приложение сверяет по фото", font=sub, fill=brand.MUTED)

    tf = f(GOLOS_SEMI, 38)
    hf = f(GOLOS_REG, 27)

    # Высоты МЕРЯЕМ по шрифту и центруем блок в плашке. Прикидка «title на +26, hint на +72»
    # давала сверху 26px, снизу 10 — подпись липла к нижнему краю (owner 2026-08-07). Та же
    # ошибка, что когда-то обрезала букву в вордмарке, только по вертикали.
    tb = tf.getbbox("Нг")  # опорные глифы: верхний выносной + нижний, чтобы поймать всю строку
    hb = hf.getbbox("Ндр")
    title_h, hint_h = tb[3] - tb[1], hb[3] - hb[1]
    gap = 12
    block_h = title_h + gap + hint_h
    box_h = 114

    y = 348
    row_h = 134
    for i, (title, hint) in enumerate(CONDITIONS):
        d.rounded_rectangle(
            (PAD, y, S - PAD, y + box_h), radius=28, fill=brand.SURFACE, outline=brand.LINE, width=2
        )
        top = y + (box_h - block_h) // 2
        d.text((PAD + 90, top - tb[1]), title, font=tf, fill=brand.INK)
        d.text((PAD + 90, top + title_h + gap - hb[1]), hint, font=hf, fill=brand.MUTED)
        # Точка-градация: от глубокой розы к утопленной — шкала читается до чтения подписей.
        # Центр по ВСЕЙ плашке, а не по заголовку: иначе она висит выше оптической середины.
        dot = 22
        shade = [PRIMARY_DEEP, brand.ACCENT_DEEP, (210, 113, 142), SURFACE_SUNK][i]
        dy = y + (box_h - dot) // 2
        d.ellipse((PAD + 36, dy, PAD + 36 + dot, dy + dot), fill=shade)
        y += row_h

    foot = f(GOLOS_SEMI, 30)
    d.text((PAD, y + 40), "Бельё и носки не принимаем совсем -", font=foot, fill=brand.INK)
    d.text((PAD, y + 80), "даже новые с бирками", font=foot, fill=brand.INK)

    mark(d, S - PAD - 150, y + 44, 40)
    return img


# ────────────────── Кадр 3: плакат «Разбираем шкаф» ──────────────────

# Обе вещи — из ответа «а если мне нечего отдать» на лендинге (FaqSection). Узнаваемые всеми,
# поэтому с них и начинается счёт.
ARCHETYPES = (
    "юбка, которую не знаешь с чем носить",
    "платье с одной свадьбы",
)


def wardrobe_poster() -> Image.Image:
    img = Image.new("RGB", (S, S), brand.BG)
    d = ImageDraw.Draw(img)

    head = f(brand.GOLOS_BOLD, 62)
    d.text((PAD, PAD), "Сколько вещей", font=head, fill=brand.INK)
    d.text((PAD, PAD + 76), "ты не носишь?", font=head, fill=brand.INK)

    # Пустое поле с курсором: единственный элемент кадра, который просит действия.
    box_y, box_h = 430, 172
    d.rounded_rectangle(
        (PAD, box_y, S - PAD, box_y + box_h), radius=40, fill=brand.SURFACE, outline=brand.LINE, width=3
    )
    caret_h = 76
    cx = PAD + 60
    cy = box_y + (box_h - caret_h) // 2
    d.rounded_rectangle((cx, cy, cx + 6, cy + caret_h), radius=3, fill=brand.ACCENT_DEEP)

    ph = f(GOLOS_REG, 44)
    pb = ph.getbbox("твоё число")
    d.text((cx + 34, box_y + (box_h - (pb[3] - pb[1])) // 2 - pb[1]), "твоё число", font=ph, fill=brand.MUTED)

    sub = f(GOLOS_SEMI, 34)
    d.text((PAD, box_y + box_h + 56), "Точно считать не надо, назови на глаз", font=sub, fill=brand.INK)

    af = f(GOLOS_REG, 31)
    ay = box_y + box_h + 148
    for line in ARCHETYPES:
        ab = af.getbbox(line)
        d.ellipse((PAD + 4, ay + 14, PAD + 18, ay + 28), fill=brand.LINE)
        d.text((PAD + 40, ay - ab[1] + 6), line, font=af, fill=brand.MUTED)
        ay += 56

    mark(d, S - PAD - 150, S - PAD - 96, 40)
    return img


# ─────────────────────────── Кадр 2: экран баланса ───────────────────────────

LEDGER = [
    ("Бонус за старт", "+20", GIVE_TINT, GIVE_DEEP),
    ("Отдала пальто", "+15", GIVE_TINT, GIVE_DEEP),
    ("Взяла кофту", "−7", ACCENT_TINT, brand.ACCENT_DEEP),
]


def points_card() -> Image.Image:
    img = Image.new("RGB", (S, S), brand.BG)
    d = ImageDraw.Draw(img)

    head = f(brand.GOLOS_BOLD, 60)
    d.text((PAD, PAD), "Отдала - получила,", font=head, fill=brand.INK)
    d.text((PAD, PAD + 74), "взяла - списались", font=head, fill=brand.INK)

    cx, cy = PAD, 250
    cw = S - PAD * 2
    ch = 330 + 92 * len(LEDGER) + 96  # шапка+число, строки, подпись
    d.rounded_rectangle((cx, cy, cx + cw, cy + ch), radius=44, fill=brand.SURFACE)
    d.rounded_rectangle((cx, cy, cx + cw, cy + ch), radius=44, outline=brand.LINE, width=2)

    inner = 44
    mark(d, cx + inner, cy + inner, 30)
    chip(
        d,
        (cx + cw - inner - 110, cy + inner + 28),
        "твой баланс",
        f(GOLOS_SEMI, 24),
        SURFACE_SUNK,
        brand.MUTED,
        padx=22,
        pady=14,
    )

    num = f(brand.UNBOUNDED, 150)
    nb = num.getbbox("28")
    d.text((cx + inner, cy + 140 - nb[1]), "28", font=num, fill=PRIMARY_DEEP)
    unit = f(GOLOS_SEMI, 28)
    ux = cx + inner + (nb[2] - nb[0]) + 24
    d.text((ux, cy + 210), "баллов", font=unit, fill=brand.MUTED)
    d.text((ux, cy + 248), "активности", font=unit, fill=brand.MUTED)

    lf = f(GOLOS_SEMI, 32)
    af = f(brand.GOLOS_BOLD, 30)
    ry = cy + 330
    for label, amount, bg, fg in LEDGER:
        d.line((cx + inner, ry, cx + cw - inner, ry), fill=brand.LINE, width=2)
        d.text((cx + inner, ry + 26), label, font=lf, fill=brand.INK)
        chip(d, (cx + cw - inner - 62, ry + 42), amount, af, bg, fg, padx=26, pady=16)
        ry += 92

    foot = f(GOLOS_REG, 27)
    d.text(
        (cx + inner, ry + 22),
        "20 дарим на старте, первую вещь берёшь сразу",
        font=foot,
        fill=brand.MUTED,
    )
    return img


def main() -> None:
    OUT.mkdir(exist_ok=True)
    frames = (
        ("howto-swipe", swipe_card),
        ("howto-points", points_card),
        ("faq-conditions", condition_scale),
        ("wardrobe-count", wardrobe_poster),
    )
    for name, build in frames:
        im = build()
        p = OUT / f"{name}.png"
        im.save(p, optimize=True)
        print(p, im.size)


if __name__ == "__main__":
    main()
