"""Admin CRM contract (D-49 follow-up) — shared-password login + dispute triage. Backend is the
source of truth; frontend-admin mirrors these."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field

from app.models.enums import DealStatus, UserReportReason, UserReportResolution
from app.schemas.deal import ChatMessageRead


class AdminLoginIn(BaseModel):
    # QS-L4 (B-65): bound the login field so a multi-MB body can't be parsed before the
    # (rate-limited) compare. A real ADMIN_PASSWORD is a few dozen chars.
    password: str = Field(max_length=256)


class AdminTokenOut(BaseModel):
    """A moderator access token (12h). The CRM stores it and sends it as the bearer; all /admin/*
    stay gated by is_moderator server-side.

    D-87: когда у учётки заведён passkey, пароль сам по себе сессии больше не даёт — приходит
    `mfa_required=true` и короткий `pending_token`, которым можно только подтвердить ключ."""

    access_token: str | None = None
    mfa_required: bool = False
    pending_token: str | None = None


class PasskeyOut(BaseModel):
    id: int
    label: str
    # Ключ синхронизируется в облако или живёт в железе. Разница не косметическая: несинхро-
    # низированный умирает вместе с устройством, поэтому показывается человеку, а не только логу.
    backed_up: bool
    created_at: datetime
    last_used_at: datetime | None
    # None — ключ работает; дата — выключен и в проверке входа не участвует.
    disabled_at: datetime | None


class PasskeyRegisterFinishIn(BaseModel):
    label: str = Field(min_length=1, max_length=60)
    credential: dict[str, Any]


class PasskeyVerifyFinishIn(BaseModel):
    credential: dict[str, Any]


class AdminDealParticipant(BaseModel):
    id: int
    name: str | None


class AdminDealListItem(BaseModel):
    """One deal in the moderation list. `item_photo_url` is presigned in the router."""

    deal_id: int
    item_id: int
    item_title: str
    item_photo_url: str | None
    giver: AdminDealParticipant
    receiver: AdminDealParticipant
    status: DealStatus
    disputed_at: datetime | None
    created_at: datetime
    # D-59: пост-спор авто-закрытой сделки (модераторская очередь, вкладка в CRM).
    settled_by: str | None = None
    post_dispute_opened_at: datetime | None = None
    post_dispute_reason: str | None = None
    post_dispute_resolved_at: datetime | None = None
    post_dispute_outcome: str | None = None


class AdminDealDetail(AdminDealListItem):
    """Deal + the full chat transcript, so the moderator resolves the dispute on evidence (D-21)."""

    messages: list[ChatMessageRead]
    # D-80: повод, по которому модератору показаны ФОТО из переписки («dispute» / «post_dispute»
    # / «report»), либо None — тогда кадры приходят скрытыми. CRM показывает это явно, чтобы
    # модератор видел не «фото сломались», а «оснований смотреть нет».
    photo_access_trigger: str | None = None


# ---- User reports (D-63, Play UGC) -----------------------------------------------------------


class AdminReportParticipant(BaseModel):
    """Either side of a user report (reporter / target). `avatar_url` is presigned in the
    router (the column stores an opaque storage key)."""

    id: int
    name: str | None
    avatar_url: str | None


class AdminUserReportItem(BaseModel):
    """One report in the CRM queue. `reporter_count` = UNIQUE reporters on this target — the
    primary sort key (more independent reporters → higher in the queue)."""

    id: int
    reporter: AdminReportParticipant
    target: AdminReportParticipant
    reason: UserReportReason
    note: str | None
    created_at: datetime
    reporter_count: int
    resolved_at: datetime | None
    resolution: UserReportResolution | None
    # D-80: якорь жалобы из чата. Оба поля null у обычной жалобы с профиля.
    source_deal_id: int | None = None
    source_message_id: int | None = None


class UserReportResolveIn(BaseModel):
    """Verdict on a report. BANNED reuses the D-22 temp-ban (banned_until = now +
    fraud_ban_days); replay of a resolved report → 409 already_resolved."""

    resolution: UserReportResolution


# ── D-88: адресаты служебных уведомлений в Telegram ────────────────────────────────────────


class OpsNotifyCandidate(BaseModel):
    """Кандидат в адресаты. `can_add=false` у не-модератора — интерфейс показывает его, но с
    объяснением, а не прячет: «я же знаю, что он привязал бота» иначе читается как поломка."""

    user_id: int
    name: str | None
    is_moderator: bool
    can_add: bool


class OpsNotifyTargetOut(BaseModel):
    id: int
    kind: str
    user_id: int | None
    name: str | None
    enabled: bool
    # Привязка могла умереть после добавления (юзер нажал /stop, снял галку, перелинковал чат).
    # Проверяется на чтении, а не хранится: иначе список врёт о живости канала.
    deliverable: bool
    last_sent_at: datetime | None
    last_error: str | None
    last_error_at: datetime | None
    created_at: datetime


class OpsNotifyTargetCreate(BaseModel):
    user_id: int


class OpsNotifyTargetPatch(BaseModel):
    enabled: bool
