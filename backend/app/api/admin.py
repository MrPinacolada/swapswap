"""Moderation endpoints (D-24). Guarded by ModeratorUser (User.is_moderator, read from
the DB per request). Surfaces: dispute resolution (Sprint 5) + the manual moderation queue
(Sprint 7, D-27). No custom moderator UI for the alpha — these endpoints are the surface
(curl/Postman/simple form). Thin router; state machine + ledger in services."""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import time
from typing import Annotated, Any

import jwt
from fastapi import APIRouter, Depends, Header, Query, Request, Response
from redis.asyncio import Redis
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.api.deals import build_chat_message_read
from app.api.deps import (
    ModeratorUser,
    RedisDep,
    SessionDep,
    SessionmakerDep,
    StorageDep,
    SuperAdminUser,
    admin_revoked_key,
    require_darom_enabled,
    seed_token_key,
)
from app.core.config import get_settings
from app.core.errors import AppError
from app.core.ratelimit import Window, client_ip, enforce
from app.core.security import (
    create_admin_access_token,
    create_admin_pending_token,
    create_seed_access_token,
    decode_access_payload,
    decode_admin_pending,
)
from app.models.enums import (
    AdminAuditAction,
    CreditWallet,
    DealStatus,
    FeedbackKind,
    FeedbackStatus,
    ItemStatus,
    OpsNotifyTargetKind,
    PickupRequestStatus,
    PostDisputeOutcome,
    TelegramLinkState,
)
from app.models.ops_notify_target import OpsNotifyTarget
from app.models.telegram_link import TelegramLink
from app.models.user import User
from app.schemas.admin import (
    AdminDealDetail,
    AdminDealListItem,
    AdminDealParticipant,
    AdminLoginIn,
    AdminReportParticipant,
    AdminTelegramStats,
    AdminTokenOut,
    AdminUserBanIn,
    AdminUserBanOut,
    AdminUserDetail,
    AdminUserItemRow,
    AdminUserListItem,
    AdminUserReportItem,
    OpsNotifyCandidate,
    OpsNotifyTargetCreate,
    OpsNotifyTargetOut,
    OpsNotifyTargetPatch,
    PasskeyOut,
    PasskeyRegisterFinishIn,
    PasskeyVerifyFinishIn,
    UserReportResolveIn,
)
from app.schemas.billing import AdminAdjustIn, AdminAdjustOut
from app.schemas.deal import DealRead
from app.schemas.feedback import (
    NO_AUTHOR_LABEL,
    AdminFeedbackItem,
    AdminFeedbackReplyCreated,
    AdminFeedbackReplyItem,
    FeedbackReplyIn,
    FeedbackStatusIn,
)
from app.schemas.item import (
    ItemModerationActionResult,
    LiveItemRow,
    ManualApproveIn,
    ManualRejectIn,
    ModerationQueueItem,
    NeuroAuditItem,
    TakedownIn,
    TakedownResultOut,
)
from app.schemas.pickup import (
    AdminPickupMatchedUser,
    AdminPickupRequestItem,
    PickupStatusIn,
)
from app.schemas.seed import SeedAccountCreate, SeedAccountItem, SeedTokenOut
from app.services import (
    account_service,
    admin_account_service,
    admin_service,
    admin_user_service,
    audit_service,
    billing_service,
    deal_service,
    feed_ranking,
    feedback_service,
    moderation_service,
    ops_notify,
    ops_notify_admin,
    passkey_service,
    pickup_service,
    push_service,
    seed_service,
    shop_profile,
    user_block_service,
)
from app.services.admin_service import AdminDealRow
from app.services.deal_service import DealActionView, DisputeOutcome
from app.services.pricing import condition_factor
from app.services.storage import StorageProvider
from app.ws.manager import manager

router = APIRouter(prefix="/admin", tags=["admin"])
#: Волна 7 (2.4): меняющие ручки Даром — 404 при выключенном Даром; просмотр остаётся на срок
#: хранения. CRM прячет разделы сама, но закрывает сервер.
_DAROM = Depends(require_darom_enabled)
_log = logging.getLogger("swap.admin")
_settings = get_settings()


def _client_ip(request: Request) -> str:
    return client_ip(request, _settings)  # QS-M1: proxy-aware behind the reverse proxy


def _to_read(view: DealActionView) -> DealRead:
    return DealRead(
        id=view.deal_id,
        item_id=view.item_id,
        giver_id=view.giver_id,
        receiver_id=view.receiver_id,
        status=view.status,
        accepted_at=view.accepted_at,
        giver_confirmed_at=view.giver_confirmed_at,
        receiver_confirmed_at=view.receiver_confirmed_at,
        disputed_at=view.disputed_at,
        settled_by=view.settled_by,
        post_dispute_opened_at=view.post_dispute_opened_at,
        post_dispute_resolved_at=view.post_dispute_resolved_at,
        post_dispute_outcome=view.post_dispute_outcome,
    )


@router.post("/deals/{deal_id}/resolve", response_model=DealRead, dependencies=[_DAROM])
async def resolve_deal(
    deal_id: int, outcome: DisputeOutcome, _mod: ModeratorUser, sm: SessionmakerDep
) -> DealRead:
    """Resolve a DISPUTED deal (T8). `outcome=giver` → settle (CREDIT, COMPLETED);
    `outcome=receiver` → refund + giver fraud penalty/ban (D-22). Idempotent per outcome.
    Invalid `outcome` → 422 (validation envelope)."""
    view = await deal_service.admin_resolve(sm, deal_id=deal_id, outcome=outcome)
    event = "deal:completed" if view.status == DealStatus.COMPLETED else "deal:resolved"
    base = {"type": event, "deal_id": view.deal_id, "item_id": view.item_id}
    if event == "deal:completed":
        # #13: giver-outcome resolve is a settled handover → role + the +N credit for the ceremony.
        await manager.send_to_user(view.giver_id, {**base, "role": "giver", "credit": view.credit})
        await manager.send_to_user(view.receiver_id, {**base, "role": "receiver"})
    else:
        await manager.send_to_user(view.giver_id, base)
        await manager.send_to_user(view.receiver_id, base)
    # Пуш ОБЕИМ (D-129 A4/A9): решение приходит «сверху», инициатора среди участников нет, и
    # обе стороны ждали вердикта. Идемпотентность на повторном resolve держит сам фанаут.
    await push_service.notify(
        sm,
        user_ids=[view.giver_id, view.receiver_id],
        event_type=event,
        entity_id=view.deal_id,
    )
    return _to_read(view)


@router.post(
    "/deals/{deal_id}/post-dispute/resolve", response_model=DealRead, dependencies=[_DAROM]
)
async def resolve_post_dispute(
    deal_id: int, outcome: PostDisputeOutcome, _mod: ModeratorUser, sm: SessionmakerDep
) -> DealRead:
    """D-59: вердикт по пост-спору авто-закрытой сделки. `rejected` → только штамп;
    `fraud_confirmed` → DEBIT обманщику (пол на нуле) + RELEASE получателю + D-22 штраф/бан.
    Сделка остаётся COMPLETED, Item — HANDED_OVER. Идемпотентен."""
    view = await deal_service.admin_resolve_post_dispute(sm, deal_id=deal_id, outcome=outcome)
    base = {
        "type": "deal:post_dispute_resolved",
        "deal_id": view.deal_id,
        "item_id": view.item_id,
        "outcome": view.post_dispute_outcome.value if view.post_dispute_outcome else None,
    }
    await manager.send_to_user(view.giver_id, base)
    await manager.send_to_user(view.receiver_id, base)
    await push_service.notify(
        sm,
        user_ids=[view.giver_id, view.receiver_id],
        event_type="deal:post_dispute_resolved",
        entity_id=view.deal_id,
    )
    return _to_read(view)


@router.get("/moderation/queue", response_model=list[ModerationQueueItem])
async def moderation_queue(
    _mod: ModeratorUser, sm: SessionmakerDep, storage: StorageDep, page: int = 1, limit: int = 20
) -> list[ModerationQueueItem]:
    """FIFO page of NEEDS_REVIEW items awaiting a human (D-27). Photos as presigned URLs."""
    limit = min(max(limit, 1), 50)
    offset = max(page - 1, 0) * limit
    views = await moderation_service.list_review_queue(sm, limit=limit, offset=offset)
    return [
        ModerationQueueItem(
            id=v.id,
            title=v.title,
            category_id=v.category_id,
            photos=[storage.url(k) for k in v.photos],
            declared_condition=v.declared_condition,
            confidence_category=v.confidence_category,
            confidence_condition=v.confidence_condition,
            moderation_meta=v.moderation_meta,
            resubmit_count=v.resubmit_count,
            created_at=v.created_at,
        )
        for v in views
    ]


def _f(meta: dict[str, Any], key: str) -> float | None:
    v = meta.get(key)
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None


