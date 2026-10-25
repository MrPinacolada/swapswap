"""User self endpoints: read profile + partial profile update (district / name / bio, B-04) +
avatar upload/delete (B-04) + post-login 152-ФЗ consent (B-08) + delete account +
block / report a user (D-63, Play UGC)."""

from __future__ import annotations

import contextlib
from typing import Annotated

from fastapi import APIRouter, Depends, File, Response, UploadFile
from redis.asyncio import Redis
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.api.deps import (
    ActiveUser,
    CurrentUser,
    RedisDep,
    SessionDep,
    SessionmakerDep,
    StorageDep,
    require_darom_enabled,
)
from app.api.shop import require_shop_enabled
from app.core.config import get_settings
from app.core.errors import AppError
from app.core.flags import new_accent_open
from app.core.ratelimit import (
    UserReportQuotaExceeded,
    Window,
    enforce,
    enforce_user_report_quota,
)
from app.models.category import Category
from app.models.enums import ItemStatus, TelegramLinkState
from app.models.item import Item
from app.models.user import User, is_admin_phone
from app.schemas.item import FeedItemRead
from app.schemas.style import MoodFaceConsentIn
from app.schemas.user import (
    BlockedUserRead,
    ConsentChangeIn,
    ConsentIn,
    ConsentsOut,
    FeedPositionIn,
    FeedPositionRead,
    FitRead,
    OnboardingFacts,
    PrefsIn,
    PublicProfileRead,
    TelegramConsentIn,
    TgLinkStatusOut,
    TgLinkTokenOut,
    TransBorderConsentIn,
    TryOnConsentIn,
    UserRead,
    UserReportIn,
    UserUpdate,
    normalize_consent_platform,
)
from app.services import (
    account_service,
    analytics,
    auth_service,
    consents,
    daily_look_service,
    entitlements_view,
    favorite_service,
    feed_deck,
    feed_log,
    fit_service,
    item_service,
    legal_service,
    onboarding2_service,
    onboarding_service,
    rating_service,
    render_cache,
    shop_look_card,
    shop_profile,
    shop_saved_push,
    style_service,
    taste_push,
    tg_bot_service,
    user_block_service,
    wardrobe_service,
)
from app.services.auth_service import ConsentCapture
from app.services.declension import decline_name
from app.services.geo import SUPPORTED_CITIES, distance_bucket, resolve_city
from app.services.images import process_image_async, read_upload_capped
from app.services.mood import consts as mood_consts
from app.services.storage import StorageProvider, storage_key
from app.ws.manager import manager as ws_manager

router = APIRouter(tags=["users"])
_settings = get_settings()


