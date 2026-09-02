"""Креатив органического поста «тиндер для гардероба + заберём сами» (owner 2026-09-02).

    cd marketing && ../backend/.venv/bin/python post_tinder_zaberem.py

Пост идёт в ТГ + ВК + инсту (текст владельца: «Бесплатный обмен женской одеждой в Казани…»
+ блок «/zaberem»). Формат 4:5 1080×1350 — живёт во всех трёх лентах без кропа.

Требования owner: смесь функции «заберём» и «тиндера для гардероба»; ориентир — принятые
креативы ads-zero (drenched глубокой розой, мега-капс Unbounded, телефон с настоящей лентой
навылет, маркиза, плоские тени); обязательное упоминание App Store и Google Play с названием
приложения из сторов — «SWAP - Меняйся просто» (строка owner, дефис как в сторе, не менять).

Бейджи сторов — ОФИЦИАЛЬНЫЕ ассеты из брендбуков (правило «настоящие примитивы», от руки не
рисуем): photos/store-badges/, скачаны 2026-09-02 (Apple marketing toolbox ru-RU + Google
play badge generator ru). У google-бейджа встроенные прозрачные поля — перед вёрсткой
обрезаются по альфе, иначе пара не выравнивается.

Экран в телефоне — photos/feed-shots/dress-summer.webp: прод-карточка «Платье летнее», вещь
на вешалке (без людей и чужих товарных знаков — пост уходит и в платные размещения тоже).
"""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw

from brand import (
    ACCENT,
    ACCENT_DEEP,
    BG,
    GIVE_DEEP,
    GOLOS_SEMI,
    INK,
    MUTED,
    GOLOS_REG,
    MUTED,
    ON_DEEP,
    ON_DEEP_MUTED,
    ON_DEEP_ACCENT,
    PRIMARY_DEEP,
    UNBOUNDED,
    draw_wordmark,
    fit_mark,
    font,
    mark_metrics,
)


HERE = Path(__file__).parent
SHOT = HERE / "photos/feed-shots/dress-summer.webp"
# Знаки сторов вырезаны из ОФИЦИАЛЬНЫХ бейджей (чёрный фон плашек снят в прозрачность):
# owner 2026-09-02 — «не кнопками, а текстом + лого», чёрные плашки спорили с drenched-фоном.
MARKS = (
    (HERE / "photos/store-badges/mark-apple.png", "App Store"),
    (HERE / "photos/store-badges/mark-google-play.png", "Google Play"),
)
OUT = HERE / "vk/post-tinder-zaberem-1080x1350.png"
OUT_V2 = HERE / "vk/post-tinder-zaberem-v2-1080x1350.png"

W, H = 1080, 1350
PAD = 70
# Owner 2026-09-02: вместо «тиндер для гардероба» — пара действий. Цвета — семантика
# продукта: «отдавай» зелёным (give, DESIGN.md: зелёный ТОЛЬКО про отдаю), «забирай» розой.
# Запятые сняты (owner, как и на баннере: «запятые можно убрать»).
STACK = (
    ("ОТДАВАЙ", GIVE_DEEP),
    ("ЧТО НЕ НОСИШЬ", INK),
    ("ЗАБИРАЙ", ACCENT_DEEP),
    ("ЧТО ПОНРАВИТСЯ", INK),
)
# v2 (owner 2026-09-02 «новая версия»): плита со СТАРЫМ текстом в две строки, под ней
# вордмарк в середине левой колонки; телефон без лого снизу и потому крупнее.
SUB_V2 = ("Некогда разбирать шкаф?", "Приедем и заберём сами")

PLATE_TITLE = "Некогда разбирать шкаф?"
# Три шага «заберём» из текста поста («открываешь дверь, а мы забираем, фотографируем
# и выкладываем за тебя»). Нумерация — грамматика списков SWAP: голые цифры Unbounded
# (плита юниверсал-баннера, memo_upload).
PLATE_ITEMS = (
    ("Оставь заявку", "на swapswap.ru/zaberem"),
    ("Открой дверь", "приедем и заберём вещи"),
    ("Остальное сделаем сами", "сфотографируем и выложим"),
)
APP_NAME = "SWAP - Меняйся просто"
SHOT_STATUS_BAR = 88
PHONE_TILT = -4.0


