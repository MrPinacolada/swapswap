"""User self endpoints: read profile + partial profile update (district / name, B-04) +
post-login 152-ФЗ consent (B-08) and consents by purpose (волна 7) + prefs + Telegram link +
delete account."""

from __future__ import annotations

import contextlib
from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Response
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.api.deps import (
    CurrentUser,
    RedisDep,
    SessionDep,
    SessionmakerDep,
    StorageDep,
)
from app.core.config import get_settings
from app.core.errors import AppError
from app.core.ratelimit import (
    Window,
    enforce,
)
from app.models.enums import TelegramLinkState
from app.models.user import User
from app.schemas.style import MoodFaceConsentIn
from app.schemas.user import (
    ConsentChangeIn,
    ConsentIn,
    ConsentsOut,
    FitRead,
    PrefsIn,
    TelegramConsentIn,
    TgLinkStatusOut,
    TgLinkTokenOut,
    TransBorderConsentIn,
    UserRead,
    UserUpdate,
    normalize_consent_platform,
)
from app.services import (
    account_service,
    analytics,
    auth_service,
    consent_gate,
    consents,
    entitlements_view,
    feed_log,
    fit_service,
    legal_service,
    onboarding2_service,
    render_cache,
    shop_look_card,
    shop_profile,
    shop_saved_push,
    style_service,
    taste_push,
    tg_bot_service,
)
from app.services.auth_service import ConsentCapture
from app.services.geo import SUPPORTED_CITIES, resolve_city
from app.services.mood import consts as mood_consts
from app.services.storage import StorageProvider
from app.ws.manager import manager as ws_manager

router = APIRouter(tags=["users"])
_settings = get_settings()


async def _user_read(user: User) -> UserRead:
    """UserRead + the computed consent gate (B-08): consent_required = no consent on file OR a
    stale version. Тариф, мерки и дата добавляет `GET /users/me`."""
    return UserRead(
        id=user.id,
        phone=user.phone,
        name=user.name,
        city=user.city,
        district=user.district,
        consent_required=(
            user.consent_given_at is None or user.consent_version != _settings.consent_version
        ),
        consent_version=user.consent_version,
        tryon_consent=user.tryon_consent,
        mood_face_consent=user.mood_face_consent,
        daily_on_me_enabled=user.daily_on_me_enabled,
        telegram_consent=user.telegram_consent,
        onboarding_existing=user.created_at <= datetime.now(UTC) - timedelta(hours=24),
    )


def _validate_consent(body: ConsentIn) -> ConsentCapture:
    """Validate post-login 152-ФЗ consent (B-08, D-28). Required-to-proceed: age18 + tos.
    phone_pd is audit-only (phone runs on contract basis ст.6 ч.1 п.5, not consent). geo_pd /
    trans_border are optional. Version must match (re-consent on bump). 422 + specific code."""
    if body.version != _settings.consent_version:
        raise AppError(
            "consent_version_mismatch",
            "Обновите приложение, чтобы принять актуальные условия.",
            422,
        )
    if not body.age18:
        raise AppError("age_required", "Приложение доступно с 18 лет.", 422)
    if not body.tos:
        raise AppError("tos_required", "Нужно принять условия использования.", 422)
    return ConsentCapture(
        version=body.version,
        phone_pd=body.phone_pd,
        geo_pd=body.geo_pd,
        trans_border=body.trans_border,
        age18=body.age18,
        tos=body.tos,
        platform=body.platform,
        doc_hash_pp=legal_service.document_hash("privacy"),
        doc_hash_tos=legal_service.document_hash("tos"),
        # D-197: экран «Мы обновили приложение» 2.0 шлёт обе цели галкой ПД; 0.1.x — нет.
        tryon=True if body.tryon else None,
        mood_face=True if body.mood_face else None,
    )


@router.get("/users/me", response_model=UserRead)
async def me(
    user: CurrentUser,
    session: SessionDep,
    redis: RedisDep,
    sm: SessionmakerDep,
) -> UserRead:
    out = await _user_read(user)
    out.features = await entitlements_view.build(session, redis, sm, get_settings(), user)
    # Волна 1 (§3): мерки и дата — только себе.
    out.fit = FitRead.model_validate(user, from_attributes=True)
    out.birth = fit_service.birth_read(user)
    return out


