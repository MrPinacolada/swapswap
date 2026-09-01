"""Скрины-креативы для листингов App Store и Google Play (owner 2026-08-28, редизайн 2026-09-01).

    cd marketing && ../backend/.venv/bin/python store_screens.py

Чем это отличается от play_screens.py: там ЧИСТЫЕ кадры приложения (решение owner 2026-08-13),
здесь — креативы. Старый чистый набор не трогаем, он остаётся запасным.

ПОЗИЦИОНИРОВАНИЕ (owner 2026-09-01, правка №1): историю «приложение для обмена вещами» из
заголовков УБРАТЬ. Мы — «тиндер для гардероба» и виральный подбор вещей свайпами. Фраза про
тиндер owner-approved (риск ст. 5 ФЗ-38 принят, из креативов не вырезать). «Даром» осталось
в сабтайтле вторым планом — это правда модели и стор-модерация любит ясность, но истории
обмена в заголовках больше нет.

ДИЗАЙН (owner 2026-09-01, правка №2: «креативы так себе — включай дизайн»): вместо шаблонной
пары «заголовок + телефон по центру» — грамматика KultTorg-баннеров, которая и есть голос
бренда: мега-капс Unbounded ОДНИМ кеглем на слайд (кегль от самой широкой строки, флаш-лефт,
урок banner_universal v3), маркиза сверху, телефон с лёгким наклоном и ПЛОСКОЙ тенью (без
блюра), вылет телефона за нижний край — масштаб. Слайд 1 — drenched глубокой розой
(идентити-слайд); отдельный бренд-хвост «6-brand» удалён (owner: «не понимаю зачем») — его
смысл переехал в первый слайд.

Кадры (`photos/store-shots/`) проверены на «фото ↔ подпись» (owner 2026-08-28). Кадры образа
дня и примерки — ЖИВОЙ прогон fashn на общей фигуре-пресете models/m.jpg (owner 2026-09-01:
«прогони с живыми кредами»; пресет — сгенерированная фигура, не человек, согласий не требует).

Гейты по копирайту (2026-08-28): без «сосед*», без длинного тире, без выдуманных цифр, баллы
не деньги. Play-слайды несут ТОЛЬКО мега-заголовок (миниатюры мелкие), App Store — плюс
сабтайтл. В Play-наборе iOS-статусбар срезан (в Android-листинге ему делать нечего).

Форматы: App Store 6.9" = 1320×2868, Google Play = 1080×1920 (9:16). Feature graphic здесь
НЕ рендерится — решение owner 2026-08-13 в play_assets.py (шапка бренда без продающей строки).
"""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from brand import (
    ACCENT,
    ACCENT_DEEP,
    BG,
    GOLOS_MED,
    INK,
    MUTED,
    ON_DEEP,
    ON_DEEP_ACCENT,
    ON_DEEP_MUTED,
    PRIMARY_DEEP,
    UNBOUNDED,
    font,
    marquee_band,
)

HERE = Path(__file__).parent
SRC = HERE / "photos/store-shots"
OUT = {"appstore": HERE / "store/appstore", "play": HERE / "store/play"}

# Статусбар исходников, px: кадры симулятора 16e (1170×2532) ~140, кадры 16 Pro Max
# с Desktop (1320×2868) — 205 (замер play_screens.py).
STATUS_BAR = {2532: 140, 2868: 205}

# ---------------------------------------------------------------------------
# Слайды. head — строки мега-стека: [(текст, цвет), ...]; кегль ОДИН на стек.
# sub — только App Store. deep=True — drenched-слайд глубокой розой.
SLIDES: tuple[dict, ...] = (
    dict(
        name="1-hook",
        shot="feed.png",
        deep=True,
        head=[("ТИНДЕР", ON_DEEP), ("ДЛЯ ТВОЕГО", ON_DEEP), ("ГАРДЕРОБА", ON_DEEP_ACCENT)],
        sub=["Свайпай вещи, влюбляйся,", "забирай себе"],
        tilt=-3.5,
    ),
    dict(
        name="2-swipe",
        shot="feed-swipe.png",  # другая карточка, чем на слайде 1 (UX-гейт: дубли — трата слайдов)
        deep=False,
        head=[("НРАВИТСЯ?", INK), ("СВАЙП", ACCENT_DEEP), ("ВПРАВО", ACCENT_DEEP)],
        sub=["Жми сердечко, вещь твоя.", "Даром, рядом с домом"],
        tilt=3.5,
    ),
    dict(
        name="3-wardrobe",
        shot="wardrobe.png",
        deep=False,
        head=[("ВЕСЬ", INK), ("ГАРДЕРОБ", ACCENT_DEEP), ("В ТЕЛЕФОНЕ", INK)],
        sub=["Свои вещи на полках приложения.", "Видно, что носить"],
        tilt=-3.5,
    ),
    dict(
        name="4-daily-look",
        shot="daily-look.png",
        deep=False,
        head=[("ОБРАЗ ДНЯ", ACCENT_DEEP), ("ПОД ПОГОДУ", INK)],
        sub=["SWAP смотрит прогноз и собирает,", "что надеть. Сейчас +16°, в этом норм"],
        tilt=3.5,
    ),
    dict(
        name="5-tryon",
        shot="composer.png",
        deep=False,
        head=[("ПРИМЕРЬ,", INK), ("НЕ НАДЕВАЯ", ACCENT_DEEP)],
        sub=["Собери образ из вещей и посмотри,", "как сидит, на фото"],
        tilt=-3.5,
    ),
)


