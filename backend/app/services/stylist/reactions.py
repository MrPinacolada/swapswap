"""♥ и «Не очень» на образе Нити (волна 4, `18-wave4-spec.md` 3.2–3.3).

♥ (решение владельца 21.10): вещи магазина образа ложатся в Шкаф «Из магазинов» тем же путём, что
«В шкаф» (`wardrobe_service.add_shop_product`), и создаётся `Look(kind='stylist')` на полке. До ♥
строк `Look` нет — полка не засоряется (блокер 2 гейта снят устройством). «Отменить» снимает образ с
полки; вещи остаются в Шкафу — их положили явным ♥. Вещь, которую не добавить (фото не скачалось),
остаётся в образе строкой «где взять».

«Не очень» — в `payload` ответа и в факты памяти, строк `Look` не создаёт. Причины — закрытый список
Нити; `too_much_shop` (владелец 21.10) — охранная метрика дохода.

Шаг 7.2 п. 2: каждая смена реакции идёт во вкус ленты по вещам магазина образа (`look_taste`).
"""

from __future__ import annotations

import contextlib
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.errors import AppError
from app.models.enums import LookSlot, ShopProductStatus
from app.models.look import Look
from app.models.look_item import LookItem
from app.models.new_accent import StylistMessage
from app.models.shop import ShopProduct
from app.models.wardrobe_item import WardrobeItem
from app.services import look_taste, shop_service, wardrobe_service
from app.services.storage import StorageProvider
from app.services.stylist import memory, thread

MEH_REASONS: frozenset[str] = frozenset(
    {"not_my_style", "not_weather", "too_bold", "other", "too_much_shop"}
)
_OCCASION_TITLES: dict[str, str] = {
    "office": "В офис",
    "date": "На свидание",
    "party": "На вечеринку",
    "culture": "На выставку",
    "interview": "На собеседование",
    "wedding_guest": "На свадьбу",
    "celebration": "На праздник",
    "travel": "В поездку",
    "outdoor": "На прогулку",
    "everyday": "На каждый день",
}


@dataclass
class Reacted:
    look: dict[str, Any]
    added_wids: list[int] = field(default_factory=list)
    not_added: list[int] = field(default_factory=list)
    #: Товары магазина образа — для сигналов вкуса ленты (шаг 7).
    product_ids: list[int] = field(default_factory=list)


async def _answer_look(
    session: AsyncSession, user_id: int, answer_id: int, n: int
) -> tuple[StylistMessage, list[dict[str, Any]], dict[str, Any]]:
    row = await session.scalar(
        select(StylistMessage)
        .where(
            StylistMessage.id == answer_id,
            StylistMessage.user_id == user_id,
            StylistMessage.author_kind == "nit",
            StylistMessage.status == "done",
        )
        .with_for_update()
    )
    if row is None:
        raise AppError("not_found", "Ответ не найден.", 404)
    looks = [dict(x) for x in (row.payload or {}).get("looks") or ()]
    if not 0 <= n < len(looks):
        raise AppError("not_found", "Образ не найден.", 404)
    return row, looks, looks[n]


def _save(row: StylistMessage, looks: list[dict[str, Any]]) -> None:
    row.payload = {**(row.payload or {}), "looks": looks}


def _products_of(look: dict[str, Any]) -> list[int]:
    return [int(m["pid"]) for m in look.get("members") or () if m.get("pid")]


async def _taste(
    session: AsyncSession,
    user_id: int,
    look: dict[str, Any],
    reaction: str | None,
    prev: str | None,
    reasons: list[str] | None = None,
) -> None:
    """Шаг 7.2 п. 2: реакция — во вкус ленты тем же конвейером, что ♥ в ленте."""
    await look_taste.record(
        session,
        user_id=user_id,
        product_ids=_products_of(look),
        reaction=reaction,
        prev=prev,
        reasons=reasons or [],
        ui="stylist",
    )


async def materialize(
    session: AsyncSession,
    storage: StorageProvider,
    settings: Settings,
    *,
    user_id: int,
    look: dict[str, Any],
    favorite: bool,
) -> tuple[list[dict[str, Any]], list[tuple[str, int]], list[int], list[int]]:
    """Вещи образа из ответа — строками Шкафа: свои как есть, товары магазина переносятся
    («В шкаф»). `favorite` — ещё и в сохранённые (♥); примерка «На мне» сердец не ставит, и вещь
    остаётся в Шкафу невидимой, пока образ не отметят. Возвращает (состав с `wid`, слоты, новые
    вещи Шкафа, товары, которые перенести не вышло)."""
    slots: list[tuple[str, int]] = []
    added: list[int] = []
    not_added: list[int] = []
    members = [dict(m) for m in look.get("members") or ()]
    for m in members:
        if m.get("wid"):
            wi = await session.scalar(
                select(WardrobeItem).where(
                    WardrobeItem.id == int(m["wid"]), WardrobeItem.user_id == user_id
                )
            )
            if wi is not None:
                slots.append((str(m["slot"]), wi.id))
            continue
        pid = m.get("pid")
        if not pid:
            continue
        prod = await session.get(ShopProduct, int(pid))
        if prod is None or prod.status != ShopProductStatus.ACTIVE or not prod.available:
            not_added.append(int(pid))
            continue
        try:
            wi, created = await wardrobe_service.add_shop_product(
                session,
                storage,
                user_id=user_id,
                product=prod,
                max_dim=settings.image_max_dimension,
                max_photo_bytes=settings.max_photo_bytes,
                entry="stylist",
            )
        except AppError:
            not_added.append(int(pid))
            continue
        if favorite:
            # «Как „В шкаф“» (решение 21.10): вещь ещё и сохранённая. Без сердца она лежала в
            # Шкафу невидимой — «Из магазинов» строится из сердец (сверка 25.10).
            with contextlib.suppress(AppError):
                await shop_service.favorite_add(session, user_id=user_id, product_id=prod.id)
        m["wid"] = wi.id
        if created:
            added.append(wi.id)
        slots.append((str(m["slot"]), wi.id))
    return members, slots, added, not_added


