"""ARQ task: примерка ОБРАЗА цепочкой fashn-вызовов (D-66 §4.1, variant A).

Транспорт по BA-решению: цепочка = до ~120-180с → не держим HTTP, гоним через воркер + WS
(`look:tryon_step` перед каждым проходом, `look:tryon_done`/`look:tryon_partial`/`look:tryon_failed`
в финале). model_image шага N>1 = output шага N-1 — ТОЛЬКО в памяти, промежуточные кадры в S3 не
пишутся (§4.1 trans-border). Фото тела удаляется delete-after-fetch в finally — как в одиночном
try-on (ст.18 ч.5).

Списание (после security-review HIGH 2026-07-24; амендмент D-55 2026-07-29): эндпоинт СПИСЫВАЕТ
атомарно ещё на запросе — charge-токен говорит откуда: "" (промо, бесплатно), "quota"
(бесплатный счётчик wardrobe_tryon_used) или "spend:<key>" (кошелёк LOOK в ledger'е
tryon_credits). Воркер ВОЗВРАЩАЕТ списание при любом неполном успехе — partial и полный провал
бесплатны (§4.1), полный успех оставляет списание. В finally воркер снимает in-flight-лок РУЧНОЙ
примерки — и только его: образ дня ходит по этому же коду, но держит свой `_SLATE_LOCK` и `redis`
сюда не передаёт (см. комментарий у самого `finally`).
"""

from __future__ import annotations

import contextlib
import json
import logging
import time
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Any

from redis.asyncio import Redis
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings, get_settings
from app.core.db import SessionFactory
from app.core.redis import redis as _budget_redis
from app.models.enums import CreditWallet
from app.models.feature_usage import FeatureUsage
from app.models.look import Look
from app.models.tryon_result import TryOnResult
from app.models.user import User
from app.services import (
    analytics,
    billing_service,
    budget,
    consent_gate,
    entitlements,
    fashn_credits,
    free_grants,
    free_guard,
    model_presets,
    push_service,
    render_cache,
)
from app.services.look_tryon import inflight_key
from app.services.storage import StorageProvider, storage_key
from app.services.tryon import AGENT_MAX_GARMENTS, make_tryon_provider
from app.ws.manager import manager

_log = logging.getLogger("swap.look_tryon")

_PNG_MAGIC = b"\x89PNG\r\n\x1a\n"


def _result_meta(data: bytes) -> tuple[str, str]:
    if data[:8] == _PNG_MAGIC:
        return "png", "image/png"
    return "jpg", "image/jpeg"


def _mime_for_key(key: str) -> str:
    return "image/png" if key.lower().endswith(".png") else "image/jpeg"


def _run_source(charge: str) -> str:
    """Откуда прогон — для аналитики «Платных функций» (D-160): `paid` — списан платный лук,
    `free` — бесплатный лук человека, `daily` — «образ дня» и промо (система, не нажатие). Без
    этой метки «успешно» раздела смешивало нажатия «Примерить образ» с автоматикой образа дня."""
    if charge.startswith("spend:"):
        return "paid"
    return "free" if charge == "quota" or charge in _FREE_TOKENS else "daily"


#: Волна 3 (5.3): бюджет тарифа (`budget`) и разовая бесплатная под знак (`grant:tryon_sign`) —
#: оба «бесплатно для неё», оба списываются пошагово из бюджета в воркере.
BUDGET_CHARGE = "budget"
#: Поверхность фоновой примерки для первого образа входа (SPEC-3, шаг 14).
ENTRY_SURFACE = "onboarding"
SIGN_GRANT_CHARGE = "grant:tryon_sign"
_FREE_TOKENS = frozenset({BUDGET_CHARGE, SIGN_GRANT_CHARGE})
#: Сколько раз за жизнь номера бесплатная под знак возвращается после сбоя провайдера (5.3): иначе
#: попытка горела бы на чужом сбое, а без потолка бесплатная превращалась бы в бесконечную.
SIGN_GRANT_REFUNDS_MAX = 2


def spend_token(wallet: CreditWallet, request_key: str) -> str:
    """Токен списания D-55 с кошельком (волна 3, 5.3): возврат идёт туда же, откуда списали."""
    return f"spend:{'tryon' if wallet == CreditWallet.TRYON else 'look'}:{request_key}"


def _spent_from(charge: str) -> tuple[CreditWallet, str]:
    """`spend:<key>` (до волны 3 — всегда кошелёк LOOK) или `spend:<кошелёк>:<key>`."""
    rest = charge.removeprefix("spend:")
    head, sep, tail = rest.partition(":")
    if sep and head in ("tryon", "look"):
        return (CreditWallet.TRYON if head == "tryon" else CreditWallet.LOOK), tail
    return CreditWallet.LOOK, rest


def _actor(user_id: int, charge: str) -> int | None:
    """D-183: человек в строке события — только у прогона, который он нажал сам (`paid`/`free`).
    Образ дня и промо — автоматика системы, не действие человека (§3 спеки аналитики v2)."""
    return None if _run_source(charge) == "daily" else user_id


def _refund_token(charge: str, budget_ctx: dict[str, Any] | None) -> str:
    """Токен возврата: списание запроса, а без него — бюджет тарифа, если он есть."""
    return charge or (BUDGET_CHARGE if budget_ctx is not None else "")


def _charge_token(charge: str | bool) -> str:
    """Норм-форма charge: bool — legacy-джобы, поставленные до амендмента (True = quota)."""
    if charge is True:
        return "quota"
    if charge is False:
        return ""
    return charge


async def _refund(
    sm: async_sessionmaker[AsyncSession],
    user_id: int,
    look_id: int,
    charge: str,
    budget_ctx: dict[str, Any] | None = None,
) -> None:
    """Возврат списания (§4.1: неполный успех — бесплатно) по источнику charge-токена:
    quota → счётчик бесплатного лука; spend:[<кошелёк>:]<key> → SPEND_REVERT в тот кошелёк,
    откуда списали; budget / grant:tryon_sign → компенсирующая строка бюджета (и маркер гранта).

    Идемпотентен ОБОИМИ путями (аудит 2.9): у кредита ключ в журнале, у квоты — флаг
    `Look.tryon_charge_refunded`, выставляемый той же транзакцией, что и декремент. Раньше
    ретрай ARQ-задачи (max_tries=2) возвращал квоту второй раз и дарил лишний бесплатный лук.
    """
    if charge == "quota":
        async with sm() as session, session.begin():
            claimed = await session.execute(
                update(Look)
                .where(Look.id == look_id, Look.tryon_charge_refunded.is_(False))
                .values(tryon_charge_refunded=True)
                .returning(Look.id)
            )
            if claimed.scalar_one_or_none() is None:
                _log.info("look_tryon: квота уже возвращена look=%s — пропускаем", look_id)
                return
            await session.execute(
                update(User)
                .where(User.id == user_id)
                .values(wardrobe_tryon_used=func.greatest(User.wardrobe_tryon_used - 1, 0))
            )
    elif charge.startswith("spend:"):
        wallet, key = _spent_from(charge)
        await billing_service.revert_spend(sm, user_id, key, wallet)
    elif charge in _FREE_TOKENS:
        await _refund_budget(sm, user_id, look_id, charge, budget_ctx)


async def _refund_budget(
    sm: async_sessionmaker[AsyncSession],
    user_id: int,
    look_id: int,
    charge: str,
    ctx: dict[str, Any] | None,
) -> None:
    """Волна 3 (5.3): вернуть списанное из бюджета компенсирующей строкой журнала (`credits` < 0,
    `funding='budget'`) и счётчик в Valkey; бесплатную под знак — ещё и маркером номера, но не
    больше `SIGN_GRANT_REFUNDS_MAX` раз. Идемпотентно флагом `tryon_charge_refunded`, как квота."""
    taken = 0
    async with sm() as session, session.begin():
        claimed = await session.execute(
            update(Look)
            .where(Look.id == look_id, Look.tryon_charge_refunded.is_(False))
            .values(tryon_charge_refunded=True)
            .returning(Look.id)
        )
        if claimed.scalar_one_or_none() is None:
            return
        if ctx is not None:
            taken = int(
                await session.scalar(
                    select(func.coalesce(func.sum(FeatureUsage.credits), 0)).where(
                        FeatureUsage.user_id == user_id,
                        FeatureUsage.ref_id == look_id,
                        FeatureUsage.funding == "budget",
                        FeatureUsage.part == str(ctx["part"]),
                        FeatureUsage.period_key == str(ctx["period_key"]),
                    )
                )
                or 0
            )
            if taken > 0:
                session.add(
                    FeatureUsage(
                        feature="budget_refund",
                        user_id=user_id,
                        calls=0,
                        ref_id=look_id,
                        credits=-taken,
                        part=str(ctx["part"]),
                        plan=str(ctx["plan"]),
                        period_key=str(ctx["period_key"]),
                        funding="budget",
                    )
                )
        if ctx is not None and taken > 0 and ctx.get("plan") == "free" and ctx["part"] == "tryon":
            owner = await session.get(User, user_id)
            if owner is not None:
                await free_grants.add_tryon_spent(
                    session,
                    get_settings(),
                    phone=owner.phone,
                    fallback_anchor=owner.created_at,
                    credits=-taken,
                    now=datetime.now(UTC),
                )
        if charge == SIGN_GRANT_CHARGE:
            user = await session.get(User, user_id)
            if user is not None:
                await free_grants.release_capped(
                    session,
                    get_settings(),
                    phone=user.phone,
                    kind="tryon_sign",
                    cap=SIGN_GRANT_REFUNDS_MAX,
                )
    if ctx is not None and taken > 0:
        await budget.give_back(
            _budget_redis,
            sm,
            user_id=user_id,
            period_key=str(ctx["period_key"]),
            part=str(ctx["part"]),
            credits=taken,
        )


