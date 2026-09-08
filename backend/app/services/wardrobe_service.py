"""Wardrobe CRUD (D-66): add own / from-feed garments, toggle background, mini-tag, delete, retry.

Photos are private wardrobe/ SNAPSHOTS — a FEED_ITEM copies the source Item's photo + title at
add-time, so the wardrobe survives the item leaving the feed / the D-15 purge / a deleted Item.
Thin service: the router commits and enqueues bg-removal after a fresh add / retry.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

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
from app.models.wardrobe_custom_category import WardrobeCustomCategory
from app.models.wardrobe_drawer_pref import WardrobeDrawerPref
from app.models.wardrobe_item import WardrobeItem
from app.services import analytics
from app.services.images import process_image_async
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


async def _own_count(session: AsyncSession, user_id: int) -> int:
    total = await session.scalar(
        select(func.count())
        .select_from(WardrobeItem)
        .where(
            WardrobeItem.user_id == user_id,
            WardrobeItem.source_type == WardrobeSourceType.OWN,
        )
    )
    return total or 0


async def _total_count(session: AsyncSession, user_id: int) -> int:
    total = await session.scalar(
        select(func.count()).select_from(WardrobeItem).where(WardrobeItem.user_id == user_id)
    )
    return total or 0


async def has_any_item(session: AsyncSession, *, user_id: int) -> bool:
    """Есть ли в шкафу хоть одна вещь. Не `_total_count() > 0`: считать все строки, чтобы узнать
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


def counts_of(rows: list[WardrobeItem]) -> tuple[dict[str, int], dict[int, int], int, int]:
    """Агрегаты (by_group, by_category, total, own_total) ИЗ УЖЕ ЗАГРУЖЕННЫХ строк.

    Считаются на питоне, а не отдельным GROUP BY, сознательно (ревью 2026-08-19). Второй стейтмент
    в READ COMMITTED берёт свой снапшот: коммит батча между выборкой списка и агрегатом давал
    `total`, не равный `len(items)` В ОДНОМ И ТОМ ЖЕ ответе — а батч и поллинг списка идут
    одновременно, это штатный флоу. Плюс лишний round-trip на каждый четырёхсекундный поллинг.

    ⚠️ Верно ровно пока список отдаётся ЦЕЛИКОМ. В момент включения пагинации счётчики обязаны
    стать SQL-агрегатом по всему шкафу — иначе они молча начнут считать страницу.

    Разбивка по СЫРОМУ `group_key`: коллапс десяти групп в пятёрку живёт в клиентском
    `lib/wardrobe.ts`, и вторая его копия здесь разъехалась бы с первой. Вещь попадает ровно в одну
    корзину: полка приоритетнее группы (D-94). Ключ "" — вещь без группы (клиентский `bucketOf`
    сводит такую в OTHER).
    """
    by_group: dict[str, int] = {}
    by_category: dict[int, int] = {}
    own_total = 0
    for wi in rows:
        if wi.source_type == WardrobeSourceType.OWN:
            own_total += 1
        if wi.custom_category_id is not None:
            by_category[wi.custom_category_id] = by_category.get(wi.custom_category_id, 0) + 1
        else:
            key = wi.group_key or ""
            by_group[key] = by_group.get(key, 0) + 1
    return by_group, by_category, len(rows), own_total


