"""Фишка офлайн-свопа — модель под 3D-печать: STL + OBJ + превью → в `token/`.

    cd marketing && uv run token3d.py                # swap-token.stl / .obj / .png
    cd marketing && uv run token3d.py --two-tier     # две высоты букв — под трёхцветную печать
    cd marketing && uv run token3d.py --diameter 45  # другой размер, кегль подберётся сам

Зависимости — в шапке файла (PEP 723): `uv` ставит их в свой кэш, venv бэкенда не трогаем.
Первый запуск качает manifold3d/trimesh/matplotlib (~1 мин), дальше — секунды.

ЧТО ЭТО ЗА ПРЕДМЕТ. Монета Ø40 × 4 мм (чуть крупнее покерной фишки), фаска 45° по верхней и
нижней кромке. Ø40 — не «на глаз»: владелец хотел 30 («40 чет здоровая»), но замер контуров
показал, что зазор между строками вордмарка на Ø30 — 0,33 мм, и сопло 0,4 сольёт две строки в
одну плиту; на Ø40 зазор 0,47 мм — впритык, но печатается. Метрики марки трогать нельзя
(brand.py), поэтому меньше 40 — только с соплом 0,2. С обеих сторон — вордмарк из `brand.py` (тот же `SWAP` над `SWAP`, тот же
трекинг, шаг и сдвиг, что на лендинге): на лице выдавлен на 0,8 мм, на обороте утоплен на
0,6 мм. Больше на фишке ничего нет (owner 2026-09-16: «на обоих сторонах swapswap просто,
без дырки») — смелость в масштабе, а не в бортиках и надписях по кругу (см. шапку `brand.py`).

ПОЧЕМУ ГЕОМЕТРИЯ ИМЕННО ТАКАЯ — всё под FDM-печать без поддержек, лицом вверх:

- Лицо ВЫДАВЛЕНО, оборот УТОПЛЕН. Выступающие буквы на стороне, лежащей на столе, напечатать
  нельзя (пришлось бы печатать на поддержках или переворачивать), а канавки в нижней грани
  выходят чёткими: потолок канавки 0,6 мм перекрывает ширину буквы (≤2 мм) без провисаний.
- Оборот ЗЕРКАЛЕН в модели — иначе после переворота фишки марка читалась бы задом наперёд.
  Переворот «вокруг вертикали» (как медаль): верх остаётся верхом.
- Фаска 1,0 мм сверху — приятная кромка; 0,5 мм снизу — съедает «слоновью ногу» первого
  слоя, из-за которой край иначе выходит с наплывом. 45° печатаются без поддержек.
- Буквы 0,8 мм = 4 слоя по 0,2. Двухцветная фишка без мультиматериала: смена филамента на
  Z = 4,0 мм (в слайсере «pause at height» / «filament change») — корпус одним цветом, буквы
  другим. `--two-tier` поднимает нижнюю строку до 1,2 мм: вторая смена на Z = 4,6 даёт верхний
  `SWAP` одним цветом, нижний — другим, ровно как в логотипе (ink + accent-deep).
- Кегль НЕ ЗАДАН, а ПОДБИРАЕТСЯ: наибольший, при котором ВСЕ вершины контуров помещаются в
  круг «радиус − фаска − поле» (аналог `fit_mark` из brand.py, но проверка по кругу, а не по
  прямоугольнику: у лесенки вордмарка дальше всего от центра левый-верхний и правый-нижний
  углы, и прямоугольная оценка их либо режет, либо зря мельчит).

ОСОБЕННОСТЬ ШРИФТА. У Unbounded петля «P» — ОДИН самопересекающийся контур, а не внешний +
внутренний, как у «A». Правило заливки поэтому NonZero, а не EvenOdd: EvenOdd рвёт P на три
куска (проверено на контурах 2026-09-16).

ПРЕВЬЮ — свой z-buffer на numpy (см. `rasterize`), matplotlib здесь только достаёт контуры
шрифта. Файл называется token3d, а не token: `token.py` в папке скрипта перекрывает
stdlib-модуль `token`, и падает уже `import inspect`.
"""

# /// script
# requires-python = ">=3.12"
# dependencies = [
#   "manifold3d>=3.0",
#   "trimesh>=4.4",
#   "matplotlib>=3.9",
#   "fonttools>=4.50",
#   "numpy",
#   "pillow",
# ]
# ///

from __future__ import annotations

import argparse
from pathlib import Path

import numpy as np
import trimesh
from fontTools.ttLib import TTFont
from manifold3d import CrossSection, FillRule, Manifold
from matplotlib.font_manager import FontProperties
from matplotlib.textpath import TextPath

from brand import (
    ACCENT_DEEP,
    ACCENT_TINT,
    INK,
    MARK,
    MARK_LINE_STEP,
    MARK_OFFSET,
    MARK_TRACKING,
    UNBOUNDED,
)

