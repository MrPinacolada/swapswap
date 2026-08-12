"""Вордмарк отдельными PNG: прозрачный и «стикер» с белой обводкой по контуру букв.

    cd marketing && ../backend/.venv/bin/python logo.py

Метрики и цвета — из brand.py (те же, что на лендинге), не подбирать заново.

`logo.png` — прозрачный фон, ≈2500px по ширине: вниз масштабируется без потерь, вверх никогда.
`logo-sticker.png` — белая подложка, обтекающая буквы на ~30px (owner 2026-08-11, «как
стикеры»). Ширина 1024 — под телеграмный даунскейл до 512 обводка остаётся видимой; на
полном размере logo.png те же 30px были бы волосяной линией.
"""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

from brand import UNBOUNDED, draw_wordmark, font, mark_metrics

HERE = Path(__file__).parent

f = font(UNBOUNDED, 640)
_, _, w, h, _ = mark_metrics(f)
pad = 16  # запас под сглаживание краёв, дальше режем по фактической альфе
im = Image.new("RGBA", (w + 2 * pad, h + 2 * pad), (0, 0, 0, 0))
draw_wordmark(ImageDraw.Draw(im), f, pad, pad)
im = im.crop(im.getbbox())
im.save(HERE / "logo.png", "PNG", optimize=True)
print(f"logo.png: {im.width}×{im.height}, прозрачный фон")

# ── Стикер: белая подложка по контуру букв ──────────────────────────────────────────────────
STICKER_W = 1024
MARGIN = 30  # отступ подложки от букв, px на ширине 1024

sm = im.resize((STICKER_W, round(im.height * STICKER_W / im.width)), Image.LANCZOS)
spad = MARGIN + 8
canvas = Image.new("RGBA", (sm.width + 2 * spad, sm.height + 2 * spad), (0, 0, 0, 0))
canvas.alpha_composite(sm, (spad, spad))

# Дилатация альфы на ~MARGIN: в лоб MaxFilter(61) на всём размере — секунды работы и
# квадратные углы. Даунскейл 4× + MaxFilter + апскейл бикубиком даёт то же расширение,
# быстро и со скруглёнными углами — ровно как режут стикеры.
a = canvas.split()[3]
k = MARGIN // 4
small = a.resize((a.width // 4, a.height // 4), Image.BILINEAR)
small = small.filter(ImageFilter.MaxFilter(2 * k + 1))
mask = small.resize(a.size, Image.BICUBIC).point(lambda v: 255 if v >= 96 else 0)
mask = mask.filter(ImageFilter.GaussianBlur(2))  # снять ступеньки порога с кромки

sticker = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
sticker.paste((255, 255, 255, 255), mask=mask)
sticker.alpha_composite(canvas)
sticker = sticker.crop(sticker.getbbox())
sticker.save(HERE / "logo-sticker.png", "PNG", optimize=True)
print(f"logo-sticker.png: {sticker.width}×{sticker.height}, белая подложка ~{MARGIN}px")