@router.get("/moderation/audit", response_model=list[NeuroAuditItem])
async def neuro_audit(
    _mod: ModeratorUser,
    sm: SessionmakerDep,
    storage: StorageDep,
    page: int = 1,
    limit: int = 20,
    branch: str | None = Query(None, pattern="^(adult|kids)$"),
    status: ItemStatus | None = None,
    group_key: str | None = None,
) -> list[NeuroAuditItem]:
    """D-85: свежие вердикты нейромодерации — фото, баллы и рассуждение модели рядом.

    Только чтение. Разбор вердикта здесь ничего не меняет: чинить цену задним числом нельзя
    в принципе (`Item.price_points` — снимок на публикации, журнал баллов append-only, D-07),
    поэтому панель существует, чтобы НАКАПЛИВАТЬ основания для правки промпта, а не чтобы
    подкручивать отдельные вещи."""
    limit = min(max(limit, 1), 50)
    views = await moderation_service.list_neuro_audit(
        sm,
        limit=limit,
        offset=max(page - 1, 0) * limit,
        branch=branch,
        status=status,
        group_key=group_key,
    )
    out: list[NeuroAuditItem] = []
    for v in views:
        m = v.meta
        multi = m.get("multiple_items") or {}
        out.append(
            NeuroAuditItem(
                id=v.id,
                title=v.title,
                status=v.status,
                photos=[storage.url(k) for k in v.photos],
                created_at=v.created_at,
                category_name=v.category_name,
                group_key=v.group_key,
                base_price_points=v.base_price_points,
                condition=v.condition,
                declared_condition=v.declared_condition,
                price_points=v.price_points,
                condition_factor=condition_factor(v.condition) if v.condition else None,
                branch=m.get("branch"),
                visible_summary=m.get("visible_summary"),
                detected_group=m.get("detected_group") or m.get("suggested_group"),
                declared_group_match=m.get("declared_group_match"),
                reason_code=m.get("reason_code"),
                mismatch_kind=m.get("mismatch_kind"),
                rejected_reason=v.rejected_reason,
                confidence_category=_f(m, "confidence_category"),
                confidence_condition=_f(m, "confidence_condition"),
                confidence_declared_match=_f(m, "declared_match_confidence"),
                defect_flags=v.defect_flags,
                photo_issues=[x for x in (m.get("photo_issues") or []) if isinstance(x, str)],
                item_labels=[x for x in (multi.get("labels") or []) if isinstance(x, str)],
                visible_item_count=multi.get("visible_item_count"),
                vision_calls=m.get("vision_calls"),
                fallback=m.get("fallback"),
                resubmit_count=v.resubmit_count,
                meta=m,
            )
        )
    return out


async def _forget_reports(redis: Redis, item_id: int) -> None:
    """M5 (аудит ленты 2026-09-25): человек вернул вещь в ленту — жалобы до его решения
    рассмотрены. Иначе старая жалоба держала бы открытым гейт автоскрытия («дефект или жалоба»),
    и новая толпа «мимо» снимала бы одобренную вещь без единой новой жалобы. Сторож повторной
    перепроверки (`report:fired`) не трогаем: он бережёт платный вызов нейромодуля. Best-effort."""
    try:
        await redis.delete(feed_ranking.report_reporters_key(item_id))
    except Exception:  # noqa: BLE001 — вердикт модератора важнее уборки Valkey
        _log.warning("admin: report set reset failed (item %s)", item_id)


@router.post(
    "/moderation/items/{item_id}/approve",
    response_model=ItemModerationActionResult,
    dependencies=[_DAROM],
)
async def moderation_approve(
    item_id: int,
    body: ManualApproveIn,
    mod: ModeratorUser,
    sm: SessionmakerDep,
    redis: RedisDep,
) -> ItemModerationActionResult:
    """Moderator approves a NEEDS_REVIEW item → ACTIVE with condition + price (D-02, D-27).
    Idempotent by status (already-resolved → 422). Notifies the owner over WS."""
    owner_id, payload = await moderation_service.manual_approve(
        sm,
        item_id=item_id,
        moderator_id=mod.id,
        condition=body.condition,
        category_id=body.category_id,
    )
    await _forget_reports(redis, item_id)
    await manager.send_to_user(owner_id, payload)
    # Ручной вердикт — тот же пуш, что у автоматического (D-129 C1): для владелицы разницы нет,
    # а ждала она его дольше (очередь к человеку — это часы, а не секунды).
    await push_service.notify(
        sm, user_ids=[owner_id], event_type="item:moderated:active", entity_id=item_id
    )
    return ItemModerationActionResult(
        id=item_id, status=payload["status"], price_points=payload.get("price_points")
    )


@router.post(
    "/moderation/items/{item_id}/reject",
    response_model=ItemModerationActionResult,
    dependencies=[_DAROM],
)
async def moderation_reject(
    item_id: int, body: ManualRejectIn, mod: ModeratorUser, sm: SessionmakerDep
) -> ItemModerationActionResult:
    """Moderator rejects a NEEDS_REVIEW item → REJECTED with an enumerated reason (D-27).
    Idempotent by status. Notifies the owner over WS."""
    owner_id, payload = await moderation_service.manual_reject(
        sm, item_id=item_id, moderator_id=mod.id, reason=body.reason
    )
    await manager.send_to_user(owner_id, payload)
    await push_service.notify(
        sm, user_ids=[owner_id], event_type="item:moderated:rejected", entity_id=item_id
    )
    return ItemModerationActionResult(
        id=item_id, status=payload["status"], rejected_reason=payload.get("rejected_reason")
    )


@router.get("/moderation/live", response_model=list[LiveItemRow])
async def moderation_live(
    _mod: ModeratorUser,
    sm: SessionmakerDep,
    storage: StorageDep,
    page: int = 1,
    limit: int = 20,
    q: str | None = Query(None, max_length=80),
    taken_down: bool = False,
) -> list[LiveItemRow]:
    """D-103: вещи, которые пользователи видят ПРЯМО СЕЙЧАС, — очередь снятия.

    Отдельно от `/moderation/queue`: там вещь ждёт первого вердикта и никому не показана, здесь
    вердикт уже вынесен и вещь в обороте. Отдельно и от `/moderation/audit`: тот только читает —
    цену задним числом чинить нельзя в принципе (D-85), — а здесь единственное доступное действие
    как раз меняет мир.
    """
    limit = min(max(limit, 1), 50)
    views = await moderation_service.list_live_items(
        sm, limit=limit, offset=max(page - 1, 0) * limit, q=q, taken_down=taken_down
    )
    return [
        LiveItemRow(
            id=v.id,
            title=v.title,
            status=v.status,
            photos=[storage.url(k) for k in v.photos],
            price_points=v.price_points,
            category_name=v.category_name,
            owner_id=v.owner_id,
            created_at=v.created_at,
            activated_at=v.activated_at,
            live_deals=v.live_deals,
            disputed=v.disputed,
            giver_confirmed=v.giver_confirmed,
            favorites=v.favorites,
        )
        for v in views
    ]


@router.post(
    "/moderation/items/{item_id}/takedown", response_model=TakedownResultOut, dependencies=[_DAROM]
)
async def moderation_takedown(
    item_id: int, body: TakedownIn, mod: ModeratorUser, sm: SessionmakerDep, request: Request
) -> TakedownResultOut:
    """D-103: снять опубликованную вещь с причиной, которую хозяйка прочитает дословно.

    Рассылка идёт ТРЁМ разным аудиториям с тремя разными смыслами, и слить их нельзя:
    хозяйке — вердикт с причиной, получательницам оборвавшихся сделок — отмена (без текста
    причины: он написан про хозяйку и адресован ей), тем, у кого вещь лежала в избранном, —
    просто «карточки больше нет».
    """
    result = await deal_service.moderator_takedown_item(
        sm,
        item_id=item_id,
        moderator_id=mod.id,
        reason_code=body.reason.value,
        reason_text=body.reason_text,
        moderator_label=body.moderator_label,
        moderator_ip=_client_ip(request),
    )
    await manager.send_to_user(
        result.owner_id,
        {
            "type": "item:moderated",
            "item_id": item_id,
            "status": ItemStatus.REJECTED.value,
            "rejected_reason": body.reason_text,
            "reason_code": "moderator_takedown",
            # Ключи, на которые смотрят карточки восстановления, шлём пустыми ЯВНО: клиент
            # мержит payload в свою модель, и unmerged-остатки от прошлого вердикта включили бы
            # у снятой вещи чужую ветку с чипами «какую вещь отдаёшь».
            "clarify_options": [],
            "photo_issues": [],
            "suggested_group": None,
            "suggested_category_key": None,
            "mismatch_kind": None,
        },
    )
    for uid in result.receivers:
        await manager.send_to_user(uid, {"type": "deal:cancelled", "item_id": item_id})
    for uid in result.favoriters:
        await manager.send_to_user(uid, {"type": "item:withdrawn", "item_id": item_id})
    # Пуш владелице о снятии + получателям сорванных сделок. Избранщикам — нет (у них ничего не
    # разваливалось). `entity_id=0`: каскад идёт по вещи, id сделки сюда не доезжает.
    await push_service.notify(
        sm, user_ids=[result.owner_id], event_type="item:moderated:rejected", entity_id=item_id
    )
    if result.receivers:
        await push_service.notify(
            sm,
            user_ids=list(result.receivers),
            event_type="deal:cancelled",
            entity_id=0,
            dedup=f"item:{item_id}",
        )
    return TakedownResultOut(
        id=item_id,
        status=ItemStatus.REJECTED,
        rejected_reason=body.reason_text,
        cancelled_deals=result.cancelled_deals,
        released_points=result.released_points,
    )


