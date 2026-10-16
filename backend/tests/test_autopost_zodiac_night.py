"""Ночной тон постера рубрики знака (D-184, линия B2, владелец 16.10): шапка и подвал в
`header.NIGHT`, свой пак `system_zodiac.md` и ночной референс `reference_night.png`, payload с
полями знака. Образ дня байт в байт как был. Без базы и сети.
"""

from __future__ import annotations

import io
import json
from datetime import date

import numpy as np
from PIL import Image, ImageDraw

from app.models.autopost import AutopostPost, PostLook
from app.models.shop import ShopProduct
from app.services.autopost import gpt_image, header, service, zodiac

SCORPIO_START = date(2026, 10, 23)


def _png(im: Image.Image) -> bytes:
    buf = io.BytesIO()
    im.save(buf, "PNG")
    return buf.getvalue()


def _count(im: Image.Image, box: tuple[int, int, int, int], color: tuple[int, int, int]) -> int:
    x0, y0, x1, y1 = box
    arr = np.asarray(im.convert("RGB")).astype(np.int16)[y0:y1, x0:x1]
    return int((np.abs(arr - np.asarray(color, dtype=np.int16)).max(axis=2) < 24).sum())


def _hex(c: tuple[int, int, int]) -> str:
    return "#{:02X}{:02X}{:02X}".format(*c)


def _model_output(paper: tuple[int, int, int]) -> Image.Image:
    """«Ответ модели» 2:3: бумага, её шапка и подвал как место, вещь на плоскости."""
    im = Image.new("RGB", (1024, 1536), paper)
    d = ImageDraw.Draw(im)
    d.rectangle((600, 20, 700, 40), fill=(200, 200, 200))  # текст шапки модели
    d.rectangle((140, 300, 520, 900), fill=tuple(min(255, c + 7) for c in paper))  # плоскость
    d.rectangle((200, 360, 470, 840), fill=(0x6E, 0x14, 0x23))  # бордовая вещь
    d.rectangle((96, 1300, 700, 1400), fill=(200, 200, 200))  # заголовок модели
    return im


def _zodiac_post() -> tuple[AutopostPost, PostLook, list[ShopProduct], dict[str, str | None]]:
    sc = zodiac.require("scorpio")
    temps = {"msk": 9, "kzn": 7, "spb": 8}
    values = service.look_values(temps, ["clouds"], ["жакет", "брюки"], SCORPIO_START, sign=sc)
    pl = PostLook(
        public_id="x", for_date=SCORPIO_START, temps=temps, members=[], title="t", sign="scorpio"
    )
    p = AutopostPost(
        kind="zodiac_look",
        status="draft",
        for_date=SCORPIO_START,
        sign="scorpio",
        data={"values": values},
    )
    products = [
        ShopProduct(id=1, store_id=1, category_key="OUTERWEAR_BLAZERS", title="Жакет", attrs={}),
        ShopProduct(id=2, store_id=2, category_key="BOTTOMS_TROUSERS", title="Брюки", attrs={}),
    ]
    return p, pl, products, values


# ── тон ───────────────────────────────────────────────────────────────────────────────────────


def test_light_tone_is_previous_constants_and_daily_look_bytes_unchanged() -> None:
    """`LIGHT` собран из прежних констант, и `overlay` без `tone` даёт те же байты, что с
    `tone=LIGHT`: образ дня не замечает появления тона."""
    assert header.LIGHT == header.Tone(
        paper=header.PAPER, ink=header.INK, muted=header.MUTED, rose=header.ROSE, cut=header.ROSE
    )
    assert header.NIGHT.paper != header.PAPER and header.NIGHT.ink == header.PAPER
    png = _png(_model_output((0xEC, 0xEA, 0xEE)))
    line = "В четверг · Москва +12° · Казань +12° · Питер +11° · облачно"
    daily = header.overlay(png, day_line=line, title="Жакет и брюки", subtitle="Мягко и тепло")
    assert daily == header.overlay(
        png, day_line=line, title="Жакет и брюки", subtitle="Мягко и тепло", tone=header.LIGHT
    )
    zline = "Образ для Скорпиона · с 23 октября по 21 ноября"
    light_zodiac = header.overlay(
        png, day_line=zline, title="Жакет и брюки", subtitle=None, eyebrow="СКОРПИОН", glyph="♏"
    )
    assert light_zodiac == header.overlay(
        png,
        day_line=zline,
        title="Жакет и брюки",
        subtitle=None,
        eyebrow="СКОРПИОН",
        glyph="♏",
        tone=header.LIGHT,
    )
    with Image.open(io.BytesIO(daily)) as im:
        assert im.convert("RGB").getpixel((50, 1000)) == header.PAPER


