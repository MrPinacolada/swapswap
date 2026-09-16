"""Плакат офлайн-свопа под пост (owner 2026-08-17: «перерисуй с нашими шрифтами + нормальным лого»).

    cd marketing && ../backend/.venv/bin/python event_poster.py

Владелец принёс готовый креатив под КультТорг, нарисованный руками в чужих шрифтах и с
имитацией вордмарка (две строки SWAP без сдвига и трекинга — то есть не логотип, а похожая на
него надпись). Композицию оставляем его, всё остальное берём из `brand.py`, поэтому плакат не
может разъехаться с приложением и лендингом.

ПОЧЕМУ ГЕНЕРАТОР, А НЕ КАРТИНКА В СКРЕТЧПАДЕ. README запрещает класть сюда одноразовые креативы
под кампанию — но офлайн-свопы это не кампания, а ПРОДУКТОВАЯ сущность: `Event` из D-49 (админка
публикует анонс, юзер видит его в ленте своего города). Событий будет много, и каждое потребует
плаката. Поэтому здесь параметризованный генератор: меняешь `EVENT` — получаешь следующий.

ВАРИАНТЫ (`VARIANTS`, ключ — аргумент `render(variant=...)`). `default` — обычная лента, ведёт
себя точно как до параметризации 2026-09-08 (просто явные аргументы вместо глобалов), НЕ трогать.
`kids` — SWAP Kids: НЕ плакат события (владелец поправил бриф 2026-09-08), а оформительский пост
для ТГ мамских чатов. Своя шапка (родная айдентика `KidsIdentity.tsx`, не основной вордмарк), своя
CTA-плашка «поставь приложение» вместо даты/места, свой веер из пяти скринов
`photos/feed-shots-kids/` (`FAN_KIDS`), своя вырезка карточки (`card_from_shot_kids` в `brand.py`
— kids-скрины android, конфетти-фон ломает скан `find_card`, см. комментарий там).

ЧЕМ ОТЛИЧАЕТСЯ ОТ ИСХОДНОГО КРЕАТИВА:
  — вордмарк настоящий (`draw_wordmark`): ink над accent-deep, трекинг −0.045em, сдвиг 0.16em;
  — шрифты продукта: Unbounded 800 на дисплейных строках, Golos на тексте;
  — цвета — токены DESIGN.md, а не подобранные на глаз похожие;
  — карточки в веере — НАСТОЯЩИЕ, вырезанные из скриншотов ленты прода (owner 2026-08-17:
    «прям как в апке»), а не перерисованные `brand.render_card`. Тот рисует упрощённую карточку
    без «Примерить», автора и размера; вторая копия экрана ленты начала бы расходиться с
    `SwipeCard.tsx` с первой же правки. Побочная выгода: цена и размер на плакате не могут
    наврать, это буквально пиксели прода.

ДАТА И МЕСТО — ЕДИНСТВЕННЫЙ ИСТОЧНИК ПРАВДЫ ЗДЕСЬ. Если анонс того же свопа заводится в CRM
(`Event`, D-49), числа обязаны совпасть: плакат и карточка в приложении — про одно событие.
"""

from __future__ import annotations

import math
from pathlib import Path

from brand import (
    ACCENT,
    ACCENT_DEEP,
    BG,
    CARD_CUT,
    CARD_RATIO_SHOT,
    card_from_shot,
    card_from_shot_kids,
    draw_kids_mark,
    fit_kids_mark,
    GIVE_DEEP,
    GOLOS_BOLD,
    GOLOS_MED,
    GOLOS_REG,
    GOLOS_SEMI,
    INK,
    KIDS_CARD_RATIO_CUT,
    kids_mark_metrics,
    MUTED,
    ON_DEEP,
    ON_DEEP_ACCENT,
    PRIMARY_DEEP,
    store_badge,
    UNBOUNDED,
    draw_wordmark,
    fit,
    fit_mark,
    font,
    mark_metrics,
    marquee_band,
    place,
    tracked,
    tracked_width,
)
from PIL import Image, ImageDraw

HERE = Path(__file__).parent
PHOTOS = HERE / "photos"
OUT = HERE / "events"

# Пост в ВК/ТГ — 4:5 (максимум высоты, который площадки не режут).
W, H = 1080, 1350
G = 84  # боковое поле
# Верх и низ УЖЕ боков. Слева и справа поле держит строку текста от края, а сверху и снизу оно
# граничит с мелким надзаголовком и с плашкой — им столько не нужно. Разница уходит вееру:
# он у нас упирался в высоту (530px из 532) и не дотягивался по ширине, отчего висел в середине
# с пустыми боками, хотя места по бокам было 90px.
G_TOP, G_BOT = 64, 64