@router.post(
    "/moderation/items/{item_id}/restore",
    response_model=ItemModerationActionResult,
    dependencies=[_DAROM],
)
async def moderation_restore(
    item_id: int, mod: ModeratorUser, sm: SessionmakerDep, redis: RedisDep
) -> ItemModerationActionResult:
    """D-103: вернуть в ленту вещь, снятую по ошибке или после удовлетворённого обжалования.

    Существует потому, что пересдача после takedown запрещена: без обратного хода ошибка
    модератора становилась бы приговором, который нечем отменить (UX-гейт 2026-08-18).
    Сделки не воскресают — вещь возвращается свободной.
    """
    owner_id = await deal_service.moderator_restore_item(sm, item_id=item_id, moderator_id=mod.id)
    await _forget_reports(redis, item_id)
    await manager.send_to_user(
        owner_id,
        {
            "type": "item:moderated",
            "item_id": item_id,
            "status": ItemStatus.ACTIVE.value,
            "reason_code": None,
        },
    )
    return ItemModerationActionResult(id=item_id, status=ItemStatus.ACTIVE)


# ---- Admin CRM (D-49 follow-up): shared-password login + dispute triage --------------------


@router.post("/login", response_model=AdminTokenOut)
async def admin_login(
    body: AdminLoginIn, request: Request, sm: SessionmakerDep, redis: RedisDep
) -> AdminTokenOut:
    """Shared-password → a moderator access token for the CRM (D-49). Per-IP rate-limited
    (brute-force guard), constant-time compare. Empty ADMIN_PASSWORD → 403 (panel disabled).

    D-139 (draft): с `login` в теле — именная учётка (`_login_with_login`); без него — прежний
    супер-путь, единственное изменение в котором — `tv` в токене (R-34)."""
    if body.login is not None:
        return await _login_with_login(body, request, sm, redis)
    await enforce(
        redis,
        [
            Window(
                f"rl:adminlogin:ip:{_client_ip(request)}",
                _settings.admin_login_ip_per_window,
                _settings.admin_login_ip_window_sec,
            )
        ],
    )
    if not _settings.admin_password:
        raise AppError("admin_login_disabled", "Вход в админку не настроен.", 403)
    # QS-M5 (B-65): compare BYTES — hmac.compare_digest raises TypeError on non-ASCII str inputs
    # (an unhandled 500, and a hard lock-out if ADMIN_PASSWORD ever contains Cyrillic/emoji).
    if not hmac.compare_digest(
        body.password.encode("utf-8"), _settings.admin_password.encode("utf-8")
    ):
        raise AppError("invalid_password", "Неверный пароль.", 401)
    async with sm() as session:
        user = await session.get(User, _settings.admin_user_id)
    if user is None or not user.is_moderator:
        # A real password but a missing/non-moderator admin_user_id is a config error, not the
        # caller's fault — but never mint a token that wouldn't pass the is_moderator gate anyway.
        raise AppError("admin_misconfigured", "Админ-пользователь не настроен.", 403)
    # D-87: заведён хотя бы один ключ — пароль сам по себе сессии больше не даёт. Проверяем
    # НАЛИЧИЕ ключей, а не флаг: иначе выключенный рубильник при заведённых ключах молча
    # откатывал бы вход к одному фактору.
    async with sm() as session:
        has_keys = await passkey_service.count_keys(session, _settings.admin_user_id) > 0
    if has_keys:
        return AdminTokenOut(
            mfa_required=True,
            pending_token=create_admin_pending_token(_settings.admin_user_id),
        )
    return AdminTokenOut(
        access_token=create_admin_access_token(
            _settings.admin_user_id, token_version=user.token_version
        )
    )


async def _login_with_login(
    body: AdminLoginIn, request: Request, sm: SessionmakerDep, redis: RedisDep
) -> AdminTokenOut:
    """D-139 (draft), R-17…R-19: вход именной учётки. Порядок фиксирован и одинаков во всех
    ветках: rate-limit → выборка → scrypt → сравнение → выдача. Неизвестный логин, отключённая
    учётка и неверный пароль — ОДИН 401 `invalid_credentials`; scrypt считается и на неизвестном
    логине (dummy-хеш), чтобы время ответа не выдавало существование."""
    ip = _client_ip(request)
    login = (body.login or "").strip().lower()
    login_key = hashlib.sha256(login.encode("utf-8")).hexdigest()
    await enforce(
        redis,
        [
            Window(
                f"rl:adminlogin:ip:{ip}",
                _settings.admin_login_ip_per_window,
                _settings.admin_login_ip_window_sec,
            ),
            # R-19: окно на логин считается для ЛЮБОГО логина, существующего или нет.
            Window(
                f"rl:adminlogin:login:{login_key[:16]}",
                _settings.admin_login_login_per_window,
                _settings.admin_login_login_window_sec,
            ),
        ],
    )
    auth = await admin_account_service.authenticate(sm, login=login, password=body.password)
    if auth is None:
        _log.info("admin login login=%s ip=%s outcome=bad_credentials", login_key[:8], ip)
        raise AppError("invalid_credentials", "Неверный логин или пароль.", 401)
    user = auth.user
    async with sm() as session:
        has_keys = await passkey_service.count_keys(session, user.id) > 0
    if has_keys:
        _log.info("admin login login=%s ip=%s outcome=mfa", login_key[:8], ip)
        return AdminTokenOut(mfa_required=True, pending_token=create_admin_pending_token(user.id))
    # Ключей нет — сессия одного пароля, годная только для enrollment (гейт R-26).
    await admin_account_service.touch_login(sm, user_id=user.id, ip=ip)
    _log.info("admin login login=%s ip=%s outcome=ok_enroll", login_key[:8], ip)
    return AdminTokenOut(
        access_token=create_admin_access_token(user.id, token_version=user.token_version),
        must_enroll_passkey=True,
    )


# ---- D-87: passkey как второй фактор ---------------------------------------------------------


async def _pending_admin_id(authorization: str | None, redis: Redis) -> int:
    """Владелец промежуточного токена (пароль принят, ключ ещё нет). Отдельный тип токена →
    ни одна обычная ручка его не примет; здесь он единственно и годится."""
    if not authorization or not authorization.lower().startswith("bearer "):
        raise AppError("unauthorized", "Начни вход заново.", 401)
    try:
        payload = decode_admin_pending(authorization[7:].strip())
    except jwt.InvalidTokenError as exc:
        raise AppError("unauthorized", "Начни вход заново.", 401) from exc
    jti = payload.get("jti")
    # Промежуточный токен одноразовый: погашённый при успехе jti нельзя предъявить второй раз.
    if isinstance(jti, str) and await redis.exists(admin_revoked_key(jti)):
        raise AppError("unauthorized", "Начни вход заново.", 401)
    return int(payload["sub"])


@router.post("/passkeys/verify/begin")
async def passkey_verify_begin(
    sm: SessionmakerDep,
    redis: RedisDep,
    authorization: Annotated[str | None, Header()] = None,
) -> dict[str, Any]:
    user_id = await _pending_admin_id(authorization, redis)
    async with sm() as session:
        # R-32: отключение в окне pending-токена не должно дать сессию.
        if await admin_account_service.is_disabled(session, user_id):
            raise AppError("unauthorized", "Начни вход заново.", 401)
        opts: dict[str, Any] = json.loads(
            await passkey_service.authentication_options(session, redis, _settings, user_id=user_id)
        )
    return opts


@router.post("/passkeys/verify/finish", response_model=AdminTokenOut)
async def passkey_verify_finish(
    body: PasskeyVerifyFinishIn,
    request: Request,
    sm: SessionmakerDep,
    redis: RedisDep,
    authorization: Annotated[str | None, Header()] = None,
) -> AdminTokenOut:
    user_id = await _pending_admin_id(authorization, redis)
    async with sm() as session, session.begin():
        # R-32: проверка `disabled_at` ДО выдачи access-токена.
        if await admin_account_service.is_disabled(session, user_id):
            raise AppError("unauthorized", "Начни вход заново.", 401)
        await passkey_service.authenticate_finish(
            session, redis, _settings, user_id=user_id, credential=body.credential
        )
        user = await session.get(User, user_id)
    if user is None:
        raise AppError("unauthorized", "Начни вход заново.", 401)
    # Гасим промежуточный токен: он сделал ровно одно дело и больше не должен работать.
    payload = decode_admin_pending((authorization or "")[7:].strip())
    jti, exp = payload.get("jti"), payload.get("exp")
    if isinstance(jti, str) and isinstance(exp, int):
        await redis.set(admin_revoked_key(jti), "1", ex=max(1, exp - int(time.time())))
    await admin_account_service.touch_login(sm, user_id=user_id, ip=_client_ip(request))  # R-46
    return AdminTokenOut(
        access_token=create_admin_access_token(
            user_id, token_version=user.token_version, with_passkey=True
        )
    )


