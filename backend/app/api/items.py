"""Items + feed. Thin router; logic in services. Upload is multipart (files + form
fields). Static paths (/feed, /mine) are declared before /{item_id}."""

from __future__ import annotations

import logging
from typing import Annotated, Any

from fastapi import APIRouter, Depends, File, Form, Query, Request, Response, UploadFile
from redis.asyncio import Redis
from sqlalchemy import exists, func, select, tuple_
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.api.deps import (
    ActiveUser,
    BearerToken,
    CurrentUser,
    EnqueueDep,
    RedisDep,
    RemoderateDep,
    SessionDep,
    SessionmakerDep,
    StorageDep,
    require_darom_enabled,
)
from app.core.config import get_settings
from app.core.errors import AppError
from app.core.ratelimit import (
    RateLimited,
    client_ip,
    enforce_feed_read,
    enforce_report_quota,
    enforce_request,
    enforce_upload_quota,
)
from app.models.category import Category
from app.models.enums import DealStatus, ItemCondition, ItemSize, ItemStatus
from app.models.favorite import Favorite
from app.models.item import Item
from app.models.swipe_left import SwipeLeft
from app.models.user import User
from app.models.wardrobe_item import WardrobeItem
from app.schemas.deal import DealRead
from app.schemas.item import FeedItemRead, ItemGeoIn, ItemPriceIn, ItemRead
from app.services import (
    account_service,
    analytics,
    deal_service,
    feed_deck,
    feed_log,
    feed_ranking,
    item_service,
    ops_notify,
    push_service,
    swipe_service,
    user_block_service,
    wardrobe_service,
)
from app.services.geo import distance_bucket, feed_districts, obfuscate_point, resolve_city
from app.services.images import read_upload_capped
from app.services.moderation import PHOTO_ISSUES, sanitize_item_label
from app.services.pricing import MIN_PRICE_POINTS
from app.services.storage import StorageProvider, is_missing_object
from app.ws.manager import manager

# SWAP 2.0 (волна 0, §1.1): весь роутер — линия Даром, `DAROM_ENABLED=false` → 404.
router = APIRouter(prefix="/items", tags=["items"], dependencies=[Depends(require_darom_enabled)])
_settings = get_settings()
_log = logging.getLogger("swap.items")

# QS-L10 (B-65): hard ceiling on repeated feed-filter query values (category_ids/groups/…).
_MAX_FILTER_VALUES = 50
# Курсор решения (волна E): клиент оставляет на экране две карточки; запас — на гонку свайпа.
_MAX_KEEP = 4


# QS-H2 (B-65): per-user set of page-1 explore ids already served this session. Хелпер живёт в
# swipe_service (bug #4: reclaim делает SREM из того же set'а — общая точка вместо api→api).
_explore_shown_key = swipe_service.explore_shown_key


def _client_ip(request: Request) -> str:
    # QS-M1: proxy-aware — reads a trusted X-Forwarded-For when trust_proxy_headers is set.
    return client_ip(request, _settings)


async def _fanout_withdrawn(
    receivers: tuple[int, ...], favoriters: tuple[int, ...], item_id: int, sm: SessionmakerDep
) -> None:
    """Разослать снятие вещи. Две РАЗНЫЕ аудитории и два разных смысла: у получателя развалилась
    сделка, у избранщика просто пропала карточка из «Сохранённых». `item:available` слать нельзя —
    вещь не вернулась в ленту, её больше нет.

    Пуш — ТОЛЬКО получателям живых сделок (D-129 A5). Избранщикам не пушим сознательно: у них
    ничего не разваливалось, карточка просто исчезла из сохранённых, и уведомление об этом —
    шум, который учит глушить всю категорию.

    `entity_id=0` («сущности нет»), потому что каскад снятия работает по ВЕЩИ и id сделки сюда
    не доезжает — ровно как и WS-событие рядом. Клиент по нулю ведёт в список сделок. `dedup` по
    item_id обязателен: без него два снятия разных вещей за сутки схлопнулись бы в один пуш."""
    for uid in receivers:
        await manager.send_to_user(uid, {"type": "deal:cancelled", "item_id": item_id})
    for uid in favoriters:
        await manager.send_to_user(uid, {"type": "item:withdrawn", "item_id": item_id})
    if receivers:
        await push_service.notify(
            sm,
            user_ids=list(receivers),
            event_type="deal:cancelled",
            entity_id=0,
            dedup=f"item:{item_id}",
        )


def _to_read(item: Item, storage: StorageProvider) -> ItemRead:
    # B-53: surface the machine-readable reject reason + tap-chip labels + attempts-left so the
    # owner's card can branch (clarify chips on AMBIGUOUS_MULTIPLE) — clients never see raw meta.
    meta = item.moderation_meta or {}
    clarify: list[str] = []
    issues: list[str] = []
    if item.status == ItemStatus.REJECTED:
        labels = (meta.get("multiple_items") or {}).get("labels")
        if isinstance(labels, list):
            clarify = [label for label in labels if isinstance(label, str)]
        # PR-4 (§4.7): per-tag shot hints for the PHOTO_UNCLEAR card. L-3 (security-gate):
        # re-filter against the PHOTO_ISSUES whitelist, not just str — meta is a merged dict
        # (a future CRM/moderator write must not reach the client raw).
        raw_issues = meta.get("photo_issues")
        if isinstance(raw_issues, list):
            issues = [i for i in raw_issues if isinstance(i, str) and i in PHOTO_ISSUES]
    # B-55: precise lat/lon NEVER serialized — only the obfuscated circle, and only for a real
    # pin. (ItemRead has no lat/lon fields at all; this is the single place a circle is exposed.)
    approx_lat = approx_lon = None
    approx_radius = None
    if item.geo_pinned and item.lat is not None and item.lon is not None:
        approx_lat, approx_lon, approx_radius = obfuscate_point(
            _settings.item_geo_secret, item.owner_id, item.lat, item.lon
        )
    return ItemRead.model_validate(item).model_copy(
        update={
            "photos": [storage.url(k) for k in item.photos],
            "rejected_reason_code": meta.get("reason_code"),
            "clarify_options": clarify,
            "suggested_group": meta.get("suggested_group"),  # D-44: category-mismatch recovery
            "suggested_category_key": meta.get("suggested_category_key"),  # PR-3: one-tap atomic
            "mismatch_kind": meta.get("mismatch_kind"),  # PR-2: card copy branches on it
            "photo_issues": issues,  # PR-4: per-tag «пересними» hints
            "resubmits_left": max(0, _settings.item_max_resubmits - item.resubmit_count),
            "has_precise_location": item.geo_pinned,
            "approx_lat": approx_lat,
            "approx_lon": approx_lon,
            "approx_radius_m": approx_radius,
        }
    )


async def _read_photos(photos: list[UploadFile]) -> list[bytes]:
    """Кадры формы. Пустой набор здесь — ошибка: единственный путь опубликовать вещь без своих
    файлов — это `wardrobe_item_id` (D-137), и он до сюда не доходит."""
    if not photos or len(photos) > _settings.max_photos:
        raise AppError("invalid_photos", f"Нужно от 1 до {_settings.max_photos} фото.", 422)
    raws: list[bytes] = []
    for upload in photos:
        raw = await read_upload_capped(upload, _settings.max_photo_bytes)
        if len(raw) > _settings.max_photo_bytes:
            raise AppError("photo_too_large", "Это фото слишком большое. Попробуй другое.", 422)
        raws.append(raw)
    return raws


