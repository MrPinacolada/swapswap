"""shop_service — лента, карточка, магазин, фильтры, сохранённые/скрытые и уход к магазину
для SWAP Shop (D-0.36, 08-ui-final §1.5, 19-feed-mapping §5).

Что здесь НЕ так, как у Даром, и почему:

- **Ни баллов, ни холдов, ни сделок** (§0): сохранение — бесплатная закладка (`shop_favorites`),
  скрытие — на 7 дней (`shop_swipes_left.until`, D-0.9), покупка — только на сайте магазина.
- **Ранжирование в SQL, без снапшота колоды.** У Даром колода собирается в Valkey, потому что
  intrinsic-скор пересчитывает воркер и участвуют ε-пины. У товаров скор считается на месте:
  свежесть от `first_seen_at` и персональная часть (скидки магазина в скоре нет — владелец 25.09:
  показываем последнюю цену, на скидки не смотрим). Курсор несёт
  «якорь» времени первой страницы, от которого считается свежесть на всех следующих.
- **Персональная часть — живой профиль (Ф2b, план ленты 25.09, `SHOP_PROFILE_V2`).** Каждая
  страница собирает `feed_profile.live_profile` линии позиции (ADULT / KIDS_SHOP): ночная подложка
  плюс решения после её водяного знака, в том числе со страницы, которую человек только что
  свайпнул. Профиль превращается в словари «значение признака → вклад» (атомик вместе с его
  группой и Thompson, магазин, цвет — параметрами jsonb; ценовая полоса — CASE), и SQL складывает
  их по колонкам товара: 40·tanh(x/40), ровно как `feed_profile.score_many`. Учёба на курсоре
  без колоды: пагинация по множеству отданного (H1) не имеет границы, так что профилю можно
  меняться между страницами.
  Флаг `off`/`shadow`, холдаут (`v1`) или выключенный мастер-флаг — прежний вкус волны A
  (`user_category_taste` + `user_store_taste`, H5).
- **Пагинация по множеству отданного (H1, аудит 25.09).** Keyset по `(ярус, скор, id)` терял
  треть лучших карточек: ярус считался после исключения сохранённого и скрытого, человек за
  страницу свайпал 15 карточек, ранги магазина сдвигались, и граница курсора отсекала 4–6-е
  места каждого магазина. Теперь id каждой отданной страницы ложатся в Valkey ZSET на (uid,
  лента, сессия) с номером страницы, и страница N+1 — та же SQL-сборка с ярусами по скоупу
  МИНУС отданное на страницах 0…N: границы нет, значит нечего терять, и профиль может меняться
  между страницами. Номер страницы едет в курсоре, поэтому повтор того же курсора (ответ
  потерялся по таймауту) собирает ту же страницу, а не следующую; опоздавшая попытка старой
  страницы в множество уже не пишет (`_served_write`). Valkey лёг,
  множество протухло или переросло потолок — keyset-фолбэк: ярус по скоупу БЕЗ исключений
  человека (их сдвиг и был причиной потерь; исключения — снаружи окна), профиль заморожен на
  якорь (`shop_profile.load_frozen`, без памяти шторки из Valkey). Режим сессии едет в курсоре
  и назад не переключается: после фолбэка отданное в множестве неполное.
- **Квота на магазин** (19-feed-mapping §5 п.5): не больше `shop_store_run_max` карточек подряд из
  одного магазина. Два механизма. В SQL каталог каждого магазина режется на ярусы по N
  (`row_number` внутри магазина): лучшие N всех магазинов идут раньше следующих N — так один
  магазин с сотней товаров не занимает первые пять страниц. Внутри страницы порядок дополнительно
  перемешивается (`_spread_store_runs`), чтобы ярусы не склеивались на границе (A A A | A A A).
  Перемешивается ТОЛЬКО выданная страница, поэтому граница keyset-фолбэка — ранжированно-
  последняя карточка страницы — остаётся верной.
- **Профиль человека (фаза C, D-0.49) — в `shop_profile`.** Размер по шкалам, ценовой коридор,
  семьи цвета из гардероба, комплементарность по группам и город (`ShopStore.cities` ×
  `User.city`, D-0.28) — пять слагаемых, все ДО ярусов и все ранжируют, а не прячут. Считаются
  по материализованным колонкам (`sizes_in_stock`), без коррелированных подзапросов.
- **`user_id` наружу не уходит.** `subid` в партнёрской ссылке и в `shop_out_clicks` — хэш сессии
  (`analytics.session_hash`), который приносит роутер.

Известное упрощение: переход из режима множества в фолбэк ПОСРЕДИ сессии (Valkey упал между
страницами, человек вернулся через полчаса) продолжает keyset от границы, посчитанной в другой
нумерации ярусов, — там возможны потери; с мягкой квотой (Ф5) граница ещё и посчитана со свежестью
20 без ярусов, а фолбэк считает свежесть 35 с ярусами (замер гейта D: 1 карточка из 120). Сессия,
начавшаяся без Valkey, идёт в фолбэке с первой
страницы и не теряет ничего: живой профиль в фолбэке заморожен на якорь (события до него, сид
Thompson от якоря). Ночной пересчёт вкуса и снятие фида посреди сессии тоже сдвигают скор — это
раз в сутки.
"""

from __future__ import annotations

import base64
import binascii
import dataclasses
import hashlib
import json
import logging
import math
import re
import secrets
import time
from collections.abc import Callable, Mapping, Sequence
from collections.abc import Set as AbstractSet
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any, Literal
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

from redis.asyncio import Redis
from sqlalchemy import (
    BigInteger,
    DateTime,
    Float,
    Select,
    String,
    all_,
    and_,
    case,
    cast,
    delete,
    exists,
    extract,
    false,
    func,
    literal,
    literal_column,
    not_,
    or_,
    select,
    true,
    tuple_,
    update,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import InstrumentedAttribute
from sqlalchemy.sql import ColumnElement
from sqlalchemy.sql.selectable import Subquery

from app.core.config import Settings, get_settings
from app.core.errors import AppError
from app.models.category import Category
from app.models.enums import (
    SIZE_SCALE_MEMBERS,
    ItemSize,
    ShopNetwork,
    ShopPlacement,
    ShopProductStatus,
    SizeScale,
    TasteLane,
    TasteSeason,
)
from app.models.shop import (
    ShopFavorite,
    ShopOutClick,
    ShopProduct,
    ShopSku,
    ShopStore,
    ShopSwipeLeft,
    coarse_hour,
)
from app.models.shop_out_intent import ShopOutIntent, coarse_day, product_token
from app.models.shop_out_intent import random_id as intent_random_id
from app.models.shop_product_features import SOURCE_SONNET, ShopProductFeatures
from app.models.tryon_result import TryOnResult
from app.models.user import User
from app.models.user_category_taste import UserCategoryTaste
from app.models.user_store_taste import UserStoreTaste
from app.schemas.shop import (
    ShopCardReasonRead,
    ShopFeedBoundary,
    ShopFeedCard,
    ShopFeedPage,
    ShopFilterCategory,
    ShopFilterColor,
    ShopFilterDetail,
    ShopFilterOnly,
    ShopFilters,
    ShopFilterSize,
    ShopFilterStore,
    ShopFilterWithout,
    ShopMySizeRead,
    ShopPictureRead,
    ShopProductAttrs,
    ShopProductCard,
    ShopProductDetail,
    ShopReasonThumbRead,
    ShopSkuRead,
    ShopStoreBrief,
    ShopStoreDetailBrief,
    ShopStoreRead,
)
from app.services import (
    analytics,
    feed_log,
    feed_profile,
    shop_attr_lexicon,
    shop_color_map,
    shop_features,
    shop_frames,
    shop_profile,
    shop_signal_service,
    style_feed,
    wardrobe_service,
)
from app.services.category_service import SIZE_SCALE_OPTIONS
from app.services.shop_frames import ordered_pictures
from app.services.shop_signal_service import PRICE_BAND_EDGES
from app.services.storage import StorageProvider
from app.services.tryon import TRYON_FIT_GROUPS
from app.shop.registry import CONNECTORS

Position = Literal["main", "kids"]

_log = logging.getLogger("swap.shop.feed")

# Пресеты цены шторки фильтров («до 2 000 / 5 000 / 10 000 / любая», 08-ui-final §2.3).
PRICE_PRESETS: tuple[int, ...] = (2_000, 5_000, 10_000)

# 08-ui-final §2.5 (обязательный текст): строка условий на экране магазина и товара. Своей колонки
# у `shop_stores` нет — текст один на всех, пока CRM не заведёт правку по магазину.
STORE_CONDITIONS_TEXT = "Продавец и условия покупки на сайте магазина"

# Код размера (D-52) → метка чипа; источник тот же, что у пикера Даром (`GET /categories`).
SIZE_LABELS: dict[str, str] = {
    code: label for options in SIZE_SCALE_OPTIONS.values() for code, label in options
}
_SIZE_ORDER: dict[str, int] = {s.value: i for i, s in enumerate(ItemSize)}

# Какие размещения магазинов идут в какую ленту (D-0.19 / D-0.26) и ветка товара по умолчанию,
# если коннектор не проставил `attrs.branch`.
_PLACEMENTS: dict[str, tuple[ShopPlacement, ...]] = {
    "main": (ShopPlacement.MAIN, ShopPlacement.BOTH),
    "kids": (ShopPlacement.KIDS, ShopPlacement.BOTH),
}
_BRANCH: dict[str, str] = {"main": "women", "kids": "kids"}


@dataclass(frozen=True)
class FeedFilters:
    """Фильтры шторки (15). Пустой набор = без фильтра. «Есть мой размер» — это `sizes`: своего
    размера в профиле нет, мобилка присылает выбранные чипы."""

    categories: tuple[str, ...] = ()
    sizes: tuple[ItemSize, ...] = ()
    price_max: int | None = None
    stores: tuple[int, ...] = ()
    # Поиск (02.10, 04-architecture.md): оси признаков по правилу «текст магазина + Sonnet»
    # (`shop_features.has_print_sql` и др.) и остаток слов запроса. Семьи цвета —
    # `shop_color_map.FAMILIES`; `print` держит коды `moderation._PRINTS` плюс `PRINT` («с
    # принтом», любой вид); `q` — уже собранная строка tsquery (`shop_search.tsquery_text`).
    colors: tuple[str, ...] = ()
    print: tuple[str, ...] = ()
    fit: tuple[str, ...] = ()
    silhouette: tuple[str, ...] = ()
    length: tuple[str, ...] = ()
    q: str | None = None
    # Сырой текст запроса (только для журнала и телеметрии, в SQL не идёт).
    q_text: str | None = None

    @property
    def active(self) -> bool:
        return bool(
            self.categories
            or self.sizes
            or self.price_max is not None
            or self.stores
            or self.needs_features
            or self.q
        )

    @property
    def needs_features(self) -> bool:
        """Условия по `shop_product_features`: сборке нужен LEFT JOIN признаков."""
        return bool(self.colors or self.print or self.fit or self.silhouette or self.length)

    @property
    def is_search(self) -> bool:
        """Поисковый скоуп (категория, цвет, оси, слова): пишется в журнал решений строкой SEARCH.
        Размер, цена и магазин сами по себе — настройка шторки, её помнит профиль (Ф0a)."""
        return bool(self.categories or self.needs_features or self.q)


# ── Курсор ───────────────────────────────────────────────────────────────────────────────────


def _encode_cursor(payload: dict[str, Any]) -> str:
    raw = json.dumps(payload, separators=(",", ":")).encode()
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def _bad_cursor() -> AppError:
    return AppError("bad_cursor", "Курсор ленты повреждён.", 422)


# Границы разбора курсора (security 21.09, L-1). Числа из курсора уезжают в SQL как параметры, а
# asyncpg на значении вне int64 бросает `DataError` — это 500 и трейсбек в логе на каждый запрос
# с подделанным курсором. Ярус — счётчик страниц каталога, id — bigint.
_MAX_TIER = 2**31
_MAX_ID = 2**62


def _decode_cursor(cursor: str) -> dict[str, Any]:
    try:
        data = json.loads(base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4)))
    except (ValueError, binascii.Error) as exc:
        raise _bad_cursor() from exc
    if not isinstance(data, dict):
        raise _bad_cursor()
    return data


def _cursor_id(data: dict[str, Any]) -> int:
    """`i` курсора как положительный bigint; всё остальное — 422, а не 500 из asyncpg."""
    try:
        last_id = int(data["i"])
    except (KeyError, TypeError, ValueError) as exc:
        raise _bad_cursor() from exc
    if not 0 < last_id < _MAX_ID:
        raise _bad_cursor()
    return last_id


# Потолок числа подмешанных id в курсоре: ε-слотов на первой странице единицы, а курсор с тысячей
# чисел — либо подделка, либо ошибка, и в SQL `NOT IN (…)` он не поедет.
_MAX_EXPLORE_IN_CURSOR = 20


# Ид сессии листания в курсоре (H1): случайный hex, ключ множества отданного в Valkey. Строгий
# формат — потому что он уходит в имя ключа, а приходит от клиента.
_SESSION_RE = re.compile(r"[0-9a-f]{8,32}")
# Номер страницы в сессии (H1): 50 карточек × 10 000 страниц — больше потолка множества, так что
# честный клиент в него не упрётся, а число из курсора не уедет в Valkey-скор мусором.
_MAX_PAGE = 10_000
# Поиск (02.10): стадий ослабления не больше числа снимаемых чипов (`_RELAX_ORDER`).
_MAX_STAGE = 6


@dataclass(frozen=True)
class _FeedCursor:
    anchor: datetime
    tier: int | None = None
    score: float | None = None
    last_id: int | None = None
    # ε-подмес (21-feed-personalisation §2 п.4): id, показанные на первой странице ВНЕ ранга.
    # Нужны keyset-фолбэку: в режиме множества они и так лежат в отданном. Старый курсор без
    # поля читается как «исключать нечего».
    exclude: tuple[int, ...] = ()
    # H1: сессия листания — ключ множества отданного. Нет (курсор старого бэка) — keyset.
    session: str | None = None
    # H1: номер страницы, которую этот курсор запрашивает (первая — 0). Отданное лежит в Valkey с
    # номером страницы, и страница p исключает только страницы < p: повтор того же курсора
    # (таймаут мобилки 15 с, ответ потерялся) собирает ту же страницу, а не следующую.
    page: int = 0
    # H1: сессия ушла в keyset-фолбэк и назад не возвращается (в множестве не всё отданное).
    keyset: bool = False
    # Поиск (02.10, 04-architecture.md §5): стадия ослабления скоупа. 0 — точный скоуп; k —
    # без первых k чипов плана и БЕЗ k-го (стадии дизъюнктны). Курсор начала стадии идёт без
    # `t/s/i`: ярусы считаются заново по другому скоупу.
    stage: int = 0

    @classmethod
    def parse(cls, cursor: str) -> _FeedCursor:
        data = _decode_cursor(cursor)
        fresh = not any(k in data for k in ("t", "s", "i"))
        last_id = None if fresh else _cursor_id(data)
        try:
            anchor = datetime.fromisoformat(str(data["a"]))
            tier, score = (None, None) if fresh else (int(data["t"]), float(data["s"]))
            raw_g = data.get("g", 0)
            if (
                isinstance(raw_g, bool)
                or not isinstance(raw_g, int)
                or not 0 <= raw_g <= _MAX_STAGE
            ):
                raise ValueError("bad stage")
            if fresh and raw_g == 0:
                raise ValueError("fresh cursor without stage")
            raw_x = data.get("x", [])
            if not isinstance(raw_x, list) or len(raw_x) > _MAX_EXPLORE_IN_CURSOR:
                raise ValueError("bad explore list")
            exclude = tuple(int(v) for v in raw_x)
            raw_n = data.get("n")
            if raw_n is not None and not (isinstance(raw_n, str) and _SESSION_RE.fullmatch(raw_n)):
                raise ValueError("bad session")
            raw_m = data.get("m")
            if raw_m not in (None, "k"):
                raise ValueError("bad mode")
            raw_p = data.get("p")
            if raw_p is not None and (
                isinstance(raw_p, bool) or not isinstance(raw_p, int) or not 0 < raw_p <= _MAX_PAGE
            ):
                raise ValueError("bad page")
        except (KeyError, TypeError, ValueError) as exc:
            raise _bad_cursor() from exc
        if anchor.tzinfo is None:
            raise _bad_cursor()
        # L-1: `nan`/`inf` и числа вне int64 доезжали до asyncpg и давали 500.
        if tier is not None and score is not None:
            if not (0 <= tier < _MAX_TIER) or not math.isfinite(score):
                raise _bad_cursor()
        if any(not (0 < v < _MAX_ID) for v in exclude):
            raise _bad_cursor()
        return cls(
            anchor=anchor,
            tier=tier,
            score=score,
            last_id=last_id,
            exclude=exclude,
            session=raw_n,
            page=raw_p or 0,
            # Режим множества — только с сессией И номером страницы; без любого из них — keyset.
            keyset=raw_m == "k" or raw_n is None or raw_p is None,
            stage=raw_g,
        )

    def encode(
        self,
        *,
        tier: int,
        score: float,
        last_id: int,
        exclude: Sequence[int] = (),
        keyset: bool,
    ) -> str:
        payload: dict[str, Any] = {
            "a": self.anchor.isoformat(),
            "t": tier,
            "s": score,
            "i": last_id,
        }
        merged = tuple(dict.fromkeys((*self.exclude, *exclude)))[:_MAX_EXPLORE_IN_CURSOR]
        if merged:
            payload["x"] = list(merged)
        if self.session is not None:
            payload["n"] = self.session
        if keyset:
            payload["m"] = "k"
        elif self.session is not None:
            payload["p"] = self.page + 1
        if self.stage:
            payload["g"] = self.stage
        return _encode_cursor(payload)

    def encode_stage(self, *, stage: int, exclude: Sequence[int] = (), keyset: bool) -> str:
        """Курсор начала стадии `stage` (вариант Б): без keyset-границы, та же сессия, та же
        нумерация страниц."""
        payload: dict[str, Any] = {"a": self.anchor.isoformat(), "g": stage}
        merged = tuple(dict.fromkeys((*self.exclude, *exclude)))[:_MAX_EXPLORE_IN_CURSOR]
        if merged:
            payload["x"] = list(merged)
        if self.session is not None:
            payload["n"] = self.session
        if keyset:
            payload["m"] = "k"
        elif self.session is not None:
            payload["p"] = self.page + 1
        return _encode_cursor(payload)


