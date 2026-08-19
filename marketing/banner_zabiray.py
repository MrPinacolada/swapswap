"""Баннер SWAP 80×180 см на стойку-«паук», типографический стек (owner 2026-08-18, КультТорг).

НА ЭВЕНТ ЕДУТ ДВА БАННЕРА (owner 2026-08-19): этот — стек «ЗАБИРАЙ / С ВЕШАЛКИ», второй —
banner.py (ценник «0 ₽»). Файл восстановлен из git после того, как ценник перезаписал его
на том же имени; выходные файлы разведены суффиксом -zabiray.

    cd marketing && ../backend/.venv/bin/python banner.py

ЭТО ВЫВЕСКА, А НЕ АНОНС — и это решает половину раскладки. Человек читает баннер, УЖЕ СТОЯ на
площадке 22 августа. Поэтому адрес выброшен целиком (он на нём стоит), дата выброшена, а часы
остались одной мелкой строкой ради проходящих мимо. Освободившееся место отдано тому, чего сама
площадка не показывает, — приложению: главный конверсионный объект баннера это QR, и он здесь
физический объект, а не сноска.

ГЕОМЕТРИЯ ДИКТУЕТСЯ КРЕПЛЕНИЕМ. «Паук» держит полотно четырьмя крючками через люверсы по углам,
а кромка загибается и сваривается на 2–3 см — то есть подгиб съедает ЛИЦО, а не только вылет.
Отсюда безопасное поле 6 см (а не типографский сантиметр) и запрет на полосы во всю ширину у
верхнего и нижнего края: там пройдёт крюк.

КЕГЛИ СЧИТАЮТСЯ ОТ ВЫСОТЫ ПРОПИСНОЙ И ДИСТАНЦИИ ЧТЕНИЯ, а не подбираются. Порог узнавания
знакомой буквы ~5 угловых минут, комфортного чтения ~20–25′; для чтения на ходу, боковым зрением
и на солнце взят запас ~40′. Отсюда: слой «что тут дают» — 5 м, слой «правило» — 2 м, слой
«что дальше» — вплотную.

ГЛАВНОЕ ОГРАНИЧЕНИЕ, КОТОРОЕ ФОРМИРУЕТ ТЕКСТ: 80 см ширины — это очень мало, потому что Unbounded
капсом чудовищно широкий (средний вынос глифа ~1.01 em против 0.64 у Golos строчными). Замерено:
«Забирай одежду бесплатно» при высоте буквы 6 см занимает 142 см, «ЗАБИРАЙ ДАРОМ» одной строкой —
90 см. В полотно НЕ ВЛЕЗАЕТ НИ ОДНА ФРАЗА. Поэтому верхний слой — стопка отдельных слов.

ЮРИДИЧЕСКОЕ, НЕ КОСМЕТИЧЕСКОЕ (legal-гейт 2026-08-18): пишем «даром», а не «обмен». Продукт —
дарение (ст. 572 ГК); публично названная меной операция подтягивает через ст. 571 правила о
качестве из купли-продажи вместо узкой ответственности дарителя по ст. 580. И: блок «забирай» и
блок «приложение» обязаны остаться НЕЗАВИСИМЫМИ. Стоит слить их в одну фразу с условием («забери
вещь и поставь приложение») — и «бесплатно» перестаёт быть безусловно правдивым по ст. 5 ФЗ-38.
"""

from __future__ import annotations

import math
from pathlib import Path

import qrcode
from brand import (
    ACCENT,
    MUTED,
    ACCENT_DEEP,
    BG,
    GOLOS_BOLD,
    GOLOS_MED,
    GOLOS_SEMI,
    INK,
    ON_DEEP,
    ON_DEEP_ACCENT,
    ON_DEEP_MUTED,
    PRIMARY_DEEP,
    SURFACE,
    UNBOUNDED,
    draw_wordmark,
    font,
    mark_metrics,
    marquee_band,
    place,
    tracked_width,
)
from PIL import Image, ImageCms, ImageDraw, ImageFont

HERE = Path(__file__).parent
PHOTOS = HERE / "photos"
OUT = HERE / "events"

