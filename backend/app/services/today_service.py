"""«Сегодня» SWAP 2.0 (волна 1, `08-wave1-spec.md` §5).

Поверх нынешнего слейта образа дня (`daily_look_service.slate`): тот же advisory-лок и одна строка
образа на день, что у старого `GET /wardrobe/daily`. Добавлено то, чего у старого пути нет:

- день по поясу города (без города — Москва), закреплённый за строкой образа: новый день — только
  если местная дата позже последней И с прошлого образа дня прошло ≥ 12 часов (смена города не даёт
  второе утро, BA 15, security M-4);
- день 1 — образ входа: его показ и есть показ дня 1, второго раскрытия в тот же день нет (§19);
- рендер на ней — только со своим фото, при выключателе «образ на мне» и согласии; у бесплатных —
  пока не кончились открытия (05 §3–§4). Открытие засчитывает воркер по ГОТОВОМУ кадру
  (`free_grants.bump_opening`), упавший рендер утро не тратит;
- стена без кассы: открытия кончились — образ вещами и любимый образ на ней из кэша (§5.3);
- вещь магазина в каждом системном образе (§27): `catalog_fill` на слот «не хватает» или «к
  образу»;
- образ недели в субботу (не открыла — в воскресенье) тем, кто открывал ≥ 3 раз за неделю.
"""

from __future__ import annotations

import contextlib
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Any, Literal

from redis.asyncio import Redis
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.errors import AppError
from app.models.enums import LookSlot, ShopProductStatus, WardrobeSourceType, WardrobeWarmth
from app.models.look import Look
from app.models.look_item import LookItem
from app.models.shop import ShopFavorite, ShopProduct
from app.models.shop_product_features import ShopProductFeatures
from app.models.user import User
from app.models.wardrobe_item import WardrobeItem
from app.services import (
    access,
    analytics,
    budget,
    catalog_fill,
    consent_gate,
    daily_look_service,
    entitlements,
    fashn_credits,
    free_grants,
    free_guard,
    look_render,
    look_service,
    look_tryon,
    onboarding2_service,
    outfit_service,
    shop_features,
    shop_service,
    style_service,
    tryon_model,
    wardrobe_service,
    weather_score,
)
from app.services.autopost import wording
from app.services.geo import local_day
from app.services.storage import StorageProvider
from app.services.weather import WeatherSnapshot
from app.services.weather_score import Conditions, default_warmth

#: Город по умолчанию для дня и тихих часов, когда город не указан (9ж).
DEFAULT_CITY = "Москва"
#: Новый «день» не раньше чем через столько после прошлого образа дня (смена пояса).
MIN_DAY_GAP = timedelta(hours=12)
#: Образ недели — тем, кто открывал «Сегодня» хотя бы столько дней из последних семи.
WEEK_MIN_OPENS = 3
WEEK_MIN_ITEMS = 3
#: «Без фото» после стольких дней с регистрации — свёрнутая строка вместо карточки (8г).
NO_PHOTO_LATER_DAYS = 3

Screen = Literal[
    "first_day",
    "first_day_meh",
    "no_photo",
    "no_photo_later",
    "day",
    "week",
    "wall",
    "liked",
    "empty",
]
TryonState = Literal["ready", "pending", "failed", "none", "wall"]


@dataclass
class TodayState:
    day: date
    screen: Screen
    look: Look | None
    members: list[tuple[LookItem, WardrobeItem]]
    tryon: TryonState
    source: Literal["fresh", "favorite", "flatlay"]
    reveal: bool
    wall_hint: bool
    hero: Look | None
    shop_product: ShopProduct | None
    shop_role: Literal["missing", "to_look"] | None
    shop_group: str | None
    created: bool
    #: Ключи кадров старых слейтов — вызывающий удаляет их после commit.
    orphaned: list[str] | None = None
    #: Вещи, перенесённые сегодня ростом Шкафа: вызывающий ставит им вырезку фона после commit.
    grown: list[int] | None = None
    #: `liked`: с какого дня образы на ней вернутся (новая неделя бюджета); `None` — в этом сроке
    #: уже нет.
    budget_next_at: date | None = None


def _entry_day(user: User) -> date | None:
    """День входа 2.0 — с него считаются дни 8в → 8г. Старые аккаунты проходят новый вход заново
    (владелец 13.10), и по дате регистрации 8г показывался им в первый же день (владелец 19.10)."""
    raw = (user.onboarding_state or {}).get("started_at")
    if not isinstance(raw, str):
        return None
    try:
        started = datetime.fromisoformat(raw)
    except ValueError:
        return None
    return local_day(user.city or DEFAULT_CITY, started)


def today_of(user: User, settings: Settings, now: datetime) -> date:
    """Местная дата «Сегодня» по городу (без города — Москва). На деве — со сдвигом
    `DEV_TODAY_OFFSET_DAYS`, чтобы проверить второй, третий и четвёртый день (DoD); в проде
    сдвига нет никогда."""
    day = local_day(user.city or DEFAULT_CITY, now)
    if settings.environment == "dev" and settings.dev_today_offset_days:
        day += timedelta(days=settings.dev_today_offset_days)
    return day


