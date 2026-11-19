"""Сборка образов Нити (волна 4, `18-wave4-spec.md` 2.3–2.4).

Владелец 21.10: «Нить обязана пихать вещи из каталога в образы, только если её прямо не попросят
собрать только из того, что не магазинное». Поэтому:

- на своих местах — её вещи, потом сохранённое («Из магазинов» в Шкафу); пустые места закрывает
  каталог — товары подаются подборщику временными вещами Шкафа (отрицательный id, в базу не
  пишутся), как в `shop_look_card`;
- в каждом образе есть хотя бы одна вещь магазина: все места закрыты её вещами — плюс одна «к этому
  образу» (правило §27, минимум, а не потолок);
- `own_only` — только её вещи, без сохранённого и каталога;
- «Много вещей из магазинов» в памяти (`fewer_shop`) — каталог только на пустые места скелета, но
  хотя бы одна вещь магазина остаётся.

Чистая сборка: модель здесь не участвует, номера из базы наружу не уходят — это делает `prompt`.
"""

from __future__ import annotations

import dataclasses
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Literal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.enums import LookSlot, WardrobeSourceType, WardrobeWarmth
from app.models.shop import ShopProduct
from app.models.shop_product_features import ShopProductFeatures
from app.models.user import User
from app.models.wardrobe_item import WardrobeItem
from app.services import catalog_fill, outfit_service, shop_features, wardrobe_service
from app.services.autopost import wording
from app.services.weather_score import Conditions, default_warmth

Role = Literal["own", "saved", "fill", "complement", "photo"]
#: Вещь с фото вопроса (шаг 4): временный якорь `p1`, в Шкаф не пишется. Id 0 — не вещь Шкафа
#: (положительные) и не товар каталога (отрицательные).
PHOTO_ID = 0
Basis = Literal["own", "saved", "shop", "nothing"]

#: Группа каталога → слот образа.
GROUP_SLOT: dict[str, LookSlot] = {g: s for s, g in catalog_fill.SLOT_GROUP.items()}
#: Ниже этой ощущаемой температуры подборщик хочет верх — без своего его закрывает каталог.
OUTER_BELOW_C = 15.0
_SKELETON = (LookSlot.TOP, LookSlot.BOTTOM)


@dataclass(frozen=True)
class Ask:
    """Что собрать: результат разбора вопроса (шаг А) или быстрого вопроса."""

    task: str = "outfit"
    shift: str = "none"
    looks_wanted: int = 2
    own_only: bool = False
    anchor_ids: tuple[int, ...] = ()
    exclude_ids: tuple[int, ...] = ()
    exclude_slots: tuple[str, ...] = ()
    #: Повод из разбора или чипа («В офис», «На свидание»): задаёт нарядность, когда сдвига нет.
    occasion: str | None = None
    #: Якоря — целый образ со «Сегодня» (а не вещи, которые она назвала сама): сдвиг нарядности
    #: может их менять.
    whole_look: bool = False


#: Повод → нарядность подбора, когда сдвига нет (сверка 25.10): иначе чипы «В офис», «На свидание»
#: и повод из разбора собирали тот же образ, что без повода.
OCCASION_FORMALITY: dict[str, str] = {
    "office": "dressier",
    "date": "dressier",
    "party": "dressier",
    "culture": "dressier",
    "interview": "dressier",
    "wedding_guest": "dressier",
    "celebration": "dressier",
    "everyday": "simpler",
    "outdoor": "simpler",
    "travel": "simpler",
}


def formality_of(ask: Ask) -> str | None:
    if ask.shift in ("dressier", "simpler"):
        return ask.shift
    return OCCASION_FORMALITY.get(ask.occasion or "")


@dataclass
class Member:
    slot: LookSlot
    role: Role
    word: str
    item: WardrobeItem
    #: Вещь Шкафа (её или сохранённая) — id; вещь каталога — id товара.
    wid: int | None = None
    pid: int | None = None


@dataclass
class ComposedLook:
    n: int
    members: list[Member]
    off_weather: bool = False

    def shop_members(self) -> list[Member]:
        # Вещь с её фото — её вещь, не магазинная (сверка 25.10): иначе образ вокруг фото не
        # получал вещь «к этому образу», а чип «Только из моего» вставал там, где магазина нет.
        return [m for m in self.members if m.role not in ("own", "photo")]


