"""Feedback contract (D-72). Backend is the source of truth; mobile + CRM mirror these."""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, Field, field_validator

from app.models.enums import FeedbackKind, FeedbackPlatform, FeedbackStatus


class FeedbackCreateIn(BaseModel):
    kind: FeedbackKind
    # ≤2000 matches Item.description / ChatMessage.text; trimmed non-empty (BA-gate: whitespace-only
    # must 422, not pass a naive non-empty check).
    text: str = Field(min_length=1, max_length=2000)
    app_version: str | None = Field(default=None, max_length=40)
    platform: FeedbackPlatform | None = None

    @field_validator("text")
    @classmethod
    def _non_blank(cls, v: str) -> str:
        s = v.strip()
        if not s:
            raise ValueError("Напиши пару слов — пустое сообщение не отправить.")
        return s


class FeedbackCreatedOut(BaseModel):
    id: int


# ---- Admin CRM ------------------------------------------------------------------------------


class AdminFeedbackItem(BaseModel):
    """One feedback row in the CRM queue. `user_name` joined for triage (the moderator can find the
    user by id/name in the users table if follow-up is needed)."""

    id: int
    user_id: int
    user_name: str | None
    kind: FeedbackKind
    text: str
    app_version: str | None
    platform: FeedbackPlatform | None
    status: FeedbackStatus
    created_at: datetime
    resolved_at: datetime | None


class FeedbackStatusIn(BaseModel):
    status: FeedbackStatus
