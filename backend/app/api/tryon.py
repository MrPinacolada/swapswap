"""Virtual try-on endpoint (B-13/D-37).

Цель 5 consent + per-user LIFETIME free-quota gated (D-57). The body photo is EXIF-stripped, resized
(RF-resident), recorded in RF storage FIRST (ст.18 ч.5), sent to the foreign provider, then
DELETED right after the result is fetched (delete-after-fetch — we never retain the raw body shot).
"""

from __future__ import annotations

import contextlib
import logging
import time
from typing import Annotated

from fastapi import APIRouter, File, Form, UploadFile
from sqlalchemy import update

from app.api.deps import ActiveUser, SessionDep, StorageDep
from app.core.config import get_settings
from app.core.errors import AppError
from app.models.category import Category
from app.models.enums import ItemStatus
from app.models.item import Item
from app.models.user import User
from app.schemas.tryon import TryOnOut
from app.services import analytics
from app.services import tryon as tryon_service
from app.services.images import process_image, read_upload_capped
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
    # D-57: бесплатные примерки — ЕДИНЫЙ lifetime-лимит (owner: «нельзя скидывать на новые
    # сутки»), env TRYON_FREE_LIFETIME; счётчик в users.tryon_used (БД, переживает рестарты
    # Valkey). Проверка ДО платного вызова. Поглотится ledger'ом TryonCredit (D-55 PR-B1).
    if user.tryon_used >= _settings.tryon_free_lifetime:
        raise AppError("tryon_quota_exceeded", "Бесплатные примерки закончились.", 429)

    item = await session.get(Item, item_id)
    if item is None or item.status != ItemStatus.ACTIVE or not item.photos:
        raise AppError("item_unavailable", "Эту вещь уже нельзя примерить.", 404)
    category = await session.get(Category, item.category_id)
    # D-57: серверное зеркало мобильного canTryOnGroup — детское/обувь/сумки/аксессуары/домашнее
    # не примеряются; клиентский гейт обходится прямым POST, поэтому проверяем и тут.
    if category is None or category.group_key not in tryon_service.TRYON_FIT_GROUPS:
        raise AppError("tryon_not_available", "Эту вещь нельзя примерить виртуально.", 422)

    raw = await read_upload_capped(file, _settings.max_photo_bytes)
    if len(raw) > _settings.max_photo_bytes:
        raise AppError("photo_too_large", "Фото слишком большое. Выбери меньше.", 422)
    # EXIF/GPS-strip + resize, RF-resident, BEFORE any foreign call (152-ФЗ hygiene).
    body_data, body_ct, body_ext = process_image(raw, _settings.image_max_dimension)

    # ст.18 ч.5: record the body photo in RF storage FIRST, then call abroad.
    body_key = storage_key(body_ext, "tryon-src")
    await storage.put(body_key, body_data, body_ct)

    garment_key = _best_garment_key(item)
    garment_bytes = await storage.get(garment_key)
    garment_mime = "image/png" if garment_key.lower().endswith(".png") else "image/jpeg"

    provider = tryon_service.make_tryon_provider(_settings)
    _log.info("tryon start user=%s item=%s", user.id, item.id)  # bug #3: путь был безлоговым
    # D-60: adoption-телеметрия примерки. started коммитится ДО платного вызова (упавший провайдер
    # не откатит попытку из статистики); props только counts/duration/error_code — НИКОГДА не
    # ключ/URL фото (legal-gate: try-on живёт в приватном бакете, аналитика не побочный канал).
    analytics.emit(session, "tryon_started", item_id=item.id)
    await session.commit()
    started = time.monotonic()
    try:
        result = await provider.run(
            garment=garment_bytes,
            model=body_data,
            category=tryon_service.fashn_category(category.group_key if category else None),
            garment_mime=garment_mime,
            model_mime=body_ct,
        )
    except Exception as exc:
        error_code = exc.error if isinstance(exc, AppError) else type(exc).__name__
        analytics.emit(session, "tryon_failed", item_id=item.id, props={"error_code": error_code})
        await session.commit()
        raise
    finally:
        # delete-after-fetch: the raw body shot is never retained past the single call (D-37).
        with contextlib.suppress(Exception):
            await storage.delete(body_key)
    duration = time.monotonic() - started
    _log.info("tryon ok user=%s item=%s %.1fs", user.id, item.id, duration)
    analytics.emit(
        session, "tryon_succeeded", item_id=item.id, props={"duration_sec": round(duration, 1)}
    )

    result_ext, result_ct = _result_meta(result)
    result_key = storage_key(result_ext, "tryon")
    await storage.put(result_key, result, result_ct)
    # Инкремент ПОСЛЕ успеха (фейл провайдера не тратит примерку); атомарный UPDATE — гонка двух
    # параллельных запросов в худшем случае дарит одну лишнюю бесплатную (примет ledger D-55).
    used_after = user.tryon_used + 1  # читаем ДО commit: expire_on_commit перечитал бы новое
    await session.execute(
        update(User).where(User.id == user.id).values(tryon_used=User.tryon_used + 1)
    )
    await session.commit()
    remaining = max(0, _settings.tryon_free_lifetime - used_after)
    # Wire-имя remaining_today сохранено для совместимости со старыми APK; семантика — lifetime.
    return TryOnOut(result_url=storage.url(result_key), remaining_today=remaining)
