"""«Нравится / Не очень» на образе (SWAP 2.0, волна 1, `08-wave1-spec.md` §4).

Реакция пишется в колонки `looks` из волны 0 (`reaction`, `reaction_reasons`, `reacted_at`).
Причины — закрытые списки по поверхности. Реакции на образ дня и недели с волны 4 идут во вкус
ленты по вещам магазина образа (`look_taste`, `18-wave4-spec.md` 7.4).

- образ дня или недели: «Нравится» = «В Шкафу» — копия с `kind='manual'` и `src_look_id` (нынешний
  `copy_look`, идемпотентный); «Отменить» после «Нравится» удаляет только свою копию. Стена читает
  копии: исходный образ дня уходит через 14 дней вместе с реакцией;
- образ входа: он уже лежит в Шкафу, поэтому копии нет; «Не очень» прячет его из лукбука (вещи
  остаются в «Из магазинов»), «Нравится» после этого возвращает.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError
from app.models.look import Look
from app.services import look_service, look_taste

REACTION_KINDS: frozenset[str] = frozenset({"onboarding", "daily", "week"})
ONBOARDING_REASONS: frozenset[str] = frozenset({"wrong_combo", "not_my_color", "bad_on_photo"})
TODAY_REASONS: frozenset[str] = frozenset(
    {"not_my_style", "not_weather", "too_bold", "no_such_items"}
)


@dataclass
class ReactionResult:
    look: Look
    #: Копия «В Шкафу» и ключ кадра-источника, который вызывающий копирует под новый ключ.
    copy: Look | None = None
    copy_src_key: str | None = None
    #: Ключи файлов снятой копии — удалить после commit.
    doomed_keys: list[str] = field(default_factory=list)
    changed: bool = True


async def react(
    session: AsyncSession,
    *,
    user_id: int,
    look_id: int,
    reaction: str | None,
    reasons: list[str],
) -> ReactionResult:
    look = await look_service._owned_look(session, user_id, look_id, lock=True)
    if look.kind not in REACTION_KINDS:
        raise AppError("look_reaction_kind", "На этот образ реакции нет.", 422)
    allowed = ONBOARDING_REASONS if look.kind == "onboarding" else TODAY_REASONS
    picked = sorted(set(reasons))
    if set(picked) - allowed or len(picked) > 4:
        raise AppError("bad_reason", "Неизвестная причина.", 422)
    if reaction != "meh":
        picked = []  # причины — только у «Не очень»
    if look.reaction == reaction and sorted(look.reaction_reasons or []) == picked:
        return ReactionResult(look=look, changed=False)

    prev = look.reaction
    look.reaction = reaction
    look.reaction_reasons = picked or None
    look.reacted_at = datetime.now(UTC) if reaction else None
    result = ReactionResult(look=look)
    if look.kind in ("daily", "week"):
        # Волна 4, 7.4: реакция на образ дня — во вкус ленты по его вещам магазина.
        await look_taste.record(
            session,
            user_id=user_id,
            product_ids=await look_taste.look_products(session, look),
            reaction=reaction,
            prev=prev,
            reasons=picked,
            ui="today",
        )

    if look.kind == "onboarding":
        look.hidden_at = datetime.now(UTC) if reaction == "meh" else None
        return result

    if reaction == "like":
        copy, src_key = await look_service.copy_look(session, user_id=user_id, look_id=look.id)
        result.copy, result.copy_src_key = copy, src_key
    elif prev == "like":
        liked: Look | None = await session.scalar(
            select(Look).where(Look.user_id == user_id, Look.src_look_id == look.id)
        )
        if liked is not None:
            result.doomed_keys = [k for k in (liked.tryon_result_key, liked.video_key) if k]
            await session.delete(liked)
    return result
