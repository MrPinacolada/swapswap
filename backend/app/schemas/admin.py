"""Admin CRM contract (D-49 follow-up) — shared-password login + dispute triage. Backend is the
source of truth; frontend-admin mirrors these."""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, Field

from app.models.enums import DealStatus
from app.schemas.deal import ChatMessageRead


class AdminLoginIn(BaseModel):
    # QS-L4 (B-65): bound the login field so a multi-MB body can't be parsed before the
    # (rate-limited) compare. A real ADMIN_PASSWORD is a few dozen chars.
    password: str = Field(max_length=256)


class AdminTokenOut(BaseModel):
    """A moderator access token (12h). The CRM stores it and sends it as the bearer; all /admin/*
    stay gated by is_moderator server-side."""

    access_token: str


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
