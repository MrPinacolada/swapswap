"""Фишка офлайн-свопа — модель под 3D-печать: STL + OBJ + превью → в `token/`.

    cd marketing && uv run token3d.py                # swap-token.stl / .obj / .png
    cd marketing && uv run token3d.py --hole         # с ушком под кольцо для ключей
    cd marketing && uv run token3d.py --back 1       # на обороте «1» вместо «ДАРОМ» (--back "" — пусто)
    cd marketing && uv run token3d.py --two-tier     # две высоты букв — под трёхцветную печать
    cd marketing && uv run token3d.py --diameter 45  # другой размер, всё остальное подстроится

Зависимости — в шапке файла (PEP 723): `uv` ставит их в свой кэш, venv бэкенда не трогаем.
Первый запуск качает manifold3d/trimesh/matplotlib (~1 мин), дальше — секунды.

ЧТО ЭТО ЗА ПРЕДМЕТ. Монета Ø40 × 4 мм (чуть крупнее покерной фишки), фаска 45° по верхней и
нижней кромке. Лицо — вордмарк из `brand.py` (тот же `SWAP` над `SWAP`, тот же трекинг, шаг и
сдвиг, что на лендинге), выдавленный на 0,8 мм. Оборот — слово «ДАРОМ» (первое слово маркизы),
утопленное на 0,6 мм. Больше на фишке ничего нет: смелость в масштабе, а не в бортиках и
надписях по кругу (см. шапку `brand.py`).

ПОЧЕМУ ГЕОМЕТРИЯ ИМЕННО ТАКАЯ — всё под FDM-печать без поддержек, лицом вверх:

- Лицо ВЫДАВЛЕНО, оборот УТОПЛЕН. Выступающие буквы на стороне, лежащей на столе, напечатать
  нельзя (пришлось бы печатать на поддержках или переворачивать), а канавки в нижней грани
  выходят чёткими: потолок канавки 0,6 мм перекрывает ширину буквы (≤2 мм) без провисаний.
- Оборот ЗЕРКАЛЕН в модели — иначе после переворота фишки слово читалось бы задом наперёд.
  Переворот «вокруг вертикали» (как медаль): ушко, если есть, остаётся сверху.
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
from collections.abc import Callable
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
HOLE_D = 4.5  # ушко под кольцо (--hole)
HOLE_INSET = 4.5  # центр ушка от кромки: стенка 2,25 мм на полной толщине
HOLE_CLEAR = 1.2  # буквы не ближе к ушку, чем на столько
SEGMENTS = 256  # сегментов окружности: грань 0,5 мм на Ø40, на печати не видна
BACK_TEXT = "ДАРОМ"
FONT_UNITS = 1000  # TextPath рисует в этих единицах на em, потом делим

Rings = list[np.ndarray]  # контуры одной буквы, (n, 2) в мм

# ── Контуры букв ────────────────────────────────────────────────────────────────────────────
_props = FontProperties(fname=str(UNBOUNDED))
_tt = TTFont(str(UNBOUNDED))
_cmap = _tt.getBestCmap()
_hmtx = _tt["hmtx"]
_upm = _tt["head"].unitsPerEm


def glyph(ch: str) -> tuple[Rings, float]:
    """Контуры буквы в em (1.0 = кегль) и её advance в em — по hmtx, как `font.getlength` в PIL."""
    if ord(ch) not in _cmap:
        raise SystemExit(f"в Unbounded нет глифа для {ch!r}")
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


def centred(groups: list[list[Rings]], shift_y: float) -> list[list[Rings]]:
    """Сдвигает bbox всех контуров центром в (0, shift_y)."""
    pts = np.vstack([r for g in groups for rings in g for r in rings])
    lo, hi = pts.min(axis=0), pts.max(axis=0)
    d = -(lo + hi) / 2 + (0, shift_y)
    return [[[r + d for r in rings] for rings in g] for g in groups]


def wordmark(size: float, shift_y: float) -> list[list[Rings]]:
    """Локап `SWAP`/`SWAP`: [верхняя строка, нижняя строка] — метрики из brand.py, не подобранные."""
    top = line(MARK, size, 0, 0, MARK_TRACKING)
    bottom = line(MARK, size, MARK_OFFSET * size, -MARK_LINE_STEP * size, MARK_TRACKING)
    return centred([top, bottom], shift_y)


def word(text: str, size: float, shift_y: float) -> list[list[Rings]]:
    return centred([line(text, size, 0, 0, 0.0)], shift_y)


# ── Подбор кегля ────────────────────────────────────────────────────────────────────────────
Circle = tuple[float, float, float]  # cx, cy, r


def fits(groups: list[list[Rings]], r_fit: float, avoid: list[Circle]) -> bool:
    pts = np.vstack([r for g in groups for rings in g for r in rings])
    if np.hypot(pts[:, 0], pts[:, 1]).max() > r_fit:
        return False
    return all(np.hypot(pts[:, 0] - cx, pts[:, 1] - cy).min() >= r for cx, cy, r in avoid)


def fit(
    build: Callable[[float], list[list[Rings]]],
    r_fit: float,
    avoid: list[Circle],
    start: float = 30.0,
    step: float = 0.05,
) -> tuple[float, list[list[Rings]]]:
    """Наибольший кегль, при котором все вершины внутри круга и вне запретных зон (ушко)."""
    size = start
    while size > 1.0:
        groups = build(size)
        if fits(groups, r_fit, avoid):
            return size, groups
        size -= step
    raise SystemExit("надпись не помещается на фишку даже кеглем 1 мм — проверь --diameter/--back")


# ── Тела ────────────────────────────────────────────────────────────────────────────────────
def cross_section(groups: list[list[Rings]], mirror_x: bool = False) -> CrossSection:
    """Объединение букв. NonZero — см. шапку про петлю P. Зеркало — знаком X: NonZero к
    направлению обхода безразлично, поэтому отдельно переворачивать контуры не нужно."""
    sx = -1.0 if mirror_x else 1.0
    cs = CrossSection()
    for g in groups:
        for rings in g:
            if rings:
                cs = cs + CrossSection(
                    [(r * (sx, 1.0)).tolist() for r in rings], fillrule=FillRule.NonZero
                )
    return cs


def body(radius: float, thickness: float, hole: bool) -> Manifold:
    """Тело вращения: фаска снизу и сверху, при --hole — сквозное ушко у верхней кромки."""
    profile = [
        (0.0, 0.0),
        (radius - CHAMFER_BOTTOM, 0.0),
        (radius, CHAMFER_BOTTOM),
        (radius, thickness - CHAMFER_TOP),
        (radius - CHAMFER_TOP, thickness),
        (0.0, thickness),
    ]
    m = Manifold.revolve(CrossSection([profile]), circular_segments=SEGMENTS)
    if hole:
        drill = Manifold.cylinder(thickness + 2, HOLE_D / 2, HOLE_D / 2, 64)
        m = m - drill.translate((0, radius - HOLE_INSET, -1))
    return m


def build(
    diameter: float, thickness: float, hole: bool, back: str, two_tier: bool
) -> tuple[Manifold, dict[str, float]]:
    radius = diameter / 2
    hole_c = (0.0, radius - HOLE_INSET)
    avoid = [(*hole_c, HOLE_D / 2 + HOLE_CLEAR)] if hole else []
    # С ушком локап уезжает чуть вниз — иначе подбор кегля упирается в ушко верхним углом и
    # мельчит всю марку ради пары миллиметров.
    shift = -1.5 if hole else 0.0

    m = body(radius, thickness, hole)

    size_front, lines = fit(
        lambda s: wordmark(s, shift), radius - CHAMFER_TOP - MARGIN, avoid
    )
    heights = RELIEF_TWO_TIER if two_tier else (RELIEF, RELIEF)
    for group, h in zip(lines, heights):
        m = m + Manifold.extrude(cross_section([group]), h).translate((0, 0, thickness))

    size_back = 0.0
    if back:
        size_back, groups = fit(
            lambda s: word(back, s, shift), radius - CHAMFER_BOTTOM - MARGIN, avoid
        )
        # Режем с запасом снизу (z от −1), чтобы дно канавки не совпадало с гранью тела.
        cut = Manifold.extrude(cross_section(groups, mirror_x=True), RECESS + 1)
        m = m - cut.translate((0, 0, -1))
    return m, {"size_front": size_front, "size_back": size_back}


# ── Превью ──────────────────────────────────────────────────────────────────────────────────
def preview(
    tm: trimesh.Trimesh, path: Path, thickness: float, two_tier: bool, radius: float
) -> None:
    """Две проекции — лицо и оборот — с раскраской «как после смены филамента»: корпус в
    светлой розе, буквы в ink, при --two-tier нижняя строка в accent-deep."""
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.colors import LightSource
    from mpl_toolkits.mplot3d.art3d import Poly3DCollection

    def rgb(c: tuple[int, int, int]) -> tuple[float, float, float]:
        return tuple(v / 255 for v in c)

    def flipped(mesh: trimesh.Trimesh) -> trimesh.Trimesh:
        """Поворот на 180° вокруг вертикали (как переворачивают медаль) — оборотом вверх."""
        v = mesh.vertices.copy()
        v[:, 0] = -v[:, 0]
        v[:, 2] = thickness - v[:, 2]
        # Поворот, не зеркало — обход граней не трогаем, иначе нормали смотрят внутрь и
        # оборот рисуется чёрным.
        return trimesh.Trimesh(vertices=v, faces=mesh.faces, process=False)

    fig = plt.figure(figsize=(12, 6), facecolor="white")
    views = [("лицо", tm, True), ("оборот", flipped(tm), False)]
    for i, (title, mesh, colour_letters) in enumerate(views):
        ax = fig.add_subplot(1, 2, i + 1, projection="3d")
        tris = mesh.vertices[mesh.faces]
        zmax = tris[:, :, 2].max(axis=1)
        colours = np.tile(rgb(ACCENT_TINT), (len(tris), 1))
        if colour_letters:
            colours[zmax > thickness + 1e-6] = rgb(INK)
            if two_tier:
                colours[zmax > thickness + RELIEF_TWO_TIER[0] + 1e-6] = rgb(ACCENT_DEEP)
        pc = Poly3DCollection(
            tris,
            facecolors=colours,
            edgecolor="none",
            antialiased=False,  # иначе стыки треугольников просвечивают «паутиной»
            shade=True,
            lightsource=LightSource(azdeg=315, altdeg=55),
        )
        ax.add_collection3d(pc)
        ax.set_xlim(-radius, radius)
        ax.set_ylim(-radius, radius)
        ax.set_zlim(-radius * 0.35, radius * 0.35)
        ax.set_box_aspect((1, 1, 0.35))
        ax.view_init(elev=48, azim=-62)
        ax.set_axis_off()
        ax.set_title(title, fontsize=13, y=0.88)
    fig.subplots_adjust(left=0, right=1, top=1, bottom=0, wspace=0)
    fig.savefig(path, dpi=110)
    plt.close(fig)


# ── Запуск ──────────────────────────────────────────────────────────────────────────────────
def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    ap.add_argument("--diameter", type=float, default=DIAMETER, help="мм, по умолчанию 40")
    ap.add_argument("--thickness", type=float, default=THICKNESS, help="мм, по умолчанию 4")
    ap.add_argument("--hole", action="store_true", help="ушко Ø4,5 под кольцо у верхней кромки")
    ap.add_argument("--back", default=BACK_TEXT, help='текст оборота, "" — без оборота')
    ap.add_argument(
        "--two-tier", action="store_true", help="нижняя строка выше верхней — под 3 цвета"
    )
    ap.add_argument("--no-preview", action="store_true", help="не рисовать PNG (быстрее)")
    a = ap.parse_args()

    m, info = build(a.diameter, a.thickness, a.hole, a.back, a.two_tier)
    mesh = m.to_mesh()
    tm = trimesh.Trimesh(
        vertices=np.asarray(mesh.vert_properties)[:, :3],
        faces=np.asarray(mesh.tri_verts),
        process=True,
    )
    assert tm.is_watertight, "меш не замкнут — слайсер такое не возьмёт"

    OUT.mkdir(exist_ok=True)
    stem = "swap-token" + ("-hole" if a.hole else "") + ("-2tier" if a.two_tier else "")
    for ext in ("stl", "obj"):
        tm.export(OUT / f"{stem}.{ext}")
    if not a.no_preview:
        preview(tm, OUT / f"{stem}.png", a.thickness, a.two_tier, a.diameter / 2)

    grams = m.volume() / 1000 * 1.24  # PLA
    lo, hi = tm.bounds
    print(
        f"{stem}: {hi[0] - lo[0]:.1f}×{hi[1] - lo[1]:.1f}×{hi[2] - lo[2]:.1f} мм, "
        f"{len(tm.faces)} треугольников, ≈{grams:.1f} г PLA"
    )
    print(
        f"  лицо: вордмарк кеглем {info['size_front']:.2f} мм "
        f"(капитель ≈{info['size_front'] * 0.75:.1f} мм), высота букв "
        f"{'/'.join(str(h) for h in (RELIEF_TWO_TIER if a.two_tier else (RELIEF,)))} мм"
    )
    if a.back:
        print(f"  оборот: «{a.back}» кеглем {info['size_back']:.2f} мм, глубина {RECESS} мм")
    print(f"  → {OUT.relative_to(HERE.parent)}/{stem}.stl / .obj" + ("" if a.no_preview else " / .png"))


if __name__ == "__main__":
    main()