# ── Физика носителя ─────────────────────────────────────────────────────────────────────────
DPI = 120
TRIM_W, TRIM_H = 80.0, 180.0  # см, обрезной формат
BLEED = 2.0  # см на сторону: фон продолжается, смыслового там нет
SAFE_X = 6.0  # подгиб «паука» 2–3 см + допуск: поле шире типографского
SAFE_TOP, SAFE_BOT = 7.0, 7.0
EYELET_R = 10.0  # четверть-круг в каждом углу: люверс + карабин + волна ткани у угла
STAND_LIFT = 10.0  # на сколько «паук» поднимает нижнюю кромку над землёй


def cm(v: float) -> int:
    return round(v / 2.54 * DPI)


W, H = cm(TRIM_W + 2 * BLEED), cm(TRIM_H + 2 * BLEED)
COL_X0, COL_X1 = BLEED + SAFE_X, BLEED + TRIM_W - SAFE_X  # см от края холста
COL_W = COL_X1 - COL_X0  # 68 см


def y(v_from_bottom: float) -> int:
    """Y в пикселях от верха холста для координаты в см от НИЖНЕЙ кромки реза.

    Считаем от низа, потому что физика носителя вертикальная: высота над землёй решает, увидят
    строку или нет, а расстояние от верхнего края не значит ничего.
    """
    return cm(BLEED + TRIM_H - v_from_bottom)


def cap_em(path: Path) -> float:
    """Высота прописной в долях кегля — ЗАМЕРЕННАЯ по шрифту, а не константа из головы."""
    f = ImageFont.truetype(str(path), 1000)
    b = f.getbbox("Н")
    return (b[3] - b[1]) / 1000


def cap_size(path: Path, cap_cm: float) -> ImageFont.FreeTypeFont:
    """Кегль от ФИЗИЧЕСКОЙ высоты прописной. На печати дистанционного чтения размер задаётся
    сантиметрами буквы, а не «на глаз»; ширина потом проверяется отдельно."""
    return font(path, round(cm(cap_cm) / cap_em(path)))


def fit_word(
    path: Path, word: str, max_cap: float, floor_cap: float
) -> ImageFont.FreeTypeFont:
    """Наибольшая высота прописной ≤ max_cap, при которой слово влезает в колонку.

    Падает, а не мельчит молча: если слово не вытягивает `floor_cap`, значит оно длиннее, чем
    носитель позволяет, и лечится это словом, а не кеглем.
    """
    cap = max_cap
    while cap >= floor_cap:
        f = cap_size(path, cap)
        if tracked_width(f, word, f.size * -0.045) <= cm(COL_W):
            return f
        cap -= 0.1
    raise AssertionError(
        f"«{word}» не влезает в {COL_W:.0f} см даже при высоте буквы {floor_cap} см — "
        "нужно другое слово, а не другой кегль"
    )


# ── Содержание ──────────────────────────────────────────────────────────────────────────────
# ИЕРАРХИЯ (owner 2026-08-18): рекламируем ПРИЛОЖЕНИЕ, а рейл — крючок, который останавливает.
# Поэтому наверху марка во всю колонку: она и есть предмет рекламы. Под ней расшифровка, что это
# вообще такое, — без неё логотип на улице ничего не значит. Дальше мега-стек про рейл: он
# отвечает на «а что тут, на этой стойке среди десятка соседних». Внизу плита с QR — расплата.
#
# Блок про рейл и блок про приложение НЕЗАВИСИМЫ и не связаны условием — требование legal-гейта:
# «забери вещь» + «поставь приложение» в одной фразе делают «бесплатно» оспоримым по ст. 5 ФЗ-38.
# Фраза владельца, риск по ст. 5 ФЗ «О рекламе» он принял отдельно и просил не вырезать.
DESCRIPTOR = "Тиндер для твоего гардероба"
# «рейл» заменён «вешалкой» (owner 2026-08-19: «рейл — непонятное слово»). «С ВЕШАЛКИ» длиннее,
# fit_word сам уводит вторую строку к ~6.5 см (замерено: 67.1 при 6.5, колонка 68).
MEGA = ("ЗАБИРАЙ", "С ВЕШАЛКИ")
# Снимает единственный вопрос, который возникает у стойки с бесплатным: «а подвох?»
SUB = "Ничего не нужно взамен"
# «Та же вешалка…» не лезет в плиту ни на 3.4, ни на 3.2 (60.8 при ширине 58) — поэтому «вся».
PLATE_TITLE = "Вся вешалка в телефоне"
QR_HINT = "Наведи камеру"
# Расшифровка уехала СЮДА (owner 2026-08-18), а её место под маркой занял «Тиндер…». В левую
# колонку плиты одной строкой не влезает ни при каком кегле — 33 см против 30 даже на высоте
# буквы 1.5 см, что уже ниже порога читаемости носителя. Поэтому две строки, и разрыв выбран по
# балансу длин: 23.8 + 19.7 против 18.5 + 25.1 у альтернативного.
PLATE_VALUE = ("приложение, где", "отдают даром")
PLATE_FOOT = "swapswap.ru"
# utm_content отличает баннер от буклета и от QR лендинга: иначе неизвестно, что реально сканируют.
URL = "https://swapswap.ru/?utm_source=offline&utm_medium=banner&utm_campaign=kulttorg&utm_content=stand"
# Полный экран телефона, а не вырезанная карточка (owner 2026-08-18): на баннере нужно показать
# ПРИЛОЖЕНИЕ, и статус-бар, шапка «Лента», плашка события и таб-бар делают это за один взгляд.
# Вырезанная карточка читалась просто фотографией вещи, которых на площадке и так полный рейл.
PHONE = "phone-feed.jpg"

