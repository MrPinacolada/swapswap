"""Онбординг SWAP 2.0 (волна 1, `08-wave1-spec.md` §2): состояние, колода, фото с проверкой,
примерка входа.
"""

from __future__ import annotations

import contextlib
import json
import secrets
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any

from fastapi import APIRouter, File, Response, UploadFile
from sqlalchemy import select

from app.api.deps import (
    ActiveUser,
    BodyCheckDep,
    MoodBuildEnqueueDep,
    OnboardingTryonEnqueueDep,
    RedisDep,
    SessionDep,
    SessionmakerDep,
    StorageDep,
    StylistAnswerEnqueueDep,
    TryonSavedEnqueueDep,
)
from app.core.config import get_settings
from app.core.errors import AppError
from app.core.ratelimit import Window, enforce, enforce_tryon_model_photo_quota
from app.models.feature_usage import FeatureUsage
from app.models.look import Look
from app.models.shop_product_features import ShopProductFeatures
from app.models.user import User
from app.schemas.onboarding2 import (
    OnboardingAlternative,
    OnboardingAlternativeItem,
    OnboardingDeckCard,
    OnboardingStateOut,
    OnboardingStatePatch,
    OnboardingTryonOut,
    PhotoAcceptIn,
    PhotoCheckOut,
)
from app.services import (
    analytics,
    body_photo,
    consent_gate,
    free_grants,
    look_service,
    onboarding2_service,
    onboarding3,
    shop_features,
    shop_service,
    style_service,
)
from app.services.autopost.wording import CATEGORY_SINGULAR
from app.services.storage import StorageProvider, storage_key
from app.services.tryon_video import MEDIA_TTL_SEC

router = APIRouter(
    prefix="/onboarding",
    tags=["onboarding"],
)

#: Тикет «Всё равно использовать»: снимок лежит во временном `tryon-check/` 10 минут.
_CHECK_TTL_SEC = 600
_CHECK_KEY = "onb2:check:{check_id}"
_CHECK_PREFIX = "tryon-check"
#: Опрос состояния: 3 с первые 30 с примерки, потом 8 с (ux 5).
_POLL_FAST_MS, _POLL_SLOW_MS, _POLL_FAST_FOR_SEC = 3000, 8000, 30
_TERMINAL = {"ready", "partial", "failed", "consent_missing"}
#: Примерка без движения дольше этого — сбой (воркер упал между шагами, сдача по локу без
#: события): иначе вход навсегда стоит на «Пока примеряю» (tester 19.10 M-4).
# 30 минут: дольше самой долгой законной очереди (лок слейта ждёт до ~8 минут, цепочка идёт
# 2–3), иначе повтор по «зависанию» запускал бы вторую платную цепочку (tester 19.10 LOW).
_STALE = timedelta(minutes=30)
#: «Всё равно использовать» — только для мягких причин (§2.3 п. 5, security 19.10 L-1).
_SOFT_REASONS = frozenset({"dark", "mirror", "cover"})


def _consent_or_403(user: User, purpose: str, body_key: str | None = None) -> None:
    if consent_gate.is_demo_2_0(user) and purpose in ("tryon_body", "body_check"):
        # Свой код: на `consent_required` клиент поднимает экран согласий, и ревьюер стора
        # ходил бы по кругу «согласие → фото → 403» (tester 19.10 M-10).
        raise AppError("demo_body_photo", "В демо-аккаунте примерка только на готовой фигуре.", 403)
    if not consent_gate.foreign_allowed(user, purpose, body_key=body_key):
        raise AppError("consent_required", "Нужно согласие на передачу фото.", 403)


def _status(look: Look) -> str:
    """Статус примерки входа для клиента: зависшая `queued`/`rendering` — сбой."""
    status = look.render_state or "queued"
    if status in ("queued", "rendering") and look.updated_at is not None:
        if datetime.now(UTC) - look.updated_at > _STALE:
            return "failed"
    return status


def _can_retry(look: Look) -> bool:
    return _status(look) == "failed" and look.render_attempts < onboarding2_service.MAX_RETRIES


