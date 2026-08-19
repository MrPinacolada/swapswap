"""Баннер SWAP 80×180 см на стойку-«паук» — УНИВЕРСАЛЬНЫЙ, для любого офлайн-эвента.

    cd marketing && ../backend/.venv/bin/python banner_universal.py

ЗАЧЕМ ТРЕТИЙ. Пара banner.py («ценник 0 ₽») и banner_zabiray.py («ЗАБИРАЙ С ВЕШАЛКИ») сделана
под КультТорг и говорит про вешалку, которая стоит РЯДОМ с полотном. Владелец решил
(2026-08-19): нужен многоразовый баннер под ВСЕ офлайн-мероприятия — без даты, без названия
эвента, без обещаний про конкретную стойку. Рекламирует только ПРИЛОЖЕНИЕ, печатается один раз.

ДИЗАЙН = ГРАММАТИКА banner_zabiray.py, ЭТО РЕШЕНИЕ ВЛАДЕЛЬЦА (2026-08-19): первая версия
повторяла раскладку его макета-референса (герой строчными + сетка фич 2×2 на светлом фоне) и
была отвергнута — «по дизайну смотри на баннеры КультТорга, они норм». Отсюда всё унаследовано:
маркизы по кромкам, вордмарк во всю колонку, Unbounded-стек ink/accent, глубокая плита с
QR-колонкой. Со скрина владельца берётся только ВОРДИНГ.

ВОРДИНГ — ЗАФИКСИРОВАН ВЛАДЕЛЬЦЕМ (2026-08-19, скрин = герой лендинга + четыре фичи).
Не переформулировать. Замечания записаны и приняты владельцем осознанно:
  · «для обмена одеждой» и «Меняйся за баллы» — юридически продукт дарение (ст. 572 ГК),
    слово «обмен» тянет ст. 571; на КультТорг-паре его вычистили, здесь владелец оставил.
  · «Денег внутри нет» — правда сегодня, но касса примерок (D-55) собрана и ждёт включения;
    когда BILLING_ENABLED станет true, напечатанное утверждение устареет.
  · «в Казани» — баннер многоразовый по ЭВЕНТАМ, но городом привязан к Казани.

ЧТО ИЗ zabiray СЮДА НЕ ПЕРЕЕХАЛО И ПОЧЕМУ:
  · Телефон-скриншот: в кадре phone-feed.jpg видна плашка «SWAP на КультТорге · 22 августа» —
    кадр одноразовый. Его колонку заняли четыре фичи из вординга владельца.
  · Второй QR (Telegram-канал был в референсе владельца) — владелец решил (2026-08-19):
    «только один, на сайт». Конверсионный объект баннера один.
  · «Тиндер для твоего гардероба» — дескриптором стала строка со скрина («Бесплатное
    приложение…»); двух дескрипторов носитель не выдерживает.

ГЕОМЕТРИЯ ДИКТУЕТСЯ КРЕПЛЕНИЕМ (унаследовано): «паук» держит полотно четырьмя крючками через
люверсы по углам, кромка загибается и сваривается на 2–3 см → безопасное поле 6 см,
четверть-круги 10 см у углов свободны (ассерт, а не глаза). Маркиза ТОЛЬКО снизу (owner
2026-08-19): верхняя спорила со стеком за кромку; нижняя прижата к кромке и уходит в вылет —
решение владельца из zabiray (про крюки он знает), не «чинить».

СЛОИ ПО ДИСТАНЦИИ ЧТЕНИЯ (кегль = высота прописной в см, не «на глаз»):
  5 м — вертикальный стек «ЗАБЕРИ, / ЧТО ПОНРАВИТСЯ / ОТДАЙ, / ЧТО НЕ НОСИШЬ» НА САМОМ
        ВЕРХУ (глаголы 6.8, придаточные fit ~4.4; Unbounded капсом чудовищно широкий,
        ~1.01 em/глиф — полные фразы одной строкой не вытягивают). Марка — вдвое меньше
        zabiray и стоит ПОД стеком: имя пока никому не знакомо, продаёт оффер.
  2 м — дескриптор «Бесплатное приложение…» + заголовки фич в плите.
  вплотную — подписи фич, QR-блок. QR 24 см (больше 22 у zabiray: второго объекта в левой
        колонке нет, а крупный код сканится с большего расстояния).
"""

