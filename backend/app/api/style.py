"""Вкладка «Стиль»: мудборд-анкета и профиль (SWAP 2.0, волна 3, `14-wave3-spec.md` шаги 2–3).

Ручки анкеты — за флагом 2.0, посеву закрыто префиксом `/style`. Картинки досок, животных,
растений и мест — отдельным публичным роутером: в них нет ничего личного, а `expo-image` не обязан
слать токен. Имя файла сверяется со списком, путь наружу из папки не строится.

Ответы анкеты — ПД обычной категории: в аналитику не уходят (события без содержимого ответов)."""

from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, Response
from fastapi.responses import FileResponse

from app.api.deps import (
    ActiveUser,
    RedisDep,
    SessionDep,
    StorageDep,
    require_new_accent_enabled,
)
from app.core.config import get_settings
from app.core.errors import AppError
from app.core.ratelimit import RateLimited, Window, enforce_fixed
from app.schemas.style import StyleAnswersIn, StyleExplainRead, StyleRead, StyleShopRead
from app.services import style_service
from app.services.stylist import memory as stylist_memory

_log = logging.getLogger(__name__)

router = APIRouter(
    prefix="/style", tags=["style"], dependencies=[Depends(require_new_accent_enabled)]
)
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
async def reset(user: ActiveUser, session: SessionDep, redis: RedisDep) -> Response:
    """«Сбросить мудборд»: ответы и профиль стираются целиком."""
    await style_service.reset(session, redis, user.id)
    await session.commit()
    return Response(status_code=204)


@images.get("/img/{name}", include_in_schema=False)
async def style_image(name: str) -> FileResponse:
    if name not in style_service.IMAGES:
        raise AppError("not_found", "Не найдено.", 404)
    return FileResponse(
        style_service.IMG_DIR / name,
        headers={"Cache-Control": "public, max-age=31536000, immutable"},
    )
