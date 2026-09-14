"""Двухстрочный вордмарк SWAP/SWAP для титула дека — той же функцией, что и креативы.
Запуск: ../../backend/.venv/bin/python wordmark.py  → img/wordmark-dark.png"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from PIL import Image, ImageDraw, ImageFont  # noqa: E402

import brand  # noqa: E402

SIZE = 320
PAD = 24
font = ImageFont.truetype(str(brand.UNBOUNDED), SIZE)
_, _, w, h, _ = brand.mark_metrics(font)
img = Image.new("RGBA", (w + 2 * PAD, h + 2 * PAD), (0, 0, 0, 0))
d = ImageDraw.Draw(img)
# тёмный титул: верхняя строка в цвете бумаги (on_deep), нижняя — accent-deep как в бренде
brand.draw_wordmark(d, font, PAD, PAD, top=(244, 239, 228), bottom=brand.ACCENT_DEEP)
out = Path(__file__).parent / "img" / "wordmark-dark.png"
img.save(out)
print(out, img.size)
