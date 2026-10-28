"""Скрины-креативы для листингов App Store и Google Play под SWAP 2.0 (owner 2026-10-26).

    cd marketing && ../backend/.venv/bin/python store_screens.py

Чем это отличается от play_screens.py: там ЧИСТЫЕ кадры приложения (решение owner 2026-08-13),
здесь — креативы. Набор 1.x (сентябрь: «Тиндер для твоего гардероба», «Даром, рядом с домом»,
баллы в кадре) снят целиком вместе с линией Даром 25.10: его слова теперь в запретах
positioning §3, а продукта, который он обещал, нет. Пересобирать его нельзя, только заменить.

ТЕКСТЫ И ПОРЯДОК (гейты 26.10: content-marketer, ux-researcher, legal-advisor; план —
`stores/2026-10-26-v2/draft.md`): 7 слайдов — образ на сегодня на ней, путь входа (одно фото),
лента магазинов, примерка до покупки, Шкаф, ИИ-стилист Нить, коллаж стиля. «Каждое утро» живёт в
сабтайтле про образ, а не рядом с «на твоём фото» (квота `look_credits`); «ИИ-стилист», а не
«стилист»; имя Нити — в сабтайтле; цена — «по его цене», без «ничего не добавляем».

ГРАММАТИКА прежняя (owner 2026-09-01): маркиза сверху, мега-капс Unbounded ОДНИМ кеглем на
слайд флаш-лефт, телефон с лёгким наклоном и ПЛОСКОЙ тенью, вылет за нижний край, слайд 1 —
drenched глубокой розой. Красится ровно одна строка стека — payoff («НА ТЕБЕ», «В ОБРАЗЕ»…).

ПРАВКИ ПО IMPECCABLE (critique 26.10, `.impeccable/critique/2026-10-26T14-46-00Z__…`):
- потолок кегля стека (`STACK_MAX`): «КОЛЛАЖ / ТВОЕГО / СТИЛЯ» из коротких слов раздувался до
  184 px, остальные стеки — 128–136; набор держит один типоразмер;
- подписи «Пример. Изображение создано ИИ» на слайдах НЕТ: legal 26.10 советовал её под
  сабтайтлом (низкий риск по ст. 5 ФЗ-38), владелец 26.10 снял, риск принят;
- сабтайтл на drenched-слайде — `ON_DEEP` (5,8:1), а не `ON_DEEP_MUTED` (3,7:1, провал AA);
- статусбар срезан в ОБОИХ наборах (зелёная батарея 1.x была единственным зелёным на розовом);
- низ кадра 2.0 несёт смысл («Не очень / ♥ Нравится», «В магазин», поле Нити): у таких слайдов
  таб-бар и «+» срезаются из кадра (`cut`), а вылет (`bleed`) маленький, чтобы под нож ушёл
  только бейзел; у остальных — прежний вылет ради масштаба;
- наклон у слайдов с фигурой меньше (±2°): стоящий человек под 3,5° читается как «кренится».

КАДРЫ (`photos/store-shots-2.0/`, iPhone 16e 1170×2532, дев 26.10): образ дня и примерка —
ЖИВОЙ прогон fashn на фигуре-пресете `models/m.jpg` (сгенерирована, не человек; owner:
«платные»), коллаж — настоящий Higgsfield с прогона 22.10, ответ Нити — живой Anthropic.
Play-слайды несут только мега-заголовок (миниатюры мелкие), App Store — плюс сабтайтл.

Форматы: App Store 6.9" = 1320×2868, Google Play = 1080×1920 (9:16). Feature graphic здесь
НЕ рендерится (решение owner 2026-08-13 в play_assets.py).
"""

from __future__ import annotations

import math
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
    PRIMARY_DEEP,
    UNBOUNDED,
    font,
    marquee_band,
)

HERE = Path(__file__).parent
SRC = HERE / "photos/store-shots-2.0"
OUT = {"appstore": HERE / "store/appstore", "play": HERE / "store/play"}
PREVIEW = HERE / "store/preview"

# Статусбар исходников, px: кадры симулятора 16e (1170×2532) — 140, 16 Pro Max (1320×2868) — 205.
STATUS_BAR = {2532: 140, 2868: 205}
#: Линия реза таб-бара и «+» в кадрах 16e: ниже 2240 px — только FAB и вкладки.
TAB_BAR_CUT = 2240
#: Потолок кегля стека (impeccable B: без потолка короткие слова уезжают в 184 px).
STACK_MAX = {"appstore": 140, "play": 114}