async def add_own_item(
    session: AsyncSession,
    storage: StorageProvider,
    *,
    user_id: int,
    photo_raw: bytes,
    group_key: str | None,
    title: str | None,
    max_own_items: int,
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
    if await _own_count(session, user_id) >= max_own_items:
        raise AppError("wardrobe_full", f"В гардеробе уже {max_own_items} своих вещей.", 422)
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
    # D-115: до этого гардероб не эмитил НИ ОДНОГО события — ни на бэке, ни на клиенте. То есть
    # нельзя было ответить даже на «сколько вещей реально завели» иначе как прямым SQL по
    # таблице, и уж точно нельзя было отличить источник. Пишем ФАКТ создания, а не намерение:
    # клиентский тап живёт в батче телеметрии и теряется при выгрузке, серверная строка — нет.
    # `source` приходит с клиента и на строку вещи не сохраняется: он про поведение, не про вещь.
    analytics.emit(
        session,
        "wardrobe_item_added",
        props={"source": source, "group_key": group_key, "kind": "own"},
    )
    return wi


async def add_feed_item(
    session: AsyncSession,
    storage: StorageProvider,
    *,
    user_id: int,
    item_id: int,
    max_items: int,
    max_dim: int,
) -> tuple[WardrobeItem, bool]:
    """Idempotent (partial unique on user+item for FEED_ITEM): returns (item, created) so the caller
    enqueues bg-removal only on a fresh add. Photo + title are snapshots — independent of the
    source Item."""
    existing = await session.scalar(
        select(WardrobeItem).where(
            WardrobeItem.user_id == user_id,
            WardrobeItem.item_id == item_id,
            WardrobeItem.source_type == WardrobeSourceType.FEED_ITEM,
        )
    )
    if existing is not None:
        return existing, False

    # Кап ПОСЛЕ идемпотентной ветки: повтор той же вещи на полном шкафу обязан остаться успешным,
    # иначе ретрай клиента превращается в ошибку на ровном месте. И ДО заливки фото (порядок как в
    # add_own_item), чтобы отказ не оставлял сироту в S3.
    #
    # Кап висит ТОЛЬКО на импорте и НИКОГДА не блокирует свои фото (ревью 2026-08-19). Общий
    # потолок на обоих путях означал бы, что человек, набравший импортом 200 чужих вещей, не может
    # сфотографировать НИ ОДНОЙ своей при нуле своих из пятидесяти. Гардероб — про свои вещи,
    # закрывать их чужим избранным нельзя. Отсюда потолок шкафа = max_items + max_own_items.
    #
    # Лок — как в create_custom_category: без него двойной тап или ретрай на таймауте пробивает
    # count-check-then-insert гонкой (прецедент и объяснение там же).
    await session.execute(select(func.pg_advisory_xact_lock(user_id)))
    have = await _total_count(session, user_id)
    if have >= max_items:
        # Число НАСТОЯЩЕЕ, а не потолок: легаси-шкаф, набранный до появления капа, может быть
        # больше потолка, и «уже 200» при фактических 340 не даёт понять, сколько удалять.
        raise AppError(
            "wardrobe_full", f"В гардеробе уже {have} вещей — больше не поместится.", 422
        )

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

    # Snapshot the source's first photo into a private wardrobe/ key. Prod stores S3 KEYS in
    # item.photos → read from storage; dev-seed / legacy rows may hold an external URL → fetch it
    # (prod never hits that branch — photos are keys, not user-supplied URLs). Normalise through
    # process_image (validate + EXIF-strip + resize) so the wardrobe copy is format-independent.
    # Any unreadable source (bad/purged key, unreachable URL, non-image) → graceful 422, not a 500.
    src = item.photos[0]
    try:
        if src.startswith(("http://", "https://")):
            async with httpx.AsyncClient(timeout=10.0, follow_redirects=True) as client:
                resp = await client.get(src)
                resp.raise_for_status()
                raw = resp.content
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


async def list_items(session: AsyncSession, *, user_id: int) -> list[WardrobeItem]:
    # D-95: непереставленные (sort_order NULL) первыми по новизне, затем ручной порядок.
    rows = await session.scalars(
        select(WardrobeItem)
        .where(WardrobeItem.user_id == user_id)
        .order_by(
            WardrobeItem.sort_order.isnot(None),
            WardrobeItem.sort_order.asc(),
            WardrobeItem.id.desc(),
        )
    )
    return list(rows)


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


async def delete_item(
    session: AsyncSession, storage: StorageProvider, *, user_id: int, wardrobe_item_id: int
) -> None:
    wi = await _owned(session, user_id, wardrobe_item_id)
    # wardrobe/ objects are private copies (both the snapshot original and the cutout) → safe to
    # delete. LookItem FKs CASCADE, so slots free automatically.
    keys = {wi.original_photo_key}
    if wi.cutout_photo_key and wi.cutout_photo_key != wi.original_photo_key:
        keys.add(wi.cutout_photo_key)
    await session.delete(wi)
    for key in keys:
        await storage.delete(key)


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
        ItemStatus.CHARITY_PENDING,
    }
)