@router.get("/passkeys", response_model=list[PasskeyOut])
async def passkeys_list(user: ModeratorUser, session: SessionDep) -> list[PasskeyOut]:
    keys = await passkey_service.list_keys(session, user.id)
    return [PasskeyOut.model_validate(k, from_attributes=True) for k in keys]


@router.post("/passkeys/register/begin")
async def passkey_register_begin(
    user: ModeratorUser, session: SessionDep, redis: RedisDep
) -> dict[str, Any]:
    opts: dict[str, Any] = json.loads(
        await passkey_service.registration_options(
            session, redis, _settings, user_id=user.id, user_name=user.name or "SWAP admin"
        )
    )
    return opts


@router.post("/passkeys/register/finish", response_model=PasskeyOut, status_code=201)
async def passkey_register_finish(
    body: PasskeyRegisterFinishIn, user: ModeratorUser, session: SessionDep, redis: RedisDep
) -> PasskeyOut:
    """D-139, R-27 (ревью 14 W-2 / security L-1): у ПРИГЛАШЁННОЙ учётки первый рабочий ключ
    гасит сессию одного пароля серверно — bump `tv` в той же транзакции, что и ключ. Иначе
    токен `amr=[pwd]`, выданный на accept, ещё 12 часов проходил бы allowlist enrollment и мог
    завести ВТОРОЙ ключ: утёкший до enrollment токен = постоянный ключ атакующего. Фронт после
    этого ответа и так делает logout и вход заново; его `POST /admin/logout` получит 401 — это
    ожидаемо. Супер-путь (строки в `admin_accounts` нет) не тронут — D-87."""
    acct = await admin_account_service.by_user_id(session, user.id)
    first_key = acct is not None and await passkey_service.count_keys(session, user.id) == 0
    key = await passkey_service.register_finish(
        session, redis, _settings, user_id=user.id, credential=body.credential, label=body.label
    )
    if first_key:
        await admin_account_service.bump_tv(session, user.id)
    await session.commit()
    return PasskeyOut.model_validate(key, from_attributes=True)


@router.post("/passkeys/{key_id}/disable", response_model=PasskeyOut)
async def passkey_disable(
    key_id: int, user: ModeratorUser, session: SessionDep, request: Request
) -> PasskeyOut:
    """Выключить ключ, не удаляя (owner 2026-08-22).

    Задача, которую это решает: пасскей — второй фактор, и гейт входа смотрит на НАЛИЧИЕ рабочих
    ключей. Первый же заведённый ключ запирал вход на всех остальных устройствах — пароль сам по
    себе сессии не даёт, а пройти челлендж там нечем. Владелец гасит ключ на устройстве, где он
    есть, заходит по паролю на втором и заводит там свой.

    Выключение последнего рабочего ключа РАЗРЕШЕНО, в отличие от удаления последнего: иначе
    выключатель не решал бы ту самую задачу, ради которой заведён. Это снимает второй фактор,
    поэтому пишется в журнал привилегированных действий — обратное включение не пишем, оно
    защиту возвращает.

    D-139 (draft), R-29: для ПРИГЛАШЁННОЙ учётки последний рабочий ключ выключить нельзя (409):
    у неё нет общего пароля и «второго устройства под ним» — второе устройство это
    синхронизированный passkey или второй ключ. Супер-путь — как было (owner 2026-08-22)."""
    if await admin_account_service.by_user_id(session, user.id) is not None:
        await admin_account_service.ensure_not_last_key(session, user_id=user.id, key_id=key_id)
    key = await passkey_service.set_key_enabled(
        session, user_id=user.id, key_id=key_id, enabled=False
    )
    audit_service.record(
        session,
        AdminAuditAction.PASSKEY_DISABLED,
        moderator_id=user.id,
        moderator_ip=_client_ip(request),
        target_type="admin_passkey",
        target_id=key_id,
        reason=f"label:{key.label}",
    )
    await session.commit()
    return PasskeyOut.model_validate(key, from_attributes=True)


@router.post("/passkeys/{key_id}/enable", response_model=PasskeyOut)
async def passkey_enable(key_id: int, user: ModeratorUser, session: SessionDep) -> PasskeyOut:
    """Вернуть ключ в строй. В журнал не пишем: действие ВОЗВРАЩАЕТ второй фактор, а журнал
    заведён под то, что защиту снимает или тратит деньги."""
    key = await passkey_service.set_key_enabled(
        session, user_id=user.id, key_id=key_id, enabled=True
    )
    await session.commit()
    return PasskeyOut.model_validate(key, from_attributes=True)


@router.delete("/passkeys/{key_id}", status_code=204, response_class=Response)
async def passkey_delete(key_id: int, user: ModeratorUser, session: SessionDep) -> Response:
    await passkey_service.delete_key(session, _settings, user_id=user.id, key_id=key_id)
    await session.commit()
    return Response(status_code=204)


@router.post("/logout", status_code=204, response_class=Response)
async def admin_logout(
    _user: ModeratorUser,
    redis: RedisDep,
    authorization: Annotated[str | None, Header()] = None,
) -> Response:
    """QS-M10 (B-65): revoke the current admin token server-side — denylist its jti until it would
    have expired — so «Выйти» (or a leaked/stolen token) stops working at once, not only at the 12h
    TTL. Best-effort: a token without a jti (legacy) just clears client-side."""
    if authorization and authorization.lower().startswith("bearer "):
        try:
            payload = decode_access_payload(authorization[7:].strip())
        except jwt.InvalidTokenError:
            payload = {}
        jti, exp = payload.get("jti"), payload.get("exp")
        if isinstance(jti, str) and isinstance(exp, int):
            await redis.set(admin_revoked_key(jti), "1", ex=max(1, exp - int(time.time())))
    return Response(status_code=204)


def _deal_item(row: AdminDealRow, storage: StorageProvider) -> AdminDealListItem:
    return AdminDealListItem(
        deal_id=row.deal_id,
        item_id=row.item_id,
        item_title=row.item_title,
        item_photo_url=storage.url(row.item_photo) if row.item_photo else None,
        giver=AdminDealParticipant(id=row.giver_id, name=row.giver_name),
        receiver=AdminDealParticipant(id=row.receiver_id, name=row.receiver_name),
        status=row.status,
        disputed_at=row.disputed_at,
        created_at=row.created_at,
        settled_by=row.settled_by,
        post_dispute_opened_at=row.post_dispute_opened_at,
        post_dispute_reason=row.post_dispute_reason,
        post_dispute_resolved_at=row.post_dispute_resolved_at,
        post_dispute_outcome=row.post_dispute_outcome,
    )


@router.get("/deals", response_model=list[AdminDealListItem])
async def list_deals(
    _mod: ModeratorUser,
    sm: SessionmakerDep,
    storage: StorageDep,
    status: DealStatus = DealStatus.DISPUTED,
    page: int = 1,
    limit: int = 20,
    post_disputed: bool = False,
) -> list[AdminDealListItem]:
    """The moderation queue — DISPUTED deals by default (the ones needing a decision), any status
    on request. Presigned item photo, both participants' names for triage.
    D-59: `post_disputed=true` → только открытые пост-споры (status игнорируется)."""
    limit = min(max(limit, 1), 50)
    offset = max(page - 1, 0) * limit
    rows = await admin_service.list_deals(
        sm, status=status, limit=limit, offset=offset, post_disputed=post_disputed
    )
    return [_deal_item(row, storage) for row in rows]


