"""Печатный буклет A6 для раздачи в кафе Казани (стойка/столики) — двусторонний.

    cd marketing && ../backend/.venv/bin/python booklet.py

Выход в `booklet/`: стороны с вылетами (PNG, 300 dpi), двухстраничный PDF для типографии и
экранное превью по линии реза.

────────────────────────────────────────────────────────────────────────────────────────────
КОНЦЕПТ — «КАРТОЧКА ИЗ ЛЕНТЫ» (выбор владельца 2026-08-11 из трёх, прогнанных через гейты)

Фронт держит тот же принцип, что `direct_app.py`: креатив — это карточка ленты, а не плакат.
UX-гейт: единственный из концептов, который опознаётся «это свайп-приложение» без чтения,
боковым зрением — критично при 5–15 секундах внимания у стойки. Колода, наклон и тень — общие
примитивы из `brand.py`, не рисуются заново.

Решения гейтов, вшитые в макет (не менять молча):
  • A6 стопкой, НЕ DL: в слотовой буклетнице виден только верх листа — это другая
    композиционная задача. Если в точке окажется буклетница — нужен отдельный макет.
  • Мини-QR НА ФРОНТЕ обязателен: часть людей не переворачивает листовку, и конверсия
    умирает на шаге «переверни». Большой QR — на заде, у обоих свой utm_content, чтобы
    Метрика показала, какая сторона сканируется.
  • QR — сплошной ink на белой плашке, без перекраски и без логотипа внутри: блики и лампы
    кафе, скан важнее красоты. Коррекция M. Стилизацию под `qr-code.svg` (точки + лого,
    как референс владельца) пробовали 2026-08-11 и откатили по его же решению — «верни
    старые qr коды»; референс остался в `marketing/qr-code.svg`.
  • «Тиндер для твоего гардероба» на фронте — решение владельца (риск ст. 5 ФЗ «О рекламе»
    принят явно, см. memory marketing-tinder-phrase); гейт предлагал убрать.
  • Мета карточки — «Почти новое · рядом», а не «Вахитовский · 600 м» из direct-app:
    листовка лежит в конкретном кафе, и чужой район на расстоянии «600 м» читался бы как
    выдумка (UX-гейт). «Почти новое» держит связку с ценой: 12 баллов = round(9 × 1.35),
    формула D-02 для LIKE_NEW, как в `direct_app.py`.

ПЕЧАТЬ. 300 dpi, вылеты 2 мм на сторону, смысловое — не ближе 7 мм к линии реза. PDF собран
из тех же пикселей (RGB: типографии конвертируют в CMYK у себя; бумагу брать плотную,
300 г/м² — стопка у кофемашины скручивается). Перед тиражом — печатный прувф и скан обоих
QR с 2–3 реальных телефонов: на экране скан ничего не доказывает.

Зависимость `qrcode` (BSD-3) ставится в venv бэкенда: `cd backend && uv pip install qrcode`.
"""

from __future__ import annotations

from pathlib import Path

import qrcode
from PIL import Image, ImageDraw

from brand import (
    ACCENT,
    ACCENT_DEEP,
    ACCENT_TINT,
    BG,
    GIVE_DEEP,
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
    UNBOUNDED_BOLD,
    chip,
    deck,
    draw_wordmark,
    fit,
    fit_lines,
    fit_mark,
    font,
    mark_metrics,
)

HERE = Path(__file__).parent
PHOTOS = HERE / "photos"
OUT = HERE / "booklet"

# ── Печатная геометрия ──────────────────────────────────────────────────────────────────────
DPI = 300
MM = DPI / 25.4  # px в миллиметре
TRIM_W, TRIM_H = round(105 * MM), round(148 * MM)  # A6 портрет: 1240×1748
BLEED = round(2 * MM)  # вылет под нож
PAD = round(7 * MM)  # безопасное поле от линии реза
W, H = TRIM_W + 2 * BLEED, TRIM_H + 2 * BLEED


def pt(size_pt: float) -> int:
    """Типографский пункт → пиксели при 300 dpi. Кегли в печати думаются в пунктах."""
    return round(size_pt * DPI / 72)


# ── QR ──────────────────────────────────────────────────────────────────────────────────────
# У сторон разный utm_content: Метрика покажет, какой QR реально сканируют — фронтовый
# «сразу» или задний «после чтения шагов». Это единственная метрика листовки вообще.
URL = "https://swapswap.ru/?utm_source=offline&utm_medium=flyer&utm_campaign=cafe_kazan&utm_content={side}"


