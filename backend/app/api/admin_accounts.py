"""D-139 (draft): инвайты и именные учётки операторов CRM. Тонкий роутер над
`services/admin_account_service.py`; требования — 05-security-design.md (R-N).

Две публичные ручки (`preview`, `accept`) — неаутентифицированные POST'ы: токен только в теле
(R-3), rate-limit ДО любой работы с БД (R-9). Всё остальное — `SuperAdminUser` (R-41), кроме
`GET /admin/me`, который доступен любому модератору и входит в allowlist enrollment (R-25/R-26).
"""

from __future__ import annotations

import logging
from typing import Annotated

from fastapi import APIRouter, Header, Request

from app.api.deps import (
    ModeratorUser,
    RedisDep,
    SessionDep,
    SessionmakerDep,
    SuperAdminUser,
    bearer_amr,
)
from app.core.config import get_settings
from app.core.ratelimit import Window, client_ip, enforce
from app.core.security import create_admin_access_token
from app.models.admin_invite import AdminInvite
from app.schemas.admin_accounts import (
    AccountOut,
    AccountResetOut,
    AdminMeOut,
    InviteAcceptIn,
    InviteAcceptOut,
    InviteCreated,
    InviteCreateIn,
    InviteOut,
    InvitePreviewOut,
    InviteTokenIn,
)
from app.services import admin_account_service as svc
from app.services import passkey_service

router = APIRouter(prefix="/admin", tags=["admin"])
_log = logging.getLogger("swap.admin")
_settings = get_settings()


def _client_ip(request: Request) -> str:
    return client_ip(request, _settings)


def _invite_out(inv: AdminInvite) -> InviteOut:
    return InviteOut(
        id=inv.id,
        label=inv.label,
        created_by=inv.created_by,
        created_at=inv.created_at,
        expires_at=inv.expires_at,
        used_at=inv.used_at,
        used_by_account_id=inv.used_by_account_id,
        revoked_at=inv.revoked_at,
        account_id=inv.account_id,
        status=svc.invite_status(inv),
    )


def _account_out(row: svc.AccountRow) -> AccountOut:
    a = row.account
    return AccountOut(
        id=a.id,
        user_id=a.user_id,
        login=a.login,
        display_name=a.display_name,
        created_at=a.created_at,
        invited_by=a.invited_by,
        invite_id=a.invite_id,
        disabled_at=a.disabled_at,
        password_set=a.password_hash is not None,
        consent_version=a.consent_version,
        consent_at=a.consent_at,
        last_login_at=a.last_login_at,
        last_login_ip=a.last_login_ip,
        passkeys_enabled_count=row.passkeys_enabled_count,
        no_passkey_since=row.no_passkey_since,
    )


# ---- Инвайты (супер) -------------------------------------------------------------------------


@router.post("/invites", response_model=InviteCreated, status_code=201)
async def invite_create(
    body: InviteCreateIn, admin: SuperAdminUser, session: SessionDep, request: Request
) -> InviteCreated:
    inv, token = await svc.create_invite(
        session, _settings, created_by=admin.id, label=body.label, ip=_client_ip(request)
    )
    await session.commit()
    return InviteCreated(id=inv.id, label=inv.label, token=token, expires_at=inv.expires_at)


@router.get("/invites", response_model=list[InviteOut])
async def invite_list(_admin: SuperAdminUser, session: SessionDep) -> list[InviteOut]:
    return [_invite_out(inv) for inv in await svc.list_invites(session)]


@router.post("/invites/{invite_id}/revoke", response_model=InviteOut)
async def invite_revoke(
    invite_id: int, admin: SuperAdminUser, session: SessionDep, request: Request
) -> InviteOut:
    inv = await svc.revoke_invite(
        session, invite_id=invite_id, moderator_id=admin.id, ip=_client_ip(request)
    )
    await session.commit()
    return _invite_out(inv)


# ---- Инвайты (публичные) ---------------------------------------------------------------------


@router.post("/invites/preview", response_model=InvitePreviewOut)
async def invite_preview(
    body: InviteTokenIn, request: Request, session: SessionDep, redis: RedisDep
) -> InvitePreviewOut:
    """Только чтение → только per-IP окно (R-9)."""
    await enforce(
        redis,
        [
            Window(
                f"rl:invite:preview:ip:{_client_ip(request)}",
                _settings.admin_invite_preview_ip_per_window,
                _settings.admin_invite_preview_ip_window_sec,
            )
        ],
    )
    p = await svc.preview_invite(session, body.token)
    return InvitePreviewOut(
        label=p.label,
        expires_at=p.expires_at,
        login=p.login,
        consent_version=_settings.admin_consent_version,
    )


