"""Ночной референс рубрики знака из референса образа дня (D-184, спека tg-autopost §16, §18.6).

`assets/autopost/gpt/reference.png`: утверждённый владельцем постер на пудровой бумаге. Модели
для рубрики нужен ТОТ ЖЕ макет (сетка, иерархия, характер подписей и стрелок, шапка и подвал как
место) на ночной бумаге `header.NIGHT.paper`: рисовать его заново дорого и получилось бы иначе,
поэтому перекрашиваем программно и детерминированно (Pillow и numpy, без случайности).

Классы пикселей относительно пробы бумаги (`header.paper_sample`, медиана зоны A):
- бумага (не дальше `PAPER_STRICT` по любому каналу) → `NIGHT.paper`;
- плоскости за вещами: ровные области на `PAPER_STRICT`..`PLANE_MAX` от бумаги, пережившие
  раскрытие на `PLANE_MIN` → `NIGHT_PLANE` (чуть светлее ночной бумаги, как просит промпт;
  на светлом референсе они чуть темнее, но модели важен сам приём, а не знак сдвига);
- вещи: «толстые» связные области дальше `INK_MIN` от бумаги в зоне раскладки, пережившие
  раскрытие на `GARMENT_MIN` (карандашные штрихи тоньше и отпадают), плюс кайма `EDGE` на
  сглаженные края, не трогаются; тень вокруг них (в пределах `SHADOW`) темнеет относительно
  ночной бумаги, а не светлеет, чтобы не было ореолов;
- всё остальное небумажное (карандаш, стрелки, текст шапки и подвала) → светлое по степени
  черноты: в шапке и подвале кремовый `NIGHT.ink`, в зоне раскладки тон подписей `PENCIL`;
  насыщенное (малиновая линия, низ `S` вордмарка) остаётся как есть.

Зоны шапки и подвала берутся из `header.zone_bounds` для этого же файла.

    uv run python scripts/autopost_make_night_reference.py \\
        assets/autopost/gpt/reference.png assets/autopost/gpt/reference_night.png
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.services.autopost import header  # noqa: E402

#: Бумага строго: поля референса очень чистые (разброс меньше единицы), допуск маленький, чтобы
#: сглаженные края карандаша и тени не считались бумагой.
PAPER_STRICT = 6
#: Дальше этого от бумаги чернила или вещь; между `PAPER_STRICT` и `INK_MIN` плоскости,
#: тени и сглаживание.
INK_MIN = 30
#: Плоскости за вещами это большие ровные прямоугольники: раскрытие квадратом `PLANE_MIN` убирает
#: тонкие тени и края, оставляя сами плоскости.
PLANE_MIN = 17
#: Вещи переживают раскрытие квадратом `GARMENT_MIN`; карандашные штрихи (3–5 px) нет.
GARMENT_MIN = 7
#: Светлая вещь (белые ботильоны референса) по светлоте неотличима от плоскостей, но отличается
#: оттенком: бумага и плоскости за вещами пудрово-розовые (`R − G` около 14 на замере референса,
#: у 94 % пикселей плоскостей не меньше `PLANE_PINK`), а светлая кожа нейтральная (`R − G` около
#: 9, не меньше `PLANE_PINK` лишь у 7 %). Поэтому плоскостью считается только розовое, а
#: небумажное нерозовое входит в ядро вещи наравне с тёмным; ядро замыкается квадратом
#: `HULL_CLOSE`, дыры заливаются, и внутри всё, что дальше `PAPER_HULL` от бумаги, остаётся как
#: нарисовано.
PLANE_PINK = 11
HULL_CLOSE = 15
PAPER_HULL = 2
#: Мелкие нерозовые дыры внутри плоскости (шум цвета) затягиваются замыканием этого размера.
PLANE_FILL = 9
#: Кайма вокруг ядра вещи: сглаженные края остаются как нарисованы.
EDGE = 5
#: В этой полосе вокруг вещи и плоскости тень темнеет, а не светлеет.
SHADOW = 21
#: Насыщенность (max − min канала), с которой небумажный пиксель считается цветным и остаётся
#: как есть (малиновая линия и низ `S`); карандаш и чернила серее.
SAT_KEEP = 50
#: Яркость, при которой чернила считаются полностью чёрными (кремовый на 100%).
INK_LUMA = 70
#: Плоскости за вещами на ночной бумаге (как в `system_zodiac.md`).
NIGHT_PLANE = (0x23, 0x22, 0x40)
#: Тон карандашных подписей на ночной бумаге (как в `system_zodiac.md`).
PENCIL = (0xE8, 0xD9, 0xB5)
#: Доля сдвига тени: на светлой бумаге тень темнее её на единицы, на ночной на половину того.
SHADOW_SCALE = 0.5


def _mask_image(mask: np.ndarray) -> Image.Image:
    # `.copy()`: `fromarray` делит буфер с numpy и помечает картинку readonly, а `floodfill`
    # пишет в пиксели и на readonly молча ничего не заливает.
    return Image.fromarray((mask.astype(np.uint8) * 255), "L").copy()


def _from_image(im: Image.Image) -> np.ndarray:
    return np.asarray(im) > 127


def opened(mask: np.ndarray, size: int) -> np.ndarray:
    """Морфологическое раскрытие квадратом `size`: убирает всё тоньше `size`."""
    im = _mask_image(mask).filter(ImageFilter.MinFilter(size)).filter(ImageFilter.MaxFilter(size))
    return _from_image(im)


def dilated(mask: np.ndarray, size: int) -> np.ndarray:
    return _from_image(_mask_image(mask).filter(ImageFilter.MaxFilter(size)))


def closed(mask: np.ndarray, size: int) -> np.ndarray:
    """Морфологическое замыкание квадратом `size`: затягивает разрывы уже `size`."""
    im = _mask_image(mask).filter(ImageFilter.MaxFilter(size)).filter(ImageFilter.MinFilter(size))
    return _from_image(im)


def filled(mask: np.ndarray) -> np.ndarray:
    """Маска с залитыми дырами: всё, куда не дотекает фон от левого верхнего угла холста
    (он всегда бумага шапки)."""
    im = _mask_image(mask)
    ImageDraw.floodfill(im, (0, 0), 128)
    return np.asarray(im) != 128


def luma(arr: np.ndarray) -> np.ndarray:
    return 0.2126 * arr[..., 0] + 0.7152 * arr[..., 1] + 0.0722 * arr[..., 2]


def night_reference(src: Image.Image, tone: header.Tone = header.NIGHT) -> Image.Image:
    """Референс образа дня → тот же макет на ночной бумаге `tone.paper`."""
    rgb = src.convert("RGB")
    arr = np.asarray(rgb).astype(np.int16)
    sample = header.paper_sample(rgb)
    a_bottom, c_top = header.zone_bounds(rgb, sample)
    h, w = arr.shape[:2]
    base = np.asarray(sample, dtype=np.int16)
    paper_n = np.asarray(tone.paper, dtype=np.float64)

    dist = np.abs(arr - base).max(axis=2)
    ink = dist > INK_MIN
    mid = (dist > PAPER_STRICT) & ~ink
    sat = arr.max(axis=2) - arr.min(axis=2)

    rows = np.arange(h)[:, None]
    body = (rows >= a_bottom) & (rows < c_top) & np.ones((1, w), dtype=bool)

    pinkish = (arr[..., 0] - arr[..., 1]) >= PLANE_PINK
    garment_core = opened((ink | (mid & ~pinkish)) & body, GARMENT_MIN)
    near_core = dilated(garment_core, EDGE)
    # Плоскость: розовое, толще `PLANE_MIN`, с затянутыми дырами; у края вещи уступает ей.
    plane = closed(opened(mid & pinkish & body, PLANE_MIN), PLANE_FILL) & mid & ~near_core
    # Вещь: ядро с каймой, плюс всё небумажное внутри залитого контура, кроме плоскости.
    hull = filled(closed(garment_core, HULL_CLOSE))
    garment = (near_core & (ink | mid)) | (hull & (dist > PAPER_HULL) & ~plane)
    shadow_zone = (dilated(garment_core, SHADOW) | dilated(plane, 9)) & mid & ~plane & ~garment

    # Степень черноты небумажного пикселя: 0 у бумаги, 1 у полностью чёрных чернил.
    t = np.clip((luma(base) - luma(arr)) / max(1.0, luma(base) - INK_LUMA), 0.0, 1.0)
    target = np.where(body[..., None], np.asarray(PENCIL, dtype=np.float64), np.asarray(tone.ink))
    lightened = paper_n + (target - paper_n) * t[..., None]

    out = np.empty_like(arr, dtype=np.float64)
    out[:] = paper_n
    out[plane] = np.asarray(NIGHT_PLANE, dtype=np.float64)
    out[shadow_zone] = (paper_n + (arr[shadow_zone] - base) * SHADOW_SCALE).astype(np.float64)
    stroke = (ink | mid) & ~garment & ~plane & ~shadow_zone
    out[stroke] = lightened[stroke]
    keep = (stroke & (sat > SAT_KEEP)) | garment
    out[keep] = arr[keep]
    return Image.fromarray(np.clip(out, 0, 255).astype(np.uint8), "RGB")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument("src", type=Path, help="референс образа дня (reference.png)")
    ap.add_argument("dst", type=Path, help="куда положить ночной референс (reference_night.png)")
    args = ap.parse_args(argv)
    with Image.open(args.src) as im:
        im.load()
        out = night_reference(im)
    out.save(args.dst, "PNG", optimize=True)
    print(f"{args.dst}: {out.width}×{out.height}, бумага {header.NIGHT.paper}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
