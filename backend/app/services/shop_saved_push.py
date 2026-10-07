"""Пуши по сохранённому в Shop: «подешевела» и «нет в продаже, нашли похожую» (владелец 04–05.10,
холст «Shop: дуэль и ответы вещей», ряд 3).

Правила холста:
- окно — с 9 до 11 по времени города человека, каждый день, выходные тоже;
- не больше одного такого пуша в день и трёх за скользящие семь дней;
- порядок поводов: подешевела, образ (отдельный релиз), нет в продаже;
- «подешевела» — цена ниже сохранённой на 10 % и не меньше чем на 300 ₽; цена берётся живая на
  момент отправки, после ночного снятия фида — это и есть «утром перепроверяем»;
- «нет в продаже» — пишем, только если нашлась похожая (`find_similar`), иначе молчим;
- текст «подешевела» с категорией и магазином: «Джинсы из Befree и ещё 3 вещи из сохранённых
  стали дешевле.» (владелец 05.10; расхождение с п. 4.1а политики он принял). Цены в тексте нет.

Память о том, о чём уже писали, — в Valkey: по «подешевела» запоминается цена, о которой
сообщили (повторно пишем только о новом падении), по «нет в продаже» — сам товар. Упавший
брокер в худшем случае повторит пуш, а не уронит рассылку; потолок дня держит и `push:sent` в
`push_service`.
"""

from __future__ import annotations

import logging
import math
import re
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any
from zoneinfo import ZoneInfo

from redis.asyncio import Redis
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import get_settings
from app.models.device_token import DeviceToken
from app.models.enums import ShopProductStatus
from app.models.shop import ShopFavorite, ShopProduct, ShopStore, ShopSwipeLeft
from app.models.user import User
from app.services import feed_profile, push_service, shop_look_card, shop_service
from app.services.storage import StorageProvider

_log = logging.getLogger(__name__)

PRICE_DROP = "shop:price_drop"
LOOK = "shop:look"
GONE = "shop:gone"

#: Окно отправки по местному времени: часы 9 и 10, то есть с 9:00 до 11:00.
WINDOW_HOURS = frozenset({9, 10})
#: «Подешевела»: доля и рубли — оба порога сразу.
DROP_SHARE = 0.10
DROP_MIN_RUB = 300
#: Потолки: один пуш в день, три за скользящие семь дней.
WEEK_MAX = 3
WEEK_SEC = 7 * 86_400
#: Сколько пропавших вещей проверяем на похожую за один проход по человеку.
GONE_CHECK_MAX = 3
#: Похожая — цена в пределах ±30 % от сохранённой.
SIMILAR_PRICE_BAND = 0.30
SIMILAR_POOL = 200
#: Веса совпадений для похожей — те же, что у «Похожих» в ленте Даром (`feed_deck._SIMILAR_W`).
SIMILAR_W: dict[str, float] = {"color1": 2.0, "style": 1.0, "print": 1.0, "silhouette": 0.5}
#: Срок памяти о том, о чём писали.
MEMORY_SEC = 120 * 86_400
#: Тело пуша не длиннее этого (правило `push_copy`): длинный магазин выпадает из текста.
BODY_MAX = 90


#: Часовые пояса 31 города (`geo.CITY_CENTERS`) — для окна 9–11 «по городу человека». Отдельно
#: от `push_service._CITY_TZ`: там на этой же карте стоят тихие часы, а они по правилам проекта
#: считаются по Москве, и расширять ту карту значило бы молча сдвинуть их всем остальным пушам.
CITY_TZ: dict[str, str] = {
    "Москва": "Europe/Moscow",
    "Санкт-Петербург": "Europe/Moscow",
    "Казань": "Europe/Moscow",
    "Нижний Новгород": "Europe/Moscow",
    "Ростов-на-Дону": "Europe/Moscow",
    "Краснодар": "Europe/Moscow",
    "Воронеж": "Europe/Moscow",
    "Ярославль": "Europe/Moscow",
    "Махачкала": "Europe/Moscow",
    "Сочи": "Europe/Moscow",
    "Волгоград": "Europe/Volgograd",
    "Саратов": "Europe/Saratov",
    "Самара": "Europe/Samara",
    "Тольятти": "Europe/Samara",
    "Ижевск": "Europe/Samara",
    "Ульяновск": "Europe/Ulyanovsk",
    "Уфа": "Asia/Yekaterinburg",
    "Екатеринбург": "Asia/Yekaterinburg",
    "Челябинск": "Asia/Yekaterinburg",
    "Пермь": "Asia/Yekaterinburg",
    "Тюмень": "Asia/Yekaterinburg",
    "Оренбург": "Asia/Yekaterinburg",
    "Омск": "Asia/Omsk",
    "Новосибирск": "Asia/Novosibirsk",
    "Томск": "Asia/Tomsk",
    "Барнаул": "Asia/Barnaul",
    "Кемерово": "Asia/Novokuznetsk",
    "Красноярск": "Asia/Krasnoyarsk",
    "Иркутск": "Asia/Irkutsk",
    "Хабаровск": "Asia/Vladivostok",
    "Владивосток": "Asia/Vladivostok",
}