@router.get("/state", response_model=OnboardingStateOut)
async def get_state(
    user: ActiveUser, session: SessionDep, redis: RedisDep, storage: StorageDep, flow: int = 2
) -> OnboardingStateOut:
    """Шаг входа плюс выведенное из данных. Опрашивается во время примерки (страховка к сокету),
    поэтому окно 40 в минуту. `flow=4` — клиент входа v4 (мудборд теста 4): непройденный вход
    переводится на его шаги. Клиент без `flow=4` (старый JS до OTA) получает `required=false`
    (шаг 4.3: прежние входы закрыты)."""
    await enforce(redis, [Window(f"rl:onb2:state:{user.id}", 40, 60)])
    v4 = onboarding2_service.FLOW_V4
    if flow == v4 and onboarding2_service.flow_of(user) != v4:
        if await onboarding2_service.begin_v4(session, user):
            await session.commit()
    st = onboarding2_service.state_of(user)
    if flow != v4 or st.get("flow") != v4:
        return OnboardingStateOut(
            required=False,
            step="done",
            deck_done=True,
            photo_skipped=True,
            hearts=0,
            has_body_photo=onboarding2_service.has_body_photo(user),
            city=user.city,
            fit_done=True,
            birth_done=True,
            started_at=st["started_at"],
            tryon=None,
            poll_after_ms=None,
        )
    return OnboardingStateOut(
        required=onboarding2_service.required(user, get_settings()),
        step=st["step"],
        flow=v4,
        deck_done=False,
        photo_skipped=st["photo_skipped"],
        hearts=0,
        has_body_photo=onboarding2_service.has_body_photo(user),
        city=user.city,
        fit_done=any(
            v is not None for v in (user.figure, user.height_cm, user.size_top, user.size_bottom)
        ),
        birth_done=True,
        started_at=st["started_at"],
        tryon=None,
        poll_after_ms=None,
        answer_id=st.get("answer_id"),
        build_id=st.get("build_id"),
        first_look=st.get("first_look"),
        build_error=st.get("build_error"),
    )


def _poll_after(look: Look | None) -> int | None:
    if look is None:
        return None
    if _status(look) in _TERMINAL:
        # Кадр готов, видео ещё в работе: приложение ждёт его на экране ожидания (владелец 26.10).
        return _POLL_FAST_MS if look.video_state in ("queued", "rendering") else None
    age = (datetime.now(UTC) - look.created_at).total_seconds()
    return _POLL_FAST_MS if age < _POLL_FAST_FOR_SEC else _POLL_SLOW_MS


async def _tryon_out(
    session: Any, storage: StorageProvider, look: Look, st: dict[str, Any]
) -> OnboardingTryonOut:
    members = await look_service.members_for(session, [look.id])
    # Состав коротко, как на холсте («Свитер, джинсы, пальто»): вещь в единственном числе по
    # атомику, а не длинное название товара («Футболка свободного кроя из…» не влезала в плашку).
    names = [
        CATEGORY_SINGULAR.get(wi.category_key or "") or wi.title
        for _li, wi in members.get(look.id, [])
        if wi.title or wi.category_key
    ]
    titles = [n[:1].upper() + n[1:] if i == 0 else n for i, n in enumerate(n for n in names if n)]
    status = _status(look)
    ready = status in ("ready", "partial") and look.tryon_result_key is not None
    return OnboardingTryonOut(
        look_id=look.id,
        status=status,
        attempts=look.render_attempts,
        can_retry=_can_retry(look),
        all_hearted=bool(st.get("all_hearted", True)),
        titles=titles,
        # Свой presign — только с готовым кадром (security M-6); ссылок провайдера наружу нет.
        result_url=storage.url(look.tryon_result_key, ttl_sec=MEDIA_TTL_SEC)
        if ready and look.tryon_result_key
        else None,
        video_status=look.video_state,
        video_url=storage.url(look.video_key, ttl_sec=MEDIA_TTL_SEC)
        if look.video_state == "ready" and look.video_key
        else None,
    )


