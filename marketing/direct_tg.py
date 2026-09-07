"""Креативы для НОВОЙ Телеграм-кампании Директа — язык буклета (owner 2026-08-12).

    cd marketing && ../backend/.venv/bin/python direct_tg.py

Первая ТГ-кампания (swap_tg_all, 713414644, показы 11–13.08.2026) закрыта: CPC 50,21₽ при
CTR 0,41% (21 клик / 5118 показов) — сверено с кабинетом 2026-09-07, прежняя запись «0,44%»
была по памяти и не совпадает ни с одним днём (11.08 — 0,38%, 12.08 — 0,64%). Сравнение с
4,50₽ на поиске — не like-for-like: другой инвентарь и другой аукцион.
Креативы для перезапуска собраны по мотивам буклета для кафе (booklet.py), который владелец
уже согласовал: живая колода (платье + выглядывающий детский чип «8 баллов»), строка-ход
«Это платье отдают даром» и фирменная маркиза внизу. Отличия от буклета — только те, что
диктует площадка: без QR (клик и есть переход), «Казань» в подписи (гео кампании).

Основной формат кампании — 16:9 (owner 2026-08-12); квадрат лежит рядом на случай
квадратного слота. Геометрия — по выверенным форматам direct_app.py. «Тиндер для твоего
гардероба» — в подписи: решение владельца держать фразу (memory marketing-tinder-phrase)
не про конкретное место на кадре.
"""

from __future__ import annotations

from pathlib import Path

from brand import (
    ACCENT,
    ACCENT_DEEP,
    BG,
    CARD_RATIO,
    GOLOS_BOLD,
    GOLOS_MED,
    INK,
    MUTED,
    deck,
    draw_wordmark,
    fit,
    fit_lines,
    fit_mark,
    mark_metrics,
    marquee_band,
)
from PIL import Image, ImageDraw, ImageFont

HERE = Path(__file__).parent
PHOTOS = HERE / "photos"
OUT = HERE / "direct-tg"

SAFE = 0.88  # Директ подрезает под блоки — смысловое держим внутри (как в direct_app)

LEAD = ("Это платье отдают даром.", "Забери в приложении.")
SUB = "Тиндер для твоего гардероба · Бесплатно · Казань"


def _deck(base: Image.Image, cw: int, cx: int, cy: int) -> tuple[int, int, int, int]:
    """Колода как на буклете: платье + живая детская карточка сзади (чип «8 баллов» целиком)."""
    return deck(
        base,
        cw,
        cx,
        cy,
        PHOTOS / "dress.jpg",
        "Платье",
        "Почти новое · рядом",
        "12 баллов",
        back=(PHOTOS / "kids-dress.jpg", "", "", "8 баллов"),
        back_offset=0.30,
    )


def _band(base: Image.Image) -> int:
    """Маркиза внизу во всю ширину. Возвращает её верхнюю границу."""
    band_h = round(base.height * 0.074)
    y0 = base.height - band_h
    marquee_band(base, y0, band_h, ACCENT, INK, fpx=round(band_h * 0.42), gap=round(band_h * 0.33))
    return y0


def _lead_block(
    d: ImageDraw.ImageDraw, x: int, y: int, col: int, start: int
) -> tuple[int, int, ImageFont.FreeTypeFont]:
    """Строка-ход (вторая строка розой, как нижняя строка вордмарка) + подпись.
    Возвращает (низ блока, ширина, шрифт заголовка)."""
    head = fit_lines(GOLOS_BOLD, LEAD, col, start)
    step = round(head.size * 1.14)
    for i, line in enumerate(LEAD):
        b = head.getbbox(line)
        fill = INK if i == 0 else ACCENT_DEEP
        d.text((x - b[0], y + i * step - b[1]), line, font=head, fill=fill)
    bottom = y + step + head.size

    sub = fit(GOLOS_MED, SUB, col, max(12, round(head.size * 0.40)))
    gap = round(head.size * 0.45)
    sb = sub.getbbox(SUB)
    d.text((x - sb[0], bottom + gap - sb[1]), SUB, font=sub, fill=MUTED)
    width = max(max(head.getbbox(t)[2] for t in LEAD), sb[2] - sb[0])
    return bottom + gap + sub.size, width, head


