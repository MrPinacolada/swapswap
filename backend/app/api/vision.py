"""D-67 photo auto-detect: stateless POST /vision/detect (one Claude Haiku vision call → group +
title). No DB/S3, no side effects. Prefills EMPTY category/title fields on the client (fill-only-
if-empty is client-owned). Fail-to-empty: bad/oversize/corrupt photo, no consent, kill-switch, or
any provider hiccup → 200 with null fields (visually identical to "feature off"). Only two paths
short-circuit with a non-200: auth (401) and the anti-abuse day quota (429).

Trans-border (152-ФЗ): the photo leaves РФ only after `trans_border_consent` — feed = Purpose 4
already covers it (same consent gates the item upload), wardrobe-OWN = the same flag. Without it we
make NO foreign call and return empty.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, File, Form, UploadFile

from app.api.deps import CurrentUser, RedisDep, VisionDetectDep
from app.core.config import get_settings
from app.core.errors import AppError
from app.core.ratelimit import enforce_vision_detect_quota
from app.schemas.vision import VisionDetectRead
from app.services.images import InvalidImage, process_image

router = APIRouter(prefix="/vision", tags=["vision"])

_settings = get_settings()
_FLOWS = {"feed", "wardrobe"}
_EMPTY = VisionDetectRead()  # frozen-ish default; returned on every fail-to-empty branch


@router.post("/detect", response_model=VisionDetectRead)
async def detect(
    user: CurrentUser,
    redis: RedisDep,
    provider: VisionDetectDep,
    photo: Annotated[UploadFile, File()],
    flow: Annotated[str, Form()],
) -> VisionDetectRead:
    if flow not in _FLOWS:  # contract violation — the only shape error we surface
        raise AppError("invalid_flow", "Неизвестный сценарий.", 422)
    # No trans-border consent → the photo must not leave РФ. Same flag for both flows (feed's
    # Purpose 4 IS trans_border_consent). Empty, no call, no quota spent.
    if not user.trans_border_consent:
        return _EMPTY

    raw = await photo.read()
    if not raw or len(raw) > _settings.max_photo_bytes:
        return _EMPTY  # nothing / oversize → don't process, just leave the fields blank

    try:
        # process_image strips EXIF/GPS + resizes before the byte ever leaves РФ
        data, mime, _ext = process_image(raw, _settings.image_max_dimension)
    except InvalidImage:
        return _EMPTY  # unreadable photo → manual entry, no wasted call/quota

    # Count the paid Haiku call only now that we're actually going to make one (429 on the day cap).
    await enforce_vision_detect_quota(redis, _settings, user_id=user.id)
    result = await provider.detect(image=data, mime=mime)
    return VisionDetectRead(group_key=result.group_key, title=result.title)