EVENT = {
    "eyebrow": "Казань · Фестиваль разумного потребления",
    "host": "на КультТорге",
    "lead": "Забирай одежду бесплатно",
    "sub": "Отдай, что не носишь. Забери, что понравится.",
    "date": "22 августа",
    "time": "12:00 – 19:00 · вход свободный",
    "place": "Набережная озера Кабан, вдоль Марджани",
    "slug": "kulttorg-22-08",
}

# Вариант SWAP Kids — НЕ плакат события (владелец поправил бриф 2026-09-08): «на КультТорге» и
# КультТорг тут ни при чём, это оформительский пост для ТГ мамских чатов. Ивент-механики
# (дата/время/место) нет — плашка внизу зовёт поставить приложение (см. `_band_cta`). Шапку несёт
# не `draw_wordmark`, а родная айдентика детского слоя (`draw_kids_mark`, зеркалит
# `KidsIdentity.tsx`) — сама говорит «SWAP Kids», отдельного `host` не нужно. Тексты — финал от
# ads-copy, не TODO.
EVENT_KIDS = {
    "eyebrow": "Казань · SWAP Kids для мам",
    "lead": "Мамы, обменивайтесь детской\nодеждой и игрушками бесплатно",
    "sub": "Отдай, что не носит. Забери, что понравится.",
    "slug": "kids-tg",
}

# Своп «SWAP стендап» в Jeffrey's Coffeeshop с «Подругой подруг» (owner 2026-09-16).
# Название события предложили партнёры; их лого лежит в photos/partners/ и рисуется в шапке
# рядом с вордмарком (цвета чужого лого не трогаем — это их знак). Плашка — обычная ивентовая.
EVENT_STANDUP = {
    "eyebrow": "Казань · Своп в кафе",
    "lead": "STANDUP",  # на инглише (owner 2026-09-16)
    "sub": "Отдай, что не носишь. Забери, что понравится.",
    "date": "20 сентября",
    "time": "Начало в 11:30",
    "place": "Jeffrey's Coffeeshop · ул. Островского, 43",
    "slug": "standup-jeffreys-20-09",
}
PARTNER_LOGO = HERE / "photos/partners/podruga-podrug.png"

EYEBROW_TRACK = 0.09  # em — капслок без разрядки слипается


def _top_block(base: Image.Image, event: dict[str, str]) -> int:
    """Шапка: надзаголовок → вордмарк с «на КультТорге» → строка-ход → подпись.

    Возвращает Y, ниже которого шапка кончилась. Кегли — ОТНОШЕНИЯМИ к вордмарку, а не «по
    остатку места» (README): при выключке по остатку блок распирает ровно по краям полей.
    """
    d = ImageDraw.Draw(base)
    inner = W - 2 * G

    mark = fit_mark(round(W * 0.325), round(H * 0.12), 240)
    ms = mark.size
    _, _, mark_w, mark_h, _ = mark_metrics(mark)

    # Надзаголовок.
    eb = event["eyebrow"].upper()
    eb_f = font(GOLOS_BOLD, round(ms * 0.175))
    eb_track = eb_f.size * EYEBROW_TRACK
    eb_w = tracked_width(eb_f, eb, eb_track)
    assert eb_w <= inner, f"надзаголовок шире поля ({eb_w} > {inner})"
    eb_b = eb_f.getbbox(eb)
    y = G_TOP
    tracked(d, (G, y - eb_b[1]), eb, eb_f, ACCENT_DEEP, eb_track)
    y += (eb_b[3] - eb_b[1]) + round(ms * 0.55)

    # Вордмарк + имя площадки. «на КультТорге» — Golos, а не Unbounded: Unbounded здесь
    # соревновался бы с самой маркой, а это подпись к ней, а не вторая марка.
    draw_wordmark(d, mark, G, y)
    host_f = font(GOLOS_BOLD, round(ms * 0.58))
    host_b = host_f.getbbox(event["host"])
    host_x = G + mark_w + round(ms * 0.40)
    assert host_x + (host_b[2] - host_b[0]) <= W - G, (
        "«{}» не влезает справа от марки".format(event["host"])
    )
    # Центруем по локапу, а не по верхней строке: марка двухэтажная, и подпись, посаженная по
    # первой строке, выглядит уехавшей вверх.
    host_y = y + (mark_h - (host_b[3] - host_b[1])) // 2 - host_b[1]
    d.text((host_x, host_y), event["host"], font=host_f, fill=INK)
    y += mark_h + round(ms * 0.62)

    # Строка-ход. Заголовок обязан сказать, ЧТО ДЕЛАТЬ (README, owner 2026-08-10).
    lead_f = fit(GOLOS_BOLD, event["lead"], round(inner * 0.9), round(ms * 0.68))
    lead_b = lead_f.getbbox(event["lead"])
    d.text((G, y - lead_b[1]), event["lead"], font=lead_f, fill=ACCENT_DEEP)
    y += (lead_b[3] - lead_b[1]) + round(ms * 0.34)

    sub_f = fit(GOLOS_REG, event["sub"], inner, round(lead_f.size * 0.56))
    sub_b = sub_f.getbbox(event["sub"])
    d.text((G, y - sub_b[1]), event["sub"], font=sub_f, fill=MUTED)
    return y + (sub_b[3] - sub_b[1])


