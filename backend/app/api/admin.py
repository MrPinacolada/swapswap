"""CRM endpoints (D-24/D-49). Guarded by ModeratorUser (User.is_moderator, read from the DB per
request): вход и ключи входа, люди, «Написать нам», корректировка кредитов, адресаты служебных
уведомлений. Thin router; logic in services."""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import time
from typing import Annotated, Any

import jwt
from fastapi import APIRouter, Header, Query, Request, Response
from redis.asyncio import Redis
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import (
    ModeratorUser,
    RedisDep,
    SessionDep,
    SessionmakerDep,
    SuperAdminUser,
    admin_revoked_key,
)
from app.core.config import get_settings
from app.core.errors import AppError
from app.core.ratelimit import Window, client_ip, enforce
from app.core.security import (
    create_admin_access_token,
    create_admin_pending_token,
    decode_access_payload,
    decode_admin_pending,
)
from app.models.enums import (
    AdminAuditAction,
    CreditWallet,
    FeedbackKind,
    FeedbackStatus,
    OpsNotifyTargetKind,
    TelegramLinkState,
)
from app.models.ops_notify_target import OpsNotifyTarget
from app.models.telegram_link import TelegramLink
from app.models.user import User
from app.schemas.admin import (
    AdminLoginIn,
    AdminTelegramStats,
    AdminTokenOut,
    AdminUserBanIn,
    AdminUserBanOut,
    AdminUserDetail,
    AdminUserListItem,
    OpsNotifyCandidate,
    OpsNotifyTargetCreate,
    OpsNotifyTargetOut,
    OpsNotifyTargetPatch,
    PasskeyOut,
    PasskeyRegisterFinishIn,
    PasskeyVerifyFinishIn,
)
from app.schemas.billing import AdminAdjustIn, AdminAdjustOut
from app.schemas.feedback import (
    NO_AUTHOR_LABEL,
    AdminFeedbackItem,
    AdminFeedbackReplyCreated,
    AdminFeedbackReplyItem,
    FeedbackReplyIn,
    FeedbackStatusIn,
)
from app.services import (
    admin_account_service,
    admin_user_service,
    audit_service,
    billing_service,
    feedback_service,
    ops_notify,
    ops_notify_admin,
    passkey_service,
    push_service,
)
from app.ws.manager import manager

router = APIRouter(prefix="/admin", tags=["admin"])
_log = logging.getLogger("swap.admin")
_settings = get_settings()


def _client_ip(request: Request) -> str:
    return client_ip(request, _settings)  # QS-M1: proxy-aware behind the reverse proxy


# ---- Admin CRM (D-49 follow-up): shared-password login ------------------------------------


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


# ---- Люди (owner 2026-08-23): карточка и бан -------------------------------------------------


def _user_list_item(r: admin_user_service.UserRow) -> AdminUserListItem:
    return AdminUserListItem(
        id=r.id,
        phone=r.phone,
        name=r.name,
        city=r.city,
        district=r.district,
        created_at=r.created_at,
        banned_until=r.banned_until,
        is_moderator=r.is_moderator,
        deleted_at=r.deleted_at,
        tg=r.tg,
    )


@router.get("/users", response_model=list[AdminUserListItem])
async def list_users(
    _mod: ModeratorUser,
    sm: SessionmakerDep,
    page: int = 1,
    limit: int = 30,
    q: str | None = Query(None, max_length=80),
    banned: bool = False,
    staff: bool = False,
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
        include_staff=staff,
        tg_only=tg,
    )
    return [_user_list_item(r) for r in rows]


@router.get("/users/stats/telegram", response_model=AdminTelegramStats)
async def users_telegram_stats(_mod: ModeratorUser, sm: SessionmakerDep) -> AdminTelegramStats:
    """Сколько людей достижимы через бота. Путь с сегментом `stats/` — чтобы он не конкурировал
    с `/users/{user_id}`: «stats» иначе попадёт в целочисленный параметр и вернёт 422."""
    st = await admin_user_service.telegram_stats(sm)
    return AdminTelegramStats(
        users_total=st.users_total, active=st.active, blocked=st.blocked, disabled=st.disabled
    )


@router.get("/users/{user_id}", response_model=AdminUserDetail)
async def get_user(user_id: int, _mod: ModeratorUser, sm: SessionmakerDep) -> AdminUserDetail:
    """Карточка: профиль, согласия, источник."""
    full = await admin_user_service.get_user(sm, user_id)
    return AdminUserDetail(
        **_user_list_item(full.row).model_dump(),
        consent_given_at=full.consent_given_at,
        geo_consent=full.geo_consent,
        trans_border_consent=full.trans_border_consent,
        telegram_consent=full.telegram_consent,
        acq_source=full.acq_source,
        acq_campaign=full.acq_campaign,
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