#: Предохранитель провайдера (волна 3, 5.3): серия сбоев подряд — быстрый 503 на входе без
#: списания, иначе один лежащий провайдер сжигал бы бюджет всем в очереди. Счётчик сбоев подряд,
#: успех сбрасывает; окно — чтобы предохранитель не залип навсегда после последнего сбоя.
BREAKER_KEY = "tryon:breaker"
#: Чьи сбои в серии: открывается, только когда падает у нескольких разных людей (гейты 21.10,
#: tester L-6 / security L-4) — иначе один человек повторами (бесплатными благодаря возвратам) на
#: неудачном фото закрывал примерку всем на 5 минут.
BREAKER_USERS_KEY = "tryon:breaker:users"
BREAKER_FAILS = 5
BREAKER_USERS = 3
BREAKER_WINDOW_SEC = 300


async def _breaker_note(ok: bool, user_id: int) -> None:
    with contextlib.suppress(Exception):
        if ok:
            await _budget_redis.delete(BREAKER_KEY, BREAKER_USERS_KEY)
        else:
            pipe = _budget_redis.pipeline(transaction=True)
            pipe.incr(BREAKER_KEY)
            pipe.expire(BREAKER_KEY, BREAKER_WINDOW_SEC)
            pipe.sadd(BREAKER_USERS_KEY, str(user_id))
            pipe.expire(BREAKER_USERS_KEY, BREAKER_WINDOW_SEC)
            await pipe.execute()


#: Свой предохранитель образа одним запросом (security 17.11, M-1). Общий выше его не держит:
#: отказ способа уходит в цепочку, удачная цепочка сбрасывает общий счётчик, а платить приходится
#: и за попытку, и за цепочку. Серия отказов за окно — способ пропускаем полчаса, пишем владельцу.
AGENT_FAILS_KEY = "tryon:agent:fails"
AGENT_OFF_KEY = "tryon:agent:off"
AGENT_FAILS = 5
AGENT_FAILS_WINDOW_SEC = 600
AGENT_OFF_SEC = 1800


async def _agent_off() -> bool:
    try:
        return bool(await _budget_redis.exists(AGENT_OFF_KEY))
    except Exception:  # noqa: BLE001 — Valkey лежит: пробуем способ, цепочка подстрахует
        return False


async def _agent_fail_note() -> None:
    try:
        pipe = _budget_redis.pipeline(transaction=True)
        pipe.incr(AGENT_FAILS_KEY)
        pipe.expire(AGENT_FAILS_KEY, AGENT_FAILS_WINDOW_SEC, nx=True)
        fails, _ = await pipe.execute()
        if int(fails) < AGENT_FAILS:
            return
        if not await _budget_redis.set(AGENT_OFF_KEY, "1", nx=True, ex=AGENT_OFF_SEC):
            return
        await _budget_redis.delete(AGENT_FAILS_KEY)
    except Exception:  # noqa: BLE001
        return
    _log.warning(
        "look_tryon: образ одним запросом отключён на %s с после серии отказов", AGENT_OFF_SEC
    )
    with contextlib.suppress(Exception):
        from app.services import tg_bot_service

        await tg_bot_service.notify_ops(
            get_settings(),
            f"fashn: образ одним запросом отказал {AGENT_FAILS} раз за "
            f"{AGENT_FAILS_WINDOW_SEC // 60} мин, на {AGENT_OFF_SEC // 60} мин идём цепочкой. "
            "Если повторяется — TRYON_LOOK_MODE=chain в backend и worker.",
        )


async def breaker_open(redis: Redis) -> bool:
    """Провайдер сейчас лежит: серия сбоев у нескольких разных людей. Valkey недоступен — не
    открыт: бюджет и так fail-closed, второй замок на том же Valkey ничего не добавит."""
    try:
        raw = await redis.get(BREAKER_KEY)
        people = await redis.scard(BREAKER_USERS_KEY)  # type: ignore[misc]
    except Exception:  # noqa: BLE001
        return False
    return raw is not None and int(raw) >= BREAKER_FAILS and int(people) >= BREAKER_USERS


#: «Удалить моё фото» (волна 3, 5.7; ux 20.10): идущая цепочка на этом фото останавливается с
#: возвратом, а кадр её тела не сохраняется. Ставит `DELETE /wardrobe/model`, читает воркер перед
#: каждым шагом и перед записью кадра. Час — дольше любой цепочки.
FORGOTTEN_KEY = "tryon:forgotten:{key}"
FORGOTTEN_TTL = 3600


async def _body_forgotten(body_key: str) -> bool:
    if model_presets.is_preset_key(body_key):
        return False
    try:
        return bool(await _budget_redis.exists(FORGOTTEN_KEY.format(key=body_key)))
    except Exception:  # noqa: BLE001 — метка, не правда: файла всё равно уже нет
        return False


def _render_permitted(user: User | None, body_key: str) -> bool:
    """Можно ли ещё отдавать эту цепочку зарубежному провайдеру (D-122).

    Вопрос ровно один — согласие, и задаётся он про ТУ картинку тела, с которой цепочка реально
    работает, а не про ту фигуру, что выбрана у человека сейчас. Разница не теоретическая: он мог
    переключиться на пресет посреди цепочки, а наружу всё это время едет его собственное фото,
    потому что `body_key` впечатан в задачу при постановке.

    Перечитываем на каждом шаге, а не доверяем снимку на момент постановки: между шагами проходят
    минуты, и решать по устаревшему состоянию значит отправить за границу то, на что разрешения
    уже нет. Один SELECT против двадцатисекундного платного вызова — цена не обсуждается.

    Согласие отзывается в любой момент: переключатель «Сервисы за рубежом» в «Данных и
    приватности» (волна 7), поэтому между шагами цепочки флаг вполне может уйти в `false`.

    ФИГУРУ ЗДЕСЬ БОЛЬШЕ НЕ СВЕРЯЕМ (D-123). Раньше цепочка, начатая на прежней фигуре,
    выбрасывала свой результат: смена фигуры сбрасывала сегодняшние кадры и заказывала новую
    цепочку, а старая дописала бы кадр на отвергнутой фигуре. Теперь смена фигуры сегодняшний
    образ не трогает вовсе, второй цепочки не бывает — и выбросить результат означало бы оставить
    человека вообще без картинки на сутки, уже за неё заплатив.
    """
    # Волна 0 SWAP 2.0 (§3.7): одно правило на все зарубежные пути — `consent_gate`.
    return consent_gate.foreign_allowed(user, "tryon_body", body_key=body_key)


async def _render_still_permitted(
    sm: async_sessionmaker[AsyncSession], user_id: int, body_key: str
) -> bool:
    """`_render_permitted` со свежим чтением юзера — для проверок между шагами цепочки."""
    async with sm() as session:
        return _render_permitted(await session.get(User, user_id), body_key)


def _funding(charge: str) -> str:
    """Чем оплачен прогон (волна 0, `feature_usage.funding`): `d55` — списан платный лук,
    `free` — бесплатный лук и образ дня, `promo` — промо-окно. Пересборка бюджетов 2.0 суммирует
    только `budget`, поэтому вызовы, оплаченные пакетами D-55, бюджет тарифа не съедают."""
    if charge.startswith("spend:"):
        return "d55"
    return "free" if charge in ("quota", "") else "promo"


async def _record_usage(
    sm: async_sessionmaker[AsyncSession],
    *,
    kind: str,
    user_id: int,
    look_id: int,
    calls: int,
    credits_per_call: int = 0,
    model: str | None = None,
    funding: str | None = None,
    part: str = "look",
    plan: str | None = None,
    period_key: str | None = None,
) -> bool:
    """D-138 (draft): строка журнала расхода — сколько вызовов fashn РЕАЛЬНО ушло за эту цепочку.

    Пишется при любом исходе, включая `stale` и частичный провал: деньги провайдеру уже
    заплачены, и журнал — про них, а не про то, получил ли человек кадр. Считает ВЫЗОВЫ, а не
    удачные шаги: упавший у провайдера шаг — тоже вызов (06 §2.6: «индекс failed_slot + 1»);
    шаг, не дошедший до провайдера (вещь удалили до `storage.get`), — нет.

    Своей транзакцией и под `try`: учёт не имеет права уронить цепочку — крах здесь означал бы
    возврат честно потраченного кредита компенсацией в `process_look_tryon`.
    """
    if calls <= 0:
        return True
    settings = get_settings()
    credits = calls * credits_per_call
    try:
        async with sm() as session, session.begin():
            session.add(
                FeatureUsage(
                    feature=kind,
                    user_id=user_id,
                    calls=calls,
                    ref_id=look_id,
                    # Волна 0 SWAP 2.0 (§2.1): кредиты, провайдер и часть бюджета пишутся сразу.
                    provider="fashn" if credits_per_call else None,
                    model=model,
                    credits=credits,
                    part=part,
                    plan=plan,
                    period_key=period_key,
                    funding=funding,
                    cost_usd_micro=fashn_credits.cost_usd_micro(credits, settings)
                    if credits
                    else None,
                )
            )
    except Exception:  # noqa: BLE001
        _log.exception(
            "look_tryon: учёт расхода не записан kind=%s look=%s calls=%s", kind, look_id, calls
        )
        return False
    if credits > 0:
        await _count_free_spend(sm, user_id, plan, funding, credits, part)
        if plan == "free" and part == "tryon" and funding == "budget":
            await _phone_tryon(sm, user_id, credits)
    return True