from __future__ import annotations

from pathlib import Path

import qrcode
from brand import (
    ACCENT,
    ACCENT_DEEP,
    BG,
    GOLOS_BOLD,
    GOLOS_MED,
    GOLOS_SEMI,
    INK,
    MUTED,
    ON_DEEP,
    ON_DEEP_ACCENT,
    ON_DEEP_MUTED,
    PRIMARY_DEEP,
    SURFACE,
    UNBOUNDED,
    CARD_R_RATIO,
    card_from_shot,
    draw_wordmark,
    find_card,
    font,
    mark_metrics,
    marquee_band,
    tracked,
    tracked_width,
)
from PIL import Image, ImageCms, ImageDraw, ImageFont

HERE = Path(__file__).parent
PHOTOS = HERE / "photos"
OUT = HERE / "events"

# ── Физика носителя (та же, что у КультТорг-пары) ───────────────────────────────────────────
DPI = 120
TRIM_W, TRIM_H = 80.0, 180.0  # см, обрезной формат
BLEED = 2.0
SAFE_X = 6.0
EYELET_R = 10.0
STAND_LIFT = 10.0  # «паук» поднимает нижнюю кромку над землёй


def cm(v: float) -> int:
    return round(v / 2.54 * DPI)


W, H = cm(TRIM_W + 2 * BLEED), cm(TRIM_H + 2 * BLEED)
COL_X0, COL_X1 = BLEED + SAFE_X, BLEED + TRIM_W - SAFE_X  # см от края холста
COL_W = COL_X1 - COL_X0  # 68 см


def y(v_from_bottom: float) -> int:
    """Y в пикселях от верха холста для координаты в см от НИЖНЕЙ кромки реза."""
    return cm(BLEED + TRIM_H - v_from_bottom)


def cap_em(path: Path) -> float:
    f = ImageFont.truetype(str(path), 1000)
    b = f.getbbox("Н")
    return (b[3] - b[1]) / 1000


def cap_size(path: Path, cap_cm: float) -> ImageFont.FreeTypeFont:
    """Кегль от ФИЗИЧЕСКОЙ высоты прописной; ширина потом проверяется ассертом отдельно."""
    return font(path, round(cm(cap_cm) / cap_em(path)))


def fit_word(
    path: Path, word: str, max_cap: float, floor_cap: float
) -> tuple[ImageFont.FreeTypeFont, float]:
    """Наибольшая высота прописной ≤ max_cap, при которой слово влезает в колонку.
    Падает, а не мельчит молча (грамматика zabiray). Возвращает и найденный cap: парные
    строки стека выравниваются по МЕНЬШЕМУ из своих кеглей."""
    cap = max_cap
    while cap >= floor_cap:
        f = cap_size(path, cap)
        if tracked_width(f, word, f.size * -0.045) <= cm(COL_W):
            return f, cap
        cap -= 0.1
    raise AssertionError(
        f"«{word}» не влезает в {COL_W:.0f} см даже при высоте буквы {floor_cap} см — "
        "нужно другое слово, а не другой кегль"
    )