async def _wardrobe_photo(wi: WardrobeItem, storage: StorageProvider) -> bytes:
    """D-137 FR-2: байты ОРИГИНАЛА вещи шкафа для публикации в ленту.

    `original_photo_key`, а НЕ `display_key`: при AUTO+DONE тот отдаёт ВЫРЕЗКУ (PNG с альфой), и в
    ленту уехала бы она — единственный BLOCK BA-гейта. Дальше байты идут ТЕМ ЖЕ путём, что
    мультипарт: `create_item` → `process_image_full_async` (ресайз, EXIF-strip, blurhash) →
    `storage.put` под `items/`. Повторный прогон безопасен: оригинал уже прошёл его при заведении
    вещи в шкаф, а ресайз идемпотентен по потолку `image_max_dimension`.

    Копирует СЕРВЕР, а не клиент, и это не оптимизация: `expo-file-system` не в зависимостях,
    RN-мультипарт принимает только локальный файл, а presigned-оригинала у клиента до D-137 не было
    вовсе. Приём обкатан в обратную сторону — `wardrobe_service.add_feed_item`.

    D-142: два исхода, а не один. Объекта НЕТ (подчищен ретеншном, битый ключ) — это состояние
    данных, честно просим перефотографировать, 422. Хранилище НЕДОСТУПНО (таймаут, 5xx) — это наш
    сбой: 503 и запись в лог. До этого оба случая отвечали одинаково, и человека просили чинить
    нашу поломку, а мониторинг видел 422 вместо инцидента.
    """
    try:
        return await storage.get(wi.original_photo_key)
    except Exception as exc:  # noqa: BLE001 — botocore ClientError / KeyError, разбираем ниже
        if is_missing_object(exc):
            raise AppError(
                "wardrobe_photo_unavailable",
                "Фото этой вещи не нашлось в шкафу. Добавь кадр вручную.",
                422,
            ) from exc
        _log.error("wardrobe photo read failed: %s", wi.original_photo_key, exc_info=True)
        raise AppError(
            "storage_unavailable",
            "Хранилище сейчас недоступно. Попробуй ещё раз через минуту.",
            503,
        ) from exc


def _validate_title(title: str) -> str:
    cleaned = title.strip()
    if not 1 <= len(cleaned) <= 60:
        raise AppError("invalid_title", "Название: от 1 до 60 символов.", 422)
    return cleaned


def _validate_description(description: str | None) -> str | None:
    if description is None:
        return None
    cleaned = description.strip()
    if len(cleaned) > 2000:  # storage-DoS guard (Sprint 2 security finding)
        raise AppError("description_too_long", "Описание: не больше 2000 символов.", 422)
    return cleaned or None


def _validate_condition_note(note: str | None) -> str | None:
    """B-05: optional «что стоит знать» about the condition. ≤80 (UX + minimization)."""
    if note is None:
        return None
    cleaned = note.strip()
    if len(cleaned) > 80:
        raise AppError("condition_note_too_long", "Заметка о состоянии: до 80 символов.", 422)
    return cleaned or None


def _require_trans_border_consent(user: User) -> None:
    """Upload/resubmit send the photo to a FOREIGN moderation provider (Gemini, ст.12). With-
    out trans-border consent (D-28/D-29) the photo must not leave РФ → 422 until granted."""
    if not user.trans_border_consent:
        raise AppError(
            "trans_border_consent_required",
            "Чтобы публиковать вещи, нужно согласие на проверку фото сервисом модерации.",
            422,
        )


def _require_profile_name(user: User, message: str) -> None:
    """Owner 2026-07-24: публикация и «Хочу забрать» — социальные действия, обе стороны видят
    имена (карточка отдающей, accept-карточка заявки). Безымянный профиль ломает доверие →
    403 с понятной копией; мобилка ловит код и ведёт в профиль."""
    if not (user.name or "").strip():
        raise AppError("profile_name_required", message, 403)


def _validate_pin(
    user: User, pin_lat: float | None, pin_lon: float | None
) -> tuple[float, float] | None:
    """B-55: an optional precise pickup pin. None → no pin (coords inherit from owner). Rules:
    both coords or neither; the point is PD (Цель 2б) → needs geo consent; and — reopening the
    Sprint-2 geo-tamper finding as a NARROW validated slit — the pin must resolve to the user's OWN
    city (no seeding another city's feed). The true point is stored privately; only its obfuscated
    circle is ever exposed."""
    if pin_lat is None and pin_lon is None:
        return None
    if pin_lat is None or pin_lon is None:
        raise AppError("geo_pin_incomplete", "Нужны обе координаты точки.", 422)
    if not (-90 <= pin_lat <= 90 and -180 <= pin_lon <= 180):
        raise AppError("invalid_geo", "Некорректные координаты.", 422)
    if not user.geo_consent:
        raise AppError(
            "geo_consent_required",
            "Чтобы отметить место на карте, нужно согласие на обработку геолокации.",
            422,
        )
    home = user.district or user.city
    if home is None or resolve_city(pin_lat, pin_lon) != home:
        raise AppError("geo_pin_out_of_city", "Точку можно поставить только в своём городе.", 422)
    return pin_lat, pin_lon