# ---------------------------------------------------------------------------
# Слайды. head — строки мега-стека: [(текст, цвет), ...]; кегль ОДИН на стек, одна строка — payoff.
# sub — только App Store, ≤37 знаков в строке (потолок колонки при 56 px); None — без сабтайтла.
# cut — срезать кадр снизу на этой строке (px исходника). bleed — вылет телефона за нижний край
# (1.0 — ровно по краю). deep=True — drenched-слайд глубокой розой.
SLIDES: tuple[dict, ...] = (
    dict(
        name="1-today",
        shot="today.png",
        deep=True,
        head=[("ОБРАЗ", ON_DEEP), ("НА СЕГОДНЯ", ON_DEEP), ("НА ТЕБЕ", ON_DEEP_ACCENT)],
        # Владелец 26.10: первый слайд без сабтайтла, заголовок и кадр говорят сами.
        sub=None,
        tilt=-2.0,
        cut=TAB_BAR_CUT,
        bleed=1.02,
        keep_status=True,
    ),
    dict(
        name="2-photo",
        shot="photo-ask.png",
        deep=False,
        head=[("ОДНО ФОТО", INK), ("И ТЫ", INK), ("В ОБРАЗЕ", ACCENT_DEEP)],
        sub=None,  # владелец 26.10: без сабтайтла, как и слайд 1
        tilt=3.5,
        cut=None,
        bleed=1.08,
    ),
    dict(
        name="3-feed",
        shot="feed-dress.png",
        deep=False,
        head=[("ЛИСТАЙ", INK), ("ВЕЩИ", INK), ("МАГАЗИНОВ", ACCENT_DEEP)],
        sub=["Лента учится на твоём вкусе.", "Покупка на сайте магазина по его цене"],
        tilt=-3.5,
        cut=TAB_BAR_CUT,
        bleed=1.02,
    ),
    dict(
        name="4-tryon",
        shot="tryon-look.png",
        deep=False,
        head=[("ПРИМЕРЬ", INK), ("ДО ПОКУПКИ", ACCENT_DEEP)],
        sub=None,  # владелец 26.10: без сабтайтла
        tilt=2.0,
        cut=None,
        bleed=1.08,
        keep_status=True,
    ),
    dict(
        name="5-wardrobe",
        shot="wardrobe.png",
        deep=False,
        head=[("ВЕСЬ ШКАФ", INK), ("В ТЕЛЕФОНЕ", ACCENT_DEEP)],
        sub=["Сфотографируй вещь, фон уберём.", "Видно, что с чем носить"],
        tilt=-3.5,
        cut=TAB_BAR_CUT,
        bleed=1.08,
    ),
    dict(
        name="6-nit",
        shot="nit-chat.png",
        deep=False,
        head=[("ИИ-СТИЛИСТ", INK), ("В ЧАТЕ", ACCENT_DEEP)],
        sub=["Нить видит шкаф и отвечает сразу.", "Спроси, что надеть на свидание"],
        tilt=3.5,
        cut=None,
        bleed=1.02,
    ),
    dict(
        name="7-style",
        shot="style-top.png",
        deep=False,
        head=[("КОЛЛАЖ", INK), ("ТВОЕГО", INK), ("СТИЛЯ", ACCENT_DEEP)],
        sub=[
            "Пара вопросов про цвет и настроение.",
            "А ещё образ в духе знака зодиака",
        ],
        tilt=-3.5,
        cut=TAB_BAR_CUT,
        bleed=1.08,
    ),
)

#: Слово маркизы, которое на слайде «активно» (вариант «карта разделов» для превью владельца).
MARQUEE_ACTIVE = {
    "1-today": "Образ на сегодня",
    "2-photo": "Образ на сегодня",
    "3-feed": "Магазины",
    "4-tryon": "Магазины",
    "5-wardrobe": "Шкаф",
    "6-nit": "Нить",
    "7-style": "Стиль",
}


