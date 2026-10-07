"""Маска шаблона креатива → заготовка JSON геометрии (спека tg-autopost §3.1).

Владелец рисует `<key>.mask.png`: места под фото залиты #FF00FF, под текст — #00FFFF. Скрипт
находит прямоугольники (связные области цвета, по ограничивающей рамке), упорядочивает их слева
направо и сверху вниз и печатает JSON-заготовку. Дальше руками: ключи текстов (`TODO_1`…),
шрифты, цвета, скругления — по словам владельца. Проверка итога — `upload_autopost_creatives.py`.

    uv run python scripts/autopost_mask_to_geometry.py assets/autopost/look-3.mask.png \
        --kind daily_look > assets/autopost/look-3.json
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import deque
from pathlib import Path
from typing import Any

from PIL import Image

PHOTO = (0xFF, 0x00, 0xFF)
TEXT = (0x00, 0xFF, 0xFF)
#: Допуск по каналу: экспорт из редактора сглаживает края.
TOLERANCE = 40
#: Области меньше этого (пикселей) — шум сглаживания, не место.
MIN_AREA = 400


def _near(px: tuple[int, int, int], target: tuple[int, int, int]) -> bool:
    return all(abs(a - b) <= TOLERANCE for a, b in zip(px, target, strict=True))


def find_rects(img: Image.Image, color: tuple[int, int, int]) -> list[tuple[int, int, int, int]]:
    """Ограничивающие прямоугольники связных областей цвета: (x, y, w, h)."""
    rgb = img.convert("RGB")
    w, h = rgb.size
    data = rgb.load()
    assert data is not None  # noqa: S101 — скрипт, не прод
    hit = bytearray(w * h)
    for y in range(h):
        for x in range(w):
            if _near(data[x, y], color):  # type: ignore[arg-type]
                hit[y * w + x] = 1
    seen = bytearray(w * h)
    out: list[tuple[int, int, int, int]] = []
    for start in range(w * h):
        if not hit[start] or seen[start]:
            continue
        q = deque([start])
        seen[start] = 1
        x0 = y0 = 10**9
        x1 = y1 = -1
        area = 0
        while q:
            i = q.popleft()
            x, y = i % w, i // w
            area += 1
            x0, y0, x1, y1 = min(x0, x), min(y0, y), max(x1, x), max(y1, y)
            for j in (i - 1 if x > 0 else -1, i + 1 if x < w - 1 else -1, i - w, i + w):
                if 0 <= j < w * h and hit[j] and not seen[j]:
                    seen[j] = 1
                    q.append(j)
        if area >= MIN_AREA:
            out.append((x0, y0, x1 - x0 + 1, y1 - y0 + 1))
    return order(out)


def order(rects: list[tuple[int, int, int, int]]) -> list[tuple[int, int, int, int]]:
    """Слева направо, сверху вниз: строки — прямоугольники, перекрывающиеся по вертикали."""
    rows: list[list[tuple[int, int, int, int]]] = []
    for r in sorted(rects, key=lambda r: (r[1], r[0])):
        for row in rows:
            top = min(x[1] for x in row)
            bottom = max(x[1] + x[3] for x in row)
            if r[1] < bottom and r[1] + r[3] > top:
                row.append(r)
                break
        else:
            rows.append([r])
    return [r for row in rows for r in sorted(row, key=lambda r: r[0])]


def skeleton(img: Image.Image, kind: str) -> dict[str, Any]:
    photos = find_rects(img, PHOTO)
    texts = find_rects(img, TEXT)
    n = len(photos)
    return {
        "kind": kind,
        "canvas": list(img.size),
        "layouts": {
            str(n): [
                {"x": x, "y": y, "w": w, "h": h, "radius": 0, "fit": "cover", "bg": "#F3EEF0"}
                for x, y, w, h in photos
            ]
        },
        "texts": [
            {
                "key": f"TODO_{i + 1}",
                "x": x,
                "y": y,
                "w": w,
                "h": h,
                "font": "golos-500",
                "size": max(12, int(h * 0.7)),
                "min_size": max(10, int(h * 0.5)),
                "color": "#272128",
                "align": "left",
                "max_lines": 1,
            }
            for i, (x, y, w, h) in enumerate(texts)
        ],
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("mask", type=Path)
    ap.add_argument("--kind", choices=("daily_look", "deal_done"), required=True)
    args = ap.parse_args(argv)
    with Image.open(args.mask) as img:
        out = skeleton(img, args.kind)
    json.dump(out, sys.stdout, ensure_ascii=False, indent=2)
    sys.stdout.write("\n")
    n_photo = sum(len(v) for v in out["layouts"].values())
    print(f"фото-мест: {n_photo}, текстовых мест: {len(out['texts'])}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