def local_now(city: str | None, now: datetime) -> datetime:
    """Местное время человека. Город не из списка — Москва, как у остальных пушей."""
    try:
        return now.astimezone(ZoneInfo(CITY_TZ.get(city or "", "Europe/Moscow")))
    except Exception:  # noqa: BLE001 — tzdata в образе есть; фолбэк лишь бы не слать ночью
        return push_service.local_now(city, now=now)


def _day_key(uid: int, day: str) -> str:
    return f"shop:savedpush:day:{uid}:{day}"


def _week_key(uid: int) -> str:
    return f"shop:savedpush:week:{uid}"


def _drop_key(uid: int) -> str:
    return f"shop:savedpush:drop:{uid}"


def _look_key(uid: int) -> str:
    return f"shop:savedpush:look:{uid}"


def _gone_key(uid: int) -> str:
    return f"shop:savedpush:gone:{uid}"


# ── Текст «подешевела» ──────────────────────────────────────────────────────────────────────

_WORD = re.compile(r"[A-Za-zА-Яа-яЁё-]+")


_ADJ_END = ("ый", "ий", "ой", "ая", "яя", "ое", "ее", "ые", "ие")


def category_word(title: str) -> str | None:
    """Категория в именительном падеже — первое существительное названия: у фидов магазинов
    это первое слово («Джемпер флисовый…»), у своих вещей человек пишет и «Чёрные ботильоны»,
    поэтому прилагательные пропускаются. Латиница и короче трёх букв — не категория (бренд,
    артикул): тогда текст без подстановки."""
    for m in _WORD.finditer(title or ""):
        word = m.group(0)
        if len(word) < 3 or not re.match(r"[А-Яа-яЁё]", word):
            return None
        if word.lower().endswith(_ADJ_END):
            continue
        return word[:1].upper() + word[1:].lower()
    return None


def became_cheaper(word: str) -> str:
    """Глагол по роду и числу по окончанию слова: «джинсы стали», «куртка стала», «платье стало»,
    «джемпер стал». Для названий одежды окончание надёжно определяет род."""
    w = word.lower()
    if w.endswith(("ы", "и")):
        return "стали"
    if w.endswith(("а", "я")):
        return "стала"
    if w.endswith(("о", "е", "ё")):
        return "стало"
    return "стал"


def things(n: int) -> str:
    """«1 вещь, 2–4 вещи, 5+ вещей», с исключением 11–14."""
    if 11 <= n % 100 <= 14:
        return "вещей"
    if n % 10 == 1:
        return "вещь"
    if 2 <= n % 10 <= 4:
        return "вещи"
    return "вещей"


def price_drop_body(title: str, store: str, others: int) -> str | None:
    """«Джинсы из Befree и ещё 3 вещи из сохранённых стали дешевле.» / «Платье из Love Republic
    стало дешевле.» `None` — подставить нечего, уйдёт типовой текст."""
    word = category_word(title)
    if word is None:
        return None
    for src in (f" из {store}" if store else "", ""):
        if others > 0:
            body = f"{word}{src} и ещё {others} {things(others)} из сохранённых стали дешевле."
        else:
            body = f"{word}{src} {became_cheaper(word)} дешевле."
        if len(body) <= BODY_MAX:
            return body
    return None


def is_drop(saved_price: int, price: int) -> bool:
    drop = saved_price - price
    return drop >= DROP_MIN_RUB and drop >= math.ceil(saved_price * DROP_SHARE)


# ── Поводы ──────────────────────────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class Drop:
    product_id: int
    title: str
    store: str
    price: int
    drop: int


async def price_drops(
    session: AsyncSession, *, user_id: int, notified: dict[int, int]
) -> list[Drop]:
    """Сохранённые в продаже, подешевевшие по правилу холста, о которых ещё не писали (или с тех
    пор подешевели ещё). Самое большое падение первым."""
    rows = (
        await session.execute(
            select(ShopFavorite.saved_price, ShopProduct, ShopStore)
            .join(ShopProduct, ShopProduct.id == ShopFavorite.product_id)
            .join(ShopStore, ShopStore.id == ShopProduct.store_id)
            .where(
                ShopFavorite.user_id == user_id,
                ShopProduct.status == ShopProductStatus.ACTIVE,
                *shop_service._on_sale_where(),
                *shop_service._store_live_where(),
                ShopFavorite.saved_price - ShopProduct.price >= DROP_MIN_RUB,
            )
        )
    ).all()
    out: list[Drop] = []
    for saved, prod, st in rows:
        if not is_drop(int(saved), int(prod.price)):
            continue
        before = notified.get(int(prod.id))
        if before is not None and int(prod.price) >= before:
            continue
        out.append(
            Drop(int(prod.id), prod.title, st.name, int(prod.price), int(saved) - int(prod.price))
        )
    out.sort(key=lambda d: (-d.drop, d.product_id))
    return out


