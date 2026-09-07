"""Себестоимость: во что нам обходится пользователь (D-136, аналитика денег в CRM).

ВОПРОС, НА КОТОРЫЙ ОТВЕЧАЕТ МОДУЛЬ (владелец 2026-09-07): сколько мы тратим на человека
обязательно, сколько — в зависимости от его поведения, и сколько уже потратили на каждого и на
всех вместе. Всё в рублях.

ТРИ СЛОЯ, И ИХ НЕЛЬЗЯ СКЛАДЫВАТЬ В ОДНУ КОЛОНКУ:

1. **Постоянные** — сервер и VDS. Не зависят ни от числа людей, ни от их поведения: и при нуле
   пользователей платятся те же 2800 ₽/мес. Делить их на человека можно только как справочную
   «доля на активного за месяц», и именно так они и показаны — отдельной строкой, а не колонкой
   в таблице людей. Колонка создавала бы ложную линейность: пришёл ещё один человек — «расходы
   выросли», хотя не выросло ничего.
2. **Обязательные на человека** — вход по номеру. Единственная трата, которая случается у
   КАЖДОГО и ровно потому, что он появился.
3. **Переменные** — нейромодерация его вещей и вызовы fashn (примерки, шаги образов, пэкшоты).
   Здесь и живёт разброс: человек без вещей стоит 1.89 ₽, человек с гардеробом и образами — на
   два порядка больше.

ТОЧНО И ОЦЕНОЧНО. Вызовы fashn считаются по строкам в базе — это точные числа. Нейромодерация до
2026-09-07 фактического расхода токенов не писала, поэтому за прошлое идёт оценка по числу
проходов и кадров; с этой даты в `moderation_meta.usage` копится факт, и он всегда в приоритете.
Отчёт возвращает `neuro_exact_share` — какую долю нейро-расхода мы знаем точно. Смешивать оценку
с фактом молча нельзя: решения принимаются по цифре, а доверие к ней разное.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.models.deal import Deal
from app.models.enums import DealStatus
from app.models.item import Item
from app.models.look import Look
from app.models.look_item import LookItem
from app.models.tryon_result import TryOnResult
from app.models.user import User
from app.models.wardrobe_item import WardrobeItem
from app.services.fx import FxRate

#: Оценка выходных токенов одного vision-прохода: модель возвращает форс-тул с десятком коротких
#: полей. Порядок величины проверяем фактическим usage, как только он накопится.
_OUT_TOKENS_EST = 300

#: Потолок разбора. Таблицы вещей и гардероба на альфе — сотни строк, и полный проход честнее
#: любой хитрой агрегации в SQL. Если когда-нибудь упрёмся, здесь и будет видно, что пора
#: считать инкрементально, а не что отчёт молча начал врать.
_MAX_ROWS = 200_000

#: Потолок числа префиксов в фильтре. Не безопасность (ручка модераторская), а защита от
#: случайно вставленного в поле списка на тысячу строк, который превратится в OR на тысячу LIKE.
_MAX_PHONE_FILTERS = 20


def phone_prefixes(raw: str | None) -> list[str]:
    """Строка из формы → список префиксов номера для исключения «наших» аккаунтов.

    В базе номер лежит нормализованным (`+7XXXXXXXXXX`), а руками набирают как придётся. Фильтр,
    который молча не совпал, — это неверный итог, выглядящий нормально, поэтому приводка тут
    заведомо щедрая: разделяем по запятой, точке с запятой, переносу строки и по знаку `+`;
    внутри записи выкидываем скобки, дефисы и пробелы; `8` в начале превращаем в `+7`.

    Разбор устроен в таком порядке НЕ случайно. Наивное «разбить по пробелам» рвало
    `+7 (999) 000-11-22` на три куска, и фильтр вырезал бы всю страну по префиксу `+7`
    (поймано тестом). Пробел внутри номера — разделитель групп цифр, а не записей.

    Это ПРЕФИКСЫ, а не номера целиком: `+7999` вырезает весь тестовый диапазон одной строкой.
    """
    if not raw:
        return []
    out: list[str] = []
    for chunk in raw.replace(";", ",").replace("\n", ",").split(","):
        # Запись отделяет либо запятая, либо собственный `+`. Пробел разделяет записи только
        # там, где плюсов нет вовсе — иначе он часть форматирования номера.
        pieces = chunk.split("+") if "+" in chunk else chunk.split()
        for piece in pieces:
            digits = "".join(ch for ch in piece if ch.isdigit())
            if not digits:
                continue
            if digits.startswith("8") and len(digits) > 1:
                digits = "7" + digits[1:]
            out.append("+" + digits)
            if len(out) >= _MAX_PHONE_FILTERS:
                return out
    return out


@dataclass(frozen=True)
class Rates:
    """Ставки в рублях — то, из чего собраны все суммы отчёта."""

    usd_rub: float
    usd_rub_source: str
    usd_rub_at: str | None
    usd_rub_markup_pct: float
    sms_rub: float
    fashn_call_rub: float
    #: Справочно: сколько стоит ОДИН оценочный проход модерации (3 кадра) — чтобы порядок
    #: величины читался без калькулятора.
    neuro_pass_rub_est: float
    infra_monthly_rub: float


@dataclass(frozen=True)
class UserSpend:
    user_id: int
    name: str | None
    city: str | None
    created_at: Any
    is_seed: bool
    deleted: bool
    # Единицы
    sms_count: int
    items: int
    neuro_passes: int
    tryons: int
    look_calls: int
    packshots: int
    #: Завершённых сделок за выбранный период — как отдающая ИЛИ как получающая сторона.
    deals_period: int
    # Деньги, ₽
    mandatory_rub: float
    neuro_rub: float
    fashn_rub: float
    total_rub: float
    #: Расход на нейро посчитан по фактическому usage, а не по оценке.
    neuro_exact: bool


@dataclass(frozen=True)
class MoneyReport:
    rates: Rates
    users_total: int
    users_counted: int
    spend_total_rub: float
    mandatory_total_rub: float
    neuro_total_rub: float
    fashn_total_rub: float
    neuro_exact_share: float
    #: Сделки: за период и за всё время. Обе — DISTINCT: у сделки две стороны, и сумма по людям
    #: посчитала бы каждую дважды.
    deals_period: int
    deals_total: int
    days: int
    #: Себестоимость одной состоявшейся передачи (`DealStatus.COMPLETED`). Считается на ВСЁ
    #: время с обеих сторон дроби: делить накопленный расход на сделки одного месяца значило бы
    #: получить красивую чепуху.
    cost_per_deal_rub: float
    #: Сколько строк убрал фильтр по номерам (наши аккаунты).
    excluded_by_phone: int
    #: Постоянные — отдельно от всего остального (см. докстринг модуля).
    infra_monthly_rub: float
    infra_per_active_user_rub: float
    active_users_30d: int
    avg_per_user_rub: float
    median_per_user_rub: float
    rows: list[UserSpend]


def rates(s: Settings, fx: FxRate) -> Rates:
    fashn = s.cost_fashn_credit_usd * fx.rate
    est_in = 3 * s.cost_photo_tokens_est + s.cost_prompt_tokens_est
    pass_rub = (
        est_in * s.cost_neuro_in_usd_mtok + _OUT_TOKENS_EST * s.cost_neuro_out_usd_mtok
    ) / 1_000_000 * fx.rate
    return Rates(
        usd_rub=round(fx.rate, 4),
        usd_rub_source=fx.source,
        usd_rub_at=fx.at.isoformat() if fx.at else None,
        usd_rub_markup_pct=fx.markup_pct,
        sms_rub=s.cost_sms_unit_rub,
        fashn_call_rub=round(fashn, 4),
        neuro_pass_rub_est=round(pass_rub, 4),
        infra_monthly_rub=s.cost_infra_monthly_rub,
    )


def _neuro_cost(
    metas: list[tuple[dict[str, Any] | None, int]], s: Settings, fx: FxRate
) -> tuple[float, int, bool]:
    """(₽, число проходов, всё ли посчитано по факту) для вещей одного человека.

    `metas` — пары (moderation_meta, число кадров). Факт берём из `usage`, накопленного воркером;
    там, где его нет (всё до 2026-09-07), считаем по числу проходов и кадров.
    """
    in_tok = out_tok = 0
    passes = 0
    exact = True
    for meta, photos in metas:
        meta = meta or {}
        usage = meta.get("usage")
        attempts = meta.get("attempts") or []
        # Быстрый текстовый проход картинок не видит и стоит копейки — в vision-проходы не идёт.
        vision_passes = sum(
            1 for a in attempts if isinstance(a, dict) and a.get("pass") != "text_only"
        )
        passes += vision_passes
        if isinstance(usage, dict) and usage.get("calls"):
            in_tok += int(usage.get("in") or 0)
            out_tok += int(usage.get("out") or 0)
            continue
        exact = False
        if not vision_passes:
            continue
        in_tok += vision_passes * (photos * s.cost_photo_tokens_est + s.cost_prompt_tokens_est)
        out_tok += vision_passes * _OUT_TOKENS_EST
    rub = (
        (in_tok * s.cost_neuro_in_usd_mtok + out_tok * s.cost_neuro_out_usd_mtok)
        / 1_000_000
        * fx.rate
    )
    return rub, passes, exact


async def report(
    session: AsyncSession,
    s: Settings,
    fx: FxRate,
    *,
    include_seed: bool = False,
    days: int = 30,
    exclude_phones: list[str] | None = None,
) -> MoneyReport:
    """Полный разбор по всем пользователям. Пагинация — на уровне роутера: суммы и медиана
    считаются по ВСЕЙ базе, иначе «overall» на второй странице означал бы другое, чем на первой.

    `exclude_phones` — префиксы номеров наших собственных аккаунтов. Исключение происходит ДО
    любых сумм: смысл фильтра именно в том, чтобы итог был «без нашего учёта», а не в том, чтобы
    спрятать строки из таблицы, оставив их в общей цифре.
    """
    r = rates(s, fx)
    since = datetime.now(UTC) - timedelta(days=days)

    users_q = select(
        User.id,
        User.phone,
        User.name,
        User.city,
        User.created_at,
        User.is_seed,
        User.deleted_at,
        User.sms_sent,
    )
    if not include_seed:
        users_q = users_q.where(User.is_seed.is_(False))
    all_rows = (await session.execute(users_q.limit(_MAX_ROWS))).all()
    prefixes = exclude_phones or []
    if prefixes:
        users = [u for u in all_rows if not any((u.phone or "").startswith(p) for p in prefixes)]
    else:
        users = list(all_rows)
    excluded_by_phone = len(all_rows) - len(users)
    known = {u.id for u in users}

    # Модерация: полные меты только тех вещей, чей владелец попал в выборку.
    metas: dict[int, list[tuple[dict[str, Any] | None, int]]] = {}
    item_rows = (
        await session.execute(
            select(Item.owner_id, Item.moderation_meta, Item.photos).limit(_MAX_ROWS)
        )
    ).all()
    items_by_user: dict[int, int] = {}
    for owner_id, meta, photos in item_rows:
        if owner_id not in known:
            continue
        metas.setdefault(owner_id, []).append((meta, len(photos or [])))
        items_by_user[owner_id] = items_by_user.get(owner_id, 0) + 1

    tryons: dict[int, int] = {
        int(uid): int(n)
        for uid, n in (
            await session.execute(
                select(TryOnResult.user_id, func.count()).group_by(TryOnResult.user_id)
            )
        ).all()
    }

    # Шаги образа: один вызов fashn на вещь в образе. У неудачного рендера засчитываем ОДИН вызов
    # — нижняя граница: цепочка дошла хотя бы до упавшего слота, а сколько шагов успело пройти,
    # на строке не записано.
    look_ok: dict[int, int] = {
        int(uid): int(n)
        for uid, n in (
            await session.execute(
                select(Look.user_id, func.count(LookItem.id))
                .join(LookItem, LookItem.look_id == Look.id)
                .where(Look.tryon_result_key.is_not(None))
                .group_by(Look.user_id)
            )
        ).all()
    }
    look_failed: dict[int, int] = {
        int(uid): int(n)
        for uid, n in (
            await session.execute(
                select(Look.user_id, func.count())
                .where(Look.tryon_result_key.is_(None), Look.tryon_failed_slot.is_not(None))
                .group_by(Look.user_id)
            )
        ).all()
    }

    packshots: dict[int, int] = {
        int(uid): int(n)
        for uid, n in (
            await session.execute(
                select(WardrobeItem.user_id, func.count())
                .where(WardrobeItem.bg_packshot.is_(True))
                .group_by(WardrobeItem.user_id)
            )
        ).all()
    }

    # Сделки: человек участвует в передаче с любой из двух сторон, и обе стоят нам одинаково.
    # Считаем по обеим, но ОБЩЕЕ число берём отдельным DISTINCT-запросом: сумма по людям
    # посчитала бы каждую сделку дважды и удвоила бы знаменатель себестоимости передачи.
    done_at = func.coalesce(
        Deal.settled_at,
        Deal.receiver_confirmed_at,
        Deal.giver_confirmed_at,
        Deal.accepted_at,
        Deal.created_at,
    )
    deals_by_user: dict[int, int] = {}
    for side in (Deal.giver_id, Deal.receiver_id):
        got = (
            await session.execute(
                select(side, func.count())
                .where(Deal.status == DealStatus.COMPLETED, done_at >= since)
                .group_by(side)
            )
        ).all()
        for uid, n in got:
            if uid in known:
                deals_by_user[int(uid)] = deals_by_user.get(int(uid), 0) + int(n)

    def _deal_scope() -> list[Any]:
        who = or_(Deal.giver_id.in_(known), Deal.receiver_id.in_(known)) if known else None
        base = [Deal.status == DealStatus.COMPLETED]
        return base + ([who] if who is not None else [])

    deals_period = int(
        (
            await session.execute(
                select(func.count(func.distinct(Deal.id))).where(*_deal_scope(), done_at >= since)
            )
        ).scalar()
        or 0
    )
    deals_total = int(
        (
            await session.execute(
                select(func.count(func.distinct(Deal.id))).where(*_deal_scope())
            )
        ).scalar()
        or 0
    )

    rows: list[UserSpend] = []
    exact_rub = 0.0
    for u in users:
        neuro_rub, passes, exact = _neuro_cost(metas.get(u.id, []), s, fx)
        calls = (
            int(tryons.get(u.id, 0))
            + int(look_ok.get(u.id, 0))
            + int(look_failed.get(u.id, 0))
            + int(packshots.get(u.id, 0))
        )
        fashn_rub = calls * r.fashn_call_rub
        # Кодов не может быть ноль: аккаунт существует, потому что человек ввёл код. Счётчик
        # заведён 2026-09-07, у всех, кто зарегистрировался раньше, он нулевой — берём минимум.
        sms_count = max(int(u.sms_sent or 0), 1)
        mandatory = sms_count * r.sms_rub
        total = mandatory + neuro_rub + fashn_rub
        if exact:
            exact_rub += neuro_rub
        rows.append(
            UserSpend(
                user_id=u.id,
                name=u.name,
                city=u.city,
                created_at=u.created_at,
                is_seed=bool(u.is_seed),
                deleted=u.deleted_at is not None,
                sms_count=sms_count,
                items=items_by_user.get(u.id, 0),
                neuro_passes=passes,
                tryons=int(tryons.get(u.id, 0)),
                look_calls=int(look_ok.get(u.id, 0)) + int(look_failed.get(u.id, 0)),
                packshots=int(packshots.get(u.id, 0)),
                deals_period=deals_by_user.get(u.id, 0),
                mandatory_rub=round(mandatory, 2),
                neuro_rub=round(neuro_rub, 2),
                fashn_rub=round(fashn_rub, 2),
                total_rub=round(total, 2),
                neuro_exact=exact,
            )
        )

    rows.sort(key=lambda x: (-x.total_rub, x.user_id))
    neuro_total = sum(x.neuro_rub for x in rows)
    fashn_total = sum(x.fashn_rub for x in rows)
    mandatory_total = sum(x.mandatory_rub for x in rows)
    spend_total = mandatory_total + neuro_total + fashn_total

    active = await _active_30d(session, include_seed=include_seed)
    totals = sorted(x.total_rub for x in rows)
    median = totals[len(totals) // 2] if totals else 0.0

    return MoneyReport(
        rates=r,
        users_total=len(rows),
        users_counted=len(rows),
        spend_total_rub=round(spend_total, 2),
        mandatory_total_rub=round(mandatory_total, 2),
        neuro_total_rub=round(neuro_total, 2),
        fashn_total_rub=round(fashn_total, 2),
        neuro_exact_share=round(exact_rub / neuro_total, 3) if neuro_total > 0 else 1.0,
        deals_period=deals_period,
        deals_total=deals_total,
        days=days,
        cost_per_deal_rub=round(spend_total / deals_total, 2) if deals_total else 0.0,
        excluded_by_phone=excluded_by_phone,
        infra_monthly_rub=r.infra_monthly_rub,
        infra_per_active_user_rub=round(r.infra_monthly_rub / active, 2) if active else 0.0,
        active_users_30d=active,
        avg_per_user_rub=round(spend_total / len(rows), 2) if rows else 0.0,
        median_per_user_rub=round(median, 2),
        rows=rows,
    )


async def _active_30d(session: AsyncSession, *, include_seed: bool) -> int:
    """Сколько людей за 30 дней что-то делали. Нужно ровно для одной строки — «доля постоянных
    расходов на активного»; делить 2800 ₽ на всех зарегистрированных когда-либо бессмысленно."""
    since = datetime.now(UTC) - timedelta(days=30)
    q = select(func.count(func.distinct(User.id))).where(User.created_at.is_not(None))
    q = q.where(
        User.id.in_(
            select(Item.owner_id).where(Item.created_at >= since).union(
                select(TryOnResult.user_id).where(TryOnResult.created_at >= since),
                select(Look.user_id).where(Look.created_at >= since),
                select(WardrobeItem.user_id).where(WardrobeItem.created_at >= since),
            )
        )
    )
    if not include_seed:
        q = q.where(User.is_seed.is_(False))
    return int((await session.execute(q)).scalar() or 0)