def _phone(screen_w: int) -> Image.Image:
    shot = Image.open(SHOT).convert("RGB")
    shot = shot.crop((0, SHOT_STATUS_BAR, shot.width, shot.height))
    sh = round(shot.height * screen_w / shot.width)
    shot = shot.resize((screen_w, sh), Image.LANCZOS)
    bez = round(screen_w * 0.035)
    r = round(screen_w * 0.11)
    pw, ph = screen_w + 2 * bez, sh + 2 * bez
    phone = Image.new("RGBA", (pw, ph), (0, 0, 0, 0))
    ImageDraw.Draw(phone).rounded_rectangle((0, 0, pw - 1, ph - 1), radius=r + bez, fill=INK)
    mask = Image.new("L", (screen_w, sh), 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, screen_w - 1, sh - 1), radius=r, fill=255)
    phone.paste(shot, (bez, bez), mask)
    return phone.rotate(PHONE_TILT, expand=True, resample=Image.BICUBIC)


def _flat_shadow(base: Image.Image, layer: Image.Image, x: int, y: int, off: int) -> None:
    sil = Image.new("RGBA", layer.size, (0, 0, 0, 0))
    sil.paste(Image.new("RGBA", layer.size, (*ACCENT, 255)), (0, 0), layer.split()[3])
    base.alpha_composite(sil, (x + off, y + off))


def _badge(path: Path, target_h: int) -> Image.Image:
    """Официальный бейдж, обрезанный по альфе (у google-PNG встроенные поля)."""
    im = Image.open(path).convert("RGBA")
    im = im.crop(im.split()[3].getbbox())
    return im.resize((round(im.width * target_h / im.height), target_h), Image.LANCZOS)


