"""Воркер коллажа мудборда (`21-wave5-spec.md` шаги 2–5, 9).

Одна задача медиа-очереди на сборку: текст → рисунок → проверка → картинка в S3. Шаги — в сокет
(`mood:progress`), итог — `mood:ready` / `mood:failed` и пуш, если её нет на экране сборки.

Деньги: каждый внешний вызов — строка `feature_usage` (`mood_prompt`, `mood_gen`, `mood_check`), а
засчитанная в лимит сборка — `mood_build`, только готовая. Сбой лимит не тратит.
Её фото: отдельная копия ≤ 1024 px без EXIF под случайным ключом, подписанная ссылка на 10 минут,
удаление сразу после задачи; к провайдеру в хранилище не загружается (гейт legal 22.10). Уходит
только проверенный снимок, только получателю из согласия и только пока согласие живо: оно
перечитывается перед каждой генерацией (гейты 22.10, security H-1, H-2, M-6). Id каждой задачи с
её фото копится в сборке — для просьбы об удалении при отзыве и удалении аккаунта (M-4).
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import logging
import secrets
import time
import uuid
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
    consent_gate,
    entitlements,
    onboarding2_service,
    ops_notify,
    presence,
    push_service,
)
from app.services.images import process_image_async
from app.services.mood import REF_SUFFIXES, REFS_DIR, consts
from app.services.mood import builds as mood_builds
from app.services.mood import prompt as mood_prompt
from app.services.mood.provider import (
    DrawRequest,
    ImageError,
    MoodImageProvider,
    RefImage,
    make_provider,
    normalize_image,
)
from app.services.storage import StorageProvider, make_storage
from app.services.style_service import IMG_DIR
from app.services.stylist import quota as stylist_quota
from app.ws.manager import manager

_log = logging.getLogger("swap.mood")

FACE_PREFIX = "mood-face/"
FACE_URL_TTL_SEC = 600
FACE_PENDING = "mood:face:pending"
SLOTS_KEY = "mood:gen:slots"
SLOT_WAIT_SEC = 30
#: Места под референсы у модели: Qwen — 3, Grok — 10, Flare — 16.
REF_SLOTS = {"alibaba/qwen-image-3/edit": 3, "xai/grok-imagine-image-2.0": 10}
#: Кому может уйти её фото: получатель из согласия `mood_face` — Higgsfield (гейт legal 22.10);
#: заглушка никуда не отправляет. Запасной OpenAI в согласии не назван (security 22.10, M-6).
FACE_PROVIDERS = frozenset({"higgsfield", "stub"})


async def _send(user_id: int, message: dict[str, Any]) -> None:
    with contextlib.suppress(Exception):
        await manager.send_to_user(user_id, message)


def _owner_refs() -> list[RefImage]:
    """Референсы владельца (3–4 файла). Пусто, пока он их не принёс."""
    out: list[RefImage] = []
    if not REFS_DIR.is_dir():
        return out
    for p in sorted(REFS_DIR.iterdir()):
        mime = REF_SUFFIXES.get(p.suffix.lower())
        if mime is None:
            continue
        data = p.read_bytes()
        out.append(RefImage(hashlib.sha256(data).hexdigest()[:24], mime, data=data))
    return out


def refs_version(refs: list[RefImage]) -> str:
    h = hashlib.sha256("".join(r.sha for r in refs).encode()).hexdigest()
    return h[:12] if refs else "none"


_BOARD_RANK = {"me": 0, "want": 1, "pretty": 2}


def _board_refs(answers: dict[str, Any], limit: int, *, need_one: bool = False) -> list[RefImage]:
    """Её доски «Это я», за ними «Хочу так» — генерации владельца, прав третьих лиц нет (2.3).
    «Красиво» — только при `need_one`: у модели правки картинка на входе обязательна, а
    референсов владельца ещё может не быть."""
    status = answers.get("status") or {}
    picked = sorted(
        (
            (_BOARD_RANK[str(st)], int(n))
            for n, st in status.items()
            if str(n).isdigit() and str(st) in _BOARD_RANK
        ),
    )
    if not need_one:
        picked = [p for p in picked if p[0] < 2]
    elif any(p[0] < 2 for p in picked):
        picked = [p for p in picked if p[0] < 2]
    out: list[RefImage] = []
    for _, n in picked:
        if len(out) >= limit:
            break
        p = IMG_DIR / f"board-{n}.webp"
        if p.is_file():
            data = p.read_bytes()
            out.append(RefImage(hashlib.sha256(data).hexdigest()[:24], "image/webp", data=data))
    return out


def mood_input(profile: StyleProfile, build: MoodBuild, face: bool) -> mood_prompt.MoodInput:
    answers = dict(profile.answers or {})
    boards = tuple(
        (int(n), str(st)) for n, st in (answers.get("status") or {}).items() if str(n).isdigit()
    )
    refine = answers.get("refine") or {}
    return mood_prompt.MoodInput(
        boards=boards,
        words=tuple(str(w) for w in profile.words or ())[:3],
        palette=tuple(c for c in profile.palette or () if isinstance(c, dict)),
        avoid=tuple(str(a) for a in answers.get("avoid") or () if a != "none"),
        animal=profile.animal,
        plant=refine.get("plant"),
        places=tuple(refine.get("place") or ()),
        phrase=refine.get("phrase"),
        meh=build.reason if build.trigger == "meh" else None,
        face=face,
    )


async def _slot(redis: Redis) -> bool:
    """Глобальный семафор генераций (3.4): не больше N одновременно. Ждём до 30 с."""
    limit = consts.GEN_CONCURRENCY
    deadline = time.monotonic() + SLOT_WAIT_SEC
    while True:
        try:
            n = int(await redis.incr(SLOTS_KEY))
            # Срок — только новому ключу: продление на каждом `incr` держало бы вечно места,
            # утёкшие после убитого воркера (гейты 22.10, security L-3 / tester L-6).
            await redis.expire(SLOTS_KEY, 900, nx=True)
        except Exception:  # noqa: BLE001 — Valkey лежит: без семафора, провайдер сам ответит 400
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
    sm: async_sessionmaker[AsyncSession], redis: Redis, settings: Settings, micro: int
) -> None:
    if micro <= 0:
        return
    key = mood_builds.usd_day_key()
    with contextlib.suppress(Exception):
        total = int(await redis.incrby(key, micro))
        await redis.expire(key, 2 * 86_400)
        cap = consts.USD_PER_DAY * 1_000_000
        if total >= cap and total - micro < cap:
            await ops_notify.send(
                sm,
                redis,
                settings,
                event=ops_notify.OpsEvent.MOOD_PAUSED,
                entity_id=f"cap:{mood_builds.usd_day_key()}",
                payload={"reason": "daily_cap"},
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


async def _face_ref(
    storage: StorageProvider, redis: Redis, key: str | None
) -> tuple[RefImage, str] | None:
    """Копия её фото для генерации: ≤ 1024 px, без EXIF, ключ — случайный UUID (2.5, 3.3)."""
    if not key:
        return None
    try:
        raw = await storage.get(str(key))
        clean, ctype, ext = await process_image_async(raw, 1024)
    except Exception:  # noqa: BLE001 — нет фото — рисуем без неё
        _log.warning("mood face copy failed", exc_info=True)
        return None
    copy_key = f"{FACE_PREFIX}{uuid.uuid4().hex}.{ext}"
    await storage.put(copy_key, clean, ctype)
    with contextlib.suppress(Exception):
        await redis.zadd(FACE_PENDING, {copy_key: time.time() + 3600})
    url = storage.url(copy_key, ttl_sec=FACE_URL_TTL_SEC)
    return RefImage(hashlib.sha256(clean).hexdigest()[:24], ctype, url=url), copy_key


FACE_CHECK_TTL_SEC = 30 * 86_400
#: Причины проверки снимка, при которых её фото в генерацию не уходит (гейт legal 22.10).
FACE_BLOCK = frozenset({"child", "many", "none", "refused", "face"})


async def _face_check(
    settings: Settings, storage: StorageProvider, redis: Redis, key: str
) -> str | None:
    """Проверка снимка перед отправкой (2.5): один человек, не ребёнок, лицо видно (сверка 26.10).
    → причина отказа или `None`. Вердикт модели кэшируется на 30 дней по ключу снимка. Сверки лиц
    нет: «видно ли лицо» — не «чьё лицо»."""
    from app.services.body_photo_check import make_body_check_provider

    cache = f"mood:facecheck3:{hashlib.sha256(key.encode()).hexdigest()[:24]}"
    with contextlib.suppress(Exception):
        hit = await redis.get(cache)
        if hit is not None:
            val = hit.decode() if isinstance(hit, bytes) else str(hit)
            return val or None
    try:
        raw = await storage.get(key)
        verdict = await make_body_check_provider(settings).check(
            image=raw, mime="image/jpeg", face=True
        )
    except Exception:  # noqa: BLE001 — нет снимка или проверки: фото не уходит
        return "unchecked"
    if verdict.check != "done" or (not verdict.ok and not verdict.reasons):
        # «Не годится» без причины из закрытого списка — модель что-то увидела, но не назвала:
        # такое фото не уходит, и вердикт не кэшируется (security 26.10, M-2).
        # Проверки не было (сбой Anthropic, кончились кредиты, выключатель): непроверенный снимок
        # не уходит, и пропуск не кэшируется — следующая сборка проверит заново (security H-1).
        return "unchecked"
    blocked = sorted(FACE_BLOCK & set(verdict.reasons))
    reason = blocked[0] if blocked else None
    with contextlib.suppress(Exception):
        await redis.set(cache, reason or "", ex=FACE_CHECK_TTL_SEC)
    return reason


async def _drop_face(storage: StorageProvider, redis: Redis, copy_key: str | None) -> None:
    if not copy_key:
        return
    with contextlib.suppress(Exception):
        await storage.delete(copy_key)
    with contextlib.suppress(Exception):
        await redis.zrem(FACE_PENDING, copy_key)


async def _face_allowed(sm: async_sessionmaker[AsyncSession], user_id: int) -> bool:
    """Согласие на её фото — живое прямо сейчас: читается перед каждой генерацией, не один раз на
    сборку. Отзыв в очереди, на тексте, на проверке или между попытками отрезает фото (H-2). Те же
    условия, что у цели `mood_face`: своё согласие, трансграничное, не удалена, не демо (N2)."""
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
    """Задача, куда ушло её фото, — в журнал сборки, удачная или нет (M-4). Если согласие отозвали
    или аккаунт удалили, пока задача шла, — просьба об удалении сразу: сводку тогда уже собрали."""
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


def _idem(req_id: str, build_id: int, attempt: int) -> str:
    """`Idempotency-Key` без наших id и ключа клиента — непрозрачный отпечаток, тот же на повторе
    запуска (спека 2.3, security L-6)."""
    return hashlib.sha256(f"{req_id}:{build_id}:{attempt}".encode()).hexdigest()[:32]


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


async def run_mood_build(ctx: dict[str, Any], build_id: int) -> None:
    settings = get_settings()
    sm: async_sessionmaker[AsyncSession] = ctx.get("sm") or SessionFactory
    redis: Redis = ctx.get("app_redis") or app_redis
    storage: StorageProvider = ctx.get("storage") or make_storage(settings)
    provider: MoodImageProvider | None = ctx.get("mood_provider") or make_provider(settings, redis)

    async with sm() as s, s.begin():
        user_id = await s.scalar(
            update(MoodBuild)
            .where(MoodBuild.id == build_id, MoodBuild.status == "queued")
            .values(status="building", step="prompt", started_at=datetime.now(UTC))
            .returning(MoodBuild.user_id)
        )
    if user_id is None:
        _log.info("mood build=%s: не в очереди", build_id)
        return

    async def step(name: str) -> None:
        async with sm() as s2, s2.begin():
            await s2.execute(update(MoodBuild).where(MoodBuild.id == build_id).values(step=name))
        await _send(user_id, {"type": "mood:progress", "build_id": build_id, "step": name})

    if provider is None:
        if await _fail(sm, build_id, "unavailable"):
            await _notify_failed(sm, user_id, build_id, "unavailable")
        return

    face_copy: str | None = None
    orphan: str | None = None
    started = time.monotonic()
    try:
        async with sm() as s:
            build = await s.get(MoodBuild, build_id)
            user = await s.get(User, user_id)
            profile = await s.get(StyleProfile, user_id)
            if build is None or user is None or user.deleted_at is not None or profile is None:
                await _fail(sm, build_id, "gone")
                return
            w = await mood_builds.window(s, user)
            plan = (await entitlements.plan_of(s, user_id)).plan
            demo = consent_gate.is_demo_2_0(user)
            use_claude = consent_gate.foreign_allowed(user, "mood_generation")
            want_face = (
                user.mood_face_consent is True
                and onboarding2_service.has_body_photo(user)
                and not demo
                and use_claude
                and provider.name in FACE_PROVIDERS
            )
            # Дальше — без сессии: всё нужное забираем простыми значениями.
            inp = mood_input(profile, build, want_face)
            answers = dict(profile.answers or {})
            req_id = build.req_id
            tryon_key = str(user.tryon_model_key) if user.tryon_model_key else None

        # 1. Текст
        written, spent = await mood_prompt.write(settings, inp, use_claude=use_claude)
        if spent is not None:
            cost = stylist_quota.cost_usd_micro(
                settings, spent.model, spent.input_tokens or 0, spent.output_tokens or 0
            )
            async with sm() as s, s.begin():
                s.add(
                    _usage_row(
                        "mood_prompt",
                        user_id,
                        build_id,
                        provider="anthropic",
                        model=spent.model,
                        cost=cost,
                        period_key=w.key,
                        plan=plan,
                        tin=spent.input_tokens,
                        tout=spent.output_tokens,
                    )
                )

        # 2. Референсы: её фото первым, потом владельца, потом её доски.
        slots = REF_SLOTS.get(provider.model, 16)
        refs: list[RefImage] = []
        face_reason: str | None = None
        if want_face and not await _face_allowed(sm, user_id):
            # Отозвала, пока писался текст: снимок не уходит и на проверку (security M3, волна 7).
            want_face = False
        if want_face and tryon_key:
            face_reason = await _face_check(settings, storage, redis, tryon_key)
            if face_reason is None:
                got = await _face_ref(storage, redis, tryon_key)
                if got is not None:
                    refs.append(got[0])
                    face_copy = got[1]
        owner = _owner_refs()
        refs += owner[: max(0, slots - len(refs) - (1 if slots > 3 else 0))]
        refs += _board_refs(answers, max(0, slots - len(refs)), need_one=not refs)
        face_used = bool(face_copy)
        face_skip = None if face_used or not want_face else (face_reason or "no_photo")
        # Версия текста согласия на лицо — до проверки: по `mf-1` (Anthropic не назван) коллаж с
        # лицом проверяется прежней схемой, без разбора (security 17.11, L-2).
        face_v: str | None = None
        if face_used:
            async with sm() as s:
                face_v = await _face_consent_v(s, user_id)
        read_ok = not face_used or face_v == consts.FACE_CONSENT_V
        seed = secrets.randbelow(2_147_483_647)

        await step("draw")
        if not await _slot(redis):
            raise ImageError("busy")
        verdict = mood_prompt.SKIPPED
        result = None
        paid = 0
        try:
            for attempt in range(2):
                if face_copy and not await _face_allowed(sm, user_id):
                    # Выключила фото посреди сборки — дальше рисуем без неё (H-2).
                    refs = [r for r in refs if r.url is None] or _board_refs(
                        answers, 1, need_one=True
                    )
                    await _drop_face(storage, redis, face_copy)
                    face_copy = None
                    face_used = False
                    face_skip = None
                negative = written.negative + (
                    ", any text, any lettering, any logo" if attempt else ""
                )
                req = DrawRequest(
                    prompt=written.prompt,
                    negative=negative,
                    refs=tuple(refs),
                    seed=seed + attempt,
                    idem_key=_idem(req_id, build_id, attempt),
                )
                try:
                    result = await provider.draw(req)
                except ImageError as exc:
                    if face_copy:
                        await _note_face_request(sm, redis, build_id, user_id, exc.request_id)
                    if exc.charged:
                        paid += 1
                        await _record_gen(
                            sm,
                            redis,
                            settings,
                            user_id,
                            build_id,
                            provider,
                            exc.cost_usd_micro,
                            w,
                            plan,
                        )
                    raise
                if face_copy:
                    await _note_face_request(sm, redis, build_id, user_id, result.request_id)
                paid += 1
                await _record_gen(
                    sm, redis, settings, user_id, build_id, provider, result.cost_usd_micro, w, plan
                )
                await step("check")
                if face_used and read_ok and not await _face_allowed(sm, user_id):
                    read_ok = False  # отозвала лицо посреди сборки (security 17.11, L-10)
                verdict, chk = await mood_prompt.check(settings, result.image, read=read_ok)
                if chk is not None:
                    c = stylist_quota.cost_usd_micro(
                        settings, chk.model, chk.input_tokens or 0, chk.output_tokens or 0
                    )
                    async with sm() as s, s.begin():
                        s.add(
                            _usage_row(
                                "mood_check",
                                user_id,
                                build_id,
                                provider="anthropic",
                                model=chk.model,
                                cost=c,
                                period_key=w.key,
                                plan=plan,
                                tin=chk.input_tokens,
                                tout=chk.output_tokens,
                            )
                        )
                if face_copy and not verdict.checked and provider.name != "stub":
                    # Коллаж с её лицом без проверки не показываем (владелец 23.10, security L-4):
                    # проверка не ответила — сборка «не собрался», лимит не тратится, генерация
                    # оплачена. Заглушка никуда фото не шлёт, на деве проверки может не быть.
                    raise ImageError("check")
                if not verdict.hard:
                    break
                _log.info("mood build=%s: брак на попытке %s", build_id, attempt + 1)
                await step("draw")
        finally:
            await _release(redis)
        if result is None or verdict.hard:
            raise ImageError("quality")

        # 3. Картинка
        image, width, height = normalize_image(result.image)
        key = f"mood/{user_id}/{build_id}-{secrets.token_hex(6)}.jpg"
        await storage.put(key, image, "image/jpeg")
        # До записи в БД картинка ничья: если конец сборки не запишется (дедлок с удалением
        # аккаунта, обрыв), её не найдёт ни один свип — удаляем в обработчике (tester M-5).
        orphan = key

        if face_used and read_ok and not await _face_allowed(sm, user_id):
            read_ok = False  # отзыв между проверкой и записью (security 17.11, L-10)
        async with sm() as s, s.begin():
            await mood_builds.lock(s, user_id)
            row = await s.get(MoodBuild, build_id, with_for_update=True)
            if row is None or row.status != "building":
                # Сбросили или удалили посреди сборки — картинка не нужна.
                with contextlib.suppress(Exception):
                    await storage.delete(key)
                return
            row.status = "done"
            row.step = None
            row.collage_key = key
            row.width, row.height = width, height
            row.provider = result.provider
            row.model = result.model
            row.prompt_v = mood_prompt.PROMPT_V
            row.refs_v = refs_version(owner)
            row.seed = result.seed
            row.provider_request_id = result.request_id
            row.face_used = face_used
            row.face_skip = face_skip
            row.consent_v = face_v if face_used else None
            # SPEC-3, шаг 14 (C3): вещи и палитра коллажа. Коллаж с её лицом разбирается, только
            # если согласие дано по тексту, где назван Anthropic (`mf-2`; повторный юр-гейт 17.11).
            row.collage_read = (
                verdict.read
                if read_ok or not face_used
                else None
            )
            row.gen_paid = paid
            row.finished_at = datetime.now(UTC)
            await mood_builds.count(s, row, w, plan)
            await s.execute(
                update(StyleProfile).where(StyleProfile.user_id == user_id).values(collage_key=key)
            )
            await mood_builds.prune(s, storage, user_id)
            secs = time.monotonic() - started
            analytics.emit(
                s,
                "mood_build_done",
                props={
                    "outcome": "ok",
                    "face": face_used,
                    "model": result.model,
                    "t_bucket": _t_bucket(secs),
                    "regen": paid > 1,
                    "src": written.source,
                },
                actor=user_id,
            )
        orphan = None
        await _notify_ready(sm, redis, user_id, build_id)
        await _entry_nit(sm, settings, user_id, build_id)
    except ImageError as exc:
        reason = exc.reason
        if reason in ("auth", "credits"):
            # Ключ отозван или кончился баланс у провайдера — владельцу, раз в час на причину.
            with contextlib.suppress(Exception):
                await ops_notify.send(
                    sm,
                    redis,
                    settings,
                    event=ops_notify.OpsEvent.MOOD_PAUSED,
                    entity_id=f"{reason}:{int(time.time() // 3600)}",
                    payload={"reason": reason},
                )
        if await _fail(sm, build_id, reason):
            await _notify_failed(sm, user_id, build_id, reason)
    except Exception:
        _log.exception("mood build=%s crashed", build_id)
        if orphan:
            with contextlib.suppress(Exception):
                await storage.delete(orphan)
        if await _fail(sm, build_id, "crash"):
            await _notify_failed(sm, user_id, build_id, "crash")
    finally:
        await _drop_face(storage, redis, face_copy)


async def _face_consent_v(session: AsyncSession, user_id: int) -> str | None:
    """Версия текста, по которой она последней дала согласие на лицо в коллаже."""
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


async def _entry_nit(
    sm: async_sessionmaker[AsyncSession], settings: Settings, user_id: int, build_id: int
) -> None:
    """Вход 3 (SPEC-3, шаг 14): коллаж готов — Нить начинает отвечать, пока она его смотрит.
    Сбой здесь коллаж не роняет: вопрос задаст переход к Нити."""
    from app.services import onboarding3
    from app.workers.enqueue import enqueue_stylist_answer

    try:
        answer_id = await onboarding3.on_collage_ready(sm, settings, user_id, build_id)
        if answer_id is not None:
            await enqueue_stylist_answer(answer_id)
    except Exception:  # noqa: BLE001
        _log.warning("mood build=%s: entry Nit not started", build_id, exc_info=True)


async def _record_gen(
    sm: async_sessionmaker[AsyncSession],
    redis: Redis,
    settings: Settings,
    user_id: int,
    build_id: int,
    provider: MoodImageProvider,
    cost: int,
    w: mood_builds.Window,
    plan: str,
) -> None:
    async with sm() as s, s.begin():
        s.add(
            _usage_row(
                "mood_gen",
                user_id,
                build_id,
                provider=provider.name,
                model=provider.model,
                cost=cost,
                period_key=w.key,
                plan=plan,
            )
        )
    await _spend(sm, redis, settings, cost)


def _t_bucket(secs: float) -> str:
    for edge in (30, 60, 90, 120, 180):
        if secs <= edge:
            return f"le{edge}"
    return "gt180"


# ── свипы ─────────────────────────────────────────────────────────────────────────────────────


async def sweep_mood_stale(ctx: dict[str, Any]) -> int:
    """Сборка дольше `mood_build_stale_sec` — `failed(timeout)` без списания (2.7). В очереди срок
    идёт от постановки, в работе — от старта: худший путь воркера (текст, проверка, место, две
    генерации с ожиданием) длиннее 300 с от постановки, и живую сборку убивало (tester L-7)."""
    sm: async_sessionmaker[AsyncSession] = ctx.get("sm") or SessionFactory
    cutoff = datetime.now(UTC) - timedelta(seconds=consts.BUILD_STALE_SEC)
    async with sm() as s:
        stale = list(
            await s.scalars(
                select(MoodBuild.id).where(
                    or_(
                        and_(MoodBuild.status == "queued", MoodBuild.created_at < cutoff),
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
    """Копии её фото, которые не удалились после задачи (падение воркера), — раз в час (3.3)."""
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
    """Раз в неделю: сводка просьб об удалении у Higgsfield (4.4) и чистка старых жалоб (9.4)."""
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