async def _last_day_look(session: AsyncSession, user_id: int) -> Look | None:
    look: Look | None = await session.scalar(
        select(Look)
        .where(
            Look.user_id == user_id,
            Look.kind.in_(daily_look_service.DAY_KINDS),
            Look.daily_on.is_not(None),
        )
        .order_by(Look.daily_on.desc(), Look.id.desc())
        .limit(1)
    )
    return look


#: Сколько последних дней открытия «Сегодня» помнить (образ недели смотрит 7, пуш — 7).
_OPENS_KEEP = 14


async def note_open(session: AsyncSession, user: User, day: date) -> None:
    """Настоящее открытие «Сегодня» человеком. Отдельной отметкой, а не по строкам образов дня:
    слейт собирает и утренний пуш, и по строкам пуш считал бы «открывала» сам себя — и не
    замолкал бы никогда (tester 19.10 M-5)."""
    st = user.onboarding_state or {}
    opens = sorted({*(st.get("today_opens") or []), day.isoformat()})[-_OPENS_KEEP:]
    if opens != st.get("today_opens"):
        await onboarding2_service.merge_state(session, user, {"today_opens": opens})


def opened_since(user: User, since: date, until: date | None = None) -> int:
    """Сколько разных дней открывала «Сегодня» в [since, until)."""
    lo, hi = since.isoformat(), (until.isoformat() if until else "9999-12-31")
    return sum(1 for d in (user.onboarding_state or {}).get("today_opens") or [] if lo <= d < hi)


async def _opens_last_week(session: AsyncSession, user: User, day: date) -> int:
    return opened_since(user, day - timedelta(days=6), day)


def _wants_week(
    day: date, opens_before: int, has_photo: bool, items: int, last: Look | None
) -> bool:
    """Суббота, а если в субботу не открывала — воскресенье (на понедельник не переносим)."""
    if not has_photo or items < WEEK_MIN_ITEMS or opens_before + 1 < WEEK_MIN_OPENS:
        return False
    if day.weekday() == 5:
        return True
    if day.weekday() == 6:
        saturday = day - timedelta(days=1)
        return last is None or last.daily_on != saturday
    return False


#: Сколько вещей надевается на фото бесплатной, когда образ собирается цепочкой.
FREE_CHAIN_GARMENTS = 2


async def _free_openings(
    session: AsyncSession, settings: Settings, user: User, day: date
) -> tuple[int, int] | None:
    """(потрачено, положено) образов на своём фото у бесплатного тарифа на этой местной неделе;
    `None` — тариф платный. SPEC-2, шаг 5: один в неделю и награда за новую свою вещь; до 16.11
    здесь были «утра на всю жизнь»."""
    state = await entitlements.plan_of(session, user.id)
    if state.plan != "free":
        return None
    # Неделя — по дню образа (`today_of`), тому же, которым воркер её потом засчитает.
    used, bonus = await free_grants.week_look(
        session, settings, phone=user.phone, week=entitlements.week_of(day)
    )
    return used, entitlements.FREE_LOOKS_PER_WEEK + min(
        bonus, entitlements.FREE_LOOK_BONUS_PER_WEEK
    )


async def _hero(session: AsyncSession, user: User, seen: list[int]) -> Look | None:
    """Героиня стены: любимый образ на ней (копия с «Нравится», с кадром), каждый — один раз;
    любимых нет — образ входа, если он не «Не очень»."""
    liked: Look | None = await session.scalar(
        select(Look)
        .where(
            Look.user_id == user.id,
            Look.kind == "manual",
            Look.src_look_id.is_not(None),
            Look.tryon_result_key.is_not(None),
            Look.id.not_in(seen or [0]),
        )
        .order_by(Look.id.desc())
        .limit(1)
    )
    if liked is not None:
        return liked
    onb = await onboarding2_service.onboarding_look(session, user.id)
    if onb is not None and onb.reaction != "meh" and onb.tryon_result_key and onb.id not in seen:
        return onb
    return None


async def on_her_budget_ok(
    session: AsyncSession,
    redis: Redis,
    settings: Settings,
    user: User,
    now: datetime,
    look: Look | None = None,
) -> bool:
    """Будет ли сегодня свежий образ на ней по деньгам: бесплатным решает недельный счёт, платным —
    бюджет недели. Для утреннего пуша: при выбранном бюджете он не обещает примерку."""
    openings = await _free_openings(session, settings, user, today_of(user, settings, now))
    if openings is not None:
        return openings[0] < openings[1] and not await free_guard.paused(redis, settings, now)
    source = tryon_model.resolve(user, settings)
    if source is None or source.is_preset:
        return True
    calls = 1
    if look is not None:
        members = (await look_service.members_for(session, [look.id])).get(look.id, [])
        calls = _chain_calls(members, settings)
    ctx, _ = await _look_budget(
        session,
        redis,
        settings,
        user,
        source,
        now,
        calls=calls,
        week=look is not None and look.kind == "week",
    )
    return ctx is not None


def _chain_calls(members: list[tuple[LookItem, WardrobeItem]], settings: Settings) -> int:
    """Сколько вызовов fashn у цепочки образа: тот же план и тот же потолок длины, что у
    постановки рендера (`look_render.enqueue_renders`)."""
    plan = look_tryon.build_plan([(li.slot, wi) for li, wi in members])
    return max(1, min(len(plan), settings.wardrobe_tryon_chain_max_garments))