async def _phone_tryon(sm: async_sessionmaker[AsyncSession], user_id: int, credits: int) -> None:
    """Примерки бесплатной по номеру (SPEC-2, шаг 8, D8): расход ложится и в окно номера; возврат
    при сбое вычитает его (`_refund_budget`). Ошибка учёта цепочку не роняет."""
    try:
        async with sm() as session, session.begin():
            user = await session.get(User, user_id)
            if user is None:
                return
            await free_grants.add_tryon_spent(
                session,
                get_settings(),
                phone=user.phone,
                fallback_anchor=user.created_at,
                credits=credits,
                now=datetime.now(UTC),
            )
    except Exception:  # noqa: BLE001
        _log.warning("look_tryon: примерка не учтена по номеру user=%s", user_id)


async def _count_free_spend(
    sm: async_sessionmaker[AsyncSession],
    user_id: int,
    plan: str | None,
    funding: str | None,
    credits: int,
    part: str | None = None,
) -> None:
    """Суточный предохранитель бесплатных (SPEC-2, шаг 8). Прогон без бюджета на `free` бывает и у
    платной на готовой фигуре — тариф тогда уточняем по базе. Ошибка учёта цепочку не роняет."""
    if not free_guard.is_free_spend(plan, funding, part):
        return
    try:
        if plan is None:
            async with sm() as session:
                plan = (await entitlements.plan_of(session, user_id)).plan
            if plan != "free":
                return
        await free_guard.add(_budget_redis, get_settings(), credits)
    except Exception:  # noqa: BLE001
        _log.warning("look_tryon: предохранитель не учёл расход user=%s", user_id)


async def process_look_tryon(
    sm: async_sessionmaker[AsyncSession],
    storage: StorageProvider,
    *,
    user_id: int,
    look_id: int,
    body_key: str,
    plan: list[dict[str, Any]],  # [{wardrobe_item_id, slot, fashn_category, garment_key}]
    charge: str | bool = "",  # "" | "quota" | "spend:<key>" (bool — legacy-джобы)
    redis: Redis | None = None,  # снятие лока РУЧНОЙ примерки; None у всех остальных вызывающих
    persist_model: bool = False,  # §3.3: модель ПОСТОЯННАЯ — не удалять после прогона
    generation_mode: str | None = None,  # §3.3: режим на вызов; None — из настроек
    kind: str = "tryon_look",  # D-138 (draft): строка листа «Фичи» — tryon_look | daily_look
    # SWAP 2.0, волна 1 (§2.4 п. 5): часть и источник оплаты в строке расхода для потоков без
    # бюджета тарифа — вход (`{"part": "onboarding", "funding": "free"}`). None — как раньше.
    usage: dict[str, str] | None = None,
    # Волна 3 (5.3): бюджет тарифа до воркера — `{part, period_key, plan, allowance, expire_at}`.
    budget_ctx: dict[str, Any] | None = None,
    # Волна 3 (5.5): ключ пуша готового кадра и «не слать, пока она в приложении».
    ready_push: str = "look:tryon_done",
    quiet_if_active: bool = False,
    fail_push: bool = True,
    # Вход (§2.4 п. 6): частичный кадр там — сбой и повтор, пуш «не вышла», а не «собралось не всё».
    partial_push: str = "look:tryon_partial",
    # Пуш о готовом кадре в тихие часы — утром, а не никогда (вход, сверка 26.10).
    defer_quiet: bool = False,
) -> None:
    token = _charge_token(charge)
    try:
        try:
            await _process_look_tryon(
                sm,
                storage,
                user_id=user_id,
                look_id=look_id,
                body_key=body_key,
                plan=plan,
                charge=token,
                persist_model=persist_model,
                generation_mode=generation_mode,
                kind=kind,
                budget_ctx=budget_ctx,
                usage=usage,
                ready_push=ready_push,
                quiet_if_active=quiet_if_active,
                fail_push=fail_push,
                partial_push=partial_push,
                defer_quiet=defer_quiet,
            )
        except BaseException as exc:
            # BaseException, а не Exception (security review 2026-08-19, M-8): `CancelledError`
            # наследуется от BaseException, поэтому убийство задачи по `job_timeout` ARQ или
            # редеплой Coolify посреди цепочки проскакивали мимо этого обработчика — списание не
            # возвращалось, `look:tryon_failed` не уходил, человек оставался без образа и без
            # кредита. Синхронная примерка 1.x ловила BaseException ровно по этой причине;
            # сюда правку не донесли.
            #
            # Аудит 2.5: компенсация ВНЕ цикла шагов. Внутри `_process_look_tryon` возврат делался
            # только в двух ветках (ноль шагов и частичный успех), а падение на чтении фото тела,
            # на заливке результата или на записи в БД уносило списание молча: кредит потрачен,
            # картинки нет, события клиенту нет — человек смотрит в спиннер.
            _log.exception(
                "look_tryon crashed user=%s look=%s — возвращаем списание", user_id, look_id
            )
            with contextlib.suppress(Exception):
                await _set_render_state(sm, user_id, look_id, "failed")
            refund = _refund_token(token, budget_ctx)
            if refund:
                try:
                    await _refund(sm, user_id, look_id, refund, budget_ctx)
                except Exception:
                    # Возврат не прошёл — вот ЭТО надо ретраить: иначе списание потеряно молча.
                    # Пробрасываем, ARQ попробует ещё раз (возврат идемпотентен).
                    _log.exception("look_tryon: возврат списания не прошёл look=%s", look_id)
                    raise
            with contextlib.suppress(Exception):
                await manager.send_to_user(
                    user_id, {"type": "look:tryon_failed", "look_id": look_id, "slot": None}
                )
            # Пуш о состоянии примерки (D-129 D1). Цепочка идёт 120-180 секунд — человек за это
            # время успевает уйти из приложения, и WS до него уже не достаёт. Текст один на обе
            # платформы и только про ФАКТ состояния: ни цен, ни «купи ещё», ни размеров и
            # посадки (Apple 3.1.1(a) + минимизация ПД в privacy.md).
            if fail_push:
                await push_service.notify(
                    sm,
                    user_ids=[user_id],
                    event_type="look:tryon_failed",
                    entity_id=look_id,
                    skip_active=quiet_if_active,
                )
            # Обычное исключение наружу НЕ пробрасываем: ретрай ARQ всё равно обречён (фото тела
            # удалено в finally первой попытки), а списание уже возвращено и клиент уведомлён.
            #
            # А вот не-`Exception` (CancelledError, KeyboardInterrupt, SystemExit) обязан лететь
            # дальше: проглоченная отмена означает, что задача НЕ отменилась — воркер не сможет
            # завершиться, а `asyncio` считает такое подавление ошибкой. Компенсация к этому
            # моменту уже сделана, так что пробрасывать безопасно.
            if not isinstance(exc, Exception):
                raise
    finally:
        # Лок ручной примерки снимаем при ЛЮБОМ исходе — иначе юзер залипнет до TTL.
        #
        # ⚠️ И только СВОЙ. `inflight_key` ставит один-единственный вызывающий —
        # `POST /wardrobe/looks/{id}/tryon`, и снимать его вправе только его же цепочка. Образ
        # дня ходит по этому же коду, но держит свой лок (`_SLATE_LOCK`) и `redis` сюда НЕ
        # передаёт: пока передавал, он стирал лок ручной примерки, которого не ставил, — и две
        # цепочки одного человека уходили к fashn одновременно. Это ровно то, что лечили инцидентом
        # 2026-08-25 (см. `run_daily_look_render`): 22с в одиночку против 60+ вдвоём, а брошенная
        # по таймауту цепочка всё равно оплачена.
        if redis is not None:
            with contextlib.suppress(Exception):
                await redis.delete(inflight_key(user_id))


async def _maybe_week_video(user_id: int, look_id: int) -> None:
    """Видео образа недели (владелец 26.10: «так же, как видео на онбординге»): по готовому полному
    кадру субботнего образа, если тариф даёт видео и лимит срока не выбран. Не поставилось — образ
    остаётся фото; лимит воркер видео перепроверяет сам."""
    from app.workers import enqueue, look_video  # noqa: PLC0415 — воркеры импортируют друг друга

    if not get_settings().week_video_enabled:
        return
    async with SessionFactory() as session:
        look = await session.get(Look, look_id)
        if (
            look is None
            or look.kind != "week"
            or look.render_state != "ready"
            or look.video_state is not None
            or not look.tryon_result_key
        ):
            return
        user = await session.get(User, user_id)
        if user is None or user.deleted_at is not None:
            return
        if await look_video.week_video_funding(session, user) is None:
            return
    try:
        await enqueue.enqueue_look_video(user_id, look_id)
    except Exception:  # noqa: BLE001 — без видео образ остаётся фото
        _log.warning("week video enqueue failed look=%s", look_id)
        return
    async with SessionFactory() as session, session.begin():
        await session.execute(
            update(Look)
            .where(Look.id == look_id, Look.video_state.is_(None))
            .values(video_state="queued")
        )


