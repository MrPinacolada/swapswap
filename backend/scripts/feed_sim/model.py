"""Модель синтетического человека: скрытый вкус → полезность товара → поведение в ленте.

Два слоя, и путать их нельзя:

- **вкус** (`Taste`) — правда, по которой считаются метрики. Лента её не видит; видит только
  сигналы. Часть осей вкуса совпадает с признаками ленты (атомик, цвет, магазин, цена, стиль…),
  часть намеренно нет (`vendor` — бренд внутри мультибрендового магазина, `words` — ткань и детали
  из названия и описания). Необучаемая часть показывает потолок и то, какого признака ленте не
  хватает;
- **поведение** (`decide`) — как вкус превращается в сигналы: сердце, скип с вниманием, уход в
  магазин. Метрики считаются по полезности `u`, а не по сердцам: сердце шумное.

Товар человек «видит» полнее, чем лента: цвет по фото есть всегда (Sonnet при любой уверенности,
иначе слово фида, иначе цвет из названия), а лента берёт цвет только по порогу доверия. Это и
есть реальность: на фото цвет виден, даже если нейронка до кадра не дошла.
"""

from __future__ import annotations

import hashlib
import math
import random
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Literal

Position = Literal["main", "kids"]

AXES: tuple[str, ...] = (
    "atom",
    "group",
    "color",
    "print",
    "style",
    "silhouette",
    "fit",
    "length",
    "material",
    "store",
    "vendor",
    "words",
    "kid_gender",
)
# Оси, которых у ленты нет в признаках: бренд внутри магазина и слова из текста.
HIDDEN_AXES: frozenset[str] = frozenset({"vendor", "words", "fit", "length", "material"})


@dataclass(frozen=True)
class Taste:
    """Вкус: ось → значение → вес (от −3 до +3; 0 и отсутствие одинаковы). Цена — коридор."""

    prefs: Mapping[str, Mapping[str, float]] = field(default_factory=dict)
    price_lo: int | None = None  # ниже — «не моё» с весом `cheap_penalty`
    price_hi: int | None = None  # выше — штраф растёт с перебором
    price_max: int | None = None  # выше — не возьмёт ни при каком вкусе
    cheap_penalty: float = 0.0

    def w(self, axis: str, value: str | None) -> float:
        if value is None:
            return 0.0
        return float(self.prefs.get(axis, {}).get(value, 0.0))


@dataclass(frozen=True)
class Persona:
    id: str
    name: str
    about: str
    archetype: str
    position: Position
    city: str
    taste: Taste
    # Её размеры по всем шкалам (коды `ItemSize`). Пусто — размер не важен.
    sizes: tuple[str, ...] = ()
    # Смена вкуса: с сессии `drift_from` (с единицы) правдой становится `drift`.
    drift: Taste | None = None
    drift_from: int = 0
    # Доля каталога её ленты, которую она сохранила бы (калибровка сдвига сигмоиды).
    like_rate: float = 0.08
    # Крутизна: высокая — решает чётко по вкусу, низкая — шумно.
    decisiveness: float = 2.0
    # Личный шум на пару (персона, товар): «просто нравится», необъяснимое признаками.
    quirk: float = 0.6
    speed: float = 1.0  # множитель времени на карточке
    filter_sizes: bool = False  # ставит свои размеры в шторке
    filter_price_max: int | None = None  # ставит потолок цены в шторке
    sessions: int = 5
    cards: int = 40  # сколько карточек за сессию готова посмотреть
    boredom: int = 20  # столько карточек подряд без сердца — и она закрывает ленту

    def taste_at(self, session_no: int) -> Taste:
        if self.drift is not None and session_no >= self.drift_from:
            return self.drift
        return self.taste

    @property
    def random(self) -> bool:
        return not any(self.taste.prefs.values()) and self.quirk == 0.0


@dataclass(frozen=True, slots=True)
class ItemView:
    """Товар глазами человека (не ленты)."""

    id: int
    store: str  # connector_key
    vendor: str | None
    atom: str | None
    group: str | None
    price: int
    colors: tuple[str, ...]  # главный первым
    print: str | None
    styles: tuple[str, ...]
    silhouette: str | None
    fit: str | None
    length: str | None
    material: str | None
    kid_gender: str | None
    sizes: frozenset[str]
    pictures: int
    text: str  # название + описание, нижний регистр
    # `sizes_in_stock IS NOT NULL`: про размеры что-то известно. `sizes` пусто при True — всё
    # распродано (SZ-NULL); при False — фид размеров не отдаёт (D-162).
    sizes_known: bool = True


SCALES: tuple[str, ...] = ("APPAREL_", "SHOE_", "KIDS_H_", "KIDS_S_")


def scale_of(code: str) -> str | None:
    return next((p for p in SCALES if code.startswith(p)), None)


def size_ok(p: Persona, it: ItemView) -> bool:
    """Есть ли её размер. У товара нет размеров этой шкалы (сумка, шапка) — не мешает."""
    if not p.sizes or not it.sizes:
        return True
    for scale in {scale_of(z) for z in it.sizes} - {None}:
        mine = {z for z in p.sizes if z.startswith(str(scale))}
        if mine and not (mine & it.sizes):
            return False
    return True


