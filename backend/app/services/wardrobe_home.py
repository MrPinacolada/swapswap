"""Шкаф 2.0: состояние экрана одной ручкой (`GET /wardrobe/home`, `11-wave2-spec.md` шаг 2).

Сервер решает, клиент рисует — как у «Сегодня». Ступень по своим вещам (только `OWN`, без
отданных — `own_live_total`; чужие снимки Даром и вещи магазинов не свои, README §17 п. 3):

- `empty` (0) — плита «Теперь одну свою вещь» и места вещей образа входа: «Сними свой свитер»
  (`first_slots`); образа входа нет — мест нет;
- `few` (1–2) — лесенка: свои вещи и сколько не хватает до образа целиком из своего (`ladder`);
  скелет из своих уже собирается — лесенки нет;
- `full` (3+) — строка «не хватает» про одну конкретную её вещь: «К пальто не хватает сумки» и
  пэкшот магазина (`missing`). Группа — только та, которой у неё нет среди своих: иначе «не
  хватает» было бы неправдой. Закреплена на местный день, чтобы не мигала; подобрать нечего —
  строки нет.

Списки — своими ручками: полка `GET /wardrobe/looks`, «Мои» `GET /wardrobe/items?source=own`,
«Из магазинов» `GET /favorites/all`.
"""

from __future__ import annotations

import dataclasses
import hashlib
import logging
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Final, Literal

from redis.asyncio import Redis
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.models.category import Category
from app.models.enums import ShopProductStatus
from app.models.look import Look
from app.models.shop import ShopFavorite, ShopProduct
from app.models.shop_product_features import ShopProductFeatures
from app.models.user import User
from app.models.wardrobe_item import WardrobeItem
from app.services import (
    catalog_fill,
    look_service,
    onboarding2_service,
    outfit_service,
    shop_features,
    style_service,
    today_service,
    wardrobe_service,
)
from app.services.autopost import wording
from app.services.weather_score import Conditions, default_warmth

_log = logging.getLogger(__name__)

Stage = Literal["empty", "few", "full"]

#: Дательный падеж слова вещи для «К пальто не хватает сумки» / «Сумка к пальто». Чего нет —
#: строки «не хватает» с этой вещью опорой не будет (неграмотное хуже отсутствующего).
DATIVE: Final[dict[str, str]] = {
    "футболка": "футболке",
    "рубашка": "рубашке",
    "свитер": "свитеру",
    "худи": "худи",
    "топ": "топу",
    "джинсы": "джинсам",
    "брюки": "брюкам",
    "юбка": "юбке",
    "шорты": "шортам",
    "легинсы": "легинсам",
    "платье": "платью",
    "комбинезон": "комбинезону",
    "сарафан": "сарафану",
    "куртка": "куртке",
    "пальто": "пальто",
    "пуховик": "пуховику",
    "плащ": "плащу",
    "жакет": "жакету",
    "жилет": "жилету",
    "кроссовки": "кроссовкам",
    "ботинки": "ботинкам",
    "туфли": "туфлям",
    "босоножки": "босоножкам",
}
#: Что подобрать к вещи (11д «Подобрать к ней в магазинах», холст: «Низ и обувь к этому
#: свитеру»): сначала то, без чего образа нет, потом обувь или сумка. Сумкам и аксессуарам — нет.
PAIR_GROUPS: Final[dict[str, tuple[str, str]]] = {
    "TOPS": ("BOTTOMS", "FOOTWEAR"),
    "BOTTOMS": ("TOPS", "FOOTWEAR"),
    "DRESSES": ("FOOTWEAR", "BAGS"),
    "OUTERWEAR": ("FOOTWEAR", "BAGS"),
    "FOOTWEAR": ("BOTTOMS", "BAGS"),
}
#: Название группы в начале строки («Низ и обувь …»), именительный.
_GROUP_NOUN: Final[dict[str, str]] = {
    "TOPS": "верх",
    "BOTTOMS": "низ",
    "DRESSES": "платье",
    "OUTERWEAR": "верхний слой",
    "FOOTWEAR": "обувь",
    "BAGS": "сумка",
    "ACCESSORIES": "аксессуар",
}
#: «её не хватало» — местоимение по роду ТОВАРА (холст 13к: «…пальто · её не хватало» про сумку).
_GROUP_PRONOUN: Final[dict[str, str]] = {
    "TOPS": "его",
    "BOTTOMS": "его",
    "DRESSES": "его",
    "OUTERWEAR": "его",
    "FOOTWEAR": "её",
    "BAGS": "её",
    "ACCESSORIES": "его",
}
#: Винительный падеж женского рода для «Сними свою юбку»; мужской, средний и множественное
#: (неодушевлённые) совпадают с именительным.
_ACCUSATIVE: Final[dict[str, str]] = {
    "футболка": "футболку",
    "рубашка": "рубашку",
    "юбка": "юбку",
    "куртка": "куртку",
    "сумка": "сумку",
    "шапка": "шапку",
    "пижама": "пижаму",
    "домашняя обувь": "домашнюю обувь",
}
#: Группы-опоры строки «не хватает»: к ним достраивают обувь, сумку, верхний слой.
_ANCHOR_GROUPS: Final = frozenset({"TOPS", "BOTTOMS", "DRESSES", "OUTERWEAR"})
#: Сколько товаров спрашиваем у подбора за раз: часть отсеют пэкшот и погода.
_FILL_LIMIT = 12
_PIN_TTL = timedelta(hours=36)
_FIRST_SLOTS_MAX = 3