async def _user_read(session: AsyncSession, user: User, *, storage: StorageProvider) -> UserRead:
    """UserRead + the computed consent gate (B-08) + B-04 profile fields. avatar_url is presigned
    (the column stores an opaque storage key); deals_done is the COMPLETED-deal count for the
    rating. consent_required = no consent on file OR a stale version.

    Async и с сессией внутри (D-125): вычисляемых полей стало два, а мест вызова — восемь, и
    каждое считало их у себя перед вызовом. Третье такое поле разъехалось бы по восьми
    эндпоинтам молча — половина отдавала бы его, половина нет.
    """
    deals_done = await rating_service.count_completed_deals(session, user_id=user.id)
    # Живой `get_settings()`, а не модульный снапшот `_settings` (образец —
    # `require_wardrobe_enabled` в api/wardrobe.py): флаги ленты владелец флипает на проде
    # перезапуском, без пересборки образа, и снапшот, снятый на импорте, продолжал бы врать
    # мобилке до следующего деплоя.
    settings = get_settings()
    onboarding_required = onboarding_service.required(user)
    return UserRead(
        id=user.id,
        phone=user.phone,
        name=user.name,
        avatar_url=storage.url(user.avatar_url) if user.avatar_url else None,
        bio=user.bio,
        rating=user.rating,
        deals_done=deals_done,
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
        # D-129 (owner 2026-08-31): согласие ОДНО. Поле осталось в контракте ради бандлов 0.1.1,
        # до которых ещё не доехал OTA, — они по нему считают, показывать ли галку в праймере, —
        # но отдаём в нём трансграничный флаг, а не мёртвую колонку `push_transborder_consent`.
        push_transborder_consent=user.trans_border_consent,
        public_hidden=user.public_hidden,
        favorite_hint_seen=user.favorite_hint_seen_at is not None,
        request_hint_seen=user.request_hint_seen_at is not None,
        daily_look_promo_due=await daily_look_service.promo_due(session, user),
        # Показывать ли тумблер «Показывать и вещи с историей» (см. схему). FAIR-гейт живёт
        # только в legacy-ветке `GET /items/feed`: колода растворяет FAIR в сортировке и
        # `include_worn` игнорирует (feed-deck-spec §4), а `feed_fair_blend_min = 0` выключает
        # гейт совсем. В обоих случаях тумблер — мёртвая ручка, и висеть на экране ей незачем.
        feed_worn_filter_supported=(
            not settings.feed_deck_enabled and settings.feed_fair_blend_min > 0
        ),
        # 08-ui-final §1.6: онбординг v2 считает сервер целиком (см. onboarding_service). Факты —
        # три запроса, но только когда онбординг вообще предстоит: профиль читается на каждом
        # холодном старте, и платить за слайд 0 всем и всегда незачем.
        onboarding_required=onboarding_required,
        onboarding_existing=onboarding_service.existing(user),
        onboarding_needs_city=onboarding_service.needs_city(user),
        onboarding_facts=(
            await onboarding_service.facts(session, user_id=user.id)
            if onboarding_required
            else OnboardingFacts(items=0, points=0, deals=0)
        ),
        hint_shop_switcher_seen=user.shop_switcher_hint_seen_at is not None,
        hint_free_disc_seen=user.free_disc_tip_seen_at is not None,
        feed_position=onboarding_service.visible_feed_position(user),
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
    )


@router.get("/users/me", response_model=UserRead)
async def me(
    user: CurrentUser,
    session: SessionDep,
    storage: StorageDep,
    redis: RedisDep,
    sm: SessionmakerDep,
) -> UserRead:
    out = await _user_read(session, user, storage=storage)
    # SWAP 2.0 (волна 0, §2.2): тариф и счётчики — только тем, кому 2.0 уже открыт; остальным
    # поле приходит `null` (старый клиент его не читает, и считать его на каждом входе незачем).
    settings = get_settings()
    if new_accent_open(settings, user_id=user.id, phone=user.phone):
        out.features = await entitlements_view.build(session, redis, sm, settings, user)
        # Волна 1 (§3): мерки и дата — только себе и только людям 2.0.
        out.fit = FitRead.model_validate(user, from_attributes=True)
        out.birth = fit_service.birth_read(user)
    return out