def visual_score(t: Taste, it: ItemView) -> float:
    """Насколько вещь ей нравится по виду — без цены и размера."""
    s = t.w("atom", it.atom) + t.w("group", it.group)
    if it.colors:
        s += t.w("color", it.colors[0]) + 0.4 * sum(t.w("color", c) for c in it.colors[1:2])
    s += t.w("print", it.print)
    if it.styles:
        s += sum(t.w("style", x) for x in it.styles) / len(it.styles)
    s += t.w("silhouette", it.silhouette) + t.w("fit", it.fit) + t.w("length", it.length)
    s += t.w("material", it.material)
    s += t.w("store", it.store) + t.w("vendor", it.vendor) + t.w("kid_gender", it.kid_gender)
    for stem, w in t.prefs.get("words", {}).items():
        if stem in it.text:
            s += w
    return s


def price_score(t: Taste, price: int) -> float:
    if t.price_max is not None and price > t.price_max:
        return -4.0
    if t.price_hi is not None and price > t.price_hi:
        return -1.5 * min((price - t.price_hi) / t.price_hi, 1.0)
    if t.price_lo is not None and price < t.price_lo:
        return -t.cheap_penalty
    return 0.0


def quirk_noise(pid: str, item_id: int) -> float:
    """N(0, 1), детерминированный на пару (персона, товар): повторный показ — тот же ответ."""
    h = hashlib.blake2b(f"{pid}:{item_id}".encode(), digest_size=16).digest()
    u1 = (int.from_bytes(h[:8], "big") + 1) / 2.0**64
    u2 = int.from_bytes(h[8:], "big") / 2.0**64
    return math.sqrt(-2.0 * math.log(u1)) * math.cos(2.0 * math.pi * u2)


def _sigmoid(x: float) -> float:
    if x >= 0:
        return 1.0 / (1.0 + math.exp(-x))
    e = math.exp(x)
    return e / (1.0 + e)


@dataclass
class Utility:
    """Полезность товаров ленты для персоны при одном вкусе: `u` (сохранила бы) и `interest`
    (зацепило взглядом — без цены и размера). Сдвиг подобран так, чтобы средняя `u` по видимому
    ей каталогу равнялась `like_rate`: персоны сравнимы, и у каждой есть что показывать."""

    u: dict[int, float]
    interest: dict[int, float]
    bias: float


def calibrate(p: Persona, t: Taste, items: Sequence[ItemView]) -> Utility:
    k = p.decisiveness
    full: list[float] = []
    vis: list[float] = []
    for it in items:
        q = p.quirk * quirk_noise(p.id, it.id)
        v = visual_score(t, it) + q
        f = v + price_score(t, it.price) + (0.0 if size_ok(p, it) else -1.5)
        vis.append(v)
        full.append(f)
    if not items:
        return Utility({}, {}, 0.0)

    def mean_u(b: float) -> float:
        return sum(_sigmoid(k * x - b) for x in full) / len(full)

    lo, hi = -40.0, 40.0
    for _ in range(60):
        mid = (lo + hi) / 2.0
        if mean_u(mid) > p.like_rate:
            lo = mid
        else:
            hi = mid
    b = (lo + hi) / 2.0
    u = {it.id: _sigmoid(k * x - b) for it, x in zip(items, full, strict=True)}
    interest = {it.id: _sigmoid(k * x - b) for it, x in zip(items, vis, strict=True)}
    return Utility(u=u, interest=interest, bias=b)


@dataclass(frozen=True)
class Decision:
    heart: bool
    out: bool
    dwell_ms: int
    photo_views: int
    zoomed: bool
    info_opened: bool


def decide(p: Persona, it: ItemView, u: float, interest: float, rng: random.Random) -> Decision:
    """Одна карточка: сердце с вероятностью `u`; внимание — от того, как зацепило по виду.
    «Нравится, но дорого / нет размера» даёт долгий взгляд и скип — ровно случай внимания."""
    heart = rng.random() < u
    can_buy = (p.taste.price_max is None or it.price <= p.taste.price_max) and size_ok(p, it)
    out = heart and can_buy and u > 0.6 and rng.random() < 0.3
    median = 900.0 + 5500.0 * interest**1.3
    dwell = p.speed * median * math.exp(0.45 * rng.gauss(0.0, 1.0))
    dwell_ms = int(min(max(dwell, 200.0), 60_000.0))
    views = 1
    if it.pictures > 1:
        if interest > 0.3:
            views = 1 + sum(1 for _ in range(it.pictures - 1) if rng.random() < min(0.9, interest))
        elif rng.random() < 0.15:
            views = 2
    zoomed = interest > 0.5 and rng.random() < 0.3 * interest
    info = rng.random() < 0.6 * interest**2
    return Decision(heart, out, dwell_ms, min(views, it.pictures or 1), zoomed, info)