def _top_block_kids(base: Image.Image, event: dict[str, str]) -> int:
    """Шапка kids-варианта: надзаголовок → айдентика SWAP Kids → строка-ход → подпись.

    Отличие от `_top_block`: марка — не `draw_wordmark` (тот двухстрочный «SWAP\\nSWAP» с
    ink/accent-deep), а `draw_kids_mark` — однострочная «SWAP Kids» с раскраской буква-в-букву
    из `KidsIdentity.tsx` (D-83 §5.2). Своей подписи-хоста нет: айдентика уже говорит «Kids»,
    вторая подпись рядом задваивала бы. Кегли — тем же приёмом, ОТНОШЕНИЕМ к марке, что и в
    `_top_block` (README): «по остатку места» распирает блок по краям безопасной зоны.
    """
    d = ImageDraw.Draw(base)
    inner = W - 2 * G

    # Высота — примерно половина бокса двухстрочной марки (та строка одна, не две).
    mark = fit_kids_mark(inner, round(H * 0.07), 240)
    ms = mark.size
    _, mark_w, mark_b = kids_mark_metrics(mark)
    mark_h = mark_b[3] - mark_b[1]

    # Надзаголовок.
    eb = event["eyebrow"].upper()
    eb_f = font(GOLOS_BOLD, round(ms * 0.175))
    eb_track = eb_f.size * EYEBROW_TRACK
    eb_w = tracked_width(eb_f, eb, eb_track)
    assert eb_w <= inner, f"надзаголовок шире поля ({eb_w} > {inner})"
    eb_b = eb_f.getbbox(eb)
    y = G_TOP
    tracked(d, (G, y - eb_b[1]), eb, eb_f, ACCENT_DEEP, eb_track)
    y += (eb_b[3] - eb_b[1]) + round(ms * 0.55)

    # Айдентика SWAP Kids.
    assert mark_w <= inner, f"«SWAP Kids» шире поля ({mark_w} > {inner})"
    draw_kids_mark(d, mark, G, y)
    y += mark_h + round(ms * 0.62)

    # Строка-ход. Текст владельца (2026-09-08) длиннее одной строки — многострочный lead:
    # кегль подбирается по самой ШИРОКОЙ строке, иначе fit ужал бы 54 знака в мелочь.
    lead_lines = event["lead"].split("\n")
    widest = max(lead_lines, key=lambda t: fit(GOLOS_BOLD, t, 10_000, 40).getbbox(t)[2])
    lead_f = fit(GOLOS_BOLD, widest, round(inner * 0.9), round(ms * 0.68))
    for line in lead_lines:
        lb = lead_f.getbbox(line)
        d.text((G, y - lb[1]), line, font=lead_f, fill=ACCENT_DEEP)
        y += round((lb[3] - lb[1]) * 1.22)
    y += round(ms * 0.24)

    sub_f = fit(GOLOS_REG, event["sub"], inner, round(lead_f.size * 0.56))
    sub_b = sub_f.getbbox(event["sub"])
    d.text((G, y - sub_b[1]), event["sub"], font=sub_f, fill=MUTED)
    return y + (sub_b[3] - sub_b[1])


