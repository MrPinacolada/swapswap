"""D-67 photo auto-detect: stateless POST /vision/detect — one Claude Haiku vision call →
{group_key, title, warmth}. No DB/S3, no side effects. Prefills EMPTY fields on the client
(fill-only-if-empty is client-owned). Fail-to-empty: bad/oversize/corrupt photo, no consent,
kill-switch, or any provider hiccup → 200 with null fields (visually identical to "feature off").
Only two paths short-circuit with a non-200: auth (401) and the anti-abuse day quota (429).

Trans-border (152-ФЗ): the photo leaves РФ only after `trans_border_consent` — feed = Purpose 4
already covers it (same consent gates the item upload), wardrobe-OWN = the same flag. Without it we
make NO foreign call and return empty.
"""

from __future__ import annotations

import contextlib
import logging
from typing import Annotated

from fastapi import APIRouter, File, Form, UploadFile

from app.api.deps import ActiveUser, RedisDep, SessionDep, VisionDetectDep
from app.core.config import get_settings
from app.core.errors import AppError
from app.core.ratelimit import enforce_vision_detect_quota
from app.models.feature_usage import FeatureUsage
from app.schemas.vision import VisionDetectRead
from app.services import analytics, consent_gate, wardrobe_service
from app.services.images import InvalidImage, process_image_async, read_upload_capped

router = APIRouter(prefix="/vision", tags=["vision"])

_settings = get_settings()
_log = logging.getLogger("swap.vision")
_FLOWS = {"feed", "wardrobe"}
_EMPTY = VisionDetectRead()  # frozen-ish default; returned on every fail-to-empty branch


@router.post("/detect", response_model=VisionDetectRead)
async def detect(
    # ActiveUser, не CurrentUser (security review 2026-08-19, M-7): драйвит платный Haiku-вызов
    # (см. items.py — тот же контур уже закрыт от временно забаненных для похожих действий).
    user: ActiveUser,
    redis: RedisDep,
    session: SessionDep,
    provider: VisionDetectDep,
    photo: Annotated[UploadFile, File()],
    flow: Annotated[str, Form()],
    category_hint: Annotated[str | None, Form()] = None,
) -> VisionDetectRead:
    if flow not in _FLOWS:  # contract violation — the only shape error we surface
        raise AppError("invalid_flow", "Неизвестный сценарий.", 422)
    # No trans-border consent → the photo must not leave РФ. Same flag for both flows (feed's
    # Purpose 4 IS trans_border_consent). Empty, no call, no quota spent.
    if not consent_gate.foreign_allowed(user, "vision"):  # волна 0 (§3.7): одно правило
        return _EMPTY

    # read_upload_capped, не голый photo.read() (security review 2026-08-19, M-6): без потолка
    # вся флотилия оверсайз-загрузок материализовалась в память ДО этой проверки — тот самый
    # паттерн, который эта функция и была написана закрыть, но сюда её не подключили.
    raw = await read_upload_capped(photo, _settings.max_photo_bytes)
    if not raw or len(raw) > _settings.max_photo_bytes:
        return _EMPTY  # nothing / oversize → don't process, just leave the fields blank

    try:
        # process_image strips EXIF/GPS + resizes before the byte ever leaves РФ
        data, mime, _ext = await process_image_async(raw, _settings.image_max_dimension)
    except InvalidImage:
        return _EMPTY  # unreadable photo → manual entry, no wasted call/quota

    # D-94: кастомные «полки» юзера уходят в промпт (wardrobe-флоу) — Haiku может сматчить вещь
    # на одну из них. Имена в БД уже прошли whitelist-нормализацию; хинт нормализуем той же
    # функцией (это тоже юзер-текст в промпте).
    # D-66: при выключенном WARDROBE_ENABLED шкафа для клиента нет, а wardrobe-флоу детекта всё
    # равно жёг платный вызов Haiku и дневную квоту ради фичи, которая отвечает 404. Отдаём
    # документированный fail-to-empty, как при отсутствии трансграничного согласия, а не 4xx:
    # контракт ручки — «поля могли не заполниться», и клиент это уже умеет.
    if flow == "wardrobe" and not _settings.wardrobe_enabled:
        return _EMPTY
    custom: list[tuple[int, str]] = []
    if flow == "wardrobe" and _settings.wardrobe_enabled:
        cats = await wardrobe_service.list_custom_categories(session, user_id=user.id)
        custom = [(c.id, c.name) for c in cats]
    hint = wardrobe_service.normalize_custom_name(category_hint) or None if category_hint else None

    # Count the paid Haiku call only now that we're actually going to make one (429 on the day cap).
    await enforce_vision_detect_quota(redis, _settings, user_id=user.id)
    # D-138 (draft): учёт платного вызова — после квоты и ДО провайдера (считаем допущенные, как
    # и квота). Событие без session_id (такие живут вечно — источник помесячной сетки «Фичи») +
    # строка журнала с человеком. Ручка до этого в БД не писала; сбой коммита распознавание
    # ронять не должен (06 §7.9) — деньги за вызов всё равно уйдут, лучше недосчёт, чем отказ.
    try:
        analytics.emit(session, "vision_detect")
        session.add(FeatureUsage(feature="vision_detect", user_id=user.id))
        await session.commit()
    except Exception:  # noqa: BLE001 — учёт не имеет права ломать распознавание
        _log.exception("vision_detect: учёт вызова не записан user=%s", user.id)
        with contextlib.suppress(Exception):
            await session.rollback()
    result = await provider.detect(
        image=data, mime=mime, custom_categories=custom, category_hint=hint
    )
    return VisionDetectRead(
        group_key=result.group_key,
        title=result.title,
        custom_category_id=result.custom_category_id,
        warmth=result.warmth,
        category_key=result.category_key,
        # §12.2: блок уже провалидирован провайдером (parse_visual_attrs) — наружу как есть.
        visual_attrs=result.visual_attrs,
    )