def stage_of(own: int) -> Stage:
    return "empty" if own == 0 else "few" if own < 3 else "full"


def _gender(word: str) -> str:
    if word in today_service._PLUR:
        return "pl"
    if word in today_service._FEM:
        return "f"
    if word in today_service._NEUT:
        return "n"
    return "m"


def yours_dative(word: str) -> str:
    """«твоему свитеру», «твоей юбке», «твоим джинсам» — для «К твоему свитеру»."""
    own = {"m": "твоему", "f": "твоей", "n": "твоему", "pl": "твоим"}[_gender(word)]
    return f"{own} {DATIVE[word]}"


def this_dative(word: str) -> str:
    """«этому свитеру», «этой юбке», «этим джинсам»."""
    this = {"m": "этому", "f": "этой", "n": "этому", "pl": "этим"}[_gender(word)]
    return f"{this} {DATIVE[word]}"


def this_accusative(word: str) -> str:
    """«этот свитер», «эту юбку», «это платье», «эти джинсы» — для «Похожие на …» (13ж)."""
    this = {"m": "этот", "f": "эту", "n": "это", "pl": "эти"}[_gender(word)]
    return f"{this} {_ACCUSATIVE.get(word, word)}"


@dataclass(frozen=True)
class Pair:
    """«Подобрать к ней в магазинах» (11д) → лента 13к с этой вещью опорой."""

    groups: tuple[str, str]
    #: Подпись строки на карточке вещи: «Низ и обувь к этому свитеру».
    line: str
    #: Шапка ленты: «Низ и обувь к свитеру».
    title: str
    #: Строка на каждой карточке выдачи: «К твоему свитеру».
    reason: str


def pair_for(wi: WardrobeItem) -> Pair | None:
    if wi.source_type is None or wi.source_type.value != "OWN":
        return None
    groups = PAIR_GROUPS.get(wi.group_key or "")
    word = wording.category_singular(wi.category_key)
    if not groups or not word or word not in DATIVE:
        return None
    nouns = f"{_GROUP_NOUN[groups[0]]} и {_GROUP_NOUN[groups[1]]}"
    head = nouns[0].upper() + nouns[1:]
    return Pair(
        groups=groups,
        line=f"{head} к {this_dative(word)}",
        title=f"{head} к {DATIVE[word]}",
        reason=f"К {yours_dative(word)}",
    )


def shoot_label(word: str) -> str:
    """«Сними свой свитер», «Сними свою юбку», «Сними своё пальто», «Сними свои джинсы»."""
    own = {"m": "свой", "f": "свою", "n": "своё", "pl": "свои"}[_gender(word)]
    return f"Сними {own} {_ACCUSATIVE.get(word, word)}"


