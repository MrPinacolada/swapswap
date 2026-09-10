"""Макеты линии ОТДАЮЩИХ, вторая итерация (owner 2026-09-09).

    cd marketing && ../backend/.venv/bin/python direct_givers_v2.py

ИСТОРИЯ (не возвращаться):
  v1 `direct_creatives.py` набор `givers` - чистая типографика на бумаге. Owner: «скучные».
  v2a «колода из карточек» + «снимок → карточка» - owner: «кринж, такой вид карточек не
      использовать точно, только как телефон».

v2b - грамматика, которую owner уже принял дважды: сторовые слайды (`store_screens.py`) и живой
VK-креатив `ads-zero` (`vk_ads_zero.py`). Drenched глубокой розой + тонкая маркиза + мега-капс
Unbounded одним кеглем + ТЕЛЕФОН в ink-рамке с НАСТОЯЩИМ экраном ленты, навылет за край.
Здесь ровно это, с двумя отличиями: строки линии отдающих из `copy.md` §7 (C-1 / C-3) и
зарезервированный угол под возрастную метку, которого у `ads-zero` не было (и за это он
помечен к снятию с открутки, `verdict.md` №14).

Два варианта одной грамматики:
  A «роза»   - фон `PRIMARY_DEEP`, маркиза, стек кремом и персиком. Директ сети + VK.
  B «бумага» - фон `BG`, без маркизы, стек ink и розой. Для тех же форматов Директа, чтобы в
               сетях можно было сравнить тёмный и светлый по CTR.

Экран в телефоне - `photos/feed-shots/cardigan-yellow.webp`: полный скриншот прод-ленты,
карточка «Длинный кардиган» с аккаунта SwapSwap (без чужих имён), вещь на вешалке, людей нет,
чужих знаков нет; на экране видна кнопка «+» - то самое действие, о котором объявление.
`ads-zero` использует `dress-summer.webp`; другой кадр, чтобы две кампании не показывали одну
картинку одной аудитории.

Наследуется без обсуждения: строки только из `copy.md`; метка `AGE_LABEL` из
`direct_creatives.py` в зарезервированном углу, слот проверяется на чистоту; подпись VK-набора
без упоминания установки (V-30); доля площади под текстом считается по сетке 25×25 от
прямоугольников текста (телефон текстом не считается) - это не robbi.ai, порог VK 20 %
проверяет владелец инструментом площадки.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFont

from brand import (
    ACCENT,
    ACCENT_DEEP,
    BG,
    GOLOS_MED,
    INK,
    MUTED,
    ON_DEEP,
    ON_DEEP_ACCENT,
    ON_DEEP_MUTED,
    PRIMARY_DEEP,
    UNBOUNDED,
    draw_wordmark,
    fit,
    fit_mark,
    font,
    mark_metrics,
    marquee_band,
)
from direct_creatives import (
    AGE_LABEL,
    AGE_SLOT_ASPECT,
    AGE_SLOT_H,
    AGE_SLOT_MIN_H,
    GIVERS,
    GIVERS_BANNERS,
    GIVERS_VK,
    GIVERS_VK_SUB,
    MIN_HEAD_PT,
    SAFE,
)

HERE = Path(__file__).parent

# Экраны ленты - только НАСТОЯЩИЕ скриншоты. Второе число - сколько пикселей срезать сверху:
# статусбар с часами выглядит в рамке случайным, а в дев-кадрах в шапке ещё и синяя шестерёнка
# отладки, которой на проде нет. Owner 2026-09-10: «взять шмотку покрасивее, платье».
SHOTS = {
    "cardigan": (HERE / "photos/feed-shots/cardigan-yellow.webp", 0),  # шапка «Лента» без статусбара
    "dress-summer": (HERE / "photos/feed-shots/dress-summer.webp", 88),  # «Платье летнее», SwapSwap; кадр ads-zero
    "dress-black": (HERE / "photos/feed-shots/feed-card-dress.png", 300),  # «Чёрное платье с цветами», дев-лента: срезаны статусбар и шапка с шестерёнкой
}
SHOT_KEY = os.environ.get("GIVERS_SHOT", "dress-summer")  # owner 2026-09-10: «первый вариант норм»
SHOT, SHOT_STATUS_BAR = SHOTS[SHOT_KEY]
PHONE_TILT = -4.0


@dataclass(frozen=True)
class Set:
    slug: str
    out_dir: str
    variant: str  # "rose" | "paper"
    head: tuple[str, ...]
    sub: str
    formats: tuple[tuple[int, int, str], ...]


def _formats(base: tuple[tuple[int, int, str], ...], tag: str) -> tuple[tuple[int, int, str], ...]:
    return tuple((w, h, n.replace("givers-otday-", f"givers-{tag}-")) for w, h, n in base)


HEAD_ROSE = ("ОТДАЙ ТО,", "ЧТО НЕ НОСИШЬ")  # C-1
HEAD_PAPER = ("НАЧНИ", "С ОДНОЙ ВЕЩИ")  # C-3

SETS = (
    Set("rose", "direct", "rose", HEAD_ROSE, GIVERS.sub, _formats(GIVERS.formats, "rose")),
    Set("rose-banners", "direct", "rose", HEAD_ROSE, GIVERS.sub, _formats(GIVERS_BANNERS.formats, "rose")),
    Set("rose-vk", "vk", "rose", HEAD_ROSE, GIVERS_VK_SUB, _formats(GIVERS_VK.formats, "rose")),
    Set("paper", "direct", "paper", HEAD_PAPER, GIVERS.sub, _formats(GIVERS.formats, "paper")),
    Set("paper-vk", "vk", "paper", HEAD_PAPER, GIVERS_VK_SUB, _formats(GIVERS_VK.formats, "paper")),
)


# ── Телефон: как в store_screens / vk_ads_zero, с экраном по параметру ─────────────────────
def phone(screen_w: int) -> Image.Image:
    shot = Image.open(SHOT).convert("RGB")
    shot = shot.crop((0, SHOT_STATUS_BAR, shot.width, shot.height))
    sh = round(shot.height * screen_w / shot.width)
    shot = shot.resize((screen_w, sh), Image.LANCZOS)
    bez = round(screen_w * 0.035)
    r = round(screen_w * 0.11)
    pw, ph = screen_w + 2 * bez, sh + 2 * bez
    layer = Image.new("RGBA", (pw, ph), (0, 0, 0, 0))
    ImageDraw.Draw(layer).rounded_rectangle((0, 0, pw - 1, ph - 1), radius=r + bez, fill=INK)
    mask = Image.new("L", (screen_w, sh), 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, screen_w - 1, sh - 1), radius=r, fill=255)
    layer.paste(shot, (bez, bez), mask)
    return layer.rotate(PHONE_TILT, expand=True, resample=Image.BICUBIC)


def flat_shadow(base: Image.Image, layer: Image.Image, x: int, y: int, off: int, color) -> None:
    """Плоская тень со сдвигом, по альфе слоя (память `marketing-assets-real-primitives`: тени
    плоские, не размытые)."""
    sil = Image.new("RGBA", layer.size, (0, 0, 0, 0))
    sil.paste(Image.new("RGBA", layer.size, (*color, 255)), (0, 0), layer.split()[3])
    base.alpha_composite(sil, (x + off, y + off))


# ── Холст: фон, учёт текста, метка ─────────────────────────────────────────────────────────
class Canvas:
    def __init__(self, w: int, h: int, bg: tuple[int, int, int], age_corner: str = "right"):
        self.w, self.h, self.bg = w, h, bg
        self.age_corner = age_corner  # "right" - как в первой итерации; "left" - под колонкой текста
        self.img = Image.new("RGBA", (w, h), (*bg, 255))
        self.d = ImageDraw.Draw(self.img)
        self.boxes: list[tuple[int, int, int, int]] = []
        self.pad = round(min(w, h) * (1 - SAFE) / 2)

    def text(self, x: int, y: int, s: str, fnt: ImageFont.FreeTypeFont, fill) -> tuple[int, int]:
        b = fnt.getbbox(s)
        self.d.text((x - b[0], y - b[1]), s, font=fnt, fill=fill)
        tw, th = b[2] - b[0], b[3] - b[1]
        self.boxes.append((x, y, x + tw, y + th))
        return tw, th

    def stack(self, lines: tuple[str, ...], max_w: int, max_pt: int, x: int, y: int, colors) -> tuple[ImageFont.FreeTypeFont, int]:
        """Мега-капс ОДНИМ кеглем по самой широкой строке (урок store_screens). Возвращает
        (шрифт, нижняя граница)."""
        size = max_pt
        while size > MIN_HEAD_PT:
            f = font(UNBOUNDED, size)
            if max(self.d.textlength(t, font=f) for t in lines) <= max_w:
                break
            size -= 2
        f = font(UNBOUNDED, size)
        ref = f.getbbox("Н")  # верх капители и базовая линия - общие для всех строк
        cap = ref[3] - ref[1]
        step = round(cap * 1.3)  # бреве над «Й» и запятая под строкой требуют больше капители
        for i, line in enumerate(lines):
            # Строки выравниваются по капители, а не по своему bbox: иначе «Й» с бреве уезжает
            # вниз, а следующая строка наползает (брак первого прогона 2026-09-09).
            b = f.getbbox(line)
            self.d.text((x - b[0], y - ref[1]), line, font=f, fill=colors[1] if i == len(lines) - 1 else colors[0])
            self.boxes.append((x, y + b[1] - ref[1], x + b[2] - b[0], y + b[3] - ref[1]))
            y += step
        return f, y - step + cap

    def wordmark(self, fnt: ImageFont.FreeTypeFont, x: int, y: int, top, bottom) -> tuple[int, int]:
        _, _, mw, mh, _ = mark_metrics(fnt)
        draw_wordmark(self.d, fnt, x, y, top=top, bottom=bottom)
        self.boxes.append((x, y, x + mw, y + mh))
        return mw, mh

    def age_slot(self) -> tuple[int, int, int, int]:
        sh = max(AGE_SLOT_MIN_H, round(min(self.w, self.h) * AGE_SLOT_H))
        sw = round(sh * AGE_SLOT_ASPECT)
        if self.age_corner == "left":
            return self.pad, self.h - self.pad - sh, self.pad + sw, self.h - self.pad
        return self.w - self.pad - sw, self.h - self.pad - sh, self.w - self.pad, self.h - self.pad

    def draw_age(self, fill) -> str:
        box = self.age_slot()
        crop = self.img.convert("RGB").crop(box)
        diff = ImageChops.difference(crop, Image.new("RGB", crop.size, self.bg)).convert("L")
        assert diff.getbbox() is None, f"в слот возрастной метки {box} заехал макет"
        size = f"{box[2] - box[0]}×{box[3] - box[1]} @ ({box[0]},{box[1]})"
        if not AGE_LABEL:
            return f" · слот ПУСТ {size} - метка НЕ ВЫБРАНА, заливать нельзя"
        x0, y0, x1, y1 = box
        fnt = fit(UNBOUNDED, AGE_LABEL, x1 - x0, y1 - y0)
        b = fnt.getbbox(AGE_LABEL)
        tx = x0 if self.age_corner == "left" else x1 - (b[2] - b[0])
        self.text(tx, y1 - (b[3] - b[1]), AGE_LABEL, fnt, fill)
        return f" · метка «{AGE_LABEL}» {size}, {fnt.size}pt"

    def text_share(self) -> float:
        cells, busy = 25, 0
        cw, ch = self.w / cells, self.h / cells
        for gy in range(cells):
            for gx in range(cells):
                x0, y0, x1, y1 = gx * cw, gy * ch, (gx + 1) * cw, (gy + 1) * ch
                if any(bx0 < x1 and bx1 > x0 and by0 < y1 and by1 > y0 for bx0, by0, bx1, by1 in self.boxes):
                    busy += 1
        return 100 * busy / (cells * cells)

    def save(self, out: Path, note: str) -> None:
        out.parent.mkdir(exist_ok=True)
        self.img.convert("RGB").save(out, "PNG", optimize=True)
        print(f"{out.parent.name}/{out.name}: {self.w}×{self.h} · {out.stat().st_size / 1024:.1f} КБ · "
              f"текст по сетке {self.text_share():.1f}%{note}")


# ── Раскладка: одна на оба варианта, различаются цвета и маркиза ────────────────────────────
def render(s: Set, w: int, h: int, name: str) -> None:
    rose = s.variant == "rose"
    c = Canvas(w, h, PRIMARY_DEEP if rose else BG)
    pad = c.pad
    head_colors = (ON_DEEP, ON_DEEP_ACCENT) if rose else (INK, ACCENT_DEEP)
    sub_color = ON_DEEP_MUTED if rose else MUTED
    mark_colors = (ON_DEEP, ON_DEEP_ACCENT) if rose else (INK, ACCENT_DEEP)
    shadow = ACCENT if rose else ACCENT_DEEP
    label_color = ON_DEEP if rose else INK

    wide = w > h * 1.25
    thin = h < 260  # 728×90-2x: телефону негде встать, типографика
    if wide and not thin:
        # В широком кадре телефон стоит справа навылет, как в ads-zero 16:9, и правый нижний угол
        # занят им. Метка уходит в левый нижний угол под колонку текста - там чистый фон.
        c = Canvas(w, h, PRIMARY_DEEP if rose else BG, age_corner="left")
        pad = c.pad
    band_h = 0
    if rose and not thin:
        band_h = round(h * (0.07 if wide else 0.045))
        marquee_band(c.img, 0, band_h, ACCENT, INK, fpx=round(band_h * 0.42), gap=round(band_h * 0.6))
        c.boxes.append((0, 0, w, band_h))

    if thin:
        mark = fit_mark(round(w * 0.16), round(h * 0.8), round(h * 0.5))
        _, _, mw, mh, _ = mark_metrics(mark)
        x = pad + mw + round(w * 0.04)
        c.wordmark(mark, pad, (h - mh) // 2, *mark_colors)
        f, hb = c.stack((" ".join(s.head),), w - x - pad, round(h * 0.34), x, round(h * 0.2), (head_colors[0], head_colors[0]))
        sf = fit(GOLOS_MED, s.sub, w - x - pad, max(10, round(f.size * 0.5)))
        c.text(x, hb + round(h * 0.1), s.sub, sf, sub_color)
        c.save(HERE / s.out_dir / name, c.draw_age(label_color))
        return

    slot_x0, slot_y0 = c.age_slot()[:2]

    if wide:
        # Стек левой колонкой, телефон правой навылет вниз (как ads-zero 16:9).
        col = round(w * 0.5) - pad
        mark = fit_mark(round(col * 0.3), round(h * 0.14), round(h * 0.1))
        _, _, mw, mh, _ = mark_metrics(mark)
        y0 = band_h + round(h * 0.1)
        c.wordmark(mark, pad, y0, *mark_colors)
        f, hb = c.stack(s.head, col, round(h * 0.17), pad, y0 + mh + round(h * 0.07), head_colors)
        sf = fit(GOLOS_MED, s.sub, col, max(12, round(f.size * 0.36)))
        c.text(pad, hb + round(h * 0.07), s.sub, sf, sub_color)
        # Телефон правой колонкой навылет вниз, как в ads-zero 16:9.
        off = round(min(w, h) * 0.016)
        ph = phone(round(h * 0.62))
        px_ = round(w * 0.76) - ph.width // 2
        top = band_h + round(h * 0.12)
    else:
        col = w - 2 * pad
        tall = h > w * 1.5
        mark = fit_mark(round(col * 0.28), round(h * 0.08), round(h * 0.06))
        _, _, mw, mh, _ = mark_metrics(mark)
        y0 = band_h + round(h * 0.035)
        c.wordmark(mark, pad, y0, *mark_colors)
        f, hb = c.stack(s.head, col, round(h * 0.078), pad, y0 + mh + round(h * 0.035), head_colors)
        sf = fit(GOLOS_MED, s.sub, col, max(12, round(f.size * 0.4)))
        c.text(pad, hb + round(h * 0.03), s.sub, sf, sub_color)
        top = hb + round(h * 0.03) + sf.size + round(h * 0.035)
        # Ширина экрана растёт с высотой формата: в 9:16 карточка видна почти целиком. Телефон
        # прижат влево от центра, чтобы правый нижний угол остался под метку (с учётом тени).
        off = round(min(w, h) * 0.016)
        frac = 0.68 if tall else 0.54 if h > w else 0.5
        right = slot_x0 - round(w * 0.015) - off
        ph = phone(round(min(w * frac, (right - pad // 2) / 1.1)))
        px_ = max(pad // 2, min(round(w * 0.44) - ph.width // 2, right - ph.width))
    # Телефон обязан уходить под нож: если после ужатия под слот он короче поля - опускаем,
    # он поднимается из нижнего края, а не висит в середине.
    top = max(top, h + round(h * 0.03) - ph.height)
    flat_shadow(c.img, ph, px_, top, off, shadow)
    c.img.alpha_composite(ph, (px_, top))
    assert f.size >= MIN_HEAD_PT, f"{name}: заголовок {f.size}pt нечитаем"
    c.save(HERE / s.out_dir / name, c.draw_age(label_color))


if __name__ == "__main__":
    for _s in SETS:
        print(f"── {_s.slug} → {_s.out_dir}/")
        for _w, _h, _name in _s.formats:
            render(_s, _w, _h, _name)
