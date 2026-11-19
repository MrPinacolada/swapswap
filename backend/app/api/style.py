"""Вкладка «Стиль»: мудборд-анкета и профиль (SWAP 2.0, волна 3, `14-wave3-spec.md` шаги 2–3).

Ручки анкеты — за флагом 2.0, посеву закрыто префиксом `/style`. Картинки досок, животных,
растений и мест — отдельным публичным роутером: в них нет ничего личного, а `expo-image` не обязан
слать токен. Имя файла сверяется со списком, путь наружу из папки не строится.

Ответы анкеты — ПД обычной категории: в аналитику не уходят (события без содержимого ответов)."""

from __future__ import annotations

import contextlib
import logging

from fastapi import APIRouter, Depends, Response, status
from fastapi.responses import FileResponse

from app.api.deps import (
    ActiveUser,
    MoodBuildEnqueueDep,
    RedisDep,
    SessionDep,
    SessionmakerDep,
    StorageDep,
)
from app.core.config import get_settings
from app.core.errors import AppError
from app.core.ratelimit import RateLimited, Window, enforce_fixed
from app.models.new_accent import MoodBuild
from app.schemas.style import (
    MoodReportIn,
    StyleAnswersIn,
    StyleCollageIn,
    StyleCollageRead,
    StyleCollageStateRead,
    StyleExplainRead,
    StyleRead,
    StyleShareIn,
    StyleShareRead,
    StyleShopRead,
    StyleV4AnswersIn,
    StyleV4Read,
)
from app.services import ops_notify, style_service
from app.services.mood import builds as mood_builds
from app.services.mood import share as mood_share
from app.services.mood.provider import make_provider as make_mood_provider
from app.services.stylist import memory as stylist_memory

_log = logging.getLogger(__name__)

router = APIRouter(prefix="/style", tags=["style"])
images = APIRouter(prefix="/style", tags=["style"])


async def _limit(redis: RedisDep, user_id: int) -> None:
    """Анти-DoS-потолок записи ответов: ответ пишется на каждом шаге, живой человек делает десятки
    касаний за прохождение. Best-effort: упавший Valkey анкету не роняет."""
    try:
        await enforce_fixed(redis, [Window(f"rl:style-answers:{user_id}", 120, 60)])
    except RateLimited:
        raise
    except Exception:  # noqa: BLE001
        _log.warning("style rate-limit skipped: Valkey unavailable")


@router.get("", response_model=StyleRead)
async def get_style(user: ActiveUser, session: SessionDep) -> StyleRead:
    return await style_service.state(session, user.id)


@router.put("/answers", response_model=StyleRead)
async def put_answers(
    body: StyleAnswersIn, user: ActiveUser, session: SessionDep, redis: RedisDep
) -> StyleRead:
    await _limit(redis, user.id)
    out = await style_service.save_answers(session, redis, user.id, body)
    await session.commit()
    return out


@router.get("/v4", response_model=StyleV4Read)
async def get_style_v4(user: ActiveUser, session: SessionDep, storage: StorageDep) -> StyleV4Read:
    """Анкета v4 (тест 4): каталог 28 стилей, вопросов и границ + её ответы и куда вернуть."""
    return await style_service.state_v4(session, storage, user.id)


@router.put("/v4/answers", response_model=StyleV4Read)
async def put_answers_v4(
    body: StyleV4AnswersIn,
    user: ActiveUser,
    session: SessionDep,
    redis: RedisDep,
    storage: StorageDep,
) -> StyleV4Read:
    await _limit(redis, user.id)
    out = await style_service.save_v4(session, redis, storage, user.id, body)
    await session.commit()
    return out


@router.post("/complete", response_model=StyleRead)
async def complete(user: ActiveUser, session: SessionDep, redis: RedisDep) -> StyleRead:
    """«Собрать мудборд»: профиль начинает действовать в подборе (с завтрашнего утра — образ на
    сегодня не пересобирается). Повтор — пересборка по тем же ответам."""
    await _limit(redis, user.id)
    out = await style_service.complete(session, redis, user.id)
    await session.commit()
    return out


@router.get("/explain", response_model=StyleExplainRead)
async def explain(user: ActiveUser, session: SessionDep, redis: RedisDep) -> StyleExplainRead:
    """«Что учитываю в образах» (ст. 10.2-2 149-ФЗ): что подбор знает о ней и где это поменять."""
    return await style_service.explain(session, redis, get_settings(), user)