def _served_key(user_id: int, position: str, session: str) -> str:
    """H1: отданные id одной сессии листания — ZSET «id → номер страницы». Префикс `shop:` —
    тот же, что у профиля и лимитера Shop."""
    return f"shop:feed:served:{user_id}:{position}:{session}"


async def _served_read(
    redis: Redis | None, s: Settings, key: str, *, before_page: int
) -> set[int] | None:
    """Отданное на страницах сессии раньше `before_page` или None — «множеству верить нельзя,
    уходим в фолбэк»: Valkey молчит, ключ протух (у живой сессии страница 0 в нём есть всегда:
    первая страница без карточек курсора не даёт) или перерос потолок `shop_feed_served_max`.
    Страницы ≥ `before_page` не читаются: это прошлая попытка этой же страницы, ответ которой до
    клиента не доехал."""
    if redis is None:
        return None
    try:
        raw = await redis.zrangebyscore(key, 0, before_page - 1)
    except Exception:  # noqa: BLE001 — лента без Valkey жить обязана
        _log.warning("shop-feed: served set read failed, keyset fallback")
        return None
    if not raw or len(raw) >= s.shop_feed_served_max:
        return None
    try:
        return {int(v) for v in raw}
    except (TypeError, ValueError):
        return None


# KEYS[1] — множество отданного; ARGV[1] — номер страницы, ARGV[2] — TTL, дальше id. Скрипт, а
# не MULTI: решение «писать или нет» зависит от того, что уже лежит в ключе.
_SERVED_WRITE_LUA = """
if redis.call('ZCOUNT', KEYS[1], '(' .. ARGV[1], '+inf') > 0 then
  return 0
end
redis.call('ZREMRANGEBYSCORE', KEYS[1], ARGV[1], ARGV[1])
for i = 3, #ARGV do
  redis.call('ZADD', KEYS[1], ARGV[1], ARGV[i])
end
redis.call('EXPIRE', KEYS[1], ARGV[2])
return 1
"""


async def _served_write(
    redis: Redis | None, s: Settings, key: str, *, page: int, ids: Sequence[int]
) -> bool:
    """Записать страницу `page` в отданное и продлить TTL — одним скриптом, атомарно.

    - Прошлая попытка той же страницы (ответ потерялся, мобилка повторила курсор) стирается:
      иначе карточки недоставленного ответа числились бы отданными и больше не появились.
    - Если в множестве уже есть страницы ПОЗЖЕ `page`, запись не делается вовсе (ревью H1): это
      опоздавшая попытка, чей ответ никто не прочтёт, — клиент получил повтор и ушёл дальше.
      Стерев «всё от `page`», она выбросила бы следующую страницу из отданного, и та пришла бы
      второй раз.

    False — Valkey не ответил, и сессия дальше идёт keyset'ом: иначе следующая страница
    повторила бы эту."""
    if redis is None or not ids:
        return False
    try:
        await redis.eval(  # type: ignore[misc]
            _SERVED_WRITE_LUA,
            1,
            key,
            str(page),
            str(s.shop_feed_served_ttl_sec),
            *(str(i) for i in ids),
        )
    except Exception:  # noqa: BLE001
        _log.warning("shop-feed: served set write failed, keyset fallback")
        return False
    return True


async def _valkey_alive(redis: Redis | None) -> bool:
    """Первая страница: режим выбирается ДО сборки. Без Valkey сессия с первой же страницы
    считается в нумерации фолбэка — тогда она и дальше не теряет ни карточки."""
    if redis is None:
        return False
    try:
        return bool(await redis.ping())
    except Exception:  # noqa: BLE001
        _log.warning("shop-feed: Valkey unavailable, keyset fallback from page 1")
        return False


# ── Видимость и скор ─────────────────────────────────────────────────────────────────────────


def _store_live_where() -> list[ColumnElement[bool]]:
    """Магазин показываем, если его ВЫПУСТИЛИ в ленту, он включён в CRM И коннектор не гашен
    окружением. Три условия отвечают на разные вопросы, и порядок между ними не «сильнее-слабее»,
    а «И»:

    - `ready_for_feed` (D-0.48, владелец 23.09) — магазин когда-либо разрешали показывать. Ставит
      человек в CRM, снять нельзя: к этому моменту товар уже может лежать у людей в сохранённом.
      Новый магазин после первого снятия НЕ виден, пока галку не поставили, — это и есть смысл.
    - `enabled` — показывать ли прямо сейчас (обратимый рубильник CRM).
    - `SHOP_DISABLED_CONNECTORS` (D-0.34) — аварийный рубильник окружения; до security-правки
      21.09 (L-4) он гасил каталог только ночным кроном, и магазин оставался в ленте до суток.
      Читаем живым `get_settings()`, как и мастер-флаг: флип env доезжает перезапуском бэка.
    """
    where: list[ColumnElement[bool]] = [
        ShopStore.ready_for_feed.is_(True),
        ShopStore.enabled.is_(True),
    ]
    disabled = get_settings().shop_disabled_connector_keys
    if disabled:
        where.append(ShopStore.connector_key.not_in(sorted(disabled)))
    return where


def _visible_where(position: str) -> list[ColumnElement[bool]]:
    """Товар виден в ленте позиции: ACTIVE, магазин живой (CRM + env), размещение магазина
    подходит ленте, ветка товара (`attrs.branch`, дефолт по размещению) совпадает с лентой.

    Плюс наличие по фиду (M10) и свежесть (SZ-NULL): снятие уже переводит распроданное в
    SOLD_OUT, но ACTIVE ставят и пути CRM (решение по узлу, включение магазина) — `available`
    здесь держит распроданное вне ленты до ближайшего снятия. Пропавшая из фида карточка уходит
    из ленты после `shop_feed_hide_after_misses` пропусков, а не через двое суток на SOLD_OUT."""
    placements = _PLACEMENTS[position]
    branch_default = case(
        (ShopStore.placement == ShopPlacement.KIDS, literal("kids")), else_=literal("women")
    )
    branch = func.coalesce(ShopProduct.attrs["branch"].astext, branch_default)
    return [
        ShopProduct.status == ShopProductStatus.ACTIVE,
        *_on_sale_where(),
        *_store_live_where(),
        ShopStore.placement.in_(placements),
        branch == _BRANCH[position],
    ]


def _on_sale_where() -> list[ColumnElement[bool]]:
    """В продаже по фиду (M10) и не пропала из последнего снятия (SZ-NULL). Общее у ленты и сетки
    магазина: разъедутся — распроданное, убранное из колоды, всплывёт на экране магазина."""
    return [
        ShopProduct.available.is_(True),
        ShopProduct.missing_streak < get_settings().shop_feed_hide_after_misses,
    ]


def _store_live(store: ShopStore) -> bool:
    """То же правило для уже загруженной строки магазина (карточка товара, экран магазина).
    Держать его в паре с `_store_live_where` обязательно: разъедутся — товар невыпущенного
    магазина не появится в ленте, но откроется по прямой ссылке."""
    return (
        bool(store.ready_for_feed)
        and bool(store.enabled)
        and (store.connector_key.strip().lower() not in get_settings().shop_disabled_connector_keys)
    )


def _in_stock() -> ColumnElement[bool]:
    return or_(ShopSku.stock.is_(None), ShopSku.stock > 0)


def _filter_where(filters: FeedFilters) -> list[ColumnElement[bool]]:
    where: list[ColumnElement[bool]] = []
    if filters.categories:
        where.append(ShopProduct.category_key.in_(filters.categories))
    if filters.price_max is not None:
        where.append(ShopProduct.price <= filters.price_max)
    if filters.stores:
        where.append(ShopProduct.store_id.in_(filters.stores))
    if filters.sizes:
        where.append(_size_filter(filters.sizes))
    # Поиск: оси признаков по правилу ПО ОСИ (`shop_features`), остаток слов по GIN `search_tsv`.
    # Вызывающий обязан приджойнить `ShopProductFeatures` (`join_features`), когда
    # `filters.needs_features`.
    if filters.colors:
        where.append(shop_features.effective_color_sql().in_(filters.colors))
    if filters.print:
        if shop_attr_lexicon.PRINT_ANY in filters.print:
            where.append(shop_features.has_print_sql())
        else:
            where.append(shop_features.print_value_sql().in_(filters.print))
    for axis, values in (
        (shop_attr_lexicon.AXIS_FIT, filters.fit),
        (shop_attr_lexicon.AXIS_SILHOUETTE, filters.silhouette),
        (shop_attr_lexicon.AXIS_LENGTH, filters.length),
    ):
        if values:
            where.append(shop_features.axis_value_sql(axis).in_(values))
    if filters.q:
        # Запрос из одних стоп-слов даёт пустой tsquery (`numnode = 0`), и `@@` с ним ложь на
        # каждой строке; такой остаток ленту не режет (security 02.10, LOW-2).
        tsq = func.to_tsquery("russian", filters.q)
        where.append(or_(func.numnode(tsq) == 0, ShopProduct.search_tsv.op("@@")(tsq)))
    return where


# ── Стадии ослабления (вариант Б, 04-architecture.md §5) ─────────────────────────────────────
# Снимаются только мягкие оси: деталь → цвет → цена. Категория, размер и слова, которые человек
# набрал сам, не снимаются: без них это уже другой запрос.
_RELAX_ORDER: tuple[str, ...] = ("print", "fit", "silhouette", "length", "colors", "price")
_CHIP_FIELD: dict[str, str] = {"price": "price_max"}


def _relax_plan(filters: FeedFilters) -> list[str]:
    return [chip for chip in _RELAX_ORDER if _chip_active(filters, chip)]


def _only_chip(filters: FeedFilters, chip: str) -> FeedFilters:
    fld = _CHIP_FIELD.get(chip, chip)
    only: dict[str, Any] = {fld: getattr(filters, fld)}
    return dataclasses.replace(FeedFilters(), **only)


def _stage_scope(
    filters: FeedFilters, plan: Sequence[str], stage: int
) -> tuple[FeedFilters, list[ColumnElement[bool]]]:
    """Фильтры стадии и её дополнительное условие. Стадия k = скоуп без первых k чипов И НЕ
    k-й чип (NULL-безопасно через `coalesce(…, false)`): стадии дизъюнктны по построению, и
    отданное предыдущей стадии исключать не нужно."""
    eff = filters
    for chip in plan[:stage]:
        eff = dataclasses.replace(eff, **dict(_WITHOUT_CHIPS)[chip])
    where: list[ColumnElement[bool]] = []
    if stage > 0:
        conds = _filter_where(_only_chip(filters, plan[stage - 1]))
        where.append(not_(func.coalesce(and_(true(), *conds), false())))
    return eff, where


def _size_filter(sizes: Sequence[ItemSize]) -> ColumnElement[bool]:
    """«Есть мой размер» прячет только то, что ТОЧНО не подходит (D-162, владелец 28.09: «если
    магазин не отдаёт размеры и мы их не знаем — по умолчанию считаем, что они есть»).

    - `sizes_in_stock IS NULL` — про размеры данных нет (Love Republic, SELA, Ostin не отдают их
      вовсе, у сумок их нет по природе) → проходит. Прежний `&&` прятал такие товары целиком: кто
      выбирал размер, терял одежду трёх магазинов из шести, и лента становилась обувью Эконики
      (офлайн-симуляция 28.09);
    - `[]` — размеры есть, в наличии ни одного (SZ-NULL) → не проходит: тут мы знаем точно;
    - по каждой шкале, где человек выбрал размер: товар с размерами этой шкалы обязан иметь в
      наличии хоть один выбранный; размеров этой шкалы у товара нет — шкала его не касается
      (выбрала только одежду 44 — обувь остаётся). Так же шкалы разводит `shop_profile.terms`.

    По материализованной `sizes_in_stock` (`&&`), без коррелированного `EXISTS (… shop_skus)`
    (D-0.49: тот уводил ленту в seq scan)."""
    col = ShopProduct.sizes_in_stock
    chosen: dict[SizeScale, list[str]] = {}
    for z in sizes:
        for scale, members in SIZE_SCALE_MEMBERS.items():
            if z in members:
                chosen.setdefault(scale, []).append(z.value)
    per_scale = [
        or_(
            ~col.overlap([m.value for m in SIZE_SCALE_MEMBERS[scale]]),
            col.overlap(codes),
        )
        for scale, codes in sorted(chosen.items())
    ]
    return or_(col.is_(None), and_(func.cardinality(col) > 0, *per_scale))


def _user_exclusions(
    user_id: int,
    now: datetime,
    product_id: ColumnElement[Any] | None = None,
    *,
    keep_scrolled: bool = False,
) -> list[ColumnElement[bool]]:
    """Минус скрытые на срок (D-0.9) и уже сохранённые (сохранённое живёт во вкладке, в ленте ему
    делать нечего). `product_id` — колонка id снаружи окна (keyset-фолбэк, H1); по умолчанию
    `ShopProduct.id`. `keep_scrolled` — под поиском и фильтром пролистнутое не прячется (волна 2,
    5.1 п. 5): выдача по запросу не должна худеть от того, что она уже видела; крестик прячет
    всегда. Такие вещи идут в конце выдачи (`_scrolled_demote`)."""
    pid = product_id if product_id is not None else ShopProduct.id
    hidden = [
        ShopSwipeLeft.user_id == user_id,
        ShopSwipeLeft.product_id == pid,
        ShopSwipeLeft.until > now,
    ]
    if keep_scrolled:
        hidden.append(ShopSwipeLeft.gesture.is_distinct_from("scroll"))
    return [
        ~exists(select(ShopSwipeLeft.id).where(*hidden)),
        ~exists(
            select(ShopFavorite.id).where(
                ShopFavorite.user_id == user_id, ShopFavorite.product_id == pid
            )
        ),
    ]


#: Насколько опускается пролистнутое под поиском и фильтром: ниже любого настоящего скора.
_SCROLLED_DEMOTE = 100.0


def _scrolled_demote(user_id: int, now: datetime) -> ColumnElement[Any]:
    """Пролистнутое под поиском и фильтром (5.1 п. 5): после всего ещё не виденного, и среди
    пролистнутого — сначала давнее (`04-feed-vertical-signals.md` §3 п. 11). Слагаемое скора, а не
    отдельная сортировка: keyset-курсор и ярусы считаются по тому же скору и остаются верными."""
    scrolled_at = (
        select(ShopSwipeLeft.created_at)
        .where(
            ShopSwipeLeft.user_id == user_id,
            ShopSwipeLeft.product_id == ShopProduct.id,
            ShopSwipeLeft.until > now,
            ShopSwipeLeft.gesture == "scroll",
        )
        .scalar_subquery()
    )
    return case(
        (
            scrolled_at.is_not(None),
            -_SCROLLED_DEMOTE - extract("epoch", scrolled_at) / 1e10,
        ),
        else_=0.0,
    )


_Num = ColumnElement[Any] | InstrumentedAttribute[float]


def _lift_t(p: _Num, e_hat: _Num, n: _Num, s: Settings) -> ColumnElement[Any]:
    """H5: T(n)·clip(log2((p + m)/(ê + m)), ±1) — единая мера вкуса для атомика и магазина.

    Сумма «сердце +1 / скип −0,5», которую читали до 25.09, переворачивала вкус: при доле сердец
    ниже трети часто показанная категория уходила в минус (6 из 30 → −6), а ни разу не показанная
    стояла на нуле. Доля против личной базы этого не делает: категория на её обычном уровне даёт
    ≈0, редкая категория не прыгает в ±1 от одного решения (m), а мало решений — мало доверия T(n).
    """
    m = literal(s.taste_lift_m)
    lift = func.ln((p + m) / (e_hat + m)) / math.log(2.0)
    clipped = func.greatest(literal(-1.0), func.least(literal(1.0), lift))
    return n / (n + literal(s.taste_trust_k)) * clipped