# ── Содержание. Весь текст — вординг владельца со скрина, дословно ──────────────────────────
# v1 — две строки во всю колонку; v2 — три строки в левую колонку ~35 см (правую
# половину полосы занял веер карточек).
DESCRIPTOR_V1 = ("Бесплатное приложение", "для обмена одеждой в Казани")
DESCRIPTOR_V2 = ("Бесплатное приложение", "для обмена одеждой", "в Казани")
# v3 — самоироничный плакат в духе SMM Авиасейлз (owner 2026-08-19): баннер хвалит сам
# себя, продукт продаёт панчлайн. «Тиндер для твоего гардероба» — фраза владельца,
# риск по ст. 5 ФЗ «О рекламе» принят им отдельно (2026-08-13), не вырезать.
# Перенос С ДЕФИСОМ: «КРАСИВЫЙ» в одну строку держал кегль на 6.9 см, перенос поднял
# до ~9.7. Без дефиса + разрядка «В Ы Й» по формату слово рассыпалось в ребус
# (owner: «что-то не то») — дефис и рваный правый край чинят чтение. «БАННЕР» не
# рвём — ключевое слово шутки.
V3_STACK = ("ОЧЕНЬ", "КРАСИ-", "ВЫЙ", "БАННЕР")
V3_PUNCH = ("А ещё мы сделали", "тиндер для твоего гардероба")
# Стек: две вертикальные пары «глагол ink / придаточное accent», всё Unbounded капсом.
# ФИНАЛ владельца (2026-08-19): после этой редакции были перепробованы строчные
# придаточные Golos, фразы в одну строку, две колонки со слешем в зазоре и версия без
# запятых — owner вернул ЭТОТ вариант («возвращаемся к этому варианту по блоку забери
# отдай»). Не «улучшать» обратно.
MEGA = (("ЗАБЕРИ,", "ЧТО ПОНРАВИТСЯ"), ("ОТДАЙ,", "ЧТО НЕ НОСИШЬ"))
FEATURES = (
    ("Свайпай ленту", "Забирай, что нравится"),
    ("Меняйся за баллы", "Денег внутри нет"),
    ("Собирай гардероб", "Примеряй образы на фото"),
    ("Заберём вещи", "Приедем, если некогда"),
)
PLATE_TITLE = "Скачать приложение"
QR_HINT = "Наведи камеру"
PLATE_FOOT = "swapswap.ru"
# utm_campaign=universal: отличает многоразовый баннер от КультТорг-пары в аналитике сканов.
URL = "https://swapswap.ru/?utm_source=offline&utm_medium=banner&utm_campaign=universal&utm_content=stand-app"

MARK_CAP_V1 = 10.0  # v1: марка-герой, как в zabiray — читается с 5 м первой
MARK_CAP_V2 = 5.0  # v2: вдвое меньше (owner 2026-08-19: «логотип слишком большой,
# названия ещё никто не знает» — марка подпись, героем стал стек)
DESCRIPTOR_CAP_V1 = 2.8
DESCRIPTOR_CAP_V2 = 1.95  # тише придаточных; «Бесплатное приложение» на 2.2 было 38.7 см
VERB_CAP = 6.8  # 7.5 не оставлял запятой места: хвост её свисает ~1.8 см под базовую
# линию, и при полном кегле придаточное «слипалось» с глаголом
CLAUSE_CAP = 4.6  # потолок fit_word; обе строки равняются по меньшему из найденных
PLATE_TITLE_CAP = 3.2
FT_TITLE_CAP = 1.95  # 2.2 и 2.05 не оставляли места колонке цифры: «Меняйся за баллы» впритык
FT_NUM_CAP = 2.4  # цифра чуть КРУПНЕЕ заголовка и персиковая — маркер, а не текст
FT_NUM_W = 3.6  # колонка под цифру: глиф Unbounded ~2.6 см + 1 см воздуха
FT_SUB_CAP = 1.5  # 1.6 ронял ассерт: «Примеряй образы на фото» 30.2 см в колонке 29.8
QR_HINT_CAP = 2.4
PLATE_FOOT_CAP = 2.0
QR_SIDE = 24.0
MARQUEE_H = 8.0  # видимая высота полосы, без вылета (параметры zabiray, мельчить нельзя)
MARQUEE_CAP = 2.2


def _eyelet_clear(box: tuple[float, float, float, float], what: str) -> None:
    """Элемент не заходит в четверть-круги под люверсы. Bbox в СМ от края холста."""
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
            f"{what} заходит в зону люверса: {d:.1f} см от угла ({cx:.0f},{cy:.0f}) "
            f"при запрете {EYELET_R:.0f} см"
        )