def _stack_font(
    d: ImageDraw.ImageDraw, lines: list[str], max_w: int, max_px: int
) -> ImageFont.FreeTypeFont:
    """Один кегль на весь стек: подбирается по самой широкой строке (урок banner v3 — рваный
    правый край честнее, чем разные кегли построчно), но не выше `max_px`."""
    size = max_px
    f = font(UNBOUNDED, size)
    widest = max(lines, key=lambda t: d.textlength(t, font=font(UNBOUNDED, 100)))
    while d.textlength(widest, font=f) > max_w and size > 40:
        size -= 4
        f = font(UNBOUNDED, size)
    return f


def _top_cut(shot_h: int, slide: dict) -> int:
    """Статусбар срезается, кроме кадров с фото на весь экран (`keep_status`): там фигура
    начинается под часами, и срез отрезал бы макушку. Батарея на 16e чёрная, зелёной нет."""
    return 0 if slide.get("keep_status") else STATUS_BAR[shot_h]


def _phone(shot_path: Path, screen_w: int, *, slide: dict) -> Image.Image:
    """Телефон: ink-бейзел + скрин со скруглёнными углами, повёрнутый на tilt°. `cut` — линия
    реза снизу (таб-бар и «+» в кадр не идут)."""
    shot = Image.open(shot_path).convert("RGB")
    cut, tilt = slide["cut"], slide["tilt"]
    bottom = cut if cut is not None else shot.height
    shot = shot.crop((0, _top_cut(shot.height, slide), shot.width, bottom))
    sh = round(shot.height * screen_w / shot.width)
    shot = shot.resize((screen_w, sh), Image.LANCZOS)

    bez = round(screen_w * 0.035)
    r = round(screen_w * 0.11)
    pw, ph = screen_w + 2 * bez, sh + 2 * bez
    phone = Image.new("RGBA", (pw, ph), (0, 0, 0, 0))
    ImageDraw.Draw(phone).rounded_rectangle(
        (0, 0, pw - 1, ph - 1), radius=r + bez, fill=INK
    )
    mask = Image.new("L", (screen_w, sh), 0)
    ImageDraw.Draw(mask).rounded_rectangle(
        (0, 0, screen_w - 1, sh - 1), radius=r, fill=255
    )
    phone.paste(shot, (bez, bez), mask)
    return phone.rotate(tilt, expand=True, resample=Image.BICUBIC)


def _flat_shadow(
    base: Image.Image, phone: Image.Image, x: int, y: int, off: int, color
) -> None:
    sil = Image.new("RGBA", phone.size, (0, 0, 0, 0))
    sil.paste(Image.new("RGBA", phone.size, (*color, 255)), (0, 0), phone.split()[3])
    base.alpha_composite(sil, (x + off, y + off))