# Волна 7 (2.5): в 2.0 публичного профиля нет — ручка живёт, пока жив Даром.
@router.get(
    "/users/{user_id}/public",
    response_model=PublicProfileRead,
    dependencies=[Depends(require_darom_enabled)],
)
async def public_profile(
    user_id: int, viewer: CurrentUser, session: SessionDep, storage: StorageDep
) -> PublicProfileRead:
    """#41: another participant's public profile. A hidden (opt-out) or non-existent id returns the
    SAME 404 body, so ids can't be enumerated to confirm a profile exists (anti-enumeration, like
    get_item). Strict whitelist (PublicProfileRead) — phone/bio/geo/consent never cross the wire.
    D-63: a block in EITHER direction lands in the same 404 branch — «кто кого» never leaks."""
    target = await session.get(User, user_id)
    if (
        target is None
        or target.public_hidden
        # D-139, R-56: админ-строка (`admin:{login}`) не перечисляется через публичный профиль —
        # та же анти-перечислительная семантика, что у opt-out. Критерий — ПРЕФИКС телефона, а не
        # флаг `is_moderator`: у владельца флаг стоит на личном аккаунте с вещами в ленте, и по
        # флагу его профиль уходил в «Профиль не найден» у всех живых юзеров (ревью 14 C-1).
        or is_admin_phone(target.phone)
        or await user_block_service.pair_blocked(session, viewer.id, user_id)
    ):
        raise AppError("not_found", "Профиль не найден.", 404)
    deleted = target.deleted_at is not None
    deal_count = await rating_service.count_completed_deals(session, user_id=user_id)
    # B-85: у удалённого аккаунта вещей нет по определению — их и не считаем (ноль без запроса).
    # Иначе надгробие «Участник удалён» подписывалось числом вещей, забрать которые невозможно:
    # владелец больше не войдёт (403 в `deps`), принять заявку некому. Симметрично `/items` ниже —
    # разъедься эти две ручки, и в шапке стояло бы «3 вещи» над пустой сеткой.
    items_count = (
        0
        if deleted
        else await session.scalar(
            select(func.count())
            .select_from(Item)
            .where(Item.owner_id == user_id, Item.status == ItemStatus.ACTIVE)
        )
    )
    return PublicProfileRead(
        id=target.id,
        # A soft-deleted account already nulled name/avatar in the DB (D-33); mirror that.
        name=None if deleted else target.name,
        avatar_url=(None if deleted or not target.avatar_url else storage.url(target.avatar_url)),
        rating=target.rating,
        deal_count=deal_count,
        is_seed=target.is_seed,  # D-86: пометка «сервисный профиль»
        is_deleted=deleted,
        items_count=int(items_count or 0),
    )


# SWAP 2.0 (§1.1): вещи Даром в профиле — линия Даром.
@router.get(
    "/users/{user_id}/items",
    response_model=list[FeedItemRead],
    dependencies=[Depends(require_darom_enabled)],
)
async def public_user_items(
    user_id: int,
    viewer: CurrentUser,
    session: SessionDep,
    storage: StorageDep,
    page: int = 1,
    limit: int = 20,
) -> list[FeedItemRead]:
    """#41: a user's ACTIVE items for their public profile — offset-paginated catalogue browsing
    (rule 13), NOT the cursor swipe feed. No geo filter (the viewer opened this person on purpose,
    D-13). Reuses the public-safe FeedItemRead shape (no rejected_reason/moderation_meta). A hidden
    profile 404s here too, so the opt-out can't be bypassed by hitting the items list directly.
    D-63: same for a blocked pair (either direction) — otherwise the feed exclusion is moot."""
    target = await session.get(User, user_id)
    if (
        target is None
        or target.public_hidden
        # D-139, R-56: префикс `admin:`, не флаг — см. `public_profile` выше.
        or is_admin_phone(target.phone)
        or await user_block_service.pair_blocked(session, viewer.id, user_id)
    ):
        raise AppError("not_found", "Профиль не найден.", 404)
    # B-85: аккаунт удалён → вещей не отдаём, каким бы ни был их статус в БД. Профиль при этом
    # остаётся надгробием (D-33: rating/deal_count — прошлая репутация, не ПД), 404 здесь был бы
    # регрессией `test_deleted_profile_tombstone`.
    #
    # Почему это ЗДЕСЬ, а не «просто починить удаление»: `delete_account` открытые вещи уже
    # закрывает (REJECTED, «Владелец удалил аккаунт», BA-gap-фикс D-45 от 2026-07-13) — но это
    # РАЗОВАЯ подчистка в момент удаления, а не инвариант. Мимо неё проходят: строки, удалённые
    # ДО той правки; вещь, снятая модератором и возвращённая в ленту `restore_takedown` (D-103)
    # уже после удаления хозяйки; публикация, закоммиченная в окне между проверкой токена и
    # UPDATE'ом удаления. Ручка обязана быть верной сама по себе, а не по доверию к чужой подчистке.
    if target.deleted_at is not None:
        return []
    limit = min(max(limit, 1), 50)
    offset = max(page - 1, 0) * limit
    rows = (
        await session.execute(
            select(Item, Category.name, Category.group_key)
            .join(Category, Category.id == Item.category_id)
            .where(Item.owner_id == user_id, Item.status == ItemStatus.ACTIVE)
            .order_by(Item.id.desc())
            .offset(offset)
            .limit(limit)
        )
    ).all()
    # B-83: «уже в моём гардеробе» — ОДНИМ запросом на страницу, до цикла, тем же приёмом, что в
    # `favorite_service.list_favorites`. Пер-элементный EXISTS дал бы N обращений на страницу,
    # которую человек открывает целиком. Мастер-флаг выключен → не считаем ВОВСЕ и оставляем
    # `None` («не считали»): роутер `/wardrobe` в этом режиме отвечает 404, строки на клиенте нет,
    # и врать ей «нет, не добавлено» не за чем. Пустая страница запроса тоже не делает.
    counted = bool(rows) and get_settings().wardrobe_enabled
    in_wardrobe: set[int] = set()
    if counted:
        in_wardrobe = await wardrobe_service.feed_items_in_wardrobe(
            session, user_id=viewer.id, item_ids=[item.id for item, _, _ in rows]
        )
    return [
        FeedItemRead(
            id=item.id,
            title=item.title,
            photos=[storage.url(k) for k in item.photos],
            # D-64: блёрхеш-плейсхолдеры. Поле в `FeedItemRead` есть, лента его отдаёт
            # (`items.py`), а здесь его просто не передавали — и дефолт `None` оставлял на
            # карточке чужого профиля серый прямоугольник вместо размытого кадра (редизайн B-88
            # рисует заглушку именно отсюда, а `FeedCard` живёт ровно в этом гриде). Ровно тот
            # же класс промаха, что `size` в B-80 строкой ниже.
            photo_blurhashes=item.photo_blurhashes,
            price_points=item.price_points or 0,
            condition=item.condition,
            # B-80: размер (D-52) — поле в `FeedItemRead` есть с самого начала, а здесь его просто
            # забыли передать, и в шторке вещи из чужого профиля размера не было. Лента его
            # отдаёт (`items.py`), карточки одного и того же вида обязаны нести одно и то же.
            size=item.size,
            defect_flags=item.defect_flags or [],
            condition_note=item.condition_note,
            distance_bucket=distance_bucket(viewer.district, item.district),
            category_name=category_name,
            group_key=group_key or None,
            tryon_photo_ok=item_service.tryon_photo_ok(item),
            # B-83: строка «В гардероб» в шторке этой вещи читает ЭТО поле, а не локальную память
            # шторки — иначе состояние умирает вместе с ней и добавить предлагается второй раз
            # (тот же корень, что в B-80). `None` = не считали, `False` = считали и нет.
            in_wardrobe=(item.id in in_wardrobe) if counted else None,
        )
        for item, category_name, group_key in rows
    ]


