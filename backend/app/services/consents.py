"""Согласия по целям (SWAP 2.0, волна 7, `27-wave7-spec.md` 1.2): одна функция «выдать или отозвать
цель» и матрица последствий отзыва.

Журнал `user_consents` append-only: каждое изменение — строка с флагами ВСЕХ целей на этот момент.
Флаг на `users` и строка журнала пишутся в одной транзакции под `FOR UPDATE` строки пользователя
(security M-8): иначе два параллельных переключения развели бы журнал и флаг.

Матрица отзыва — что сервер делает сразу, а не «при следующей отправке»:

- `trans_border`: перестают работать Нить, распознавание и проверка вещей, проверка фото тела,
  примерка на её фото, пэкшоты, мудборд и пуши; сразу удаляются кэш кадров и токены устройств,
  задачи Higgsfield с её лицом уходят в просьбы об удалении;
- `geo`: автоопределение города; сразу стираются `users.lat/lon` (security M-4) и точки вещей;
- `telegram`: бот (код входа, уведомления, тарифы на iOS); привязка → `DISABLED`, `chat_id` остаётся
  как аудит;
- `mood_face`: мудборды с её фото; сразу удаляются её фото мудборда (D-197), прежние задачи
  Higgsfield — в просьбы об удалении.

«Примерка на моём фото» — не цель: это «есть её фото» (решение владельца 23.10), выключается
`DELETE /wardrobe/model`.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Final, Literal

from sqlalchemy import delete, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import get_settings
from app.core.db import atomic
from app.core.errors import AppError
from app.models.device_token import DeviceToken
from app.models.enums import TelegramLinkState
from app.models.new_accent import MoodBuild
from app.models.telegram_link import TelegramLink
from app.models.user import User
from app.models.user_consent import UserConsent
from app.services import analytics, consent_gate, render_cache

Purpose = Literal["trans_border", "geo", "telegram", "mood_face"]
PURPOSES: Final[tuple[Purpose, ...]] = ("trans_border", "geo", "telegram", "mood_face")
#: Изменений согласий в час на человека: журнал append-only, его не раздуть спамом (security M-8).
CHANGES_PER_HOUR: Final = 30


class ConsentRequired(AppError):
    """Базового согласия нет (новый вход или возврат удалённого аккаунта): цель не выдаётся,
    пока человек не прошёл экран согласий целиком."""

    def __init__(self) -> None:
        super().__init__("consent_required", "Сначала прими условия на экране согласий.", 409)


def require_base(user: User) -> None:
    """Выдать цель можно только при действующем базовом согласии актуальной версии текста (1.2):
    после возврата удалённого аккаунта или смены версии — сначала экран согласий целиком. Одна
    проверка на новую ручку и на старые ручки выдачи (security M1, L10 волны 7)."""
    if user.consent_given_at is None or user.consent_version != get_settings().consent_version:
        raise ConsentRequired()


@dataclass
class Effects:
    """Что вызывающему сделать после коммита: объекты хранилища удалить, задачи провайдера с её
    лицом поставить в просьбы об удалении."""

    changed: bool = False
    stale_keys: list[str] = field(default_factory=list)
    face_request_ids: list[str] = field(default_factory=list)


def value(user: User, purpose: Purpose) -> bool:
    if purpose == "trans_border":
        return bool(user.trans_border_consent)
    if purpose == "geo":
        return bool(user.geo_consent)
    if purpose == "telegram":
        return bool(user.telegram_consent)
    return user.mood_face_consent is True


def _set(user: User, purpose: Purpose, on: bool) -> None:
    if purpose == "trans_border":
        user.trans_border_consent = on
    elif purpose == "geo":
        user.geo_consent = on
    elif purpose == "telegram":
        user.telegram_consent = on
    else:
        user.mood_face_consent = on


async def set_purpose(
    sm: async_sessionmaker[AsyncSession],
    *,
    user_id: int,
    purpose: Purpose,
    on: bool,
    platform: str | None = None,
    doc_hash_pp: str | None = None,
) -> Effects:
    """Выдать (`on=True`) или отозвать цель. Повтор того же состояния — без строки журнала."""
    from app.services import style_service
    from app.services.mood import builds as mood_builds
    from app.services.mood import consts as mood_consts

    effects = Effects()
    async with atomic(sm) as session:
        user = await session.get(User, user_id, with_for_update=True)
        if user is None or user.deleted_at is not None:
            raise AppError("account_deleted", "Аккаунт недоступен.", 403)
        if value(user, purpose) == on:
            return effects
        if on:
            require_base(user)
        if on and purpose == "mood_face" and consent_gate.is_demo_2_0(user):
            raise AppError("mood_face_demo", "В демо-режиме коллаж рисуется без фото.", 403)
        had_face = user.mood_face_consent is True
        _set(user, purpose, on)
        session.add(
            UserConsent(
                user_id=user_id,
                consent_version=user.consent_version or get_settings().consent_version,
                phone_pd=True,  # договор (ст. 6 ч. 1 п. 5) — всегда true
                geo_pd=bool(user.geo_consent),
                trans_border=bool(user.trans_border_consent),
                push_transborder=bool(user.trans_border_consent),  # D-129: следует за trans_border
                age18=True,
                tos=True,
                tryon=user.tryon_consent,
                telegram=bool(user.telegram_consent),
                mood_face=user.mood_face_consent is True,
                mood_face_v=mood_consts.FACE_CONSENT_V if purpose == "mood_face" else None,
                doc_hash_pp=doc_hash_pp,
                platform=platform,
            )
        )
        effects.changed = True
        if not on:
            if purpose == "trans_border":
                # Пуши уходят через FCM/APNs — без согласия токенам устройств хранить нечего.
                effects.stale_keys = await render_cache.purge_user(session, user_id)
                await session.execute(delete(DeviceToken).where(DeviceToken.user_id == user_id))
                if had_face:
                    effects.face_request_ids = await mood_builds.face_request_ids(session, user_id)
                await _forget_face_reads(session, user_id)
            elif purpose == "geo":
                user.lat = None
                user.lon = None
            elif purpose == "telegram":
                await session.execute(
                    update(TelegramLink)
                    .where(
                        TelegramLink.user_id == user_id,
                        TelegramLink.state == TelegramLinkState.ACTIVE,
                    )
                    .values(state=TelegramLinkState.DISABLED, disabled_at=datetime.now(UTC))
                )
            elif purpose == "mood_face" and had_face:
                effects.face_request_ids = await mood_builds.face_request_ids(session, user_id)
                await _forget_face_reads(session, user_id)
                # D-197: её фото мудборда удаляются вместе с согласием, не только не уходят.
                effects.stale_keys = await style_service.drop_photos_v4(session, user_id)
        analytics.emit(
            session, "consent_changed", props={"purpose": purpose, "on": on, "platform": platform}
        )
    return effects


async def _forget_face_reads(session: AsyncSession, user_id: int) -> None:
    """Разбор коллажей с её лицом уходит вместе с согласием на лицо или на передачу за рубеж
    (политика, Цель 15; tester 17.11). Разбор коллажей без лица остаётся."""
    await session.execute(
        update(MoodBuild)
        .where(MoodBuild.user_id == user_id, MoodBuild.face_used.is_(True))
        .values(collage_read=None)
    )