def render_slide(
    store: str, slide: dict, *, marquee_active: str | None = None
) -> Image.Image:
    if store == "appstore":
        W, H = 1320, 2868
        sub_px = 56
        with_sub = True
    else:
        W, H = 1080, 1920
        sub_px = 0
        with_sub = False

    tag = f"{store}/{slide['name']}"
    deep = slide["deep"]
    bg = PRIMARY_DEEP if deep else BG
    im = Image.new("RGBA", (W, H), (*bg, 255))
    d = ImageDraw.Draw(im)
    pad = round(W * 0.065)
    band_h = round(H * 0.028)

    # Маркиза сверху — сигнатура набора (та же, что на баннерах и лендинге).
    marquee_band(
        im,
        0,
        band_h,
        ACCENT,
        INK,
        fpx=round(band_h * 0.42),
        gap=round(band_h * 0.6),
        active=marquee_active,
    )

    # Мега-стек одним кеглем, флаш-лефт, с потолком.
    lines = [t for t, _ in slide["head"]]
    f = _stack_font(d, lines, W - 2 * pad, STACK_MAX[store])
    # компенсация левого края и высоты — по референс-глифу «Н» (Й/б ломают bbox построчно)
    ref = f.getbbox("Н")
    # 1.28 капса: при 1.16 бреве «Й» задевала строку выше (проверено зумом 2026-09-01)
    line_h = round((ref[3] - ref[1]) * 1.28)
    y = band_h + round(H * 0.035) - ref[1]
    for text, fill in slide["head"]:
        d.text((pad - ref[0], y), text, font=f, fill=fill)
        y += line_h
    y += ref[1]  # вернуть базу после компенсации

    if with_sub and slide["sub"]:
        sf = font(GOLOS_MED, sub_px)
        sub_fill = (
            ON_DEEP if deep else MUTED
        )  # ON_DEEP_MUTED на розе — 3,7:1, провал AA
        y += round(H * 0.018)
        for line in slide["sub"]:
            assert d.textlength(line, font=sf) <= W - 2 * pad, (
                f"{tag}: сабтайтл шире колонки"
            )
            d.text((pad, y), line, font=sf, fill=sub_fill)
            y += round(sub_px * 1.38)

    # Телефон: центр, лёгкий наклон, вылет за нижний край, плоская тень.
    top = y + round(H * 0.03)
    shot0 = Image.open(SRC / slide["shot"])
    bottom = slide["cut"] if slide["cut"] is not None else shot0.height
    sh0 = bottom - _top_cut(shot0.height, slide)
    ratio = (sh0 / shot0.width) + 0.07  # + два бейзела в долях ширины
    want_h = (H - top) * slide["bleed"]
    # У двухстрочных стеков колонка короче и телефон растёт; повёрнутый он не должен выйти за
    # поля холста — потолок ширины экрана считаем из наклона (ширина повёрнутого ≈ pw·cos + ph·sin).
    t = math.radians(abs(slide["tilt"]))
    fit_w = (W - pad) / (1.07 * math.cos(t) + ratio * math.sin(t))
    screen_w = min(round(want_h / ratio), W - 2 * pad, round(fit_w))
    phone = _phone(SRC / slide["shot"], screen_w, slide=slide)
    px_ = (W - phone.width) // 2
    # Упёрся в ширину (двухстрочный стек) — опускаем телефон, чтобы вылет остался тем же:
    # воздух уходит между текстом и телефоном, а не под телефон.
    overshoot = round((slide["bleed"] - 1) * (H - top))
    top = max(top, H - phone.height + overshoot)
    assert top + phone.height >= H - 2, f"{tag}: телефон не достаёт до низа"
    assert phone.width <= W, f"{tag}: телефон шире холста"
    shadow = ACCENT if not deep else tuple(round(c * 0.55) for c in PRIMARY_DEEP)
    _flat_shadow(im, phone, px_, top, round(W * 0.016), shadow)
    im.alpha_composite(phone, (px_, top))
    return im.convert("RGB")


def render_set(store: str) -> None:
    out = OUT[store]
    out.mkdir(parents=True, exist_ok=True)
    for old in out.glob("*.png"):
        old.unlink()  # набор пересобирается целиком, имена слайдов менялись
    for slide in SLIDES:
        render_slide(store, slide).save(out / f"{slide['name']}.png")
    print(f"✓ {store}: {len(SLIDES)} слайдов → {out.relative_to(HERE)}")


def render_preview() -> None:
    """Вариант «маркиза как карта разделов» (impeccable 26.10) — только для сравнения владельцем,
    в наборы не идёт, пока не выбран."""
    PREVIEW.mkdir(parents=True, exist_ok=True)
    for old in PREVIEW.glob("*.png"):
        old.unlink()
    for slide in SLIDES:
        render_slide(
            "appstore", slide, marquee_active=MARQUEE_ACTIVE[slide["name"]]
        ).save(PREVIEW / f"map-{slide['name']}.png")
    print(
        f"✓ preview: {len(SLIDES)} слайдов с картой разделов → {PREVIEW.relative_to(HERE)}"
    )


def render_appstore_65() -> None:
    """App Store не принял 1320×2868 у этой карточки (владелец 27.10); принятые прежде кадры —
    слот 6.5″ 1284×2778. Тот же слайд, уменьшенный (аспект отличается на 0,4 %, на глаз не виден)."""
    out = OUT["appstore"] / "6.5"
    out.mkdir(parents=True, exist_ok=True)
    for old in out.glob("*.png"):
        old.unlink()
    for slide in SLIDES:
        im = render_slide("appstore", slide).resize((1284, 2778), Image.LANCZOS)
        im.save(out / f"{slide['name']}.png")
    print(f"✓ appstore 6.5: {len(SLIDES)} слайдов → {out.relative_to(HERE)}")


if __name__ == "__main__":
    render_set("appstore")
    render_appstore_65()
    render_set("play")
    render_preview()