@router.get("/deals/{deal_id}", response_model=AdminDealDetail)
async def get_deal(
    deal_id: int, mod: ModeratorUser, sm: SessionmakerDep, storage: StorageDep
) -> AdminDealDetail:
    """One deal + the full chat transcript, so the moderator resolves on evidence (D-21) before
    POST /admin/deals/{id}/resolve.

    D-80: текст транскрипта отдаётся всегда, ФОТО — только при поводе (спор / открытый
    пост-спор / жалоба по этой сделке). Без повода кадры приходят в состоянии `hidden` и
    presigned-ссылка не выписывается вовсе: «не показали» и «не выдали ссылку» — разные вещи,
    и защищает только вторая.
    """
    row, messages, trigger = await admin_service.get_deal_detail(sm, deal_id=deal_id)
    photos = sum(1 for m in messages if m.image_key is not None)
    if photos:
        # Журнал доступа к приватным изображениям (ст. 19 ч. 2 + ПП-1119): кто, когда, что, по
        # какому поводу. Полноценная таблица аудита на альфе избыточна — модератор один, — но
        # «кто и когда смотрел переписку двух людей» должно восстанавливаться.
        #
        # ⚠️ Вход в CRM по общему паролю (D-50), поэтому в журнале окажется учётка, а не
        # человек. Пока модератор ровно один (владелец) это приемлемо; при втором нужны
        # индивидуальные учётки, иначе персонификация доступа фиктивна.
        _log.info(
            "admin: deal %s transcript read by moderator %s (photos=%d, trigger=%s)",
            deal_id,
            mod.id,
            photos,
            trigger or "none",
        )
    base = _deal_item(row, storage)
    return AdminDealDetail(
        **base.model_dump(),
        photo_access_trigger=trigger,
        messages=[
            build_chat_message_read(m, storage=storage, photo_visible=trigger is not None)
            for m in messages
        ],
    )


@router.delete(
    "/chat-messages/{message_id}/photo",
    status_code=204,
    response_class=Response,
    dependencies=[_DAROM],
)
async def remove_chat_photo(
    message_id: int,
    mod: ModeratorUser,
    sm: SessionmakerDep,
    storage: StorageDep,
    request: Request,
) -> Response:
    """Удалить ФОТО из сообщения чата, оставив само сообщение (D-80).

    Единственный путь физически убрать изображение. Пользователю такой кнопки нет: она позволила
    бы отправителю стереть улику раньше, чем получатель успеет пожаловаться. Идемпотентно —
    повтор на уже удалённом фото тоже 204.

    D-113 (ревью правок 2026-08-20): значение `CHAT_PHOTO_REMOVED` в enum'е и в миграции было, а
    писать его было некому — ручка ограничивалась `_log.info`, который Loki старит за 30 дней.
    Из всего набора привилегированных действий именно это — залезание в ЧУЖУЮ переписку и
    необратимое удаление объекта из неё — сильнее прочих требует ответа на вопрос «кто это
    сделал», и ровно оно оставалось вне журнала.
    """
    key = await admin_service.remove_message_photo(
        sm, storage, message_id=message_id, moderator_id=mod.id
    )
    # Пишем ПОСЛЕ успешного удаления и своей транзакцией — по той же причине, что и снос
    # посевного аккаунта выше: `remove_message_photo` держит сессию сам, и записи в его
    # транзакцию из роутера не подсунуть. `key is None` означает «фото уже не было» (повтор,
    # ретеншн успел раньше) — строки не пишем: журнал обязан идти за ФАКТОМ, а не за запросом,
    # иначе при разборе спора три идемпотентных повтора выглядят как три удаления.
    if key is not None:
        async with sm() as session, session.begin():
            audit_service.record(
                session,
                AdminAuditAction.CHAT_PHOTO_REMOVED,
                moderator_id=mod.id,
                moderator_ip=_client_ip(request),
                target_type="chat_message",
                target_id=message_id,
                # `reason` намеренно ПУСТОЙ. Соблазн положить сюда подпись к фото, текст
                # сообщения или ключ объекта велик, но журнал живёт 3 года — это была бы вторая
                # копия тех же ПД поверх уже принятых окон (чат 90 дней, фото чата 30), то есть
                # ровно то, ради чего фото и удаляют. Только идентификаторы.
            )
    _log.info(
        "admin: chat photo removed by moderator %s (message=%s, had_object=%s)",
        mod.id,
        message_id,
        key is not None,
    )
    return Response(status_code=204)


# ---- User reports (D-63, Play UGC): CRM queue + verdicts -------------------------------------


@router.get("/user-reports", response_model=list[AdminUserReportItem])
async def list_user_reports(
    _mod: ModeratorUser,
    sm: SessionmakerDep,
    storage: StorageDep,
    page: int = 1,
    limit: int = 20,
    resolved: bool = False,
) -> list[AdminUserReportItem]:
    """The user-report queue (open by default). Sort: targets with more UNIQUE reporters first
    (independent reporters ≈ a real problem, brigade-resistant), then newest. Both sides carry
    name + presigned avatar for triage."""
    limit = min(max(limit, 1), 50)
    offset = max(page - 1, 0) * limit
    rows = await user_block_service.list_reports(sm, resolved=resolved, limit=limit, offset=offset)
    return [
        AdminUserReportItem(
            id=r.id,
            reporter=AdminReportParticipant(
                id=r.reporter_id,
                name=r.reporter_name,
                avatar_url=storage.url(r.reporter_avatar) if r.reporter_avatar else None,
            ),
            target=AdminReportParticipant(
                id=r.target_id,
                name=r.target_name,
                avatar_url=storage.url(r.target_avatar) if r.target_avatar else None,
            ),
            reason=r.reason,
            note=r.note,
            created_at=r.created_at,
            reporter_count=r.reporter_count,
            resolved_at=r.resolved_at,
            resolution=r.resolution,
            source_deal_id=r.source_deal_id,
            source_message_id=r.source_message_id,
        )
        for r in rows
    ]


@router.post("/user-reports/{report_id}/resolve", status_code=204, response_class=Response)
async def resolve_user_report(
    report_id: int,
    body: UserReportResolveIn,
    mod: ModeratorUser,
    sm: SessionmakerDep,
    request: Request,
) -> Response:
    """Verdict on a user report (D-63). BANNED reuses the D-22 temp-ban: banned_until = now +
    fraud_ban_days (no new flag). One-shot — replaying a resolved report → 409 already_resolved."""
    await user_block_service.resolve_report(
        sm,
        report_id=report_id,
        moderator_id=mod.id,
        resolution=body.resolution,
        moderator_ip=_client_ip(request),
    )
    return Response(status_code=204)


# ---- Люди (owner 2026-08-23): карточка, вещи, бан ---------------------------------------------


def _user_list_item(r: admin_user_service.UserRow, storage: StorageProvider) -> AdminUserListItem:
    """Строка списка + подписанная ссылка на аватар. Ключ хранилища наружу не отдаём: ссылка
    живёт минуты, ключ — вечно."""
    return AdminUserListItem(
        id=r.id,
        phone=r.phone,
        name=r.name,
        avatar_url=storage.url(r.avatar_key) if r.avatar_key else None,
        city=r.city,
        district=r.district,
        rating=r.rating,
        created_at=r.created_at,
        banned_until=r.banned_until,
        is_seed=r.is_seed,
        is_moderator=r.is_moderator,
        deleted_at=r.deleted_at,
        items_live=r.items_live,
        items_total=r.items_total,
        deals_done=r.deals_done,
        tg=r.tg,
    )


@router.get("/users", response_model=list[AdminUserListItem])
async def list_users(
    _mod: ModeratorUser,
    sm: SessionmakerDep,
    storage: StorageDep,
    page: int = 1,
    limit: int = 30,
    q: str | None = Query(None, max_length=80),
    banned: bool = False,
    seed: bool = False,
    tg: bool = False,
) -> list[AdminUserListItem]:
    """Список людей, новыми вперёд. Поиск — сразу по номеру, имени и id (см. сервис)."""
    limit = min(max(limit, 1), 100)
    rows = await admin_user_service.list_users(
        sm,
        limit=limit,
        offset=max(page - 1, 0) * limit,
        q=q,
        banned_only=banned,
        include_seed=seed,
        tg_only=tg,
    )
    return [_user_list_item(r, storage) for r in rows]


@router.get("/users/stats/telegram", response_model=AdminTelegramStats)
async def users_telegram_stats(_mod: ModeratorUser, sm: SessionmakerDep) -> AdminTelegramStats:
    """Сколько людей достижимы через бота. Путь с сегментом `stats/` — чтобы он не конкурировал
    с `/users/{user_id}`: «stats» иначе попадёт в целочисленный параметр и вернёт 422."""
    st = await admin_user_service.telegram_stats(sm)
    return AdminTelegramStats(
        users_total=st.users_total, active=st.active, blocked=st.blocked, disabled=st.disabled
    )


@router.get("/users/{user_id}", response_model=AdminUserDetail)
async def get_user(
    user_id: int,
    _mod: ModeratorUser,
    sm: SessionmakerDep,
    storage: StorageDep,
) -> AdminUserDetail:
    """Карточка: профиль, согласия, баллы, счётчики сделок и ВСЕ вещи человека любого статуса."""
    full = await admin_user_service.get_user(sm, user_id)
    items = await admin_user_service.list_user_items(sm, user_id)
    base = _user_list_item(full.row, storage)
    return AdminUserDetail(
        **base.model_dump(),
        bio=full.bio,
        points=full.points,
        points_held=full.points_held,
        points_committed=full.points_committed,
        deals_live=full.deals_live,
        deals_disputed=full.deals_disputed,
        consent_given_at=full.consent_given_at,
        geo_consent=full.geo_consent,
        trans_border_consent=full.trans_border_consent,
        telegram_consent=full.telegram_consent,
        acq_source=full.acq_source,
        acq_campaign=full.acq_campaign,
        rating_penalty=full.rating_penalty,
        items=[
            AdminUserItemRow(
                id=i.id,
                title=i.title,
                status=i.status,
                price_points=i.price_points,
                photos=[storage.url(k) for k in i.photos],
                created_at=i.created_at,
                activated_at=i.activated_at,
            )
            for i in items
        ],
    )