@router.post("", response_model=ItemRead, status_code=201)
async def create_item(
    # Security review 2026-10-19 (money M-2, перенос M-7 от 08-19): временно забаненный (D-22)
    # не должен гонять платную лестницу модерации Anthropic — загрузка и пересдача на ActiveUser.
    user: ActiveUser,
    session: SessionDep,
    storage: StorageDep,
    enqueue: EnqueueDep,
    redis: RedisDep,
    category_id: Annotated[int, Form()],
    title: Annotated[str, Form()],
    declared_condition: Annotated[ItemCondition, Form()],
    photos: Annotated[list[UploadFile], File()] = [],  # noqa: B006 — FastAPI Form default
    description: Annotated[str | None, Form()] = None,
    condition_note: Annotated[str | None, Form()] = None,
    size: Annotated[ItemSize | None, Form()] = None,  # D-52: optional, validated vs category scale
    pin_lat: Annotated[float | None, Form()] = None,
    pin_lon: Annotated[float | None, Form()] = None,
    # D-137 (мост «шкаф → лента», FR-2): публикация из гардероба. Без `photos` сервер САМ копирует
    # оригинал вещи шкафа в `items/`. Вместе с `photos` — тоже валиден: человек мог доснять кадры,
    # и провенанс всё равно проставляется, иначе метрика моста теряла бы именно тех, кто дошёл до
    # конца формы.
    wardrobe_item_id: Annotated[int | None, Form()] = None,
    wardrobe_give_source: Annotated[str | None, Form()] = None,
) -> ItemRead:
    """D-137: `photos` стал необязательным. Пустой набор допустим ТОЛЬКО вместе с
    `wardrobe_item_id` — тогда кадр берётся из шкафа, серверной копией. Ни того, ни другого →
    прежний 422 `invalid_photos` (форма ответа не менялась).

    При выключенном `WARDROBE_ENABLED` любой запрос с `wardrobe_item_id` — 422 `wardrobe_disabled`:
    мост закрывается вместе с фичей, обычная публикация с фото продолжает работать."""
    _require_profile_name(
        user, "Сначала добавь имя в профиле — получатели должны видеть, кто отдаёт вещь."
    )
    _require_trans_border_consent(user)
    # D-66/D-137: мост «шкаф → лента» — единственная дверь гардероба ВНЕ роутера /wardrobe, и
    # `require_wardrobe_enabled` её не закрывал: с выключенным флагом шкаф отвечает 404 везде, а
    # отдать вещь ИЗ него всё ещё было можно — сервер копировал оригинал и проставлял провенанс.
    # Гард стоит ДО `publishable_own_item`, иначе флаг превращается в оракул: по коду ответа
    # (404 против 409) стало бы видно, существует ли чужая вещь шкафа с таким id.
    if wardrobe_item_id is not None and not _settings.wardrobe_enabled:
        raise AppError(
            "wardrobe_disabled",
            "Гардероб сейчас недоступен. Добавь фото вещи и опубликуй как обычно.",
            422,
        )
    # B-53 cost-guard: the moderation ladder spends up to ~6 vision calls per pass — cap the
    # per-user daily create+resubmit volume (wallet-DoS brake, generous for real declutterers).
    await enforce_upload_quota(redis, _settings, user_id=user.id)
    # B-55: an OPTIONAL precise pickup pin (validated in-city, consent-gated). Without it, geo is
    # derived from the owner's verified location, never client-supplied (Sprint-2 geo-tamper).
    pin = _validate_pin(user, pin_lat, pin_lon)
    # D-137: вещь шкафа резолвится и ЛОЧИТСЯ до всякой работы с фото — 404/422/409 не должны
    # оставлять сирот в S3 (тот же порядок, что у гардеробных гардов в `add_own_item`). Строка
    # держится под FOR UPDATE до конца транзакции, поэтому дабл-тап кнопки второй раз упрётся в
    # 409 `wardrobe_item_already_published`, а не создаст вторую публикацию.
    # D-142: вместе со строкой шкафа лочится и её ПРОШЛАЯ публикация, если та способна вернуться
    # в ленту (отклонена модерацией). Такую надо закрыть, иначе на один предмет окажутся две живые
    # карточки — новая и починенная старая.
    wi: WardrobeItem | None = None
    superseded: Item | None = None
    if wardrobe_item_id is not None:
        wi, superseded = await wardrobe_service.publishable_own_item(
            session, user_id=user.id, wardrobe_item_id=wardrobe_item_id
        )
    if wi is None:
        # Кадры формы. Их отсутствие БЕЗ вещи шкафа — прежний 422 `invalid_photos`.
        raws = await _read_photos(photos)
    elif not photos:
        raws = [await _wardrobe_photo(wi, storage)]
    else:
        # D-142: человек доснял свои кадры к вещи из шкафа. Раньше кадр шкафа в этой ветке молча
        # выбрасывался, хотя черновик его показывает и резервирует под него первый слот — то есть
        # в ленту уезжало не то, что человек видел перед отправкой.
        #
        # Кадр шкафа идёт ПЕРВЫМ: он и есть главный снимок вещи, а досъёмка — дополнение (бирка,
        # дефект, вид сзади). Обрезка по потолку `max_photos` с конца: лишними оказываются
        # последние добавленные, а не главный кадр.
        raws = [await _wardrobe_photo(wi, storage), *await _read_photos(photos)][
            : _settings.max_photos
        ]
    item = await item_service.create_item(
        session,
        owner=user,
        category_id=category_id,
        title=_validate_title(title),
        description=_validate_description(description),
        declared_condition=declared_condition,  # B-05: user-declared, neuro verifies
        condition_note=_validate_condition_note(condition_note),
        size=size,  # D-52
        photos_raw=raws,
        district=None,
        lat=pin[0] if pin else None,
        lon=pin[1] if pin else None,
        geo_pinned=pin is not None,
        storage=storage,
        max_dim=_settings.image_max_dimension,
        from_wardrobe=wi is not None,
        # Whitelist, а не сырое поле: props уезжают в аналитику как есть, и произвольная строка
        # от клиента раздула бы словарь значений мусором. Без вещи шкафа источник бессмысленен.
        give_source=(wardrobe_give_source if wardrobe_give_source in ("sort", "sheet") else None)
        if wi is not None
        else None,
    )
    if wi is not None:
        # FR-3: провенанс — В ТОЙ ЖЕ транзакции, до commit'а. PATCH вторым запросом отклонён BA:
        # обрыв между двумя запросами теряет связь навсегда, а публиковать второй раз человек не
        # станет — то есть бэнд «Отдана» и подпись «на проверке» у него не появятся уже никогда.
        wi.published_item_id = item.id
        # D-142: прошлая отклонённая публикация закрывается ВМЕСТЕ с провенансом, в той же
        # транзакции. Отдельным шагом после commit'а обрыв связи оставил бы две живые карточки.
        if superseded is not None:
            await wardrobe_service.close_superseded_publication(session, superseded)
    await session.commit()
    await enqueue(item.id)
    return _to_read(item, storage)


@router.post("/{item_id}/resubmit", response_model=ItemRead)
async def resubmit_item(
    item_id: int,
    user: ActiveUser,  # см. create_item: платная модерация не для забаненных (D-22)
    session: SessionDep,
    storage: StorageDep,
    enqueue: EnqueueDep,
    redis: RedisDep,
    photos: Annotated[list[UploadFile], File()] = [],  # noqa: B006 — FastAPI Form default
    title: Annotated[str | None, Form()] = None,
    description: Annotated[str | None, Form()] = None,
    condition_note: Annotated[str | None, Form()] = None,
    clarify_label: Annotated[str | None, Form()] = None,
    category_id: Annotated[int | None, Form()] = None,
    size: Annotated[ItemSize | None, Form()] = None,  # D-52: re-declare on a category-recovery
    keep_photo_idx: Annotated[list[int] | None, Form()] = None,  # D-114
) -> ItemRead:
    """B-53: photos are optional (the AMBIGUOUS_MULTIPLE clarify flow fixes TEXT, not photos).
    `clarify_label` — the tapped chip or the manual «Другая вещь…» input; sanitized here (same
    trust boundary as model labels) before it can reach a prompt. D-44: `category_id` — the
    CATEGORY_MISMATCH recovery (owner re-picks the right category).

    D-114: этой же ручкой правится ЖИВАЯ вещь из «Моих вещей». `keep_photo_idx` — ПОЗИЦИИ уже
    загруженных кадров, которые владелица оставляет (ключи наружу не уезжают вовсе — в ответе
    лежат presigned-URL'ы); вместе с `photos` они составляют новый набор."""
    _require_trans_border_consent(user)
    await enforce_upload_quota(redis, _settings, user_id=user.id)
    raws = await _read_photos(photos) if photos else None
    clean_label: str | None = None
    if clarify_label is not None:
        clean_label = sanitize_item_label(clarify_label)
        if clean_label is None:
            raise AppError(
                "invalid_clarify_label",
                "Попробуй назвать вещь проще — например «синяя блузка».",
                422,
            )
    item, orphaned = await item_service.resubmit_item(
        session,
        item_id=item_id,
        owner_id=user.id,
        photos_raw=raws,
        storage=storage,
        max_dim=_settings.image_max_dimension,
        max_resubmits=_settings.item_max_resubmits,
        title=_validate_title(title) if title is not None else None,
        description=_validate_description(description) if description is not None else None,
        condition_note=(
            _validate_condition_note(condition_note) or "" if condition_note is not None else None
        ),
        clarify_label=clean_label,
        category_id=category_id,
        size=size,  # D-52
        keep_photo_idx=keep_photo_idx,
    )
    await session.commit()
    # D-114: кадры, выпавшие из набора, — ПОСЛЕ коммита и best-effort. До 2026-08-21 они не
    # удалялись никогда: `purge_item_photos` подбирает только то, что лежит в массиве на момент
    # терминала, а подменённого снимка там уже нет. Чужие фото копились в публичном бакете
    # бессрочно. Падение удаления не должно валить сохранение — вещь уже уехала на проверку,
    # а мусорный ключ хуже потерянной правки не станет.
    for key in orphaned:
        try:
            await storage.delete(key)
        except Exception:  # noqa: BLE001
            _log.warning("failed to delete replaced item photo", extra={"key": key})
    await enqueue(item.id)
    return _to_read(item, storage)