def test_night_overlay_paper_text_glyph_and_footer() -> None:
    """Ночной тон: поля шапки и подвала (и закрашенная шапка модели) цвета `NIGHT.paper`, вордмарк
    и строка дня кремовые, низ `S` и линии малиновые, глиф на месте, подпись приглушённая; вещь
    модели перенесена в окно коллажа как есть. Детерминирован."""
    png = _png(_model_output((0x1A, 0x1C, 0x30)))  # бумага модели холоднее эталона
    kw = dict(
        day_line="Образ для Скорпиона · с 23 октября по 21 ноября",
        title="Джинсы, рубашка, бомбер и сапоги",
        subtitle="В тёмной коже ты выглядишь собранно",
        eyebrow="СКОРПИОН",
        glyph="♏",
    )
    out = header.overlay(png, tone=header.NIGHT, **kw)  # type: ignore[arg-type]
    assert out == header.overlay(png, tone=header.NIGHT, **kw)  # type: ignore[arg-type]
    assert out != header.overlay(png, **kw)  # type: ignore[arg-type]
    t = header.NIGHT
    with Image.open(io.BytesIO(out)) as im:
        rgb = im.convert("RGB")
        assert rgb.size == (1024, 1280)
        # Бумага холста и поля (вне окна коллажа `body_box`): шапка модели закрашена, бумага
        # модели сдвинута к эталону.
        for xy in ((650, 30), (10, 600), (1013, 600), (50, 1270), (512, 1014)):
            assert rgb.getpixel(xy) == t.paper, xy
        # `S`: верх кремовый, низ малиновый; `WAP` без малинового; строка дня кремовая.
        s_top = (header.MARGIN, header.MARK_TOP, header.MARGIN + 80, header.MARK_TOP + 34)
        s_bot = (header.MARGIN, header.MARK_TOP + 40, header.MARGIN + 80, header.MARK_TOP + 76)
        assert _count(rgb, s_top, t.ink) > 100 and _count(rgb, s_top, t.cut) == 0
        assert _count(rgb, s_bot, t.cut) > 100 and _count(rgb, s_bot, t.ink) == 0
        assert _count(rgb, (300, header.MARK_TOP + 40, 600, header.MARK_TOP + 76), t.cut) == 0
        assert _count(rgb, (header.MARGIN, header.DAY_TOP, 900, header.DAY_TOP + 36), t.ink) > 200
        # Глиф и имя знака кремовые, линия справа малиновая.
        assert _count(rgb, (700, 86, 760, 118), t.ink) > 20
        assert _count(rgb, (767, 86, header.EYEBROW_RIGHT, 118), t.ink) > 50
        assert _count(rgb, (header.EYEBROW_RIGHT + 16, 98, header.RULE_RIGHT, 106), t.rose) > 10
        # Подвал: малиновая линия между полями, заголовок кремовый, подпись приглушённая.
        dy = 1280 - 1536
        y = header.FOOTER_RULE_Y + dy
        assert _count(rgb, (header.MARGIN, y - 2, 1024 - header.MARGIN, y + 3), t.rose) > 600
        assert _count(rgb, (0, y - 2, header.MARGIN - 2, y + 3), t.rose) == 0
        top = header.TITLE_TOP + dy
        assert _count(rgb, (header.MARGIN, top, header.MARGIN + 120, top + 150), t.ink) > 200
        assert (
            _count(rgb, (header.MARGIN, 1440 + dy, 1024 - header.MARGIN, 1500 + dy), t.muted) > 100
        )
        # Светлой бумаги образа дня как фона нет: в полях коллажа только ночная.
        assert _count(rgb, (0, 230, 40, 1240), header.PAPER) == 0
        # Вещь модели в окне коллажа целиком, её цвет не тронут.
        dark = (np.asarray(rgb) == (0x6E, 0x14, 0x23)).all(axis=2)
        ys, xs = np.nonzero(dark)
        x0, y0, x1, y1 = header.body_box(rgb)
        assert dark.sum() > 50000
        assert y0 <= ys.min() and ys.max() < y1 and x0 <= xs.min() and xs.max() < x1