async def _count_opening(user_id: int, look_id: int) -> None:
    """SWAP 2.0, волна 1 (§5.2): засчитать бесплатное утро «образ на ней» по ГОТОВОМУ кадру, один
    раз за день образа. Только людям 2.0: старый путь образа дня иначе заранее съел бы им
    бесплатные утра до релиза. Платным — не считаем (их держит бюджет тарифа). Сбой учёта не
    роняет готовую примерку."""
    settings = get_settings()
    try:
        async with SessionFactory() as session, session.begin():
            user = await session.get(User, user_id)
            look = await session.get(Look, look_id)
            if user is None or look is None or look.daily_on is None:
                return
            if look.render_state not in ("ready", "partial"):
                return
            if (await entitlements.plan_of(session, user.id)).plan != "free":
                return
            # SPEC-2, шаг 5: образ на своём фото — один в местную неделю; неделя — по дню образа.
            await free_grants.bump_week_look(
                session,
                settings,
                phone=user.phone,
                week=entitlements.week_of(look.daily_on),
                day=look.daily_on.isoformat(),
            )
    except Exception:  # noqa: BLE001
        _log.warning("daily look opening not counted user=%s look=%s", user_id, look_id)


async def _set_render_state(
    sm: async_sessionmaker[AsyncSession], user_id: int, look_id: int, state: str
) -> None:
    """SWAP 2.0, волна 1 (§2.4 п. 6): статус примерки в `looks.render_state`. Раньше «идёт» жило
    только меткой в Valkey, а провал на первом шаге вообще не оставлял следа в базе — экранам
    входа и «Сегодня» (9д / 9л) нечего было читать. `user_id` в условии — по той же причине, что
    у записи кадра: задача приходит снаружи."""
    async with sm() as session, session.begin():
        await session.execute(
            update(Look)
            .where(Look.id == look_id, Look.user_id == user_id)
            .values(render_state=state)
        )


@dataclass(frozen=True)
class _AgentOutcome:
    """Чем кончилась попытка собрать образ одним запросом (SPEC-2, шаг 11)."""

    #: Готовый кадр; `None` — не пробовали или не вышло.
    frame: bytes | None = None
    #: Бюджет тарифа за этот образ уже взят.
    charged: bool = False
    #: Согласие отозвано или фото удалено: дальше не идём вовсе.
    stale: bool = False
    body_gone: bool = False
    #: На новый способ не хватило бюджета — на цепочку не хватит тем более.
    out_of_budget: bool = False

    @property
    def stop(self) -> bool:
        return self.frame is not None or self.stale or self.out_of_budget


_AGENT_MODEL = "agent-images"


async def _agent_look(
    sm: async_sessionmaker[AsyncSession],
    storage: StorageProvider,
    provider: Any,
    settings: Settings,
    *,
    user_id: int,
    look_id: int,
    body_key: str,
    steps: list[dict[str, Any]],
    base: bytes,
    base_mime: str,
    dressed: bool,
    generation_mode: str | None,
    kind: str,
    funding: str,
    usage_part: str,
    budget_ctx: dict[str, Any] | None,
) -> _AgentOutcome:
    """Образ одним запросом `/v1/agent/images` вместо цепочки. Пробуем, когда путь включён
    (`TRYON_LOOK_MODE=agent`), вещей осталось хотя бы две (одну `tryon-max` надевает надёжнее) и
    цена режима известна. Порядок тот же, что у шага цепочки: согласие → вещи → бюджет → строка
    расхода → провайдер. Любой сбой провайдера — пустой исход, образ уходит в цепочку."""
    credits = fashn_credits.agent_credits(generation_mode, settings)
    run_look = getattr(provider, "run_look", None)
    if (
        settings.tryon_look_mode != "agent"
        or credits is None
        or run_look is None
        or not 2 <= len(steps) <= AGENT_MAX_GARMENTS
        or await _agent_off()
    ):
        return _AgentOutcome()
    if not await _render_still_permitted(sm, user_id, body_key):
        return _AgentOutcome(stale=True)
    if await _body_forgotten(body_key):
        return _AgentOutcome(stale=True, body_gone=True)
    garments: list[tuple[bytes, str, str]] = []
    for step in steps:
        try:
            data = await storage.get(str(step["garment_key"]))
        except Exception:  # noqa: BLE001 — вещь удалили: цепочка разберётся сама, как раньше
            return _AgentOutcome()
        garments.append((data, _mime_for_key(str(step["garment_key"])), str(step["slot"])))
    charged = False
    if budget_ctx is not None:
        try:
            await budget.take(
                _budget_redis,
                sm,
                user_id=user_id,
                period_key=str(budget_ctx["period_key"]),
                part=str(budget_ctx["part"]),
                credits=credits,
                allowance=int(budget_ctx["allowance"]),
                expire_at=datetime.fromisoformat(str(budget_ctx["expire_at"])),
            )
        except budget.BudgetExceeded:
            return _AgentOutcome(out_of_budget=True)
        charged = True
    with contextlib.suppress(Exception):
        await manager.send_to_user(
            user_id,
            {
                "type": "look:tryon_step",
                "look_id": look_id,
                "step": 1,
                "total": 1,
                "slot": str(steps[-1]["slot"]),
            },
        )
    await _record_usage(
        sm,
        kind=kind,
        user_id=user_id,
        look_id=look_id,
        calls=1,
        credits_per_call=credits,
        model=_AGENT_MODEL,
        funding="budget" if budget_ctx else funding,
        part=str(budget_ctx["part"]) if budget_ctx else usage_part,
        plan=str(budget_ctx["plan"]) if budget_ctx else None,
        period_key=str(budget_ctx["period_key"]) if budget_ctx else None,
    )
    try:
        frame = await run_look(
            model=base,
            model_mime=base_mime,
            garments=garments,
            dressed=dressed,
            generation_mode=generation_mode,
        )
    except Exception:  # noqa: BLE001 — экспериментальный способ отказал: запасной ход, цепочка
        _log.warning("look_tryon agent failed user=%s look=%s → chain", user_id, look_id)
        await _breaker_note(ok=False, user_id=user_id)
        await _agent_fail_note()
        return _AgentOutcome(charged=charged)
    await _breaker_note(ok=True, user_id=user_id)
    return _AgentOutcome(frame=frame, charged=charged)


