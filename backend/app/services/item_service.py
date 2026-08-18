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
    SIZE_SCALE_MEMBERS,
    ItemCondition,
    ItemSize,
    ItemStatus,
)
from app.models.item import Item
from app.models.user import User
from app.services import analytics
from app.services.images import blurhash_for, process_image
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


def _stamp_pending(item: Item) -> None:
    """B-53: mark when this PENDING run started — the stuck-PENDING sweeper keys off it (an old
    item resubmitted today must not be swept by its ancient created_at).

    Здесь же растёт `moderation_epoch` — номер прохода. Вызывается ровно там, где вещь входит в
    PENDING (публикация и переотправка), поэтому это единственное место, где счётчик обязан
    сдвинуться. Вердикт сверит его под локом и выбросится, если пришёл от прошлого прохода."""
    item.moderation_epoch = (item.moderation_epoch or 0) + 1
    item.moderation_meta = {
        **(item.moderation_meta or {}),
        "pending_since": datetime.now(UTC).isoformat(timespec="seconds"),
    }


async def _store_photos(
    storage: StorageProvider, photos_raw: list[bytes], max_dim: int
) -> tuple[list[str], list[str | None]]:
    """Returns (keys, blurhashes) — массивы выровнены по индексу (D-64 perf: плейсхолдеры)."""
    keys: list[str] = []
    hashes: list[str | None] = []
    for raw in photos_raw:
        data, content_type, ext = process_image(raw, max_dim)  # raises InvalidImage on bad input
        key = storage_key(ext)
        await storage.put(key, data, content_type)
        keys.append(key)
        hashes.append(blurhash_for(data))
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
    analytics.emit(session, "item_uploaded", item_id=item.id, props={"category_id": category_id})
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
    clarify_label: str | None = None,
    category_id: int | None = None,
    size: ItemSize | None = None,
) -> Item:
    """B-53: photos are now OPTIONAL (the clarify flow fixes TEXT, not photos), and the owner may
    update title/description (validated by the router with the same rules as create). The item is
    REJECTED/NEEDS_REVIEW — out of the feed — so text edits here don't reopen the deferred B-39
    Phase-2 debate about editing ACTIVE items. `clarify_label` (sanitized at the API) closes the
    multi-item axis structurally: the ladder's next pass runs focused on it."""
    item = await session.get(Item, item_id, with_for_update=True)
    if item is None or item.owner_id != owner_id:
        raise AppError("not_found", "Вещь не найдена.", 404)
    # Resubmit from REJECTED or NEEDS_REVIEW (owner re-photographs instead of waiting on the
    # manual queue, D-27). Same shared counter either way — the clarify tap consumes it too
    # (bounded injection/spend, B-53 security gate).
    if item.status not in (ItemStatus.REJECTED, ItemStatus.NEEDS_REVIEW):
        raise AppError("not_rejected", "Эту вещь нельзя загрузить заново.", 409)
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
    if item.resubmit_count >= max_resubmits:
        raise AppError(
            "resubmit_limit",
            "Попытки для этой вещи закончились. Загрузи её заново отдельным фото — "
            "так проверка пройдёт легче.",
            422,
        )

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
    if photos_raw:
        item.photos, item.photo_blurhashes = await _store_photos(storage, photos_raw, max_dim)
    if title is not None:
        item.title = title
    if description is not None:
        item.description = description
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
    item.resubmit_count += 1
    item.status = ItemStatus.PENDING
    item.rejected_reason = None
    item.condition = None
    # Цену НЕ обнуляем: новый вердикт её всё равно перезапишет, а пока вещь на перепроверке
    # None протекал наружу как «0 баллов» — у всех, кто сохранил вещь («Сохранённые» берут
    # `price_points or 0`). Плюс на None спотыкались денежные пути возврата.
    _stamp_pending(item)
    # D-60: resubmit отдельно от item_uploaded — иначе числитель модерации (item_moderated:*)
    # систематически больше знаменателя загрузок и воронка врёт.
    analytics.emit(
        session, "item_resubmitted", item_id=item.id, props={"attempt": item.resubmit_count}
    )
    await session.flush()
    return item


def tryon_photo_ok(item: Item) -> bool | None:
    """Дескриптивный флаг «есть кадр, пригодный для виртуальной примерки» (PM-gate 2026-07-15,
    амендмент D-53 §6 промпта). Источник — moderation_meta.tryon_available (B-05); None (нет
    вердикта / легаси-вещь) трактуется клиентом как «не показывать предупреждение» — старые вещи
    не стигматизируем. Строгий bool-чек: мусор из меты наружу не выходит."""
    raw = (item.moderation_meta or {}).get("tryon_available")
    return raw if isinstance(raw, bool) else None