@router.patch("/users/me", response_model=UserRead)
async def update_me(body: UserUpdate, user: CurrentUser, session: SessionDep) -> UserRead:
    """Partial update (B-04): only the fields actually sent change (`model_fields_set`)."""
    fields = body.model_fields_set

    if "district" in fields:
        # Manual geo-fallback is city-level (D-17), server-validated (no arbitrary self-assignment).
        # Старое значение, которого уже нет в списке, остаётся валидным: повторное сохранение
        # того же не даёт 422 (BA-гейт 20.10).
        if body.district not in SUPPORTED_CITIES and body.district != user.district:
            raise AppError("invalid_city", "Этот город пока не поддерживается.", 422)
        user.district = body.district
        # D-49: keep `city` in lock-step (the GPS path already sets both, line ~198). Without this a
        # geo-DENIED user who picks their city manually has city=NULL and never receives the
        # city-targeted event announcements.
        user.city = body.district

    if "lat" in fields or "lon" in fields:
        if body.lat is not None and not -90 <= body.lat <= 90:
            raise AppError("invalid_geo", "Некорректные координаты.", 422)
        if body.lon is not None and not -180 <= body.lon <= 180:
            raise AppError("invalid_geo", "Некорректные координаты.", 422)
        # Precise GPS (lat/lon) is ст.9 PD → needs geo consent (B-08). Manual district (D-17) is
        # the geo-denied fallback, so it's allowed without geo_consent.
        if (body.lat is not None or body.lon is not None) and not user.geo_consent:
            raise AppError(
                "geo_consent_required",
                "Чтобы делиться точной геолокацией, нужно согласие на её обработку.",
                422,
            )
        if "lat" in fields:
            user.lat = body.lat
        if "lon" in fields:
            user.lon = body.lon
        # B-46: a granted GPS point auto-resolves the city (no external geocoder). If the
        # point is outside our launch geography, `district` is left untouched — the client sees an
        # unchanged (or null) city and falls back to the manual picker (D-17).
        if user.lat is not None and user.lon is not None:
            resolved = resolve_city(user.lat, user.lon)
            if resolved is not None:
                user.city = resolved
                user.district = resolved

    if "name" in fields:
        cleaned_name = (body.name or "").strip()
        user.name = cleaned_name or None

    await session.commit()  # `user` shares the request session (FastAPI dependency cache)
    return await _user_read(user)


@router.post("/users/me/consent", response_model=UserRead)
async def submit_consent(
    body: ConsentIn,
    user: CurrentUser,
    sm: SessionmakerDep,
    storage: StorageDep,
    redis: RedisDep,
) -> UserRead:
    """Post-login 152-ФЗ consent capture (B-08, D-28). Append-only audit row + refreshed snapshot;
    on success consent_required becomes false and the mobile ConsentGate clears. Re-submittable
    (e.g. granting geo later) — each call appends an audit row and re-stamps the snapshot."""
    capture = _validate_consent(body)
    # Каждый вызов — строка append-only журнала (хранится три года): тот же лимит, что у выдачи
    # целей (security второго захода волны 7, остаток M-8).
    await _consent_rate(redis, user.id)
    stale_frames = await auth_service.submit_consent(sm, user_id=user.id, capture=capture)
    await render_cache.drop_objects(storage, stale_frames)  # волна 0: кадры тела при отзыве
    async with sm() as session:
        refreshed = await session.get(User, user.id)
        if refreshed is None:  # authed user vanished mid-request → treat as gone
            raise AppError("account_deleted", "Аккаунт недоступен.", 403)
        return await _user_read(refreshed)


# ── D-0.36 / 08-ui-final §1.6: онбординг v2, подсказки, позиция ленты ───────────────────────


@router.post("/users/me/trans-border-consent", response_model=UserRead)
async def submit_trans_border_consent(
    body: TransBorderConsentIn,
    user: CurrentUser,
    sm: SessionmakerDep,
    storage: StorageDep,
    redis: RedisDep,
) -> UserRead:
    """Точечное согласие Цели 4, выдаваемое ПОСЛЕ отказа: 403 trans_border_consent_required на
    публикации/примерке показывает в приложении карточку с невыставленной галкой, и её включение
    приходит сюда. Не трогает остальные цели (в отличие от POST /users/me/consent, который
    перезаписывает все разом) — снятое на старте согласие иначе было не вернуть."""
    await _consent_rate(redis, user.id)
    await auth_service.grant_trans_border_consent(
        sm,
        user_id=user.id,
        platform=body.platform,
        doc_hash_pp=legal_service.document_hash("privacy"),
    )
    async with sm() as session:
        refreshed = await session.get(User, user.id)
        if refreshed is None:
            raise AppError("account_deleted", "Аккаунт недоступен.", 403)
        return await _user_read(refreshed)