async def _process_look_tryon(
    sm: async_sessionmaker[AsyncSession],
    storage: StorageProvider,
    *,
    user_id: int,
    look_id: int,
    body_key: str,
    plan: list[dict[str, Any]],
    charge: str,
    persist_model: bool = False,
    generation_mode: str | None = None,
    kind: str = "tryon_look",
    budget_ctx: dict[str, Any] | None = None,
    usage: dict[str, str] | None = None,
    ready_push: str = "look:tryon_done",
    quiet_if_active: bool = False,
    fail_push: bool = True,
    # Вход (§2.4 п. 6): частичный кадр там — сбой и повтор, пуш «не вышла», а не «собралось не всё».
    partial_push: str = "look:tryon_partial",
    defer_quiet: bool = False,
) -> None:
    """`budget_ctx` — поток SWAP 2.0 (волна 0, §2.3): `{part, period_key, plan, allowance,
    expire_at}`. Тогда каждый шаг списывается из бюджета тарифа ПЕРЕД вызовом провайдера, а строки
    расхода несут `funding='budget'`, тариф и период. Старые потоки (`charge` D-55, квота, промо,
    образ дня до 2.0) идут без него, как раньше."""
    settings = get_settings()
    provider = make_tryon_provider(settings)
    total = len(plan)
    started = time.monotonic()
    calls_made = 0  # D-138 (draft): сколько раз реально позвали провайдера (включая упавший шаг)
    # Волна 0 SWAP 2.0 (§2.1): строка расхода на КАЖДЫЙ вызов и ДО вызова — кредит уплачен по
    # факту отправки, а редеплой или `CancelledError` посреди двадцатисекундного вызова (урок
    # 2026-08-25) не теряют строку. `recorded` — сколько вызовов уже легло в журнал; остаток
    # (запись упала) досверяется в `finally` одной строкой.
    recorded = 0
    # D-189: образ = одна примерка, бюджет берётся один раз. Остальные вызовы цепочки честно в
    # журнале расхода, но с `funding='incl'`: бюджет считает только `budget` (`spent_in_db`).
    run_charged = False
    credits_per_call = fashn_credits.credits_for(generation_mode, settings)
    funding = "budget" if budget_ctx else _funding(charge)
    # Чем возвращать при сбое. Образ дня платной идёт с `charge=""`, но объём списывается из
    # бюджета: без этого токена упавший утренний образ тратил объём, а оферта 2.2 п. 2.3 обещает
    # обратное (security 17.11, H-2). `charge` для кэша кадров и аналитики не трогаем.
    refund = _refund_token(charge, budget_ctx)
    usage_part = "look"
    if usage is not None and budget_ctx is None:
        funding = usage.get("funding", funding)
        usage_part = usage.get("part", usage_part)
    _log.info(
        "look_tryon start user=%s look=%s steps=%s charge=%s",
        user_id,
        look_id,
        total,
        charge or "promo",
    )

    model_bytes: bytes | None = None
    model_mime = ""
    done_steps = 0
    failed_slot: str | None = None
    stale = False
    cache_hit_steps = 0
    # Цепочка встала, потому что вещь удалили (человек сам, посреди примерки), а не потому, что
    # отказал провайдер. HR5 2026-10-19 (auth M-2): частичный кадр при этом отдаётся, и возврат
    # списания делал примерку бесплатной ручным «удалить вещь посреди цепочки».
    garment_gone = False
    # Её фото удалили посреди цепочки — как снятое согласие, только состояние «не вышло».
    body_gone = False
    with contextlib.suppress(Exception):
        await _set_render_state(sm, user_id, look_id, "rendering")
    try:
        body = await storage.get(body_key)
        model_bytes, model_mime = body, _mime_for_key(body_key)
        # Волна 0 SWAP 2.0 (§2.4): кэш цепочки. Новый образ стартует с самого длинного уже
        # нарисованного префикса «тело + первые k вещей» и не платит за него. Ключ — тело (sha
        # байтов), модель, режим и упорядоченные (вещь, файл, категория) шагов.
        mode = generation_mode or settings.tryon_generation_mode
        body_sha = render_cache.body_hash(body)
        own_photo = not model_presets.is_preset_key(body_key)
        # Кэш кадров тела (волна 0) — всем: срок кэша описан в privacy.
        cache_on = True
        # Подпись волны 0 (tester MAJOR-2б): кадры пишем только с ПОСТОЯННОГО тела (образ дня на
        # выбранной фигуре). Ручная примерка идёт на разовом фото `tryon-src/`, которое удаляется
        # сразу после прогона (D-37): его кадры пригодились бы только при повторной загрузке
        # байт-в-байт того же снимка, а лежали бы 14 дней. Читать кэш ей можно: на готовой
        # фигуре байты совпадают с образом дня, и это честная экономия.
        cache_write = cache_on and persist_model
        step_ids = [
            (int(p.get("wardrobe_item_id") or 0), str(p["garment_key"]), str(p["fashn_category"]))
            for p in plan
        ]
        prefixes = [render_cache.prefix_key(step_ids[: n + 1]) for n in range(total)]
        # Подпись волны 0 (tester MAJOR-2а): оплаченный прогон (кредит D-55 или квота) последний
        # шаг рисует ВСЕГДА. Полное попадание отдавало бы прежний кадр за списанный кредит, а
        # раньше за те же деньги рисовался новый. Префикс до последнего шага по-прежнему берём из
        # кэша. Бюджет 2.0 (`budget_ctx`) списывает пошагово — там полное попадание просто ничего
        # не стоит.
        lookup_keys = prefixes[: total - 1] if charge else prefixes
        hit = (
            await render_cache.lookup(
                sm,
                storage,
                user_id=user_id,
                body=body_sha,
                model_id=settings.tryon_model_id,
                mode=mode,
                prefix_keys=lookup_keys,
            )
            if cache_on
            else None
        )
        if hit is not None:
            cache_hit_steps, frame = hit
            model_bytes, model_mime = frame, _result_meta(frame)[1]
            done_steps = cache_hit_steps
        # Образ одним запросом (SPEC-2, шаг 11): все недостающие вещи сразу, одна цена за образ.
        # Не вышло — тот же образ идёт цепочкой ниже, как раньше.
        agent = await _agent_look(
            sm,
            storage,
            provider,
            settings,
            user_id=user_id,
            look_id=look_id,
            body_key=body_key,
            steps=plan[cache_hit_steps:],
            base=model_bytes,
            base_mime=model_mime,
            dressed=cache_hit_steps > 0,
            generation_mode=generation_mode,
            kind=kind,
            funding=funding,
            usage_part=usage_part,
            budget_ctx=budget_ctx,
        )
        if agent.frame is not None:
            model_bytes, model_mime = agent.frame, _result_meta(agent.frame)[1]
            done_steps = total
            if cache_write:
                ext, ctype = _result_meta(agent.frame)
                await render_cache.store(
                    sm,
                    storage,
                    user_id=user_id,
                    body=body_sha,
                    model_id=settings.tryon_model_id,
                    mode=mode,
                    prefix=prefixes[total - 1],
                    item_ids=[sid[0] for sid in step_ids],
                    frame=agent.frame,
                    ext=ext,
                    content_type=ctype,
                    own_photo=own_photo,
                    body_key=body_key,
                )
        if agent.charged:
            # Бюджет за этот образ уже взят новым способом: запасная цепочка его второй раз не
            # берёт, её вызовы идут в журнал как `incl` — отчёт о деньгах их видит.
            run_charged = True
            funding = "incl"
        stale = agent.stale
        body_gone = agent.body_gone
        if agent.out_of_budget:
            failed_slot = str(plan[cache_hit_steps]["slot"])
        for i, step in enumerate(plan):
            if i < cache_hit_steps or agent.stop:
                continue  # шаг уже нарисован (кэш, образ одним запросом) или цепочке идти нельзя
            # Согласие под СВОИМ фото отозвали, пока цепочка шла — дальше платить и передавать
            # за границу не за что (§3.3, D-122). Проверка перед КАЖДЫМ шагом, включая первый:
            # задача могла пролежать в отложенной очереди минуты (`run_daily_look_render`,
            # `_SLATE_RETRY_SEC`), и за это время человек успевает не только снять галочку, но и
            # передумать обратно. Один запрос к БД на шаг — против двадцатисекундного вызова fashn
            # это не расход.
            #
            # Смена ФИГУРЫ сюда больше не относится (D-123): сегодняшний кадр она не трогает.
            #
            # Спрашиваем про `body_key` — ту самую картинку тела, которая реально едет наружу, а
            # не про то, что выбрано у человека сейчас. Раньше здесь стоял отдельный параметр
            # `expect_model_key` со значением по умолчанию `None` и проверкой «если передали»:
            # то есть гейт 152-ФЗ был выключен по умолчанию, и новый вызывающий, забывший аргумент,
            # молча отключал перечитывание согласия. `body_key` в задаче есть ВСЕГДА и всегда та
            # же картинка — спрашивать больше не про что, а забыть его нельзя.
            #
            # Побочно закрылась ручная примерка: там проверки не было вовсе, и цепочка на своём
            # фото досылала оставшиеся шаги даже после снятия галочки.
            if not await _render_still_permitted(sm, user_id, body_key):
                stale = True
                break
            if await _body_forgotten(body_key):
                stale = body_gone = True
                break
            # Прогресс-событие — украшение: моргнувший Valkey не повод убивать оплаченную цепочку.
            with contextlib.suppress(Exception):
                await manager.send_to_user(
                    user_id,
                    {
                        "type": "look:tryon_step",
                        "look_id": look_id,
                        "step": i + 1,
                        "total": total,
                        "slot": step["slot"],
                    },
                )
            try:
                garment = await storage.get(str(step["garment_key"]))
            except Exception:  # noqa: BLE001 — вещь удалили между постановкой и прогоном
                failed_slot = str(step["slot"])
                garment_gone = True
                break
            if budget_ctx is not None and not run_charged and not agent.charged:
                # Списание из бюджета — после того как вещь прочитана и перед провайдером: шаг,
                # не дошедший до провайдера, бюджет не тратит. Не влезло — цепочка стоп, кадр
                # частичный; API до постановки проверяет «хватит ли на вызов», так что это гонка.
                try:
                    await budget.take(
                        _budget_redis,
                        sm,
                        user_id=user_id,
                        period_key=str(budget_ctx["period_key"]),
                        part=str(budget_ctx["part"]),
                        credits=credits_per_call,
                        allowance=int(budget_ctx["allowance"]),
                        expire_at=datetime.fromisoformat(str(budget_ctx["expire_at"])),
                    )
                except budget.BudgetExceeded:
                    failed_slot = str(step["slot"])
                    break
            run_charged = agent.charged or (
                budget_ctx is not None and bool(budget_ctx.get("per_run"))
            )
            calls_made += 1
            if await _record_usage(
                sm,
                kind=kind,
                user_id=user_id,
                look_id=look_id,
                calls=1,
                credits_per_call=credits_per_call,
                model=settings.tryon_model_id,
                funding=funding,
                part=str(budget_ctx["part"]) if budget_ctx else usage_part,
                plan=str(budget_ctx["plan"]) if budget_ctx else None,
                period_key=str(budget_ctx["period_key"]) if budget_ctx else None,
            ):
                recorded += 1
            if run_charged:
                funding = "incl"
            try:
                output = await provider.run(
                    garment=garment,
                    model=model_bytes,
                    category=str(step["fashn_category"]),
                    garment_mime=_mime_for_key(str(step["garment_key"])),
                    model_mime=model_mime,
                    generation_mode=generation_mode,
                )
            except Exception:  # noqa: BLE001 — провайдер упал: цепочка стоп, частичный результат
                failed_slot = str(step["slot"])
                await _breaker_note(ok=False, user_id=user_id)
                break
            await _breaker_note(ok=True, user_id=user_id)
            model_bytes = output  # output шага N = model шага N+1 (в памяти, не в S3)
            model_mime = _result_meta(output)[1]  # снифаем реальный формат (tester LOW-3)
            done_steps = i + 1
            # Кадр шага — в кэш (§2.4). Согласие на своё фото перечитывается в транзакции
            # вставки (`render_cache.store`): провайдер работал ~20 с, и кадр тела, снятого с
            # согласия за это время, хранить не на что.
            if cache_write:
                ext, ctype = _result_meta(output)
                await render_cache.store(
                    sm,
                    storage,
                    user_id=user_id,
                    body=body_sha,
                    model_id=settings.tryon_model_id,
                    mode=mode,
                    prefix=prefixes[i],
                    item_ids=[sid[0] for sid in step_ids[: i + 1]],
                    frame=output,
                    ext=ext,
                    content_type=ctype,
                    own_photo=own_photo,
                    body_key=body_key,
                )
    finally:
        # delete-after-fetch: сырое фото тела не живёт дольше одной задачи (ст.18 ч.5 / D-37).
        #
        # ⚠️ КРОМЕ постоянной модели (§3.3). Ручная примерка загружает кадр под каждый прогон, и
        # удалять его обязательно. Образ дня рендерится на ВЫБРАННОЙ модели, которая живёт между
        # прогонами: своё фото человек выбрал один раз, а готовая фигура вообще ОБЩАЯ — удалив
        # `models/m.jpg`, мы сломали бы выбор сразу у всех, кто её выбрал.
        if not persist_model:
            with contextlib.suppress(Exception):
                await storage.delete(body_key)
        # Журнал расхода — в `finally`, а не после него (ревью 14 W-7): деньги провайдеру ушли
        # одинаково при stale, провале, успехе — И при вылете из `try` исключением
        # (`_render_still_permitted` упал на БД между шагами, `CancelledError` по `job_timeout`
        # ARQ или редеплой посреди цепочки — инцидент 2026-08-25, когда fashn всё равно списал
        # кредит). `finally` отрабатывает и на `BaseException`; сама запись под `try/except`
        # внутри, цепочку не роняет.
        await _record_usage(
            sm,
            kind=kind,
            user_id=user_id,
            look_id=look_id,
            calls=calls_made - recorded,
            credits_per_call=credits_per_call,
            model=settings.tryon_model_id,
            funding=funding,
            part=str(budget_ctx["part"]) if budget_ctx else usage_part,
            plan=str(budget_ctx["plan"]) if budget_ctx else None,
            period_key=str(budget_ctx["period_key"]) if budget_ctx else None,
        )

    duration = round(time.monotonic() - started, 1)
    # §2.4/§3.9: сколько шагов дал кэш — замер «вызовов на образ ≤ 1,2» (план §7). Событием в
    # журнал аналитики (tester MINOR-5: раньше только строкой лога) и без человека: метрика
    # агрегатная, связывать её с кем-то незачем. Замер — украшение, цепочку не роняет.
    _log.info(
        "look_render_cache user=%s look=%s hit_steps=%s total_steps=%s calls=%s",
        user_id,
        look_id,
        cache_hit_steps,
        total,
        calls_made,
    )
    try:
        async with sm() as session, session.begin():
            analytics.emit(
                session,
                "look_render_cache",
                props={"hit_steps": cache_hit_steps, "total_steps": total, "calls": calls_made},
            )
    except Exception:  # noqa: BLE001
        _log.warning("look_render_cache: событие не записалось look=%s", look_id)

    if stale:
        # Ни кадра, ни события. `tryon_result_key` остаётся пустым — образ снова «ждёт отрисовки»,
        # и когда истечёт redis-маркер, следующее открытие гардероба попробует заново (а под своим
        # фото со снятым согласием — не попробует, и это тот же ответ, только с другой стороны).
        #
        # Слать `look:tryon_failed` нельзя: сюда мы попадаем ровно потому, что человек САМ убрал
        # разрешение отправлять своё фото за границу (D-122; после D-123 других причин у `stale`
        # не осталось). «Примерка не удалась» на это читалось бы как поломка, хотя мы просто
        # послушались — а заодно намекало бы, что стоит потыкать ещё раз.
        #
        # А вот деньги вернуть ОБЯЗАНЫ. Пока согласие перечитывал только образ дня (`charge=""`),
        # платить тут было нечем; теперь проверка стоит на общем пути, и ручная примерка приходит
        # сюда со списанной квотой или потраченным LOOK-кредитом. Кадра человек не получил —
        # значит по §4.1 это бесплатно, как и любой другой неполный успех. Возврат идемпотентен.
        if refund:
            await _refund(sm, user_id, look_id, refund, budget_ctx)
        with contextlib.suppress(Exception):
            await _set_render_state(
                sm, user_id, look_id, "failed" if body_gone else "consent_missing"
            )
        _log.info(
            "look_tryon stale user=%s look=%s: согласие на трансграничную "
            "передачу отозвано, бросили на шаге %s/%s",
            user_id,
            look_id,
            done_steps,
            total,
        )
        return

    if done_steps == 0:
        _log.warning(
            "look_tryon failed user=%s look=%s at first step (%s)", user_id, look_id, failed_slot
        )
        if refund:
            await _refund(sm, user_id, look_id, refund, budget_ctx)  # полный провал (§4.1)
        with contextlib.suppress(Exception):
            await _set_render_state(sm, user_id, look_id, "failed")
        async with sm() as session, session.begin():
            analytics.emit(
                session,
                "look_tryon_failed",
                props={"steps_done": 0, "duration_sec": duration, "source": _run_source(charge)},
                actor=_actor(user_id, charge),
            )
        with contextlib.suppress(Exception):
            await manager.send_to_user(
                user_id, {"type": "look:tryon_failed", "look_id": look_id, "slot": failed_slot}
            )
        if fail_push:
            await push_service.notify(
                sm,
                user_ids=[user_id],
                event_type="look:tryon_failed",
                entity_id=look_id,
                skip_active=quiet_if_active,
            )
        return

    # ≥1 успешный проход → сохраняем последний удачный кадр (полный или частичный результат).
    if model_bytes is None:  # невозможно при done_steps>0; страховка вместо assert (S101)
        # ignore[unreachable]: mypy доказал недостижимость — страховку оставляем СОЗНАТЕЛЬНО,
        # она дешевле, чем разбор молчаливой записи пустого результата в S3.
        return  # type: ignore[unreachable]
    ext, ct = _result_meta(model_bytes)
    result_key = storage_key(ext, "tryon")
    await storage.put(result_key, model_bytes, ct)
    full = done_steps == total

    if not full and charge and not garment_gone:
        # Частичный успех по вине провайдера — бесплатный кадр (§4.1): возвращаем списание
        # (квоту или LOOK-кредит). Полный успех оставляет списание. Вещь удалили посреди цепочки
        # — списание тоже остаётся: кадр отдан, и вызовы fashn до удаления оплачены (HR5 M-2).
        # Образ дня (`charge=""`) частичный кадр не возвращает: кадр сформирован, а оферта 2.2
        # обещает возврат только несформированного (H-2 закрыт полным провалом выше).
        await _refund(sm, user_id, look_id, charge, budget_ctx)

    remaining: int | None = None
    body_gone = await _body_forgotten(body_key)
    async with sm() as session, session.begin():
        user = await session.get(User, user_id)
        if body_gone or not _render_permitted(user, body_key):
            # Согласие сняли на последнем шаге — между проверкой в цикле и этой записью. Окно
            # узкое, но именно оно и решает: попадание в него значит сохранить кадр, собранный из
            # фотографии тела, разрешение на которую человек к этому моменту уже забрал. Проверка
            # здесь, в одной транзакции с записью, закрывает окно целиком.
            #
            # Оплаченный кадр отсюда тоже выбрасывается — и молча это делать нельзя, поэтому
            # возврат стоит ниже, у общего `if stale`. Раньше проверка приходила отдельным
            # параметром ровно с одного, бесплатного пути, и предупреждение «появится платный
            # вызывающий — сделай возврат» висело здесь как обещание; вот он и появился.
            stale = True
        else:
            # Персистентный указатель на результат (§4.1, owner 2026-07-24): LookRead пресайнит
            # его заново на каждом чтении — примерка переживает рестарт приложения и обрыв WS.
            # Лук могли удалить за время цепочки — UPDATE тогда просто не найдёт строку.
            #
            # `user_id` в условии обязателен, хотя пара (look_id, user_id) приезжает из одной
            # задачи. Воркер — единственное место, где кадр пишется в чужую по своей природе
            # строку: он получает id снаружи и до этой строки ни разу не спрашивал, чей это образ.
            # Кто угодно, кто научится поставить задачу с чужим `look_id`, дописал бы фотографию
            # чужого тела в чужой образ, и человек увидел бы её у себя в гардеробе. Условие
            # превращает это в UPDATE, который ничего не найдёт.
            await session.execute(
                update(Look)
                .where(Look.id == look_id, Look.user_id == user_id)
                .values(
                    tryon_result_key=result_key,
                    tryon_failed_slot=failed_slot,
                    # На ком нарисовано — пишется ЗДЕСЬ, потому что потом не восстановить: фигуру
                    # человек меняет, а кадр переживает смену (D-123). Читает CRM «Образы дня»:
                    # композит на своём фото наружу не отдаётся (security review 2026-09-04).
                    rendered_on_preset=model_presets.is_preset_key(body_key),
                    render_state="ready" if full else "partial",
                )
            )
            analytics.emit(
                session,
                "look_tryon_succeeded" if full else "look_tryon_partial",
                props={
                    "steps_done": done_steps,
                    "steps_total": total,
                    "duration_sec": duration,
                    "source": _run_source(charge),
                },
                actor=_actor(user_id, charge),
            )

    if not stale and await _body_forgotten(body_key):
        # «Удалить моё фото» пришло, пока кадр писался (гейты 21.10: security L-2 / tester L-7):
        # удаление собрало кадры до нашей записи — свой кадр убираем сами, как при отзыве.
        async with sm() as session, session.begin():
            await session.execute(
                update(Look)
                .where(
                    Look.id == look_id,
                    Look.user_id == user_id,
                    Look.tryon_result_key == result_key,
                )
                .values(tryon_result_key=None)
            )
        stale = True
        body_gone = True

    if stale:
        # Кадр уже в хранилище, а строки, которая на него сошлётся, не будет — значит он сирота с
        # рождения, и убрать его надо здесь. Не убрали бы — подобрал бы ретеншн-свип `tryon/`, но
        # это ПД (фигура человека в одежде), и сутки лишнего хранения ей ни к чему.
        with contextlib.suppress(Exception):
            await storage.delete(result_key)
        # Кадра нет — значит бесплатно (§4.1). При `full` возврат выше не отрабатывал, а полная
        # цепочка как раз и есть тот случай, когда сюда можно попасть с живым списанием.
        if refund:
            await _refund(sm, user_id, look_id, refund, budget_ctx)
        with contextlib.suppress(Exception):
            await _set_render_state(
                sm, user_id, look_id, "failed" if body_gone else "consent_missing"
            )
        _log.info(
            "look_tryon stale user=%s look=%s: согласие отозвали на последнем шаге, кадр выброшен",
            user_id,
            look_id,
        )
        return

    _log.info(
        "look_tryon %s user=%s look=%s %s/%s %.1fs",
        "ok" if full else "partial",
        user_id,
        look_id,
        done_steps,
        total,
        duration,
    )
    # Результат уже сохранён и списание уже решено — падение на доставке события не должно
    # выглядеть как крах задачи, иначе компенсация вернёт честно потраченный кредит (клиент
    # подхватит результат из БД: Look.tryon_result_key пресайнится заново на чтении).
    event_type = ready_push if full else partial_push
    res = await push_service.notify(
        sm,
        user_ids=[user_id],
        event_type=event_type,
        entity_id=look_id,
        skip_active=quiet_if_active,
    )
    if defer_quiet and res.quiet_retry_after_sec > 0:
        # Тихие часы: пуш уходит утром той же строкой (как «Мудборд готов», волна 5, 9.1).
        from app.workers.enqueue import enqueue_look_push_later

        with contextlib.suppress(Exception):
            await enqueue_look_push_later(user_id, event_type, look_id, res.quiet_retry_after_sec)
    with contextlib.suppress(Exception):
        await manager.send_to_user(
            user_id,
            {
                "type": "look:tryon_done" if full else "look:tryon_partial",
                "look_id": look_id,
                "result_url": storage.url(result_key),
                "steps_done": done_steps,
                "total": total,
                "failed_slot": failed_slot,
                "remaining": remaining,
            },
        )


