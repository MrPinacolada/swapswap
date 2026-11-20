"""Онбординг SWAP 2.0 на сервере (волна 1, `08-wave1-spec.md` §2.1–§2.4).

Путь: колода из 10 вещей → фото в полный рост с проверкой → примерка входа (две вещи на ней, третья
пэкшотом) → «Пока примеряю» → раскрытие → «Сегодня». Сервер держит шаг, чтобы вход пережил второе
устройство, переустановку и закрытое приложение (BA 13.10). Почти всё выводится из данных; в
`users.onboarding_state` лежит только то, что вывести нельзя. Пишет состояние только API условным
UPDATE; статус примерки — в `looks.render_state` (его пишет воркер цепочки).
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Literal

from redis.asyncio import Redis
from sqlalchemy import String, cast, func, select, update
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm.attributes import set_committed_value

from app.core.config import Settings
from app.models.category import Category
from app.models.enums import LookSlot, WardrobeSourceType
from app.models.look import Look
from app.models.shop import ShopFavorite, ShopProduct, ShopStore, ShopSwipeLeft
from app.models.user import User
from app.models.wardrobe_item import WardrobeItem
from app.services import catalog_fill, model_presets, outfit_service, shop_frames, shop_service
from app.services.geo import local_day
from app.services.weather_score import default_warmth

#: Версия онбординга 2.0. Старый проход писал 2 (`onboarding_service.ONBOARDING_VERSION`).
ONBOARDING_VERSION_2_0 = 3

Step = Literal[
    "deck", "photo", "wait", "reveal", "done", "styles", "about", "limits", "boards", "nit"
]
STEPS: tuple[Step, ...] = ("deck", "photo", "wait", "reveal", "done")
#: Переходы, которые вправе сделать клиент (`PUT /onboarding/state`); остальные ставит сервер.
CLIENT_TRANSITIONS: frozenset[tuple[str, str]] = frozenset({("deck", "photo"), ("photo", "done")})

# ── Вход v4: мудборд теста 4 (`moodboard-v4-2026-11-18/SPEC.md`, шаг 4) ── 28 стилей → «о себе»
# → границы → фото (0–3) → мудборды (тройка рисуется, Нить уже подбирает) → Нить с первым образом
# на ней → «Сегодня». Шаги отдаются только клиенту, который попросил версию 4
# (`GET /onboarding/state?flow=4`); остальным вход закрыт (`required=false`). Вход 3 убран целиком:
# кто стоял посреди него, начинает v4 со стилей (ответов старой анкеты нет — шаг 1.5).
FLOW_V4 = 4
STEPS_V4: tuple[Step, ...] = ("styles", "about", "limits", "photo", "boards", "nit", "done")
#: Внутри анкеты — вперёд и назад; от мудбордов назад нельзя: тройка уже рисуется.
CLIENT_TRANSITIONS_V4: frozenset[tuple[str, str]] = frozenset(
    {
        ("styles", "about"),
        ("about", "limits"),
        ("limits", "photo"),
        ("photo", "boards"),
        ("boards", "nit"),
        ("about", "styles"),
        ("limits", "about"),
        ("photo", "limits"),
    }
)

DECK_SIZE = 10
#: Порядок групп колоды по кругу: одетые группы первыми, чтобы из 3 сердец собрался образ.
_DECK_ORDER: tuple[str, ...] = (
    "TOPS",
    "BOTTOMS",
    "DRESSES",
    "OUTERWEAR",
    "FOOTWEAR",
    "BAGS",
    "TOPS",
    "BOTTOMS",
    "DRESSES",
    "ACCESSORIES",
)
#: Сколько кандидатов колоды читаем из каталога до отбора по пэкшоту и разнообразию.
_DECK_CANDIDATES = 400
#: Сколько вещей в образе входа всего (две на ней + одна пэкшотом в полосе).
LOOK_MAX_MEMBERS = 3
#: Повторы примерки входа после сбоя провайдера (спека §2.4 п. 7).
MAX_RETRIES = 2

_LOCK_CLASS = 0x0B2  # «онбординг 2»
_GROUP_SLOT: dict[str, LookSlot] = {
    "TOPS": LookSlot.TOP,
    "BOTTOMS": LookSlot.BOTTOM,
    "DRESSES": LookSlot.DRESS,
    "OUTERWEAR": LookSlot.OUTERWEAR,
}


def required(user: User, settings: Settings) -> bool:
    """Нужен ли человеку онбординг 2.0."""
    _ = settings
    return user.onboarding_version < ONBOARDING_VERSION_2_0


def state_of(user: User) -> dict[str, Any]:
    """Нормализованное состояние входа. Прочие ключи (`all_hearted`, `members` для повтора,
    отметки «Сегодня») сохраняются как есть: `write_state` пишет состояние целиком, и без них
    подпись «Из того, что ты отметила» и повтор примерки теряли бы данные (tester 19.10 M-1, M-2).
    """
    raw = dict(user.onboarding_state or {})
    return {
        **raw,
        "step": raw.get("step", "styles" if raw.get("flow") == FLOW_V4 else "deck"),
        "deck_done": bool(raw.get("deck_done", False)),
        "photo_skipped": bool(raw.get("photo_skipped", False)),
        "photo_rejects": int(raw.get("photo_rejects", 0)),
        "look_id": raw.get("look_id"),
        "deck_ids": list(raw.get("deck_ids") or []),
        "started_at": raw.get("started_at"),
    }


async def write_state(
    session: AsyncSession, user: User, *, expected_step: str, patch: dict[str, Any]
) -> bool:
    """Условный UPDATE: состояние меняется, только если шаг всё ещё `expected_step` (второе
    устройство или двойной тап не перепишут чужой переход). `True` — записано."""
    current = state_of(user)
    if current["step"] != expected_step:
        return False
    new_state = {**current, **patch}
    if new_state.get("started_at") is None:
        new_state["started_at"] = datetime.now(UTC).isoformat()
    step_expr = func.coalesce(User.onboarding_state["step"].astext, "deck")
    result = await session.execute(
        update(User)
        .where(User.id == user.id, step_expr == expected_step)
        .values(onboarding_state=new_state)
        .execution_options(synchronize_session=False)
    )
    if (result.rowcount or 0) == 0:  # type: ignore[attr-defined]
        return False
    user.onboarding_state = new_state
    return True


async def merge_state(session: AsyncSession, user: User, patch: dict[str, Any]) -> None:
    """Дописать ключи в `onboarding_state` атомарно (`jsonb ||`), не переписывая состояние целиком:
    «Сегодня» держит там свои отметки, и запись целиком через ORM затёрла бы параллельный
    условный UPDATE входа (`photo_rejects`, `members`) — security/tester 19.10. Локальная копия
    обновляется без пометки «грязной», иначе flush записал бы её целиком поверх."""
    await session.execute(
        update(User)
        .where(User.id == user.id)
        .values(
            onboarding_state=func.coalesce(User.onboarding_state, cast({}, JSONB)).op("||")(
                cast(patch, JSONB)
            )
        )
        .execution_options(synchronize_session=False)
    )
    set_committed_value(user, "onboarding_state", {**(user.onboarding_state or {}), **patch})


async def advance(session: AsyncSession, user: User, *, to: str, patch: dict[str, Any]) -> bool:
    """Переход клиента (`PUT`): только из таблицы переходов своей версии входа."""
    st = state_of(user)
    frm = st["step"]
    allowed = CLIENT_TRANSITIONS_V4 if st.get("flow") == FLOW_V4 else CLIENT_TRANSITIONS
    if (frm, to) not in allowed:
        return False
    step_at = datetime.now(UTC).isoformat()
    return await write_state(
        session, user, expected_step=frm, patch={**patch, "step": to, "step_at": step_at}
    )


def flow_of(user: User) -> int:
    return FLOW_V4 if state_of(user).get("flow") == FLOW_V4 else 2


#: Ключи состояния прежних входов, которые v4 не наследует: шаг 3 мог оставить ответ Нити и
#: сборку коллажа, колода — свой состав (они вели бы v4 на чужой ответ).
_STALE_KEYS: tuple[str, ...] = ("answer_id", "build_id", "want_look", "first_look", "nit_at")


async def begin_v4(session: AsyncSession, user: User) -> bool:
    """Клиент входа v4 пришёл, а вход не пройден: состояние переводится на шаги v4 со стилей —
    и свежий вход, и начатый прежний (колода, вход 3; владелец 19.11: прошедших старую анкету
    нет). Пройденный вход не открывается заново. → идёт ли вход v4."""
    st = state_of(user)
    if st.get("flow") == FLOW_V4:
        return True
    if user.onboarding_version >= ONBOARDING_VERSION_2_0:
        return False
    now = datetime.now(UTC).isoformat()
    patch: dict[str, Any] = {
        "flow": FLOW_V4,
        "step": "styles",
        "started_at": st["started_at"] or now,
        "step_at": now,
        **{k: None for k in _STALE_KEYS},
    }
    await merge_state(session, user, patch)
    return True


def _seed(user_id: int) -> str:
    return hashlib.sha256(f"onb2:{user_id}".encode()).hexdigest()[:16]


def has_packshot(prod: ShopProduct) -> bool:
    """Товар с готовым пэкшот-кадром: примерка входа по нему бесплатна (без fashn-пэкшота) и
    лучше по качеству (architect 4)."""
    frame = shop_frames.wardrobe_frame(prod)
    return frame is not None and frame.packshot


async def deck_ids(session: AsyncSession, user: User) -> list[int]:
    """Колода входа: сохранённая, если уже собрана (второе устройство видит ту же), иначе новая.
    Новая сохраняется в состояние тем же условным UPDATE."""
    st = state_of(user)
    if st["deck_ids"]:
        return [int(i) for i in st["deck_ids"]]
    ids = await _build_deck(session, user)
    await write_state(session, user, expected_step=st["step"], patch={"deck_ids": ids})
    return ids


async def _build_deck(session: AsyncSession, user: User) -> list[int]:
    seed = _seed(user.id)
    rows = (
        await session.execute(
            select(ShopProduct, ShopStore, Category.group_key)
            .join(ShopStore, ShopStore.id == ShopProduct.store_id)
            .join(Category, Category.key == ShopProduct.category_key)
            .where(
                *shop_service._visible_where("main"),
                Category.group_key.in_(set(_DECK_ORDER)),
                # Пэкшот — в SQL: он у малой доли каталога, и отбор после выборки давал пустую
                # колоду (симулятор 19.10: 46 пэкшотов на 23 тыс. товаров).
                shop_frames.has_packshot_sql(),
            )
            .order_by(func.md5(func.concat(cast(ShopProduct.id, String), seed)))
            .limit(_DECK_CANDIDATES)
        )
    ).all()
    by_group: dict[str, list[ShopProduct]] = {}
    for prod, _st, group in rows:
        if has_packshot(prod):
            by_group.setdefault(str(group), []).append(prod)
    picked: list[ShopProduct] = []
    colors: set[str] = set()
    last_store: int | None = None
    for group in _DECK_ORDER * 2:
        if len(picked) >= DECK_SIZE:
            break
        pool = by_group.get(group) or []
        choice = _pick(pool, colors, last_store)
        if choice is None:
            continue
        pool.remove(choice)
        picked.append(choice)
        last_store = choice.store_id
        color = _color(choice)
        if color:
            colors.add(color)
    return [p.id for p in picked]


def _color(prod: ShopProduct) -> str | None:
    attrs = prod.attrs if isinstance(prod.attrs, dict) else {}
    color = attrs.get("color")
    return str(color).strip().lower() if color else None


def _pick(pool: list[ShopProduct], colors: set[str], last_store: int | None) -> ShopProduct | None:
    """Новый цвет и другой магазин, чем у предыдущей карточки; не вышло — ослабляем по очереди."""
    for want_new_color, want_other_store in ((True, True), (False, True), (False, False)):
        for prod in pool:
            if want_other_store and prod.store_id == last_store:
                continue
            if want_new_color and _color(prod) in colors:
                continue
            return prod
    return None


async def hearted(session: AsyncSession, user_id: int, ids: list[int]) -> list[int]:
    if not ids:
        return []
    rows = await session.scalars(
        select(ShopFavorite.product_id).where(
            ShopFavorite.user_id == user_id, ShopFavorite.product_id.in_(ids)
        )
    )
    return list(rows)


async def decided(session: AsyncSession, user_id: int, ids: list[int]) -> set[int]:
    """Карточки колоды, по которым уже есть решение (сердце или «не моё»)."""
    if not ids:
        return set()
    hearts = await session.scalars(
        select(ShopFavorite.product_id).where(
            ShopFavorite.user_id == user_id, ShopFavorite.product_id.in_(ids)
        )
    )
    lefts = await session.scalars(
        select(ShopSwipeLeft.product_id).where(
            ShopSwipeLeft.user_id == user_id, ShopSwipeLeft.product_id.in_(ids)
        )
    )
    return set(hearts) | set(lefts)


def _transient(prod: ShopProduct, group: str, user_id: int) -> WardrobeItem:
    """Товар как временная вещь шкафа для подборщика: отрицательный id, в базу не пишется (как
    `shop_look_card._transient`). Иначе `outfit_service.generate` склеил бы дубли по id."""
    return WardrobeItem(
        id=-int(prod.id),
        user_id=user_id,
        source_type=WardrobeSourceType.SHOP_PRODUCT,
        group_key=group,
        category_key=prod.category_key,
        title=prod.title,
        warmth=default_warmth(prod.category_key),
    )


@dataclass(frozen=True)
class Composition:
    members: list[tuple[LookSlot, int]]
    #: Все вещи из сердец колоды — подпись «Из того, что ты отметила»; иначе «Подобрано для тебя».
    all_hearted: bool


async def compose(session: AsyncSession, user: User, hearts: list[int]) -> Composition | None:
    """Образ входа: две вещи на ней (+ одна пэкшотом) из сердец колоды; недостающий слот — добор
    из каталога без размера (размеров ещё нет), только с пэкшотом. Без погоды: первый образ к
    погоде не привязан (владелец 13.10). `None` — собрать не из чего."""
    products = await _products(session, hearts)
    pool: dict[int, tuple[ShopProduct, str]] = {
        pid: v for pid, v in products.items() if has_packshot(v[0])
    }
    best = _best(pool, set(hearts), user.id)
    if best is None or _worn(best) < 2:
        for slot in _missing_slots(pool):
            fill = await catalog_fill.fill(
                session,
                user,
                [g for _p, g in pool.values()],
                missing_slot=slot,
                limit=6,
                packshot_only=True,
            )
            extra = [p for p in fill.products if has_packshot(p) and p.id not in pool]
            if extra:
                group = await _group_of(session, extra[0])
                if group:
                    pool[extra[0].id] = (extra[0], group)
        best = _best(pool, set(hearts), user.id)
    if best is None or _worn(best) < 1:
        return None
    return Composition(
        members=[(slot, pid) for slot, pid in best],
        all_hearted=all(pid in hearts for _slot, pid in best),
    )


async def alternatives(
    session: AsyncSession, user: User, hearts: list[int], exclude: set[int], limit: int = 3
) -> list[list[tuple[LookSlot, ShopProduct]]]:
    """«Другие сочетания» на 7г (владелец 19.10: второй примерки нет, сочетания картинками): до
    трёх других составов из сердец колоды тем же подборщиком, что образ входа. Без самого образа
    входа (`exclude` — его товары), без повторов и без составов из одной вещи."""
    products = await _products(session, hearts)
    pool = {pid: v for pid, v in products.items() if has_packshot(v[0])}
    if len(pool) < 2:
        return []
    items = [_transient(p, g, user.id) for p, g in pool.values()]
    seen: set[frozenset[int]] = {frozenset(exclude)}
    out: list[list[tuple[LookSlot, ShopProduct]]] = []
    for outfit in outfit_service.generate(items, None, count=30, seed=user.id + 1):
        members = [(slot, -int(wi.id)) for slot, wi in outfit.members]
        slots = [s for s, _ in members]
        if LookSlot.DRESS in slots and (LookSlot.TOP in slots or LookSlot.BOTTOM in slots):
            continue
        worn = [m for m in members if m[0] in _GROUP_SLOT.values()]
        rest = [m for m in members if m[0] not in _GROUP_SLOT.values()]
        trimmed = (worn + rest)[:LOOK_MAX_MEMBERS]
        key = frozenset(pid for _s, pid in trimmed)
        if len(key) < 2 or key in seen:
            continue
        seen.add(key)
        out.append([(slot, pool[pid][0]) for slot, pid in trimmed])
        if len(out) >= limit:
            break
    return out


def _worn(members: list[tuple[LookSlot, int]]) -> int:
    return sum(1 for slot, _pid in members if slot in _GROUP_SLOT.values())


def _missing_slots(pool: dict[int, tuple[ShopProduct, str]]) -> list[LookSlot]:
    groups = {g for _p, g in pool.values()}
    if "DRESSES" in groups:
        return [] if "OUTERWEAR" in groups else [LookSlot.OUTERWEAR]
    return [
        slot
        for g, slot in (("TOPS", LookSlot.TOP), ("BOTTOMS", LookSlot.BOTTOM))
        if g not in groups
    ]


def _best(
    pool: dict[int, tuple[ShopProduct, str]], hearts: set[int], user_id: int
) -> list[tuple[LookSlot, int]] | None:
    """Лучший состав подборщика: больше вещей на ней (до двух), больше из сердец, не больше
    `LOOK_MAX_MEMBERS` всего. Порядок членов — «от тела наружу», как у примерки."""
    if not pool:
        return None
    items = [_transient(p, g, user_id) for p, g in pool.values()]
    best: list[tuple[LookSlot, int]] | None = None
    best_key: tuple[int, int] = (-1, -1)
    for outfit in outfit_service.generate(items, None, count=30, seed=user_id):
        members = [(slot, -int(wi.id)) for slot, wi in outfit.members]
        # D-98: платье поверх верха и низа во входе не берём — две вещи на ней, это не слои.
        slots = [s for s, _ in members]
        if LookSlot.DRESS in slots and (LookSlot.TOP in slots or LookSlot.BOTTOM in slots):
            continue
        worn = [m for m in members if m[0] in _GROUP_SLOT.values()]
        rest = [m for m in members if m[0] not in _GROUP_SLOT.values()]
        trimmed = (worn + rest)[:LOOK_MAX_MEMBERS]
        key = (min(_worn(trimmed), 2), sum(1 for _s, pid in trimmed if pid in hearts))
        if key > best_key:
            best, best_key = trimmed, key
    return best


async def _products(session: AsyncSession, ids: list[int]) -> dict[int, tuple[ShopProduct, str]]:
    if not ids:
        return {}
    rows = (
        await session.execute(
            select(ShopProduct, Category.group_key)
            .join(ShopStore, ShopStore.id == ShopProduct.store_id)
            .join(Category, Category.key == ShopProduct.category_key)
            .where(ShopProduct.id.in_(ids), *shop_service._visible_where("main"))
        )
    ).all()
    return {prod.id: (prod, str(group)) for prod, group in rows if group}


async def _group_of(session: AsyncSession, prod: ShopProduct) -> str | None:
    if not prod.category_key:
        return None
    group = await session.scalar(
        select(Category.group_key).where(Category.key == prod.category_key)
    )
    return str(group) if group else None


def has_body_photo(user: User) -> bool:
    """Своё фото тела выбрано. Готовая фигура не в счёт: во входе на модели не показываем
    (владелец 13.10, §14 п. 7)."""
    key = user.tryon_model_key
    return bool(key) and not model_presets.is_preset_key(str(key))


async def onboarding_look(session: AsyncSession, user_id: int) -> Look | None:
    look: Look | None = await session.scalar(
        select(Look)
        .where(Look.user_id == user_id, Look.kind == "onboarding")
        .order_by(Look.id.desc())
        .limit(1)
    )
    return look


async def lock(session: AsyncSession, user_id: int) -> None:
    """Advisory-лок входа на человека (security H-1): параллельные `POST /onboarding/tryon` с двух
    устройств ставят одну цепочку и берут один грант."""
    await session.execute(select(func.pg_advisory_xact_lock(_LOCK_CLASS, user_id)))


def _msk_day_key(now: datetime) -> str:
    return local_day("Москва", now).isoformat()


async def take_daily_slot(redis: Redis, settings: Settings, *, now: datetime) -> bool:
    """Глобальный суточный потолок примерок входа (предохранитель от волны новых номеров)."""
    key = f"onb2:tryon:day:{_msk_day_key(now)}"
    value = int(await redis.incr(key))
    if value == 1:
        await redis.expire(key, 2 * 86400)
    if value > settings.onboarding_tryon_daily_cap:
        await redis.decr(key)
        return False
    return True


async def complete(session: AsyncSession, *, user: User) -> None:
    """`POST /onboarding/complete`: версия = 3, шаг `done`. Идемпотентно: повтор не пишет и не
    плодит событие; понижения версии нет."""
    from app.services import analytics

    flipped = await session.scalar(
        update(User)
        .where(User.id == user.id, User.onboarding_version < ONBOARDING_VERSION_2_0)
        .values(onboarding_version=ONBOARDING_VERSION_2_0)
        .returning(User.id)
    )
    st = state_of(user)
    if st["step"] != "done":
        # Дописать шаг, а не переписать состояние целиком: воркеры входа 3 держат там `answer_id`,
        # `first_look` (security 17.11, L-1).
        await merge_state(session, user, {"step": "done"})
    if flipped is not None:
        analytics.emit(
            session,
            "onboarding_completed",
            props={
                "version": ONBOARDING_VERSION_2_0,
                # Аккаунт старше суток — «пользовался до переворота» (критерий старого прохода).
                "existing": user.created_at <= datetime.now(UTC) - timedelta(hours=24),
            },
            actor=user.id,
        )
        user.onboarding_version = ONBOARDING_VERSION_2_0
