#!/usr/bin/env python3
"""Виньетка карточки ленты: `src/assets/card-vignette.png`, 2×128 RGBA, чёрный с альфой.

Растягивается `CardChrome` на нижние VIGNETTE_H карточки (`resizeMode: stretch`). Кривая: плато
ALPHA на нижних PLATEAU pt (там лежат название и чипы, инфо-полоса стоит на 46 pt над низом),
выше спад к нулю по степени POWER, верхняя кромка невидима. Градиентного модуля в сборке нет,
поэтому картинка; по OTA доезжает. Перегенерировать после смены чисел здесь или VIGNETTE_H в
CardChrome.tsx:  python3 scripts/card-vignette.py
"""
import struct
import zlib
from pathlib import Path

W, H = 2, 128
VIGNETTE_H = 290.0  # = CardChrome.VIGNETTE_H
PLATEAU = 120.0
ALPHA = 0.66
POWER = 1.4


def chunk(tag: bytes, data: bytes) -> bytes:
    body = struct.pack('>I', len(data)) + tag + data
    return body + struct.pack('>I', zlib.crc32(tag + data) & 0xFFFFFFFF)


rows = []
for y in range(H):
    d = (1 - y / (H - 1)) * VIGNETTE_H  # расстояние от низа карточки, pt
    a = ALPHA if d <= PLATEAU else ALPHA * max(0.0, 1 - (d - PLATEAU) / (VIGNETTE_H - PLATEAU)) ** POWER
    rows.append(b'\x00' + bytes([0, 0, 0, round(255 * a)]) * W)

png = (
    b'\x89PNG\r\n\x1a\n'
    + chunk(b'IHDR', struct.pack('>IIBBBBB', W, H, 8, 6, 0, 0, 0))
    + chunk(b'IDAT', zlib.compress(b''.join(rows), 9))
    + chunk(b'IEND', b'')
)
out = Path(__file__).resolve().parent.parent / 'src' / 'assets' / 'card-vignette.png'
out.write_bytes(png)
print(out, len(png), 'bytes')
