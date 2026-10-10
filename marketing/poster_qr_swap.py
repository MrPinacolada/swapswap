"""Замена выдуманных QR на постерах из ChatGPT настоящими (owner 2026-10-10).

    cd marketing && ../backend/.venv/bin/python poster_qr_swap.py   # нужен qrcode

Постеры генерируются вне репо и лежат в ~/Downloads, QR на них нарисован нейросетью и никуда
не ведёт. Скрипт находит модули старого кода сканом в окне (тёмные нейтральные пиксели, без
розовых рамок плашки), закрашивает их белым и ставит на то же место квадратный QR с целым
числом пикселей на модуль. Остальная картинка не трогается.

Адреса соцсетей — те же, что на лендинге (`frontend-landing/src/data/socials.ts`), без UTM:
лендинг хранит постоянные ссылки без хвостов. Ссылка на приложение — `/get` с офлайн-UTM по
схеме остальных носителей (`utm_source=offline`, medium = тип носителя).
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import qrcode
from PIL import Image, ImageDraw

from brand import INK

HERE = Path(__file__).parent
DL = Path.home() / "Downloads"
OUT = HERE / "print"

VK = "https://vk.ru/swapswap_app"
TG = "https://t.me/swapswap_app"
IG = "https://www.instagram.com/swapswap_app"
GET = "https://swapswap.ru/get?utm_source=offline&utm_medium=poster&utm_campaign=bought_item"

# (исходник, выход, [(окно поиска старого QR, ссылка), ...]); окна — грубые, точный бокс
# находит скан.
JOBS = (
    (
        "ChatGPT Image Oct 10, 2026, 09_20_32 AM-1.png",
        "poster-kak-sobrat-obraz-qr.png",
        [((110, 925, 350, 1145), VK), ((410, 925, 650, 1145), TG), ((710, 925, 950, 1145), IG)],
    ),
    (
        "ChatGPT Image Oct 10, 2026, 09_20_33 AM-2.png",
        "poster-kupila-veshch-qr.png",
        [((760, 50, 985, 250), GET)],
    ),
)
PAD = 6  # белого вокруг бокса старых модулей (внутри белой плашки)


def _modules_box(a: np.ndarray, win: tuple[int, int, int, int]) -> tuple[int, int, int, int]:
    x0, y0, x1, y1 = win
    sub = a[y0:y1, x0:x1]
    dark = (sub.sum(axis=2) < 230) & (np.abs(sub[:, :, 0] - sub[:, :, 2]) < 35)
    ys, xs = np.where(dark)
    assert len(xs), f"в окне {win} не нашлось модулей QR"
    return x0 + xs.min(), y0 + ys.min(), x0 + xs.max() + 1, y0 + ys.max() + 1


def _qr(url: str, max_side: int) -> Image.Image:
    q = qrcode.QRCode(error_correction=qrcode.constants.ERROR_CORRECT_M, border=0, box_size=1)
    q.add_data(url)
    q.make(fit=True)
    n = q.modules_count
    box = max_side // n
    assert box >= 3, f"модуль {box} px — слишком мелко"
    img = q.make_image(fill_color=INK, back_color="white").convert("RGB")
    return img.resize((n * box, n * box), Image.NEAREST)


def render(src: str, out: str, slots) -> Path:
    im = Image.open(DL / src).convert("RGB")
    a = np.asarray(im).astype(int)
    boxes = [(_modules_box(a, win), url) for win, url in slots]
    d = ImageDraw.Draw(im)
    for (x0, y0, x1, y1), url in boxes:
        d.rectangle((x0 - PAD, y0 - PAD, x1 + PAD, y1 + PAD), fill=(255, 255, 255))
        # Старый код нарисован нейросетью не квадратом — новый по короткой стороне + отступ.
        qr = _qr(url, min(x1 - x0, y1 - y0) + PAD)
        cx, cy = (x0 + x1) // 2, (y0 + y1) // 2
        im.paste(qr, (cx - qr.width // 2, cy - qr.height // 2))
    OUT.mkdir(exist_ok=True)
    path = OUT / out
    im.save(path)
    return path


if __name__ == "__main__":
    for src, out, slots in JOBS:
        p = render(src, out, slots)
        print(f"✓ {p.relative_to(HERE)}")