@dataclass
class Composed:
    looks: list[ComposedLook]
    basis: Basis
    #: Строка магазина: первая вещь каталога (закрывает место или «к образу»).
    shop_line: dict[str, Any] | None = None
    #: Якорь не найден в Шкафу — «В Шкафу не вижу …», вещь не выдумываем.
    anchor_missing: bool = False
    products: dict[int, ShopProduct] = field(default_factory=dict)


def item_word(wi: WardrobeItem) -> str:
    if wi.source_type == WardrobeSourceType.SHOP_PRODUCT:
        # Сохранённое из магазина: название — из фида партнёра, в запрос не уходит (2.5,
        # security LOW-2 22.10), как и у товаров каталога (`product_word`).
        return wording.category_singular(wi.category_key) or "вещь"
    return (
        wording.category_singular(wi.category_key)
        or wording.product_word(wi.title or "", wi.category_key)
        or "вещь"
    )


def product_word(prod: ShopProduct) -> str:
    """Слово товара — только из словаря категорий: названия товаров магазинов в запрос не уходят
    (2.5). Первое слово названия пропускало бы фид партнёра как есть, вместе с цепочками через
    дефис («Забудь-правила-…», security M-1 22.10)."""
    return wording.category_singular(prod.category_key) or "вещь"


def photo_anchor(user_id: int, item: Mapping[str, Any]) -> WardrobeItem:
    """Вещь с фото вопроса как временная вещь Шкафа: признаки из разбора фото, слово — его же."""
    warmth = item.get("warmth")
    return WardrobeItem(
        id=PHOTO_ID,
        user_id=user_id,
        source_type=WardrobeSourceType.OWN,
        group_key=str(item.get("group") or ""),
        title=str(item.get("word") or "вещь"),
        visual_attrs={
            k: v
            for k, v in (
                ("color_primary", item.get("color")),
                ("material_look", item.get("material")),
            )
            if v
        },
        warmth=WardrobeWarmth(str(warmth)) if warmth in WardrobeWarmth.__members__ else None,
    )


def transient(
    prod: ShopProduct, group: str, user_id: int, feat: ShopProductFeatures | None
) -> WardrobeItem:
    """Товар как временная вещь Шкафа: отрицательный id, в базу не пишется (как
    `shop_look_card._transient`). Тепло — по признакам товара, иначе по атомику."""
    return WardrobeItem(
        id=-int(prod.id),
        user_id=user_id,
        source_type=WardrobeSourceType.SHOP_PRODUCT,
        group_key=group,
        category_key=prod.category_key,
        title=prod.title,
        warmth=shop_features.product_warmth(feat, prod) or default_warmth(prod.category_key),
    )


async def _features(session: AsyncSession, ids: Iterable[int]) -> dict[int, ShopProductFeatures]:
    ids = list(ids)
    if not ids:
        return {}
    rows = await session.scalars(
        select(ShopProductFeatures).where(ShopProductFeatures.product_id.in_(ids))
    )
    return {r.product_id: r for r in rows}


async def _catalog_for_slot(
    session: AsyncSession,
    user: User,
    groups: list[str],
    slot: LookSlot,
    *,
    limit: int,
    exclude: set[int],
    lens: Mapping[str, Any] | None,
    c: Conditions | None,
) -> list[tuple[ShopProduct, WardrobeItem]]:
    """Кандидаты каталога на место `slot`: её размер, «не хочу», палитра первой, с пэкшотом,
    по погоде (`fits_weather` — как у вещи магазина в «Сегодня»)."""
    from app.services.today_service import fits_weather  # цикл: today_service → catalog_fill

    res = await catalog_fill.fill(
        session,
        user,
        groups,
        missing_slot=slot,
        limit=limit * 3,
        exclude_ids=exclude,
        packshot_only=True,
        style=lens,
    )
    feats = await _features(session, (p.id for p in res.products))
    out: list[tuple[ShopProduct, WardrobeItem]] = []
    group = catalog_fill.SLOT_GROUP[slot]
    for prod in res.products:
        wi = transient(prod, group, user.id, feats.get(prod.id))
        if not fits_weather(wi.warmth, c):
            continue
        out.append((prod, wi))
        if len(out) >= limit:
            break
    return out