# ---- Block + report a user (D-63, Play UGC compliance) --------------------------------------


@router.get("/users/me/blocked", response_model=list[BlockedUserRead])
async def my_blocked(
    user: CurrentUser, session: SessionDep, storage: StorageDep
) -> list[BlockedUserRead]:
    """D-63: MY block list (outgoing direction only — who blocked ME is never disclosed).
    Feeds the settings screen «Заблокированные»; avatar presigned here."""
    rows = await user_block_service.list_blocked(session, blocker_id=user.id)
    return [
        BlockedUserRead(id=uid, name=name, avatar_url=storage.url(avatar) if avatar else None)
        for uid, name, avatar in rows
    ]


@router.post("/users/{user_id}/block", status_code=204, response_class=Response)
async def block_user(
    user_id: int, user: CurrentUser, session: SessionDep, redis: RedisDep
) -> Response:
    """D-63: block a user. Idempotent (re-block = 204, ON CONFLICT DO NOTHING); 404 only for a
    truly-nonexistent id (hidden/deleted targets stay blockable); self → 422. Enforcement is
    symmetric but silent — live deals + chat deliberately survive (BA FR-1.3/1.5).

    Окно на человека (HR5 2026-10-19, M-5): без него «заблокировать подряд по id» было
    оракулом существования аккаунтов (404 против 204)."""
    await enforce(
        redis,
        [Window(f"rl:block:{user.id}", get_settings().user_block_per_hour, 3600)],
    )
    await user_block_service.block(session, blocker_id=user.id, target_id=user_id)
    return Response(status_code=204)