async def _notify_ops_on_seed_request(
    sm: async_sessionmaker[AsyncSession],
    redis: Redis,
    view: deal_service.DealRequestView,
    *,
    user_id: int,
) -> None:
    """D-88: сигнал оператору, если вещь отдаёт ПОСЕВНОЙ аккаунт.

    Проверка «сторона — посевная» живёт ЗДЕСЬ, в одном месте на событие, а не россыпью
    `if is_seed` по роутерам: одна забытая ветка = молча непришедшее уведомление, и заметить
    это можно только по сгоревшей сделке.
    """
    async with sm() as session:
        giver = await session.get(User, view.giver_id)
    if giver is None or not giver.is_seed:
        return
    await ops_notify.send(
        sm,
        redis,
        _settings,
        event=ops_notify.OpsEvent.SEED_DEAL_REQUESTED,
        entity_id=view.deal_id,
        payload={
            "item_title": view.item_title,
            "item_id": view.item_id,
            "seed_name": giver.name,
            "deadline_msk": ops_notify.deadline_msk(
                view.created_at, _settings.deal_request_timeout_hours
            ),
        },
    )


# D-133 §7 / doors-card-spec §5.1: откуда пришла заявка. Allowlist в РОУТЕРЕ, не в схеме:
# неизвестное значение молча становится None, а не 422 — старые клиенты шлют параметр вообще без
# значения, и разрез аналитики не имеет права ронять саму заявку.
CLAIM_SOURCES = frozenset({"feed_prompt", "favorites", "profile", "feed_detail"})


@router.post("/{item_id}/request", response_model=DealRead)
async def request_item(
    item_id: int,
    user: ActiveUser,
    request: Request,
    sm: SessionmakerDep,
    redis: RedisDep,
    storage: StorageDep,
    source: Annotated[str | None, Query()] = None,
) -> DealRead:
    """«Хочу забрать» (T1a, D-18): create a REQUESTED deal; the giver accept-gates it.
    No hold here — points freeze only when the giver accepts. Rate-limited (D-04).
    Temp-banned users are blocked (ActiveUser, D-22).

    `?source=` — атрибуция входа (D-133 §7, doors-card-spec §5.1), только для аналитики."""
    _require_profile_name(
        user, "Сначала добавь имя в профиле — хозяйка вещи видит, кто хочет её забрать."
    )
    await enforce_request(redis, _settings, user_id=user.id, ip=_client_ip(request))
    view = await deal_service.request(
        sm,
        user_id=user.id,
        item_id=item_id,
        source=source if source in CLAIM_SOURCES else None,
    )
    # M2 (аудит ленты 2026-09-25): заявка входит в аффинность — следующая свежая колода видит её
    # сразу, а не через feed_pers_cache_ttl.
    await feed_deck.invalidate_affinity(redis, user.id)
    # Сессионного буста §12.4 здесь больше нет (волна C): заявку живой профиль берёт из самой
    # сделки (`feed_profile.events_stmt`, шаг REQ) уже на следующей странице колоды.
    # Realtime nudge to the giver with the requester's trust-profile for the accept-card.
    await manager.send_to_user(
        view.giver_id,
        {
            "type": "deal:requested",
            "deal_id": view.deal_id,
            "item_id": view.item_id,
            "item_title": view.item_title,
            # ISO created_at → the accept-card / DealRow «осталось ~Xч» countdown (D-39), matching
            # the /deals/incoming fetch so a WS-surfaced and a refetched request render identically.
            "created_at": view.created_at.isoformat(),
            "requester": {
                "id": user.id,
                "name": user.name,
                "avatar_url": storage.url(user.avatar_url) if user.avatar_url else None,
                "rating": user.rating,
                "deal_count": view.requester_deal_count,  # D-13: «★ x.x (N сделок)»
            },
        },
    )
    # Additive offline push (no-PD: event + deal id only, D-30).
    await push_service.notify(
        sm, user_ids=[view.giver_id], event_type="deal:requested", entity_id=view.deal_id
    )
    # D-88: у посевного аккаунта (D-86) нет ни устройства, ни сокета — заявка видна, только пока
    # открыта вкладка CRM, а окно на ответ 12 часов. Сообщение обезличенное: наше название вещи,
    # наше имя профиля и дедлайн; «кто хочет забрать» смотрится в CRM, внутри РФ-контура.
    await _notify_ops_on_seed_request(sm, redis, view, user_id=user.id)
    return DealRead(
        id=view.deal_id,
        item_id=view.item_id,
        giver_id=view.giver_id,
        receiver_id=view.receiver_id,
        status=DealStatus.REQUESTED,
        accepted_at=None,
    )


async def _buffer_impressions(redis: Redis, item_ids: list[int]) -> None:
    """Best-effort bump of the pending impression counts (drained by the feed_ranking worker). Never
    fail the feed if Valkey is down — impressions are a non-critical signal (like the WS fanout)."""
    try:
        pipe = redis.pipeline(transaction=False)
        for iid in item_ids:
            pipe.hincrby(feed_ranking.IMPRESSIONS_PENDING, str(iid), 1)
        await pipe.execute()
    except Exception:  # noqa: BLE001 — impressions never block the feed
        return


# Slой-4-аффинность переехала в services/feed_deck.py (affinity_by_group/affinity_cached):
# она стала общей механикой legacy-персонализации И слагаемого персональной колоды (§3 деки).


