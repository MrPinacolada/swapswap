"""Admin CRM contract (D-49 follow-up) — shared-password login + dispute triage. Backend is the
source of truth; frontend-admin mirrors these."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field


class AdminLoginIn(BaseModel):
    # D-139 (draft), R-17: одна схема на оба пути. `login` отсутствует → супер-путь по общему
    # паролю (D-49/D-87, байт в байт как раньше); задан → именная учётка. Формат логина здесь НЕ
    # валидируется намеренно: 422 на «кривой» логин против 401 на «неверный» — лишний сигнал;
    # что не совпало с `^[a-z0-9_.-]{3,32}$`, просто не найдётся.
    login: str | None = Field(None, max_length=64)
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
    # D-139 (draft): приглашённая учётка без ключа — сессия годится ТОЛЬКО для регистрации ключа
    # (гейт R-26 на бэке); фронт сразу ведёт на enrollment.
    must_enroll_passkey: bool = False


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


# ---- User reports (D-63, Play UGC) -----------------------------------------------------------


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


# ---- Люди (owner 2026-08-23): карточка пользователя и бан ------------------------------------


class AdminUserListItem(BaseModel):
    """Строка списка людей.

    Телефон отдаётся целиком и намеренно: это единственный идентификатор аккаунта в продукте, и
    человек, который пишет в поддержку, называет именно его — без номера строка списка не
    сопоставима ни с чем. Взамен номер НИКУДА не пишется дальше: ни в журнал модератора (там
    только `target_id`), ни в аналитику, ни в логи.
    """

    id: int
    phone: str
    name: str | None
    city: str | None
    district: str | None
    created_at: datetime
    banned_until: datetime | None
    is_moderator: bool
    deleted_at: datetime | None
    # Состояние Telegram-бота, НЕ то же самое, что `telegram_consent` (там про уведомления).
    # 'ACTIVE' — бот пишет · 'BLOCKED' — человек заблокировал бота · 'DISABLED' — отвязал сам ·
    # null — никогда не подключал.
    tg: Literal["ACTIVE", "BLOCKED", "DISABLED"] | None


class AdminTelegramStats(BaseModel):
    """Охват бота одной строкой. Три числа врозь, а не «сколько привязок»: заблокированная
    привязка из базы не исчезает, и суммарный счётчик показывал бы охват, которого нет."""

    users_total: int
    active: int
    blocked: int
    disabled: int


class AdminUserDetail(AdminUserListItem):
    """Карточка. Точных координат здесь НЕТ сознательно: `lat`/`lon` — самое чувствительное поле
    профиля, а для разбирательства «кто это и что он делает» хватает города и района. Показывать
    их «на всякий случай» — ровно тот случай, когда данные собираются без цели."""

    consent_given_at: datetime | None
    geo_consent: bool
    trans_border_consent: bool
    telegram_consent: bool
    acq_source: str | None
    acq_campaign: str | None


class AdminUserBanIn(BaseModel):
    # Срок не берётся «по умолчанию молча»: пустое поле = штатные fraud_ban_days, но интерфейс
    # показывает это число, чтобы бан никогда не оказывался длиннее, чем человек думал.
    days: int | None = Field(None, ge=1, le=365)
    reason: str | None = Field(None, max_length=200)


class AdminUserBanOut(BaseModel):
    banned_until: datetime | None