MARK_CAP = 10.0  # марка = предмет рекламы, читается с 5 м первой
MEGA_CAPS = (8.2, 7.0)  # оба слова выключены почти в колонку — блок читается единым
DESCRIPTOR_CAP = 3.0
SUB_CAP = 2.6
PLATE_TITLE_CAP = 3.2
QR_HINT_CAP = 2.4
PLATE_FOOT_CAP = 2.0
MARQUEE_H = 8.0  # видимая высота полосы на полотне, без вылета
MARQUEE_CAP = (
    2.2  # мельчили дважды по просьбе владельца; −30% от этого он назвал перебором
)
# Кадр нативный (1170px @3x), поэтому 20 см дают 148 dpi — с запасом к порогу печати 100.
# Первый присланный скрин был ужат до 576px и упирался в 14 см; ограничение было в ИСХОДНИКЕ,
# а не в макете, и снялось пересъёмкой (owner 2026-08-18).
PHONE_W = 20.0
PHONE_TILT = -5.0
# 22, а не 15: телефон в правой колонке высотой 45 см, а левая с QR на 15 см набирала только 32 —
# разница висела пустотой внизу плиты (owner 2026-08-18). Расширять надо было именно QR: он и есть
# конверсионный объект баннера, и крупный код сканируется с большего расстояния.
QR_SIDE = 22.0


def _eyelet_clear(box: tuple[float, float, float, float], what: str) -> None:
    """Проверка, что элемент не заходит в четверть-круги под люверсы.

    Проверяем, а не смотрим глазами: крюк, пробивший букву, виден только на готовом полотне.
    Аргумент — bbox в СМ от края холста.
    """
    corners = (
        (BLEED, BLEED),
        (BLEED + TRIM_W, BLEED),
        (BLEED, BLEED + TRIM_H),
        (BLEED + TRIM_W, BLEED + TRIM_H),
    )
    for cx, cy in corners:
        nx = min(max(cx, box[0]), box[2])
        ny = min(max(cy, box[1]), box[3])
        d = ((nx - cx) ** 2 + (ny - cy) ** 2) ** 0.5
        assert d >= EYELET_R, (
            f"{what} заходит в зону люверса: ближайшая точка в {d:.1f} см от угла "
            f"({cx:.0f},{cy:.0f}) при запрете {EYELET_R:.0f} см"
        )


