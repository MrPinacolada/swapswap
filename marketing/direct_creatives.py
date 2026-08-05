"""Изображения для объявлений Яндекс.Директа на посадочную /zaberem.

    cd marketing && ../backend/.venv/bin/python direct_creatives.py

Директ просит до 5 изображений и явно рекомендует дать горизонтальные, вертикальные и
квадратные — блоки размещения имеют разные пропорции, и недостающую он либо обрежет сам, либо
не покажет объявление вовсе. Отсюда набор ниже.

ПРИНИМАЕМЫЕ ПРОПОРЦИИ (проверять в справке перед правкой — Директ их меняет):
  • стандартные 1:1, 4:3, 3:4 — сторона от 450 до 5000 px;
  • широкоформатное 16:9 — от 1080×607.
Все размеры ниже с запасом внутри этих рамок.

────────────────────────────────────────────────────────────────────────────────────────────
ПОЧЕМУ ТИПОГРАФИКА, А НЕ ФОТО

1. Лицензия. Фото со стоков в ПЛАТНОЙ рекламе — отдельный разговор с правами, а если в кадре
   узнаваемый человек, то ещё и с его согласием. Своя типографика этого вопроса не создаёт.
2. Кампания идёт только на Поиске (owner-решение под бюджет 2000 ₽), а там изображение
   показывается редко и мелко. Вкладываться в фотопродакшн ради этого нечего.
3. Узнаваемость. Человек кликает объявление и попадает на страницу с той же бумагой, тем же
   вордмарком и той же розой. Совпадение картинки с посадочной снижает отказы.

Когда дойдёт до РСЯ — вернуться к фото, там оно решает.

ВОРДМАРК И ПАЛИТРА — из `brand.py`, они общие с обложкой ВК и с лендингом. Не подбирать заново:
метрики скопированы с `HeroSection.vue`, и логотип без пары «чёрный + роза» со сдвигом
перестаёт быть логотипом (owner 2026-08-03).

ТЕКСТ. Обещаний срока нет намеренно: объявленный срок становится договорным (ст. 27-28 ЗоЗПП),
а мощность выездов плавающая. «Бесплатно» — правда без оговорок, иначе слово пришлось бы снять.
"""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from brand import (
    ACCENT_DEEP,
    BG,
    GOLOS_BOLD,
    GOLOS_MED,
    INK,
    MARK_LINE_STEP,
    MUTED,
    draw_wordmark,
    fit,
    fit_lines,
    fit_mark,
    mark_metrics,
)

HERE = Path(__file__).parent

# Доля кадра, внутри которой держим всё смысловое. Директ подрезает картинку под пропорции
# конкретного блока, и прижатый к краю текст в этой обрезке теряется первым.
SAFE = 0.86

SUB = "Бесплатно · Казань · приедем сами"

# Переносы заданы РУКАМИ, а не автопереносом: строки должны рваться по смыслу («Заберём вещи,» /
# «которые жалко выбросить»), иначе в узком кадре получается «Заберём вещи, которые / жалко».
HEAD_NARROW = ("Заберём вещи,", "которые жалко", "выбросить")
HEAD_WIDE = ("Заберём вещи, которые", "жалко выбросить")


def _draw_head(
    d: ImageDraw.ImageDraw,
    lines: tuple[str, ...],
    font: ImageFont.FreeTypeFont,
    x: int,
    y: int,
    step: int,
) -> int:
    """Рисует заголовок сверху вниз, последняя строка — розой. Возвращает нижнюю границу."""
    for i, line in enumerate(lines):
        b = font.getbbox(line)
        color = ACCENT_DEEP if i == len(lines) - 1 else INK
        d.text((x - b[0], y - b[1]), line, font=font, fill=color)
        y += step
    return y - step + font.size


