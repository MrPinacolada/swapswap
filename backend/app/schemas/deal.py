"""Deal + chat contract (D-18..D-25). Backend is the source of truth; mobile mirrors this."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, field_validator

from app.models.enums import DealSettledBy, DealStatus, PostDisputeOutcome

CHAT_TEXT_MAX = 2000
POST_DISPUTE_REASON_MIN = 10
POST_DISPUTE_REASON_MAX = 1000


class DealRead(BaseModel):
    """One deal. `item_title` / `item_photo_url` are populated only by the list endpoint
    (GET /deals, joined Item) — they stay None on action responses where the client
    already holds the item context (accept/decline/confirm/dispute)."""

    id: int
    item_id: int
    giver_id: int
    receiver_id: int
    status: DealStatus
    accepted_at: datetime | None = None
    giver_confirmed_at: datetime | None = None
    receiver_confirmed_at: datetime | None = None
    disputed_at: datetime | None = None
    item_title: str | None = None
    item_photo_url: str | None = None
    # D-83 §5.3: type-group вещи (KIDS / TOPS / …) — по нему клиент делит список сделок на слои
    # ЗАГОЛОВКАМИ секций. Ровно как `item_title`: только в списочном эндпоинте, на ответах действий
    # None (там контекст вещи у клиента уже есть). Скрывать по этому полю НЕЛЬЗЯ — сделка вне
    # видимого слоя молча повиснет с холдом и вещью вне ленты, пока её кто-нибудь не отменит.
    item_group_key: str | None = None
    # Populated by the list endpoint (joined Deal.created_at) so a REQUESTED row can show the
    # «осталось ~Xч» accept-window countdown (D-39); None on action responses (client has context).
    created_at: datetime | None = None
    # D-59: кем закрыто + состояние пост-спора. `post_dispute_available` считается СЕРВЕРОМ
    # (settled_by=AUTO, окно от settled_at не истекло, спор не открывался) — клиент не гадает
    # по своим часам, кнопка «Вещь не получена?» рисуется по этому флагу.
    settled_by: DealSettledBy | None = None
    post_dispute_opened_at: datetime | None = None
    post_dispute_resolved_at: datetime | None = None
    post_dispute_outcome: PostDisputeOutcome | None = None
    post_dispute_available: bool = False
    # D-110: непрочитанное в чате сделки. Как `item_title` — заполняется ТОЛЬКО списочным
    # эндпоинтом, на ответах действий остаётся 0/None (там контекст у клиента уже есть).
    #
    # ⚠️ Строго self-only: это моё непрочитанное, а не «партнёр прочитал». В `CounterpartyProfile`
    # эти поля не попадают никогда — «прочитано» как в мессенджерах превратило бы передачу вещи
    # между малознакомыми людьми в социальный трекинг и создало бы споры, которых сейчас нет.
    unread_count: int = 0
    last_message_at: datetime | None = None


class PostDisputeIn(BaseModel):
    """D-59: обязательное описание проблемы (условие PM-гейта — спор без содержания
    отклоняется модератором сразу)."""

    reason: str

    @field_validator("reason")
    @classmethod
    def _clean(cls, v: str) -> str:
        cleaned = v.strip()
        if not POST_DISPUTE_REASON_MIN <= len(cleaned) <= POST_DISPUTE_REASON_MAX:
            raise ValueError(
                f"Опиши проблему: от {POST_DISPUTE_REASON_MIN} "
                f"до {POST_DISPUTE_REASON_MAX} символов."
            )
        return cleaned


class IncomingRequester(BaseModel):
    """The requester's trust-profile the giver vets before accepting (D-13). Mirrors the
    `requester` object on the deal:requested WS event so the mobile accept-card consumes both.
    `deal_count` = the requester's COMPLETED deals → rendered «★ 4.8 (N сделок)» (D-13)."""

    id: int
    name: str | None
    avatar_url: str | None  # presigned in the endpoint
    rating: float
    deal_count: int