@router.post("/users/{user_id}/ban", response_model=AdminUserBanOut)
async def ban_user(
    user_id: int,
    body: AdminUserBanIn,
    mod: ModeratorUser,
    sm: SessionmakerDep,
    request: Request,
) -> AdminUserBanOut:
    """Временный бан (D-22): `banned_until = now + N дней`, по умолчанию штатные fraud_ban_days.

    Границы бана — в докстринге `services/admin_user_service.py`: он отнимает ДЕЙСТВИЯ, а не вход.
    """
    until = await admin_user_service.set_ban(
        sm,
        user_id=user_id,
        moderator_id=mod.id,
        days=body.days if body.days is not None else get_settings().fraud_ban_days,
        reason=body.reason,
        moderator_ip=_client_ip(request),
    )
    return AdminUserBanOut(banned_until=until)


@router.post("/users/{user_id}/unban", response_model=AdminUserBanOut)
async def unban_user(
    user_id: int,
    body: AdminUserBanIn,
    mod: ModeratorUser,
    sm: SessionmakerDep,
    request: Request,
) -> AdminUserBanOut:
    """Снять бан досрочно. Пишется в журнал наравне с самим баном — это действие УБИРАЕТ защиту."""
    await admin_user_service.set_ban(
        sm,
        user_id=user_id,
        moderator_id=mod.id,
        days=None,
        reason=body.reason,
        moderator_ip=_client_ip(request),
    )
    return AdminUserBanOut(banned_until=None)


# ---- Feedback «Написать нам» (D-72) + ответы команды (D-128): CRM triage queue ---------------


@router.get("/feedback", response_model=list[AdminFeedbackItem])
async def list_feedback(
    _mod: ModeratorUser,
    sm: SessionmakerDep,
    status: FeedbackStatus | None = None,
    kind: FeedbackKind | None = None,
    page: int = 1,
    limit: int = 20,
) -> list[AdminFeedbackItem]:
    """The feedback queue. No `status` → the OPEN queue (NEW+SEEN), mirroring /admin/user-reports'
    default-open behaviour; a `status`/`kind` filters. Same page/limit clamp; newest-first.

    D-128: каждая строка несёт ветку ответов (с автором — это аудит «кто отвечал») и флаг
    `user_deleted`. Флаг не косметика: аккаунт удаляется мягко, вход человеку закрыт, и ответ
    ему писать бессмысленно — модератор должен видеть это ДО того, как потратит время."""
    limit = min(max(limit, 1), 50)
    offset = max(page - 1, 0) * limit
    rows = await feedback_service.list_feedback(
        sm, status=status, kind=kind, limit=limit, offset=offset
    )
    return [
        AdminFeedbackItem(
            id=r.id,
            user_id=r.user_id,
            user_name=r.user_name,
            user_deleted=r.user_deleted,
            kind=r.kind,
            text=r.text,
            app_version=r.app_version,
            platform=r.platform,
            status=r.status,
            created_at=r.created_at,
            resolved_at=r.resolved_at,
            replies=[
                AdminFeedbackReplyItem(
                    id=x.id,
                    text=x.text,
                    created_at=x.created_at,
                    author_id=x.author_id,
                    author_name=x.author_name,
                )
                for x in r.replies
            ],
        )
        for r in rows
    ]


@router.post("/feedback/{feedback_id}/status", status_code=204, response_class=Response)
async def set_feedback_status(
    feedback_id: int, body: FeedbackStatusIn, _mod: ModeratorUser, sm: SessionmakerDep
) -> Response:
    """Move a feedback row forward (NEW → SEEN → DONE). A non-forward move → 409 (forward-only)."""
    await feedback_service.set_status(sm, feedback_id=feedback_id, status=body.status)
    return Response(status_code=204)


@router.post("/feedback/{feedback_id}/reply", status_code=201)
async def reply_feedback(
    feedback_id: int,
    body: FeedbackReplyIn,
    mod: ModeratorUser,
    sm: SessionmakerDep,
    request: Request,
) -> AdminFeedbackReplyCreated:
    """D-128: ответить автору обращения. Односторонний канал — юзер читает, но не отвечает.

    Одна транзакция: вставка реплики + NEW → SEEN (ответ и есть просмотр; требовать до него
    отдельный клик значит гарантированно получить очередь, где статус врёт). SEEN/DONE не
    трогаем — forward-only не нарушаем, ответ на закрытое разрешён.

    WS — ПОСЛЕ коммита и best-effort, по образцу `item:moderated`: сокет может быть отключён, и
    молчащий сокет не повод откатывать записанный ответ. Клиент досогласуется рефетчем списка.
    С D-129 туда же добавлен пуш (категория «Сообщения», не «Моя одежда»: человек, выключивший
    уведомления про вещи, не должен из-за этого пропустить ответ на СВОЁ обращение).

    D-113 (гейт-прогон 2026-08-30): пишем в журнал модератора. Запись делает сам сервис — там
    открыта транзакция вставки, а журнал обязан ехать ТЕМ ЖЕ коммитом; роутер отдаёт только IP,
    единственное, что различает операторов при общем пароле CRM (D-49).
    """
    result = await feedback_service.add_reply(
        sm,
        feedback_id=feedback_id,
        author_id=mod.id,
        text=body.text,
        moderator_ip=_client_ip(request),
    )
    await manager.send_to_user(
        result.user_id,
        {
            "type": "feedback:replied",
            "feedback_id": result.feedback_id,
            "reply_id": result.reply_id,
        },
    )
    await push_service.notify(
        sm,
        user_ids=[result.user_id],
        event_type="feedback:replied",
        entity_id=result.feedback_id,
        dedup=str(result.reply_id),
    )
    return AdminFeedbackReplyCreated(
        id=result.reply_id,
        feedback_id=result.feedback_id,
        text=body.text,
        created_at=result.created_at,
        author_id=mod.id,
        author_name=mod.name or NO_AUTHOR_LABEL,
        status=result.status,
    )


# ---- Заявки на вывоз «Заберём и выложим сами» (D-78): CRM-очередь ----------------------------


@router.get("/pickup-requests", response_model=list[AdminPickupRequestItem])
async def list_pickup_requests(
    _mod: ModeratorUser,
    sm: SessionmakerDep,
    status: PickupRequestStatus | None = None,
    # Город — свободный текст (лендинг сегодня отдаёт одну Казань), сравнение регистро-
    # независимое в сервисе. Потолок = ширине колонки: длиннее заведомо ничего не найдёт.
    city: Annotated[str | None, Query(max_length=80)] = None,
    page: int = 1,
    limit: int = 20,
) -> list[AdminPickupRequestItem]:
    """Очередь заявок на выездной сбор. Без `status` — ОТКРЫТАЯ очередь (NEW+CONTACTED+
    SCHEDULED), как у /admin/feedback и /admin/user-reports; тот же clamp page/limit,
    newest-first.

    Телефон отдаётся ЗДЕСЬ и только здесь: по нему модератор перезванивает. Ни в логи, ни в
    AnalyticsEvent он не попадает (D-60).
    """
    limit = min(max(limit, 1), 50)
    offset = max(page - 1, 0) * limit
    rows = await pickup_service.list_requests(
        sm, status=status, city=city, limit=limit, offset=offset
    )
    return [
        AdminPickupRequestItem(
            id=r.id,
            public_ref=r.public_ref,
            contact_name=r.contact_name,
            phone=r.phone,
            city=r.city,
            district=r.district,
            items_estimate=r.items_estimate,
            comment=r.comment,
            status=r.status,
            captcha_unavailable=r.captcha_unavailable,
            matched_user=(
                AdminPickupMatchedUser(id=r.matched_user_id, name=r.matched_user_name)
                if r.matched_user_id is not None
                else None
            ),
            created_at=r.created_at,
            contacted_at=r.contacted_at,
            scheduled_for=r.scheduled_for,
            resolved_at=r.resolved_at,
            decline_reason=r.decline_reason,
        )
        for r in rows
    ]


@router.post(
    "/pickup-requests/{request_id}/status",
    status_code=204,
    response_class=Response,
    dependencies=[_DAROM],
)
async def set_pickup_request_status(
    request_id: int, body: PickupStatusIn, _mod: ModeratorUser, sm: SessionmakerDep
) -> Response:
    """Двинуть заявку вперёд (NEW → CONTACTED → SCHEDULED → COMPLETED) или отказать (DECLINED
    из любого нетерминального). Не-форвард и переход из терминального → 409, DECLINED без
    причины → 422. Гард целиком в pickup_service: маршрут обязан быть одинаковым и для CRM, и
    для будущего воркера."""
    await pickup_service.set_status(
        sm,
        request_id=request_id,
        status=body.status,
        decline_reason=body.decline_reason,
        scheduled_for=body.scheduled_for,
    )
    return Response(status_code=204)