def test_warm_paper_and_place_body_follow_tone() -> None:
    """Сдвиг бумаги идёт к `tone.paper`, а «не бумага» при обрезке коллажа считается относительно
    него же: полоса ночной бумаги без вещей для ночного тона пуста, для светлого вся «чернила»."""
    cold = (0x1A, 0x1C, 0x30)
    im = Image.new("RGB", (1024, 1536), cold)
    ImageDraw.Draw(im).rectangle((200, 500, 400, 800), fill=(0x6E, 0x14, 0x23))
    warmed = header.warm_paper(im, header.paper_sample(im), tone=header.NIGHT)
    assert warmed.getpixel((10, 1000)) == header.NIGHT.paper
    assert warmed.getpixel((300, 600)) == (0x6E, 0x14, 0x23)
    # Светлый тон без аргумента по-прежнему тянет к `PAPER`.
    assert header.warm_paper(im, header.paper_sample(im)).getpixel((10, 1000)) == header.PAPER

    band = Image.new("RGB", (1024, 1000), header.NIGHT.paper)
    night = Image.new("RGB", (1024, 1280), header.NIGHT.paper)
    header.place_body(night, band, tone=header.NIGHT)
    assert night.getcolors() == [(1024 * 1280, header.NIGHT.paper)]  # ничего не вставлено
    light = Image.new("RGB", (1024, 1280), header.PAPER)
    header.place_body(light, band)
    assert light.getpixel((512, 640)) == header.NIGHT.paper  # вся полоса сочтена вещью


# ── пак, референс и payload ───────────────────────────────────────────────────────────────────


def test_zodiac_pack_texts_and_night_reference() -> None:
    """Пак рубрики: своя system-инструкция с теми же разделами, что у образа дня, ночная бумага
    в ней тем же hex, что `NIGHT.paper`, без длинного тире; `user_prompt.md` общий; ночной
    референс того же размера, что дневной, с медианой зоны A ровно `NIGHT.paper`."""
    system, user = gpt_image.pack_texts_zodiac()
    assert gpt_image.pack_texts_zodiac() is gpt_image.pack_texts_zodiac()
    # Общий `user_prompt.md`: только имя рубрики подменено, файл образа дня не менялся.
    daily_user = gpt_image.pack_texts()[1]
    assert "«SWAP · Образ дня»" in daily_user and "Образ дня" not in user
    assert user == daily_user.replace("«SWAP · Образ дня»", "«SWAP · Образ для знака»")
    assert gpt_image.PAYLOAD_SLOT in user
    assert system != gpt_image.pack_texts()[0]
    for heading in (
        "# SYSTEM INSTRUCTIONS",
        "## Visual specification",
        "## Рукописные подписи и стрелки",
        "## Текст",
        "## Чего на постере нет",
        "## Перед выдачей проверь",
    ):
        assert heading in system, heading
    assert _hex(header.NIGHT.paper) in system
    assert _hex(header.NIGHT.rose) in system and _hex(header.NIGHT.ink) in system
    assert "{glyph}" in system and "{sign}" in system and "palette_words" in system
    assert "<!--" not in system and "—" not in system
    assert "Образ для знака" in system and "Образ дня" not in system

    night = gpt_image.reference_night_png()
    assert night[:8] == b"\x89PNG\r\n\x1a\n" and night != gpt_image.reference_png()
    with (
        Image.open(io.BytesIO(night)) as n,
        Image.open(io.BytesIO(gpt_image.reference_png())) as d,
    ):
        assert n.size == d.size
        rgb = n.convert("RGB")
        assert header.paper_sample(rgb) == header.NIGHT.paper
        # Поля ночные по всему холсту, кремовый текст шапки и подвала на месте.
        for xy in ((30, 700), (rgb.width - 30, 700), (30, 100), (rgb.width - 30, rgb.height - 30)):
            assert rgb.getpixel(xy) == header.NIGHT.paper, xy
        assert _count(rgb, (0, 0, rgb.width, int(rgb.height * 0.17)), header.NIGHT.ink) > 2000
        assert (
            _count(rgb, (0, int(rgb.height * 0.85), rgb.width, rgb.height), header.NIGHT.ink) > 2000
        )