@router.put("/state", status_code=204, response_class=Response)
async def put_state(
    body: OnboardingStatePatch,
    user: ActiveUser,
    session: SessionDep,
    sm: SessionmakerDep,
    redis: RedisDep,
    storage: StorageDep,
    enqueue_answer: StylistAnswerEnqueueDep,
    enqueue_tryon: TryonSavedEnqueueDep,
    enqueue_build: MoodBuildEnqueueDep,
) -> Response:
    """Переходы клиента. Вход v4: шаги анкеты вперёд и назад (дальше стилей — только когда
    отвечены все 28), `photo → boards` ставит тройку входа, `boards → nit` — Нить. Прежний вход:
    колода пройдена или «Потом» на фото. Остальные — 409."""
    # Лок входа и свежее состояние: воркер мудборда дописывает `answer_id`/`build_id` под этим же
    # локом, а переход пишет состояние целиком — без лока он их затирал (security 17.11, L-1).
    await onboarding2_service.lock(session, user.id)
    await session.refresh(user)
    patch: dict[str, Any] = {}
    if body.deck_done is not None:
        patch["deck_done"] = body.deck_done
    if body.photo_skipped is not None:
        patch["photo_skipped"] = body.photo_skipped
    before = onboarding2_service.state_of(user)
    v4 = before.get("flow") == onboarding2_service.FLOW_V4
    if v4 and (before["step"], body.step) == ("styles", "about"):
        answers = await style_service.state_v4(session, storage, user.id)
        if not answers.styles_done:
            raise AppError("styles_incomplete", "Ответь на все стили.", 409)
    if not await onboarding2_service.advance(session, user, to=body.step, patch=patch):
        raise AppError("onboarding_step", "Этот шаг уже пройден.", 409)
    answer_to_enqueue: int | None = None
    answer_ready = False
    build_to_enqueue: int | None = None
    if v4:
        outcome = "done"
        extra: dict[str, int] | None = None
        steps = onboarding2_service.STEPS_V4
        if before["step"] in steps and body.step in steps:
            if steps.index(body.step) < steps.index(before["step"]):
                outcome = "back"
        if before["step"] == "styles" and outcome == "done":
            extra = await _styles_counts(session, storage, user.id)
        if before["step"] == "photo" and body.step == "boards":
            outcome = "photos" if body.with_photos else "no_photos"
            extra = {"refs": len((await style_service.state_v4(session, storage, user.id)).photos)}
            build_to_enqueue = await _entry_build(session, redis, user, body.with_photos is True)
        onboarding3.emit_step(session, user, before["step"], outcome, before.get("step_at"), extra)
        if body.step == "nit":
            answer_to_enqueue, answer_ready = await onboarding3.go_nit(
                session, get_settings(), user
            )
    await session.commit()
    if build_to_enqueue is not None:
        await _enqueue_build(sm, enqueue_build, user, build_to_enqueue)
    if answer_to_enqueue is not None:
        await enqueue_answer(answer_to_enqueue)
    if answer_ready:
        await onboarding3.start_first_look(
            sm, redis, storage, get_settings(), enqueue_tryon, user.id
        )
    return Response(status_code=204)


async def _styles_counts(session: Any, storage: Any, user_id: int) -> dict[str, int]:
    """Шаг 8: сколько стилей каждого ответа и сколько слов «да»/«нет» — без самих стилей и слов."""
    a = (await style_service.state_v4(session, storage, user_id)).answers
    verdicts = list((a.get("r") or {}).values())
    marks = [v for m in (a.get("tok") or {}).values() for v in (m or {}).values()]
    out = {f"r_{k}": verdicts.count(k) for k in ("yes", "try", "mood", "part", "no")}
    out["w_yes"] = marks.count("yes")
    out["w_no"] = marks.count("no")
    return out


async def _entry_build(session: Any, redis: Any, user: User, with_photos: bool) -> int | None:
    """Тройка входа (шаг 4.1). Не встала (сервис на паузе, лимит, выключено) — причина в состояние:
    экран мудбордов сразу говорит «Не получилось», Нить отвечает по анкете. → id для очереди."""
    from app.services.mood import builds as mood_builds
    from app.services.mood import consts as mood_consts
    from app.services.mood.provider import make_provider

    settings = get_settings()
    error: str | None = None
    build_id: int | None = None
    if not settings.mood_collage_enabled:
        error = "disabled"
    elif make_provider(settings) is None:
        error = "mood_unavailable"
    else:
        try:
            build, created = await mood_builds.create(
                session,
                redis,
                settings,
                user,
                req_id=f"onb4-{user.id}",
                trigger="first",
                # Флаг в сборке: «без фото» — воркер не берёт её фото, даже если они загружены.
                reason=None if with_photos else mood_consts.NO_PHOTOS,
            )
            # Отложенную (сервис у потолка, шаг 5.4) пустит крон, сюда в очередь не ставим.
            build_id = build.id if created and build.step != mood_builds.DEFERRED else None
            await onboarding2_service.merge_state(session, user, {"build_id": build.id})
        except AppError as exc:
            error = exc.error
    await onboarding2_service.merge_state(session, user, {"build_error": error})
    return build_id


