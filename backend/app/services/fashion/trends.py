"""Тренды недели — чистые функции (§17.4, D-181; формулы — ресёрч §2.3 и §3).

Поиск (Wordstat, DataForSEO), по фразе:
1. доля внутри категории `a(t) = (v + 1) / (base + 1)` («бордовый свитер» / «свитер») — сезон
   категории сокращается; у фразы без базы (стили) `a = v + 1`. Единица — сглаживание нулей;
2. `yoy` = среднее `a` за последние 4 недели / за те же недели год назад (снимает сезон самого
   значения), `mom` = к предыдущим 4 неделям (подтверждение);
3. `z = log(yoy)`; рост без подтверждения (`mom < 1`) не выше порога класса;
4. малые объёмы прижимаются к нулю: `z · vol / (vol + K)`, `vol` — сумма за 4 недели.

По значению оси — средневзвешенно по фразам (вес `sqrt(vol)`), каждый источник отдельно:
`ru` (Wordstat, Россия; Москва, Питер, Казань — только на страницу), `global` (DataForSEO по
странам), `audience` (наши сердечки), `supply` (новинки каталога).

Итог `0,55·ru + 0,25·global + 0,10·audience + 0,10·supply`; нет источника — его вес делится на
остальные пропорционально (владелец 09.10). Класс: растёт / держится / падает.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any, Final

from app.services.fashion import vocab

#: Веса итога (владелец 09.10: своих метрик пока мало, им по 10%). Константы в коде.
WEIGHTS: Final[dict[str, float]] = {"ru": 0.55, "global": 0.25, "audience": 0.10, "supply": 0.10}
#: Порог класса по z (log-шкала): ≈ ±28% к прошлому году.
CLASS_THRESHOLD: Final = 0.25
#: Окно сравнения, недель.
WINDOW_WEEKS: Final = 4
#: Минимум недель с точками в окне, иначе сравнения нет.
MIN_POINTS: Final = 2
#: Шринкинг: объём, при котором сигнал берётся наполовину. Wordstat — запросов за 4 недели
#: (ресёрч: «меньше 300 в месяц по РФ»), Google Trends — сумма индекса 0..100 за 4 недели.
SHRINK_K: Final[dict[str, float]] = {"wordstat": 300.0, "dataforseo": 40.0}
#: Наши сигналы: сглаживание (псевдонаблюдений на значение, ресёрч §3).
AUDIENCE_PRIOR: Final = 50.0
SUPPLY_PRIOR: Final = 20.0
#: Блок `trends` для стилиста (§17.4).
MAX_IN: Final = 6
MAX_OUT: Final = 3
MAX_ACCENTS_PER_LOOK: Final = 2
#: Вес значения «брать всегда» не ниже этого (выключатель владельца сильнее слабого сигнала).
FORCED_MIN_WEIGHT: Final = 0.6
MODE_OFF: Final = "off"
MODE_ON: Final = "on"

CLS_UP: Final = "up"
CLS_FLAT: Final = "flat"
CLS_DOWN: Final = "down"

#: Поля сигналов на странице CRM, в её порядке.
SIGNAL_FIELDS: Final = ("ru", "msk", "spb", "kzn", "global", "audience", "supply")

Series = Mapping[date, float]


def iso_week(d: date) -> str:
    y, w, _ = d.isocalendar()
    return f"{y}-W{w:02d}"


def classify(z: float | None) -> str | None:
    if z is None:
        return None
    if z > CLASS_THRESHOLD:
        return CLS_UP
    if z < -CLASS_THRESHOLD:
        return CLS_DOWN
    return CLS_FLAT


def _window(series: Series, end: date, weeks: int = WINDOW_WEEKS) -> list[float]:
    return [series[w] for i in range(weeks) if (w := end - timedelta(weeks=i)) in series]


def _mean(xs: Sequence[float]) -> float | None:
    return sum(xs) / len(xs) if len(xs) >= MIN_POINTS else None


def share_series(series: Series, base: Series | None) -> dict[date, float]:
    """Доля внутри категории по неделям, где есть обе точки; без базы — сам ряд (+1)."""
    if base is None:
        return {w: v + 1.0 for w, v in series.items()}
    return {w: (v + 1.0) / (base[w] + 1.0) for w, v in series.items() if w in base}


@dataclass(frozen=True)
class PhraseSignal:
    z: float
    volume: float
    yoy: float
    mom: float | None


def phrase_signal(
    series: Series, base: Series | None, last_week: date, *, shrink_k: float
) -> PhraseSignal | None:
    """Сигнал одной фразы в одном гео. `None` — нет года назад или мало точек."""
    a = share_series(series, base)
    recent = _mean(_window(a, last_week))
    year_ago = _mean(_window(a, last_week - timedelta(weeks=52)))
    if recent is None or year_ago is None or year_ago <= 0 or recent <= 0:
        return None
    yoy = recent / year_ago
    prev = _mean(_window(a, last_week - timedelta(weeks=WINDOW_WEEKS)))
    mom = recent / prev if prev else None
    z = math.log(yoy)
    if z > CLASS_THRESHOLD and mom is not None and mom < 1.0:
        z = CLASS_THRESHOLD  # рост к прошлому году не подтверждён последним месяцем
    volume = sum(_window(series, last_week))
    z *= volume / (volume + shrink_k)
    return PhraseSignal(z=z, volume=volume, yoy=yoy, mom=mom)


def aggregate(signals: Iterable[PhraseSignal]) -> float | None:
    """z значения оси по его фразам: средневзвешенно, вес `sqrt(vol)`."""
    num = den = 0.0
    for sig in signals:
        w = math.sqrt(sig.volume + 1.0)
        num += w * sig.z
        den += w
    return num / den if den else None


def audience_z(
    hearts_v: float, decisions_v: float, hearts_all: float, decisions_all: float
) -> float | None:
    """Лифт сердечек значения против всех решений, со сглаживанием к общей доле: `log(lift)`.
    `None` — решений за окно нет вовсе."""
    if decisions_all <= 0:
        return None
    base = hearts_all / decisions_all
    if base <= 0:
        return None
    rate = (hearts_v + AUDIENCE_PRIOR * base) / (decisions_v + AUDIENCE_PRIOR)
    return math.log(rate / base)


def audience_signal(z7: float | None, z28: float | None) -> float | None:
    """Сигнал аудитории: лифт за 7 дней; рост выше порога подтверждается тем, что 7 дней не хуже
    28 (как `mom` у поиска)."""
    if z7 is None:
        return None
    if z7 > CLASS_THRESHOLD and z28 is not None and z7 < z28:
        return CLASS_THRESHOLD
    return z7


def supply_z(new_v: float, new_all: float, cat_v: float, cat_all: float) -> float | None:
    """Доля значения среди новинок 30 дней против доли во всём видимом каталоге, сглаженная к
    доле каталога: `log`. `None` — значения нет в каталоге или новинок нет."""
    if cat_all <= 0 or cat_v <= 0 or new_all <= 0:
        return None
    base = cat_v / cat_all
    share_new = (new_v + SUPPLY_PRIOR * base) / (new_all + SUPPLY_PRIOR)
    return math.log(share_new / base)


def combine(z: Mapping[str, float | None]) -> float | None:
    """Итог с перераспределением веса пропавших источников. `None` — нет ни одного."""
    have = {k: w for k, w in WEIGHTS.items() if z.get(k) is not None}
    total = sum(have.values())
    if not total:
        return None
    return sum(w * float(z[k] or 0.0) for k, w in have.items()) / total


# ── значение недели и выбор блока ─────────────────────────────────────────────────────────────


@dataclass
class ValueTrend:
    axis: str
    value: str
    #: z по источникам и гео (`SIGNAL_FIELDS`); `None` — сигнала нет.
    z: dict[str, float | None]
    score: float | None
    #: Категории тренда (атомики фраз с ростом); пусто — без ограничения.
    categories: list[str] = field(default_factory=list)
    #: Видимый каталог по атомикам (группы образа), без учёта погоды.
    catalog: dict[str, int] = field(default_factory=dict)

    @property
    def cls(self) -> str | None:
        return classify(self.score)

    def as_json(self) -> dict[str, Any]:
        return {
            "axis": self.axis,
            "value": self.value,
            "z": self.z,
            "score": self.score,
            "categories": self.categories,
            "catalog": self.catalog,
        }

    @classmethod
    def from_json(cls, raw: Mapping[str, Any]) -> ValueTrend:
        return cls(
            axis=str(raw["axis"]),
            value=str(raw["value"]),
            z=dict(raw.get("z") or {}),
            score=raw.get("score"),
            categories=list(raw.get("categories") or []),
            catalog={str(k): int(v) for k, v in (raw.get("catalog") or {}).items()},
        )

    def catalog_count(self, season: Callable[[str], bool] | None = None) -> int:
        """Сколько вещей со значением в категориях тренда (по погоде, если она дана)."""
        cats = self.categories or list(self.catalog)
        return sum(
            n for c, n in self.catalog.items() if c in cats and (season is None or season(c))
        )


def _clamp01(x: float) -> float:
    return round(max(0.0, min(1.0, x)), 2)


@dataclass(frozen=True)
class Selection:
    in_: list[ValueTrend]
    out: list[ValueTrend]
    weights: dict[tuple[str, str], float]


def select(
    values: Sequence[ValueTrend],
    overrides: Mapping[tuple[str, str], str],
    *,
    season: Callable[[str], bool] | None = None,
) -> Selection:
    """`trends.in` (до 6) и `trends.out` (до 3) с учётом выключателей владельца и каталога:
    в `in` только значения, у которых в каталоге есть вещи (по погоде, если она дана). «Брать
    всегда» — первыми, в любом классе; «не брать» — ни в `in`, ни в `out`."""
    weights: dict[tuple[str, str], float] = {}
    forced: list[ValueTrend] = []
    rising: list[ValueTrend] = []
    falling: list[ValueTrend] = []
    for v in values:
        key = (v.axis, v.value)
        mode = overrides.get(key)
        if mode == MODE_OFF:
            continue
        if mode == MODE_ON:
            if v.catalog_count(season) > 0:
                forced.append(v)
                weights[key] = max(_clamp01(v.score or 0.0), FORCED_MIN_WEIGHT)
            continue
        if v.score is None:
            continue
        if v.cls == CLS_UP and v.catalog_count(season) > 0:
            rising.append(v)
            weights[key] = _clamp01(v.score)
        elif v.cls == CLS_DOWN:
            falling.append(v)
            weights[key] = _clamp01(-v.score)
    rising.sort(key=lambda v: (-(v.score or 0.0), v.axis, v.value))
    falling.sort(key=lambda v: (v.score or 0.0, v.axis, v.value))
    return Selection(in_=(forced + rising)[:MAX_IN], out=falling[:MAX_OUT], weights=weights)


def block(week_label: str, sel: Selection) -> dict[str, Any] | None:
    """Блок `trends` для стилиста. Значения строчными, как признаки вещей в его payload;
    категории словами. Пустой выбор — блока нет (образ собирается как раньше)."""
    if not sel.in_ and not sel.out:
        return None
    in_: list[dict[str, Any]] = []
    for v in sel.in_:
        entry: dict[str, Any] = {
            "axis": v.axis,
            "value": v.value.lower(),
            "weight": sel.weights[(v.axis, v.value)],
        }
        if v.categories:
            entry["categories"] = vocab.category_words(v.categories)
        in_.append(entry)
    return {
        "version": week_label,
        "apply": "soft",
        "max_accents_per_look": MAX_ACCENTS_PER_LOOK,
        "in": in_,
        "out": [
            {"axis": v.axis, "value": v.value.lower(), "weight": sel.weights[(v.axis, v.value)]}
            for v in sel.out
        ],
    }


def in_pairs(trends_block: Mapping[str, Any] | None) -> frozenset[tuple[str, str]]:
    """Пары (ось, КОД) из `trends.in` блока — для проверки акцентов и добора."""
    if not trends_block:
        return frozenset()
    out: set[tuple[str, str]] = set()
    for e in trends_block.get("in") or []:
        axis, value = e.get("axis"), e.get("value")
        if isinstance(axis, str) and isinstance(value, str) and vocab.valid(axis, value.upper()):
            out.add((axis, value.upper()))
    return frozenset(out)