def _season_weight(s: Settings, now: datetime) -> ColumnElement[Any]:
    """Вес среза по сезону (SEAS): свой сезон — 1 (и текущий заход, и прошлогодний: это и есть
    сезонная память); только что закончившийся заход теряет вес ЛИНЕЙНО за
    `shop_taste_season_blend_days`, а не скачком в ночь 1 декабря; остальные — `offseason_w`."""
    season, year = TasteSeason.of(now), TasteSeason.year_of(now)
    prev, prev_year = season.previous(year)
    off = s.shop_taste_offseason_w
    days = (now - season.start(year)).total_seconds() / 86_400.0
    blend = s.shop_taste_season_blend_days
    fade = max(0.0, 1.0 - days / blend) if blend > 0 else 0.0
    return case(
        (UserCategoryTaste.season == season, 1.0),
        (
            and_(UserCategoryTaste.season == prev, UserCategoryTaste.season_year == prev_year),
            off + (1.0 - off) * fade,
        ),
        else_=off,
    )


def _taste_subquery(
    user_id: int, s: Settings, now: datetime, *, lane: TasteLane = TasteLane.ADULT
) -> Subquery:
    """Вкус по атомику в [−1, 1] (H5): p, ê и n срезов линии `lane` суммируются с весом сезона
    (`_season_weight`), и уже из сумм берётся lift с доверием (`_lift_t`). Пусто у новичка → 0.

    Линия — по позиции ленты (K-LEAK): детская лента читает KIDS_SHOP, основная — ADULT, и сердца
    на детском не двигают взрослую выдачу мамы (и наоборот)."""
    w = _season_weight(s, now)
    agg = (
        select(
            UserCategoryTaste.category_key.label("category_key"),
            func.sum(UserCategoryTaste.p * w).label("p"),
            func.sum(UserCategoryTaste.e_hat * w).label("e_hat"),
            func.sum(UserCategoryTaste.n * w).label("n"),
        )
        .where(UserCategoryTaste.user_id == user_id, UserCategoryTaste.lane == lane)
        .group_by(UserCategoryTaste.category_key)
        .subquery("taste_raw")
    )
    t = _lift_t(agg.c.p, agg.c.e_hat, agg.c.n, s)
    return select(agg.c.category_key, t.label("t")).subquery("taste")


def _store_taste_subquery(
    user_id: int, s: Settings, *, lane: TasteLane = TasteLane.ADULT
) -> Subquery:
    """Вкус по магазину (D-0.49 фаза B, `user_store_taste`) в [−1, 1] — та же мера, что у атомика
    (`_lift_t`, H5): частый магазин больше не уходит в минус от одной частоты скипов. Сезона нет:
    любовь к магазину не сезонна. Линия — по позиции ленты (K-LEAK): сердца на детском Ostin не
    поднимают Ostin во взрослой ленте. Пусто у новичка → строки нет, `coalesce` у вызывающего
    даёт 0."""
    t = _lift_t(UserStoreTaste.p, UserStoreTaste.e_hat, UserStoreTaste.n, s)
    return (
        select(UserStoreTaste.store_id.label("store_id"), t.label("t"))
        .where(UserStoreTaste.user_id == user_id, UserStoreTaste.lane == lane)
        .subquery("store_taste")
    )


def _score_expr(
    s: Settings,
    anchor: datetime,
    taste_t: ColumnElement[Any] | None,
    *,
    w_fresh: float | None = None,
) -> ColumnElement[Any]:
    """Скор карточки — та же грамматика, что `feed_ranking.compute_feed_score`, но два слагаемых:
    вкус × w_taste и свежесть 2^(−age/halflife) × w_fresh (скидки магазина нет, владелец 25.09).
    Возраст — от `anchor` (время первой страницы), а не `now()`: иначе скор плыл бы между
    страницами и keyset терял карточки. `taste_t` = None — вкуса волны A нет (живой профиль Ф2b
    кладёт свою персональную часть сверху)."""
    age_sec = extract("epoch", literal(anchor, DateTime(timezone=True)) - ShopProduct.first_seen_at)
    age_h = age_sec / 3600.0
    fresh = func.power(2.0, -(func.greatest(age_h, 0.0) / s.shop_fresh_halflife_h))
    intrinsic = (s.shop_w_fresh if w_fresh is None else w_fresh) * fresh
    if taste_t is None:
        return intrinsic
    return s.shop_w_taste * func.coalesce(taste_t, 0.0) + intrinsic


# ── Исследование (21-feed-personalisation §2 п.4, построено 23.09; L12 — на каждой странице) ──


def _explore_positions(s: Settings, limit: int) -> list[int]:
    """ε-слоты страницы: позиции 5, 12, 19… (шаг ⌈1/ε⌉, старт step−2) — та же арифметика, что
    была у колоды Даром. С L12 (аудит 25.09) слоты есть на КАЖДОЙ странице режима
    множества, при странице 10 — одна карточка на страницу. Раньше подмес был только на первой, и
    длинная сессия после неё уходила в пузырь."""
    if s.shop_explore_epsilon <= 0 or limit < 2:
        return []
    step = max(math.ceil(1.0 / s.shop_explore_epsilon), 2)
    return [p for p in range(max(step - 2, 0), limit, step) if p < limit]


# Выбор магазинов ε-раунда: системный генератор, чтобы разведка не зависела от сида процесса.
_RNG = secrets.SystemRandom()


async def _explore_rows(
    session: AsyncSession,
    *,
    scope: Sequence[ColumnElement[bool]],
    taken_ids: Sequence[int],
    taken_categories: AbstractSet[str],
    n: int,
    pick_only: Sequence[ColumnElement[bool]] = (),
) -> tuple[list[Any], dict[int, float]]:
    """ε-кандидаты РАВНОМЕРНО ПО МАГАЗИНАМ (L12): сначала случайный магазин, потом случайный его
    товар. Равномерно по товарам значило бы «почти всегда Спортмастер»: его каталог в десятки раз
    больше, и разведка сводилась бы к одному магазину.

    Товар берётся из категорий, которых в ранжированной странице НЕТ (это и есть исследование —
    показать то, чего вкус сам бы не вытянул); нет таких — любой вне страницы. Раунд — два шага:
    магазины пула с числом товаров (`GROUP BY`, хэш-агрегат без сортировки), случайные k из них
    в Python, затем по одному случайному товару каждого (`ORDER BY random() LIMIT 1` — top-1 без
    полной сортировки). Окно `row_number() OVER (PARTITION BY store ORDER BY random())` по всему
    пулу сортировало каталог целиком и на КАЖДОЙ странице (L12) стоило ~15 мс на 40 тыс. товаров
    против ~8 мс здесь. Магазинов меньше слотов — следующий раунд без уже взятых.

    Второе значение — пропенсити каждого подмешанного товара для серверного лога выдачи (Ф1):
    P = (k/S)·(1/N_s) — выбран его магазин (k слотов раунда из S магазинов пула) и он сам (1 из
    N_s товаров магазина в пуле). S — из того же `GROUP BY`, N_s — окном в выборе товара.

    `pick_only` — условия только для выбора товара, не для счёта магазинов (волна 3: «не хочу»
    по признаку). В счёте они тянули бы джойн признаков на каждую строку пула (+7 мс на страницу,
    бенч 21.10). Пропенсити от этого не врёт: магазин выбирается равномерно из S, товар — из его
    N_s с учётом всех условий; магазин, где всё скрыто, просто ничего не даёт."""
    if n <= 0:
        return [], {}
    rows: list[Any] = []
    props: dict[int, float] = {}
    novel = bool(taken_categories)
    while len(rows) < n:
        excluded = sorted({*taken_ids, *(int(r.id) for r in rows)})
        where = list(scope)
        if excluded:
            where.append(ShopProduct.id != all_(literal(excluded, ARRAY(BigInteger))))
        if novel:
            where.append(
                or_(
                    ShopProduct.category_key.is_(None),
                    ShopProduct.category_key.not_in(sorted(taken_categories)),
                )
            )
        sizes = {
            int(sid): int(cnt)
            for sid, cnt in (
                await session.execute(
                    join_features(
                        select(ShopProduct.store_id, func.count())
                        .select_from(ShopProduct)
                        .join(ShopStore, ShopStore.id == ShopProduct.store_id)
                    )
                    .where(*where)
                    .group_by(ShopProduct.store_id)
                )
            ).all()
        }
        if not sizes:
            if novel:
                novel = False  # узкий фильтр, маленький каталог: любые вне страницы
                continue
            break
        k = n - len(rows)
        picked_stores = _RNG.sample(sorted(sizes), min(k, len(sizes)))
        got: list[Any] = []
        for sid in picked_stores:
            row = (
                await session.execute(
                    join_features(
                        select(
                            ShopProduct.id.label("id"),
                            ShopProduct.store_id.label("store_id"),
                            ShopProduct.category_key.label("category_key"),
                            func.count().over().label("pool_n"),
                        )
                        .select_from(ShopProduct)
                        .join(ShopStore, ShopStore.id == ShopProduct.store_id)
                    )
                    .where(*where, *pick_only, ShopProduct.store_id == sid)
                    .order_by(func.random())
                    .limit(1)
                )
            ).first()
            if row is None:  # каталог сменился между запросами (снятие фида) или всё скрыто
                continue
            props[int(row.id)] = len(picked_stores) / len(sizes) / max(int(row.pool_n), 1)
            got.append(row)
        if not got:
            break
        rows.extend(got)
    return rows, props


def smart_explore_slots(s: Settings, n_decisions: float, limit: int) -> list[int]:
    """Позиции разведочных слотов умной разведки: доля падает с числом решений человека,
    ε = min + (max − min)·k/(k + n); слоты разнесены по странице ровно."""
    if limit < 2:
        return []
    k = s.shop_smart_explore_half_n
    eps = s.shop_smart_explore_eps_min + (
        s.shop_smart_explore_eps_max - s.shop_smart_explore_eps_min
    ) * k / (k + max(n_decisions, 0.0))
    n = min(max(round(eps * limit), 1 if eps > 0 else 0), limit - 1)
    return [int((i + 0.5) * limit / n) for i in range(n)] if n > 0 else []


# Признаки, по которым меряется «человек этого ещё не видел» (вес — вес признака в профиле).
_NOVELTY_FEATURES: frozenset[str] = frozenset(
    {feed_profile.F_ATOM, feed_profile.F_STORE, feed_profile.F_PRICE, "color1", "style", "print"}
)


async def _smart_explore_rows(
    session: AsyncSession,
    s: Settings,
    prof: feed_profile.LiveProfile,
    *,
    scope: Sequence[ColumnElement[bool]],
    taken_ids: Sequence[int],
    n: int,
) -> list[Any]:
    """Самые информативные карточки из случайной выборки пула: новизна — сумма по признакам
    вещи веса признака / (1 + сколько человеку уже показано этого значения), плюс поправка на
    персональный скор (разведка не должна быть заведомо мимо). Выбор жадный: взятая карточка
    добавляет своим значениям показ, и следующая уходит в другую сторону."""
    if n <= 0:
        return []
    where = list(scope)
    if taken_ids:
        where.append(ShopProduct.id != all_(literal(sorted(taken_ids), ARRAY(BigInteger))))
    cand = (
        await session.execute(
            join_features(
                select(
                    ShopProduct.id.label("id"),
                    ShopProduct.store_id.label("store_id"),
                    ShopProduct.category_key.label("category_key"),
                )
                .select_from(ShopProduct)
                .join(ShopStore, ShopStore.id == ShopProduct.store_id)
            )
            .where(*where)
            .order_by(func.random())
            .limit(s.shop_smart_explore_sample)
        )
    ).all()
    if not cand:
        return []
    feats = await feed_profile.shop_features(
        session, [int(r.id) for r in cand] + list(taken_ids), s
    )
    seen: dict[tuple[str, str], float] = {}
    for key, cell in prof.long.items():
        if key[0] in _NOVELTY_FEATURES:
            seen[key] = cell[1] + cell[2]
    for i in taken_ids:  # то, что уже на этой странице, — тоже показано
        cf = feats.get(int(i))
        for key in cf.feats() if cf else ():
            seen[key] = seen.get(key, 0.0) + 1.0
    personal = feed_profile.score_many(
        prof, [feats[int(r.id)] for r in cand if int(r.id) in feats], seed=None
    ).scores
    cap = prof.cap or 40.0
    picked: list[Any] = []
    pool = [r for r in cand if int(r.id) in feats]
    while pool and len(picked) < n:
        best_i, best = 0, -math.inf
        for i, r in enumerate(pool):
            cf = feats[int(r.id)]
            novelty = sum(
                prof.weights.get(f, 0.0) / (1.0 + seen.get((f, v), 0.0))
                for f, v in cf.feats()
                if f in _NOVELTY_FEATURES
            )
            rel = (personal.get(int(r.id), 0.0) + cap) / (2 * cap)
            v = novelty + s.shop_smart_explore_relevance * rel * sum(prof.weights.values())
            if v > best:
                best, best_i = v, i
        r = pool.pop(best_i)
        picked.append(r)
        for key in feats[int(r.id)].feats():
            seen[key] = seen.get(key, 0.0) + 1.0
    return picked


def _insert_at[T](rows: Sequence[T], pins: Sequence[T], positions: Sequence[int]) -> list[T]:
    """Вставка по возрастающим абсолютным позициям: индексы
    5, 12, 19… получаются в итоге ровно такими."""
    out = list(rows)
    for pos, row in zip(positions, pins, strict=False):
        out.insert(min(pos, len(out)), row)
    return out


def _log_bubble(
    s: Settings, *, user_id: int, position: str, rows: Sequence[Any], explore: Sequence[int]
) -> None:
    """Монитор пузыря первой страницы: Herfindahl@20 по атомику и по магазину. Строка метрик
    пишется всегда (владелец сравнивает грепом, как у `feed-deck build:`), warning — только
    когда топ-20 действительно есть: на странице из трёх карточек H = 1.0 по арифметике.

    Namespace как у колоды: `shop-feed <слово>:` — метрики, `shop-feed:` — аварии."""
    top = list(rows)[:20]
    if not top:
        return

    def _h(key: Callable[[Any], str]) -> float:
        counts: dict[str, int] = {}
        for r in top:
            k = key(r)
            counts[k] = counts.get(k, 0) + 1
        return sum((n / len(top)) ** 2 for n in counts.values())

    h_cat = _h(lambda r: str(r.category_key or ""))
    h_store = _h(lambda r: str(r.store_id))
    _log.info(
        "shop-feed build: user=%s position=%s herfindahl20=%.3f store20=%.3f explore=%d page=%d",
        user_id,
        position,
        h_cat,
        h_store,
        len(explore),
        len(rows),
    )
    if h_cat > s.shop_bubble_alert and len(top) >= 20:
        _log.warning(
            "shop-feed: herfindahl20=%.3f > %.2f (user %s, position %s) — пузырь топ-20",
            h_cat,
            s.shop_bubble_alert,
            user_id,
            position,
        )


# ── Живой профиль в SQL (Ф2b, план ленты 25.09) ─────────────────────────────────────────────

# Словарь сырых значений `attrs->>'color'` каталога (сотня-другая строк) — кэш процесса: вклад
# цвета сравнивает колонку с готовым списком строк, и словарь прикладывается раз в 10 минут, а
# не на каждой странице (тот же приём, что у цвета гардероба в `shop_profile._build`).
_COLOR_VOCAB_TTL_SEC = 600.0
_color_vocab: tuple[float, tuple[str, ...]] | None = None


async def _color_vocabulary(session: AsyncSession) -> tuple[str, ...]:
    global _color_vocab
    hit = _color_vocab
    if hit is not None and time.monotonic() - hit[0] < _COLOR_VOCAB_TTL_SEC:
        return hit[1]
    vocab = tuple(
        str(v)
        for v in await session.scalars(
            select(func.distinct(ShopProduct.attrs["color"].astext)).where(
                ShopProduct.status == ShopProductStatus.ACTIVE
            )
        )
        if v
    )
    _color_vocab = (time.monotonic(), vocab)
    return vocab


def reset_live_caches() -> None:
    """Для тестов: словарь цвета живёт в процессе, а каталоги у тестов разные."""
    global _color_vocab
    _color_vocab = None


def _contributions(
    prof: feed_profile.LiveProfile, thompson: Mapping[str, float]
) -> dict[str, dict[str, float]]:
    """Вклад каждого значения признака в x = T(n)·Σ w_f·term + Thompson(атомик) — та же сумма, что
    у `feed_profile.score_many`, только разложенная по признакам, чтобы SQL сложил её по колонкам
    товара. Нулевые вклады не едут: у товара без ключа в словаре слагаемое — 0 по `coalesce`."""
    out: dict[str, dict[str, float]] = {}
    for (f, v), term in prof.terms.items():
        w = prof.weights.get(f)
        if not w:
            continue
        c = prof.trust * w * term
        if c:
            out.setdefault(f, {})[v] = c
    atoms = out.setdefault(feed_profile.F_ATOM, {})
    for atom, bonus in thompson.items():
        if bonus:
            atoms[atom] = atoms.get(atom, 0.0) + bonus
    return out


