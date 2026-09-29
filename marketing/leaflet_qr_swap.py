"""Замена QR на листовке «SWAP / Тиндер для твоего гардероба» (owner 2026-09-29).

    cd marketing && ../backend/.venv/bin/python leaflet_qr_swap.py

Листовку владелец сгенерировал вне репо (ChatGPT, ~/Downloads, 1055×1491) — QR на ней был
выдуманный. Здесь он заменяется настоящим: страница `/get` лендинга с офлайн-UTM листовки.
Остальная картинка не трогается ни пикселем.

Плашка старого QR замеряется по файлу, а не на глаз (чисто-белый прямоугольник, значение в
`PLATE`); новый креатив = новый замер, скрипт падает, если размер листовки другой. Плашка
перекрашивается белым со скруглением, QR ложится в неё без собственной рамки: белая плашка сама
служит тихой зоной, от модулей до её края 2 модуля (owner 29.09: «великоваты белые отступы» при
рамке 4 модуля + отступе плашки; 2 модуля на белом камера читает, декодер проверяет).

ПЕЧАТЬ (типография 2026-09-29): A5 с вылетами 2 мм = 152×214 мм, 100–1440 dpi. Исходник 1055×1491
с меткой 72 dpi читался как 372×526 мм и падал на проверке. Выход — ровно 152×214 мм при 300 dpi
(1795×2528 px): арт увеличивается Lanczos по ширине, лишняя высота (<1 мм) срезается поровну
сверху и снизу — это зона вылета, её всё равно режет нож. QR рисуется ПОСЛЕ увеличения, уже в
итоговом разрешении, целым числом пикселей на модуль, поэтому его края не мылятся.

UTM по схеме остальных офлайн-носителей (`utm_source=offline`, medium = тип носителя, как у
буклета `flyer` и баннеров `banner`): здесь medium = `leaflet`.
"""

from __future__ import annotations

from pathlib import Path

import qrcode
from PIL import Image, ImageDraw

from brand import INK

HERE = Path(__file__).parent
# v2 креатива (owner 29.09 16:31): тёплый фон, промокод переехал на плашку справа, QR крупнее.
# Первая версия была «02_12_29 PM» с плашкой (78, 957, 338, 1217).
SRC = Path.home() / "Downloads/ChatGPT Image Sep 29, 2026, 04_31_04 PM.png"
OUT = HERE / "print/leaflet-tinder-swap-qr.png"
URL = "https://swapswap.ru/get?utm_source=offline&utm_medium=leaflet&utm_campaign=tinder_leaflet"

PLATE = (71, 1012, 349, 1279)  # замер v2: белая плашка 278×267 (не квадрат — QR по короткой стороне)
PLATE_R = 20
EXPECT_SIZE = (1055, 1491)


PRINT_MM = (152, 214)  # A5 148×210 + вылеты по 2 мм (требование типографии)
PRINT_DPI = 300


QUIET = 2  # модулей белого от кода до края плашки (плашка = тихая зона)


def _qr_modules(box: int) -> Image.Image:
    """Только модули QR, без рамки, `box` px на модуль (целое — края не мылятся)."""
    q = qrcode.QRCode(error_correction=qrcode.constants.ERROR_CORRECT_M, border=0, box_size=1)
    q.add_data(URL)
    q.make(fit=True)
    img = q.make_image(fill_color=INK, back_color="white").convert("RGB")
    return img.resize((img.width * box, img.height * box), Image.NEAREST)


def _modules_count() -> int:
    q = qrcode.QRCode(error_correction=qrcode.constants.ERROR_CORRECT_M, border=0)
    q.add_data(URL)
    q.make(fit=True)
    return q.modules_count


def render() -> Path:
    assert SRC.exists(), f"нет исходника: {SRC}"
    src = Image.open(SRC).convert("RGB")
    assert src.size == EXPECT_SIZE, f"листовка другого размера {src.size}: замер плашки устарел"

    # Под печать: ширина ровно по формату, высота с запасом и центральным срезом.
    tw = round(PRINT_MM[0] / 25.4 * PRINT_DPI)
    th = round(PRINT_MM[1] / 25.4 * PRINT_DPI)
    k = tw / src.width
    big = src.resize((tw, round(src.height * k)), Image.LANCZOS)
    cut = big.height - th
    assert 0 <= cut <= round(2 / 25.4 * PRINT_DPI), f"пропорция не A5: срез {cut}px больше вылета"
    im = big.crop((0, cut // 2, tw, cut // 2 + th))

    x0, y0, x1, y1 = (round(v * k) for v in PLATE)
    y0 -= cut // 2
    y1 -= cut // 2
    d = ImageDraw.Draw(im)
    d.rounded_rectangle((x0, y0, x1, y1), radius=round(PLATE_R * k), fill=(255, 255, 255))

    # QR по короткой стороне плашки: модули + по QUIET модулей белого с каждой стороны.
    n = _modules_count()
    box = min(x1 - x0, y1 - y0) // (n + 2 * QUIET)
    assert box >= 4, f"модуль {box} px — слишком мелко для печати"
    qr = _qr_modules(box)
    side = qr.width
    im.paste(qr, (x0 + (x1 - x0 - side) // 2, y0 + (y1 - y0 - side) // 2))
    # Углы-«глазки» не должны заходить в скругление плашки: вдоль диагонали арка отъедает
    # r·(1−1/√2) от угла, до модулей должно оставаться больше.
    r = round(PLATE_R * k)
    margin = (min(x1 - x0, y1 - y0) - side) // 2
    assert margin > r * (1 - 2 ** -0.5), "QR залезает в скругление плашки"

    OUT.parent.mkdir(exist_ok=True)
    im.save(OUT, dpi=(PRINT_DPI, PRINT_DPI))
    mm = (im.width / PRINT_DPI * 25.4, im.height / PRINT_DPI * 25.4)
    print(f"  {im.width}×{im.height} px · {PRINT_DPI} dpi · {mm[0]:.1f}×{mm[1]:.1f} мм · QR {side}px, поле {margin}px")
    return OUT


if __name__ == "__main__":
    p = render()
    print(f"✓ {p.relative_to(HERE)}  →  {URL}")
