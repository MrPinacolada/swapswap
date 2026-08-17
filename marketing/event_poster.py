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
    ACCENT_DEEP,
    BG,
    GOLOS_BOLD,
    GOLOS_MED,
    GOLOS_REG,
    GOLOS_SEMI,
    INK,
    MUTED,
    ON_DEEP,
    ON_DEEP_ACCENT,
    PRIMARY_DEEP,
    UNBOUNDED,
    draw_wordmark,
    fit,
    fit_mark,
    font,
    mark_metrics,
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

EYEBROW_TRACK = 0.09  # em — капслок без разрядки слипается


def _top_block(base: Image.Image) -> int:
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
    eb = EVENT["eyebrow"].upper()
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
    host_b = host_f.getbbox(EVENT["host"])
    host_x = G + mark_w + round(ms * 0.40)
    assert host_x + (host_b[2] - host_b[0]) <= W - G, (
        "«{}» не влезает справа от марки".format(EVENT["host"])
    )
    # Центруем по локапу, а не по верхней строке: марка двухэтажная, и подпись, посаженная по
    # первой строке, выглядит уехавшей вверх.
    host_y = y + (mark_h - (host_b[3] - host_b[1])) // 2 - host_b[1]
    d.text((host_x, host_y), EVENT["host"], font=host_f, fill=INK)
    y += mark_h + round(ms * 0.62)

    # Строка-ход. Заголовок обязан сказать, ЧТО ДЕЛАТЬ (README, owner 2026-08-10).
    lead_f = fit(GOLOS_BOLD, EVENT["lead"], round(inner * 0.9), round(ms * 0.68))
    lead_b = lead_f.getbbox(EVENT["lead"])
    d.text((G, y - lead_b[1]), EVENT["lead"], font=lead_f, fill=ACCENT_DEEP)
    y += (lead_b[3] - lead_b[1]) + round(ms * 0.34)

    sub_f = fit(GOLOS_REG, EVENT["sub"], inner, round(lead_f.size * 0.56))
    sub_b = sub_f.getbbox(EVENT["sub"])
    d.text((G, y - sub_b[1]), EVENT["sub"], font=sub_f, fill=MUTED)
    return y + (sub_b[3] - sub_b[1])