@router.delete("/nit", status_code=204, response_class=Response)
async def drop_nit(user: ActiveUser, session: SessionDep, redis: RedisDep) -> Response:
    """«Убрать» у строки «Из разговоров с Нитью» (волна 4, 7.5): весь слой Нити уходит из подбора;
    переписка и выжимка Нити остаются."""
    await stylist_memory.drop_prefs(session, user.id)
    await session.commit()
    await style_service.forget(redis, user.id)
    return Response(status_code=204)


@router.delete("/nit/{axis}/{value}", status_code=204, response_class=Response)
async def drop_nit_one(
    axis: str, value: str, user: ActiveUser, session: SessionDep, redis: RedisDep
) -> Response:
    """Убрать одно сказанное («изменить» на экране — убрать и сказать Нити иначе)."""
    await stylist_memory.drop_prefs(session, user.id, axis, value)
    await session.commit()
    await style_service.forget(redis, user.id)
    return Response(status_code=204)


@router.get("/shop", response_model=StyleShopRead)
async def shop_row(
    user: ActiveUser, session: SessionDep, redis: RedisDep, storage: StorageDep
) -> StyleShopRead:
    """«Вещи в твоём направлении · из магазинов ›» на результате мудборда (3.3). До 12 добора
    каталога на вызов — под своим потолком (security 21.10, M-2), best-effort как у карты знака."""
    try:
        await enforce_fixed(redis, [Window(f"rl:style-shop:{user.id}", 30, 60)])
    except RateLimited:
        raise
    except Exception:  # noqa: BLE001 — упавший Valkey строку не роняет
        _log.warning("style shop rate limit unavailable", exc_info=True)
    return await style_service.shop_row(session, redis, storage, user)


@router.delete("/profile", status_code=204, response_class=Response)
async def reset(
    user: ActiveUser, session: SessionDep, redis: RedisDep, storage: StorageDep
) -> Response:
    """«Сбросить мудборд»: ответы, профиль и коллажи стираются целиком (волна 5, 4.3). Лимит
    сборок не возвращается: он в `feature_usage`."""
    await mood_builds.lock(session, user.id)
    # Строки сборок уходят — id задач с её фото больше негде взять: сразу в сводку на удаление
    # у провайдера (4.4), как при удалении аккаунта.
    face_ids = await mood_builds.face_request_ids(session, user.id)
    keys = await mood_builds.purge(session, storage, user.id)
    # Картинки шеринга мудборда — сразу, а не суточным свипом (гейты 22.10, L-2 / L-4).
    keys += await mood_share.purge_user(redis, user.id, ("mood",))
    await style_service.reset(session, redis, user.id)
    await session.commit()
    for key in keys:
        with contextlib.suppress(Exception):
            await storage.delete(key)
    await mood_builds.queue_delete_requests(redis, face_ids)
    return Response(status_code=204)


# ── Волна 5: коллаж мудборда (`21-wave5-spec.md` шаги 1, 6, 8, 9) ──────────────────────────────


def _collage_on() -> None:
    if not get_settings().mood_collage_enabled:
        raise AppError("not_found", "Не найдено.", 404)


async def _rl(redis: RedisDep, key: str, limit: int) -> None:
    try:
        await enforce_fixed(redis, [Window(key, limit, 60)])
    except RateLimited:
        raise
    except Exception:  # noqa: BLE001 — упавший Valkey ручку не роняет
        _log.warning("mood rate limit unavailable")


@router.get("/collage", response_model=StyleCollageStateRead, dependencies=[Depends(_collage_on)])
async def collage_state(
    user: ActiveUser, session: SessionDep, storage: StorageDep
) -> StyleCollageStateRead:
    """Живая сборка, иначе последняя готовая; решение по её фото и запас сборок. Запасной путь к
    сокету: опрос раз в 3 с, пока открыт M10 (1.4)."""
    return StyleCollageStateRead(**await mood_builds.state(session, storage, get_settings(), user))