@dataclass(frozen=True)
class Ladder:
    items: list[WardrobeItem]
    need: int
    title: str
    missing_line: str | None


@dataclass(frozen=True)
class FirstSlot:
    group_key: str
    label: str
    #: Вещь образа входа: её кадр бледно под подписью (холст 7б).
    item: WardrobeItem


@dataclass(frozen=True)
class Missing:
    anchor: WardrobeItem
    product: ShopProduct
    group_key: str
    title: str
    query: str
    #: Строка на карточках ленты 13к: «К твоему пальто» / «её не хватало».
    reason_title: str
    reason_sub: str


@dataclass(frozen=True)
class Home:
    stage: Stage
    looks_total: int
    own_count: int
    shop_count: int
    ladder: Ladder | None = None
    missing: Missing | None = None
    first_slots: list[FirstSlot] | None = None


def ladder_for(own_items: list[WardrobeItem]) -> Ladder | None:
    """1–2 свои вещи: сколько не хватает до скелета образа из своего (`missing_for_skeleton`).
    Скелет уже собирается — лесенки нет."""
    missing = outfit_service.missing_for_skeleton(own_items)
    if not missing:
        return None
    need = len(missing)
    title = (
        "Ещё одна вещь, и образ будет весь твой"
        if need == 1
        else "Ещё две вещи, и образ будет весь твой"
    )
    word = today_service._MISSING_WORD.get(missing[0])
    return Ladder(
        items=own_items[:2],
        need=need,
        title=title,
        missing_line=f"Не хватает {word}" if word else None,
    )


async def first_slots(session: AsyncSession, user_id: int) -> list[FirstSlot] | None:
    """Пустой Шкаф: места вещей живого образа входа («Сними свой свитер»), сверху вниз."""
    look = await onboarding2_service.onboarding_look(session, user_id)
    if look is None or look.hidden_at is not None:
        return None
    members = (await look_service.members_for(session, [look.id])).get(look.id, [])
    out: list[FirstSlot] = []
    for _li, wi in today_service.dressed(members):
        word = wording.category_singular(wi.category_key)
        if word and wi.group_key and all(s.group_key != wi.group_key for s in out):
            out.append(FirstSlot(group_key=wi.group_key, label=shoot_label(word), item=wi))
        if len(out) >= _FIRST_SLOTS_MAX:
            break
    return out or None


def _pin_key(user_id: int, day: str) -> str:
    return f"wardrobe:missing:{user_id}:{day}"


def _pick_anchor(own_items: list[WardrobeItem], user_id: int, day: str) -> WardrobeItem | None:
    """Опора дня: стабильный выбор на день (хэш человека и даты), чтобы строка не прыгала между
    открытиями, а назавтра сменилась. Только вещи, к которым грамотно сказать «К пальто»."""
    pool = [
        wi
        for wi in own_items
        if wi.group_key in _ANCHOR_GROUPS and wording.category_singular(wi.category_key) in DATIVE
    ]

    def rank(wi: WardrobeItem) -> str:
        return hashlib.sha256(f"{user_id}:{day}:{wi.id}".encode()).hexdigest()

    return min(pool, key=rank) if pool else None


async def _fits(
    session: AsyncSession, prods: list[ShopProduct], c: Conditions | None
) -> list[ShopProduct]:
    feats = {
        r.product_id: r
        for r in (
            await session.scalars(
                select(ShopProductFeatures).where(
                    ShopProductFeatures.product_id.in_([p.id for p in prods])
                )
            )
        ).all()
    }
    out: list[ShopProduct] = []
    for prod in prods:
        if not onboarding2_service.has_packshot(prod):
            continue
        warmth = shop_features.product_warmth(feats.get(prod.id), prod) or default_warmth(
            prod.category_key
        )
        if today_service.fits_weather(warmth, c):
            out.append(prod)
    return out