def _band(base: Image.Image) -> int:
    """Плашка «когда и где» — глубокая роза под светлый текст. Возвращает верх плашки.

    Высота считается по РЕАЛЬНЫМ bbox трёх строк, а не проставляется числом: прикидка уже
    приклеивала подпись к нижнему краю (README, owner 2026-08-07).
    """
    d = ImageDraw.Draw(base)
    inner = W - 2 * G
    pad_x = round(W * 0.055)
    box_w = inner

    date_f = fit(UNBOUNDED, EVENT["date"], box_w - 2 * pad_x, round(W * 0.052))
    time_f = font(GOLOS_MED, round(W * 0.0265))
    place_f = font(GOLOS_SEMI, round(W * 0.0265))

    rows = (
        (EVENT["date"], date_f, ON_DEEP_ACCENT, round(W * 0.022)),
        (EVENT["time"], time_f, ON_DEEP, round(W * 0.011)),
        (EVENT["place"], place_f, ON_DEEP, 0),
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

# Мерки карточки, снятые с эталонного кадра iPhone 16e @3x (1170×2532): сама карточка 1097×1791,
# радиус 72px (`radius.xl` = 24pt из mobile/src/theme.ts × 3), кнопки деки «мимо»/«беру» начинаются
# за 91px до её низа. Держим ДОЛЯМИ от ширины карточки, а не пикселями: скриншоты приходят
# по-разному обрезанными и отмасштабированными (владелец шлёт то весь экран в 62%, то одну
# карточку), и абсолютные числа подошли бы ровно к одному кадру из пяти.
CARD_RATIO_SHOT = (
    1791 / 1097
)  # высота карточки к ширине — им же проверяем, что нашли карточку
CARD_R_RATIO = 72 / 1097
# Низ вырезки ВЫШЕ настоящего низа карточки. Круглые кнопки лежат в приложении ПОВЕРХ нижней
# кромки, половиной на фоне страницы, и вырезка по настоящему краю тащит их верхние половинки —
# полукруги, которые читаются как брак печати. На карточке остаётся всё, что описывает вещь
# (цена, «Примерить», название, автор, размер, состояние); органы управления декой к ней
# отношения не имеют.
CARD_CUT = 1693 / 1791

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


def _find_card(im: Image.Image) -> tuple[int, int, int, int]:
    """Границы карточки в кадре — сканом по фону `#f4ebef`, а не отмеренные на глаз.

    По горизонтали хватает одной строки на 40% высоты: там гарантированно фото вещи. По вертикали
    сложнее — в кадр попадают то шапка «Лента», то таб-бар, поэтому берём не первый и последний
    не-фоновый пиксель, а САМЫЙ ДЛИННЫЙ непрерывный блок: карточка выше любого другого элемента.
    """
    px = im.load()
    bg = (244, 235, 239)

    def near(p: tuple[int, ...]) -> bool:
        return all(abs(a - b) <= 12 for a, b in zip(p[:3], bg))

    row = int(im.height * 0.40)
    xs = [x for x in range(im.width) if not near(px[x, row])]
    assert xs, "в кадре не нашлось карточки: строка на 40% высоты вся фоновая"
    left, right = xs[0], xs[-1]

    col = (left + right) // 2
    ys = [y for y in range(im.height) if not near(px[col, y])]
    runs, start = [], ys[0]
    for a, b in zip(ys, ys[1:]):
        if b - a > 15:
            runs.append((start, a))
            start = b
    runs.append((start, ys[-1]))
    top, bottom = max(runs, key=lambda r: r[1] - r[0])
    return left, top, right, bottom


def _card_from_shot(name: str, cw: int) -> Image.Image:
    """Карточка ленты, вырезанная из скриншота и скруглённая по радиусу приложения."""
    shot = Image.open(PHOTOS / "feed-shots" / name).convert("RGB")
    left, top, right, bottom = _find_card(shot)
    w, h = right - left, bottom - top
    # Соотношение сторон — единственная проверка, что скан нашёл именно карточку, а не что-то
    # другое. Без неё кривой кадр молча уехал бы в плакат обрезком.
    assert abs(h / w - CARD_RATIO_SHOT) < 0.06, (
        f"{name}: найден блок {w}x{h} (соотн {h / w:.3f}), а у карточки {CARD_RATIO_SHOT:.3f} — "
        "скан зацепил не карточку"
    )
    card = shot.crop((left, top, right, top + round(h * CARD_CUT)))
    scale = cw / card.width
    card = card.resize((cw, round(card.height * scale)), Image.LANCZOS)
    out = Image.new("RGBA", card.size, (0, 0, 0, 0))
    mask = Image.new("L", card.size, 0)
    ImageDraw.Draw(mask).rounded_rectangle(
        (0, 0, card.width - 1, card.height - 1),
        radius=round(CARD_R_RATIO * cw),
        fill=255,
    )
    out.paste(card, (0, 0), mask)
    return out


def _fan_extent() -> tuple[float, float, float, float]:
    """Габарит веера в долях ширины карточки-героя: (влево, вправо, вверх, вниз) от центра.

    Соотношение сторон берётся у САМОЙ вырезки (`CARD_BOX`), а не у `CARD_RATIO` из `brand.py`:
    на плакате теперь настоящая карточка приложения, и её пропорции задаёт экран, а не наш
    примитив. `Image.rotate(expand=True)` расширяет холст ровно до `w·|cos| + h·|sin|` — отсюда
    формула, а не замеры на глаз.
    """
    ratio = CARD_RATIO_SHOT * CARD_CUT
    left = right = up = down = 0.0
    for _, scale, ang, dx, dy in FAN:
        c = abs(math.cos(math.radians(ang)))
        s = abs(math.sin(math.radians(ang)))
        w = scale * c + scale * ratio * s
        h = scale * s + scale * ratio * c
        left = max(left, w / 2 - dx)
        right = max(right, w / 2 + dx)
        up = max(up, h / 2 - dy)
        down = max(down, h / 2 + dy)
    return left, right, up, down


def _fan(base: Image.Image, cw: int, cx: int, cy: int) -> tuple[int, int, int, int]:
    """Рисует веер, возвращает общий габарит."""
    boxes = []
    for name, scale, ang, dx, dy in FAN:
        card = _card_from_shot(name, round(cw * scale))
        boxes.append(place(base, card, ang, cx + round(cw * dx), cy + round(cw * dy)))
    return (
        min(b[0] for b in boxes),
        min(b[1] for b in boxes),
        max(b[2] for b in boxes),
        max(b[3] for b in boxes),
    )


def render() -> Path:
    base = Image.new("RGBA", (W, H), (*BG, 255))
    top = _top_block(base)
    band_top = _band(base)

    # Веер — герой в оставшемся окне. Его размер ВЫВОДИТСЯ из окна, а не задаётся долей ширины:
    # кегли в шапке подбираются под текст, значит окно плавает от события к событию, и
    # фиксированная доля рано или поздно упирается в плашку.
    left, right, up, down = _fan_extent()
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
    box = _fan(base, cw, cx, cy)

    # Веер не имеет права налезть ни на шапку, ни на плашку, ни вылезти за холст. Проверяем, а не
    # смотрим глазами: наклонённая карточка растёт габаритом от угла поворота, и «на глаз
    # влезает» перестаёт быть правдой от смены кегля в шапке.
    assert box[1] >= free_top, f"веер налез на шапку ({box[1]} < {free_top})"
    assert box[3] <= free_bot, f"веер налез на плашку ({box[3]} > {free_bot})"
    assert box[0] >= 0 and box[2] <= W, "веер вылез за холст по горизонтали"

    OUT.mkdir(exist_ok=True)
    path = OUT / f"poster-{EVENT['slug']}-{W}x{H}.png"
    base.convert("RGB").save(path, "PNG")
    return path


if __name__ == "__main__":
    p = render()
    print(f"✓ {p.relative_to(HERE)}  ({p.stat().st_size // 1024} КБ)")