@router.get("/feed", response_model=list[FeedItemRead])
async def feed(
    user: CurrentUser,
    session: SessionDep,
    storage: StorageDep,
    redis: RedisDep,
    response: Response,
    token: BearerToken = None,
    cursor: int | None = None,
    limit: int = 20,
    category_ids: Annotated[list[int] | None, Query()] = None,
    groups: Annotated[list[str] | None, Query()] = None,  # D-44: filter by type-group
    conditions: Annotated[list[ItemCondition] | None, Query()] = None,
    sizes: Annotated[list[ItemSize] | None, Query()] = None,  # D-52: multi-select size filter (OR)
    include_worn: bool = False,  # §4: «Показывать и вещи с историей» toggle → include FAIR
    # Курсор решения (волна E): карточки, которые клиент оставляет на экране; страница тогда —
    # замена его буфера за ними (X-Feed-Replace). Без FEED_DECISION_CURSOR игнорируется.
    keep: Annotated[list[int] | None, Query()] = None,
) -> list[FeedItemRead]:
    """Swipe feed (D-03). Optional filters (D-42): `category_ids` / `conditions` (repeated query
    params, e.g. ?category_ids=3&conditions=NEW). Both are ADDITIVE AND-clauses on top of the
    geo/status/owner/skip scope — never a replacement (a filter can't surface a cross-district or
    non-ACTIVE item). Invalid enum → 422 (Pydantic); a valid-but-unknown category id → empty.
    §4: FAIR («вещи с историей») is held out of the default deck so it can't occupy hot slots; it
    returns on `include_worn`, on an explicit FAIR filter, or auto-blend when inventory is thin."""
    # Гейт 25.09 (A04): потолок чтения ленты, best-effort как у `/shop/feed` — 429 долетает
    # честно, упавший Valkey ленту не роняет (лимитер не ядро).
    try:
        await enforce_feed_read(redis, _settings, user_id=user.id)
    except RateLimited:
        raise
    except Exception:  # noqa: BLE001 — деградация лимитера дешевле деградации ленты
        _log.warning("feed rate-limit skipped: Valkey unavailable")
    limit = min(max(limit, 1), 50)
    if _settings.feed_live_page_size > 0:
        # План ленты 25.09 (Ф2, «Страница 10»): сервер режет страницу — следующая страница чаще
        # собирается по живому профилю. Клиенты 0.1.x считают ленту законченной только на
        # пустой странице, короткая им не конец.
        limit = min(limit, _settings.feed_live_page_size)
    # QS-L10 (B-65): cap attacker-controlled repeated filter arrays before they become SQL IN(...)
    # clauses — an unbounded ?category_ids=…×N is query-cost with no server-side ceiling.
    category_ids = (category_ids or [])[:_MAX_FILTER_VALUES] or None
    groups = (groups or [])[:_MAX_FILTER_VALUES] or None
    conditions = (conditions or [])[:_MAX_FILTER_VALUES] or None
    sizes = (sizes or [])[:_MAX_FILTER_VALUES] or None
    keep = (keep or [])[:_MAX_KEEP] or None
    districts = feed_districts(user.district)
    if not districts:
        return []
    deck_mode = _settings.feed_deck_enabled
    # QS-H2 (B-65): ids already served as page-1 explore this session (short-TTL per-user set). They
    # sit below the keyset tail, so without this they'd be re-selected on the next page → dupes.
    # Excluded from EVERY legacy feed query below (ranked + explore) so a shown explore card never
    # returns. В deck-режиме set не нужен (deck-spec §4: ε-пины — перестановка снапшота, дубли
    # исключены по построению) — он лечил конфликт keyset × out-of-order explore и уходит с ним.
    shown_explore_ids: set[int] = set()
    if _settings.feed_ranking_enabled and not deck_mode:
        # Deck-spec §0 п.7 / §6 п.5: раньше smembers был незащищён, и ranked-лента 500-ила при
        # недоступном Valkey. Best-effort: худшее — повтор explore-карты, а не упавшая лента.
        try:
            raw_shown = await redis.smembers(_explore_shown_key(user.id))  # type: ignore[misc]
            shown_explore_ids = {int(x) for x in raw_shown}
        except Exception:  # noqa: BLE001 — возможный повтор дешевле 500
            _log.warning("feed: shown-explore read failed (Valkey down?), continuing without")
    # Hide left-swiped items (permanent skip). Non-ACTIVE items (PENDING_ACCEPTANCE /
    # RESERVED) are excluded by the status filter.
    skipped = exists().where((SwipeLeft.user_id == user.id) & (SwipeLeft.item_id == Item.id))
    # Своё избранное тоже вон из ленты (owner 2026-08-13, D-90). D-18 говорит «вещь остаётся в
    # ленте у всех» про ДРУГИХ смотрящих — лайк ничего не резервирует; на самого сохранившего это
    # не распространяется. Пока распространялось, колода после перезапуска показывала одно и то
    # же, а лайкнутую вещь можно было свайпнуть влево — она получала «мимо» и при этом оставалась
    # в избранном (два противоречащих состояния на одну вещь).
    # Удаление из избранного и undo свайпа стирают саму запись, поэтому вещь штатно возвращается.
    saved = exists().where((Favorite.user_id == user.id) & (Favorite.item_id == Item.id))
    # D-63: a block in EITHER direction hides the pair's items from each other — symmetric and
    # silent (who blocked whom never surfaces). Applies to every feed query (ranked + explore).
    blocked = user_block_service.pair_blocked_clause(user.id, Item.owner_id)
    # B-85 (хвост): вещь ушедшего владельца — не вещь. Забрать её нельзя в принципе: хозяйка
    # больше не войдёт (403 в `deps` по `deleted_at`), принять заявку некому, и заявитель досидел
    # бы до T1c-таймаута, всё это время держа резерв цены (D-97). До этой клаузы такие карточки
    # прикрывала только разовая подчистка в `delete_account` — мимо неё проходят и бэклог до
    # 2026-07-13, и гонка публикации в окне удаления. Ручка обязана быть верной сама по себе.
    #
    # Форма — `NOT EXISTS` (см. `account_service.owner_deleted_clause`): анти-джойн по
    # `users_pkey`, один зонд на уже отобранную строку. Ведущий индекс ленты не меняется,
    # джойна на страницу не добавляется, миграция не нужна — планы в docs/BUGFIXES.md (B-85).
    owner_gone = account_service.owner_deleted_clause(Item.owner_id)
    base_where = [
        Item.status == ItemStatus.ACTIVE,
        Item.owner_id != user.id,
        Item.district.in_(districts),
        ~skipped,
        ~saved,
        ~blocked,
        ~owner_gone,
        # Additive filters (D-42): omitted entirely when unset, so the unfiltered path is
        # unchanged. `.in_()` supports the multi-select contract even though the UI sends one.
        *([Item.category_id.in_(category_ids)] if category_ids else []),
        # D-44: filter by type-group (the D-42 UI now sends a group, not a 41-atomic id).
        *([Category.group_key.in_(groups)] if groups else []),
        # D-58: детское НЕ замешано в общую ленту — у него свой режим SWAP Kids (клиент шлёт
        # groups=['KIDS']). Любой явный groups-фильтр отключает исключение: охват задаёт он.
        *([Category.group_key != "KIDS"] if not groups else []),
        *([Item.condition.in_(conditions)] if conditions else []),
        # D-52: multi-select size filter (OR within, AND with the rest). Namespaced codes never
        # collide across scales, so this is unambiguous even without a group selected.
        *([Item.size.in_(sizes)] if sizes else []),
    ]
    # Deck-spec §4/§5: скоуп колоды (сборка + hydration) = base-скоуп БЕЗ legacy-shown-сета и
    # БЕЗ FAIR-гейта (растворён в сортировке: −30 intrinsic сам держит FAIR вне горячих слотов;
    # include_worn принимается и игнорируется). Явные фильтры юзера (D-42, KIDS, размеры) остаются
    # жёсткими и в колоде: правило §12.6 — про алгоритмы, не про прямые ручки.
    deck_scope = list(base_where)
    # Подпись скоупа для сверки колоды между устройствами (ревью 2026-08-28): считается из
    # СЫРЫХ значений фильтров, не из SQL-выражений.
    deck_sig = feed_deck.scope_signature(
        districts=districts,
        category_ids=category_ids,
        groups=groups,
        conditions=conditions,
        sizes=sizes,
    )
    if shown_explore_ids:
        # QS-H2: exclude already-shown page-1 explore ids (see above; только legacy-ветки).
        base_where.append(Item.id.notin_(shown_explore_ids))
    rows: list[Any] | None = None
    impression_ids: list[int] | None = None  # None — показ каждой строки страницы
    if deck_mode:
        # Серверный лог выдачи (Ф1) и политика колоды (Ф2, волна C): плечо холдаута решает, по
        # какой формуле собирается и пересортировывается колода — v1 (`deck_score_v1`, холдаут и
        # все при FEED_PROFILE_V2≠on) или v2 (живой профиль, пересортировка хвоста на курсоре
        # при FEED_RERANK_ON_PAGE).
        deck_lane = feed_deck.lane_of(groups)
        variant = feed_log.variant_for(
            user.id,
            lane=feed_deck.taste_lane_of(deck_lane),
            service=bool(user.is_seed or user.is_moderator),
            s=_settings,
        )
        policy = feed_deck.deck_policy(_settings, variant=variant, lane=deck_lane)
        log_ctx = feed_deck.DeckLogCtx(
            variant=variant,
            policy=feed_log.policy_version(feed_log.SURFACE_DAROM, live=policy.live, s=_settings),
        )
        # Deck-ветка (deck-spec §6): флаг выбирает read-path так же, как feed_ranking_enabled —
        # свой. None = Valkey недоступен → лесенка §6 п.5: честный фолбэк на legacy ниже.
        page = await feed_deck.serve_page(
            session,
            redis,
            _settings,
            user_id=user.id,
            scope_sig=deck_sig,
            scope=deck_scope,
            cursor=cursor,
            limit=limit,
            lane=deck_lane,
            log=log_ctx,
            policy=policy,
            keep=keep if cursor is not None else None,
        )
        if page is not None:
            rows = page.rows
            impression_ids = page.impression_ids
            # Волна E: можно ли слать `keep` (клиент включает курсор решения по этому заголовку)
            # и заменила ли страница буфер. Старые клиенты заголовки не читают.
            response.headers["X-Feed-Decision"] = "1" if page.decision else "0"
            if page.replaced:
                response.headers["X-Feed-Replace"] = "1"
    deck_served = rows is not None
    if rows is None:
        # §4 FAIR gate: exclude worn items unless the viewer opts in / explicitly filters for
        # FAIR, or fresh (non-FAIR) inventory in scope is thin → auto-blend (before empty).
        fair_requested = conditions is not None and ItemCondition.FAIR in conditions
        if _settings.feed_fair_blend_min > 0 and not include_worn and not fair_requested:
            not_fair = Item.condition != ItemCondition.FAIR
            fresh_count = await session.scalar(
                select(func.count())
                .select_from(Item)
                .join(Category, Category.id == Item.category_id)
                .where(*base_where, not_fair)
            )
            # Thin fresh inventory → keep FAIR in the deck (soft-degradation). fresh_count only
            # shrinks as the viewer swipes, so once blended it stays blended — no mid-scroll flip.
            if (fresh_count or 0) >= _settings.feed_fair_blend_min:
                base_where.append(not_fair)  # thick inventory → hold worn items out of hot slots
        stmt = (
            select(Item, Category.name, Category.group_key)
            .join(Category, Category.id == Item.category_id)
            .where(*base_where)
        )
        if _settings.feed_ranking_enabled:
            # Ranked (feed-algorithm.md): keyset on (feed_score, id). The client still sends the
            # last item's id (contract unchanged); its score is resolved server-side so feed_score
            # never leaves the server (ux hard-rule). A vanished cursor item → end of feed.
            if cursor is not None:
                cursor_score = await session.scalar(
                    select(Item.feed_score).where(Item.id == cursor)
                )
                if cursor_score is None:
                    return []
                stmt = stmt.where(tuple_(Item.feed_score, Item.id) < (cursor_score, cursor))
            stmt = stmt.order_by(Item.feed_score.desc(), Item.id.desc()).limit(limit)
        else:
            if cursor is not None:
                stmt = stmt.where(Item.id < cursor)
            stmt = stmt.order_by(Item.id.desc()).limit(limit)
        rows = list((await session.execute(stmt)).all())
        # §7 ε-greedy exploration (page-1 only): blend in a few low-impression items so cards
        # that posted into a quiet hour still get discovered. Separate random query (never touches
        # the keyset ORDER BY); `mix_explore` keeps the last slot ranked → next cursor valid.
        if _settings.feed_ranking_enabled and cursor is None and _settings.feed_explore_epsilon > 0:
            explore_slots = round(_settings.feed_explore_epsilon * limit)
            seen_ids = {item.id for item, _n, _g in rows}
            if explore_slots > 0:
                explore_rows = list(
                    (
                        await session.execute(
                            select(Item, Category.name, Category.group_key)
                            .join(Category, Category.id == Item.category_id)
                            .where(
                                *base_where,
                                Item.impressions < _settings.feed_explore_impr_ceiling,
                                Item.id.notin_(seen_ids),
                            )
                            .order_by(func.random())
                            .limit(explore_slots)
                        )
                    ).all()
                )
                if explore_rows:
                    # QS-H2: remember these ids so the next page's keyset can't re-serve them.
                    # Deck-spec §0 п.7: best-effort — незащищённые sadd/expire 500-или ленту без
                    # Valkey; теперь худшее — повторно показанная explore-карта.
                    try:
                        await redis.sadd(  # type: ignore[misc]
                            _explore_shown_key(user.id),
                            *[str(item.id) for item, _n, _g in explore_rows],
                        )
                        await redis.expire(
                            _explore_shown_key(user.id), _settings.feed_explore_shown_ttl_sec
                        )
                    except Exception:  # noqa: BLE001 — возможный повтор дешевле 500
                        _log.warning("feed: shown-explore write failed (Valkey down?)")
                rows = feed_ranking.mix_explore(rows, explore_rows, limit)
        # Slой 4 personalization (every page): float the viewer's affine groups up WITHIN the
        # page. Runs after mix_explore so the preserved tail stays a valid keyset cursor.
        if _settings.feed_ranking_enabled and rows and _settings.feed_w_pers > 0:
            affinity = await feed_deck.affinity_cached(session, redis, _settings, user.id)
            if affinity:
                w_pers = _settings.feed_w_pers
                rows = feed_ranking.personalize(
                    rows, lambda r: r[0].feed_score + w_pers * affinity.get(r[2] or "", 0.0)
                )
    if _settings.feed_deck_shadow and not deck_mode and cursor is None:
        # Deck-spec §9 фаза 1 (shadow): на page-1 собрать колоду И снапшот, ОТДАТЬ legacy-ответ;
        # наружу — только техметрики: латентность сборки, overlap@20 legacy-vs-deck (sanity),
        # Herfindahl топ-20, FAIR-доля@20. Warning про Herfindahl > 0.60 живёт в build_snapshot
        # и срабатывает при КАЖДОЙ сборке — и в shadow, и в бою.
        #
        # Сама строка метрик тоже эмитится из build_snapshot (правка 2026-09-01: иначе поток
        # техметрик умирал бы ровно при флипе `feed_deck_enabled` — условие `not deck_mode`
        # выше выключает эту ветку). Здесь она гасится (`log_metrics=False`) и печатается своя,
        # ТОГО ЖЕ формата плюс overlap@20 — единственная метрика, которой в бою взяться неоткуда
        # (legacy-запрос там не выполняется). Итог: ровно одна строка на одну сборку в ОБОИХ
        # режимах, и формат shadow-строки не менялся — четырёхдневная выгрузка остаётся валидной.
        try:
            built = await feed_deck.build_snapshot(
                session,
                redis,
                _settings,
                user_id=user.id,
                scope=deck_scope,
                scope_sig=deck_sig,
                log_metrics=False,
                # Ключи колоды по линии (волна C): детский режим пишет детскую колоду.
                lane=feed_deck.lane_of(groups),
            )
            if built is not None:
                legacy_top = [item.id for item, _n, _g in rows[:20]]
                overlap = len(set(legacy_top) & set(built.ids[:20]))
                _log.info(
                    "%s",
                    feed_deck.build_metrics_line(
                        user_id=user.id, result=built, overlap=(overlap, len(legacy_top))
                    ),
                )
        except Exception:  # noqa: BLE001 — shadow никогда не роняет боевой ответ
            # `feed-deck:` (двоеточие вплотную) — namespace аварийных логов; строки метрик носят
            # `feed-deck <слово>:` с пробелом, чтобы `grep 'feed-deck '` давал только метрики.
            _log.warning("feed-deck: shadow build failed (user %s)", user.id, exc_info=True)
    if (_settings.feed_ranking_enabled or deck_served) and rows:
        await _buffer_impressions(
            redis,
            impression_ids if impression_ids is not None else [item.id for item, _n, _g in rows],
        )
    if cursor is None:
        # D-60: знаменатель конверсии «лента→свайп» (D-34 №2) — раньше не эмитился вовсе. Только
        # первая страница (= «открытие ленты», не пагинация). session_id — закрытие carry-over S9+.
        analytics.emit(
            session,
            "feed_loaded",
            session_id=analytics.session_hash(token),
            props={"feed_mode": "kids" if groups == ["KIDS"] else "all"},
            actor=user.id,  # D-183: с человеком строка идёт без session_id
        )
        await session.commit()
    # Play-P0 (UGC): владелица карточки — батч-запросом (не меняем форму кортежей ranked/explore).
    # public_hidden (#41 opt-out) → поля None, пилюли на карточке нет.
    owners: dict[int, tuple[str | None, str | None, bool]] = {}
    if rows:
        owner_rows = await session.execute(
            select(User.id, User.name, User.avatar_url, User.is_seed).where(
                User.id.in_({item.owner_id for item, _n, _g in rows}),
                User.public_hidden.is_(False),
            )
        )
        owners = {uid: (name, avatar, seed) for uid, name, avatar, seed in owner_rows}
    return [
        FeedItemRead(
            id=item.id,
            title=item.title,
            # B-14: all photos (presigned) so the card can do Tinder-style tap-nav + segments.
            photos=[storage.url(k) for k in item.photos],
            photo_blurhashes=item.photo_blurhashes,  # D-64 perf: мгновенные плейсхолдеры
            price_points=item.price_points or 0,
            condition=item.condition,
            size=item.size,  # D-52: size badge on the swipe card
            defect_flags=item.defect_flags or [],
            condition_note=item.condition_note,
            distance_bucket=distance_bucket(user.district, item.district),
            category_name=category_name,
            group_key=group_key or None,
            tryon_photo_ok=item_service.tryon_photo_ok(item),
            owner_id=item.owner_id if item.owner_id in owners else None,
            owner_name=owners.get(item.owner_id, (None, None, False))[0],
            owner_is_seed=owners.get(item.owner_id, (None, None, False))[2],
            owner_avatar_url=(
                storage.url(avatar_key)
                if (avatar_key := owners.get(item.owner_id, (None, None, False))[1])
                else None
            ),
        )
        for item, category_name, group_key in rows
    ]