def qr_image(side: str, scale: int) -> Image.Image:
    """QR сплошным ink на surface, тихая зона 4 модуля — входит в картинку."""
    q = qrcode.QRCode(error_correction=qrcode.constants.ERROR_CORRECT_M, border=4, box_size=scale)
    q.add_data(URL.format(side=side))
    q.make(fit=True)
    # Версия ≤ 6 — потолок читаемости мини-QR: выше модули мельчают за порог уверенного
    # скана с руки (~0.4 мм). Если URL вырос — резать URL, а не растить версию.
    assert q.version <= 6, f"QR version {q.version}: URL слишком длинный для мини-QR"
    return q.make_image(fill_color=INK, back_color=SURFACE).convert("RGB")


def qr_plate(base: Image.Image, cx: int, cy: int, side: str, scale: int) -> tuple[int, int, int, int]:
    """QR на скруглённой белой плашке, центром в (cx, cy). Возвращает bbox плашки."""
    im = qr_image(side, scale)
    m = round(im.width * 0.02)
    x0, y0 = cx - im.width // 2 - m, cy - im.height // 2 - m
    x1, y1 = x0 + im.width + 2 * m, y0 + im.height + 2 * m
    ImageDraw.Draw(base).rounded_rectangle((x0, y0, x1, y1), radius=round(im.width * 0.07), fill=SURFACE)
    base.paste(im, (x0 + m, y0 + m))
    return x0, y0, x1, y1


# ── Стороны ─────────────────────────────────────────────────────────────────────────────────


