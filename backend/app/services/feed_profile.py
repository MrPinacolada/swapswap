"""feed_profile — живой профиль ленты: учёба на каждом курсоре (план ленты 25.09, Ф2; волна C).

Главное требование владельца: страница N+1 учитывает то, что человек сделал на странице N, а не
ночью. Ночь — только подложка (`user_feature_taste`,
`workers/feed_signals.recompute_feature_taste`).

Модель двухшкальная, «наблюдалось / ожидалось».

Решение. Каждая пара (человек, вещь/товар) даёт ОДНО решение — максимальную стадию (лесенка
`workers/feed_signals`): лайк Даром 1, заявка 3, передача 6, шкаф Даром 8 (только поверх передачи),
отказ получательницы после AGREED — исход 0 с весом 2 (отзыв заявки на REQUESTED — не метка);
сердце Shop 1, шкаф Shop 2; скип — показ с исходом 0. Снятое сердце / лайк снимает решение пары
целиком. Уход в магазин (вес 4) — только эфемерный счётчик Valkey без product_id (M-1/D-60).
Действия Shop во взрослой линии ×0,5 (`shop_action_scale`), скип под фильтром ×0,5 (M14).

Внимание (владелец 25.09, флаги FEED_ATTENTION / SHOP_ATTENTION): a ∈ [0, 1] =
0,4·перцентиль dwell (по её собственному распределению в линии, клип 20 с) + 0,25·[фото ≥ 2] +
0,2·[зум] + 0,15·[второй экран]. Зум и второй экран при dwell ниже порога не засчитываются
(тап-бот). Быстрый скип — КОНЪЮНКЦИЯ a < 0,2 И dwell < 1,2 с: вес ×1,5; остальной скип —
y = 0,25·a («интересно, но не взяла» — слабый плюс признакам вещи); позитив — вес ×(1 + 0,3·a).
Усталость по глубине сессии учитывает ожидание: ê домножается на COEC-кривую (`feed:coec:baseline`,
та же, что считает `recompute_coec_baseline`, — второй кривой нет).

Долгая шкала: подложка × 2^(−(now − as_of)/30 дн) + дельта решений пар, тронутых после `as_of`
(новое решение минус то, что подложка по этой паре уже учла, с тем же распределением
dwell; база r_u считается при чтении из живых сумм) — поэтому ночной пересчёт посреди сессии
профиль не меняет. Лифт log2((p + m)/(ê + m)), иерархически: группа относительно базы r_u,
атомик относительно группы, цвет/принт/стиль/силуэт (Ф4) относительно атомика; магазин и
ценовая полоса — относительно r_u.

Сессионная шкала: решения без разрыва ≥ 30 мин (по created_at, клиент не нужен): доля сессии
(p_s + k·rate_long)/(x_s + k) против долгой, клип ±1, вес λ = 0,75.

Итог: x = T(n)·Σ w_f·(1,5·tanh(lift_long/1,5) + λ·lift_sess) + Thompson(атомик),
персональная часть 40·tanh(x/40). Thompson — один сэмпл на атомик из Beta, потолок 0,25·w_атомика;
по сиду (`score_many(seed=…)`) пропенсити восстанавливается офлайн.

Линии ADULT / KIDS_DAROM / KIDS_SHOP — по вещи (`TasteLane`), раздельные в обе стороны.
Мастер-флаг `feed_signals_enabled` выключен или флаг ленты `off` → пустой профиль (D-127).
Скор наружу не отдаётся (ux hard-rule), ничего не скрывается (§12.6): профиль только
переставляет.

Публичный API (для пересортировки колоды Даром и SQL-страницы Shop):
- `live_profile(session, redis, s, user_id=, lane=, surface=)` → `LiveProfile`;
- `darom_features(session, ids)` / `shop_features(session, ids)` → признаки кандидатов (кэш
  процесса);
- `score_many(profile, candidates, seed=)` → `ScoreResult` (персональная часть по id);
- `cold_start_label(profile)` — метка для лога выдачи.
"""

from __future__ import annotations

import logging
import math
import random
import time
from collections import OrderedDict
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from typing import Any, Final