def _stack_font(d: ImageDraw.ImageDraw, lines: list[str], max_w: int) -> ImageFont.FreeTypeFont:
    """Один кегль на весь стек: подбирается по самой широкой строке (урок banner v3 — рваный
    правый край честнее, чем разные кегли построчно)."""
    size = 400
    f = font(UNBOUNDED, size)
    widest = max(lines, key=lambda t: d.textlength(t, font=font(UNBOUNDED, 100)))
    while d.textlength(widest, font=f) > max_w and size > 40:
        size -= 4
        f = font(UNBOUNDED, size)
    return f


def _phone(shot_path: Path, screen_w: int, *, crop_status: bool, tilt: float) -> Image.Image:
    """Телефон: ink-бейзел + скрин со скруглёнными углами, повёрнутый на tilt°."""
    shot = Image.open(shot_path).convert("RGB")
    if crop_status:
        shot = shot.crop((0, STATUS_BAR[shot.height], shot.width, shot.height))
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


def _flat_shadow(base: Image.Image, phone: Image.Image, x: int, y: int, off: int, color) -> None:
    sil = Image.new("RGBA", phone.size, (0, 0, 0, 0))
    sil.paste(Image.new("RGBA", phone.size, (*color, 255)), (0, 0), phone.split()[3])
    base.alpha_composite(sil, (x + off, y + off))


def render_set(store: str) -> None:
    if store == "appstore":
        W, H = 1320, 2868
        sub_px = 56
        crop_status = False
        with_sub = True
    else:
        W, H = 1080, 1920
        sub_px = 0
        crop_status = True
        with_sub = False

    out = OUT[store]
    out.mkdir(parents=True, exist_ok=True)
    for old in out.glob("*.png"):
        old.unlink()  # набор пересобирается целиком, имена слайдов менялись

    pad = round(W * 0.065)
    band_h = round(H * 0.028)

    for slide in SLIDES:
        tag = f"{store}/{slide['name']}"
        deep = slide["deep"]
        bg = PRIMARY_DEEP if deep else BG
        im = Image.new("RGBA", (W, H), (*bg, 255))
        d = ImageDraw.Draw(im)

        # Маркиза сверху — сигнатура набора (та же, что на баннерах и лендинге).
        marquee_band(im, 0, band_h, ACCENT, INK, fpx=round(band_h * 0.42), gap=round(band_h * 0.6))

        # Мега-стек одним кеглем, флаш-лефт.
        lines = [t for t, _ in slide["head"]]
        f = _stack_font(d, lines, W - 2 * pad)
        # компенсация левого края и высоты — по референс-глифу «Н» (Й/б ломают bbox построчно)
        ref = f.getbbox("Н")
        # 1.28 капса: при 1.16 бреве «Й» задевала строку выше (проверено зумом 2026-09-01)
        line_h = round((ref[3] - ref[1]) * 1.28)
        y = band_h + round(H * 0.035) - ref[1]
        for text, fill in slide["head"]:
            d.text((pad - ref[0], y), text, font=f, fill=fill)
            y += line_h
        y += ref[1]  # вернуть базу после компенсации

        if with_sub:
            sf = font(GOLOS_MED, sub_px)
            sub_fill = ON_DEEP_MUTED if deep else MUTED
            y += round(H * 0.018)
            for line in slide["sub"]:
                assert d.textlength(line, font=sf) <= W - 2 * pad, f"{tag}: сабтайтл шире колонки"
                d.text((pad, y), line, font=sf, fill=sub_fill)
                y += round(sub_px * 1.38)

        # Телефон: центр, лёгкий наклон, вылет за нижний край (масштаб), плоская тень.
        top = y + round(H * 0.03)
        shot0 = Image.open(SRC / slide["shot"])
        sh0 = shot0.height - (STATUS_BAR[shot0.height] if crop_status else 0)
        ratio = (sh0 / shot0.width) + 0.07  # + два бейзела в долях ширины
        want_h = (H - top) * (1.10 if store == "play" else 1.06)  # вылет под нож
        screen_w = min(round(want_h / ratio), W - 2 * pad)
        phone = _phone(SRC / slide["shot"], screen_w, crop_status=crop_status, tilt=slide["tilt"])
        px_ = (W - phone.width) // 2
        assert top + phone.height >= H, f"{tag}: телефон не достаёт до низа — вылет задуман"
        shadow = ACCENT if not deep else tuple(round(c * 0.55) for c in PRIMARY_DEEP)
        _flat_shadow(im, phone, px_, top, round(W * 0.016), shadow)
        im.alpha_composite(phone, (px_, top))

        im.convert("RGB").save(out / f"{slide['name']}.png")

    print(f"✓ {store}: {len(SLIDES)} слайдов → {out.relative_to(HERE)}")


if __name__ == "__main__":
    render_set("appstore")
    render_set("play")