async def gone_saved(
    session: AsyncSession, *, user_id: int, notified: set[int]
) -> list[tuple[ShopProduct, ShopStore, int]]:
    """Сохранённые, которых больше нет в продаже (распроданы, сняты с фида, магазин выключен), о
    которых ещё не писали. Свежие пропажи первыми."""
    rows = (
        await session.execute(
            select(ShopProduct, ShopStore, ShopFavorite.saved_price)
            .join(ShopFavorite, ShopFavorite.product_id == ShopProduct.id)
            .join(ShopStore, ShopStore.id == ShopProduct.store_id)
            .where(ShopFavorite.user_id == user_id)
            .order_by(ShopProduct.last_seen_at.desc().nulls_last(), ShopProduct.id.desc())
        )
    ).all()
    out: list[tuple[ShopProduct, ShopStore, int]] = []
    for prod, st, saved in rows:
        if int(prod.id) in notified:
            continue
        on_sale = (
            prod.status == ShopProductStatus.ACTIVE
            and prod.available
            and shop_service._store_live(st)
            and prod.missing_streak < get_settings().shop_feed_hide_after_misses
        )
        if not on_sale:
            out.append((prod, st, int(saved)))
    return out


async def find_similar(
    session: AsyncSession, *, user_id: int, prod: ShopProduct, store: ShopStore, saved_price: int
) -> int | None:
    """Похожая на пропавшую (правила холста): та же атомарная категория и ветка, в продаже, цена
    в пределах ±30 % от сохранённой, не смахнута влево и не в сохранённых. Ближайшая по признакам
    (веса как у «Похожих» в Даром), при равенстве — ближе по цене. Совпадения одной категории
    мало: нужен хотя бы цвет или стиль. `None` — похожей нет, и пуша не будет."""
    if not prod.category_key:
        return None
    lo = math.floor(saved_price * (1 - SIMILAR_PRICE_BAND))
    hi = math.ceil(saved_price * (1 + SIMILAR_PRICE_BAND))
    saved_ids = select(ShopFavorite.product_id).where(ShopFavorite.user_id == user_id)
    skipped_ids = select(ShopSwipeLeft.product_id).where(
        ShopSwipeLeft.user_id == user_id, ShopSwipeLeft.until > func.now()
    )
    rows = (
        await session.execute(
            select(ShopProduct, ShopStore)
            .join(ShopStore, ShopStore.id == ShopProduct.store_id)
            .where(
                ShopProduct.category_key == prod.category_key,
                ShopProduct.id != prod.id,
                ShopProduct.status == ShopProductStatus.ACTIVE,
                ShopProduct.price.between(lo, hi),
                *shop_service._on_sale_where(),
                *shop_service._store_live_where(),
                ShopProduct.id.not_in(saved_ids),
                ShopProduct.id.not_in(skipped_ids),
            )
            .order_by(ShopProduct.id.desc())
            .limit(SIMILAR_POOL)
        )
    ).all()
    branch = shop_service.product_branch(prod, store)
    pool = [p for p, st in rows if shop_service.product_branch(p, st) == branch]
    if not pool:
        return None
    feats = await feed_profile.shop_features(session, [prod.id, *(p.id for p in pool)])
    anchor = dict(feats[prod.id].attrs) if prod.id in feats else {}
    if not anchor.get("color1") and not anchor.get("style"):
        return None
    best: tuple[float, int, int] | None = None
    best_id: int | None = None
    for p in pool:
        theirs = dict(feats[p.id].attrs) if p.id in feats else {}
        if not any(anchor.get(f) and anchor[f] == theirs.get(f) for f in ("color1", "style")):
            continue
        score = sum(w for f, w in SIMILAR_W.items() if anchor.get(f) and anchor[f] == theirs.get(f))
        key = (-score, abs(int(p.price) - saved_price), -int(p.id))
        if best is None or key < best:
            best = key
            best_id = int(p.id)
    return best_id


# ── Проход ──────────────────────────────────────────────────────────────────────────────────


async def _candidates(session: AsyncSession) -> list[tuple[int, str | None]]:
    """Люди с сохранённым в Shop, живые, с согласием и токеном устройства."""
    rows = (
        await session.execute(
            select(User.id, User.city).where(
                User.deleted_at.is_(None),
                User.trans_border_consent.is_(True),
                User.id.in_(select(ShopFavorite.user_id).distinct()),
                User.id.in_(select(DeviceToken.user_id).distinct()),
            )
        )
    ).all()
    return [(int(uid), city) for uid, city in rows]