def _json_lookup(table: Mapping[str, float], key: Any) -> ColumnElement[Any] | None:
    """Вклад по значению колонки из словаря-параметра: `($1::jsonb ->> key)::float8`. Не джойн с
    таблицей из массивов: у неё нет статистики, и планировщик на каталоге в 10 тыс. строк уходил
    во вложенные циклы (замер 25.09: +80 мс на страницу); поиск ключа в jsonb — микросекунды на
    строку и никакого выбора плана."""
    if not table:
        return None
    # Параметр сразу типа jsonb: разбирается один раз при бинде. `CAST(текст AS jsonb)` в
    # generic-плане prepared statement разбирал JSON заново на каждой строке (+20 мс на 10 тыс.).
    blob = literal(dict(table), JSONB)
    return func.coalesce(cast(blob.op("->>")(key), Float), 0.0)


def _band_expr(contrib: Mapping[str, float]) -> ColumnElement[Any] | None:
    """Вклад ценовой полосы — CASE по `price` с теми же границами, что `price_band` (полос семь,
    словарь не нужен). Цены нет — полосы нет, вклад 0."""
    if not contrib:
        return None
    price = ShopProduct.price
    whens: list[tuple[ColumnElement[bool], float]] = [(or_(price.is_(None), price <= 0), 0.0)]
    for i, edge in enumerate(PRICE_BAND_EDGES):
        whens.append((price < edge, contrib.get(str(i), 0.0)))
    return case(*whens, else_=contrib.get(str(len(PRICE_BAND_EDGES)), 0.0))


def _thompson_seed(cur: _FeedCursor, *, keyset: bool) -> int:
    """Сид Thompson страницы. В режиме множества он свой у каждой страницы: разведка
    переигрывается на каждом курсоре. В фолбэке один на сессию: keyset требует одинакового скора
    на всех страницах."""
    tag = f"{cur.session or ''}:{cur.anchor.isoformat()}"
    if not keyset:
        tag += f":{cur.page}"
    return int(hashlib.sha256(tag.encode()).hexdigest()[:12], 16)


@dataclass(frozen=True)
class LiveTerms:
    """SQL-слагаемое живого профиля. `needs_features` — выражение читает `shop_product_features`,
    и запрос должен сделать LEFT JOIN по `product_id` (только при цвете в скоре, Ф4)."""

    expr: ColumnElement[Any]
    needs_features: bool


def join_features(stmt: Select[Any]) -> Select[Any]:
    return stmt.outerjoin(ShopProductFeatures, ShopProductFeatures.product_id == ShopProduct.id)


async def _live_terms(
    session: AsyncSession, prof: feed_profile.LiveProfile, *, seed: int
) -> LiveTerms:
    """Живой профиль → SQL-слагаемое cap·tanh(x/cap) по колонкам товара — та же персональная
    часть, что `feed_profile.score_many` по `shop_features`:

    - атомик (`category_key`) и его группа: группа — функция атомика (`Category.group_key`), так
      что её вклад складывается в словарь атомиков, и джойн `Category` не нужен;
    - магазин (`store_id`), ценовая полоса (CASE по `price`), цвет (при FEED_ATTR_FEATURES) —
      по правилу источников `shop_features.score_color`, см. `_color_term`;
    - Thompson — по всем атомикам справочника: неизвестный атомик получает свой сэмпл широкой
      Beta, это разведка пропорционально неопределённости.

    Выключенный профиль → 0 (как `score_many` без профиля)."""
    if not prof.enabled:
        return LiveTerms(literal(0.0), needs_features=False)
    groups = await feed_profile.category_groups(session)
    atoms = [feed_profile.CandidateFeatures(id=i, group=None, atom=a) for i, a in enumerate(groups)]
    thompson = feed_profile.score_many(prof, atoms, seed=seed).thompson
    contrib = _contributions(prof, thompson)
    by_atom = dict(contrib.get(feed_profile.F_ATOM, {}))
    by_group = contrib.get(feed_profile.F_GROUP, {})
    if by_group:
        for atom, grp in groups.items():
            if by_group.get(grp):
                by_atom[atom] = by_atom.get(atom, 0.0) + by_group[grp]
    parts = [
        _json_lookup(by_atom, ShopProduct.category_key),
        _json_lookup(contrib.get(feed_profile.F_STORE, {}), cast(ShopProduct.store_id, String)),
        _band_expr(contrib.get(feed_profile.F_PRICE, {})),
    ]
    colors = contrib.get("color1")
    color = await _color_term(session, colors) if colors else None
    parts.append(color)
    attrs = _attr_terms(contrib)
    parts.append(attrs)
    gender = _kid_gender_term(contrib)
    parts.append(gender)
    parts.append(_kid_size_term(contrib))
    x: ColumnElement[Any] = literal(0.0)
    for part in parts:
        if part is not None:
            x = x + part
    return LiveTerms(
        prof.cap * func.tanh(x / prof.cap),
        needs_features=color is not None or attrs is not None or gender is not None,
    )


def _kid_gender_term(contrib: Mapping[str, Mapping[str, float]]) -> ColumnElement[Any] | None:
    """Ф6: пол ребёнка — то же правило, что `feed_profile.shop_gender`: уверенный ответ Sonnet (не
    UNCLEAR), иначе сегмент фида."""
    table = contrib.get(feed_profile.F_KID_GENDER)
    if not table:
        return None
    f = ShopProductFeatures
    genders = sorted(feed_profile.KID_GENDERS)
    gender = case(
        (
            and_(
                f.source == SOURCE_SONNET,
                f.attrs_confidence >= shop_features.SCORE_MIN_CONFIDENCE,
                f.kids_gender.in_(genders),
            ),
            f.kids_gender,
        ),
        (f.feed_gender.in_(genders), f.feed_gender),
        else_=None,
    )
    return _json_lookup(table, gender)


def _kid_size_term(contrib: Mapping[str, Mapping[str, float]]) -> ColumnElement[Any] | None:
    """Ф6: размер ребёнка — лучший вклад среди детских размеров в наличии (как
    `feed_profile._feature_parts`): у товара их много, и сумма поднимала бы широкую сетку."""
    table = contrib.get(feed_profile.F_KID_SIZE)
    if not table:
        return None
    blob = literal(dict(table), JSONB)
    keys = literal(sorted(table), ARRAY(String))
    z = func.unnest(ShopProduct.sizes_in_stock).table_valued("v").render_derived()
    best = (
        select(func.max(func.coalesce(cast(blob.op("->>")(z.c.v), Float), 0.0)))
        .select_from(z)
        .where(cast(z.c.v, String).like("KIDS\\_%"))
        .scalar_subquery()
    )
    # Подзапрос по unnest — только у товаров, где есть хоть один размер из профиля (`&&` по GIN):
    # у остальных вклад и так 0, а SubPlan на каждой строке каталога стоил ~1,3 мкс (гейт D, L-1).
    return case((ShopProduct.sizes_in_stock.overlap(keys), func.coalesce(best, 0.0)), else_=0.0)


def _attr_terms(contrib: Mapping[str, Mapping[str, float]]) -> ColumnElement[Any] | None:
    """Ф4: второй цвет, принт, стиль (первый тег) и силуэт — только из ответа Sonnet с
    уверенностью блока ≥ порога, как `feed_profile._attrs_of` для кандидатов. У фида этих
    атрибутов нет, у товара без строки признаков — 0."""
    f = ShopProductFeatures
    cols: dict[str, Any] = {
        "color2": f.color_secondary,
        "print": f.print,
        "style": f.style_tags[1],
        "silhouette": f.silhouette,
    }
    x: ColumnElement[Any] | None = None
    for feat, col in cols.items():
        part = _json_lookup(contrib.get(feat, {}), col)
        if part is not None:
            x = part if x is None else x + part
    if x is None:
        return None
    return case(
        (
            and_(
                f.source == SOURCE_SONNET,
                f.attrs_confidence >= shop_features.SCORE_MIN_CONFIDENCE,
            ),
            x,
        ),
        else_=0.0,
    )


async def _color_term(
    session: AsyncSession, colors: Mapping[str, float]
) -> ColumnElement[Any] | None:
    """Вклад цвета — то же правило, что `shop_features.score_color` (гейт 25.09: скор читал слово
    фида, а профиль учился на Sonnet). Над LEFT JOIN `shop_product_features`:

    - строка Sonnet → `color_primary` при `color_confidence` ≥ порога, иначе 0 (Sonnet вытесняет
      фид, даже когда цвета не разглядел);
    - строка фида → `feed_color` × `SHOP_COLOR_FEED_WEIGHT`, если запасной путь включён и его
      доверие проходит порог;
    - строки нет (карточка не пережила снятия после выката) → слово фида через словарь семей, с
      тем же множителем."""
    s = get_settings()
    f = ShopProductFeatures
    sonnet = case(
        (
            f.color_confidence >= shop_features.SCORE_MIN_CONFIDENCE,
            _json_lookup(colors, f.color_primary),
        ),
        else_=0.0,
    )
    feed: ColumnElement[Any] = literal(0.0)
    no_row: ColumnElement[Any] = literal(0.0)
    if (
        s.shop_color_feed_fallback
        and s.shop_color_feed_confidence >= shop_features.SCORE_MIN_CONFIDENCE
        and s.shop_color_feed_weight > 0
    ):
        fw = literal(s.shop_color_feed_weight)
        feed_part = _json_lookup(colors, f.feed_color)
        if feed_part is not None:
            feed = fw * feed_part
        by_raw = {
            raw: colors[fam]
            for raw in await _color_vocabulary(session)
            if (fam := shop_color_map.color_family(raw)) is not None and fam in colors
        }
        raw_part = _json_lookup(by_raw, ShopProduct.attrs["color"].astext)
        if raw_part is not None:
            no_row = fw * raw_part
    return case(
        (f.source == SOURCE_SONNET, sonnet),
        (f.product_id.is_(None), no_row),
        else_=feed,
    )


def _soft_pick(rows: Sequence[Any], n: int, *, page: int, s: Settings) -> list[Any]:
    """Ф5, мягкая квота: `n` карточек из топа по скору (`rows` — по убыванию), жадно по скору
    минус штраф за каждую уже взятую карточку того же магазина; магазин — не больше
    `shop_store_page_share` страницы. Кандидаты исчерпались, а место есть (весь остаток — из
    магазинов на потолке) — добираем по скору: «не скрывать, а сортировать»."""
    cap = max(1, int(s.shop_store_page_share * page))
    pen = s.shop_store_repeat_penalty
    pool = list(rows)
    out: list[Any] = []
    counts: dict[int, int] = {}
    while pool and len(out) < n:
        best_i = -1
        best = -math.inf
        for i, r in enumerate(pool):
            c = counts.get(int(r.store_id), 0)
            if c >= cap:
                continue
            v = float(r.score) - pen * c
            if v > best:
                best, best_i = v, i
        r = pool.pop(max(best_i, 0))
        out.append(r)
        counts[int(r.store_id)] = counts.get(int(r.store_id), 0) + 1
    return out


def _spread_store_runs[T](rows: Sequence[T], run_max: int, store_of: Callable[[T], int]) -> list[T]:
    """Переставить страницу так, чтобы из одного магазина шло не больше `run_max` подряд, сохраняя
    ранговый порядок где можно.

    На каждом шаге берётся лучшая по рангу карточка, которая (а) не продлевает серию сверх
    `run_max` и (б) оставляет остаток РАЗМЕЩАЕМЫМ. Проверка (б) — классическая для «не больше k
    одинаковых подряд»: у самого частого магазина осталось M карточек, у остальных S; M
    укладывается в k·(S+1) блоков, а если серия на хвосте — его же, то первый блок короче на
    длину серии. Без (б) простая жадность растрачивала разделители (ставила B B B подряд рано и
    упиралась в хвост из одних A). Если ничего не подходит — ставим первую по рангу, что не рвёт
    серию, а если и такой нет (страница из одного магазина — больше показать нечего), хвост
    остаётся серией: «не скрывать, а сортировать». O(n²) при n ≤ 50."""
    remaining = list(rows)
    counts: dict[int, int] = {}
    for r in rows:
        counts[store_of(r)] = counts.get(store_of(r), 0) + 1
    out: list[T] = []
    run_store: int | None = None
    run_len = 0

    def feasible(store_id: int, new_run: int) -> bool:
        if not counts:
            return True
        top_store, top = max(counts.items(), key=lambda kv: kv[1])
        others = sum(counts.values()) - top
        cap = run_max * (others + 1)
        if top_store == store_id:
            cap -= new_run
        return top <= cap

    while remaining:
        chosen: int | None = None
        fallback: int | None = None
        for i, r in enumerate(remaining):
            st = store_of(r)
            new_run = run_len + 1 if st == run_store else 1
            if new_run > run_max:
                continue
            if fallback is None:
                fallback = i
            counts[st] -= 1
            if counts[st] == 0:
                del counts[st]
            ok = feasible(st, new_run)
            counts[st] = counts.get(st, 0) + 1
            if ok:
                chosen = i
                break
        if chosen is None:
            chosen = fallback if fallback is not None else 0
        r = remaining.pop(chosen)
        st = store_of(r)
        counts[st] -= 1
        if counts[st] == 0:
            del counts[st]
        run_len = run_len + 1 if st == run_store else 1
        run_store = st
        out.append(r)
    return out


# ── Гидратация карточек ─────────────────────────────────────────────────────────────────────


@dataclass
class _Hydrated:
    products: dict[int, ShopProduct] = field(default_factory=dict)
    stores: dict[int, ShopStore] = field(default_factory=dict)
    skus: dict[int, list[ShopSku]] = field(default_factory=dict)
    # category_key → group_key (D-44): карточка гейтит «Try on» по тип-группе, как вещь.
    groups: dict[str, str] = field(default_factory=dict)


async def _hydrate(session: AsyncSession, ids: Sequence[int]) -> _Hydrated:
    """Товары + магазины + SKU для набора id — три запроса на страницу, не по одному на карточку."""
    h = _Hydrated()
    if not ids:
        return h
    rows = (
        await session.execute(
            select(ShopProduct, ShopStore)
            .join(ShopStore, ShopStore.id == ShopProduct.store_id)
            .where(ShopProduct.id.in_(list(ids)))
        )
    ).all()
    for prod, st in rows:
        h.products[prod.id] = prod
        h.stores[st.id] = st
    skus = await session.scalars(
        select(ShopSku).where(ShopSku.product_id.in_(list(ids))).order_by(ShopSku.id)
    )
    for sku in skus:
        h.skus.setdefault(sku.product_id, []).append(sku)
    keys = {p.category_key for p in h.products.values() if p.category_key}
    if keys:
        cats = await session.execute(
            select(Category.key, Category.group_key).where(Category.key.in_(list(keys)))
        )
        h.groups = {k: g for k, g in cats.all()}
    return h


def _picture_meta(storage: StorageProvider, prod: ShopProduct) -> list[ShopPictureRead]:
    """`shop_products.pictures` хранит либо строку-оригинал (до `shop_media`), либо словарь
    `{src, preview_key, band_key, blurhash, w, h}` после обработки (см. `shop_media`). Порядок
    показа — от нейронки, если её перестановка применима (D-0.46, `shop_frames.ordered_pictures`),
    иначе порядок магазина."""
    out: list[ShopPictureRead] = []
    # 23.09: кроп по рамке вещи и отметка кадра для шкафа — из того же разбора (D-0.46). Без
    # разбора обе функции отвечают «ничего» за словарный lookup, лента их цены не замечает.
    wardrobe = shop_frames.wardrobe_frame(prod)
    pad = get_settings().shop_frames_crop_pad

    def _extras(src: str | None) -> dict[str, Any]:
        # Кроп один на товар (владелец 23.09): только на кадре, который уедет в шкаф, — он же
        # идёт в пэкшот и в примерку. Рамки остальных кадров лежат в `frame_analysis`, наружу
        # не отдаются.
        is_wardrobe = wardrobe is not None and src == wardrobe.src
        crop = (
            shop_frames.crop_fraction(wardrobe.box, pad=pad)
            if is_wardrobe and wardrobe is not None and wardrobe.box is not None
            else None
        )
        return {
            "crop": [round(x, 4) for x in crop] if crop is not None else None,
            "wardrobe": is_wardrobe,
        }

    for p in ordered_pictures(prod):
        if isinstance(p, dict):
            preview = p.get("preview_key") or p.get("src")
            if not preview:
                continue
            band = p.get("band_key")
            out.append(
                ShopPictureRead(
                    url=storage.url(str(preview)),
                    band_url=storage.url(str(band)) if band else None,
                    blurhash=p.get("blurhash"),
                    w=p.get("w"),
                    h=p.get("h"),
                    band_h=p.get("band_h"),
                    **_extras(p.get("src")),
                )
            )
        elif p:
            out.append(ShopPictureRead(url=storage.url(str(p)), **_extras(str(p))))
    return out


async def in_wardrobe_ids(
    session: AsyncSession, *, user_id: int, product_ids: Sequence[int], mine_only: bool = True
) -> set[int]:
    """Какие из этих товаров уже лежат в шкафу человека — ОДИН запрос на страницу (22.09).

    Гейт мастер-флагом здесь, а не у каждого вызова: при выключенном `WARDROBE_ENABLED` весь
    роутер `/wardrobe` отвечает 404, кнопки «В гардероб» на клиенте нет, и ответ заведомо пуст —
    платить за него запросом на каждой странице ленты не за что (тот же приём, что в
    `favorite_service.list_favorites`).
    """
    if not get_settings().wardrobe_enabled:
        return set()
    return await wardrobe_service.shop_products_in_wardrobe(
        session, user_id=user_id, product_ids=product_ids, mine_only=mine_only
    )


