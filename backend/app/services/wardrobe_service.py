"""Wardrobe CRUD (D-66): add own garments and store products, toggle background, mini-tag, delete,
retry.

Photos are private wardrobe/ SNAPSHOTS — a SHOP_PRODUCT copies the product's frame + title at
add-time, so the wardrobe survives the store dropping the product. Thin service: the router
commits and enqueues bg-removal after a fresh add / retry.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from typing import Any

from sqlalchemy import ColumnElement, func, literal, select, tuple_, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.errors import AppError
from app.models.category import Category
from app.models.enums import (
    BgStatus,
    LookSlot,
    WardrobeDisplayMode,
    WardrobeSourceType,
    WardrobeWarmth,
)
from app.models.look import Look
from app.models.look_item import LookItem
from app.models.shop import ShopProduct
from app.models.user import User
from app.models.wardrobe_custom_category import WardrobeCustomCategory
from app.models.wardrobe_drawer_pref import WardrobeDrawerPref
from app.models.wardrobe_item import WardrobeItem
from app.services import (
    analytics,
    entitlements,
    free_grants,
    shop_features,
    shop_frames,
    shop_media,
)
from app.services.images import FEED_EXTRA_FORMATS, process_image_async, process_image_full_async
from app.services.moderation import parse_visual_attrs
from app.services.storage import StorageProvider, storage_key
from app.services.weather_score import default_warmth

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
    # Сериализация конкурентных созданий одного юзера (ревью 2026-08-15, advisory-лок на человека):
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


# D-95: допустимые ключи ящиков в пользовательском порядке комода.
_DRAWER_KEY_RE = re.compile(r"^(TOPS|BOTTOMS|DRESSES|FOOTWEAR|OTHER|c\d+)$")


async def get_drawer_order(session: AsyncSession, *, user_id: int) -> list[str]:
    row = await session.get(WardrobeDrawerPref, user_id)
    return list(row.drawer_order) if row is not None else []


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
    # тот же advisory-лок, что у create выше.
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
    session: AsyncSession, *, user_id: int, product_ids: Sequence[int], mine_only: bool = True
) -> set[int]:
    """Какие из этих товаров магазина у человека СВОИ — лежат в «Мои» после «В шкаф» (22.09,
    смысл с 26.10).

    Один запрос на страницу (`shop_product_id IN (…)`) вместо EXISTS на карточку, пустой вход —
    пустой ответ без запроса. Строка товара у человека одна при любом типе (`add_shop_product`
    ищет её без фильтра типа под локом), поэтому «уже добавлено» для записи и «её вещь» для
    кнопки — разные вопросы: здесь второй. `mine_only=False` — первый: «товар лежит в Шкафу в любом
    виде» (защита от скипа, признак ухода в магазин из Шкафа).
    """
    if not product_ids:
        return set()
    # Только её вещи (`OWN` после «В шкаф», владелец 26.10): кнопка «В шкаф» значит «эта вещь у
    # меня есть». Строку `SHOP_PRODUCT` кладёт система (образ, «Собрать с ним образ»), и с ней
    # кнопка оставалась «В Шкафу» — сказать «у меня есть» было нельзя (гейт 26.10, tester M-7).
    q = select(WardrobeItem.shop_product_id).where(
        WardrobeItem.user_id == user_id, WardrobeItem.shop_product_id.in_(product_ids)
    )
    if mine_only:
        q = q.where(WardrobeItem.source_type == WardrobeSourceType.OWN)
    rows = await session.scalars(q)
    return {i for i in rows if i is not None}


@dataclass(frozen=True)
class WardrobeAggregates:
    """Счётчики по ВСЕМУ шкафу: бирки чипов, размер, число своих вещей."""

    by_group: dict[str, int]
    by_category: dict[int, int]
    total: int
    own_total: int
    #: Свои вещи «на руках». До выпила Даром из них вычитались отданные (D-142); отдавать больше
    #: некуда, и число равно `own_total`. Поле оставлено в контракте ручки.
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
    return WardrobeAggregates(by_group, by_category, total, own_total, own_total, shop_total)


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
            update(User).where(User.id == user_id).values(own_items_added=User.own_items_added + 1)
        )
        # SPEC-2, шаг 5 (владелец 16.11): новая своя вещь — ещё один образ на своём фото на этой
        # местной неделе, не больше одной награды в неделю. Счёт по номеру (`free_grants`).
        owner = await session.get(User, user_id)
        if owner is not None:
            await free_grants.grant_week_bonus(
                session,
                get_settings(),
                phone=owner.phone,
                week=entitlements.look_week(owner.city, entitlements.now_utc()),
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
    # Строка с этим товаром любого вида: после «В шкаф» она её (`OWN`, 26.10), и система не
    # заводит рядом вторую магазинную. Дубль держит лок выше (индекс — только на магазинные).
    existing = await session.scalar(
        select(WardrobeItem).where(
            WardrobeItem.user_id == user_id,
            WardrobeItem.shop_product_id == product.id,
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


def claim_shop_item(wi: WardrobeItem) -> bool:
    """«В шкаф» с экрана товара или из ленты (владелец 26.10): «эта вещь у меня есть» — строка
    становится её (`OWN`): «Мои», счётчик «Мои N», в образах «Твоя». Ссылка на товар остаётся
    (кадр, «где взять» не показываем, но магазин в примерке — да). Название — словом категории:
    у её вещи название уходит в запрос Нити, а название из фида партнёра туда не пускаем (M-1).
    Бесплатных утр не даёт: `own_items_added` растёт только у снятых самой. `False` — уже её."""
    from app.services.autopost import wording  # noqa: PLC0415 — цикл импорта через shop_look_card

    if wi.source_type == WardrobeSourceType.OWN:
        return False
    word = wording.category_singular(wi.category_key)
    wi.source_type = WardrobeSourceType.OWN
    wi.title = (word[:1].upper() + word[1:]) if word else None
    return True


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
    """«Мои» Шкафа 2.0 (`11-wave2-spec.md` 1.1): только снятые ею (`OWN`). Товары магазинов (они
    в «Из магазинов») сюда не входят."""
    return [WardrobeItem.source_type == WardrobeSourceType.OWN]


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
