"""Пост «Тиндер для твоего гардероба» с двумя телефонами — лента и гардероб (owner 2026-09-28).

    cd marketing && ../backend/.venv/bin/python post_tinder_two_phones.py

Референс — доработанная вне репо версия `post_tinder_zaberem.py` (стек сверху, плита «заберём»
слева, телефон с лентой справа, футер: вордмарк + «Ищи в App Store и Google Play:» + поисковая
строка «SWAP - Меняйся просто»). Правки владельца поверх неё:
  1. стек — только «ТИНДЕР / ДЛЯ ТВОЕГО / ГАРДЕРОБА» (фраза owner-approved, marketing-tinder-phrase);
  2. плита «заберём» удалена, телефон с лентой встал на её место (слева);
  3. справа — второй телефон, экран гардероба с образами (скрин owner 2026-09-28);
  4. футер пересобран полосой на всю ширину, чтобы всё влезало: вордмарк слева, справа
     «Ищи в …:» над поисковой строкой.

Экраны — настоящие скрины (правило «только настоящие примитивы»): лента — photos/feed-shots/
dress-summer.webp (вещь на вешалке, без людей), гардероб — photos/store-shots/
wardrobe-looks-2026-09-28.jpeg (вещи-пэкшоты, людей нет). Оба кадра подгоняются к ОДНОЙ
пропорции экрана срезом сверху (у ленты это ровно статусбар, у гардероба — пустое поле над
заголовком), поэтому телефоны одного размера. Знаки сторов — вырезки из официальных бейджей
(photos/store-badges/), лупа — глиф Ionicons.
"""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw

from brand import (
    ACCENT,
    ACCENT_DEEP,
    BG,
    GOLOS_SEMI,
    INK,
    LINE,
    MUTED,
    UNBOUNDED,
    WHITE,
    draw_wordmark,
    fit_mark,
    font,
    mark_metrics,
)

HERE = Path(__file__).parent
OUT = HERE / "vk/post-tinder-two-phones-1080x1350.png"
FEED_SHOT = HERE / "photos/feed-shots/dress-summer.webp"
WARDROBE_SHOT = HERE / "photos/store-shots/wardrobe-looks-2026-09-28.jpeg"
FEED_STATUS_BAR = 88  # прод-скрин 725×1568: часы «11:48» до шапки «Лента»
MARK_APPLE = HERE / "photos/store-badges/mark-apple.png"
MARK_PLAY = HERE / "photos/store-badges/mark-google-play.png"
IONICONS = (
    HERE.parent
    / "mobile/node_modules/@expo/vector-icons/build/vendor/react-native-vector-icons/Fonts/Ionicons.ttf"
)
ION_SEARCH = ""  # glyphmaps/Ionicons.json: "search"

W, H = 1080, 1350
PAD = 70
STACK = (("ТИНДЕР", INK), ("ДЛЯ ТВОЕГО", INK), ("ГАРДЕРОБА", ACCENT_DEEP))
APP_NAME = "SWAP - Меняйся просто"  # строка стора дословно, дефис с пробелами
TILT_LEFT, TILT_RIGHT = -4.0, 4.0  # «домиком»: верхушки сходятся к центру


def _screen(path: Path, ratio: float, status_bar: int = 0) -> Image.Image:
    """Кадр экрана с пропорцией `ratio` (h/w): лишнее срезается СВЕРХУ — там статусбар или
    пустое поле, а таб-бар снизу обязан остаться целиком."""
    shot = Image.open(path).convert("RGB")
    shot = shot.crop((0, status_bar, shot.width, shot.height))
    need_h = round(shot.width * ratio)
    assert need_h <= shot.height, f"{path.name}: кадр ниже нужной пропорции"
    return shot.crop((0, shot.height - need_h, shot.width, shot.height))


def _phone(shot: Image.Image, screen_w: int, tilt: float) -> Image.Image:
    """Телефон грамматики сторовых слайдов: ink-бейзел, скруглённый экран."""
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
    return phone.rotate(tilt, expand=True, resample=Image.BICUBIC)


def _flat_shadow(base: Image.Image, layer: Image.Image, x: int, y: int, off: int) -> None:
    sil = Image.new("RGBA", layer.size, (0, 0, 0, 0))
    sil.paste(Image.new("RGBA", layer.size, (*ACCENT, 255)), (0, 0), layer.split()[3])
    base.alpha_composite(sil, (x + off, y + off))


def _mark(path: Path, h: int, tint: tuple[int, int, int] | None = None) -> Image.Image:
    m = Image.open(path).convert("RGBA")
    m = m.crop(m.split()[3].getbbox())
    if tint is not None:
        t = Image.new("RGBA", m.size, (*tint, 255))
        t.putalpha(m.split()[3])
        m = t
    return m.resize((round(m.width * h / m.height), h), Image.LANCZOS)


