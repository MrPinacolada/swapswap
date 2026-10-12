"""Item creation + re-submit. Photos are processed (EXIF-strip/resize/validate) and
uploaded BEFORE the row is created; the item starts PENDING and moderation is enqueued
by the caller."""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError
from app.models.category import Category
from app.models.deal import Deal
from app.models.enums import (
    LIVE_DEAL_STATUSES,
    LIVE_ITEM_STATUSES,
    SIZE_SCALE_MEMBERS,
    ItemCondition,
    ItemSize,
    ItemStatus,
)
from app.models.item import Item
from app.models.user import User
from app.services import analytics
from app.services.images import process_image_full_async
from app.services.storage import StorageProvider, storage_key


def validate_size(category: Category, size: ItemSize | None) -> None:
    """D-52 server-authoritative check. Size is OPTIONAL everywhere (PM/ux: «Не важно» / one-size
    skip must be a valid end state — forcing it kills upload conversion / supply). So: None is
    always OK; a size on a scale-less category (bag/accessory) → 422; a size that doesn't belong to
    category's scale → 422 (the scale-namespaced code can't be smuggled cross-scale)."""
    if size is None:
        return
    if category.size_scale is None:
        raise AppError("size_not_applicable", "У этой категории нет размера.", 422)
    if size not in SIZE_SCALE_MEMBERS[category.size_scale]:
        raise AppError("size_invalid_for_category", "Этот размер не подходит категории.", 422)


def _stamp_pending(item: Item, *, kind: str = "full") -> None:
    """B-53: mark when this PENDING run started — the stuck-PENDING sweeper keys off it (an old
    item resubmitted today must not be swept by its ancient created_at).

    Здесь же растёт `moderation_epoch` — номер прохода. Вызывается ровно там, где вещь входит в
    PENDING (публикация и переотправка), поэтому это единственное место, где счётчик обязан
    сдвинуться. Вердикт сверит его под локом и выбросится, если пришёл от прошлого прохода.

    D-114: `kind` — во сколько обойдётся ЭТОТ проход. `full` — лестница целиком (до 6
    vision-вызовов). `text` — только дешёвый текстовый скрин: фото и категория те же, что у
    действующего одобрения, значит перечитывать снимки нечем и незачем. Пишется здесь, а не
    вычисляется воркером, ровно по той же причине, по которой здесь живёт эпоха: это атрибут
    ПРОХОДА, и он обязан быть свежим для каждого входа в PENDING, иначе воркер прочитает
    решение от прошлого захода."""
    item.moderation_epoch = (item.moderation_epoch or 0) + 1
    item.moderation_meta = {
        **(item.moderation_meta or {}),
        "pending_since": datetime.now(UTC).isoformat(timespec="seconds"),
        "pass_kind": kind,
    }


async def _store_photos(
    storage: StorageProvider, photos_raw: list[bytes], max_dim: int
) -> tuple[list[str], list[str | None]]:
    """Returns (keys, blurhashes) — массивы выровнены по индексу (D-64 perf: плейсхолдеры)."""
    keys: list[str] = []
    hashes: list[str | None] = []
    for raw in photos_raw:
        # raises InvalidImage on bad input. Обработка + blurhash — одним прыжком в поток:
        # синхронно эти пять кадров держали event loop всего процесса (лента у остальных
        # вставала на время чужой публикации).
        img = await process_image_full_async(raw, max_dim)
        key = storage_key(img.ext)
        await storage.put(key, img.data, img.content_type)
        keys.append(key)
        hashes.append(img.blurhash)
    return keys, hashes


