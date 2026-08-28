"""Скрины-креативы для листингов App Store и Google Play (owner 2026-08-28).

    cd marketing && ../backend/.venv/bin/python store_screens.py

Чем это отличается от play_screens.py: там ЧИСТЫЕ кадры приложения (решение owner 2026-08-13),
здесь — креативы «подпись-бенефит + телефон в рамке», которые owner явно попросил 2026-08-28
(«это просто скрины — нужны нормальные картинки-скрины-креативы»). Старый чистый набор не
трогаем, он остаётся запасным.

Исходники — `photos/store-shots/`. Каждый кадр ПРОВЕРЕН на «фото ↔ подпись» (правило owner
2026-08-28: на карточках подпись и картинка про одно и то же). Для этого 2026-08-28 в dev-базе
чинились тайтлы сидовых вещей (пальто называлось «Шёлковая блузка» и т.п.) и кадры ленты/
гардероба/образа переснимались с починенных данных. Кадры try-on НЕ используем: там живое фото
человека, в стор без явного согласия нельзя.

Гейты (2026-08-28): content-marketer APPROVE, ux-researcher REVISE — учтено:
  · первый слайд — лента (механика читается за секунду), примерка НЕ первым слайдом
    (по замеру wardrobe-adoption-week-one это фича глубины, а не входная ценность);
  · Play-слайды несут ТОЛЬКО заголовок (миниатюры в выдаче мелкие), App Store — заголовок
    + короткий сабтайтл (крупные вертикальные слайды);
  · никаких выдуманных цифр/рейтингов и обещаний «за 72 часа»;
  · слайды баллов и чата-безопасности отложены: чистых кадров нет (в профиле дев-баланс
    1512, чата с данными нет). Как появятся кадры — добавить сюда же.
  · слоган на feature graphic НЕ добавляем: решение owner 2026-08-13 в play_assets.py
    (баннер = шапка бренда без продающей строки) старше рекомендации гейта.

Про iOS-статусбар: в наборе для Play он срезается (в листинге Android-приложения iOS-строке
делать нечего — та же логика, что в play_screens.py), в наборе App Store остаётся (время 09:41
выставлено через simctl status_bar). Рамка телефона рисуется нейтральной: скруглённый ink-бейзел
без выреза, чтобы одна и та же рамка честно работала для обоих сторов.

Форматы: App Store 6.9" = 1320×2868 (обязательный размер ASC), Google Play = 1080×1920
(ровно 9:16, проходит слот «телефон»). Feature graphic здесь НЕ рендерится — см. play_assets.py.
"""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw

from brand import (
    ACCENT,
    ACCENT_DEEP,
    BG,
    GIVE_DEEP,
    GOLOS_BOLD,
    GOLOS_MED,
    INK,
    MUTED,
    ON_DEEP,
    ON_DEEP_ACCENT,
    ON_DEEP_MUTED,
    PRIMARY_DEEP,
    fit_mark,
    draw_wordmark,
    font,
    mark_metrics,
    marquee_band,
)

HERE = Path(__file__).parent
SRC = HERE / "photos/store-shots"
OUT_AS = HERE / "store/appstore"
OUT_PLAY = HERE / "store/play"

# Статусбар исходников, px: у кадров симулятора 16e (1170×2532) ~140, у кадров
# 16 Pro Max с Desktop (1320×2868) — 205 (замер из play_screens.py).
STATUS_BAR = {2532: 140, 2868: 205}

# ---------------------------------------------------------------------------
# Слайды. Порядок = порядок показа в сторе (первые 2 видны в поиске).
# head — список строк; (слово, цвет) красит одно слово, str — ink. Зелёный —
# ТОЛЬКО у «отдаю»-семантики (DESIGN.md), роза — «беру»-сторона.
# sub — только для App Store (UX-гейт: на мелких Play-миниатюрах сабтайтл нечитаем).
SLIDES: tuple[dict, ...] = (
    dict(
        shot="feed.png",
        head=[[("Листай", INK), ("и", INK)], [("забирай", ACCENT_DEEP), ("даром", ACCENT_DEEP)]],
        sub=["Одежду отдают рядом с домом.", "Нравится? Жми сердечко"],
    ),
    dict(
        shot="upload.png",
        head=[[("Отдать", GIVE_DEEP), ("вещь?", GIVE_DEEP)], [("Пара", INK), ("минут", INK)]],
        sub=["Сфоткай и опубликуй. Категорию", "и состояние подскажет нейросеть"],
    ),
    dict(
        shot="wardrobe.png",
        head=[[("Весь", INK), ("гардероб", ACCENT_DEEP)], [("в", INK), ("телефоне", INK)]],
        sub=["Свои вещи на полках: видно, что", "носишь, а что пора отдать"],
    ),
    dict(
        shot="daily-look.png",
        head=[[("Образ дня", ACCENT_DEEP)], [("под", INK), ("погоду", INK)]],
        sub=["Каждое утро приложение собирает,", "что надеть. Сейчас +18°, в этом норм"],
    ),
    dict(
        shot="composer.png",
        head=[[("Собирай", INK), ("образы", INK)], [("и", INK), ("примеряй", ACCENT_DEEP)]],
        sub=["Составь образ из своих вещей", "и примерь его на фото"],
    ),
    dict(shot=None),  # финальный бренд-слайд, рисуется отдельно
)

