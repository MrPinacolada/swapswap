"""Баннер SWAP 80×180 см на стойку-«паук» — концепт «ЦЕННИК ВО ВЕСЬ РОСТ» (owner 2026-08-19).

    cd marketing && ../backend/.venv/bin/python banner.py

ПОЧЕМУ ЦЕННИК, А НЕ ПЛАКАТ. Типографический макет («ЗАБИРАЙ С РЕЙЛА» + плита с QR) владелец
отверг дважды: плакат-инфографика без единой вещи, четыре конкурирующих блока, композиция
«большой капс + плита + QR», которую делают все. Новый концепт выбран конкурсом из пяти
направлений (объект / гигантская свайп-карточка / телефон-герой / слово с характером /
drenched-роза) с тремя независимыми судьями: «прохожая» дала ценнику 9/10 — силуэт бирки
опознаётся ДО чтения, с 10 м, поверх голов; «0 ₽» довершает мысль за долю секунды. Оба
карточных концепта убиты по делу: пилюля «ДАРОМ» на карточке приложения — ложное утверждение
(в приложении баллы), телефон-скрин — скелет отвергнутого макета.

ВЕСЬ БАННЕР — ОДИН ОБЪЕКТ: магазинная бирка на верёвочке, увеличенная в ~40 раз, на глубокой
розе (drenched). Верёвочка обрезана верхним краем — бирка «висит» на том, что за кадром, то
есть на реальном рейле рядом. Перфорация бирки — не декор: это ФИЗИЧЕСКИЙ разделитель двух
юридически независимых блоков (см. ниже). QR стоит на месте штрихкода настоящего ценника.

ЭТО ВЫВЕСКА, А НЕ АНОНС: человек уже стоит на площадке. Адрес и дата выброшены, часы — одной
мелкой строкой в шапке бирки.

ГЕОМЕТРИЯ ДИКТУЕТСЯ КРЕПЛЕНИЕМ. «Паук» держит полотно четырьмя крючками через люверсы по
углам, кромка загибается 2–3 см → безопасное поле 6 см, четверть-круги 10 см у углов свободны.
Нижние ~40 см — уровень колена (стойка, коробки): там только пустой корешок бирки и тихие
✕/♥ — продуктовая ДНК SWAP в зоне, где смыслу всё равно не выжить (пересадка от бренд-судьи:
без них объект «любой маркетплейс»).

ЮРИДИЧЕСКОЕ, НЕ КОСМЕТИЧЕСКОЕ (legal-гейт 2026-08-18, унаследовано; content-marketer-гейт
2026-08-19 — approve): пишем «даром», не «обмен» (ст. 572 vs 571 ГК). Блок рейла (выше
перфорации) и блок приложения (ниже) НЕЗАВИСИМЫ: ни одной фразы-условия «возьми и установи» —
иначе «бесплатно» перестаёт быть безусловным по ст. 5 ФЗ-38. «0 ₽» правдиво: вещи с рейла
отдаются безусловно. «рядом с домом» — разрешённая формулировка (запрет «сосед*» — owner
2026-08-13). Фраза корешка «приложение, где вещи отдают даром» описывает отдающую сторону —
отдают действительно даром, обещания «получишь бесплатно» нет.

ПЕЧАТНЫЙ ПРОТОКОЛ (пересадка от производственного судьи, отдать печатнику словами):
1) #9b3a57 — заливка на ВЕСЬ формат, а не фон под картинкой: обязательный выкрас 20×20 см
   до тиража, печать в один рулон и одну смену, режим high-quality/multi-pass — большая
   ровная плашка покажет любые полосы головы. Роза у края CMYK-охвата: перцепционный рендер.
2) Матовая ламинация — фестиваль до 19:00, вечернее солнце бьёт вдоль набережной.
3) Загиб кромки не более 3 см: дальше начинается лицо бирки.
Тени объекта — ПЛОСКИЕ (сдвиг без блюра): градиент на плашке полосит, плоская тень печатается
плашкой же.
"""

from __future__ import annotations

from pathlib import Path

