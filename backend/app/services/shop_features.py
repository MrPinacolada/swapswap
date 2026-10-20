"""Признаки товара Shop: фид, Sonnet и что из них читать (план ленты 25.09, Ф3).

Модель и правила источников — в `models/shop_product_features.py`. Здесь:

- `refresh_store_feed` — ночное снятие кладёт признаки фида (семья цвета по слову, пол детской
  вещи по сегменту, ценовая полоса) одной пачкой на магазин, трогая только изменившиеся строки;
- `effective_color` / `effective_color_sql` — ЕДИНСТВЕННОЕ правило «какой цвет у товара»:
  ответ Sonnet, если он есть (и тогда фид не читается вовсе); иначе слово фида с пониженным
  доверием и множителем веса, если включён `SHOP_COLOR_FEED_FALLBACK`; иначе цвета нет.
  Снимок в журнал решений, шкаф и будущее слагаемое цвета (Ф4) читают это правило, а не свои
  копии;
- `apply_sonnet` / `record_failure` — запись ответа a{pid} и неудач (зовёт `shop_frames`);
- `purge_store_derived` — снос производных данных нейронки по магазину (license 25.09 п. 4);
- `gc_attr_cache` — уборка кэша по картинке (license 25.09 п. 4);
- `coverage` — доля активного каталога с цветом по источникам (панель, пилот, приёмка Ф3).

Наружу отсюда ничего не уходит: всё про товары магазинов, о пользователях здесь нет ни поля.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Final

from sqlalchemy import (
    BigInteger,
    and_,
    any_,
    case,
    delete,
    exists,
    func,
    literal,
    or_,
    select,
    update,
)
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql.elements import ColumnElement

from app.core.config import Settings, get_settings
from app.models.enums import ShopProductStatus, WardrobeWarmth
from app.models.shop import ShopProduct, ShopStore
from app.models.shop_product_features import (
    SOURCE_FEED,
    SOURCE_SONNET,
    ShopAttrCache,
    ShopProductFeatures,
)
from app.services import shop_attr_lexicon as lex
from app.services import shop_color_map
from app.services.moderation import _ATTR_ENUMS, _STYLE_TAGS

_log = logging.getLogger("swap.shop.features")

#: Границы ценовых полос в рублях: полоса i — цена ниже `PRICE_BANDS[i]`, последняя — от 10 000.
#: Шкала фиксированная, а не квантили каталога: квантили переезжают каждое снятие, и признак
#: «ценовая полоса» у одной и той же вещи менялся бы без изменения цены. Детские вещи идут по
#: той же шкале — их коридор учится в своей линии профиля (KIDS_SHOP), а не отдельной шкалой.
PRICE_BANDS: Final = (1_000, 2_000, 3_500, 6_000, 10_000)
#: Значения пола вещи (Sonnet) и сегмента фида (без UNCLEAR: фид либо знает, либо молчит).
KIDS_GENDERS: Final = ("GIRL", "BOY", "UNISEX", "UNCLEAR")
FEED_GENDERS: Final = frozenset({"GIRL", "BOY", "UNISEX"})
#: Оси Sonnet, которые лежат колонками (девять осей модерации + тепло + пол + уверенности).
SONNET_SCALARS: Final = tuple(_ATTR_ENUMS)  # color_primary … material_look
#: Пачка апсерта: 11 параметров на строку (фид + текстовые оси), asyncpg держит до 32 767.
_UPSERT_CHUNK = 1_000


def price_band(price: int | None) -> int | None:
    if price is None or price <= 0:
        return None
    for i, bound in enumerate(PRICE_BANDS):
        if price < bound:
            return i
    return len(PRICE_BANDS)


def feed_values(prod: ShopProduct) -> tuple[str | None, str | None, int | None]:
    """(семья цвета по слову фида, пол детской вещи по сегменту, ценовая полоса)."""
    attrs = prod.attrs if isinstance(prod.attrs, dict) else {}
    word = attrs.get("color")
    color = shop_color_map.color_family(word) if isinstance(word, str) else None
    audience = attrs.get("audience")
    gender = audience if isinstance(audience, str) and audience in FEED_GENDERS else None
    return color, gender, price_band(prod.price)


# ── фид: ночное снятие ────────────────────────────────────────────────────────────────────────


async def refresh_store_feed(session: AsyncSession, store_id: int) -> int:
    """Признаки фида для всех не скрытых карточек магазина. Пишет только расхождения (новые
    строки и изменившиеся значения), Sonnet-часть строк не трогает. Возвращает число записанных
    строк. Вызывается в транзакции снятия, после применения каталога."""
    rows = (
        await session.execute(
            select(
                ShopProduct.id,
                ShopProduct.price,
                ShopProduct.attrs,
                ShopProduct.title,
                ShopProduct.description,
                ShopProductFeatures.product_id,
                ShopProductFeatures.feed_color,
                ShopProductFeatures.feed_gender,
                ShopProductFeatures.price_band,
                ShopProductFeatures.text_print,
                ShopProductFeatures.text_fit,
                ShopProductFeatures.text_silhouette,
                ShopProductFeatures.text_length,
            )
            .outerjoin(ShopProductFeatures, ShopProductFeatures.product_id == ShopProduct.id)
            .where(
                ShopProduct.store_id == store_id,
                ShopProduct.status != ShopProductStatus.HIDDEN,
            )
        )
    ).all()
    now = datetime.now(UTC)
    pending: list[dict[str, Any]] = []
    for pid, price, attrs, title, description, have, f_color, f_gender, f_band, *f_text in rows:
        stub = ShopProduct(price=price, attrs=attrs or {})
        color, gender, band = feed_values(stub)
        # Текстовые оси (поиск 02.10): теми же словарями, что разбирает запрос человека.
        text = lex.text_axes(title, description)
        fresh = (color, gender, band, *text.as_tuple())
        if have is not None and fresh == (f_color, f_gender, f_band, *f_text):
            continue
        pending.append(
            {
                "product_id": pid,
                "store_id": store_id,
                "source": SOURCE_FEED,
                "feed_color": color,
                "feed_gender": gender,
                "price_band": band,
                "text_print": text.print,
                "text_fit": text.fit,
                "text_silhouette": text.silhouette,
                "text_length": text.length,
                "updated_at": now,
            }
        )
    for start in range(0, len(pending), _UPSERT_CHUNK):
        chunk = pending[start : start + _UPSERT_CHUNK]
        stmt = insert(ShopProductFeatures).values(chunk)
        stmt = stmt.on_conflict_do_update(
            index_elements=[ShopProductFeatures.product_id],
            # `source` не трогаем: строка с ответом Sonnet остаётся Sonnet-строкой.
            set_={
                "store_id": stmt.excluded.store_id,
                "feed_color": stmt.excluded.feed_color,
                "feed_gender": stmt.excluded.feed_gender,
                "price_band": stmt.excluded.price_band,
                "text_print": stmt.excluded.text_print,
                "text_fit": stmt.excluded.text_fit,
                "text_silhouette": stmt.excluded.text_silhouette,
                "text_length": stmt.excluded.text_length,
                "updated_at": stmt.excluded.updated_at,
            },
        )
        await session.execute(stmt)
    return len(pending)


async def ensure_row(session: AsyncSession, prod: ShopProduct) -> ShopProductFeatures:
    """Строка признаков позиции (под локом вызывающего на `shop_products`); нет — заводится из
    фида. Нужна сбору партии: ответ Sonnet может прийти раньше первого ночного снятия."""
    color, gender, band = feed_values(prod)
    # INSERT … ON CONFLICT DO NOTHING, а не `session.add`: ночное снятие может завести ту же
    # строку параллельно, и дубль ключа уронил бы сбор всей партии.
    await session.execute(
        insert(ShopProductFeatures)
        .values(
            product_id=prod.id,
            store_id=prod.store_id,
            source=SOURCE_FEED,
            feed_color=color,
            feed_gender=gender,
            price_band=band,
        )
        .on_conflict_do_nothing(index_elements=[ShopProductFeatures.product_id])
    )
    row = await session.get(
        ShopProductFeatures, prod.id, with_for_update=True, populate_existing=True
    )
    if row is None:  # только что вставлена или уже была; сюда не попасть без гонки с удалением
        raise LookupError(f"shop_product_features row vanished for product {prod.id}")
    return row


# ── какой цвет читать ─────────────────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class EffectiveColor:
    family: str
    #: Доверие к цвету (у Sonnet — `color_confidence`, у фида — `SHOP_COLOR_FEED_CONFIDENCE`).
    confidence: float | None
    #: Множитель веса слагаемого цвета: 1 у Sonnet, `SHOP_COLOR_FEED_WEIGHT` у фида.
    weight: float
    source: str


#: Порог доверия к цвету в СКОРЕ (§12.2; тот же, что у Даром, `item_features.MIN_CONFIDENCE`).
#: Снимок в журнал решений порог не применяет — это факт «какой цвет мы считали у товара».
SCORE_MIN_CONFIDENCE: Final = 0.5


@dataclass(frozen=True, slots=True)
class ColorInputs:
    """Сырьё правила цвета без ORM-объекта: то, что кэширует `feed_profile.shop_features`, чтобы
    выключатель запасного пути читался при каждом скоре, а не застывал в кэше признаков.
    `source` — None, когда строки признаков ещё нет; `feed_color` тогда — по слову фида."""

    source: str | None
    color_primary: str | None
    color_confidence: float | None
    feed_color: str | None

    @classmethod
    def of(cls, row: ShopProductFeatures | None, prod: ShopProduct | None) -> ColorInputs:
        if row is not None:
            return cls(row.source, row.color_primary, row.color_confidence, row.feed_color)
        return cls(None, None, None, feed_values(prod)[0] if prod is not None else None)


def _effective(inp: ColorInputs, s: Settings) -> EffectiveColor | None:
    if inp.source == SOURCE_SONNET:
        if not inp.color_primary:
            return None  # Sonnet всегда вытесняет фид, даже когда цвета не разглядел
        return EffectiveColor(inp.color_primary, inp.color_confidence, 1.0, SOURCE_SONNET)
    if not s.shop_color_feed_fallback or not inp.feed_color:
        return None
    return EffectiveColor(
        inp.feed_color, s.shop_color_feed_confidence, s.shop_color_feed_weight, SOURCE_FEED
    )


def effective_color(
    row: ShopProductFeatures | None,
    prod: ShopProduct | None = None,
    settings: Settings | None = None,
) -> EffectiveColor | None:
    """Цвет товара по правилу источников (см. шапку). `prod` — запасной путь, когда строки
    признаков ещё нет (карточка не пережила ни одного снятия после выката)."""
    return _effective(ColorInputs.of(row, prod), settings or get_settings())


def score_color(inp: ColorInputs, settings: Settings | None = None) -> tuple[str, float] | None:
    """(семья, множитель веса) для слагаемого цвета в скоре: правило источников + порог доверия
    `SCORE_MIN_CONFIDENCE`. Вторая половина той же формулы — `score_color_sql`."""
    s = settings or get_settings()
    got = _effective(inp, s)
    if got is None or got.confidence is None or got.confidence < SCORE_MIN_CONFIDENCE:
        return None
    return got.family, got.weight


def effective_color_sql(settings: Settings | None = None) -> ColumnElement[Any]:
    """То же правило выражением SQL над `shop_product_features` (для колоды/скора, Ф4):
    семья цвета или NULL. Строки признаков нет — NULL (LEFT JOIN)."""
    s = settings or get_settings()
    f = ShopProductFeatures
    feed = f.feed_color if s.shop_color_feed_fallback else literal(None)
    return case((f.source == SOURCE_SONNET, f.color_primary), else_=feed)


# ── Правило ПО ОСИ: принт, посадка, силуэт, длина (поиск 02.10, 04-architecture.md §1) ───────
# Для цвета правило «строка Sonnet вытесняет фид целиком» верно (слово фида грязное). Для
# остальных осей оно сломало бы саму причину задачи: промпт Sonnet велит «не видно — null», а
# `SOLID` это полноценный ответ «без принта», и джинсы befree «с принтом на подворотах» при ответе
# `SOLID` по одному кадру исчезли бы из выдачи. Поэтому фильтр «есть принт» это объединение
# положительных свидетельств, значение принта — текст, если он назвал вид, иначе Sonnet; посадка,
# силуэт и длина — объявление магазина первым, Sonnet добирает молчащих. Ответ Sonnet читается
# только с уверенностью блока ≥ `SCORE_MIN_CONFIDENCE`, как в скоре.


def _sonnet_sure() -> ColumnElement[bool]:
    f = ShopProductFeatures
    return and_(f.source == SOURCE_SONNET, f.attrs_confidence >= SCORE_MIN_CONFIDENCE)


def has_print_sql() -> ColumnElement[bool]:
    """«Есть принт»: Sonnet назвал вид (не SOLID) ИЛИ текст магазина сказал про принт."""
    f = ShopProductFeatures
    return or_(
        and_(_sonnet_sure(), f.print.is_not(None), f.print != lex.PRINT_SOLID),
        and_(f.text_print.is_not(None), f.text_print != lex.PRINT_SOLID),
    )


def print_value_sql() -> ColumnElement[Any]:
    """Вид принта: текст, если назвал вид (не общее «принт»); иначе уверенный Sonnet; иначе NULL."""
    f = ShopProductFeatures
    named = and_(f.text_print.is_not(None), f.text_print.not_in((lex.PRINT_ANY, lex.PRINT_SOLID)))
    return case((named, f.text_print), (_sonnet_sure(), f.print), else_=literal(None))


def axis_value_sql(axis: str) -> ColumnElement[Any]:
    """Посадка / силуэт / длина: слово магазина первым, уверенный Sonnet добирает молчащих."""
    f = ShopProductFeatures
    text_col, sonnet_col = {
        lex.AXIS_FIT: (f.text_fit, f.fit),
        lex.AXIS_SILHOUETTE: (f.text_silhouette, f.silhouette),
        lex.AXIS_LENGTH: (f.text_length, f.length),
    }[axis]
    return func.coalesce(text_col, case((_sonnet_sure(), sonnet_col), else_=literal(None)))


async def load_row(session: AsyncSession, product_id: int) -> ShopProductFeatures | None:
    return await session.get(ShopProductFeatures, product_id)


def trusted_color(row: ShopProductFeatures | None, prod: ShopProduct) -> str | None:
    """Семья цвета, которой лента верит: правило источников + порог `SCORE_MIN_CONFIDENCE`, как у
    скора. Для снимка в журнал решений и счётчика уходов — профиль учит только такой цвет."""
    got = effective_color(row, prod)
    if got is None or got.confidence is None or got.confidence < SCORE_MIN_CONFIDENCE:
        return None
    return got.family


async def color_family_for(session: AsyncSession, prod: ShopProduct) -> str | None:
    """Семья цвета для снимка в журнал решений и счётчик уходов — с порогом доверия
    (`trusted_color`)."""
    return trusted_color(await load_row(session, prod.id), prod)


#: Подписи чипов колоды входа (холст `QuizSwipe`: «кэмел · классика»). Те же слова, что в CRM
#: (`frontend-admin/src/lib/fashion.ts`, `AXIS_VALUES`).
COLOR_RU: Final[dict[str, str]] = {
    "BLACK": "чёрный",
    "WHITE": "белый",
    "GREY": "серый",
    "BEIGE": "бежевый",
    "BROWN": "коричневый",
    "RED": "красный",
    "PINK": "розовый",
    "ORANGE": "оранжевый",
    "YELLOW": "жёлтый",
    "GREEN": "зелёный",
    "BLUE": "синий",
    "LIGHT_BLUE": "голубой",
    "PURPLE": "фиолетовый",
    "DENIM": "джинсовый",
    "METALLIC": "металлик",
    "MULTI": "разноцветный",
}
STYLE_RU: Final[dict[str, str]] = {
    "CASUAL": "кэжуал",
    "CLASSIC": "классика",
    "SPORTY": "спорт",
    "ROMANTIC": "романтика",
    "MINIMAL": "минимализм",
    "BOLD": "смелый",
}


def deck_tags(row: ShopProductFeatures | None, prod: ShopProduct) -> list[str]:
    """Чипы карточки колоды: цвет (только надёжный, `trusted_color`) и первый стиль от Sonnet.
    Нечего сказать — пусто, карточка без чипов."""
    out: list[str] = []
    family = trusted_color(row, prod)
    if family and family in COLOR_RU:
        out.append(COLOR_RU[family])
    styles = list(row.style_tags or []) if row is not None and row.source == SOURCE_SONNET else []
    if styles and styles[0] in STYLE_RU:
        out.append(STYLE_RU[styles[0]])
    return out


#: Слова названия, по которым видно тепло вещи, когда Sonnet её ещё не разбирал и в фиде нет
#: сезона (владелец 19.10: «летняя панама в конце октября»). Корни, а не формы слова.
_TITLE_LIGHT = re.compile(r"летн|пляжн|панам")
_TITLE_WARM = re.compile(r"зимн|утепл|пухов")


def product_warmth(row: ShopProductFeatures | None, prod: ShopProduct) -> WardrobeWarmth | None:
    """Тепло товара для погоды: ответ Sonnet, иначе сезон из фида («Лето», «Зима», «Демисезон»,
    списком через запятую), иначе слова названия. `None` — товар о тепле молчит (всесезонное,
    смешанное «лето + демисезон», пустой фид), и решает умолчание по категории у вызывающего."""
    if row is not None and row.warmth is not None and row.warmth in WardrobeWarmth.__members__:
        return WardrobeWarmth(row.warmth)
    raw = (prod.attrs or {}).get("season")
    parts = {p.strip() for p in str(raw or "").lower().split(",") if p.strip()}
    if parts and not any(p.startswith("всесезон") for p in parts):
        summer = any(p.startswith("лет") for p in parts)
        winter = any(p.startswith("зим") for p in parts)
        if summer and not winter and all(p.startswith("лет") for p in parts):
            return WardrobeWarmth.LIGHT
        if winter and not summer:
            return WardrobeWarmth.WARM
        if not summer and not winter:
            return WardrobeWarmth.MID  # демисезон, осень, весна
    title = (prod.title or "").lower()
    if _TITLE_WARM.search(title):
        return WardrobeWarmth.WARM
    if _TITLE_LIGHT.search(title):
        return WardrobeWarmth.LIGHT
    if "демисезон" in title:
        return WardrobeWarmth.MID
    return None


def wardrobe_attrs(
    row: ShopProductFeatures | None,
    prod: ShopProduct,
    settings: Settings | None = None,
) -> tuple[dict[str, Any] | None, WardrobeWarmth | None]:
    """Блок визуальных осей и тепло для вещи, заведённой в шкаф из магазина (план ленты 25.09:
    «add_shop_product пишет цвет»). Форма блока — как у `moderation.parse_visual_attrs`, чтобы
    шкаф читал вещь из магазина тем же кодом, что свою. Ответ Sonnet — весь блок; только фид —
    одна ось цвета с доверием запасного пути; ничего — None (как было)."""
    s = settings or get_settings()
    if row is not None and row.source == SOURCE_SONNET:
        block: dict[str, Any] = {name: getattr(row, name) for name in SONNET_SCALARS}
        block["style_tags"] = list(row.style_tags or [])
        block["attrs_confidence"] = row.attrs_confidence
        warmth = (
            WardrobeWarmth(row.warmth)
            if row.warmth is not None and row.warmth in WardrobeWarmth.__members__
            else None
        )
        if not block["style_tags"] and not any(block[n] for n in SONNET_SCALARS):
            return None, warmth
        return block, warmth
    color = effective_color(row, prod, s)
    if color is None:
        return None, None
    block = dict.fromkeys(SONNET_SCALARS)
    block["color_primary"] = color.family
    block["style_tags"] = []
    block["attrs_confidence"] = color.confidence
    return block, None


# ── Sonnet: запись ответа и неудач ────────────────────────────────────────────────────────────


def apply_sonnet(  # noqa: PLR0913 — поля происхождения ответа
    row: ShopProductFeatures,
    attrs: dict[str, Any],
    *,
    sig: str,
    cache_key: str | None,
    model: str | None,
    batch_id: str | None,
    version: int,
) -> None:
    """Ответ a{pid} (уже провалидированный `shop_frames.parse_attr_result`) в строку признаков.
    Цвет фида остаётся рядом — для сверки, не для чтения."""
    for name in SONNET_SCALARS:
        setattr(row, name, attrs.get(name))
    row.style_tags = [t for t in attrs.get("style_tags") or [] if t in _STYLE_TAGS]
    row.attrs_confidence = attrs.get("attrs_confidence")
    row.color_confidence = attrs.get("color_confidence")
    row.warmth = attrs.get("warmth")
    row.kids_gender = attrs.get("kids_gender")
    row.source = SOURCE_SONNET
    row.version = version
    row.sig = sig
    row.cache_key = cache_key
    row.model = model
    row.batch_id = batch_id
    row.attrs_at = datetime.now(UTC)
    row.attempts = 0
    row.attempt_sig = None
    row.error = None


def record_failure(row: ShopProductFeatures, *, sig: str, error: str) -> None:
    """Неудача a{pid} на этот набор кадров: попытки копятся, пока набор тот же."""
    row.attempts = (int(row.attempts or 0) if row.attempt_sig == sig else 0) + 1
    row.attempt_sig = sig
    row.error = error[:120]


def sonnet_is_current(row: ShopProductFeatures | None, sig: str, version: int) -> bool:
    return (
        row is not None
        and row.source == SOURCE_SONNET
        and int(row.version or 0) >= version
        and row.sig == sig
    )


# ── Кэш по картинке ───────────────────────────────────────────────────────────────────────────


async def cache_get(session: AsyncSession, key: str, version: int) -> dict[str, Any] | None:
    hit = await session.get(ShopAttrCache, key)
    if hit is None or int(hit.version) < version:
        return None
    return dict(hit.attrs)


async def cache_put(  # noqa: PLR0913
    session: AsyncSession,
    key: str,
    *,
    attrs: dict[str, Any],
    version: int,
    store_id: int,
    model: str | None,
) -> None:
    """Запись кэша (новая или обновлённая); магазин добавляется к происхождению."""
    now = datetime.now(UTC)
    stmt = insert(ShopAttrCache).values(
        key=key,
        version=version,
        attrs=attrs,
        store_ids=[store_id],
        model=model,
        last_used_at=now,
    )
    stmt = stmt.on_conflict_do_update(
        index_elements=[ShopAttrCache.key],
        set_={
            "version": stmt.excluded.version,
            "attrs": stmt.excluded.attrs,
            "model": stmt.excluded.model,
            "last_used_at": now,
            "store_ids": _with_store(store_id),
        },
    )
    await session.execute(stmt)


def _has_store(store_id: int) -> ColumnElement[bool]:
    return literal(store_id, BigInteger) == any_(ShopAttrCache.store_ids)


def _with_store(store_id: int) -> ColumnElement[Any]:
    """`store_ids` записи кэша с этим магазином (без повторов)."""
    return case(
        (_has_store(store_id), ShopAttrCache.store_ids),
        else_=func.array_append(ShopAttrCache.store_ids, store_id),
    )


async def cache_touch(session: AsyncSession, key: str, store_id: int) -> None:
    """Попадание в кэш: свежесть и магазин в происхождение."""
    await session.execute(
        update(ShopAttrCache)
        .where(ShopAttrCache.key == key)
        .values(last_used_at=datetime.now(UTC), store_ids=_with_store(store_id))
    )


async def gc_attr_cache(session: AsyncSession, settings: Settings | None = None) -> int:
    """Удалить записи кэша, на которые давно не ссылается ни одна активная или распроданная
    позиция (license 25.09 п. 4). «Давно» — `SHOP_ATTR_CACHE_TTL_DAYS` с последнего
    использования: свежую запись держим, даже если позиция на время ушла из фида."""
    s = settings or get_settings()
    now = datetime.now(UTC)
    cutoff = now - timedelta(days=s.shop_attr_cache_ttl_days)
    referenced = exists().where(
        ShopProductFeatures.cache_key == ShopAttrCache.key,
        ShopProduct.id == ShopProductFeatures.product_id,
        ShopProduct.status.in_([ShopProductStatus.ACTIVE, ShopProductStatus.SOLD_OUT]),
    )
    # Срок считается с последней ССЫЛКИ, а не с последнего попадания: запись, на которую живая
    # позиция ссылалась два месяца, после ухода позиции живёт ещё TTL (вернулась — не платим
    # второй раз), а не удаляется тем же проходом. Отметка раз в сутки, чтобы не переписывать
    # весь кэш каждым проходом.
    await session.execute(
        update(ShopAttrCache)
        .where(ShopAttrCache.last_used_at < now - timedelta(days=1), referenced)
        .values(last_used_at=now)
    )
    res = await session.execute(
        delete(ShopAttrCache).where(ShopAttrCache.last_used_at < cutoff, ~referenced)
    )
    return int(getattr(res, "rowcount", 0) or 0)


# ── Снос по магазину (license 25.09 п. 4) ─────────────────────────────────────────────────────


async def purge_store_derived(session: AsyncSession, connector_key: str) -> dict[str, int]:
    """Претензия сети или магазина: стереть всё, что нейронка вывела из фото этого магазина, и
    больше не спрашивать. Порядок кадров и рамки (`frame_analysis`) — NULL; Sonnet-часть
    признаков — стёрта (строки остаются на фиде); магазин убирается из происхождения записей
    кэша, записи без других магазинов удаляются; `ai_processing_disabled` ставится, и ни один
    из трёх видов запросов этот магазин больше не берёт. Снимается флаг только руками (SQL),
    это осознанно. Вызывающий коммитит."""
    store = await session.scalar(
        select(ShopStore).where(ShopStore.connector_key == connector_key).with_for_update()
    )
    if store is None:
        raise ValueError(f"unknown store {connector_key!r}")
    store.ai_processing_disabled = True
    frames = await session.execute(
        update(ShopProduct)
        .where(ShopProduct.store_id == store.id, ShopProduct.frame_analysis.is_not(None))
        .values(frame_analysis=None)
    )
    wiped: dict[str, Any] = dict.fromkeys(SONNET_SCALARS)
    wiped.update(
        style_tags=None,
        attrs_confidence=None,
        color_confidence=None,
        warmth=None,
        kids_gender=None,
        version=0,
        sig=None,
        cache_key=None,
        model=None,
        batch_id=None,
        attrs_at=None,
        attempts=0,
        attempt_sig=None,
        error=None,
    )
    feats = await session.execute(
        update(ShopProductFeatures)
        .where(
            ShopProductFeatures.store_id == store.id,
            ShopProductFeatures.source == SOURCE_SONNET,
        )
        .values(source=SOURCE_FEED, **wiped)
    )
    await session.execute(
        update(ShopAttrCache)
        .where(_has_store(store.id))
        .values(store_ids=func.array_remove(ShopAttrCache.store_ids, store.id))
    )
    cache = await session.execute(
        delete(ShopAttrCache).where(func.cardinality(ShopAttrCache.store_ids) == 0)
    )
    out = {
        "store_id": int(store.id),
        "frames_cleared": int(getattr(frames, "rowcount", 0) or 0),
        "features_cleared": int(getattr(feats, "rowcount", 0) or 0),
        "cache_deleted": int(getattr(cache, "rowcount", 0) or 0),
    }
    _log.warning("shop features: derived data purged for %s: %s", connector_key, out)
    return out


# ── Покрытие ──────────────────────────────────────────────────────────────────────────────────


async def coverage(
    session: AsyncSession,
    settings: Settings | None = None,
    *,
    store_ids: Sequence[int] | None = None,
) -> dict[str, int]:
    """Активный каталог: всего, с цветом от Sonnet, с цветом только из фида (при включённом
    запасном пути), без цвета, без строки признаков. Для панели и приёмки Ф3."""
    s = settings or get_settings()
    f = ShopProductFeatures
    sonnet = and_(f.source == SOURCE_SONNET, f.color_primary.is_not(None))
    feed = and_(f.source == SOURCE_FEED, f.feed_color.is_not(None))
    q = (
        select(
            func.count(),
            func.count().filter(sonnet),
            func.count().filter(feed),
            func.count().filter(f.product_id.is_(None)),
        )
        .select_from(ShopProduct)
        .outerjoin(f, f.product_id == ShopProduct.id)
        .where(ShopProduct.status == ShopProductStatus.ACTIVE)
    )
    if store_ids is not None:
        q = q.where(ShopProduct.store_id.in_(list(store_ids)))
    total, n_sonnet, n_feed, n_missing = (await session.execute(q)).one()
    with_feed = int(n_feed) if s.shop_color_feed_fallback else 0
    return {
        "active": int(total),
        "color_sonnet": int(n_sonnet),
        "color_feed": with_feed,
        "no_color": int(total) - int(n_sonnet) - with_feed,
        "no_row": int(n_missing),
    }