@router.post("/{item_id}/report", status_code=204)
async def report_item(
    item_id: int,
    user: ActiveUser,  # security-gate: a temp-banned user (D-22) can't drive paid re-checks
    session: SessionDep,
    redis: RedisDep,
    remoderate: RemoderateDep,
) -> Response:
    """§6: flag an ACTIVE item for automatic re-moderation (no human «смотритель»). Distinct
    reporters accrue in a Valkey set; at the threshold a one-pass re-check is enqueued exactly once
    per window (the fired-guard). IDOR-safe: reporting your own or a non-ACTIVE item → 404 (no
    existence leak, mirrors the favorites guard); a clean re-check leaves the item ACTIVE."""
    item = await session.get(Item, item_id)
    if item is None or item.status != ItemStatus.ACTIVE or item.owner_id == user.id:
        raise AppError("not_found", "Вещь не найдена.", 404)
    # M2 (security gate): a report can fan into a paid vision re-check — cap per-user daily volume
    # (counted only for a valid target, so a 404-enumeration can't be used to probe the cap).
    await enforce_report_quota(redis, _settings, user_id=user.id)
    reporters_key = feed_ranking.report_reporters_key(item_id)
    await redis.sadd(reporters_key, str(user.id))  # type: ignore[misc]  # SADD dedups repeats
    await redis.expire(reporters_key, _settings.report_dedup_ttl_sec)
    distinct: int = await redis.scard(reporters_key)  # type: ignore[misc]
    if distinct >= _settings.report_remoderate_threshold:
        # nx=True → the re-check enqueues once per window even as more reports pile in.
        fired = await redis.set(
            f"report:fired:{item_id}", "1", ex=_settings.report_dedup_ttl_sec, nx=True
        )
        if fired:
            await remoderate(item_id)
    return Response(status_code=204)