def _shifted(c: Conditions | None, shift: str) -> Conditions | None:
    """«Теплее» — собираем, как будто на несколько градусов холоднее."""
    if c is None or shift != "warmer":
        return c
    return dataclasses.replace(c, t_ref=c.t_ref - 4.0)


async def compose(
    session: AsyncSession,
    user: User,
    ask: Ask,
    *,
    c: Conditions | None,
    lens: Mapping[str, Any] | None,
    seed: int,
    extra_anchors: Sequence[WardrobeItem] = (),
    recently_shown: frozenset[int] = frozenset(),
    fewer_shop: bool = False,
    anchor_products: Sequence[ShopProduct] = (),
) -> Composed:
    """`anchor_products` — товары магазина как якоря («С чем носить» из ленты и карточки, B3):
    вещь становится временной вещью Шкафа и попадает в образ плиткой магазина; в Шкаф не пишется."""
    items = await wardrobe_service.list_items(session, user_id=user.id)
    own = [wi for wi in items if wi.source_type != WardrobeSourceType.SHOP_PRODUCT]
    saved = [wi for wi in items if wi.source_type == WardrobeSourceType.SHOP_PRODUCT]
    by_id = {wi.id: wi for wi in items}
    found = [by_id[i] for i in ask.anchor_ids if i in by_id]
    products: dict[int, ShopProduct] = {}
    anchor_pids = frozenset(p.id for p in anchor_products)
    shop_anchors: list[WardrobeItem] = []
    if anchor_products:
        feats = await _features(session, [p.id for p in anchor_products])
        for prod in anchor_products:
            # Товар уже лежит в её Шкафу (сердце, «В шкаф»): якорем идёт эта вещь — у неё вырезанное
            # фото, а у товара без пэкшота в плитке был бы кадр каталога с моделью (16.11).
            mine = next((wi for wi in saved if wi.shop_product_id == prod.id), None)
            if mine is not None:
                shop_anchors.append(mine)
                continue
            group = await _group_of(session, prod)
            if group is None:
                continue
            shop_anchors.append(transient(prod, group, user.id, feats.get(prod.id)))
            products[prod.id] = prod
    anchors = found + list(extra_anchors) + shop_anchors
    anchor_missing = len(found) < len(ask.anchor_ids)
    exclude_slots = frozenset(LookSlot(s) for s in ask.exclude_slots if s in LookSlot.__members__)
    # «Наряднее» / «Попроще» или повод к целому образу со «Сегодня» (или уточнение после него):
    # якоря — все его вещи, и при каждом занятом слоте сортировке по нарядности нечего выбирать —
    # ответ повторял тот же образ (сверка 25.10). Вещи, которые она назвала сама («моя рубашка и
    # брюки в офис»), остаются якорями (гейт 26.10, tester M-2).
    formality = formality_of(ask)
    if formality and ask.whole_look:
        anchors = list(extra_anchors) + shop_anchors
    cc = _shifted(c, ask.shift)

    rank: dict[int, int] = {}
    pool: list[WardrobeItem] = []
    shop_first = ask.task == "shop"  # «Подбери базу из магазинов»
    for wi in own:
        rank[wi.id] = 1 if shop_first else 0
        pool.append(wi)
    if not ask.own_only:
        for wi in saved:
            rank[wi.id] = 1
            pool.append(wi)

    if not ask.own_only:
        # Пустые места — каталогом: скелет, обувь, по погоде верх. «Много вещей из магазинов» —
        # только скелет. «Подбери базу» — каталог на все основные места, даже если своё есть.
        elig = outfit_service.eligible_by_slot(pool, cc)
        need: list[LookSlot] = []
        has_skeleton = LookSlot.DRESS in elig or all(s in elig for s in _SKELETON)
        if shop_first:
            need = [LookSlot.TOP, LookSlot.BOTTOM, LookSlot.FOOTWEAR]
        elif not has_skeleton:
            need = [s for s in _SKELETON if s not in elig]
        if not fewer_shop and not shop_first:
            if LookSlot.FOOTWEAR not in elig:
                need.append(LookSlot.FOOTWEAR)
            if (
                LookSlot.OUTERWEAR not in elig
                and cc is not None
                and cc.t_ref < OUTER_BELOW_C
                and LookSlot.OUTERWEAR not in exclude_slots
            ):
                need.append(LookSlot.OUTERWEAR)
        groups = [wi.group_key for wi in pool if wi.group_key]
        taken: set[int] = set(products)  # товар-якорь вторым разом в образ не идёт
        for slot in need:
            if slot in exclude_slots:
                continue
            for prod, wi in await _catalog_for_slot(
                session,
                user,
                groups,
                slot,
                limit=max(1, ask.looks_wanted),
                exclude=taken,
                lens=lens,
                c=cc,
            ):
                taken.add(prod.id)
                products[prod.id] = prod
                rank[wi.id] = 0 if shop_first else 2
                pool.append(wi)

    outfits = outfit_service.generate(
        pool,
        cc,
        count=max(1, ask.looks_wanted),
        seed=seed,
        recently_shown=recently_shown,
        style=lens,
        anchors=tuple(anchors),
        exclude_ids=frozenset(ask.exclude_ids),
        exclude_slots=exclude_slots,
        formality=formality,
        source_rank=rank,
    )

    looks: list[ComposedLook] = []
    for n, outfit in enumerate(outfits):
        members: list[Member] = []
        for slot, wi in outfit.members:
            if wi.id == PHOTO_ID:
                members.append(Member(slot, "photo", wi.title or "вещь", wi))
            elif wi.id < 0:
                prod = products[-wi.id]
                members.append(Member(slot, "fill", product_word(prod), wi, pid=prod.id))
            elif wi.source_type == WardrobeSourceType.SHOP_PRODUCT:
                members.append(Member(slot, "saved", item_word(wi), wi, wid=wi.id))
            else:
                members.append(Member(slot, "own", item_word(wi), wi, wid=wi.id))
        looks.append(ComposedLook(n, members, outfit.off_weather))

    if not ask.own_only:
        await _complement(session, user, looks, products, lens=lens, c=cc)

    basis: Basis = "nothing"
    if any(m.role in ("own", "photo") for look in looks for m in look.members):
        basis = "own"
    elif any(m.role == "saved" for look in looks for m in look.members):
        basis = "saved"
    elif looks:
        basis = "shop"
    return Composed(
        looks=looks,
        basis=basis,
        shop_line=_shop_line(looks, skip=anchor_pids),
        anchor_missing=anchor_missing,
        products=products,
    )