def test_zodiac_payload_prompt_reference_and_tone_by_kind() -> None:
    """У рубрики payload получает `sign`, `glyph`, `palette_words` (и только их сверх образа дня),
    промпт собирается из `system_zodiac.md`, референс ночной, тон `NIGHT`; у образа дня белый
    список `PAYLOAD_KEYS` прежний, промпт и референс прежние, тон `LIGHT`."""
    p, pl, products, values = _zodiac_post()
    sc = zodiac.require("scorpio")
    payload = gpt_image.build_payload(p, pl, products, values)
    assert gpt_image.is_zodiac(p) and gpt_image.tone_for(p) is header.NIGHT
    assert set(payload) == gpt_image.ZODIAC_PAYLOAD_KEYS - {"subtitle"}
    assert set(payload) == gpt_image.payload_keys(p) - {"subtitle"}
    assert payload["sign"] == "Скорпион" and payload["glyph"] == "♏"
    assert (
        payload["palette_words"]
        == sc.words.colors
        == "чёрный, тёмно-синий, бордо, бутылочный, баклажан"
    )
    assert payload["day_label"] == "Образ для Скорпиона"
    blob = json.dumps(payload, ensure_ascii=False)
    for leak in ("erid", "store", "price", "scorpio"):
        assert leak not in blob
    assert gpt_image.ZODIAC_PAYLOAD_KEYS - gpt_image.PAYLOAD_KEYS == {
        "sign",
        "glyph",
        "palette_words",
    }
    # Белый список образа дня не вырос.
    assert gpt_image.PAYLOAD_KEYS == {
        "format",
        "day_label",
        "weather_line",
        "title",
        "subtitle",
        "items",
        "annotations",
        "footer_line",
    }

    prompt = gpt_image.build_prompt(payload, zodiac=True)
    assert "Образ для знака" in prompt and "Образ дня" not in prompt
    assert '"glyph": "♏"' in prompt and '"palette_words"' in prompt
    assert (
        prompt.index("SYSTEM INSTRUCTIONS")
        < prompt.index("Per-run user prompt")
        < prompt.index('"sign"')
    )
    assert gpt_image.reference_for(p) == gpt_image.reference_night_png()

    daily = AutopostPost(
        kind="daily_look", status="draft", for_date=SCORPIO_START, data={"values": values}
    )
    dpayload = gpt_image.build_payload(daily, pl, products, values)
    assert not gpt_image.is_zodiac(daily) and gpt_image.tone_for(daily) is header.LIGHT
    assert (
        set(dpayload)
        == gpt_image.PAYLOAD_KEYS - {"subtitle"}
        == gpt_image.payload_keys(daily) - {"subtitle"}
    )
    assert not {"sign", "glyph", "palette_words"} & set(dpayload)
    dprompt = gpt_image.build_prompt(dpayload)
    assert dprompt == gpt_image.build_prompt(dpayload, zodiac=False)
    assert "Образ дня" in dprompt and "{glyph}" not in dprompt
    assert gpt_image.reference_for(daily) == gpt_image.reference_png()