# Закрывающий слайд: drenched-роза (грамматика блока «Баллы» лендинга). Фраза owner-approved
# (marketing-tinder-phrase), из печатки не вырезается — здесь тот же статус.
CLOSE_HEAD = ["Тиндер для твоего", "гардероба"]
CLOSE_SUB = ["Отдай лишнее, забери нужное.", "Уже в Казани"]


def _phone(shot_path: Path, screen_w: int, *, crop_status: bool) -> Image.Image:
    """Телефон: ink-бейзел + скрин со скруглёнными углами. Возвращает RGBA с прозрачью
    вокруг. Рамка нейтральная (без выреза/кнопок) — одна на оба стора."""
    shot = Image.open(shot_path).convert("RGB")
    if crop_status:
        cut = STATUS_BAR[shot.height]
        shot = shot.crop((0, cut, shot.width, shot.height))
    sw = screen_w
    sh = round(shot.height * sw / shot.width)
    shot = shot.resize((sw, sh), Image.LANCZOS)

    bez = round(sw * 0.035)  # тонкий бейзел
    r_screen = round(sw * 0.11)  # скругление экрана ~ реальный радиус айфона
    pw, ph = sw + 2 * bez, sh + 2 * bez

    phone = Image.new("RGBA", (pw, ph), (0, 0, 0, 0))
    d = ImageDraw.Draw(phone)
    d.rounded_rectangle((0, 0, pw - 1, ph - 1), radius=r_screen + bez, fill=INK)

    mask = Image.new("L", (sw, sh), 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, sw - 1, sh - 1), radius=r_screen, fill=255)
    phone.paste(shot, (bez, bez), mask)
    return phone


def _flat_shadow(base: Image.Image, phone: Image.Image, x: int, y: int, off: int) -> None:
    """Плоская тень-подложка (без блюра — грамматика KultTorg-баннеров): силуэт телефона,
    залитый розой, со сдвигом вправо-вниз."""
    sil = Image.new("RGBA", phone.size, (0, 0, 0, 0))
    alpha = phone.split()[3]
    sil.paste(Image.new("RGBA", phone.size, (*ACCENT, 255)), (0, 0), alpha)
    base.alpha_composite(sil, (x + off, y + off))


def _text_line(d: ImageDraw.ImageDraw, words, f, x: int, y: int, space_w: int) -> int:
    """Строка из (слово, цвет)-пар. Возвращает ширину."""
    cx = x
    for i, (w, fill) in enumerate(words):
        d.text((cx, y), w, font=f, fill=fill)
        cx += d.textlength(w, font=f) + (space_w if i < len(words) - 1 else 0)
    return round(cx - x)


def _head_block(d, head, f, x, y, line_h, max_w, tag) -> None:
    for li, line in enumerate(head):
        wds = [(w, c) for (w, c) in line] if isinstance(line[0], tuple) else [(w, INK) for w in line]
        # ширина: сумма слов + пробелы
        tw = sum(d.textlength(w, font=f) for w, _ in wds) + (len(wds) - 1) * round(f.size * 0.28)
        assert tw <= max_w, f"{tag}: строка «{' '.join(w for w, _ in wds)}» шире колонки ({tw:.0f} > {max_w})"
        _text_line(d, wds, f, x, y + li * line_h, round(f.size * 0.28))