async def run_look_tryon(
    ctx: dict[str, Any],
    user_id: int,
    look_id: int,
    body_key: str,
    plan: list[dict[str, Any]],
    charge: str | bool,
    budget_ctx: dict[str, Any] | None = None,  # D-189: тариф, `per_run` — один раз за цепочку
) -> None:
    await process_look_tryon(
        SessionFactory,
        ctx["storage"],
        user_id=user_id,
        look_id=look_id,
        body_key=body_key,
        plan=plan,
        charge=charge,
        budget_ctx=budget_ctx,
        redis=ctx.get("redis"),  # arq-коннект — им же снимаем in-flight-лок
    )


#: Один рендер ленты на юзера за раз (см. `run_daily_look_render`). TTL — страховка на жёсткую
#: смерть воркера: без него залипший ключ остановил бы отрисовку до конца суток.
_SLATE_LOCK = "look_tryon:slate:{user_id}"
_SLATE_LOCK_TTL = 900

#: Через сколько повторно проситься в очередь и сколько раз. 20с — типичная длительность одного
#: прохода; 24 попытки дают восемь минут. Ждать столько давно не приходится: в слейте один образ
#: (`SLATE_SIZE`), а цепочка режется капом надеваемых вещей, то есть впереди максимум минута с
#: небольшим. Запас оставлен под другое: в очереди может стоять не соседний образ, а цепочка,
#: залипшая у провайдера, — её отпустит только TTL лока. Дальше сдаёмся, и карточку подберёт
#: обычное восстановление по маркеру.
_SLATE_RETRY_SEC = 20
_SLATE_MAX_ATTEMPTS = 24


