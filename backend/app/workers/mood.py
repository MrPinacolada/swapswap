"""Воркер мудбордов v4 (`docs/research/moodboard-v4-2026-11-18/SPEC.md`, шаг 2).

Одна задача медиа-очереди на сборку = тройка: замысел (текст беседы + структура) → три картинки
параллельно (первая сразу, две через 4 с) → JPEG с меткой ИИ в S3. События сокета: `mood:plan`
(названия трёх), `mood:board` (готов N), итог `mood:ready` / `mood:failed` и пуш, если её нет на
экране. Готово 2–3 из 3 — сборка засчитана; не хватает одной — одна бесплатная дорисовка; 0–1 —
`failed`, лимит не тратится.

Деньги: каждый внешний вызов — строка `feature_usage`: `mood_plan` (замысел), на картинку —
`mood_gen` (думающая модель) и `mood_img` (токены рисования), по факту `usage`. Засчитанная сборка —
`mood_build`.
Её фото уходят байтами в теле вызова (ничего не кладётся в чужое хранилище), только при живом
согласии `mood_face`: оно перечитывается перед каждым вызовом (security H-2). Id ответов с её фото
копятся в сборке (M-4).
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import secrets
import time
from collections.abc import Awaitable, Callable, Sequence
from datetime import UTC, datetime, timedelta
from typing import Any

from redis.asyncio import Redis
from sqlalchemy import and_, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings, get_settings
from app.core.db import SessionFactory
from app.core.redis import redis as app_redis
from app.models.feature_usage import FeatureUsage
from app.models.new_accent import MoodBuild, StyleProfile
from app.models.user import User
from app.services import (
    analytics,
    body_photo,
    consent_gate,
    entitlements,
    ops_notify,
    presence,
    push_service,
    style_service,
)
from app.services.images import process_image_async
from app.services.mood import builds as mood_builds
from app.services.mood import consts
from app.services.mood import plan as mood_plan
from app.services.mood.provider import (
    BoardResult,
    ImageError,
    MoodBoardsProvider,
    Photo,
    Spend,
    Turn,
    make_provider,
    normalize_image,
)
from app.services.storage import StorageProvider, make_storage
from app.services.style_v4 import PHOTO_SLOTS
from app.ws.manager import manager

_log = logging.getLogger("swap.mood")

#: Копии её фото прежнего коллажа (волна 5). В v4 копий нет, свип дочищает старые.
FACE_PREFIX = "mood-face/"
FACE_PENDING = "mood:face:pending"
SLOTS_KEY = "mood:gen:slots"
SLOT_WAIT_SEC = 30
PROMPT_V = "v4"
#: Отметка в `style_profiles.mood_photos`: какое фото в рост уже стало фото для примерки.
BODY_USED = "_body_used"
#: Причины, о которых владелец узнаёт сразу (раз в час на причину).
_OWNER_REASONS = frozenset({"auth", "credits"})

Sleep = Callable[[float], Awaitable[None]]


async def _send(user_id: int, message: dict[str, Any]) -> None:
    with contextlib.suppress(Exception):
        await manager.send_to_user(user_id, message)


async def _slot(redis: Redis) -> bool:
    """Глобальный семафор картинок: не больше N одновременно. Ждём до 30 с."""
    limit = consts.GEN_CONCURRENCY
    deadline = time.monotonic() + SLOT_WAIT_SEC
    while True:
        try:
            n = int(await redis.incr(SLOTS_KEY))
            # Срок — только новому ключу: продление на каждом `incr` держало бы вечно места,
            # утёкшие после убитого воркера (гейты 22.10, security L-3 / tester L-6).
            await redis.expire(SLOTS_KEY, 900, nx=True)
        except Exception:  # noqa: BLE001 — Valkey лежит: без семафора, провайдер сам ответит 429
            return True
        if n <= limit:
            return True
        with contextlib.suppress(Exception):
            await redis.decr(SLOTS_KEY)
        if time.monotonic() >= deadline:
            return False
        await asyncio.sleep(2.0)


async def _release(redis: Redis) -> None:
    with contextlib.suppress(Exception):
        left = int(await redis.decr(SLOTS_KEY))
        if left < 0:
            await redis.set(SLOTS_KEY, 0, ex=900)


async def _spend(
    sm: async_sessionmaker[AsyncSession],
    redis: Redis,
    settings: Settings,
    micro: int,
    *,
    demo: bool = False,
) -> None:
    """Расход в суточный счёт сервиса и сигнал владельцу на 70 % и 100 % — раз в сутки на порог
    (шаг 5.4; дедуп ключом `ops_notify`). Демо сторов в счёт пользователей не идёт."""
    if micro <= 0 or demo:
        return
    key = mood_builds.usd_day_key()
    with contextlib.suppress(Exception):
        total = int(await redis.incrby(key, micro))
        await redis.expire(key, 2 * 86_400)
        cap = consts.USD_PER_DAY * 1_000_000
        for share in consts.ALERT_SHARES:
            edge = cap * share
            if total >= edge and total - micro < edge:
                await ops_notify.send(
                    sm,
                    redis,
                    settings,
                    event=ops_notify.OpsEvent.MOOD_PAUSED,
                    entity_id=f"cap{int(share * 100)}:{key}",
                    payload={
                        "reason": "daily_cap" if share >= 1 else "cap_near",
                        "share": int(share * 100),
                        "spent": round(total / 1_000_000, 2),
                        "cap": consts.USD_PER_DAY,
                    },
                )


def _usage_row(
    feature: str,
    user_id: int,
    build_id: int,
    *,
    provider: str,
    model: str,
    cost: int,
    period_key: str,
    plan: str,
    tin: int | None = None,
    tout: int | None = None,
) -> FeatureUsage:
    return FeatureUsage(
        feature=feature,
        user_id=user_id,
        calls=1,
        ref_id=build_id,
        provider=provider,
        model=model,
        part=mood_builds.PART,
        period_key=period_key,
        plan=plan,
        input_tokens=tin,
        output_tokens=tout,
        cost_usd_micro=cost,
    )


def _text_cost(sp: Spend) -> int:
    return Spend(text_in=sp.text_in, text_cached=sp.text_cached, text_out=sp.text_out).usd_micro


def _image_cost(sp: Spend) -> int:
    return Spend(
        image_text_in=sp.image_text_in, image_in=sp.image_in, image_out=sp.image_out
    ).usd_micro


async def _face_allowed(sm: async_sessionmaker[AsyncSession], user_id: int) -> bool:
    """Согласие на её фото — живое прямо сейчас: читается перед каждым вызовом, не один раз на
    сборку. Отзыв посреди сборки отрезает фото от следующих вызовов (H-2). Те же условия, что у
    цели `mood_face`: своё согласие, трансграничное, не удалена, не демо."""
    async with sm() as s:
        user = await s.get(User, user_id)
        return consent_gate.foreign_allowed(user, "mood_face")


async def _note_face_request(
    sm: async_sessionmaker[AsyncSession],
    redis: Redis,
    build_id: int,
    user_id: int,
    request_id: str | None,
) -> None:
    """Вызов, куда ушло её фото, — в журнал сборки, удачный или нет (M-4). Если согласие отозвали
    или аккаунт удалили, пока вызов шёл, — просьба об удалении сразу."""
    if not request_id:
        return
    async with sm() as s, s.begin():
        await s.execute(
            update(MoodBuild)
            .where(MoodBuild.id == build_id)
            .values(
                face_used=True,
                face_request_ids=func.array_append(MoodBuild.face_request_ids, request_id[:64]),
            )
        )
    if not await _face_allowed(sm, user_id):
        await mood_builds.queue_delete_requests(redis, [request_id])


async def _fail(
    sm: async_sessionmaker[AsyncSession], build_id: int, error: str
) -> MoodBuild | None:
    async with sm() as s, s.begin():
        uid = await s.scalar(select(MoodBuild.user_id).where(MoodBuild.id == build_id))
        if uid is None:
            return None
        # Порядок локов как у конца сборки и удаления аккаунта: сначала `mood:{uid}`, потом
        # строка. Иначе удаление (держит `users`, ждёт сборку) и сбой (держит сборку, ждёт
        # `users` по внешнему ключу) ловят дедлок (tester M-5).
        await mood_builds.lock(s, uid)
        row = await s.get(MoodBuild, build_id, with_for_update=True)
        if row is None or row.status in ("done", "failed"):
            return None
        row.status = "failed"
        row.step = None
        row.error = error[:32]
        row.finished_at = datetime.now(UTC)
        analytics.emit(
            s,
            "mood_build_done",
            props={"outcome": "failed", "error": error[:32], "face": row.face_used},
            actor=row.user_id,
        )
        return row


async def _notify_failed(
    sm: async_sessionmaker[AsyncSession], user_id: int, build_id: int, error: str
) -> None:
    await _send(user_id, {"type": "mood:failed", "build_id": build_id, "error": error})
    # В тихие часы «не собрался» не шлём вовсе (9.1): утром это уже не новость.
    await push_service.notify(
        sm,
        user_ids=[user_id],
        event_type="mood:failed",
        entity_id=build_id,
        dedup=f"mood:{build_id}",
        skip_active=True,
    )


async def _notify_ready(
    sm: async_sessionmaker[AsyncSession], redis: Redis, user_id: int, build_id: int
) -> None:
    await _send(user_id, {"type": "mood:ready", "build_id": build_id})
    viewing = False
    with contextlib.suppress(Exception):
        viewing = bool(await redis.exists(presence.mood_view_key(user_id)))
    if viewing:
        return
    res = await push_service.notify(
        sm,
        user_ids=[user_id],
        event_type="mood:ready",
        entity_id=build_id,
        dedup=f"mood:{build_id}",
        skip_active=True,
    )
    if res.quiet_retry_after_sec > 0:
        # Тихие часы: «готов» откладывается до утра (9.1).
        from app.workers.enqueue import enqueue_mood_ready_push

        with contextlib.suppress(Exception):
            await enqueue_mood_ready_push(build_id, res.quiet_retry_after_sec)


async def push_mood_ready(ctx: dict[str, Any], build_id: int) -> None:
    """Отложенный утренний пуш «Мудборд готов»."""
    sm: async_sessionmaker[AsyncSession] = ctx.get("sm") or SessionFactory
    async with sm() as s:
        row = await s.get(MoodBuild, build_id)
    if row is None or row.status != "done":
        return
    await push_service.notify(
        sm,
        user_ids=[row.user_id],
        event_type="mood:ready",
        entity_id=build_id,
        dedup=f"mood:{build_id}:am",
        skip_active=True,
    )


async def _photos(storage: StorageProvider, keys: dict[str, str]) -> list[Photo]:
    """Её фото по слотам → JPEG ≤ 1536 px без EXIF, порядок `face1, face2, body`. Нечитаемое —
    пропускаем: мудборды нарисуются по остальным."""
    out: list[Photo] = []
    for slot in PHOTO_SLOTS:
        key = keys.get(slot)
        if not key:
            continue
        try:
            raw = await storage.get(str(key))
            clean, ctype, _ext = await process_image_async(raw, consts.PHOTO_MAX_PX)
        except Exception:  # noqa: BLE001
            _log.warning("mood photo %s unreadable", slot, exc_info=True)
            continue
        out.append(Photo(slot, clean, ctype))
    return out


def conversation(
    answers: dict[str, Any], slots: Sequence[str], prev_plan_text: str | None
) -> list[Turn]:
    """Беседа до ответа-замысла. Первая сборка — текст 1; «Ещё три направления» — текст 1, прошлый
    замысел и текст 2 (как продолжение той же беседы в ChatGPT)."""
    turns = [Turn("user", mood_plan.request_text(answers, slots))]
    if prev_plan_text:
        turns += [
            Turn("assistant", prev_plan_text),
            Turn("user", mood_plan.try_request_text(answers)),
        ]
    return turns


async def _face_consent_v(session: AsyncSession, user_id: int) -> str | None:
    """Версия текста, по которой она последней дала согласие на фото."""
    from app.models.user_consent import UserConsent

    return await session.scalar(
        select(UserConsent.mood_face_v)
        .where(
            UserConsent.user_id == user_id,
            UserConsent.mood_face.is_(True),
            # Строки других переключателей несут флаг без версии (security 17.11, L-3).
            UserConsent.mood_face_v.is_not(None),
        )
        .order_by(UserConsent.id.desc())
        .limit(1)
    )


async def run_mood_build(ctx: dict[str, Any], build_id: int) -> None:
    settings = get_settings()
    sm: async_sessionmaker[AsyncSession] = ctx.get("sm") or SessionFactory
    redis: Redis = ctx.get("app_redis") or app_redis
    storage: StorageProvider = ctx.get("storage") or make_storage(settings)
    provider: MoodBoardsProvider | None = ctx.get("mood_provider") or make_provider(settings)
    sleep: Sleep = ctx.get("sleep") or asyncio.sleep

    async with sm() as s, s.begin():
        user_id = await s.scalar(
            update(MoodBuild)
            .where(MoodBuild.id == build_id, MoodBuild.status == "queued")
            .values(status="building", step="plan", started_at=datetime.now(UTC))
            .returning(MoodBuild.user_id)
        )
    if user_id is None:
        _log.info("mood build=%s: не в очереди", build_id)
        return
    if provider is None:
        if await _fail(sm, build_id, "unavailable"):
            await _notify_failed(sm, user_id, build_id, "unavailable")
        return

    written: list[str] = []
    started = time.monotonic()
    try:
        async with sm() as s:
            build = await s.get(MoodBuild, build_id)
            user = await s.get(User, user_id)
            profile = await s.get(StyleProfile, user_id)
            if build is None or user is None or user.deleted_at is not None or profile is None:
                await _fail(sm, build_id, "gone")
                return
            answers = dict((profile.answers or {}).get("v4") or {})
            if not answers:
                raise ImageError("no_answers")
            if not consent_gate.foreign_allowed(user, "mood_generation"):
                raise ImageError("consent")
            w = await mood_builds.window(s, user)
            tier = (await entitlements.plan_of(s, user_id)).plan
            demo = consent_gate.is_demo_2_0(user)
            if tier == "free" and not demo and await _over_free_share(redis):
                # Сервис у 80 % суточного потолка: бесплатная ждёт, её пустит крон (шаг 5.4).
                await _defer(sm, user_id, build_id)
                return
            # Фото в рост становится фото для примерки только из тройки входа (шаг 4.2; гейт 20.11).
            entry_build = build.trigger == "first"
            # «Нарисовать без фото» во входе — её фото не берём, даже если загружены (шаг 4.1).
            want_face = consent_gate.foreign_allowed(user, "mood_face") and (
                build.reason != consts.NO_PHOTOS
            )
            keys = {
                str(k): str(v)
                for k, v in (profile.mood_photos or {}).items()
                if k in PHOTO_SLOTS and v
            }
            body_used = (profile.mood_photos or {}).get(BODY_USED)
            prev_text: str | None = None
            if build.trigger == "try":
                prev = await s.scalar(
                    select(MoodBuild.plan)
                    .where(
                        MoodBuild.user_id == user_id,
                        MoodBuild.status == "done",
                        MoodBuild.plan.is_not(None),
                    )
                    .order_by(MoodBuild.id.desc())
                    .limit(1)
                )
                prev_text = str((prev or {}).get("text") or "") or None
            face_v = await _face_consent_v(s, user_id) if want_face and keys else None

        photos = await _photos(storage, keys) if want_face and keys else []
        turns = conversation(answers, [p.slot for p in photos], prev_text)

        # Шаг 8: время до замысла и до каждого мудборда, расход тройки — в итог сборки.
        timing: dict[str, int] = {}
        spent = [0]

        def mark(key: str) -> None:
            timing[key] = min(999, int(time.monotonic() - started))

        async def record(feature: str, model: str, cost: int, tin: int, tout: int) -> None:
            spent[0] += max(0, cost)
            async with sm() as s2, s2.begin():
                s2.add(
                    _usage_row(
                        feature,
                        user_id,
                        build_id,
                        provider=provider.name,
                        model=model,
                        cost=cost,
                        period_key=w.key,
                        plan=tier,
                        tin=tin,
                        tout=tout,
                    )
                )
            await _spend(sm, redis, settings, cost, demo=demo)

        async def record_draw(sp: Spend, model: str) -> None:
            await record("mood_gen", provider.model, _text_cost(sp), sp.text_in, sp.text_out)
            await record(
                "mood_img", model, _image_cost(sp), sp.image_text_in + sp.image_in, sp.image_out
            )

        # 1. Замысел
        if photos and not await _face_allowed(sm, user_id):
            photos = []  # отозвала, пока читали фото (H-2)
            turns = conversation(answers, [], prev_text)
        try:
            planned = await provider.plan(photos, turns)
        except ImageError as exc:
            if photos:
                await _note_face_request(sm, redis, build_id, user_id, exc.response_id)
            if exc.charged:
                sp = exc.spend
                await record("mood_plan", provider.model, sp.usd_micro, sp.text_in, sp.text_out)
            raise
        if photos:
            await _note_face_request(sm, redis, build_id, user_id, planned.response_id)
        sp = planned.spend
        await record("mood_plan", planned.model, sp.usd_micro, sp.text_in, sp.text_out)
        mark("plan_s")
        plan = planned.plan
        good = set(mood_plan.good_slots(plan))
        sent = [p for p in photos if p.slot in good]
        draw_turns = [*turns, Turn("assistant", str(plan["text"]))]
        async with sm() as s, s.begin():
            await s.execute(
                update(MoodBuild)
                .where(MoodBuild.id == build_id)
                .values(
                    plan=plan,
                    boards=[{"n": n, "status": "pending"} for n in range(1, consts.BOARDS + 1)],
                    step="draw",
                )
            )
        await _send(
            user_id,
            {"type": "mood:plan", "build_id": build_id, "titles": mood_plan.titles(plan)},
        )

        # 2. Три картинки
        paid = 0
        reasons: list[str] = []

        async def one(n: int, delay: float) -> bool:
            nonlocal paid
            if delay:
                await sleep(delay)
            if not await _slot(redis):
                reasons.append("busy")
                return False
            ph: list[Photo] = sent
            try:
                if ph and not await _face_allowed(sm, user_id):
                    ph = []  # выключила фото посреди сборки — дальше без него (H-2)
                cmd = Turn("user", mood_plan.draw_text(answers, n))
                try:
                    got: BoardResult = await provider.draw(ph, [*draw_turns, cmd])
                except ImageError as exc:
                    if ph:
                        await _note_face_request(sm, redis, build_id, user_id, exc.response_id)
                    if exc.charged:
                        paid += 1
                        await record_draw(exc.spend, consts.IMAGE_MODEL)
                    reasons.append(exc.reason)
                    return False
            finally:
                await _release(redis)
            if ph:
                await _note_face_request(sm, redis, build_id, user_id, got.response_id)
            paid += 1
            await record_draw(got.spend, got.model)
            try:
                image, width, height = normalize_image(got.image)
            except ImageError as exc:
                reasons.append(exc.reason)
                return False
            key = f"mood/{user_id}/{build_id}-{n}-{secrets.token_hex(6)}.jpg"
            await storage.put(key, image, "image/jpeg")
            # До записи в сборку картинка ничья: сбой дальше — удаляем в обработчике (M-5).
            written.append(key)
            async with sm() as s3, s3.begin():
                await mood_builds.lock(s3, user_id)
                row = await s3.get(MoodBuild, build_id, with_for_update=True)
                if row is None or row.status != "building":
                    return False  # сбросили или удалили посреди сборки
                boards = [dict(b) for b in row.boards or []]
                boards[n - 1] = {"n": n, "status": "done", "key": key, "w": width, "h": height}
                row.boards = boards
            mark(f"b{n}_s")
            await _send(user_id, {"type": "mood:board", "build_id": build_id, "n": n})
            return True

        ok = await asyncio.gather(
            *(one(n, 0.0 if n == 1 else consts.DRAW_STAGGER_SEC) for n in range(1, 4))
        )
        missing = [n for n, good_n in zip(range(1, 4), ok, strict=True) if not good_n]
        if len(missing) == 1 and time.monotonic() - started < consts.REDRAW_BEFORE_SEC:
            # Одной нет — одна бесплатная дорисовка недостающей (шаг 2.3).
            if await one(missing[0], 0.0):
                missing = []
        owner = sorted(_OWNER_REASONS & set(reasons))
        if len(missing) > 1:
            # Причина для владельца важнее прочих: сигнал уйдёт из обработчика ниже.
            raise ImageError(owner[0] if owner else reasons[0] if reasons else "boards")
        if owner:
            await _owner_signal(sm, redis, settings, owner[0])

        # Фото в рост → фото для примерки: та же проверка фото тела, что на пути примерки, —
        # вердикт модели замысла её текст анкеты мог подменить (security M-1 гейта 20.11). До
        # транзакции итога: вызов модели под локом держал бы сборку.
        body_sent = next((p for p in sent if p.slot == "body"), None)
        body_ok = (
            entry_build
            and body_sent is not None
            and await _body_check_ok(sm, settings, user_id, body_sent, ctx.get("body_checker"))
        )

        # 3. Итог
        async with sm() as s, s.begin():
            await mood_builds.lock(s, user_id)
            row = await s.get(MoodBuild, build_id, with_for_update=True)
            if row is None or row.status != "building":
                for k in written:
                    with contextlib.suppress(Exception):
                        await storage.delete(k)
                return
            boards = [dict(b) for b in row.boards or []]
            for b in boards:
                if b.get("status") != "done":
                    b["status"] = "failed"
            row.boards = boards
            first = next(b for b in boards if b.get("status") == "done")
            row.status = "done"
            row.step = None
            row.collage_key = str(first["key"])
            row.width, row.height = first.get("w"), first.get("h")
            row.provider = provider.name
            row.model = consts.IMAGE_MODEL if provider.name != "stub" else "stub"
            row.prompt_v = PROMPT_V
            row.gen_paid = paid
            face_used = bool(row.face_used) or bool(sent)
            row.face_used = face_used
            # Какое фото не подошло — в `plan.photos` по слотам; здесь только «было такое».
            row.face_skip = "photo_bad" if photos and set(keys) - good else None
            row.consent_v = face_v if face_used else None
            row.finished_at = datetime.now(UTC)
            holder = await s.get(User, user_id)
            if holder is not None:
                await mood_builds.count(s, holder, row, w, tier)
            await s.execute(
                update(StyleProfile)
                .where(StyleProfile.user_id == user_id)
                .values(collage_key=row.collage_key)
            )
            # Вещи замысла — слоем «на мудбордах» в профиль и лупу (шаг 3.4).
            await style_service.apply_plan(s, redis, user_id, plan)
            # Фото в рост, которое модель признала годным, — её фото для примерки (шаг 4.2).
            switched = (
                await _adopt_body(s, storage, user_id, sent, keys.get("body"), body_used)
                if body_ok
                else None
            )
            await mood_builds.prune(s, storage, user_id)
            secs = time.monotonic() - started
            analytics.emit(
                s,
                "mood_build_done",
                props={
                    "outcome": "ok",
                    "face": face_used,
                    "model": row.model,
                    "t_bucket": _t_bucket(secs),
                    "regen": paid > 3,
                    "boards": sum(1 for b in boards if b.get("status") == "done"),
                    # Сколько её снимков пошло в рисование (имя без «photo»: денилист ПД).
                    "refs": len(sent),
                    "trigger": row.trigger,
                    # Секунды от старта до замысла и до каждого мудборда; расход тройки в центах.
                    **timing,
                    "total_s": min(999, int(secs)),
                    "cents": spent[0] // 10_000,
                },
                actor=user_id,
            )
        written = []
        if switched is not None:
            await body_photo.after_switch(storage, *switched)
        await _notify_ready(sm, redis, user_id, build_id)
        await _entry_nit(sm, settings, user_id, build_id)
    except ImageError as exc:
        reason = exc.reason
        if reason in _OWNER_REASONS:
            await _owner_signal(sm, redis, settings, reason)
        await _drop_written(sm, storage, build_id, written)
        if await _fail(sm, build_id, reason):
            await _notify_failed(sm, user_id, build_id, reason)
    except Exception:
        _log.exception("mood build=%s crashed", build_id)
        await _drop_written(sm, storage, build_id, written)
        if await _fail(sm, build_id, "crash"):
            await _notify_failed(sm, user_id, build_id, "crash")


async def _adopt_body(
    session: AsyncSession,
    storage: StorageProvider,
    user_id: int,
    sent: Sequence[Photo],
    body_key: str | None,
    body_used: object,
) -> tuple[str | None, list[str]] | None:
    """Фото в рост из мудбордов → её фото для примерки (шаг 4.2; согласие — одна галка входа, шаг
    6). Берётся только то, что модель признала годным и что ушло в рисование; то же фото второй
    раз не переносится. → (прежний ключ, кадры кэша) для `after_switch` после коммита."""
    body = next((p for p in sent if p.slot == "body"), None)
    if body is None or not body_key or body_key == body_used:
        return None
    user = await session.get(User, user_id)
    profile = await session.get(StyleProfile, user_id)
    if user is None or profile is None or not consent_gate.foreign_allowed(user, "tryon_body"):
        return None
    ext = "png" if body.mime == "image/png" else "jpg"
    key = await body_photo.put_model_photo(storage, body.data, body.mime, ext)
    switched = await body_photo.adopt_model(session, user=user, key=key)
    profile.mood_photos = {**(profile.mood_photos or {}), BODY_USED: body_key}
    return switched


async def _body_check_ok(
    sm: async_sessionmaker[AsyncSession],
    settings: Settings,
    user_id: int,
    body: Photo,
    checker: Any = None,
) -> bool:
    """Проверка фото в рост перед примеркой (как `/wardrobe/model/photo`): один взрослый, видна
    фигура. Нет проверки (выключена, нет ключа) — годно, как на пути примерки; сбой — не
    переносим."""
    from app.services.body_photo_check import make_body_check_provider

    # Согласие перечитываем прямо перед вызовом: могла отозвать, пока рисовались мудборды.
    async with sm() as s:
        if not consent_gate.foreign_allowed(await s.get(User, user_id), "body_check"):
            return False
    try:
        res = await (checker or make_body_check_provider(settings)).check(
            image=body.data, mime=body.mime
        )
    except Exception:  # noqa: BLE001
        _log.warning("mood: проверка фото в рост упала user=%s", user_id, exc_info=True)
        return False
    if res.check == "done":
        async with sm() as s, s.begin():
            s.add(
                FeatureUsage(
                    feature="body_check", user_id=user_id, calls=1, part="photo", funding="free"
                )
            )
    return bool(res.ok)


async def _owner_signal(
    sm: async_sessionmaker[AsyncSession], redis: Redis, settings: Settings, reason: str
) -> None:
    """Ключ отозван или кончился баланс — владельцу, раз в час на причину."""
    with contextlib.suppress(Exception):
        await ops_notify.send(
            sm,
            redis,
            settings,
            event=ops_notify.OpsEvent.MOOD_PAUSED,
            entity_id=f"{reason}:{int(time.time() // 3600)}",
            payload={"reason": reason},
        )


async def _over_free_share(redis: Redis) -> bool:
    spent = await mood_builds.day_spent(redis)
    cap = consts.USD_PER_DAY * 1_000_000
    return spent is not None and spent >= cap * consts.FREE_PAUSE_SHARE


async def _defer(sm: async_sessionmaker[AsyncSession], user_id: int, build_id: int) -> None:
    """Вернуть захваченную сборку в очередь отложенной: слот живой сборки она держит, лимит не
    тратит, экран показывает «нарисую через пару часов, пришлю пуш»."""
    async with sm() as s, s.begin():
        await s.execute(
            update(MoodBuild)
            .where(MoodBuild.id == build_id, MoodBuild.status == "building")
            .values(status="queued", step=mood_builds.DEFERRED, started_at=None)
        )
    await _send(user_id, {"type": "mood:progress", "build_id": build_id, "step": "deferred"})


#: Сколько отложенных пускать за один тик: тройка — 9 картинок, семафор сервиса — 9.
RESUME_BATCH = 3


async def resume_mood_deferred(ctx: dict[str, Any]) -> int:
    """Раз в 10 минут: расход ниже 80 % — отложенные бесплатные встают в очередь по порядку;
    ждут дольше `DEFER_MAX_SEC` — `failed(timeout)` без списания и пуш «не собрался»."""
    sm: async_sessionmaker[AsyncSession] = ctx.get("sm") or SessionFactory
    redis: Redis = ctx.get("app_redis") or app_redis
    from app.workers.enqueue import enqueue_mood_build

    enqueue: Callable[..., Awaitable[None]] = ctx.get("mood_enqueue") or enqueue_mood_build
    old = datetime.now(UTC) - timedelta(seconds=consts.DEFER_MAX_SEC)
    async with sm() as s:
        expired = list(
            await s.scalars(
                select(MoodBuild.id).where(
                    MoodBuild.status == "queued",
                    MoodBuild.step == mood_builds.DEFERRED,
                    MoodBuild.created_at < old,
                )
            )
        )
    for build_id in expired:
        row = await _fail(sm, build_id, "timeout")
        if row is not None:
            await _notify_failed(sm, row.user_id, build_id, "timeout")
    if await _over_free_share(redis):
        return 0
    async with sm() as s:
        waiting = list(
            await s.scalars(
                select(MoodBuild.id)
                .where(MoodBuild.status == "queued", MoodBuild.step == mood_builds.DEFERRED)
                .order_by(MoodBuild.id)
                .limit(RESUME_BATCH)
            )
        )
    n = 0
    for build_id in waiting:
        async with sm() as s, s.begin():
            got = await s.scalar(
                update(MoodBuild)
                .where(
                    MoodBuild.id == build_id,
                    MoodBuild.status == "queued",
                    MoodBuild.step == mood_builds.DEFERRED,
                )
                # `started_at` — момент пуска: по нему свип считает срок очереди.
                .values(step=None, started_at=datetime.now(UTC))
                .returning(MoodBuild.id)
            )
        if got is None:
            continue
        try:
            await enqueue(build_id, resume=f"r{int(time.time())}")
            n += 1
        except Exception:  # noqa: BLE001 — очередь лежит: вернём в отложенные до следующего тика
            async with sm() as s, s.begin():
                await s.execute(
                    update(MoodBuild)
                    .where(MoodBuild.id == build_id, MoodBuild.status == "queued")
                    .values(step=mood_builds.DEFERRED)
                )
    return n


async def _drop_written(
    sm: async_sessionmaker[AsyncSession],
    storage: StorageProvider,
    build_id: int,
    written: list[str],
) -> None:
    """Неудачная сборка: её картинки не показываются — удаляем и снимаем ключи из сборки."""
    if not written:
        return
    for k in written:
        with contextlib.suppress(Exception):
            await storage.delete(k)
    with contextlib.suppress(Exception):
        async with sm() as s, s.begin():
            row = await s.get(MoodBuild, build_id, with_for_update=True)
            if row is not None and row.status == "building":
                row.boards = [{"n": b.get("n"), "status": "failed"} for b in row.boards or []]


async def _entry_nit(
    sm: async_sessionmaker[AsyncSession], settings: Settings, user_id: int, build_id: int
) -> None:
    """Вход: мудборды готовы — Нить начинает отвечать, пока она их смотрит. Сбой здесь сборку не
    роняет: вопрос задаст переход к Нити."""
    from app.services import onboarding3
    from app.workers.enqueue import enqueue_stylist_answer

    try:
        answer_id = await onboarding3.on_collage_ready(sm, settings, user_id, build_id)
        if answer_id is not None:
            await enqueue_stylist_answer(answer_id)
    except Exception:  # noqa: BLE001
        _log.warning("mood build=%s: entry Nit not started", build_id, exc_info=True)


def _t_bucket(secs: float) -> str:
    for edge in (30, 60, 90, 120, 180):
        if secs <= edge:
            return f"le{edge}"
    return "gt180"


# ── свипы ─────────────────────────────────────────────────────────────────────────────────────


async def sweep_mood_stale(ctx: dict[str, Any]) -> int:
    """Сборка дольше `BUILD_STALE_SEC` — `failed(timeout)` без списания. В очереди срок идёт от
    постановки, в работе — от старта (tester L-7)."""
    sm: async_sessionmaker[AsyncSession] = ctx.get("sm") or SessionFactory
    cutoff = datetime.now(UTC) - timedelta(seconds=consts.BUILD_STALE_SEC)
    async with sm() as s:
        stale = list(
            await s.scalars(
                select(MoodBuild.id).where(
                    or_(
                        # Отложенная ждёт крон (`resume_mood_deferred`), не свип; пущенная — от
                        # пуска (`started_at`), а не от постановки.
                        and_(
                            MoodBuild.status == "queued",
                            func.coalesce(MoodBuild.step, "") != mood_builds.DEFERRED,
                            func.coalesce(MoodBuild.started_at, MoodBuild.created_at) < cutoff,
                        ),
                        and_(
                            MoodBuild.status == "building",
                            func.coalesce(MoodBuild.started_at, MoodBuild.created_at) < cutoff,
                        ),
                    )
                )
            )
        )
    n = 0
    for build_id in stale:
        row = await _fail(sm, build_id, "timeout")
        if row is not None:
            n += 1
            await _notify_failed(sm, row.user_id, build_id, "timeout")
    return n


async def sweep_mood_face_orphans(ctx: dict[str, Any]) -> int:
    """Копии её фото прежнего коллажа, которые не удалились после задачи, — раз в час (3.3)."""
    settings = get_settings()
    redis: Redis = ctx.get("app_redis") or app_redis
    storage: StorageProvider = ctx.get("storage") or make_storage(settings)
    try:
        due = await redis.zrangebyscore(FACE_PENDING, 0, time.time())
    except Exception:  # noqa: BLE001
        return 0
    n = 0
    for raw in due:
        key = raw.decode() if isinstance(raw, bytes) else str(raw)
        if not key.startswith(FACE_PREFIX):
            continue
        with contextlib.suppress(Exception):
            await storage.delete(key)
            n += 1
        with contextlib.suppress(Exception):
            await redis.zrem(FACE_PENDING, raw)
    return n


async def sweep_mood_share(ctx: dict[str, Any]) -> int:
    """Картинки шеринга старше суток (8.3)."""
    settings = get_settings()
    storage: StorageProvider = ctx.get("storage") or make_storage(settings)
    cutoff = datetime.now(UTC) - timedelta(hours=24)
    n = 0
    try:
        keys = await storage.list_keys("mood-share/")
    except Exception:  # noqa: BLE001
        return 0
    for key, modified in keys:
        if modified < cutoff:
            with contextlib.suppress(Exception):
                await storage.delete(key)
                n += 1
    return n


async def mood_weekly(ctx: dict[str, Any]) -> int:
    """Раз в неделю: сводка просьб об удалении у провайдера (4.4) и чистка старых жалоб (9.4)."""
    settings = get_settings()
    sm: async_sessionmaker[AsyncSession] = ctx.get("sm") or SessionFactory
    redis: Redis = ctx.get("app_redis") or app_redis
    storage: StorageProvider = ctx.get("storage") or make_storage(settings)
    async with sm() as s, s.begin():
        await mood_builds.sweep_reports(s, storage)
    try:
        ids = sorted(
            (r.decode() if isinstance(r, bytes) else str(r))
            for r in await redis.smembers(mood_builds.DELETE_REQUESTS_KEY)  # type: ignore[misc]
        )
    except Exception:  # noqa: BLE001
        return 0
    if not ids:
        return 0
    sent = await ops_notify.send(
        sm,
        redis,
        settings,
        event=ops_notify.OpsEvent.MOOD_DELETE_REQUESTS,
        entity_id=f"week:{int(time.time() // (7 * 86_400))}",
        payload={"count": len(ids), "ids": ", ".join(ids[:50])},
    )
    if sent:
        with contextlib.suppress(Exception):
            await redis.srem(mood_builds.DELETE_REQUESTS_KEY, *ids[:50])  # type: ignore[misc]
    return len(ids)


#: Сирота моложе — может быть залита, но ещё не закоммичена в профиль.
MOOD4_ORPHAN_HOURS = 1


async def sweep_mood4_orphans(ctx: dict[str, Any]) -> int:
    """Её фото для мудбордов (`mood4/`), на которые не ссылается ни один профиль: не удалилось после
    замены, удаления слота или отзыва «Моё фото в мудбордах» (security M-2 гейта 20.11). Фото лица —
    ПД, вечной сироты в бакете быть не должно. Раз в сутки."""
    settings = get_settings()
    sm: async_sessionmaker[AsyncSession] = ctx.get("sm") or SessionFactory
    storage: StorageProvider = ctx.get("storage") or make_storage(settings)
    cutoff = datetime.now(UTC) - timedelta(hours=MOOD4_ORPHAN_HOURS)
    listed = [
        k for k, mod in await storage.list_keys(f"{style_service.PHOTO_PREFIX}/") if mod < cutoff
    ]
    if not listed:
        return 0
    async with sm() as s:
        rows = (
            await s.scalars(
                select(StyleProfile.mood_photos).where(StyleProfile.mood_photos.is_not(None))
            )
        ).all()
    referenced = {str(v) for photos in rows for v in (photos or {}).values() if v}
    purged = 0
    for key in listed:
        if key in referenced:
            continue
        with contextlib.suppress(Exception):
            await storage.delete(key)
            purged += 1
    if purged:
        _log.info("mood4: удалено сирот %s", purged)
    return purged
