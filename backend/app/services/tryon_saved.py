"""Примерка одной вещи фоном (SWAP 2.0, волна 3, `14-wave3-spec.md` 5.2–5.4): один серверный вход
для ленты, экрана товара, карточки образа и «Примерить на себе» в карте знака.

Порядок проверок (5.2): повтор того же `req_id` → предохранитель провайдера → фигура и согласие →
цель примеряется → дневной потолок → одна цепочка на человека (общий лок со слейтом «Сегодня») →
источник оплаты (5.3) → очередь. Не встала очередь — 503 и возврат списанного.

Источники оплаты по порядку: бесплатная под знак (`tryon_sign`, только в карте знака и только у
бесплатного тарифа, маркер номера `free_grants`) → часть `tryon` бюджета тарифа → кошелёк D-55
TRYON → 402 `no_credits`. Бюджет списывается пошагово в воркере (`workers/look_tryon`), здесь —
только предпроверка «хватит на вызов»; D-55 — здесь, своей быстрой транзакцией.

Результат — `Look(kind='tryon')` с одной вещью: товар ложится в Шкаф строкой `SHOP_PRODUCT`, как
«В шкаф», сердце не ставится и сигнал вкусу не пишется (5.4: награды за примерку — после данных).
"""

from __future__ import annotations

import contextlib
import hashlib
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Final, cast

from redis.asyncio import Redis
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core import ratelimit
from app.core.config import Settings, get_settings
from app.core.errors import AppError
from app.models.category import Category
from app.models.enums import CreditWallet, LookSlot, WardrobeSourceType
from app.models.look import Look
from app.models.look_item import LookItem
from app.models.shop import ShopProduct, ShopStore
from app.models.user import User
from app.models.wardrobe_item import WardrobeItem
from app.schemas.tryon_saved import (
    TryonCounterRead,
    TryonFunding,
    TryonSavedIn,
    TryonSavedRead,
    TryonState,
)
from app.services import (
    billing_service,
    budget,
    consent_gate,
    entitlements,
    fashn_credits,
    free_grants,
    free_guard,
    limit_hits,
    look_tryon,
    model_presets,
    shop_service,
    tryon_model,
    wardrobe_home,
    wardrobe_service,
)
from app.services.autopost import wording
from app.services.storage import StorageProvider
from app.workers import look_tryon as chain

POLL_AFTER_MS: Final = 4000
#: Готовое ждёт показа в ленте не дольше суток: дальше «Примерка готова» уже не новость.
PENDING_WINDOW: Final = timedelta(hours=24)
#: Группа вещи → слот цепочки. Обувь, сумки, аксессуары не примеряются (как сейчас).
SLOT_OF_GROUP: Final[dict[str, LookSlot]] = {
    "TOPS": LookSlot.TOP,
    "BOTTOMS": LookSlot.BOTTOM,
    "DRESSES": LookSlot.DRESS,
    "OUTERWEAR": LookSlot.OUTERWEAR,
}
_LIFE_TTL: Final = timedelta(days=400)
_PAID_TAIL: Final = timedelta(days=7)

Enqueue = Callable[..., Awaitable[None]]


@dataclass(frozen=True)
class Funding:
    charge: str
    label: TryonFunding
    budget_ctx: dict[str, Any] | None
    counter: TryonCounterRead | None


def _not_tryable() -> AppError:
    return AppError("tryon_not_available", "Эту вещь нельзя примерить виртуально.", 422)


def figure(user: User, settings: Settings) -> tryon_model.ModelSource:
    """Её фигура: выбранная (своё фото или готовая), иначе готовая по размеру верха (решение
    19.10, выбор XS–XL не показываем). Нет ни фигуры, ни размера — 409 `model_required`."""
    chosen = tryon_model.resolve(user, settings)
    if chosen is not None:
        return chosen
    key = model_presets.for_size(user.size_top)
    if key is None:
        raise AppError("model_required", "Сначала добавь фото или размер.", 409)
    return tryon_model.ModelSource(
        key=key, is_preset=True, generation_mode=settings.tryon_generation_mode_preset
    )