def product_branch(prod: ShopProduct, st: ShopStore) -> str:
    """Ветка товара (`women` / `kids`): `attrs.branch`, иначе по размещению магазина. То же
    правило, что SQL-выражение в `_visible_where`, только на объекте."""
    raw = (prod.attrs or {}).get("branch")
    if isinstance(raw, str) and raw:
        return raw
    return "kids" if st.placement == ShopPlacement.KIDS else "women"


def tryon_available(prod: ShopProduct, st: ShopStore, group_key: str | None) -> bool:
    """Можно ли примерить товар из ленты (05.10). Один гейт на двоих: по нему карточка решает,
    рисовать ли пилюлю «Try on», и по нему же `POST /tryon` принимает товар (`tryon_target`),
    поэтому пилюля не обещает того, в чём сервер откажет.

    Группа — те же примеряемые, что у вещи Даром (D-57). Детская ветка не примеряется: люди у нас
    взрослые (product-гейт 05.10). Кадр — `shop_frames.tryon_frame`: если нейронка разобрала
    кадры и ни один не годится, примерки нет.
    """
    return (
        prod.status == ShopProductStatus.ACTIVE
        and group_key in TRYON_FIT_GROUPS
        and product_branch(prod, st) != "kids"
        and shop_frames.tryon_frame(prod) is not None
    )


def _card(
    storage: StorageProvider,
    prod: ShopProduct,
    st: ShopStore,
    skus: Sequence[ShopSku],
    group_key: str | None = None,
    in_wardrobe: bool = False,
) -> ShopProductCard:
    meta = _picture_meta(storage, prod)
    pictures = [m.url for m in meta]
    sizes_in_stock: list[str] = []
    # M10: снятый фидом размер лежит с `stock = 0` (колонки `available` у SKU нет), а у
    # распроданной карточки в наличии нет ни одного размера: ни у снятой фидом
    # (`available = false`), ни у ушедшей из фида (SOLD_OUT по пропускам, `available` там прежний).
    if prod.has_sizes and prod.available and prod.status != ShopProductStatus.SOLD_OUT:
        seen: set[str] = set()
        for sku in skus:
            if (sku.stock is None or sku.stock > 0) and sku.size_label not in seen:
                seen.add(sku.size_label)
                sizes_in_stock.append(sku.size_label)
    return ShopProductCard(
        id=prod.id,
        title=prod.title,
        price=prod.price,
        pictures=pictures,
        pictures_meta=meta,
        band_blur_url=(meta[0].band_url if meta and meta[0].band_url else None)
        or (storage.url(prod.picture_blur) if prod.picture_blur else None),
        store=ShopStoreBrief(
            id=st.id,
            name=brand_name(st.connector_key, st.name),
        ),
        has_sizes=prod.has_sizes,
        sizes_in_stock=sizes_in_stock,
        photo_count=len(pictures),
        status=prod.status,
        group_key=group_key,
        in_wardrobe=in_wardrobe,
        tryon_available=tryon_available(prod, st, group_key),
    )


def cards_for(
    storage: StorageProvider,
    h: _Hydrated,
    ids: Sequence[int],
    in_wardrobe: AbstractSet[int] = frozenset(),
) -> list[ShopProductCard]:
    out: list[ShopProductCard] = []
    for pid in ids:
        product = h.products.get(pid)
        if product is None:
            continue
        out.append(
            _card(
                storage,
                product,
                h.stores[product.store_id],
                h.skus.get(pid, ()),
                h.groups.get(product.category_key or ""),
                pid in in_wardrobe,
            )
        )
    return out


# ── Лента ───────────────────────────────────────────────────────────────────────────────────


async def feed(
    session: AsyncSession,
    *,
    user_id: int,
    position: Position,
    cursor: str | None,
    limit: int,
    filters: FeedFilters,
    storage: StorageProvider,
    session_id: str | None,
    # Стадии ослабления (вариант Б) просит само приложение параметром `stages` (гейты 04.10,
    # блокер B1): сборки до поиска `boundary` не читают, и без параметра колода кончается на
    # точном скоупе, как раньше.
    stages: bool = False,
    # Valkey: множество отданного (H1), кэш профиля, память шторки. None (тесты, вызовы без
    # роутера) — keyset-фолбэк с первой страницы.
    redis: Redis | None = None,
    # Служебный аккаунт (модератор) — вне эксперимента холдаута (серверный лог выдачи).
    service_account: bool = False,
    # Волна 3 (4.3): лупа стиль-профиля (`style_service.lens_for`), её знак и режим «В твоём
    # направлении». Без них — прежняя сборка.
    style_lens: Mapping[str, Any] | None = None,
    sign_key: str | None = None,
    style_focus: bool = False,
    sign_focus: bool = False,
) -> ShopFeedPage:
    """Колода Shop: лучшие по `(ярус, скор, id)` минус отданное в этой сессии (H1), квота на
    магазин, минус скрытые и сохранённые; без Valkey — keyset с якорем времени в курсоре. На
    первой странице пишет `shop_feed_loaded` (в транзакцию вызывающего; коммит — за роутером)."""
    s = get_settings()
    now = datetime.now(UTC)
    # Страница 10 (план ленты 25.09, «Страница 10 без OTA»): чем короче страница, тем раньше
    # следующая учитывает свайпы этой. Клиент Shop считает ленту законченной только по
    # `next_cursor = null`, поэтому старые линии, просящие 20, листают дальше без «конца ленты».
    if s.shop_live_page_size > 0:
        limit = min(limit, s.shop_live_page_size)
    # Пустая строка — тоже первая страница: httpx и часть клиентов шлют `cursor=` вместо пропуска.
    first_page = not cursor
    if not cursor:
        cur = _FeedCursor(anchor=now, session=secrets.token_hex(8))
        keyset = not await _valkey_alive(redis)
    else:
        cur = _FeedCursor.parse(cursor)
        keyset = cur.keyset
    served_key = _served_key(user_id, position, cur.session) if cur.session else None
    served: set[int] = set()
    if not first_page and not keyset and served_key is not None:
        got = await _served_read(redis, s, served_key, before_page=cur.page)
        if got is None:
            keyset = True
        else:
            served = got

    lane = TasteLane.for_position(position)
    variant = feed_log.variant_for(user_id, lane=lane, service=service_account, s=s)
    # Ф2b: персональная часть — живой профиль линии позиции (детская лента — KIDS_SHOP, K-LEAK).
    # Режим множества читает профиль на сейчас: границы нет, и страница N+1 видит свайпы страницы
    # N. Фолбэку нужен один и тот же скор на всех страницах — профиль заморожен на якорь.
    live = feed_log.uses_live_profile(variant, s)
    prof: feed_profile.LiveProfile | None = None
    shadow = s.shop_profile_v2 == "shadow" and s.feed_signals_enabled
    if live or shadow:
        t0 = time.perf_counter()
        try:
            # Savepoint: ошибка базы в профиле откатывает только его — без этого транзакция
            # запроса осталась бы прерванной, и следующий SELECT страницы упал бы всё равно.
            async with session.begin_nested():
                prof = await feed_profile.live_profile(
                    session,
                    redis,
                    s,
                    user_id=user_id,
                    lane=lane,
                    now=cur.anchor if keyset else now,
                    until=cur.anchor if keyset else None,
                )
        except Exception:  # noqa: BLE001 — профиль не важнее страницы (security-гейт D, M-1)
            # Страница уходит по формуле волны A, и лог выдачи пишет её же, а не v2: строки
            # решений не должны числиться за формулой, которой страница не собиралась.
            _log.warning("shop-feed: live profile failed (user %s)", user_id, exc_info=True)
            prof = None
            live = False
            shadow = False
        # Метрика сборки профиля — на первой странице (как `shop-feed build:`), на остальных
        # только медленная: строка на каждую страницу каждого человека забила бы лог.
        ms = (time.perf_counter() - t0) * 1000.0
        if prof is not None and (first_page or ms > s.shop_profile_slow_ms):
            _log.log(
                logging.INFO if ms <= s.shop_profile_slow_ms else logging.WARNING,
                "shop-feed profile: user=%s lane=%s mode=%s decisions=%.1f ms=%.1f",
                user_id,
                lane.value,
                "live" if live else "shadow",
                prof.n_lane,
                ms,
            )

    taste: Subquery | None = None
    store_taste: Subquery | None = None
    live_terms: LiveTerms | None = None
    # Ф5: мягкая квота на магазин вместо ярусов — только живой профиль в режиме множества.
    soft = s.shop_soft_quota and live and prof is not None and not keyset
    if live and prof is not None:
        # Вкус волны A (`user_category_taste` / `user_store_taste`) в скор не входит: атомик,
        # группа и магазин уже есть в живом профиле, второй раз их считать — двойной вес.
        live_terms = await _live_terms(session, prof, seed=_thompson_seed(cur, keyset=keyset))
        score = (
            _score_expr(s, cur.anchor, None, w_fresh=s.shop_live_w_fresh if soft else None)
            + live_terms.expr
        )
    else:
        # Прежний путь (флаг off/shadow, холдаут v1, выключен мастер-флаг): вкус по атомику из
        # ночного среза (H5). Персонализация всегда включена (владелец 23.09, D-0.49): выключателя
        # «не подстраивать магазины» нет, прекратить обработку можно только удалением аккаунта.
        taste = _taste_subquery(user_id, s, cur.anchor, lane=lane)
        score = _score_expr(s, cur.anchor, taste.c.t)
        # Фаза B (D-0.49, §3а.1): вкус по магазину — малым весом (`shop_w_store`) и ВНУТРИ яруса:
        # ярус ниже считается от этого же скора, а квота «не больше N подряд от магазина»
        # остаётся жёстким пределом. Outer join по `store_id` — ниже, у `base`.
        store_taste = _store_taste_subquery(user_id, s, lane=lane)
        score = score + s.shop_w_store * func.coalesce(store_taste.c.t, 0.0)
    # Персональные блоки (выше и профиль ниже) входят ДО ярусов: ярус магазина считается от
    # персонального скора (§3а).
    # Фаза C (D-0.49, `shop_profile`): шторка первой страницы запоминается ДО сборки профиля —
    # выбранный чип должен сказаться на этом же запросе, а не через TTL кэша.
    if first_page:
        await shop_profile.remember_filters(
            redis, s, user_id=user_id, position=position, filters=filters
        )
    profile = (
        await shop_profile.load_frozen(
            session, s, user_id=user_id, position=position, as_of=cur.anchor
        )
        if keyset
        else await shop_profile.load(session, redis, s, user_id=user_id, position=position)
    )
    # Ф4: при живом профиле с атрибутами цвет — общий признак вкуса (учится на сердцах, скипах,
    # шкафе из ленты); палитра шкафа («цвет шкафа от 5 вещей») дала бы его второй раз. Пока
    # цветовых предпочтений в профиле нет (холодный старт), палитра шкафа остаётся: свои
    # сфотографированные вещи событиями профиля не являются (гейт tester D, находка 3).
    live_color = (
        live_terms is not None
        and s.shop_attr_features
        and prof is not None
        and any(k[0] == "color1" for k in prof.terms)
    )
    for term in shop_profile.terms(s, profile, live_color=live_color):
        score = score + term
    # Волна 3: стиль-профиль и знак — своим слагаемым вне доверия вкуса (`style_feed`).
    style = style_feed.NONE
    if style_lens or sign_key:
        style = style_feed.build(
            s,
            style_lens,
            sign_key,
            n_decisions=prof.n_lane if prof is not None else 0.0,
            atom_groups=await feed_profile.category_groups(session),
            focus=style_focus,
            sign_focus=sign_focus,
        )
    # В обычной ленте (мягкая квота, режим множества) слагаемое стиля считается не по всему
    # каталогу, а по пулу лучших по основному скору (`style_feed_pool`, бенч 21.10): см. ниже.
    style_late = (
        style.score is not None
        and soft
        and not style_focus
        and not sign_focus
        and s.style_feed_pool > 0
    )
    if style.score is not None and not style_late:
        score = score + style.score
    # Под поиском и фильтром пролистнутое не прячется, а идёт после ещё не виденного (волна 2).
    keep_scrolled = filters.active
    if keep_scrolled:
        score = score + _scrolled_demote(user_id, now)
    # Ярус: номер карточки в своём магазине по скору / N. В мягкой квоте яруса нет (0) — и
    # оконной функции по всему каталогу тоже, разводку делает `_soft_pick`.
    tier: ColumnElement[Any] = (
        literal(0)
        if soft
        else (
            func.row_number().over(
                partition_by=ShopProduct.store_id,
                order_by=(score.desc(), ShopProduct.id.desc()),
            )
            - 1
        )
        // s.shop_store_run_max
    )
    base = (
        select(
            ShopProduct.id.label("id"),
            ShopProduct.store_id.label("store_id"),
            ShopProduct.category_key.label("category_key"),
            score.label("score"),
            tier.label("tier"),
        )
        .select_from(ShopProduct)
        .join(ShopStore, ShopStore.id == ShopProduct.store_id)
    )
    if (
        (live_terms is not None and live_terms.needs_features)
        or filters.needs_features
        or bool(style.exclude)
        or (style.score is not None and not style_late)
    ):
        base = join_features(base)
    if taste is not None:
        base = base.outerjoin(taste, taste.c.category_key == ShopProduct.category_key)
    if store_taste is not None:
        base = base.outerjoin(store_taste, store_taste.c.store_id == ShopProduct.store_id)
    if shop_profile.needs_category(profile):
        # Группа товара нужна комплементарности (фаза C).
        base = base.outerjoin(Category, Category.key == ShopProduct.category_key)
    # Поиск (02.10): стадия ослабления из курсора; чужая стадия — битый курсор. Без параметра
    # `stages` (приложение до поиска) плана нет вовсе: точный скоуп и конец колоды.
    plan = _relax_plan(filters) if stages else []
    if cur.stage > len(plan):
        raise _bad_cursor()
    eff_filters, stage_where = _stage_scope(filters, plan, cur.stage)
    # «Не хочу» по уверенному признаку — свойство каталога для неё, как фильтр: и колоде, и ε.
    catalog = [
        *_visible_where(position),
        *_filter_where(eff_filters),
        *stage_where,
        *style.exclude,
    ]
    # Что человек видеть не должен: ε-подмесу нужен тот же отбор, что ленте.
    exclusions = _user_exclusions(user_id, now, keep_scrolled=keep_scrolled)
    visible = [*catalog, *exclusions]
    outer: list[ColumnElement[bool]] = []
    explore_scope: list[ColumnElement[bool]] = list(visible)
    if keyset:
        # Фолбэк (H1): ярус по каталогу БЕЗ исключений человека — свайп между страницами ярусы не
        # сдвигает, граница курсора остаётся верной. Скрытое, сохранённое и подмешанное на первой
        # странице отсекаются снаружи окна.
        cand = base.where(*catalog).cte("shop_cand")
        outer.extend(_user_exclusions(user_id, now, cand.c.id, keep_scrolled=keep_scrolled))
        if cur.exclude:
            outer.append(cand.c.id.not_in(cur.exclude))
    else:
        # Множество (H1): та же сборка с ярусами, по скоупу минус отданное. `<> ALL(массив)` —
        # один параметр на любое число id (потолок — `shop_feed_served_max`).
        scope = list(visible)
        if served:
            scope.append(ShopProduct.id != all_(literal(sorted(served), ARRAY(BigInteger))))
        explore_scope = scope
        cand = base.where(*scope).cte("shop_cand")
        if style_late and style.score is not None:
            # Пул лучших по основному скору, и только ему — слагаемое стиля: полтора десятка CASE
            # на строку по всему каталогу стоили +24 мс на страницу. Признаки и название пул
            # подтягивает по первичному ключу.
            pool = (
                select(cand.c.id, cand.c.store_id, cand.c.category_key, cand.c.score, cand.c.tier)
                .order_by(cand.c.score.desc(), cand.c.id.desc())
                # Не меньше, чем страница берёт из кандидатов, иначе лента кончилась бы раньше.
                .limit(max(s.style_feed_pool, limit * s.shop_soft_candidates_mult + 1))
                .subquery("shop_pool")
            )
            cand = (
                select(
                    pool.c.id.label("id"),
                    pool.c.store_id.label("store_id"),
                    pool.c.category_key.label("category_key"),
                    (pool.c.score + style.score).label("score"),
                    pool.c.tier.label("tier"),
                )
                .select_from(pool)
                .join(ShopProduct, ShopProduct.id == pool.c.id)
                .outerjoin(ShopProductFeatures, ShopProductFeatures.product_id == pool.c.id)
                .cte("shop_cand_style")
            )

    # ε-слоты ВЫТЕСНЯЮТ хвост ранга, а не растягивают страницу: размер страницы — контракт
    # клиента. L12: в режиме множества — на каждой странице (подмешанное ложится в отданное и
    # больше не придёт). В фолбэке — только на первой: исключить подмешанное с прошлых страниц
    # keyset умеет лишь списком id в курсоре, а курсор должен оставаться коротким.
    smart = s.shop_smart_explore and live and prof is not None and not keyset
    if smart and prof is not None:
        pins = smart_explore_slots(s, prof.n_lane, limit)
    else:
        pins = _explore_positions(s, limit) if (first_page or not keyset) else []
    ranked_limit = limit - len(pins)

    stmt = select(
        cand.c.id,
        cand.c.store_id,
        cand.c.category_key,
        cand.c.score,
        cand.c.tier,
    ).where(*outer)
    if keyset and cur.tier is not None and cur.score is not None and cur.last_id is not None:
        # Все три члена по возрастанию (`-score`, `-id`): Postgres сравнивает ROW одним оператором.
        stmt = stmt.where(
            tuple_(cand.c.tier, -cand.c.score, -cand.c.id)
            > tuple_(literal(cur.tier), literal(-cur.score), literal(-cur.last_id))
        )
    if soft:
        # Топ по скору с запасом: разводке по магазинам есть из чего выбирать.
        stmt = stmt.order_by(cand.c.score.desc(), cand.c.id.desc()).limit(
            ranked_limit * s.shop_soft_candidates_mult + 1
        )
    else:
        stmt = stmt.order_by(cand.c.tier, cand.c.score.desc(), cand.c.id.desc()).limit(
            ranked_limit + 1
        )
    rows = list((await session.execute(stmt)).all())

    if soft:
        picked = _soft_pick(rows, ranked_limit, page=limit, s=s)
        # Не взятое не теряется: в отданное не попало, придёт следующей страницей.
        has_more = len(rows) > len(picked)
        rows = picked
    else:
        has_more = len(rows) > ranked_limit
        rows = rows[:ranked_limit]
    explore_rows: list[Any] = []
    explore_props: dict[int, float] = {}
    if pins and rows and smart and prof is not None:
        explore_rows = await _smart_explore_rows(
            session, s, prof, scope=explore_scope, taken_ids=[int(r.id) for r in rows], n=len(pins)
        )
    elif pins and rows:
        # «Не хочу» — только в выборе товара: в счёте магазинов он тянул бы джойн признаков на
        # весь пул (волна 3, бенч 21.10).
        explore_rows, explore_props = await _explore_rows(
            session,
            scope=[c for c in explore_scope if not any(c is e for e in style.exclude)],
            taken_ids=[int(r.id) for r in rows],
            taken_categories={str(r.category_key) for r in rows if r.category_key},
            n=len(pins),
            pick_only=style.exclude,
        )
    explore_ids = [int(r.id) for r in explore_rows]

    # Сначала подмес, потом разводка по магазинам: квота «не больше N подряд от магазина» —
    # инвариант ленты (19-feed-mapping §5 п.5), а ε-слот — только гарантия присутствия на
    # странице. Вставка ПОСЛЕ разводки ломала квоту (тест `store_quota_and_cursor`): чужая
    # карточка того же магазина вставала в готовую серию четвёртой. Позиции 5/12/19 поэтому
    # приблизительные — разводка сдвигает подмешанное ровно настолько, насколько того требует
    # квота, и ни на шаг больше.
    ordered = _spread_store_runs(
        _insert_at(rows, explore_rows, pins) if explore_rows else rows,
        s.shop_store_run_max,
        lambda r: int(r.store_id),
    )
    page_ids = [int(r.id) for r in ordered]

    # Граница стадии (вариант Б): точный скоуп кончился — следующая страница без одного чипа,
    # если там что-то есть; пустые стадии пропускаются. На первой пустой странице точного скоупа
    # границы нет: это кадр «таких пока нет», снять чип — решение человека. Пустая НЕ первая
    # страница — другое дело (tester 04.10, M-2): точный скоуп, кратный размеру страницы,
    # кончается пустой догрузкой, и без границы на ней стадии не начинались вовсе.
    boundary: ShopFeedBoundary | None = None
    advance_to: int | None = None
    if not has_more and cur.stage < len(plan) and (rows or cur.stage > 0 or not first_page):
        for k in range(cur.stage + 1, len(plan) + 1):
            eff_k, where_k = _stage_scope(filters, plan, k)
            n_k = await _count_scope(
                session, position, [*_filter_where(eff_k), *where_k, *exclusions, *style.exclude]
            )
            if n_k > 0:
                advance_to = k
                boundary = ShopFeedBoundary(dropped=list(plan[cur.stage : k]), next_count=n_k)
                break

    next_cursor: str | None = None
    if (has_more and rows) or advance_to is not None:
        if not keyset and served_key is not None and page_ids:
            # Не записали отданное — следующая страница повторила бы эту: дальше keyset.
            keyset = not await _served_write(redis, s, served_key, page=cur.page, ids=page_ids)
        if has_more and rows:
            last = rows[-1]  # ранжированно-последняя карточка — до перестановки; граница фолбэка
            next_cursor = cur.encode(
                tier=int(last.tier),
                score=float(last.score),
                last_id=int(last.id),
                exclude=explore_ids,
                keyset=keyset,
            )
        elif advance_to is not None:
            next_cursor = cur.encode_stage(stage=advance_to, exclude=explore_ids, keyset=keyset)

    if first_page:
        _log_bubble(s, user_id=user_id, position=position, rows=ordered, explore=explore_ids)
    # Серверный лог выдачи (Ф1, волна C): страница, сквозная позиция, ε и его пропенсити (у
    # каждого подмешанного — своя, выбор равномерен по магазинам), плечо, формула.
    style_tag = (
        "sg" if sign_focus else "sf" if style_focus else "st" if style.score is not None else None
    )
    policy = feed_log.policy_version(feed_log.SURFACE_SHOP, live=live, s=s, style=style_tag)
    await feed_log.record_page(
        redis,
        s,
        user_id=user_id,
        stream=feed_log.shop_stream(position),
        ids=page_ids,
        reset=first_page,
        variant=variant,
        policy=policy,
        # Стадия ослабления в метке формулы (`…+s1`): реплей отличает показ в точном скоупе от
        # расширенного, как «Похожие» Даром (`…+sim`).
        policy_by_id={pid: f"{policy}+s{cur.stage}"[:24] for pid in page_ids}
        if cur.stage
        else None,
        explore_ids=set(explore_ids),
        explore_propensity=(
            sum(explore_props.values()) / len(explore_props) if explore_props else 0.0
        ),
        explore_propensity_by_id=explore_props,
        cold_start_variant=feed_profile.cold_start_label(prof) if prof is not None else None,
    )
    h = await _hydrate(session, page_ids)
    # Курсора это не касается: запрос отдельный, по уже выбранным id, и ни `where`, ни `order_by`
    # колоды он не трогает.
    explore_set = set(explore_ids)
    items = [
        ShopFeedCard(**card.model_dump(), explore=card.id in explore_set)
        for card in cards_for(
            storage,
            h,
            page_ids,
            await in_wardrobe_ids(session, user_id=user_id, product_ids=page_ids),
        )
    ]
    if s.wardrobe_enabled and items:
        gaps = await wardrobe_service.shelf_look_gaps(session, user_id=user_id)
        for it in items:
            gap = gaps.get(it.group_key or "")
            if gap is not None:
                it.reason = ShopCardReasonRead(
                    look_id=gap.look_id,
                    title=gap.title,
                    sub=gap.sub,
                    thumbs=[
                        ShopReasonThumbRead(url=storage.url(k), own=own) for k, own in gap.thumbs
                    ],
                )

    total: int | None = None
    if first_page:
        # D-183: с человеком (при включённой привязке `session_id` в строку не попадёт).
        analytics.emit(
            session,
            "shop_feed_loaded",
            session_id=session_id,
            props={"position": position, "filtered": filters.active, "count": len(items)},
            actor=user_id,
        )
        if filters.active:
            # «Нашлось N» по точному скоупу — тем же счётом, что `GET /shop/filters` (словарь
            # ленты, без скрытого и сохранённого): одна цифра на полосе и в шторке (tester 02.10,
            # LOW-5). Что реально приедет, говорит `boundary.next_count`, он с исключениями.
            total = await count(session, position=position, filters=filters)
        if filters.is_search and await _is_real_search(session, filters):
            # Телеметрия спроса — один раз, на первой странице; остальные страницы это листание
            # того же запроса. Текст запроса в событие не идёт (legal 02.10): только оси и
            # счётчики, а неизвестные слова — суточным агрегатом, без привязки к строке. Строку
            # `SEARCH` в журнал вкуса пишет роутер отдельной транзакцией (`record_search`).
            demand = shop_signal_service.demand_words(filters.q_text)
            analytics.emit(
                session,
                "shop_search",
                session_id=session_id,
                props={
                    "position": position,
                    "categories": len(filters.categories),
                    "colors": len(filters.colors),
                    "print": len(filters.print),
                    "fit": len(filters.fit),
                    "silhouette": len(filters.silhouette),
                    "length": len(filters.length),
                    "sizes": len(filters.sizes),
                    "price_max": filters.price_max or 0,
                    "q_terms": len(demand),
                    "result_count": total or 0,
                },
                actor=user_id,
            )
            await shop_signal_service.bump_demand_words(
                redis, s, user_id=user_id, words=demand, now=now
            )
    return ShopFeedPage(
        items=items, next_cursor=next_cursor, total=total, stage=cur.stage, boundary=boundary
    )