@router.get("/mine", response_model=list[ItemRead])
async def my_items(user: CurrentUser, session: SessionDep, storage: StorageDep) -> list[ItemRead]:
    rows = await session.scalars(
        # WITHDRAWN отфильтрован: снятая вещь — это то, что хозяйка убрала, и возвращать ей
        # мёртвую карточку без единого действия незачем. Раньше фильтра не требовалось, потому
        # что строка удалялась физически.
        select(Item)
        .where(Item.owner_id == user.id, Item.status != ItemStatus.WITHDRAWN)
        .order_by(Item.id.desc())
    )
    return [_to_read(item, storage) for item in rows]


async def _may_read_foreign_item(session: AsyncSession, item: Item, viewer_id: int) -> bool:
    """Кому, кроме владельца, отдаём карточку вещи. Вызывается ПОСЛЕ отсечения WITHDRAWN.

    Две непересекающиеся ветки, и это намеренно:

    · **ACTIVE — публично**, но только пока жив владелец (B-85, хвост). Карточка достижима по
      прямой ссылке из ленты, избранного и чужого профиля — без этой проверки вещь ушедшего
      владельца оставалась бы читаемой по id даже после того, как исчезла из всех трёх списков.
      Забрать её всё равно нельзя: принять заявку некому, заявитель досидел бы до T1c-таймаута,
      держа резерв цены (D-97).

    · **не-ACTIVE — сторонам сделки** (B-87). Найдено разбором B-84: после «Хочу забрать» вещь
      уходит в PENDING_ACCEPTANCE, и правило «не-ACTIVE видно владельцу» отрезало от карточки
      ПОЛУЧАТЕЛЯ — шторка его собственной сделки вырождалась в одну строку без фактов о вещи,
      которую он ждёт. Право даёт сделка (`is_item_deal_party`: живая или завершённая, giver или
      receiver), а не интерес: лайк не подходит, он ничего не резервирует (D-18).

    Проверка «жив ли владелец» на вторую ветку НЕ распространяется, и это не недосмотр: вещь
    внутри моей сделки — часть моей истории, и она обязана остаться читаемой мне, даже если
    хозяйка ушла между заявкой и передачей. Пересечься ветки не могут: живая сделка держит вещь
    в PENDING_ACCEPTANCE/RESERVED, то есть вне ACTIVE.
    """
    if item.status == ItemStatus.ACTIVE:
        owner = await session.get(User, item.owner_id)
        return owner is not None and owner.deleted_at is None
    return await deal_service.is_item_deal_party(session, item_id=item.id, user_id=viewer_id)