from redis.asyncio import Redis
from sqlalchemy import (
    BigInteger,
    Boolean,
    DateTime,
    Integer,
    Select,
    SmallInteger,
    String,
    bindparam,
    cast,
    func,
    literal,
    null,
    or_,
    select,
    union_all,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.core.config import Settings
from app.models.category import Category
from app.models.deal import Deal
from app.models.enums import (
    DealStatus,
    InteractionOutcome,
    ItemSize,
    TasteLane,
    TasteSeason,
    WardrobeSourceType,
)
from app.models.item import Item
from app.models.item_features import ItemFeatures
from app.models.item_interaction import ItemInteraction
from app.models.shop import ShopProduct
from app.models.shop_interaction import ShopInteraction
from app.models.shop_product_features import SOURCE_SONNET, ShopProductFeatures
from app.models.user_feature_taste import UserFeatureTaste
from app.models.wardrobe_item import WardrobeItem
from app.services import shop_color_map
from app.services import shop_features as shop_features_mod
from app.services.shop_signal_service import out_counter_key, price_band

_log = logging.getLogger(__name__)

SRC_DAROM: Final = "darom"
SRC_SHOP: Final = "shop"

POP_KEY: Final = "feed:profile:pop"
COEC_BASELINE_KEY: Final = "feed:coec:baseline"

# Признаки. Атрибуты вещи (Ф4) хранятся в паре с атомиком: `value = "RED|DRESSES_DRESSES"`.
F_GROUP: Final = "group"
F_ATOM: Final = "atom"
F_STORE: Final = "store"
F_PRICE: Final = "price_band"
ATTR_FEATURES: Final = ("color1", "color2", "print", "style", "silhouette")
# Ф6: признаки детских линий — пол ребёнка и размер (рост / обувь). Не остатки к атомику: лифт
# на каждое значение относительно базы линии.
F_KID_GENDER: Final = "kid_gender"
F_KID_SIZE: Final = "kid_size"
KID_GENDERS: Final = frozenset({"GIRL", "BOY", "UNISEX"})


def _size_ladder() -> dict[str, str]:
    """Размер → следующий вверх в своей шкале (`KIDS_H_*` рост, `KIDS_S_*` обувь), по порядку
    enum `ItemSize`."""
    out: dict[str, str] = {}
    for prefix in ("KIDS_H_", "KIDS_S_"):
        codes = [z.value for z in ItemSize if z.value.startswith(prefix)]
        out.update(zip(codes, codes[1:], strict=False))
    return out


_SIZE_UP: Final = _size_ladder()
# Служебные строки подложки.
F_BASE: Final = "_base"
F_LANE: Final = "_lane"
F_DWELL: Final = "_dwell"

# Лесенка (вес w, исход y). Те же числа, что у ночной лесенки `workers/feed_signals`.
W_FAVORITE: Final = 1.0
W_REQUESTED: Final = 3.0
W_COMPLETED: Final = 6.0
W_WARDROBE_DAROM: Final = 8.0
W_CANCEL_RCV: Final = 2.0
W_HEART: Final = 1.0
#: Запрос поиска как решение (02.10): вес сердца, исход 1, показа нет (`p = e = w`).
W_SEARCH: Final = 1.0
W_WARDROBE_SHOP: Final = 2.0

_HALFLIFE_DAYS: Final = 30.0
_Z75: Final = 0.6744897501960817  # Φ⁻¹(0,75): p75 логнормали = медиана·e^{σ·z75}

# ── Кэши процесса ────────────────────────────────────────────────────────────────────────────

_POP_TTL_SEC: Final = 300.0
_CAT_TTL_SEC: Final = 600.0
_FEAT_TTL_SEC: Final = 600.0
_BASELINE_TTL_SEC: Final = 86_400.0
# Подложка активной юзерки — до сотен строк (атомики × сезоны × Даром/Shop), ~50 КБ в процессе;
# потолок по числу людей держит кэш в десятках МБ на воркер uvicorn. Промах стоит одного чтения
# по префиксу PK (~1 мс), так что сессия важнее охвата.
_BASELINE_MAX: Final = 2_000
_FEAT_MAX: Final = 200_000


class _Lru:
    """Маленький LRU с TTL: признаки вещей, подложка по id прогона. Процессный, без Valkey:
    признаки и скоры на юзера в Valkey хранить запрещено (риск-таблица плана: общий с ARQ брокер
    в noeviction)."""

    def __init__(self, maxsize: int, ttl: float) -> None:
        self._d: OrderedDict[Any, tuple[float, Any]] = OrderedDict()
        self._max = maxsize
        self._ttl = ttl

    def get(self, key: Any) -> Any:
        hit = self._d.get(key)
        if hit is None:
            return None
        if time.monotonic() - hit[0] > self._ttl:
            del self._d[key]
            return None
        self._d.move_to_end(key)
        return hit[1]

    def put(self, key: Any, value: Any) -> None:
        self._d[key] = (time.monotonic(), value)
        self._d.move_to_end(key)
        while len(self._d) > self._max:
            self._d.popitem(last=False)

    def clear(self) -> None:
        self._d.clear()


_feat_cache = _Lru(_FEAT_MAX, _FEAT_TTL_SEC)
# Подложка без id прогона (ночь ещё не шла после деплоя, норм в Valkey нет): таблица меняется
# только ночью, так что минута кэша ничего не теряет, а на каждой странице снимает один запрос
# (волна D, задержка). С id прогона — обычный кэш на сутки: новая ночь = новый ключ.
_BASELINE_NORUN_TTL_SEC: Final = 60.0
_baseline_norun_cache = _Lru(_BASELINE_MAX, _BASELINE_NORUN_TTL_SEC)
_baseline_cache = _Lru(_BASELINE_MAX, _BASELINE_TTL_SEC)
_pop_cache: dict[str, tuple[float, PopStats]] = {}
_cat_cache: dict[str, tuple[float, dict[str, str]]] = {}


def reset_caches() -> None:
    """Сброс кэшей процесса (тесты: id пользователей и вещей повторяются между тестами)."""
    _feat_cache.clear()
    _baseline_cache.clear()
    _baseline_norun_cache.clear()
    _pop_cache.clear()
    _cat_cache.clear()


# ── Популяционные нормы и COEC ───────────────────────────────────────────────────────────────


@dataclass(frozen=True, slots=True)
class PopStats:
    """Нормы ночного прогона: r_pop по (источник, линия), лог-медиана и лог-p75 dwell по линии,
    COEC-кривая и id прогона (ключ кэша подложки)."""

    rates: Mapping[str, float] = field(default_factory=dict)
    dwell: Mapping[str, tuple[float, float]] = field(default_factory=dict)
    coec: Mapping[str, tuple[float, float]] = field(default_factory=dict)  # бакет → (rate, n)
    run: str | None = None

    def r_pop(self, src: str, lane: TasteLane, s: Settings) -> float:
        return self.rates.get(f"{src}:{lane.value}", s.taste_base_rate_default)

    def dwell_pop(self, lane: TasteLane, s: Settings) -> tuple[float, float]:
        return self.dwell.get(
            lane.value,
            (math.log(s.attention_pop_median_ms), math.log(s.attention_pop_p75_ms)),
        )

    def coec_factor(self, seq: int | None) -> float:
        """Поправка ожидания на глубину сессии: доля лайков бакета / средняя (COEC, §12.1)."""
        if seq is None or not self.coec:
            return 1.0
        total_n = sum(n for _r, n in self.coec.values())
        if total_n <= 0:
            return 1.0
        mean = sum(r * n for r, n in self.coec.values()) / total_n
        hit = self.coec.get(coec_bucket(seq))
        if hit is None and seq > 30:
            hit = self.coec.get("31_plus")  # кривая до волны 2: один хвостовой бакет
        if hit is None or mean <= 0:
            return 1.0
        return min(max(hit[0] / mean, 0.5), 2.0)


#: Бакеты глубины сессии кривой усталости (`04-feed-vertical-signals.md` §3 п. 12): номер показа
#: в вертикальной ленте растёт быстрее, чем в колоде, поэтому хвост разбит на два.
COEC_BUCKETS: Final = ("1_10", "11_30", "31_60", "61_plus")


def coec_bucket(seq: int) -> str:
    if seq <= 10:
        return "1_10"
    if seq <= 30:
        return "11_30"
    return "31_60" if seq <= 60 else "61_plus"


def pop_to_mapping(pop: PopStats) -> dict[str, str]:
    """Сериализация норм для Valkey (пишет ночь)."""
    out: dict[str, str] = {f"r:{k}": f"{v:.6f}" for k, v in pop.rates.items()}
    for lane, (med, p75) in pop.dwell.items():
        out[f"dm:{lane}"] = f"{med:.6f}"
        out[f"dp:{lane}"] = f"{p75:.6f}"
    if pop.run:
        out["run"] = pop.run
    return out


def parse_pop(raw: Mapping[str, str], coec_raw: Mapping[str, str]) -> PopStats:
    rates: dict[str, float] = {}
    dwell_m: dict[str, float] = {}
    dwell_p: dict[str, float] = {}
    for k, v in raw.items():
        try:
            if k.startswith("r:"):
                rates[k[2:]] = float(v)
            elif k.startswith("dm:"):
                dwell_m[k[3:]] = float(v)
            elif k.startswith("dp:"):
                dwell_p[k[3:]] = float(v)
        except ValueError:
            continue
    coec: dict[str, tuple[float, float]] = {}
    for name in (*COEC_BUCKETS, "31_plus"):
        rate, n = coec_raw.get(f"rate:{name}"), coec_raw.get(f"n:{name}")
        if rate and n:
            try:
                coec[name] = (float(rate), float(n))
            except ValueError:
                continue
    if "31_60" in coec or "61_plus" in coec:
        # Хвост до волны 2 (`31_plus`) не считаем вместе с новыми бакетами — двойной счёт в среднем.
        coec.pop("31_plus", None)
    return PopStats(
        rates=rates,
        dwell={k: (dwell_m[k], dwell_p[k]) for k in dwell_m if k in dwell_p},
        coec=coec,
        run=raw.get("run"),
    )


async def load_pop(redis: Redis | None) -> PopStats:
    """Нормы из Valkey с кэшем процесса на 5 минут. Valkey нет — дефолты из настроек."""
    hit = _pop_cache.get("pop")
    if hit is not None and time.monotonic() - hit[0] < _POP_TTL_SEC:
        return hit[1]
    pop = PopStats()
    if redis is not None:
        try:
            pipe = redis.pipeline(transaction=False)
            pipe.hgetall(POP_KEY)
            pipe.hgetall(COEC_BASELINE_KEY)
            raw, coec_raw = await pipe.execute()
            pop = parse_pop(raw or {}, coec_raw or {})
        except Exception:  # noqa: BLE001 — нормы не важнее ленты: дефолты
            _log.warning("feed-profile: pop read failed, defaults")
    _pop_cache["pop"] = (time.monotonic(), pop)
    return pop


async def category_groups(session: AsyncSession) -> dict[str, str]:
    """Атомик → группа (кэш процесса 10 мин): иерархия «атомик относительно группы»."""
    hit = _cat_cache.get("cats")
    if hit is not None and time.monotonic() - hit[0] < _CAT_TTL_SEC:
        return hit[1]
    rows = (await session.execute(select(Category.key, Category.group_key))).all()
    groups = {str(k): str(g) for k, g in rows if k and g}
    _cat_cache["cats"] = (time.monotonic(), groups)
    return groups


# ── События и решения пар ────────────────────────────────────────────────────────────────────


@dataclass(frozen=True, slots=True)
class Ev:
    """Одно событие журнала (строка `item_interactions` / `shop_interactions`, шаг сделки,
    вещь Даром в шкафу)."""

    uid: int
    src: str
    kind: str
    pair: int
    ts: datetime
    cat: str | None = None
    grp: str | None = None
    store: int | None = None
    band: int | None = None
    color: str | None = None
    lane: str | None = None
    dwell: int | None = None
    photos: int | None = None
    zoomed: bool | None = None
    info: bool | None = None
    seq: int | None = None
    filtered: bool | None = None
    # Атрибуты вещи/товара пары (Ф4): ("color1", "RED"), ("print", "FLORAL")… — сырьё значений,
    # без атомика; прикрепляет `attach_attrs` после загрузки событий.
    attrs: tuple[tuple[str, str], ...] = ()
    # Поиск (02.10): у строки SEARCH — оси запроса из `shop_interactions.search_axes` (первое
    # значение каждой оси); у решения под запросом — признаки, которые запрос зафиксировал
    # (`scope_fixed`): они такому решению не кредитуются (правило против петли).
    sattrs: tuple[tuple[str, str], ...] = ()
    fixed: tuple[str, ...] = ()
    # Вертикальная лента 2.0 (волна 2, 5.1 п. 3): жест скипа (`scroll` / `dismiss`) и скорость
    # жеста, унёсшего вещь (pt/с). У Даром и старых клиентов — None.
    gesture: str | None = None
    exit_v: int | None = None
    # Эпоха интерфейса строки Shop (`deck` / `vertical`, NULL — колода старого клиента): нормы
    # внимания считаются только по текущей эпохе (5.1 п. 10, `in_epoch`).
    ui: str | None = None


@dataclass(frozen=True, slots=True)
class Decision:
    src: str
    lane: TasteLane
    ts: datetime
    w: float
    y: float
    seq: int | None
    feats: tuple[tuple[str, str], ...]


@dataclass(frozen=True, slots=True)
class DwellRef:
    """Распределение dwell человека в линии: логнормаль по медиане и p75."""

    ln_med: float
    sigma: float

    def percentile(self, dwell_ms: float) -> float:
        z = (math.log(max(dwell_ms, 1.0)) - self.ln_med) / self.sigma
        return 0.5 * (1.0 + math.erf(z / math.sqrt(2.0)))


def dwell_ref(
    own: tuple[float, float, float] | None, pop: tuple[float, float], s: Settings
) -> DwellRef:
    """Личная норма dwell (BA: переход 30…200 решений задан явно). Меньше `attention_min_own`
    своих замеров — линейное смешивание с популяцией в лог-шкале (0 — чистая популяция, 15 —
    пополам); от `attention_min_own` — только своё (последние `attention_window`)."""
    ln_med, ln_p75 = pop
    if own is not None and own[2] > 0:
        w = min(own[2] / s.attention_min_own, 1.0)
        ln_med = w * own[0] + (1.0 - w) * pop[0]
        ln_p75 = w * own[1] + (1.0 - w) * pop[1]
    sigma = max((ln_p75 - ln_med) / _Z75, 0.05)
    return DwellRef(ln_med=ln_med, sigma=sigma)


def shop_vertical_epoch(s: Settings) -> bool:
    """Эпоха вертикальной ленты: с релизом 2.0 (флаг `new_accent_enabled`) лента магазинов —
    вертикальная, колода остаётся только во входе. До релиза — колода."""
    return s.new_accent_enabled


def in_epoch(ev: Ev, s: Settings) -> bool:
    """Строка из текущей эпохи интерфейса (5.1 п. 10, гейт data-scientist 20.10). Колода и
    вертикальная лента живут с разной длиной взгляда: смесь в норме dwell сдвинула бы внимание
    всех. Даром эпох не знает."""
    if ev.src != SRC_SHOP:
        return True
    return (ev.ui == "vertical") == shop_vertical_epoch(s)


def own_dwell(events: Iterable[Ev], s: Settings) -> tuple[float, float, float] | None:
    """(ln медианы, ln p75, n) по последним `attention_window` замерам решений (клип сверху),
    только текущей эпохи интерфейса (`in_epoch`)."""
    vals = sorted(
        (e for e in events if e.dwell is not None and e.kind in _DECISION_KINDS and in_epoch(e, s)),
        key=lambda e: e.ts,
    )[-s.attention_window :]
    if not vals:
        return None
    clip = s.attention_dwell_clip_ms
    xs = sorted(math.log(max(min(float(e.dwell or 0), clip), 1.0)) for e in vals)
    return _quantile(xs, 0.5), _quantile(xs, 0.75), float(len(xs))


def _quantile(xs: Sequence[float], q: float) -> float:
    pos = (len(xs) - 1) * q
    lo = int(math.floor(pos))
    hi = min(lo + 1, len(xs) - 1)
    return xs[lo] + (xs[hi] - xs[lo]) * (pos - lo)


_DECISION_KINDS: Final = frozenset({"FAVORITE", "SKIP", "HEART", "WARDROBE"})
_JOURNAL_KINDS: Final = frozenset(o.value for o in InteractionOutcome)


def _zoom_counts(ev: Ev, s: Settings) -> bool:
    # Тап-бот (BA): зум при мгновенном dwell не засчитывается.
    return bool(ev.zoomed) and (ev.dwell is None or ev.dwell >= s.attention_zoom_min_dwell_ms)


def _info_counts(ev: Ev, s: Settings) -> bool:
    """Второй экран засчитан. В Даром он внутри карточки и его время входит в dwell, так что
    порог по dwell отсекает тап-бота. В Shop описание — отдельный экран, дека на это время на
    паузе, и dwell его не видит; клиент сам ставит `info_opened` только после 1 с на экране
    товара (`SHOP_INFO_OPENED_MIN_MS`), поэтому порог по dwell там не применяется (гейт 25.09)."""
    if not ev.info:
        return False
    if ev.src == SRC_SHOP:
        return True
    return ev.dwell is None or ev.dwell >= s.attention_info_min_dwell_ms


def attention(ev: Ev, ref: DwellRef, s: Settings) -> float | None:
    """a ∈ [0, 1]. Нет ни одного поля телеметрии (старый клиент) → None: внимание неизвестно,
    награда как без внимания."""
    if ev.dwell is None and ev.photos is None and ev.zoomed is None and ev.info is None:
        return None
    a = 0.0
    if ev.dwell is not None:
        clipped = min(max(float(ev.dwell), 1.0), float(s.attention_dwell_clip_ms))
        a += s.attention_w_dwell * ref.percentile(clipped)
    if ev.photos is not None and ev.photos >= 2:
        a += s.attention_w_photos
    if _zoom_counts(ev, s):
        a += s.attention_w_zoom
    if _info_counts(ev, s):
        a += s.attention_w_info
    return min(a, 1.0)


@dataclass(frozen=True, slots=True)
class RewardCtx:
    """Всё, от чего зависит решение пары, кроме её событий: норма dwell по линии и флаги
    внимания по источнику. Для живой дельты — ТЕ ЖЕ, что у подложки."""

    s: Settings
    refs: Mapping[TasteLane, DwellRef]
    attention_on: Mapping[str, bool]


def scroll_weight(exit_v: int | None, s: Settings) -> float:
    """Вес пролистывания по скорости жеста (5.1 п. 3, владелец 20.10): медленный протяг — 1,0,
    флик быстрее `shop_scroll_v_fast` — `shop_scroll_w_max`, между ними линейно. Скорость не
    прислали — медленное. Потолок ниже веса крестика держит проверка в настройках."""
    if exit_v is None:
        return 1.0
    span = s.shop_scroll_v_fast - s.shop_scroll_v_slow
    frac = min(max((exit_v - s.shop_scroll_v_slow) / span, 0.0), 1.0)
    return 1.0 + (s.shop_scroll_w_max - 1.0) * frac


def _skip_reward(ev: Ev, lane: TasteLane, ctx: RewardCtx) -> tuple[float, float]:
    """(w, y) скипа. Быстрый скип — только конъюнкция a < fast_a И dwell < fast_ms (BA), и
    никогда при засчитанном зуме или втором экране: открыть описание и прочитать его — самый
    внимательный скип, а не самый резкий (гейт 25.09, Shop).

    Вертикальная лента 2.0 (волна 2):
    - крестик (`dismiss`) — R1, всегда твёрдый минус `shop_dismiss_w`, `y = 0`; проверка ДО
      флага внимания, иначе при выключенном внимании крестик весил бы как пролистывание;
    - пролистывание (`scroll`) — вес по скорости жеста (`scroll_weight`), быстрый вес по времени
      к нему не применяется; внимание смягчает как у обычного скипа (`y = skip_y·a`)."""
    s = ctx.s
    if ev.gesture == "dismiss":
        return s.shop_dismiss_w, 0.0
    scroll = ev.gesture == "scroll"
    w0 = scroll_weight(ev.exit_v, s) if scroll else 1.0
    if not ctx.attention_on.get(ev.src, False):
        return w0, 0.0
    ref = ctx.refs.get(lane)
    a = attention(ev, ref, s) if ref is not None else None
    if a is None:
        return w0, 0.0
    if scroll:
        return w0, s.attention_skip_y * a
    if (
        a < s.attention_fast_a
        and ev.dwell is not None
        and ev.dwell < s.attention_fast_ms
        and not _zoom_counts(ev, s)
        and not _info_counts(ev, s)
    ):
        return s.attention_fast_mult, 0.0
    return 1.0, s.attention_skip_y * a


def _like_mult(ev: Ev | None, lane: TasteLane, ctx: RewardCtx) -> float:
    if ev is None or not ctx.attention_on.get(ev.src, False):
        return 1.0
    ref = ctx.refs.get(lane)
    a = attention(ev, ref, ctx.s) if ref is not None else None
    return 1.0 + ctx.s.attention_like_boost * a if a is not None else 1.0


def pair_features(
    evs: Sequence[Ev], s: Settings
) -> tuple[TasteLane, tuple[tuple[str, str], ...]] | None:
    """Линия и признаки пары — по последнему событию, где есть снимок категории."""
    snap = next((e for e in reversed(evs) if e.cat is not None or e.store is not None), None)
    if snap is None:
        return None
    if snap.src == SRC_SHOP:
        lane = TasteLane.KIDS_SHOP if snap.lane == TasteLane.KIDS_SHOP.value else TasteLane.ADULT
    else:
        lane = TasteLane.for_darom(snap.grp)
    feats: list[tuple[str, str]] = []
    if snap.grp:
        feats.append((F_GROUP, snap.grp))
    if snap.cat:
        feats.append((F_ATOM, snap.cat))
    if snap.src == SRC_SHOP:
        if snap.store is not None:
            feats.append((F_STORE, str(snap.store)))
        if snap.band is not None:
            feats.append((F_PRICE, str(snap.band)))
    if attrs_learning(s) and snap.cat:
        # Ф4: атрибуты — остатком к атомику («красное среди платьев»), значение хранится в паре
        # с атомиком. Цвет — снимок строки журнала (семья на момент решения), иначе атрибуты вещи.
        extra = dict(snap.attrs)
        color = snap.color or extra.get("color1")
        if color:
            feats.append(("color1", f"{color}|{snap.cat}"))
        for f in ATTR_FEATURES[1:]:
            v = extra.get(f)
            if v:
                feats.append((f, f"{v}|{snap.cat}"))
    if s.feed_kids_profile and lane is not TasteLane.ADULT and snap.attrs:
        # Ф6: пол ребёнка и размер — в детских линиях, у вещи (у товара Shop размер сердца
        # неизвестен: их в наличии много, какой взяли — не сказано).
        for f, v in snap.attrs:
            if f in (F_KID_GENDER, F_KID_SIZE):
                feats.append((f, v))
    if snap.src == SRC_SHOP:
        if snap.kind == "SEARCH" and attrs_learning(s) and snap.cat:
            # Поиск (02.10): оси запроса — те же атрибуты остатком к атомику, что у товара.
            for f, v in snap.sattrs:
                if f in ATTR_FEATURES:
                    feats.append((f, f"{v}|{snap.cat}"))
        elif snap.fixed:
            # Правило против петли: под запросом «джинсы» сердце на джинсах про джинсы не
            # говорит — эти признаки несёт сама строка SEARCH, один раз.
            feats = _without_fixed(feats, snap.fixed)
    return lane, tuple(feats)


def attrs_learning(s: Settings) -> bool:
    """Профиль учит атрибуты, когда они в скоре хоть одной ленты (взрослая линия общая), и детские
    признаки — при FEED_KIDS_PROFILE."""
    return s.feed_attr_features or s.shop_attr_features or s.feed_kids_profile


def _expand(
    feats: Iterable[tuple[str, str]], credit: float, up_credit: float = 0.0
) -> list[tuple[str, str, float]]:
    """Признаки решения с долями: соседние семьи основного цвета получают `credit` (Ф4), размер
    ребёнка на ступень вверх — `up_credit` (Ф6, дрейф вверх)."""
    out: list[tuple[str, str, float]] = []
    for f, v in feats:
        out.append((f, v, 1.0))
        if f == "color1" and credit > 0:
            fam, sep, atom = v.partition("|")
            for nb in shop_color_map.NEIGHBORS.get(fam, ()):
                out.append((f, f"{nb}{sep}{atom}", credit))
        elif f == F_KID_SIZE and up_credit > 0 and v in _SIZE_UP:
            out.append((f, _SIZE_UP[v], up_credit))
    return out


def pair_decision(evs: Sequence[Ev], ctx: RewardCtx) -> Decision | None:
    """Решение пары по её событиям (все уже ≤ момента оценки, по возрастанию времени)."""
    if not evs:
        return None
    pf = pair_features(evs, ctx.s)
    if pf is None:
        return None
    lane, feats = pf
    src = evs[0].src
    s = ctx.s
    scale = s.shop_action_scale if src == SRC_SHOP and lane is TasteLane.ADULT else 1.0

    def dec(ts: datetime, w: float, y: float, seq: int | None) -> Decision:
        return Decision(src=src, lane=lane, ts=ts, w=w * scale, y=y, seq=seq, feats=feats)

    if src == SRC_DAROM:
        stage: str | None = None
        stage_ts: datetime | None = None
        last_journal: Ev | None = None
        last_fav: Ev | None = None
        for e in evs:
            if e.kind == "REQ":
                stage, stage_ts = "requested", e.ts
            elif e.kind == "DONE":
                stage, stage_ts = "completed", e.ts
            elif e.kind == "CANCEL_RCV":
                stage, stage_ts = "cancelled", e.ts
            elif e.kind == "DISPUTE":
                stage, stage_ts = None, None  # спор — про экземпляр, не про вкус
            elif e.kind == "WARDROBE_D":
                if stage == "completed":
                    stage, stage_ts = "wardrobe", e.ts
            elif e.kind in ("FAVORITE", "SKIP", "UNFAVORITE"):
                last_journal = e
                if e.kind == "FAVORITE":
                    last_fav = e
        if stage is not None and stage_ts is not None:
            w, y = {
                "requested": (W_REQUESTED, 1.0),
                "completed": (W_COMPLETED, 1.0),
                "wardrobe": (W_WARDROBE_DAROM, 1.0),
                "cancelled": (W_CANCEL_RCV, 0.0),
            }[stage]
            return dec(stage_ts, w, y, None)
        if last_journal is None or last_journal.kind == "UNFAVORITE":
            return None
        if last_journal.kind == "FAVORITE":
            return dec(
                last_journal.ts,
                W_FAVORITE * _like_mult(last_fav, lane, ctx),
                1.0,
                last_journal.seq,
            )
        w, y = _skip_reward(last_journal, lane, ctx)
        return dec(last_journal.ts, w, y, last_journal.seq)

    if evs[-1].kind == "SEARCH":
        # Запрос — пара сам по себе (`pair = -id`): одно событие, положительное, без показа.
        return dec(evs[-1].ts, W_SEARCH, 1.0, None)
    heart: Ev | None = None
    wardrobe: Ev | None = None
    skip: Ev | None = None
    for e in evs:
        if e.kind == "HEART":
            heart = e
        elif e.kind == "UNHEART":
            heart = None
        elif e.kind == "WARDROBE":
            wardrobe = e
        elif e.kind == "SKIP":
            skip = e
        elif e.kind == "UNSKIP":
            skip = None  # крестик сняли (волна 2) — как UNHEART для сердца
    if wardrobe is not None:
        return dec(wardrobe.ts, W_WARDROBE_SHOP, 1.0, wardrobe.seq)
    if heart is not None:
        return dec(heart.ts, W_HEART * _like_mult(heart, lane, ctx), 1.0, heart.seq)
    if skip is not None:
        w, y = _skip_reward(skip, lane, ctx)
        if skip.filtered:
            w *= s.taste_filtered_skip_w  # M14
        return dec(skip.ts, w, y, skip.seq)
    return None


def _pair_lane(evs: Sequence[Ev], s: Settings) -> TasteLane | None:
    pf = pair_features(evs, s)
    return pf[0] if pf is not None else None


def group_pairs(events: Iterable[Ev]) -> dict[tuple[str, int], list[Ev]]:
    out: dict[tuple[str, int], list[Ev]] = {}
    for e in sorted(events, key=lambda e: (e.ts, e.kind)):
        out.setdefault((e.src, e.pair), []).append(e)
    return out


def decay(at: datetime, ts: datetime) -> float:
    age = max((at - ts).total_seconds() / 86_400.0, 0.0)
    return float(2.0 ** (-age / _HALFLIFE_DAYS))


# ── Загрузка событий ─────────────────────────────────────────────────────────────────────────


def _nul(t: Any) -> Any:
    return cast(null(), t)


def events_stmt(
    *,
    uids: Sequence[int] | None,
    lanes: Iterable[TasteLane],
    lo: datetime,
    hi: datetime | None = None,
    touched_since: datetime | None = None,
) -> Select[Any]:
    """Один UNION ALL по всем источникам решений человека: журнал Даром, вещи Даром в шкафу,
    шаги сделок (получательница), журнал Shop. `touched_since` (живая свёртка): события после
    отметки ПЛЮС вся история окна по тем же парам — чтобы решение пары до и после водяного знака
    считалось одинаково с ночью. Шаги сделок и шкаф берутся целиком за окно (их единицы на
    человека). Пара без событий после отметки может прийти неполной — её решения «до» и «после»
    совпадают, и дельта по ней нулевая."""

    def uid_where(col: Any) -> list[Any]:
        return [col.in_(list(uids))] if uids is not None else []

    return _build_events(
        uid_where=uid_where, lanes=set(lanes), lo=lo, hi=hi, touched_since=touched_since
    )


# Живая свёртка на каждой странице: запрос один на форму (линия, есть ли верхняя граница и
# водяной знак), значения — параметрами. Сборка UNION ALL из девяти SELECT стоила ~4 мс CPU на
# каждую страницу (замер волны D, 25.09) — столько же, сколько сам запрос в базе.
_TS = DateTime(timezone=True)
_live_templates: dict[tuple[str, bool, bool], Select[Any]] = {}


def live_events_query(
    *,
    user_id: int,
    lane: TasteLane,
    lo: datetime,
    hi: datetime | None,
    touched_since: datetime | None,
) -> tuple[Select[Any], dict[str, Any]]:
    """То же, что `events_stmt(uids=[user_id], lanes=[lane], ...)`, но собранное один раз."""
    key = (lane.value, hi is not None, touched_since is not None)
    stmt = _live_templates.get(key)
    if stmt is None:
        stmt = _build_events(
            uid_where=lambda col: [col == bindparam("ev_uid")],
            lanes={lane},
            lo=bindparam("ev_lo", type_=_TS),
            hi=bindparam("ev_hi", type_=_TS) if hi is not None else None,
            touched_since=bindparam("ev_since", type_=_TS) if touched_since is not None else None,
        )
        _live_templates[key] = stmt
    params: dict[str, Any] = {"ev_uid": user_id, "ev_lo": lo}
    if hi is not None:
        params["ev_hi"] = hi
    if touched_since is not None:
        params["ev_since"] = touched_since
    return stmt, params


def _build_events(
    *,
    uid_where: Callable[[Any], list[Any]],
    lanes: set[TasteLane],
    lo: Any,
    hi: Any,
    touched_since: Any,
) -> Select[Any]:
    parts: list[Select[Any]] = []
    darom_lanes = lanes & {TasteLane.ADULT, TasteLane.KIDS_DAROM}

    def _grp_where(grp: Any) -> list[Any]:
        if darom_lanes == {TasteLane.ADULT}:
            return [func.coalesce(grp, "") != "KIDS"]
        if darom_lanes == {TasteLane.KIDS_DAROM}:
            return [grp == "KIDS"]
        return []

    def _between(ts: Any) -> list[Any]:
        return [ts > lo, *([ts <= hi] if hi is not None else [])]

    ii = ItemInteraction
    if darom_lanes:
        parts.append(
            select(
                ii.user_id.label("uid"),
                literal(SRC_DAROM).label("src"),
                cast(ii.outcome, String).label("kind"),
                func.coalesce(ii.item_id, -ii.id).label("pair"),
                ii.created_at.label("ts"),
                ii.category_key.label("cat"),
                ii.group_key.label("grp"),
                _nul(BigInteger).label("store"),
                _nul(SmallInteger).label("band"),
                ii.color_family.label("color"),
                _nul(String).label("lane"),
                ii.dwell_ms.label("dwell"),
                ii.photo_views.label("photos"),
                ii.zoomed.label("zoomed"),
                ii.info_opened.label("info"),
                ii.session_seq.label("seq"),
                _nul(Boolean).label("filtered"),
                _nul(JSONB).label("sattrs"),
                _nul(ARRAY(String)).label("fixed"),
                _nul(String).label("gesture"),
                _nul(Integer).label("exit_v"),
                _nul(String).label("ui"),
            ).where(
                *uid_where(ii.user_id),
                *_between(ii.created_at),
                *_grp_where(ii.group_key),
                *_darom_touched(ii, touched_since, uid_where),
            )
        )
        wi = WardrobeItem
        parts.append(
            select(
                wi.user_id.label("uid"),
                literal(SRC_DAROM).label("src"),
                literal("WARDROBE_D").label("kind"),
                cast(wi.item_id, BigInteger).label("pair"),
                wi.created_at.label("ts"),
                _nul(String).label("cat"),
                _nul(String).label("grp"),
                _nul(BigInteger).label("store"),
                _nul(SmallInteger).label("band"),
                _nul(String).label("color"),
                _nul(String).label("lane"),
                _nul(Integer).label("dwell"),
                _nul(SmallInteger).label("photos"),
                _nul(Boolean).label("zoomed"),
                _nul(Boolean).label("info"),
                _nul(SmallInteger).label("seq"),
                _nul(Boolean).label("filtered"),
                _nul(JSONB).label("sattrs"),
                _nul(ARRAY(String)).label("fixed"),
                _nul(String).label("gesture"),
                _nul(Integer).label("exit_v"),
                _nul(String).label("ui"),
            ).where(
                wi.source_type == WardrobeSourceType.FEED_ITEM,
                wi.item_id.is_not(None),
                *uid_where(wi.user_id),
                *_between(wi.created_at),
            )
        )
        deal_steps: list[tuple[str, Any, list[Any]]] = [
            ("REQ", Deal.created_at, []),
            (
                "DONE",
                func.coalesce(Deal.settled_at, Deal.created_at),
                [Deal.status == DealStatus.COMPLETED],
            ),
            (
                # Сторно — только отказ ПОСЛЕ AGREED руками получательницы (как ночная лесенка
                # H5, `_collect_decisions`). Отзыв заявки на REQUESTED — не метка: так же
                # устроена «Отменить» на корешке (withdraw + повторный favorite, D-133), и
                # отмена опечатки не должна становиться сильным минусом (вес 2, исход 0).
                "CANCEL_RCV",
                func.coalesce(Deal.cancelled_at, Deal.created_at),
                [
                    Deal.status == DealStatus.CANCELLED,
                    Deal.cancelled_by == Deal.receiver_id,
                    Deal.accepted_at.is_not(None),
                ],
            ),
            ("DISPUTE", Deal.disputed_at, [Deal.disputed_at.is_not(None)]),
        ]
        for kind, ts, extra in deal_steps:
            parts.append(
                select(
                    Deal.receiver_id.label("uid"),
                    literal(SRC_DAROM).label("src"),
                    literal(kind).label("kind"),
                    cast(Deal.item_id, BigInteger).label("pair"),
                    ts.label("ts"),
                    Category.key.label("cat"),
                    Category.group_key.label("grp"),
                    _nul(BigInteger).label("store"),
                    _nul(SmallInteger).label("band"),
                    _nul(String).label("color"),
                    _nul(String).label("lane"),
                    _nul(Integer).label("dwell"),
                    _nul(SmallInteger).label("photos"),
                    _nul(Boolean).label("zoomed"),
                    _nul(Boolean).label("info"),
                    _nul(SmallInteger).label("seq"),
                    _nul(Boolean).label("filtered"),
                    _nul(JSONB).label("sattrs"),
                    _nul(ARRAY(String)).label("fixed"),
                    _nul(String).label("gesture"),
                    _nul(Integer).label("exit_v"),
                    _nul(String).label("ui"),
                )
                .select_from(Deal)
                .join(Item, Item.id == Deal.item_id)
                .join(Category, Category.id == Item.category_id)
                .where(
                    *uid_where(Deal.receiver_id),
                    *extra,
                    *_between(ts),
                    *_grp_where(Category.group_key),
                )
            )
    shop_lanes = lanes & {TasteLane.ADULT, TasteLane.KIDS_SHOP}
    if shop_lanes:
        si = ShopInteraction
        si2 = aliased(ShopInteraction)
        parts.append(
            select(
                si.user_id.label("uid"),
                literal(SRC_SHOP).label("src"),
                cast(si.outcome, String).label("kind"),
                func.coalesce(si.product_id, -si.id).label("pair"),
                si.created_at.label("ts"),
                si.category_key.label("cat"),
                si.group_key.label("grp"),
                cast(si.store_id, BigInteger).label("store"),
                si.price_band.label("band"),
                si.color_family.label("color"),
                si.lane.label("lane"),
                si.dwell_ms.label("dwell"),
                si.photo_views.label("photos"),
                si.zoomed.label("zoomed"),
                si.info_opened.label("info"),
                si.session_seq.label("seq"),
                si.filtered.label("filtered"),
                si.search_axes.label("sattrs"),
                si.scope_fixed.label("fixed"),
                si.gesture.label("gesture"),
                si.exit_v.label("exit_v"),
                si.ui.label("ui"),
            ).where(
                *uid_where(si.user_id),
                *_between(si.created_at),
                si.lane.in_(sorted(ln.value for ln in shop_lanes)),
                *(
                    [
                        or_(
                            si.created_at > touched_since,
                            si.product_id.in_(
                                select(si2.product_id).where(
                                    *uid_where(si2.user_id),
                                    si2.created_at > touched_since,
                                    si2.product_id.is_not(None),
                                )
                            ),
                        )
                    ]
                    if touched_since is not None
                    else []
                ),
            )
        )
    return select(union_all(*parts).subquery("ev"))


def _darom_touched(
    ii: type[ItemInteraction], since: Any, uid_where: Callable[[Any], list[Any]]
) -> list[Any]:
    """Журнал Даром в живой свёртке: свежие строки + история тронутых вещей (свежий свайп,
    свежий шаг сделки, свежий шкаф)."""
    if since is None:
        return []
    ii2 = aliased(ItemInteraction)
    touched: Any = union_all(
        select(ii2.item_id.label("iid")).where(
            *uid_where(ii2.user_id), ii2.created_at > since, ii2.item_id.is_not(None)
        ),
        select(Deal.item_id.label("iid")).where(
            *uid_where(Deal.receiver_id),
            func.greatest(
                Deal.created_at,
                func.coalesce(Deal.settled_at, Deal.created_at),
                func.coalesce(Deal.cancelled_at, Deal.created_at),
                func.coalesce(Deal.disputed_at, Deal.created_at),
            )
            > since,
        ),
        select(WardrobeItem.item_id.label("iid")).where(
            *uid_where(WardrobeItem.user_id),
            WardrobeItem.source_type == WardrobeSourceType.FEED_ITEM,
            WardrobeItem.created_at > since,
            WardrobeItem.item_id.is_not(None),
        ),
    )
    return [or_(ii.created_at > since, ii.item_id.in_(touched))]


def _row_to_ev(r: Any) -> Ev:
    ts = r.ts if r.ts.tzinfo is not None else r.ts.replace(tzinfo=UTC)
    return Ev(
        uid=int(r.uid),
        src=str(r.src),
        kind=str(r.kind),
        pair=int(r.pair),
        ts=ts,
        cat=r.cat,
        grp=r.grp,
        store=int(r.store) if r.store is not None else None,
        band=int(r.band) if r.band is not None else None,
        color=r.color,
        lane=r.lane,
        dwell=r.dwell,
        photos=r.photos,
        zoomed=r.zoomed,
        info=r.info,
        seq=r.seq,
        filtered=r.filtered,
        sattrs=_search_attrs(r.sattrs),
        fixed=tuple(str(f) for f in (r.fixed or ())),
        gesture=r.gesture,
        exit_v=r.exit_v,
        ui=r.ui,
    )


#: Оси запроса, которые профиль учит как атрибуты (остатком к атомику). Посадка и длина в
#: `ATTR_FEATURES` не входят — их скор не читает, и признак был бы мёртвым.
_SEARCH_AXES: Final = ("print", "silhouette")


def _search_attrs(raw: Any) -> tuple[tuple[str, str], ...]:
    """`search_axes` строки SEARCH → первое значение каждой учимой оси. «Любой принт» (`PRINT`)
    значением не является: он говорит «с принтом», но не каким."""
    if not isinstance(raw, dict):
        return ()
    out: list[tuple[str, str]] = []
    for axis in _SEARCH_AXES:
        vals = raw.get(axis)
        if isinstance(vals, list) and vals and isinstance(vals[0], str) and vals[0] != "PRINT":
            out.append((axis, vals[0]))
    return tuple(out)


#: `ShopDecisionIn.fixed` → признаки профиля, которые решение под запросом не кредитует.
_FIXED_TO_FEATURES: Final[dict[str, tuple[str, ...]]] = {
    "atom": (F_ATOM, F_GROUP),
    "price_band": (F_PRICE,),
    "store": (F_STORE,),
    "color1": ("color1",),
    "print": ("print",),
    "silhouette": ("silhouette",),
    "fit": ("fit",),
    "length": ("length",),
}


def _without_fixed(feats: list[tuple[str, str]], fixed: tuple[str, ...]) -> list[tuple[str, str]]:
    drop = {f for name in fixed for f in _FIXED_TO_FEATURES.get(name, ())}
    return [(f, v) for f, v in feats if f not in drop] if drop else feats


async def load_events(
    session: AsyncSession, stmt: Select[Any], params: Mapping[str, Any] | None = None
) -> list[Ev]:
    return [_row_to_ev(r) for r in (await session.execute(stmt, dict(params or {}))).all()]


# ── Подложка (ночь) ──────────────────────────────────────────────────────────────────────────


def season_weight(feature: str, season: TasteSeason, now: datetime, s: Settings) -> float:
    """Сезон весит только у атомика (пальто зимой): свой сезон 1, только что закончившийся
    теряет вес линейно за `shop_taste_season_blend_days`, остальные — `shop_taste_offseason_w`
    (те же ручки, что у ленты Shop, SEAS)."""
    if feature != F_ATOM:
        return 1.0
    cur, year = TasteSeason.of(now), TasteSeason.year_of(now)
    if season is cur:
        return 1.0
    prev, _prev_year = cur.previous(year)
    off = s.shop_taste_offseason_w
    if season is prev:
        days = (now - cur.start(year)).total_seconds() / 86_400.0
        blend = s.shop_taste_season_blend_days
        fade = max(0.0, 1.0 - days / blend) if blend > 0 else 0.0
        return off + (1.0 - off) * fade
    return off


def _stored_feature(feature: str, src: str) -> str:
    """Имя признака в подложке: решения Shop хранятся отдельной строкой (`atom@shop`), потому что
    ожидание ê = Σ w·r_u·… зависит от базы ИСТОЧНИКА, а r_u считается при чтении."""
    return f"{feature}{SHOP_SUFFIX}" if src == SRC_SHOP else feature


SHOP_SUFFIX: Final = "@shop"


def _split_stored(feature: str) -> tuple[str, str]:
    if feature.endswith(SHOP_SUFFIX):
        return feature[: -len(SHOP_SUFFIX)], SRC_SHOP
    return feature, SRC_DAROM


@dataclass
class LaneBaseline:
    """Подложка одной линии: строки (признак[@shop], значение, сезон) → [p, e, n] + служебные.
    `e` — сырое ожидание Σ w·coec·затухание БЕЗ базы r_u: база умножается при чтении, поэтому
    живой профиль не зависит от того, когда прошла ночь."""

    rows: dict[tuple[str, str, TasteSeason], list[float]] = field(default_factory=dict)
    base: dict[str, list[float]] = field(default_factory=dict)  # src → [P, E]
    n_lane: float = 0.0
    dwell: tuple[float, float, float] | None = None


def _add_decision(
    acc: dict[tuple[str, str, TasteSeason], list[float]],
    base: dict[str, list[float]],
    d: Decision,
    *,
    at: datetime,
    coec: float,
    sign: float = 1.0,
    credit: float = 0.0,
    up_credit: float = 0.0,
) -> float:
    """Вклад решения в строки признаков и в базу источника. Возвращает затухание (n линии).
    `credit` — доля соседних семей основного цвета (Ф4)."""
    dec = decay(at, d.ts) * sign
    season = TasteSeason.of(d.ts)
    unit_e = d.w * dec * coec
    # Доля на размер вверх — только от положительных решений: скипы размера, из которого ребёнок
    # вырос, не должны топить текущий (гейт tester D, находка 5).
    for f, v, k in _expand(d.feats, credit, up_credit if d.y > 0 else 0.0):
        cell = acc.setdefault((_stored_feature(f, d.src), v, season), [0.0, 0.0, 0.0])
        cell[0] += d.w * d.y * dec * k
        cell[1] += unit_e * k
        cell[2] += dec * k
    b = base.setdefault(d.src, [0.0, 0.0])
    b[0] += d.w * d.y * dec
    b[1] += d.w * dec
    return dec


def _lane_ctx(lane: TasteLane, ref: DwellRef, s: Settings) -> RewardCtx:
    return RewardCtx(
        s=s,
        refs={lane: ref},
        attention_on={SRC_DAROM: s.feed_attention, SRC_SHOP: s.shop_attention},
    )


def build_baseline(
    events: Sequence[Ev], *, as_of: datetime, s: Settings, pop: PopStats
) -> dict[TasteLane, LaneBaseline]:
    """Подложка человека на `as_of` по его событиям окна (все ≤ as_of). Чистая функция."""
    by_lane_events: dict[TasteLane, list[Ev]] = {}
    pairs = group_pairs(events)
    pair_lane: dict[tuple[str, int], TasteLane] = {}
    for key, evs in pairs.items():
        pf = pair_features(evs, s)
        if pf is None:
            continue
        pair_lane[key] = pf[0]
        by_lane_events.setdefault(pf[0], []).extend(evs)
    out: dict[TasteLane, LaneBaseline] = {}
    for lane, lane_events in by_lane_events.items():
        lb = LaneBaseline(dwell=own_dwell(lane_events, s))
        ctx = _lane_ctx(lane, dwell_ref(lb.dwell, pop.dwell_pop(lane, s), s), s)
        for key, evs in pairs.items():
            if pair_lane.get(key) is not lane:
                continue
            d = pair_decision(evs, ctx)
            if d is not None:
                lb.n_lane += _add_decision(
                    lb.rows,
                    lb.base,
                    d,
                    at=as_of,
                    coec=pop.coec_factor(d.seq),
                    credit=s.profile_color_neighbor_credit,
                    up_credit=s.profile_kids_size_up_credit,
                )
        out[lane] = lb
    return out


def baseline_rows(
    user_id: int, lanes: Mapping[TasteLane, LaneBaseline], *, as_of: datetime
) -> list[dict[str, Any]]:
    """Строки `user_feature_taste` для INSERT."""
    season = TasteSeason.of(as_of)
    out: list[dict[str, Any]] = []

    def row(
        lane: TasteLane, f: str, v: str, se: TasteSeason, p: float, e: float, n: float
    ) -> dict[str, Any]:
        return {
            "user_id": user_id,
            "lane": lane,
            "feature": f,
            "value": v[:96],
            "season": se,
            "p": p,
            "e": e,
            "n": n,
            "as_of": as_of,
        }

    for lane, lb in lanes.items():
        for (f, v, se), (p, e, n) in lb.rows.items():
            out.append(row(lane, f, v, se, p, e, n))
        for src, (p_sum, e_sum) in lb.base.items():
            out.append(row(lane, F_BASE, src, season, p_sum, e_sum, 0.0))
        out.append(row(lane, F_LANE, "", season, 0.0, 0.0, lb.n_lane))
        if lb.dwell is not None:
            out.append(row(lane, F_DWELL, "own", season, lb.dwell[0], lb.dwell[1], lb.dwell[2]))
    return out


# ── Живой профиль ────────────────────────────────────────────────────────────────────────────


@dataclass
class LiveProfile:
    """Живой профиль линии. `terms[(признак, значение)]` — уже посчитанный вклад на единицу веса
    (1,5·tanh(lift_long/1,5) + λ·lift_sess); `score_many` только складывает.

    Ячейки `long`: [p, e_darom, e_shop, n] — сырое ожидание по источникам, база r_u умножается в
    `_finalize`. Ячейки `sess` — та же раскладка: [p_s, e_s_darom, e_s_shop, x_s]."""

    user_id: int
    lane: TasteLane
    enabled: bool = False
    long: dict[tuple[str, str], list[float]] = field(default_factory=dict)
    sess: dict[tuple[str, str], list[float]] = field(default_factory=dict)
    base: dict[str, list[float]] = field(default_factory=dict)  # src → [P, E]
    r_u: dict[str, float] = field(default_factory=dict)
    n_lane: float = 0.0
    as_of: datetime | None = None
    groups: Mapping[str, str] = field(default_factory=dict)
    weights: Mapping[str, float] = field(default_factory=dict)
    trust: float = 0.0
    terms: dict[tuple[str, str], float] = field(default_factory=dict)
    lift_long: dict[tuple[str, str], float] = field(default_factory=dict)
    lift_sess: dict[tuple[str, str], float] = field(default_factory=dict)
    atom_rho: dict[str, float] = field(default_factory=dict)
    group_rho: dict[str, float] = field(default_factory=dict)
    # Время строк журнала Даром этой линии из загруженных событий — для лога пересортировки
    # («сколько решений с прошлого ранжирования»), без отдельного COUNT в базу.
    darom_ts: tuple[datetime, ...] = ()
    # Волна E. Последнее решение по каждой вещи Даром этой линии (время, вид: свайп в любую
    # сторону, снятие лайка, заявка) — курсор решения отделяет ими просмотренное от буфера. И
    # положительные решения (лайк, заявка) со временем — якоря «Похожих».
    darom_decisions: dict[int, tuple[datetime, str]] = field(default_factory=dict)
    darom_likes: tuple[tuple[datetime, int], ...] = ()
    m: float = 5.0
    cap: float = 40.0
    thompson_cap: float = 0.25

    @classmethod
    def empty(cls, user_id: int, lane: TasteLane) -> LiveProfile:
        return cls(user_id=user_id, lane=lane)

    def decisions_since(self, since: datetime) -> int:
        return sum(1 for ts in self.darom_ts if ts > since)

    def decided_since(self, since: datetime) -> set[int]:
        """Вещи, решённые после `since` (сборки колоды) и не снятые с лайка. Раньше сборки не
        считается: журнал только дописывается, и вещь, возвращённая из «Мимо» или снятая с
        лайка, несёт старое решение, хотя по скоупу снова в ленте (гейт tester волны E)."""
        return {
            i
            for i, (ts, kind) in self.darom_decisions.items()
            if ts > since and kind != "UNFAVORITE"
        }

    def e_hat(self, cell: Sequence[float]) -> float:
        """Ожидание ячейки: сырое по источникам × их базы r_u."""
        return self.r_u.get(SRC_DAROM, 0.0) * cell[1] + self.r_u.get(SRC_SHOP, 0.0) * cell[2]


def weights_for(lane: TasteLane, s: Settings, surface: str = "darom") -> dict[str, float]:
    """Веса признаков линии. Атрибуты вещи (Ф4) — по флагу своей ленты: FEED_ATTR_FEATURES для
    Даром, SHOP_ATTR_FEATURES для Shop."""
    if lane is TasteLane.ADULT:
        w = {
            F_GROUP: s.profile_w_group,
            F_ATOM: s.profile_w_atom,
            F_STORE: s.profile_w_store,
            F_PRICE: s.profile_w_price_band,
        }
        attrs = {
            "color1": s.profile_w_color1,
            "color2": s.profile_w_color2,
            "print": s.profile_w_print,
            "style": s.profile_w_style,
            "silhouette": s.profile_w_silhouette,
        }
    else:
        w = {
            F_GROUP: s.profile_kids_w_group,
            F_ATOM: s.profile_kids_w_atom,
            F_STORE: s.profile_w_store,
            F_PRICE: s.profile_w_price_band,
        }
        attrs = {
            "color1": s.profile_kids_w_color1,
            "color2": s.profile_kids_w_color2,
            "print": s.profile_kids_w_print,
        }
    if s.shop_attr_features if surface == SRC_SHOP else s.feed_attr_features:
        w.update(attrs)
    if lane is not TasteLane.ADULT and s.feed_kids_profile:
        w[F_KID_GENDER] = s.profile_kids_w_gender
        w[F_KID_SIZE] = s.profile_kids_w_size
    return w


def profile_enabled(surface: str, s: Settings) -> bool:
    mode = s.feed_profile_v2 if surface == SRC_DAROM else s.shop_profile_v2
    return s.feed_signals_enabled and mode != "off"


BaselineRow = tuple[str, str, TasteSeason, float, float, float, datetime]


async def _baseline_for(
    session: AsyncSession, *, user_id: int, lane: TasteLane, run: str | None
) -> list[BaselineRow]:
    key = (user_id, lane.value, run)
    cache = _baseline_cache if run is not None else _baseline_norun_cache
    hit = cache.get(key)
    if hit is not None:
        return list(hit)
    rows = (
        await session.execute(
            select(
                UserFeatureTaste.feature,
                UserFeatureTaste.value,
                UserFeatureTaste.season,
                UserFeatureTaste.p,
                UserFeatureTaste.e,
                UserFeatureTaste.n,
                UserFeatureTaste.as_of,
            ).where(UserFeatureTaste.user_id == user_id, UserFeatureTaste.lane == lane)
        )
    ).all()
    out: list[BaselineRow] = [
        (
            str(r[0]),
            str(r[1]),
            r[2],
            float(r[3]),
            float(r[4]),
            float(r[5]),
            r[6] if r[6].tzinfo is not None else r[6].replace(tzinfo=UTC),
        )
        for r in rows
    ]
    cache.put(key, tuple(out))
    return out


async def _out_counters(
    redis: Redis | None, user_id: int, lane: TasteLane, at: datetime
) -> list[Ev]:
    """Эфемерные уходы в магазин (без product_id): поле `линия|атомик|магазин|цвет` → число."""
    if redis is None or lane is TasteLane.KIDS_DAROM:
        return []
    try:
        raw: dict[str, str] = await redis.hgetall(out_counter_key(user_id))  # type: ignore[misc]
    except Exception:  # noqa: BLE001 — счётчик не важнее ленты
        return []
    out: list[Ev] = []
    for fld, cnt in raw.items():
        parts = fld.split("|")
        if len(parts) != 4 or parts[0] != lane.value:
            continue
        try:
            n = int(cnt)
            store = int(parts[2]) if parts[2] else None
        except ValueError:
            continue
        # Потолок на поле: счётчик — сигнал сессии, а не накрутка профиля скриптом.
        for _ in range(min(max(n, 0), 20)):
            out.append(
                Ev(
                    uid=user_id,
                    src=SRC_SHOP,
                    kind="OUT",
                    pair=0,
                    ts=at,
                    cat=parts[1] or None,
                    store=store,
                    color=parts[3] or None,
                    lane=parts[0],
                )
            )
    return out


def _srcs(lane: TasteLane) -> tuple[str, ...]:
    if lane is TasteLane.KIDS_DAROM:
        return (SRC_DAROM,)
    if lane is TasteLane.KIDS_SHOP:
        return (SRC_SHOP,)
    return (SRC_DAROM, SRC_SHOP)


async def live_profile(
    session: AsyncSession,
    redis: Redis | None,
    s: Settings,
    *,
    user_id: int,
    lane: TasteLane,
    surface: str,
    now: datetime | None = None,
    until: datetime | None = None,
) -> LiveProfile:
    """Живой профиль линии на текущий момент. Выключено (мастер-флаг D-127 или флаг ленты off)
    → пустой профиль: `score_many` отдаёт нули, выдача та же, что без персонализации.

    `until` — профиль, замороженный на момент (keyset-фолбэк ленты Shop, H1: скор обязан быть
    одинаковым на всех страницах сессии): события позже него не читаются, эфемерные уходы тоже,
    нормы — дефолтные (не кэш процесса, см. ниже).

    Запросов в базу два (подложка — один раз на прогон, дальше кэш процесса; события — один
    UNION ALL), в Valkey два (нормы — кэш 5 мин; счётчик уходов)."""
    if not profile_enabled(surface, s):
        return LiveProfile.empty(user_id, lane)
    at = now or datetime.now(UTC)
    # Замороженный профиль — на дефолтных нормах, а не на кэше процесса: кэш у каждого процесса
    # свой и истекает через 5 минут, так что страницы одной keyset-сессии, попавшие в разные
    # процессы или по разные стороны TTL, получили бы разные r_pop/dwell/COEC — скор поплыл бы,
    # и граница курсора теряла бы карточки. Заодно фолбэк (Valkey лёг) не ждёт таймаута Valkey.
    pop = PopStats() if until is not None else await load_pop(redis)
    groups = await category_groups(session)
    base_rows = await _baseline_for(session, user_id=user_id, lane=lane, run=pop.run)
    window = timedelta(days=s.interaction_retention_days)
    as_of = max((r[6] for r in base_rows), default=None)
    lo = (as_of - window) if as_of is not None else (at - window)
    since = min(
        as_of if as_of is not None else lo, at - timedelta(hours=s.profile_session_lookback_h)
    )

    prof = LiveProfile(
        user_id=user_id,
        lane=lane,
        enabled=True,
        as_of=as_of,
        groups=groups,
        weights=weights_for(lane, s, surface),
        m=s.taste_lift_m,
        cap=s.profile_cap,
        thompson_cap=s.profile_thompson_cap,
    )
    # Подложка: затухание на now − as_of (2^(−Δ/30) — то же, что ночь дала бы, считая сейчас).
    fade = decay(at, as_of) if as_of is not None else 1.0
    own: tuple[float, float, float] | None = None
    for f, v, season, p, e, n, _ts in base_rows:
        if f == F_BASE:
            b = prof.base.setdefault(v, [0.0, 0.0])
            b[0] += p * fade
            b[1] += e * fade
        elif f == F_LANE:
            prof.n_lane += n * fade
        elif f == F_DWELL:
            own = (p, e, n)
        else:
            feat, src = _split_stored(f)
            sw = season_weight(feat, season, at, s)
            _merge(prof.long, feat, v, src, p * fade * sw, e * fade * sw, n * fade * sw)
    events = await load_events(
        session,
        *live_events_query(user_id=user_id, lane=lane, lo=lo, hi=until, touched_since=since),
    )
    events = await attach_attrs(session, events, s)
    prof.darom_ts = tuple(e.ts for e in events if e.src == SRC_DAROM and e.kind in _JOURNAL_KINDS)
    darom_evs = sorted(
        (ev for ev in events if ev.src == SRC_DAROM and ev.pair > 0), key=lambda ev: ev.ts
    )
    for ev in darom_evs:
        if ev.kind in _JOURNAL_KINDS or ev.kind == "REQ":
            prof.darom_decisions[ev.pair] = (ev.ts, ev.kind)
    prof.darom_likes = tuple((ev.ts, ev.pair) for ev in darom_evs if ev.kind in ("FAVORITE", "REQ"))
    pairs = list(group_pairs(events).values())
    if as_of is None:
        # Подложки ещё нет (первый день после выката, новичок): личная норма dwell — по всей
        # загруженной истории линии, а не чистая популяция (BA: от 30 решений — только своё).
        own = own_dwell(
            [e for evs in pairs if _pair_lane(evs, s) is lane for e in evs],
            s,
        )
    ctx = _lane_ctx(lane, dwell_ref(own, pop.dwell_pop(lane, s), s), s)

    # Дельта пар: новое решение минус то, что подложка по паре уже учла (решение на as_of).
    # Линия решения — по последнему снимку пары, как у ночи (`build_baseline`); SQL-фильтр по
    # снимку строки этого не гарантирует (категорию вещи могли сменить между свайпом и заявкой,
    # D-107), поэтому решение чужой линии не идёт ни в плюс, ни в сторно.
    delta: dict[tuple[str, str, TasteSeason], list[float]] = {}
    new_decisions: list[Decision] = []
    for evs in pairs:
        new = pair_decision(evs, ctx)
        if new is not None and new.lane is lane:
            new_decisions.append(new)
            prof.n_lane += _add_decision(
                delta,
                prof.base,
                new,
                at=at,
                coec=pop.coec_factor(new.seq),
                credit=s.profile_color_neighbor_credit,
                up_credit=s.profile_kids_size_up_credit,
            )
        if as_of is not None:
            old = pair_decision([e for e in evs if e.ts <= as_of], ctx)
            if old is not None and old.lane is lane:
                prof.n_lane += _add_decision(
                    delta,
                    prof.base,
                    old,
                    at=at,
                    coec=pop.coec_factor(old.seq),
                    sign=-1.0,
                    credit=s.profile_color_neighbor_credit,
                    up_credit=s.profile_kids_size_up_credit,
                )

    # Эфемерные уходы: в долгую шкалу (до ночи их нигде больше нет) и в сессию.
    outs = (
        await _out_counters(redis, user_id, lane, at)
        if s.shop_out_counter_enabled and until is None
        else []
    )
    scale = s.shop_action_scale if lane is TasteLane.ADULT else 1.0
    for ev in outs:
        pf = pair_features([ev], s)
        if pf is None:
            continue
        feats = pf[1]
        if ev.cat and groups.get(ev.cat):
            feats = ((F_GROUP, groups[ev.cat]), *feats)
        d = Decision(
            src=SRC_SHOP, lane=lane, ts=at, w=s.profile_w_out * scale, y=1.0, seq=None, feats=feats
        )
        new_decisions.append(d)
        prof.n_lane += _add_decision(
            delta,
            prof.base,
            d,
            at=at,
            coec=1.0,
            credit=s.profile_color_neighbor_credit,
            up_credit=s.profile_kids_size_up_credit,
        )

    for (f, v, season), (p, e, n) in delta.items():
        feat, src = _split_stored(f)
        sw = season_weight(feat, season, at, s)
        _merge(prof.long, feat, v, src, p * sw, e * sw, n * sw)

    # База источника r_u = (P + k·r_pop)/(E + k) — из живых сумм, не из ночи.
    k = s.taste_base_prior_n
    for src in _srcs(lane):
        p_sum, e_sum = prof.base.get(src, [0.0, 0.0])
        r_pop = pop.r_pop(src, lane, s)
        prof.r_u[src] = (p_sum + k * r_pop) / (e_sum + k) if e_sum + k > 0 else r_pop

    # Сессия: решения, чьё время внутри текущего сеанса (без разрыва ≥ gap). Уходы — тоже.
    start = session_start([e.ts for e in events if e.kind != "WARDROBE_D"], at, s)
    if start is None and outs:
        start = at  # уходы живут окно сессии сами по себе
    if start is not None:
        for d in new_decisions:
            if d.ts < start:
                continue
            coec = pop.coec_factor(d.seq)
            for f, v, k in _expand(
                d.feats,
                s.profile_color_neighbor_credit,
                s.profile_kids_size_up_credit if d.y > 0 else 0.0,
            ):
                # Раскладка как у долгой ячейки: [p_s, ê_s даром, ê_s shop, x_s].
                cell = prof.sess.setdefault((f, _agg_value(f, v)), [0.0, 0.0, 0.0, 0.0])
                cell[0] += d.w * d.y * k
                cell[2 if d.src == SRC_SHOP else 1] += d.w * coec * k
                cell[3] += d.w * k
    _finalize(prof, s)
    return prof


def _agg_value(feature: str, value: str) -> str:
    """Атрибут вещи хранится в паре с атомиком — в профиле складывается по самому значению."""
    return value.split("|", 1)[0] if feature in ATTR_FEATURES else value


def _merge(
    long: dict[tuple[str, str], list[float]],
    feature: str,
    value: str,
    src: str,
    p: float,
    e: float,
    n: float,
) -> None:
    """Сложить вклад в ячейку профиля. Атрибуты (Ф4) копятся ещё и по парам «значение|атомик»:
    их ожидание в `_finalize` домножается на ρ-цепочку атомика."""
    idx = 2 if src == SRC_SHOP else 1
    cells = [long.setdefault((feature, _agg_value(feature, value)), [0.0, 0.0, 0.0, 0.0])]
    if feature in ATTR_FEATURES and "|" in value:
        cells.append(long.setdefault(("_attr:" + feature, value), [0.0, 0.0, 0.0, 0.0]))
    for cell in cells:
        cell[0] += p
        cell[idx] += e
        cell[3] += n


def session_start(stamps: Sequence[datetime], now: datetime, s: Settings) -> datetime | None:
    """Начало текущего сеанса: идём от самого свежего события назад, пока разрыв < gap. Нет
    событий или последнее старше gap — сеанса нет (вернулась после паузы)."""
    gap = timedelta(minutes=s.profile_session_gap_min)
    ts = sorted(stamps, reverse=True)
    if not ts or now - ts[0] >= gap:
        return None
    start = ts[0]
    for t in ts[1:]:
        if start - t >= gap:
            break
        start = t
    return start


_EPS: Final = 1e-6


def _ratio(num: float, den: float) -> float:
    """(p+m)/(ê+m) с полом: ячейка может уйти в минус, если подложку строили на другом наборе
    признаков (флаги backend и worker разъехались, у товара появились атрибуты после ночи) — живая
    дельта сторнирует то, чего в подложке не было. Лифт тогда плоский, а не падение страницы
    (security-гейт волны D, M-1)."""
    return max(num, _EPS) / max(den, _EPS)


def _finalize(prof: LiveProfile, s: Settings) -> None:
    """Иерархические лифты по агрегату (один проход backfitting) и вклад на единицу веса."""
    m = prof.m
    prof.trust = prof.n_lane / (prof.n_lane + s.taste_trust_k) if prof.n_lane > 0 else 0.0
    for (f, v), cell in prof.long.items():
        if f == F_GROUP:
            prof.group_rho[v] = _ratio(cell[0] + m, prof.e_hat(cell) + m)
    for (f, v), cell in prof.long.items():
        if f == F_ATOM:
            g_rho = prof.group_rho.get(prof.groups.get(v, ""), 1.0)
            prof.atom_rho[v] = _ratio(cell[0] + m, prof.e_hat(cell) * g_rho + m)
    # Атрибуты: ê = Σ по атомикам ρ_группы·ρ_атомика·ê_базы — цвет относительно атомика.
    attr_hat: dict[tuple[str, str], list[float]] = {}
    for (f, v), cell in prof.long.items():
        if not f.startswith("_attr:"):
            continue
        value, _sep, atom = v.partition("|")
        chain = prof.group_rho.get(prof.groups.get(atom, ""), 1.0) * prof.atom_rho.get(atom, 1.0)
        acc = attr_hat.setdefault((f[len("_attr:") :], value), [0.0, 0.0])
        acc[0] += cell[0]
        acc[1] += prof.e_hat(cell) * chain
    lam = s.profile_lambda_sess
    sat = s.profile_long_sat
    for key, cell in prof.long.items():
        f, v = key
        if f.startswith("_attr:") or f not in prof.weights:
            continue
        p, e_hat = cell[0], prof.e_hat(cell)
        if f == F_GROUP:
            rho = prof.group_rho[v]
            chain = rho
        elif f == F_ATOM:
            rho = prof.atom_rho[v]
            chain = rho * prof.group_rho.get(prof.groups.get(v, ""), 1.0)
        elif f in ATTR_FEATURES:
            ah = attr_hat.get(key, [p, e_hat])
            rho = _ratio(ah[0] + m, ah[1] + m)
            chain = _ratio(p + m, e_hat + m)
        else:
            rho = _ratio(p + m, e_hat + m)
            chain = rho
        lift = math.log2(rho)
        prof.lift_long[key] = lift
        ls = _session_lift(prof, prof.sess.get(key), chain, s)
        prof.lift_sess[key] = ls
        prof.terms[key] = sat * math.tanh(lift / sat) + lam * ls
    for key, sess_cell in prof.sess.items():
        if key in prof.terms or key[0] not in prof.weights:
            continue
        ls = _session_lift(prof, sess_cell, 1.0, s)
        prof.lift_sess[key] = ls
        prof.terms[key] = lam * ls


def _mean_rate(prof: LiveProfile) -> float:
    rates = [r for r in prof.r_u.values() if r > 0]
    return sum(rates) / len(rates) if rates else 0.0


def _session_lift(
    prof: LiveProfile, cell: Sequence[float] | None, chain: float, s: Settings
) -> float:
    """Сессионный остаток: доля в сеансе против того, что предсказывает долгий профиль,
    (p_s + k·rate_long)/(x_s + k), клип ±1. rate_long = база сеанса (ê_s/x_s) × ρ-цепочка."""
    if cell is None or cell[3] <= 0:
        return 0.0
    p_s, x_s = cell[0], cell[3]
    base = prof.e_hat(cell) / x_s
    rate_long = min(max(base * chain, 1e-6), 1.0)
    k = s.profile_session_prior
    rate_sess = (p_s + k * rate_long) / (x_s + k)
    return min(max(math.log2(rate_sess / rate_long), -1.0), 1.0)


# ── Признаки кандидатов и скор ───────────────────────────────────────────────────────────────


@dataclass(frozen=True, slots=True)
class CandidateFeatures:
    """Признаки вещи/товара для скора. `attrs` — атрибуты Ф4 (`("color1", "RED")`);
    `attr_weight` — множитель их веса по происхождению (цвет из слова фида Shop —
    `SHOP_COLOR_FEED_WEIGHT`, ответ нейронки — 1)."""

    id: int
    group: str | None
    atom: str | None
    store: int | None = None
    price_band: int | None = None
    attrs: tuple[tuple[str, str], ...] = ()
    attr_weight: float = 1.0

    def weight_of(self, feature: str) -> float:
        return self.attr_weight if feature in ATTR_FEATURES else 1.0

    def feats(self) -> list[tuple[str, str]]:
        out: list[tuple[str, str]] = []
        if self.group:
            out.append((F_GROUP, self.group))
        if self.atom:
            out.append((F_ATOM, self.atom))
        if self.store is not None:
            out.append((F_STORE, str(self.store)))
        if self.price_band is not None:
            out.append((F_PRICE, str(self.price_band)))
        out.extend(self.attrs)
        return out


Attrs = tuple[tuple[str, str], ...]
_ATTR_MIN_CONF: Final = 0.5  # §12.2: атрибут с уверенностью ниже — не признак


def _conf_ok(conf: float | None) -> bool:
    return conf is not None and conf >= _ATTR_MIN_CONF


def _attrs_of(
    color1: str | None,
    color_conf: float | None,
    color2: str | None,
    print_: str | None,
    style_tags: Sequence[str] | None,
    silhouette: str | None,
    attrs_conf: float | None,
) -> Attrs:
    """Атрибуты вещи в порядке `ATTR_FEATURES`: цвет — по своей уверенности, остальные — по
    уверенности блока атрибутов; стиль — первый тег (главный)."""
    out: list[tuple[str, str]] = []
    if color1 and _conf_ok(color_conf):
        out.append(("color1", color1))
    if _conf_ok(attrs_conf):
        if color2:
            out.append(("color2", color2))
        if print_:
            out.append(("print", print_))
        if style_tags:
            out.append(("style", style_tags[0]))
        if silhouette:
            out.append(("silhouette", silhouette))
    return tuple(out)


def _kid_attrs(gender: str | None, sizes: Iterable[str]) -> Attrs:
    """Ф6: пол ребёнка (GIRL / BOY / UNISEX; UNCLEAR — не признак) и детские размеры."""
    out: list[tuple[str, str]] = []
    if gender in KID_GENDERS:
        out.append((F_KID_GENDER, str(gender)))
    out.extend((F_KID_SIZE, z) for z in sizes if z in _KID_SIZES)
    return tuple(out)


_KID_SIZES: Final = frozenset(z.value for z in ItemSize if z.value.startswith("KIDS_"))


def shop_gender(
    source: str | None, sonnet: str | None, attrs_conf: float | None, feed: str | None
) -> str | None:
    """Пол товара Shop — одно правило для профиля, кандидата и SQL (`shop_service._kid_terms`):
    уверенный ответ Sonnet (не UNCLEAR), иначе сегмент фида."""
    if source == SOURCE_SONNET and _conf_ok(attrs_conf) and sonnet in KID_GENDERS:
        return sonnet
    return feed if feed in KID_GENDERS else None


_IN_CHUNK: Final = 10_000  # IN (…) пачками: лимит asyncpg — 32 767 параметров (урок M16)


def _chunks(ids: Sequence[int]) -> Iterable[Sequence[int]]:
    for k in range(0, len(ids), _IN_CHUNK):
        yield ids[k : k + _IN_CHUNK]


async def _darom_attrs(session: AsyncSession, ids: Iterable[int]) -> dict[int, Attrs]:
    """Атрибуты вещей Даром из `item_features` (Ф3). Кэш процесса, отрицательный тоже: у вещи без
    строки признаков атрибутов нет, спрашивать базу на каждой странице незачем."""
    out: dict[int, Attrs] = {}
    miss: list[int] = []
    for i in ids:
        hit = _feat_cache.get(("da", i))
        if hit is None:
            miss.append(i)
        else:
            out[i] = hit
    if miss:
        f = ItemFeatures
        got: dict[int, Attrs] = {}
        for miss_chunk in _chunks(miss):
            rows = (
                await session.execute(
                    select(
                        f.item_id,
                        f.color_primary,
                        f.color_confidence,
                        f.color_secondary,
                        f.print,
                        f.style_tags,
                        f.silhouette,
                        f.attrs_confidence,
                        f.kids_gender,
                        f.size_code,
                    ).where(f.item_id.in_(miss_chunk))
                )
            ).all()
            got.update(
                {
                    int(r[0]): _attrs_of(*r[1:8]) + _kid_attrs(r[8], [r[9]] if r[9] else [])
                    for r in rows
                }
            )
        for i in miss:
            a = got.get(i, ())
            _feat_cache.put(("da", i), a)
            out[i] = a
    return out


async def darom_attrs(session: AsyncSession, ids: Iterable[int]) -> dict[int, Attrs]:
    """Атрибуты вещей Даром для кандидатов колоды (волна E) — тот же кэш процесса, что у
    событий: страница колоды читает их у всего хвоста, база спрашивается только о новых id."""
    return await _darom_attrs(session, ids)


async def _shop_attrs(session: AsyncSession, ids: Iterable[int]) -> dict[int, Attrs]:
    """Атрибуты товаров Shop по ответу Sonnet (`shop_product_features`, source=sonnet). Цвет из
    слова фида сюда не идёт: он живёт в снимке строки журнала и в `score_color` кандидата."""
    out: dict[int, Attrs] = {}
    miss: list[int] = []
    for i in ids:
        hit = _feat_cache.get(("sa", i))
        if hit is None:
            miss.append(i)
        else:
            out[i] = hit
    if miss:
        f = ShopProductFeatures
        got: dict[int, Attrs] = {}
        for miss_chunk in _chunks(miss):
            rows = (
                await session.execute(
                    select(
                        f.product_id,
                        f.color_primary,
                        f.color_confidence,
                        f.color_secondary,
                        f.print,
                        f.style_tags,
                        f.silhouette,
                        f.attrs_confidence,
                        f.source,
                        f.kids_gender,
                        f.feed_gender,
                    ).where(f.product_id.in_(miss_chunk))
                )
            ).all()
            got.update(
                {
                    int(r[0]): (_attrs_of(*r[1:8]) if r[8] == SOURCE_SONNET else ())
                    + _kid_attrs(shop_gender(r[8], r[9], r[7], r[10]), [])
                    for r in rows
                }
            )
        for i in miss:
            a = got.get(i, ())
            _feat_cache.put(("sa", i), a)
            out[i] = a
    return out


async def attach_attrs(session: AsyncSession, events: list[Ev], s: Settings) -> list[Ev]:
    """Прикрепить к событиям атрибуты их вещи/товара (Ф4). Пары без id (удалённая вещь) — без
    атрибутов. Выключено в обеих лентах → события как есть, запросов нет."""
    if not events or not attrs_learning(s):
        return events
    d_ids = {e.pair for e in events if e.src == SRC_DAROM and e.pair > 0}
    s_ids = {e.pair for e in events if e.src == SRC_SHOP and e.pair > 0}
    d_map = await _darom_attrs(session, d_ids) if d_ids else {}
    s_map = await _shop_attrs(session, s_ids) if s_ids else {}
    out: list[Ev] = []
    for e in events:
        a = (d_map if e.src == SRC_DAROM else s_map).get(e.pair, ()) if e.pair > 0 else ()
        out.append(replace(e, attrs=a) if a else e)
    return out


async def darom_features(session: AsyncSession, ids: Sequence[int]) -> dict[int, CandidateFeatures]:
    """Признаки вещей Даром (кэш процесса 10 мин; категорию ACTIVE-вещи можно поменять, D-107 —
    TTL это переживает). Атрибуты (Ф4) — из `item_features`; в скор идут, только если их вес
    включён флагом ленты (`weights_for`)."""
    out: dict[int, CandidateFeatures] = {}
    miss: list[int] = []
    for i in ids:
        hit = _feat_cache.get(("d", i))
        if hit is None:
            miss.append(i)
        else:
            out[i] = hit
    if miss:
        rows = (
            await session.execute(
                select(Item.id, Category.key, Category.group_key)
                .join(Category, Category.id == Item.category_id)
                .where(Item.id.in_(miss))
            )
        ).all()
        attrs = await _darom_attrs(session, [int(r[0]) for r in rows])
        for iid, key, grp in rows:
            cf = CandidateFeatures(id=int(iid), group=grp, atom=key, attrs=attrs.get(int(iid), ()))
            _feat_cache.put(("d", int(iid)), cf)
            out[int(iid)] = cf
    return out


async def shop_features(
    session: AsyncSession, ids: Sequence[int], s: Settings | None = None
) -> dict[int, CandidateFeatures]:
    """Признаки товаров Shop: атомик, группа, магазин, ценовая полоса (+ цвет при Ф4).

    Цвет — по ЕДИНОМУ правилу `shop_features.score_color` (ответ Sonnet вытесняет фид, фид —
    с пониженным доверием и множителем веса, порог доверия 0,5), то же, что в SQL-слагаемом
    `shop_service._live_terms` и в снимке журнала решений. В кэше лежит сырьё правила, а не
    итог: выключатель запасного пути читается при каждом вызове."""
    base: dict[int, tuple[CandidateFeatures, shop_features_mod.ColorInputs]] = {}
    miss: list[int] = []
    for i in ids:
        hit = _feat_cache.get(("s", i))
        if hit is None:
            miss.append(i)
        else:
            base[i] = hit
    if miss:
        rows = (
            await session.execute(
                select(
                    ShopProduct.id,
                    ShopProduct.category_key,
                    Category.group_key,
                    ShopProduct.store_id,
                    ShopProduct.price,
                    ShopProduct.attrs,
                    ShopProductFeatures,
                    ShopProduct.sizes_in_stock,
                )
                .outerjoin(Category, Category.key == ShopProduct.category_key)
                .outerjoin(ShopProductFeatures, ShopProductFeatures.product_id == ShopProduct.id)
                .where(ShopProduct.id.in_(miss))
            )
        ).all()
        for pid, key, grp, store, price, attrs, frow, sizes in rows:
            cf = CandidateFeatures(
                id=int(pid),
                group=grp,
                atom=key,
                store=int(store),
                price_band=price_band(price),
                # Ф6: детские размеры в наличии (у товара их много — в скор идёт лучший).
                attrs=_kid_attrs(None, sizes or ()),
            )
            inp = shop_features_mod.ColorInputs.of(frow, ShopProduct(attrs=attrs or {}))
            _feat_cache.put(("s", int(pid)), (cf, inp))
            base[int(pid)] = (cf, inp)
    out: dict[int, CandidateFeatures] = {}
    attrs_on = s is None or s.shop_attr_features
    extra = await _shop_attrs(session, list(base))
    for k, (cf, inp) in base.items():
        got = shop_features_mod.score_color(inp, s) if attrs_on else None
        # Цвет — по правилу источников (Sonnet вытесняет фид); остальные атрибуты — только ответ
        # Sonnet (у фида их нет); пол ребёнка — Sonnet, иначе фид; размеры — из наличия.
        rest = tuple(
            (f, v)
            for f, v in extra.get(k, ())
            if f != "color1" and (attrs_on or f in (F_KID_GENDER, F_KID_SIZE))
        )
        out[k] = CandidateFeatures(
            cf.id,
            cf.group,
            cf.atom,
            cf.store,
            cf.price_band,
            attrs=((("color1", got[0]),) if got is not None else ()) + rest + cf.attrs,
            attr_weight=got[1] if got is not None else 1.0,
        )
    return out


@dataclass(frozen=True, slots=True)
class ScoreResult:
    """Персональная часть по id кандидата и Thompson-бонусы по атомику (для лога пропенсити:
    с сидом страницы выборка воспроизводится офлайн)."""

    scores: dict[int, float]
    thompson: dict[str, float]
    seed: int | None


def _thompson(prof: LiveProfile, atom: str, rng: random.Random) -> float:
    """Один сэмпл Beta на атомик: успехи p, попытки — сырой вес показов (Σ w·coec), приор —
    предсказание группы r̄·ρ_группы с силой m. Неизвестный атомик — широкая Beta, большой разброс
    (разведка пропорциональна неопределённости); изученный — узкая, бонус ≈ 0."""
    w_atom = prof.weights.get(F_ATOM, 0.0)
    if w_atom <= 0:
        return 0.0
    cell = prof.long.get((F_ATOM, atom), [0.0, 0.0, 0.0, 0.0])
    r_bar = _mean_rate(prof) or 0.2
    mu0 = min(max(r_bar * prof.group_rho.get(prof.groups.get(atom, ""), 1.0), 0.01), 0.99)
    trials = cell[1] + cell[2]
    succ = min(cell[0], trials)
    a = succ + prof.m * mu0
    b = max(trials - succ, 0.0) + prof.m * (1.0 - mu0)
    theta = rng.betavariate(max(a, 1e-3), max(b, 1e-3))
    mean = a / (a + b)
    cap = prof.thompson_cap * w_atom
    return min(max(w_atom * math.log2(max(theta, 1e-9) / mean), -cap), cap)


def score_many(
    prof: LiveProfile, candidates: Iterable[CandidateFeatures], *, seed: int | None = None
) -> ScoreResult:
    """Персональная часть cap·tanh(x/cap) для каждого кандидата. `seed` — Thompson по атомику
    (None — без разведки, детерминированно: shadow, тесты)."""
    cands = list(candidates)
    if not prof.enabled:
        return ScoreResult(scores={c.id: 0.0 for c in cands}, thompson={}, seed=seed)
    thompson: dict[str, float] = {}
    if seed is not None:
        for c in cands:
            if c.atom and c.atom not in thompson:
                rng = random.Random(f"{seed}:{prof.user_id}:{prof.lane.value}:{c.atom}")  # noqa: S311 — разведка, не крипто
                thompson[c.atom] = _thompson(prof, c.atom, rng)
    scores: dict[int, float] = {}
    weights, terms = prof.weights, prof.terms
    for c in cands:
        # То же, что сумма `_feature_parts`, без словаря на кандидата: страница колоды Даром
        # скорит весь хвост (~300) на каждой замене буфера (волна E, задержка).
        x = 0.0
        size: float | None = None
        for key in c.feats():
            f = key[0]
            w = weights.get(f)
            if not w:
                continue
            v = w * (c.attr_weight if f in _ATTR_SET else 1.0) * terms.get(key, 0.0)
            if f == F_KID_SIZE:
                size = v if size is None else max(size, v)
            else:
                x += v
        if size is not None:
            x += size
        x *= prof.trust
        if c.atom:
            x += thompson.get(c.atom, 0.0)
        scores[c.id] = prof.cap * math.tanh(x / prof.cap)
    return ScoreResult(scores=scores, thompson=thompson, seed=seed)


_ATTR_SET: Final = frozenset(ATTR_FEATURES)


def _feature_parts(prof: LiveProfile, cand: CandidateFeatures) -> dict[str, float]:
    """Вклад признаков кандидата до доверия T(n). Размер ребёнка у товара — лучший из размеров в
    наличии (Ф6), остальные признаки — по одному значению."""
    out: dict[str, float] = {}
    for key in cand.feats():
        w = prof.weights.get(key[0])
        if not w:
            continue
        v = w * cand.weight_of(key[0]) * prof.terms.get(key, 0.0)
        if key[0] == F_KID_SIZE:
            out[key[0]] = max(out.get(key[0], v), v)
        else:
            out[key[0]] = out.get(key[0], 0.0) + v
    return out


def explain(prof: LiveProfile, cand: CandidateFeatures) -> dict[str, float]:
    """Вклад каждого признака (для тестов и разбора; наружу не отдаётся)."""
    return {f: prof.trust * v for f, v in _feature_parts(prof, cand).items()}


def cold_start_label(prof: LiveProfile) -> str:
    """Метка лога выдачи: меньше 10 решений в линии — холодный старт (порядок задаёт intrinsic)."""
    return "cold" if prof.n_lane < 10 else "warm"


__all__ = [
    "ATTR_FEATURES",
    "COEC_BASELINE_KEY",
    "POP_KEY",
    "SRC_DAROM",
    "SRC_SHOP",
    "F_KID_GENDER",
    "F_KID_SIZE",
    "CandidateFeatures",
    "Decision",
    "DwellRef",
    "Ev",
    "LaneBaseline",
    "LiveProfile",
    "PopStats",
    "RewardCtx",
    "ScoreResult",
    "attach_attrs",
    "attention",
    "attrs_learning",
    "baseline_rows",
    "build_baseline",
    "category_groups",
    "cold_start_label",
    "darom_attrs",
    "darom_features",
    "decay",
    "dwell_ref",
    "events_stmt",
    "explain",
    "live_events_query",
    "live_profile",
    "load_events",
    "load_pop",
    "pair_decision",
    "parse_pop",
    "pop_to_mapping",
    "profile_enabled",
    "reset_caches",
    "score_many",
    "shop_gender",
    "session_start",
    "shop_features",
    "weights_for",
]