def render_square(name: str) -> None:
    """1:1 — вордмарк сверху слева, колода справа, текст между колодой и маркизой."""
    w = h = 1080
    base = Image.new("RGBA", (w, h), (*BG, 255))
    pad = round(w * (1 - SAFE) / 2)

    mark = fit_mark(round(w * 0.24), round(h * 0.10), round(h * 0.062))
    _, _, mark_w, mark_h, _ = mark_metrics(mark)

    # Правее и ниже, чем квадрат direct_app (0.64/0.36): живая задняя карточка с
    # back_offset=0.30 шире призрака и иначе задевает вордмарк.
    box = _deck(base, round(w * 0.44), round(w * 0.68), round(h * 0.40))

    d = ImageDraw.Draw(base)
    draw_wordmark(d, mark, pad, pad)
    band_top = _band(base)

    col = w - 2 * pad
    y = box[3] + round(h * 0.03)
    floor = band_top - round(h * 0.025)
    room = int((floor - y) / (1.14 + 1 + 0.52 + 0.38))
    bottom, text_w, head = _lead_block(d, pad, y, col, min(round(h * 0.085), room))

    assert not (box[0] < pad + mark_w and box[1] < pad + mark_h), f"{name}: колода накрыла вордмарк"
    assert box[2] < w + pad, f"{name}: колода вылезла вправо"
    assert bottom <= floor, f"{name}: текст лёг на маркизу ({bottom} > {floor})"
    assert pad + text_w <= w - pad, f"{name}: текст шире безопасной зоны"
    _save(base, name, head.size)


def render_wide(name: str) -> None:
    """16:9 — колода слева, справа вордмарк над строкой-ходом (как render_wide в direct_app)."""
    w, h = 1920, 1080
    base = Image.new("RGBA", (w, h), (*BG, 255))
    pad = round(h * (1 - SAFE) / 2)

    band_top = _band(base)
    usable_h = band_top  # смысловое живёт над маркизой

    cw = round(usable_h * 0.72 / CARD_RATIO)
    # Центр колоды чуть правее, чем в direct_app (0.27W): живая задняя карточка с
    # back_offset=0.30 уезжает влево дальше призрака.
    box = _deck(base, cw, round(w * 0.30), usable_h // 2)

    d = ImageDraw.Draw(base)
    x0 = box[2] + round(w * 0.045)
    col = w - pad - x0

    mark = fit_mark(round(col * 0.34), round(h * 0.16), round(h * 0.085))
    _, _, mark_w, mark_h, _ = mark_metrics(mark)

    head_probe = fit_lines(GOLOS_BOLD, LEAD, col, round(h * 0.10))
    block_h = (
        mark_h
        + round(h * 0.06)
        + round(head_probe.size * 1.14)
        + head_probe.size
        + round(head_probe.size * 0.45)
        + round(head_probe.size * 0.40)
    )
    y = (usable_h - block_h) // 2

    draw_wordmark(d, mark, x0, y)
    bottom, text_w, head = _lead_block(d, x0, y + mark_h + round(h * 0.06), col, round(h * 0.10))

    assert box[0] > -pad, f"{name}: колода вылезла влево"
    assert x0 + text_w <= w - pad, f"{name}: текст вылез вправо"
    assert x0 + mark_w <= w - pad, f"{name}: вордмарк вылез вправо"
    assert bottom <= band_top - round(h * 0.02), f"{name}: текст лёг на маркизу"
    assert y >= pad, f"{name}: блок вылез вверх"
    _save(base, name, head.size)


def _save(base: Image.Image, name: str, head_pt: int) -> None:
    OUT.mkdir(exist_ok=True)
    out = OUT / name
    size_kb = out.stat().st_size // 1024 if out.exists() else 0
    base.convert("RGB").save(out, "PNG", optimize=True)
    size_kb = out.stat().st_size // 1024
    print(f"{name}: {base.width}×{base.height} · {size_kb} КБ · заголовок {head_pt}pt")


if __name__ == "__main__":
    render_wide("tg-16x9.png")
    render_square("tg-1x1.png")