@router.get("/{item_id}", response_model=ItemRead)
async def get_item(
    item_id: int, user: CurrentUser, session: SessionDep, storage: StorageDep
) -> ItemRead:
    # Visibility scope (IDOR fix, Sprint 2): an ACTIVE item is public; anything else
    # (PENDING/REJECTED/RESERVED/HANDED_OVER) is visible only to its owner — or, since B-87, to
    # the other party of its deal. 404 otherwise so ids can't be enumerated to confirm a hidden
    # item exists. Ни одна ветка ниже не отвечает 403: разница «нет прав» vs «нет вещи» и есть
    # утечка, которую закрывал Sprint-2-фикс.
    item = await session.get(Item, item_id)
    # WITHDRAWN — 404 ВСЕМ, включая владелицу: правило «не-ACTIVE видно владельцу» иначе открыло
    # бы ей снятую вещь по старому пушу или дип-линку, со всем owner-набором полей.
    if item is None or item.status == ItemStatus.WITHDRAWN:
        raise AppError("not_found", "Вещь не найдена.", 404)
    if item.owner_id != user.id and not await _may_read_foreign_item(session, item, user.id):
        raise AppError("not_found", "Вещь не найдена.", 404)
    read = _to_read(item, storage)
    if item.owner_id != user.id:
        read = read.model_copy(
            update={
                "resubmits_left": None,
                "suggested_group": None,
                "suggested_category_key": None,  # PR-3: owner-only (QS-L9, same reasoning)
                "mismatch_kind": None,
                "photo_issues": [],  # PR-4: owner-only
                "rejected_reason_code": None,
                # Свободный текст модератора («Владелец удалил аккаунт.», формулировка takedown'а).
                # Вычищался только машинный `..._code`, а сам ТЕКСТ ехал стороне сделки как есть
                # (гейт-прогон 2026-08-30): он owner-only ровно по тем же основаниям, а держала
                # его до сих пор одна лишь машина состояний — REJECTED-вещь видна не-владельцу
                # только как участнику сделки, и это условие может измениться.
                "rejected_reason": None,
                "clarify_options": [],
            }
        )
    return read


@router.delete("/{item_id}", status_code=204, response_class=Response)
async def delete_item(item_id: int, user: CurrentUser, sm: SessionmakerDep) -> Response:
    """Owner withdraws their item (D-23, Sprint 6). A DISPUTED live deal blocks (423); otherwise
    live REQUESTED/AGREED/GIVER_CONFIRMED deals auto-cancel (RELEASE, no penalty) и вещь уходит
    в WITHDRAWN — строка ОСТАЁТСЯ, иначе снятие вымывало бы провалы из знаменателя 72ч-метрики.
    Получатели живых сделок и те, у кого вещь была в избранном, получают свой сигнал."""
    receivers, favoriters = await deal_service.cascade_delete_item(
        sm, owner_id=user.id, item_id=item_id
    )
    await _fanout_withdrawn(receivers, favoriters, item_id, sm)
    return Response(status_code=204)


# Статусы, в которых точку двигать нельзя. PENDING_ACCEPTANCE/RESERVED — по вещи уже идёт живая
# договорённость, и молчаливый перенос места встречи уводит реального человека по старому адресу
# (менять его надо в чате сделки, где вторая сторона это увидит). HANDED_OVER/WITHDRAWN — вещи
# больше нет ни в ленте, ни в обороте, менять там нечего.
_GEO_LOCKED_STATUSES = frozenset(
    {
        ItemStatus.PENDING_ACCEPTANCE,
        ItemStatus.RESERVED,
        ItemStatus.HANDED_OVER,
        ItemStatus.WITHDRAWN,
    }
)


@router.patch("/{item_id}/geo", response_model=ItemRead)
async def set_item_geo(
    item_id: int,
    body: ItemGeoIn,
    user: CurrentUser,
    session: SessionDep,
    storage: StorageDep,
) -> ItemRead:
    """Поставить, сдвинуть или снять точку передачи у СВОЕЙ уже опубликованной вещи.

    Зачем ручка: `POST /items` принимает пин только в момент публикации. Посевной аккаунт (D-86)
    заводится с гео-фолбэком по городу и комментарием «точку владелец ставит потом сам»
    (`seed_service.create`) — поставить её после публикации до сих пор было нечем, и вещь висела
    в ленте с координатами всего города.

    Валидация ТА ЖЕ, что на публикации, тем же `_validate_pin`: обе координаты или ни одной,
    согласие на обработку гео, точка обязана попасть в свой город. Второй копии правил нет
    намеренно — разъехавшись, они дали бы «при публикации нельзя, а правкой можно».

    `district` не трогаем: он приходит от владельца, а пин по правилу выше и так лежит в его
    городе, так что вещь не может уехать в чужую ленту.
    """
    item = await session.get(Item, item_id)
    # 404, а не 403: чужой id не должен подтверждаться ответом (тот же приём, что в get_item).
    if item is None or item.owner_id != user.id:
        raise AppError("not_found", "Вещь не найдена.", 404)
    if item.status in _GEO_LOCKED_STATUSES:
        raise AppError(
            "geo_locked",
            "По этой вещи уже идёт сделка — место встречи меняйте в чате.",
            409,
        )
    pin = _validate_pin(user, body.lat, body.lon)
    if pin is None:
        # Снятие точки — это возврат к грубым координатам владельца, ровно как у вещи,
        # опубликованной без пина. Просто снять флаг нельзя: круг с карточки пропадёт, а точный
        # адрес останется лежать в строке — то есть ПД, которые никто больше не показывает и
        # никто уже не удалит осознанно.
        item.lat, item.lon, item.geo_pinned = user.lat, user.lon, False
    else:
        item.lat, item.lon, item.geo_pinned = pin[0], pin[1], True
    await session.commit()
    await session.refresh(item)
    return _to_read(item, storage)


@router.patch("/{item_id}/price", response_model=ItemRead)
async def lower_item_price(
    item_id: int,
    body: ItemPriceIn,
    user: CurrentUser,
    session: SessionDep,
    storage: StorageDep,
) -> ItemRead:
    """D-150 (владелец 2026-09-24): отдающий снижает цену СВОЕЙ вещи до любого целого числа от 1
    до цены по шкале D-02. Поднять выше шкалы нельзя; вернуть шкалу — прислать системную цену.

    Только пока вещь в ленте и на неё нет заявок (`ACTIVE`). С «Хочу забрать» вещь уходит в
    `PENDING_ACCEPTANCE`, а после принятия HOLD получателя и CREDIT отдающему читают
    `price_points` живьём — смена цены посреди сделки развела бы их. Лок строки вещи — тот же, что
    берёт `deal_service.request` первым (Item-first): заявка и снижение не могут проскочить друг
    мимо друга, второй увидит статус первого.

    Баллы при этом не создаются и не сгорают: сколько заморозит получатель, столько получит
    отдающий. Снижение уменьшает только его собственный доход.
    """
    item = await session.get(Item, item_id, with_for_update=True)
    if item is None or item.owner_id != user.id:
        raise AppError("not_found", "Вещь не найдена.", 404)
    if item.status != ItemStatus.ACTIVE or item.price_points is None:
        raise AppError(
            "price_locked",
            "Цену можно менять, только пока вещь в ленте и её никто не попросил.",
            409,
        )
    ceiling = item.system_price_points or item.price_points
    if not MIN_PRICE_POINTS <= body.price_points <= ceiling:
        raise AppError(
            "price_out_of_range",
            f"Цена может быть от {MIN_PRICE_POINTS} до {ceiling} баллов.",
            422,
        )
    before = item.price_points
    item.system_price_points = ceiling
    # Системная цена = «не снижала»: выбор забываем, чтобы модерация дальше вела вещь по шкале.
    item.owner_price_points = None if body.price_points == ceiling else body.price_points
    item.price_points = body.price_points
    if before != body.price_points:
        # D-60: без user_id. Цены — чтобы видеть, насколько снижают и помогает ли это забрать.
        analytics.emit(
            session,
            "item_price_changed",
            item_id=item.id,
            props={"price_before": before, "price_after": body.price_points, "system": ceiling},
        )
    await session.commit()
    await session.refresh(item)
    return _to_read(item, storage)