async def like(
    session: AsyncSession,
    storage: StorageProvider,
    settings: Settings,
    *,
    user_id: int,
    answer_id: int,
    n: int,
) -> Reacted:
    await thread.lock(session, user_id)
    row, looks, look = await _answer_look(session, user_id, answer_id, n)
    if look.get("reaction") == "like" and look.get("look_id"):
        return Reacted(look=look, product_ids=_products_of(look))
    prev = look.get("reaction")

    members, slots, added, not_added = await materialize(
        session, storage, settings, user_id=user_id, look=look, favorite=True
    )
    if not slots:
        raise AppError("stylist_look_gone", "Вещей этого образа уже нет.", 409)

    ask = (row.payload or {}).get("ask") or {}
    title = _OCCASION_TITLES.get(str(ask.get("occasion") or ""), "Образ от Нити")
    # Образ уже примеряли «На мне» (SPEC-2, шаг 12): на полку идёт он же, с кадром.
    saved: Look | None = None
    if look.get("render_look_id"):
        saved = await session.scalar(
            select(Look).where(Look.id == int(look["render_look_id"]), Look.user_id == user_id)
        )
    if saved is not None:
        saved.hidden_at = None
        saved.title = title
    else:
        saved = Look(user_id=user_id, kind="stylist", title=title)
        session.add(saved)
        await session.flush()
        for slot, wid in slots:
            session.add(LookItem(look_id=saved.id, wardrobe_item_id=wid, slot=LookSlot(slot)))
    saved.reaction = "like"
    saved.reacted_at = datetime.now(UTC)
    look = {**look, "members": members, "look_id": saved.id, "reaction": "like", "reasons": []}
    looks[n] = look
    _save(row, looks)
    await session.flush()
    await memory.refresh_facts(session, user_id)
    await _taste(session, user_id, look, "like", prev)
    return Reacted(look=look, added_wids=added, not_added=not_added, product_ids=_products_of(look))


async def unlike(session: AsyncSession, *, user_id: int, answer_id: int, n: int) -> Reacted:
    """«Отменить»: образ снимается с полки, вещи остаются в Шкафу."""
    await thread.lock(session, user_id)
    row, looks, look = await _answer_look(session, user_id, answer_id, n)
    prev = look.get("reaction")
    look_id = look.get("look_id")
    if look_id:
        saved = await session.scalar(
            select(Look).where(Look.id == int(look_id), Look.user_id == user_id)
        )
        if saved is not None:
            await session.delete(saved)
    look = {**look, "look_id": None, "reaction": None, "reasons": []}
    looks[n] = look
    _save(row, looks)
    await session.flush()
    await memory.refresh_facts(session, user_id)
    await _taste(session, user_id, look, None, prev)
    return Reacted(look=look, product_ids=_products_of(look))


async def meh(
    session: AsyncSession, *, user_id: int, answer_id: int, n: int, reasons: list[str]
) -> Reacted:
    picked = sorted(set(reasons))
    if set(picked) - MEH_REASONS:
        raise AppError("bad_reason", "Неизвестная причина.", 422)
    await thread.lock(session, user_id)
    row, looks, look = await _answer_look(session, user_id, answer_id, n)
    prev = look.get("reaction")
    if prev == "meh" and sorted(look.get("reasons") or []) == picked:
        return Reacted(look=look, product_ids=_products_of(look))
    if look.get("reaction") == "like" and look.get("look_id"):
        saved = await session.scalar(
            select(Look).where(Look.id == int(look["look_id"]), Look.user_id == user_id)
        )
        if saved is not None:
            await session.delete(saved)
    look = {**look, "look_id": None, "reaction": "meh", "reasons": picked}
    looks[n] = look
    _save(row, looks)
    await session.flush()
    await memory.refresh_facts(session, user_id)
    await _taste(session, user_id, look, "meh", prev, picked)
    return Reacted(look=look, product_ids=_products_of(look))


async def unmeh(session: AsyncSession, *, user_id: int, answer_id: int, n: int) -> Reacted:
    await thread.lock(session, user_id)
    row, looks, look = await _answer_look(session, user_id, answer_id, n)
    if look.get("reaction") == "meh":
        look = {**look, "reaction": None, "reasons": []}
        looks[n] = look
        _save(row, looks)
        await session.flush()
        await memory.refresh_facts(session, user_id)
    return Reacted(look=look, product_ids=_products_of(look))