import qrcode
from brand import (
    ACCENT,
    WHITE,
    ACCENT_DEEP,
    ACCENT_TINT,
    BG,
    GOLOS_BOLD,
    GOLOS_MED,
    GOLOS_SEMI,
    INK,
    LINE,
    MUTED,
    ON_DEEP,
    PRIMARY_DEEP,
    SURFACE,
    UNBOUNDED,
    card_from_shot,
    draw_wordmark,
    find_card,
    font,
    mark_metrics,
    tracked,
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
EYELET_R = 10.0  # четверть-круг в каждом углу: люверс + карабин + волна ткани у угла
STAND_LIFT = 10.0  # на сколько «паук» поднимает нижнюю кромку над землёй


def cm(v: float) -> int:
    return round(v / 2.54 * DPI)


W, H = cm(TRIM_W + 2 * BLEED), cm(TRIM_H + 2 * BLEED)


def yt(v: float) -> int:
    """Y в пикселях от верха холста для координаты в см от ВЕРХНЕЙ кромки реза.

    Концепт размечен от верха (силуэт бирки строится сверху вниз), а высоты над землёй,
    которые решают читаемость, проверяются отдельными ассертами через `above_ground`.
    """
    return cm(BLEED + v)


def above_ground(y_trim: float) -> float:
    """Высота точки над землёй в см: от нижней кромки реза + подъём «паука»."""
    return (TRIM_H - y_trim) + STAND_LIFT


def cap_em(path: Path) -> float:
    """Высота прописной в долях кегля — ЗАМЕРЕННАЯ по шрифту, а не константа из головы."""
    f = ImageFont.truetype(str(path), 1000)
    b = f.getbbox("Н")
    return (b[3] - b[1]) / 1000


def cap_size(path: Path, cap_cm: float) -> ImageFont.FreeTypeFont:
    """Кегль от ФИЗИЧЕСКОЙ высоты прописной: на дистанционном чтении размер задаётся
    сантиметрами буквы, ширина потом проверяется отдельно."""
    return font(path, round(cm(cap_cm) / cap_em(path)))


def _eyelet_clear(box: tuple[float, float, float, float], what: str) -> None:
    """Элемент не заходит в четверть-круги под люверсы. Bbox в СМ от края холста.

    Проверяем, а не смотрим глазами: крюк, пробивший букву, виден только на готовом полотне.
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


# ── Содержание ──────────────────────────────────────────────────────────────────────────────
# Текст читается как НАСТОЯЩИЙ ценник сверху вниз: магазин → наименование → цена → и реплика,
# снимающая единственный вопрос у бесплатного («а подвох?»). Реплики — пересадка из концепта
# «Правда можно» по вердикту прохожей: у ценника не было своей шутки, а «— Совсем-совсем?» —
# готовая фраза для пересказа подруге. Ответ набран ACCENT_DEEP: голос, дающий разрешение,
# отделён цветом от служебного ink (пересадка от бренд-судьи).
TAG_HEADER = (
    "СЕГОДНЯ ДО 19:00"  # марка здесь не живёт: вордмарк стоит в корешке, один раз
)
TAG_NAME = "Цена одежды на этой вешалке"  # «рейл» → «вешалка» (owner 2026-08-19)
PRICE = ("0", "₽")  # цифра ink, знак рубля accent-deep — цена и есть герой
ASK = "— Совсем-совсем?"
ANSWER = "— Бери. Правда даром."
# Корешок ниже перфорации — независимый блок про приложение (см. юр-блок в докстринге).
# Марка — НАСТОЯЩИЙ двухстрочный вордмарк SWAP/SWAP с лендинга (owner 2026-08-19: «лого должно
# быть как на лендосе, а не просто текст»), рисуется draw_wordmark, не перекрашивается.
APP_LINES = ("приложение, где", "вещи отдают даром", "рядом с домом")
FOOT = "swapswap.ru"
# utm_content отличает баннер от буклета и от QR лендинга: иначе неизвестно, что сканируют.
URL = "https://swapswap.ru/?utm_source=offline&utm_medium=banner&utm_campaign=kulttorg&utm_content=stand"
# Настоящие карточки ленты, вырезанные из симуляторных скринов (owner 2026-08-19: «нормальную
# карточку из скринов… веером»). Пальто — герой: терракота рифмуется с розой полотна, кадр
# чистый, «пальто даром» — самый сильный оффер из отснятых вещей. Видимые «14 баллов» честно
# показывают экономику приложения — карточки стоят НИЖЕ перфорации, в блоке приложения, и с
# «0 ₽» рейла не спорят. Сзади веером — свитер и юбка: светлые, не спорят с героем.
CARD_SHOT = "feed-shots/feed-card-coat.png"
FAN_SHOTS = ("feed-shots/feed-card-sweater.png", "feed-shots/feed-card-dress.png")
CARD_W = 27.0  # герой; 1097 px исходника → 103 dpi, у порога, крупнее нельзя
FAN_W = 26.0
FAN_TILT = 10.0
# Кнопки деки — КАК В МОБИЛКЕ, из первоисточника (owner 2026-08-19 «сердечко и крестик не
# как в апке»): стили сняты из SwipeDeck.tsx (skipBtn 62pt surface + рамка 1.5pt line,
# takeBtn 68pt accent; ряд центрован, gap 96pt; кнопки седлают нижнюю кромку карточки),
# а глифы рендерятся из ТОГО ЖЕ Ionicons.ttf, что грузит приложение, — close 28pt ink,
# heart 30pt white. Не перерисовка по памяти, а те же байты шрифта.
IONICONS = (
    HERE.parent
    / "mobile/node_modules/@expo/vector-icons/build/vendor/react-native-vector-icons/Fonts/Ionicons.ttf"
)
ION_CLOSE, ION_HEART = "\uf24a", "\uf36a"  # glyphmaps/Ionicons.json
# (сдвиг центра от центра карточки в pt, диаметр pt, глиф, кегль глифа pt, заливка, цвет глифа, рамка?)
BTN_SPECS = (
    (-(96 + 62) / 2, 62, ION_CLOSE, 28, "pass"),
    ((96 + 68) / 2, 68, ION_HEART, 30, "take"),
)
PT_PX = 3  # скрин и карточка приложения — @3x

# Кегли: высоты прописной в см. Слои дистанции: «0 ₽» — 10 м; реплики — 2–3 м; корешок — 1–2 м
# (человек уже подошёл сканировать). Все ширины замерены по реальным шрифтам и защищены
# ассертами ниже — «Бери. Правда даром.» на 3.8 см давал 62.5 из 68, поэтому 3.6.
HEADER_CAP = 2.2
NAME_CAP = (
    2.8  # «…на этой вешалке» на 3.0 см — 65.5 при доступных 64, поэтому 2.8 (61.0)
)
PRICE_CAP = (
    20.0  # «0 ₽» = 52.1 см ширины; 22 см съедали место, нужное QR (подъём до 100+ см)
)
ASK_CAP = 2.8
ANSWER_CAP = 3.6
WORDMARK_CAP = 4.0  # высота прописной одной строки локапа
APP_CAP = (
    2.4  # «вещи отдают даром» на 2.6 см — 36.6 из 37 см колонки; 2.4 даёт честный запас
)
FOOT_CAP = 2.0
# 23.4, а не 20: у картинки QR тихая зона УЖЕ внутри (border=4 модуля ≈ 1.9 см на сторону),
# и внешние 2 см площадки её дублировали — владелец: «паддинги слишком большие». Теперь код
# почти заполняет площадку, зона стандарта соблюдена внутренним бордером.
QR_SIDE = 23.4

# ── Геометрия бирки (см от кромок реза; y — от ВЕРХА) ───────────────────────────────────────
TAG_X0, TAG_X1 = 6.0, 74.0  # корпус во всю безопасную колонку
TAG_TOP_X0, TAG_TOP_X1 = 26.0, 54.0  # узкая верхняя кромка
TAG_TOP_Y = 3.0
SHOULDER_Y = 22.0  # плечи-скосы ≈45° — они и делают силуэт «биркой» с 10 метров
TAG_BOT_Y = 168.0
TAG_R = 6.0  # скругление нижних углов
SHADOW_DX = 1.3  # плоская тень: сдвиг без блюра (градиенты полосят на плашке)
EYELET_C = (40.0, 12.0)  # люверс бирки
EYELET_HOLE_D = 5.2
EYELET_RING_D = 7.2
PERF_Y = 73.5  # линия перфорации = юридическая граница блоков


def _tag_mask() -> Image.Image:
    """Силуэт бирки одним 8-битным слоем: верхняя кромка, плечи, корпус.

    Маска, а не последовательность фигур на холсте: тень — ТА ЖЕ фигура со сдвигом, и рисовать
    её второй раз по частям значит однажды разъехаться на полпикселя по краю плеча.
    """
    mask = Image.new("L", (W, H), 0)
    d = ImageDraw.Draw(mask)
    # Верхняя кромка со скруглением — заходит ниже, полигон плеч её накрывает.
    d.rounded_rectangle(
        (cm(BLEED + TAG_TOP_X0), yt(TAG_TOP_Y), cm(BLEED + TAG_TOP_X1), yt(10.0)),
        radius=cm(1.5),
        fill=255,
    )
    d.polygon(
        [
            (cm(BLEED + TAG_TOP_X0), yt(TAG_TOP_Y)),
            (cm(BLEED + TAG_TOP_X1), yt(TAG_TOP_Y)),
            (cm(BLEED + TAG_X1), yt(SHOULDER_Y)),
            (cm(BLEED + TAG_X0), yt(SHOULDER_Y)),
        ],
        fill=255,
    )
    # Скруглены только нижние углы: верхние примыкают к плечам встык, скругление там
    # оставило бы выемки под скосами.
    d.rounded_rectangle(
        (cm(BLEED + TAG_X0), yt(SHOULDER_Y), cm(BLEED + TAG_X1), yt(TAG_BOT_Y)),
        radius=cm(TAG_R),
        corners=(False, False, True, True),
        fill=255,
    )
    return mask


def _qr(side_cm: float) -> tuple[Image.Image, int]:
    """QR сплошным ink на surface. Тихая зона входит в картинку (border=4)."""
    q = qrcode.QRCode(error_correction=qrcode.constants.ERROR_CORRECT_M, border=4)
    q.add_data(URL)
    q.make(fit=True)
    im = q.make_image(fill_color=INK, back_color=SURFACE).convert("RGB")
    px = cm(side_cm)
    # NEAREST, а не LANCZOS: модули QR обязаны остаться с резкой кромкой, интерполяция мылит
    # их и роняет уверенность скана.
    return im.resize((px, px), Image.NEAREST), q.version


def render() -> Path:
    base = Image.new("RGBA", (W, H), (*PRIMARY_DEEP, 255))

    # ── Объект: плоская тень, потом сама бирка тем же силуэтом.
    mask = _tag_mask()
    shadow = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    shadow.paste(Image.new("RGBA", (W, H), (*ACCENT_DEEP, 255)), (0, 0), mask)
    base.alpha_composite(shadow, (cm(SHADOW_DX), cm(SHADOW_DX)))
    paper = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    paper.paste(Image.new("RGBA", (W, H), (*BG, 255)), (0, 0), mask)
    base.alpha_composite(paper)

    # Корешок: тон отрывной части чуть глубже бумаги. Режем той же маской, чтобы у нижних
    # скруглённых углов тон не вылез за бирку.
    stub = Image.new("L", (W, H), 0)
    ImageDraw.Draw(stub).rectangle(
        (cm(BLEED + TAG_X0), yt(PERF_Y), cm(BLEED + TAG_X1), yt(TAG_BOT_Y)), fill=255
    )
    stub.paste(0, (0, 0), Image.eval(mask, lambda p: 255 - p))
    base.paste(Image.new("RGB", (W, H), ACCENT_TINT), (0, 0), stub)
    d = ImageDraw.Draw(base)

    # ── Верёвочка: V сходится в люверсе, обрезана верхним краем — бирка висит на том,
    # что ЗА кадром, то есть на реальном рейле рядом со стойкой.
    ecx, ecy = cm(BLEED + EYELET_C[0]), yt(EYELET_C[1])
    for x_top in (31.5, 48.5):
        d.line((cm(BLEED + x_top), 0, ecx, ecy), fill=ON_DEEP, width=cm(1.2))
    ring, hole = cm(EYELET_RING_D / 2), cm(EYELET_HOLE_D / 2)
    d.ellipse((ecx - ring, ecy - ring, ecx + ring, ecy + ring), fill=ACCENT)
    d.ellipse((ecx - hole, ecy - hole, ecx + hole, ecy + hole), fill=PRIMARY_DEEP)
    _eyelet_clear(
        (29.5, 0.0, 50.5, BLEED + EYELET_C[1] + EYELET_RING_D / 2), "верёвочка и люверс"
    )

    def paper_width_at(y_top: float) -> float:
        """Ширина бумаги бирки на глубине y: в зоне плеч колонка сужается к верхней кромке."""
        if y_top >= SHOULDER_Y:
            return TAG_X1 - TAG_X0
        t = (y_top - TAG_TOP_Y) / (SHOULDER_Y - TAG_TOP_Y)
        return (TAG_TOP_X1 - TAG_TOP_X0) + t * (
            (TAG_X1 - TAG_X0) - (TAG_TOP_X1 - TAG_TOP_X0)
        )

    def centered(
        text: str,
        f: ImageFont.FreeTypeFont,
        y_top: float,
        fill: tuple[int, int, int],
        *,
        track: float = 0.0,
    ) -> None:
        b = f.getbbox(text)
        width = tracked_width(f, text, track) if track else b[2] - b[0]
        avail = paper_width_at(y_top) - 4.0  # по 2 см полей до края бумаги
        assert width <= cm(avail), (
            f"«{text}» ({width / DPI * 2.54:.1f} см) шире бумаги бирки на глубине "
            f"{y_top:.0f} см ({avail:.1f} см)"
        )
        x = (W - width) // 2
        if track:
            tracked(d, (x, yt(y_top) - b[1]), text, f, fill, track)
        else:
            d.text((x, yt(y_top) - b[1]), text, font=f, fill=fill)

    # ── Шапка бирки: «магазин» и часы одной тихой строкой (вывеска, а не анонс).
    hf = cap_size(GOLOS_MED, HEADER_CAP)
    centered(TAG_HEADER, hf, 18.4, MUTED, track=hf.size * 0.12)
    d.line(
        (cm(BLEED + 12), yt(24.5), cm(BLEED + 68), yt(24.5)), fill=LINE, width=cm(0.15)
    )

    # ── Наименование товара.
    centered(TAG_NAME, cap_size(GOLOS_SEMI, NAME_CAP), 28.5, INK)

    # ── Цена — герой. Единственный элемент, работающий с 10 м поверх голов: центр знака
    # на ~134 см над землёй. Цифра ink, рубль accent-deep — двухцветность вордмарка.
    # Зазор между знаками задан руками: штатный пробел Unbounded на этом кегле разваливает
    # локап на две отдельные фигуры, а цена должна читаться одним объектом.
    pf = cap_size(UNBOUNDED, PRICE_CAP)
    b0, br = pf.getbbox(PRICE[0]), pf.getbbox(PRICE[1])
    gap_px = cm(3.0)
    p_w = (b0[2] - b0[0]) + gap_px + (br[2] - br[0])
    assert p_w <= cm(paper_width_at(36.0) - 4.0), "«0 ₽» шире бумаги бирки"
    px0 = (W - p_w) // 2
    d.text((px0 - b0[0], yt(36.0) - b0[1]), PRICE[0], font=pf, fill=INK)
    d.text(
        (px0 + (b0[2] - b0[0]) + gap_px - br[0], yt(36.0) - b0[1]),
        PRICE[1],
        font=pf,
        fill=ACCENT_DEEP,
    )
    _eyelet_clear((BLEED + 12, BLEED + 36, BLEED + 68, BLEED + 56), "цена")

    # ── Реплики: вопрос тихим muted, ответ — accent-deep, голос разрешения.
    centered(ASK, cap_size(GOLOS_MED, ASK_CAP), 59.5, MUTED)
    centered(ANSWER, cap_size(GOLOS_BOLD, ANSWER_CAP), 64.8, ACCENT_DEEP)

    # ── Перфорация: штрих и две полукруглые вырубки по краям — как у настоящей бирки.
    # Она же — юридическая граница: выше рейл, ниже приложение, блоки независимы.
    dash_w, dash, gap = cm(0.5), cm(2.4), cm(1.6)
    x = cm(BLEED + TAG_X0)
    x_end = cm(BLEED + TAG_X1)
    py = yt(PERF_Y)
    while x < x_end:
        d.line((x, py, min(x + dash, x_end), py), fill=ACCENT, width=dash_w)
        x += dash + gap
    notch = cm(2.2)
    for nx in (TAG_X0, TAG_X1):
        d.ellipse(
            (cm(BLEED + nx) - notch, py - notch, cm(BLEED + nx) + notch, py + notch),
            fill=PRIMARY_DEEP,
        )

    # ── Корешок, левая колонка: QR на месте штрихкода. Центр кода на ~102 см над землёй
    # (пересадка от drenched-судьи: в исходном концепте он стоял на нижней границе зоны
    # сканирования; цена подъёма — 2 см высоты «0 ₽»).
    qr_im, qr_ver = _qr(QR_SIDE)
    d.rounded_rectangle(
        (cm(BLEED + 8.0), yt(75.5), cm(BLEED + 32.0), yt(99.5)),
        radius=cm(1.0),
        fill=SURFACE,
    )
    qr_y = 75.5 + (24.0 - QR_SIDE) / 2
    base.paste(qr_im, (cm(BLEED + 8.0 + (24.0 - QR_SIDE) / 2), yt(qr_y)))
    qr_center_h = above_ground(qr_y + QR_SIDE / 2)
    assert 90 <= qr_center_h <= 150, (
        f"центр QR на {qr_center_h:.0f} см — вне зоны сканирования"
    )

    # По оси площадки QR, а не по левому краю (owner 2026-08-19: «как будто не по центру»).
    foot_f = cap_size(GOLOS_MED, FOOT_CAP)
    fb = foot_f.getbbox(FOOT)
    d.text(
        (cm(BLEED + 20.0) - (fb[2] - fb[0]) // 2 - fb[0], yt(101.5) - fb[1]),
        FOOT,
        font=foot_f,
        fill=MUTED,
    )

    # ── Корешок, правая колонка: что это за приложение. Читается вплотную, когда человек
    # уже подошёл к QR.
    col_x, col_w = 34.0, (TAG_X1 - 3.0) - 34.0
    mf = cap_size(UNBOUNDED, WORDMARK_CAP)
    _, _, mark_w, mark_h, _ = mark_metrics(mf)
    assert mark_w <= cm(col_w), "вордмарк шире колонки корешка"
    draw_wordmark(d, mf, cm(BLEED + col_x), yt(77.5))
    mark_h_cm = mark_h / DPI * 2.54
    af = cap_size(GOLOS_SEMI, APP_CAP)
    lines_y0 = 77.5 + mark_h_cm + 1.8
    for i, line in enumerate(APP_LINES):
        b = af.getbbox(line)
        assert b[2] - b[0] <= cm(col_w), (
            f"«{line}» ({(b[2] - b[0]) / DPI * 2.54:.1f} см) шире колонки корешка "
            f"({col_w:.1f} см)"
        )
        d.text(
            (cm(BLEED + col_x), yt(lines_y0 + i * 3.9) - b[1]), line, font=af, fill=INK
        )
    assert lines_y0 + 2 * 3.9 + APP_CAP <= 104.0, "колонка корешка наехала на зону фото"

    # ── Настоящие карточки ленты веером: эмоция + продуктовая ДНК одним объектом. Не
    # render_card (упрощённая копия), а вырезки из скринов — с «Примерить», автором, размером
    # и состоянием (см. пояснение у card_from_shot в brand.py: «прям как в апке»).
    def flat_place(
        layer: Image.Image, angle: float, cx_cm: float, cy_cm: float
    ) -> None:
        """Слой с наклоном и ПЛОСКОЙ тенью — та же грамматика, что у самой бирки: сдвиг без
        блюра, потому что градиент на плашке полосит (печатный протокол в докстринге)."""
        rot = (
            layer.rotate(angle, expand=True, resample=Image.BICUBIC) if angle else layer
        )
        x = cm(BLEED + cx_cm) - rot.width // 2
        y = yt(cy_cm) - rot.height // 2
        sh = Image.new("RGBA", rot.size, (0, 0, 0, 0))
        sh.paste(
            Image.new("RGBA", rot.size, (*ACCENT, 255)), (0, 0), rot.getchannel("A")
        )
        base.alpha_composite(sh, (x + cm(0.9), y + cm(0.9)))
        base.alpha_composite(rot, (x, y))

    for shot_name, w_cm in ((CARD_SHOT, CARD_W), *((f, FAN_W) for f in FAN_SHOTS)):
        shot = Image.open(PHOTOS / shot_name)
        sl, st, sr, sb = find_card(shot)
        eff_dpi = (sr - sl) / (w_cm / 2.54)
        assert eff_dpi >= 100, (
            f"{shot_name}: {eff_dpi:.0f} dpi при печати — ниже порога 100"
        )

    card = card_from_shot(PHOTOS / CARD_SHOT, cm(CARD_W))
    card_h = card.height / DPI * 2.54
    card_cx, card_cy = TRIM_W / 2, 105.0 + card_h / 2
    card_bottom = 105.0 + card_h

    # Веер: задние карточки развёрнуты в стороны и чуть опущены, рисуются раньше героя.
    fan_l = card_from_shot(PHOTOS / FAN_SHOTS[0], cm(FAN_W))
    fan_r = card_from_shot(PHOTOS / FAN_SHOTS[1], cm(FAN_W))
    fan_cy = card_cy + 1.2
    flat_place(fan_l, FAN_TILT, card_cx - 6.5, fan_cy)
    flat_place(fan_r, -FAN_TILT, card_cx + 6.5, fan_cy)
    flat_place(card, 0.0, card_cx, card_cy)
    # Габарит веера: задняя карточка под углом даёт полуширину bbox 16.3 см + вынос 6.5.
    fan_half = 6.5 + (FAN_W * 0.985 + FAN_W * 1.543 * 0.174) / 2
    _eyelet_clear(
        (
            BLEED + card_cx - fan_half,
            BLEED + 105.0,
            BLEED + card_cx + fan_half,
            BLEED + card_bottom + 3.0,
        ),
        "веер карточек",
    )

    # Кнопки деки — поверх нижней кромки героя, половиной на карточке, как в приложении.
    d = ImageDraw.Draw(base)
    # Без теней-подложек (owner 2026-08-19: сливались с тенью героя в перемычку).
    # Масштаб: 1pt приложения = 3px скрина, карточка в скрине 1097px = CARD_W см.
    pt_cm = PT_PX * CARD_W / 1097
    for off_pt, d_pt, glyph, glyph_pt, kind in BTN_SPECS:
        bcx = cm(BLEED + card_cx + off_pt * pt_cm)
        bcy = yt(card_bottom)
        r = cm(d_pt * pt_cm / 2)
        if kind == "pass":
            d.ellipse(
                (bcx - r, bcy - r, bcx + r, bcy + r),
                fill=SURFACE,
                outline=LINE,
                width=max(2, cm(1.5 * pt_cm)),
            )
            fill = INK
        else:
            d.ellipse((bcx - r, bcy - r, bcx + r, bcy + r), fill=ACCENT)
            fill = WHITE
        gf = font(IONICONS, cm(glyph_pt * pt_cm))
        gb = gf.getbbox(glyph)
        d.text(
            (bcx - (gb[2] - gb[0]) // 2 - gb[0], bcy - (gb[3] - gb[1]) // 2 - gb[1]),
            glyph,
            font=gf,
            fill=fill,
        )

    # Подошва героя и кнопки уходят за линию колена (140 см полотна) — решение владельца
    # 2026-08-19 («карточку больше, веером, кнопки как в мобилке»): стойка его, что стоит у
    # основания — он знает. Конверсионные элементы (QR, адрес) остаются выше, это проверяем.
    assert card_bottom + 68 * PT_PX * CARD_W / 1097 / 2 <= 153.0, (
        "кнопки деки уехали к нижней кромке бирки"
    )

    # Самый нижний смысловой элемент — swapswap.ru: подошва строки на 76.5 см полотна,
    # то есть 86.5 см над землёй. Всё ниже — декор.
    assert above_ground(103.5) >= 40 + STAND_LIFT, (
        "смысловой элемент упал в зону колена"
    )

    OUT.mkdir(exist_ok=True)
    path = OUT / f"banner-kulttorg-{int(TRIM_W)}x{int(TRIM_H)}cm-{DPI}dpi.png"
    icc = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()
    base.convert("RGB").save(path, dpi=(DPI, DPI), icc_profile=icc)
    print(f"холст {W}×{H} px ({W * H / 1e6:.1f} Мпикс) · QR версия {qr_ver}")
    print(
        f"карточка-герой → {CARD_W:.0f} см, веер ×{len(FAN_SHOTS)}, кнопки деки на кромке"
    )
    print(
        f"центр QR: {qr_center_h:.0f} см над землёй · центр «0 ₽»: {above_ground(46.0):.0f} см"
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