class IncomingRequestRead(BaseModel):
    """A pending «Хочу забрать» on one of MY items (A, B-16). Fetched on (re)connect so the
    accept-card surfaces requests that arrived while offline (WS is live-only; push is D-10).
    `created_at` drives the «осталось ~Xч» accept-window countdown (D-39)."""

    deal_id: int
    item_id: int
    item_title: str
    created_at: datetime
    requester: IncomingRequester


class CounterpartyProfile(BaseModel):
    """Public profile of the OTHER deal participant, shown in the deal/chat so both sides know who
    they're meeting before the in-person handover (D-40). STRICT whitelist — never «User minus
    phone» — so a future User column can't leak (legal must-have, 152-ФЗ ст.5 ч.5 minimization).
    Exposed ONLY to the deal's participants, ONLY on AGREED/GIVER_CONFIRMED/DISPUTED/COMPLETED.
    `deal_count` = the partner's COMPLETED deals (D-13); NO bio / phone / geo / consent. When the
    partner soft-deleted their account, name/avatar are null and `is_deleted` is true (D-33)."""

    id: int
    name: str | None
    # D-48: pre-declined FIRST name (падежи) for warm copy — «Написать {dative}» / «у {genitive}» /
    # «с {instrumental}». NULL when the name can't be declined confidently → client uses `name`.
    name_dative: str | None = None
    name_genitive: str | None = None
    name_instrumental: str | None = None
    # D-86: сервисный профиль. Здесь это важнее всего: карточка контрагента показывается ровно
    # перед личной встречей, и не знать, что приедет представитель сервиса, человек не должен.
    is_seed: bool = False
    avatar_url: str | None  # presigned in the endpoint
    rating: float
    deal_count: int
    is_deleted: bool


class ChatMessageRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    sender_id: int | None  # None = platform system message (D-25)
    # D-80: None у сообщения, состоящего из одного фото. Старые клиенты этого не ждут — поэтому
    # отправка фото стоит за `chat_photos_enabled` и включается ПОСЛЕ раскатки OTA.
    text: str | None
    created_at: datetime
    # ── Вложенное фото (D-80) ───────────────────────────────────────────────────────────────
    # `image_status` — единственное поле, по которому клиент выбирает, что рисовать:
    #   none    — обычное текстовое сообщение;
    #   ready   — фото есть, `image_url` presigned и живёт `presigned_url_ttl_sec`;
    #   hidden  — по сообщению есть неразобранная жалоба: не показываем НИКОМУ из участников до
    #             вердикта (объект при этом жив — он улика, и модератор его видит);
    #   removed — модератор удалил объект; строка осталась, на её месте отметка об удалении.
    image_status: Literal["none", "ready", "hidden", "removed"] = "none"
    image_url: str | None = None
    image_w: int | None = None
    image_h: int | None = None
    image_blurhash: str | None = None
    # D-174: галки. True только у МОИХ сообщений, которые второй участник уже прочитал (его знак
    # D-110 ≥ id). Заполняет одна история чата; в ответах отправки и в WS `deal:message` — False
    # (сообщение только что родилось), живой сдвиг приходит событием `deal:read`. Клиент рисует
    # галки по «флаг ИЛИ id ≤ read_up_to из WS» и никогда не снимает уже поставленную.
    read_by_partner: bool = False


class ReceiverConfirmIn(BaseModel):
    """D-54: необязательный ответ получателя при «Я забрала». None = старый клиент/пропустил —
    подтверждение работает как раньше (обратная совместимость обязательна)."""

    condition_ok: bool | None = None


class ChatMessageCreate(BaseModel):
    text: str

    @field_validator("text")
    @classmethod
    def _clean(cls, v: str) -> str:
        cleaned = v.strip()
        if not 1 <= len(cleaned) <= CHAT_TEXT_MAX:
            raise ValueError(f"Сообщение: от 1 до {CHAT_TEXT_MAX} символов.")
        return cleaned
