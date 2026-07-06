"""User self endpoints: read profile + partial profile update (district / name / bio, B-04) +
avatar upload/delete (B-04) + post-login 152-ФЗ consent (B-08) + delete account."""

from __future__ import annotations

import contextlib
from typing import Annotated

from fastapi import APIRouter, File, Response, UploadFile

from app.api.deps import CurrentUser, SessionDep, SessionmakerDep, StorageDep
from app.core.config import get_settings
from app.core.errors import AppError
from app.models.user import User
from app.schemas.user import ConsentIn, TryOnConsentIn, UserRead, UserUpdate
from app.services import account_service, auth_service, legal_service, rating_service
from app.services.auth_service import ConsentCapture
from app.services.geo import SUPPORTED_CITIES, resolve_city
from app.services.images import process_image
from app.services.storage import StorageProvider, storage_key

router = APIRouter(tags=["users"])
_settings = get_settings()


def _user_read(user: User, *, storage: StorageProvider, deals_done: int) -> UserRead:
    """UserRead + the computed consent gate (B-08) + B-04 profile fields. avatar_url is presigned
    (the column stores an opaque storage key); deals_done is the COMPLETED-deal count for the
    rating. consent_required = no consent on file OR a stale version."""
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
async def me(user: CurrentUser, session: SessionDep, storage: StorageDep) -> UserRead:
    deals_done = await rating_service.count_completed_deals(session, user_id=user.id)
    return _user_read(user, storage=storage, deals_done=deals_done)


@router.patch("/users/me", response_model=UserRead)
async def update_me(
    body: UserUpdate, user: CurrentUser, session: SessionDep, storage: StorageDep
) -> UserRead:
    """Partial update (B-04): only the fields actually sent change (`model_fields_set`)."""
    fields = body.model_fields_set

    if "district" in fields:
        # Manual geo-fallback is city-level (D-17), server-validated (no arbitrary self-assignment).
        if body.district not in SUPPORTED_CITIES:
            raise AppError("invalid_city", "Этот город пока не поддерживается.", 422)
        user.district = body.district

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
    if "bio" in fields:
        cleaned_bio = (body.bio or "").strip()
        user.bio = cleaned_bio or None

    await session.commit()  # `user` shares the request session (FastAPI dependency cache)
    deals_done = await rating_service.count_completed_deals(session, user_id=user.id)
    return _user_read(user, storage=storage, deals_done=deals_done)


@router.post("/users/me/avatar", response_model=UserRead)
async def upload_avatar(
    user: CurrentUser,
    session: SessionDep,
    storage: StorageDep,
    file: Annotated[UploadFile, File()],
) -> UserRead:
    """Set the profile photo (B-04). EXIF/GPS-strip + resize run here (RF-resident); the avatar is
    NEVER sent to the foreign moderation provider (legal: avatar = ordinary PD, not biometric)."""
    raw = await file.read()
    if len(raw) > _settings.avatar_max_bytes:
        raise AppError("photo_too_large", "Фото слишком большое. Выбери меньше.", 422)
    data, content_type, ext = process_image(raw, _settings.avatar_max_dimension)
    old = user.avatar_url
    key = storage_key(ext, "avatars")
    await storage.put(key, data, content_type)
    user.avatar_url = key
    await session.commit()
    if old and not old.startswith("http"):  # purge the replaced object (best-effort)
        with contextlib.suppress(Exception):
            await storage.delete(old)
    deals_done = await rating_service.count_completed_deals(session, user_id=user.id)
    return _user_read(user, storage=storage, deals_done=deals_done)


@router.delete("/users/me/avatar", response_model=UserRead)
async def delete_avatar(
    user: CurrentUser, session: SessionDep, storage: StorageDep
) -> UserRead:
    """Remove the profile photo (B-04) → back to the initials fallback."""
    old = user.avatar_url
    user.avatar_url = None
    await session.commit()
    if old and not old.startswith("http"):
        with contextlib.suppress(Exception):
            await storage.delete(old)
    deals_done = await rating_service.count_completed_deals(session, user_id=user.id)
    return _user_read(user, storage=storage, deals_done=deals_done)


@router.post("/users/me/consent", response_model=UserRead)
async def submit_consent(
    body: ConsentIn, user: CurrentUser, sm: SessionmakerDep, storage: StorageDep
) -> UserRead:
    """Post-login 152-ФЗ consent capture (B-08, D-28). Append-only audit row + refreshed snapshot;
    on success consent_required becomes false and the mobile ConsentGate clears. Re-submittable
    (e.g. granting geo later) — each call appends an audit row and re-stamps the snapshot."""
    capture = _validate_consent(body)
    await auth_service.submit_consent(sm, user_id=user.id, capture=capture)
    async with sm() as session:
        refreshed = await session.get(User, user.id)
        if refreshed is None:  # authed user vanished mid-request → treat as gone
            raise AppError("account_deleted", "Аккаунт недоступен.", 403)
        deals_done = await rating_service.count_completed_deals(session, user_id=user.id)
        return _user_read(refreshed, storage=storage, deals_done=deals_done)


@router.post("/users/me/tryon-consent", response_model=UserRead)
async def submit_tryon_consent(
    body: TryOnConsentIn, user: CurrentUser, sm: SessionmakerDep, storage: StorageDep
) -> UserRead:
    """Point-of-use Цель 5 consent for virtual try-on (B-13/D-37). The user grants it when they
    first tap «Примерить» (body photo → foreign provider = sensitive trans-border). Appends an
    audit row + flips User.tryon_consent; afterwards POST /tryon is allowed."""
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
        deals_done = await rating_service.count_completed_deals(session, user_id=user.id)
        return _user_read(refreshed, storage=storage, deals_done=deals_done)


@router.delete("/users/me", status_code=204, response_class=Response)
async def delete_me(user: CurrentUser, sm: SessionmakerDep, storage: StorageDep) -> Response:
    """Delete the account (ст.21, D-33). Soft-delete + immediate PD minimization (incl. avatar
    object + bio, B-04); phone pseudonymized by the 30d worker. 409 if party to a live deal."""
    await account_service.delete_account(sm, user_id=user.id, storage=storage)
    return Response(status_code=204)