def _top_block_partner(base: Image.Image, event: dict[str, str]) -> int:
    """Шапка партнёрского свопа: надзаголовок → «SWAP × лого партнёра» → строка-ход → подпись.

    Лого партнёра — картинкой из photos/partners/ (обрезка по альфе), высотой чуть больше
    нашей марки; «×» между ними — Golos, приглушённый: связка, а не третий логотип.
    """
    d = ImageDraw.Draw(base)
    inner = W - 2 * G

    mark = fit_mark(round(W * 0.325), round(H * 0.12), 240)
    ms = mark.size
    _, _, mark_w, mark_h, _ = mark_metrics(mark)

    eb = event["eyebrow"].upper()
    eb_f = font(GOLOS_BOLD, round(ms * 0.175))
    eb_track = eb_f.size * EYEBROW_TRACK
    assert tracked_width(eb_f, eb, eb_track) <= inner, "надзаголовок шире поля"
    eb_b = eb_f.getbbox(eb)
    y = G_TOP
    tracked(d, (G, y - eb_b[1]), eb, eb_f, ACCENT_DEEP, eb_track)
    y += (eb_b[3] - eb_b[1]) + round(ms * 0.55)

    draw_wordmark(d, mark, G, y)
    logo = Image.open(PARTNER_LOGO).convert("RGBA")
    logo = logo.crop(logo.split()[3].getbbox())
    lh = round(mark_h * 1.30)
    logo = logo.resize((round(logo.width * lh / logo.height), lh), Image.LANCZOS)
    x_f = font(GOLOS_BOLD, round(ms * 0.52))
    xb = x_f.getbbox("×")
    xx = G + mark_w + round(ms * 0.42)
    lx = xx + (xb[2] - xb[0]) + round(ms * 0.42)
    assert lx + logo.width <= W - G, "лого партнёра не влезает справа от марки"
    lockup_cy = y + mark_h // 2
    d.text((xx, lockup_cy - (xb[3] - xb[1]) // 2 - xb[1]), "×", font=x_f, fill=MUTED)
    base.alpha_composite(logo, (lx, lockup_cy - logo.height // 2))
    y += mark_h + round(ms * 0.62)

    lead_f = fit(GOLOS_BOLD, event["lead"], round(inner * 0.9), round(ms * 0.68))
    lead_b = lead_f.getbbox(event["lead"])
    d.text((G, y - lead_b[1]), event["lead"], font=lead_f, fill=ACCENT_DEEP)
    y += (lead_b[3] - lead_b[1]) + round(ms * 0.34)

    sub_f = fit(GOLOS_REG, event["sub"], inner, round(lead_f.size * 0.56))
    sub_b = sub_f.getbbox(event["sub"])
    d.text((G, y - sub_b[1]), event["sub"], font=sub_f, fill=MUTED)
    return y + (sub_b[3] - sub_b[1])


def _band(base: Image.Image, event: dict[str, str]) -> int:
    """Плашка «когда и где» — глубокая роза под светлый текст. Возвращает верх плашки.

    Высота считается по РЕАЛЬНЫМ bbox трёх строк, а не проставляется числом: прикидка уже
    приклеивала подпись к нижнему краю (README, owner 2026-08-07).
    """
    d = ImageDraw.Draw(base)
    inner = W - 2 * G
    pad_x = round(W * 0.055)
    box_w = inner

    date_f = fit(UNBOUNDED, event["date"], box_w - 2 * pad_x, round(W * 0.052))
    time_f = font(GOLOS_MED, round(W * 0.0265))
    place_f = font(GOLOS_SEMI, round(W * 0.0265))

    rows = (
        (event["date"], date_f, ON_DEEP_ACCENT, round(W * 0.022)),
        (event["time"], time_f, ON_DEEP, round(W * 0.011)),
        (event["place"], place_f, ON_DEEP, 0),
    )
    for text, f, _, _ in rows:
        b = f.getbbox(text)
        assert b[2] - b[0] <= box_w - 2 * pad_x, f"«{text}» шире плашки"

    pad_y = round(W * 0.029)
    body_h = sum((f.getbbox(t)[3] - f.getbbox(t)[1]) + gap for t, f, _, gap in rows)
    box_h = body_h + 2 * pad_y

    y0 = H - G_BOT - box_h
    d.rounded_rectangle(
        (G, y0, W - G, y0 + box_h), radius=round(W * 0.026), fill=PRIMARY_DEEP
    )

    y = y0 + pad_y
    for text, f, fill, gap in rows:
        b = f.getbbox(text)
        d.text((G + pad_x, y - b[1]), text, font=f, fill=fill)
        y += (b[3] - b[1]) + gap
    return y0


# CTA-плашка kids-варианта — «поставь приложение» вместо даты/места (владелец поправил бриф
# 2026-09-08: это оформительский пост, не анонс события). Название из сторов — дословная строка
# владельца, уже используемая в `post_tinder_zaberem.py` («SWAP - Меняйся просто», дефис с
# пробелами — не тире, не трогать).
CTA_TITLE = "Скачай приложение"
CTA_APP_NAME = "SWAP - Меняйся просто"
CTA_STORES_TEXT = "App Store · Google Play · swapswap.ru"
# Официальные знаки — см. `brand.store_badge`. Порядок и подписи как в `post_tinder_zaberem.py`.
STORE_MARKS = (
    (HERE / "photos/store-badges/mark-apple.png", "App Store"),
    (HERE / "photos/store-badges/mark-google-play.png", "Google Play"),
)


def _band_cta(base: Image.Image, event: dict[str, str]) -> int:
    """CTA-плашка «скачай приложение» — та же геометрия, что у `_band` (глубокая роза,
    скругление, паддинги посчитаны по РЕАЛЬНОМУ bbox строк, не проставлены числом), но контент
    другой: заголовок + сторовое имя + строка сторов. `event` не используется (тексты
    статичные) — параметр только ради единого вызова `band_fn(base, event)` из `render()`.

    Строка сторов пробует влезть со знаками (`store_badge`); если ширины не хватает — ЗАМЕР, а
    не подгонка на глаз: падаем на чистый текст без знаков, тоже проверенный ассертом.
    """
    d = ImageDraw.Draw(base)
    inner = W - 2 * G
    pad_x = round(W * 0.055)
    box_w = inner
    avail = box_w - 2 * pad_x

    title_f = fit(UNBOUNDED, CTA_TITLE, avail, round(W * 0.052))
    app_f = font(GOLOS_MED, round(W * 0.0265))
    stores_f = font(GOLOS_SEMI, round(W * 0.0265))

    title_b = title_f.getbbox(CTA_TITLE)
    app_b = app_f.getbbox(CTA_APP_NAME)
    assert title_b[2] - title_b[0] <= avail, "заголовок CTA-плашки шире плашки"
    assert app_b[2] - app_b[0] <= avail, "сторовое имя шире плашки"

    # Строка сторов: сперва пробуем со знаками, меряем реальную ширину — не прикидываем.
    stores_b = stores_f.getbbox(CTA_STORES_TEXT)
    stores_row_h = stores_b[3] - stores_b[1]
    icon_gap = round(W * 0.010)
    sep = " · "
    sep_w = stores_f.getlength(sep)

    def _label_w(t: str) -> float:
        b = stores_f.getbbox(t)
        return b[2] - b[0]

    # Высота знака — от КАПС-полосы, не от полной высоты строки: bbox строки включает нижние
    # выносные (p/g/y), и знак на всю строку центрируется ниже капс-центра текста (owner
    # 2026-09-08 «лого с текстом не в линию»).
    cap_b = stores_f.getbbox("A")
    cap_h = cap_b[3] - cap_b[1]
    icon_h = round(cap_h * 1.12)
    apple = store_badge(STORE_MARKS[0][0], icon_h)
    google = store_badge(STORE_MARKS[1][0], icon_h)
    icons_w = (
        apple.width
        + icon_gap
        + _label_w(STORE_MARKS[0][1])
        + sep_w
        + google.width
        + icon_gap
        + _label_w(STORE_MARKS[1][1])
        + sep_w
        + _label_w("swapswap.ru")
    )
    use_icons = icons_w <= avail
    if not use_icons:
        assert stores_b[2] - stores_b[0] <= avail, "строка сторов шире плашки даже без знаков"

    pad_y = round(W * 0.029)
    gap1, gap2 = round(W * 0.022), round(W * 0.011)
    body_h = (
        (title_b[3] - title_b[1])
        + gap1
        + (app_b[3] - app_b[1])
        + gap2
        + stores_row_h
    )
    box_h = body_h + 2 * pad_y

    y0 = H - G_BOT - box_h
    d.rounded_rectangle(
        (G, y0, W - G, y0 + box_h), radius=round(W * 0.026), fill=PRIMARY_DEEP
    )

    y = y0 + pad_y
    d.text((G + pad_x, y - title_b[1]), CTA_TITLE, font=title_f, fill=ON_DEEP_ACCENT)
    y += (title_b[3] - title_b[1]) + gap1
    d.text((G + pad_x, y - app_b[1]), CTA_APP_NAME, font=app_f, fill=ON_DEEP)
    y += (app_b[3] - app_b[1]) + gap2

    if use_icons:
        x = float(G + pad_x)
        # Центр знака = центр капс-полосы строки (та же координатная база, что у d.text ниже).
        oy = y - stores_b[1]
        icon_cy = oy + (cap_b[1] + cap_b[3]) // 2
        for (_, label), icon in zip(STORE_MARKS, (apple, google)):
            base.alpha_composite(icon, (round(x), icon_cy - icon.height // 2))
            x += icon.width + icon_gap
            d.text((round(x), y - stores_b[1]), label, font=stores_f, fill=ON_DEEP)
            x += _label_w(label) + sep_w
            d.text((round(x - sep_w), y - stores_b[1]), sep, font=stores_f, fill=ON_DEEP)
        d.text((round(x), y - stores_b[1]), "swapswap.ru", font=stores_f, fill=ON_DEEP)
    else:
        d.text((G + pad_x, y - stores_b[1]), CTA_STORES_TEXT, font=stores_f, fill=ON_DEEP)
    return y0


# ── Веер карточек из СКРИНШОТОВ ЛЕНТЫ ───────────────────────────────────────────────────────
# Композиция и материал — от владельца (2026-08-17): «карточки надо взять со скринов прям как в
# апке». Поэтому здесь НЕ `brand.render_card`: тот рисует нашу упрощённую карточку (фото + имя +
# цена), а на плакате нужна настоящая — с чипом «Примерить», автором, размером и состоянием.
# Перерисовать её примитивом значило бы поддерживать вторую копию экрана ленты, которая начнёт
# расходиться с приложением с первой же правки `SwipeCard.tsx`.
#
# Отсюда же следует, что цена, размер и состояние на плакате не могут наврать: это буквально
# пиксели прода, а не набранный вручную текст.
#
# ЧТО НА ФОТО — ВЕЩИ РЕАЛЬНЫХ ЮЗЕРОВ. Владелец взял риск на себя (2026-08-17), см. D-101.

# Порядок и состав — с эталонного коллажа владельца (2026-08-17), слева направо:
# кардиган · пальто · ПЛАТЬЕ (герой) · свитшот · свитер.
# Первым рисуем дальние, героя последним, поэтому строки идут не в порядке следования на кадре.
FAN = (
    ("cardigan-yellow.webp", 0.78, 16.0, -0.72, 0.05),
    ("sweater-burgundy.webp", 0.78, -16.0, 0.72, 0.05),
    ("coat-brown.webp", 0.87, 9.0, -0.38, -0.01),
    ("sweatshirt-blue.webp", 0.87, -9.0, 0.38, -0.01),
    # Герой БЕЗ наклона (owner 2026-08-17). Соседи наклонены, и прямая карточка в центре
    # читается не «забыли повернуть», а «эта — главная»: веер расходится от неё.
    ("dress-summer.webp", 1.0, 0.0, 0.0, 0.0),
)

# Веер SWAP Kids — те же пять позиций (scale/угол/dx/dy НЕ трогаем, геометрия не зависит от
# содержимого), источник — `photos/feed-shots-kids/`, вырезка через `card_from_shot_kids`
# (фикс-бокс, см. brand.py). kids-1 «Детское платье с цветами» — герой, по требованию
# владельца (2026-09-08): kids-1 обязана быть обложкой веера.
#
# ⚠️ РАЗЛИЧИЕ С D-101, НЕ МОЙ ВЕРДИКТ. D-101 разрешал реальные ВЕЩИ юзеров на плакате. В этих
# пяти кадрах, в отличие от `feed-shots/` (там на карточке-герое тестовый аккаунт SwapSwap с
# иконкой-буквой), в чипе автора у 4 из 5 карточек — РЕАЛЬНОЕ ФОТО ЛИЦА (Ралия — kids-1/3/4,
# Альбина — kids-5; у Ани, kids-2, аватар-буква). Лицо маленькое, но узнаваемое при печати
# крупным форматом/просмотре в галерее. Это новый риск, которого не было в обычном варианте —
# передаю в `ads-compliance` (model release), решение не моё.
FAN_KIDS = (
    ("kids-2.app.jpg", 0.78, 16.0, -0.72, 0.05),
    ("kids-3.app.jpg", 0.78, -16.0, 0.72, 0.05),
    ("kids-4.app.jpg", 0.87, 9.0, -0.38, -0.01),
    ("kids-5.app.jpg", 0.87, -9.0, 0.38, -0.01),
    ("kids-1.app.jpg", 1.0, 0.0, 0.0, 0.0),
)

# Вариант рендера: словарь текстов, набор карточек веера, папка со скринами, функция вырезки
# карточки, соотношение ГОТОВОЙ (после обрезки под кнопки) карточки. Обычный вариант — байт-в-
# байт то же поведение, что было до параметризации; просто явные аргументы вместо глобалов.
def _render_standup_gig() -> Path:
    """Афиша «SWAP STANDUP» в Jeffrey's — раскладка owner (2026-09-16, пятый заход):
    СВЕРХУ два лого (наш вордмарк × губы «Подруги подруг»), НИЖЕ стек действий
    «отдай/забери» (owner-approved пара, give/take-цвета), имя события — строкой под
    стеком, плита даты внизу. Губы — чужой знак, цвета не трогаем.

    История заходов: v1 конвейер («скучно, веер 100500 раз»), v2 гиг-сэндвич («не понятно
    про что»), v3 «ПОСМЕЙСЯ» (комика не будет — комедию не обещать), v4 стек без лого
    сверху. Композиция v5 — прямая раскладка владельца.
    """
    ev = EVENT_STANDUP
    im = Image.new("RGBA", (W, H), (*BG, 255))
    d = ImageDraw.Draw(im)

    band_h = round(H * 0.045)
    marquee_band(im, 0, band_h, ACCENT, INK, fpx=round(band_h * 0.42), gap=round(band_h * 0.6))
    inner = W - 2 * G

    # Локап двух лого: вордмарк × губы, группой по центру.
    mark = fit_mark(round(W * 0.34), round(H * 0.13), 240)
    ms = mark.size
    _, _, mark_w, mark_h, _ = mark_metrics(mark)
    logo = Image.open(PARTNER_LOGO).convert("RGBA")
    logo = logo.crop(logo.split()[3].getbbox())
    lh = round(mark_h * 1.55)
    logo = logo.resize((round(logo.width * lh / logo.height), lh), Image.LANCZOS)
    x_f = font(GOLOS_BOLD, round(ms * 0.55))
    xb = x_f.getbbox("×")
    gap = round(ms * 0.5)
    total_w = mark_w + gap + (xb[2] - xb[0]) + gap + logo.width
    assert total_w <= inner, f"локап шире поля ({total_w} > {inner})"
    lx = G + (inner - total_w) // 2
    y = band_h + round(H * 0.055)
    lockup_cy = y + max(mark_h, logo.height) // 2
    draw_wordmark(d, mark, lx, lockup_cy - mark_h // 2)
    xx = lx + mark_w + gap
    d.text((xx - xb[0], lockup_cy - (xb[3] - xb[1]) // 2 - xb[1]), "×", font=x_f, fill=MUTED)
    im.alpha_composite(logo, (xx + (xb[2] - xb[0]) + gap, lockup_cy - logo.height // 2))
    y += max(mark_h, logo.height) + round(H * 0.055)

    # Стек действий (owner-approved пара; зелёный ТОЛЬКО про «отдаю» — DESIGN.md).
    stack = (
        ("ОТДАЙ", GIVE_DEEP),
        ("ЧТО НЕ НОСИШЬ", INK),
        ("ЗАБЕРИ", ACCENT_DEEP),
        ("ЧТО ПОНРАВИТСЯ", INK),
    )
    size = 220
    while size > 40:
        f = font(UNBOUNDED, size)
        if max(d.textlength(t, font=f) for t, _ in stack) <= inner:
            break
        size -= 3
    ref = f.getbbox("Н")
    line_h = round((ref[3] - ref[1]) * 1.30)
    y -= ref[1]
    for text, fill in stack:
        d.text((G - ref[0], y), text, font=f, fill=fill)
        y += line_h
    y = y - line_h + ref[3] + round(H * 0.045)

    # Имя события — крупно и нарядно (owner: «покрасивее и побольше»): Unbounded во всю
    # ширину, «SWAP» ink + «STANDUP» глубокой розой; пояснение мелкой строкой под ним.
    name_words = (("SWAP", INK), ("STANDUP", ACCENT_DEEP))
    nsize = 200
    while nsize > 40:
        nf = font(UNBOUNDED, nsize)
        space_w = round(nsize * 0.30)
        nw = sum(d.textlength(t, font=nf) for t, _ in name_words) + space_w
        if nw <= inner:
            break
        nsize -= 3
    nb = nf.getbbox("SWAP STANDUP")
    nx = G + (inner - nw) // 2
    for t, fill in name_words:
        d.text((nx, y - nb[1]), t, font=nf, fill=fill)
        nx += d.textlength(t, font=nf) + space_w
    y += (nb[3] - nb[1]) + round(H * 0.022)

    desc = "своп одежды в кофейне"
    desc_f = font(GOLOS_MED, 38)
    db = desc_f.getbbox(desc)
    d.text((G + (inner - (db[2] - db[0])) // 2 - db[0], y - db[1]), desc, font=desc_f, fill=MUTED)

    _band(im, ev)

    OUT.mkdir(exist_ok=True)
    path = OUT / f"poster-{ev['slug']}-1080x1350.png"
    im.convert("RGB").save(path)
    return path


VARIANTS = {
    "default": {
        "event": EVENT,
        "fan": FAN,
        "shots_dir": "feed-shots",
        "card_loader": card_from_shot,
        "card_ratio_cut": CARD_RATIO_SHOT * CARD_CUT,
        "top_fn": _top_block,
        "band_fn": _band,
    },
    "kids": {
        "event": EVENT_KIDS,
        "fan": FAN_KIDS,
        "shots_dir": "feed-shots-kids",
        "card_loader": card_from_shot_kids,
        "card_ratio_cut": KIDS_CARD_RATIO_CUT,
        "top_fn": _top_block_kids,
        "band_fn": _band_cta,
    },
}


def _fan_extent(
    fan: tuple[tuple[str, float, float, float, float], ...], ratio: float
) -> tuple[float, float, float, float]:
    """Габарит веера в долях ширины карточки-героя: (влево, вправо, вверх, вниз) от центра.

    Соотношение сторон берётся у САМОЙ вырезки (`CARD_BOX`/`KIDS_CARD_BOX`), а не у `CARD_RATIO`
    из `brand.py`: на плакате настоящая карточка приложения, и её пропорции задаёт экран, а не
    наш примитив. `Image.rotate(expand=True)` расширяет холст ровно до `w·|cos| + h·|sin|` —
    отсюда формула, а не замеры на глаз.
    """
    left = right = up = down = 0.0
    for _, scale, ang, dx, dy in fan:
        c = abs(math.cos(math.radians(ang)))
        s = abs(math.sin(math.radians(ang)))
        w = scale * c + scale * ratio * s
        h = scale * s + scale * ratio * c
        left = max(left, w / 2 - dx)
        right = max(right, w / 2 + dx)
        up = max(up, h / 2 - dy)
        down = max(down, h / 2 + dy)
    return left, right, up, down


def _fan(
    base: Image.Image,
    cw: int,
    cx: int,
    cy: int,
    fan: tuple[tuple[str, float, float, float, float], ...],
    shots_dir: Path,
    card_loader,
) -> tuple[int, int, int, int]:
    """Рисует веер, возвращает общий габарит."""
    boxes = []
    for name, scale, ang, dx, dy in fan:
        card = card_loader(shots_dir / name, round(cw * scale))
        boxes.append(place(base, card, ang, cx + round(cw * dx), cy + round(cw * dy)))
    return (
        min(b[0] for b in boxes),
        min(b[1] for b in boxes),
        max(b[2] for b in boxes),
        max(b[3] for b in boxes),
    )


def render(variant: str = "default") -> Path:
    v = VARIANTS[variant]
    event, fan, shots_dir, card_loader, ratio, top_fn, band_fn = (
        v["event"],
        v["fan"],
        PHOTOS / v["shots_dir"],
        v["card_loader"],
        v["card_ratio_cut"],
        v["top_fn"],
        v["band_fn"],
    )

    base = Image.new("RGBA", (W, H), (*BG, 255))
    top = top_fn(base, event)
    band_top = band_fn(base, event)

    # Веер — герой в оставшемся окне. Его размер ВЫВОДИТСЯ из окна, а не задаётся долей ширины:
    # кегли в шапке подбираются под текст, значит окно плавает от события к событию, и
    # фиксированная доля рано или поздно упирается в плашку.
    left, right, up, down = _fan_extent(fan, ratio)
    # Просветы РАЗНЫЕ. Сверху веер отделяется от шапки — там стык двух блоков, и тесно ему
    # нельзя (owner 2026-08-17: «хедер скучкован, дай воздуха»). Снизу отделять не от чего:
    # плашка сама по себе плотное тёмное пятно и держит границу. Одинаковые просветы съедали
    # высоту, которой веер не хватало, чтобы дотянуться до полей — и он висел в середине с
    # пустыми боками.
    free_top = top + round(W * 0.045)
    free_bot = band_top - round(W * 0.012)
    avail_w, avail_h = W - 2 * G, free_bot - free_top
    # Допуск 2px: формула даёт габарит в вещественных числах, а PIL округляет размер повёрнутого
    # холста ВВЕРХ и центрует целочисленным делением. Без допуска ассерт ниже ловит промах в
    # один пиксель — и правильно ловит, но чинить это подгонкой числа значило бы отключить
    # проверку.
    slack = 2
    cw = round(min((avail_h - slack) / (up + down), (avail_w - slack) / (left + right)))
    # Центруем ГАБАРИТ веера, а не карточку-героя: веер несимметричен (соседей слева двое,
    # справа один), и по центру героя он выглядит уехавшим вправо.
    cx = round(G + left * cw + (avail_w - (left + right) * cw) / 2)
    cy = round(free_top + up * cw + (avail_h - (up + down) * cw) / 2)
    box = _fan(base, cw, cx, cy, fan, shots_dir, card_loader)

    # Веер не имеет права налезть ни на шапку, ни на плашку, ни вылезти за холст. Проверяем, а не
    # смотрим глазами: наклонённая карточка растёт габаритом от угла поворота, и «на глаз
    # влезает» перестаёт быть правдой от смены кегля в шапке.
    assert box[1] >= free_top, f"веер налез на шапку ({box[1]} < {free_top})"
    assert box[3] <= free_bot, f"веер налез на плашку ({box[3]} > {free_bot})"
    assert box[0] >= 0 and box[2] <= W, "веер вылез за холст по горизонтали"

    OUT.mkdir(exist_ok=True)
    path = OUT / f"poster-{event['slug']}-{W}x{H}.png"
    base.convert("RGB").save(path, "PNG")
    return path


if __name__ == "__main__":
    for variant in ("default", "kids"):
        p = render(variant)
        print(f"✓ {p.relative_to(HERE)}  ({p.stat().st_size // 1024} КБ)")
    p = _render_standup_gig()
    print(f"✓ {p.relative_to(HERE)}  ({p.stat().st_size // 1024} КБ)")