@router.delete("/users/{user_id}/block", status_code=204, response_class=Response)
async def unblock_user(user_id: int, user: CurrentUser, session: SessionDep) -> Response:
    """D-63: remove MY block. Idempotent — no existing block is still 204 (nothing to reveal)."""
    await user_block_service.unblock(session, blocker_id=user.id, target_id=user_id)
    return Response(status_code=204)


@router.post("/users/{user_id}/report", status_code=204, response_class=Response)
async def report_user(
    user_id: int,
    body: UserReportIn,
    user: ActiveUser,  # D-22: a temp-banned user can't flood the moderation queue
    session: SessionDep,
    redis: RedisDep,
) -> Response:
    """D-63: report a user → the CRM queue. Validation FIRST (self/404/note_required), so a
    rejected request burns neither the pair window nor the daily budget; then the 24h per-pair
    dedup (SET NX — a repeat inside the window is a SILENT 204, no new row), then the daily
    quota. On a 429 the freshly-set pair key is rolled back so tomorrow's retry isn't silently
    swallowed by a window that never produced a row."""
    note = await user_block_service.validate_report(
        session, reporter_id=user.id, target_id=user_id, reason=body.reason, note=body.note
    )
    source_deal_id: int | None = None
    if body.source_message_id is not None:
        msg = await user_block_service.validate_report_message(
            session,
            reporter_id=user.id,
            target_id=user_id,
            message_id=body.source_message_id,
        )
        source_deal_id = msg.deal_id
    # Дедуп: по паре (жалоба на человека) ИЛИ по сообщению (жалоба на кадр).
    #
    # Разводить обязательно (D-80). Окно пары молча глотает повторную жалобу без новой строки —
    # а для фото строка не косметика: именно она скрывает кадр до вердикта. Пожаловалась вчера
    # на этого человека, сегодня он прислал непристойность — по старому правилу жалоба
    # растворилась бы в 204, и фото осталось бы на экране. Ключ по сообщению сохраняет
    # анти-флуд (дважды на один кадр — тихий 204) и не даёт вчерашней жалобе глушить сегодняшнюю.
    cooldown_key = (
        f"user-report:msg:{body.source_message_id}:{user.id}"
        if body.source_message_id is not None
        else f"user-report:cooldown:{user.id}:{user_id}"
    )
    first = await redis.set(cooldown_key, "1", ex=86_400, nx=True)
    if not first:
        return Response(status_code=204)  # повтор в окне — тихий 204 без новой строки
    try:
        await enforce_user_report_quota(redis, _settings, user_id=user.id)
    except UserReportQuotaExceeded:
        await redis.delete(cooldown_key)
        raise
    await user_block_service.create_report(
        session,
        reporter_id=user.id,
        target_id=user_id,
        reason=body.reason,
        note=note,
        source_deal_id=source_deal_id,
        source_message_id=body.source_message_id,
    )
    return Response(status_code=204)


@router.patch("/users/me", response_model=UserRead)
async def update_me(
    body: UserUpdate, user: CurrentUser, session: SessionDep, storage: StorageDep
) -> UserRead:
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
        # B-46: a granted GPS point auto-resolves the feed city (no external geocoder). If the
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
        # D-48: precompute падежи once at save so the client renders «Написать Ане» / «у Лены».
        user.name_cases = decline_name(user.name)
    if "bio" in fields:
        cleaned_bio = (body.bio or "").strip()
        user.bio = cleaned_bio or None
    if "public_hidden" in fields:
        user.public_hidden = bool(body.public_hidden)  # #41 opt-out toggle

    await session.commit()  # `user` shares the request session (FastAPI dependency cache)
    return await _user_read(session, user, storage=storage)


