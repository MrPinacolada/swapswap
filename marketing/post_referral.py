"""Пост-анонс реферальной программы «Позови подругу» для ТГ (owner 2026-09-16).

    cd marketing && ../backend/.venv/bin/python post_referral.py

Владелец принёс макет (~/Downloads/photo_2026-09-16 09.22.17.jpeg) и попросил «причесать»:
композиция его, а отступы, шрифты и цвета — наши. Тексты — дословно из макета владельца.

Карточка «Позови своих» НЕ выкусана из jpeg (мыло) и НЕ нарисована по памяти — она ЗЕРКАЛИТ
прод-компонент `mobile/src/components/profile/ReferralCard.tsx` (D-132): тексты, surface,
radius.lg=20, кнопка-графит #232323 с radius.btn=13 — те же значения, что в `theme.ts`,
масштаб ×1.9 (17px тайтла → 32px постера). Разъедется компонент — править зеркало здесь.

ЧИСЛО «+7 БАЛЛОВ» = REFERRAL_REWARD_POINTS на проде (owner подтвердил 2026-09-16; на его
макете стояло 5 — исправлено). Дефолт в config.py остаётся 0, прод живёт env-переменной.
Дневной кап (5/сутки) на постере не упоминается — осознанно, это анти-абьюз, а не условие
оффера. Меняется награда — менять и PILL, и строку в PLATE_BODY.
"""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw

from brand import (
    ACCENT,
    ACCENT_DEEP,
    BG,
    GOLOS_BOLD,
    GOLOS_MED,
    GOLOS_REG,
    GOLOS_SEMI,
    INK,
    MUTED,
    ON_DEEP,
    ON_DEEP_ACCENT,
    ON_DEEP_MUTED,
    PRIMARY_DEEP,
    SURFACE,
    UNBOUNDED,
    WHITE,
    draw_wordmark,
    fit_mark,
    font,
    mark_metrics,
    tracked,
    tracked_width,
)

HERE = Path(__file__).parent
OUT = HERE / "vk/post-referral-1080x1350.png"

W, H = 1080, 1350
PAD = 70
EYEBROW = "SWAP · Баллы"
EYEBROW_TRACK = 0.09  # em — как в event_poster
STACK = ("ПОЗОВИ", "ПОДРУГУ")
PILL = "+7 БАЛЛОВ"  # = REFERRAL_REWARD_POINTS на проде (owner подтвердил 2026-09-16)
SUB = "за каждую, кто установит приложение по твоей ссылке"
CAPTION = "Кнопка «Скинуть подруге» лежит в профиле"

# Карточка — тексты ДОСЛОВНО из ReferralCard.tsx.
CARD_TITLE = "Позови своих"
CARD_BODY = (
    "В любом шкафу лежит то, что давно не носится. "
    "Подруге поможешь расхламиться, себе добавишь баллов."
)
CARD_BTN = "Скинуть подруге"

PLATE_TITLE = "Откуда взять баллы, если твои вещи ещё не забрали?"
PLATE_BODY = (
    "Теперь есть второй способ. Скинь ссылку подруге,",
    "она ставит приложение, тебе приходят 7 баллов.",
    "Хватит на то, что давно лежит в избранном.",
)

CARD_TILT = -3.0
S = 1.9  # масштаб зеркала карточки: компонентные px → постерные


def _flat_shadow(base: Image.Image, layer: Image.Image, x: int, y: int, off: int) -> None:
    sil = Image.new("RGBA", layer.size, (0, 0, 0, 0))
    sil.paste(Image.new("RGBA", layer.size, (*ACCENT, 255)), (0, 0), layer.split()[3])
    base.alpha_composite(sil, (x + off, y + off))


def _wrap(d: ImageDraw.ImageDraw, text: str, f, max_w: int) -> list[str]:
    words, lines, cur = text.split(), [], ""
    for w_ in words:
        cand = f"{cur} {w_}".strip()
        if d.textlength(cand, font=f) <= max_w:
            cur = cand
        else:
            lines.append(cur)
            cur = w_
    if cur:
        lines.append(cur)
    return lines


