"""Virtual try-on endpoint (B-13/D-37).

Цель 5 consent + per-user LIFETIME free-quota gated (D-57). The body photo is EXIF-stripped, resized
(RF-resident), recorded in RF storage FIRST (ст.18 ч.5), sent to the foreign provider, then
DELETED right after the result is fetched (delete-after-fetch — we never retain the raw body shot).
"""

from __future__ import annotations

import contextlib
import logging
import time
import uuid
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, File, Form, UploadFile
from sqlalchemy import select

from app.api.deps import (
    ActiveUser,
    CurrentUser,
    RedisDep,
    SessionDep,
    SessionmakerDep,
    StorageDep,
)
from app.core.config import get_settings
from app.core.errors import AppError
from app.models.category import Category
from app.models.enums import ItemStatus
from app.models.feature_usage import FeatureUsage
from app.models.item import Item
from app.models.tryon_result import TryOnResult
from app.schemas.tryon import TryOnOut, TryOnResultOut
from app.services import analytics, billing_service, tg_bot_service
from app.services import tryon as tryon_service
from app.services.images import process_image_async, read_upload_capped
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


def _day_cap_key(user_id: int) -> str:
    return f"tryon:day:{user_id}:{datetime.now(UTC).strftime('%Y%m%d')}"


@router.post("/tryon", response_model=TryOnOut)
async def run_tryon(
    user: ActiveUser,
    session: SessionDep,
    sm: SessionmakerDep,
    redis: RedisDep,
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
    # D-55: баланс-гейт (ledger TryonCredit поглотил lifetime-счётчик D-57). Ранний read-only
    # чек — не гоняем фото через resize/S3 при пустом балансе; настоящая защита от гонки —
    # overdraft-reject в spend() ниже. При нуле: бот (если привязан) шлёт «продающее»
    # событие №1 (≤1/сутки — единственное такое сообщение, ФЗ-38-рамка D-55 §6).
    if await billing_service.get_balance(sm, _settings, user.id) <= 0:
        tg_linked = await tg_bot_service.notify_no_credits(sm, redis, _settings, user.id)
        analytics.emit(session, "tryon_no_credits", props={"tg_linked": tg_linked})
        await session.commit()
        # D-138 (draft): `user_id` → строка «упёрлись в лимит» (tryon_feed) из обработчика ошибок.
        raise billing_service.NoCredits(user_id=user.id)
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
    body_data, body_ct, body_ext = await process_image_async(raw, _settings.image_max_dimension)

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
    # D-55: дневной анти-абьюз кап ПОВЕРХ кредитов (ворованная карта/скрипт; платящий не должен
    # упираться). Valkey day-bucket, атомарное создание с TTL до инкремента (QS-L16-паттерн).
    # Стоит ВПЛОТНУЮ к списанию (аудит 2.10 + ревью D-76): всё, что раньше — валидации, ресайз,
    # заливка фото тела — может отказать, и слот сгорал бы, ничего не отдав взамен. Дальше
    # каждая ветка отказа компенсируется вместе со списанием.
    day_key = _day_cap_key(user.id)
    await redis.set(day_key, 0, ex=2 * 86400, nx=True)
    if int(await redis.incr(day_key)) > _settings.tryon_daily_cap:
        with contextlib.suppress(Exception):
            await storage.delete(body_key)  # фото тела не переживает отказ (ст.18 ч.5)
        raise AppError("tryon_quota_exceeded", "Слишком много примерок за день.", 429)
    # SPEND −1 в БЫСТРОЙ транзакции ДО вызова провайдера (лок — миллисекунды, не HTTP).
    # Гонка двух параллельных примерок при балансе 1 → вторая ловит overdraft-reject (402).
    request_key = uuid.uuid4().hex
    balance_after = await billing_service.spend(sm, _settings, user.id, request_key)
    started = time.monotonic()
    # Значения, нужные ПОСЛЕ возможного rollback: после отката обращение к ORM-атрибуту тянет
    # ленивую загрузку, а в async-сессии это MissingGreenlet — и лог отказа терялся (ревью D-76).
    tryon_item_id = item.id
    # Аудит 2.3: компенсируется ВЕСЬ путь после списания, а не только вызов провайдера. Раньше
    # падение на заливке результата в S3 (или отмена задачи) оставляло минус одну оплаченную
    # примерку без картинки — прямое нарушение п. 2.7 и 2.9 оферты. BaseException, а не
    # Exception: CancelledError наследуется от BaseException и уносил списание молча.
    try:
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

        duration = time.monotonic() - started
        _log.info("tryon ok user=%s item=%s %.1fs", user.id, item.id, duration)
        result_ext, result_ct = _result_meta(result)
        result_key = storage_key(result_ext, "tryon")
        await storage.put(result_key, result, result_ct)
        # Аудит 2.4: ключ результата живёт в БД, а не только в presigned-ссылке ответа. Ответ
        # мог не доехать, ссылка протухает, экран закрывается — единица при этом списана, и без
        # строки в БД восстанавливать было нечего (оферта п. 2.8/2.9: результат доступен «в
        # учётной записи»).
        saved = TryOnResult(user_id=user.id, item_id=tryon_item_id, result_key=result_key)
        session.add(saved)
        await session.flush()
        # D-138: журнал расхода рядом с результатом (ревью 14 W-4): `tryon_results` уходят
        # CASCADE'ом вместе с аккаунтом, а вызов fashn уже оплачен — сетка «Фичи» после
        # `USAGE_SINCE` считает примерки из ленты по этой строке.
        session.add(FeatureUsage(feature="tryon_feed", user_id=user.id, calls=1, ref_id=saved.id))
        analytics.emit(
            session,
            "tryon_succeeded",
            item_id=tryon_item_id,
            props={"duration_sec": round(duration, 1)},
        )
        analytics.emit(session, "tryon_spend", props={"balance_after": balance_after})
        await session.commit()
        # id читаем ЗДЕСЬ, внутри try: после commit'а атрибут уже в объекте (expire_on_commit
        # выключен), а любое исключение на этой строке ещё компенсируется.
        result_id = saved.id
    except BaseException as exc:
        await billing_service.revert_spend(sm, user.id, request_key)
        with contextlib.suppress(Exception):
            await redis.decr(day_key)
        error_code = exc.error if isinstance(exc, AppError) else type(exc).__name__
        with contextlib.suppress(Exception):
            # Сессия могла остаться в сломанном состоянии от упавшего commit — сначала откат.
            await session.rollback()
            analytics.emit(
                session, "tryon_failed", item_id=tryon_item_id, props={"error_code": error_code}
            )
            await session.commit()
        raise
    return TryOnOut(
        result_id=result_id,
        result_url=storage.url(result_key),
        remaining_today=balance_after,
    )


@router.get("/tryon/results", response_model=list[TryOnResultOut])
async def list_tryon_results(
    user: CurrentUser,
    session: SessionDep,
    storage: StorageDep,
    limit: int = 20,
) -> list[TryOnResultOut]:
    """Мои сохранённые примерки, свежими ссылками (аудит 2.4).

    Presign живёт минуты, поэтому единственный способ вернуться к оплаченному результату —
    выпустить ссылку заново по стабильному id. Чужие результаты недостижимы: выборка всегда
    ограничена своим user_id, id в запрос не принимается.
    """
    limit = min(max(limit, 1), 50)
    rows = (
        (
            await session.execute(
                select(TryOnResult)
                .where(TryOnResult.user_id == user.id)
                .order_by(TryOnResult.created_at.desc())
                .limit(limit)
            )
        )
        .scalars()
        .all()
    )
    return [
        TryOnResultOut(
            id=row.id,
            item_id=row.item_id,
            result_url=storage.url(row.result_key),
            created_at=row.created_at,
        )
        for row in rows
    ]