def _phone(width_cm: float) -> tuple[Image.Image, float]:
    """Скриншот телефона со скруглением и тонкой рамкой-корпусом.

    Рамка нужна, чтобы кадр читался ТЕЛЕФОНОМ, а не просто картинкой экрана: без неё скриншот
    на баннере сливается с макетом и теряет смысл «это приложение».
    """
    shot = Image.open(PHOTOS / PHONE).convert("RGB")
    src_w = (
        shot.width
    )  # ДО ресайза: эффективный dpi считается от исходника, иначе метрика врёт
    w = cm(width_cm)
    h = round(shot.height * w / shot.width)
    shot = shot.resize((w, h), Image.LANCZOS)

    bez = max(2, cm(0.25))  # корпус
    out = Image.new("RGBA", (w + 2 * bez, h + 2 * bez), (0, 0, 0, 0))
    r_out, r_in = cm(1.1), cm(0.9)
    mask = Image.new("L", out.size, 0)
    ImageDraw.Draw(mask).rounded_rectangle(
        (0, 0, out.width - 1, out.height - 1), radius=r_out, fill=255
    )
    body = Image.new("RGBA", out.size, (*INK, 255))
    out.paste(body, (0, 0), mask)

    scr = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    smask = Image.new("L", (w, h), 0)
    ImageDraw.Draw(smask).rounded_rectangle((0, 0, w - 1, h - 1), radius=r_in, fill=255)
    scr.paste(shot, (0, 0), smask)
    out.alpha_composite(scr, (bez, bez))
    return out, src_w / (width_cm / 2.54)


def _qr(side_cm: float) -> Image.Image:
    """QR сплошным ink на surface. Тихая зона входит в картинку (border=4)."""
    q = qrcode.QRCode(error_correction=qrcode.constants.ERROR_CORRECT_M, border=4)
    q.add_data(URL)
    q.make(fit=True)
    im = q.make_image(fill_color=INK, back_color=SURFACE).convert("RGB")
    px = cm(side_cm)
    # NEAREST, а не LANCZOS: модули QR обязаны остаться с резкой кромкой, интерполяция их мылит
    # и роняет уверенность скана.
    return im.resize((px, px), Image.NEAREST), q.version