@router.post("/invites/accept", response_model=InviteAcceptOut, status_code=201)
async def invite_accept(
    body: InviteAcceptIn, request: Request, sm: SessionmakerDep, redis: RedisDep
) -> InviteAcceptOut:
    """R-9: per-IP + ГЛОБАЛЬНОЕ окно (accept считает scrypt) — до любой работы с БД."""
    ip = _client_ip(request)
    await enforce(
        redis,
        [
            Window(
                f"rl:invite:accept:ip:{ip}",
                _settings.admin_invite_accept_ip_per_window,
                _settings.admin_invite_accept_ip_window_sec,
            ),
            Window(
                "rl:invite:accept:all",
                _settings.admin_invite_accept_global_per_window,
                _settings.admin_invite_accept_global_window_sec,
            ),
        ],
    )
    result = await svc.accept_invite(
        sm,
        _settings,
        token=body.token,
        login=body.login,
        display_name=body.display_name,
        password=body.password,
        ip=ip,
    )
    # R-46: без логина и без токена — только идентификаторы.
    _log.info(
        "admin invite accepted account=%s user=%s ip=%s", result.account_id, result.user_id, ip
    )
    # Сессия с amr=[pwd]: до первого ключа гейт пускает только в enrollment (R-26).
    return InviteAcceptOut(
        access_token=create_admin_access_token(result.user_id, token_version=result.token_version),
        must_enroll_passkey=True,
    )


# ---- Учётки (супер) --------------------------------------------------------------------------


@router.get("/accounts", response_model=list[AccountOut])
async def account_list(_admin: SuperAdminUser, session: SessionDep) -> list[AccountOut]:
    return [_account_out(row) for row in await svc.list_accounts(session)]


async def _account_row(session: SessionDep, account_id: int) -> AccountOut:
    rows = [r for r in await svc.list_accounts(session) if r.account.id == account_id]
    return _account_out(rows[0])


@router.post("/accounts/{account_id}/disable", response_model=AccountOut)
async def account_disable(
    account_id: int,
    admin: SuperAdminUser,
    sm: SessionmakerDep,
    session: SessionDep,
    request: Request,
) -> AccountOut:
    await svc.disable_account(
        sm, _settings, account_id=account_id, moderator_id=admin.id, ip=_client_ip(request)
    )
    return await _account_row(session, account_id)


@router.post("/accounts/{account_id}/enable", response_model=AccountOut)
async def account_enable(
    account_id: int,
    admin: SuperAdminUser,
    sm: SessionmakerDep,
    session: SessionDep,
    request: Request,
) -> AccountOut:
    await svc.enable_account(
        sm, _settings, account_id=account_id, moderator_id=admin.id, ip=_client_ip(request)
    )
    return await _account_row(session, account_id)


@router.post("/accounts/{account_id}/reset", response_model=AccountResetOut)
async def account_reset(
    account_id: int,
    admin: SuperAdminUser,
    sm: SessionmakerDep,
    session: SessionDep,
    request: Request,
) -> AccountResetOut:
    """R-30: токен нового инвайта показывается один раз — как у `POST /admin/invites`."""
    _acct, inv, token = await svc.reset_account(
        sm, _settings, account_id=account_id, moderator_id=admin.id, ip=_client_ip(request)
    )
    return AccountResetOut(
        account=await _account_row(session, account_id),
        invite=InviteCreated(
            id=inv.id,
            label=inv.label,
            token=token,
            expires_at=inv.expires_at,
            account_id=inv.account_id,
        ),
    )


# ---- /admin/me (любой модератор, в allowlist enrollment) -------------------------------------


@router.get("/me", response_model=AdminMeOut)
async def admin_me(
    user: ModeratorUser,
    session: SessionDep,
    authorization: Annotated[str | None, Header()] = None,
) -> AdminMeOut:
    acct = await svc.by_user_id(session, user.id)
    keys = await passkey_service.count_keys(session, user.id)
    superadmin = svc.is_superadmin(user, get_settings())
    return AdminMeOut(
        user_id=user.id,
        display_name=(acct.display_name if acct is not None else (user.name or "владелец")),
        login=acct.login if acct is not None else None,
        is_superadmin=superadmin,
        # Приглашённый: всегда (R-28). Супер: только когда ключи заведены (D-87 без изменений).
        mfa_required=acct is not None or keys > 0,
        passkeys_enabled_count=keys,
        amr=bearer_amr(authorization),
        must_enroll_passkey=acct is not None and keys == 0,
        darom_enabled=get_settings().darom_enabled,
    )