HERE = Path(__file__).parent
OUT = HERE / "token"

# ── Геометрия, мм ───────────────────────────────────────────────────────────────────────────
DIAMETER = 40.0
THICKNESS = 4.0
CHAMFER_TOP = 1.0
CHAMFER_BOTTOM = 0.5
RELIEF = 0.8  # высота букв на лице
RELIEF_TWO_TIER = (0.6, 1.2)  # верхняя / нижняя строка при --two-tier
RECESS = 0.6  # глубина букв на обороте
MARGIN = 1.5  # поле от начала фаски до букв
SEGMENTS = 256  # сегментов окружности: грань 0,5 мм на Ø40, на печати не видна
FONT_UNITS = 1000  # TextPath рисует в этих единицах на em, потом делим

Rings = list[np.ndarray]  # контуры одной буквы, (n, 2) в мм
Lockup = list[list[Rings]]  # [верхняя строка, нижняя строка], строка — список букв

# ── Контуры букв ────────────────────────────────────────────────────────────────────────────
_props = FontProperties(fname=str(UNBOUNDED))
_tt = TTFont(str(UNBOUNDED))
_cmap = _tt.getBestCmap()
_hmtx = _tt["hmtx"]
_upm = _tt["head"].unitsPerEm


def glyph(ch: str) -> tuple[Rings, float]:
    """Контуры буквы в em (1.0 = кегль) и её advance в em — по hmtx, как `font.getlength` в PIL."""
    rings = TextPath((0, 0), ch, size=FONT_UNITS, prop=_props).to_polygons()
    return (
        [np.asarray(r, dtype=float)[:, :2] / FONT_UNITS for r in rings],
        _hmtx[_cmap[ord(ch)]][0] / _upm,
    )


def line(text: str, size: float, x0: float, y0: float, tracking_em: float) -> list[Rings]:
    """Строка по глифам с трекингом — то же, что `brand.tracked`, только в мм и без растра."""
    out: list[Rings] = []
    x = x0
    for ch in text:
        rings, adv = glyph(ch)
        out.append([r * size + (x, y0) for r in rings])
        x += (adv + tracking_em) * size
    return out


def wordmark(size: float) -> Lockup:
    """Локап `SWAP`/`SWAP` центром в (0, 0) — метрики из brand.py, не подобранные."""
    top = line(MARK, size, 0, 0, MARK_TRACKING)
    bottom = line(MARK, size, MARK_OFFSET * size, -MARK_LINE_STEP * size, MARK_TRACKING)
    pts = np.vstack([r for g in (top, bottom) for rings in g for r in rings])
    d = -(pts.min(axis=0) + pts.max(axis=0)) / 2
    return [[[r + d for r in rings] for rings in g] for g in (top, bottom)]


def fit(r_fit: float, start: float = 30.0, step: float = 0.05) -> tuple[float, Lockup]:
    """Наибольший кегль, при котором все вершины локапа внутри круга радиуса `r_fit`."""
    size = start
    while size > 1.0:
        lockup = wordmark(size)
        pts = np.vstack([r for g in lockup for rings in g for r in rings])
        if np.hypot(pts[:, 0], pts[:, 1]).max() <= r_fit:
            return size, lockup
        size -= step
    raise SystemExit("вордмарк не помещается даже кеглем 1 мм — проверь --diameter")


# ── Тела ────────────────────────────────────────────────────────────────────────────────────
def cross_section(letters: list[Rings], mirror_x: bool = False) -> CrossSection:
    """Объединение букв. NonZero — см. шапку про петлю P. Зеркало — знаком X: NonZero к
    направлению обхода безразлично, поэтому отдельно переворачивать контуры не нужно."""
    sx = -1.0 if mirror_x else 1.0
    cs = CrossSection()
    for rings in letters:
        cs = cs + CrossSection(
            [(r * (sx, 1.0)).tolist() for r in rings], fillrule=FillRule.NonZero
        )
    return cs


def body(radius: float, thickness: float) -> Manifold:
    """Тело вращения с фаской снизу и сверху."""
    profile = [
        (0.0, 0.0),
        (radius - CHAMFER_BOTTOM, 0.0),
        (radius, CHAMFER_BOTTOM),
        (radius, thickness - CHAMFER_TOP),
        (radius - CHAMFER_TOP, thickness),
        (0.0, thickness),
    ]
    return Manifold.revolve(CrossSection([profile]), circular_segments=SEGMENTS)