# ── Карточка, магазин, фильтры ──────────────────────────────────────────────────────────────

# Что можно ОТКРЫТЬ (карточка, уход к магазину): активное и распроданное — последнее живёт в
# сохранённых со штампом; UNMAPPED / HIDDEN не показываются нигде → 404, без утечки причины.
_OPENABLE = (ShopProductStatus.ACTIVE, ShopProductStatus.SOLD_OUT)


async def ensure_openable(session: AsyncSession, *, product_id: int) -> None:
    """404, если карточки нет, она погашена или магазин выключен. Нужна ручкам, которые ничего
    не отдают (`POST …/photos`): без неё они принимали бы любой id."""
    await _load_openable(session, product_id)


async def _load_openable(session: AsyncSession, product_id: int) -> tuple[ShopProduct, ShopStore]:
    row = (
        await session.execute(
            select(ShopProduct, ShopStore)
            .join(ShopStore, ShopStore.id == ShopProduct.store_id)
            .where(ShopProduct.id == product_id)
        )
    ).first()
    if row is None:
        raise AppError("not_found", "Товар не найден.", 404)
    product, store = row
    if product.status not in _OPENABLE or not _store_live(store):
        raise AppError("not_found", "Товар не найден.", 404)
    return product, store


def _host(url: str | None) -> str | None:
    if not url:
        return None
    host = urlparse(url).hostname
    return host.removeprefix("www.") if host else None


def brand_name(connector_key: str, network_name: str) -> str:
    """Имя магазина наружу — `display_name` коннектора («O'STIN»), а не имя программы в сети
    («Ostin.com», владелец 22.09). Источник один — код коннектора; строка магазина хранит имя
    сети для CRM и логов. Магазин без коннектора в реестре (сняли из кода) — как назван в сети."""
    connector = CONNECTORS.get(connector_key)
    name = str(getattr(connector, "display_name", "") or "") if connector is not None else ""
    return name or network_name


def store_wide_url(storage: StorageProvider, st: ShopStore) -> str | None:
    """Широкий логотип для экрана магазина: из логотипа сети, поля срезаны, наша коробка."""
    return storage.url(st.logo_wide_key) if st.logo_wide_key else None


def _attrs(prod: ShopProduct) -> ShopProductAttrs:
    raw: dict[str, Any] = prod.attrs or {}
    materials = raw.get("materials")
    colors = raw.get("colors")
    return ShopProductAttrs(
        materials=[str(m) for m in materials] if isinstance(materials, list) else [],
        season=str(raw["season"]) if raw.get("season") else None,
        color=str(raw["color"]) if raw.get("color") else None,
        colors=[str(c) for c in colors if str(c).strip()] if isinstance(colors, list) else [],
    )


#: Мерка человека под группу товара (как `catalog_fill._user_size`; оттуда не импортируем —
#: `catalog_fill` сам зависит от этого модуля).
_MY_SIZE_FIELD: dict[str, str] = {
    "TOPS": "size_top",
    "DRESSES": "size_top",
    "OUTERWEAR": "size_top",
    "BOTTOMS": "size_bottom",
    "FOOTWEAR": "size_shoe",
}


def _my_size(
    user: User | None, group_key: str | None, skus: Sequence[ShopSku]
) -> ShopMySizeRead | None:
    """«✓ Твой размер M есть» (волна 2, 3.3): её мерка для группы и SKU этого размера в наличии
    (остаток неизвестен — считаем, что есть). Сумки, аксессуары, нет мерок, нет SKU — None."""
    field = _MY_SIZE_FIELD.get(group_key or "")
    raw = getattr(user, field, None) if user is not None and field else None
    if not raw or raw == "unknown":
        return None
    if not any(k.size == raw and (k.stock is None or k.stock > 0) for k in skus):
        return None
    label = SIZE_LABELS.get(str(raw))
    return ShopMySizeRead(label=label.split(" / ")[-1]) if label else None


async def product(
    session: AsyncSession, *, product_id: int, user_id: int, storage: StorageProvider
) -> ShopProductDetail:
    prod, store = await _load_openable(session, product_id)
    skus = list(
        await session.scalars(
            select(ShopSku).where(ShopSku.product_id == prod.id).order_by(ShopSku.id)
        )
    )
    # `ShopProductDetail(ShopProductCard)` обещает ту же форму, что карточка в ленте, и гейт
    # «Try on» (D-44) читает `group_key` — без этого запроса экран товара отдавал null (QA 21.09,
    # дефект 3). Один запрос к `categories` на карточку, как `_hydrate` делает для страницы.
    group_key = (
        await session.scalar(select(Category.group_key).where(Category.key == prod.category_key))
        if prod.category_key
        else None
    )
    # Экран товара — то самое место, где кнопка «В гардероб» и живёт: без серверной правды она
    # предлагала бы завести вещь, которая в шкафу уже лежит (B-80 у вещей — ровно этот случай).
    in_wardrobe = await in_wardrobe_ids(session, user_id=user_id, product_ids=[prod.id])
    card = _card(storage, prod, store, skus, group_key, prod.id in in_wardrobe)
    user = await session.get(User, user_id)
    saved = (
        await session.scalar(
            select(ShopFavorite.product_id).where(
                ShopFavorite.user_id == user_id, ShopFavorite.product_id == prod.id
            )
        )
    ) is not None
    return ShopProductDetail(
        my_size=_my_size(user, group_key, skus),
        saved=saved,
        **card.model_dump(exclude={"store"}),
        skus=[
            ShopSkuRead(id=k.id, size_label=k.size_label, size=k.size, stock=k.stock, price=k.price)
            for k in skus
        ],
        vendor=prod.vendor,
        attrs=_attrs(prod),
        description=prod.description,
        ad_mark_text=store.ad_mark_text,
        erid=prod.erid or store.erid_default,
        store=ShopStoreDetailBrief(
            id=store.id,
            name=brand_name(store.connector_key, store.name),
            legal_name=store.legal_name,
            inn=store.inn,
            site_url=store.site_url,
            conditions_text=STORE_CONDITIONS_TEXT,
        ),
        destination_host=_host(prod.destination_url) or _host(store.site_url),
    )


async def store(
    session: AsyncSession,
    *,
    store_id: int,
    user_id: int,
    cursor: str | None,
    limit: int,
    storage: StorageProvider,
) -> ShopStoreRead:
    """Шапка магазина + сетка ACTIVE-товаров, keyset по id (новые первыми). Курсор — id последней
    отданной карточки (непрозрачный для клиента)."""
    st = await session.get(ShopStore, store_id)
    if st is None or not _store_live(st):
        raise AppError("not_found", "Магазин не найден.", 404)
    base = [
        ShopProduct.store_id == st.id,
        ShopProduct.status == ShopProductStatus.ACTIVE,
        *_on_sale_where(),
    ]
    count = await session.scalar(select(func.count()).select_from(ShopProduct).where(*base))
    stmt = select(ShopProduct.id).where(*base)
    if cursor:
        stmt = stmt.where(ShopProduct.id < _cursor_id(_decode_cursor(cursor)))
    ids = [
        int(i) for i in await session.scalars(stmt.order_by(ShopProduct.id.desc()).limit(limit + 1))
    ]
    next_cursor: str | None = None
    if len(ids) > limit:
        ids = ids[:limit]
        next_cursor = _encode_cursor({"i": ids[-1]})
    h = await _hydrate(session, ids)
    return ShopStoreRead(
        id=st.id,
        name=brand_name(st.connector_key, st.name),
        legal_name=st.legal_name,
        inn=st.inn,
        site_url=st.site_url,
        logo_wide_url=store_wide_url(storage, st),
        conditions_text=STORE_CONDITIONS_TEXT,
        ad_mark_text=st.ad_mark_text,
        cities=list(st.cities or []),
        products_count=int(count or 0),
        # Карточка в сетке магазина — та же, что в колоде, значит и метка «уже в шкафу» на ней та
        # же: без неё один и тот же товар выглядел бы по-разному на двух соседних экранах.
        items=cards_for(
            storage, h, ids, await in_wardrobe_ids(session, user_id=user_id, product_ids=ids)
        ),
        next_cursor=next_cursor,
    )


def _catalog_select(position: Position, *where: ColumnElement[bool]) -> Select[Any]:
    """Видимый каталог позиции с признаками (LEFT JOIN) под условия поиска."""
    return join_features(
        select(ShopProduct)
        .select_from(ShopProduct)
        .join(ShopStore, ShopStore.id == ShopProduct.store_id)
    ).where(*_visible_where(position), *where)