def _qr(side_cm: float) -> tuple[Image.Image, int]:
    """QR сплошным ink на surface, тихая зона внутри (border=4). NEAREST: модули обязаны
    остаться с резкой кромкой, интерполяция их мылит и роняет уверенность скана."""
    q = qrcode.QRCode(error_correction=qrcode.constants.ERROR_CORRECT_M, border=4)
    q.add_data(URL)
    q.make(fit=True)
    im = q.make_image(fill_color=INK, back_color=SURFACE).convert("RGB")
    px = cm(side_cm)
    return im.resize((px, px), Image.NEAREST), q.version


def _text(
    d: ImageDraw.ImageDraw,
    text: str,
    f: ImageFont.FreeTypeFont,
    x_cm: float,
    top_cm: float,
    fill: tuple[int, ...],
    max_w_cm: float,
    what: str = "",
) -> None:
    """Строка с верхом прописной на top_cm + ассерт ширины: не влезло — падаем, а не мельчим."""
    b = f.getbbox(text)
    w_cm = (b[2] - b[0]) / DPI * 2.54
    assert w_cm <= max_w_cm, (
        f"«{text}» ({w_cm:.1f} см) шире отведённых {max_w_cm:.1f} см{what}"
    )
    d.text((cm(x_cm), y(top_cm) - b[1]), text, font=f, fill=fill)


