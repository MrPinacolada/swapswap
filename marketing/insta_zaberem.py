"""Инста-версия креатива «Расхламим шкаф бесплатно» — 1080×1350 (4:5), кроп по центру стопки.

    cd marketing && ../backend/.venv/bin/python insta_zaberem.py

Откуда исходник. Горизонтальный креатив (фото стопки + плита с текстом) делался в другой
сессии и в репо не попал — остался только готовый jpg 1280×960 (owner нашёл его в загрузках,
2026-08-28). Он скопирован в `photos/zaberem-stack-src.jpg` и стал исходником: фото-часть
ВЫРЕЗАЕТСЯ из него (граница плиты ищется сканом снизу, не на глаз), а плита с текстом
отрисовывается ЗАНОВО токенами — при апскейле мылится только фото, текст остаётся резким.
Цвет плиты в jpg замерен пипеткой: #9a3a56 ≈ наш PRIMARY_DEEP — креатив собирали по тем же
токенам, восстановление честное.

Апскейл фото ×1.47 (кроп 736×689 → 1080×1010) — неизбежная цена потерянного исходника фото;
для ленты инсты хватает, для печати этот файл НЕ использовать.
"""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

from brand import (
    GOLOS_BOLD,
    GOLOS_MED,
    ON_DEEP,
    ON_DEEP_MUTED,
    PRIMARY_DEEP,
    font,
)

HERE = Path(__file__).parent
SRC = HERE / "photos/zaberem-stack-src.jpg"
OUT = HERE / "insta"

W, H = 1080, 1350
PLATE_H = 340
PAD = 72

HEAD = "Расхламим шкаф бесплатно"
SUB = "Приедем, заберём, выложим в приложении · Казань"

# Центр стопки в координатах исходника: стопка стоит чуть левее геометрического центра
# кадра (окно за ней — правее). Подобрано по рендеру.
STACK_CX = 640


def render() -> Path:
    src = Image.open(SRC).convert("RGB")
    px = src.load()
    sw, sh = src.size

    # Верх плиты — сканом левой колонки снизу: плита однотонная, фото — нет.
    base_c = px[10, sh - 10]
    plate_top = sh
    for y in range(sh - 1, 0, -1):
        if not all(abs(px[10, y][i] - base_c[i]) <= 12 for i in range(3)):
            plate_top = y + 1
            break

    # Кроп фото-части под 1080×(1350−плита), центр — по стопке.
    photo_h = H - PLATE_H
    crop_h = plate_top
    crop_w = round(crop_h * W / photo_h)
    x0 = min(max(STACK_CX - crop_w // 2, 0), sw - crop_w)
    photo = src.crop((x0, 0, x0 + crop_w, crop_h)).resize((W, photo_h), Image.LANCZOS)
    # Лёгкий шарп после апскейла ×1.47: возвращает фактуру вязки, не звенит.
    photo = photo.filter(ImageFilter.UnsharpMask(radius=2, percent=80, threshold=2))

    im = Image.new("RGB", (W, H), PRIMARY_DEEP)
    im.paste(photo, (0, 0))
    d = ImageDraw.Draw(im)

    hf = font(GOLOS_BOLD, 62)  # 68 не влезал: «Расхламим шкаф бесплатно» шире 936px
    sf = font(GOLOS_MED, 34)
    hb = hf.getbbox(HEAD)
    sb = sf.getbbox(SUB)
    assert hb[2] - hb[0] <= W - 2 * PAD, "заголовок шире карточки"
    assert sb[2] - sb[0] <= W - 2 * PAD, "подпись шире карточки"
    py0 = photo_h
    d.text((PAD, py0 + 96 - hb[1]), HEAD, font=hf, fill=ON_DEEP)
    d.text((PAD, py0 + 208 - sb[1]), SUB, font=sf, fill=ON_DEEP_MUTED)

    OUT.mkdir(exist_ok=True)
    path = OUT / "zaberem-insta-1080x1350.png"
    im.save(path)
    print(f"плита в исходнике с y={plate_top}, кроп фото x={x0}..{x0 + crop_w}")
    return path


if __name__ == "__main__":
    p = render()
    print(f"✓ {p.relative_to(HERE)}  ({p.stat().st_size // 1024} КБ)")