async def _complement(
    session: AsyncSession,
    user: User,
    looks: list[ComposedLook],
    products: dict[int, ShopProduct],
    *,
    lens: Mapping[str, Any] | None,
    c: Conditions | None,
) -> None:
    """Правило §27: образ без вещи магазина получает одну «к этому образу» — то, что образ
    дополняет (верх, обувь, сумка, аксессуар), а не то, что меняет."""
    from app.services.today_service import fits_weather

    used = set(products)
    for look in looks:
        if look.shop_members():
            continue
        groups = [m.item.group_key for m in look.members if m.item.group_key]
        res = await catalog_fill.fill(
            session,
            user,
            groups,
            missing_slot=None,
            limit=6,
            exclude_ids=used,
            packshot_only=True,
            style=lens,
        )
        feats = await _features(session, (p.id for p in res.products))
        for prod in res.products:
            group = await _group_of(session, prod)
            if group is None or group not in GROUP_SLOT:
                continue
            wi = transient(prod, group, user.id, feats.get(prod.id))
            if not fits_weather(wi.warmth, c):
                continue
            look.members.append(
                Member(GROUP_SLOT[group], "complement", product_word(prod), wi, pid=prod.id)
            )
            products[prod.id] = prod
            used.add(prod.id)
            break


async def _group_of(session: AsyncSession, prod: ShopProduct) -> str | None:
    from app.services.onboarding2_service import _group_of as group_of

    return await group_of(session, prod)