async def _budget_ctx(
    session: AsyncSession,
    redis: Redis,
    sm: async_sessionmaker[AsyncSession],
    user: User,
    part: str,
    credits_per_call: int,
    now: datetime,
) -> tuple[dict[str, Any], TryonCounterRead] | None:
    """Контекст бюджета части, если на вызов хватает; иначе `None`. Списывает воркер."""
    state = await entitlements.plan_of(session, user.id)
    total = entitlements.total_credits(state, part, own_items_added=user.own_items_added)
    if total <= 0:
        return None
    if state.plan == "free" and await free_guard.paused(redis, get_settings(), now):
        return None  # предохранитель суток (SPEC-2, шаг 8): дальше пакеты или шторка паузы
    key = entitlements.period_key(state, part, registered_at=user.created_at, now=now)
    allow = entitlements.allowance(
        total, part=part, state=state, now=now, credits_per_call=credits_per_call
    )
    used = await budget.spent(redis, sm, user_id=user.id, period_key=key, part=part)
    if state.plan == "free" and part == "tryon":
        # Примерки по номеру (шаг 8, D8): перерегистрация тем же номером их не возвращает.
        _anchor, by_phone = await free_grants.tryon_window(
            session, get_settings(), phone=user.phone, fallback_anchor=user.created_at, now=now
        )
        used = max(used, by_phone)
    if allow - used < credits_per_call:
        return None
    expire = (
        state.period_end + _PAID_TAIL
        if state.plan != "free" and state.period_end is not None
        else now + _LIFE_TTL
    )
    ctx = {
        "part": part,
        "period_key": key,
        "plan": state.plan,
        "allowance": allow,
        "expire_at": expire.isoformat(),
    }
    counter = TryonCounterRead(
        left=max(0, (allow - used) // credits_per_call - 1), total=total // credits_per_call
    )
    return ctx, counter


async def _fund(
    session: AsyncSession,
    redis: Redis,
    sm: async_sessionmaker[AsyncSession],
    settings: Settings,
    user: User,
    surface: str,
    mode: str,
) -> Funding:
    now = datetime.now(UTC)
    cpc = fashn_credits.credits_for(mode, settings)
    if surface == "stars":
        # Бесплатная под знак: бюджет части `tryon_sign` (у платных он 0 — их ведёт `tryon`) и
        # маркер номера (перерегистрация и смена знака её не возвращают). Маркер — в транзакции
        # запроса: откат запроса откатывает и его.
        got = await _budget_ctx(session, redis, sm, user, "tryon_sign", cpc, now)
        if got is not None and await free_grants.claim(
            session, settings, phone=user.phone, kind="tryon_sign"
        ):
            return Funding(chain.SIGN_GRANT_CHARGE, "free", got[0], got[1])
    got = await _budget_ctx(session, redis, sm, user, "tryon", cpc, now)
    if got is not None:
        return Funding(chain.BUDGET_CHARGE, "budget", got[0], got[1])
    key = uuid.uuid4().hex
    try:
        left = await billing_service.spend(sm, settings, user.id, key, CreditWallet.TRYON)
    except billing_service.NoCredits:
        await _note_tryon_limit(session, redis, sm, user, now)
        raise
    return Funding(
        chain.spend_token(CreditWallet.TRYON, key),
        "d55",
        None,
        TryonCounterRead(left=left, total=left),
    )


async def look_fundable(
    session: AsyncSession,
    redis: Redis,
    sm: async_sessionmaker[AsyncSession],
    settings: Settings,
    user: User,
) -> bool:
    """Хватит ли на примерку образа (предпроверка без списания, авторитетно `fund_look`)."""
    cpc = fashn_credits.credits_for(None, settings)
    if await _budget_ctx(session, redis, sm, user, "tryon", cpc, datetime.now(UTC)) is not None:
        return True
    for wallet in (CreditWallet.TRYON, CreditWallet.LOOK):
        if await billing_service.get_balance(sm, settings, user.id, wallet) > 0:
            return True
    return False


async def fund_look(
    session: AsyncSession,
    redis: Redis,
    sm: async_sessionmaker[AsyncSession],
    settings: Settings,
    user: User,
) -> Funding:
    """Оплата примерки образа (владелец 04.11, D-189): одна фотография = одна примерка, сколько бы
    вещей в образе ни было и сколько бы вызовов fashn это ни стоило. Порядок: тариф, пакет примерок,
    старый остаток пакета образов. `per_run` — воркер берёт из бюджета один раз за цепочку."""
    cpc = fashn_credits.credits_for(None, settings)
    got = await _budget_ctx(session, redis, sm, user, "tryon", cpc, datetime.now(UTC))
    if got is not None:
        return Funding(chain.BUDGET_CHARGE, "budget", {**got[0], "per_run": True}, got[1])
    for wallet in (CreditWallet.TRYON, CreditWallet.LOOK):
        if await billing_service.get_balance(sm, settings, user.id, wallet) > 0:
            key = uuid.uuid4().hex
            left = await billing_service.spend(sm, settings, user.id, key, wallet)
            return Funding(
                chain.spend_token(wallet, key), "d55", None, TryonCounterRead(left=left, total=left)
            )
    await _note_tryon_limit(session, redis, sm, user, datetime.now(UTC))
    raise billing_service.NoCredits(CreditWallet.TRYON, user_id=user.id)


async def _note_tryon_limit(
    session: AsyncSession,
    redis: Redis,
    sm: async_sessionmaker[AsyncSession],
    user: User,
    now: datetime,
) -> None:
    """Примерки кончились: серверный `limit_hit` (SPEC-2, шаг 10), раз в местные сутки."""
    state = await entitlements.plan_of(session, user.id, now)
    await limit_hits.note(sm, redis, user, "tryon", state.plan, now)


async def undo_look_spend(sm: async_sessionmaker[AsyncSession], user_id: int, charge: str) -> None:
    await _undo_spend(sm, user_id, charge)


async def _undo_spend(sm: async_sessionmaker[AsyncSession], user_id: int, charge: str) -> None:
    if charge.startswith("spend:"):
        wallet, key = chain._spent_from(charge)
        await billing_service.revert_spend(sm, user_id, key, wallet)


def _word(category_key: str | None) -> str | None:
    word = wording.category_singular(category_key)
    return wardrobe_home._ACCUSATIVE.get(word, word) if word else None


#: Подпись готовой примерки «ты в юбке» (13е′): винительный из `_word` давал «ты в юбку»
#: (сверка 25.10). Сумки и прочее, что не надевают, — «с …». Детского нет: примерка на ней.
_ON_YOU: Final[dict[str, str]] = {
    "босоножки": "в босоножках",
    "ботинки": "в ботинках",
    "брюки": "в брюках",
    "джинсы": "в джинсах",
    "домашняя обувь": "в домашней обуви",
    "жакет": "в жакете",
    "жилет": "в жилете",
    "клатч": "с клатчем",
    "комбинезон": "в комбинезоне",
    "кроссовки": "в кроссовках",
    "куртка": "в куртке",
    "легинсы": "в легинсах",
    "очки": "в очках",
    "пальто": "в пальто",
    "перчатки": "в перчатках",
    "пижама": "в пижаме",
    "платье": "в платье",
    "плащ": "в плаще",
    "пляжная одежда": "в пляжной одежде",
    "пуховик": "в пуховике",
    "ремень": "с ремнём",
    "рубашка": "в рубашке",
    "рюкзак": "с рюкзаком",
    "сарафан": "в сарафане",
    "свитер": "в свитере",
    "сумка": "с сумкой",
    "топ": "в топе",
    "туфли": "в туфлях",
    "украшение": "с украшением",
    "футболка": "в футболке",
    "худи": "в худи",
    "шапка": "в шапке",
    "шарф": "в шарфе",
    "шорты": "в шортах",
    "юбка": "в юбке",
}


def _on_you(category_key: str | None) -> str | None:
    word = wording.category_singular(category_key)
    return _ON_YOU.get(word) if word else None


async def read(
    session: AsyncSession, storage: StorageProvider, *, user_id: int, look: Look
) -> TryonSavedRead:
    members = (await _members(session, look.id)).get(look.id, [])
    wi = members[0][1] if members else None
    store: str | None = None
    if wi is not None and wi.shop_product_id is not None:
        store = await session.scalar(
            select(ShopStore.name)
            .join(ShopProduct, ShopProduct.store_id == ShopStore.id)
            .where(ShopProduct.id == wi.shop_product_id)
        )
    return TryonSavedRead(
        look_id=look.id,
        # Пусто бывает только после «Удалить фото» (кадр её тела стёрт): это «не вышло», а не
        # «в очереди» — иначе карточка вечно «примеряет» (гейт tester 21.10, L-2).
        state=cast("TryonState", look.render_state or "failed"),
        poll_after_ms=POLL_AFTER_MS,
        result_url=storage.url(look.tryon_result_key) if look.tryon_result_key else None,
        seen=look.surfaced_at is not None,
        product_id=wi.shop_product_id if wi is not None else None,
        wardrobe_item_id=wi.id if wi is not None else None,
        word=_word(wi.category_key) if wi is not None else None,
        on_you=_on_you(wi.category_key) if wi is not None else None,
        store=store,
    )


async def _members(
    session: AsyncSession, look_id: int
) -> dict[int, list[tuple[LookItem, WardrobeItem]]]:
    from app.services import look_service  # noqa: PLC0415 — цикл импорта через wardrobe_service

    return await look_service.members_for(session, [look_id])


async def _owned_tryon(session: AsyncSession, user_id: int, look_id: int) -> Look:
    look = await session.get(Look, look_id)
    if look is None or look.user_id != user_id or look.kind != "tryon":
        raise AppError("not_found", "Примерка не найдена.", 404)
    return look


async def get(
    session: AsyncSession, storage: StorageProvider, *, user_id: int, look_id: int
) -> TryonSavedRead:
    look = await _owned_tryon(session, user_id, look_id)
    return await read(session, storage, user_id=user_id, look=look)


async def pending(
    session: AsyncSession, storage: StorageProvider, *, user_id: int
) -> list[TryonSavedRead]:
    """Восстановление после выгрузки приложения: идущие, готовые и неудавшиеся, ещё не показанные
    в ленте. Неудавшаяся — вставкой «Не получилось примерить»: пуша о сбое нет (ux-гейт, п. 4;
    гейт tester 21.10, M-9)."""
    since = datetime.now(UTC) - PENDING_WINDOW
    looks = (
        await session.scalars(
            select(Look)
            .where(
                Look.user_id == user_id,
                Look.kind == "tryon",
                Look.created_at > since,
                Look.surfaced_at.is_(None),
                Look.render_state.in_(("queued", "rendering", "ready", "failed")),
            )
            .order_by(Look.id.desc())
            .limit(5)
        )
    ).all()
    return [await read(session, storage, user_id=user_id, look=lk) for lk in looks]


async def mark_seen(session: AsyncSession, *, user_id: int, look_id: int) -> None:
    look = await _owned_tryon(session, user_id, look_id)
    if look.surfaced_at is None:
        look.surfaced_at = datetime.now(UTC)


async def _target(
    session: AsyncSession,
    storage: StorageProvider,
    redis: Redis,
    settings: Settings,
    user: User,
    body: TryonSavedIn,
) -> tuple[WardrobeItem, LookSlot, bool]:
    """Вещь цели в Шкафу и её слот. Товар магазина ложится в Шкаф строкой `SHOP_PRODUCT`, как «В
    шкаф» (тот же сервис, та же квота платного пэкшота). Третье — создана ли строка сейчас."""
    if body.target.product_id is not None:
        prod, group, _frame = await shop_service.tryon_target(
            session, product_id=body.target.product_id
        )
        slot = SLOT_OF_GROUP.get(group)
        if slot is None:
            raise _not_tryable()
        wi, created = await wardrobe_service.add_shop_product(
            session,
            storage,
            user_id=user.id,
            product=prod,
            max_dim=settings.image_max_dimension,
            max_photo_bytes=settings.max_photo_bytes,
            charge_quota=lambda paid: ratelimit.enforce_wardrobe_shop_quota(
                redis, settings, user_id=user.id, paid=paid
            ),
        )
        return wi, slot, created
    assert body.target.wardrobe_item_id is not None  # noqa: S101 — валидатор схемы
    wi = await wardrobe_service.get_owned_item(
        session, user_id=user.id, wardrobe_item_id=body.target.wardrobe_item_id
    )
    group = wi.group_key or await session.scalar(
        select(Category.group_key).where(Category.key == wi.category_key)
    )
    slot = SLOT_OF_GROUP.get(group or "")
    if slot is None:
        raise _not_tryable()
    own_raw = (
        wi.source_type == WardrobeSourceType.OWN
        and wardrobe_service.display_key(wi) == wi.original_photo_key
    )
    if own_raw and not user.trans_border_consent:
        # Своя вещь без вырезки (или с выбранным оригиналом) уходит в fashn оригиналом, а на
        # оригинале бывает её квартира: и на готовой фигуре это её данные за рубежом (security M4
        # гейта волны 7).
        raise AppError(
            "trans_border_consent_required",
            "Чтобы примерить свою вещь, включи согласие на обработку фото за рубежом.",
            403,
        )
    return wi, slot, False


#: Сколько помним «эта вещь на этой фигуре уже примерена»: дольше месяца образ живёт на полке сам.
SAME_TTL_SEC: Final = 30 * 86400


def _same_key(user_id: int, body: TryonSavedIn, figure_key: str) -> str:
    """Вещь + фигура. Сменила фото или готовую фигуру — другой ключ, новая примерка законна."""
    target = (
        f"p{body.target.product_id}"
        if body.target.product_id is not None
        else f"w{body.target.wardrobe_item_id}"
    )
    fig = hashlib.sha256(figure_key.encode()).hexdigest()[:16]
    return f"tryon:same:{user_id}:{target}:{fig}"


async def _same_look(session: AsyncSession, redis: Redis, user_id: int, key: str) -> Look | None:
    """Готовая или идущая примерка по ключу. Образ убрали с полки, примерка упала или «Удалить
    фото» стёрло кадр — повтор законен."""
    try:
        raw = await redis.get(key)
    except Exception:  # noqa: BLE001 — без Valkey просто примеряем заново
        return None
    if not raw:
        return None
    look = await session.get(Look, int(raw))
    if look is None or look.user_id != user_id or look.kind != "tryon":
        return None
    if look.render_state in ("queued", "rendering"):
        return look
    if look.render_state == "ready" and look.tryon_result_key:
        return look
    return None


async def start(
    session: AsyncSession,
    sm: async_sessionmaker[AsyncSession],
    redis: Redis,
    storage: StorageProvider,
    settings: Settings,
    user: User,
    body: TryonSavedIn,
    *,
    enqueue: Enqueue,
    enqueue_bg: Callable[[int], Awaitable[None]],
) -> tuple[TryonSavedRead, bool]:
    """Запуск. Второе значение — создан ли запуск сейчас (202) или это повтор (200)."""
    req = str(body.req_id)
    again = await session.scalar(
        select(Look).where(Look.user_id == user.id, Look.client_req_id == req)
    )
    if again is not None:
        return await read(session, storage, user_id=user.id, look=again), False
    if await chain.breaker_open(redis):
        raise AppError("tryon_unavailable", "Примерка сейчас недоступна, попробуй позже.", 503)
    src = figure(user, settings)
    # Та же вещь на той же фигуре уже примерена или примеряется (владелец 26.10: три тапа давали
    # три платных примерки и три одинаковых образа на полке) — отдаём её, без списания.
    same = _same_key(user.id, body, src.key)
    prev = await _same_look(session, redis, user.id, same)
    if prev is not None:
        out = await read(session, storage, user_id=user.id, look=prev)
        out.reused = True
        return out, False
    if not consent_gate.foreign_allowed(user, "tryon_body", body_key=src.key):
        raise AppError(
            "trans_border_consent_required",
            "Чтобы примерить на своём фото, включи согласие на обработку фото за рубежом.",
            403,
        )
    # Примерка образа тратит тот же бюджет: одна цепочка на человека (D-189).
    if await redis.exists(look_tryon.inflight_key(user.id)):
        raise AppError("tryon_in_progress", "Примерка уже идёт, покажу, как будет готово.", 429)
    lock = chain.saved_lock_key(user.id)
    if not await redis.set(lock, "starting", nx=True, ex=chain.SAVED_LOCK_TTL):
        busy = await redis.get(lock)
        raise AppError(
            "tryon_in_progress",
            "Примерка уже идёт, покажу, как будет готово.",
            429,
            details={"look_id": int(busy)} if busy and busy.isdigit() else None,
        )
    spent: Funding | None = None
    try:
        wi, slot, created = await _target(session, storage, redis, settings, user, body)
        plan = look_tryon.build_plan([(slot, wi)])
        if not plan:
            raise _not_tryable()
        funding = await _fund(session, redis, sm, settings, user, body.surface, src.generation_mode)
        spent = funding
        # Дневной потолок — после всех проверок: 402, 422 и 429 его не тратят (гейт tester 21.10,
        # L-5). Упёрлась — списанное вернёт общий откат ниже.
        await ratelimit.enforce_look_tryon_quota(redis, settings, user_id=user.id)
        look = Look(
            user_id=user.id,
            kind="tryon",
            client_req_id=req,
            render_state="queued",
            tryon_charge_refunded=False,
        )
        session.add(look)
        await session.flush()
        session.add(LookItem(look_id=look.id, wardrobe_item_id=wi.id, slot=slot))
        await session.commit()
    except BaseException:
        await session.rollback()
        if spent is not None:
            await _undo_spend(sm, user.id, spent.charge)
        with contextlib.suppress(Exception):
            await redis.delete(lock)
        raise
    with contextlib.suppress(Exception):
        await redis.set(lock, str(look.id), xx=True, ex=chain.SAVED_LOCK_TTL)
    with contextlib.suppress(Exception):
        await redis.set(same, str(look.id), ex=SAME_TTL_SEC)
    with contextlib.suppress(Exception):
        await chain.park_charge(redis, look.id, funding.charge, funding.budget_ctx)
    if created:
        with contextlib.suppress(Exception):
            await enqueue_bg(wi.id)
    try:
        await enqueue(
            user.id,
            look.id,
            src.key,
            [
                {
                    "wardrobe_item_id": s.wardrobe_item_id,
                    "slot": s.slot.value,
                    "fashn_category": s.fashn_category,
                    "garment_key": s.garment_key,
                }
                for s in plan
            ],
            funding.charge,
            funding.budget_ctx,
            body.surface,
            wi.shop_product_id,
            src.generation_mode,
        )
    except Exception as exc:
        # Очередь легла после списания: возвращаем списанное, образ — «не вышло», лок снят.
        await _undo_spend(sm, user.id, funding.charge)
        if funding.charge == chain.SIGN_GRANT_CHARGE:
            async with sm() as s2, s2.begin():
                await free_grants.release(s2, settings, phone=user.phone, kind="tryon_sign")
        async with sm() as s2, s2.begin():
            # Она уже видит ошибку запуска — вставкой «Не получилось» из `pending` не повторяем
            # (гейт tester 21.10, L-B).
            await s2.execute(
                update(Look)
                .where(Look.id == look.id)
                .values(render_state="failed", surfaced_at=datetime.now(UTC))
            )
        with contextlib.suppress(Exception):
            await redis.delete(lock)
        raise AppError(
            "tryon_enqueue_failed", "Не получилось запустить примерку. Попробуй ещё раз.", 503
        ) from exc
    out = await read(session, storage, user_id=user.id, look=look)
    out.funding = funding.label
    out.counter = funding.counter
    return out, True