def build(diameter: float, thickness: float, two_tier: bool) -> tuple[Manifold, float, float]:
    radius = diameter / 2
    m = body(radius, thickness)

    size_front, lockup = fit(radius - CHAMFER_TOP - MARGIN)
    heights = RELIEF_TWO_TIER if two_tier else (RELIEF, RELIEF)
    for letters, h in zip(lockup, heights):
        # n_divisions=1 при --two-tier — стенки нижней строки делятся ровно на высоте второй
        # смены филамента, и превью красит их так, как выйдет из принтера.
        prism = Manifold.extrude(cross_section(letters), h, n_divisions=1 if two_tier else 0)
        m = m + prism.translate((0, 0, thickness))

    size_back, lockup = fit(radius - CHAMFER_BOTTOM - MARGIN)
    # Режем с запасом снизу (z от −1), чтобы дно канавки не совпадало с гранью тела.
    cut = Manifold.extrude(
        cross_section([ltr for letters in lockup for ltr in letters], mirror_x=True),
        RECESS + 1,
    )
    m = m - cut.translate((0, 0, -1))
    return m, size_front, size_back


# ── Превью ──────────────────────────────────────────────────────────────────────────────────
# Свой z-buffer на numpy, а не matplotlib 3D: тот сортирует полигоны painter'ом и на длинных
# треугольниках верхней грани рисует «лучи» сквозь буквы (и с `zsort=max`, и с `min` — для
# выступов помогает одно, для канавок другое, и ни одно для обоих). Восемь тысяч треугольников
# растеризуются циклом за секунду — дешевле, чем тащить OpenGL-рендер ради картинки-подсказки.
ELEV = 50.0  # градусов над плоскостью фишки
AZIM = -18.0  # поворот фишки в плоскости, чтобы марка не лежала строго горизонтально
PX_PER_MM = 11
SUPERSAMPLE = 2


def rasterize(
    tm: trimesh.Trimesh, colours: np.ndarray, size: tuple[int, int], bg: tuple[int, int, int]
) -> "Image.Image":
    """Ортографический рендер с плоским ламбертом. `colours` — (F, 3) в 0..255 на грань."""
    from PIL import Image

    e, a = np.radians(ELEV), np.radians(AZIM)
    rz = np.array([[np.cos(a), -np.sin(a), 0], [np.sin(a), np.cos(a), 0], [0, 0, 1]])
    # Экран: x → вправо, y → смесь y и z (наклон), глубина → к камере. Тройка правая, поэтому
    # нормали через cross сохраняют направление «наружу».
    view = np.array([[1, 0, 0], [0, np.sin(e), np.cos(e)], [0, -np.cos(e), np.sin(e)]])
    v = tm.vertices @ rz.T @ view.T
    tri = v[tm.faces]
    n = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
    n /= np.linalg.norm(n, axis=1, keepdims=True) + 1e-12
    light = np.array([-0.35, 0.45, 0.82])
    light /= np.linalg.norm(light)
    shade = 0.42 + 0.58 * np.clip(n @ light, 0, 1)

    W, H = size[0] * SUPERSAMPLE, size[1] * SUPERSAMPLE
    s = PX_PER_MM * SUPERSAMPLE
    sx = tri[:, :, 0] * s + W / 2
    sy = H / 2 - tri[:, :, 1] * s
    depth = tri[:, :, 2]
    img = np.empty((H, W, 3), dtype=float)
    img[:] = bg
    zbuf = np.full((H, W), -np.inf)

    for f in np.nonzero(n[:, 2] > 0)[0]:  # задние грани не рисуем
        (x0, x1, x2), (y0, y1, y2), (z0, z1, z2) = sx[f], sy[f], depth[f]
        area = (x1 - x0) * (y2 - y0) - (x2 - x0) * (y1 - y0)
        if abs(area) < 1e-9:
            continue
        xa, xb = max(int(np.floor(min(x0, x1, x2))), 0), min(int(np.ceil(max(x0, x1, x2))) + 1, W)
        ya, yb = max(int(np.floor(min(y0, y1, y2))), 0), min(int(np.ceil(max(y0, y1, y2))) + 1, H)
        if xa >= xb or ya >= yb:
            continue
        X, Y = np.meshgrid(np.arange(xa, xb) + 0.5, np.arange(ya, yb) + 0.5)
        w0 = ((x1 - X) * (y2 - Y) - (x2 - X) * (y1 - Y)) / area
        w1 = ((x2 - X) * (y0 - Y) - (x0 - X) * (y2 - Y)) / area
        w2 = 1 - w0 - w1
        z = w0 * z0 + w1 * z1 + w2 * z2
        sub = zbuf[ya:yb, xa:xb]
        hit = (w0 >= 0) & (w1 >= 0) & (w2 >= 0) & (z > sub)
        sub[hit] = z[hit]
        img[ya:yb, xa:xb][hit] = colours[f] * shade[f]

    out = Image.fromarray(np.clip(img, 0, 255).astype(np.uint8))
    return out.resize(size, Image.LANCZOS)