@router.post("/users/me/mood-face-consent", response_model=UserRead)
async def submit_mood_face_consent(
    body: MoodFaceConsentIn,
    user: CurrentUser,
    sm: SessionmakerDep,
    storage: StorageDep,
    redis: RedisDep,
) -> UserRead:
    """Волна 5 (2.5): её фото с лицом → Higgsfield (США) для коллажа мудборда — отдельная цель.
    «Отправить с моим фото» — согласие, «Отправить без фото» — отказ или отзыв: новые сборки
    идут без фото, id прошлых задач с ним — в сводку просьб об удалении (4.4). Галочку «на фото
    я одна» и текст о передаче владелец 22.10 убрал с экрана в политику. Мудборд v4: годность фото
    решает замысел, а в примерку фото в рост переходит только после `body_check` (гейт 20.11)."""
    if body.granted:
        await _consent_rate(redis, user.id)
    revoked = await auth_service.set_mood_face_consent(
        sm,
        user_id=user.id,
        granted=body.granted,
        version=mood_consts.FACE_CONSENT_V_STYLE,
        platform=body.platform,
        doc_hash_pp=legal_service.document_hash("privacy"),
    )
    if revoked:
        from app.services.mood import builds as mood_builds

        await mood_builds.queue_delete_requests(redis, revoked)
    if not body.granted:
        # D-197: «без моего фото» — и фото мудборда долой, как при отзыве в «Данных и приватности».
        async with sm() as session, session.begin():
            dropped = await style_service.drop_photos_v4(session, user.id)
        await render_cache.drop_objects(storage, dropped)
    async with sm() as session:
        refreshed = await session.get(User, user.id)
        if refreshed is None:
            raise AppError("account_deleted", "Аккаунт недоступен.", 403)
        return await _user_read(refreshed)


@router.post("/users/me/telegram-consent", response_model=UserRead)
async def submit_telegram_consent(
    body: TelegramConsentIn,
    user: CurrentUser,
    sm: SessionmakerDep,
    storage: StorageDep,
    redis: RedisDep,
) -> UserRead:
    """Point-of-use согласие на Telegram-канал (D-55 PR-B2 / D-65 FR-6): трансграничная передача
    chat_id + фактов событий. Мобилка вызывает его ПЕРВЫМ, link-токен — только после успеха."""
    await _consent_rate(redis, user.id)
    await auth_service.grant_telegram_consent(
        sm,
        user_id=user.id,
        platform=body.platform,
        doc_hash_pp=legal_service.document_hash("privacy"),
    )
    # Привязка могла появиться сама после входа через бота (D-73) — тогда `_handle_link` не
    # выполнялся и бонус не начислялся. Догоняем его здесь, в момент осознанного согласия;
    # анти-фарм по chat_id тот же, повторно не сработает.
    await tg_bot_service.grant_bonus_on_consent(sm, _settings, user.id, body.platform)
    async with sm() as session:
        refreshed = await session.get(User, user.id)
        if refreshed is None:
            raise AppError("account_deleted", "Аккаунт недоступен.", 403)
        return await _user_read(refreshed)


async def _consent_rate(redis: Redis, user_id: int) -> None:
    """Лимит выдачи согласий: журнал append-only, его не раздуть спамом (security M-8, M1). Отзыв
    под лимит не идёт: он не сложнее выдачи и не зависит от Valkey (L8)."""
    await enforce(redis, [Window(f"rl:consent:{user_id}", consents.CHANGES_PER_HOUR, 3600)])


def _consents_out(user: User) -> ConsentsOut:
    return ConsentsOut(
        trans_border=bool(user.trans_border_consent),
        geo=bool(user.geo_consent),
        telegram=bool(user.telegram_consent),
        mood_face=user.mood_face_consent is True,
        # Во входе 3 фото только для лица — примерка на нём выключена (tester 17.11, находка 6).
        tryon_photo=onboarding2_service.has_body_photo(user)
        and consent_gate.own_photo_for_tryon(user),
    )