@router.post("/users/me/avatar", response_model=UserRead)
async def upload_avatar(
    user: CurrentUser,
    session: SessionDep,
    storage: StorageDep,
    file: Annotated[UploadFile, File()],
) -> UserRead:
    """Set the profile photo (B-04). EXIF/GPS-strip + resize run here (RF-resident); the avatar is
    NEVER sent to the foreign moderation provider (legal: avatar = ordinary PD, not biometric)."""
    raw = await read_upload_capped(file, _settings.avatar_max_bytes)
    if len(raw) > _settings.avatar_max_bytes:
        raise AppError("photo_too_large", "Фото слишком большое. Выбери меньше.", 422)
    data, content_type, ext = await process_image_async(raw, _settings.avatar_max_dimension)
    old = user.avatar_url
    key = storage_key(ext, "avatars")
    await storage.put(key, data, content_type)
    user.avatar_url = key
    await session.commit()
    if old and not old.startswith("http"):  # purge the replaced object (best-effort)
        with contextlib.suppress(Exception):
            await storage.delete(old)
    return await _user_read(session, user, storage=storage)


@router.delete("/users/me/avatar", response_model=UserRead)
async def delete_avatar(user: CurrentUser, session: SessionDep, storage: StorageDep) -> UserRead:
    """Remove the profile photo (B-04) → back to the initials fallback."""
    old = user.avatar_url
    user.avatar_url = None
    await session.commit()
    if old and not old.startswith("http"):
        with contextlib.suppress(Exception):
            await storage.delete(old)
    return await _user_read(session, user, storage=storage)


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
        return await _user_read(session, refreshed, storage=storage)


@router.post("/users/me/favorite-hint-seen", status_code=204, response_class=Response)
async def favorite_hint_seen(user: CurrentUser, session: SessionDep) -> Response:
    """Баннер «сердечко ≠ заявка» показан (gates 2026-08-12). Клиент шлёт в момент ПОКАЗА,
    не закрытия. Идемпотентен: повтор — no-op (см. favorite_service.mark_hint_seen)."""
    await favorite_service.mark_hint_seen(session, user_id=user.id)
    await session.commit()
    return Response(status_code=204)


@router.post("/users/me/daily-look-promo-seen", status_code=204, response_class=Response)
async def daily_look_promo_seen(user: CurrentUser, session: SessionDep) -> Response:
    """Полноэкранный анонс образа дня показан (D-125). Один раз за жизнь аккаунта.

    Шлёт КЛИЕНТ и только после того, как экран действительно появился, — ровно как у
    `POST /wardrobe/daily/revealed`. Ставить отметку на выдаче `/users/me` нельзя: профиль
    читается на каждом старте, и единственный за жизнь показ сгорал бы, ни разу не показавшись.
    Идемпотентен: повтор — no-op (см. `daily_look_service.mark_promo_seen`).
    """
    await daily_look_service.mark_promo_seen(session, user_id=user.id)
    await session.commit()
    return Response(status_code=204)


# ── D-0.36 / 08-ui-final §1.6: онбординг v2, подсказки, позиция ленты ───────────────────────


@router.post(
    "/users/me/onboarding/complete",
    response_model=UserRead,
    dependencies=[Depends(require_shop_enabled)],
)
async def onboarding_complete(
    user: CurrentUser, session: SessionDep, storage: StorageDep
) -> UserRead:
    """Единый онбординг пройден (D-0.29): `onboarding_version = 2`. Идемпотентен — повтор
    ничего не пишет. Возвращает свежий профиль, чтобы клиент одним ответом увидел
    `onboarding_required = false`.

    За тем же флагом, что `/shop/*` (QA 21.09, дефект 9): при выключенном Shop онбординга v2
    никто не видит (`onboarding_required` всегда false), и ручка, которая всё равно писала
    версию 2, сжигала единственный показ вне штатного флоу — после включения флага человек
    новый онбординг уже не увидел бы."""
    await onboarding_service.complete(session, user=user)
    await session.commit()
    return await _user_read(session, user, storage=storage)


