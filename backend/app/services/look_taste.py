"""Реакции на образы → вкус ленты (SWAP 2.0, волна 4, `18-wave4-spec.md` 7.2 п. 2 и 7.4).

Образ Нити и образ дня или недели — тем же конвейером, что ♥ в ленте магазинов
(`shop_signal_service.record_decision`), с `ui='stylist'` / `ui='today'`:

- «Нравится» — сердце каждой вещи магазина из образа; «Отменить» — снятие сердца;
- «Не очень» с причиной `not_my_style` или `too_bold` — обычный скип вещей магазина образа, без
  «Мимо»: вещь не прячется из ленты, просто слабый минус (крестик весит больше);
- «Не по погоде», «Другое», «Много вещей из магазинов», «Нет таких вещей» в ленту не идут — это не
  про вкус к вещам.

Вызывать только на настоящей смене реакции (как роутер ленты): повтор строк не плодит.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Final, Literal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.enums import ShopInteractionOutcome, WardrobeSourceType
from app.models.look import Look
from app.models.look_item import LookItem
from app.models.wardrobe_item import WardrobeItem
from app.schemas.shop import ShopDecisionIn
from app.services import shop_signal_service

TASTE_REASONS: Final = frozenset({"not_my_style", "too_bold"})
Ui = Literal["stylist", "today"]


def outcomes_for(
    reaction: str | None, prev: str | None, reasons: Iterable[str]
) -> list[ShopInteractionOutcome]:
    """Смена реакции → решения по порядку: с «Нравится» на что угодно — сначала снять сердце."""
    out: list[ShopInteractionOutcome] = []
    if prev == "like" and reaction != "like":
        out.append(ShopInteractionOutcome.UNHEART)
    if reaction == "like" and prev != "like":
        out.append(ShopInteractionOutcome.HEART)
    elif reaction == "meh" and TASTE_REASONS & set(reasons):
        out.append(ShopInteractionOutcome.SKIP)
    return out


async def record(
    session: AsyncSession,
    *,
    user_id: int,
    product_ids: Iterable[int],
    reaction: str | None,
    prev: str | None,
    reasons: Iterable[str],
    ui: Ui,
) -> int:
    """Строки решений по вещам магазина образа. → сколько записано (для тестов)."""
    outcomes = outcomes_for(reaction, prev, reasons)
    pids = sorted(set(product_ids))
    n = 0
    for outcome in outcomes:
        for pid in pids:
            await shop_signal_service.record_decision(
                session,
                user_id=user_id,
                product_id=pid,
                outcome=outcome,
                body=ShopDecisionIn(ui=ui),
            )
            n += 1
    return n


async def look_products(session: AsyncSession, look: Look) -> list[int]:
    """Вещи магазина образа дня: товар-слот добора и сохранённые из магазинов в его составе."""
    ids = set(
        await session.scalars(
            select(WardrobeItem.shop_product_id)
            .join(LookItem, LookItem.wardrobe_item_id == WardrobeItem.id)
            .where(
                LookItem.look_id == look.id,
                WardrobeItem.source_type == WardrobeSourceType.SHOP_PRODUCT,
                WardrobeItem.shop_product_id.is_not(None),
            )
        )
    )
    if look.shop_slot_product_id:
        ids.add(look.shop_slot_product_id)
    return sorted(int(i) for i in ids if i)