@router.post("/users/me/tryon-consent", response_model=ConsentsOut)
async def grant_tryon_consent(
    body: ConsentChangeIn,
    user: CurrentUser,
    sm: SessionmakerDep,
    redis: RedisDep,
) -> ConsentsOut:
    """«Примерять образы на моём фото» — явно, с экрана, где назван получатель (fashn.ai, США):
    шторка фото «для примерки» и переключатель в «Данных и приватности» (security 17.11, H-1).
    Строка журнала — как у отметки входа."""
    await _consent_rate(redis, user.id)
    await auth_service.grant_tryon_consent(
        sm,
        user_id=user.id,
        platform=normalize_consent_platform(body.platform),
        doc_hash_pp=legal_service.document_hash("privacy"),
    )
    async with sm() as session:
        fresh = await session.get(User, user.id)
        if fresh is None:
            raise AppError("account_deleted", "Аккаунт недоступен.", 403)
        return _consents_out(fresh)


@router.get("/users/me/consents", response_model=ConsentsOut)
async def my_consents(user: CurrentUser) -> ConsentsOut:
    """Волна 7 (1.2): состояние согласий по целям для «Данных и приватности»."""
    return _consents_out(user)


async def _change_consent(
    sm: async_sessionmaker[AsyncSession],
    storage: StorageProvider,
    redis: Redis,
    user_id: int,
    purpose: consents.Purpose,
    *,
    on: bool,
    platform: str | None,
) -> ConsentsOut:
    if on:
        await _consent_rate(redis, user_id)
    effects = await consents.set_purpose(
        sm,
        user_id=user_id,
        purpose=purpose,
        on=on,
        platform=platform,
        doc_hash_pp=legal_service.document_hash("privacy"),
    )
    await render_cache.drop_objects(storage, effects.stale_keys)
    if effects.face_request_ids:
        from app.services.mood import builds as mood_builds

        await mood_builds.queue_delete_requests(redis, effects.face_request_ids)
    async with sm() as session:
        refreshed = await session.get(User, user_id)
        if refreshed is None:
            raise AppError("account_deleted", "Аккаунт недоступен.", 403)
        return _consents_out(refreshed)


@router.put("/users/me/consents/{purpose}", response_model=ConsentsOut)
async def grant_consent(
    purpose: consents.Purpose,
    body: ConsentChangeIn,
    user: CurrentUser,
    sm: SessionmakerDep,
    storage: StorageDep,
    redis: RedisDep,
) -> ConsentsOut:
    """Выдать цель (волна 7, 1.2). Требует действующего базового согласия."""
    return await _change_consent(
        sm, storage, redis, user.id, purpose, on=True, platform=body.platform
    )


@router.delete("/users/me/consents/{purpose}", response_model=ConsentsOut)
async def revoke_consent(
    purpose: consents.Purpose,
    user: CurrentUser,
    sm: SessionmakerDep,
    storage: StorageDep,
    redis: RedisDep,
    platform: str | None = None,
) -> ConsentsOut:
    """Отозвать цель (ст. 9 ч. 2 152-ФЗ): не сложнее выдачи, последствия — сразу (матрица в
    `services/consents.py`)."""
    return await _change_consent(
        sm,
        storage,
        redis,
        user.id,
        purpose,
        on=False,
        platform=normalize_consent_platform(platform),
    )


@router.patch("/users/me/prefs", response_model=UserRead)
async def update_prefs(
    body: PrefsIn, user: CurrentUser, sm: SessionmakerDep, storage: StorageDep
) -> UserRead:
    """Волна 7 (1.4): выключатель «Образ на мне каждое утро». Утренняя задача перепроверяет его
    перед рендером, а пуш с обещанием примерки ей не уходит."""
    async with sm() as session, session.begin():
        row = await session.get(User, user.id, with_for_update=True)
        if row is None or row.deleted_at is not None:
            raise AppError("account_deleted", "Аккаунт недоступен.", 403)
        if row.daily_on_me_enabled != body.daily_on_me_enabled:
            row.daily_on_me_enabled = body.daily_on_me_enabled
            analytics.emit(
                session,
                "daily_on_me_toggled",
                props={"on": body.daily_on_me_enabled},
                actor=user.id,
            )
    async with sm() as session:
        refreshed = await session.get(User, user.id)
        if refreshed is None:
            raise AppError("account_deleted", "Аккаунт недоступен.", 403)
        return await _user_read(refreshed)