async def run_daily_look_render(
    ctx: dict[str, Any],
    user_id: int,
    look_id: int,
    model_key: str,
    plan: list[dict[str, Any]],
    mode: str,
    attempt: int = 0,
    budget_ctx: dict[str, Any] | None = None,
) -> None:
    """§3.3: образ дня на выбранной модели. Модель не удаляется, режим снаружи. У бесплатных без
    списания (утро считает `_count_opening`), у платных — по шагу из бюджета тарифа `budget_ctx`.

    **Цепочки одного юзера идут ПО ОЧЕРЕДИ, а не веером** (инцидент 2026-08-25). Лента ставит на
    отрисовку сразу все свои образы; ARQ запускал их параллельно, и все они попадали в ОДНУ
    внешнюю очередь fashn, где начинали мешать друг другу. Замер той ночи однозначен: один и тот
    же кадр, та же вещь, тот же режим — **22,1с в одиночку против больше 60с втроём**. Третья
    цепочка не уложилась в бюджет ожидания, была брошена в статусе `processing`, и fashn всё
    равно списал за неё кредит: заплатили за результат, который выкинули.

    Ждать в занятом слоте воркера нельзя (он держит всю очередь), поэтому не своя очередь —
    это возврат в конец с отсрочкой, а не блокировка.
    """
    redis = ctx.get("redis")
    lock = _SLATE_LOCK.format(user_id=user_id)
    if redis is not None:
        if not await redis.set(lock, str(look_id), nx=True, ex=_SLATE_LOCK_TTL):
            if attempt >= _SLATE_MAX_ATTEMPTS:
                _log.warning(
                    "daily render user=%s look=%s: очередь занята %s попыток, сдаюсь",
                    user_id,
                    look_id,
                    attempt,
                )
                return
            await redis.enqueue_job(
                "run_daily_look_render",
                user_id,
                look_id,
                model_key,
                plan,
                mode,
                attempt + 1,
                budget_ctx=budget_ctx,
                _defer_by=timedelta(seconds=_SLATE_RETRY_SEC),
            )
            return
    try:
        await process_look_tryon(
            SessionFactory,
            ctx["storage"],
            user_id=user_id,
            look_id=look_id,
            body_key=model_key,
            plan=plan,
            charge="",
            # `redis` НЕ передаём намеренно: единственное, для чего он там нужен, — снять
            # `inflight_key`, лок РУЧНОЙ примерки. Ставит его только `POST .../tryon`, образ дня
            # держит свой `_SLATE_LOCK` (снимается в `finally` ниже) — и, передавая коннект,
            # стирал чужой лок, которого не брал. Человек, запустивший примерку руками, получал
            # снятый предохранитель, и две его цепочки уходили к fashn разом: тот самый случай,
            # против которого этот воркер и выстраивал очередь (инцидент 2026-08-25).
            persist_model=True,
            generation_mode=mode,
            kind="daily_look",  # D-138 (draft): в журнале расхода это «Образ дня», не примерка
            budget_ctx=budget_ctx,
        )
        await _count_opening(user_id, look_id)
        await _maybe_week_video(user_id, look_id)
    finally:
        # Снимаем при ЛЮБОМ исходе: упавшая цепочка не имеет права держать очередь до TTL.
        if redis is not None:
            with contextlib.suppress(Exception):
                await redis.delete(lock)


#: Сколько держится лок «одна цепочка на человека» у фоновой примерки (волна 3, 5.2): тот же ключ,
#: что у слейта «Сегодня» (`_SLATE_LOCK`), — образ дня и примерка одной вещи к fashn не идут разом.
SAVED_LOCK_TTL = _SLATE_LOCK_TTL


def saved_lock_key(user_id: int) -> str:
    return _SLATE_LOCK.format(user_id=user_id)


async def run_tryon_saved(
    ctx: dict[str, Any],
    user_id: int,
    look_id: int,
    body_key: str,
    plan: list[dict[str, Any]],
    charge: str,
    budget_ctx: dict[str, Any] | None,
    surface: str,
    product_id: int | None,
    mode: str,
) -> None:
    """Волна 3 (`14-wave3-spec.md` 5.2–5.5): примерка одной вещи на её фигуре фоном.

    Фигура постоянная (своё фото или готовая) — не удаляется. Пуш готового — свой ключ и только
    если её нет в приложении. Результат: `Look(kind='tryon')` с кадром, а для товара — ещё строка
    `TryOnResult` (иначе `tried_on` и признак `after_tryon` в уходах стали бы ложными). Лок
    цепочки ставит API, снимает задача — только свой."""
    redis = ctx.get("redis")
    sm: async_sessionmaker[AsyncSession] = ctx.get("sm") or SessionFactory
    usage = None
    entry = surface == ENTRY_SURFACE
    if budget_ctx is None:
        # Первый образ входа (SPEC-3, шаг 14) — расход входа: вне предохранителя бесплатных и
        # вне «активности» (её действия, а не наш показ).
        usage = (
            {"part": "onboarding", "funding": "free"}
            if entry
            else {"part": "tryon", "funding": _funding(charge)}
        )
    # Захват запуска (гейты 21.10, security M-1 / tester M-8): в работу — только образ «в очереди».
    # Проваленное с возвратом (свип зависших, отмена при редеплое — ARQ потом повторит задачу,
    # сбой постановки) не оживляем: иначе кадр рисовался бы после возврата денег — примерка
    # бесплатно, второй вызов fashn, пуши «не вышло» и затем «готово».
    async with sm() as session, session.begin():
        claimed = await session.scalar(
            update(Look)
            .where(Look.id == look_id, Look.user_id == user_id, Look.render_state == "queued")
            .values(render_state="rendering")
            .returning(Look.id)
        )
    if claimed is None:
        _log.info("tryon_saved user=%s look=%s: не в очереди, не оживляем", user_id, look_id)
        if redis is not None:
            with contextlib.suppress(Exception):
                held = await redis.get(saved_lock_key(user_id))
                if isinstance(held, bytes):
                    held = held.decode()
                if held == str(look_id):
                    await redis.delete(saved_lock_key(user_id))
        return
    try:
        await process_look_tryon(
            sm,
            ctx["storage"],
            user_id=user_id,
            look_id=look_id,
            body_key=body_key,
            plan=plan,
            charge=charge,
            persist_model=True,
            generation_mode=mode,
            kind="onboarding_look" if entry else "tryon_look",
            usage=usage,
            budget_ctx=budget_ctx,
            ready_push="look:tryon_saved_ready",
            quiet_if_active=True,
            # Сбой фоновой примерки — без пуша: вставка «Не получилось примерить» встанет в ленте,
            # когда вернётся (`pending`; ux-гейт волны 3, п. 4; гейт tester 21.10, M-9).
            fail_push=False,
        )
        await _after_tryon_saved(
            sm, ctx["storage"], user_id, look_id, surface, product_id, bool(charge)
        )
    finally:
        if redis is not None:
            with contextlib.suppress(Exception):
                lock = saved_lock_key(user_id)
                # Коннект ARQ отдаёт байты (`decode_responses` выключен), а API — строки: без
                # приведения сравнение никогда не сходилось, и лок висел весь TTL — следующая
                # примерка 15 минут получала 429.
                held = await redis.get(lock)
                if isinstance(held, bytes):
                    held = held.decode()
                if held == str(look_id):
                    await redis.delete(lock)