def render_front(variant: str) -> Image.Image:
    """Фронт в двух характерах: «paper» — бумага, «rose» — drenched глубокой розой.

    На розе вордмарк перекрашен в пару «крем + персик» (on-deep + on-deep-accent) с тем же
    сдвигом. Это СОЗНАТЕЛЬНОЕ отступление от правила brand.py «вордмарк не перекрашиваем»:
    ink и accent-deep на глубокой розе физически не читаются, а владелец попросил показать
    розовый фронт (2026-08-11). Если вариант не уйдёт в печать — правило остаётся в силе.
    """
    rose = variant == "rose"
    base = Image.new("RGBA", (W, H), (*(PRIMARY_DEEP if rose else BG), 255))
    d = ImageDraw.Draw(base)
    ink_c = ON_DEEP if rose else INK
    muted_c = ON_DEEP_MUTED if rose else MUTED

    # Вордмарк + eyebrow сверху слева — как на лендинге: марка, под ней строка-расшифровка.
    mark = fit_mark(round(TRIM_W * 0.46), round(TRIM_H * 0.115), pt(60))
    _, _, mark_w, mark_h, _ = mark_metrics(mark)
    mx, my = BLEED + PAD, BLEED + PAD
    if rose:
        draw_wordmark(d, mark, mx, my, top=ON_DEEP, bottom=ON_DEEP_ACCENT)
    else:
        draw_wordmark(d, mark, mx, my)

    eyebrow = font(GOLOS_MED, pt(10.5))
    eb = "Тиндер для твоего гардероба"
    ebb = eyebrow.getbbox(eb)
    ey = my + mark_h + pt(9)
    d.text((mx - ebb[0], ey - ebb[1]), eb, font=eyebrow, fill=muted_c)

    # Маркиза внизу с вылетом за нож — как на лендинге, где лента закрывает низ hero.
    # Только нижняя: верхнюю владелец посмотрел и снял (2026-08-11) — фронт душило.
    band_h = round(9 * MM)
    band_top = H - BLEED - band_h
    marquee_band(base, band_top, band_h + BLEED, ACCENT, INK, text_cy=band_top + band_h // 2)

    # Колода — центр кадра, чуть вправо: наклонённая карточка и есть сообщение.
    cw = round(TRIM_W * 0.49)
    box = deck(
        base,
        cw,
        BLEED + round(TRIM_W * 0.55),
        BLEED + round(TRIM_H * 0.478),
        PHOTOS / "dress.jpg",
        "Платье",
        "Почти новое · рядом",
        "12 баллов",
        # Сзади не заглушка, а живая карточка (owner 2026-08-11): виден угол фото и чип
        # баллов — лента «настоящая». Детское платье показывает вторую полку (SWAP Kids,
        # D-83); кадр без людей, 8 баллов = round(6 × 1.35), D-02. Подписи у задней НЕТ
        # намеренно: видна только левая кромка, и любой текст там режется на полуслове —
        # «Дет…» под карточкой выглядит браком, а не выглядывающей вещью.
        back=(PHOTOS / "kids-dress.jpg", "", "", "8 баллов"),
        back_offset=0.30,  # чип «8 баллов» должен выйти из-под фронтовой карточки целиком
    )

    # Мини-QR внизу справа + платформа: сканируется одной рукой, без переворота листа.
    # scale 5 → модуль ~0.42 мм: ниже — за порогом уверенного скана с руки (30–40 см).
    micro = font(GOLOS_MED, pt(8))
    # iPhone добавлен 2026-08-11: в прод-бандле лендинга уже вшит App Store
    # (apps.apple.com/ru/app/id6793574252) — буклет обещает ровно то, что даёт страница.
    mtext = "Бесплатно · Android и iPhone"
    mb = micro.getbbox(mtext)
    qr_half = (qr_image("front", 5).height + 2 * round(qr_image("front", 5).width * 0.02)) // 2
    q_cy = band_top - pt(4) - (mb[3] - mb[1]) - pt(4) - qr_half
    q = qr_plate(base, W - BLEED - PAD - pt(40), q_cy, "front", 5)
    # Подпись шире плашки: центр по плашке, но правый край не выпускаем за безопасное поле.
    mx_ = min((q[0] + q[2]) // 2 - (mb[2] - mb[0]) // 2, W - BLEED - PAD - (mb[2] - mb[0]))
    assert mx_ >= BLEED + PAD, "фронт: подпись платформ шире доступной ширины"
    d.text((mx_ - mb[0], q[3] + pt(4) - mb[1]), mtext, font=micro, fill=muted_c)

    # Строка-ход под колодой, в колонке ЛЕВЕЕ QR — кегль подбирается под колонку, а не
    # наоборот (правило репо: ширину меряем по шрифту). Первая строка — сцена, вторая — ход:
    # на бумаге розой (связь с нижней строкой вордмарка), на розе — персиком.
    lead = ("Это платье отдают даром.", "Забери в приложении.")
    col = q[0] - (BLEED + PAD) - pt(8)
    lf = fit_lines(GOLOS_BOLD, lead, col, pt(16.5))
    ly = box[3] + pt(6)
    step = round(lf.size * 1.22)
    for i, line in enumerate(lead):
        b = lf.getbbox(line)
        hot = ON_DEEP_ACCENT if rose else ACCENT_DEEP
        d.text((BLEED + PAD - b[0], ly + i * step - b[1]), line, font=lf, fill=ink_c if i == 0 else hot)
    lead_bottom = ly + step + lf.size

    # Вылеты и наложения — падаем, а не отдаём битый макет (урок direct_app).
    assert lead_bottom <= band_top - pt(4), f"фронт: строка-ход легла на маркизу ({lead_bottom})"
    assert box[1] > ey + pt(10), "фронт: колода накрыла eyebrow"
    assert BLEED + PAD + max(lf.getbbox(t)[2] - lf.getbbox(t)[0] for t in lead) <= q[0] - pt(6), (
        "фронт: строка-ход заехала под QR"
    )
    return base


MARQUEE = ("Даром", "Своп", "Вторая жизнь вещей", "Круговорот вещей", "Рядом с домом", "Без денег")


def marquee_band(
    base: Image.Image, y0: int, bh: int, bg: tuple[int, int, int], fg: tuple[int, int, int], text_cy: int | None = None
) -> None:
    """Лента слов, как MarqueeStrip на лендинге: Unbounded Bold, капс, разделитель «/».

    Полоса на всю ширину С ВЫЛЕТОМ и стартует за левым краем: маркиза — движущаяся лента, и
    обрезанные по краям слова говорят «она продолжается», а слова, аккуратно влезшие в кадр,
    превращают её в обычный заголовок. Разделитель — тем же цветом на 55% к фону (opacity
    .55 из .marq__sep пересчитана в смешение: на бумаге альфы нет).
    """
    d = ImageDraw.Draw(base)
    d.rectangle((0, y0, W, y0 + bh), fill=bg)
    hair = tuple(round(i * 0.12 + b * 0.88) for i, b in zip(INK, bg))
    d.rectangle((0, y0, W, y0 + 2), fill=hair)
    d.rectangle((0, y0 + bh - 2, W, y0 + bh), fill=hair)

    f = font(UNBOUNDED_BOLD, pt(9))
    sep_fill = tuple(round(a * 0.55 + b * 0.45) for a, b in zip(fg, bg))
    words = [w.upper() for w in MARQUEE]
    x, i = -pt(14), 0  # старт за краем — лента «едет», а не свёрстана
    # Центр текста — по ВИДИМОЙ части полосы: у полосы с вылетом геометрический центр ниже
    # линии реза, и без поправки слова после обрезки сидят не по центру.
    cy = text_cy if text_cy is not None else y0 + bh // 2
    while x < W:
        w = words[i % len(words)]
        b = f.getbbox(w)
        d.text((x, cy - (b[3] - b[1]) // 2 - b[1]), w, font=f, fill=fg)
        x += b[2] - b[0] + pt(7)
        sb = f.getbbox("/")
        d.text((x, cy - (sb[3] - sb[1]) // 2 - sb[1]), "/", font=f, fill=sep_fill)
        x += sb[2] - sb[0] + pt(7)
        i += 1


STEPS = (
    "Свайпай вещи Казани в ленте",
    "Зацепило - жми «Хочу забрать»",
    "Встречайся и забирай даром",
)


def render_back(variant: str) -> Image.Image:
    """Зад в двух характерах на выбор владельца.

    «paper» — бумага, как фронт: маркиза-роза сверху, шаги с пилюлями-номерами, give-строка
    зелёным, футер с вордмарком. «rose» — drenched глубокой розой (тот же ход, что блок
    «Баллы» на лендинге): маркиза светлой розой, текст on-deep, персиковые номера, белая
    плашка QR как самое яркое пятно. Вордмарка на розе НЕТ намеренно: логотип живёт только
    парой «чёрный + роза» на светлом (правило brand.py), перекраска запрещена — бренд на
    этой стороне несут маркиза и swapswap.ru.
    """
    rose = variant == "rose"
    base = Image.new("RGBA", (W, H), (*(PRIMARY_DEEP if rose else BG), 255))
    d = ImageDraw.Draw(base)
    x = BLEED + PAD

    ink_c = ON_DEEP if rose else INK
    muted_c = ON_DEEP_MUTED if rose else MUTED

    # Лента — внизу, зеркально фронту (owner 2026-08-11: сверху снята на обеих сторонах).
    band_h = round(9 * MM)
    band_top = H - BLEED - band_h
    marquee_band(base, band_top, band_h + BLEED, ACCENT, INK, text_cy=band_top + band_h // 2)

    head = font(GOLOS_BOLD, pt(21))
    hb = head.getbbox("Как это работает")
    y = BLEED + PAD
    d.text((x - hb[0], y - hb[1]), "Как это работает", font=head, fill=ink_c)
    y += hb[3] - hb[1] + pt(16)

    # Три шага — настоящая последовательность, номера несут порядок, а не декор.
    step_f = fit(GOLOS_MED, max(STEPS, key=len), TRIM_W - 2 * PAD - pt(30), pt(12.5))
    num_f = font(GOLOS_BOLD, pt(11))
    for i, s in enumerate(STEPS, 1):
        sb = step_f.getbbox(s)
        sh_ = sb[3] - sb[1]
        if rose:
            nb = num_f.getbbox(f"{i}")
            d.text((x - nb[0], y + sh_ // 2 - (nb[3] - nb[1]) // 2 - nb[1]), f"{i}", font=num_f, fill=ON_DEEP_ACCENT)
        else:
            # Круг-номер: chip() рисует пилюлю от ширины цифры и на одиночной цифре давал
            # слегка овальную плашку (owner 2026-08-11: «кружочки немножко овалы»). Диаметр
            # от высоты цифры — у 1/2/3 она одна, круги выходят одинаковыми.
            nb = num_f.getbbox(f"{i}")
            dw, dh = nb[2] - nb[0], nb[3] - nb[1]
            dia = max(dw, dh) + 2 * pt(4)
            cy0 = y + sh_ // 2
            d.ellipse((x, cy0 - dia // 2, x + dia, cy0 + dia // 2), fill=ACCENT_TINT)
            d.text(
                (x + (dia - dw) // 2 - nb[0], cy0 - dia // 2 + (dia - dh) // 2 - nb[1]),
                f"{i}",
                font=num_f,
                fill=ACCENT_DEEP,
            )
        d.text((x + pt(30) - sb[0], y - sb[1]), s, font=step_f, fill=ink_c)
        y += max(sh_, pt(13)) + pt(11)

    # Отдача — розой accent-deep, как «Забери в приложении» на фронте. Была give-зелёной
    # (семантика «отдаю» из DESIGN.md), но владелец снял (2026-08-11): читатель листовки
    # приложения ещё не видел, код цвета для него пуст — зелёный читался чужеродным пятном.
    give = font(GOLOS_SEMI, pt(10.5))
    gtext = "Отдаёшь своё - копишь баллы на новые находки."
    gb = give.getbbox(gtext)
    y += pt(2)
    d.text((x - gb[0], y - gb[1]), gtext, font=give, fill=ON_DEEP_ACCENT if rose else ACCENT_DEEP)
    y += gb[3] - gb[1]

    # Низ: на бумаге — маленький вордмарк, на розе — swapswap.ru жирным. Пометку «Реклама»
    # content-гейт рекомендовал, владелец снял (2026-08-11) — решение его, не возвращать молча.
    footer_bottom = band_top - pt(8)
    if rose:
        url_f = font(GOLOS_BOLD, pt(11))
        ub = url_f.getbbox("swapswap.ru")
        footer_top = footer_bottom - (ub[3] - ub[1])
        d.text((x - ub[0], footer_top - ub[1]), "swapswap.ru", font=url_f, fill=ON_DEEP)
    else:
        small = fit_mark(round(TRIM_W * 0.17), pt(40), pt(18))
        _, _, _, sh2, _ = mark_metrics(small)
        footer_top = footer_bottom - sh2
        draw_wordmark(d, small, x, footer_top)

    # QR-блок (CTA + плашка + микро) центруется в ПРОСВЕТЕ между шагами и футером — иначе
    # между ними остаётся мёртвая зона, и зад разваливается на два не связанных этажа.
    cta = font(GOLOS_SEMI, pt(12))
    ctext = "Наведи камеру - скачай приложение"
    cb = cta.getbbox(ctext)
    micro = font(GOLOS_MED, pt(8.5))
    mtext = "Бесплатно · Android и iPhone · swapswap.ru" if not rose else "Бесплатно · Android и iPhone"
    mb = micro.getbbox(mtext)

    qr_im_h = qr_image("back", 8).height  # только ради высоты блока до отрисовки
    block_h = (cb[3] - cb[1]) + pt(12) + qr_im_h + pt(8) + (mb[3] - mb[1])
    cta_y = y + (footer_top - y - block_h) // 2
    d.text((W // 2 - (cb[2] - cb[0]) // 2 - cb[0], cta_y - cb[1]), ctext, font=cta, fill=ink_c)
    q = qr_plate(base, W // 2, cta_y + (cb[3] - cb[1]) + pt(12) + qr_im_h // 2, "back", 8)
    d.text((W // 2 - (mb[2] - mb[0]) // 2 - mb[0], q[3] + pt(8) - mb[1]), mtext, font=micro, fill=muted_c)

    assert q[3] + pt(8) + (mb[3] - mb[1]) <= footer_top - pt(6), "зад: QR-блок наехал на низ"
    assert y <= cta_y - pt(10), "зад: шаги наехали на CTA"
    return base


def main() -> None:
    OUT.mkdir(exist_ok=True)
    # Финальная пара — выбор владельца 2026-08-11: обе стороны «paper», маркиза только
    # снизу на обеих. Rose-варианты обеих сторон остаются в коде как проведённый
    # эксперимент — в печать не пошли, правило «вордмарк не перекрашиваем» в силе.
    front, back = render_front("paper"), render_back("paper")
    front.convert("RGB").save(OUT / "front.png", "PNG", optimize=True)
    back.convert("RGB").save(OUT / "back.png", "PNG", optimize=True)
    print(f"front.png / back.png: {front.width}×{front.height} (A6 + вылеты {BLEED}px)")

    # PDF для типографии — те же пиксели, страница 109×152 мм (с вылетами).
    front.convert("RGB").save(
        OUT / "booklet-a6.pdf", save_all=True, append_images=[back.convert("RGB")], resolution=DPI
    )
    print("booklet-a6.pdf: 2 страницы, 300 dpi")

    # Превью — ПО ЛИНИИ РЕЗА (без вылетов): владелец смотрит то, что выйдет из-под ножа.
    gap = 40
    scale = 0.5
    tw, th = round(TRIM_W * scale), round(TRIM_H * scale)
    prev = Image.new("RGB", (tw * 2 + gap * 3, th + gap * 2), (255, 255, 255))
    for i, im in enumerate((front, back)):
        crop = im.convert("RGB").crop((BLEED, BLEED, BLEED + TRIM_W, BLEED + TRIM_H))
        prev.paste(crop.resize((tw, th), Image.LANCZOS), (gap + i * (tw + gap), gap))
    prev.save(OUT / "preview.png", "PNG", optimize=True)
    print("preview.png: фронт + зад по линии реза")


if __name__ == "__main__":
    main()