def _referral_card(cw: int) -> Image.Image:
    """Зеркало ReferralCard.tsx: surface, radius.lg, тайтл/боди/кнопка — токены theme.ts ×S."""
    pad = round(16 * S)  # space.md
    r_card = round(20 * S)  # radius.lg
    tf = font(GOLOS_BOLD, round(17 * S))
    bf = font(GOLOS_REG, round(14 * S))
    line_h = round(20 * S)
    btn_h = round(48 * S)
    r_btn = round(13 * S)
    btn_f = font(GOLOS_SEMI, round(15 * S))

    d0 = ImageDraw.Draw(Image.new("RGBA", (8, 8)))
    body_lines = _wrap(d0, CARD_BODY, bf, cw - 2 * pad)
    tb = tf.getbbox(CARD_TITLE)
    ch = pad + (tb[3] - tb[1]) + round(10 * S) + len(body_lines) * line_h + round(14 * S) + btn_h + pad

    card = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
    d = ImageDraw.Draw(card)
    d.rounded_rectangle((0, 0, cw - 1, ch - 1), radius=r_card, fill=(*SURFACE, 255))
    y = pad
    d.text((pad, y - tb[1]), CARD_TITLE, font=tf, fill=INK)
    y += (tb[3] - tb[1]) + round(10 * S)
    for line in body_lines:
        d.text((pad, y), line, font=bf, fill=MUTED)
        y += line_h
    y += round(14 * S)
    d.rounded_rectangle((pad, y, cw - pad, y + btn_h), radius=r_btn, fill=(0x23, 0x23, 0x23, 255))
    bb = btn_f.getbbox(CARD_BTN)
    d.text(
        ((cw - (bb[2] - bb[0])) // 2 - bb[0], y + (btn_h - (bb[3] - bb[1])) // 2 - bb[1]),
        CARD_BTN, font=btn_f, fill=WHITE,
    )

    # Полароид-рамка, как на макете владельца; тень будет плоской розой (наша грамматика).
    fr = round(18 * S / 1.9)
    framed = Image.new("RGBA", (cw + 2 * fr, ch + 2 * fr), (0, 0, 0, 0))
    ImageDraw.Draw(framed).rounded_rectangle(
        (0, 0, framed.width - 1, framed.height - 1), radius=r_card + fr, fill=(*WHITE, 255)
    )
    framed.alpha_composite(card, (fr, fr))
    return framed.rotate(CARD_TILT, expand=True, resample=Image.BICUBIC)


def render() -> Path:
    im = Image.new("RGBA", (W, H), (*BG, 255))
    d = ImageDraw.Draw(im)

    # Надзаголовок — грамматика event_poster: капс с разрядкой, глубокая роза.
    eb = EYEBROW.upper()
    eb_f = font(GOLOS_BOLD, 30)
    eb_track = eb_f.size * EYEBROW_TRACK
    assert tracked_width(eb_f, eb, eb_track) <= W - 2 * PAD
    eb_b = eb_f.getbbox(eb)
    y = 56
    tracked(d, (PAD, y - eb_b[1]), eb, eb_f, ACCENT_DEEP, eb_track)
    y += (eb_b[3] - eb_b[1]) + 32

    # Мега-стек: ПОЗОВИ/ПОДРУГУ ink + пилюля «+5 БАЛЛОВ» персиком на глубокой розе.
    size = 200
    while size > 40:
        f = font(UNBOUNDED, size)
        if max(d.textlength(t, font=f) for t in STACK) <= round((W - 2 * PAD) * 0.62):
            break
        size -= 3
    ref = f.getbbox("Н")
    line_h = round((ref[3] - ref[1]) * 1.22)
    for text in STACK:
        d.text((PAD - ref[0], y), text, font=f, fill=INK)
        y += line_h
    # Низ глифов последней строки: y указывает на «виртуальную третью строку», а реальный низ
    # букв — ref[3] от верха ПРЕДЫДУЩЕЙ. Пилюля от него, иначе наезжает на «ПОДРУГУ».
    y = y - line_h + ref[3] + 20

    pill_f = font(UNBOUNDED, round(size * 0.78))
    pb = pill_f.getbbox(PILL)
    ppx, ppy = 34, 22
    pw_ = (pb[2] - pb[0]) + 2 * ppx
    ph_ = (pb[3] - pb[1]) + 2 * ppy
    assert pw_ <= W - 2 * PAD, "пилюля шире холста"
    d.rounded_rectangle((PAD, y, PAD + pw_, y + ph_), radius=26, fill=PRIMARY_DEEP)
    d.text((PAD + ppx - pb[0], y + ppy - pb[1]), PILL, font=pill_f, fill=ON_DEEP_ACCENT)
    y += ph_ + 26

    sub_f = font(GOLOS_MED, 34)  # 38 не влезал: строка 1048px против 940 поля
    assert d.textlength(SUB, font=sub_f) <= W - 2 * PAD, "сабтайтл шире холста"
    sb = sub_f.getbbox(SUB)
    d.text((PAD, y - sb[1]), SUB, font=sub_f, fill=INK)
    y += (sb[3] - sb[1]) + 34

    # Карточка-зеркало с наклоном и плоской тенью.
    card = _referral_card(630)
    cx = (W - card.width) // 2
    _flat_shadow(im, card, cx, y, 16)
    im.alpha_composite(card, (cx, y))
    y += card.height + 18

    cap_f = font(GOLOS_SEMI, 30)
    cb = cap_f.getbbox(CAPTION)
    d.text((PAD, y - cb[1]), CAPTION, font=cap_f, fill=INK)
    y += (cb[3] - cb[1]) + 28

    # Плита-объяснение.
    pt_f = font(GOLOS_SEMI, 31)  # 33 не влезал: 888px против 852 внутренней ширины
    pb_f = font(GOLOS_REG, 30)
    ppx2, ppy2 = 44, 32
    plate_w = W - 2 * PAD
    assert d.textlength(PLATE_TITLE, font=pt_f) <= plate_w - 2 * ppx2, "заголовок плиты шире"
    for line in PLATE_BODY:
        assert d.textlength(line, font=pb_f) <= plate_w - 2 * ppx2, f"строка плиты шире: {line}"
    ptb = pt_f.getbbox(PLATE_TITLE)
    plate_h = ppy2 + (ptb[3] - ptb[1]) + 18 + len(PLATE_BODY) * 40 + ppy2 - 6
    d.rounded_rectangle((PAD, y, W - PAD, y + plate_h), radius=32, fill=PRIMARY_DEEP)
    iy = y + ppy2
    d.text((PAD + ppx2, iy - ptb[1]), PLATE_TITLE, font=pt_f, fill=ON_DEEP)
    iy += (ptb[3] - ptb[1]) + 18
    for line in PLATE_BODY:
        d.text((PAD + ppx2, iy), line, font=pb_f, fill=ON_DEEP_MUTED)
        iy += 40
    y += plate_h

    # Низ: вордмарк слева, домен справа, по одной горизонтали.
    mark = fit_mark(260, 92, 72)
    _, _, mark_w, mark_h_, _ = mark_metrics(mark)
    bot_zone_top = y
    m_y = bot_zone_top + (H - bot_zone_top - mark_h_) // 2
    assert m_y > y + 8, "вордмарк налез на плиту"
    draw_wordmark(d, mark, PAD, m_y)
    url_f = font(GOLOS_SEMI, 34)
    ub = url_f.getbbox("swapswap.ru")
    d.text(
        (W - PAD - (ub[2] - ub[0]), m_y + (mark_h_ - (ub[3] - ub[1])) // 2 - ub[1]),
        "swapswap.ru", font=url_f, fill=ACCENT_DEEP,
    )

    OUT.parent.mkdir(exist_ok=True)
    im.convert("RGB").save(OUT)
    return OUT


if __name__ == "__main__":
    p = render()
    print(f"✓ {p.relative_to(HERE)}")