def render(variant: int = 1) -> Path:
    im = Image.new("RGBA", (W, H), (*BG, 255))
    d = ImageDraw.Draw(im)
    band_h = 0  # маркиза убрана (owner 2026-09-02), стек начинается от верхнего поля

    # Мега-стек одним кеглем (по «ГАРДЕРОБА»).
    size = 300
    while size > 40:
        f = font(UNBOUNDED, size)
        if max(d.textlength(t, font=f) for t, _ in STACK) <= W - 2 * PAD:
            break
        size -= 3
    ref = f.getbbox("Н")
    line_h = round((ref[3] - ref[1]) * 1.26)
    y = round(H * 0.055) - ref[1]
    for text, fill in STACK:
        d.text((PAD - ref[0], y), text, font=f, fill=fill)
        y += line_h
    y += ref[1]

    # Ниже стека — две колонки: слева «заберём» + сторы, справа телефон ЦЕЛИКОМ
    # (owner 2026-09-02: «чтобы полностью экран свайпа было видно» — навылет больше нет).
    top_zone = y + round(H * 0.03)
    bot_margin = round(H * 0.045)

    # v1: под телефоном живёт вордмарк — правая колонка делится на двоих.
    # v2: лого в левой колонке, телефону достаётся вся высота.
    mark_zone = round(H * 0.115) if variant == 1 else 0
    avail_h = H - top_zone - bot_margin - mark_zone
    screen_w = 300
    while screen_w < 600:
        ph_probe = _phone(screen_w + 4)
        if ph_probe.height > avail_h or ph_probe.width > 430:
            break
        screen_w += 4
    phone = _phone(screen_w)
    px_ = W - PAD - phone.width + round(W * 0.012)
    py_ = top_zone + (avail_h - phone.height) // 2
    _flat_shadow(im, phone, px_, py_, round(W * 0.013))
    im.alpha_composite(phone, (px_, py_))
    if variant == 1:
        mark = fit_mark(round(phone.width * 0.72), round(mark_zone * 0.72), 96)
        _, _, mark_w, mark_h_, _ = mark_metrics(mark)
        # По одной горизонтали с блоком маркетов: центр вордмарка = центр блока сторов слева.
        stores_top = H - round(H * 0.045) - (48 + 12 + 2 * 52)
        st_cy = (stores_top + H - round(H * 0.045)) // 2
        draw_wordmark(d, mark, px_ + (phone.width - mark_w) // 2, st_cy - mark_h_ // 2)

    # Левая колонка: сабтайтл сверху, блок сторов прижат к низу.
    col_x = PAD
    col_w = px_ - PAD - 28
    if variant == 1:
        # Плита-оффер с нумерованным списком; грамматика плиты юниверсал-баннера.
        tf = font(GOLOS_SEMI, 36)
        it_num = font(UNBOUNDED, 30)
        it_title = font(GOLOS_SEMI, 30)
        it_sub = font(GOLOS_REG, 25)
        ppx, ppy = 30, 32
        num_col = 46
        row_h = 96
        ph_ = ppy + 46 + 18 + 3 * row_h + ppy - 24
        pw_ = col_w + 28
        ty = top_zone + round(H * 0.015)
        d.rounded_rectangle((col_x, ty, col_x + pw_, ty + ph_), radius=32, fill=PRIMARY_DEEP)
        iy = ty + ppy
        assert d.textlength(PLATE_TITLE, font=tf) <= pw_ - 2 * ppx, "заголовок плиты шире"
        d.text((col_x + ppx, iy), PLATE_TITLE, font=tf, fill=ON_DEEP)
        iy += 46 + 18
        for n, (t, sub_) in enumerate(PLATE_ITEMS, 1):
            d.text((col_x + ppx, iy), str(n), font=it_num, fill=ON_DEEP_ACCENT)
            tx = col_x + ppx + num_col
            assert d.textlength(t, font=it_title) <= pw_ - ppx - num_col - ppx, f"пункт шире: {t}"
            assert d.textlength(sub_, font=it_sub) <= pw_ - ppx - num_col - ppx, f"подпись шире: {sub_}"
            d.text((tx, iy), t, font=it_title, fill=ON_DEEP)
            d.text((tx, iy + 40), sub_, font=it_sub, fill=ON_DEEP_MUTED)
            iy += row_h
    else:
        # v2: плита со старым текстом в две строки, под ней вордмарк в середине колонки.
        sf2 = font(GOLOS_SEMI, 34)
        ppx, ppy = 28, 28
        line_h2 = round(34 * 1.44)
        tw = max(d.textlength(line, font=sf2) for line in SUB_V2)
        pw_ = round(tw) + 2 * ppx
        assert pw_ <= col_w + 28, f"плита v2 шире колонки: {pw_}"
        ph_ = 2 * ppy + 2 * line_h2 - 10
        ty = top_zone + round(H * 0.015)
        d.rounded_rectangle((col_x, ty, col_x + pw_, ty + ph_), radius=28, fill=PRIMARY_DEEP)
        sy2 = ty + ppy
        for line, fill in zip(SUB_V2, (ON_DEEP, ON_DEEP_ACCENT)):
            d.text((col_x + ppx, sy2), line, font=sf2, fill=fill)
            sy2 += line_h2
        # Вордмарк — в середине колонки между плитой и маркетами.
        stores_top_l = H - round(H * 0.045) - (48 + 12 + 2 * 52)
        mark = fit_mark(col_w - 130, round(H * 0.085), 104)
        _, _, mark_w, mark_h_, _ = mark_metrics(mark)
        draw_wordmark(d, mark, col_x, (ty + ph_ + stores_top_l - mark_h_) // 2)

    nf = font(GOLOS_SEMI, 34)
    lf = font(GOLOS_SEMI, 32)
    mark_h = 40
    row_h = 52
    # Маркеты прижаты к низу колонки (owner: «опустить вниз»), не текут за плитой.
    ty = H - round(H * 0.045) - (48 + 12 + 2 * row_h)
    d.text((col_x, ty), APP_NAME, font=nf, fill=INK)
    ty += 48 + 12
    for mark_path, label in MARKS:
        m = Image.open(mark_path).convert("RGBA")
        if "apple" in mark_path.name:
            tint = Image.new("RGBA", m.size, (*INK, 255))
            tint.putalpha(m.split()[3])
            m = tint
        m = m.resize((round(m.width * mark_h / m.height), mark_h), Image.LANCZOS)
        cy = ty + row_h // 2
        im.alpha_composite(m, (col_x, cy - m.height // 2))
        lb = lf.getbbox(label)
        lx = col_x + m.width + 14
        d.text((lx, cy - (lb[3] - lb[1]) // 2 - lb[1]), label, font=lf, fill=MUTED)
        ty += row_h
    assert ty <= H - round(H * 0.03), f"колонка не влезла: {ty}"

    out = OUT if variant == 1 else OUT_V2
    out.parent.mkdir(exist_ok=True)
    im.convert("RGB").save(out)
    return out


if __name__ == "__main__":
    for v in (1, 2):
        p = render(v)
        print(f"✓ {p.relative_to(HERE)}")