def render_stacked(w: int, h: int, name: str) -> None:
    """Квадрат и вертикаль: вордмарк сверху, заголовок под ним, подпись внизу.

    Колонкой, а не двумя блоками в ряд: при ширине, близкой к высоте, две колонки дают по
    12-14 знаков в строке, и заголовок рассыпается в лесенку из огрызков.
    """
    img = Image.new("RGB", (w, h), BG)
    d = ImageDraw.Draw(img)

    pad = round(w * (1 - SAFE) / 2)
    col = w - 2 * pad

    mark_font = fit_mark(round(col * 0.42), round(h * 0.2), round(h * 0.14))
    _, _, mark_w, mark_h, _ = mark_metrics(mark_font)

    head_font = fit_lines(GOLOS_BOLD, HEAD_NARROW, col, round(h * 0.11))
    head_step = round(head_font.size * 1.2)
    head_h = head_step * (len(HEAD_NARROW) - 1) + head_font.size

    sub_font = fit(GOLOS_MED, SUB, col, max(12, round(head_font.size * 0.42)))

    gap_mark = round(h * 0.055)
    gap_sub = round(h * 0.045)
    block_h = mark_h + gap_mark + head_h + gap_sub + sub_font.size
    y = (h - block_h) // 2

    draw_wordmark(d, mark_font, pad, y)
    y += mark_h + gap_mark

    head_bottom = _draw_head(d, HEAD_NARROW, head_font, pad, y, head_step)
    y = head_bottom + gap_sub

    sb = sub_font.getbbox(SUB)
    d.text((pad - sb[0], y - sb[1]), SUB, font=sub_font, fill=MUTED)

    head_w = max(head_font.getbbox(x)[2] - head_font.getbbox(x)[0] for x in HEAD_NARROW)
    assert pad + max(head_w, mark_w) <= w - pad, "текст вылез за безопасную зону"
    assert y + sub_font.size <= h - pad, "подпись вылезла вниз"
    _save(img, name, w, h, mark_font.size, head_font.size)


def render_wide(w: int, h: int, name: str) -> None:
    """Горизонталь: заголовок слева, вордмарк справа — та же композиция, что у обложки ВК.

    В широком кадре колонка даёт заголовку длинную строку, а марка занимает правую треть,
    которая иначе осталась бы пустой.
    """
    img = Image.new("RGB", (w, h), BG)
    d = ImageDraw.Draw(img)

    pad = round(h * (1 - SAFE) / 2)
    gutter = round(w * 0.05)

    mark_font = fit_mark(round(w * 0.3), round(h * 0.6), round(h * 0.42))
    _, _, mark_w, mark_h, _ = mark_metrics(mark_font)

    col = w - 2 * pad - mark_w - gutter
    head_font = fit_lines(GOLOS_BOLD, HEAD_WIDE, col, round(h * 0.17))
    head_step = round(head_font.size * 1.22)
    head_w = max(head_font.getbbox(x)[2] - head_font.getbbox(x)[0] for x in HEAD_WIDE)

    sub_font = fit(GOLOS_MED, SUB, col, max(12, round(head_font.size * 0.4)))
    gap_sub = round(h * 0.07)

    head_h = head_step * (len(HEAD_WIDE) - 1) + head_font.size
    block_h = head_h + gap_sub + sub_font.size

    # Колонки центрируем вместе: при выключке по краям справа зияла дыра (урок обложки ВК).
    total = head_w + gutter + mark_w
    x0 = (w - total) // 2
    y = (h - block_h) // 2

    head_top = y
    head_bottom = _draw_head(d, HEAD_WIDE, head_font, x0, y, head_step)
    sy = head_bottom + gap_sub
    sb = sub_font.getbbox(SUB)
    d.text((x0 - sb[0], sy - sb[1]), SUB, font=sub_font, fill=MUTED)

    # Марку центрируем по СТРОКАМ ЗАГОЛОВКА, не по холсту: подпись тянет центр блока вниз, и
    # по холсту логотип читается провисшим (owner 2026-08-03, тот же дефект на обложке ВК).
    mark_y = (head_top + head_bottom) // 2 - mark_h // 2
    draw_wordmark(d, mark_font, x0 + head_w + gutter, mark_y)

    assert x0 >= pad, "заголовок вылез влево"
    assert x0 + total <= w - pad, "вордмарк вылез вправо"
    assert mark_y >= 0 and mark_y + mark_h <= h, "вордмарк не помещается по высоте"
    assert sy + sub_font.size <= h - pad, "подпись вылезла вниз"
    _save(img, name, w, h, mark_font.size, head_font.size)


def _save(img: Image.Image, name: str, w: int, h: int, mark_pt: int, head_pt: int) -> None:
    out = HERE / "direct" / name
    out.parent.mkdir(exist_ok=True)
    img.save(out, "PNG", optimize=True)
    print(f"{name}: {w}×{h} · {out.stat().st_size // 1024} КБ · марка {mark_pt}pt, текст {head_pt}pt")


# 1:1 — базовый, показывается чаще всего.
render_stacked(1080, 1080, "zaberem-1x1.png")
# 3:4 — вертикаль под мобильные блоки.
render_stacked(1080, 1440, "zaberem-3x4.png")
# 4:3 — «почти квадрат», отдельная пропорция в требованиях Директа.
render_wide(1440, 1080, "zaberem-4x3.png")
# 16:9 — широкоформатное, минимум у Директа 1080×607.
render_wide(1920, 1080, "zaberem-16x9.png")
# Второй широкий: та же пропорция, но крупнее — под большие блоки без потери резкости.
render_wide(2400, 1350, "zaberem-16x9-big.png")
