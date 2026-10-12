"""D-60: раздел «Аналитика» в CRM — moderator-only чтение поверх analytics_events + операционных
таблиц. Никакой записи; никакого обратного поиска «чей session_id» (legal-gate: псевдонимизация
обнулилась бы — деанонимизация только как отдельная ручная процедура, не фича).

Таймзона: day-бакеты здесь — Europe/Moscow (BA-gate: раздел читает один владелец в Москве
несколько раз в день, «сегодня» должно быть московским). Это СОЗНАТЕЛЬНОЕ расхождение с
liquidity_cohort_sql (UTC): метрика №1 — стабильная когорта, её бакет не трогаем.

DAU/WAU считаются по ОПЕРАЦИОННЫМ таблицам с реальным user_id (favorites/swipe_lefts/items/
chat_messages/deals, с D-183 — и решения Shop, и уходы в магазин), НЕ по session_id из анонимного
потока: session_id ротируется с 30-мин access-токеном и фрагментирует день одного юзера на
несколько псевдонимов (BA-gate).

D-183: строки с человеком (`actor_id`, `episode_id`, `client_at`) наружу не отдаются ни одной
ручкой этого модуля — путь человека будет только у супер-админа, с причиной и аудитом (волна 3).
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi import APIRouter
from sqlalchemy import CompoundSelect, and_, func, or_, select, text, true, union_all

from app.api.deps import ModeratorUser, RedisDep, SessionDep, SessionmakerDep, StorageDep
from app.core.config import get_settings
from app.models.acquisition_click import AcquisitionClick
from app.models.acquisition_spend import AcquisitionSpend
from app.models.analytics_event import AnalyticsEvent
from app.models.chat_message import ChatMessage
from app.models.deal import Deal
from app.models.enums import (
    CreditWallet,
    ItemStatus,
    PaymentStatus,
    ShopInteractionOutcome,
    ShopProductStatus,
    TryonCreditType,
)
from app.models.favorite import Favorite
from app.models.item import Item
from app.models.item_interaction import ItemInteraction
from app.models.look import Look
from app.models.look_item import LookItem
from app.models.payment import Payment
from app.models.shop import ShopOutClick, ShopProduct
from app.models.shop_interaction import ShopInteraction
from app.models.shop_out_intent import ShopOutIntent
from app.models.swipe_left import SwipeLeft
from app.models.tryon_credit import TryonCredit
from app.models.tryon_result import TryOnResult
from app.models.user import ADMIN_PHONE_PREFIX, User
from app.models.wardrobe_item import WardrobeItem
from app.schemas.admin_analytics import (
    AcquisitionRow,
    AcquisitionTermRow,
    AppVersionRow,
    AudienceOut,
    BotFunnelOut,
    BotFunnelWindow,
    DailyLookItemRow,
    DailyLookRow,
    DayCount,
    EventRow,
    FunnelsOut,
    FunnelStage,
    LiquidityRow,
    LoginCodesWindow,
    MoneyFeatureRow,
    MoneyOut,
    MoneyRatesOut,
    MoneyUserRow,
    PaidAnalyticsOut,
    PaidWallet,
    PaybackFactsOut,
    PaybackPack,
    PlatformRow,
    SummaryOut,
    TelegramConnectedOut,
    TimeseriesRow,
)
from app.services import acquisition_service, fx, money, money_tables, paid_analytics
from app.services.admin_user_service import telegram_stats
from app.services.analytics import liquidity_cohort_sql
from app.services.quota_hits import msk_today

router = APIRouter(prefix="/admin/analytics", tags=["admin-analytics"])

_TZ = "Europe/Moscow"
# P2.5: усечение среза «топ фраз». У одной кампании Директа 40 фраз с расходом > 0 и десятки
# без него — без потолка таблица становится не отчётом, а выгрузкой.
_TERMS_TOP_N = 30
# D-183: решения в ленте Shop, которые делают человека активным. Список явный, а не «все исходы
# журнала»: новый исход (например, показ) не должен молча стать действием.
_SHOP_ACTION_OUTCOMES = (
    ShopInteractionOutcome.HEART,
    ShopInteractionOutcome.SKIP,
    ShopInteractionOutcome.UNHEART,
    ShopInteractionOutcome.WARDROBE,
    ShopInteractionOutcome.SEARCH,
)


def _msk_day(col: Any) -> Any:
    return func.date(func.timezone(_TZ, col))


def _lower_type() -> Any:
    # Регистровая коллизия item_moderated:NEEDS_REVIEW/needs_review: старые строки в БД навсегда
    # в исходном регистре → любая агрегация нормализует lower() (BA-gate, фикс на чтение).
    return func.lower(AnalyticsEvent.event_type)


# ── D-86: посевная активность отделена от органической ──────────────────────────────────────
# Владелец публикует с посевных аккаунтов вещи, собранные на выездном расхламлении, и сам же
# доводит по ним сделки. Считать это вместе с настоящими пользователями — значит мерить самого
# себя: в первые дни метрика ликвидности показала бы под сотню процентов, а когда пойдут живые
# вещи, «упала» бы втрое, хотя ничего не сломалось (PM-гейт).
#
# Фильтруем по ВЛАДЕЛЬЦУ вещи и сделки, а не по признаку в самом событии. Причина важная:
# поток `analytics_events` анонимен и `user_id` в нём нет by design (D-60), а мест отправки —
# полсотни. Проп на каждом из них означал бы, что новое событие однажды забудут пометить, и
# загрязнение будет необратимым (постфактум чинить нечем). Джойн на владельца через `item_id`/
# `deal_id` не забывается никогда, потому что не требует ничего помнить.
#
# Непокрытый остаток — события без вещи и сделки (sms_*, bot_*, client:*). Для посевного
# аккаунта они физически невозможны: входа по SMS у него нет, бота нет, приложения нет.
def _organic_only() -> Any:
    seed_items = select(Item.id).join(User, User.id == Item.owner_id).where(User.is_seed.is_(True))
    seed_deals = select(Deal.id).join(User, User.id == Deal.giver_id).where(User.is_seed.is_(True))
    return and_(
        or_(AnalyticsEvent.item_id.is_(None), AnalyticsEvent.item_id.notin_(seed_items)),
        or_(AnalyticsEvent.deal_id.is_(None), AnalyticsEvent.deal_id.notin_(seed_deals)),
    )


def _not_seed_actor(col: Any, include_seed: bool) -> Any:
    """Условие «действие совершил не посевной аккаунт» для операционных таблиц.

    Отдельно от `_organic_only`, потому что там фильтр идёт через `item_id`/`deal_id` события,
    а здесь колонка с user_id есть прямо в таблице — лишний подзапрос был бы данью симметрии.
    """
    if include_seed:
        return true()
    return col.notin_(select(User.id).where(User.is_seed.is_(True)))


def _activity(include_seed: bool = False) -> CompoundSelect[tuple[int, datetime]]:
    """Union активности с реальным user_id — сырьё DAU/WAU.

    Посевные аккаунты по умолчанию исключены: иначе владелец, заливающий партию вещей, сам себе
    рисует DAU, и «сколько людей сегодня пользовалось» перестаёт значить что-либо.
    """

    def ok(col: Any) -> Any:
        return _not_seed_actor(col, include_seed)

    # Владелец-баг 2026-08-27 («числа врут»): union покрывал только ленту/сделки/чат, и юзер,
    # который каждый день возится в гардеробе, собирает образы или гоняет примерки, в DAU не
    # существовал. Добора четыре: гардероб, образы, траты примерок, принятие заявки гивером
    # (его «Договорились» — действие, а строку Deal создаёт получательница). Честная оговорка
    # остаётся: чистый браузинг без действий в DAU не виден — анонимный поток user_id не несёт.
    #
    # D-183 (определения §3 спеки аналитики v2, одни на CRM, скрипты и отчёты):
    # - Shop — действие: решения по карточкам (`shop_interactions`: сердечко, пропуск, снятие
    #   сердечка, в шкаф, поиск) и уходы в магазин (`shop_out_intents`). До этого человек,
    #   который жил только в ленте Shop — а это основная линия с 28.09, — в DAU не существовал.
    #   У намерения время огрублено до суток UTC (M-1), то есть уход между 00:00 и 03:00 МСК
    #   засчитывается предыдущему московскому дню — цена той защиты, не ошибка.
    # - Даром-решения — ещё и из `item_interactions` (90 дней): `swipe_lefts` на проде живёт 3
    #   дня, и смахивания старше просто выпадали из рядов DAU за 14 дней.
    # - Образ дня (`looks.daily_on`) — автоподбор системы, не действие человека: такие строки
    #   больше не делают его активным (раньше один показ образа дня рисовал человеку DAU).
    return union_all(
        select(Favorite.user_id.label("uid"), Favorite.created_at.label("at")).where(
            ok(Favorite.user_id)
        ),
        select(SwipeLeft.user_id, SwipeLeft.created_at).where(ok(SwipeLeft.user_id)),
        select(ItemInteraction.user_id, ItemInteraction.created_at).where(
            ok(ItemInteraction.user_id)
        ),
        select(Item.owner_id, Item.created_at).where(ok(Item.owner_id)),
        select(ChatMessage.sender_id, ChatMessage.created_at).where(
            ChatMessage.sender_id.is_not(None), ok(ChatMessage.sender_id)
        ),
        select(Deal.receiver_id, Deal.created_at).where(ok(Deal.receiver_id)),
        select(Deal.giver_id, Deal.accepted_at).where(
            Deal.accepted_at.is_not(None), ok(Deal.giver_id)
        ),
        select(WardrobeItem.user_id, WardrobeItem.created_at).where(ok(WardrobeItem.user_id)),
        select(Look.user_id, Look.created_at).where(Look.daily_on.is_(None), ok(Look.user_id)),
        select(TryonCredit.user_id, TryonCredit.created_at).where(
            TryonCredit.type == TryonCreditType.SPEND, ok(TryonCredit.user_id)
        ),
        select(ShopInteraction.user_id, ShopInteraction.created_at).where(
            ShopInteraction.outcome.in_(_SHOP_ACTION_OUTCOMES), ok(ShopInteraction.user_id)
        ),
        select(ShopOutIntent.user_id, ShopOutIntent.created_at).where(ok(ShopOutIntent.user_id)),
    )


async def _event_count(
    session: SessionDep,
    event_type: str,
    since: datetime | None,
    *,
    distinct_col: Any | None = None,
    include_seed: bool = False,
    extra_where: Any | None = None,
) -> int:
    """`extra_where` - доп. предикат по строке события (например `props->>'screen'`).

    Заведён, чтобы у стадий одной воронки не было двух путей подсчёта: срезы по props раньше
    считались отдельным запросом мимо `_organic_only()`/`include_seed`, и соседние строки одного
    ряда фильтровались по-разному (код-ревью 2026-09-07, app_entry).
    """
    agg = func.count(func.distinct(distinct_col)) if distinct_col is not None else func.count()
    where: list[Any] = [_lower_type() == event_type]
    if since is not None:  # None = окно «всего», без нижней границы (бот-воронка)
        where.append(AnalyticsEvent.created_at >= since)
    if not include_seed:
        where.append(_organic_only())
    if extra_where is not None:
        where.append(extra_where)
    v = await session.scalar(select(agg).where(*where))
    return int(v or 0)


@router.get("/summary", response_model=SummaryOut)
async def summary(
    _mod: ModeratorUser, session: SessionDep, include_seed: bool = False
) -> SummaryOut:
    """`include_seed=false` (по умолчанию) — только органика. Смотреть надо именно её:
    метрика, в которую входит собственный посев, льстит и потом пугает падением."""
    now = datetime.now(UTC)
    since_7d, since_14d = now - timedelta(days=7), now - timedelta(days=14)

    act = _activity(include_seed).subquery()
    day = func.date(func.timezone(_TZ, act.c.at))
    dau_rows = (
        await session.execute(
            select(day.label("day"), func.count(func.distinct(act.c.uid)))
            .where(act.c.at >= since_14d)
            .group_by(day)
            .order_by(day)
        )
    ).all()
    dau_by_day = {str(d): int(c) for d, c in dau_rows}
    today = str((await session.scalar(select(func.date(func.timezone(_TZ, func.now()))))) or "")
    yesterday = str(
        (
            await session.scalar(
                select(func.date(func.timezone(_TZ, func.now() - text("interval '1 day'"))))
            )
        )
        or ""
    )
    wau = await session.scalar(
        select(func.count(func.distinct(act.c.uid))).where(act.c.at >= since_7d)
    )

    # Владелец-баг 2026-08-27 («числа врут»): счёт по строкам favorites УСЫХАЛ задним числом —
    # анфаворит удаляет строку физически, и заявка «Хочу забрать» авто-удаляет её же. Карточка
    # «Свайпы·7д» при этом противоречила соседней воронке, которая берёт append-only событие
    # swipe_right. Источник сменён на события (история с D-60 есть).
    #
    # D-183: skip — тоже по событию (`swipe_left`, серверное с 12.10). Раньше считали по строкам
    # `swipe_lefts`, а таблица на проде хранит 3 дня: карточка «за 7 дней» тихо показывала три.
    # Первую неделю после выката ряд неполный (событий до выката нет) — это рост истории, а не
    # трафика. Посев отсекается так же, как у правых свайпов (`_organic_only`, по владельцу вещи).
    swipes_take = await _event_count(session, "swipe_right", since_7d, include_seed=include_seed)
    swipes_skip = await _event_count(session, "swipe_left", since_7d, include_seed=include_seed)

    liq = (
        await session.execute(
            select(
                func.count(),
                func.count()
                .filter(
                    Item.status == ItemStatus.HANDED_OVER,
                    Item.terminal_at <= Item.activated_at + text("interval '72 hours'"),
                )
                .label("done"),
            ).where(
                Item.activated_at.is_not(None),
                Item.activated_at >= since_14d,
                # Владелец-баг 2026-08-27: вещи, активированные меньше 72ч назад, ещё не имели
                # шанса дойти — с ними в знаменателе каждая свежая партия загрузок «роняла»
                # процент, хотя ничего не ломалось. Считаем только созревшую когорту.
                Item.activated_at <= now - timedelta(hours=72),
                _not_seed_actor(Item.owner_id, include_seed),
            )
        )
    ).one()
    activated, handed = int(liq[0] or 0), int(liq[1] or 0)

    return SummaryOut(
        tz=_TZ,
        dau_today=dau_by_day.get(today, 0),
        dau_yesterday=dau_by_day.get(yesterday, 0),
        wau_7d=int(wau or 0),
        dau_series=[DayCount(day=str(d), count=int(c)) for d, c in dau_rows],
        swipes_7d_take=swipes_take,
        swipes_7d_skip=swipes_skip,
        deals_7d_requested=await _event_count(
            session,
            "deal_requested",
            since_7d,
            distinct_col=AnalyticsEvent.deal_id,
            include_seed=include_seed,
        ),
        deals_7d_accepted=await _event_count(
            session,
            "deal_accepted",
            since_7d,
            distinct_col=AnalyticsEvent.deal_id,
            include_seed=include_seed,
        ),
        deals_7d_completed=await _event_count(
            session,
            "deal_completed",
            since_7d,
            distinct_col=AnalyticsEvent.deal_id,
            include_seed=include_seed,
        ),
        items_7d_uploaded=await _event_count(
            session, "item_uploaded", since_7d, include_seed=include_seed
        ),
        liquidity_14d_activated=activated,
        liquidity_14d_handed_over_72h=handed,
        liquidity_14d_pct=round(handed / activated * 100, 1) if activated else None,
    )


def _real_user_conds() -> list[Any]:
    """«Пользователь» для блока «Люди» = живой обычный аккаунт.

    Исключаются: посевные (это сам владелец, D-86), модераторы (владелец в CRM), удалённые
    (D-33) и демо-аккаунт Apple-ревью (если настроен) — иначе «всего пользователей» считает
    нас самих, и цифра врёт ровно там, где владелец хочет правду.
    """
    conds: list[Any] = [
        User.is_seed.is_(False),
        User.is_moderator.is_(False),
        User.deleted_at.is_(None),
    ]
    demo = get_settings().demo_login_phone
    if demo:
        conds.append(User.phone != demo)
    return conds


def _real_user_ids() -> Any:
    return select(User.id).where(*_real_user_conds())


@router.get("/audience", response_model=AudienceOut)
async def audience(_mod: ModeratorUser, session: SessionDep) -> AudienceOut:
    """Люди и адопция гардероба/примерки. Считается по операционным таблицам (не по анонимным
    событиям): регистрация = строка User, примерка = журнал TryonCredit / результат на Look."""
    now = datetime.now(UTC)
    since_7d, since_14d = now - timedelta(days=7), now - timedelta(days=14)
    real = _real_user_conds()
    uids = _real_user_ids()

    users_total = int(
        await session.scalar(select(func.count()).select_from(User).where(*real)) or 0
    )
    users_new_7d = int(
        await session.scalar(
            select(func.count()).select_from(User).where(*real, User.created_at >= since_7d)
        )
        or 0
    )
    day = _msk_day(User.created_at)
    series_rows = (
        await session.execute(
            select(day.label("day"), func.count())
            .where(*real, User.created_at >= since_14d)
            .group_by(day)
            .order_by(day)
        )
    ).all()
    today = str((await session.scalar(select(func.date(func.timezone(_TZ, func.now()))))) or "")
    series = [DayCount(day=str(d), count=int(c)) for d, c in series_rows]
    users_new_today = next((r.count for r in series if r.day == today), 0)

    # Примерка вещи: журнал кредитов. Итог = SPEND − SPEND_REVERT (ревертнутая примерка не
    # состоялась: fashn упал, единицу вернули). Пользователи — по факту хотя бы одного SPEND.
    tc = TryonCredit
    spend_users, spends = (
        await session.execute(
            select(func.count(func.distinct(tc.user_id)), func.count()).where(
                tc.wallet == CreditWallet.TRYON,
                tc.type == TryonCreditType.SPEND,
                tc.user_id.in_(uids),
            )
        )
    ).one()
    reverts = int(
        await session.scalar(
            select(func.count()).where(
                tc.wallet == CreditWallet.TRYON,
                tc.type == TryonCreditType.SPEND_REVERT,
                tc.user_id.in_(uids),
            )
        )
        or 0
    )
    paid_users = int(
        await session.scalar(
            select(func.count(func.distinct(tc.user_id))).where(
                tc.type == TryonCreditType.PURCHASE, tc.user_id.in_(uids)
            )
        )
        or 0
    )

    # Примерка образа: результат хранится на самом Look (persist всегда, и бесплатная тоже) —
    # journal здесь не нужен, а бесплатная первая примерка иначе потерялась бы.
    # D-183: образы дня (`daily_on`) — рендер автоподбора, не примерка человека; сюда не входят.
    look_tryon_users, look_tryon_total = (
        await session.execute(
            select(func.count(func.distinct(Look.user_id)), func.count()).where(
                Look.tryon_result_key.is_not(None),
                Look.daily_on.is_(None),
                Look.user_id.in_(uids),
            )
        )
    ).one()

    wardrobe_users, wardrobe_items_total = (
        await session.execute(
            select(func.count(func.distinct(WardrobeItem.user_id)), func.count()).where(
                WardrobeItem.user_id.in_(uids)
            )
        )
    ).one()
    # D-183: «собрала образ» — только свои (`daily_on IS NULL`): образ дня собирает система, и
    # с ним каждый открывший гардероб числился бы автором образов.
    look_users, looks_total = (
        await session.execute(
            select(func.count(func.distinct(Look.user_id)), func.count()).where(
                Look.daily_on.is_(None), Look.user_id.in_(uids)
            )
        )
    ).one()

    # «Откуда пришли»: регистрации по acq_* (IP-мост, окно 72ч) + клики «скачать» за 14 дней
    # по тем же UTM-связкам. Сливаются по ключу (source, medium, campaign, content), чтобы
    # владелец видел «метка → кликов → регистраций» одной строкой.
    key_cols = (User.acq_source, User.acq_medium, User.acq_campaign, User.acq_content)
    reg_rows = (
        await session.execute(
            select(
                *key_cols,
                func.count().label("total"),
                func.count().filter(User.created_at >= since_14d).label("recent"),
            )
            # «Хоть одно acq_* не пусто», а НЕ `acq_source IS NOT NULL` (code-fixes.md §0):
            # Директ размечает кампании без `utm_source`, поэтому по прежнему фильтру человек с
            # записанной кампанией одновременно выпадал из этой разбивки и попадал в
            # `users_unattributed` ниже. Критерий один на отчёт и на штамп —
            # `acquisition_service.attributed_filter`, иначе они разъедутся снова, только тише.
            .where(*real, acquisition_service.attributed_filter())
            .group_by(*key_cols)
        )
    ).all()
    ac = AcquisitionClick
    click_rows = (
        await session.execute(
            select(ac.utm_source, ac.utm_medium, ac.utm_campaign, ac.utm_content, func.count())
            .where(ac.created_at >= since_14d)
            .group_by(ac.utm_source, ac.utm_medium, ac.utm_campaign, ac.utm_content)
        )
    ).all()
    merged: dict[tuple[str | None, ...], dict[str, int]] = {}
    for src, med, camp, cont, total, recent in reg_rows:
        merged[(src, med, camp, cont)] = {
            "users_total": int(total),
            "users_14d": int(recent or 0),
            "clicks_14d": 0,
        }
    for src, med, camp, cont, clicks in click_rows:
        row = merged.setdefault(
            (src, med, camp, cont), {"users_total": 0, "users_14d": 0, "clicks_14d": 0}
        )
        row["clicks_14d"] = int(clicks)
    acquisition = sorted(
        (
            AcquisitionRow(
                source=k[0],
                medium=k[1],
                campaign=k[2],
                content=k[3],
                clicks_14d=v["clicks_14d"],
                users_total=v["users_total"],
                users_14d=v["users_14d"],
            )
            for k, v in merged.items()
        ),
        key=lambda r: (-r.users_total, -r.clicks_14d),
    )
    users_unattributed = int(
        await session.scalar(
            select(func.count())
            .select_from(User)
            .where(*real, *acquisition_service.unattributed_filter())
        )
        or 0
    )

    # P2.5: срез «топ фраз». ОТДЕЛЬНО от `acquisition[]`, а не пятым полем ключа группировки
    # (BA A1-FR-07): у одной кампании Директа десятки фраз, и с `term` в ключе таблица «откуда
    # пришли» превратилась бы в сотни строк по одной регистрации, то есть перестала бы отвечать
    # на вопрос, ради которого сделана.
    term_click_rows = (
        await session.execute(
            select(ac.utm_term, func.count())
            .where(ac.created_at >= since_14d, ac.utm_term.is_not(None))
            .group_by(ac.utm_term)
        )
    ).all()
    term_user_rows = (
        await session.execute(
            select(User.acq_term, func.count())
            .where(*real, User.acq_term.is_not(None), User.created_at >= since_14d)
            .group_by(User.acq_term)
        )
    ).all()
    terms: dict[str, list[int]] = {}
    for term, clicks in term_click_rows:
        terms[term] = [int(clicks), 0]
    for term, users in term_user_rows:
        terms.setdefault(term, [0, 0])[1] = int(users)
    acquisition_terms = [
        AcquisitionTermRow(term=t, clicks_14d=c, users_14d=u)
        # Регистрации важнее кликов: фраза, давшая человека, интереснее фразы, давшей трафик.
        for t, (c, u) in sorted(terms.items(), key=lambda kv: (-kv[1][1], -kv[1][0]))[:_TERMS_TOP_N]
    ]

    # iOS vs Android (owner 2026-08-27): по last_platform, NULL — честное «неизвестно»
    # (заполняется живыми батчами телеметрии; после выката там сперва ~все).
    platform_rows = (
        await session.execute(
            select(User.last_platform, func.count())
            .where(*real)
            .group_by(User.last_platform)
            .order_by(func.count().desc())
        )
    ).all()

    # D-161: сборка × OTA по платформам. Сортировка в Python: версию '0.1.10' строковый
    # ORDER BY поставил бы ниже '0.1.9'.
    seen_since = msk_today() - timedelta(days=6)
    version_rows = (
        await session.execute(
            select(
                User.last_platform,
                User.last_app_version,
                User.last_update_id,
                func.max(User.last_update_created_at),
                func.count(),
                func.count().filter(User.last_app_seen_on >= seen_since),
            )
            .where(*real)
            .group_by(User.last_platform, User.last_app_version, User.last_update_id)
        )
    ).all()

    def _version_order(row: Any) -> tuple[Any, ...]:
        pl, ver, _uid, created, _n, _a = row
        semver = tuple(-int(x) for x in ver.split(".")) if ver else (1,)
        # Внутри сборки свежие OTA выше, встроенный бандл (created=None) под ними.
        stamp = -created.timestamp() if created is not None else float("inf")
        return ({"android": 0, "ios": 1}.get(pl, 2), semver, stamp)

    return AudienceOut(
        users_total=users_total,
        users_new_today=users_new_today,
        users_new_7d=users_new_7d,
        users_series=series,
        tryon_item_users=int(spend_users or 0),
        tryon_item_total=max(int(spends or 0) - reverts, 0),
        tryon_look_users=int(look_tryon_users or 0),
        tryon_look_total=int(look_tryon_total or 0),
        tryon_paid_users=paid_users,
        wardrobe_users=int(wardrobe_users or 0),
        wardrobe_items_total=int(wardrobe_items_total or 0),
        look_users=int(look_users or 0),
        looks_total=int(looks_total or 0),
        acquisition=acquisition,
        acquisition_terms=acquisition_terms,
        # Честная подпись окна кликов (P2.5). `clicks_14d` считается за 14 дней, а сами клики
        # физически живут `acquisition_clicks_retention_days` (сегодня 7) — то есть колонка
        # заведомо неполная, и без этого числа владелец делит регистрации на неполный
        # знаменатель. Имя `clicks_14d` НЕ переименовано намеренно: по нему рендерится колонка
        # в CRM (`frontend-admin/src/pages/AnalyticsPage.vue`), и переименование сломало бы
        # отчёт ради подписи. Как только ретеншн поднимут (P5), число здесь вырастет само.
        clicks_window_days=min(14, get_settings().acquisition_clicks_retention_days),
        users_unattributed=users_unattributed,
        platform_breakdown=[
            PlatformRow(platform=pl, users_total=int(c)) for pl, c in platform_rows
        ],
        version_breakdown=[
            AppVersionRow(
                platform=pl,
                app_version=ver,
                update_id=uid,
                update_created_at=created,
                users_total=int(n),
                active_7d=int(a),
            )
            for pl, ver, uid, created, n, a in sorted(version_rows, key=_version_order)
        ],
    )


@router.get("/timeseries", response_model=list[TimeseriesRow])
async def timeseries(
    _mod: ModeratorUser,
    session: SessionDep,
    days: int = 14,
    event_type: str | None = None,
    include_seed: bool = False,
) -> list[TimeseriesRow]:
    days = min(max(days, 1), 90)
    since = datetime.now(UTC) - timedelta(days=days)
    day = _msk_day(AnalyticsEvent.created_at)
    where = [AnalyticsEvent.created_at >= since]
    if not include_seed:
        where.append(_organic_only())
    if event_type:
        where.append(_lower_type() == event_type.lower())
    rows = (
        await session.execute(
            select(day.label("day"), _lower_type().label("t"), func.count())
            .where(*where)
            .group_by(day, _lower_type())
            .order_by(day)
        )
    ).all()
    return [TimeseriesRow(day=str(d), event_type=t, count=int(c)) for d, t, c in rows]


@router.get("/funnels", response_model=FunnelsOut)
async def funnels(
    _mod: ModeratorUser, session: SessionDep, days: int = 14, include_seed: bool = False
) -> FunnelsOut:
    days = min(max(days, 1), 90)
    since = datetime.now(UTC) - timedelta(days=days)
    iid, did = AnalyticsEvent.item_id, AnalyticsEvent.deal_id

    async def cnt(t: str, dc: Any | None = None, extra: Any | None = None) -> int:
        return await _event_count(
            session, t, since, distinct_col=dc, include_seed=include_seed, extra_where=extra
        )

    # Знаменатель модерации — только item_uploaded (create); resubmit-попытки отдельным событием
    # (BA-gate: иначе числитель item_moderated:* > знаменателя и воронка врёт). DISTINCT item_id
    # в вердиктах гасит многопроходность (resubmit → второй вердикт того же item).
    async def stage(key: str, label: str, t: str, dc: Any | None = None) -> FunnelStage:
        return FunnelStage(key=key, label=label, count=await cnt(t, dc))

    items = [
        await stage("uploaded", "Загружено", "item_uploaded"),
        await stage("active", "Прошло модерацию", "item_moderated:active", iid),
        await stage("rejected", "Отклонено", "item_moderated:rejected", iid),
        await stage("needs_review", "Ручная очередь", "item_moderated:needs_review", iid),
    ]
    deals = [
        await stage("requested", "Хочу забрать", "deal_requested", did),
        await stage("accepted", "Договорились", "deal_accepted", did),
        await stage("completed", "Передано", "deal_completed", did),
    ]
    attrition = [
        await stage("declined", "Отклонено гивером", "deal_declined", did),
        await stage("cancelled", "Отменено/таймаут", "deal_cancelled", did),
        await stage("disputed", "Споры", "deal_disputed", did),
    ]

    # P3.5: «вход в приложение» — первый шаг, который до публичного канала (P3) не измерялся
    # ничем: между «поставила» и «ввела номер» у нас не было ни одного события, а на дешёвом
    # install-трафике теряется там больше всего.
    #
    # Уникальные `session_id`, а не строки: он равен sha256(launch_id)[:16], то есть считает
    # ЗАПУСКИ, а не события. Повторный screen_view того же экрана в том же запуске — это не
    # второй человек.
    #
    # D-183: pre-auth строки запуска, где человек вошёл по коду, связываются с ним — у них
    # `session_id` NULL, а запуск лежит в `launch_id`. Без `coalesce` воронка входа потеряла бы
    # ровно тех, кто вошёл, и показывала бы одних отвалившихся.
    launch_key = func.coalesce(AnalyticsEvent.session_id, AnalyticsEvent.launch_id)

    async def screen(key: str, label: str, name: str) -> FunnelStage:
        # Через тот же `_event_count`, что и «Открыли приложение» строкой ниже. Раньше здесь
        # стоял свой запрос, и три стадии ОДНОГО ряда считались двумя путями: у первой стоял
        # фильтр посева (`_organic_only`, `include_seed`), у двух других - нет. Ряд, у которого
        # соседние строки отвечают на разные вопросы, врёт тем убедительнее, чем ближе числа
        # (код-ревью 2026-09-07). Экран лежит в props, а не в типе события - отсюда `extra`.
        # `count(distinct session_id)` NULL'ы не считает, поэтому отдельный `is_not(None)` не
        # нужен.
        return FunnelStage(
            key=key,
            label=label,
            count=await cnt(
                "client:screen_view",
                launch_key,
                AnalyticsEvent.props["screen"].astext == name,
            ),
        )

    app_entry = [
        await stage("app_open", "Открыли приложение", "client:app_open", launch_key),
        await screen("screen_phone", "Дошли до ввода номера", "Phone"),
        await screen("screen_code", "Дошли до ввода кода", "Code"),
    ]
    return FunnelsOut(
        days=days,
        items=items,
        deals=deals,
        deals_attrition=attrition,
        app_entry=app_entry,
        # ⚠️ Ряд выше и серверные sms_sent/sms_verified ниже — ДВА РЯДА РЯДОМ, а не одна
        # воронка. Серверные события `launch_id` не несут (SMS-эндпоинты о запуске приложения
        # не знают), склеить их в когорту по человеку нечем, и деление одного на другое даст
        # красивое неверное число. Пометка едет в ответе, а не только в комментарии: читает
        # отчёт человек, а не ревьюер этого файла (BA A3-FR-11).
        app_entry_note=(
            "«Вход в приложение» и SMS — два независимых ряда, а не одна воронка: клиентские "
            "события считаются по launch_id, серверные его не несут. Делить одно на другое нельзя."
        ),
        sms_sent=await cnt("sms_sent"),
        sms_verified=await cnt("sms_verified"),
        feed_loaded=await cnt("feed_loaded"),
        swipe_right=await cnt("swipe_right"),
    )


_NUDGE_OUTCOMES = [
    ("sent", "Доставлено"),
    ("send_error", "Ошибка отправки"),
    ("daily_cap", "Дневной кап"),
    ("cassa_off", "Касса выключена"),
    ("not_linked", "Бот не подключен"),
    ("consent_off", "Уведомления выключены"),
    ("bot_disabled", "Бот выключен глобально"),
]
_CODE_STAGES = [
    ("issued", "Тикет выдан", "tg_ticket_issued"),
    ("opened", "Открыли бота", "tg_bot_opened"),
    ("delivered", "Код доставлен", "tg_code_delivered"),
]
_CODE_ATTRITION = [
    ("expired", "Тикет истёк", "tg_ticket_expired"),
    ("phone_mismatch", "Чужой номер", "tg_phone_mismatch"),
    ("contact_spoofed", "Подделка контакта", "tg_contact_spoofed"),
    ("code_expired", "Код истёк", "tg_code_expired"),
]


async def _nudge_window(session: SessionDep, days: int | None) -> BotFunnelWindow:
    since = datetime.now(UTC) - timedelta(days=days) if days is not None else None
    stages = [
        FunnelStage(key=k, label=lbl, count=await _event_count(session, f"bot_nudge:{k}", since))
        for k, lbl in _NUDGE_OUTCOMES
    ]
    delivered = next(st.count for st in stages if st.key == "sent")
    return BotFunnelWindow(
        days=days,
        attempts_total=sum(st.count for st in stages),
        by_outcome=stages,
        delivered_total=delivered,
    )


async def _codes_window(session: SessionDep, days: int | None) -> LoginCodesWindow:
    since = datetime.now(UTC) - timedelta(days=days) if days is not None else None

    async def rows(spec: list[tuple[str, str, str]]) -> list[FunnelStage]:
        return [
            FunnelStage(key=k, label=lbl, count=await _event_count(session, t, since))
            for k, lbl, t in spec
        ]

    return LoginCodesWindow(
        days=days, stages=await rows(_CODE_STAGES), attrition=await rows(_CODE_ATTRITION)
    )


@router.get("/bot", response_model=BotFunnelOut)
async def bot_funnel(_mod: ModeratorUser, session: SessionDep, sm: SessionmakerDep) -> BotFunnelOut:
    """Бот-воронка (owner 2026-08-27): «сколько видят просьбу оплатить и почему не видят».

    Три окна одним ответом (7д/14д/всего — сравнение снапшотов, паттерн /summary), платёжные
    нуджи и коды входа — РАЗДЕЛЬНЫМИ рядами (разные знаменатели и разные инциденты, BA-гейт).
    `include_seed`-параметра нет намеренно: посевному аккаунту бот структурно недоступен
    (deps запрещают link-ручки), фильтровать нечего. День-разрез при нужде уже даёт готовый
    /timeseries?event_type=bot_nudge:<исход> — суффиксная схема событий выбрана ради этого.
    Блок connected — переиспользованный admin_user_service.telegram_stats, не вторая копия.
    """
    stats = await telegram_stats(sm)
    return BotFunnelOut(
        tz=_TZ,
        window_7d=await _nudge_window(session, 7),
        window_14d=await _nudge_window(session, 14),
        window_all=await _nudge_window(session, None),
        login_codes_7d=await _codes_window(session, 7),
        login_codes_14d=await _codes_window(session, 14),
        connected=TelegramConnectedOut(
            users_total=stats.users_total,
            active=stats.active,
            blocked=stats.blocked,
            disabled=stats.disabled,
        ),
    )


@router.get("/paid", response_model=PaidAnalyticsOut)
async def paid(_mod: ModeratorUser, session: SessionDep) -> PaidAnalyticsOut:
    """Платные функции (owner 2026-09-26): бесплатное → упёрлись → касса → оплата, по кошелькам.

    Расчёт — `services/paid_analytics.py` (там же, откуда какое число). Нуджи бота переехали
    сюда из /bot: они только про iOS (на Android вместо них касса в приложении), и рядом с
    кассой читаются честно, а в общем разделе давали «0 попыток при 216 юзерах».
    """
    wallets = await paid_analytics.paid_report(session, get_settings())
    return PaidAnalyticsOut(
        tz=_TZ,
        note=(
            "Люди считаются по журналу примерок и платежам, касса и кнопки — по анонимным "
            "событиям приложения. Это разные знаменатели: сравнивать можно порядок величин, "
            "делить одно на другое нельзя."
        ),
        wallets=[PaidWallet.model_validate(w) for w in wallets],
        bot_nudges=[await _nudge_window(session, d) for d in (7, 30, None)],
    )


@router.get("/liquidity", response_model=list[LiquidityRow])
async def liquidity(_mod: ModeratorUser, session: SessionDep) -> list[LiquidityRow]:
    """Метрика №1 как есть — тот же SQL, что владелец гонял руками (analytics.py, UTC-когорты)."""
    rows = (await session.execute(text(liquidity_cohort_sql))).all()
    return [
        LiquidityRow(
            city=r.city,
            cohort_day=str(r.cohort_day),
            items_activated=int(r.items_activated),
            handed_over_72h=int(r.handed_over_72h),
            liquidity_pct=float(r.liquidity_pct) if r.liquidity_pct is not None else None,
        )
        for r in rows
    ]


@router.get("/events", response_model=list[EventRow])
async def events(
    _mod: ModeratorUser,
    session: SessionDep,
    page: int = 1,
    limit: int = 20,
    event_type: str | None = None,
) -> list[EventRow]:
    limit = min(max(limit, 1), 100)
    offset = max(page - 1, 0) * limit
    where = []
    if event_type:
        where.append(_lower_type() == event_type.lower())
    rows = (
        await session.execute(
            select(AnalyticsEvent)
            .where(*where)
            .order_by(AnalyticsEvent.created_at.desc(), AnalyticsEvent.id.desc())
            .offset(offset)
            .limit(limit)
        )
    ).scalars()
    return [
        EventRow(
            id=e.id,
            created_at=e.created_at,
            event_type=e.event_type.lower(),
            session_id=e.session_id,
            item_id=e.item_id,
            deal_id=e.deal_id,
            props=e.props,
        )
        for e in rows
    ]


@router.get("/daily-looks", response_model=list[DailyLookRow])
async def daily_looks(
    _mod: ModeratorUser,
    session: SessionDep,
    storage: StorageDep,
    days: int = 14,
    page: int = 1,
    limit: int = 30,
    seed: bool = False,
) -> list[DailyLookRow]:
    """Образы дня с подписью, которую ПРОЧИТАЛ человек (owner 2026-09-04).

    Экран заводился под конкретный разбор: владелец смотрит кадр, говорит «тут не по погоде», и по
    строке под ним должно быть видно, что пошло не так. Поэтому здесь ничего не пересчитывается по
    сегодняшней погоде — всё берётся из снимка `looks.shown_as`, снятого в момент показа. Снимка
    нет (образ до миграции или ни разу не открытый) — поля пустые, и так и надо показывать: пустота
    честнее правдоподобного пересчёта, который человек никогда не видел.

    Посевные аккаунты по умолчанию вычтены: их выдачу разбирать незачем, а ленту она забивает.
    """
    limit = min(max(limit, 1), 100)
    offset = max(page - 1, 0) * limit
    # Потолок как у соседних ручек: `days=10**9` иначе ронял timedelta в OverflowError → 500.
    days = min(max(days, 1), 365)
    since = datetime.now(UTC).date() - timedelta(days=days)

    where = [Look.daily_on.is_not(None), Look.daily_on >= since]
    if not seed:
        where.append(User.is_seed.is_(False))
    rows = (
        await session.execute(
            select(Look, User)
            .join(User, User.id == Look.user_id)
            .where(*where)
            .order_by(Look.daily_on.desc(), Look.id.desc())
            .offset(offset)
            .limit(limit)
        )
    ).all()
    if not rows:
        return []

    ids = [lk.id for lk, _ in rows]
    members: dict[int, list[tuple[str, WardrobeItem]]] = {}
    for look_id, slot, wi in (
        await session.execute(
            select(LookItem.look_id, LookItem.slot, WardrobeItem)
            .join(WardrobeItem, WardrobeItem.id == LookItem.wardrobe_item_id)
            .where(LookItem.look_id.in_(ids))
            .order_by(LookItem.look_id, LookItem.slot)
        )
    ).all():
        members.setdefault(look_id, []).append((str(slot), wi))
    # Копия образа в лукбуке = человек оставил его себе. Самый сильный сигнал «попали».
    saved = {
        int(x)
        for x in (
            await session.scalars(select(Look.src_look_id).where(Look.src_look_id.in_(ids)))
        ).all()
        if x is not None
    }

    out: list[DailyLookRow] = []
    for lk, u in rows:
        shown: dict[str, Any] = lk.shown_as or {}
        scores: dict[str, Any] = shown.get("scores") or {}
        # Кадр примерки отдаём ТОЛЬКО если он нарисован на готовой фигуре — это наш сток из
        # публичного бакета, а не изображение человека. На своём фото композит — «повышенно-
        # чувствительная категория» по pd-consent.md (Цель 7), и там же обещано: «результат
        # доступен только самому пользователю». В CRM такой кадр не показываем; разбор «не по
        # погоде» держится на подписи, баллах и составе (security review 2026-09-04, HIGH-2).
        #
        # Источник правды — `rendered_on_preset`, записанный воркером в момент рендера. Судить по
        # ТЕКУЩЕЙ фигуре человека нельзя, и опасен ровно один дрейф: рендер на своём фото → потом
        # переход на сток → по текущей фигуре кадр выглядел бы стоковым и ПОКАЗАЛСЯ БЫ, хотя
        # нарисован на его теле (кадры переживают смену фигуры, D-123). Обратный дрейф лишь
        # пере-скрывает. Для легаси-строк без записи правды нет, и угадывать по текущей фигуре
        # нельзя — пресетный ключ сейчас не исключает своего фото тогда (ревью 2026-09-04, N8).
        # Единственный безопасный случай — человек фигуру НИКОГДА не выбирал (`tryon_model_key`
        # пуст): рендер по умолчанию идёт на пресете M (`tryon_model.resolve_or_default`), своего
        # фото у него не было. Остальные легаси-кадры прячем; окно короткое — строки образов дня
        # живут ≤ 14 дней, дальше у всех стоит отметка.
        if lk.rendered_on_preset is not None:
            own_photo = not lk.rendered_on_preset
        else:
            own_photo = u.tryon_model_key is not None
        frame_url = (
            storage.url(lk.tryon_result_key) if lk.tryon_result_key and not own_photo else None
        )
        out.append(
            DailyLookRow(
                id=lk.id,
                daily_on=str(lk.daily_on),
                created_at=lk.created_at,
                user_id=u.id,
                user_name=u.name,
                city=u.city,
                frame_url=frame_url,
                frame_hidden=bool(lk.tryon_result_key) and own_photo,
                shown_at=lk.shown_at,
                caption=shown.get("caption"),
                off_weather_line=shown.get("off_weather_line"),
                badge_tone=shown.get("badge_tone"),
                temp_c=shown.get("temp_c"),
                feels_like_c=shown.get("feels_like_c"),
                condition=shown.get("condition"),
                t_ref=shown.get("t_ref"),
                off_weather=lk.off_weather,
                hidden_at=lk.hidden_at,
                saved=lk.id in saved,
                tryon_failed_slot=lk.tryon_failed_slot,
                items=[
                    DailyLookItemRow(
                        wardrobe_item_id=wi.id,
                        slot=slot,
                        title=wi.title,
                        group_key=wi.group_key,
                        category_key=wi.category_key,
                        warmth=wi.warmth.value if wi.warmth else None,
                        source_type=wi.source_type.value,
                        photo_url=storage.url(wi.cutout_photo_key or wi.original_photo_key),
                        score=scores.get(str(wi.id)),
                    )
                    for slot, wi in members.get(lk.id, [])
                ],
            )
        )
    return out


@router.get("/money", response_model=MoneyOut)
async def money_report(
    _mod: ModeratorUser,
    session: SessionDep,
    redis: RedisDep,
    page: int = 1,
    limit: int = 50,
    seed: bool = False,
    days: int = 30,
    exclude_phones: str = "",
) -> MoneyOut:
    """D-136: во что нам обходится пользователь — обязательное, переменное и уже потраченное.

    Суммы и медиана считаются по ВСЕЙ базе, а не по странице: «overall» обязан означать одно и то
    же на первой странице и на третьей. Пагинация режет только таблицу людей, отсортированную по
    убыванию потраченного — вопрос «на кого уходят деньги» читается с первой строки.

    Ставки приезжают вместе с числами (`rates`) и печатаются на странице. Отчёт о деньгах, в
    котором нельзя проверить, по какому курсу и по какому прайсу он собран, бесполезен: спорить
    с ним нечем, а верить ему нельзя.

    `exclude_phones` — префиксы номеров НАШИХ аккаунтов (через запятую или пробел, `+7999`
    вырезает диапазон целиком). Они выбрасываются ДО всех сумм: смысл фильтра в том, чтобы итог
    был «без нашего учёта», а не в том, чтобы спрятать строки, оставив их в общей цифре.
    `days` управляет ТОЛЬКО колонкой сделок — деньги в отчёте накопительные, и подмешивать в них
    окно значило бы отвечать на вопрос, которого никто не задавал.
    """
    limit = min(max(limit, 1), 200)
    page = max(page, 1)
    days = min(max(days, 1), 365)
    s = get_settings()
    rate = await fx.usd_rub(redis, s)
    rep = await money.report(
        session,
        s,
        rate,
        include_seed=seed,
        days=days,
        exclude_phones=money.phone_prefixes(exclude_phones),
        # D-138 (draft): «Постоянные» — из таблицы `fixed_costs`; None (пусто) → фолбэк на env.
        infra_monthly_rub=await money_tables.fixed_costs_monthly_total(session),
    )
    start = (page - 1) * limit
    return MoneyOut(
        rates=MoneyRatesOut(
            usd_rub=rep.rates.usd_rub,
            usd_rub_source=rep.rates.usd_rub_source,
            usd_rub_at=rep.rates.usd_rub_at,
            usd_rub_markup_pct=rep.rates.usd_rub_markup_pct,
            sms_rub=rep.rates.sms_rub,
            fashn_call_rub=rep.rates.fashn_call_rub,
            neuro_pass_rub_est=rep.rates.neuro_pass_rub_est,
            infra_monthly_rub=rep.rates.infra_monthly_rub,
        ),
        users_total=rep.users_total,
        page=page,
        limit=limit,
        spend_total_rub=rep.spend_total_rub,
        mandatory_total_rub=rep.mandatory_total_rub,
        neuro_total_rub=rep.neuro_total_rub,
        fashn_total_rub=rep.fashn_total_rub,
        revenue_total_rub=rep.revenue_total_rub,
        net_total_rub=rep.net_total_rub,
        neuro_exact_share=rep.neuro_exact_share,
        deals_period=rep.deals_period,
        deals_total=rep.deals_total,
        days=rep.days,
        cost_per_deal_rub=rep.cost_per_deal_rub,
        excluded_by_phone=rep.excluded_by_phone,
        features=[MoneyFeatureRow(**vars(f)) for f in rep.features],
        max_per_user_lifetime_rub=rep.max_per_user_lifetime_rub,
        max_per_user_daily_rub=rep.max_per_user_daily_rub,
        infra_monthly_rub=rep.infra_monthly_rub,
        infra_per_active_user_rub=rep.infra_per_active_user_rub,
        active_users_30d=rep.active_users_30d,
        avg_per_user_rub=rep.avg_per_user_rub,
        median_per_user_rub=rep.median_per_user_rub,
        rows=[
            MoneyUserRow(
                user_id=x.user_id,
                name=x.name,
                city=x.city,
                created_at=x.created_at,
                is_seed=x.is_seed,
                deleted=x.deleted,
                sms_count=x.sms_count,
                items=x.items,
                neuro_passes=x.neuro_passes,
                tryons=x.tryons,
                look_calls=x.look_calls,
                packshots=x.packshots,
                deals_period=x.deals_period,
                mandatory_rub=x.mandatory_rub,
                neuro_rub=x.neuro_rub,
                fashn_rub=x.fashn_rub,
                total_rub=x.total_rub,
                revenue_rub=x.revenue_rub,
                net_rub=x.net_rub,
                neuro_exact=x.neuro_exact,
            )
            for x in rep.rows[start : start + limit]
        ],
    )


@router.get("/payback", response_model=PaybackFactsOut)
async def payback_facts(
    _mod: ModeratorUser, session: SessionDep, redis: RedisDep, days: int = 30
) -> PaybackFactsOut:
    """Вкладка «Окупаемость» (owner 2026-10-02): факт за окно, от которого считается сценарий.

    Сценарий (сколько купят примерок, сколько магазин платит за покупку) считает CRM: это
    допущения владельца, а не данные. Здесь — только то, что уже случилось, чтобы стартовые
    значения калькулятора были нашими, а не придуманными.
    """
    days = min(max(days, 7), 365)
    s = get_settings()
    since = datetime.now(UTC) - timedelta(days=days)
    since_day = msk_today() - timedelta(days=days)
    people = and_(
        User.is_seed.is_(False),
        User.deleted_at.is_(None),
        User.phone.not_like(f"{ADMIN_PHONE_PREFIX}%"),
    )

    async def scalar(q: Any) -> Any:
        return (await session.execute(q)).scalar()

    mau = await scalar(
        select(func.count()).select_from(User).where(people, User.last_app_seen_on >= since_day)
    )
    new_users = await scalar(
        select(func.count()).select_from(User).where(people, User.created_at >= since)
    )
    clicks, sessions = (
        await session.execute(
            select(func.count(), func.count(func.distinct(ShopOutClick.subid))).where(
                ShopOutClick.created_at >= since
            )
        )
    ).one()
    median_price = await scalar(
        select(func.percentile_cont(0.5).within_group(ShopProduct.price)).where(
            ShopProduct.status == ShopProductStatus.ACTIVE
        )
    )

    async def paid(prefix: str) -> tuple[int, int]:
        payers, kop = (
            await session.execute(
                select(
                    func.count(func.distinct(Payment.user_id)),
                    func.coalesce(func.sum(Payment.amount_rub * 100 - Payment.refunded_kop), 0),
                ).where(
                    Payment.status == PaymentStatus.SUCCEEDED,
                    Payment.created_at >= since,
                    Payment.product_key.like(f"{prefix}%"),
                )
            )
        ).one()
        return int(payers or 0), round(int(kop or 0) / 100)

    tryon_payers, tryon_rub = await paid("tryon_")
    look_payers, look_rub = await paid("look_")
    rendered = and_(Look.tryon_result_key.is_not(None), Look.updated_at >= since)
    looks_rendered = await scalar(select(func.count()).select_from(Look).where(rendered))
    look_calls = await scalar(
        select(func.count(LookItem.id)).join(Look, LookItem.look_id == Look.id).where(rendered)
    )
    tryons = await scalar(
        select(func.count()).select_from(TryOnResult).where(TryOnResult.created_at >= since)
    )
    items = await scalar(select(func.count()).select_from(Item).where(Item.created_at >= since))
    ads = await scalar(
        select(func.coalesce(func.sum(AcquisitionSpend.money_rub), 0)).where(
            AcquisitionSpend.spent_on >= since_day
        )
    )
    r = money.rates(
        s,
        await fx.usd_rub(redis, s),
        infra_monthly_rub=await money_tables.fixed_costs_monthly_total(session),
    )
    variable = (
        r.sms_rub * int(new_users or 0)
        + r.neuro_pass_rub_est * int(items or 0)
        + r.fashn_call_rub * (int(tryons or 0) + int(look_calls or 0))
    )
    return PaybackFactsOut(
        days=days,
        mau=int(mau or 0),
        new_users=int(new_users or 0),
        shop_out_clicks=int(clicks or 0),
        shop_click_sessions=int(sessions or 0),
        shop_price_median_rub=round(median_price) if median_price is not None else None,
        tryon_payers=tryon_payers,
        tryon_payments_rub=tryon_rub,
        look_payers=look_payers,
        look_payments_rub=look_rub,
        tryons=int(tryons or 0),
        looks_rendered=int(looks_rendered or 0),
        look_fashn_calls=int(look_calls or 0),
        items_uploaded=int(items or 0),
        variable_spend_rub=round(variable, 2),
        infra_monthly_rub=r.infra_monthly_rub,
        ads_spend_rub=int(ads or 0),
        fashn_call_rub=r.fashn_call_rub,
        sms_rub=r.sms_rub,
        neuro_pass_rub_est=r.neuro_pass_rub_est,
        tryon_packs=[
            PaybackPack(key=k, credits=p["credits"], price_rub=p["price_rub"])
            for k, p in s.billing_products.items()
            if k.startswith("tryon_")
        ],
        look_packs=[
            PaybackPack(key=k, credits=p["credits"], price_rub=p["price_rub"])
            for k, p in s.billing_products.items()
            if k.startswith("look_")
        ],
    )