@router.post(
    "/collage",
    response_model=StyleCollageRead,
    status_code=status.HTTP_202_ACCEPTED,
    dependencies=[Depends(_collage_on)],
)
async def collage_start(
    body: StyleCollageIn,
    response: Response,
    user: ActiveUser,
    session: SessionDep,
    redis: RedisDep,
    storage: StorageDep,
    sm: SessionmakerDep,
    enqueue: MoodBuildEnqueueDep,
) -> StyleCollageRead:
    """Поставить сборку (1.3). Тот же `req_id` — та же сборка (200)."""
    settings = get_settings()
    if make_mood_provider(settings) is None:
        raise mood_builds.MoodUnavailable()
    await _rl(redis, f"rl:mood:start:{user.id}", 10)
    build, created = await mood_builds.create(
        session, redis, settings, user, req_id=body.req_id, trigger=body.trigger, reason=body.reason
    )
    read = StyleCollageRead(**await mood_builds.read(session, storage, settings, user, build))
    await session.commit()
    if not created:
        response.status_code = status.HTTP_200_OK
        return read
    try:
        await enqueue(build.id)
    except Exception:  # noqa: BLE001 — очередь лежит: сборка не повиснет «в работе»
        _log.warning("mood enqueue failed build=%s", build.id, exc_info=True)
        async with sm() as s, s.begin():
            row = await s.get(MoodBuild, build.id, with_for_update=True)
            if row is not None and row.status == "queued":
                row.status = "failed"
                row.error = "enqueue"
        return read.model_copy(update={"status": "failed", "error": "enqueue"})
    return read


@router.post(
    "/collage/restore", response_model=StyleCollageRead, dependencies=[Depends(_collage_on)]
)
async def collage_restore(
    body: StyleCollageIn,
    user: ActiveUser,
    session: SessionDep,
    redis: RedisDep,
    storage: StorageDep,
) -> StyleCollageRead:
    """«Вернуть прежний» (6.3): без генерации и без счёта. Каждый вызов — новая строка сборки,
    поэтому свой потолок в минуту (security 22.10, L-7)."""
    await _rl(redis, f"rl:mood:restore:{user.id}", 10)
    settings = get_settings()
    row = await mood_builds.restore_prev(session, user, body.req_id)
    # Вернула прежнюю тройку — и слой «на мудбордах» в профиле её (шаг 3.4).
    await style_service.apply_plan(session, redis, user.id, row.plan)
    await mood_builds.prune(session, storage, user.id)
    read = StyleCollageRead(**await mood_builds.read(session, storage, settings, user, row))
    await session.commit()
    return read


@router.post("/share", response_model=StyleShareRead, dependencies=[Depends(_collage_on)])
async def share(
    body: StyleShareIn,
    user: ActiveUser,
    session: SessionDep,
    redis: RedisDep,
    storage: StorageDep,
) -> StyleShareRead:
    """Картинка для «Поделиться» (шаг 8): подписанная ссылка на 10 минут."""
    await _rl(redis, f"rl:mood:share:{user.id}", 10)
    key, face = await mood_share.prepare(session, redis, storage, user, body.kind)
    return StyleShareRead(
        url=storage.url(key, ttl_sec=mood_share.SHARE_URL_TTL_SEC),
        expires_in=mood_share.SHARE_URL_TTL_SEC,
        face=face,
    )


@router.post(
    "/collage/report",
    status_code=204,
    response_class=Response,
    dependencies=[Depends(_collage_on)],
)
async def report_collage(
    body: MoodReportIn,
    user: ActiveUser,
    session: SessionDep,
    redis: RedisDep,
    sm: SessionmakerDep,
) -> Response:
    """«Пожаловаться на коллаж» (9.4, Google Play: жалоба на ИИ-контент)."""
    row, created = await mood_builds.report(
        session,
        redis,
        user_id=user.id,
        build_id=body.build_id,
        reason=body.reason,
        comment=body.comment,
    )
    report_id = row.id
    await session.commit()
    if created and body.reason in ("someone_else", "indecent"):
        await ops_notify.send(
            sm,
            redis,
            get_settings(),
            event=ops_notify.OpsEvent.MOOD_REPORT,
            entity_id=report_id,
            payload={"report_id": report_id, "reason": body.reason},
        )
    return Response(status_code=204)


@images.get("/img/{name}", include_in_schema=False)
async def style_image(name: str) -> FileResponse:
    if name not in style_service.IMAGES:
        raise AppError("not_found", "Не найдено.", 404)
    return FileResponse(
        style_service.IMG_DIR / name,
        headers={"Cache-Control": "public, max-age=31536000, immutable"},
    )
