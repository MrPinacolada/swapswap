"""Шаблоны креативов автопостинга: подложки PNG + маски + геометрия JSON (спека tg-autopost §3).

Запуск: `cd backend && .venv/bin/python scripts/autopost_make_templates.py`
Пишет в `assets/autopost/`: `<key>.png`, `<key>.mask.png`, `<key>.json` для `look-scene` (один
холст под раскладку пэкшотов, §14), `zodiac-scene` (та же сцена для рубрики знака, D-184 §18.6:
заголовок не впечатан, вместо него слот `rubric`) и `deal-1`. Детерминирован: тот же код даёт те
же байты, поэтому перерисовка не меняет sha256 залитых шаблонов (скрипт заливки откажет, если
дизайн поменялся под старым ключом).

Шаблоны со слотами под каждую вещь (`look-2`, `look-3`, `look-4`, генератор `make_look` с
`LOOK_LAYOUTS`) сняты 08.10 (§14): в базе их гасит `is_active=false`, из `assets/` они убраны,
код — в истории git. Путь рендера со слотами на бэке остаётся (сделка, тест геометрии).

Почему генератор, а не экспорт из Figma: тот же приём, что у `marketing/*.py` — вордмарк и токены
берутся из кода, а не перерисовываются на глаз. Отправная точка — временные шаблоны, которые
владелец назвал «почти то, что нужно» (07.10): бумага `bg`, вордмарк слева сверху, карточки с
радиусом 28, крупная строка температур, полароид у сделки.

Вордмарк здесь — одна строка `SWAP` чернилами с первой `S`, разрезанной пополам: верх чернила,
низ малиновый, как в иконке приложения (`mobile/assets/icon.png`; владелец 07.10). Это не
двухстрочный вордмарк лендинга (`marketing/brand.py`), а компактный знак, как у иконки: в посте
4:5 под фото нужна высота, а не вторая строка логотипа.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]
FONTS = ROOT / "assets" / "fonts"
OUT = ROOT / "assets" / "autopost"

W, H = 1080, 1350
MARGIN = 60

# Токены DESIGN.md.
BG = (0xF4, 0xEB, 0xEF)
INK = (0x27, 0x21, 0x28)
ACCENT_DEEP = (0xA8, 0x42, 0x5F)
MUTED = (0x6B, 0x5E, 0x64)
LINE = (0xE6, 0xD6, 0xDC)
WHITE = (0xFF, 0xFF, 0xFF)
# Низ разрезанной `S` — малиновый из иконки приложения, не `accent-deep`.
ICON_RASPBERRY = (0xD7, 0x40, 0x6B)

MASK_PHOTO = (0xFF, 0x00, 0xFF)
MASK_TEXT = (0x00, 0xFF, 0xFF)

MARK_TRACKING = -0.045  # em, как у вордмарка лендинга
CARD_RADIUS = 28
FOOTER_TEXT = "все вещи в приложении SWAP"
DEAL_CAPTION = "нашла новую хозяйку"


def font(name: str, size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(str(FONTS / name), size)


def hexc(c: tuple[int, int, int]) -> str:
    return "#{:02X}{:02X}{:02X}".format(*c)


# ── вордмарк ────────────────────────────────────────────────────────────────────────────────


def draw_mark(im: Image.Image, x: int, y: int, size: int) -> int:
    """`SWAP` одной строкой чернилами, первая `S` разрезана пополам (верх чернила, низ малиновый).
    `y` — верх глифов. Возвращает правый край строки."""
    f = font("Unbounded_800ExtraBold.ttf", size)
    track = size * MARK_TRACKING
    bbox = f.getbbox("SWAP")
    top = y - bbox[1]
    d = ImageDraw.Draw(im)

    # `S` рисуется на отдельном слое и режется по горизонтали ровно посередине своего bbox.
    s_box = f.getbbox("S")
    layer = Image.new("RGBA", im.size, (0, 0, 0, 0))
    ImageDraw.Draw(layer).text((x, top), "S", font=f, fill=INK + (255,))
    cut = top + s_box[1] + (s_box[3] - s_box[1]) // 2
    bottom = layer.crop((0, cut, im.width, im.height))
    # Перекрашиваем нижнюю половину, сохраняя альфу (сглаженные края остаются мягкими).
    r, g, b, a = bottom.split()
    bottom = Image.merge("RGBA", (*[Image.new("L", bottom.size, c) for c in ICON_RASPBERRY], a))
    layer.paste(bottom, (0, cut), bottom)
    im.paste(layer, (0, 0), layer)

    cx = x + f.getlength("S") + track
    for ch in "WAP":
        d.text((round(cx), top), ch, font=f, fill=INK)
        cx += f.getlength(ch) + track
    return round(cx - track)


def draw_header(im: Image.Image, title: str, title_color: tuple[int, int, int]) -> None:
    """Три уровня: вордмарк один на своей строке (бренд), заголовок обычным шрифтом (о чём пост),
    дальше тихая строка данных. Заголовок не в Unbounded — чтобы не спорил с логотипом."""
    draw_mark(im, MARGIN, 56, 72)
    d = ImageDraw.Draw(im)
    tf = font("GolosText_700Bold.ttf", 46)
    d.text((MARGIN, 140 - tf.getbbox(title)[1]), title, font=tf, fill=title_color)


# ── карточки под фото ───────────────────────────────────────────────────────────────────────

Rect = tuple[int, int, int, int]


def draw_card(d: ImageDraw.ImageDraw, rect: Rect, radius: int) -> None:
    """Белая карточка под фото с волосяной рамкой `line` СНАРУЖИ слота: фото ляжет ровно в
    белый прямоугольник, рамка останется видна. Пэкшот стоит на белом, поэтому подложка белая."""
    x, y, w, h = rect
    d.rounded_rectangle(
        (x - 2, y - 2, x + w + 1, y + h + 1), radius=radius + 2, outline=LINE, width=2
    )
    d.rounded_rectangle((x, y, x + w - 1, y + h - 1), radius=radius, fill=WHITE)


def text_right(
    d: ImageDraw.ImageDraw,
    right: int,
    y: int,
    text: str,
    f: ImageFont.FreeTypeFont,
    fill: tuple[int, int, int],
) -> None:
    d.text((right - f.getlength(text), y), text, font=f, fill=fill)


# ── образ дня ───────────────────────────────────────────────────────────────────────────────

LOOK_TITLE = "Образ дня"


def text_slot(
    key: str,
    x: int,
    y: int,
    w: int,
    h: int,
    fnt: str,
    size: int,
    min_size: int,
    color: tuple[int, int, int],
    align: str,
    max_lines: int = 1,
) -> dict[str, Any]:
    return {
        "key": key,
        "x": x,
        "y": y,
        "w": w,
        "h": h,
        "font": fnt,
        "size": size,
        "min_size": min_size,
        "color": hexc(color),
        "align": align,
        "max_lines": max_lines,
    }


# ── коллаж на одном холсте (§14): вещи раскладывает модератор ──────────────────────────────
SCENE: Rect = (240, 262, 600, 900)  # вертикальный 2:3 по центру, как референс владельца
# Два динамических текста: строка данных «в пятницу · Москва +9° · … · облачно» под заголовком и
# список вещей под холстом. Остальное — статика подложки.
SCENE_TEXTS: list[dict[str, Any]] = [
    text_slot("meta", 60, 200, 960, 36, "golos-500", 26, 20, MUTED, "left"),
    text_slot("items", 60, 1180, 960, 70, "golos-600", 40, 28, INK, "left", 1),
]


def make_scene(key: str = "look-scene") -> None:
    im = Image.new("RGB", (W, H), BG)
    draw_header(im, LOOK_TITLE, INK)
    d = ImageDraw.Draw(im)
    draw_card(d, SCENE, CARD_RADIUS)
    text_right(d, W - MARGIN, 1292, FOOTER_TEXT, font("GolosText_500Medium.ttf", 22), ACCENT_DEEP)
    im.save(OUT / f"{key}.png", optimize=True)
    x, y, w, h = SCENE
    geometry = {
        "_note": "Дизайн 08.10.2026 (impeccable): один холст под раскладку пэкшотов (§14), вещи "
        "двигает модератор в CRM. Генератор: scripts/autopost_make_templates.py.",
        "kind": "daily_look",
        "canvas": [W, H],
        "scene": {"x": x, "y": y, "w": w, "h": h, "radius": CARD_RADIUS, "bg": hexc(WHITE)},
        "texts": SCENE_TEXTS,
    }
    save_mask(im, key, [SCENE], SCENE_TEXTS)
    (OUT / f"{key}.json").write_text(json.dumps(geometry, ensure_ascii=False, indent=2) + "\n")


# ── рубрика знака зодиака (D-184, §18.6): та же сцена, заголовок — текстовый слот `rubric` ──
# Заголовок «Образ дня» в `make_scene` впечатан в подложку на строке y=140 (Golos 700, 46).
# Здесь на его месте текстовый слот: рендер пишет «Образ для Скорпиона» тем же шрифтом и
# цветом. Высота слота 66 ≥ строки шрифта, так что `_draw_text` ставит строку в верх слота.
RUBRIC_SLOT = text_slot("rubric", MARGIN, 128, W - 2 * MARGIN, 66, "golos-700", 46, 32, INK, "left")
ZODIAC_TEXTS: list[dict[str, Any]] = [RUBRIC_SLOT, *SCENE_TEXTS]


def make_zodiac_scene(key: str = "zodiac-scene") -> None:
    im = Image.new("RGB", (W, H), BG)
    draw_mark(im, MARGIN, 56, 72)
    d = ImageDraw.Draw(im)
    draw_card(d, SCENE, CARD_RADIUS)
    text_right(d, W - MARGIN, 1292, FOOTER_TEXT, font("GolosText_500Medium.ttf", 22), ACCENT_DEEP)
    im.save(OUT / f"{key}.png", optimize=True)
    x, y, w, h = SCENE
    geometry = {
        "_note": "Дизайн 16.10.2026 (D-184): сцена образа дня без впечатанного заголовка, на его "
        "месте слот `rubric` («Образ для Скорпиона»). Генератор: "
        "scripts/autopost_make_templates.py.",
        "kind": "zodiac_look",
        "canvas": [W, H],
        "scene": {"x": x, "y": y, "w": w, "h": h, "radius": CARD_RADIUS, "bg": hexc(WHITE)},
        "texts": ZODIAC_TEXTS,
    }
    save_mask(im, key, [SCENE], ZODIAC_TEXTS)
    (OUT / f"{key}.json").write_text(json.dumps(geometry, ensure_ascii=False, indent=2) + "\n")


# ── сделка Даром ────────────────────────────────────────────────────────────────────────────

DEAL_FRAME = (170, 210, 910, 1030)  # полароид
DEAL_PHOTO: Rect = (200, 240, 680, 700)
DEAL_TEXTS: list[dict[str, Any]] = [
    {
        "key": "city",
        "x": 60,
        "y": 1075,
        "w": 960,
        "h": 90,
        "font": "unbounded-700",
        "size": 60,
        "min_size": 40,
        "color": hexc(ACCENT_DEEP),
        "align": "center",
        "max_lines": 1,
    },
    {
        "key": "category",
        "x": 60,
        "y": 1175,
        "w": 960,
        "h": 60,
        "font": "golos-600",
        "size": 40,
        "min_size": 30,
        "color": hexc(INK),
        "align": "center",
        "max_lines": 1,
    },
    {
        "key": "days_text",
        "x": 60,
        "y": 1255,
        "w": 960,
        "h": 44,
        "font": "golos-400",
        "size": 28,
        "min_size": 22,
        "color": hexc(MUTED),
        "align": "center",
        "max_lines": 1,
    },
]


def make_deal(key: str = "deal-1") -> None:
    im = Image.new("RGB", (W, H), BG)
    draw_header(im, "Даром", ACCENT_DEEP)
    d = ImageDraw.Draw(im)
    fx0, fy0, fx1, fy1 = DEAL_FRAME
    d.rounded_rectangle((fx0 - 2, fy0 - 2, fx1 + 2, fy1 + 2), radius=12, outline=LINE, width=2)
    d.rounded_rectangle(DEAL_FRAME, radius=10, fill=WHITE)
    cf = font("GolosText_600SemiBold.ttf", 36)
    d.text(((fx0 + fx1) / 2, 985), DEAL_CAPTION, font=cf, fill=INK, anchor="mm")
    im.save(OUT / f"{key}.png", optimize=True)

    x, y, w, h = DEAL_PHOTO
    geometry = {
        "_note": "Дизайн 07.10.2026 (impeccable, по временному шаблону владельца). Генератор: "
        "scripts/autopost_make_templates.py. Фото вещи пользовательницы — cover в полароиде.",
        "kind": "deal_done",
        "canvas": [W, H],
        "layouts": {
            "1": [{"x": x, "y": y, "w": w, "h": h, "radius": 4, "fit": "cover", "bg": hexc(WHITE)}]
        },
        "texts": DEAL_TEXTS,
    }
    save_mask(im, key, [DEAL_PHOTO], DEAL_TEXTS)
    (OUT / f"{key}.json").write_text(json.dumps(geometry, ensure_ascii=False, indent=2) + "\n")


def save_mask(im: Image.Image, key: str, photos: list[Rect], texts: list[dict[str, Any]]) -> None:
    mask = im.copy()
    md = ImageDraw.Draw(mask)
    for x, y, w, h in photos:
        md.rectangle((x, y, x + w - 1, y + h - 1), fill=MASK_PHOTO)
    for t in texts:
        md.rectangle((t["x"], t["y"], t["x"] + t["w"] - 1, t["y"] + t["h"] - 1), fill=MASK_TEXT)
    mask.save(OUT / f"{key}.mask.png", optimize=True)


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    make_scene()
    make_zodiac_scene()
    make_deal()
    print("ok: look-scene, zodiac-scene, deal-1")


if __name__ == "__main__":
    main()
