"""Wardrobe CRUD (D-66): add own / from-feed garments, toggle background, mini-tag, delete, retry.

Photos are private wardrobe/ SNAPSHOTS — a FEED_ITEM copies the source Item's photo + title at
add-time, so the wardrobe survives the item leaving the feed / the D-15 purge / a deleted Item.
Thin service: the router commits and enqueues bg-removal after a fresh add / retry.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import ColumnElement, exists, func, literal, or_, select, tuple_, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.errors import AppError
from app.models.category import Category
from app.models.deal import Deal
from app.models.enums import (
    BgStatus,
    DealStatus,
    ItemStatus,
    LookSlot,
    WardrobeDisplayMode,
    WardrobeReviewDecision,
    WardrobeSourceType,
    WardrobeWarmth,
)
from app.models.item import Item
from app.models.look import Look
from app.models.look_item import LookItem
from app.models.shop import ShopProduct
from app.models.user import User
from app.models.wardrobe_custom_category import WardrobeCustomCategory
from app.models.wardrobe_drawer_pref import WardrobeDrawerPref
from app.models.wardrobe_item import WardrobeItem
from app.services import analytics, shop_features, shop_frames, shop_media
from app.services.images import FEED_EXTRA_FORMATS, process_image_async, process_image_full_async
from app.services.moderation import parse_visual_attrs
from app.services.storage import StorageProvider, storage_key
from app.services.weather_score import default_warmth

# Модерационные статусы, где даже ВЛАДЕЛЕЦ не может добавить свою же вещь в гардероб — снимок
# рано снимать: категория/состояние ещё не подтверждены (PENDING/NEEDS_REVIEW) или вещь отклонена
# (REJECTED). Отдельно от предиката видимости в add_feed_item — тот решает «видно ли вообще»,
# этот — «можно ли снапшотить, раз уже видно».
_NOT_ADDABLE = (ItemStatus.PENDING, ItemStatus.NEEDS_REVIEW, ItemStatus.REJECTED)

# D-94: имя кастомной категории уходит в Haiku-промпт детекта → NFKC + whitelist символов (буквы/
# цифры/пробел/дефис), никакой пунктуации, zero-width и управляющих — это и анти-инъекция, и
# защита uniq-индекса от визуально неотличимых дублей (гейт BA 2026-08-15), и опрятные бирки.
_CUSTOM_NAME_JUNK = re.compile(r"[^\w \-]", re.UNICODE)

# Разрешённые значения group_key на записи (гейт BA: раньше поле принимало любую строку ≤32).
# 10 модераторских групп + sentinel OTHER (D-93 batch-фолбэк пишет его в БД).
#
# ⚠️ ДОБАВЛЯЕШЬ СЮДА ГРУППУ — ДОБАВЬ ЕЙ КРИВУЮ В `services/weather_score.py::_CURVES`.
# Погодная сортировка гардероба (§3.3-owner) ключуется ровно на этих строках. Незнакомая группа
# НЕ роняет запрос и НЕ пишет в лог — она молча получает нейтральные 50 и навсегда встаёт ровно
# посередине выдачи: ни в жару, ни в мороз её не видно ни сверху, ни снизу. Тест
# `test_weather_score.py::test_every_allowed_group_key_has_a_curve` держит оба списка вместе,
# так что рассинхрон упадёт на CI, а не всплывёт через месяц как «странная сортировка».
#
# Это про ГРУППЫ, а не про категории: новая тонкая категория (Джинсы, Юбки) весов не трогает,
# пока ложится в существующую группу — вес берётся с группы. Правки требует только новая группа.
_ALLOWED_GROUP_KEYS = frozenset(
    {
        "TOPS",
        "BOTTOMS",
        "DRESSES",
        "OUTERWEAR",
        "FOOTWEAR",
        "BAGS",
        "ACCESSORIES",
        "UNDERWEAR_HOME",
        "SWIMWEAR",
        "KIDS",
        "OTHER",
    }
)


# Группа вещи → слот образа. ЗЕРКАЛО `mobile/src/lib/wardrobe.ts::derivedSlot` — клиент считает
# слот сам и шлёт его в теле запроса, поэтому расхождение здесь означало бы, что сервер отвергает
# то, что клиент считает нормальным (или наоборот молча пропускает мусор).
#
# До 2026-08-25 этой карты на бэке не было ВООБЩЕ: `look_service.set_item` брал слот из тела
# запроса и ни разу не читал `group_key`. То есть прямым PUT кроссовок клался в слот `DRESS`.
#
# Ненадеваемое (сумки, аксессуары, бельё, купальники, детское, нераспознанное) — `ACCESSORY`: в
# цепочку примерки не идёт, но в коллаже участвует. Это НЕ то же самое, что «годится для
# автоподбора»: там список у́же, см. `AUTO_SUGGEST_GROUPS`.
GROUP_TO_SLOT: dict[str, LookSlot] = {
    "TOPS": LookSlot.TOP,
    "OUTERWEAR": LookSlot.OUTERWEAR,
    "BOTTOMS": LookSlot.BOTTOM,
    "DRESSES": LookSlot.DRESS,
    "FOOTWEAR": LookSlot.FOOTWEAR,
}

# Группы, которые АВТОПОДБОР имеет право предлагать. Ýже, чем `GROUP_TO_SLOT`, и намеренно:
# детское (owner-запрет D-57), бельё, купальники и «не распознано» человек кладёт в образ сам,
# если хочет, но система предлагать их не должна — цена ошибки здесь не «неудачный образ», а
# «приложение предложило мне надеть чужие детские штаны».
AUTO_SUGGEST_GROUPS: frozenset[str] = frozenset(
    {"TOPS", "OUTERWEAR", "BOTTOMS", "DRESSES", "FOOTWEAR", "ACCESSORIES", "BAGS"}
)


def slot_for_group(group_key: str | None) -> LookSlot:
    """Слот, в который вещь имеет право лечь. Незнакомая и отсутствующая группа — `ACCESSORY`:
    вещь без группы не должна выпадать из образа совсем (гейт BA 2026-08-15)."""
    return GROUP_TO_SLOT.get(group_key or "", LookSlot.ACCESSORY)


def normalize_custom_name(raw: str) -> str:
    # Порядок важен (ревью 2026-08-15): junk-вырезание ДО схлопа пробелов, иначе «Сумки ✨ лето»
    # оставляло двойной пробел и дублировало визуально неотличимые имена мимо uniq-индекса.
    s = unicodedata.normalize("NFKC", raw)
    s = _CUSTOM_NAME_JUNK.sub("", s)
    s = " ".join(s.split())
    return s[:24].strip()


async def list_custom_categories(
    session: AsyncSession, *, user_id: int
) -> list[WardrobeCustomCategory]:
    rows = await session.scalars(
        select(WardrobeCustomCategory)
        .where(WardrobeCustomCategory.user_id == user_id)
        .order_by(WardrobeCustomCategory.id)
    )
    return list(rows)


async def create_custom_category(
    session: AsyncSession, *, user_id: int, name: str, max_count: int
) -> WardrobeCustomCategory:
    clean = normalize_custom_name(name)
    if not clean:
        raise AppError("bad_category_name", "Название — буквы и цифры, до 24 символов.", 422)
    # Сериализация конкурентных созданий одного юзера (ревью 2026-08-15, паттерн points_service):
    # без лока двойной тап/ретрай пробивал cap гонкой count-check-then-insert, а дубль имени
    # ловил IntegrityError-500 вместо идемпотентного ответа. READ COMMITTED: SELECT'ы ПОСЛЕ
    # ожидания лока видят всё закоммиченное конкурентом.
    await session.execute(select(func.pg_advisory_xact_lock(user_id)))
    # Идемпотентно: «создать ещё раз» = выбрать существующую (одна «Сумки» на юзера).
    existing = await session.scalar(
        select(WardrobeCustomCategory).where(
            WardrobeCustomCategory.user_id == user_id,
            func.lower(WardrobeCustomCategory.name) == clean.lower(),
        )
    )
    if existing is not None:
        return existing
    count = await session.scalar(
        select(func.count())
        .select_from(WardrobeCustomCategory)
        .where(WardrobeCustomCategory.user_id == user_id)
    )
    if (count or 0) >= max_count:
        raise AppError("too_many_categories", f"Максимум {max_count} своих категорий.", 422)
    cat = WardrobeCustomCategory(user_id=user_id, name=clean)
    session.add(cat)
    await session.flush()
    return cat


async def rename_custom_category(
    session: AsyncSession, *, user_id: int, custom_category_id: int, name: str
) -> WardrobeCustomCategory:
    """Rename — минимум, спасающий от «билета в один конец» (cap 8 без правки, гейты 2026-08-15):
    опечатка в имени не должна навсегда съедать слот."""
    cat = await _owned_custom_category(session, user_id, custom_category_id)
    clean = normalize_custom_name(name)
    if not clean:
        raise AppError("bad_category_name", "Название — буквы и цифры, до 24 символов.", 422)
    # Тот же лок, что в create: гонка двух rename в одно имя пробивала dup-чек в IntegrityError.
    await session.execute(select(func.pg_advisory_xact_lock(user_id)))
    dup = await session.scalar(
        select(WardrobeCustomCategory).where(
            WardrobeCustomCategory.user_id == user_id,
            func.lower(WardrobeCustomCategory.name) == clean.lower(),
            WardrobeCustomCategory.id != cat.id,
        )
    )
    if dup is not None:
        raise AppError("duplicate_category", "Такая категория уже есть.", 409)
    cat.name = clean
    return cat


async def delete_custom_category(
    session: AsyncSession, storage: StorageProvider, *, user_id: int, custom_category_id: int
) -> None:
    """D-95 edit mode: удаление полки удаляет и ВСЕ её вещи (owner 2026-08-15 — пере-решение
    поверх SET NULL-фолбэка) вместе с фото в хранилище; LookItem FKs CASCADE. Клиент предупреждает
    об этом в подтверждении."""
    cat = await _owned_custom_category(session, user_id, custom_category_id)
    rows = await session.scalars(
        select(WardrobeItem).where(
            WardrobeItem.user_id == user_id,
            WardrobeItem.custom_category_id == custom_category_id,
        )
    )
    keys: set[str] = set()
    for wi in rows:
        keys.add(wi.original_photo_key)
        if wi.cutout_photo_key and wi.cutout_photo_key != wi.original_photo_key:
            keys.add(wi.cutout_photo_key)
        await session.delete(wi)
    await session.delete(cat)
    for key in keys:
        await storage.delete(key)


# D-95: допустимые ключи ящиков в пользовательском порядке комода.
_DRAWER_KEY_RE = re.compile(r"^(TOPS|BOTTOMS|DRESSES|FOOTWEAR|OTHER|c\d+)$")
# D-99: ключ расцветки. Формат-валидация вместо белого списка значений СОЗНАТЕЛЬНО: палитра живёт
# в клиенте (дизайн-токены), неизвестный ключ там падает на дефолтную расцветку — значит добавить
# цвет можно одним OTA, без деплоя бэка. Ключ никуда не подставляется, кроме поиска по словарю
# стилей, поэтому формат — единственное, что нужно стеречь.
_DRAWER_COLOR_RE = re.compile(r"^[a-z][a-z0-9-]{1,15}$")


async def get_drawer_order(session: AsyncSession, *, user_id: int) -> list[str]:
    row = await session.get(WardrobeDrawerPref, user_id)
    return list(row.drawer_order) if row is not None else []


async def get_drawer_colors(session: AsyncSession, *, user_id: int) -> dict[str, str]:
    row = await session.get(WardrobeDrawerPref, user_id)
    return dict(row.drawer_colors or {}) if row is not None else {}


async def set_drawer_colors(
    session: AsyncSession, *, user_id: int, colors: dict[str, str]
) -> dict[str, str]:
    """D-99: расцветки ящиков — тот же контракт, что у порядка (whole-map PUT, формат-валидация,
    кап ПОСЛЕ фильтра, advisory-lock от гонки первого сохранения). Ключи неизвестных/удалённых
    ящиков не страшны: клиент читает словарь по своему набору ящиков и лишнее игнорирует."""
    clean = {
        k: v
        for k, v in colors.items()
        if isinstance(k, str)
        and isinstance(v, str)
        and _DRAWER_KEY_RE.match(k)
        and _DRAWER_COLOR_RE.match(v)
    }
    clean = dict(list(clean.items())[:32])  # тот же кап, что у порядка ящиков
    await session.execute(select(func.pg_advisory_xact_lock(user_id)))
    row = await session.get(WardrobeDrawerPref, user_id)
    if row is None:
        # Порядок ещё не сохраняли (юзер сразу перекрасил ящик) — строка заводится с пустым
        # порядком: клиент трактует его как «дефолтная раскладка», это штатное состояние.
        session.add(WardrobeDrawerPref(user_id=user_id, drawer_order=[], drawer_colors=clean))
    else:
        row.drawer_colors = clean
    return clean


async def set_drawer_order(session: AsyncSession, *, user_id: int, order: list[str]) -> list[str]:
    """Сохранение порядка ящиков: whitelist-формат + дедуп по ВСЕМУ списку, кап 32 — ПОСЛЕ
    (гейт BA: кап до фильтра молча терял валидный хвост за мусором). Кап не привязан к
    wardrobe_max_custom_categories (8) намеренно: реальный максимум ключей ~13 (4 бакета + 8
    полок + OTHER), запас на будущий подъём лимита. Пропавшие/лишние ключи не страшны — клиент
    мержит сохранённый порядок с фактическим набором ящиков."""
    clean: list[str] = []
    for k in order:
        if isinstance(k, str) and _DRAWER_KEY_RE.match(k) and k not in clean:
            clean.append(k)
    clean = clean[:32]
    # Гонка первого сохранения (двойной PUT) без лока била в PK IntegrityError → голый 500;
    # паттерн points_service, как у create/rename выше.
    await session.execute(select(func.pg_advisory_xact_lock(user_id)))
    row = await session.get(WardrobeDrawerPref, user_id)
    if row is None:
        session.add(WardrobeDrawerPref(user_id=user_id, drawer_order=clean))
    else:
        row.drawer_order = clean
    return clean


async def _owned_custom_category(
    session: AsyncSession, user_id: int, custom_category_id: int
) -> WardrobeCustomCategory:
    cat = await session.get(WardrobeCustomCategory, custom_category_id)
    if cat is None or cat.user_id != user_id:
        raise AppError("not_found", "Категория не найдена.", 404)
    return cat


async def set_custom_category(
    session: AsyncSession, *, user_id: int, wardrobe_item_id: int, custom_category_id: int
) -> WardrobeItem:
    wi = await _owned(session, user_id, wardrobe_item_id)
    cat = await _owned_custom_category(session, user_id, custom_category_id)
    # group_key НЕ трогаем: тонкая группа продолжает кормить примерку/слоты (D-94).
    wi.custom_category_id = cat.id
    return wi


async def has_any_item(session: AsyncSession, *, user_id: int) -> bool:
    """Есть ли в шкафу хоть одна вещь. Не `count(*) > 0`: считать все строки, чтобы узнать
    про одну, незачем — `LIMIT 1` по индексу `wardrobe_items.user_id` останавливается на первой
    же. Спрашивается на каждом `GET /users/me` (D-125), поэтому цена вопроса важна."""
    found = await session.scalar(
        select(WardrobeItem.id).where(WardrobeItem.user_id == user_id).limit(1)
    )
    return found is not None


async def feed_items_in_wardrobe(
    session: AsyncSession, *, user_id: int, item_ids: Sequence[int]
) -> set[int]:
    """Какие из этих вещей ленты УЖЕ лежат в гардеробе человека (B-80).

    Один запрос на всю страницу (`item_id IN (…)`), а не подзапрос на элемент: список избранного
    рисуется целиком, и пер-элементный EXISTS дал бы N обращений там, где хватает одного попадания
    в индекс `ix_wardrobe_items_item_id`.

    Только `FEED_ITEM`: у своих вещей (`OWN`) `item_id` NULL по определению, так что фильтр не
    столько сужает выборку, сколько повторяет предикат партиал-юника `uq_wardrobe_user_feed_item`
    — того самого, который и делает повторное добавление идемпотентным. Читать «уже добавлено»
    надо ровно по нему, иначе ответ разойдётся с поведением записи.

    Пустой вход — пустой ответ БЕЗ запроса: `IN ()` не бесплатен, а список избранного часто пуст.
    """
    if not item_ids:
        return set()
    rows = await session.scalars(
        select(WardrobeItem.item_id).where(
            WardrobeItem.user_id == user_id,
            WardrobeItem.item_id.in_(item_ids),
            WardrobeItem.source_type == WardrobeSourceType.FEED_ITEM,
        )
    )
    return {i for i in rows if i is not None}


async def shop_product_looks_count(
    session: AsyncSession, *, user_id: int, product_ids: Sequence[int]
) -> dict[int, int]:
    """Сколько СОХРАНЁННЫХ образов (полка: не образы дня, не скрытые) содержат товар — через вещь
    Шкафа, снятую с него («В образах · N» в «Из магазинов», волна 2). Одним запросом на страницу,
    как `shop_products_in_wardrobe`."""
    if not product_ids:
        return {}
    rows = await session.execute(
        select(WardrobeItem.shop_product_id, func.count(func.distinct(Look.id)))
        .join(LookItem, LookItem.wardrobe_item_id == WardrobeItem.id)
        .join(Look, Look.id == LookItem.look_id)
        .where(
            WardrobeItem.user_id == user_id,
            WardrobeItem.shop_product_id.in_(list(product_ids)),
            Look.daily_on.is_(None),
            Look.hidden_at.is_(None),
        )
        .group_by(WardrobeItem.shop_product_id)
    )
    return {int(pid): int(n) for pid, n in rows.all() if pid is not None}


#: Сколько последних образов полки смотрим ради строки «почему» на ленте (6.2): дальше — давно
#: забытое, и подпись про него читалась бы как подгонка.
_GAP_LOOKS = 20
#: «к нему не хватало обуви» — родительный, как у «Сегодня» (`today_service._MISSING_WORD`; оттуда
#: не импортируем: «Сегодня» само зависит от этого модуля).
_GAP_WORD: dict[str, str] = {
    "FOOTWEAR": "обуви",
    "OUTERWEAR": "верхнего слоя",
    "BAGS": "сумки",
    "TOPS": "верха",
    "BOTTOMS": "низа",
}
_MONTH_SHORT = ("янв", "фев", "мар", "апр", "мая", "июн", "июл", "авг", "сен", "окт", "ноя", "дек")


#: Сколько вещей образа показать миниатюрами у строки «почему» (холст 13а: мини-кадры слева).
_GAP_THUMBS = 3


@dataclass(frozen=True)
class LookGap:
    look_id: int
    title: str
    sub: str
    # Ключи кадров вещей образа и «своя ли» (своя — с каймой); URL собирает вызывающий.
    thumbs: tuple[tuple[str, bool], ...] = ()


async def shelf_look_gaps(session: AsyncSession, *, user_id: int) -> dict[str, LookGap]:
    """Каких групп не хватает образам на её полке (волна 2, 6.2) — группа → самый свежий такой
    образ. «Не хватает» — только уверенно: нет обуви вовсе или скелет не собран
    (`outfit_service.missing_for_skeleton` по составу). Нет полки — пусто, строки на ленте нет."""
    from app.services import (
        outfit_service,  # noqa: PLC0415 — outfit_service импортирует этот модуль
    )

    looks = list(
        await session.scalars(
            select(Look)
            .where(Look.user_id == user_id, Look.daily_on.is_(None), Look.hidden_at.is_(None))
            .order_by(Look.id.desc())
            .limit(_GAP_LOOKS)
        )
    )
    if not looks:
        return {}
    rows = await session.execute(
        select(LookItem.look_id, WardrobeItem)
        .join(WardrobeItem, WardrobeItem.id == LookItem.wardrobe_item_id)
        .where(LookItem.look_id.in_([lk.id for lk in looks]))
        .order_by(LookItem.look_id, LookItem.id)
    )
    members: dict[int, list[WardrobeItem]] = {}
    for look_id, wi in rows.all():
        members.setdefault(int(look_id), []).append(wi)
    out: dict[str, LookGap] = {}
    for look in looks:  # новые первыми: первая запись группы — самый свежий образ
        items = members.get(look.id, [])
        if not items:
            continue
        groups = {wi.group_key for wi in items}
        lacking = list(outfit_service.missing_for_skeleton(items))
        if "FOOTWEAR" not in groups:
            lacking.append("FOOTWEAR")
        name = (
            f"«{look.title}»"
            if look.title
            else f"от {look.created_at.day} {_MONTH_SHORT[look.created_at.month - 1]}"
        )
        for group in lacking:
            if group in out or group not in _GAP_WORD:
                continue
            out[group] = LookGap(
                look_id=look.id,
                title=f"Закроет твой образ {name}",
                sub=f"к нему не хватало {_GAP_WORD[group]}",
                thumbs=tuple(
                    (display_key(wi), wi.source_type == WardrobeSourceType.OWN)
                    for wi in items[:_GAP_THUMBS]
                ),
            )
    return out


async def shop_products_in_wardrobe(
    session: AsyncSession, *, user_id: int, product_ids: Sequence[int]
) -> set[int]:
    """Какие из этих товаров магазина УЖЕ лежат в гардеробе человека (22.09).

    Зеркало `feed_items_in_wardrobe` и по тем же доводам: один запрос на страницу
    (`shop_product_id IN (…)`) вместо EXISTS на карточку, фильтр `SHOP_PRODUCT` повторяет предикат
    партиал-юника `uq_wardrobe_user_shop_product` (читать «уже добавлено» надо ровно по тому
    индексу, который делает запись идемпотентной), пустой вход — пустой ответ без запроса.
    """
    if not product_ids:
        return set()
    rows = await session.scalars(
        select(WardrobeItem.shop_product_id).where(
            WardrobeItem.user_id == user_id,
            WardrobeItem.shop_product_id.in_(product_ids),
            WardrobeItem.source_type == WardrobeSourceType.SHOP_PRODUCT,
        )
    )
    return {i for i in rows if i is not None}


@dataclass(frozen=True)
class WardrobeAggregates:
    """Счётчики по ВСЕМУ шкафу: бирки чипов, размер, число своих вещей."""

    by_group: dict[str, int]
    by_category: dict[int, int]
    total: int
    own_total: int
    #: Свои вещи БЕЗ уже отданных (D-142, владелец: «отданные вещи надо вычитать»). Строка вещи
    #: после отдачи остаётся в шкафу историей, и пока она считалась своей, пороги экрана врали:
    #: человек, отдавший половину шкафа, видел вход в разбор, где разбирать уже нечего.
    #:
    #: Рядом с `own_total`, а не вместо него: то — метрика активации `own_bucket`, ряд по ней
    #: снят по старому определению, и менять смысл посреди ряда значит сравнить несравнимое.
    own_live_total: int
    #: Товары магазина (22.09). Отдельным числом по тому же доводу, по которому когда-то
    #: понадобился `own_total`: `total` теперь складывается из ТРЁХ разных вещей, и «шкаф
    #: наполняется» по нему стало бы правдой от одних только карточек магазина, которых человек
    #: даже не купил. Без этого числа третье слагаемое из ответа не вычитается ничем.
    shop_total: int


async def aggregates(session: AsyncSession, *, user_id: int) -> WardrobeAggregates:
    """Агрегаты одним GROUP BY по всему шкафу (D-142).

    До пагинации они считались на питоне из уже загруженных строк, и это было ВЕРНО: второй
    стейтмент в READ COMMITTED берёт свой снапшот, поэтому коммит партии между выборкой списка и
    агрегатом давал `total`, не равный `len(items)` в одном и том же ответе. Тот довод держался
    ровно пока список отдавался целиком — со страницами он разворачивается в противоположную
    сторону: считать по странице значит показать человеку размер страницы вместо размера шкафа.

    Расхождение `total` с длиной страницы теперь нормально и ожидаемо, а живая сетка во время
    партии по-прежнему считает бирки локально (см. `counts` в WardrobeScreen) — ей нужны вещи,
    ещё не долетевшие до сервера.

    Разбивка по СЫРОМУ `group_key`: коллапс десяти групп в пятёрку живёт в клиентском
    `lib/wardrobe.ts`, и вторая его копия здесь разъехалась бы с первой. Вещь попадает ровно в
    одну корзину: полка приоритетнее группы (D-94). Ключ "" — вещь без группы.
    """
    rows = (
        await session.execute(
            select(
                WardrobeItem.custom_category_id,
                WardrobeItem.group_key,
                WardrobeItem.source_type,
                func.count(),
            )
            .where(WardrobeItem.user_id == user_id)
            .group_by(
                WardrobeItem.custom_category_id,
                WardrobeItem.group_key,
                WardrobeItem.source_type,
            )
        )
    ).all()
    by_group: dict[str, int] = {}
    by_category: dict[int, int] = {}
    total = 0
    own_total = 0
    shop_total = 0
    for custom_id, group_key, source_type, n in rows:
        total += n
        if source_type == WardrobeSourceType.OWN:
            own_total += n
        elif source_type == WardrobeSourceType.SHOP_PRODUCT:
            shop_total += n
        if custom_id is not None:
            by_category[custom_id] = by_category.get(custom_id, 0) + n
        else:
            key = group_key or ""
            by_group[key] = by_group.get(key, 0) + n
    # Отданные — отдельным счётом: «своя вещь» и «своя вещь, которая ещё у меня» отвечают на разные
    # вопросы, и первый нужен ряду телеметрии, второй — порогам экрана.
    given = await session.scalar(
        select(func.count())
        .select_from(WardrobeItem)
        .join(Item, Item.id == WardrobeItem.published_item_id)
        .where(
            WardrobeItem.user_id == user_id,
            WardrobeItem.source_type == WardrobeSourceType.OWN,
            Item.status == ItemStatus.HANDED_OVER,
        )
    )
    return WardrobeAggregates(
        by_group, by_category, total, own_total, own_total - (given or 0), shop_total
    )


async def add_own_item(
    session: AsyncSession,
    storage: StorageProvider,
    *,
    user_id: int,
    photo_raw: bytes,
    group_key: str | None,
    title: str | None,
    max_dim: int,
    custom_category_id: int | None = None,
    warmth: WardrobeWarmth | None = None,
    category_key: str | None = None,
    visual_attrs: dict[str, Any] | None = None,
    source: str | None = None,
) -> WardrobeItem:
    # Ревью 2026-08-15: без чека мусорный group_key персистился (а >32 символов ронял 500 УЖЕ
    # ПОСЛЕ заливки фото — сирота в S3). Тот же whitelist, что у PATCH /group.
    if group_key is not None and group_key not in _ALLOWED_GROUP_KEYS:
        raise AppError("bad_group", "Неизвестная группа.", 422)
    # B-77 этап 2: атомик из vision-детекта. Whitelist по ЖИВОЙ таблице Category, не по кодовой
    # копии (атомики ретайрятся — см. комментарий у колонки), и ДО заливки фото — тот же паттерн,
    # что у group_key выше, иначе отказ оставляет сироту в S3.
    if category_key is not None:
        cat_group = await session.scalar(
            select(Category.group_key).where(Category.key == category_key)
        )
        if cat_group is None:
            raise AppError("bad_category", "Неизвестная категория.", 422)
        if cat_group != group_key:
            # Рассогласование группа↔атомик — НЕ ошибка запроса: человек мог переложить вещь в
            # другую группу руками поверх детекта. Атомик — подсказка, и роняется он, а не запрос;
            # без этого «group=BOTTOMS, category=TOPS_TOPS» проползает в штраф открытости мимо
            # vision-гейта (FR-5.2 — тот гейт стоит на парсинге, а не здесь).
            category_key = None
    # §12.2: эхо визуальных осей детекта — НЕДОВЕРЕННЫЙ вход (прецедент category_key выше):
    # клиент мог прислать что угодно, поэтому блок прогоняется через ТОТ ЖЕ parse_visual_attrs,
    # что валидирует ответы моделей — мусор режется по-осево, off-list теги выпадают. Пустой
    # результат → NULL, не {}: «оси не заполнились» и «блока не было» — разные события.
    clean_attrs = parse_visual_attrs(visual_attrs) if visual_attrs else {}
    if custom_category_id is not None:  # D-94: чужая/несуществующая полка → 404 до заливки фото
        await _owned_custom_category(session, user_id, custom_category_id)
    # raises InvalidImage on bad input; в поток — CPU-ресайз не должен держать event loop
    data, content_type, ext = await process_image_async(photo_raw, max_dim)
    key = storage_key(ext, "wardrobe")
    await storage.put(key, data, content_type)
    # FR-1.3, приоритет источников тепла: живой vision-warmth → дефолт по атомику → NULL (кривая
    # группы). Дефолт подставляется в момент ЗАПИСИ, а не в расчёте: расчёт видит только колонку.
    if warmth is None:
        warmth = default_warmth(category_key)
    wi = WardrobeItem(
        user_id=user_id,
        source_type=WardrobeSourceType.OWN,
        original_photo_key=key,
        group_key=group_key,
        category_key=category_key,
        title=title.strip() if title else None,
        custom_category_id=custom_category_id,
        # D-118: утепление приезжает из того же вызова распознавания, что группа и название.
        # Валидировать нечего — тип enum'ный, FastAPI отбивает мусор на границе.
        warmth=warmth,
        # §12.2: перевалидированное эхо детекта (см. clean_attrs выше).
        visual_attrs=clean_attrs or None,
        bg_status=BgStatus.PENDING,
    )
    session.add(wi)
    await session.flush()
    # SWAP 2.0, волна 0 (§2.2, §3.6): счётчик своих вещей за всё время. Монотонный — удаление
    # вещи его не уменьшает; от него растут бесплатные допуски («+1 утро за новую вещь»), и
    # «удалил и добавил ту же» не должно давать второй рендер. Атомарным UPDATE в этой же
    # транзакции, без чтения строки: параллельные добавления не теряют инкремент.
    # Волна 1 (§5.2, BA 19): считается только вещь с группой одежды — фото без распознанной
    # группы («Другое») бесплатных утр не даёт, иначе их добывали бы мусорными снимками.
    if group_key and group_key != "OTHER":
        await session.execute(
            update(User)
            .where(User.id == user_id)
            .values(own_items_added=User.own_items_added + 1)
        )
    # D-115: до этого гардероб не эмитил НИ ОДНОГО события — ни на бэке, ни на клиенте. То есть
    # нельзя было ответить даже на «сколько вещей реально завели» иначе как прямым SQL по
    # таблице, и уж точно нельзя было отличить источник. Пишем ФАКТ создания, а не намерение:
    # клиентский тап живёт в батче телеметрии и теряется при выгрузке, серверная строка — нет.
    # `source` приходит с клиента и на строку вещи не сохраняется: он про поведение, не про вещь.
    analytics.emit(
        session,
        "wardrobe_item_added",
        props={"source": source, "group_key": group_key, "kind": "own"},
        actor=user_id,  # D-183
    )
    return wi


async def add_feed_item(
    session: AsyncSession,
    storage: StorageProvider,
    *,
    user_id: int,
    item_id: int,
    max_dim: int,
    charge_quota: Callable[[], Awaitable[None]] | None = None,
) -> tuple[WardrobeItem, bool]:
    """Idempotent (partial unique on user+item for FEED_ITEM): returns (item, created) so the caller
    enqueues bg-removal only on a fresh add. Photo + title are snapshots — independent of the
    source Item.

    `charge_quota` (D-142) — заряд дневной квоты импорта; зовётся ровно один раз и только на
    СОЗДАНИИ строки. `None` по умолчанию: прямые вызовы сервиса и тесты обходятся без Valkey."""
    # Лок ВЫШЕ идемпотентной проверки (D-142). Раньше он стоял ниже и брался ради потолка шкафа;
    # с потолком ушёл бы и он, а вместе с ним — единственная защита от гонки двойного тапа: два
    # запроса читали «строки нет» одновременно и второй падал в IntegrityError-500 на партиал-юнике
    # `uq_wardrobe_user_feed_item` вместо идемпотентного ответа. Приём тот же, что в
    # `create_custom_category`. READ COMMITTED: SELECT после ожидания лока видит закоммиченное
    # конкурентом.
    await session.execute(select(func.pg_advisory_xact_lock(user_id)))
    existing = await session.scalar(
        select(WardrobeItem).where(
            WardrobeItem.user_id == user_id,
            WardrobeItem.item_id == item_id,
            WardrobeItem.source_type == WardrobeSourceType.FEED_ITEM,
        )
    )
    if existing is not None:
        return existing, False

    item = await session.get(Item, item_id)
    # Тот же предикат видимости, что и в GET /items/{id} (items.py) — снапшотить в гардероб можно
    # только то, что вообще можно УВИДЕТЬ: ACTIVE — любому, не-ACTIVE — только владельцу, WITHDRAWN
    # — никому, включая владельца. Security review 2026-08-19 (H-1): старая проверка сверялась
    # только с тремя модерационными статусами и пропускала RESERVED/HANDED_OVER/CHARITY_PENDING/
    # WITHDRAWN чужих вещей — перебором item_id можно было утащить фото+заголовок снятой вещи,
    # которую владелице самой отдаёт 404.
    if (
        item is None
        or not item.photos
        or item.status == ItemStatus.WITHDRAWN
        or (item.status != ItemStatus.ACTIVE and item.owner_id != user_id)
    ):
        raise AppError("item_not_found", "Вещь не найдена.", 404)
    # Отдельно от видимости: СВОЮ ещё не одобренную вещь владелец видит (иначе бы попал в ветку
    # выше), но добавлять в гардероб её рано — модерация может вернуть REJECTED, а состояние/
    # категория ещё не подтверждены. Это исходное ограничение `_NOT_ADDABLE`, сохранено как есть.
    if item.status in _NOT_ADDABLE:
        raise AppError("item_not_addable", "Эту вещь пока нельзя добавить в гардероб.", 422)

    # D-142: бюджет тратится ЗДЕСЬ — после всех отказов (404, 422, потолок) и до платной работы.
    # Выше — и мы штрафовали бы за неудачный запрос; ниже — и платили бы за снапшот, который квота
    # всё равно не пропустит.
    if charge_quota is not None:
        await charge_quota()

    # Snapshot the source's first photo into a private wardrobe/ key. Prod stores S3 KEYS in
    # item.photos → read from storage; dev-seed / legacy rows may hold an external URL → fetch it
    # (prod never hits that branch — photos are keys, not user-supplied URLs). Normalise through
    # process_image (validate + EXIF-strip + resize) so the wardrobe copy is format-independent.
    # Any unreadable source (bad/purged key, unreachable URL, non-image) → graceful 422, not a 500.
    src = item.photos[0]
    try:
        if src.startswith(("http://", "https://")):
            # Тот же SSRF-гард на каждом редиректе и тот же потолок объёма, что у кадров
            # магазина (security 24.09): «до прода не доходит» — не довод держать дыру открытой.
            async with shop_media.guarded_client(10.0) as client:
                fetched = await shop_media.download_image(
                    client, src, max_bytes=get_settings().max_photo_bytes
                )
            if fetched is None:
                raise ValueError("source photo is not downloadable")
            raw = fetched
        else:
            raw = await storage.get(src)
        data, content_type, ext = await process_image_async(raw, max_dim)
    except Exception as exc:  # noqa: BLE001 — bad/purged key (botocore ClientError), unreachable
        # URL, or non-image → graceful 422 (the source photo is out of our control), never a 500.
        raise AppError(
            "item_not_addable", "Не получилось перенести фото этой вещи в гардероб.", 422
        ) from exc
    key = storage_key(ext, "wardrobe")
    await storage.put(key, data, content_type)

    category = await session.get(Category, item.category_id)
    # §12.2: визуальные оси вещи из ленты уже добыл модерационный вызов — снапшотим их из
    # moderation_meta тем же движением, что фото и заголовок. Через parse_visual_attrs, хотя
    # источник свой: meta переживает форматы вердиктов годами, и легаси-мусор не должен
    # протекать в новую колонку. Пустой блок → NULL (см. add_own_item).
    meta = item.moderation_meta or {}
    raw_attrs = meta.get("visual_attrs")
    snap_attrs = parse_visual_attrs(raw_attrs) if isinstance(raw_attrs, dict) else {}
    wi = WardrobeItem(
        user_id=user_id,
        source_type=WardrobeSourceType.FEED_ITEM,
        item_id=item_id,
        original_photo_key=key,
        group_key=category.group_key if category else None,
        # B-77: атомик едет снимком — на нём стоит штраф открытости (шорты ≠ джинсы при +8).
        category_key=category.key if category else None,
        # FR-1.3: у ленты vision-warmth недостижим структурно (детект зовётся только на свои
        # фото) — дефолт по атомику здесь единственный сигнал тепла, какой вообще бывает.
        warmth=default_warmth(category.key if category else None),
        title=item.title,
        visual_attrs=snap_attrs or None,
        bg_status=BgStatus.PENDING,
    )
    session.add(wi)
    await session.flush()
    return wi, True


# Потолок на скачивание кадра товара с CDN магазина в ЗАПРОСЕ. Отдельный от `max_photo_bytes`
# смысла не имеет (тот же потолок, что у снятия фида), а таймаут короче воркерного
# (`shop_media.DOWNLOAD_TIMEOUT_SEC` = 20 с): там это фоновая работа, здесь человек ждёт ответа.
_SHOP_FRAME_TIMEOUT_SEC = 10.0


async def shop_frame_bytes(
    storage: StorageProvider,
    frame: shop_frames.WardrobeFrame | shop_frames.TryonFrame,
    *,
    max_bytes: int,
) -> bytes | None:
    """Байты выбранного кадра товара: из НАШЕГО превью, если оно уже готово, иначе с CDN магазина.

    Превью — обычный путь: снятие фида готовит первые кадры карточки (`FEED_PREFETCH_FRAMES`), а
    тап по фото досылает остальные. Но шкафу нужен не первый кадр, а самый «пэкшотный» (см.
    `shop_frames.wardrobe_frame`), и он вполне может оказаться четвёртым — необработанным. Ждать
    воркер человек не станет, поэтому такой кадр тянется напрямую, тем же SSRF-защищённым
    качальщиком, что и снятие фида (`shop_media.download_image`: только http(s), не приватные
    диапазоны на каждом переходе редиректа, только `image/*`, потолок по объёму).
    """
    entry = frame.entry
    if isinstance(entry, dict) and entry.get("preview_key"):
        return await storage.get(str(entry["preview_key"]))
    # Гард на КАЖДОМ переходе редиректа (security 24.09, M-1): `download_image` проверяет только
    # первый адрес, а 302 с CDN магазина иначе увёл бы API во внутреннюю сеть.
    async with shop_media.guarded_client(_SHOP_FRAME_TIMEOUT_SEC) as client:
        return await shop_media.download_image(client, frame.src, max_bytes=max_bytes)


async def add_shop_product(
    session: AsyncSession,
    storage: StorageProvider,
    *,
    user_id: int,
    product: ShopProduct,
    max_dim: int,
    max_photo_bytes: int,
    charge_quota: Callable[[bool], Awaitable[None]] | None = None,
    entry: str | None = None,
) -> tuple[WardrobeItem, bool]:
    """Товар магазина-партнёра в шкаф ДО покупки (владелец 22.09). Возвращает (вещь, создана ли).

    `entry` — откуда открыт экран товара (`schemas/shop.ShopWardrobeEntry`, закрытый набор,
    проверен роутером); None у старого клиента, и тогда ключа в событии нет.

    Устроено ровно как `add_feed_item`, и это не совпадение: снаружи оба — «чужая вещь, снятая
    снимком», и расходиться им нельзя, иначе шкаф начнёт вести себя по-разному на двух соседних
    карточках. Отсюда и лок ВЫШЕ идемпотентной проверки (двойной тап), и заряд квоты после всех
    отказов, и снимок названия с категорией вместо живой ссылки.

    Визуальные оси и тепло (план ленты 25.09, Ф3) — из признаков товара: ответ Sonnet (партия
    `shop_frames`, запрос a{pid}) даёт весь блок и тепло, иначе запасной путь — одна ось цвета
    по слову фида с доверием запасного пути (`shop_features.wardrobe_attrs`). Нет ни того, ни
    другого — блока нет, `warmth` дефолтом по атомику, как у импорта из ленты.

    `product` приходит УЖЕ проверенным (`shop_service` решает, что карточка открываема и активна):
    видимость товара — знание магазина, а не шкафа, и второй его копией здесь мы бы завели второй
    источник правды о том, что такое «товар доступен».
    """
    # Лок ВЫШЕ идемпотентной проверки — то же место и по той же причине, что в `add_feed_item`:
    # два тапа подряд читали бы «строки нет» одновременно, и второй падал бы 500-м
    # IntegrityError на `uq_wardrobe_user_shop_product` вместо идемпотентного ответа.
    await session.execute(select(func.pg_advisory_xact_lock(user_id)))
    existing = await session.scalar(
        select(WardrobeItem).where(
            WardrobeItem.user_id == user_id,
            WardrobeItem.shop_product_id == product.id,
            WardrobeItem.source_type == WardrobeSourceType.SHOP_PRODUCT,
        )
    )
    if existing is not None:
        return existing, False

    frame = shop_frames.wardrobe_frame(product)
    if frame is None:
        raise AppError("product_not_addable", "У этого товара нет фото для гардероба.", 422)

    # Бюджет тратится ЗДЕСЬ — после всех отказов и до платной работы (тот же порядок, что у
    # импорта из ленты). Аргумент — «воркер заплатит fashn»: кадр выбран и не пэкшот (тот же
    # признак, что ляжет в `shop_frame_packshot` и прочтёт воркер). Платный путь списывает общий с
    # лентой бакет (security 24.09, M-2, `ratelimit.enforce_wardrobe_shop_quota`).
    if charge_quota is not None:
        await charge_quota(not frame.packshot)

    # 23.09 (владелец): кадр режется до рамки вещи от нейронки (D-0.46, `frame.box`), чтобы
    # пэкшот и примерка видели ЕЁ, а не весь образ на модели с прочими вещами. Рамка есть
    # только у позиций, прошедших разбор кадров; без неё — кадр целиком, как раньше. Лента
    # этого кропа не видит: `pictures` карточки не трогаются, режется только снимок для шкафа.
    crop = (
        shop_frames.crop_fraction(frame.box, pad=get_settings().shop_frames_crop_pad)
        if frame.box is not None
        else None
    )
    try:
        raw = await shop_frame_bytes(storage, frame, max_bytes=max_photo_bytes)
        if raw is None:  # качальщик вернул None на любой свой отказ, исключения не бросает
            raise AppError("product_not_addable", "Не получилось перенести фото товара.", 422)
        # `extra_formats` обязателен: CDN магазина отдаёт и WebP (иногда под расширением .jpg) —
        # снятие фида принимает его ровно так же. На выходе всё равно наш JPEG/PNG.
        img = await process_image_full_async(
            raw, max_dim, extra_formats=FEED_EXTRA_FORMATS, crop=crop
        )
    except AppError:
        raise
    except Exception as exc:  # noqa: BLE001 — недоступный CDN, сгинувший ключ, не-картинка
        raise AppError("product_not_addable", "Не получилось перенести фото товара.", 422) from exc
    key = storage_key(img.ext, "wardrobe")
    await storage.put(key, img.data, img.content_type)

    # Категория товара — наш же атомик (`shop_products.category_key` → `categories.key`), поэтому
    # группа и тепло считаются ровно тем же способом, что у вещи из ленты. NULL у неразмеченной
    # карточки: такая в ленту магазина не попадает, но защищаться от неё дешевле, чем доказывать.
    group_key = (
        await session.scalar(select(Category.group_key).where(Category.key == product.category_key))
        if product.category_key
        else None
    )
    visual_attrs, sonnet_warmth = shop_features.wardrobe_attrs(
        await shop_features.load_row(session, product.id), product
    )
    wi = WardrobeItem(
        user_id=user_id,
        source_type=WardrobeSourceType.SHOP_PRODUCT,
        shop_product_id=product.id,
        original_photo_key=key,
        group_key=group_key,
        category_key=product.category_key,
        warmth=sonnet_warmth or default_warmth(product.category_key),
        visual_attrs=visual_attrs,
        title=product.title,
        bg_status=BgStatus.PENDING,
        # Решение о платном пэкшоте принимается ЗДЕСЬ, а исполняется воркером, поэтому факт про
        # выбранный кадр едет на строке, а не перевычисляется по живой карточке (см. комментарий
        # у колонки).
        shop_frame_packshot=frame.packshot,
        shop_frame_cropped=crop is not None,
    )
    session.add(wi)
    await session.flush()
    # D-115: тот же ряд, что у своих вещей и импорта из ленты, но со своим `kind` — иначе
    # «сколько вещей реально завели» перестанет делиться по источнику ровно тогда, когда третий
    # источник и появился. `product_id`/`store_id` — как в `shop_favorite_add`, без user_id (D-60).
    analytics.emit(
        session,
        "wardrobe_item_added",
        props={
            "kind": "shop",
            "group_key": group_key,
            "product_id": product.id,
            "store_id": product.store_id,
            # Чем кончился выбор кадра: пэкшот магазина или кадр на модели. От этого зависит и
            # качество силуэта, и то, платим ли мы за пэкшот fashn (см. `workers/wardrobe.py`).
            "packshot": frame.packshot,
            # Срезан ли кадр до рамки вещи (23.09): вместе с `wardrobe_bg_failed` /
            # `wardrobe_bg_packshot_fallback` по этому флагу видно, помогают ли рамки.
            "cropped": crop is not None,
            # Откуда нажали (владелец 22.09, построено 23.09): лента / избранное / сетка магазина
            # / шторка шкафа. Своё имя, а не `source`: тот ключ у своих вещей значит «камера /
            # галерея / пачка» (`_ADD_SOURCES` в `api/wardrobe.py`). Ключ кладётся только когда
            # значение есть — старый клиент тела не шлёт, и «всегда null» в потоке читался бы как
            # мёртвое поле (прецедент — молча дропавшиеся `wardrobe_add_open`).
            **({"entry": entry} if entry else {}),
        },
        # D-183: с человеком `product_id`/`store_id` вырезаются (`analytics.emit`).
        actor=user_id,
    )
    return wi, True


async def remove_shop_product(
    session: AsyncSession,
    storage: StorageProvider,
    *,
    user_id: int,
    shop_product_id: int,
) -> bool:
    """Снять товар из шкафа. Идемпотентно: строки нет — не ошибка, а `False`.

    Зеркало `delete_item` (там вход по id вещи шкафа, здесь по id товара — клиент магазина знает
    только его). Ключи `wardrobe/` — приватные копии, удалять их безопасно; слоты образов
    освобождает CASCADE на `look_items`.
    """
    wi = await session.scalar(
        select(WardrobeItem)
        .where(
            WardrobeItem.user_id == user_id,
            WardrobeItem.shop_product_id == shop_product_id,
            WardrobeItem.source_type == WardrobeSourceType.SHOP_PRODUCT,
        )
        .with_for_update()
    )
    if wi is None:
        return False
    await _delete_row(session, storage, wi)
    return True


# D-95: непереставленные (sort_order NULL) первыми по новизне, затем ручной порядок.
#
# D-142: три выражения, ВСЕ по возрастанию — `id DESC` записан как `-id ASC` намеренно. Курсорная
# пагинация сравнивает ключ строкой-кортежем (`ROW(...) > ROW(...)`), а Postgres применяет к
# такому сравнению ОДИН оператор ко всем членам сразу. На разнонаправленном порядке это тихо даёт
# пропущенные и повторяющиеся вещи в середине скролла — заметят это как «вещь пропала из шкафа»,
# а не как ошибку пагинации.
_ORDER_KEY = (
    WardrobeItem.sort_order.isnot(None),
    func.coalesce(WardrobeItem.sort_order, 0),
    -WardrobeItem.id,
)


def own_live_where() -> list[ColumnElement[bool]]:
    """«Мои» Шкафа 2.0 (`11-wave2-spec.md` 1.1): только снятые ею (`OWN`), без отданных — ровно
    то, что считает `own_live_total`. Чужие снимки Даром (`FEED_ITEM`) и товары магазинов (они в
    «Из магазинов») сюда не входят."""
    return [
        WardrobeItem.source_type == WardrobeSourceType.OWN,
        ~exists(
            select(Item.id).where(
                Item.id == WardrobeItem.published_item_id, Item.status == ItemStatus.HANDED_OVER
            )
        ),
    ]


async def list_items(
    session: AsyncSession, *, user_id: int, own_only: bool = False
) -> list[WardrobeItem]:
    """Весь шкаф одним куском. Зовётся образом дня и сборщиком образа — им нужен полный набор,
    пагинация там не при чём. `own_only` — половина «Мои» Шкафа 2.0."""
    rows = await session.scalars(
        select(WardrobeItem)
        .where(WardrobeItem.user_id == user_id, *(own_live_where() if own_only else ()))
        .order_by(*_ORDER_KEY)
    )
    return list(rows)


async def list_items_page(
    session: AsyncSession,
    *,
    user_id: int,
    limit: int,
    cursor: int | None = None,
    own_only: bool = False,
) -> tuple[list[WardrobeItem], int | None]:
    """Страница шкафа keyset-курсором (D-142). Возвращает (строки, next_cursor).

    Курсор — id последней отданной вещи. Ключ сортировки по нему добирается отдельным запросом:
    хранить в курсоре весь кортеж значило бы выставить наружу `sort_order`, который меняется при
    каждой перестановке вещей, и склеенный курсор пережил бы перестановку неверно.

    Чужой или несуществующий id курсора — не ошибка, а начало списка: курсор приходит от клиента,
    который мог не обновиться, а ронять ему шкаф из-за устаревшей закладки нечем.
    """
    stmt = select(WardrobeItem).where(
        WardrobeItem.user_id == user_id, *(own_live_where() if own_only else ())
    )
    if cursor is not None:
        anchor = await session.scalar(
            select(WardrobeItem).where(WardrobeItem.id == cursor, WardrobeItem.user_id == user_id)
        )
        if anchor is not None:
            stmt = stmt.where(
                tuple_(*_ORDER_KEY)
                > tuple_(
                    literal(anchor.sort_order is not None),
                    literal(anchor.sort_order if anchor.sort_order is not None else 0),
                    literal(-anchor.id),
                )
            )
    # limit + 1 — зонд «есть ли следующая страница». Курсор берётся из строки под индексом
    # limit-1, а НЕ из последней выбранной: последняя и есть зонд, отдавать её клиенту нельзя.
    rows = list(await session.scalars(stmt.order_by(*_ORDER_KEY).limit(limit + 1)))
    if len(rows) > limit:
        return rows[:limit], rows[limit - 1].id
    return rows, None


async def set_items_order(session: AsyncSession, *, user_id: int, ids: list[int]) -> None:
    """D-95: ручной порядок вещей открытого шкафа — sort_order = индекс. Чужие/несуществующие id
    тихо игнорируются (WHERE по user_id); порядок глобален по значению, но сравнивается только
    внутри шкафа, так что пересечения между шкафами безвредны."""
    for idx, item_id in enumerate(ids[:300]):
        await session.execute(
            update(WardrobeItem)
            .where(WardrobeItem.id == item_id, WardrobeItem.user_id == user_id)
            .values(sort_order=idx)
        )


async def given_away_item_ids(session: AsyncSession, *, user_id: int) -> set[int]:
    """item_ids of FEED-source items THIS user gave away (was giver + deal COMPLETED + item
    HANDED_OVER) → drives the grey/«Отдана» wardrobe plaque (wardrobe.md §7.4). Receiver-side rows
    never enter the set (keys on Deal.giver_id), so a thing you RECEIVED is never marked."""
    rows = await session.scalars(
        select(Deal.item_id)
        .join(Item, Item.id == Deal.item_id)
        .where(
            Deal.giver_id == user_id,
            Deal.status == DealStatus.COMPLETED,
            Item.status == ItemStatus.HANDED_OVER,
        )
    )
    return set(rows)


async def _owned(session: AsyncSession, user_id: int, wardrobe_item_id: int) -> WardrobeItem:
    wi = await session.get(WardrobeItem, wardrobe_item_id, with_for_update=True)
    if wi is None or wi.user_id != user_id:
        raise AppError("not_found", "Вещь не найдена.", 404)
    return wi


async def get_owned_item(
    session: AsyncSession, *, user_id: int, wardrobe_item_id: int
) -> WardrobeItem:
    """Своя вещь по id, БЕЗ блокировки строки — в отличие от `_owned`, которую зовут мутации.
    Читателю лок не нужен, а на поллинге списка он был бы лишней сериализацией."""
    wi = await session.get(WardrobeItem, wardrobe_item_id)
    if wi is None or wi.user_id != user_id:
        raise AppError("not_found", "Вещь не найдена.", 404)
    return wi


async def set_display_mode(
    session: AsyncSession, *, user_id: int, wardrobe_item_id: int, mode: WardrobeDisplayMode
) -> WardrobeItem:
    wi = await _owned(session, user_id, wardrobe_item_id)
    wi.display_mode = mode
    return wi


async def set_group(
    session: AsyncSession, *, user_id: int, wardrobe_item_id: int, group_key: str
) -> WardrobeItem:
    if group_key not in _ALLOWED_GROUP_KEYS:
        raise AppError("bad_group", "Неизвестная группа.", 422)
    wi = await _owned(session, user_id, wardrobe_item_id)
    wi.group_key = group_key
    # D-94: выбор базового бакета снимает вещь с кастомной «полки» — категория у вещи одна.
    wi.custom_category_id = None
    return wi


async def set_title(
    session: AsyncSession, *, user_id: int, wardrobe_item_id: int, title: str | None
) -> WardrobeItem:
    wi = await _owned(session, user_id, wardrobe_item_id)
    wi.title = (title or "").strip() or None
    return wi


async def _delete_row(session: AsyncSession, storage: StorageProvider, wi: WardrobeItem) -> None:
    """Снести строку шкафа вместе с её приватными копиями в S3. Общий хвост двух входов: удаления
    по id вещи (`delete_item`) и снятия товара магазина по id товара (`remove_shop_product`)."""
    # wardrobe/ objects are private copies (both the snapshot original and the cutout) → safe to
    # delete. LookItem FKs CASCADE, so slots free automatically.
    keys = {wi.original_photo_key}
    if wi.cutout_photo_key and wi.cutout_photo_key != wi.original_photo_key:
        keys.add(wi.cutout_photo_key)
    await session.delete(wi)
    for key in keys:
        await storage.delete(key)


async def delete_item(
    session: AsyncSession, storage: StorageProvider, *, user_id: int, wardrobe_item_id: int
) -> None:
    wi = await _owned(session, user_id, wardrobe_item_id)
    await _delete_row(session, storage, wi)


async def retry_bg_removal(
    session: AsyncSession, *, user_id: int, wardrobe_item_id: int, max_retries: int
) -> WardrobeItem:
    wi = await _owned(session, user_id, wardrobe_item_id)
    if wi.bg_status != BgStatus.FAILED:
        raise AppError("bg_not_failed", "Фон не требует повторной обработки.", 409)
    if wi.bg_retry_count >= max_retries:
        raise AppError("bg_retry_limit", "Попытки убрать фон закончились.", 422)
    wi.bg_retry_count += 1
    wi.bg_status = BgStatus.PENDING
    wi.cutout_photo_key = None
    return wi


# ── D-137: разбор гардероба + мост «шкаф → лента» ────────────────────────────────────────────

# Статусы, в которых публикация СЧИТАЕТСЯ ЗАКОНЧЕННОЙ и вещь шкафа снова свободна. Список
# РАЗРЕШЁННЫХ повторную публикацию, а не запрещённых, — тот же довод, что у `LIVE_ITEM_STATUSES`
# (models/enums.py): новый статус, забытый в перечне запретов, молча открывает вторую живую
# публикацию на одну вещь; забытый здесь — просто не пускает публиковать заново, и это видно сразу.
PUBLISH_TERMINAL_STATUSES = frozenset(
    {
        ItemStatus.REJECTED,
        ItemStatus.WITHDRAWN,
        ItemStatus.HANDED_OVER,
        # Ветки благотворительности в продукте нет с 2026-08-03 (владелец подтвердил 2026-09-09):
        # значение живёт в enum ради старых строк, ни одна ручка его не ставит.
        ItemStatus.CHARITY_PENDING,
    }
)

# D-142: «терминалы», которые умеют ВЕРНУТЬСЯ в ленту. Такой ровно один — REJECTED: `resubmit_item`
# пускает обратно в PENDING именно ACTIVE/REJECTED/NEEDS_REVIEW, и карточка отказа в «Моих вещах»
# держит живую кнопку «Исправить и отправить снова».
#
# Отсюда дыра, которую закрывает `close_superseded_publication`: публикацию отклонили → шкаф считает
# вещь свободной → «Отдать даром» создаёт вторую → человек чинит ПЕРВУЮ, и она уезжает в ленту.
# Две живые карточки на один предмет, шкаф знает только про вторую. Цена не косметическая:
# по первой придёт заявка, на принятие заморозятся чужие баллы, а отдавать будет нечего — no-show,
# штраф рейтингу обеим сторонам и замороженные баллы у получательницы до таймаута.
PUBLISH_REVIVABLE_STATUSES = frozenset({ItemStatus.REJECTED})


def linked_item_id(wi: WardrobeItem) -> int | None:
    """Публикация/источник, к которым привязана вещь шкафа. У OWN это КУДА она уехала
    (`published_item_id`, D-137), у FEED_ITEM — ОТКУДА пришла (`item_id`).

    Одно место на оба смысла, потому что оба читателя (`given_away` и `item_status`) обязаны
    смотреть на одну и ту же вещь: разъехавшись, они дали бы плитку «Отдана» без статуса и наоборот.

    У товара магазина (SHOP_PRODUCT) связанной вещи ленты нет вовсе — `item_id` у него NULL, и
    None здесь правильный ответ: ни бэнда «Отдана», ни статуса публикации у него быть не может.
    """
    if wi.source_type == WardrobeSourceType.OWN:
        return wi.published_item_id
    return wi.item_id


@dataclass(frozen=True)
class PublicationState:
    """Состояние связанной вещи ленты: статус плюс израсходованные попытки пересдачи."""

    status: ItemStatus
    resubmit_count: int


# Состояния связанной вещи, при которых носить её нельзя (D-142). Два разных смысла в одном
# множестве, и оба верны: HANDED_OVER — вещи у человека уже НЕТ, RESERVED/PENDING_ACCEPTANCE — она
# обещана другому и вот-вот уедет. Одевать человека в такую вещь значит показывать ему то, чего у
# него нет, и мы за эту отрисовку ещё и платим.
#
# WITHDRAWN и REJECTED сюда НЕ входят намеренно: у чужого снимка это значит «хозяйка сняла вещь с
# ленты», а не «вещь исчезла из моего шкафа»; у своей — «в ленте её нет», но носить-то можно.
UNWEARABLE_ITEM_STATUSES = frozenset(
    {
        ItemStatus.HANDED_OVER,
        ItemStatus.RESERVED,
        ItemStatus.PENDING_ACCEPTANCE,
        ItemStatus.CHARITY_PENDING,
    }
)


async def wearable_items(
    session: AsyncSession, *, user_id: int, rows: Sequence[WardrobeItem]
) -> list[WardrobeItem]:
    """Вещи, в которые человека можно одеть прямо сейчас (D-142).

    До этого образ дня собирался из ВСЕГО шкафа без единого фильтра по состоянию публикации:
    комплект мог включать вещь, которую человек уже отдал, или ту, что зарезервирована под чужую
    сделку. За отрисовку такого комплекта мы платим внешнему сервису.

    Один запрос на весь список — тот же приём, что у `publication_states_for`.
    """
    states = await publication_states_for(session, rows)
    # HANDED_OVER значит ПРОТИВОПОЛОЖНОЕ для двух сторон одной сделки: отдающая вещь потеряла,
    # получательница приобрела. Различаем по ТИПУ строки шкафа, а не по строке сделки:
    #
    # · OWN + HANDED_OVER — это МОЯ публикация дошла до передачи. Отдала я, других вариантов нет.
    # · FEED_ITEM + HANDED_OVER — чужую вещь кому-то отдали. Мне, если у меня есть завершённая
    #   сделка получателем; иначе постороннему, и носить её я не могу.
    #
    # Почему не по сделке в обоих случаях: строки сделок уносит ретеншн через 90 дней, и вещь,
    # отданная полгода назад, снова стала бы «носибельной» — образ дня начал бы одевать человека в
    # то, чего у него давно нет.
    received = set(
        await session.scalars(
            select(Deal.item_id).where(
                Deal.receiver_id == user_id, Deal.status == DealStatus.COMPLETED
            )
        )
    )
    out: list[WardrobeItem] = []
    for wi in rows:
        linked = linked_item_id(wi)
        st = states.get(linked) if linked is not None else None
        if st is None:
            out.append(wi)
            continue
        if st.status == ItemStatus.HANDED_OVER:
            # Своя отданная — вещи нет. Чужая отданная МНЕ — теперь моя.
            if wi.source_type == WardrobeSourceType.OWN or linked not in received:
                continue
        elif st.status in UNWEARABLE_ITEM_STATUSES:
            continue  # обещана другому и вот-вот уедет
        out.append(wi)
    return out


async def publication_states_for(
    session: AsyncSession, rows: Sequence[WardrobeItem]
) -> dict[int, PublicationState]:
    """Состояния связанных вещей — ОДНИМ запросом на весь список (`id IN (…)`).

    Пер-элементный `session.get` дал бы N обращений на шкаф, причём на самой горячей ручке
    гардероба. Пустой вход — пустой ответ без запроса (`IN ()` не бесплатен, а у нового человека
    шкаф пуст).

    D-142: рядом со статусом едет `resubmit_count` — по нему считается, остались ли у отклонённой
    публикации попытки. Без него шторка не может выбрать между «увести чинить старую карточку» и
    «отдать заново, прошлая закроется», и предлагала бы второе всегда.
    """
    ids = {i for i in (linked_item_id(wi) for wi in rows) if i is not None}
    if not ids:
        return {}
    result = await session.execute(
        select(Item.id, Item.status, Item.resubmit_count).where(Item.id.in_(ids))
    )
    return {row_id: PublicationState(status, count) for row_id, status, count in result}


def review_pending(
    wi: WardrobeItem,
    *,
    keep_days: int,
    later_hours: int,
    min_age_days: int,
    now: datetime | None = None,
    has_live_publication: bool = False,
) -> bool:
    """Ждёт ли вещь разбора ПРЯМО СЕЙЧАС (D-137, BA FR-5).

    Три условия, все обязательные:

    1. вещь СВОЯ. Чужую (FEED_ITEM) отдавать нельзя — спрашивать про неё не о чем, и в колоду она
       не попадает никогда;
    2. вещь СОЗРЕЛА: прошло `min_age_days` с добавления. Спрашивать «носишь ли ты это?» про кадр,
       сделанный десять минут назад, значит получить случайный ответ — человек только что сам
       решил, что вещь нужна;
    3. решения нет ИЛИ его срок истёк: KEEP держит `keep_days` дней, LATER — `later_hours` часов.

    Срок считается ОТ отметки, а не хранится датой окончания: правка настройки применяется ко
    всему шкафу сразу, без второй data-миграции.

    `now` параметром — чтобы весь список считался по ОДНОМУ моменту времени: `datetime.now()` в
    цикле по 200 строкам даёт 200 разных «сейчас», и вещь на самой границе срока попадала бы то в
    колоду, то мимо неё в пределах одного ответа.
    """
    if wi.source_type != WardrobeSourceType.OWN:
        return False
    # D-142: вещь, уже лежащая в ленте, разбирать не о чем — отдать её второй раз нельзя. Флаг
    # приходит снаружи: предикат считается по ОДНОЙ строке, а состояние публикации живёт в другой
    # таблице, и лезть за ним отсюда значило бы делать запрос на каждую вещь списка.
    if has_live_publication:
        return False
    now = now or datetime.now(UTC)
    if wi.created_at > now - timedelta(days=min_age_days):
        return False
    # `reviewed_at is None` при выставленном решении невозможно (пишутся вместе), но проверяется:
    # такая строка означала бы отсрочку без точки отсчёта, то есть вечно скрытую вещь.
    if wi.review_decision is None or wi.reviewed_at is None:
        return True
    ttl = (
        timedelta(days=keep_days)
        if wi.review_decision == WardrobeReviewDecision.KEEP
        else timedelta(hours=later_hours)
    )
    return wi.reviewed_at <= now - ttl


async def review_deck(
    session: AsyncSession,
    *,
    user_id: int,
    limit: int,
    keep_days: int,
    later_hours: int,
    min_age_days: int,
    now: datetime | None = None,
) -> list[WardrobeItem]:
    """Колода разбора — тот же предикат, что `review_pending`, но В SQL (D-142).

    До этого клиент тянул ВЕСЬ шкаф и отбирал колоду у себя. С пагинацией это перестало работать:
    первая страница — не весь шкаф, и колода молча собиралась бы из начала списка.

    Порядок — по `id` возрастанию: первым спрашиваем про самое давнее, а не про свежекупленное
    (persona-fit, §7 спеки). `created_at` в контракте шкафа нет вовсе, а `sort_order` кладёт
    переставленные вещи под непереставленные — оба непригодны как «по дате».
    """
    now = now or datetime.now(UTC)
    # D-142: вещь с ЖИВОЙ публикацией в колоду не идёт. Без этого разбор предлагал отдать то, что
    # уже лежит в ленте, и отказ прилетал только ПОСЛЕ заполненной карточки — вместе с потерей
    # всей оставшейся стопки. Эту дыру независимо нашли шесть линий гейта, и она была самой
    # согласованной находкой прогона.
    #
    # Живая — значит не терминальная: отклонённую, снятую и отданную вещь отдавать снова можно
    # (тот же набор, что у `publishable_own_item`), и спрашивать про неё в разборе честно.
    # «Занята» — это ДВА разных случая, и оба выводят вещь из колоды.
    #
    # Живая публикация: вещь уже в ленте, отдать её второй раз нельзя, и отказ прилетал бы только
    # после заполненной карточки.
    #
    # HANDED_OVER: вещи у человека больше НЕТ. Она формально терминальна и потому проходила мимо
    # проверки выше — разбор предлагал отдать то, что человек уже отдал. Отклонённую и снятую
    # публикацию сюда НЕ включаем: там вещь по-прежнему в шкафу, и спрашивать про неё честно.
    unavailable = (
        select(Item.id)
        .where(
            Item.id == WardrobeItem.published_item_id,
            or_(
                Item.status.not_in(PUBLISH_TERMINAL_STATUSES),
                Item.status == ItemStatus.HANDED_OVER,
            ),
        )
        .exists()
    )
    rows = await session.scalars(
        select(WardrobeItem)
        .where(
            WardrobeItem.user_id == user_id,
            WardrobeItem.source_type == WardrobeSourceType.OWN,
            ~unavailable,
            # Вещь СОЗРЕЛА: спрашивать «носишь ли ты это?» про кадр десятиминутной давности значит
            # получить случайный ответ — человек только что сам решил, что вещь нужна.
            WardrobeItem.created_at <= now - timedelta(days=min_age_days),
            # Решения нет ИЛИ его срок истёк. Срок считается ОТ отметки, а не хранится датой
            # окончания: правка настройки применяется ко всему шкафу сразу, без второй миграции.
            (WardrobeItem.review_decision.is_(None))
            | (
                (WardrobeItem.review_decision == WardrobeReviewDecision.KEEP)
                & (WardrobeItem.reviewed_at <= now - timedelta(days=keep_days))
            )
            | (
                (WardrobeItem.review_decision == WardrobeReviewDecision.LATER)
                & (WardrobeItem.reviewed_at <= now - timedelta(hours=later_hours))
            ),
        )
        .order_by(WardrobeItem.id.asc())
        .limit(limit)
    )
    return list(rows)


async def set_review(
    session: AsyncSession, *, user_id: int, wardrobe_item_id: int, decision: str
) -> WardrobeItem:
    """Отметить решение разбора. `reset` обнуляет ОБЕ колонки — это Undo, а не третье решение.

    Last-write-wins сознательно: сессия разбора — это десятки быстрых жестов с отменами, и
    «правильный» порядок применения здесь не определён в принципе. Идемпотентность естественная:
    повтор того же решения даёт то же состояние.
    """
    wi = await _owned(session, user_id, wardrobe_item_id)
    if wi.source_type != WardrobeSourceType.OWN:
        raise AppError("wardrobe_item_not_own", "Разбирать можно только свои вещи.", 422)
    if decision == "reset":
        wi.reviewed_at = None
        wi.review_decision = None
    else:
        wi.review_decision = (
            WardrobeReviewDecision.KEEP if decision == "keep" else WardrobeReviewDecision.LATER
        )
        wi.reviewed_at = datetime.now(UTC)
    # D-142: серверная половина воронки разбора. «Оставила себе» и отмена приходят сюда по HTTP
    # уже сегодня, поэтому событие переживает потерю клиентской телеметрии — а она теряется:
    # батч уходит пачкой и на убитом приложении не долетает вовсе. `decision` уже провалидирован
    # схемой ручки, произвольной строки здесь быть не может.
    analytics.emit(session, "wardrobe_reviewed", props={"decision": decision})
    return wi


async def publishable_own_item(
    session: AsyncSession, *, user_id: int, wardrobe_item_id: int
) -> tuple[WardrobeItem, Item | None]:
    """Вещь шкафа, из которой МОЖНО собрать публикацию (D-137 FR-2/FR-3). Три гарда по порядку
    строгости; строка возвращается ЗАЛОЧЕННОЙ (`_owned` берёт FOR UPDATE), поэтому провенанс
    проставляется дальше без гонки с параллельным дабл-тапом.

    404 на чужую и несуществующую — по образцу `_owned`: разница «нет прав» и «нет вещи» и есть
    утечка, которую закрывал Sprint-2-фикс.

    409 на ЖИВУЮ публикацию — и это же защита от дабл-тапа кнопки. Терминальная публикация
    (отклонена модерацией, снята, отдана) освобождает вещь: человек вправе отдать её ещё раз, и
    `published_item_id` перезапишется на новую.

    Публикация, физически удалённая из БД, приезжает сюда как `None` (FK стоит на SET NULL, но
    гонка возможна) — считаем её законченной: держать вещь заложницей несуществующей строки нечем.

    D-142: вторым элементом возвращается ПРОШЛАЯ публикация, если она способна вернуться в ленту
    (REJECTED). Вызывающий обязан закрыть её через `close_superseded_publication`, иначе на один
    предмет окажутся две живые карточки. Строка публикации лочится здесь же — без этого починка
    старой карточки в соседней вкладке проскакивала бы между проверкой и закрытием.
    """
    wi = await _owned(session, user_id, wardrobe_item_id)
    if wi.source_type == WardrobeSourceType.SHOP_PRODUCT:
        # Товар магазина живёт в шкафу ради примерки и образов — его у человека физически НЕТ, и
        # отдать его даром нельзя. Отдельный код и отдельный текст, а не общий «вещь чужая»: у
        # вещи из ленты владелец другой человек, у товара владельца нет вовсе, и подсказка
        # «отдавать можно только свои» читалась бы как «сначала купи, потом отдавай».
        raise AppError(
            "wardrobe_item_from_shop",
            "Это товар магазина — его нет у тебя на руках. Отдавать можно только свои вещи.",
            422,
        )
    if wi.source_type != WardrobeSourceType.OWN:
        raise AppError(
            "wardrobe_item_not_own",
            "Эта вещь чужая, из твоего избранного. Отдавать можно только свои вещи.",
            422,
        )
    published: Item | None = None
    if wi.published_item_id is not None:
        published = await session.get(Item, wi.published_item_id, with_for_update=True)
        if published is not None and published.status not in PUBLISH_TERMINAL_STATUSES:
            raise AppError(
                "wardrobe_item_already_published",
                "Эта вещь уже в ленте.",
                409,
            )
    revivable = published is not None and published.status in PUBLISH_REVIVABLE_STATUSES
    return wi, (published if revivable else None)


async def close_superseded_publication(session: AsyncSession, item: Item) -> None:
    """Закрыть отклонённую публикацию, которую вытеснила новая (D-142).

    WITHDRAWN, а не удаление: карточка остаётся в «Моих вещах» историей, но кнопка «Исправить и
    отправить снова» гаснет — `resubmit_item` пускает обратно только ACTIVE/REJECTED/NEEDS_REVIEW.

    `terminal_at` сохраняется прежним: он отмечает, когда вещь ВЫШЛА из оборота, и это случилось в
    момент отказа модерации, а не сейчас. Перезаписать его значило бы сдвинуть вещь в 72-часовой
    метрике ликвидности задним числом.
    """
    if item.status is not ItemStatus.REJECTED:
        return  # перестраховка: вызвали не тем статусом — молча ничего не делаем
    keep = item.terminal_at
    item.status = ItemStatus.WITHDRAWN
    await session.flush()
    item.terminal_at = keep
    analytics.emit(
        session,
        "item_withdrawn",
        item_id=item.id,
        props={"by": "superseded_by_republish"},
        actor=item.owner_id,  # D-183: вытесняет сама хозяйка новой публикацией
    )


def display_key(wi: WardrobeItem) -> str:
    """The effective photo key: the cutout only when AUTO + DONE + a real cutout exists, else the
    original (a FAILED / stub / ORIGINAL-toggle item always shows its original)."""
    if (
        wi.display_mode == WardrobeDisplayMode.AUTO
        and wi.bg_status == BgStatus.DONE
        and wi.cutout_photo_key is not None
        and wi.cutout_photo_key != wi.original_photo_key
    ):
        return wi.cutout_photo_key
    return wi.original_photo_key


def has_cutout(wi: WardrobeItem) -> bool:
    return wi.cutout_photo_key is not None and wi.cutout_photo_key != wi.original_photo_key