async def _enqueue_build(sm: Any, enqueue: Any, user: User, build_id: int) -> None:
    """Очередь лежит — сборка не повиснет «в работе»: `failed(enqueue)`, вход идёт дальше к Нити."""
    from app.models.new_accent import MoodBuild

    try:
        await enqueue(build_id)
    except Exception:  # noqa: BLE001
        async with sm() as s, s.begin():
            row = await s.get(MoodBuild, build_id, with_for_update=True)
            if row is not None and row.status == "queued":
                row.status = "failed"
                row.error = "enqueue"


@router.get("/deck", response_model=list[OnboardingDeckCard])
async def get_deck(
    user: ActiveUser, session: SessionDep, storage: StorageDep, redis: RedisDep
) -> list[OnboardingDeckCard]:
    """10 вещей, разных по цвету и стилю, только с пэкшотом. Второе устройство видит ту же
    колоду. Окно 20 в минуту: при пустом каталоге колода пересобирается на каждый вызов
    (security 19.10 LOW)."""
    await enforce(redis, [Window(f"rl:onb2:deck:{user.id}", 20, 60)])
    ids = await onboarding2_service.deck_ids(session, user)
    await session.commit()
    # Возобновление: уже решённые карточки (сердце или «не моё») не показываем второй раз.
    done = await onboarding2_service.decided(session, user.id, ids)
    ids = [i for i in ids if i not in done]
    hydrated = await shop_service._hydrate(session, ids)
    cards = shop_service.cards_for(storage, hydrated, ids)
    # Чипы «цвет · стиль» под названием (холст `QuizSwipe`).
    rows = {
        r.product_id: r
        for r in (
            await session.scalars(
                select(ShopProductFeatures).where(ShopProductFeatures.product_id.in_(ids or [0]))
            )
        ).all()
    }
    out: list[OnboardingDeckCard] = []
    for card in cards:
        prod = hydrated.products.get(card.id)
        tags = shop_features.deck_tags(rows.get(card.id), prod) if prod is not None else []
        out.append(OnboardingDeckCard(**card.model_dump(), tags=tags))
    return out


@router.get("/alternatives", response_model=list[OnboardingAlternative])
async def get_alternatives(
    user: ActiveUser, session: SessionDep, storage: StorageDep, redis: RedisDep
) -> list[OnboardingAlternative]:
    """«Другие сочетания» на «Не очень» раскрытия (7г): картинками, без примерки."""
    await enforce(redis, [Window(f"rl:onb2:alt:{user.id}", 20, 60)])
    st = onboarding2_service.state_of(user)
    hearts = await onboarding2_service.hearted(session, user.id, st["deck_ids"])
    entry = {int(pid) for _slot, pid in (st.get("members") or [])}
    combos = await onboarding2_service.alternatives(session, user, hearts, entry)
    out: list[OnboardingAlternative] = []
    for combo in combos:
        items: list[OnboardingAlternativeItem] = []
        for _slot, prod in combo:
            pics = shop_service._picture_meta(storage, prod)
            pic = next((p for p in pics if p.wardrobe), pics[0] if pics else None)
            if pic is not None:
                items.append(OnboardingAlternativeItem(product_id=prod.id, photo=pic.url))
        names = [CATEGORY_SINGULAR.get(p.category_key or "") or p.title for _s, p in combo]
        caption = ", ".join(n if i else n[:1].upper() + n[1:] for i, n in enumerate(names))
        if len(items) >= 2:
            out.append(OnboardingAlternative(caption=caption, items=items))
    return out


