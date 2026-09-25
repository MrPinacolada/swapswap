#!/usr/bin/env python3
"""Кромка стекла карточки (D-0.20): `src/assets/glass-edge.png`, 2×GLASS_BAND_H RGBA, белый с альфой.

Шаблон-маска для фолбэка `GlassBand` (вещь без серверной полосы `band_url`): `expo-image` красит
все непрозрачные пиксели через `tintColor` в цвет низа фото из blurhash'а, растягивая картинку на
нижние GLASS_BAND_H карточки (`contentFit: fill`). Альфа: линейно 0 → 1 на верхних GLASS_EDGE_H
строках (мягкая кромка), ниже сплошная. Те же числа, что у серверной полосы (`shop_media.py`:
BAND_HEIGHT_PT / BAND_EDGE_PT) и у констант `lib/glassBand.ts`. Градиентного модуля в сборке нет,
поэтому картинка; по OTA доезжает. Перегенерировать после смены чисел:  python3 scripts/glass-edge.py
"""
import struct
import zlib
from pathlib import Path

W = 2
GLASS_BAND_H = 144  # = glassBand.GLASS_BAND_H
GLASS_EDGE_H = 40  # = glassBand.GLASS_EDGE_H


def chunk(tag: bytes, data: bytes) -> bytes:
    body = struct.pack('>I', len(data)) + tag + data
    return body + struct.pack('>I', zlib.crc32(tag + data) & 0xFFFFFFFF)


rows = []
for y in range(GLASS_BAND_H):
    # Строка 0 — самый верх кромки (альфа 0), строка GLASS_EDGE_H − 1 — её низ (альфа 1).
    a = min(1.0, y / (GLASS_EDGE_H - 1))
    rows.append(b'\x00' + bytes([255, 255, 255, round(255 * a)]) * W)

png = (
    b'\x89PNG\r\n\x1a\n'
    + chunk(b'IHDR', struct.pack('>IIBBBBB', W, GLASS_BAND_H, 8, 6, 0, 0, 0))
    + chunk(b'IDAT', zlib.compress(b''.join(rows), 9))
    + chunk(b'IEND', b'')
)
out = Path(__file__).resolve().parent.parent / 'src' / 'assets' / 'glass-edge.png'
out.write_bytes(png)
print(out, len(png), 'bytes')
