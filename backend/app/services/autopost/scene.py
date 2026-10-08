"""Сцена образа дня (спека tg-autopost §14.2): автораскладка пэкшотов на одном холсте, дельты
модератора поверх неё и сборка холста в картинку.

Чистые функции без базы и сети. Правила позы — те же, что у сцены гардероба
(`mobile/src/components/wardrobe/LookStage.tsx`, D-98), пересчитанные с базы сцены 226×284 на
холст шаблона: верх/платье и низ колонкой с лёгким наклоном, верхняя одежда выглядывает справа и
лежит под всеми, обувь в правом нижнем углу, сумки и аксессуары по углам; порядок слоёв — как
надевают. Размер вещи — от слота (низ и платье крупнее, обувь и мелочь мельче).

Дельты (`AutopostPost.layout.items`) — ровно `LookItem.layout_*`: `dx`/`dy` — доли размера
холста (−1…1), `scale` 0.5…2, `deg` поверх наклона слота, `z` — счётчик выноса наверх (None —
слой из семантики). Редактор CRM считает позицию теми же формулами (`SceneEditor.vue`), поэтому
то, что модератор видит на полотне, совпадает с тем, что нарисует сервер.

`compose` детерминирован: тот же вход — те же байты (Pillow без случайности и времени).
"""

from __future__ import annotations

import io
import json
import math
from collections.abc import Iterable, Sequence
from dataclasses import asdict, dataclass
from typing import Any
from uuid import uuid4

from PIL import Image, ImageOps

from app.core.errors import AppError

#: Публичный префикс собранной сцены (`storage._PUBLIC_PREFIXES`): те же пэкшоты, ПД нет.
PREFIX = "tgpost/scenes/"

#: База сцены гардероба (`LookStage.COMPACT_BASE`): размеры и отступы позы заданы в ней.
BASE_W, BASE_H = 226, 284
_BODY, _DRESS, _FOOT = 150, 170, 92
#: Слои как надевают (D-98): обувь и мелочь на «земле», верхняя одежда под всем, платье поверх.
Z_GROUND, Z_OUTER, Z_BOTTOM, Z_TOP, Z_DRESS = 0, 1, 2, 4, 5
#: Вынесенная тапом вещь встаёт выше всей семантической шкалы (`LookStage.RAISED_Z`).
RAISED_Z = 10

#: Границы дельт — зеркало `schemas/wardrobe.LookLayout` (и `mobile/lib/lookLayout`).
SHIFT_MAX = 1.0
SCALE_MIN, SCALE_MAX = 0.5, 2.0
DEG_MAX = 180.0
Z_MAX = 64

#: Углы мелочи (сумки, аксессуары) в базе сцены: (top, bottom, left, right, deg).
_ACC_POSE: tuple[dict[str, float], ...] = (
    {"top": 18, "left": 16, "deg": -12},
    {"top": 26, "right": 18, "deg": 12},
    {"bottom": 24, "left": 20, "deg": 12},
    {"bottom": 68, "right": 14, "deg": -12},
)

Member = tuple[int, str, int, int]  # (product_id, slot, image_w, image_h)


@dataclass(frozen=True)
class Placement:
    """Где лежит вещь на холсте: `x, y` — левый верх НЕповёрнутого бокса в пикселях холста,
    `w, h` — его размер, `deg` — поворот вокруг центра (по часовой, как CSS), `z` — слой."""

    product_id: int
    x: float
    y: float
    w: float
    h: float
    deg: float
    z: int

    @property
    def cx(self) -> float:
        return self.x + self.w / 2

    @property
    def cy(self) -> float:
        return self.y + self.h / 2

    def as_api(self) -> dict[str, Any]:
        d = asdict(self)
        return {k: (round(v, 2) if isinstance(v, float) else v) for k, v in d.items()}


@dataclass(frozen=True)
class Delta:
    product_id: int
    dx: float = 0.0
    dy: float = 0.0
    scale: float = 1.0
    deg: float = 0.0
    z: int | None = None

    @property
    def is_set(self) -> bool:
        """Дельта не нулевая: есть что хранить поверх автораскладки (нули ≡ автораскладка)."""
        return bool(self.dx or self.dy or self.scale != 1 or self.deg or self.z is not None)

    def as_json(self) -> dict[str, Any]:
        return {
            "product_id": self.product_id,
            "dx": round(self.dx, 4),
            "dy": round(self.dy, 4),
            "scale": round(self.scale, 4),
            "deg": round(self.deg, 2),
            "z": self.z,
        }


