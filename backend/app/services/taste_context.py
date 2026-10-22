"""Что приложение знает о ней — словами (SWAP 2.0, волна 4, `18-wave4-spec.md` 7.3).

Один сборщик на двоих: контекст Нити (шаг 2) и экран «Что учитываю в образах» читают одно и то
же — что ей показываем, то Нить и видит (прозрачность по ст. 10.2-2 149-ФЗ).

| Что | Откуда | Как уходит |
| --- | --- | --- |
| сказанное Нити | `stylist_memory.facts.prefs` | «не предлагаю: каблуки», «люблю: зелёный» |
| знак | профиль знака | палитра, материалы и стиль словами, без имени знака |
| вкус ленты | живой профиль Shop | до 5 «любит» и 5 «пропускает»: категория, цвет, принт, стиль |
| образ на сегодня | «Сегодня», 14 дней | состав словами и её реакция с причиной |
| образы на полке | Шкаф | последние 10: состав словами |
| примерки | фоновая и ручная примерка | составы примеренных образов |
| уходы в магазин | `shop_out_intents` | категории, без магазинов и цен |

Мудборд, Шкаф, сохранённое, мерки и погода уходят в контекст Нити своими строками (шаг 2), а на
экран — своими полями. Пользовательского текста здесь нет: названия образов, которые она писала
сама, не берутся — только слова категорий и словарей.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any, Final

from redis.asyncio import Redis
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.models.enums import TasteLane
from app.models.look import Look
from app.models.look_item import LookItem
from app.models.shop import ShopProduct
from app.models.shop_out_intent import ShopOutIntent
from app.models.user import User
from app.models.wardrobe_item import WardrobeItem
from app.services import feed_profile, shop_features
from app.services.autopost import wording, zodiac
from app.services.stylist import prefs as nit_prefs

#: Признак ленты считается её вкусом, когда за ним хоть столько решений и подъём заметный.
FEED_MIN_N: Final = 3.0
FEED_MIN_LIFT: Final = 0.4
FEED_TOP: Final = 5
TODAY_DAYS: Final = 14
TODAY_TOP: Final = 5
SHELF_TOP: Final = 10
TRYON_TOP: Final = 5
OUT_DAYS: Final = 90
OUT_TOP: Final = 5
#: Полка — образы, которые она сама оставила: собранные руками и копии «Нравится», ♥ Нити,
#: образы знака. Образы дня и недели — отдельной строкой «Сегодня».
SHELF_KINDS: Final = ("manual", "stylist", "stars")
TODAY_REASONS_RU: Final = {
    "not_my_style": "не мой стиль",
    "not_weather": "не по погоде",
    "too_bold": "слишком смело",
    "no_such_items": "нет таких вещей",
}


@dataclass
class TasteContext:
    nit: list[dict[str, Any]] = field(default_factory=list)
    sign: str | None = None
    likes: list[str] = field(default_factory=list)
    skips: list[str] = field(default_factory=list)
    today: list[str] = field(default_factory=list)
    shelf: list[str] = field(default_factory=list)
    tryons: list[str] = field(default_factory=list)
    outs: list[str] = field(default_factory=list)

    def lines(self) -> list[str]:
        """Строки блока `<context>` Нити. Свежее первым — лишнее отсекается по свежести."""
        out: list[str] = []
        if self.nit:
            out.append("сказала сама: " + "; ".join(nit_prefs.label(p) for p in self.nit[::-1]))
        if self.sign:
            out.append("знак: " + self.sign)
        if self.likes:
            out.append("в ленте любит: " + ", ".join(self.likes))
        if self.skips:
            out.append("в ленте пропускает: " + ", ".join(self.skips))
        if self.today:
            out.append("образ на сегодня: " + " | ".join(self.today))
        if self.shelf:
            out.append("образы на полке: " + " | ".join(self.shelf))
        if self.tryons:
            out.append("примеряла: " + " | ".join(self.tryons))
        if self.outs:
            out.append("уходила в магазин за: " + ", ".join(self.outs))
        return out


def _word(feature: str, value: str) -> str | None:
    if feature == feed_profile.F_ATOM:
        return wording.category_singular(value)
    if feature == "color1":
        return shop_features.COLOR_RU.get(value)
    if feature == "style":
        return shop_features.STYLE_RU.get(value)
    if feature == "print":
        return nit_prefs.WORDS["print"].get(value)
    return None


async def _feed(
    session: AsyncSession, redis: Redis | None, settings: Settings, user_id: int
) -> tuple[list[str], list[str]]:
    """«Любит» и «пропускает» из живого профиля Shop (взрослая линия): смахнутое влево — тут же."""
    prof = await feed_profile.live_profile(
        session, redis, settings, user_id=user_id, lane=TasteLane.ADULT, surface="shop"
    )
    scored: list[tuple[float, str]] = []
    seen: set[str] = set()
    for (feature, value), lift in prof.lift_long.items():
        cell = prof.long.get((feature, value))
        if cell is None or cell[3] < FEED_MIN_N or abs(lift) < FEED_MIN_LIFT:
            continue
        word = _word(feature, value)
        if word and word not in seen:
            seen.add(word)
            scored.append((lift, word))
    scored.sort(key=lambda x: -x[0])
    likes = [w for lift, w in scored if lift > 0][:FEED_TOP]
    skips = [w for lift, w in reversed(scored) if lift < 0][:FEED_TOP]
    return likes, skips


async def _members(session: AsyncSession, look_ids: Sequence[int]) -> dict[int, list[str]]:
    """Состав образов словами одним запросом; товар-слот образа дня — словом категории."""
    out: dict[int, list[str]] = {i: [] for i in look_ids}
    if not look_ids:
        return out
    rows = await session.execute(
        select(LookItem.look_id, WardrobeItem.category_key, WardrobeItem.title)
        .join(WardrobeItem, WardrobeItem.id == LookItem.wardrobe_item_id)
        .where(LookItem.look_id.in_(look_ids))
        .order_by(LookItem.look_id, LookItem.slot)
    )
    for look_id, category_key, title in rows:
        word = wording.category_singular(category_key) or wording.product_word(
            title or "", category_key
        )
        if word:
            out[int(look_id)].append(word)
    return out


def _sign(user: User) -> str | None:
    """Знак словами без имени знака (правило волны 3)."""
    profile = zodiac.by_key(user.sun_sign)
    if profile is None:
        return None
    w = profile.words
    return f"цвета {w.colors}; материалы {w.materials}; стиль {w.style}"


async def build(
    session: AsyncSession, redis: Redis | None, settings: Settings, user: User
) -> TasteContext:
    now = datetime.now(UTC)
    ctx = TasteContext(nit=await nit_prefs.layer(session, user.id), sign=_sign(user))
    ctx.likes, ctx.skips = await _feed(session, redis, settings, user.id)

    today = list(
        await session.scalars(
            select(Look)
            .where(
                Look.user_id == user.id,
                Look.kind.in_(("daily", "week")),
                Look.reaction.is_not(None),
                Look.reacted_at >= now - timedelta(days=TODAY_DAYS),
            )
            .order_by(Look.reacted_at.desc())
            .limit(TODAY_TOP)
        )
    )
    shelf = list(
        await session.scalars(
            select(Look)
            .where(Look.user_id == user.id, Look.kind.in_(SHELF_KINDS), Look.hidden_at.is_(None))
            .order_by(Look.created_at.desc())
            .limit(SHELF_TOP)
        )
    )
    tryons = list(
        await session.scalars(
            select(Look)
            .where(Look.user_id == user.id, Look.tryon_result_key.is_not(None))
            .order_by(Look.created_at.desc())
            .limit(TRYON_TOP)
        )
    )
    words = await _members(session, sorted({lk.id for lk in [*today, *shelf, *tryons]}))
    slot_ids = {lk.shop_slot_product_id for lk in today if lk.shop_slot_product_id}
    slot_words: dict[int, str] = {}
    if slot_ids:
        for pid, cat in await session.execute(
            select(ShopProduct.id, ShopProduct.category_key).where(ShopProduct.id.in_(slot_ids))
        ):
            w = wording.category_singular(cat)
            if w:
                slot_words[int(pid)] = w

    for lk in today:
        parts = list(words.get(lk.id, []))
        if lk.shop_slot_product_id and lk.shop_slot_product_id in slot_words:
            parts.append(slot_words[lk.shop_slot_product_id])
        if not parts:
            continue
        if lk.reaction == "like":
            verdict = "нравится"
        else:
            why = [TODAY_REASONS_RU[r] for r in lk.reaction_reasons or () if r in TODAY_REASONS_RU]
            verdict = "не очень" + (f" ({', '.join(why)})" if why else "")
        ctx.today.append(" + ".join(parts) + f": {verdict}")
    ctx.shelf = [" + ".join(words[lk.id]) for lk in shelf if words.get(lk.id)]
    ctx.tryons = [" + ".join(words[lk.id]) for lk in tryons if words.get(lk.id)]

    outs = await session.execute(
        select(ShopOutIntent.category_key, func.max(ShopOutIntent.created_at).label("at"))
        .where(
            ShopOutIntent.user_id == user.id,
            ShopOutIntent.category_key.is_not(None),
            ShopOutIntent.created_at >= now - timedelta(days=OUT_DAYS),
        )
        .group_by(ShopOutIntent.category_key)
        .order_by(func.max(ShopOutIntent.created_at).desc())
        .limit(OUT_TOP * 2)
    )
    for cat, _at in outs:
        w = wording.category_singular(cat)
        if w and w not in ctx.outs:
            ctx.outs.append(w)
    ctx.outs = ctx.outs[:OUT_TOP]
    return ctx