async def _after_tryon_saved(
    sm: async_sessionmaker[AsyncSession],
    storage: StorageProvider,
    user_id: int,
    look_id: int,
    surface: str,
    product_id: int | None,
    charged: bool,
) -> None:
    """Готово — строка `TryOnResult` у товара; в любом исходе — серверное `tryon_bg_done` без
    актора (5.8). Сбой учёта не роняет готовую примерку."""
    try:
        async with sm() as session, session.begin():
            look = await session.get(Look, look_id)
            if look is None or look.user_id != user_id:
                return
            ok = look.render_state == "ready" and look.tryon_result_key is not None
            if ok and product_id is not None:
                session.add(
                    TryOnResult(
                        user_id=user_id,
                        shop_product_id=product_id,
                        result_key=str(look.tryon_result_key),
                    )
                )
            analytics.emit(
                session,
                "tryon_bg_done",
                props={
                    "surface": surface,
                    "outcome": "ok" if ok else "refunded" if charged else "fail",
                },
            )
    except Exception:  # noqa: BLE001
        _log.warning("tryon_saved: after-hook failed user=%s look=%s", user_id, look_id)
    if surface in ("stylist", ENTRY_SURFACE):
        await _after_stylist_look(sm, storage, user_id, look_id, entry=surface == ENTRY_SURFACE)


async def _after_stylist_look(
    sm: async_sessionmaker[AsyncSession],
    storage: StorageProvider,
    user_id: int,
    look_id: int,
    *,
    entry: bool = False,
) -> None:
    """Образ Нити «На мне» (SPEC-2, шаг 12): готовый кадр тратит бесплатной образ недели (тот же
    счёт, что у образа дня), а ответ с новым состоянием плитки уходит в сокет тем же событием, что
    сам ответ, — клиент просто заменяет сообщение. Сбой здесь готовый кадр не роняет."""
    from app.models.new_accent import StylistMessage
    from app.services.stylist import thread as stylist_thread

    settings = get_settings()
    try:
        async with sm() as session, session.begin():
            user = await session.get(User, user_id)
            look = await session.get(Look, look_id)
            if user is None or look is None or look.user_id != user_id:
                return
            ready = look.tryon_result_key is not None
            if entry:
                # Образ входа неделю не тратит; время «коллаж → первый образ» — в событие шага.
                from app.services import onboarding3

                onboarding3.first_look_done(session, user, ok=ready)
            elif ready and (await entitlements.plan_of(session, user.id)).plan == "free":
                day = await _on_me_day(look_id) or today_service_day(user, settings)
                await free_grants.bump_week_look(
                    session,
                    settings,
                    phone=user.phone,
                    week=entitlements.week_of(day),
                    day=f"{day.isoformat()}:nit:{look_id}",
                )
            parts = (look.client_req_id or "").split(":")
            if len(parts) != 3 or parts[0] != "nit":
                return
            row = await session.scalar(
                select(StylistMessage).where(
                    StylistMessage.id == int(parts[1]), StylistMessage.user_id == user_id
                )
            )
            if row is None:
                return
            read = (await stylist_thread.read_messages(session, storage, user_id, [row]))[0]
        with contextlib.suppress(Exception):
            await manager.send_to_user(
                user_id, {"type": "stylist:answer", "message": read.model_dump(mode="json")}
            )
    except Exception:  # noqa: BLE001
        _log.warning("stylist look on-me: after-hook failed user=%s look=%s", user_id, look_id)


#: День, по которому бесплатной разрешили «На мне» (ставит `on_me.start`): засчитывается в его
#: неделю, а не в неделю города на момент готового кадра (security 17.11, остаток H-1).
ON_ME_DAY_TTL = 2 * 86_400


def on_me_day_key(look_id: int) -> str:
    return f"stylist:on_me:day:{look_id}"


async def _on_me_day(look_id: int) -> date | None:
    try:
        raw = await _budget_redis.get(on_me_day_key(look_id))
        return date.fromisoformat(str(raw)) if raw else None
    except Exception:  # noqa: BLE001 — нет метки или Valkey лежит: неделя по сегодняшнему городу
        return None


def today_service_day(user: User, settings: Settings) -> date:
    from app.services import today_service

    return today_service.today_of(user, settings, datetime.now(UTC))


#: Чем оплачен запуск — для свипа зависших (у `Look` колонки под это нет): `{charge, budget_ctx}`.
_CHARGE_KEY = "tryon_saved:charge:{look_id}"
_CHARGE_TTL = 2 * 86_400
#: Через сколько `queued` / `rendering` считается зависшей (5.5).
STUCK_AFTER = timedelta(minutes=30)


async def park_charge(
    redis: Redis, look_id: int, charge: str, budget_ctx: dict[str, Any] | None
) -> None:
    await redis.set(
        _CHARGE_KEY.format(look_id=look_id),
        json.dumps({"charge": charge, "budget_ctx": budget_ctx}),
        ex=_CHARGE_TTL,
    )


async def sweep_stuck_tryon_saved(ctx: dict[str, Any]) -> int:
    """Зависшие фоновые примерки (воркер убит жёстко, задача потерялась): `queued` / `rendering`
    дольше 30 минут → «не вышло» и возврат списанного по запаркованному токену. Возврат
    идемпотентен, поэтому гонка с поздно ожившей цепочкой денег не задваивает."""
    cutoff = datetime.now(UTC) - STUCK_AFTER
    sm: async_sessionmaker[AsyncSession] = ctx.get("sm") or SessionFactory
    async with sm() as session:
        rows = (
            await session.execute(
                select(Look.id, Look.user_id).where(
                    Look.kind == "tryon",
                    Look.render_state.in_(("queued", "rendering")),
                    Look.updated_at < cutoff,
                )
            )
        ).all()
    redis = ctx.get("redis") or _budget_redis
    swept = 0
    for look_id, user_id in rows:
        async with sm() as session, session.begin():
            moved = await session.execute(
                update(Look)
                .where(Look.id == look_id, Look.render_state.in_(("queued", "rendering")))
                .values(render_state="failed")
                .returning(Look.id)
            )
            if moved.scalar_one_or_none() is None:
                continue
        swept += 1
        try:
            raw = await redis.get(_CHARGE_KEY.format(look_id=look_id))
        except Exception:  # noqa: BLE001
            raw = None
        if raw:
            parked = json.loads(raw)
            try:
                await _refund(
                    sm,
                    int(user_id),
                    int(look_id),
                    str(parked.get("charge") or ""),
                    parked.get("budget_ctx"),
                )
            except Exception:  # noqa: BLE001 — следующий проход свипа образ уже не возьмёт
                _log.exception("tryon_saved sweep: refund failed look=%s", look_id)
        with contextlib.suppress(Exception):
            await manager.send_to_user(
                int(user_id), {"type": "look:tryon_failed", "look_id": int(look_id), "slot": None}
            )
    if swept:
        _log.warning("tryon_saved sweep: %s stuck", swept)
    return swept


async def push_look_later(ctx: dict[str, Any], user_id: int, event_type: str, look_id: int) -> None:
    """Отложенный утренний пуш о кадре входа: ночью он отбрасывался тихими часами и терялся.
    Образа уже нет или она в приложении — молчим."""
    sm: async_sessionmaker[AsyncSession] = ctx.get("sm") or SessionFactory
    async with sm() as s:
        look = await s.get(Look, look_id)
    if look is None or look.user_id != user_id:
        return
    # К утру образ мог перерисоваться: «не вышла» после удачного повтора не шлём (tester 26.10).
    want = {"look:tryon_failed": "failed", "look:tryon_partial": "partial"}.get(event_type, "ready")
    if look.render_state != want:
        return
    await push_service.notify(
        sm,
        user_ids=[user_id],
        event_type=event_type,
        entity_id=look_id,
        dedup=f"{event_type}:{look_id}:am",
        skip_active=True,
    )