async def create_item(
    session: AsyncSession,
    *,
    owner: User,
    category_id: int,
    title: str,
    description: str | None,
    declared_condition: ItemCondition,
    condition_note: str | None,
    size: ItemSize | None,
    photos_raw: list[bytes],
    district: str | None,
    lat: float | None,
    lon: float | None,
    storage: StorageProvider,
    max_dim: int,
    geo_pinned: bool = False,
    from_wardrobe: bool = False,
    give_source: str | None = None,
) -> Item:
    category = await session.get(Category, category_id)
    if category is None:
        raise AppError("category_not_found", "Категория не найдена.", 422)
    validate_size(category, size)  # D-52: size must fit the category's scale (or be absent)

    keys, hashes = await _store_photos(storage, photos_raw, max_dim)
    item = Item(
        owner_id=owner.id,
        category_id=category_id,
        photos=keys,
        photo_blurhashes=hashes,
        title=title.strip(),
        description=description.strip() if description else None,
        # B-05: user-declared condition (immutable); moderation sets the effective one + price.
        declared_condition=declared_condition,
        condition_note=condition_note,
        size=size,  # D-52: user-declared size (validated above)
        district=district or owner.district,
        # B-55: a validated precise pin (geo_pinned) is stored as-is; otherwise coords are the
        # coarse owner-inherited fallback. lat/lon are PRIVATE — never serialized (see model note).
        lat=lat if lat is not None else owner.lat,
        lon=lon if lon is not None else owner.lon,
        geo_pinned=geo_pinned,
        status=ItemStatus.PENDING,
    )
    _stamp_pending(item)
    session.add(item)
    await session.flush()
    # D-137 FR-7: `from_wardrobe` — устойчивая метрика вклада моста «шкаф → лента». Провенанс в
    # `wardrobe_items.published_item_id` исчезает, если человек удалит вещь из шкафа после
    # публикации (`delete_item` сносит строку), и доля вещей ленты, пришедших из гардероба,
    # просела бы молча. Событие удаление переживает.
    #
    # Ключ пишется ТОЛЬКО когда он true: у обычной публикации форма props остаётся прежней, и
    # старые выгрузки с ней сходятся. Отсутствие ключа = «не из шкафа» (в том числе всё до D-137).
    props: dict[str, object] = {"category_id": category_id}
    if from_wardrobe:
        props["from_wardrobe"] = True
    # D-142: ОТКУДА нажали «отдать даром». Без этого конец воронки разбора неотличим от публикации
    # из шторки вещи: `from_wardrobe` истинен в обоих случаях, и шаг «стопка доехала до ленты»
    # посчитать нечем. Ключ пишется, только когда он есть — форма props обычной публикации не
    # меняется, старые выгрузки сходятся.
    if give_source is not None:
        props["give_source"] = give_source
    analytics.emit(session, "item_uploaded", item_id=item.id, props=props, actor=owner.id)
    return item