# ---- Коррекция баланса примерок (аудит 2.7) --------------------------------------------------


@router.post("/billing/adjust", response_model=AdminAdjustOut)
async def adjust_credits(
    body: AdminAdjustIn, mod: SuperAdminUser, sm: SessionmakerDep, request: Request
) -> AdminAdjustOut:
    """Вернуть или снять примерки по обращению в поддержку.

    D-139, R-42: только супер-админ — единственное место, где оператор двигает ЧУЖИЕ деньги.

    Нужна, чтобы оферта была исполнима: п. 5.2 обещает восстановить единицу за дефектный
    результат, п. 2.10 — за неоказанную услугу, а единственная кредитующая операция кроме
    покупки (`revert_spend`) привязана к ключу, живущему только внутри HTTP-запроса. По
    обращению через неделю восстанавливать было нечего.

    Идемпотентность — по номеру обращения: повтор с тем же `ticket` баланс не двигает.
    """
    wallet = CreditWallet.LOOK if body.wallet == "look" else CreditWallet.TRYON
    # id модератора в ключ НЕ входит (ревью D-76): иначе два модератора по одному обращению
    # начислили бы дважды. Кто сделал коррекцию — видно в логе billing_service.
    _log.info(
        "admin: коррекция баланса mod=%s user=%s %+d ticket=%s",
        mod.id,
        body.user_id,
        body.amount,
        body.ticket,
    )
    balance = await billing_service.admin_adjust(
        sm,
        _settings,
        user_id=body.user_id,
        amount=body.amount,
        ticket=body.ticket,
        wallet=wallet,
        moderator_id=mod.id,
        moderator_ip=_client_ip(request),
    )
    return AdminAdjustOut(user_id=body.user_id, wallet=body.wallet, balance=balance)


# ---- D-86: посевные («сервисные») аккаунты -------------------------------------------------
# Владелец собирает вещи на выездном расхламлении и публикует их все с одного аккаунта; в ленте
# это выглядит так, будто отдаёт один человек. Посевные дают разнообразие, оставаясь честными:
# флаг `is_seed` ВИДЕН пользователю — приложение рисует пометку «сервисный профиль».
#
# Здесь ТОЛЬКО то, чего нельзя сделать пользовательской ручкой. Имя, био, аватар и точка на
# карте правятся обычными `/users/me*` через seed-токен: там живут склонение падежей, валидация
# города и конвейер картинок с EXIF-strip, и второй копии у них быть не должно.


def _seed_item(
    user: User, storage: StorageProvider, counts: tuple[int, int, int, int]
) -> SeedAccountItem:
    return SeedAccountItem(
        id=user.id,
        # Слаг ТОЛЬКО из служебного телефона. Если аккаунт помечен посевным в обход формы
        # (миграция, ручной UPDATE), в `phone` лежит настоящий номер — и подстановка его
        # сюда вывела бы телефон человека в список CRM. Пусто честнее.
        slug=(
            user.phone.removeprefix(seed_service.SEED_PHONE_PREFIX)
            if seed_service.is_seed_phone(user.phone)
            else ""
        ),
        name=user.name,
        bio=user.bio,
        avatar_url=storage.url(user.avatar_url) if user.avatar_url else None,
        city=user.city,
        district=user.district,
        lat=user.lat,
        lon=user.lon,
        rating=user.rating,
        disabled_at=user.seed_disabled_at,
        created_at=user.created_at,
        items_active=counts[0],
        items_total=counts[1],
        deals_live=counts[2],
        deals_done=counts[3],
    )


@router.get("/seed-accounts", response_model=list[SeedAccountItem])
async def list_seed_accounts(
    _mod: ModeratorUser, sm: SessionmakerDep, storage: StorageDep
) -> list[SeedAccountItem]:
    async with sm() as session:
        rows = await seed_service.list_all(session)
    return [_seed_item(u, storage, (a, t, live, done)) for u, a, t, live, done in rows]


# Волна 7 (security L5): заводить посев и входить в него — только при живом Даром; пауза и
# удаление остаются (они снижают риск, а не добавляют).
@router.post(
    "/seed-accounts", response_model=SeedAccountItem, status_code=201, dependencies=[_DAROM]
)
async def create_seed_account(
    body: SeedAccountCreate, mod: ModeratorUser, sm: SessionmakerDep, storage: StorageDep
) -> SeedAccountItem:
    """Завести посевной аккаунт. Дальше профиль и аватар — через seed-токен обычными ручками."""
    async with sm() as session, session.begin():
        user = await seed_service.create(
            session, _settings, slug=body.slug, name=body.name, city=body.city, bio=body.bio
        )
        created = _seed_item(user, storage, (0, 0, 0, 0))
    _log.info(
        "admin: заведён посевной аккаунт mod=%s seed=%s slug=%s", mod.id, created.id, body.slug
    )
    return created


@router.post("/seed-accounts/{seed_id}/pause", response_model=SeedAccountItem)
async def pause_seed_account(
    seed_id: int, mod: ModeratorUser, sm: SessionmakerDep, storage: StorageDep
) -> SeedAccountItem:
    """Пауза: новые токены не выдаются и публиковать нельзя. Уже опубликованные вещи и живые
    сделки НЕ трогаются — иначе оборвались бы договорённости с реальными людьми."""
    return await _set_seed_disabled(seed_id, mod, sm, storage, disabled=True)


@router.post("/seed-accounts/{seed_id}/resume", response_model=SeedAccountItem)
async def resume_seed_account(
    seed_id: int, mod: ModeratorUser, sm: SessionmakerDep, storage: StorageDep
) -> SeedAccountItem:
    return await _set_seed_disabled(seed_id, mod, sm, storage, disabled=False)


async def _set_seed_disabled(
    seed_id: int,
    mod: User,
    sm: async_sessionmaker[AsyncSession],
    storage: StorageProvider,
    *,
    disabled: bool,
) -> SeedAccountItem:
    async with sm() as session, session.begin():
        user = await seed_service.set_disabled(session, seed_id, disabled=disabled)
        counts = next(
            (
                (a, t, live, done)
                for u, a, t, live, done in await seed_service.list_all(session)
                if u.id == seed_id
            ),
            (0, 0, 0, 0),
        )
        item = _seed_item(user, storage, counts)
    _log.info(
        "admin: посевной аккаунт %s mod=%s seed=%s",
        "на паузе" if disabled else "снят с паузы",
        mod.id,
        seed_id,
    )
    return item


@router.delete("/seed-accounts/{seed_id}", status_code=204, response_class=Response)
async def delete_seed_account(
    seed_id: int,
    mod: SuperAdminUser,
    sm: SessionmakerDep,
    storage: StorageDep,
    redis: RedisDep,
    request: Request,
) -> Response:
    """Полное сворачивание. Переиспользует общий `delete_account`: он же отдаёт 409 при живой
    сделке и форсит открытые вещи в REJECTED — для удаления это верно, для паузы нет.

    D-139, R-42: только супер-админ — необратимо, уносит вещи и историю. Пауза и выдача токена
    (`SEED_TOKEN_ISSUED`) остаются у обычного оператора."""
    async with sm() as session:
        await seed_service.get_seed(session, seed_id)  # 404, если это не посевной аккаунт
    await account_service.delete_account(sm, user_id=seed_id, storage=storage)
    # Security 24.09 L-3: то же, что `DELETE /users/me` — память шторки Shop не ждёт TTL.
    await shop_profile.forget(redis, seed_id)
    # D-113: пишем ПОСЛЕ успешного удаления и своей транзакцией — `delete_account` управляет
    # сессией сам, а строка журнала не должна появиться, если удаление отвалилось на 409.
    async with sm() as session, session.begin():
        audit_service.record(
            session,
            AdminAuditAction.SEED_ACCOUNT_DELETED,
            moderator_id=mod.id,
            moderator_ip=_client_ip(request),
            target_type="user",
            target_id=seed_id,
        )
    _log.info("admin: удалён посевной аккаунт mod=%s seed=%s", mod.id, seed_id)
    return Response(status_code=204)