@router.post("/photo", response_model=PhotoCheckOut)
async def post_photo(
    user: ActiveUser,
    session: SessionDep,
    redis: RedisDep,
    storage: StorageDep,
    checker: BodyCheckDep,
    photo: Annotated[UploadFile, File()],
) -> PhotoCheckOut:
    """Фото в полный рост с проверкой (§2.3). Прошло — становится моделью; не прошло — снимок
    не становится моделью, а со второго отказа по «мягкой» причине держится 10 минут под
    одноразовым тикетом «Всё равно использовать»."""
    settings = get_settings()
    _consent_or_403(user, "body_check")
    await enforce_tryon_model_photo_quota(redis, settings, user_id=user.id)
    data, content_type, ext = await body_photo.read_photo(photo, settings)
    result = await checker.check(image=data, mime=content_type)
    if result.check == "done":
        # Платный зарубежный вызов — строкой расхода, иначе «Деньги» показывают 0 (§2.3 п. 3).
        session.add(
            FeatureUsage(
                feature="body_check", user_id=user.id, calls=1, part="onboarding", funding="free"
            )
        )
    st = onboarding2_service.state_of(user)
    attempt = st["photo_rejects"] + 1
    analytics.emit(
        session,
        "photo_check",
        props={
            "result": "ok" if result.ok else "rejected",
            "reasons": ",".join(result.reasons),
            "attempt": attempt,
            "check": result.check,
        },
    )
    if result.ok:
        key = await body_photo.put_model_photo(storage, data, content_type, ext)
        old, stale = await body_photo.adopt_model(session, user=user, key=key)
        await session.commit()
        await body_photo.after_switch(storage, old, stale)
        return PhotoCheckOut(ok=True, check=result.check)

    rejects = st["photo_rejects"] + 1
    await onboarding2_service.write_state(
        session, user, expected_step=st["step"], patch={"photo_rejects": rejects}
    )
    await session.commit()
    allow = rejects >= 2 and bool(result.reasons) and set(result.reasons) <= _SOFT_REASONS
    check_id: str | None = None
    if allow:
        check_id = secrets.token_urlsafe(18)
        tmp = storage_key(ext, _CHECK_PREFIX)
        await storage.put(tmp, data, content_type)
        await redis.set(
            _CHECK_KEY.format(check_id=check_id),
            json.dumps({"user_id": user.id, "key": tmp, "ct": content_type, "ext": ext}),
            ex=_CHECK_TTL_SEC,
        )
    return PhotoCheckOut(
        ok=False,
        reasons=list(result.reasons),
        boxes=[dict(b) for b in result.boxes],
        check=result.check,
        check_id=check_id,
        allow_anyway=allow,
    )


@router.post("/photo/accept", response_model=PhotoCheckOut)
async def accept_photo(
    body: PhotoAcceptIn,
    user: ActiveUser,
    session: SessionDep,
    redis: RedisDep,
    storage: StorageDep,
) -> PhotoCheckOut:
    """«Всё равно использовать»: только по одноразовому тикету сервера, флаг клиента без тикета
    не принимается (security M-3)."""
    _consent_or_403(user, "body_check")
    raw = await redis.getdel(_CHECK_KEY.format(check_id=body.check_id))
    ticket = json.loads(raw) if raw else None
    if not ticket or int(ticket.get("user_id", 0)) != user.id:
        raise AppError("photo_check_expired", "Загрузи фото ещё раз.", 410)
    try:
        data = await storage.get(str(ticket["key"]))
    except Exception as exc:  # noqa: BLE001 — временный снимок уже убран свипом
        raise AppError("photo_check_expired", "Загрузи фото ещё раз.", 410) from exc
    key = await body_photo.put_model_photo(storage, data, str(ticket["ct"]), str(ticket["ext"]))
    old, stale = await body_photo.adopt_model(session, user=user, key=key)
    analytics.emit(
        session,
        "photo_check",
        props={"result": "accepted_anyway", "reasons": "", "attempt": 0, "check": "done"},
    )
    await session.commit()
    await body_photo.after_switch(storage, old, stale)
    with contextlib.suppress(Exception):
        await storage.delete(str(ticket["key"]))
    return PhotoCheckOut(ok=True)