# `POST/DELETE /users/me/push-consent` УДАЛЕНЫ 2026-08-31 (owner, D-129). Согласие на доставку
# уведомлений слито с трансграничным: выдаётся на экране согласий при регистрации, точечно
# возвращается через `POST /users/me/trans-border-consent`.
#
# Почему DELETE снят, а не оставлен «на всякий случай»: после объединения он отзывал бы ОБЩЕЕ
# трансграничное согласие, то есть выключал бы вместе с пушами модерацию фото и примерку. Его
# единственный вызывающий (`mobile/src/lib/pushConsentSync.ts`) дёргал отзыв автоматически, стоило
# человеку выключить уведомления в настройках телефона, — и это молча отняло бы у него публикацию
# вещей. Со снятым маршрутом старые бандлы 0.1.1, до которых ещё не доехал OTA, получают 405,
# глотают его в своём `catch` и НЕ отзывают ничего — то есть ведут себя ровно так, как надо.


@router.post("/users/me/telegram-link-token", response_model=TgLinkTokenOut)
async def telegram_link_token(user: CurrentUser, redis: RedisDep) -> TgLinkTokenOut:
    """Одноразовый deep-link в бота (D-65 FR-1). Гейт: согласие на Telegram-канал; далее
    cooldown/кап/TTL в сервисе. Привязка ≠ вход (149-ФЗ ч.10 ст.8) — бот не логинит."""
    if not user.telegram_consent:
        raise tg_bot_service.TelegramConsentRequired()
    deep_link = await tg_bot_service.issue_link_token(redis, _settings, user.id)
    return TgLinkTokenOut(deep_link=deep_link)


@router.get("/users/me/telegram-link", response_model=TgLinkStatusOut)
async def telegram_link_status(user: CurrentUser, session: SessionDep) -> TgLinkStatusOut:
    link = await tg_bot_service.get_link(session, user.id)
    return TgLinkStatusOut(
        linked=link is not None
        and link.state == TelegramLinkState.ACTIVE
        and link.chat_id is not None,
        # Привязка может появиться сама после входа через бота — но молчащий бот при надписи
        # «подключено» хуже, чем просьба подключить. Клиент по этому флагу показывает
        # «Включить уведомления» вместо «Подключить бота».
        notifications_enabled=user.telegram_consent,
    )


@router.delete("/users/me/telegram-link", status_code=204, response_class=Response)
async def telegram_unlink(user: CurrentUser, sm: SessionmakerDep) -> Response:
    """Идемпотентная отвязка (D-65 FR-7): DISABLED, chat_id остаётся как аудит."""
    await tg_bot_service.unlink(sm, user.id)
    return Response(status_code=204)


@router.delete("/users/me", status_code=204, response_class=Response)
async def delete_me(
    user: CurrentUser, sm: SessionmakerDep, storage: StorageDep, redis: RedisDep
) -> Response:
    """Delete the account (ст.21, D-33). Soft-delete + immediate PD minimization; phone
    pseudonymized by the 30d worker."""
    await account_service.delete_account(sm, user_id=user.id, storage=storage)
    # Security 24.09 L-3: память шторки Shop и кэш профиля — после коммита удаления, best-effort.
    await shop_profile.forget(redis, user.id)
    # Волна C: мета отданных страниц (серверный лог выдачи) — тоже сразу, не по TTL.
    await feed_log.forget(redis, user.id, feed_log.ALL_STREAMS)
    # Волна 3: лупа стиль-профиля и кэш карты знака.
    await style_service.forget(redis, user.id)
    # Волна 7 (1.5, security L2): открытые сокеты закрываются сразу, а не по жизни токена.
    await ws_manager.close_user(user.id)
    # Волна 7 (1.5, security L1): образы, унесённые с карточки, и метки пушей о сохранённом.
    with contextlib.suppress(Exception):
        await redis.delete(shop_look_card.applied_key(user.id))
        await shop_saved_push.forget(redis, user.id)
        await taste_push.forget(redis, user.id)
    return Response(status_code=204)