@router.post("/seed-accounts/{seed_id}/token", response_model=SeedTokenOut, dependencies=[_DAROM])
async def issue_seed_token(
    seed_id: int, mod: ModeratorUser, sm: SessionmakerDep, redis: RedisDep, request: Request
) -> SeedTokenOut:
    """Выдать доступ к посевному аккаунту. Дальше CRM ходит ОБЫЧНЫМИ ручками приложения.

    Именно поэтому здесь нет ни одной копии пользовательской логики: публикация вещи, чат и
    правка профиля идут ровно тем же путём, что с телефона, — со всеми проверками, квотами,
    нейромодерацией и конвейером картинок. Дубликат этого кода однажды разъехался бы с
    оригиналом, и расхождение вылезло бы уже на живых пользователях.

    Ограничения (BA-гейт): только `is_seed`, только не на паузе, только access без refresh,
    и РОВНО ОДИН живой токен на аккаунт — новая выдача мгновенно убивает предыдущий. Иначе
    «короткий срок жизни» обесценивается тихим перевыпуском в фоне, а копии доступа копятся.
    """
    async with sm() as session:
        user = await seed_service.get_seed(session, seed_id)
        if user.seed_disabled_at is not None:
            raise AppError("seed_paused", "Аккаунт на паузе — снимите паузу.", 409)
        token = create_seed_access_token(
            user.id, token_version=user.token_version, moderator_id=mod.id
        )
    ttl = _settings.seed_token_ttl_min * 60
    await redis.set(seed_token_key(user.id), decode_access_payload(token)["jti"], ex=ttl)
    # D-113: выдача доступа к чужому (пусть и служебному) аккаунту — привилегированное действие.
    # Сам токен в журнал, как и в лог, не попадает НИКОГДА: пишем только факт, кому и кем.
    async with sm() as session, session.begin():
        audit_service.record(
            session,
            AdminAuditAction.SEED_TOKEN_ISSUED,
            moderator_id=mod.id,
            moderator_ip=_client_ip(request),
            target_type="user",
            target_id=seed_id,
            amount=_settings.seed_token_ttl_min,
        )
    # Токен в лог не пишем никогда — только факт выдачи и кому.
    _log.info("admin: выдан доступ к посевному аккаунту mod=%s seed=%s", mod.id, seed_id)
    return SeedTokenOut(access_token=token, expires_in=ttl)


# ---- D-88: адресаты служебных уведомлений в Telegram -----------------------------------------


async def _target_out(session: AsyncSession, t: OpsNotifyTarget) -> OpsNotifyTargetOut:
    """Живость канала считается на ЧТЕНИИ, а не хранится: привязка могла умереть после
    добавления (человек нажал /stop, снял галку в профиле, перелинковал чат к другому
    аккаунту), и список, который об этом молчит, врёт о работоспособности канала."""
    name: str | None = None
    deliverable = t.kind == OpsNotifyTargetKind.CHAT and t.chat_id is not None
    if t.user_id is not None:
        user = await session.get(User, t.user_id)
        name = user.name if user else None
        link = await session.get(TelegramLink, t.user_id)
        deliverable = bool(
            user
            and user.is_moderator
            and user.telegram_consent
            and link
            and link.state == TelegramLinkState.ACTIVE
            and link.chat_id
        )
    return OpsNotifyTargetOut(
        id=t.id,
        kind=t.kind.value,
        user_id=t.user_id,
        name=name,
        enabled=t.enabled,
        deliverable=deliverable,
        last_sent_at=t.last_sent_at,
        last_error=t.last_error,
        last_error_at=t.last_error_at,
        created_at=t.created_at,
    )


@router.get("/notify-targets", response_model=list[OpsNotifyTargetOut])
async def notify_targets_list(_mod: ModeratorUser, session: SessionDep) -> list[OpsNotifyTargetOut]:
    rows = list(await session.scalars(select(OpsNotifyTarget).order_by(OpsNotifyTarget.id)))
    return [await _target_out(session, t) for t in rows]


@router.get("/notify-targets/candidates", response_model=list[OpsNotifyCandidate])
async def notify_target_candidates(
    _mod: ModeratorUser, session: SessionDep, q: str | None = None
) -> list[OpsNotifyCandidate]:
    """Поиск по людям с живой привязкой бота. Не-модераторы показываются, но с `can_add=false`
    и объяснением в интерфейсе — прятать их значило бы делать вид, что поиск сломан."""
    found = await ops_notify_admin.search_candidates(session, q=q)
    return [
        OpsNotifyCandidate(user_id=u.id, name=u.name, is_moderator=is_mod, can_add=is_mod)
        for u, is_mod in found
    ]


@router.post("/notify-targets", response_model=OpsNotifyTargetOut, status_code=201)
async def notify_target_add(
    body: OpsNotifyTargetCreate, user: ModeratorUser, session: SessionDep
) -> OpsNotifyTargetOut:
    target = await ops_notify_admin.add_moderator_target(
        session, user_id=body.user_id, created_by=user.id
    )
    out = await _target_out(session, target)
    await session.commit()
    return out


async def _forbid_last_live_target(session: AsyncSession, target: OpsNotifyTarget) -> None:
    """Последний ВКЛЮЧЁННЫЙ адресат не выключается и не удаляется (tester-gate 2026-08-19): один
    клик иначе гасит ops-алертинг целиком, и отказ проявляется ТИШИНОЙ."""
    if not target.enabled:
        return
    # Подпись волны 0 (security L-8): строки включённых — под FOR UPDATE, а не голый count.
    # Два параллельных выключения двух последних адресатов иначе оба видели «живых двое» и
    # оставляли ноль. Второй теперь ждёт первого и пересчитывает уже без выключенного им строки
    # (READ COMMITTED перепроверяет WHERE у заблокированных строк). Порядок по id — без дедлоков.
    live = list(
        await session.scalars(
            select(OpsNotifyTarget.id)
            .where(OpsNotifyTarget.enabled.is_(True))
            .order_by(OpsNotifyTarget.id)
            .with_for_update()
        )
    )
    if target.id not in live:
        return  # параллельный запрос уже выключил его
    if len(live) <= 1:
        raise AppError(
            "notify_target_last_one",
            "Это последний включённый адресат. Заведи второй, прежде чем выключать или удалять "
            "этот — иначе служебные уведомления перестанут приходить совсем.",
            409,
        )


@router.patch("/notify-targets/{target_id}", response_model=OpsNotifyTargetOut)
async def notify_target_patch(
    target_id: int,
    body: OpsNotifyTargetPatch,
    mod: ModeratorUser,
    session: SessionDep,
    request: Request,
) -> OpsNotifyTargetOut:
    """Включить или выключить адресата служебных уведомлений.

    Включение — любой модератор. Выключение — как удаление (HR5 2026-10-19, M-4): только
    супер-админ и не последнего включённого. Раньше PATCH обходил оба гарда DELETE, и
    приглашённый оператор (или утёкшая сессия) мог молча погасить весь ops-алертинг.
    """
    target = await ops_notify_admin.get_target(session, target_id)
    if target.enabled and not body.enabled:
        if not admin_account_service.is_superadmin(mod, get_settings()):
            raise AppError("forbidden", "Выключать адресатов может только владелец.", 403)
        await _forbid_last_live_target(session, target)
    if target.enabled != body.enabled:
        audit_service.record(
            session,
            AdminAuditAction.NOTIFY_TARGET_TOGGLED,
            moderator_id=mod.id,
            moderator_ip=_client_ip(request),
            target_type="notify_target",
            target_id=target_id,
            reason="on" if body.enabled else "off",
        )
    target.enabled = body.enabled
    out = await _target_out(session, target)
    await session.commit()
    return out


@router.delete("/notify-targets/{target_id}", status_code=204, response_class=Response)
async def notify_target_delete(
    target_id: int, mod: SuperAdminUser, session: SessionDep, request: Request
) -> Response:
    """Удалить адресата служебных уведомлений.

    D-139, R-42: только супер-админ — отказ ops-алертинга проявляется тишиной.

    Последнего ВКЛЮЧЁННОГО удалить нельзя (tester-gate 2026-08-19): один клик иначе выключает
    ops-алертинг целиком, и отказ проявляется ТИШИНОЙ — ровно тем, что невозможно заметить.
    Тот же гард уже стоит на пасскеях (`passkey_service.delete_key`), здесь его просто не было.
    """
    target = await ops_notify_admin.get_target(session, target_id)
    await _forbid_last_live_target(session, target)
    audit_service.record(
        session,
        AdminAuditAction.NOTIFY_TARGET_DELETED,
        moderator_id=mod.id,
        moderator_ip=_client_ip(request),
        target_type="notify_target",
        target_id=target_id,
        reason=f"kind:{target.kind.value}",
    )
    await session.delete(target)
    await session.commit()
    return Response(status_code=204)


@router.post("/notify-targets/test", status_code=200)
async def notify_target_test(
    _mod: ModeratorUser, sm: SessionmakerDep, redis: RedisDep
) -> dict[str, int]:
    """Отправить тестовое сообщение по всем включённым целям.

    Не формальность: без этой кнопки первую проверку канала делает боевая заявка — то есть
    выясняется, что уведомления не доходят, ровно в тот момент, когда они были нужны."""
    sent = await ops_notify.send(
        sm, redis, _settings, event=ops_notify.OpsEvent.TEST, entity_id=0, payload={}
    )
    return {"sent": sent}