def new_key(post_id: int) -> str:
    """Ключ сцены поста. С уникальным хвостом, а не ровно `<post_id>.png`: перерисовка
    (пэкшот заново, раскладка, «другой креатив») кладёт новый файл и удаляет прежний — как у
    креатива. Иначе опоздавший рендер из гонки §12.4 перезаписал бы сцену победителя, а CDN
    отдавал бы прежнюю раскладку."""
    return f"{PREFIX}{post_id}-{uuid4().hex[:12]}.png"


def image_size(data: bytes) -> tuple[int, int]:
    """Размер кадра с учётом EXIF-поворота (не грузит пиксели целиком)."""
    with Image.open(io.BytesIO(data)) as im:
        turned = ImageOps.exif_transpose(im)
        return (turned.width, turned.height) if turned is not None else im.size


# ── автораскладка ──────────────────────────────────────────────────────────────────────────────


def _fit(w: int, h: int, box: float) -> tuple[float, float]:
    """`contain` кадра в квадрат `box`: как `<Img contentFit="contain">` на сцене гардероба."""
    if w <= 0 or h <= 0:
        return box, box
    k = box / max(w, h)
    return w * k, h * k


def auto_layout(members: Sequence[Member], scene_w: int, scene_h: int) -> list[Placement]:
    """Поза вещей по слотам, детерминирована от состава и размеров кадров.

    Масштаб позы — от ширины холста (у 2:3 он уже базы 226×284), так колонна верх+низ
    (272 базовых) занимает ~80% высоты. Вещь без известного слота или вторая вещь того же слота
    кладётся как мелочь — молча терять вещи образа нельзя (D-98 R4)."""
    k = min(scene_w / BASE_W, scene_h / BASE_H)
    cx, cy = scene_w / 2, scene_h / 2
    body, dress_sz, foot = _BODY * k, _DRESS * k, _FOOT * k

    by_slot: dict[str, list[Member]] = {}
    for m in members:
        by_slot.setdefault(m[1], []).append(m)

    def take(slot: str) -> Member | None:
        lst = by_slot.get(slot)
        return lst.pop(0) if lst else None

    top, dress, bottom = take("TOP"), take("DRESS"), take("BOTTOM")
    outer, foot_m = take("OUTERWEAR"), take("FOOTWEAR")
    # Всё остальное — мелочь по углам: сумки, аксессуары, лишние вещи тех же слотов.
    small: list[Member] = [m for m in members if m not in (top, dress, bottom, outer, foot_m)]

    out: list[Placement] = []

    def put(m: Member, left: float, top_: float, box: float, deg: float, z: int) -> None:
        w, h = _fit(m[2], m[3], box)
        bx, by = left + box / 2, top_ + box / 2
        out.append(Placement(m[0], bx - w / 2, by - h / 2, w, h, deg, z))

    # Колонна слоёв (D-98): поток TOP → DRESS → BOTTOM, отрисовка по z.
    column: list[tuple[Member, float, float, float, float, int]] = []  # m, size, dx, deg, mt, z
    if top is not None:
        column.append((top, body, (-14 if dress else -8) * k, -6.0 if dress else -4.0, 0.0, Z_TOP))
    if dress is not None:
        column.append((dress, dress_sz, 0.0, -2.0, (-100 * k) if top else 0.0, Z_DRESS))
    if bottom is not None:
        mt = (-98 if dress else -28 if top else 0) * k
        column.append(
            (bottom, body, (16 if dress else 10) * k, 5.0 if dress else 2.5, mt, Z_BOTTOM)
        )
    outer_peeks = outer is not None and bool(column)
    if outer is not None and not column:
        column.append((outer, body, 0.0, -6.0, 0.0, Z_OUTER))

    col_w = dress_sz if dress is not None else body
    col_h = sum(mt + size for _m, size, _dx, _deg, mt, _z in column)
    run = 0.0
    for m, size, dx, deg, mt, z in column:
        run += mt
        put(m, cx - size / 2 + dx, cy - col_h / 2 + run, size, deg, z)
        run += size
    if outer_peeks and outer is not None:
        # Выглядывает справа из-под колонны (спека §14.2; в гардеробе — слева).
        put(outer, cx + col_w / 2 + 34 * k - body, cy - col_h / 2 - 6 * k, body, -6.0, Z_OUTER)
    if foot_m is not None:
        put(foot_m, scene_w - 18 * k - foot, scene_h - 24 * k - foot, foot, -9.0, Z_GROUND)

    pieces = len(column) + (1 if outer_peeks else 0) + (1 if foot_m else 0)
    n_all = pieces + len(small)
    acc = (46 if n_all <= 4 else 42 if n_all <= 6 else 38) * k
    for i, m in enumerate(small):
        corner = i % len(_ACC_POSE)  # угол повторяется по кругу — и его занятость тоже
        pose = dict(_ACC_POSE[corner])
        if corner == 1 and outer is not None:
            pose = {"top": 158, "right": 12, "deg": 9}  # верхний правый угол занят верхней одеждой
        elif corner == 3 and foot_m is not None:
            pose["bottom"] = 128  # нижний правый — обувью
        shift = 10 * k * (i // len(_ACC_POSE))  # пятая и дальше — лесенкой от своего угла
        left = (
            pose["left"] * k + shift
            if "left" in pose
            else scene_w - pose["right"] * k - acc - shift
        )
        top_ = (
            pose["top"] * k + shift if "top" in pose else scene_h - pose["bottom"] * k - acc - shift
        )
        put(m, left, top_, acc, float(pose["deg"]), Z_GROUND)
    return out


# ── дельты модератора ──────────────────────────────────────────────────────────────────────────


def _invalid(message: str, details: dict[str, Any] | None = None) -> AppError:
    return AppError("autopost_layout_invalid", message, 422, details)


def parse_items(raw: Iterable[Any], member_ids: Iterable[int] | None = None) -> list[Delta]:
    """Дельты из JSON (тело PATCH или `layout.items` из базы). Вещь не из образа, повтор вещи или
    значение вне границ — 422 `autopost_layout_invalid` на весь набор: половина раскладки не
    применяется (как `SetLookLayoutIn`)."""
    allowed = set(member_ids) if member_ids is not None else None
    seen: set[int] = set()
    out: list[Delta] = []
    for i, item in enumerate(raw):
        if not isinstance(item, dict):
            raise _invalid(f"items[{i}]: ожидался объект")
        try:
            pid = int(item["product_id"])
            dx = float(item.get("dx", 0))
            dy = float(item.get("dy", 0))
            scale = float(item.get("scale", 1))
            deg = float(item.get("deg", 0))
            z_raw = item.get("z")
            z = None if z_raw is None else int(z_raw)
        except (KeyError, TypeError, ValueError) as e:
            raise _invalid(f"items[{i}]: нужны product_id и числа dx, dy, scale, deg") from e
        if allowed is not None and pid not in allowed:
            raise _invalid("Этой вещи нет в образе.", {"product_id": pid})
        if pid in seen:
            raise _invalid("Вещь встречается дважды.", {"product_id": pid})
        seen.add(pid)
        for name, v in (("dx", dx), ("dy", dy), ("scale", scale), ("deg", deg)):
            if not math.isfinite(v):
                raise _invalid(f"{name}: не число", {"product_id": pid})
        if not (-SHIFT_MAX <= dx <= SHIFT_MAX and -SHIFT_MAX <= dy <= SHIFT_MAX):
            raise _invalid("Сдвиг вне холста (dx, dy в долях −1…1).", {"product_id": pid})
        if not SCALE_MIN <= scale <= SCALE_MAX:
            raise _invalid("Масштаб от 0.5 до 2.", {"product_id": pid})
        if not -DEG_MAX <= deg <= DEG_MAX:
            raise _invalid("Поворот от −180° до 180°.", {"product_id": pid})
        if z is not None and not 0 <= z <= Z_MAX:
            raise _invalid(f"Слой от 0 до {Z_MAX}.", {"product_id": pid})
        out.append(Delta(pid, dx, dy, scale, deg, z))
    return out


def normalize(layout: dict[str, Any] | None) -> dict[str, Any] | None:
    """`layout` поста в каноническом виде для API и отпечатка; None — как был."""
    if not isinstance(layout, dict):
        return None
    try:
        items = parse_items(layout.get("items") or [])
    except AppError:
        items = []
    return {
        "auto": bool(layout.get("auto", not items)),
        "items": [d.as_json() for d in sorted(items, key=lambda d: d.product_id)],
    }


def signature(layout: dict[str, Any] | None) -> str:
    """Отпечаток раскладки: креатив «из текущей раскладки», если его отпечаток равен этому.
    Автораскладка и пустой набор дельт дают один отпечаток (все нули ≡ автораскладка)."""
    norm = normalize(layout)
    items = [d.as_json() for d in parse_items((norm or {}).get("items", [])) if d.is_set]
    return json.dumps(items, sort_keys=True, separators=(",", ":"))


def apply_deltas(
    auto: Sequence[Placement], layout: dict[str, Any] | None, scene_w: int, scene_h: int
) -> list[Placement]:
    """Поза + дельты модератора, с прижатием к краю: вещь не выходит за холст (по повёрнутому
    боксу); вещь шире холста ставится по центру оси. Без дельт — та же поза, только прижатая."""
    deltas = {d.product_id: d for d in parse_items((normalize(layout) or {}).get("items", []))}
    out: list[Placement] = []
    for p in auto:
        d = deltas.get(p.product_id, Delta(p.product_id))
        w, h = p.w * d.scale, p.h * d.scale
        deg = p.deg + d.deg
        cx = p.cx + d.dx * scene_w
        cy = p.cy + d.dy * scene_h
        z = RAISED_Z + d.z if d.z is not None else p.z
        rad = math.radians(deg)
        bw = abs(w * math.cos(rad)) + abs(h * math.sin(rad))
        bh = abs(w * math.sin(rad)) + abs(h * math.cos(rad))
        cx = scene_w / 2 if bw >= scene_w else min(max(cx, bw / 2), scene_w - bw / 2)
        cy = scene_h / 2 if bh >= scene_h else min(max(cy, bh / 2), scene_h - bh / 2)
        out.append(Placement(p.product_id, cx - w / 2, cy - h / 2, w, h, deg, z))
    return out


def placements(
    members: Sequence[Member], layout: dict[str, Any] | None, scene_w: int, scene_h: int
) -> list[Placement]:
    return apply_deltas(auto_layout(members, scene_w, scene_h), layout, scene_w, scene_h)


# ── сборка холста ──────────────────────────────────────────────────────────────────────────────


def _hex(c: str) -> tuple[int, int, int]:
    c = c.lstrip("#")
    return int(c[0:2], 16), int(c[2:4], 16), int(c[4:6], 16)


def _open_rgba(data: bytes) -> Image.Image:
    raw = Image.open(io.BytesIO(data))
    raw.load()
    img = ImageOps.exif_transpose(raw) or raw
    return img.convert("RGBA")


def compose(
    scene_w: int,
    scene_h: int,
    bg: str,
    images: dict[int, bytes],
    placed: Sequence[Placement],
) -> bytes:
    """Холст: вещи по слоям (`z`, при равенстве — порядок состава), каждая вписана в свой бокс,
    повёрнута вокруг центра с альфой. Пэкшот без прозрачности (вырезка не вышла) ляжет
    прямоугольником — модератор увидит. На выходе PNG RGB на фоне `bg`."""
    canvas = Image.new("RGB", (scene_w, scene_h), _hex(bg))
    order = sorted(range(len(placed)), key=lambda i: (placed[i].z, i))
    for i in order:
        p = placed[i]
        data = images.get(p.product_id)
        if data is None:
            continue
        size = (max(1, round(p.w)), max(1, round(p.h)))
        img = _open_rgba(data).resize(size, Image.Resampling.LANCZOS)
        if p.deg:
            # CSS `rotate` — по часовой, Pillow — против: знак меняем, чтобы совпасть с CRM.
            img = img.rotate(-p.deg, resample=Image.Resampling.BICUBIC, expand=True)
        canvas.paste(img, (round(p.cx - img.width / 2), round(p.cy - img.height / 2)), img)
    buf = io.BytesIO()
    canvas.save(buf, "PNG", optimize=False)
    return buf.getvalue()