@router.post("/tryon", response_model=OnboardingTryonOut)
async def start_tryon(
    user: ActiveUser,
    session: SessionDep,
    redis: RedisDep,
    storage: StorageDep,
    enqueue: OnboardingTryonEnqueueDep,
) -> OnboardingTryonOut:
    """Примерка входа (§2.4). Идемпотентно по человеку под advisory-локом: есть образ входа —
    отдаём его (или ставим повтор после сбоя, не больше двух, без нового гранта)."""
    settings = get_settings()
    await enforce(redis, [Window(f"rl:onb2:tryon:{user.id}", 10, 60)])
    if onboarding2_service.flow_of(user) == onboarding2_service.FLOW_V4:
        # У входа v4 первый образ ставит сервер после ответа Нити (security 17.11, M-1).
        raise AppError("onboarding_step", "Этот шаг уже пройден.", 409)
    await onboarding2_service.lock(session, user.id)
    st = onboarding2_service.state_of(user)
    look = await onboarding2_service.onboarding_look(session, user.id)
    if look is not None:
        retry = (
            _can_retry(look)
            and settings.onboarding_tryon_enabled
            and await onboarding2_service.take_daily_slot(redis, settings, now=datetime.now(UTC))
        )
        if retry:
            # Грант отмечаем и на повторе (результат не важен): первая попытка могла вернуть его,
            # не дойдя до провайдера, а повтор рисует платно (security 19.10 L-2).
            await free_grants.claim(session, settings, phone=user.phone, kind="onboarding")
            look.render_attempts += 1
            look.render_state = "queued"
        await session.commit()
        if retry:
            stored = [list(m) for m in st.get("members") or []]
            await _enqueue_or_fail(session, enqueue, user, look, stored, release_grant=False)
        await session.refresh(look)  # `updated_at` — серверное значение, после commit не загружено
        return await _tryon_out(session, storage, look, st)

    if not settings.onboarding_tryon_enabled:
        return OnboardingTryonOut(reason="disabled")
    if not onboarding2_service.has_body_photo(user):
        return OnboardingTryonOut(reason="no_photo")
    _consent_or_403(user, "tryon_body", body_key=user.tryon_model_key)
    # Потраченный грант — до сборки образа: добор каталога зря не гоняем (security 19.10 L-4).
    if await free_grants.was_granted(session, settings, phone=user.phone, kind="onboarding"):
        return OnboardingTryonOut(reason="grant_used")

    hearts = await onboarding2_service.hearted(session, user.id, st["deck_ids"])
    comp = await onboarding2_service.compose(session, user, hearts)
    if comp is None:
        return OnboardingTryonOut(reason="no_items")
    granted = await free_grants.claim(session, settings, phone=user.phone, kind="onboarding")
    analytics.emit(
        session,
        "free_grant_claim",
        props={"kind": "onboarding", "result": "granted" if granted else "used"},
    )
    if not granted:
        await session.commit()
        return OnboardingTryonOut(reason="grant_used")
    if not await onboarding2_service.take_daily_slot(redis, settings, now=datetime.now(UTC)):
        await free_grants.release(session, settings, phone=user.phone, kind="onboarding")
        await session.commit()
        return OnboardingTryonOut(reason="daily_cap")

    look = Look(user_id=user.id, kind="onboarding", render_state="queued")
    session.add(look)
    await session.flush()
    members: list[list[object]] = [[slot.value, pid] for slot, pid in comp.members]
    # Состав — в состояние: повтор после сбоя до воркера ставит тот же образ (tester 19.10 M-2).
    patch: dict[str, Any] = {
        "look_id": look.id,
        "all_hearted": comp.all_hearted,
        "members": members,
    }
    if st["step"] in ("deck", "photo"):  # PUT deck→photo мог не дойти по сети
        patch["step"] = "wait"
    await onboarding2_service.write_state(session, user, expected_step=st["step"], patch=patch)
    await session.commit()
    await _enqueue_or_fail(session, enqueue, user, look, members)
    st = onboarding2_service.state_of(user)
    await session.refresh(look)
    return await _tryon_out(session, storage, look, st)


async def _enqueue_or_fail(
    session: Any,
    enqueue: Any,
    user: User,
    look: Look,
    members: list[list[object]],
    *,
    release_grant: bool = True,
) -> None:
    """Постановка не удалась — статус `failed` и грант назад: сбой очереди не сжигает вход. На
    повторе грант не возвращаем: первая попытка могла уже стоить вызова провайдера."""
    try:
        await enqueue(user.id, look.id, members)
    except Exception as exc:  # noqa: BLE001
        look.render_state = "failed"
        if release_grant:
            await free_grants.release(session, get_settings(), phone=user.phone, kind="onboarding")
        await session.commit()
        raise AppError(
            "onboarding_tryon_unavailable", "Не получилось начать примерку. Попробуй ещё раз.", 503
        ) from exc


@router.post("/complete", status_code=204, response_class=Response)
async def complete(user: ActiveUser, session: SessionDep) -> Response:
    await onboarding2_service.complete(session, user=user)
    await session.commit()
    return Response(status_code=204)