def _footer_right(max_w: int) -> Image.Image:
    """Правый блок футера: строка «Ищи в  App Store и  Google Play:» над поисковой строкой."""
    lf = font(GOLOS_SEMI, 30)
    cap = lf.getbbox("A")
    cap_h = cap[3] - cap[1]
    icon_h = round(cap_h * 1.15)
    apple = _mark(MARK_APPLE, icon_h, tint=INK)  # на бумаге белое яблоко не видно
    play = _mark(MARK_PLAY, icon_h)
    parts = ("Ищи в", apple, "App Store и", play, "Google Play:")
    gap = 10
    d0 = ImageDraw.Draw(Image.new("RGBA", (8, 8)))
    line_w = sum(
        (d0.textlength(p, font=lf) if isinstance(p, str) else p.width) for p in parts
    ) + gap * (len(parts) - 1)

    pf = font(GOLOS_SEMI, 32)
    gf = font(IONICONS, 34)
    pad_x, pill_h = 26, 76
    gb = gf.getbbox(ION_SEARCH)
    pill_w = max(
        round(line_w),
        pad_x + (gb[2] - gb[0]) + 16 + round(d0.textlength(APP_NAME, font=pf)) + pad_x,
    )
    assert pill_w <= max_w, f"правый блок футера шире места ({pill_w} > {max_w})"

    line_h = cap_h + 14
    bw, bh = pill_w, line_h + 18 + pill_h
    block = Image.new("RGBA", (bw, bh), (0, 0, 0, 0))
    d = ImageDraw.Draw(block)

    # Строка сторов: знаки центрируются по капс-полосе текста, не по полной строке.
    x = 0
    base_y = -cap[1] + 4
    cy = base_y + (cap[1] + cap[3]) // 2
    for p in parts:
        if isinstance(p, str):
            d.text((x, base_y), p, font=lf, fill=INK)
            x += round(d.textlength(p, font=lf)) + gap
        else:
            block.alpha_composite(p, (x, cy - p.height // 2))
            x += p.width + gap

    # Поисковая строка — белая пилюля с тонкой обводкой, лупа глифом Ionicons.
    py0 = line_h + 18
    d.rounded_rectangle((0, py0, pill_w - 1, py0 + pill_h - 1), radius=pill_h // 2,
                        fill=(*WHITE, 255), outline=(*LINE, 255), width=2)
    pcy = py0 + pill_h // 2
    d.text((pad_x - gb[0], pcy - (gb[3] - gb[1]) // 2 - gb[1]), ION_SEARCH, font=gf, fill=INK)
    tb = pf.getbbox(APP_NAME)
    tx = pad_x + (gb[2] - gb[0]) + 16
    d.text((tx - tb[0], pcy - (tb[3] - tb[1]) // 2 - tb[1]), APP_NAME, font=pf, fill=INK)
    return block


def render() -> Path:
    im = Image.new("RGBA", (W, H), (*BG, 255))
    d = ImageDraw.Draw(im)
    inner = W - 2 * PAD

    # Стек одним кеглем: по ширине самой длинной строки И по потолку высоты блока (~24 % кадра,
    # как у стека референса) — иначе трёхстрочный стек съел бы телефоны.
    size = 300
    while size > 40:
        f = font(UNBOUNDED, size)
        ref = f.getbbox("Н")
        line_h = round((ref[3] - ref[1]) * 1.26)
        block_h = 2 * line_h + (ref[3] - ref[1])
        if max(d.textlength(t, font=f) for t, _ in STACK) <= inner and block_h <= H * 0.24:
            break
        size -= 3
    y = round(H * 0.052) - ref[1]
    for text, fill in STACK:
        d.text((PAD - ref[0], y), text, font=f, fill=fill)
        y += line_h
    stack_bottom = y - line_h + ref[3]

    # Футер — полоса на всю ширину: вордмарк слева, «Ищи в…» + поиск справа.
    bot = H - round(H * 0.045)
    right = _footer_right(round(inner * 0.60))
    mark = fit_mark(round(inner * 0.34), right.height, 150)
    _, _, mark_w, mark_h, _ = mark_metrics(mark)
    foot_h = max(mark_h, right.height)
    foot_top = bot - foot_h
    draw_wordmark(d, mark, PAD, foot_top + (foot_h - mark_h) // 2)
    im.alpha_composite(right, (W - PAD - right.width, foot_top + (foot_h - right.height) // 2))

    # Два телефона одного размера между стеком и футером: слева лента, справа гардероб.
    zone_top = stack_bottom + round(H * 0.035)
    zone_bot = foot_top - round(H * 0.035)
    feed = Image.open(FEED_SHOT)
    ratio = (feed.height - FEED_STATUS_BAR) / feed.width
    shots = (
        _screen(FEED_SHOT, ratio, FEED_STATUS_BAR),
        _screen(WARDROBE_SHOT, ratio),
    )
    screen_w = 240
    while True:
        probe = _phone(shots[0], screen_w + 4, TILT_LEFT)
        if probe.height > zone_bot - zone_top or 2 * probe.width > inner + 40:
            break
        screen_w += 4
    phones = (_phone(shots[0], screen_w, TILT_LEFT), _phone(shots[1], screen_w, TILT_RIGHT))
    gap = round(inner * 0.04)
    total_w = phones[0].width + gap + phones[1].width
    x = PAD + (inner - total_w) // 2
    off = round(W * 0.013)
    for ph in phones:
        py = zone_top + (zone_bot - zone_top - ph.height) // 2
        _flat_shadow(im, ph, x, py, off)
        im.alpha_composite(ph, (x, py))
        x += ph.width + gap
    assert zone_bot - zone_top >= phones[0].height, "телефоны не влезли по высоте"

    OUT.parent.mkdir(exist_ok=True)
    im.convert("RGB").save(OUT)
    return OUT


if __name__ == "__main__":
    p = render()
    print(f"✓ {p.relative_to(HERE)}")