def linked_item_id(wi: WardrobeItem) -> int | None:
    """Публикация/источник, к которым привязана вещь шкафа. У OWN это КУДА она уехала
    (`published_item_id`, D-137), у FEED_ITEM — ОТКУДА пришла (`item_id`).

    Одно место на оба смысла, потому что оба читателя (`given_away` и `item_status`) обязаны
    смотреть на одну и ту же вещь: разъехавшись, они дали бы плитку «Отдана» без статуса и наоборот.
    """
    if wi.source_type == WardrobeSourceType.OWN:
        return wi.published_item_id
    return wi.item_id


async def item_statuses_for(
    session: AsyncSession, rows: Sequence[WardrobeItem]
) -> dict[int, ItemStatus]:
    """Статусы связанных вещей — ОДНИМ запросом на весь список (`id IN (…)`).

    Пер-элементный `session.get` дал бы N обращений на шкаф в 200 строк, причём на самой горячей
    ручке гардероба. Пустой вход — пустой ответ без запроса (`IN ()` не бесплатен, а у нового
    человека шкаф пуст).
    """
    ids = {i for i in (linked_item_id(wi) for wi in rows) if i is not None}
    if not ids:
        return {}
    result = await session.execute(select(Item.id, Item.status).where(Item.id.in_(ids)))
    return {row_id: status for row_id, status in result}


def review_pending(
    wi: WardrobeItem,
    *,
    keep_days: int,
    later_hours: int,
    min_age_days: int,
    now: datetime | None = None,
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
        return wi
    wi.review_decision = (
        WardrobeReviewDecision.KEEP if decision == "keep" else WardrobeReviewDecision.LATER
    )
    wi.reviewed_at = datetime.now(UTC)
    return wi


async def publishable_own_item(
    session: AsyncSession, *, user_id: int, wardrobe_item_id: int
) -> WardrobeItem:
    """Вещь шкафа, из которой МОЖНО собрать публикацию (D-137 FR-2/FR-3). Три гарда по порядку
    строгости; строка возвращается ЗАЛОЧЕННОЙ (`_owned` берёт FOR UPDATE), поэтому провенанс
    проставляется дальше без гонки с параллельным дабл-тапом.

    404 на чужую и несуществующую — по образцу `_owned`: разница «нет прав» и «нет вещи» и есть
    утечка, которую закрывал Sprint-2-фикс.

    409 на ЖИВУЮ публикацию — и это же защита от дабл-тапа кнопки. Терминальная публикация
    (отклонена модерацией, снята, отдана, ушла в благотворительность) освобождает вещь: человек
    вправе отдать её ещё раз, и `published_item_id` перезапишется на новую.

    Публикация, физически удалённая из БД, приезжает сюда как `None` (FK стоит на SET NULL, но
    гонка возможна) — считаем её законченной: держать вещь заложницей несуществующей строки нечем.
    """
    wi = await _owned(session, user_id, wardrobe_item_id)
    if wi.source_type != WardrobeSourceType.OWN:
        raise AppError(
            "wardrobe_item_not_own",
            "Эта вещь чужая, из твоего избранного. Отдавать можно только свои вещи.",
            422,
        )
    if wi.published_item_id is not None:
        published = await session.get(Item, wi.published_item_id)
        if published is not None and published.status not in PUBLISH_TERMINAL_STATUSES:
            raise AppError(
                "wardrobe_item_already_published",
                "Эта вещь уже в ленте.",
                409,
            )
    return wi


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