async def resubmit_item(
    session: AsyncSession,
    *,
    item_id: int,
    owner_id: int,
    photos_raw: list[bytes] | None,
    storage: StorageProvider,
    max_dim: int,
    max_resubmits: int,
    title: str | None = None,
    description: str | None = None,
    condition_note: str | None = None,
    clarify_label: str | None = None,
    category_id: int | None = None,
    size: ItemSize | None = None,
    keep_photo_idx: list[int] | None = None,
) -> tuple[Item, list[str]]:
    """B-53: photos are OPTIONAL (the clarify flow fixes TEXT, not photos), and the owner may
    update title/description (validated by the router with the same rules as create).
    `clarify_label` (sanitized at the API) closes the multi-item axis structurally: the ladder's
    next pass runs focused on it.

    D-114 (B-39 Phase 2, гейты PM+BA+ux 2026-08-21): сюда же въехало РЕДАКТИРОВАНИЕ живой вещи —
    ACTIVE попал в allow-list. Отдельного `PATCH /items/{id}` не заводили сознательно: весь
    дорого выстраданный аппарат — порядок локов, `moderation_epoch`, запрос по живым сделкам,
    восстановление категории (D-44) и ре-валидация размера (D-52) — живёт здесь, и вторая копия
    разъехалась бы багами (см. историю на проверке живой сделки ниже).

    ACTIVE безопасен для правки ровно потому, что на нём структурно не может быть чужого HOLD'а:
    «Хочу забрать» в той же залоченной транзакции уводит вещь в PENDING_ACCEPTANCE
    (`deal_service.request`), а холд ставится ещё позже, на accept. Сделочные статусы в
    allow-list не входят, и запрос по `LIVE_DEAL_STATUSES` ниже добивает гонку.

    Возвращает `(item, orphaned_photo_keys)` — ключи, выпавшие из набора. Удалять их ОБЯЗАН
    вызывающий, ПОСЛЕ коммита: до 2026-08-21 замена фото не удаляла старые кадры никогда, а
    `purge_item_photos` подбирает только то, что лежит в массиве на момент терминала — то есть
    подменённые снимки людей оставались в публичном бакете навсегда.
    """
    item = await session.get(Item, item_id, with_for_update=True)
    if item is None or item.owner_id != owner_id:
        raise AppError("not_found", "Вещь не найдена.", 404)
    # ACTIVE — правка живой вещи (D-114). REJECTED/NEEDS_REVIEW — восстановление после отказа
    # (владелец переснимает, не дожидаясь ручной очереди, D-27).
    if item.status not in (ItemStatus.ACTIVE, ItemStatus.REJECTED, ItemStatus.NEEDS_REVIEW):
        raise AppError(
            "item_not_editable",
            "Эту вещь сейчас нельзя изменить."
            if item.status in LIVE_ITEM_STATUSES
            else "Эту вещь нельзя загрузить заново.",
            409,
        )
    # Восстановление после отказа тратит попытку, правка живой вещи — нет. Счётчик заведён как
    # анти-инъекционный лимит на ОТКЛОНЁННУЮ вещь (B-53, security gate) — clarify-тап потому и
    # расходует его, хотя меняет только текст. Списывать эти же три попытки за «поправила
    # описание» значит оставить хозяйку без бюджета ровно тогда, когда вещь реально отклонят.
    # Трату на правку живой вещи ограничивает суточная квота загрузок (она общая на create +
    # resubmit), а не этот счётчик.
    recovery = item.status in (ItemStatus.REJECTED, ItemStatus.NEEDS_REVIEW)
    # D-103: вещь снял МОДЕРАТОР. Пересдачу тут НЕ запрещаем, хотя соблазн есть: карточка
    # отказа на мобиле общая для всех реджектов, и её кнопка «Исправить и отправить снова»
    # никуда не денется — запрет превратил бы её в вечное «Не получилось, попробуй ещё раз»
    # (экран глотает текст серверной ошибки), то есть в тупик, из которого человек будет
    # долбиться бесконечно. Вместо запрета вещь после пересдачи уходит НЕ В ЛЕНТУ, А К ЧЕЛОВЕКУ
    # (см. `_apply_verdict`): автомодерация эту вещь уже один раз одобрила, и пускать её решать
    # заново значит дать машине отменять вердикт живого модератора.
    # Правило владельца 2026-08-03: менять можно только вещь, которая НЕ в сделке.
    # Спрашиваем СДЕЛКИ, а не статус вещи: статус умеет врать — ночной автоскрыватель
    # (workers/feed_ranking) выбирал ACTIVE, а обновлял по id, и заявка, прилетевшая между
    # выборкой и апдейтом, затиралась в NEEDS_REVIEW прямо под живой сделкой. Дальше эта строка
    # проходила сюда по статусу, resubmit обнулял ей цену — и все три пути возврата ломались:
    # отмена отдавала 404, таймаут-свип молча выходил на каждом прогоне, а снятие вещи
    # пропускало RELEASE. Баллы получательницы замерзали навсегда.
    live_deal = await session.scalar(
        select(Deal.id).where(Deal.item_id == item.id, Deal.status.in_(LIVE_DEAL_STATUSES))
    )
    if live_deal is not None:
        raise AppError("item_in_deal", "Вещь уже в сделке — сейчас её лучше не менять.", 409)
    if recovery and item.resubmit_count >= max_resubmits:
        raise AppError(
            "resubmit_limit",
            "Попытки для этой вещи закончились. Загрузи её заново отдельным фото — "
            "так проверка пройдёт легче.",
            422,
        )

    category_changed = category_id is not None and category_id != item.category_id
    if category_id is not None and category_id != item.category_id:
        # D-44: category-mismatch recovery — the owner re-picks the right category and resubmits.
        # Validated like create_item; the next moderation pass re-checks the new group.
        category = await session.get(Category, category_id)
        if category is None:
            raise AppError("category_not_found", "Категория не найдена.", 422)
        item.category_id = category.id
    # D-52: re-validate size against the (possibly just-changed) category. An explicit size wins;
    # else keep the current one only if it still fits the new scale, otherwise clear it (a category
    # recovery can switch scales, e.g. Брюки→Кроссовки, leaving an APPAREL size on a SHOE category).
    final_category = await session.get(Category, item.category_id)
    if final_category is not None:
        if size is not None:
            validate_size(final_category, size)
            item.size = size
        elif item.size is not None and (
            final_category.size_scale is None
            or item.size not in SIZE_SCALE_MEMBERS[final_category.size_scale]
        ):
            item.size = None
    # D-114: состав фото собирается из ДВУХ частей — какие из уже загруженных кадров владелица
    # оставляет (`keep_photo_keys`, порядок её) плюс что доснимала сейчас. Клиент не может
    # переслать нам обратно то, что уже лежит в S3: у него на руках только URL'ы, а пикер отдаёт
    # локальные файлы. Полная замена набора (старое поведение) осталась частным случаем —
    # `keep_photo_keys=[]` с новыми фото.
    #
    # Оставленные кадры называются ИНДЕКСАМИ, а не ключами: наружу ключи не уезжают никогда —
    # в `ItemRead.photos` лежат presigned-URL'ы, — и клиенту их попросту неоткуда взять. Заодно
    # индекс невозможно подобрать: он ограничен собственным набором вещи, тогда как ключ пришлось
    # бы фильтровать, чтобы в карточку не подставили чужой подсмотренный кадр.
    old_keys = list(item.photos)
    if keep_photo_idx is not None or photos_raw:
        kept = (
            list(
                dict.fromkeys(old_keys[i] for i in keep_photo_idx if 0 <= i < len(old_keys))
            )  # порядок владелицы, без дублей: первый кадр — обложка
            if keep_photo_idx is not None
            else ([] if photos_raw else old_keys)
        )
        # Блюрхэши выровнены по индексу с ключами (D-64) — переносим ровно те, что остались.
        # Массив бывает и короче ключей (легаси-строка до D-64), поэтому индекс проверяем.
        old_hashes = list(item.photo_blurhashes or [])
        kept_hashes: list[str | None] = [
            old_hashes[old_keys.index(k)] if old_keys.index(k) < len(old_hashes) else None
            for k in kept
        ]
        added_keys, added_hashes = (
            await _store_photos(storage, photos_raw, max_dim) if photos_raw else ([], [])
        )
        if not kept and not added_keys:
            raise AppError("photos_required", "Нужно хотя бы одно фото вещи.", 422)
        item.photos = kept + added_keys
        item.photo_blurhashes = kept_hashes + added_hashes
    orphaned = [k for k in old_keys if k not in item.photos]
    photos_changed = list(item.photos) != old_keys
    if title is not None:
        item.title = title
    if description is not None:
        item.description = description
    # Заметка о состоянии — такой же пользовательский текст, как название: рендерится на карточке
    # в ленте и проходит текстовый скрин (B-40). Без неё в правке поле экрана было бы мёртвым.
    if condition_note is not None:
        item.condition_note = condition_note or None
    if clarify_label is not None:
        # Structural clarify (B-53): recorded for the ladder AND appended to the description so
        # the choice is user-visible and re-screened by the B-40 text check.
        meta = dict(item.moderation_meta or {})
        multi = dict(meta.get("multiple_items") or {})
        multi["user_selected_item"] = clarify_label
        meta["multiple_items"] = multi
        item.moderation_meta = meta
        suffix = f"Отдаю: {clarify_label}"
        if suffix.casefold() not in (item.description or "").casefold():
            item.description = f"{item.description}\n{suffix}" if item.description else suffix
    # D-114 «умный пасс» (решение владельца 2026-08-21). Дешёвый текстовый проход положен ровно
    # тогда, когда перечитывать снимки НЕЧЕМ: вещь пришла из ленты (значит действующее одобрение
    # у неё есть), фото те же и категория та же. Любое из трёх не сошлось — полная лестница.
    #
    # Условие «пришла из ленты» здесь не про удобство, а про дыру: без него владелица вещи,
    # отклонённой ЗА ФОТО, правила бы одно слово в описании и проезжала в ленту мимо зрения
    # модели. Отказ снимается только тем, что его вызвало.
    #
    # Состояние и цена обязаны уже стоять на строке: быстрый проход их не выводит, а переносит.
    # У вещи из ленты они есть всегда (без них `_apply_verdict` увёл бы её к человеку), но на
    # легаси-строке могут и не оказаться — тогда честнее сходить лестницей, чем вернуть в ленту
    # вещь без цены.
    fast = (
        not recovery
        and not photos_changed
        and not category_changed
        and item.condition is not None
        and item.price_points is not None
    )
    if recovery:
        item.resubmit_count += 1
    item.status = ItemStatus.PENDING
    item.rejected_reason = None
    if not fast:
        item.condition = None
    # Цену НЕ обнуляем: новый вердикт её всё равно перезапишет, а пока вещь на перепроверке
    # None протекал наружу как «0 баллов» — у всех, кто сохранил вещь («Сохранённые» берут
    # `price_points or 0`). Плюс на None спотыкались денежные пути возврата.
    # На быстром проходе состояние тоже остаётся: оно описывает СНИМКИ, а снимки не менялись —
    # обнулить его значило бы заставить воркер выводить заново то, что уже выведено.
    _stamp_pending(item, kind="text" if fast else "full")
    # D-60: resubmit отдельно от item_uploaded — иначе числитель модерации (item_moderated:*)
    # систематически больше знаменателя загрузок и воронка врёт.
    #
    # `source` разводит внутри одного события правку живой вещи и восстановление после отказа:
    # без метки добровольные правки попадали бы в числитель воронки «отказ → пересдача →
    # результат», под которую эта воронка и строилась, и её конверсия стала бы нечитаемой.
    analytics.emit(
        session,
        "item_resubmitted",
        item_id=item.id,
        props={
            "attempt": item.resubmit_count,
            "source": "reject_recovery" if recovery else "owner_edit",
            "pass_kind": "text" if fast else "full",
        },
    )
    await session.flush()
    return item, orphaned


def tryon_photo_ok(item: Item) -> bool | None:
    """Дескриптивный флаг «есть кадр, пригодный для виртуальной примерки» (PM-gate 2026-07-15,
    амендмент D-53 §6 промпта). Источник — moderation_meta.tryon_available (B-05); None (нет
    вердикта / легаси-вещь) трактуется клиентом как «не показывать предупреждение» — старые вещи
    не стигматизируем. Строгий bool-чек: мусор из меты наружу не выходит."""
    raw = (item.moderation_meta or {}).get("tryon_available")
    return raw if isinstance(raw, bool) else None
