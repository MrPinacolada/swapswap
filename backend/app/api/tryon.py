"""Virtual try-on endpoint (B-13/D-37).

Цель 5 consent + per-user daily cost-guard gated. The body photo is EXIF/GPS-stripped + resized
(RF-resident), recorded in RF storage FIRST (ст.18 ч.5), sent to the foreign provider, then
DELETED right after the result is fetched (delete-after-fetch — we never retain the raw body shot).
"""

from __future__ import annotations

import contextlib
import logging
import time
from typing import Annotated

from fastapi import APIRouter, File, Form, UploadFile

from app.api.deps import ActiveUser, RedisDep, SessionDep, StorageDep
from app.core import ratelimit
from app.core.config import get_settings
from app.core.errors import AppError
from app.models.category import Category
from app.models.enums import ItemStatus
from app.models.item import Item
from app.schemas.tryon import TryOnOut
from app.services import tryon as tryon_service
from app.services.images import process_image
from app.services.storage import storage_key

router = APIRouter(tags=["tryon"])
_settings = get_settings()

_log = logging.getLogger("swap.tryon")

_PNG_MAGIC = b"\x89PNG\r\n\x1a\n"


def _best_garment_key(item: Item) -> str:
    """Pick the garment photo: the neuro-suggested best try-on frame if it was captured
    (moderation_meta.best_tryon_photo_index, B-05), else the first photo."""
    meta = item.moderation_meta or {}
    idx = meta.get("best_tryon_photo_index")
    if isinstance(idx, int) and 0 <= idx < len(item.photos):
        return item.photos[idx]
    return item.photos[0]


def _result_meta(data: bytes) -> tuple[str, str]:
    """Sniff the synthesized result format (it's machine-generated, no user EXIF to strip)."""
    if data[:8] == _PNG_MAGIC:
        return "png", "image/png"
    return "jpg", "image/jpeg"


@router.post("/tryon", response_model=TryOnOut)
async def run_tryon(
    user: ActiveUser,
    session: SessionDep,
    storage: StorageDep,
    redis: RedisDep,
    item_id: Annotated[int, Form()],
    file: Annotated[UploadFile, File()],
) -> TryOnOut:
    """Composite the item's garment onto the user's body photo. Synchronous (submit + poll the
    provider) — fine at alpha volume; an ARQ + WS variant is the follow-up if latency bites."""
    # D-46 (owner override): try-on rides the SAME trans-border consent taken at entry (Цель 4 /
    # neuro-moderation), not a separate point-of-use grant — «не плодить запросы consent». The body
    # photo is still EXIF-stripped, RF-first, delete-after-fetch below; this 403 stays the source of
    # truth. (`tryon_consent`/grant_tryon_consent are retained but no longer the gate.)
    if not user.trans_border_consent:
        raise AppError(
            "trans_border_consent_required",
            "Чтобы примерить вещь, включи согласие на обработку фото за рубежом.",
            403,
        )
    # Cost-guard BEFORE the paid call — a rejected request never spends a fashn credit (D-37).
    await ratelimit.check_tryon_quota(redis, _settings, user_id=user.id)

    item = await session.get(Item, item_id)
    if item is None or item.status != ItemStatus.ACTIVE or not item.photos:
        raise AppError("item_unavailable", "Эту вещь уже нельзя примерить.", 404)

    raw = await file.read()
    if len(raw) > _settings.max_photo_bytes:
        raise AppError("photo_too_large", "Фото слишком большое. Выбери меньше.", 422)
    # EXIF/GPS-strip + resize, RF-resident, BEFORE any foreign call (152-ФЗ hygiene).
    body_data, body_ct, body_ext = process_image(raw, _settings.image_max_dimension)

    # ст.18 ч.5: record the body photo in RF storage FIRST, then call abroad.
    body_key = storage_key(body_ext, "tryon-src")
    await storage.put(body_key, body_data, body_ct)

    category = await session.get(Category, item.category_id)
    garment_key = _best_garment_key(item)
    garment_bytes = await storage.get(garment_key)
    garment_mime = "image/png" if garment_key.lower().endswith(".png") else "image/jpeg"

    provider = tryon_service.make_tryon_provider(_settings)
    _log.info("tryon start user=%s item=%s", user.id, item.id)  # bug #3: путь был безлоговым
    started = time.monotonic()
    try:
        result = await provider.run(
            garment=garment_bytes,
            model=body_data,
            category=tryon_service.fashn_category(category.group_key if category else None),
            garment_mime=garment_mime,
            model_mime=body_ct,
        )
    finally:
        # delete-after-fetch: the raw body shot is never retained past the single call (D-37).
        with contextlib.suppress(Exception):
            await storage.delete(body_key)
    _log.info("tryon ok user=%s item=%s %.1fs", user.id, item.id, time.monotonic() - started)

    result_ext, result_ct = _result_meta(result)
    result_key = storage_key(result_ext, "tryon")
    await storage.put(result_key, result, result_ct)
    used = await ratelimit.record_tryon(redis, user_id=user.id)
    remaining = max(0, _settings.tryon_max_per_user_per_day - used)
    return TryOnOut(result_url=storage.url(result_key), remaining_today=remaining)