@router.post("/users/me/hints/{hint}/seen", status_code=204, response_class=Response)
async def hint_seen(
    hint: onboarding_service.Hint, user: CurrentUser, session: SessionDep
) -> Response:
    """Разовая подсказка показана: `shop_switcher` (тултип переключателя лент при первом
    открытии Shop) или `free_disc` (тултип диска при первом входе в Даром). Как у
    `favorite-hint-seen`: в момент показа, идемпотентно."""
    await onboarding_service.mark_hint_seen(session, user_id=user.id, hint=hint)
    await session.commit()
    return Response(status_code=204)


@router.get("/users/me/feed-position", response_model=FeedPositionRead)
async def get_feed_position(user: CurrentUser) -> FeedPositionRead:
    """Позиция, нормализованная по мастер-флагу: при выключенном Shop — всегда `free`
    (см. `onboarding_service.visible_feed_position`)."""
    return FeedPositionRead.model_validate(
        {"position": onboarding_service.visible_feed_position(user)}
    )


@router.put("/users/me/feed-position", response_model=FeedPositionRead)
async def put_feed_position(
    body: FeedPositionIn, user: CurrentUser, session: SessionDep
) -> FeedPositionRead:
    """Серверная позиция ленты `main | kids | free` (D-0.3 / D-0.26). Пока Shop выключен,
    принимается только `free` (422 `shop_disabled`)."""
    await onboarding_service.set_feed_position(session, user=user, position=body.position)
    await session.commit()
    return FeedPositionRead(position=body.position)


@router.post("/users/me/tryon-consent", response_model=UserRead)
async def submit_tryon_consent(
    body: TryOnConsentIn,
    user: CurrentUser,
    sm: SessionmakerDep,
    storage: StorageDep,
    redis: RedisDep,
) -> UserRead:
    """Point-of-use Цель 5 consent for virtual try-on (B-13/D-37). The user grants it when they
    first tap «Примерить» (body photo → foreign provider = sensitive trans-border). Appends an
    audit row + flips User.tryon_consent; afterwards POST /tryon is allowed."""
    await _consent_rate(redis, user.id)
    await auth_service.grant_tryon_consent(
        sm,
        user_id=user.id,
        platform=body.platform,
        doc_hash_pp=legal_service.document_hash("privacy"),
    )
    async with sm() as session:
        refreshed = await session.get(User, user.id)
        if refreshed is None:
            raise AppError("account_deleted", "Аккаунт недоступен.", 403)
        return await _user_read(session, refreshed, storage=storage)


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
        return await _user_read(session, refreshed, storage=storage)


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
    я одна» и текст о передаче владелец 22.10 убрал с экрана в политику; что на снимке один
    взрослый человек, по-прежнему проверяет `body_check` перед отправкой."""
    if body.granted:
        await _consent_rate(redis, user.id)
    revoked = await auth_service.set_mood_face_consent(
        sm,
        user_id=user.id,
        granted=body.granted,
        version=mood_consts.FACE_CONSENT_V,
        platform=body.platform,
        doc_hash_pp=legal_service.document_hash("privacy"),
    )
    if revoked:
        from app.services.mood import builds as mood_builds

        await mood_builds.queue_delete_requests(redis, revoked)
    async with sm() as session:
        refreshed = await session.get(User, user.id)
        if refreshed is None:
            raise AppError("account_deleted", "Аккаунт недоступен.", 403)
        return await _user_read(session, refreshed, storage=storage)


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
        return await _user_read(session, refreshed, storage=storage)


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
        tryon_photo=onboarding2_service.has_body_photo(user),
    )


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
        return await _user_read(session, refreshed, storage=storage)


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
    """Delete the account (ст.21, D-33). Soft-delete + immediate PD minimization (incl. avatar
    object + bio, B-04); phone pseudonymized by the 30d worker. 409 if party to a live deal."""
    await account_service.delete_account(sm, user_id=user.id, storage=storage)
    # Security 24.09 L-3: память шторки Shop и кэш профиля — после коммита удаления (409 выше
    # сюда не доходит), best-effort.
    await shop_profile.forget(redis, user.id)
    # Волна C: мета отданных страниц (серверный лог выдачи) — тоже сразу, не по TTL.
    await feed_log.forget(redis, user.id, feed_log.ALL_STREAMS)
    await feed_deck.forget(redis, user.id)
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