async def _week_count(redis: Redis, uid: int, now: datetime) -> int:
    key = _week_key(uid)
    await redis.zremrangebyscore(key, 0, now.timestamp() - WEEK_SEC)
    return int(await redis.zcard(key))


async def run(
    sm: async_sessionmaker[AsyncSession],
    redis: Redis,
    *,
    now: datetime | None = None,
    storage: StorageProvider | None = None,
) -> dict[str, int]:
    """Один проход: каждому, у кого сейчас окно 9–11, — не больше одного пуша. Зовётся кроном
    раз в час; повтор в том же окне упирается в дневной ключ."""
    now = now or datetime.now(UTC)
    stats = {"users": 0, "price_drop": 0, "look": 0, "gone": 0, "no_similar": 0, "capped": 0}
    async with sm() as session:
        people = await _candidates(session)
    for uid, city in people:
        local = local_now(city, now)
        if local.hour not in WINDOW_HOURS:
            continue
        stats["users"] += 1
        try:
            day = local.date().isoformat()
            if await redis.exists(_day_key(uid, day)):
                continue
            if await _week_count(redis, uid, now) >= WEEK_MAX:
                stats["capped"] += 1
                continue
            sent = await _one(
                sm, redis, uid=uid, day=day, local=local, stats=stats, storage=storage
            )
            if sent:
                await redis.set(_day_key(uid, day), "1", ex=2 * 86_400)
                await redis.zadd(_week_key(uid), {f"{now.timestamp()}": now.timestamp()})
                await redis.expire(_week_key(uid), WEEK_SEC)
        except Exception:  # noqa: BLE001 — один человек не роняет рассылку остальным
            _log.warning("shop saved push failed for one user", exc_info=True)
    return stats


async def _one(
    sm: async_sessionmaker[AsyncSession],
    redis: Redis,
    *,
    uid: int,
    day: str,
    local: datetime,
    stats: dict[str, Any],
    storage: StorageProvider | None,
) -> bool:
    raw = await redis.hgetall(_drop_key(uid))  # type: ignore[misc]
    notified_drop = {int(k): int(v) for k, v in (raw or {}).items()}
    async with sm() as session:
        drops = await price_drops(session, user_id=uid, notified=notified_drop)
    if drops:
        top = drops[0]
        body = price_drop_body(top.title, top.store, len(drops) - 1)
        res = await push_service.notify(
            sm,
            user_ids=[uid],
            event_type=PRICE_DROP,
            entity_id=top.product_id,
            dedup=day,
            window_checked=True,
            body=body,
        )
        if res.sent > 0:
            await redis.hset(_drop_key(uid), mapping={str(d.product_id): d.price for d in drops})  # type: ignore[misc]
            await redis.expire(_drop_key(uid), MEMORY_SEC)
            stats["price_drop"] += 1
            return True
        return False

    # Второй повод — образ с вещью из сохранённых (тот же подборщик, что у карточки в колоде;
    # погоду пуш не ждёт). Один и тот же состав не присылаем дважды. Без гардероба экрана образа
    # нет (404), а уже унесённый в шкаф образ экран не покажет — о таких не пишем (tester 07.10).
    if storage is not None and get_settings().wardrobe_enabled:
        applied = await shop_look_card.applied_signatures(redis, uid)
        async with sm() as session:
            card = await shop_look_card.build(
                session, storage, user_id=uid, c=None, local_today=local, skip_signatures=applied
            )
        if card is not None and await redis.get(_look_key(uid)) != card.signature:
            res = await push_service.notify(
                sm, user_ids=[uid], event_type=LOOK, entity_id=0, dedup=day, window_checked=True
            )
            if res.sent > 0:
                await redis.set(_look_key(uid), card.signature, ex=MEMORY_SEC)
                stats["look"] += 1
                return True
            return False

    gone_raw = await redis.smembers(_gone_key(uid))  # type: ignore[misc]
    notified_gone = {int(m) for m in (gone_raw or set())}
    async with sm() as session:
        gone = await gone_saved(session, user_id=uid, notified=notified_gone)
        for prod, st, saved in gone[:GONE_CHECK_MAX]:
            similar = await find_similar(
                session, user_id=uid, prod=prod, store=st, saved_price=saved
            )
            if similar is None:
                stats["no_similar"] += 1
                continue
            res = await push_service.notify(
                sm,
                user_ids=[uid],
                event_type=GONE,
                entity_id=similar,
                dedup=day,
                window_checked=True,
            )
            if res.sent > 0:
                await redis.sadd(_gone_key(uid), str(prod.id))  # type: ignore[misc]
                await redis.expire(_gone_key(uid), MEMORY_SEC)
                stats["gone"] += 1
                return True
            return False
    return False
