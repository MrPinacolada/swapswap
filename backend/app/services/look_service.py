"""Wardrobe looks (D-66): saved outfits — slot CRUD over a user's WardrobeItems.

A Look groups WardrobeItems into slots (TOP/BOTTOM/DRESS/OUTERWEAR/FOOTWEAR/BAG/ACCESSORY). One item
per single slot (partial unique in the DB mirrors this); ACCESSORY is the open slot (multiple,
capped by max_accessories). D-98: слоистость РАЗРЕШЕНА — платье сосуществует с верхом, низом и
верхней одеждой (прежнее взаимоисключение DRESS ⟂ TOP/BOTTOM снято owner'ом 2026-08-16).
A garment appears at most once per look — re-slotting moves it, never duplicates.

This is the COMPOSE layer only. Trying a look on via fashn (variant A, chained calls) is a separate
later slice, gated on the econ-review + fashn price check (wardrobe.md §4.1) — nothing here calls
out to fashn.
"""

from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError
from app.models.enums import LookSlot
from app.models.look import Look
from app.models.look_item import LookItem
from app.models.wardrobe_item import WardrobeItem


async def _looks_count(session: AsyncSession, user_id: int) -> int:
    total = await session.scalar(
        select(func.count()).select_from(Look).where(Look.user_id == user_id)
    )
    return total or 0


async def _owned_look(
    session: AsyncSession, user_id: int, look_id: int, *, lock: bool = False
) -> Look:
    # lock=True holds the look row FOR UPDATE — every slot mutation takes it first, so concurrent
    # edits to the same look serialize and can't race the single-slot / accessory-cap checks below.
    look = await session.get(Look, look_id, with_for_update=lock)
    if look is None or look.user_id != user_id:
        raise AppError("not_found", "Образ не найден.", 404)
    return look


async def create_look(
    session: AsyncSession, *, user_id: int, title: str | None, max_looks: int
) -> Look:
    if await _looks_count(session, user_id) >= max_looks:
        raise AppError("wardrobe_looks_full", f"У тебя уже {max_looks} образов.", 422)
    look = Look(user_id=user_id, title=title.strip() if title else None)
    session.add(look)
    await session.flush()
    return look


async def list_looks(session: AsyncSession, *, user_id: int) -> list[Look]:
    rows = await session.scalars(
        select(Look).where(Look.user_id == user_id).order_by(Look.id.desc())
    )
    return list(rows)


async def get_look(session: AsyncSession, *, user_id: int, look_id: int) -> Look:
    return await _owned_look(session, user_id, look_id)


async def members_for(
    session: AsyncSession, look_ids: list[int]
) -> dict[int, list[tuple[LookItem, WardrobeItem]]]:
    """(LookItem, WardrobeItem) pairs per look, in insertion order. No ORM relationships (house
    style — explicit joins) → one query covers a whole list of looks for the feed."""
    out: dict[int, list[tuple[LookItem, WardrobeItem]]] = {lid: [] for lid in look_ids}
    if not look_ids:
        return out
    rows = await session.execute(
        select(LookItem, WardrobeItem)
        .join(WardrobeItem, WardrobeItem.id == LookItem.wardrobe_item_id)
        .where(LookItem.look_id.in_(look_ids))
        .order_by(LookItem.id.asc())
    )
    for li, wi in rows.all():
        out[li.look_id].append((li, wi))
    return out


async def rename_look(
    session: AsyncSession, *, user_id: int, look_id: int, title: str | None
) -> Look:
    look = await _owned_look(session, user_id, look_id)
    look.title = title.strip() if title else None
    return look


async def delete_look(session: AsyncSession, *, user_id: int, look_id: int) -> str | None:
    """Удаляет лук; возвращает S3-ключ примерочного композита (лицо/тело юзера на кадре) —
    роут обязан best-effort удалить его из storage ПОСЛЕ commit (security-review MEDIUM:
    likeness не живёт дольше своей ссылки, D-15-дисциплина как у delete_item)."""
    look = await _owned_look(session, user_id, look_id)
    tryon_key = look.tryon_result_key
    await session.delete(look)  # LookItem FKs CASCADE → slots free with it
    return tryon_key


async def set_item(
    session: AsyncSession,
    *,
    user_id: int,
    look_id: int,
    wardrobe_item_id: int,
    slot: LookSlot,
    max_accessories: int,
) -> Look:
    """Place a garment into a slot. Idempotent per (look, garment): if the garment is already in the
    look it MOVES to the new slot; a single slot's current occupant is evicted; ACCESSORY appends up
    to the cap. Одна вещь на одиночный слот — единственное структурное правило образа (D-98)."""
    look = await _owned_look(session, user_id, look_id, lock=True)
    wi = await session.get(WardrobeItem, wardrobe_item_id)
    if wi is None or wi.user_id != user_id:
        raise AppError("not_found", "Вещь не найдена.", 404)

    existing = list(await session.scalars(select(LookItem).where(LookItem.look_id == look_id)))
    same = next((li for li in existing if li.wardrobe_item_id == wardrobe_item_id), None)
    if same is not None and same.slot == slot:
        return look  # already there — no-op

    # Rows to evict: the garment's own prior placement (we re-insert it in the new slot) and, for a
    # single slot, whatever currently occupies it.
    to_remove: list[LookItem] = []
    if same is not None:
        to_remove.append(same)
    if slot != LookSlot.ACCESSORY:
        occupant = next((li for li in existing if li.slot == slot and li is not same), None)
        if occupant is not None:
            to_remove.append(occupant)

    # D-98 (owner 2026-08-16): взаимоисключения DRESS ⟂ TOP/BOTTOM больше НЕТ. Оно было
    # инженерным дефолтом, принятым без owner'а (wardrobe.md §4.1 «BA-open»), и запрещало
    # реальные слоистые образы: платье поверх водолазки, платье поверх юбки/джинсов, платье
    # с пальто. Единственное структурное правило — одна вещь на одиночный слот.

    if slot == LookSlot.ACCESSORY:
        remaining = [li for li in existing if li.slot == LookSlot.ACCESSORY and li not in to_remove]
        if len(remaining) >= max_accessories:
            raise AppError(
                "look_accessories_full", f"В образе уже {max_accessories} аксессуаров.", 422
            )

    for li in to_remove:
        await session.delete(li)
    if to_remove:
        await session.flush()  # clear the slot(s) before re-insert → respects the partial unique
    session.add(LookItem(look_id=look_id, wardrobe_item_id=wardrobe_item_id, slot=slot))
    await session.flush()
    return look


async def remove_item(
    session: AsyncSession, *, user_id: int, look_id: int, wardrobe_item_id: int
) -> Look:
    look = await _owned_look(session, user_id, look_id, lock=True)
    li = await session.scalar(
        select(LookItem).where(
            LookItem.look_id == look_id, LookItem.wardrobe_item_id == wardrobe_item_id
        )
    )
    if li is None:
        raise AppError("not_found", "Этой вещи нет в образе.", 404)
    await session.delete(li)
    return look
