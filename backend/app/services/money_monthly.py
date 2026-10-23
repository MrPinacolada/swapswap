"""D-138 (draft): помесячная сетка «Фичи» и «Сводка» раздела «Деньги» в CRM.

Воспроизводит листы «Фичи» и «Сводка» из `swap_dengi.xlsx` (дамп — BA-гейт 02 §1), только
считает всё сама: в Excel владелец вписывал число вызовов и активных за месяц руками, здесь они
идут из боевых таблиц и журнала `feature_usage`.

ТРИ ПРАВИЛА, КОТОРЫЕ ЗДЕСЬ ВАЖНЕЕ ФОРМУЛ:

1. **Месяц — календарный по Москве** (BA 02 §0/§2.1). Время в БД UTC, границы месяца — MSK-полночь,
   переведённая в UTC. `created_at = 2026-08-31T21:30Z` — это уже сентябрь.
2. **«Последний месяц» = последний ЗАВЕРШЁННЫЙ** (BA правка №1). Текущий всегда технически
   «заполнен» (хоть нулём), и показ его как последнего занижал бы цифры первые дни каждого
   месяца. Текущий — по явному выбору, с пометкой `partial`.
3. **`null` ≠ 0.** Месяц до инструментовки фичи (`no_data_before`) — `null`, а не ноль: «мы не
   считали» и «было ноль» — разные новости. Деление на ноль — тоже `null` (Excel `IF(x>0,…,"")`).

Активные за месяц (`_active_in_month`) — общее правило `services/activity.py` (D-183, шаг 3а):
те же действия (Shop, Даром, гардероб, свои образы, примерки; без автоподбора образа дня) и те же
люди (без посевных, учёток CRM, модераторов, номеров команды и демо-аккаунта), что у «активных»
везде в CRM, но окно — календарный месяц по Москве, а не скользящие 30 дней: «за 30 дней» и «за
месяц» по построению разойдутся, и рядом без разных подписей их показывать нельзя (BA 02 §2.1).

Расход по фичам считается шире: `_excluded_users` выкидывает только учётки CRM и посев. Вызовы
модератора с личным номером или номера команды — настоящие деньги (ревью 14 W-1), и из расхода
они не пропадают, хотя активными не считаются.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import ColumnElement, Select, case, distinct, exists, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import FASHN_VIDEO_CREDITS, Settings
from app.core.errors import AppError
from app.models.analytics_event import AnalyticsEvent
from app.models.enums import WardrobeSourceType
from app.models.feature_quota_hit import FeatureQuotaHit
from app.models.feature_usage import FeatureUsage
from app.models.item import Item
from app.models.tryon_result import TryOnResult
from app.models.user import ADMIN_PHONE_PREFIX, User
from app.models.wardrobe_item import WardrobeItem
from app.schemas.admin_money import ChannelTotals
from app.services import activity, fashn_credits, money, money_tables
from app.services.fx import FxRate

TZ = "Europe/Moscow"
MSK = ZoneInfo(TZ)

#: С какой даты живёт инструментовка этого файла: события `vision_detect`, журнал `feature_usage`
#: (образы, показы) и `feature_quota_hits`. ГРАНИЦА — ДЕНЬ, не месяц: строки раньше неё берутся из
#: боевых таблиц/событий, начиная с неё — из журнала, и внутри одного месяца оба источника
#: складываются (`_merge`). Месяцы до неё: там, где вызов оставляет строку в боевой таблице, — по
#: ней (пэкшот, примерка) или по событию прогона (цепочка образа) или оценка по косвенным строкам
#: (детект); где следа нет («упёрлись» людьми) — `null`. Образ дня до границы — по журналу же:
#: миграция `d5e6f7a8b9c0` восстановила его строки из живых образов дня (амендмент D-138), и
#: «Примерка образа» за те же месяцы считается за вычетом этих строк, чтобы вызов не лёг в обе.
#: Месяц, в который граница попадает не первым числом, — смешанный: фронт помечает его «≈»
#: (`estimate_before`), иначе «0» за дни до включения читался бы как «было ноль» (QA F-2).
USAGE_SINCE = date(2026, 9, 8)
#: `wardrobe_items.bg_packshot` пишется с D-136; до того пэкшоты не помечались.
WARDROBE_SINCE = date(2026, 9, 7)
#: Товары магазинов попадают в шкаф с 22.09 (и платный пэкшот на них — с того же дня). До этой
#: даты разрез «из них товары магазинов» — прочерк, а не ноль: фичи не было, считать было нечего.
SHOP_WARDROBE_SINCE = date(2026, 9, 22)
#: `POST /vision/detect` существует с бэка альфы D-67 (2026-07-22). Раньше вызовов не было —
#: ноль за те месяцы честный («не было»), а не «не считали». Оценка детекта до `USAGE_SINCE`
#: строится по строкам, созданным не раньше этой даты.
DETECT_SINCE = date(2026, 7, 22)
#: События `tryon_no_credits` / `look_tryon_no_credits` (402 при пустом кошельке, D-55) — первое в
#: базе 2026-08-16; до августа месяцы «упёрлись» по событиям — прочерк, не ноль.
NO_CREDITS_EVENTS_SINCE = date(2026, 8, 16)

#: Прогноз «при росте активных» (Сводка!C27:C30).
FORECAST_KS = (2, 5, 10, 50)
#: Потолок окна сетки — год с запасом; больше на экран не влезает, а запросов — по одному на
#: месяц для активных.
MAX_MONTHS = 24
#: Границы года в `?month=` — за ними арифметика дат падает (см. `parse_month`).
MIN_YEAR, MAX_YEAR = 1970, 2100
#: «Срок жизни» дальше ста лет — уже не про сроки: `runway_until` не считаем, иначе
#: `date(13930, …)` → ValueError → 500 на всей Сводке (ревью 14 W-3).
RUNWAY_MONTHS_CAP = 1200
#: Тот же потолок разбора вещей, что у `money.report()`.
_MAX_ROWS = 200_000

FEATURE_KEYS = (
    "item_upload",
    "wardrobe_add",
    "detect",
    "tryon_feed",
    "tryon_look",
    "daily_look",
    "onboarding_look",
    "onboarding_video",
    "body_check",
    "stylist",
    "mood",
    "login_code",
    "autopost_packshot",
    "autopost_stylist",
    "autopost_gpt_image",
)

#: Строки сетки, которых нет в прайс-листе на человека (`money.features()`): расход сервиса без
#: пользователя. Пэкшоты автопостинга (§12.1 спеки tg-autopost) — fashn по кнопке модератора в
#: CRM; стилист автопостинга (§13.5) — вызов Opus из крона образа дня; картинки GPT (§16.2) —
#: OpenAI по кнопке или крону. У человека ни квоты, ни потолка; поэтому в прайс-лист (и в
#: «потолок на юзера», и в прогноз «×10») не идут.
SERVICE_FEATURE_TITLES: dict[str, str] = {
    "autopost_packshot": "Пэкшоты автопостинга",
    "autopost_stylist": "Стилист автопостинга",
    "autopost_gpt_image": "Картинки GPT автопостинга",
}
#: Журнал пэкшотов автопостинга пишется с выката §12 (07.10.2026); стилиста — с §13, тот же день;
#: картинок GPT — с §16 (08.10.2026).
AUTOPOST_PACKSHOT_SINCE = date(2026, 10, 7)
AUTOPOST_STYLIST_SINCE = date(2026, 10, 7)
AUTOPOST_GPT_IMAGE_SINCE = date(2026, 10, 8)
#: SWAP 2.0, волна 1: образ входа и проверка фото пишутся в журнал со сборки волны 1.
ONBOARDING2_SINCE = date(2026, 10, 19)
#: Волна 4: Нить пишет вызовы в журнал со сборки волны 4.
NIT_SINCE = date(2026, 10, 22)
#: Волна 5: коллаж мудборда пишет вызовы в журнал со сборки волны 5.
MOOD_SINCE = date(2026, 10, 22)
#: Вызовы сборки коллажа в журнале — рубли по их `cost_usd_micro`; сборки — `mood_build`.
_MOOD_COST = ("mood_prompt", "mood_gen", "mood_check")
#: Вызовы Нити в журнале: фото — по ставкам глубокой модели, остальное — быстрой.
_NIT_FAST = ("stylist_route", "stylist_write", "stylist_memory")
_NIT_DEEP = ("stylist_photo",)

#: Маппинг `feature_quota_hits.feature` → строка листа. У «Примерки образа» два источника:
#: дневной кап (429) и пустой кошелёк (402) — в сетке сумма. У кода входа квота по номеру ДО
#: входа — человека нет, не считается (прочерк).
QUOTA_SOURCES: dict[str, tuple[str, ...]] = {
    "item_upload": ("item_upload",),
    # D-142: у фичи «Вещь в гардероб» ДВА источника отказа — свои кадры и импорт из ленты
    # (прецедент двух источников — tryon_look). Лист остаётся одной строкой.
    # 22.09: третий источник — товар магазина в шкаф до покупки. Он в ту же строку: для листа это
    # по-прежнему «вещь в гардероб», а разложить по источникам умеет сам журнал.
    "wardrobe_add": ("wardrobe_add", "wardrobe_add_feed", "wardrobe_add_shop"),
    "detect": ("detect",),
    "tryon_feed": ("tryon_feed",),
    "tryon_look": ("tryon_look_day", "tryon_look_credits"),
    "daily_look": ("daily_look",),
}

#: Разрезы ВНУТРИ строки фичи: {ключ фичи: (ключ журнала, заголовок, с какой даты есть данные)}.
#: Разрез — ЧАСТЬ строки, а не восьмая фича: в `totals` он не входит, иначе один и тот же пэкшот
#: лёг бы в месячный расход дважды. Отдельная строка «Фичей» ему не годится и по смыслу — потолки,
#: «упёрлись» и прогноз у неё общие с «Вещь в гардероб».
FEATURE_SUBS: dict[str, tuple[str, str, date]] = {
    # Владелец 22.09: каталог чужой, и «сколько мы платим за товары магазинов» — это другой
    # вопрос, чем «сколько платим за вещи людей». Одним числом они не читаются.
    "wardrobe_add": ("wardrobe_add_shop", "из них товары магазинов", SHOP_WARDROBE_SINCE),
}

#: До `USAGE_SINCE` у «упёрлись» людей нет (журнал `feature_quota_hits` ещё не писался), но есть
#: анонимные события 402 «кошелёк пуст». Это СОБЫТИЯ, не люди: один человек за месяц может
#: упереться десять раз. Отдаются отдельным рядом `quota_hits_events`, чтобы не выдавать разы за
#: людей. Дневной кап (429) событий не оставлял — по нему истории нет.
NO_CREDITS_EVENTS: dict[str, str] = {
    "tryon_feed": "tryon_no_credits",
    "tryon_look": "look_tryon_no_credits",
}

#: События ПРОГОНА цепочки образа (`workers/look_tryon.py`): по одному на прогон, с датой прогона
#: и числом шагов в `props`. До `USAGE_SINCE` — единственный след прогона, который не
#: перезаписывается и не чистится: строка `looks` держит только ПОСЛЕДНИЙ кадр и дату создания
#: образа, а образы дня живут 14 дней. Считать по `looks` значило класть все прогоны сентября на
#: образ, созданный в августе, и терять повторные прогоны вовсе (прод 2026-09-07: 17 вызовов
#: fashn за 1–7 сентября, в сетке — 0).
LOOK_RUN_EVENTS = ("look_tryon_succeeded", "look_tryon_partial", "look_tryon_failed")


# ── месяцы ───────────────────────────────────────────────────────────────────────────────────


def month_key(d: date) -> str:
    return d.strftime("%Y-%m")


def parse_month(key: str) -> date:
    """`YYYY-MM` → первое число; мусор → 422 (это параметр запроса)."""
    try:
        parsed = datetime.strptime(key, "%Y-%m")
    except ValueError as exc:
        raise AppError("invalid_month", "Месяц — в формате ГГГГ-ММ.", 422) from exc
    # `0001-01` → `datetime(1,1,1,MSK).astimezone(UTC)` — OverflowError, `9999-12` + месяц —
    # ValueError: оба были 500 вместо 422 (ревью 14 W-3 / security L-2). Продукта до 1970 не
    # было, после 2100 — не будет.
    if not MIN_YEAR <= parsed.year <= MAX_YEAR:
        raise AppError("invalid_month", f"Год — от {MIN_YEAR} до {MAX_YEAR}.", 422)
    return parsed.date().replace(day=1)


def add_months(first: date, n: int) -> date:
    y, m = divmod(first.month - 1 + n, 12)
    return date(first.year + y, m + 1, 1)


def msk_today(now: datetime | None = None) -> date:
    return (now or datetime.now(UTC)).astimezone(MSK).date()


def current_month(now: datetime | None = None) -> str:
    return month_key(msk_today(now))


def last_completed_month(now: datetime | None = None) -> str:
    """Последний ПОЛНОСТЬЮ завершённый календарный месяц по Москве (BA правка №1)."""
    return month_key(add_months(msk_today(now).replace(day=1), -1))


def month_bounds_utc(key: str) -> tuple[datetime, datetime]:
    """[начало месяца MSK, начало следующего MSK) в UTC — для сравнения с `created_at`."""
    first = parse_month(key)
    start = datetime(first.year, first.month, 1, tzinfo=MSK)
    nxt = add_months(first, 1)
    end = datetime(nxt.year, nxt.month, 1, tzinfo=MSK)
    return start.astimezone(UTC), end.astimezone(UTC)


def months_window(months: int, end: str) -> list[str]:
    """`months` календарных месяцев, заканчивая `end` включительно, от старого к новому."""
    months = max(1, min(months, MAX_MONTHS))
    last = parse_month(end)
    return [month_key(add_months(last, i - months + 1)) for i in range(months)]


def _msk_month(col: Any) -> Any:
    """`to_char(timezone('Europe/Moscow', col), 'YYYY-MM')` — бакет месяца по Москве."""
    return func.to_char(func.timezone(TZ, col), "YYYY-MM")


def _since_utc(day: date) -> datetime:
    return datetime(day.year, day.month, day.day, tzinfo=MSK).astimezone(UTC)


# ── кто считается ────────────────────────────────────────────────────────────────────────────


def _excluded_users(include_seed: bool) -> Select[tuple[int]]:
    """Чей РАСХОД по фичам не в счёте: учётки CRM (`admin:{login}`) — всегда (R-58); посевные —
    по флагу `seed=true`. Критерий — префикс телефона, не `is_moderator`: вызовы fashn и нейро с
    личного аккаунта владельца — настоящие деньги (ревью 14 W-1). «Активных» это не касается: их
    считает `activity` (D-183, шаг 3а, модераторы там не люди)."""
    cond: ColumnElement[bool] = User.phone.like(f"{ADMIN_PHONE_PREFIX}%")
    if not include_seed:
        cond = or_(cond, User.is_seed.is_(True))
    return select(User.id).where(cond)


async def _active_in_month(
    session: AsyncSession, start: datetime, end: datetime, *, include_seed: bool
) -> int:
    """Активные за календарный месяц [`start`, `end`) — границы из `month_bounds_utc` (полночь
    МСК 1-го числа). D-183, шаг 3а: действия и «кого считаем» — общее правило
    `services/activity.py`, своего списка источников здесь нет. Окно другое (календарный месяц,
    а не скользящие 30 дней), поэтому число и подписывается иначе (BA 02 §2.1)."""
    return await activity.active_users_between(session, start, end, with_seed=include_seed)


# ── источники по фичам ───────────────────────────────────────────────────────────────────────


async def _count_by_month(session: AsyncSession, q: Select[Any]) -> dict[str, int]:
    """Запрос вида `select(month, agg)` → {YYYY-MM: int}."""
    return {str(m): int(n or 0) for m, n in (await session.execute(q)).all()}


def _parse_at(raw: Any) -> datetime | None:
    if not isinstance(raw, str):
        return None
    try:
        dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


async def _item_upload_by_month(
    session: AsyncSession, s: Settings, fx: FxRate, *, include_seed: bool
) -> tuple[dict[str, int], dict[str, float]]:
    """Vision-проходы модерации по месяцам (`attempts[].at`, `pass != text_only`) + оценка рублей
    по кадрам. Ретрай/переотправка — отдельный оплаченный проход (D-136). Проход без `at` (старые
    строки) — по `items.created_at`. В Python, как `report()`: строк сотни, честный проход
    дешевле агрегации по JSONB."""
    rows = (
        await session.execute(
            select(Item.moderation_meta, Item.photos, Item.created_at)
            .where(Item.owner_id.notin_(_excluded_users(include_seed)))
            .limit(_MAX_ROWS)
        )
    ).all()
    calls: dict[str, int] = {}
    rub: dict[str, float] = {}
    for meta, photos, created_at in rows:
        attempts = (meta or {}).get("attempts") or []
        per_pass = money._neuro_pass_rub(len(photos or []), s, fx)
        for a in attempts:
            if not isinstance(a, dict) or a.get("pass") == "text_only":
                continue
            at = _parse_at(a.get("at")) or created_at
            key = month_key(at.astimezone(MSK))
            calls[key] = calls.get(key, 0) + 1
            rub[key] = rub.get(key, 0.0) + per_pass
    return calls, rub


def _merge(*sources: dict[str, int]) -> dict[str, int]:
    out: dict[str, int] = {}
    for src in sources:
        for k, v in src.items():
            out[k] = out.get(k, 0) + v
    return out


async def _wardrobe_add_by_month(
    session: AsyncSession, *, include_seed: bool
) -> tuple[dict[str, int], dict[str, int]]:
    """Пэкшоты: до `USAGE_SINCE` — по `wardrobe_items.bg_packshot` (приближение: вещи удаляются
    и человеком, и ретеншном, и «расход за август» худеет задним числом — ревью 14 W-4), после —
    по журналу `feature_usage`, который пишет воркер в момент оплаты кадра.

    Возвращает (всего, из них товары магазинов). Второе — только по журналу и без сложения с
    таблицами: товаров магазина в шкафу до 22.09 не существовало вовсе, а ветка по таблицам
    покрывает строки, заведённые до 08.09, — пересечься они не могут по построению.
    """
    since = _since_utc(USAGE_SINCE)
    m = _msk_month(WardrobeItem.created_at)
    tables = await _count_by_month(
        session,
        select(m, func.count())
        .where(
            WardrobeItem.bg_packshot.is_(True),
            WardrobeItem.created_at < since,
            WardrobeItem.user_id.notin_(_excluded_users(include_seed)),
        )
        .group_by(m),
    )
    own = await _usage_by_month(session, "wardrobe_add", include_seed=include_seed, since=since)
    shop = await _usage_by_month(
        session, "wardrobe_add_shop", include_seed=include_seed, since=since
    )
    return _merge(tables, own, shop), shop


async def _events_by_month(
    session: AsyncSession, event_type: str, *, since: datetime | None = None
) -> dict[str, int]:
    """События без человека (`vision_detect`, `sms_sent`) — посев/CRM тут не отфильтровать, и для
    них это честно: у посевного аккаунта ни входа по SMS, ни приложения (см. `_organic_only`)."""
    m = _msk_month(AnalyticsEvent.created_at)
    q = select(m, func.count()).where(func.lower(AnalyticsEvent.event_type) == event_type)
    if since is not None:
        q = q.where(AnalyticsEvent.created_at >= since)
    return await _count_by_month(session, q.group_by(m))


async def _detect_by_month(session: AsyncSession, *, include_seed: bool) -> dict[str, int]:
    """Автодетект по фото (D-67): до `USAGE_SINCE` событий `vision_detect` не было, и вызов
    восстанавливается по тому, что его вызывает. Мобилка зовёт `/vision/detect` ровно в двух
    местах (`AddWardrobeSheet.runDetect` — одиночный кадр своей вещи из галереи или с камеры;
    `UploadItemScreen.runDetect` — первый кадр чистой формы выкладки, не в правке), поэтому
    оценка = своих вещей гардероба (`source_type = OWN`) + выложенных вещей за месяц.

    Это ОЦЕНКА, и в обе стороны: партия из галереи (D-93) заводит вещи без детекта (завышает),
    брошенная форма после детекта строки не оставляет (занижает), удалённые строки выпадают.
    Ниже `DETECT_SINCE` эндпоинта не существовало — те строки не считаются. После границы —
    точно, по событиям."""
    since = _since_utc(USAGE_SINCE)
    floor = _since_utc(DETECT_SINCE)
    excluded = _excluded_users(include_seed)
    m_w = _msk_month(WardrobeItem.created_at)
    own = await _count_by_month(
        session,
        select(m_w, func.count())
        .where(
            WardrobeItem.source_type == WardrobeSourceType.OWN,
            WardrobeItem.created_at >= floor,
            WardrobeItem.created_at < since,
            WardrobeItem.user_id.notin_(excluded),
        )
        .group_by(m_w),
    )
    m_i = _msk_month(Item.created_at)
    feed = await _count_by_month(
        session,
        select(m_i, func.count())
        .where(
            Item.created_at >= floor,
            Item.created_at < since,
            Item.owner_id.notin_(excluded),
        )
        .group_by(m_i),
    )
    exact = await _events_by_month(session, "vision_detect", since=since)
    return _merge(own, feed, exact)


async def _tryon_feed_by_month(session: AsyncSession, *, include_seed: bool) -> dict[str, int]:
    """Примерка из ленты: до `USAGE_SINCE` — по `tryon_results` (уходят CASCADE'ом при удалении
    аккаунта), после — по журналу `feature_usage(tryon_feed)` рядом с созданием результата."""
    since = _since_utc(USAGE_SINCE)
    m = _msk_month(TryOnResult.created_at)
    tables = await _count_by_month(
        session,
        select(m, func.count())
        .where(
            TryOnResult.created_at < since,
            TryOnResult.user_id.notin_(_excluded_users(include_seed)),
        )
        .group_by(m),
    )
    exact = await _usage_by_month(session, "tryon_feed", include_seed=include_seed, since=since)
    return _merge(tables, exact)


async def _usage_by_month(
    session: AsyncSession, feature: str, *, include_seed: bool, since: datetime | None = None
) -> dict[str, int]:
    """Σ `calls` журнала по месяцам. `user_id` в журнале SET NULL — строки удалённых аккаунтов
    остаются в счёте (деньги-то потрачены)."""
    m = _msk_month(FeatureUsage.created_at)
    q = select(m, func.sum(FeatureUsage.calls)).where(
        FeatureUsage.feature == feature,
        or_(
            FeatureUsage.user_id.is_(None),
            FeatureUsage.user_id.notin_(_excluded_users(include_seed)),
        ),
    )
    if since is not None:
        q = q.where(FeatureUsage.created_at >= since)
    return await _count_by_month(session, q.group_by(m))


async def _usage_tokens_by_month(
    session: AsyncSession, feature: str
) -> dict[str, tuple[int, int, int, int]]:
    """{YYYY-MM: (вызовов, токенов входа, токенов выхода, вызовов без токенов)} по журналу —
    для фич, у которых цена по токенам, а не «за раз» (стилист и картинки GPT автопостинга).
    Последнее — строки, где провайдер `usage` не дал: их рубли считаются оценкой за раз.
    Без фильтра по людям: строки без человека, фильтр посевных их не касается."""
    m = _msk_month(FeatureUsage.created_at)
    q = (
        select(
            m,
            func.sum(FeatureUsage.calls),
            func.coalesce(func.sum(FeatureUsage.input_tokens), 0),
            func.coalesce(func.sum(FeatureUsage.output_tokens), 0),
            func.coalesce(
                func.sum(case((FeatureUsage.input_tokens.is_(None), FeatureUsage.calls), else_=0)),
                0,
            ),
        )
        .where(FeatureUsage.feature == feature)
        .group_by(m)
    )
    return {
        str(mo): (int(calls or 0), int(tok_in or 0), int(tok_out or 0), int(no_tok or 0))
        for mo, calls, tok_in, tok_out, no_tok in (await session.execute(q)).all()
    }


async def _usage_usd_by_month(session: AsyncSession, feature: str) -> dict[str, int]:
    """{YYYY-MM: сумма `cost_usd_micro`} по журналу — для фич, где цену вызова пишет вызывающий
    (генерация коллажа: оценка провайдера до запуска)."""
    m = _msk_month(FeatureUsage.created_at)
    q = (
        select(m, func.coalesce(func.sum(FeatureUsage.cost_usd_micro), 0))
        .where(FeatureUsage.feature == feature)
        .group_by(m)
    )
    return {str(mo): int(v or 0) for mo, v in (await session.execute(q)).all()}


async def _first_usage_day(session: AsyncSession, feature: str) -> date | None:
    """MSK-дата самой ранней строки журнала по фиче — «с какого дня есть данные». Без фильтра по
    людям: граница данных — свойство журнала, а не выборки."""
    first = await session.scalar(
        select(func.min(FeatureUsage.created_at)).where(FeatureUsage.feature == feature)
    )
    return None if first is None else first.astimezone(MSK).date()


async def _daily_look_journal_before(session: AsyncSession, *, before: datetime) -> dict[str, int]:
    """Σ `calls` строк `daily_look` до границы — те, что восстановила миграция `d5e6f7a8b9c0`
    (плюс редкие строки воркера вечером 07.09). Вычитаются из событий прогона в
    `_tryon_look_by_month`. БЕЗ фильтра по посеву/CRM намеренно: события анонимны и включают
    всех, значит и вычитать надо всех — иначе рендер посевного аккаунта остался бы в «Примерке
    образа», а в «Образе дня» его бы не было."""
    m = _msk_month(FeatureUsage.created_at)
    return await _count_by_month(
        session,
        select(m, func.sum(FeatureUsage.calls))
        .where(FeatureUsage.feature == "daily_look", FeatureUsage.created_at < before)
        .group_by(m),
    )


async def _look_runs_by_month(session: AsyncSession, *, before: datetime) -> dict[str, int]:
    """Σ вызовов fashn по событиям прогона цепочки (`LOOK_RUN_EVENTS`), бакет — дата ПРОГОНА.

    `look_tryon_succeeded` → `steps_done` (каждый шаг — вызов); `look_tryon_partial` →
    `steps_done + 1` (упавший у провайдера шаг — тоже оплаченный вызов, 06 §2.6);
    `look_tryon_failed` → 1 (нижняя граница, как в `money.report()`: цепочка дошла хотя бы до
    первого шага). События анонимные — посев/CRM тут не отфильтровать, и это честно, как у
    `_events_by_month`. С 2026-08-25 в них входят и рендеры образа дня: воркер один, событие одно,
    и до журнала их не различить — поэтому до `USAGE_SINCE` «Образ дня» сидит внутри «Примерки
    образа», а не показывается нулём."""
    et = func.lower(AnalyticsEvent.event_type)
    steps = func.coalesce(AnalyticsEvent.props["steps_done"].as_integer(), 0)
    calls = case(
        (et == "look_tryon_succeeded", steps),
        (et == "look_tryon_partial", steps + 1),
        else_=1,
    )
    m = _msk_month(AnalyticsEvent.created_at)
    return await _count_by_month(
        session,
        select(m, func.sum(calls))
        .where(et.in_(LOOK_RUN_EVENTS), AnalyticsEvent.created_at < before)
        .group_by(m),
    )


async def _tryon_look_by_month(session: AsyncSession, *, include_seed: bool) -> dict[str, int]:
    """Примерка образа: до `USAGE_SINCE` — по событиям прогона (дата прогона, число шагов)
    МИНУС восстановленные в журнал рендеры образа дня того же месяца (амендмент D-138: события не
    различают виды цепочки, журнал — различает; без вычета вызов лежал бы в обеих строках), не
    ниже нуля; после — точно по журналу. Граница одна на оба источника, чтобы ни один прогон не
    считался дважды. Прежний источник — строки `looks` по дате СОЗДАНИЯ образа — не видел ни
    повторных прогонов, ни прогонов сентября на августовских образах (прод 2026-09-07: 0 при
    17 вызовах)."""
    since = _since_utc(USAGE_SINCE)
    runs = await _look_runs_by_month(session, before=since)
    daily = await _daily_look_journal_before(session, before=since)
    manual = {m: max(0, n - daily.get(m, 0)) for m, n in runs.items()}
    exact = await _usage_by_month(session, "tryon_look", include_seed=include_seed, since=since)
    return _merge(manual, exact)


async def _quota_hits_by_month(
    session: AsyncSession, *, include_seed: bool
) -> dict[str, dict[str, int]]:
    """{feature_источник: {YYYY-MM: людей}} — `count(DISTINCT user_id)`, `hit_on` уже MSK-дата."""
    m = func.to_char(FeatureQuotaHit.hit_on, "YYYY-MM")
    rows = (
        await session.execute(
            select(FeatureQuotaHit.feature, m, func.count(func.distinct(FeatureQuotaHit.user_id)))
            .where(FeatureQuotaHit.user_id.notin_(_excluded_users(include_seed)))
            .group_by(FeatureQuotaHit.feature, m)
        )
    ).all()
    out: dict[str, dict[str, int]] = {}
    for feature, month, n in rows:
        out.setdefault(str(feature), {})[str(month)] = int(n)
    return out


def _waste_cutoff(now: datetime | None = None) -> datetime:
    """Граница «день образа прошёл» для «рендеров впустую»: сутки назад.

    Окно показа образа дня — МЕСТНЫЕ сутки города (`daily_on`, волна 0 SWAP 2.0 §3.3; до неё
    были UTC-сутки, ревью 14 N-2). Рендер делается в свои же местные сутки, значит его окно
    закрывается не позже чем через 24 часа — в любом из 31 города. Граница «сутки назад» не
    зависит от пояса и не считает «впустую» образ, который ещё можно открыть."""
    return (now or datetime.now(UTC)).astimezone(UTC) - timedelta(days=1)


async def _daily_waste_by_month(
    session: AsyncSession, *, include_seed: bool, before: datetime
) -> tuple[dict[str, int], dict[str, int]]:
    """«Рендеров впустую»: `daily_look` за ПРОШЕДШИЕ сутки (`created_at < before`) без
    `daily_look_revealed` на тот же образ (BA 02 §2.3). Сегодняшний рендер не считается — окно
    показа ещё открыто. Только строки с `USAGE_SINCE`: рендеры раньше неё восстановлены миграцией
    (амендмент D-138), а показы — нет (`users.daily_look_revealed_on` держит один последний день,
    `looks.shown_at` — выдача слейта, не показ), и без границы каждый восстановленный рендер
    выглядел бы «впустую». Возвращает ({месяц: образов}, {месяц: Σ вызовов}) — второе для
    рублей."""
    m = _msk_month(FeatureUsage.created_at)
    # Самосоединение через алиас: без него `exists` сравнил бы колонку саму с собой.
    r = FeatureUsage.__table__.alias("revealed")
    revealed = exists(
        select(1)
        .select_from(r)
        .where(r.c.feature == "daily_look_revealed", r.c.ref_id == FeatureUsage.ref_id)
    )
    rows = (
        await session.execute(
            # Образов — `count(distinct ref_id)`: с волны 0 строка расхода пишется на КАЖДЫЙ шаг
            # цепочки, и `count()` завышал «впустую» до трёх раз (tester MINOR-3). Рубли — по
            # Σ вызовов, как и были.
            select(m, func.count(distinct(FeatureUsage.ref_id)), func.sum(FeatureUsage.calls))
            .where(
                FeatureUsage.feature == "daily_look",
                FeatureUsage.created_at >= _since_utc(USAGE_SINCE),
                FeatureUsage.created_at < before,
                ~revealed,
                or_(
                    FeatureUsage.user_id.is_(None),
                    FeatureUsage.user_id.notin_(_excluded_users(include_seed)),
                ),
            )
            .group_by(m)
        )
    ).all()
    renders = {str(k): int(n) for k, n, _ in rows}
    calls = {str(k): int(c or 0) for k, _, c in rows}
    return renders, calls


# ── сетка «Фичи» ─────────────────────────────────────────────────────────────────────────────


@dataclass
class FeatureSubSeries:
    """Разрез внутри строки фичи (см. `FEATURE_SUBS`): часть её вызовов, не слагаемое сверх.
    Своих «на активного» и доли у разреза нет намеренно — они считаются от месячного расхода, а
    разрез в него уже входит через свою строку; второй набор тех же процентов читался бы как
    ещё одна фича."""

    key: str
    title: str
    note: str
    #: `YYYY-MM-DD`: до этой даты разреза не существовало — прочерк, а не ноль (правило 3).
    no_data_before: str | None
    calls: list[int | None] = field(default_factory=list)
    rub: list[float | None] = field(default_factory=list)


@dataclass
class FeatureSeries:
    """Рубли, «на активного» и доли — СЫРЫЕ (не округлённые). Округление — только на выдаче
    (`round2`/`round1` в роутере и при сборке `Summary`): Excel C27–C30 считает прогноз на
    неокруглённом C18, и округлённое «на активного» × активных × 50 дрейфовало до 8 ₽
    (ревью 14 W-8)."""

    key: str
    title: str
    unit_rub: float
    unit_label: str
    note: str
    no_data_before: str | None
    #: До этой даты (`YYYY-MM-DD`) числа — оценка по косвенным строкам, а не счёт вызовов;
    #: фронт ставит «≈» рядом с числом. `None` — оценкой не помечается.
    estimate_before: str | None = None
    #: «Упёрлись» СОБЫТИЯМИ (анонимные 402 до журнала) — отдельно от людей, см. `NO_CREDITS_EVENTS`.
    quota_hits_note: str = ""
    calls: list[int | None] = field(default_factory=list)
    rub: list[float | None] = field(default_factory=list)
    per_active_rub: list[float | None] = field(default_factory=list)
    share_pct: list[float | None] = field(default_factory=list)
    quota_hits_users: list[int | None] = field(default_factory=list)
    quota_hits_events: list[int | None] = field(default_factory=list)
    #: Разрезы этой строки (`FEATURE_SUBS`). Пусто у фич, которые не делятся.
    subs: list[FeatureSubSeries] = field(default_factory=list)


@dataclass
class FeaturesGrid:
    months: list[str]
    current_month: str
    partial_last: bool
    usage_since: str
    rates: money.Rates
    features: list[FeatureSeries]
    totals_calls: list[int | None]
    totals_rub: list[float | None]
    totals_per_active: list[float | None]
    active_users: list[int]
    waste_renders: list[int | None]
    waste_lost_rub: list[float | None]


def _r2(value: float | None) -> float | None:
    return None if value is None else round(value, 2)


def _r1(value: float | None) -> float | None:
    return None if value is None else round(value, 1)


def round2(values: list[float | None]) -> list[float | None]:
    """Выдача: рубли и «на активного» — 2 знака (BA 02 §0)."""
    return [_r2(v) for v in values]


def round1(values: list[float | None]) -> list[float | None]:
    """Выдача: проценты — 1 знак."""
    return [_r1(v) for v in values]


def _div(num: float, den: int | float | None) -> float | None:
    """`IF(den>0, num/den, "")` без округления — внутренняя арифметика сетки."""
    return None if den is None or den <= 0 else num / den


def _pct(num: float, den: float | None) -> float | None:
    return None if den is None or den <= 0 else num / den * 100


def _has_data(month: str, no_data_before: str | None) -> bool:
    """`no_data_before` — `YYYY-MM` или полная дата `YYYY-MM-DD` (счётчик включён внутри месяца;
    фронт печатает «нет данных с 08.09.2026»). Сравниваем по месяцу: месяц с границей внутри —
    уже с данными, но смешанный (см. `estimate_before`)."""
    return no_data_before is None or month >= no_data_before[:7]


async def features_grid(
    session: AsyncSession,
    s: Settings,
    fx: FxRate,
    *,
    months: int = 12,
    end_month: str | None = None,
    include_seed: bool = False,
    now: datetime | None = None,
) -> FeaturesGrid:
    """Лист «Фичи»: вызовы, рубли, на активного, доля, «впустую», «упёрлись» — по месяцам."""
    cur = current_month(now)
    end = end_month or cur
    window = months_window(months, end)
    r = money.rates(s, fx)
    feats = {f.key: f for f in money.features(s, fx)}
    usage_month = month_key(USAGE_SINCE)
    usage_day = USAGE_SINCE.isoformat()
    tables_note = (
        f"до {usage_day} — по боевым таблицам (удалённые строки выпадают), "
        "дальше — по журналу расхода"
    )
    # Образ дня: журнал начинается не с `USAGE_SINCE`, а с самой ранней строки — миграция
    # `d5e6f7a8b9c0` восстановила рендеры из живых образов дня (они живут 14 дней, так что
    # граница данных — это «14 дней до выката», и на каждой базе она своя). Пустой журнал —
    # граница по-прежнему `USAGE_SINCE`.
    daily_first = await _first_usage_day(session, "daily_look")
    daily_since = min(daily_first, USAGE_SINCE) if daily_first else USAGE_SINCE
    daily_day = daily_since.isoformat()

    upload_calls, upload_rub = await _item_upload_by_month(
        session, s, fx, include_seed=include_seed
    )
    wardrobe_calls, wardrobe_shop_calls = await _wardrobe_add_by_month(
        session, include_seed=include_seed
    )
    # Стилист: рубли месяца — по факту токенов, не «вызовы × ставка» (§13.5).
    stylist_tok = await _usage_tokens_by_month(session, "autopost_stylist")
    stylist_calls = {m: v[0] for m, v in stylist_tok.items()}
    stylist_rub = {
        m: money.opus_tokens_rub(s, fx, in_tokens=v[1], out_tokens=v[2])
        for m, v in stylist_tok.items()
    }
    # §16.2: картинки GPT — по факту токенов журнала; строки без `usage` (провайдер токенов не
    # дал) — оценкой за картинку по качеству из настройки.
    gpt_tok = await _usage_tokens_by_month(session, "autopost_gpt_image")
    gpt_calls = {m: v[0] for m, v in gpt_tok.items()}
    gpt_unit = money.gpt_image_call_rub_est(s, fx)
    gpt_rub = {
        m: money.gpt_image_tokens_rub(s, fx, in_tokens=v[1], out_tokens=v[2]) + v[3] * gpt_unit
        for m, v in gpt_tok.items()
    }
    # Волна 4: Нить — вызовы и рубли по факту токенов всех её строк журнала.
    nit_calls: dict[str, int] = {}
    nit_rub: dict[str, float] = {}
    nit_unit = money.nit_answer_rub_est(s, fx)
    for feature in (*_NIT_FAST, *_NIT_DEEP):
        deep = feature in _NIT_DEEP
        for mo, (calls, tok_in, tok_out, no_tok) in (
            await _usage_tokens_by_month(session, feature)
        ).items():
            nit_calls[mo] = nit_calls.get(mo, 0) + calls
            rub = money.nit_tokens_rub(s, fx, in_tokens=tok_in, out_tokens=tok_out, deep=deep)
            nit_rub[mo] = nit_rub.get(mo, 0.0) + rub + no_tok * nit_unit / 2
    # Волна 5: мудборд — рубли по цене каждого вызова, вызовы — засчитанные сборки.
    mood_rub: dict[str, float] = {}
    for feature in _MOOD_COST:
        for mo, micro in (await _usage_usd_by_month(session, feature)).items():
            mood_rub[mo] = mood_rub.get(mo, 0.0) + micro / 1e6 * fx.rate
    # Засчитанная сборка пишется строкой с `calls=0` (вызовы — у `mood_gen`), поэтому сборки
    # месяца — число строк, а не сумма `calls` (tester 22.10, M-2: было всегда 0).
    mood_month = _msk_month(FeatureUsage.created_at)
    mood_calls = {
        str(mo): int(n or 0)
        for mo, n in (
            await session.execute(
                select(mood_month, func.count())
                .where(FeatureUsage.feature == "mood_build")
                .group_by(mood_month)
            )
        ).all()
    }
    #: Фичи, у которых рубли месяца посчитаны точно, а не `вызовы × ставка`.
    exact_rub: dict[str, dict[str, float]] = {
        "stylist": nit_rub,
        "mood": mood_rub,
        "item_upload": upload_rub,
        "autopost_stylist": stylist_rub,
        "autopost_gpt_image": gpt_rub,
    }
    #: Источники разрезов — по ключу журнала (`FEATURE_SUBS[...][0]`), а не по ключу фичи.
    sub_sources: dict[str, dict[str, int]] = {"wardrobe_add_shop": wardrobe_shop_calls}
    sources: dict[str, dict[str, int]] = {
        "item_upload": upload_calls,
        "wardrobe_add": wardrobe_calls,
        "detect": await _detect_by_month(session, include_seed=include_seed),
        "tryon_feed": await _tryon_feed_by_month(session, include_seed=include_seed),
        "tryon_look": await _tryon_look_by_month(session, include_seed=include_seed),
        "daily_look": await _usage_by_month(session, "daily_look", include_seed=include_seed),
        "onboarding_look": await _usage_by_month(
            session, "onboarding_look", include_seed=include_seed
        ),
        "onboarding_video": await _usage_by_month(
            session, "onboarding_video", include_seed=include_seed
        ),
        "body_check": await _usage_by_month(session, "body_check", include_seed=include_seed),
        "stylist": nit_calls,
        "mood": mood_calls,
        "login_code": await _events_by_month(session, "sms_sent"),
        # Без человека (`user_id` NULL) — фильтр посевных и учёток CRM его не задевает.
        "autopost_packshot": await _usage_by_month(
            session, "autopost_packshot", include_seed=include_seed
        ),
        "autopost_stylist": stylist_calls,
        "autopost_gpt_image": gpt_calls,
    }
    units: dict[str, tuple[float, str, str, str | None]] = {
        # key: (₽ за раз, подпись единицы, точность, с какого месяца есть данные)
        "item_upload": (
            r.neuro_pass_rub_est,
            "за проход модерации (оценка, 3 кадра)",
            "рубли — оценка по числу проходов и кадров, не факт токенов",
            None,
        ),
        "wardrobe_add": (
            r.packshot_rub,
            f"за пэкшот fashn ({r.packshot_credits} кр.)",
            (
                f"пэкшоты помечаются с {WARDROBE_SINCE.isoformat()}, раньше — нет данных; "
                f"{tables_note}"
            ),
            WARDROBE_SINCE.isoformat(),
        ),
        "detect": (
            round(money._detect_call_rub(s, fx), 4),
            "за вызов Haiku",
            (
                f"до {usage_day} — оценка (≈) по добавленным своим вещам гардероба "
                "и выложенным вещам: детект зовётся по разу на каждую; партия из галереи "
                "детекта не зовёт, брошенная форма следа не оставляет. Дальше — по событиям"
            ),
            None,
        ),
        # Волна 0 SWAP 2.0: вызов примерки — кредиты режима (balanced = 2), не один кредит. Образ
        # дня на готовой фигуре дешевле (fast), но сетка этого не различает — считает по режиму
        # примерки, то есть с запасом; точные кредиты пишутся в журнал с волны 0.
        "tryon_feed": (
            r.tryon_call_rub,
            f"за вызов fashn ({r.tryon_credits} кр.)",
            tables_note,
            None,
        ),
        "tryon_look": (
            r.tryon_call_rub,
            f"за вызов fashn ({r.tryon_credits} кр., шаг цепочки)",
            (
                f"до {usage_day} — по событиям прогона (дата прогона × шагов) минус рендеры "
                f"образа дня, восстановленные в журнал с {daily_day}; события не различают "
                f"образ дня и ручную примерку, поэтому до {daily_day} рендеры образа дня "
                "остаются здесь. Дальше — по журналу, отдельно от образа дня"
            ),
            None,
        ),
        "daily_look": (
            r.tryon_call_rub,
            f"за вызов fashn (до {r.tryon_credits} кр., шаг цепочки)",
            (
                f"до {daily_day} образы дня уже вычищены (строки живут 14 дней), их рендеры "
                f"сидят в «Примерке образа». С {daily_day} — по журналу: рендеры до {usage_day} "
                "восстановлены из живых образов дня (вызовы = надеваемые вещи образа, до капа "
                "цепочки), дальше их пишет воркер"
            ),
            daily_day,
        ),
        "onboarding_look": (
            r.fashn_call_rub * fashn_credits.credits_for(s.tryon_generation_mode_onboarding, s),
            (
                f"за вызов fashn ({s.tryon_generation_mode_onboarding}, "
                f"{fashn_credits.credits_for(s.tryon_generation_mode_onboarding, s)} кр.)"
            ),
            "SWAP 2.0: примерка входа, до двух вещей на ней; по журналу расхода",
            ONBOARDING2_SINCE.isoformat(),
        ),
        "onboarding_video": (
            r.fashn_call_rub * FASHN_VIDEO_CREDITS,
            f"за видео fashn ({FASHN_VIDEO_CREDITS} кр., 5 с 720p)",
            "SWAP 2.0: видео первого образа; по журналу расхода",
            ONBOARDING2_SINCE.isoformat(),
        ),
        "body_check": (
            round(money._neuro_pass_rub(1, s, fx), 4),
            "за вызов Sonnet (оценка, один кадр)",
            "SWAP 2.0: проверка фото в полный рост перед примеркой входа; рубли — оценка",
            ONBOARDING2_SINCE.isoformat(),
        ),
        "stylist": (
            round(nit_unit / 2, 4),
            "за вызов быстрой модели (оценка; рубли строки — по факту токенов)",
            (
                "Нить: разбор вопроса и ответ — два вызова на живой ответ, память раз в серию, "
                "фото — глубокая модель; рубли — по токенам журнала"
            ),
            NIT_SINCE.isoformat(),
        ),
        "mood": (
            round(money.mood_build_rub_est(s, fx), 4),
            "за сборку коллажа (оценка; рубли строки — по цене вызовов журнала)",
            (
                "Мудборд: текст и проверка на быстрой модели, картинка у провайдера; рубли — по "
                "цене каждого вызова, сборки — засчитанные в лимит"
            ),
            MOOD_SINCE.isoformat(),
        ),
        "login_code": (r.sms_rub, "за код", "", None),
        "autopost_packshot": (
            r.packshot_rub,
            f"за пэкшот fashn ({r.packshot_credits} кр.)",
            (
                "пэкшоты вещей образа дня для Telegram-канала по кнопке в CRM; кадр, который у "
                "магазина уже пэкшот, не оплачивается; повтор по вещи — новый пэкшот"
            ),
            AUTOPOST_PACKSHOT_SINCE.isoformat(),
        ),
        "autopost_stylist": (
            round(money.stylist_call_rub_est(s, fx), 4),
            "за вызов Opus (оценка; рубли строки — по факту токенов)",
            (
                "Opus собирает образ дня для Telegram-канала из пула товаров и пишет фразу "
                "настроения (§13 спеки tg-autopost), один вызов на образ, внеочередные образы "
                "тоже; рубли — по токенам входа и выхода из журнала, не по оценке; строка "
                "пишется и когда ответ не прошёл проверку и образ собрался по правилам"
            ),
            AUTOPOST_STYLIST_SINCE.isoformat(),
        ),
        "autopost_gpt_image": (
            round(gpt_unit, 4),
            f"за картинку gpt-image-1, {s.autopost_gpt_image_quality} "
            "(оценка; рубли строки — по факту токенов)",
            (
                "OpenAI рисует картинку образа дня для Telegram-канала по паку владельца (§16 "
                "спеки tg-autopost): кнопка «Нарисовать GPT» в CRM или автозапуск кроном; рубли "
                "— по токенам входа и выхода из журнала (весь вход по ставке картинок), строки "
                "без токенов — оценкой за картинку; строка пишется по факту ответа, даже если "
                "картинка не прошла проверку"
            ),
            AUTOPOST_GPT_IMAGE_SINCE.isoformat(),
        ),
    }
    #: С какой даты числа фичи — счёт вызовов, а не оценка/смесь. Фронт ставит «≈» на месяцы до
    #: неё и на месяц, в который она попадает не первым числом (смешанный: часть дней не
    #: считалась или считалась по косвенным строкам). Детект — оценка по вещам; примерка образа —
    #: по событиям за вычетом образа дня; образ дня и пэкшот — до своей даты просто не считались,
    #: и без пометки их «0» за первую неделю сентября читался бы как «было ноль» (QA F-2).
    estimate_before: dict[str, str] = {
        "detect": usage_day,
        "tryon_look": usage_day,
        "daily_look": daily_day,
        "wardrobe_add": WARDROBE_SINCE.isoformat(),
    }
    quota = await _quota_hits_by_month(session, include_seed=include_seed)
    # Гейт — по месяцу, не по дню: событие внутри первого месяца до 16-го числа выпало бы из
    # колонки, которая при этом показывается числом.
    no_credits_month = month_key(NO_CREDITS_EVENTS_SINCE)
    no_credits_events = {
        key: await _events_by_month(session, event) for key, event in NO_CREDITS_EVENTS.items()
    }
    no_credits_note = (
        f"до {USAGE_SINCE.isoformat()} — событий «кошелёк пуст» за месяц, не людей: один человек "
        f"может упереться много раз; с {NO_CREDITS_EVENTS_SINCE.isoformat()}, дневной кап не "
        "учтён"
    )
    waste_r, waste_c = await _daily_waste_by_month(
        session, include_seed=include_seed, before=_waste_cutoff(now)
    )

    active = [
        await _active_in_month(session, *month_bounds_utc(m), include_seed=include_seed)
        for m in window
    ]

    series: list[FeatureSeries] = []
    for key in FEATURE_KEYS:
        unit, label, note, no_data_before = units[key]
        fs = FeatureSeries(
            key=key,
            title=feats[key].title if key in feats else SERVICE_FEATURE_TITLES[key],
            unit_rub=round(unit, 2),
            unit_label=label,
            note=note,
            no_data_before=no_data_before,
            estimate_before=estimate_before.get(key),
            quota_hits_note=no_credits_note if key in NO_CREDITS_EVENTS else "",
        )
        sub_def = FEATURE_SUBS.get(key)
        sub: FeatureSubSeries | None = None
        if sub_def is not None:
            sub_key, sub_title, sub_since = sub_def
            sub = FeatureSubSeries(
                key=sub_key,
                title=sub_title,
                note=(
                    f"часть строки выше, не сверх неё; считается по журналу с "
                    f"{sub_since.isoformat()}"
                ),
                no_data_before=sub_since.isoformat(),
            )
            fs.subs.append(sub)
        for i, m in enumerate(window):
            if not _has_data(m, no_data_before):
                fs.calls.append(None)
                fs.rub.append(None)
            else:
                n = sources[key].get(m, 0)
                fs.calls.append(n)
                fs.rub.append(exact_rub[key].get(m, 0.0) if key in exact_rub else n * unit)
            if sub is not None:
                if not _has_data(m, sub.no_data_before):
                    sub.calls.append(None)
                    sub.rub.append(None)
                else:
                    sub_n = sub_sources[sub.key].get(m, 0)
                    sub.calls.append(sub_n)
                    sub.rub.append(sub_n * unit)
            # «Упёрлись»: журнал есть с USAGE_SINCE; у кода входа — не считается вовсе.
            srcs = QUOTA_SOURCES.get(key)
            if srcs is None or m < usage_month:
                fs.quota_hits_users.append(None)
            else:
                fs.quota_hits_users.append(sum(quota.get(src, {}).get(m, 0) for src in srcs))
            # «Упёрлись» событиями — только в окно «события уже есть, журнала ещё нет».
            if key in NO_CREDITS_EVENTS and no_credits_month <= m < usage_month:
                fs.quota_hits_events.append(no_credits_events[key].get(m, 0))
            else:
                fs.quota_hits_events.append(None)
            rub_i = fs.rub[i]
            fs.per_active_rub.append(None if rub_i is None else _div(rub_i, active[i]))
        series.append(fs)

    totals_calls: list[int | None] = []
    totals_rub: list[float | None] = []
    totals_per_active: list[float | None] = []
    for i, _m in enumerate(window):
        calls_i = [f.calls[i] for f in series if f.calls[i] is not None]
        rub_i_all = [f.rub[i] for f in series if f.rub[i] is not None]
        totals_calls.append(sum(c for c in calls_i if c is not None) if calls_i else None)
        total = sum(x for x in rub_i_all if x is not None) if rub_i_all else None
        totals_rub.append(total)
        totals_per_active.append(None if total is None else _div(total, active[i]))
        for f in series:
            f.share_pct.append(None if f.rub[i] is None else _pct(f.rub[i] or 0.0, total))

    waste_renders: list[int | None] = []
    waste_lost: list[float | None] = []
    for m in window:
        if m < usage_month:
            waste_renders.append(None)
            waste_lost.append(None)
        else:
            waste_renders.append(waste_r.get(m, 0))
            waste_lost.append(waste_c.get(m, 0) * r.tryon_call_rub)

    return FeaturesGrid(
        months=window,
        current_month=cur,
        partial_last=window[-1] == cur,
        usage_since=USAGE_SINCE.isoformat(),
        rates=r,
        features=series,
        totals_calls=totals_calls,
        totals_rub=totals_rub,
        totals_per_active=totals_per_active,
        active_users=active,
        waste_renders=waste_renders,
        waste_lost_rub=waste_lost,
    )


# ── «Сводка» ─────────────────────────────────────────────────────────────────────────────────


@dataclass
class Summary:
    month: str
    partial: bool
    last_completed_month: str
    current_month: str
    usage_since: str
    rates: money.Rates
    acquisition: dict[str, Any]
    month_now: dict[str, Any]
    top_feature: dict[str, Any] | None
    forecast: list[dict[str, Any]]
    forecast_features_x10: list[dict[str, Any]]
    runway: dict[str, Any]
    hours: dict[str, Any]
    explain: dict[str, str]


#: «Формула словами» под каждой цифрой сводки — серые комментарии Excel. Для владельца, не для
#: разработчика: без терминов, с теми же названиями, что на экране.
EXPLAIN: dict[str, str] = {
    "acquisition.ads_total_rub": "сумма «Деньгами» по каналам VK, Telegram и «другая реклама»",
    "acquisition.offline_total_rub": "сумма «Деньгами» по каналу «Офлайн-событие»",
    "acquisition.total_rub": "реклама всего + офлайн-события всего",
    "acquisition.rub_per_user_ads": (
        "реклама всего ÷ пришедших пользователей из рекламы (офлайн не входит)"
    ),
    "acquisition.rub_per_user_offline": (
        "деньги на офлайн-события ÷ пришедших с них пользователей"
    ),
    "acquisition.rub_per_item_offline": (
        "деньги на офлайн-события ÷ привезённых с них вещей (сравнить с ценой вещи с выезда)"
    ),
    "acquisition.rub_per_user": "все деньги на привлечение ÷ все пришедшие пользователи",
    "acquisition.rub_per_item": "все деньги на привлечение ÷ все привезённые вещи",
    "acquisition.feed_share_pct": "дошли до ленты ÷ пришло пользователей × 100",
    "month_now.fixed_rub": "сумма «В месяц» по таблице «Постоянные» (годовые суммы ÷ 12)",
    "month_now.variable_rub": "сумма расхода по всем фичам за выбранный месяц",
    "month_now.total_rub": "постоянные + расход на фичи за месяц",
    "month_now.active_users": (
        "людей, сделавших хоть одно действие в этом календарном месяце по Москве, по тому же "
        "правилу, что «активные» во всей CRM: решения в лентах Shop и Даром, уход в магазин, "
        "поиск, заявки и шаги сделки, чат, вещь в Даром или в гардероб, свой образ, примерка "
        "(без образа дня от автоподбора; без посевных, учёток CRM, модераторов, команды и "
        "демо-аккаунта). Свайпы и решения в лентах пишутся с 25.09.2026 и хранятся 90 дней, "
        "поэтому месяцы до октября 2026 и месяцы старше трёх месяцев занижены по людям, "
        "которые только свайпали"
    ),
    "month_now.per_active_rub": "постоянные + расход на фичи за месяц ÷ активных за месяц",
    "month_now.variable_per_active_rub": "расход на фичи за месяц ÷ активных за месяц",
    "month_now.fixed_share_pct": (
        "постоянные ÷ всего в месяц × 100 (пока близко к 100% — продукт ещё не живёт)"
    ),
    "month_now.acq_rub": "деньги на привлечение со строк, датированных этим месяцем",
    "top_feature": "фича с наибольшим расходом за месяц; при равенстве — первая по списку",
    "top_feature.share_pct": "её расход ÷ расход на все фичи за месяц × 100",
    "forecast": (
        "постоянные + (расход на фичи на одного активного × активных × N); постоянные не "
        "растут — сервер при ×50 придётся расширять отдельно"
    ),
    "forecast.per_active_rub": "прогноз всего в месяц ÷ активных × N",
    "forecast_features_x10": "расход фичи на одного активного за месяц × активных × 10",
    "runway.runway_months": (
        "«готовы вложить всего» ÷ всего в месяц (постоянные + фичи за выбранный месяц)"
    ),
    "runway.runway_until": "выбранный месяц + столько месяцев, на сколько хватит",
    "hours.hours_per_handed": (
        "часов всего ÷ передано за 14 дней всего — единственная цифра, которая решает спор "
        "про толкач"
    ),
    "hours.hours_per_listed": "часов всего ÷ выложено всего",
    "hours.handed_share_pct": "передано ÷ выложено × 100; цель — 30%",
    "hours.hours_per_handed_at_target": (
        "часов всего ÷ (выложено × 30%): сколько стоил бы час на вещь при целевой доле"
    ),
    "hours.hours_per_handed_last_month": (
        "часов ÷ передано за последний месяц, где передано больше нуля; падает — хорошо, "
        "стоит — плохо"
    ),
    "hours.pending_rows": "строк, где прошло 14 дней, а «передано» не заполнено",
    "null": "прочерк — нет данных за месяц (инструментовка включена позже) либо делить не на что",
}


def _forecast_rows(fixed: int, vpa: float | None, active: int) -> list[dict[str, Any]]:
    """Excel C27–C30: `C14 + C18 × C17 × N` на СЫРОМ C18 (`vpa`); округление — только в
    ответе. Отсюда же следует, что `variable_k == variable × k` без дрейфа."""
    rows: list[dict[str, Any]] = []
    for k in FORECAST_KS:
        active_k = active * k
        if vpa is None:
            rows.append(
                {
                    "k": k,
                    "active_users": active_k,
                    "fixed_rub": fixed,
                    "variable_rub": None,
                    "total_rub": None,
                    "per_active_rub": None,
                }
            )
            continue
        variable_k = vpa * active_k
        total_k = fixed + variable_k
        rows.append(
            {
                "k": k,
                "active_users": active_k,
                "fixed_rub": fixed,
                "variable_rub": _r2(variable_k),
                "total_rub": _r2(total_k),
                "per_active_rub": _r2(_div(total_k, active_k)),
            }
        )
    return rows


async def summary(
    session: AsyncSession,
    s: Settings,
    fx: FxRate,
    *,
    month: str | None = None,
    include_seed: bool = False,
    now: datetime | None = None,
) -> Summary:
    """Лист «Сводка». По умолчанию — последний завершённый месяц; текущий — только явно."""
    cur = current_month(now)
    last = last_completed_month(now)
    chosen = month or last
    if parse_month(chosen) > parse_month(cur):
        raise AppError("month_in_future", "Этот месяц ещё не наступил.", 422)
    grid = await features_grid(
        session, s, fx, months=1, end_month=chosen, include_seed=include_seed, now=now
    )

    # Привлечение — по всем строкам листа, как в Excel (Сводка ссылается на итоги листа).
    acq_rows = await money_tables.list_acquisition(session)
    totals = money_tables.acquisition_totals(acq_rows)
    channels = money_tables.by_channel(acq_rows)
    ads_rub, ads_users = money_tables.ads_totals(channels)
    offline: ChannelTotals = next(c for c in channels if c.channel == "offline_event")
    first, nxt = parse_month(chosen), add_months(parse_month(chosen), 1)
    acq_month = sum(r.money_rub for r in acq_rows if first <= r.spent_on < nxt)
    acquisition = {
        "ads_total_rub": ads_rub,
        "offline_total_rub": offline.money_rub,
        "total_rub": ads_rub + offline.money_rub,
        "hours": totals.hours,
        "users_came": totals.users_came,
        "reached_feed": totals.reached_feed,
        "items_brought": totals.items_brought,
        "rub_per_user_ads": money_tables.div_rub(ads_rub, ads_users),
        "rub_per_user_offline": offline.rub_per_user,
        "rub_per_item_offline": offline.rub_per_item,
        "rub_per_user": totals.rub_per_user,
        "rub_per_item": totals.rub_per_item,
        "feed_share_pct": totals.feed_share_pct,
        "by_channel": channels,
    }

    # «В месяц сейчас».
    # «В месяц сейчас». Всё, что ниже, считается на сырых значениях сетки; `_r2`/`pct` — только
    # в момент укладки в ответ (ревью 14 W-8).
    fixed_total = await money_tables.fixed_costs_monthly_total(session)
    fixed = money_tables.rub(fixed_total) or 0
    variable = grid.totals_rub[0]
    active = grid.active_users[0]
    total = None if variable is None else fixed + variable
    vpa = grid.totals_per_active[0]
    month_now = {
        "fixed_rub": fixed,
        "fixed_costs_empty": fixed_total is None,
        "variable_rub": _r2(variable),
        "total_rub": _r2(total),
        "active_users": active,
        "per_active_rub": None if total is None else _r2(_div(total, active)),
        "variable_per_active_rub": _r2(vpa),
        "fixed_share_pct": None if total is None else _r1(_pct(fixed, total)),
        "acq_rub": acq_month,
    }

    # Самая дорогая фича: MAX по расходу, ties → первая; все `null` → блока нет (AC-7).
    top: dict[str, Any] | None = None
    top_raw: float | None = None
    for f in grid.features:
        rub_v = f.rub[0]
        if rub_v is None:
            continue
        if top_raw is None or rub_v > top_raw:
            top_raw = rub_v
            top = {
                "key": f.key,
                "title": f.title,
                "rub": _r2(rub_v),
                "share_pct": None if not variable else _r1(_pct(rub_v, variable)),
                "calls": f.calls[0] or 0,
            }

    forecast = _forecast_rows(fixed, vpa, active)
    forecast_features = [
        {
            "key": f.key,
            "title": f.title,
            "calls": None if f.calls[0] is None else f.calls[0] * 10,
            # Сводка!C33–C39: «на активного» × активных × 10 на сыром «на активного».
            "rub": None if f.per_active_rub[0] is None else _r2(f.per_active_rub[0] * active * 10),
            "share_pct": _r1(f.share_pct[0]),
        }
        for f in grid.features
        # Расход сервиса (пэкшоты автопостинга) с числом людей не растёт — в прогноз не идёт.
        if f.key not in SERVICE_FEATURE_TITLES
    ]

    capital = await money_tables.get_capital_rub(session)
    runway_raw = _div(capital, total) if capital is not None and total else None
    runway = {
        "capital_rub": capital,
        "monthly_total_rub": _r2(total),
        "runway_months": _r2(runway_raw),
        # Дальше ста лет — не про сроки: `add_months` ушёл бы за `date.max` → 500 (W-3).
        "runway_until": None
        if runway_raw is None or runway_raw > RUNWAY_MONTHS_CAP
        else month_key(add_months(first, int(runway_raw))),
    }

    hours_rows = await money_tables.list_hours(session)
    ht = money_tables.hours_totals(hours_rows, msk_today(now))
    by_month = money_tables.hours_by_month(hours_rows)
    last_handed = next((m for m in reversed(by_month) if m.handed_14d > 0), None)
    hours = {
        "hours_total": ht.hours,
        "items_brought": ht.items_brought,
        "items_listed": ht.items_listed,
        "handed_14d": ht.handed_14d,
        "pending_rows": ht.pending_rows,
        "hours_per_handed": ht.hours_per_handed,
        "hours_per_listed": ht.hours_per_listed,
        "handed_share_pct": ht.handed_share_pct,
        "target_share_pct": money_tables.HANDED_TARGET_SHARE_PCT,
        "hours_per_handed_at_target": money_tables.div2(
            ht.hours, ht.items_listed * money_tables.HANDED_TARGET_SHARE_PCT / 100
        ),
        "hours_per_handed_last_month": None
        if last_handed is None
        else last_handed.hours_per_handed,
        "last_month_with_handed": None if last_handed is None else last_handed.month,
        "by_month": by_month,
    }

    return Summary(
        month=chosen,
        partial=chosen == cur,
        last_completed_month=last,
        current_month=cur,
        usage_since=USAGE_SINCE.isoformat(),
        rates=grid.rates,
        acquisition=acquisition,
        month_now=month_now,
        top_feature=top,
        forecast=forecast,
        forecast_features_x10=forecast_features,
        runway=runway,
        hours=hours,
        explain=dict(EXPLAIN),
    )