async def count(session: AsyncSession, *, position: Position, filters: FeedFilters) -> int:
    """Сколько товаров под фильтром (словарь ленты, без исключений человека)."""
    stmt = _catalog_select(position, *_filter_where(filters)).with_only_columns(func.count())
    return int(await session.scalar(stmt) or 0)


async def record_search(
    session: AsyncSession,
    *,
    user_id: int,
    position: Position,
    filters: FeedFilters,
) -> None:
    """Запрос в профиль вкуса (владелец 02.10): строка `SEARCH` в журнале решений. Зовёт роутер
    ленты после коммита первой страницы, отдельной транзакцией (security 04.10, M-1). Ничего не
    пишет без поискового скоупа и на запрос из одних стоп-слов."""
    if not filters.is_search:
        return
    if not await _is_real_search(session, filters):
        return
    await shop_signal_service.record_search(
        session, user_id=user_id, position=position, filters=filters
    )


async def _is_real_search(session: AsyncSession, filters: FeedFilters) -> bool:
    """Запрос из одних стоп-слов («как это») без осей и категории — не поиск: строки SEARCH и
    события он не заслуживает. Один скаляр, только когда кроме слов ничего нет."""
    if filters.categories or filters.needs_features or not filters.q:
        return True
    n = await session.scalar(select(func.numnode(func.to_tsquery("russian", filters.q))))
    return bool(n)


async def _count_scope(
    session: AsyncSession, position: Position, where: Sequence[ColumnElement[bool]]
) -> int:
    """Счёт по видимому каталогу позиции под произвольные условия (с признаками в джойне)."""
    stmt = _catalog_select(position, *where).with_only_columns(func.count())
    return int(await session.scalar(stmt) or 0)


_WITHOUT_CHIPS: tuple[tuple[str, dict[str, Any]], ...] = (
    ("categories", {"categories": ()}),
    ("sizes", {"sizes": ()}),
    ("price", {"price_max": None}),
    ("stores", {"stores": ()}),
    ("colors", {"colors": ()}),
    ("print", {"print": ()}),
    ("fit", {"fit": ()}),
    ("silhouette", {"silhouette": ()}),
    ("length", {"length": ()}),
    ("q", {"q": None}),
)


def _chip_active(filters: FeedFilters, chip: str) -> bool:
    if chip == "price":
        return filters.price_max is not None
    return bool(getattr(filters, chip))


_ATTR_AXES: tuple[tuple[str, str], ...] = (
    # (ось деталей, поле FeedFilters)
    (shop_attr_lexicon.AXIS_PRINT, "print"),
    (shop_attr_lexicon.AXIS_FIT, "fit"),
    (shop_attr_lexicon.AXIS_SILHOUETTE, "silhouette"),
    (shop_attr_lexicon.AXIS_LENGTH, "length"),
)


def _axis_expr(axis: str) -> ColumnElement[Any]:
    if axis == shop_attr_lexicon.AXIS_PRINT:
        return shop_features.print_value_sql()
    return shop_features.axis_value_sql(axis)


async def _facet_pass(
    session: AsyncSession,
    position: Position,
    scope: FeedFilters,
    *,
    want_colors: bool,
    want_axes: Sequence[str],
) -> tuple[list[ShopFilterColor], list[ShopFilterDetail]]:
    """Один проход по скоупу с GROUPING SETS: по набору на ось (цвет и каждая деталь) плюс пустой
    набор для «с принтом, любым». `grouping()` отличает «значение NULL» от «не эта ось»."""
    keyed: list[tuple[str, ColumnElement[Any]]] = []
    if want_colors:
        keyed.append(("colors", shop_features.effective_color_sql().label("g_colors")))
    for axis in want_axes:
        keyed.append((axis, _axis_expr(axis).label(f"g_{axis}")))
    if not keyed:
        return [], []
    cols = [c for _, c in keyed]
    sets = [*([c] for c in cols), []]
    stmt = (
        _catalog_select(position, *_filter_where(scope))
        .with_only_columns(
            *cols,
            func.grouping(*cols).label("mask"),
            func.count().label("n"),
            func.count().filter(shop_features.has_print_sql()).label("n_print"),
        )
        .group_by(func.grouping_sets(*[tuple_(*s) if s else tuple_() for s in sets]))
    )
    rows = (await session.execute(stmt)).all()
    colors: list[ShopFilterColor] = []
    details: list[ShopFilterDetail] = []
    k = len(keyed)
    for row in rows:
        mask = int(row.mask)
        if mask == (1 << k) - 1:
            # Пустой набор: итог по скоупу. Нужен только «с принтом, любым».
            if shop_attr_lexicon.AXIS_PRINT in want_axes and row.n_print:
                details.append(
                    ShopFilterDetail(
                        axis=shop_attr_lexicon.AXIS_PRINT,
                        key=shop_attr_lexicon.PRINT_ANY,
                        count=int(row.n_print),
                    )
                )
            continue
        for i, (name, _) in enumerate(keyed):
            # Бит i выставлен, когда колонка i НЕ входит в набор строки.
            if mask & (1 << (k - 1 - i)):
                continue
            value = row[i]
            if not value or value in (shop_attr_lexicon.PRINT_ANY, shop_attr_lexicon.PRINT_SOLID):
                break
            if name == "colors":
                colors.append(ShopFilterColor(key=str(value), count=int(row.n)))
            else:
                details.append(ShopFilterDetail(axis=name, key=str(value), count=int(row.n)))
            break
    colors.sort(key=lambda x: (-x.count, x.key))
    details.sort(key=lambda x: (x.axis, -x.count, x.key))
    return colors, details


async def _scope_facets(
    session: AsyncSession, position: Position, scope: FeedFilters
) -> tuple[int, list[ShopFilterColor], list[ShopFilterDetail], list[ShopFilterWithout]]:
    """Поиск (04-architecture.md §2): «нашлось N», «без одного чипа» одним `count(*) FILTER`,
    фасеты цвета и деталей по скоупу без собственной оси (выбранный белый не должен гасить
    остальные кружки). Оси без своего чипа считаются одним проходом по скоупу (GROUPING SETS),
    ось с чипом — отдельным проходом по скоупу без неё; всё по индексированным колонкам, кэша
    нет (каталог ≤ 10⁵ и сотни активных; дев 02.10: ~15 мс на проход по 939 джинсам)."""
    total = await count(session, position=position, filters=scope)

    active_chips = [chip for chip, _ in _WITHOUT_CHIPS if _chip_active(scope, chip)]
    without: list[ShopFilterWithout] = []
    if active_chips:
        cols = [
            func.count()
            .filter(
                and_(
                    true(),
                    *_filter_where(dataclasses.replace(scope, **dict(_WITHOUT_CHIPS)[chip])),
                )
            )
            .label(chip)
            for chip in active_chips
        ]
        row = (await session.execute(_catalog_select(position).with_only_columns(*cols))).one()
        without = [
            ShopFilterWithout(chip=chip, count=int(row._mapping[chip] or 0))
            for chip in active_chips
        ]

    # Оси без собственного чипа — один проход по полному скоупу.
    free_axes = [axis for axis, fld in _ATTR_AXES if not getattr(scope, fld)]
    colors, details = await _facet_pass(
        session, position, scope, want_colors=not scope.colors, want_axes=free_axes
    )
    # Ось с чипом — проход по скоупу без неё (иначе фасет показал бы только выбранное).
    if scope.colors:
        more_colors, _ = await _facet_pass(
            session,
            position,
            dataclasses.replace(scope, colors=()),
            want_colors=True,
            want_axes=(),
        )
        colors = more_colors
    for axis, fld in _ATTR_AXES:
        if getattr(scope, fld):
            minus: dict[str, Any] = {fld: ()}
            _, more = await _facet_pass(
                session,
                position,
                dataclasses.replace(scope, **minus),
                want_colors=False,
                want_axes=(axis,),
            )
            details.extend(more)
    details.sort(key=lambda x: (x.axis, -x.count, x.key))
    return total, colors, details, without


async def filters(
    session: AsyncSession, *, position: Position, scope: FeedFilters | None = None
) -> ShopFilters:
    """Источники чипов шторки: считаются по ACTIVE-товарам позиции (без пользовательских
    исключений — это словарь ленты, а не её остаток). `scope` (поиск 02.10) добавляет «нашлось
    N», счётчики «без одного чипа» и фасеты цвета/деталей по текущему выбору."""
    visible = _visible_where(position)
    base = select(ShopProduct).join(ShopStore, ShopStore.id == ShopProduct.store_id).where(*visible)

    cat_rows = (
        await session.execute(
            select(Category.key, Category.name, Category.group_key, func.count(ShopProduct.id))
            .select_from(ShopProduct)
            .join(ShopStore, ShopStore.id == ShopProduct.store_id)
            .join(Category, Category.key == ShopProduct.category_key)
            .where(*visible)
            .group_by(Category.key, Category.name, Category.group_key, Category.sort_order)
            .order_by(Category.sort_order, Category.key)
        )
    ).all()
    size_rows = (
        await session.execute(
            select(ShopSku.size, func.count(func.distinct(ShopSku.product_id)))
            .select_from(ShopSku)
            .join(ShopProduct, ShopProduct.id == ShopSku.product_id)
            .join(ShopStore, ShopStore.id == ShopProduct.store_id)
            .where(*visible, ShopSku.size.isnot(None), _in_stock())
            .group_by(ShopSku.size)
        )
    ).all()
    store_rows = (
        await session.execute(
            select(
                ShopStore.id, ShopStore.connector_key, ShopStore.name, func.count(ShopProduct.id)
            )
            .select_from(ShopProduct)
            .join(ShopStore, ShopStore.id == ShopProduct.store_id)
            .where(*visible)
            .group_by(ShopStore.id, ShopStore.connector_key, ShopStore.name)
        )
    ).all()
    any_sizes = await session.scalar(select(exists(base.where(ShopProduct.has_sizes.is_(True)))))

    sizes = sorted(
        (
            ShopFilterSize(key=size, label=SIZE_LABELS.get(size.value, size.value), count=int(n))
            for size, n in size_rows
            if size is not None
        ),
        key=lambda x: _SIZE_ORDER.get(x.key.value, 0),
    )
    total: int | None = None
    colors: list[ShopFilterColor] = []
    details: list[ShopFilterDetail] = []
    without: list[ShopFilterWithout] = []
    if scope is not None:
        total, colors, details, without = await _scope_facets(session, position, scope)
    return ShopFilters(
        categories=[
            # Пустой `group_key` (server_default "" у легаси-строк) отдаём как None: «группы нет»
            # честнее, чем группа с пустым ключом, под которую мобилка завела бы безымянную строку.
            ShopFilterCategory(
                key=str(key), name=str(name), group_key=str(group or "") or None, count=int(n)
            )
            for key, name, group, n in cat_rows
        ],
        sizes=sizes,
        price_presets=list(PRICE_PRESETS),
        # Чипы магазинов — по имени бренда, в алфавитном порядке этих же имён.
        stores=sorted(
            (
                ShopFilterStore(id=int(sid), name=brand_name(str(key), str(name)), count=int(n))
                for sid, key, name, n in store_rows
            ),
            key=lambda x: x.name.casefold(),
        ),
        only=ShopFilterOnly(my_size=bool(any_sizes)),
        # Признак «сервер умеет поиск» (архитектор 04.10, M1): по нему приложение показывает поле
        # поиска и новые оси. Здесь он всегда истинен (отдельного выключателя нет, владелец
        # 04.10); на бэке до поиска поля нет вовсе, и приложение работает одними чипами.
        search=True,
        total=total,
        colors=colors,
        details=details,
        without=without,
    )


# ── Сохранённые / скрытые ───────────────────────────────────────────────────────────────────


async def unseen_count(session: AsyncSession, *, user_id: int) -> int:
    """Счётчик на сердце (D-0.21): сохранённые, которых человек ещё не видел во вкладке."""
    n = await session.scalar(
        select(func.count())
        .select_from(ShopFavorite)
        .where(ShopFavorite.user_id == user_id, ShopFavorite.seen_at.is_(None))
    )
    return int(n or 0)


async def mark_seen(session: AsyncSession, *, user_id: int) -> None:
    """Вход на вкладку «Избранное» гасит счётчик всем сохранённым разом. Идемпотентно."""
    await session.execute(
        update(ShopFavorite)
        .where(ShopFavorite.user_id == user_id, ShopFavorite.seen_at.is_(None))
        .values(seen_at=func.now())
    )


async def favorite_add(
    session: AsyncSession, *, user_id: int, product_id: int, by_system: bool = False
) -> tuple[int, bool]:
    """Сохранить товар (свайп вправо, D-0.21). Идемпотентно (`ON CONFLICT DO NOTHING`);
    `saved_price` — цена в момент сохранения, снятие фида её не трогает (чип «Дешевле на N ₽»).
    Только ACTIVE: распроданный — 422 `sold_out` (карточка ещё на экране, а товар уже ушёл),
    невидимый — 404. Аналитика — только на реальную вставку. Возвращает `(unseen_count,
    вставлено)`: второе нужно журналу решений (S-LOG) — повтор идемпотентной ручки не решение.

    `by_system` — сердце ставит не она, а «Сегодня» вещи, положенной в Шкаф само (владелец 26.10):
    строка с признаком (m21), на ней не учатся вкус и коридор цен, и без события
    `shop_favorite_add`, иначе воронка считала бы его её решением. Уже стоящее сердце система не
    трогает; её собственное сердце поверх системного признак снимает и считается её решением."""
    prod, _store = await _load_openable(session, product_id)
    if prod.status != ShopProductStatus.ACTIVE:
        raise AppError("sold_out", "Товар распродан.", 422)
    stmt = pg_insert(ShopFavorite).values(
        user_id=user_id, product_id=prod.id, saved_price=prod.price, by_system=by_system
    )
    if by_system:
        stmt = stmt.on_conflict_do_nothing(constraint="uq_shop_favorite_user_product")
    else:
        # Дата и цена — её: от даты считается окно вкуса, от цены «Дешевле на N ₽» (tester 26.10).
        stmt = stmt.on_conflict_do_update(
            constraint="uq_shop_favorite_user_product",
            set_={
                "by_system": False,
                "created_at": func.now(),
                "saved_price": stmt.excluded.saved_price,
            },
            where=ShopFavorite.by_system.is_(True),
        )
    inserted = await session.scalar(stmt.returning(ShopFavorite.id))
    if inserted is not None and not by_system:
        # D-183: с человеком товар и магазин из props вырезаются (`analytics.emit`) — сердечко
        # человека видно, какое именно товар — нет; это знает `shop_favorites`.
        analytics.emit(
            session,
            "shop_favorite_add",
            props={"product_id": prod.id, "store_id": prod.store_id},
            actor=user_id,
        )
    return await unseen_count(session, user_id=user_id), inserted is not None


async def favorite_remove(
    session: AsyncSession, *, user_id: int, product_id: int
) -> tuple[int, bool]:
    """Убрать из сохранённых. Идемпотентно (нет строки — нет ошибки). Возвращает `(unseen_count,
    удалено)`."""
    deleted = await session.scalar(
        delete(ShopFavorite)
        .where(ShopFavorite.user_id == user_id, ShopFavorite.product_id == product_id)
        .returning(ShopFavorite.id)
    )
    if deleted is not None:
        analytics.emit(
            session, "shop_favorite_remove", props={"product_id": product_id}, actor=user_id
        )
    return await unseen_count(session, user_id=user_id), deleted is not None


# ── Товар в гардеробе (владелец 22.09) ───────────────────────────────────────────────────────


@dataclass(frozen=True)
class WardrobeProductBrief:
    """Что шкаф показывает про товар, из которого снят кадр: метка «хочу» и кнопка «в магазин».

    Снимок ЖИВОЙ карточки, а не то, что застыло в строке шкафа: цена меняется, товар уходит из
    каталога, магазин выключают. Название при этом берётся из шкафа (там снимок) — здесь оно
    нужно только тем, кто смотрит на карточку магазина.
    """

    id: int
    title: str
    price: int
    store_name: str
    #: Карточку ещё можно открыть и уйти в магазин: ACTIVE + живой магазин. Распроданный товар
    #: остаётся в шкафу (кадр-то наш), но вести человека в магазин за ним уже незачем.
    available: bool


async def briefs_for_wardrobe(
    session: AsyncSession, product_ids: Sequence[int]
) -> dict[int, WardrobeProductBrief]:
    """Карточки товаров для ответа гардероба — ОДНИМ запросом на весь список (`id IN (…)`).

    Тот же приём и по той же причине, что `wardrobe_service.publication_states_for`: шкаф
    рисуется целиком, и пер-элементный `session.get` дал бы N обращений на самой горячей ручке.
    Пустой вход — пустой ответ без запроса.
    """
    ids = {int(i) for i in product_ids}
    if not ids:
        return {}
    rows = (
        await session.execute(
            select(ShopProduct, ShopStore)
            .join(ShopStore, ShopStore.id == ShopProduct.store_id)
            .where(ShopProduct.id.in_(ids))
        )
    ).all()
    return {
        prod.id: WardrobeProductBrief(
            id=prod.id,
            title=prod.title,
            price=prod.price,
            store_name=brand_name(store.connector_key, store.name),
            available=prod.status == ShopProductStatus.ACTIVE and _store_live(store),
        )
        for prod, store in rows
    }


