"""Feedback contract (D-72 + ответы D-128). Backend is the source of truth; mobile + CRM mirror
these."""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, Field, field_validator

from app.models.enums import FeedbackKind, FeedbackPlatform, FeedbackStatus

# «—» вместо имени автора в CRM, когда модератор удалён (author_id → SET NULL) или безымянный.
NO_AUTHOR_LABEL = "—"


def _trimmed_non_blank(v: str) -> str:
    """Общий валидатор текста обращения и ответа: пробельная строка должна 422, а не проходить
    наивную проверку на непустоту. Один и тот же на обе стороны — иначе лимиты разъедутся."""
    s = v.strip()
    if not s:
        raise ValueError("Напиши пару слов — пустое сообщение не отправить.")
    return s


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
        return _trimmed_non_blank(v)


class FeedbackCreatedOut(BaseModel):
    id: int


# ---- Пользовательская лента обращений (D-128) ------------------------------------------------


class FeedbackReplyOut(BaseModel):
    """Ответ команды — то, что видит АВТОР обращения.

    ⚠️ Здесь нет и не должно появиться `author_id` / `author_name`: отвечает «команда SWAP», а не
    конкретный человек. Личность модератора наружу не отдаётся никогда (D-128); в CRM для аудита
    она есть — см. `AdminFeedbackReplyItem`. Контрактный тест стережёт отсутствие этих ключей.
    """

    id: int
    text: str
    created_at: datetime


class FeedbackItemOut(BaseModel):
    """Одно моё обращение вместе с веткой ответов."""

    id: int
    kind: FeedbackKind
    text: str
    status: FeedbackStatus
    created_at: datetime
    resolved_at: datetime | None
    replies: list[FeedbackReplyOut]
    # id последнего ответа > `Feedback.user_read_up_to`. Курсор серверный, поэтому точка гаснет
    # на всех устройствах разом.
    has_unread_reply: bool


# ---- Admin CRM ------------------------------------------------------------------------------


class AdminFeedbackReplyItem(BaseModel):
    """Ответ в карточке CRM. Автор — для аудита «кто отвечал»; `author_name` = «—», если модератор
    удалён (SET NULL) или без имени."""

    id: int
    text: str
    created_at: datetime
    author_id: int | None
    author_name: str


class AdminFeedbackItem(BaseModel):
    """One feedback row in the CRM queue. `user_name` joined for triage (the moderator can find the
    user by id/name in the users table if follow-up is needed)."""

    id: int
    user_id: int
    user_name: str | None
    # D-128: аккаунт автора удалён мягко (`users.deleted_at IS NOT NULL`). Вход ему закрыт —
    # ответ он не прочитает никогда, и модератор должен видеть это ДО того, как напишет.
    user_deleted: bool
    kind: FeedbackKind
    text: str
    app_version: str | None
    platform: FeedbackPlatform | None
    status: FeedbackStatus
    created_at: datetime
    resolved_at: datetime | None
    replies: list[AdminFeedbackReplyItem]


class FeedbackStatusIn(BaseModel):
    status: FeedbackStatus


class FeedbackReplyIn(BaseModel):
    # Тот же лимит и тот же тримминг, что у обращения: ответ живёт в том же поле на экране.
    text: str = Field(min_length=1, max_length=2000)

    @field_validator("text")
    @classmethod
    def _non_blank(cls, v: str) -> str:
        return _trimmed_non_blank(v)


class AdminFeedbackReplyCreated(BaseModel):
    """Ответ на POST /admin/feedback/{id}/reply — готовая строка для оптимистичной дорисовки в
    CRM плюс статус обращения ПОСЛЕ ответа (NEW → SEEN, иначе без изменений)."""

    id: int
    feedback_id: int
    text: str
    created_at: datetime
    author_id: int | None
    author_name: str
    status: FeedbackStatus