def render() -> Path:
    base = Image.new("RGBA", (W, H), (*BG, 255))
    d = ImageDraw.Draw(base)

    # ── Маркизы прижаты к самым кромкам и уходят В ВЫЛЕТ (owner 2026-08-18).
    #
    # Я предлагал отступить: полоса идёт во всю ширину, а по углам её пересекают четверть-круги
    # под люверсы, и крюк физически ляжет на буквы. Владелец решил иначе — про крепления знает,
    # решение принято сознательно. Оставляю здесь, чтобы следующий не «чинил» это как баг.
    #
    # `text_cy` обязателен: полоса уходит под нож, её геометрический центр НИЖЕ линии реза, и без
    # явного центра по ВИДИМОЙ части слова сядут со сдвигом.
    band_h = cm(BLEED + MARQUEE_H)
    marquee_band(
        base,
        0,
        band_h,
        ACCENT,
        INK,
        fpx=round(cm(MARQUEE_CAP) / cap_em(UNBOUNDED)),
        gap=cm(0.9),
        text_cy=(cm(BLEED) + band_h) // 2,
    )

    # ── Вордмарк. Не перекрашиваем и не разбираем: ink над accent-deep со сдвигом (brand.py).
    mark = font(UNBOUNDED, round(cm(MARK_CAP) / cap_em(UNBOUNDED)))
    _, _, mark_w, mark_h, _ = mark_metrics(mark)
    assert mark_w <= cm(COL_W), f"вордмарк {mark_w}px шире колонки {cm(COL_W)}px"
    # 170, а не 173: на 173 верхний левый угол локапа оказывался в 9.2 см от угла полотна при
    # запрете 10 — ассерт ниже это и поймал. Четверть-круг кусает по ДИАГОНАЛИ, поэтому боковое
    # поле 6 см само по себе от люверса не спасает.
    mark_top = 162.0
    draw_wordmark(d, mark, cm(COL_X0), y(mark_top))
    _eyelet_clear(
        (
            COL_X0,
            BLEED + TRIM_H - mark_top,
            COL_X0 + mark_w / DPI * 2.54,
            BLEED + TRIM_H - mark_top + mark_h / DPI * 2.54,
        ),
        "вордмарк",
    )

    # Расшифровка под маркой: логотип на улице сам по себе не значит ничего, а задача носителя —
    # прорекламировать ПРИЛОЖЕНИЕ. Строчными и тихо, чтобы не спорить с маркой над ней.
    desc_f = cap_size(GOLOS_MED, DESCRIPTOR_CAP)
    db = desc_f.getbbox(DESCRIPTOR)
    assert db[2] - db[0] <= cm(COL_W), f"«{DESCRIPTOR}» шире колонки"
    d.text((cm(COL_X0), y(135.0) - db[1]), DESCRIPTOR, font=desc_f, fill=MUTED)

    # ── Мега-стек про рейл: отвечает на «что тут, на этой стойке среди соседних».
    tops = (124.0, 112.0)
    for word, cap, top, fill in zip(MEGA, MEGA_CAPS, tops, (INK, ACCENT_DEEP)):
        f = fit_word(UNBOUNDED, word, cap, 6.0)
        b = f.getbbox(word)
        from brand import tracked as _tracked

        _tracked(d, (cm(COL_X0), y(top) - b[1]), word, f, fill, f.size * -0.045)

    # ── Подстрока: правило продукта, читается с 2 метров.
    sub_f = cap_size(GOLOS_BOLD, SUB_CAP)
    sb = sub_f.getbbox(SUB)
    assert sb[2] - sb[0] <= cm(COL_W), f"«{SUB}» шире колонки"
    d.text((cm(COL_X0), y(97.0) - sb[1]), SUB, font=sub_f, fill=INK)

    # ── Плита глубокой розы: блок «что дальше». ОТДЕЛЬНЫЙ от «забирай» — не условие к нему
    # (legal-гейт: слитые в одну фразу «возьми вещь» и «поставь приложение» делают «бесплатно»
    # оспоримым по ст. 5 ФЗ-38).
    #
    # ДВЕ КОЛОНКИ, А НЕ СВОБОДНАЯ УКЛАДКА. В первой версии текст и карточка лежали в одном поле:
    # карточка наехала на строку, а сама строка уехала за плиту, потому что ассерт мерил ширину
    # КОЛОНКИ ПОЛОТНА, а не оставшегося места. Теперь карточка занимает правую колонку, текст —
    # левую, и обе проверяются ассертами.
    p_top, p_bot = 88.0, 24.0
    d.rounded_rectangle(
        (cm(COL_X0), y(p_top), cm(COL_X1), y(p_bot)), radius=cm(4.0), fill=PRIMARY_DEEP
    )
    _eyelet_clear(
        (COL_X0, BLEED + TRIM_H - p_top, COL_X1, BLEED + TRIM_H - p_bot), "плита"
    )

    pad = 5.0
    in_x0, in_x1 = COL_X0 + pad, COL_X1 - pad
    # Габарит наклонённого телефона — из пропорции исходника и угла, а не на глаз.
    shot = Image.open(PHOTOS / PHONE)
    phone_h = PHONE_W * shot.height / shot.width
    ang = math.radians(abs(PHONE_TILT))
    ph_bw = PHONE_W * math.cos(ang) + phone_h * math.sin(ang)
    ph_cx = in_x1 - ph_bw / 2
    left_w = (ph_cx - ph_bw / 2) - in_x0 - 2.0  # 2 см воздуха между колонками
    assert left_w >= QR_SIDE + 1, (
        f"левая колонка {left_w:.1f} см — QR {QR_SIDE} см не влезет"
    )

    # Заголовок плиты — на всю ширину, он над обеими колонками.
    pt_f = cap_size(GOLOS_BOLD, PLATE_TITLE_CAP)
    ptb = pt_f.getbbox(PLATE_TITLE)
    assert ptb[2] - ptb[0] <= cm(in_x1 - in_x0), f"«{PLATE_TITLE}» шире плиты"
    title_top, title_bot = 83.0, 83.0 - PLATE_TITLE_CAP
    d.text((cm(in_x0), y(title_top) - ptb[1]), PLATE_TITLE, font=pt_f, fill=ON_DEEP)

    # QR: центр на 70.5 см полотна = 80.5 см над землёй. Телефон подносят на уровне пояса.
    qr_im, qr_ver = _qr(QR_SIDE)
    m = cm(0.6)
    qx0, qy0 = cm(in_x0), y(71.0)
    d.rounded_rectangle(
        (qx0 - m, qy0 - m, qx0 + qr_im.width + m, qy0 + qr_im.height + m),
        radius=cm(1.0),
        fill=SURFACE,
    )
    base.paste(qr_im, (qx0, qy0))

    # Три строки под QR — все в ЛЕВОЙ колонке, каждая проверена по её ширине.
    rows = (
        (QR_HINT, cap_size(GOLOS_SEMI, QR_HINT_CAP), ON_DEEP_ACCENT, 45.0),
        (PLATE_VALUE[0], cap_size(GOLOS_MED, PLATE_FOOT_CAP), ON_DEEP, 40.0),
        (PLATE_VALUE[1], cap_size(GOLOS_MED, PLATE_FOOT_CAP), ON_DEEP, 36.5),
        (PLATE_FOOT, cap_size(GOLOS_MED, PLATE_FOOT_CAP), ON_DEEP_MUTED, 31.5),
    )
    for text, f, fill, top in rows:
        b = f.getbbox(text)
        assert b[2] - b[0] <= cm(left_w), (
            f"«{text}» ({(b[2] - b[0]) / DPI * 2.54:.1f} см) не влезает в левую колонку "
            f"плиты ({left_w:.1f} см) — справа телефон"
        )
        d.text((cm(in_x0), y(top) - b[1]), text, font=f, fill=fill)

    # Телефон целиком — за один взгляд видно, что это приложение, а не ещё одно фото вещи.
    phone_im, eff_dpi = _phone(PHONE_W)
    pbox = place(base, phone_im, PHONE_TILT, cm(ph_cx), y(52.0))
    assert pbox[0] >= cm(in_x0 + left_w), "телефон залез в текстовую колонку плиты"
    assert pbox[1] >= y(p_top) and pbox[3] <= y(p_bot), (
        "телефон вылез за плиту по вертикали"
    )
    # Заголовок идёт на ВСЮ ширину плиты, то есть заходит и в правую колонку — телефон обязан
    # начинаться ниже него. Без этой проверки карточка в прошлой версии накрыла заголовок.
    assert pbox[1] >= y(title_bot), "телефон накрывает заголовок плиты"

    # ── Маркиза внизу, НЕ в край: у кромки её пробьёт крюк люверса.
    marquee_band(
        base,
        H - band_h,
        band_h,
        ACCENT,
        INK,
        fpx=round(cm(MARQUEE_CAP) / cap_em(UNBOUNDED)),
        gap=cm(0.9),
        text_cy=H - band_h + (band_h - cm(BLEED)) // 2,
    )

    OUT.mkdir(exist_ok=True)
    path = OUT / f"banner-kulttorg-zabiray-{int(TRIM_W)}x{int(TRIM_H)}cm-{DPI}dpi.png"
    icc = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()
    base.convert("RGB").save(path, dpi=(DPI, DPI), icc_profile=icc)
    print(f"холст {W}×{H} px ({W * H / 1e6:.1f} Мпикс) · QR версия {qr_ver}")
    print(f"телефон {shot.width}px → {PHONE_W:.0f} см = {eff_dpi:.0f} эффективных dpi")
    # Правило печати: растровая вставка не тоньше 100 dpi на носителе. Падаем, а не печатаем мыло.
    assert eff_dpi >= 100, (
        f"телефон {eff_dpi:.0f} dpi при печати — ниже порога 100. Переснять экран в большем "
        "разрешении или уменьшить PHONE_W"
    )
    return path


def previews(src: Path) -> None:
    """«Как видно с дистанции» — симуляция угловой разрешающей способности глаза.

    Ужимаем 80 см до числа пикселей, которое глаз реально различает с 5 и с 2 метров, и
    возвращаем обратно. Пятисекундная проверка вместо спора «читается или нет».
    """
    im = Image.open(src)
    for dist_m, px_w in ((5, 550), (2, 1375)):
        small = im.resize((px_w, round(im.height * px_w / im.width)), Image.LANCZOS)
        small.resize(
            (900, round(small.height * 900 / small.width)), Image.NEAREST
        ).save(src.with_name(f"{src.stem}-с-{dist_m}м.png"))


if __name__ == "__main__":
    p = render()
    previews(p)
    print(f"✓ {p.relative_to(HERE)}  ({p.stat().st_size // 1024} КБ)")