#: Ключ бюджета живёт неделю после конца срока: поздние шаги воркера списываются в тот же счёт.
_BUDGET_TAIL = timedelta(days=7)


async def _look_budget(
    session: AsyncSession,
    redis: Redis,
    settings: Settings,
    user: User,
    source: tryon_model.ModelSource,
    now: datetime,
    *,
    calls: int = 1,
    week: bool = False,
    reserve: int = 0,
) -> tuple[dict[str, Any] | None, date | None]:
    """Бюджет «образа на ней» у платных (волна 0, `07-wave0-spec.md` §2.3): контекст для воркера,
    если допуска хватает на всю цепочку образа (`calls` вызовов), иначе `(None, день возврата)`.
    На один вызов мало: воркер остановился бы посреди цепочки, и она увидела бы образ без
    последней вещи (гейт 26.10, tester M-1).

    Субботний образ Pro (`week`) берёт из бюджета всего срока, без недельного темпа: иначе к субботе
    допуск выбран, и обещанное «Видео образа недели по субботам» не случалось (гейт 26.10, HIGH-1,
    решение владельца).

    `reserve` — сколько кредитов допуска должно остаться ПОСЛЕ этого образа (автообраз Нити у Pro
    не съедает утренние образы недели, SPEC-2, шаг 7, юр-гейт 16.11).

    Остаток — по журналу расхода в Postgres (источник правды); жёсткое списание по шагу делает
    воркер в Valkey (`budget.take`), так что гонка двух открытий не уводит в минус."""
    state = await entitlements.plan_of(session, user.id, now)
    cpc = fashn_credits.credits_for(source.generation_mode, settings)
    total = entitlements.total_credits(state, "look", own_items_added=user.own_items_added)
    key = entitlements.period_key(state, "look", registered_at=user.created_at, now=now)
    if week and state.plan == "pro":
        allow = (total // max(1, cpc)) * max(1, cpc)
    else:
        allow = entitlements.allowance(
            total, part="look", state=state, now=now, credits_per_call=cpc
        )
    used = await budget.spent_in_db(session, user_id=user.id, period_key=key, part="look")
    # Цена образа — по способу сборки (SPEC-2, шаг 11): одним запросом он стоит одинаково при любом
    # числе вещей, цепочкой — по вызову на вещь.
    cost = fashn_credits.look_credits(calls, source.generation_mode, settings)
    if allow - used >= cost + reserve:
        expire = (state.period_end or now) + _BUDGET_TAIL
        ctx = {
            "part": "look",
            "period_key": key,
            "plan": state.plan,
            "allowance": allow,
            "expire_at": expire.isoformat(),
        }
        return ctx, None
    # KPI Basic (05 §7): упор в бюджет — раз за срок.
    with contextlib.suppress(Exception):
        if await redis.set(f"budget:soft_hit:{user.id}:{key}", "1", nx=True, ex=40 * 86400):
            analytics.emit(session, "budget_soft_hit", props={"part": "look"}, actor=user.id)
    next_at: date | None = None
    if state.period_start is not None and used < total:
        weeks = (now - state.period_start).days // 7
        nxt = state.period_start + timedelta(days=7 * (weeks + 1))
        if state.period_end is None or nxt < state.period_end:
            next_at = local_day(user.city or DEFAULT_CITY, nxt)
    return None, next_at


async def _wall_hero(session: AsyncSession, user: User, day: date) -> Look | None:
    """Героиня стены закреплена за днём: «каждый любимый один раз» — по утрам, а не по запросам.
    Без закрепления каждый заход на вкладку (и двойной запрос холодного старта) показывал бы
    другой «любимый» и выжигал пул за минуты (impeccable 19.10)."""
    st = user.onboarding_state or {}
    pin = st.get("wall_hero") or {}
    if pin.get("day") == day.isoformat() and pin.get("id"):
        pinned = await session.get(Look, int(pin["id"]))
        if pinned is not None and pinned.user_id == user.id and pinned.tryon_result_key:
            return pinned
    seen = list(st.get("wall_seen") or [])
    hero = await _hero(session, user, seen)
    if hero is not None:
        await onboarding2_service.merge_state(
            session,
            user,
            {
                "wall_seen": [*seen, hero.id][-30:],
                "wall_hero": {"day": day.isoformat(), "id": hero.id},
            },
        )
    return hero


#: Летнее не предлагаем купить в холод, зимнее — в жару (владелец 19.10: «летняя панама в конце
#: октября»). Прямое правило, а не порог `weather_score`: у аксессуаров модель погоды почти не
#: различает тепло (летняя панама при +6 — 43 из 100, выше порога шкафа), а здесь мы зовём купить.
LIGHT_BELOW_C = 12.0
WARM_ABOVE_C = 18.0
#: Сколько раз переспрашивать подбор, если погода отсеяла всё, что он дал.
SLOT_ROUNDS = 3


def fits_weather(warmth: WardrobeWarmth | None, c: Conditions | None) -> bool:
    if c is None or warmth is None or warmth == WardrobeWarmth.MID:
        return True
    if warmth == WardrobeWarmth.LIGHT:
        return c.t_ref >= LIGHT_BELOW_C
    return c.t_ref <= WARM_ABOVE_C


async def _fill_shop_slot(
    session: AsyncSession,
    user: User,
    look: Look,
    members: list[tuple[LookItem, WardrobeItem]],
    c: Conditions | None = None,
    style: dict[str, Any] | None = None,
) -> None:
    """§27: вещь магазина в образе. Нет обуви — «Не хватает: обувь»; иначе «к образу» (сумка,
    аксессуар, верхний слой). Только товары с пэкшотом и по погоде (`fits_weather`); вчерашняя —
    не повторяется. `style` — лупа профиля: её «не хочу» не предлагаем, палитра первой."""
    slots = {li.slot for li, _wi in members}
    groups = [wi.group_key for _li, wi in members if wi.group_key]
    missing = LookSlot.FOOTWEAR if LookSlot.FOOTWEAR not in slots else None
    yesterday = await session.scalar(
        select(Look.shop_slot_product_id)
        .where(
            Look.user_id == user.id,
            Look.kind.in_(daily_look_service.DAY_KINDS),
            Look.id != look.id,
            Look.shop_slot_product_id.is_not(None),
        )
        .order_by(Look.id.desc())
        .limit(1)
    )
    # Подбор идёт по уровням (сохранённое → вкус → свежее) и отдаёт первый непустой. Если погода
    # отсеяла всё, что он дал, — исключаем отсеянное и спрашиваем снова: иначе одна летняя вещь в
    # сохранённом оставляла образ без вещи магазина (владелец 19.10).
    excluded = [int(yesterday)] if yesterday else []
    seen_any = off_weather = avoided = False
    for _round in range(SLOT_ROUNDS):
        res = await catalog_fill.fill(
            session,
            user,
            groups,
            missing_slot=missing,
            limit=12,
            exclude_ids=excluded,
            packshot_only=True,
            style=style,
        )
        if not res.products:
            avoided = res.reason == "avoid"
            break
        seen_any = True
        rows = {
            r.product_id: r
            for r in (
                await session.scalars(
                    select(ShopProductFeatures).where(
                        ShopProductFeatures.product_id.in_([p.id for p in res.products])
                    )
                )
            ).all()
        }
        for prod in res.products:
            if not onboarding2_service.has_packshot(prod):
                continue
            warmth = shop_features.product_warmth(rows.get(prod.id), prod) or default_warmth(
                prod.category_key
            )
            if not fits_weather(warmth, c):
                off_weather = True
                continue
            look.shop_slot_product_id = prod.id
            return
        excluded.extend(p.id for p in res.products)
    # Знаменатель цели «≥ 95 % образов дня с вещью магазина» (§5.4, tester 19.10 M-7).
    analytics.emit(
        session,
        "catalog_fill",
        props={
            "result": "none",
            "reason": (
                "weather"
                if off_weather
                else "no_packshot"
                if seen_any
                else "avoid"
                if avoided
                else "no_products"
            ),
            "slot": "missing" if missing is not None else "to_look",
        },
        actor=user.id,
    )


def render_allowed(user: User) -> bool:
    """Будет ли утром образ на ней: своё фото, выключатель «Образ на мне», согласие."""
    if not onboarding2_service.has_body_photo(user) or not user.daily_on_me_enabled:
        return False
    return consent_gate.foreign_allowed(user, "tryon_body", body_key=user.tryon_model_key)


def tryon_of(look: Look) -> TryonState:
    if look.tryon_result_key:
        return "ready"
    if look.render_state in ("queued", "rendering"):
        return "pending"
    if look.render_state in ("failed", "partial", "consent_missing"):
        return "failed"
    return "none"


#: Пока своих вещей меньше — Шкаф растёт из отмеченного по одной вещи в день (§5.1, BA 14.10).
GROW_UNTIL_OWN = 3
#: Сколько последних сердец смотреть в поисках вещи с пэкшотом, которой ещё нет в Шкафу.
_SAVED_SCAN = 30


@dataclass(frozen=True)
class Grown:
    """Итог роста Шкафа: сколько своих вещей и какие вещи магазина перенесены сегодня (им после
    commit ставится вырезка фона, tester 19.10 N-1)."""

    own: int
    added: list[int]


async def grow_wardrobe(
    session: AsyncSession,
    storage: StorageProvider | None,
    settings: Settings,
    user: User,
    day: date,
    style: dict[str, Any] | None = None,
) -> Grown:
    """§5.1 «рост со Шкафом»: пока своих вещей меньше 3, Шкаф растёт из отмеченного по вещи в день
    (нет подходящего отмеченного — добор каталога с пэкшотом). Без этого у новенькой после входа в
    Шкафу три вещи образа входа, из них один состав, и со второго дня «Сегодня» пуст (H-1).

    Вещь берётся не «последняя отмеченная», а та, с которой собирается новый образ (N-2): одинокий
    верх к образу на платье или вторая сумка ничего не дают. Если из Шкафа не собирается ни одного
    образа (отложила фото и вход прошёл без примерки), переносится целый состав тем же подборщиком,
    что образ входа, без рендера.

    Один перенос в день: отметка `grow_day` ставится до попытки, чтобы сбой картинки магазина не
    превращался в попытку на каждое открытие."""
    rows = await wardrobe_service.list_items(session, user_id=user.id)
    own = sum(1 for r in rows if r.source_type == WardrobeSourceType.OWN)
    if storage is None or own >= GROW_UNTIL_OWN:
        return Grown(own, [])
    if (user.onboarding_state or {}).get("grow_day") == day.isoformat():
        return Grown(own, [])
    await onboarding2_service.merge_state(session, user, {"grow_day": day.isoformat()})
    have = {int(r.shop_product_id) for r in rows if r.shop_product_id}
    wearable = list(rows)

    picks: list[ShopProduct] = []
    if not outfit_service.generate(wearable, None, count=1):
        st = onboarding2_service.state_of(user)
        hearts = await onboarding2_service.hearted(session, user.id, list(st["deck_ids"]))
        comp = await onboarding2_service.compose(session, user, hearts)
        for _slot, pid in comp.members if comp is not None else []:
            prod = await session.get(ShopProduct, int(pid))
            if prod is not None and prod.id not in have:
                picks.append(prod)
    else:
        for prod in await _grow_candidates(session, user, rows, have, style):
            group = await onboarding2_service._group_of(session, prod)
            if not group:
                continue
            trial = [*wearable, onboarding2_service._transient(prod, group, user.id)]
            outfits = outfit_service.generate(trial, None, count=8)
            if any(wi.id == -prod.id for o in outfits for _slot, wi in o.members):
                picks = [prod]
                break

    added: list[int] = []
    for prod in picks:
        try:
            wi, created = await wardrobe_service.add_shop_product(
                session,
                storage,
                user_id=user.id,
                product=prod,
                max_dim=settings.image_max_dimension,
                max_photo_bytes=settings.max_photo_bytes,
            )
        except AppError:
            continue  # картинка магазина не отдалась — завтра следующая
        # И сердце (владелец 26.10, как у Нити 21.10): без него вещь лежала в Шкафу невидимой —
        # «Мои» только её вещи, «Из магазинов» строится из сердец (гейт 26.10, tester M-8).
        with contextlib.suppress(AppError):
            await shop_service.favorite_add(
                session, user_id=user.id, product_id=prod.id, by_system=True
            )
        if created:
            added.append(wi.id)
    return Grown(own, added)


async def _grow_candidates(
    session: AsyncSession,
    user: User,
    rows: list[WardrobeItem],
    have: set[int],
    style: dict[str, Any] | None = None,
) -> list[ShopProduct]:
    """Кандидаты роста: сначала отмеченное (последнее первым), потом добор каталога под основные
    слоты и «к образу». Только с пэкшотом и чего ещё нет в Шкафу; добор — мимо её «не хочу»."""
    out: list[ShopProduct] = []
    saved = await session.scalars(
        select(ShopProduct)
        .join(ShopFavorite, ShopFavorite.product_id == ShopProduct.id)
        .where(
            ShopFavorite.user_id == user.id,
            ShopProduct.status == ShopProductStatus.ACTIVE,
        )
        .order_by(ShopFavorite.created_at.desc())
        .limit(_SAVED_SCAN)
    )
    out.extend(saved)
    groups = [r.group_key for r in rows if r.group_key]
    # Под каждый основной слот, включая уже занятые: второе пальто к платью — тоже новый образ.
    for slot in (
        LookSlot.BOTTOM,
        LookSlot.TOP,
        LookSlot.DRESS,
        LookSlot.OUTERWEAR,
        LookSlot.FOOTWEAR,
        None,
    ):
        res = await catalog_fill.fill(
            session,
            user,
            groups,
            missing_slot=slot,
            limit=3,
            exclude_ids=list(have),
            packshot_only=True,
            style=style,
        )
        out.extend(res.products)
    seen: set[int] = set()
    picked: list[ShopProduct] = []
    for prod in out:
        if prod.id in have or prod.id in seen or not onboarding2_service.has_packshot(prod):
            continue
        seen.add(prod.id)
        picked.append(prod)
    return picked


async def open_today(
    session: AsyncSession,
    redis: Redis,
    settings: Settings,
    user: User,
    *,
    render: look_render.DailyRenderEnqueuer,
    c: Conditions | None,
    now: datetime | None = None,
    allow_render: bool = True,
    storage: StorageProvider | None = None,
) -> TodayState:
    """`allow_render=False` — утренний пуш (§5.7): собрать образ вещами (слейт, 0 ₽) без
    примерки; примерка — при открытии."""
    now = now or datetime.now(UTC)
    day = today_of(user, settings, now)
    has_photo = onboarding2_service.has_body_photo(user)
    if allow_render:
        await note_open(session, user, day)

    # День 1 — образ входа (§19): его показ и есть показ первого дня.
    onb = await onboarding2_service.onboarding_look(session, user.id)
    if onb is not None and local_day(user.city or DEFAULT_CITY, onb.created_at) >= day:
        members = (await look_service.members_for(session, [onb.id])).get(onb.id, [])
        return TodayState(
            day=day,
            screen="first_day_meh" if onb.reaction == "meh" else "first_day",
            look=onb,
            members=list(members),
            tryon=tryon_of(onb),
            source="fresh",
            reveal=False,
            wall_hint=False,
            hero=None,
            shop_product=None,
            shop_role=None,
            shop_group=None,
            created=False,
        )

    last = await _last_day_look(session, user.id)
    if (
        last is not None
        and last.daily_on is not None
        and day > last.daily_on
        and now - last.created_at < MIN_DAY_GAP
        # Дев-сдвиг дня (`DEV_TODAY_OFFSET_DAYS`) — нарочно «новый день»: защита пояса его съедала.
        and not (settings.environment == "dev" and settings.dev_today_offset_days)
    ):
        day = last.daily_on  # смена пояса: прошлый образ ещё «сегодняшний»

    own = GROW_UNTIL_OWN
    grown: list[int] = []
    # Лупа профиля — один раз на открытие: рост Шкафа и вещь магазина в образе (4.2).
    lens: dict[str, Any] | None = None
    if not await daily_look_service.existing(session, user.id, day):
        lens = await style_service.lens_for(session, redis, user.id)
        g = await grow_wardrobe(session, storage, settings, user, day, lens)
        own, grown = g.own, g.added
    orphaned: list[str] = []
    picked = await daily_look_service.slate(
        session,
        user_id=user.id,
        on_date=day,
        c=c,
        orphaned_keys=orphaned,
        min_variety=1 if own < GROW_UNTIL_OWN else daily_look_service.MIN_VARIETY,
    )
    look = picked.looks[0] if picked.looks else None
    if look is None:
        screen: Screen = "no_photo" if not has_photo else "empty"
        return TodayState(
            day=day,
            screen=screen,
            look=None,
            members=[],
            tryon="none",
            source="flatlay",
            reveal=False,
            wall_hint=False,
            hero=None,
            shop_product=None,
            shop_role=None,
            shop_group=None,
            created=False,
            grown=grown,
        )

    members = list((await look_service.members_for(session, [look.id])).get(look.id, []))
    if picked.created:
        opens = await _opens_last_week(session, user, day)
        in_wardrobe = await session.scalar(
            select(func.count()).select_from(WardrobeItem).where(WardrobeItem.user_id == user.id)
        )
        if _wants_week(day, opens, has_photo, int(in_wardrobe or 0), last):
            look.kind = "week"
        await _fill_shop_slot(session, user, look, members, c, lens)

    tryon = tryon_of(look)
    wall_hint = False
    hero: Look | None = None
    budget_next_at: date | None = None
    screen = "week" if look.kind == "week" else "day"
    if not has_photo:
        since = _entry_day(user) or (user.created_at.date() if user.created_at else day)
        screen = "no_photo_later" if (day - since).days > NO_PHOTO_LATER_DAYS else "no_photo"
        tryon = "none"
    elif tryon == "none" and look.render_state is None:
        if not allow_render or not render_allowed(user):
            tryon = "none"
        else:
            openings = await _free_openings(session, settings, user, day)
            # Только что оплатившая стену не видит, пока вебхук в пути (2.2): тот же признак, что у
            # `features.wall`, — стену рисует этот ответ, а не DTO.
            if (
                openings is not None
                and openings[0] >= openings[1]
                and await access.period_payment_pending(session, user.id, now)
            ):
                tryon = "none"
            elif openings is not None and openings[0] >= openings[1]:
                # Образ на фото на этой неделе уже был (SPEC-2, шаг 5): стены нет. Как у платной
                # с выбранным бюджетом недели — кадр из любимых, если есть, иначе образ вещами, и
                # день, когда образы на ней вернутся (местный понедельник).
                tryon = "none"
                screen = "liked"
                hero = await _wall_hero(session, user, day)
                budget_next_at = day + timedelta(days=7 - day.weekday())
            elif openings is not None and await free_guard.paused(redis, settings, now):
                # Предохранитель суток (SPEC-2, шаг 8): образ недели не тратится, сегодня он
                # вещами, завтра снова на ней.
                tryon = "none"
                screen = "liked"
                hero = await _wall_hero(session, user, day)
                budget_next_at = day + timedelta(days=1)
            else:
                source = tryon_model.resolve(user, settings)
                budget_ctx: dict[str, Any] | None = None
                exhausted = False
                if openings is None and source is not None and not source.is_preset:
                    budget_ctx, budget_next_at = await _look_budget(
                        session,
                        redis,
                        settings,
                        user,
                        source,
                        now,
                        calls=_chain_calls(members, settings),
                        week=look.kind == "week",
                    )
                    exhausted = budget_ctx is None
                if exhausted:
                    # Бюджет «образа на ней» на эту неделю выбран (07 §2.3): из любимых — готовый
                    # кадр, 0 ₽; любимых нет — образ вещами. Сверка 25.10: раньше платным рендер
                    # шёл каждое утро мимо бюджета.
                    tryon = "none"
                    screen = "liked"
                    hero = await _wall_hero(session, user, day)
                elif source is not None and not source.is_preset:
                    outcome = await look_render.enqueue_renders(
                        session,
                        redis,
                        [look],
                        source,
                        render,
                        budget_ctx=budget_ctx,
                        # Откат на цепочку (`TRYON_LOOK_MODE=chain`): бесплатной на фото надеваются
                        # две вещи, иначе её образ стоил бы шесть кредитов (SPEC-2, шаг 5).
                        max_garments=FREE_CHAIN_GARMENTS
                        if openings is not None and settings.tryon_look_mode == "chain"
                        else None,
                    )
                    tryon = "pending" if look.id in outcome.pending else "none"

    reveal = tryon == "ready" and user.daily_look_revealed_on != day
    if reveal and allow_render:
        # Проявление — один раз в день: повторный заход и опрос показывают кадр статично (L-2).
        user.daily_look_revealed_on = day
    shop = (
        await session.get(ShopProduct, look.shop_slot_product_id)
        if look.shop_slot_product_id
        else None
    )
    shop_group = None
    if shop is not None:
        shop_group = await onboarding2_service._group_of(session, shop)
    has_footwear = any(li.slot == LookSlot.FOOTWEAR for li, _wi in members)
    role: Literal["missing", "to_look"] | None = None
    if shop is not None:
        role = "missing" if not has_footwear and shop_group == "FOOTWEAR" else "to_look"
    return TodayState(
        day=day,
        screen=screen,
        look=look,
        members=members,
        tryon=tryon,
        source="flatlay" if tryon in ("none", "wall", "failed") else "fresh",
        reveal=reveal,
        wall_hint=wall_hint,
        hero=hero,
        shop_product=shop,
        shop_role=role,
        shop_group=shop_group,
        created=picked.created,
        orphaned=orphaned,
        grown=grown,
        budget_next_at=budget_next_at,
    )


# ── Подписи и строка П4 ──────────────────────────────────────────────────────────────────────

_MISSING_WORD = {
    "FOOTWEAR": "обуви",
    "OUTERWEAR": "верхнего слоя",
    "BAGS": "сумки",
    "ACCESSORIES": "аксессуара",
    "TOPS": "верха",
    "BOTTOMS": "низа",
    "DRESSES": "платья",
}
_TO_LOOK_NOUN = {
    "FOOTWEAR": "обувь",
    "OUTERWEAR": "верхний слой",
    "BAGS": "сумка",
    "ACCESSORIES": "аксессуар",
    "TOPS": "верх",
    "BOTTOMS": "низ",
    "DRESSES": "платье",
}


def _plural(n: int, one: str, few: str, many: str) -> str:
    if n % 10 == 1 and n % 100 != 11:
        return one
    if 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14:
        return few
    return many


def composition(
    members: list[tuple[LookItem, WardrobeItem]],
    shop_role: str | None,
    shop_group: str | None,
) -> str:
    """Подпись полосы «Что на тебе ›» (README §19 п. 4): рост Шкафа виден на первом экране —
    «из отмеченного · своих пока нет» → «1 твоя · 2 из отмеченного» →
    «3 твои · не хватает обуви»."""
    own = sum(1 for _li, wi in members if wi.source_type == WardrobeSourceType.OWN)
    other = len(members) - own
    # Подпись делит полосу с четырьмя миниатюрами: ~20 знаков в строке, две строки. Длиннее —
    # обрезалась до «4 вещи из отмеченно…» (19.10), поэтому коротко, как на холсте.
    missing = _MISSING_WORD.get(shop_group or "") if shop_role == "missing" else None
    if own == 0:
        return f"из отмеченного · {f'не хватает {missing}' if missing else 'своих пока нет'}"
    mine = f"{own} {_plural(own, 'твоя', 'твои', 'твоих')}"
    if other:
        return f"{mine} · {other} из отмеченного"
    text = mine
    if missing:
        text += f" · не хватает {missing}"
    elif shop_role == "to_look" and shop_group in _TO_LOOK_NOUN:
        text += f" · к образу: {_TO_LOOK_NOUN[shop_group]}"
    return text


#: Род слова вещи для «Твой / Твоя / Твоё / Твои». Чего нет в списках — мужской.
_FEM = frozenset(
    {"футболка", "рубашка", "юбка", "куртка", "сумка", "шапка", "пижама", "домашняя обувь"}
)
_NEUT = frozenset({"пальто", "платье", "худи", "украшение"})
_PLUR = frozenset(
    "джинсы брюки шорты легинсы кроссовки ботинки туфли босоножки перчатки очки".split()
)
_RAINY = frozenset({"rain", "drizzle", "thunderstorm"})
#: Порог «дождь будет» за окно прогноза — тот же, что у подбора (ресёрч §3).
_RAIN_MM_H = 0.2


def _word(wi: WardrobeItem) -> str | None:
    return wording.CATEGORY_SINGULAR.get(wi.category_key or "")


def _yours(word: str) -> str:
    if word in _PLUR:
        return "Твои"
    if word in _FEM:
        return "Твоя"
    if word in _NEUT:
        return "Твоё"
    return "Твой"


def _weather_head(snap: WeatherSnapshot) -> str:
    """«Дождь и +8», «Снег и −3», «Сухо и +4». Дождь — и когда он только обещан на окно: человек
    решает на весь день, и «сухо» при ливне в 15:00 было бы неправдой (как у подбора)."""
    cond = (snap.condition or "").lower()
    if cond == "snow":
        sky = "Снег"
    elif cond in _RAINY or snap.precip_max_mm_h >= _RAIN_MM_H:
        sky = "Дождь"
    else:
        sky = "Сухо"
    t = round(snap.temp_c)
    return f"{sky} и {'+' if t > 0 else '−' if t < 0 else ''}{abs(t)}"


def _source_line(members: list[tuple[LookItem, WardrobeItem]]) -> str | None:
    """Откуда вещи: рост Шкафа словами (холст `TodayDay2`, `TodayFirstItem`). Всё своё — молчим.
    Всё из отмеченного — тоже молчим (владелец 23.10: «Собрано из того, что ты отметила» убрать —
    под составом образа это и так сказано: «Это вещи из магазинов, которые ты отметила»)."""
    own = [wi for _li, wi in members if wi.source_type == WardrobeSourceType.OWN]
    if not own:
        return None
    if len(own) == len(members):
        return None
    words = [w for w in (_word(wi) for wi in own) if w]
    if len(own) == 1:
        lead = f"{_yours(words[0])} {words[0]}" if words else "Твоя вещь"
        return f"{lead}, остальное из отмеченного."
    if len(own) == 2 and len(words) == 2:
        return f"Твои {words[0]} и {words[1]}, остальное из отмеченного."
    return "Твои вещи и немного из отмеченного."


#: Порядок слов в составе: верхний слой, верх, платье, низ, обувь, остальное.
_DRESS_ORDER = ("OUTERWEAR", "TOPS", "DRESSES", "BOTTOMS", "FOOTWEAR", "BAGS", "ACCESSORIES")


def dressed(
    members: list[tuple[LookItem, WardrobeItem]],
) -> list[tuple[LookItem, WardrobeItem]]:
    """Вещи образа сверху вниз, как одеваются (холст `TodayScroll`: пальто, свитер, джинсы): в
    этом порядке их видят сетка, полоса и «В образе». Сортировка устойчивая."""
    order = {g: i for i, g in enumerate(_DRESS_ORDER)}
    return sorted(members, key=lambda m: order.get(m[1].group_key or "", len(order)))


def items_line(members: list[tuple[LookItem, WardrobeItem]]) -> str | None:
    """Состав словами для 9д (холст `TodayLoading`): «Пальто, свитер и джинсы» — сверху вниз,
    как одеваются. Вещи без слова пропускаем; ни одного слова — `None`, и экран молчит о составе."""
    words = list(dict.fromkeys(w for _li, wi in dressed(members) if (w := _word(wi))))
    if not words:
        return None
    text = words[0] if len(words) == 1 else f"{', '.join(words[:-1])} и {words[-1]}"
    return text[0].upper() + text[1:]


def why_line(
    members: list[tuple[LookItem, WardrobeItem]],
    snap: WeatherSnapshot | None,
    *,
    has_city: bool,
) -> str | None:
    """Строка «почему так» под заголовком (спека 08 §5.1, холст `TodayDay2`): погода, что сверху
    и откуда вещи — «Дождь и +8: пальто сверху. Твои джинсы, остальное из отмеченного.»

    Мимо погоды (`weather_note`) — честно «будет прохладно / жарко» вместо совета. Без города —
    совет без погоды и «С погодой подберу точнее» (холст `TodayNoCity`). Коротко: две фразы,
    больше владелец считает простынёй (19.10)."""
    if not members:
        return None
    outer = next(
        (w for _li, wi in members if (wi.group_key or "") == "OUTERWEAR" and (w := _word(wi))),
        None,
    )
    advice = f"{outer} сверху" if outer else None
    if snap is not None:
        note = outfit_service.weather_note(
            (wi for _, wi in members), weather_score.conditions_from(snap).t_ref
        )
        head = f"{_weather_head(snap)}: {note or advice or 'можно без верхней одежды'}."
    elif advice:
        head = f"{advice[0].upper()}{advice[1:]}."
    else:
        head = None
    tail = _source_line(members) if has_city else "С погодой подберу точнее."
    return " ".join(x for x in (head, tail) if x) or None


#: П4: не чаще раза в 3 дня, не больше трёх раз (README §25.1).
PUSH_ROW_EVERY = timedelta(days=3)
PUSH_ROW_MAX = 3


def push_row(user: User, day: date, screen: str) -> bool:
    """Показать ли строку «Утренний образ пушем?»: не на первом дне (там шторка П1), не после
    «Больше не предлагать», не когда утренние уже включены, раз в 3 дня, максимум трижды."""
    if screen not in ("day", "week", "wall"):
        return False
    st = dict(user.push_ask_state or {})
    if st.get("never") or st.get("morning") or int(st.get("shown", 0)) >= PUSH_ROW_MAX:
        return False
    last = st.get("last")
    if last:
        try:
            if day - date.fromisoformat(str(last)) < PUSH_ROW_EVERY:
                return False
        except ValueError:
            return True
    return True


def note_push_row(user: User, day: date, action: str) -> None:
    st = dict(user.push_ask_state or {})
    if action == "shown":
        st["shown"] = int(st.get("shown", 0)) + 1
        st["last"] = day.isoformat()
    elif action == "dismissed":
        st["never"] = True
    elif action == "enabled":
        st["morning"] = True
    user.push_ask_state = st