def _shop_line(
    looks: list[ComposedLook], *, skip: frozenset[int] = frozenset()
) -> dict[str, Any] | None:
    """Строка магазина по первой вещи каталога: закрывает место — «не хватает», иначе «к этому
    образу». Модель может переписать словами (шаг Б), товар остаётся тот же. `skip` — товары, о
    которых она сама спросила: «Не хватает: платье» про её же платье — бессмыслица."""
    for look in looks:
        for m in look.members:
            if m.pid in skip:
                continue
            if m.role == "fill" and m.pid is not None:
                return {"text": f"Не хватает: {m.word}", "pid": m.pid, "look_n": look.n}
            if m.role == "complement" and m.pid is not None:
                return {"text": f"К этому образу подойдёт {m.word}", "pid": m.pid, "look_n": look.n}
    return None


def to_payload(composed: Composed) -> list[dict[str, Any]]:
    """Образы в `payload.looks` ответа (2.4): состав без названий магазинов и цен."""
    return [
        {
            "n": look.n,
            "members": [
                {
                    "slot": m.slot.value,
                    "role": m.role,
                    "word": m.word,
                    **({"wid": m.wid} if m.wid is not None else {}),
                    **({"pid": m.pid} if m.pid is not None else {}),
                }
                for m in look.members
            ],
            "off_weather": look.off_weather,
        }
        for look in composed.looks
    ]


# ── Первый ответ по коллажу (SPEC-3, шаг 14, C4) ──────────────────────────────────────────────
#
# Три образа из магазинов, каждый вокруг своей вещи коллажа (владелец 17.11): для вещи берём
# похожий товар каталога (группа, семья цвета, посадка, силуэт — та же лупа, что у ленты) и
# собираем образ вокруг него обычным `compose`. Разбора нет — опора на ответы анкеты: группы по
# умолчанию и цвета профиля.

#: Порядок опор: сначала вещи, вокруг которых строится образ.
COLLAGE_ORDER: tuple[str, ...] = (
    "OUTERWEAR",
    "DRESSES",
    "TOPS",
    "BOTTOMS",
    "FOOTWEAR",
    "BAGS",
    "ACCESSORIES",
)
COLLAGE_LOOKS = 3
_COLLAGE_DEFAULT_GROUPS: tuple[str, ...] = ("OUTERWEAR", "DRESSES", "TOPS")
_SLOT_OF_GROUP: dict[str, LookSlot] = {g: s for s, g in catalog_fill.SLOT_GROUP.items()}


def collage_picks(
    read: Mapping[str, Any] | None, lens: Mapping[str, Any] | None
) -> list[dict[str, str]]:
    """Опоры образов: по одной вещи коллажа на группу, в порядке `COLLAGE_ORDER`."""
    by_group: dict[str, dict[str, str]] = {}
    for it in (read or {}).get("items") or ():
        if isinstance(it, Mapping) and it.get("group") in _SLOT_OF_GROUP:
            by_group.setdefault(str(it["group"]), {k: str(v) for k, v in it.items()})
    picks = [by_group[g] for g in COLLAGE_ORDER if g in by_group][:COLLAGE_LOOKS]
    if picks:
        return picks
    fams = [str(f) for f in (lens or {}).get("families") or ()]
    return [
        {"group": g, "color": fams[i] if i < len(fams) else "", "fit": "NONE", "silhouette": "NONE"}
        for i, g in enumerate(_COLLAGE_DEFAULT_GROUPS)
    ]


def _collage_lens(
    pick: Mapping[str, str], palette: Sequence[str], lens: Mapping[str, Any] | None
) -> dict[str, Any]:
    style = dict(lens or {})
    fams = [pick.get("color") or "", *palette, *[str(f) for f in style.get("families") or ()]]
    style["families"] = [f for f in dict.fromkeys(fams) if f]
    axes = {k: dict(v) for k, v in (style.get("axes") or {}).items()}
    for axis in ("fit", "silhouette"):
        value = pick.get(axis)
        if value and value != "NONE":
            axes[axis] = {value: 1.0}
    style["axes"] = axes
    return style