def _missing_text(anchor: WardrobeItem, group: str) -> tuple[str, str, str, str] | None:
    """(строка Шкафа, шапка ленты, строка карточек, её продолжение): «К пальто не хватает
    сумки», «Сумка к пальто», «К твоему пальто», «её не хватало»."""
    word = wording.category_singular(anchor.category_key)
    dat = DATIVE.get(word or "")
    lack = today_service._MISSING_WORD.get(group)
    noun = today_service._TO_LOOK_NOUN.get(group)
    if not word or not dat or not lack or not noun:
        return None
    return (
        f"К {dat} не хватает {lack}",
        f"{noun[0].upper()}{noun[1:]} к {dat}",
        f"К {yours_dative(word)}",
        f"{_GROUP_PRONOUN.get(group, 'его')} не хватало",
    )


async def missing_for(
    session: AsyncSession,
    redis: Redis | None,
    user: User,
    own_items: list[WardrobeItem],
    *,
    day: str,
    c: Conditions | None,
) -> Missing | None:
    by_id = {wi.id: wi for wi in own_items}
    if redis is not None:
        try:
            raw = await redis.get(_pin_key(user.id, day))
        except Exception:  # noqa: BLE001 — без Valkey просто подбираем заново
            raw = None
        if raw:
            try:
                a_id, p_id = (int(x) for x in str(raw).split(":"))
            except ValueError:
                a_id = p_id = 0
            anchor = by_id.get(a_id)
            prod = await session.get(ShopProduct, p_id) if anchor is not None else None
            if anchor is not None and prod is not None and prod.status == ShopProductStatus.ACTIVE:
                group = await _group_of(session, prod)
                text = _missing_text(anchor, group or "")
                if group and text:
                    return Missing(anchor, prod, group, *text)
    anchor = _pick_anchor(own_items, user.id, day)
    if anchor is None:
        return None
    # Группы — только те, которых у неё нет среди своих: `fill` без пустого слота берёт
    # дополнения, которых нет в `look_groups` (и не подменяет платье верхом и наоборот).
    have = {wi.group_key for wi in own_items if wi.group_key}
    lens = await style_service.lens_for(session, redis, user.id)
    res = await catalog_fill.fill(
        session, user, have, limit=_FILL_LIMIT, packshot_only=True, style=lens
    )
    if res.products:
        for prod in await _fits(session, res.products, c):
            group = await _group_of(session, prod)
            text = _missing_text(anchor, group or "")
            if not group or not text:
                continue
            if redis is not None:
                try:
                    await redis.set(
                        _pin_key(user.id, day),
                        f"{anchor.id}:{prod.id}",
                        ex=int(_PIN_TTL.total_seconds()),
                    )
                except Exception:  # noqa: BLE001
                    _log.warning("wardrobe home: missing pin not stored, Valkey unavailable")
            return Missing(anchor, prod, group, *text)
    return None


async def _group_of(session: AsyncSession, prod: ShopProduct) -> str | None:
    if not prod.category_key:
        return None
    group: str | None = await session.scalar(
        select(Category.group_key).where(Category.key == prod.category_key)
    )
    return group


async def home(
    session: AsyncSession,
    redis: Redis | None,
    s: Settings,
    user: User,
    *,
    now: datetime,
    c: Conditions | None,
) -> Home:
    agg = await wardrobe_service.aggregates(session, user_id=user.id)
    own = agg.own_live_total
    looks_total = (
        await session.scalar(
            select(func.count())
            .select_from(Look)
            .where(Look.user_id == user.id, Look.daily_on.is_(None), Look.hidden_at.is_(None))
        )
    ) or 0
    shop_count = (
        (
            await session.scalar(
                select(func.count())
                .select_from(ShopFavorite)
                .where(ShopFavorite.user_id == user.id)
            )
        )
        or 0
        if s.shop_feed_enabled
        else 0
    )
    stage = stage_of(own)
    out = Home(stage=stage, looks_total=looks_total, own_count=own, shop_count=shop_count)
    if stage == "empty":
        return dataclasses.replace(out, first_slots=await first_slots(session, user.id))
    own_items = await wardrobe_service.list_items(session, user_id=user.id, own_only=True)
    if stage == "few":
        return dataclasses.replace(out, ladder=ladder_for(own_items))
    if not s.shop_feed_enabled:
        return out
    day = today_service.today_of(user, s, now).isoformat()
    return dataclasses.replace(
        out, missing=await missing_for(session, redis, user, own_items, day=day, c=c)
    )