def preview(
    tm: trimesh.Trimesh, path: Path, thickness: float, two_tier: bool, radius: float
) -> None:
    """Лицо и оборот рядом, раскраска «как после смены филамента»: корпус в светлой розе,
    буквы в ink, при --two-tier нижняя строка в accent-deep. Дно канавки на обороте чуть
    темнее — иначе при глубине 0,6 мм её выдают только стенки, и марка на превью не читается."""
    from PIL import Image, ImageDraw

    from brand import GOLOS_MED, MUTED, font

    def flipped(mesh: trimesh.Trimesh) -> trimesh.Trimesh:
        """Поворот на 180° вокруг вертикали (как переворачивают медаль) — оборотом вверх.
        Поворот, не зеркало: обход граней не трогаем, иначе нормали смотрят внутрь."""
        v = mesh.vertices.copy()
        v[:, 0] = -v[:, 0]
        v[:, 2] = thickness - v[:, 2]
        return trimesh.Trimesh(vertices=v, faces=mesh.faces, process=False)

    panel = (int(radius * 2 * PX_PER_MM * 1.25), int(radius * 2 * PX_PER_MM * 0.95))
    bg = (255, 255, 255)
    sheet = Image.new("RGB", (panel[0] * 2, panel[1] + 48), bg)
    d = ImageDraw.Draw(sheet)
    f = font(GOLOS_MED, 22)

    zmax = tm.vertices[tm.faces][:, :, 2].max(axis=1)
    zmin = tm.vertices[tm.faces][:, :, 2].min(axis=1)
    front = np.tile(np.array(ACCENT_TINT, dtype=float), (len(tm.faces), 1))
    front[zmax > thickness + 1e-6] = INK
    if two_tier:
        front[zmax > thickness + RELIEF_TWO_TIER[0] + 1e-6] = ACCENT_DEEP
    back = np.tile(np.array(ACCENT_TINT, dtype=float), (len(tm.faces), 1))
    back[(zmin > 1e-6) & (zmax < RECESS + 1e-6)] = np.array(ACCENT_TINT) * 0.86  # дно канавки

    for i, (title, mesh, colours) in enumerate(
        [("лицо", tm, front), ("оборот", flipped(tm), back)]
    ):
        sheet.paste(rasterize(mesh, colours, panel, bg), (i * panel[0], 48))
        tw = f.getlength(title)
        d.text((i * panel[0] + (panel[0] - tw) / 2, 14), title, font=f, fill=MUTED)
    sheet.save(path, "PNG", optimize=True)


# ── Запуск ──────────────────────────────────────────────────────────────────────────────────
def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    ap.add_argument("--diameter", type=float, default=DIAMETER, help="мм, по умолчанию 40")
    ap.add_argument("--thickness", type=float, default=THICKNESS, help="мм, по умолчанию 4")
    ap.add_argument(
        "--two-tier", action="store_true", help="нижняя строка выше верхней — под 3 цвета"
    )
    ap.add_argument("--no-preview", action="store_true", help="не рисовать PNG (быстрее)")
    a = ap.parse_args()

    m, size_front, size_back = build(a.diameter, a.thickness, a.two_tier)
    mesh = m.to_mesh()
    tm = trimesh.Trimesh(
        vertices=np.asarray(mesh.vert_properties)[:, :3],
        faces=np.asarray(mesh.tri_verts),
        process=True,
    )
    assert tm.is_watertight, "меш не замкнут — слайсер такое не возьмёт"

    OUT.mkdir(exist_ok=True)
    stem = "swap-token" + ("-2tier" if a.two_tier else "")
    for ext in ("stl", "obj"):
        tm.export(OUT / f"{stem}.{ext}")
    if not a.no_preview:
        preview(tm, OUT / f"{stem}.png", a.thickness, a.two_tier, a.diameter / 2)

    grams = m.volume() / 1000 * 1.24  # PLA
    lo, hi = tm.bounds
    heights = "/".join(str(h) for h in (RELIEF_TWO_TIER if a.two_tier else (RELIEF,)))
    print(
        f"{stem}: {hi[0] - lo[0]:.1f}×{hi[1] - lo[1]:.1f}×{hi[2] - lo[2]:.1f} мм, "
        f"{len(tm.faces)} треугольников, ≈{grams:.1f} г PLA"
    )
    print(f"  лицо: кегль {size_front:.2f} мм (капитель ≈{size_front * 0.75:.1f}), буквы {heights} мм вверх")
    print(f"  оборот: кегль {size_back:.2f} мм, буквы {RECESS} мм вглубь, зеркально")
    print(f"  → {OUT.relative_to(HERE.parent)}/{stem}.stl / .obj" + ("" if a.no_preview else " / .png"))


if __name__ == "__main__":
    main()
