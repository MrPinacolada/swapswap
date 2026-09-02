"""Креативы кампании VK Реклама «Обнови гардероб за ноль рублей» (owner 2026-09-01).

    cd marketing && ../backend/.venv/bin/python vk_ads_zero.py

Тексты объявления («Обнови гардероб за ноль рублей», «Пять юбок, и все не те…») живут в
кабинете VK — картинка их не дублирует и НЕ говорит про деньги вовсе.

ИСТОРИЯ КОНЦЕПТА (два брака за 2026-09-01, не возвращаться):
  v1 «бумага + колода + бирочка сбоку» — робкая модальная картинка, слоп-тест провален;
  v2 «drenched + бирка во весь холст "0 ₽/Даром"» — owner: «стало ещё хуже», и главное —
  owner убрал ценник и «даром» из парадигмы креатива ЦЕЛИКОМ. Не «0 ₽», не бирка, не «даром».

v3 — грамматика сторовых слайдов, принятых owner'ом в этот же день (store_screens.py):
drenched глубокой розой + мега-капс Unbounded ОДНИМ кеглем «ТИНДЕР / ДЛЯ ТВОЕГО / ГАРДЕРОБА»
(фраза owner-approved, memory marketing-tinder-phrase) + телефон в ink-рамке с НАСТОЯЩИМ
экраном ленты, навылет за край + тонкая маркиза. Заголовок объявления говорит «за ноль
рублей», картинка — про механику. Это осознанное переиспользование уже принятого дизайна,
а не новая идея: бренд в рекламе и в сторе выглядит одинаково.

Экран в телефоне — photos/feed-shots/dress-summer.webp: ПОЛНЫЙ скриншот прод-ленты с реальной
карточкой «Платье летнее» (вещь на вешалке). Без людей (платная реклама: ст. 152.1 ГК, model
release — README «В ПЛАТНОЙ рекламе только кадры БЕЗ людей») и без чужих товарных знаков
(красные Nike из дев-ленты отпали по этой причине). Статусбар скриншота срезается — в рамке
время «11:48» выглядело бы случайным.

Форматы кабинета (owner 2026-09-01, вторым заходом «нужно больше форматов» — VK просит все
соотношения, его авто-кроп кромсает стек): 1:1 1080×1080, 4:5 1080×1350, 9:16 607×1080,
16:9 1080×607. Вертикальные — один макет (стек сверху, телефон навылет вниз, чем выше формат,
тем больше карточки видно), 16:9 — двухколонник. Смысловое — в центральной безопасной зоне.
"""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from brand import (
    ACCENT,
    GOLOS_SEMI,
    INK,
    ON_DEEP,
    ON_DEEP_ACCENT,
    PRIMARY_DEEP,
    UNBOUNDED,
    font,
    marquee_band,
)

HERE = Path(__file__).parent
SHOT = HERE / "photos/feed-shots/dress-summer.webp"
OUT = HERE / "vk"

STACK = (("ТИНДЕР", ON_DEEP), ("ДЛЯ ТВОЕГО", ON_DEEP), ("ГАРДЕРОБА", ON_DEEP_ACCENT))
# Статусбар прод-скриншота 725×1568: часы «11:48» + индикаторы, до шапки «Лента».
SHOT_STATUS_BAR = 88
PHONE_TILT = -4.0


def _stack_font(d: ImageDraw.ImageDraw, max_w: int) -> ImageFont.FreeTypeFont:
    """Один кегль на стек — по самой широкой строке (урок banner v3 / store_screens)."""
    size = 300
    f = font(UNBOUNDED, size)
    widest = max((t for t, _ in STACK), key=lambda t: d.textlength(t, font=font(UNBOUNDED, 100)))
    while d.textlength(widest, font=f) > max_w and size > 30:
        size -= 3
        f = font(UNBOUNDED, size)
    return f


def _phone(screen_w: int) -> Image.Image:
    """Телефон как в store_screens: ink-бейзел, скруглённый экран, статусбар срезан."""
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


def render(w: int, h: int) -> Path:
    im = Image.new("RGBA", (w, h), (*PRIMARY_DEEP, 255))
    d = ImageDraw.Draw(im)

    band_h = round(h * (0.07 if w > h else 0.05 if w == h else 0.042))
    marquee_band(im, 0, band_h, ACCENT, INK, fpx=round(band_h * 0.42), gap=round(band_h * 0.6))

    if w > h:
        # 16:9 — стек левой колонкой, телефон правой, навылет вниз.
        pad = round(w * 0.055)
        f = _stack_font(d, round(w * 0.52))
        ref = f.getbbox("Н")
        line_h = round((ref[3] - ref[1]) * 1.26)
        y = band_h + (h - band_h - 3 * line_h) // 2 - ref[1] + round(h * 0.02)
        for text, fill in STACK:
            d.text((pad - ref[0], y), text, font=f, fill=fill)
            y += line_h
        phone = _phone(round(h * 0.62))
        px_, top = round(w * 0.76) - phone.width // 2, round(h * 0.16)
    else:
        # Вертикальные (1:1, 4:5, 9:16) — стек сверху во всю ширину, телефон по центру навылет.
        # Доля ширины экрана растёт с высотой формата: в 9:16 карточка видна почти целиком.
        screen_frac = {(1080, 1080): 0.50, (1080, 1350): 0.56, (607, 1080): 0.66}[(w, h)]
        pad = round(w * 0.07)
        f = _stack_font(d, w - 2 * pad)
        ref = f.getbbox("Н")
        line_h = round((ref[3] - ref[1]) * 1.26)
        y = band_h + round(h * 0.045) - ref[1]
        for text, fill in STACK:
            d.text((pad - ref[0], y), text, font=f, fill=fill)
            y += line_h
        phone = _phone(round(w * screen_frac))
        px_, top = (w - phone.width) // 2, y + ref[1] + round(h * 0.035)

    assert top + phone.height >= h + round(h * 0.04), f"{w}x{h}: телефон должен уходить под нож"
    _flat_shadow(im, phone, px_, top, round(min(w, h) * 0.016))
    im.alpha_composite(phone, (px_, top))

    OUT.mkdir(exist_ok=True)
    path = OUT / f"ads-zero-{w}x{h}.png"
    im.convert("RGB").save(path)
    return path


if __name__ == "__main__":
    for w, h in ((1080, 1080), (1080, 1350), (607, 1080), (1080, 607)):
        p = render(w, h)
        print(f"✓ {p.relative_to(HERE)}")
