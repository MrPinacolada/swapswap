"""Регистрация/снятие пуш-токена устройства (D-30 / D-129).

Токен — псевдонимный маршрутный идентификатор; сам пуш несёт только `event_type` + `entity_id`.
Согласие на трансграничную доставку здесь НЕ проверяется сознательно: оно читается в момент
отправки (`push_service.notify`), чтобы отзыв гасил доставку немедленно, а не «со следующей
регистрации». Зарегистрированный токен без согласия = мёртвая строка, а не утечка.
"""

from __future__ import annotations

import re

from fastapi import APIRouter, Response
from pydantic import BaseModel, field_validator
from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import CurrentUser, RedisDep, SessionDep
from app.core.config import get_settings
from app.core.errors import AppError
from app.core.ratelimit import Window, enforce
from app.models.device_token import DeviceToken

_settings = get_settings()

# Алфавит токена. FCM-registration-token — base64url с двоеточием, APNs-токен — hex; всё
# остальное к нам приходить не должно. Ограничение НЕ косметическое: значение подставляется в
# ПУТЬ запроса к APNs (`/3/device/{token}`), а httpx нормализует путь — `../../3/device/<чужой
# токен>` уехало бы на чужое устройство под нашим провайдерским JWT, `abc?x=1` подмешало бы
# query. Второй рубеж — quote() в самом провайдере.
_TOKEN_RE = re.compile(r"^[A-Za-z0-9_:.\-]{1,500}$")

router = APIRouter(prefix="/push", tags=["push"])

# `rustore` ВРЕМЕННО оставлен принимаемым, хотя транспорта под него нет и не будет (D-129 п.1):
# сегодня его шлёт КАЖДЫЙ Android-клиент (`pushPlatform()` в мобилке), и одновременное удаление
# уронило бы регистрацию у всей живой базы. Порядок снятия: бэк принимает три → мобилка
# переключается на `fcm` → бэк выкидывает `rustore`. Провайдера у него нет, так что строки с
# ним просто не доставляют ничего.
_PLATFORMS = {"fcm", "ios", "rustore"}


class PushRegisterIn(BaseModel):
    device_token: str
    platform: str  # fcm | ios
    # Не для логики, для разбора мёртвых токенов: когда APNs вернёт 410, это единственный способ
    # понять, с какой сборки был токен.
    app_version: str | None = None

    @field_validator("platform")
    @classmethod
    def _platform(cls, v: str) -> str:
        if v not in _PLATFORMS:
            raise ValueError("platform must be one of fcm | ios")
        return v

    @field_validator("device_token")
    @classmethod
    def _token(cls, v: str) -> str:
        v = v.strip()
        if not _TOKEN_RE.match(v):
            raise ValueError("device_token must be 1..500 chars of [A-Za-z0-9_:.-]")
        return v

    @field_validator("app_version")
    @classmethod
    def _app_version(cls, v: str | None) -> str | None:
        if v is None:
            return None
        v = v.strip()
        if len(v) > 20:
            raise ValueError("app_version length <= 20")
        return v or None


class PushUnregisterIn(BaseModel):
    device_token: str

    @field_validator("device_token")
    @classmethod
    def _token(cls, v: str) -> str:
        v = v.strip()
        if not _TOKEN_RE.match(v):
            raise ValueError("device_token must be 1..500 chars of [A-Za-z0-9_:.-]")
        return v


@router.post("/register", status_code=204, response_class=Response)
async def register(
    body: PushRegisterIn, user: CurrentUser, session: SessionDep, redis: RedisDep
) -> Response:
    """Идемпотентный upsert ПО ТОКЕНУ, а не по паре (user, platform).

    Конфликт разрешается переездом строки к последнему вошедшему: на одном телефоне вышла A,
    вошла B — токен теперь принадлежит B, и пуш «Тебя выбрали» для A на этот телефон больше не
    прилетит (см. докстринг модели).

    Два потолка, оба про одно и то же — фанаут обходит ВСЕ токены получателя, и число строк
    здесь напрямую превращается в длительность каждого будущего уведомления:
    · частотный лимит на регистрацию (ротация FCM/APNs — событие редкое, десятки в час хватает
      с запасом даже при перелогинах);
    · кап живых токенов на человека, вытесняющий самый старый по `updated_at`. Без него
      авторизованный пользователь мог вписать произвольное число строк и растянуть каждое
      событие — включая пятиминутный крон, общий для всей платформы."""
    if not body.device_token:
        raise AppError("invalid_token", "Пустой токен.", 422)
    await enforce(
        redis,
        [Window(f"rl:pushreg:{user.id}", _settings.push_register_per_hour, 3600)],
    )
    if not user.trans_border_consent:
        # Пуши идут через FCM/APNs: без трансграничного согласия токен не храним (волна 7,
        # security L7). Строку с этим токеном снимаем и у прежнего владельца телефона — иначе его
        # пуши приходили бы ей. Ответ — ошибка, а не 204: на 2xx клиент запомнил бы токен как
        # отправленный и после согласия больше его не прислал (tester второго захода, N1). Код
        # свой, не `trans_border_consent_required`: на тот клиент поднимает модалку согласия, а
        # регистрация идёт фоном на каждом старте (tester третьего захода, N5).
        await session.execute(delete(DeviceToken).where(DeviceToken.token == body.device_token))
        await session.commit()
        raise AppError(
            "push_consent_required",
            "Уведомления приходят через сервисы за рубежом: включи их в «Данных и приватности».",
            409,
        )
    await session.execute(
        pg_insert(DeviceToken)
        .values(
            user_id=user.id,
            token=body.device_token,
            platform=body.platform,
            app_version=body.app_version,
        )
        .on_conflict_do_update(
            constraint="uq_device_token_token",
            set_={
                "user_id": user.id,
                "platform": body.platform,
                "app_version": body.app_version,
                "updated_at": func.now(),
            },
        )
    )
    await _evict_extra_tokens(session, user.id)
    await session.commit()
    return Response(status_code=204)


async def _evict_extra_tokens(session: AsyncSession, user_id: int) -> None:
    """Оставить у человека не больше `push_max_tokens_per_user` самых свежих токенов.

    Вытесняем по `updated_at`: самый старый — это устройство, с которого дольше всего не
    заходили, и его токен с наибольшей вероятностью уже мёртв (FCM/APNs ротируют молча)."""
    limit = _settings.push_max_tokens_per_user
    stale = (
        select(DeviceToken.id)
        .where(DeviceToken.user_id == user_id)
        .order_by(DeviceToken.updated_at.desc(), DeviceToken.id.desc())
        .offset(limit)
    ).scalar_subquery()
    await session.execute(delete(DeviceToken).where(DeviceToken.id.in_(stale)))


@router.delete("/register", status_code=204, response_class=Response)
async def unregister(body: PushUnregisterIn, user: CurrentUser, session: SessionDep) -> Response:
    """Снять токен: выход из аккаунта, отзыв согласия, отказ в системном диалоге.

    Идемпотентно (удалять нечего — тоже 204) и ограничено СВОИМ токеном: без `user_id` в WHERE
    любой авторизованный мог бы снести чужую доставку, зная одно значение токена."""
    await session.execute(
        delete(DeviceToken).where(
            DeviceToken.token == body.device_token, DeviceToken.user_id == user.id
        )
    )
    await session.commit()
    return Response(status_code=204)