def _brand_close(W: int, H: int, head_px: int, sub_px: int, tag: str) -> Image.Image:
    im = Image.new("RGBA", (W, H), (*PRIMARY_DEEP, 255))
    d = ImageDraw.Draw(im)

    band_h = round(H * 0.052)
    marquee_band(im, 0, band_h, ACCENT, INK, fpx=round(band_h * 0.42), gap=round(band_h * 0.55))
    marquee_band(im, H - band_h, band_h, ACCENT, INK, fpx=round(band_h * 0.42), gap=round(band_h * 0.55))

    mark = fit_mark(round(W * 0.62), round(H * 0.09), round(W * 0.12))
    _, _, mark_w, mark_h, _ = mark_metrics(mark)

    # Вертикальная центровка блока (знак + заголовок + сабтайтл): первая версия ставила знак
    # на фикс-30% высоты, и нижняя треть слайда пустовала.
    gap1, gap2 = round(H * 0.06), round(H * 0.035)
    block_h = (
        mark_h + gap1 + len(CLOSE_HEAD) * round(head_px * 1.22)
        + gap2 + len(CLOSE_SUB) * round(sub_px * 1.35)
    )
    mark_top = round(H * 0.47) - block_h // 2
    draw_wordmark(d, mark, (W - mark_w) // 2, mark_top, top=ON_DEEP, bottom=ON_DEEP_ACCENT)

    hf = font(GOLOS_BOLD, head_px)
    y = mark_top + mark_h + gap1
    for li, line in enumerate(CLOSE_HEAD):
        tw = d.textlength(line, font=hf)
        assert tw <= W * 0.9, f"{tag}: «{line}» шире холста"
        fill = ON_DEEP if li == 0 else ON_DEEP_ACCENT
        d.text(((W - tw) // 2, y + li * round(head_px * 1.22)), line, font=hf, fill=fill)

    sf = font(GOLOS_MED, sub_px)
    y2 = y + len(CLOSE_HEAD) * round(head_px * 1.22) + round(H * 0.035)
    for li, line in enumerate(CLOSE_SUB):
        tw = d.textlength(line, font=sf)
        d.text(((W - tw) // 2, y2 + li * round(sub_px * 1.35)), line, font=sf, fill=ON_DEEP_MUTED)
    return im


def render_set(store: str) -> None:
    """store: 'appstore' | 'play'."""
    if store == "appstore":
        W, H = 1320, 2868
        out = OUT_AS
        head_px, sub_px = 104, 54
        crop_status = False
        with_sub = True
    else:
        W, H = 1080, 1920
        out = OUT_PLAY
        head_px, sub_px = 88, 0
        crop_status = True
        with_sub = False

    out.mkdir(parents=True, exist_ok=True)
    pad = round(W * 0.075)
    names = ("1-feed", "2-upload", "3-wardrobe", "4-daily-look", "5-composer", "6-brand")

    for idx, slide in enumerate(SLIDES):
        tag = f"{store}/{names[idx]}"
        if slide["shot"] is None:
            im = _brand_close(W, H, round(head_px * 0.92), max(sub_px, 44), tag)
            im.convert("RGB").save(out / f"{names[idx]}.png")
            continue

        im = Image.new("RGBA", (W, H), (*BG, 255))
        d = ImageDraw.Draw(im)

        hf = font(GOLOS_BOLD, head_px)
        line_h = round(head_px * 1.18)
        _head_block(d, slide["head"], hf, pad, round(H * 0.045), line_h, W - 2 * pad, tag)
        y_after = round(H * 0.045) + len(slide["head"]) * line_h

        if with_sub:
            sf = font(GOLOS_MED, sub_px)
            for li, line in enumerate(slide["sub"]):
                tw = d.textlength(line, font=sf)
                assert tw <= W - 2 * pad, f"{tag}: сабтайтл «{line}» шире колонки"
                d.text((pad, y_after + round(H * 0.012) + li * round(sub_px * 1.4)), line, font=sf, fill=MUTED)
            y_after += round(H * 0.012) + len(slide["sub"]) * round(sub_px * 1.4)

        # Телефон: занимает остаток высоты с нижним полем; ширина от высоты.
        top = y_after + round(H * 0.035)
        avail_h = H - top - round(H * 0.035)
        # подбираем ширину экрана так, чтобы телефон влез по высоте
        shot0 = Image.open(SRC / slide["shot"])
        sh0 = shot0.height - (STATUS_BAR[shot0.height] if crop_status else 0)
        ratio = sh0 / shot0.width
        screen_w = round((avail_h) / (ratio + 0.07))  # 0.07 ~ два бейзела в долях ширины
        screen_w = min(screen_w, W - 2 * pad - round(W * 0.02))
        phone = _phone(SRC / slide["shot"], screen_w, crop_status=crop_status)
        px_ = (W - phone.width) // 2
        off = round(W * 0.018)
        assert top + phone.height <= H - round(H * 0.02), f"{tag}: телефон вылез за низ"
        _flat_shadow(im, phone, px_, top, off)
        im.alpha_composite(phone, (px_, top))

        im.convert("RGB").save(out / f"{names[idx]}.png")

    print(f"✓ {store}: {len(SLIDES)} слайдов → {out.relative_to(HERE)}")


if __name__ == "__main__":
    render_set("appstore")
    render_set("play")