def render(variant: int) -> Path:
    """v1 — марка-герой (10 см) над вертикальным стеком, без веера: классическая
    иерархия zabiray. v2 — стек на самом верху, марка-подпись (5 см) + веер карточек
    со свайп-кнопками. Owner 2026-08-19: хранить ОБА варианта, печатать по случаю."""
    P = {
        1: dict(
            mark_cap=MARK_CAP_V1, mark_top=162.0,
            desc=DESCRIPTOR_V1, desc_cap=DESCRIPTOR_CAP_V1,
            desc_top=138.5, desc_step=4.4, desc_w=COL_W,
            stack_tops=((126.9, 114.3), (104.0, 91.4)), fan=False,
        ),
        2: dict(
            mark_cap=MARK_CAP_V2, mark_top=115.0,
            desc=DESCRIPTOR_V2, desc_cap=DESCRIPTOR_CAP_V2,
            desc_top=101.5, desc_step=3.9, desc_w=35.0,
            # стек v2 на 3 см ниже, чем в безмаркизной редакции: сверху вернулась
            # лента (owner «верни ленту сверху»), под ней 4 см воздуха
            stack_tops=((166.0, 153.4), (143.1, 130.5)), fan=True, fan_cy=103.0,
        ),
        3: dict(
            # Марка-подпись мельче v2 (4.5): над ней кирпич стека, под ней панчлайн,
            # дескриптора нет — его роль играет панчлайн.
            mark_cap=4.5, mark_top=109.0,
            desc=(), desc_cap=2.0, desc_top=0.0, desc_step=0.0, desc_w=COL_W,
            stack_tops=None, fan=False,
        ),
    }[variant]
    base = Image.new("RGBA", (W, H), (*BG, 255))
    d = ImageDraw.Draw(base)

    # ── Маркизы у кромок, уходят в вылет (решение владельца из zabiray). Верхнюю один
    # раз убирали ради места под веер — owner вернул («верни ленту сверху», 2026-08-19).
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

    # ── Вордмарк. Не перекрашиваем и не разбираем (brand.py). v1: марка-герой сверху
    # (позиция 162 — из zabiray, ниже люверсного четверть-круга). v2: марка ПОД стеком
    # блоком-подписью вместе с дескриптором — сначала оффер, потом кто его делает.
    if P.get("mark", True):
        mark = font(UNBOUNDED, round(cm(P["mark_cap"]) / cap_em(UNBOUNDED)))
        _, _, mark_w, mark_h, _ = mark_metrics(mark)
        assert mark_w <= cm(COL_W), f"вордмарк {mark_w}px шире колонки {cm(COL_W)}px"
        mark_top = P["mark_top"]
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

    # ── Дескриптор: что это вообще такое. Полная фраза владельца в одну строку не лезет
    # ни на каком читаемом кегле; v1 — две строки, v2 — три (правее веер).
    desc_f = cap_size(GOLOS_MED, P["desc_cap"])
    for i, line in enumerate(P["desc"]):
        _text(
            d, line, desc_f, COL_X0, P["desc_top"] - i * P["desc_step"], MUTED,
            P["desc_w"], " (дескриптор)",
        )

    if P["fan"]:  # только v2 — в v1 эту полосу занимает марка-герой
        # ── Веер настоящих карточек ленты справа от марки (owner 2026-08-19: «нужна понятная
        # визуальная часть, типа веера возле логотипа»). Принцип DESIGN.md «показывай вещи,
        # а не абстракции»: карточка с «10 баллов» и «Примерить» объясняет продукт быстрее
        # текста. Вырезки из скринов ПРОДА (card_from_shot, как в banner.py), героем — платье.
        # Тени ПЛОСКИЕ (сдвиг без блюра) маркизной розой: градиент на печати полосит.
        def flat_place(layer: Image.Image, angle: float, cx_cm: float, cy_cm: float) -> None:
            rot = (
                layer.rotate(angle, expand=True, resample=Image.BICUBIC) if angle else layer
            )
            x = cm(cx_cm) - rot.width // 2
            yy = y(cy_cm) - rot.height // 2
            sh = Image.new("RGBA", rot.size, (0, 0, 0, 0))
            sh.paste(
                Image.new("RGBA", rot.size, (*ACCENT, 255)), (0, 0), rot.getchannel("A")
            )
            base.alpha_composite(sh, (x + cm(0.8), yy + cm(0.8)))
            base.alpha_composite(rot, (x, yy))

        def card_swipe(name: str, cw: int) -> Image.Image:
            """Карточка целиком ПЛЮС кнопки ✕/♥, свисающие за её нижнюю кромку, — это и есть
            свайп-механика (owner 2026-08-19 «будет видно свайп-механику»). Кнопки НЕ рисуются
            заново (правило «только настоящие примитивы»): их круги находятся СКАНОМ в исходном
            скрине — ♥ по цвету ACCENT ниже кромки, ✕ по белому кругу левее — и добавляются в
            маску кропа. Общий card_from_shot режет низ по CARD_CUT, кнопки уходили под нож."""
            shot = Image.open(PHOTOS / name).convert("RGB")
            sl, st, sr, sb = find_card(shot)
            px = shot.load()
            band_hi = min(shot.height - 1, sb + round(0.2 * (sb - st)))
            # Полоса ниже кромки цепляет и ТАББАР, где активная «Лента» той же розой, —
            # поэтому ♥ ищем только в ПРАВОЙ половине карточки (кнопка там, замерено).
            heart = [
                (x, yy)
                for yy in range(sb + 2, band_hi)
                for x in range((sl + sr) // 2, sr)
                if all(abs(px[x, yy][i] - ACCENT[i]) <= 30 for i in range(3))
            ]
            assert heart, f"{name}: ♥ ниже кромки карточки сканом не нашлась"
            hx0, hx1 = min(q[0] for q in heart), max(q[0] for q in heart)
            hy1 = max(q[1] for q in heart)
            r = (hx1 - hx0) / 2
            hcx, hcy = (hx0 + hx1) / 2, hy1 - r
            # ✕ — белый круг на почти белом фоне полосы (255 против ~252): цветовой скан
            # его не отличает. Кнопки в приложении симметричны относительно центра
            # карточки (замерено по скрину: зеркало ♥ даёт 346 при факте 340) — берём
            # зеркало найденного ♥.
            xcx = (sl + sr) - hcx

            pad = 6
            card = shot.crop((sl, st, sr, round(hy1) + pad))
            k = cw / card.width
            card = card.resize((cw, round(card.height * k)), Image.LANCZOS)
            mask = Image.new("L", card.size, 0)
            md = ImageDraw.Draw(mask)
            md.rounded_rectangle(
                (0, 0, cw - 1, round((sb - st) * k) - 1),
                radius=round(CARD_R_RATIO * cw),
                fill=255,
            )
            for bx in (hcx, xcx):
                md.ellipse(
                    (
                        round((bx - sl - r) * k) - 2,
                        round((hcy - st - r) * k) - 2,
                        round((bx - sl + r) * k) + 2,
                        round((hcy - st + r) * k) + 2,
                    ),
                    fill=255,
                )
            out = Image.new("RGBA", card.size, (0, 0, 0, 0))
            out.paste(card, (0, 0), mask)
            return out

        FAN = (  # (файл, ширина см, наклон °, сдвиг cx, сдвиг cy, полная высота?)
            ("feed-shots/feed-card-sweater.png", 15.0, 8.0, -7.0, -1.2, False),
            ("feed-shots/feed-card-coat.png", 15.0, -8.0, 7.0, -1.2, False),
            ("feed-shots/feed-card-dress.png", 17.0, 0.0, 0.0, 0.0, True),
        )
        fan_cx, fan_cy = 59.5, P["fan_cy"]
        for shot_name, w_cm, ang, dx, dy, full in FAN:
            shot = Image.open(PHOTOS / shot_name)
            sl, st, sr, sb = find_card(shot)
            eff = (sr - sl) / (w_cm / 2.54)
            assert eff >= 100, f"{shot_name}: {eff:.0f} dpi при печати — ниже порога 100"
            card = (
                card_swipe(shot_name, cm(w_cm))
                if full
                else card_from_shot(PHOTOS / shot_name, cm(w_cm))
            )
            flat_place(card, ang, fan_cx + dx, fan_cy + dy)

    # ── Стек: пары вертикально, придаточные равняются по меньшему из fit-кеглей —
    # иначе «ЧТО ПОНРАВИТСЯ» и «ЧТО НЕ НОСИШЬ» спорят. Зазоры меряются ОТ ХВОСТА
    # ЗАПЯТОЙ (свисает ~1.8 см под базовую): «по базовой» давало слипание. Видимый
    # просвет запятая→придаточное ≈ 4.2 см, между парами ≈ 5.9 — межпарный больше
    # внутрипарного, иначе стек читается одной строфой. Выравнивание по опорному «Н»:
    # бревис «Й» в своём bbox ронял «ОТДАЙ,» ниже соседних строк.
    clause_cap = 0.0  # v3 печатает 0: его стек без придаточных
    if variant == 3:
        # ── v3: КИРПИЧ «ОЧЕНЬ / КРАСИ- / ВЫЙ / БАННЕР» — один кегль, один вес, один
        # цвет (дедпан наружки Авиасейлз), флаш влево, рваный правый край. Владелец
        # просил «50% баннера» — буквально это cap 23 см и слово шириной 2.2 м, физики
        # нет; потолок в одном кегле — перенос (6.9 → ~9.7, блок ~49 см). Пробовали и
        # снято владельцем: строки в родной ширине с воздухом («реализация так себе»),
        # выключка по формату с разрядкой «В Ы Й» («что-то не то» — слово в ребус).
        caps = [fit_word(UNBOUNDED, w, 12.0, 5.0)[1] for w in V3_STACK]
        one_cap = min(caps)  # один кегль на все строки — диктует самая широкая
        f = cap_size(UNBOUNDED, one_cap)
        # Опора — «Н»: бревис «Й» задирает чернильный верх строки с «ВЫЙ».
        ref = f.getbbox("Н")[1]
        step = one_cap * 1.32
        # «КРАСИВЫЙ» — розой (owner 2026-08-19): обе строки переноса, дефис включая.
        # ACCENT_DEEP, не ACCENT: по DESIGN.md крупный текст на бумаге — глубокая роза.
        for i, (word, fill) in enumerate(
            zip(V3_STACK, (INK, ACCENT_DEEP, ACCENT_DEEP, INK))
        ):
            tracked(
                d, (cm(COL_X0), y(166.0 - i * step) - ref), word, f, fill,
                f.size * -0.045,
            )
        # Панчлайн под маркой-подписью: тихая строка + удар акцентом.
        _text(
            d, V3_PUNCH[0], cap_size(GOLOS_MED, 2.6), COL_X0, 96.0, MUTED, COL_W,
            " (панчлайн)",
        )
        _text(
            d, V3_PUNCH[1], cap_size(GOLOS_BOLD, 2.9), COL_X0, 89.5, ACCENT_DEEP,
            COL_W, " (панчлайн)",
        )
    else:
        # v1: стек ПОД маркой-героем. v2: стек на САМОМ ВЕРХУ (owner: «забери…отдай — на
        # самый верх», сообщение продаёт, марка подписывает), в 4 см под маркизой.
        _, c1 = fit_word(UNBOUNDED, MEGA[0][1], CLAUSE_CAP, 3.5)
        _, c2 = fit_word(UNBOUNDED, MEGA[1][1], CLAUSE_CAP, 3.5)
        clause_cap = min(c1, c2)
        clause_f = cap_size(UNBOUNDED, clause_cap)
        verb_f, _ = fit_word(UNBOUNDED, MEGA[0][0], VERB_CAP, 6.0)
        v_ref = verb_f.getbbox("Н")[1]
        c_ref = clause_f.getbbox("Н")[1]
        for (verb, clause), (v_top, c_top) in zip(MEGA, P["stack_tops"]):
            for word, f, ref, top, fill in (
                (verb, verb_f, v_ref, v_top, INK),
                (clause, clause_f, c_ref, c_top, ACCENT_DEEP),
            ):
                assert tracked_width(f, word, f.size * -0.045) <= cm(COL_W), (
                    f"«{word}» шире колонки"
                )
                tracked(d, (cm(COL_X0), y(top) - ref), word, f, fill, f.size * -0.045)


    # ── Плита глубокой розы: конверсионный блок. Сжата до РАВНЫХ паддингов (~5 сверху и
    # снизу — пустое дно на ~15 см было «криво»); опущена на 4 см от стека (owner
    # 2026-08-19 «опусти блок чуть ниже»): воздух стек→плита 6 см, низ 20 — до маркизы
    # остаётся 12 см фона.
    p_top, p_bot = 81.0, 20.0
    d.rounded_rectangle(
        (cm(COL_X0), y(p_top), cm(COL_X1), y(p_bot)), radius=cm(4.0), fill=PRIMARY_DEEP
    )
    _eyelet_clear(
        (COL_X0, BLEED + TRIM_H - p_top, COL_X1, BLEED + TRIM_H - p_bot), "плита"
    )

    pad = 5.0
    in_x0, in_x1 = COL_X0 + pad, COL_X1 - pad  # 58 см внутренних

    # Заголовок плиты — на всю внутреннюю ширину, над обеими колонками.
    _text(
        d,
        PLATE_TITLE,
        cap_size(GOLOS_BOLD, PLATE_TITLE_CAP),
        in_x0,
        76.0,
        ON_DEEP,
        in_x1 - in_x0,
        " (заголовок плиты)",
    )

    # Левая колонка: QR — конверсионный объект. 24 см: телефона в плите больше нет, а крупный
    # код сканится с большего расстояния. Правая колонка начинается после него.
    left_w = QR_SIDE + 1.2
    ft_x = in_x0 + left_w + 3.0
    ft_w = in_x1 - ft_x
    qr_im, qr_ver = _qr(QR_SIDE)
    m = cm(0.6)
    qx0, qy0 = cm(in_x0), y(65.0)
    d.rounded_rectangle(
        (qx0 - m, qy0 - m, qx0 + qr_im.width + m, qy0 + qr_im.height + m),
        radius=cm(1.0),
        fill=SURFACE,
    )
    base.paste(qr_im, (qx0, qy0))
    _text(
        d,
        QR_HINT,
        cap_size(GOLOS_SEMI, QR_HINT_CAP),
        in_x0,
        37.0,
        ON_DEEP_ACCENT,
        left_w + 2.0,
        " (подсказка QR)",
    )
    _text(
        d,
        PLATE_FOOT,
        cap_size(GOLOS_MED, PLATE_FOOT_CAP),
        in_x0,
        31.5,
        ON_DEEP_MUTED,
        left_w + 2.0,
        " (адрес)",
    )

    # Правая колонка: четыре фичи вординга владельца — на месте телефона из zabiray (кадр
    # phone-feed.jpg одноразовый, в нём плашка КультТорга). Маркер списка — персиковая
    # цифра Unbounded (owner 2026-08-19: «циферки какие либо другой признак списка»),
    # заголовок с отступом под цифру, подпись возвращается на левый край: ей нужна вся
    # ширина колонки («Примеряй образы на фото» в отступ не лезет).
    nf = cap_size(UNBOUNDED, FT_NUM_CAP)
    tf = cap_size(GOLOS_BOLD, FT_TITLE_CAP)
    sf = cap_size(GOLOS_MED, FT_SUB_CAP)
    for i, (title, sub) in enumerate(FEATURES):
        row_top = 68.5 - i * 13.0
        _text(d, str(i + 1), nf, ft_x, row_top, ON_DEEP_ACCENT, FT_NUM_W, " (цифра)")
        _text(d, title, tf, ft_x + FT_NUM_W, row_top, ON_DEEP, ft_w - FT_NUM_W, " (фича)")
        _text(d, sub, sf, ft_x, row_top - 3.8, ON_DEEP_MUTED, ft_w, " (подпись фичи)")
    assert 68.5 - 3 * 13.0 - 3.8 - FT_SUB_CAP >= p_bot + 4.0, (
        "колонка фич подошла к нижней кромке плиты"
    )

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
    path = OUT / f"banner-universal-v{variant}-{int(TRIM_W)}x{int(TRIM_H)}cm-{DPI}dpi.png"
    icc = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()
    base.convert("RGB").save(path, dpi=(DPI, DPI), icc_profile=icc)
    print(
        f"v{variant}: холст {W}×{H} px ({W * H / 1e6:.1f} Мпикс) · QR v{qr_ver} · "
        f"придаточные стека cap {clause_cap:.1f} см · "
        f"QR центр {65.0 - QR_SIDE / 2 + STAND_LIFT:.0f} см над землёй"
    )
    return path


def previews(src: Path) -> None:
    """«Как видно с дистанции» — симуляция угловой разрешающей способности глаза."""
    im = Image.open(src)
    for dist_m, px_w in ((5, 550), (2, 1375)):
        small = im.resize((px_w, round(im.height * px_w / im.width)), Image.LANCZOS)
        small.resize(
            (900, round(small.height * 900 / small.width)), Image.NEAREST
        ).save(src.with_name(f"{src.stem}-с-{dist_m}м.png"))


def qr_svg() -> Path:
    """Отдельный ВЕКТОРНЫЙ QR юниверсал-баннера (owner 2026-08-19) — та же ссылка с
    UTM, что на полотне: сканы отдельной раскладки считаются вместе с баннером.
    SVG отдаётся печатнику/вёрстке и масштабируется без потерь; модули — ink."""
    import qrcode.image.svg as qsvg

    q = qrcode.QRCode(
        error_correction=qrcode.constants.ERROR_CORRECT_M,
        border=4,
        image_factory=qsvg.SvgPathImage,
    )
    q.add_data(URL)
    q.make(fit=True)
    im = q.make_image()
    path = OUT / "qr-universal.svg"
    with open(path, "wb") as fh:
        im.save(fh)
    svg = path.read_text()
    ink_hex = "#%02x%02x%02x" % INK
    if "fill" in svg:
        svg = svg.replace("#000000", ink_hex)
    else:  # у SvgPathImage путь без fill — чёрный по умолчанию, красим явно
        svg = svg.replace("<path ", f'<path fill="{ink_hex}" ', 1)
    path.write_text(svg)
    return path


if __name__ == "__main__":
    for v in (1, 2, 3):
        p = render(v)
        previews(p)
        print(f"✓ {p.relative_to(HERE)}  ({p.stat().st_size // 1024} КБ)")
    qp = qr_svg()
    print(f"✓ {qp.relative_to(HERE)}  (вектор, ссылка с utm_campaign=universal)")