async def collage_compose(
    session: AsyncSession,
    user: User,
    read: Mapping[str, Any] | None,
    *,
    c: Conditions | None,
    lens: Mapping[str, Any] | None,
    seed: int,
) -> Composed:
    palette = [str(p) for p in (read or {}).get("palette") or ()]
    looks: list[ComposedLook] = []
    products: dict[int, ShopProduct] = {}
    taken: set[int] = set()
    shop_line: dict[str, Any] | None = None
    for i, pick in enumerate(collage_picks(read, lens)):
        slot = _SLOT_OF_GROUP.get(pick["group"])
        if slot is None:
            continue
        style = _collage_lens(pick, palette, lens)
        found = await catalog_fill.fill(
            session,
            user,
            (),
            missing_slot=slot,
            limit=1,
            exclude_ids=taken,
            packshot_only=True,
            style=style,
        )
        if not found.products:
            continue
        prod = found.products[0]
        taken.add(prod.id)
        part = await compose(
            session,
            user,
            Ask(looks_wanted=1),
            c=c,
            lens=style,
            seed=seed + i,
            anchor_products=[prod],
        )
        if not part.looks:
            continue
        looks.append(dataclasses.replace(part.looks[0], n=len(looks)))
        products.update(part.products)
        shop_line = shop_line or part.shop_line
    return Composed(
        looks=looks, basis="shop" if looks else "nothing", shop_line=shop_line, products=products
    )


# ── Первый ответ по мудбордам v4 (`moodboard-v4-2026-11-18/SPEC.md`, шаг 3) ─────────────────
#
# По образу из каждого мудборда: якорь — главная вещь первого образа мудборда, найденная в той же
# атомарной категории (юбки ≠ брюки, туфли ≠ босоножки) и упорядоченная по её профилю и признакам
# вещи из замысла (семья цвета, длина, материал, принт, силуэт). Остальные вещи образа — так же,
# по вещам того же образа из замысла; чего в замысле нет, закрывает обычный `compose`.
# Не уплывать (3.2): лестница без «любого свежего»; нет товара нужной категории в её размере и
# границах — вещь пропускается, образ без якоря не показывается. Пэкшот — только у первого образа
# (его примеряем на ней). Каждая вещь замысла — событие `mood_bridge` (3.5).

#: Якорь образа: платье > низ > верх > верхняя одежда; обувь, сумки, аксессуары якорем не бывают.
ANCHOR_GROUPS: tuple[str, ...] = ("DRESSES", "BOTTOMS", "TOPS", "OUTERWEAR")
#: Ступени мостика — без «любого свежего» (3.2).
BRIDGE_LEVELS: tuple[str, ...] = ("saved", "taste")
_PLAN_AXES: tuple[str, ...] = ("length", "fit", "silhouette", "material", "print")
#: Платье занимает верх и низ, и наоборот — вторая такая вещь в образ не идёт.
_SLOT_BLOCKS: dict[LookSlot, frozenset[LookSlot]] = {
    LookSlot.DRESS: frozenset({LookSlot.TOP, LookSlot.BOTTOM}),
    LookSlot.TOP: frozenset({LookSlot.DRESS}),
    LookSlot.BOTTOM: frozenset({LookSlot.DRESS}),
}


@dataclass(frozen=True)
class BridgeHit:
    """Одна вещь замысла в мостике — строка события `mood_bridge`."""

    board: int
    role: str
    category: str
    found: bool
    level: str | None = None
    color_match: bool = False
    reason: str | None = None

    def props(self) -> dict[str, Any]:
        return {
            "board": self.board,
            "role": self.role,
            "category": self.category,
            "found": self.found,
            "level": self.level or "none",
            "color_match": self.color_match,
            "reason": self.reason or "none",
        }


def plan_looks(plan: Mapping[str, Any] | None) -> list[list[dict[str, Any]]]:
    """Первый образ каждого мудборда — вещи замысла (до трёх мудбордов)."""
    out: list[list[dict[str, Any]]] = []
    for board in ((plan or {}).get("boards") or [])[:COLLAGE_LOOKS]:
        looks = board.get("looks") if isinstance(board, Mapping) else None
        first = looks[0] if isinstance(looks, list) and looks else None
        items = first.get("items") if isinstance(first, Mapping) else None
        out.append(
            [dict(it) for it in items or () if isinstance(it, Mapping) and it.get("category")]
        )
    return out


def plan_anchor(items: Sequence[Mapping[str, Any]]) -> Mapping[str, Any] | None:
    for group in ANCHOR_GROUPS:
        for it in items:
            if it.get("group") == group:
                return it
    return None