async def load_addable(session: AsyncSession, *, product_id: int) -> ShopProduct:
    """Карточка, из которой МОЖНО завести вещь в шкафу. Тот же гард, что у сохранения
    (`favorite_add`): невидимая — 404 без объяснения причины, распроданная — 422 `sold_out`.

    Распроданную не пускаем сознательно: смысл фичи в примерке ПЕРЕД покупкой, а покупать уже
    нечего. Уже заведённая вещь при этом в шкафу остаётся — гаснет только ссылка в магазин.
    """
    prod, _store = await _load_openable(session, product_id)
    if prod.status != ShopProductStatus.ACTIVE:
        raise AppError("sold_out", "Товар распродан.", 422)
    return prod


def _gesture_rank(gesture: str | None) -> int:
    """Сила жеста скрытия: пролистывание слабее крестика; без жеста (старый клиент, свайп влево
    колоды) — как крестик (`04-feed-vertical-signals.md` §3 п. 1)."""
    return 1 if gesture == "scroll" else 2


async def skip(
    session: AsyncSession,
    *,
    user_id: int,
    product_id: int,
    filtered: bool | None = None,
    gesture: str | None = None,
) -> tuple[datetime, bool]:
    """Скрыть товар (D-0.9). `gesture`: `scroll` — пролистнула в вертикальной ленте, прячем на
    `shop_scroll_skip_days` (3); `dismiss` — крестик, и `None` — свайп влево старой колоды, на
    `shop_skip_days` (7). Возвращает `(until, новое решение)`.

    Правило жеста (спека волны 2, 5.1 п. 2):
    - не скрыт (строки нет или срок вышел) — новое решение: срок, жест и `created_at` с нуля
      (`created_at` — от него ночной вкус считает затухание отказа, SEAS LOW №24);
    - скрыт, и жест сильнее прежнего (крестик после пролистывания) — тоже новое решение: строка
      журнала пишется, срок `max(старый, новый)`, жест и `created_at` обновляются;
    - скрыт, жест не сильнее (пролистывание после крестика, повтор, дабл-тап) — ретрай, не
      решение: не меняется ничего, пролистывание не укорачивает 7 дней до 3.
    `filtered` — скип под активным фильтром ленты (M14); None — не сообщили."""
    if await session.scalar(select(ShopProduct.id).where(ShopProduct.id == product_id)) is None:
        raise AppError("not_found", "Товар не найден.", 404)
    s = get_settings()
    now = datetime.now(UTC)
    days = s.shop_scroll_skip_days if gesture == "scroll" else s.shop_skip_days
    until = now + timedelta(days=days)
    # Ревью S-LOG: старое состояние читается ПОД ЛОКОМ строки, а «вставлено ли» берётся из самого
    # upsert (`xmax = 0`) — иначе два параллельных скипа (дабл-тап с разными `interaction_id`)
    # оба видели «строки нет» и писали в журнал два решения вместо одного.
    row = (
        await session.execute(
            select(ShopSwipeLeft.until, ShopSwipeLeft.gesture)
            .where(ShopSwipeLeft.user_id == user_id, ShopSwipeLeft.product_id == product_id)
            .with_for_update()
        )
    ).first()
    if row is not None and row.until > now:
        if _gesture_rank(gesture) <= _gesture_rank(row.gesture):
            return row.until, False
        until = max(until, row.until)
        await session.execute(
            update(ShopSwipeLeft)
            .where(ShopSwipeLeft.user_id == user_id, ShopSwipeLeft.product_id == product_id)
            .values(until=until, gesture=gesture, created_at=func.now(), filtered=filtered)
        )
        return until, True
    stmt = pg_insert(ShopSwipeLeft).values(
        user_id=user_id, product_id=product_id, until=until, filtered=filtered, gesture=gesture
    )
    if row is not None:
        # Срок вышел — новое решение поверх старой строки.
        await session.execute(
            stmt.on_conflict_do_update(
                constraint="uq_shop_swipe_left_user_product",
                set_={
                    "until": stmt.excluded.until,
                    "gesture": stmt.excluded.gesture,
                    "created_at": func.now(),
                    "filtered": stmt.excluded.filtered,
                },
            )
        )
        return until, True
    # Строки не было. Параллельный скип мог вставить её между локом и вставкой: тогда решение
    # одно (его), а здесь остаётся только не ослабить скрытие.
    inserted: bool = (
        await session.execute(
            stmt.on_conflict_do_update(
                constraint="uq_shop_swipe_left_user_product",
                set_={"until": func.greatest(ShopSwipeLeft.until, stmt.excluded.until)},
            ).returning(literal_column("xmax = 0"))
        )
    ).scalar_one()
    return until, inserted


# ── Отмена скрытия ───────────────────────────────────────────────────────────────────────────


async def unhide_all(session: AsyncSession, *, user_id: int) -> int:
    """«Вернуть скрытое» (волна 3, 4.4): все её скрытия в магазинах кончаются сейчас. Строки не
    удаляются, а закрываются по времени (`until = now()`): что она скрывала, остаётся отказом во
    вкусе, а журнал решений — историей; возвращается только видимость. Число снятых."""
    res = await session.execute(
        update(ShopSwipeLeft)
        .where(ShopSwipeLeft.user_id == user_id, ShopSwipeLeft.until > func.now())
        .values(until=func.now())
    )
    return int(getattr(res, "rowcount", 0) or 0)


async def reclaim(
    session: AsyncSession, *, user_id: int, product_id: int, within_hours: int
) -> None:
    """Отменить свежий свайп влево: товар возвращается в ленту (зеркало `swipe_service.reclaim`).
    404 — свежего скипа нет (уже вернули, окно прошло); 409 — товар больше не в продаже.

    Строка скрытия удаляется целиком, и вместе с ней уходит отказ из ночного вкуса (он читает
    `shop_swipes_left`). Запись SKIP в журнале решений остаётся: журнал это история, а не
    состояние."""
    cutoff = datetime.now(UTC) - timedelta(hours=within_hours)
    row = await session.scalar(
        select(ShopSwipeLeft)
        .where(
            ShopSwipeLeft.user_id == user_id,
            ShopSwipeLeft.product_id == product_id,
            ShopSwipeLeft.created_at > cutoff,
            ShopSwipeLeft.until > func.now(),
        )
        .with_for_update()
    )
    if row is None:
        raise AppError("missed_swipe_not_found", "Свежий пропуск для этого товара не найден.", 404)
    found = (
        await session.execute(
            select(ShopProduct, ShopStore)
            .join(ShopStore, ShopStore.id == ShopProduct.store_id)
            .where(ShopProduct.id == product_id, *_on_sale_where())
        )
    ).first()
    if found is None or found[0].status != ShopProductStatus.ACTIVE or not _store_live(found[1]):
        raise AppError("item_not_available", "Товар уже недоступен.", 409)
    await session.delete(row)


@dataclass(frozen=True)
class SavedProduct:
    """Строка сохранённого для склейки с избранным Даром (`GET /favorites/all`)."""

    card: ShopProductCard
    saved_at: datetime
    saved_price: int
    current_price: int
    price_drop: int | None  # saved − current, если > 0 (чип «Дешевле на N ₽»)
    sold_out: bool  # штамп «РАСПРОДАНО»: товар не ACTIVE или магазин выключен
    seen: bool
    # Шкаф 2.0, «Из магазинов» (волна 2, 1.1): атомик для чипов категорий и сколько образов на
    # полке с этим товаром («В образах · N»).
    category_key: str | None = None
    looks_count: int = 0


async def list_saved(
    session: AsyncSession, *, user_id: int, storage: StorageProvider
) -> list[SavedProduct]:
    """Сохранённые товары человека, новые первыми. Статус товара НЕ фильтруется: распроданный и
    скрытый остаются в списке со штампом — молча испарившееся избранное читается как баг."""
    rows = (
        await session.execute(
            select(ShopFavorite, ShopProduct, ShopStore)
            .join(ShopProduct, ShopProduct.id == ShopFavorite.product_id)
            .join(ShopStore, ShopStore.id == ShopProduct.store_id)
            .where(ShopFavorite.user_id == user_id)
            .order_by(ShopFavorite.created_at.desc(), ShopFavorite.id.desc())
        )
    ).all()
    if not rows:
        return []
    ids = [int(p.id) for _f, p, _s in rows]
    h = await _hydrate(session, ids)
    in_wardrobe = await in_wardrobe_ids(session, user_id=user_id, product_ids=ids)
    looks = (
        await wardrobe_service.shop_product_looks_count(session, user_id=user_id, product_ids=ids)
        if get_settings().wardrobe_enabled
        else {}
    )
    out: list[SavedProduct] = []
    for fav, prod, st in rows:
        drop = fav.saved_price - prod.price
        out.append(
            SavedProduct(
                card=_card(
                    storage,
                    prod,
                    st,
                    h.skus.get(prod.id, ()),
                    h.groups.get(prod.category_key or ""),
                    prod.id in in_wardrobe,
                ),
                saved_at=fav.created_at,
                saved_price=fav.saved_price,
                current_price=prod.price,
                price_drop=drop if drop > 0 else None,
                # Магазин погашен (CRM или env, L-4) — товар в сохранённых остаётся со штампом,
                # а не исчезает: молча испарившееся избранное читается как баг.
                sold_out=prod.status != ShopProductStatus.ACTIVE or not _store_live(st),
                seen=fav.seen_at is not None,
                category_key=prod.category_key,
                looks_count=looks.get(int(prod.id), 0),
            )
        )
    return out


# ── Уход к магазину ─────────────────────────────────────────────────────────────────────────


def build_out_url(network: ShopNetwork, template: str, subid: str) -> str:
    """Подставить subid в партнёрскую ссылку. Плейсхолдер `{subid}` (его ставит коннектор) —
    для любой сети; без плейсхолдера Admitad получает `&subid=` в query, другая сеть — ссылку
    как есть (имя параметра у каждой сети своё — 08-ui-final §1.3)."""
    if "{subid}" in template:
        return template.replace("{subid}", subid)
    if network is ShopNetwork.ADMITAD:
        parts = urlparse(template)
        query = [(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True) if k != "subid"]
        query.append(("subid", subid))
        return urlunparse(parts._replace(query=urlencode(query)))
    return template


async def out(
    session: AsyncSession,
    *,
    product_id: int,
    sku_id: int | None,
    subid: str,
    surface: str | None = None,
    explore: bool | None = None,
) -> str:
    """`POST /shop/products/{id}/out`: ссылка с subid + строка `shop_out_clicks`.
    `subid` — партнёрская метка от роутера (`analytics.subid`); `user_id` сюда не приходит и не
    пишется (§0).

    Признаки, которые знает только роутер про человека («товар в шкафу», «примеряла», откуда
    нажата кнопка), сюда не идут: они копятся почасовыми счётчиками без сессии и товара
    (`shop_signal_service.bump_out_context`, security 05.10 M-1).

    D-183 (security 12.10): события `shop_out` в `analytics_events` больше нет. Оно лежало там с
    `session_id = subid` и товаром, а с человеком в соседних строках это сводило партнёрскую
    метку к человеку одним запросом. Все уходы — этот журнал (время до часа, id случайный),
    люди — `shop_out_intents`.
    """
    prod, st = await _load_openable(session, product_id)
    template = prod.out_url
    if sku_id is not None:
        sku = await session.scalar(
            select(ShopSku).where(ShopSku.id == sku_id, ShopSku.product_id == prod.id)
        )
        if sku is None:
            raise AppError("not_found", "Размер не найден.", 404)
        template = sku.out_url or template
    url = build_out_url(st.network, template, subid)
    # Security 21.09 (M-2): ссылка уходит в системный openURL на телефоне; только http(s).
    if not url.lower().startswith(("http://", "https://")):
        raise AppError("not_found", "Ссылка магазина недоступна.", 404)
    session.add(
        ShopOutClick(
            id=intent_random_id(),
            created_at=coarse_hour(),
            product_id=prod.id,
            sku_id=sku_id,
            subid=subid,
            # Волна 2 (5.1 п. 8): вход и ε — в той же строке клика, где человека нет (D-183).
            surface=surface,
            explore=explore,
        )
    )
    return url


async def load_openable(session: AsyncSession, *, product_id: int) -> ShopProduct:
    """Открываемая карточка с объектом на руках (те же 404, что у `ensure_openable`). Нужна
    роутеру ухода ПОСЛЕ `out()`: намерение (`record_out_intent`) пишется с товара, а `out()`
    объект не отдаёт и отдавать не будет — менять его контракт ради этого дороже, чем второй
    SELECT по первичному ключу на редкой ручке."""
    prod, _store = await _load_openable(session, product_id)
    return prod


async def tried_on(session: AsyncSession, *, user_id: int, product_id: int) -> bool:
    """Примерял ли человек этот товар (есть сохранённый результат). Читает роутер ухода: признак
    уезжает в событие булевым, `out()` про человека не знает (§0)."""
    return bool(
        await session.scalar(
            select(
                exists().where(
                    TryOnResult.user_id == user_id, TryOnResult.shop_product_id == product_id
                )
            )
        )
    )


#: Волна 3 (5.4): сколько пролистывание примеренной вещи не считается отказом.
TRIED_SKIP_GRACE = timedelta(days=7)


async def tried_on_recently(session: AsyncSession, *, user_id: int, product_id: int) -> bool:
    """Примеряла этот товар за последние 7 дней (фоновая примерка или 1.x)."""
    since = datetime.now(UTC) - TRIED_SKIP_GRACE
    return bool(
        await session.scalar(
            select(
                exists().where(
                    TryOnResult.user_id == user_id,
                    TryOnResult.shop_product_id == product_id,
                    TryOnResult.created_at > since,
                )
            )
        )
    )


async def kept(session: AsyncSession, *, user_id: int, product_id: int) -> bool:
    """Вещь у неё: в сохранённом или в Шкафу. Пролистнуть такую в ленте — не отказ (гейт 26.10,
    tester M-6): сохраняют и уносят в Шкаф и с экрана товара, и клиент об этом не всегда знает."""
    if await session.scalar(
        select(
            exists().where(ShopFavorite.user_id == user_id, ShopFavorite.product_id == product_id)
        )
    ):
        return True
    return bool(
        await in_wardrobe_ids(session, user_id=user_id, product_ids=[product_id], mine_only=False)
    )


async def tryon_target(
    session: AsyncSession, *, product_id: int
) -> tuple[ShopProduct, str, shop_frames.TryonFrame]:
    """Товар для примерки из ленты: (товар, его тип-группа, кадр для провайдера).

    404 — те же, что у экрана товара (нет, погашен, магазин выключен). 422 `tryon_not_available`
    — товар есть, но примерить его нельзя: гейт `tryon_available`, тот же, по которому карточка
    рисует пилюлю. Клиентский гейт обходится прямым POST, поэтому сервер проверяет сам.
    """
    prod, st = await _load_openable(session, product_id)
    group_key = (
        await session.scalar(select(Category.group_key).where(Category.key == prod.category_key))
        if prod.category_key
        else None
    )
    frame = shop_frames.tryon_frame(prod)
    if frame is None or group_key is None or not tryon_available(prod, st, group_key):
        raise AppError("tryon_not_available", "Этот товар нельзя примерить виртуально.", 422)
    return prod, group_key, frame


async def record_out_intent(session: AsyncSession, *, user_id: int, product: ShopProduct) -> None:
    """Намерение «ушла в магазин» (D-0.49 фаза B, 21-feed-personalisation §3а.1) — самый сильный
    сигнал вкуса в ленте магазинов (+4 в ночной лесенке, `feed_signals`).

    ОТДЕЛЬНАЯ функция, а не аргумент `out()`: у `out()` нет `user_id` и не будет — D-60 запрещает
    держать `user_id` рядом с `subid` в одной строке или одном логе, а `out()` живёт с `subid`.
    Здесь наоборот: `user_id` есть, `subid` нет (замок — `tests/test_shop_intents_d60.py`).

    Категория и магазин — СНИМОК с товара, а не ссылка: карточку могут снять или перемапить, а
    вкус должен пережить чистку каталога. Коммит — за роутером, и ОТДЕЛЬНЫЙ от коммита клика.

    Security 24.09 (M-1): ни одного значения, по которому строку можно однозначно сджойнить с
    `shop_out_clicks`. Товар — только HMAC-токеном пары (человек, товар), время — сутками, id —
    случайный (разбор и остаточный канал — в докстринге `models/shop_out_intent.py`).
    """
    session.add(
        ShopOutIntent(
            id=intent_random_id(),
            created_at=coarse_day(),
            user_id=user_id,
            product_token=product_token(
                get_settings().jwt_secret, user_id=user_id, product_id=product.id
            ),
            store_id=product.store_id,
            category_key=product.category_key,
            # `surface` (m1) НЕ пишем (security 26.10, M-1): редкий вход за сутки давал одну
            # пару «день · магазин · категория · вход» и сводил `subid` клика с человеком (D-60).
            # Поверхность ухода живёт у клика и в почасовом счётчике контекста.
        )
    )
