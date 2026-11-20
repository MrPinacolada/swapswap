"""Сборки коллажа: постановка, лимит, состояние, «Вернуть прежний», жалобы (`21-wave5-spec.md`).

Лимит — только на генерацию (решение владельца 22.10), а генерация — каждая готовая сборка: первая,
«Не очень», «Уточнить», «Нарисовать иначе». Счёт идёт по `feature_usage(feature="mood_build")`, а не
по `mood_builds`: «Сбросить» сборки удаляет, но потраченное не возвращает. Живая сборка занимает
место — два устройства лимит не пробьют (5.3).
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from redis.asyncio import Redis
from redis.exceptions import RedisError
from sqlalchemy import delete, func, select, text, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.core.errors import AppError
from app.core.ratelimit import RateLimited
from app.models.enums import AdminAuditAction
from app.models.feature_usage import FeatureUsage
from app.models.new_accent import MoodBuild, MoodReport, StyleProfile
from app.models.user import User
from app.services import (
    audit_service,
    consent_gate,
    entitlements,
    free_grants,
    onboarding2_service,
)
from app.services.mood import consts
from app.services.storage import StorageProvider

_log = logging.getLogger("swap.mood")

BUILD: str = "mood_build"
PART: str = "mood"
LIVE_STATUSES: tuple[str, ...] = ("queued", "building")
REPORTS_PER_DAY = 5


class MoodUnavailable(AppError):
    def __init__(self) -> None:
        super().__init__(
            "mood_unavailable", "Сборка сейчас недоступна, попробуй через пару часов.", 503
        )


#: Ключ окна тройки входа в `feature_usage` (грант номера `mood`, шаг 5.2).
ENTRY_KEY = "entry"
#: Шаг отложенной бесплатной сборки (сервис у 80 % суточного потолка, шаг 5.4).
DEFERRED = "deferred"


@dataclass(frozen=True)
class Window:
    key: str
    limit: int
    end: datetime | None
    plan: str = "free"
    #: Бесплатный с маркером номера: засчитано в окне номера; `None` — считаем по аккаунту.
    phone_used: int | None = None
    anchor: datetime | None = None
    days: int = 0


async def window(session: AsyncSession, user: User, now: datetime | None = None) -> Window:
    """Окно лимита (шаг 5): бесплатный — 90 дней от первой регистрации НОМЕРА (`r90-<n>`, счёт в
    маркере номера); Basic — весь оплаченный срок (2 тройки за 30 дней); Pro — недели внутри
    периода (`<период>-w7-<n>`, 2 в неделю)."""
    now = now or entitlements.now_utc()
    state = await entitlements.plan_of(session, user.id)
    limits = entitlements.LIMITS[state.plan]
    days = limits.mood_rebuild_days
    if state.plan == "free":
        got = await free_grants.mood_window(
            session,
            get_settings(),
            phone=user.phone,
            fallback_anchor=user.created_at,
            now=now,
            days=days,
        )
        anchor, n, used = got if got is not None else (user.created_at, 0, None)
        if got is None:
            n = max(0, (now - anchor).days // days)
        return Window(
            f"r{days}-{n}",
            limits.mood_builds_per_window,
            anchor + timedelta(days=days * (n + 1)),
            plan="free",
            phone_used=used,
            anchor=anchor,
            days=days,
        )
    base = state.budget_period_key or "period"
    if days < 30 and state.period_start is not None:
        n = max(0, (now - state.period_start).days // days)
        end = state.period_start + timedelta(days=days * (n + 1))
        if state.period_end is not None:
            end = min(end, state.period_end)
        return Window(f"{base}-w{days}-{n}", limits.mood_builds_per_window, end, plan=state.plan)
    return Window(base, limits.mood_builds_per_window, state.period_end, plan=state.plan)


async def entry_used(session: AsyncSession, user: User) -> bool:
    """Тройка входа уже нарисована этим номером (грант `mood`, шаг 5.2). Без соли (дев) — по
    аккаунту: строка `mood_build` с ключом входа."""
    settings = get_settings()
    if free_grants.phone_marker(user.phone, settings) is None:
        return bool(
            await session.scalar(
                select(FeatureUsage.id)
                .where(
                    FeatureUsage.user_id == user.id,
                    FeatureUsage.feature == BUILD,
                    FeatureUsage.period_key == ENTRY_KEY,
                )
                .limit(1)
            )
        )
    return await free_grants.was_granted(session, settings, phone=user.phone, kind="mood")


async def left(
    session: AsyncSession, user: User, now: datetime | None = None
) -> tuple[int, datetime | None]:
    """→ (сколько троек осталось — тройка входа, если номер её ещё не рисовал, плюс окно тарифа;
    когда откроется новое окно — только если осталось 0)."""
    if consent_gate.is_demo_2_0(user):
        # Демо сторов: вместо лимита тарифа — суточный потолок `_demo_gate` (сверка 25.10).
        return consts.DEMO_PER_DAY, None
    w = await window(session, user, now)
    if w.phone_used is not None:
        used = w.phone_used
    else:
        used = int(
            await session.scalar(
                select(func.count()).where(
                    FeatureUsage.user_id == user.id,
                    FeatureUsage.feature == BUILD,
                    FeatureUsage.period_key == w.key,
                )
            )
            or 0
        )
    entry = 0 if await entry_used(session, user) else 1
    live = await session.scalar(
        select(func.count()).where(
            MoodBuild.user_id == user.id, MoodBuild.status.in_(LIVE_STATUSES)
        )
    )
    rest = max(0, entry + w.limit - used - int(live or 0))
    return rest, (w.end if rest == 0 else None)


def _day() -> int:
    return int(time.time() // 86_400)


def usd_day_key() -> str:
    return f"mood:gen:usd:{_day()}"


async def day_spent(redis: Redis) -> int | None:
    """Расход сервиса за сутки, мкд; Valkey лежит — `None` (потолок — страховка, не замок)."""
    try:
        return int(await redis.get(usd_day_key()) or 0)
    except RedisError:
        return None


async def _service_open(redis: Redis, *, free: bool) -> bool:
    """Суточный потолок сервиса (шаг 5.4): 100 % — новые сборки «недоступно» у всех; с 80 %
    бесплатные ждут. → отложить ли сборку."""
    spent = await day_spent(redis)
    if spent is None:
        return False
    cap = consts.USD_PER_DAY * 1_000_000
    if spent >= cap:
        raise MoodUnavailable()
    return free and spent >= cap * consts.FREE_PAUSE_SHARE


async def _person_open(session: AsyncSession, user_id: int) -> None:
    """На человека за сутки (шаг 5.4): не больше двух готовых троек и $1.5 расхода — удачного и
    оплаченного брака. Сбой лимит тарифа не тратит, поэтому без потолка расхода повторы сжигали бы
    потолок сервиса одной учёткой (security 22.10, M-1)."""
    since = datetime.now(UTC) - timedelta(days=1)
    done = await session.scalar(
        select(func.count()).where(
            FeatureUsage.feature == BUILD,
            FeatureUsage.user_id == user_id,
            FeatureUsage.created_at >= since,
        )
    )
    if int(done or 0) >= consts.BUILDS_PER_USER_DAY:
        raise AppError("mood_day_limit", "Сегодня мудборды уже нарисованы, приходи завтра.", 429)
    spent = await session.scalar(
        select(func.coalesce(func.sum(FeatureUsage.cost_usd_micro), 0)).where(
            FeatureUsage.part == PART,
            FeatureUsage.user_id == user_id,
            FeatureUsage.created_at >= since,
        )
    )
    if int(spent or 0) >= consts.USD_PER_USER_DAY * 1_000_000:
        raise MoodUnavailable()


async def _demo_gate(redis: Redis, settings: Settings, user: User) -> None:
    if not consent_gate.is_demo_2_0(user):
        return
    key = f"rl:mood:demo:{user.id}:{_day()}"
    try:
        pipe = redis.pipeline(transaction=True)
        pipe.incr(key)
        pipe.expire(key, 2 * 86_400)
        count = int((await pipe.execute())[0])
    except RedisError as exc:
        raise MoodUnavailable() from exc
    if count > consts.DEMO_PER_DAY:
        raise RateLimited(3600)


async def lock(session: AsyncSession, user_id: int) -> None:
    await session.execute(
        text("SELECT pg_advisory_xact_lock(hashtext(:k))"), {"k": f"mood:{user_id}"}
    )


async def create(
    session: AsyncSession,
    redis: Redis,
    settings: Settings,
    user: User,
    *,
    req_id: str,
    trigger: str,
    reason: str | None,
) -> tuple[MoodBuild, bool]:
    """Поставить сборку. → (сборка, создана ли). Тот же `req_id` — та же сборка. Коммит и
    постановка в очередь — у ручки."""
    await lock(session, user.id)
    existing = await session.scalar(
        select(MoodBuild).where(MoodBuild.user_id == user.id, MoodBuild.req_id == req_id)
    )
    if existing is not None:
        return existing, False
    profile = await session.get(StyleProfile, user.id)
    if profile is None or profile.completed_at is None:
        raise AppError("style_nothing_to_build", "Сначала ответь на анкету.", 409)
    live = await session.scalar(
        select(MoodBuild).where(MoodBuild.user_id == user.id, MoodBuild.status.in_(LIVE_STATUSES))
    )
    if live is not None:
        raise AppError(
            "mood_build_busy", "Мудборды уже рисуются.", 409, details={"build_id": live.id}
        )
    demo = consent_gate.is_demo_2_0(user)
    plan = (await entitlements.plan_of(session, user.id)).plan
    deferred = await _service_open(redis, free=plan == "free" and not demo)
    rest, next_at = await left(session, user)
    if rest <= 0:
        raise AppError(
            "mood_gen_limit",
            "Новые мудборды на этот период уже нарисованы.",
            429,
            details={"gen_next_at": next_at.isoformat() if next_at else None},
        )
    # Суточные потолки человека — после лимита тарифа: у того ответ с датой следующей тройки.
    await _person_open(session, user.id)
    if trigger == "try" and not await _has_plan(session, user.id):
        raise AppError("style_nothing_to_build", "Сначала дождись первых мудбордов.", 409)
    await _demo_gate(redis, settings, user)
    build = MoodBuild(
        user_id=user.id,
        req_id=req_id,
        trigger=trigger,
        reason=reason,
        status="queued",
        # Сервис у 80 % потолка: бесплатная ждёт, её пустит крон (`resume_mood_deferred`).
        step=DEFERRED if deferred else None,
        answers_rev=profile.answers_rev or 0,
    )
    session.add(build)
    await session.flush()
    return build, True


async def _has_plan(session: AsyncSession, user_id: int) -> bool:
    return bool(
        await session.scalar(
            select(MoodBuild.id)
            .where(
                MoodBuild.user_id == user_id,
                MoodBuild.status == "done",
                MoodBuild.plan.is_not(None),
            )
            .limit(1)
        )
    )


def keys_of(row: MoodBuild) -> set[str]:
    """Все картинки сборки: мудборды тройки и `collage_key` (= первый готовый)."""
    keys = {str(b["key"]) for b in row.boards or [] if isinstance(b, dict) and b.get("key")}
    if row.collage_key:
        keys.add(row.collage_key)
    return keys


def boards_read(storage: StorageProvider, row: MoodBuild) -> list[dict[str, Any]]:
    """Тройка для экрана: по порядку, с названием и строкой из замысла; ссылка — только у готовых
    мудбордов готовой сборки (живая сборка показывает их по мере готовности)."""
    titles = (row.plan or {}).get("boards") or []
    out: list[dict[str, Any]] = []
    for i, b in enumerate(row.boards or []):
        if not isinstance(b, dict):
            continue
        meta = titles[i] if i < len(titles) and isinstance(titles[i], dict) else {}
        live = row.status in (*LIVE_STATUSES, "done")
        ready = live and b.get("status") == "done" and bool(b.get("key"))
        out.append(
            {
                "n": int(b.get("n") or i + 1),
                "status": str(b.get("status") or "pending"),
                "title": meta.get("title"),
                "line": meta.get("line"),
                "image_url": storage.url(str(b["key"])) if ready else None,
                "width": b.get("w") if ready else None,
                "height": b.get("h") if ready else None,
            }
        )
    return out


async def count(session: AsyncSession, user: User, build: MoodBuild, w: Window, plan: str) -> None:
    """Засчитать готовую тройку — один раз на сборку (2–3 из 3; 0–1 сюда не доходит). Первая тройка
    номера — грант входа (ключ `entry`), дальше — окно тарифа; у бесплатной ещё и в маркере номера.
    Условие индекса — литералом: с параметром Postgres на общем плане не узнаёт частичный индекс
    (урок Нити, tester C-1)."""
    settings = get_settings()
    entry = not await entry_used(session, user) and await free_grants.claim(
        session, settings, phone=user.phone, kind="mood"
    )
    key = ENTRY_KEY if entry else w.key
    if not entry and w.plan == "free" and w.phone_used is not None:
        await free_grants.add_mood_used(
            session,
            settings,
            phone=user.phone,
            fallback_anchor=w.anchor or user.created_at,
            now=entitlements.now_utc(),
            days=w.days,
        )
    await session.execute(
        pg_insert(FeatureUsage)
        .values(
            feature=BUILD,
            user_id=build.user_id,
            calls=0,
            ref_id=build.id,
            part=PART,
            period_key=key,
            plan=plan,
            funding="free" if entry else "budget",
            credits=0,
        )
        .on_conflict_do_nothing(
            index_elements=["feature", "ref_id"],
            index_where=text(f"feature = '{BUILD}'"),
        )
    )


async def current(session: AsyncSession, user_id: int) -> MoodBuild | None:
    """Живая сборка, иначе последняя готовая, иначе последняя неудачная. Неудачная пересборка не
    прячет готовый коллаж: сбой она видела на M10, а M11 показывает то, что у неё есть."""
    live = await session.scalar(
        select(MoodBuild).where(MoodBuild.user_id == user_id, MoodBuild.status.in_(LIVE_STATUSES))
    )
    if live is not None:
        return live
    for status in ("done", "failed"):
        last: MoodBuild | None = await session.scalar(
            select(MoodBuild)
            .where(MoodBuild.user_id == user_id, MoodBuild.status == status)
            .order_by(MoodBuild.id.desc())
            .limit(1)
        )
        if last is not None:
            return last
    return None


async def done_builds(session: AsyncSession, user_id: int, limit: int = 3) -> list[MoodBuild]:
    return list(
        await session.scalars(
            select(MoodBuild)
            .where(MoodBuild.user_id == user_id, MoodBuild.status == "done")
            .order_by(MoodBuild.id.desc())
            .limit(limit)
        )
    )


async def read(
    session: AsyncSession,
    storage: StorageProvider,
    settings: Settings,
    user: User,
    build: MoodBuild,
) -> dict[str, Any]:
    """Поля `StyleCollageRead` для сборки."""
    profile = await session.get(StyleProfile, user.id)
    done = await done_builds(session, user.id, 2)
    rest, next_at = await left(session, user)
    url = storage.url(build.collage_key) if build.collage_key and build.status == "done" else None
    return {
        "build_id": build.id,
        "status": build.status,
        # `deferred` — сервис у потолка, бесплатная ждёт: «нарисую через пару часов, пришлю пуш».
        "step": build.step if build.status in LIVE_STATUSES else None,
        "image_url": url,
        "width": build.width,
        "height": build.height,
        "face": build.face_used,
        "face_skip": build.face_skip,
        "ai": True,
        "stale": bool(
            build.status == "done"
            and profile is not None
            and (profile.answers_rev or 0) != build.answers_rev
        ),
        "has_prev": len(done) > 1,
        "boards": boards_read(storage, build),
        "photos": dict((build.plan or {}).get("photos") or {}),
        "error": build.error,
        "gen_left": rest,
        "gen_next_at": next_at,
    }


async def state(
    session: AsyncSession, storage: StorageProvider, settings: Settings, user: User
) -> dict[str, Any]:
    """`GET /style/collage`."""
    build = await current(session, user.id)
    rest, next_at = await left(session, user)
    failed = await session.scalar(
        select(MoodBuild)
        .where(MoodBuild.user_id == user.id, MoodBuild.status == "failed")
        .order_by(MoodBuild.id.desc())
        .limit(1)
    )
    return {
        "collage": await read(session, storage, settings, user, build) if build else None,
        "face_consent": user.mood_face_consent,
        "has_body_photo": onboarding2_service.has_body_photo(user),
        "gen_left": rest,
        "gen_next_at": next_at,
        "last_failed": {"build_id": failed.id, "error": failed.error} if failed else None,
    }


async def restore_prev(session: AsyncSession, user: User, req_id: str) -> MoodBuild:
    """«Вернуть прежний» (6.3): новая готовая запись с картинкой прежней сборки — без генерации и
    без счёта. «Текущий — последний готовый» остаётся правдой."""
    await lock(session, user.id)
    existing = await session.scalar(
        select(MoodBuild).where(MoodBuild.user_id == user.id, MoodBuild.req_id == req_id)
    )
    if existing is not None:
        return existing
    done = await done_builds(session, user.id, 2)
    if len(done) < 2 or not keys_of(done[1]):
        raise AppError("not_found", "Прежнего коллажа нет.", 404)
    prev = done[1]
    now = datetime.now(UTC)
    row = MoodBuild(
        user_id=user.id,
        req_id=req_id,
        trigger="refine",
        reason="restore",
        status="done",
        answers_rev=prev.answers_rev,
        collage_key=prev.collage_key,
        plan=prev.plan,
        boards=prev.boards,
        width=prev.width,
        height=prev.height,
        provider=prev.provider,
        model=prev.model,
        prompt_v=prev.prompt_v,
        refs_v=prev.refs_v,
        seed=prev.seed,
        face_used=prev.face_used,
        consent_v=prev.consent_v,
        started_at=now,
        finished_at=now,
    )
    session.add(row)
    await session.flush()
    await session.execute(
        update(StyleProfile)
        .where(StyleProfile.user_id == user.id)
        .values(collage_key=prev.collage_key)
    )
    return row


async def prune(session: AsyncSession, storage: StorageProvider, user_id: int) -> int:
    """Держим картинки двух последних готовых сборок (4.2), остальные удаляем из S3. Ключ может
    повторяться у «Вернуть прежний» — удаляем только то, на что не ссылается ни одна из двух."""
    rows = [
        r
        for r in await session.scalars(
            select(MoodBuild).where(MoodBuild.user_id == user_id).order_by(MoodBuild.id.desc())
        )
        if keys_of(r)
    ]
    done = [r for r in rows if r.status == "done"]
    keep: set[str] = set().union(*(keys_of(r) for r in done[:2]))
    reported = await reported_keys(session, user_id)
    removed = 0
    for r in rows:
        if r in done[:2]:
            continue
        gone = keys_of(r)
        r.collage_key = None
        r.collage_read = None  # разбор не живёт дольше картинки (security 17.11, L-8)
        r.boards = [{"n": b.get("n"), "status": b.get("status")} for b in r.boards or []] or None
        # Мудборд из жалобы живёт срок жалобы — превью в CRM (9.4); объект снимет `sweep_reports`.
        for key in gone - keep - reported:
            try:
                await storage.delete(key)
                removed += 1
            except Exception:  # noqa: BLE001 — строка уже без ключа, объект подберёт свип
                _log.warning("mood prune delete failed", exc_info=True)
    return removed


async def collage_keys(session: AsyncSession, user_id: int) -> list[str]:
    """Все ключи её мудбордов и её фото для мудбордов (v4, шаг 2.3) — для «Сбросить» и удаления
    аккаунта (4.3, 4.4)."""
    keys: set[str] = set()
    for row in await session.scalars(select(MoodBuild).where(MoodBuild.user_id == user_id)):
        keys |= keys_of(row)
    got = (
        await session.execute(
            select(StyleProfile.collage_key, StyleProfile.mood_photos).where(
                StyleProfile.user_id == user_id
            )
        )
    ).first()
    if got is not None:
        profile_key, photos = got
        if profile_key:
            keys.add(profile_key)
        keys |= {str(v) for v in (photos or {}).values() if v}
    return sorted(k for k in keys if k)


async def face_request_ids(session: AsyncSession, user_id: int) -> list[str]:
    """Id всех задач провайдера, куда ушло её фото, — для просьбы об удалении (4.4). Из журнала
    сборки (m17): брак, `nsfw` и сбои тоже, не только последняя попытка (гейты 22.10, M-4)."""
    ids = set(
        await session.scalars(
            select(func.unnest(MoodBuild.face_request_ids)).where(MoodBuild.user_id == user_id)
        )
    )
    ids |= set(
        await session.scalars(
            select(MoodBuild.provider_request_id).where(
                MoodBuild.user_id == user_id,
                MoodBuild.face_used.is_(True),
                MoodBuild.provider_request_id.is_not(None),
            )
        )
    )
    return sorted(rid for rid in ids if rid)


DELETE_REQUESTS_KEY = "mood:delete_requests"


async def queue_delete_requests(redis: Redis | None, request_ids: list[str]) -> None:
    """Просьбы об удалении у провайдера копятся до еженедельной сводки владельцу (4.4). API
    удаления у Higgsfield нет — best effort, обещать нельзя (гейт legal)."""
    if redis is None or not request_ids:
        return
    try:
        await redis.sadd(DELETE_REQUESTS_KEY, *request_ids)  # type: ignore[misc]
    except Exception:  # noqa: BLE001 — зовётся внутри удаления аккаунта: его не роняем
        _log.warning("mood delete requests not queued: n=%d", len(request_ids))


async def reported_keys(session: AsyncSession, user_id: int) -> set[str]:
    """Ключи коллажей, на которые она пожаловалась: живут срок жалобы (9.4, tester L-3)."""
    return {
        k
        for k in await session.scalars(
            select(MoodReport.collage_key).where(
                MoodReport.user_id == user_id, MoodReport.collage_key.is_not(None)
            )
        )
        if k
    }


async def purge(session: AsyncSession, storage: StorageProvider, user_id: int) -> list[str]:
    """«Сбросить мудборд» (4.3): её сборки и их картинки. → ключи для удаления после коммита.
    Коллаж из жалобы остаётся на срок жалобы (9.4). Лимит не возвращается: он в
    `feature_usage`."""
    reported = await reported_keys(session, user_id)
    keys = [k for k in await collage_keys(session, user_id) if k not in reported]
    await session.execute(delete(MoodBuild).where(MoodBuild.user_id == user_id))
    return keys


# ── жалобы (9.4) ──────────────────────────────────────────────────────────────────────────────


async def _report_quota(redis: Redis, user_id: int) -> None:
    key = f"rl:mood:report:{user_id}:{_day()}"
    try:
        pipe = redis.pipeline(transaction=True)
        pipe.incr(key)
        pipe.expire(key, 2 * 86_400)
        n = int((await pipe.execute())[0])
    except RedisError:
        return
    if n > REPORTS_PER_DAY:
        raise RateLimited(3600)


async def report(
    session: AsyncSession,
    redis: Redis,
    *,
    user_id: int,
    build_id: int,
    reason: str,
    comment: str | None,
) -> tuple[MoodReport, bool]:
    build = await session.scalar(
        select(MoodBuild).where(
            MoodBuild.id == build_id, MoodBuild.user_id == user_id, MoodBuild.status == "done"
        )
    )
    if build is None:
        raise AppError("not_found", "Коллаж не найден.", 404)
    existing = await session.scalar(
        select(MoodReport).where(MoodReport.user_id == user_id, MoodReport.build_id == build_id)
    )
    if existing is not None:
        return existing, False
    await _report_quota(redis, user_id)
    row = MoodReport(
        user_id=user_id,
        build_id=build_id,
        reason=reason,
        comment=(comment or "").strip()[:300] or None,
        collage_key=build.collage_key,
        face_used=build.face_used,
        model=build.model,
    )
    session.add(row)
    await session.flush()
    return row, True


async def list_for_crm(
    session: AsyncSession,
    *,
    status: str | None,
    page: int,
    limit: int,
    moderator_id: int,
    moderator_ip: str | None,
) -> tuple[list[MoodReport], int]:
    """Очередь CRM: новые старыми сверху. Просмотр — в журнал с id снимков: там её лицо."""
    where = [MoodReport.status == (status or "new")]
    total = int(await session.scalar(select(func.count()).where(*where)) or 0)
    fresh = status in (None, "new")
    order = MoodReport.created_at.asc() if fresh else MoodReport.created_at.desc()
    rows = list(
        await session.scalars(
            select(MoodReport)
            .where(*where)
            .order_by(order, MoodReport.id)
            .offset((page - 1) * limit)
            .limit(limit)
        )
    )
    if rows:
        audit_service.record(
            session,
            AdminAuditAction.MOOD_REPORT_VIEW,
            moderator_id=moderator_id,
            moderator_ip=moderator_ip,
            target_type="mood_report",
            reason=f"{status or 'new'}:{len(rows)}:" + ",".join(str(r.id) for r in rows),
        )
    return rows, total


async def resolve(
    session: AsyncSession,
    *,
    report_id: int,
    status: str,
    note: str | None,
    moderator_id: int,
    moderator_ip: str | None,
) -> MoodReport:
    row = await session.get(MoodReport, report_id, with_for_update=True)
    if row is None:
        raise AppError("not_found", "Жалоба не найдена.", 404)
    row.status = status
    row.note = (note or "").strip()[:500] or None
    row.reviewed_by = moderator_id
    row.reviewed_at = datetime.now(UTC)
    audit_service.record(
        session,
        AdminAuditAction.MOOD_REPORT_RESOLVED,
        moderator_id=moderator_id,
        moderator_ip=moderator_ip,
        target_type="mood_report",
        target_id=report_id,
        reason=status,
    )
    return row


async def sweep_reports(
    session: AsyncSession, storage: StorageProvider | None = None, keep_days: int = 90
) -> int:
    """Жалобы старше срока — вон, и коллажи из них, если на ключ больше не ссылается ни сборка,
    ни другая жалоба (после «Сбросить» объект жил ради жалобы, 9.4)."""
    cutoff = datetime.now(UTC) - timedelta(days=keep_days)
    old_keys = {
        k
        for k in await session.scalars(
            select(MoodReport.collage_key).where(
                MoodReport.created_at < cutoff, MoodReport.collage_key.is_not(None)
            )
        )
        if k
    }
    res = await session.execute(delete(MoodReport).where(MoodReport.created_at < cutoff))
    if storage is not None and old_keys:
        live = set(
            await session.scalars(
                select(MoodBuild.collage_key).where(MoodBuild.collage_key.in_(old_keys))
            )
        ) | set(
            await session.scalars(
                select(MoodReport.collage_key).where(MoodReport.collage_key.in_(old_keys))
            )
        )
        for key in old_keys - live:
            try:
                await storage.delete(key)
            except Exception:  # noqa: BLE001 — строка жалобы уже снята
                _log.warning("mood report collage delete failed", exc_info=True)
    return int(res.rowcount or 0)  # type: ignore[attr-defined]