def plan_item_lens(item: Mapping[str, Any], lens: Mapping[str, Any] | None) -> dict[str, Any]:
    """Лупа поиска вещи замысла: её профиль, но цвет и признаки вещи — первыми. «Не хочу»
    остаётся из профиля — жёсткий фильтр (3.3)."""
    style = dict(lens or {})
    fams = [str(item.get("color") or ""), *[str(f) for f in style.get("families") or ()]]
    style["families"] = [f for f in dict.fromkeys(fams) if f]
    axes = {k: dict(v) for k, v in (style.get("axes") or {}).items()}
    for axis in _PLAN_AXES:
        value = item.get(axis)
        if value:
            axes[axis] = {str(value): 1.0}
    style["axes"] = axes
    return style


async def _bridge_find(
    session: AsyncSession,
    user: User,
    item: Mapping[str, Any],
    *,
    board: int,
    role: str,
    lens: Mapping[str, Any] | None,
    exclude: set[int],
    packshot: bool,
) -> tuple[ShopProduct | None, BridgeHit]:
    category = str(item.get("category") or "")
    slot = _SLOT_OF_GROUP.get(str(item.get("group") or ""))
    if slot is None:
        return None, BridgeHit(board, role, category, False, reason="slot")
    res = await catalog_fill.fill(
        session,
        user,
        (),
        missing_slot=slot,
        limit=1,
        exclude_ids=exclude,
        packshot_only=packshot,
        style=plan_item_lens(item, lens),
        levels=BRIDGE_LEVELS,
        categories=(category,),
    )
    if not res.products:
        return None, BridgeHit(board, role, category, False, reason=res.reason)
    prod = res.products[0]
    color = await shop_features.color_family_for(session, prod)
    return prod, BridgeHit(
        board, role, category, True, level=res.level, color_match=color == item.get("color")
    )


async def plan_compose(
    session: AsyncSession,
    user: User,
    plan: Mapping[str, Any] | None,
    *,
    c: Conditions | None,
    lens: Mapping[str, Any] | None,
    seed: int,
) -> Composed:
    """Образы первого ответа по замыслу тройки. Ни одного якоря не нашлось — пусто: вызывающий
    отвечает по анкете (`collage_compose` без разбора)."""
    from app.services import analytics

    looks: list[ComposedLook] = []
    products: dict[int, ShopProduct] = {}
    taken: set[int] = set()
    shop_line: dict[str, Any] | None = None
    hits: list[BridgeHit] = []
    for board, items in enumerate(plan_looks(plan)):
        anchor = plan_anchor(items)
        if anchor is None:
            hits.append(BridgeHit(board, "anchor", "", False, reason="no_anchor"))
            continue
        first = not looks
        prod, hit = await _bridge_find(
            session,
            user,
            anchor,
            board=board,
            role="anchor",
            lens=lens,
            exclude=taken,
            packshot=first,
        )
        hits.append(hit)
        if prod is None:
            continue  # образ без якоря не показываем (3.2)
        taken.add(prod.id)
        picked = [prod]
        used = {_SLOT_OF_GROUP[str(anchor["group"])]}
        for it in items:
            if it is anchor:
                continue
            slot = _SLOT_OF_GROUP.get(str(it.get("group") or ""))
            if slot is None or slot in used or any(slot in _SLOT_BLOCKS.get(u, ()) for u in used):
                continue
            more, hit = await _bridge_find(
                session,
                user,
                it,
                board=board,
                role="slot",
                lens=lens,
                exclude=taken,
                packshot=first,
            )
            hits.append(hit)
            if more is None:
                continue  # пропускаем, а не подменяем другой категорией
            taken.add(more.id)
            picked.append(more)
            used.add(slot)
        part = await compose(
            session,
            user,
            Ask(looks_wanted=1),
            c=c,
            lens=lens,
            seed=seed + board,
            anchor_products=picked,
        )
        if not part.looks:
            continue
        looks.append(dataclasses.replace(part.looks[0], n=len(looks)))
        products.update(part.products)
        taken |= set(part.products)
        shop_line = shop_line or part.shop_line
    for h in hits:
        analytics.emit(session, "mood_bridge", props=h.props(), actor=user.id)
    return Composed(
        looks=looks, basis="shop" if looks else "nothing", shop_line=shop_line, products=products
    )
