"""D-139 (draft): именные учётки операторов CRM и инвайты — вся логика части B.

Источник требований — `docs/research/admin-money-invites-2026-09-07/05-security-design.md`
(нумерация R-N ниже — оттуда) и `07-decisions.md`. Роутер `api/admin_accounts.py` тонкий; здесь —
транзакции, одноразовость инвайта, постоянное время входа, аудит D-113.

Инварианты, которые этот модуль обязан держать:
  · токен инвайта существует только в ответе на создание; в БД — `sha256`, в журнале — `label`,
    в логах — ничего (R-2, R-4);
  · accept одноразов АТОМАРНО — `UPDATE … WHERE used_at IS NULL … RETURNING` в той же
    транзакции, что и создание учётки; ноль строк = откат всего (R-6);
  · любой невалидный инвайт (нет / истёк / отозван / использован) — один и тот же 404 (R-8);
  · неизвестный логин, отключённая учётка, неверный пароль — один 401, и scrypt считается во всех
    трёх ветках (R-17, R-18);
  · учётка не удаляется — только `disabled_at`; `users.deleted_at` админ-строке не ставится
    никогда (R-21, R-23);
  · у супер-админа (`ADMIN_USER_ID`) строки здесь нет (R-24).
"""

from __future__ import annotations

import hashlib
import secrets
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Literal

from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.core.errors import AppError
from app.core.security import (
    dummy_hash,
    hash_password_async,
    needs_rehash,
    verify_password_async,
)
from app.models.admin_account import AdminAccount
from app.models.admin_invite import AdminInvite
from app.models.admin_passkey import AdminPasskey
from app.models.enums import AdminAuditAction
from app.models.user import User, admin_phone
from app.services import audit_service, passkey_service

InviteStatus = Literal["pending", "used", "expired", "revoked"]


def is_superadmin(user: User, s: Settings) -> bool:
    """R-39: `admin_user_id > 0` — явное условие, а не следствие нумерации (дефолт 0 при
    BigInteger identity и так никого не делает супером, но полагаться на это нельзя)."""
    return bool(user.is_moderator and s.admin_user_id > 0 and user.id == s.admin_user_id)


def invite_invalid() -> AppError:
    """R-8: один ответ на все четыре невалидных состояния — держателю чужой ссылки нечего
    узнать, легитимному получателю супер-админ выдаст новую."""
    return AppError("invite_invalid", "Ссылка недействительна — попроси новую.", 404)


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def invite_status(inv: AdminInvite, now: datetime | None = None) -> InviteStatus:
    if inv.used_at is not None:
        return "used"
    if inv.revoked_at is not None:
        return "revoked"
    if inv.expires_at <= (now or datetime.now(UTC)):
        return "expired"
    return "pending"


# ---- Чтение ---------------------------------------------------------------------------------


async def by_user_id(session: AsyncSession, user_id: int) -> AdminAccount | None:
    """Одна индексная выборка; зовётся из `get_moderator` на каждый админ-запрос."""
    acct: AdminAccount | None = await session.scalar(
        select(AdminAccount).where(AdminAccount.user_id == user_id)
    )
    return acct


async def by_login(session: AsyncSession, login: str) -> AdminAccount | None:
    acct: AdminAccount | None = await session.scalar(
        select(AdminAccount).where(AdminAccount.login == login)
    )
    return acct


async def get_account(session: AsyncSession, account_id: int) -> AdminAccount:
    acct = await session.get(AdminAccount, account_id)
    if acct is None:
        raise AppError("account_not_found", "Учётка не найдена.", 404)
    return acct


async def is_disabled(session: AsyncSession, user_id: int) -> bool:
    """R-32/R-33: «есть строка и она отключена». Для супера (строки нет) — False."""
    acct = await by_user_id(session, user_id)
    return acct is not None and acct.disabled_at is not None


@dataclass(frozen=True)
class AccountRow:
    account: AdminAccount
    passkeys_enabled_count: int

    @property
    def no_passkey_since(self) -> datetime | None:
        # UX 04/07: «ключа нет, N дней» — отсчёт от последнего принятия инвайта (consent_at
        # перезаписывается на re-enroll), а не от created_at.
        return self.account.consent_at if self.passkeys_enabled_count == 0 else None


async def list_accounts(session: AsyncSession) -> list[AccountRow]:
    keys = (
        select(AdminPasskey.user_id, func.count().label("n"))
        .where(AdminPasskey.disabled_at.is_(None))
        .group_by(AdminPasskey.user_id)
        .subquery()
    )
    stmt = (
        select(AdminAccount, func.coalesce(keys.c.n, 0))
        .outerjoin(keys, keys.c.user_id == AdminAccount.user_id)
        .order_by(AdminAccount.created_at)
    )
    rows = (await session.execute(stmt)).all()
    return [AccountRow(account=acct, passkeys_enabled_count=int(n)) for acct, n in rows]


async def list_invites(session: AsyncSession) -> list[AdminInvite]:
    rows = await session.scalars(select(AdminInvite).order_by(AdminInvite.created_at.desc()))
    return list(rows)


# ---- Инвайты --------------------------------------------------------------------------------


async def create_invite(
    session: AsyncSession,
    s: Settings,
    *,
    created_by: int,
    label: str,
    ip: str | None,
    account_id: int | None = None,
) -> tuple[AdminInvite, str]:
    """R-1/R-2/R-5: 256-битный токен, в БД — только хеш, TTL из настроек. Токен возвращается
    вызывающему ОДИН раз и больше нигде не существует. Пишет в ОТКРЫТУЮ транзакцию вызывающего
    (как `audit_service.record`) — reset создаёт инвайт в той же транзакции, что и сброс."""
    token = secrets.token_urlsafe(32)
    inv = AdminInvite(
        token_hash=token_hash(token),
        label=label,
        created_by=created_by,
        expires_at=datetime.now(UTC) + timedelta(hours=s.admin_invite_ttl_hours),
        account_id=account_id,
    )
    session.add(inv)
    await session.flush()
    audit_service.record(
        session,
        AdminAuditAction.ADMIN_INVITE_CREATED,
        moderator_id=created_by,
        moderator_ip=ip,
        target_type="admin_invite",
        target_id=inv.id,
        reason=label,  # R-45: label — и только он; токен сюда не попадает никогда
    )
    return inv, token


async def revoke_invite(
    session: AsyncSession, *, invite_id: int, moderator_id: int, ip: str | None
) -> AdminInvite:
    """R-7. Использованный отозвать нельзя (409) — он уже стал учёткой; отключать надо её.
    Повторный отзыв — идемпотентно, без второй записи в журнал."""
    inv = await session.get(AdminInvite, invite_id)
    if inv is None:
        raise AppError("invite_not_found", "Приглашение не найдено.", 404)
    if inv.used_at is not None:
        raise AppError("invite_used", "Приглашение уже принято — отключай учётку.", 409)
    if inv.revoked_at is not None:
        return inv
    inv.revoked_at = datetime.now(UTC)
    audit_service.record(
        session,
        AdminAuditAction.ADMIN_INVITE_REVOKED,
        moderator_id=moderator_id,
        moderator_ip=ip,
        target_type="admin_invite",
        target_id=inv.id,
        reason=inv.label,
    )
    await session.flush()
    return inv


@dataclass(frozen=True)
class InvitePreview:
    label: str
    expires_at: datetime
    # Только для re-enroll (R-31): логин зафиксирован, форма показывает его read-only.
    login: str | None


async def preview_invite(session: AsyncSession, token: str) -> InvitePreview:
    """R-8: `{label, expires_at}` (+ `login` при re-enroll); имя пригласившего не отдаём.

    Срок — по часам БД (`func.now()`), как в `accept_invite`: иначе при рассинхроне часов
    приложения и базы preview говорил бы «валидно», а accept — 404 (security L-7)."""
    inv = await session.scalar(
        select(AdminInvite).where(
            AdminInvite.token_hash == token_hash(token),
            AdminInvite.used_at.is_(None),
            AdminInvite.revoked_at.is_(None),
            AdminInvite.expires_at > func.now(),
        )
    )
    if inv is None:
        raise invite_invalid()
    login: str | None = None
    if inv.account_id is not None:
        acct = await session.get(AdminAccount, inv.account_id)
        if acct is None:
            raise invite_invalid()
        login = acct.login
    return InvitePreview(label=inv.label, expires_at=inv.expires_at, login=login)


@dataclass(frozen=True)
class AcceptResult:
    user_id: int
    account_id: int
    token_version: int


async def accept_invite(
    sm: async_sessionmaker[AsyncSession],
    s: Settings,
    *,
    token: str,
    login: str,
    display_name: str,
    password: str,
    ip: str | None,
) -> AcceptResult:
    """Одна транзакция (R-6): атомарно пометить инвайт использованным → создать `User` +
    `AdminAccount` (или, для re-enroll, задать новый пароль и снять `disabled_at`) → журнал.
    Любой отказ откатывает всё, включая пометку инвайта.

    scrypt считается ДО транзакции: 150 мс CPU незачем держать под открытым соединением, а
    результат при откате просто выбрасывается.
    """
    pw_hash = await hash_password_async(password)
    now = datetime.now(UTC)
    async with sm() as session, session.begin():
        row = (
            await session.execute(
                update(AdminInvite)
                .where(
                    AdminInvite.token_hash == token_hash(token),
                    AdminInvite.used_at.is_(None),
                    AdminInvite.revoked_at.is_(None),
                    AdminInvite.expires_at > func.now(),
                )
                .values(used_at=func.now())
                .returning(AdminInvite.id, AdminInvite.created_by, AdminInvite.account_id)
            )
        ).one_or_none()
        if row is None:
            # Гонка двух accept'ов: второй UPDATE дожидается блокировки строки, перечитывает
            # WHERE под READ COMMITTED, видит used_at и возвращает ноль строк — сюда.
            raise invite_invalid()
        invite_id, created_by, account_id = int(row[0]), row[1], row[2]

        if account_id is None:
            user, acct = await _create_account(
                session,
                s,
                login=login,
                display_name=display_name,
                pw_hash=pw_hash,
                invited_by=created_by,
                invite_id=invite_id,
                now=now,
            )
            audit_service.record(
                session,
                AdminAuditAction.ADMIN_ACCOUNT_CREATED,
                # R-44: действие совершил принявший — moderator_id = НОВАЯ учётка; связка «кто
                # пригласил» читается через `invite:{id}` → `admin_invites.created_by`.
                moderator_id=user.id,
                moderator_ip=ip,
                target_type="admin_account",
                target_id=user.id,
                reason=f"invite:{invite_id}",
            )
        else:
            existing = await session.get(AdminAccount, account_id)
            if existing is None:
                raise invite_invalid()
            acct = existing
            # R-31: re-enroll — логин фиксирован. Расхождение — не «неверная ссылка», а ошибка
            # ввода держателя валидного инвайта; форма подставляет логин из preview.
            if acct.login != login:
                raise AppError("login_mismatch", "У этой учётки другой логин — введи его.", 409)
            owner = await session.get(User, acct.user_id)
            if owner is None or is_superadmin(owner, s):
                raise invite_invalid()  # R-24: у супера строки быть не может
            user = owner
            acct.password_hash = pw_hash
            acct.disabled_at = None
            acct.invite_id = invite_id
            acct.consent_version = s.admin_consent_version
            acct.consent_at = now
            audit_service.record(
                session,
                AdminAuditAction.ADMIN_ACCOUNT_ENABLED,
                moderator_id=user.id,
                moderator_ip=ip,
                target_type="admin_account",
                target_id=user.id,
                reason=f"re-enroll invite:{invite_id}",
            )
        await session.execute(
            update(AdminInvite)
            .where(AdminInvite.id == invite_id)
            .values(used_by_account_id=acct.id)
        )
        return AcceptResult(user_id=user.id, account_id=acct.id, token_version=user.token_version)


async def _create_account(
    session: AsyncSession,
    s: Settings,
    *,
    login: str,
    display_name: str,
    pw_hash: str,
    invited_by: int | None,
    invite_id: int,
    now: datetime,
) -> tuple[User, AdminAccount]:
    """R-20: строка `users` под оператора. `public_hidden=True`, все согласия False, гео — NULL.
    Unique по `users.phone` даёт уникальность логина; проверка заранее — ради внятного 409, а
    `IntegrityError` остаётся страховкой от гонки."""
    phone = admin_phone(login)
    taken = await session.scalar(
        select(User.id).where(User.phone == phone)
    ) or await session.scalar(select(AdminAccount.id).where(AdminAccount.login == login))
    if taken:
        raise AppError("login_taken", "Такой логин уже используется.", 409)
    user = User(
        phone=phone,
        name=display_name,
        is_moderator=True,
        is_seed=False,
        public_hidden=True,
        trans_border_consent=False,
        geo_consent=False,
        tryon_consent=False,
        telegram_consent=False,
    )
    session.add(user)
    try:
        await session.flush()
    except IntegrityError as exc:
        raise AppError("login_taken", "Такой логин уже используется.", 409) from exc
    acct = AdminAccount(
        user_id=user.id,
        login=login,
        password_hash=pw_hash,
        display_name=display_name,
        invited_by=invited_by,
        invite_id=invite_id,
        consent_version=s.admin_consent_version,
        consent_at=now,
    )
    session.add(acct)
    try:
        await session.flush()
    except IntegrityError as exc:
        raise AppError("login_taken", "Такой логин уже используется.", 409) from exc
    return user, acct


# ---- Вход -----------------------------------------------------------------------------------


@dataclass(frozen=True)
class AuthResult:
    user: User
    account: AdminAccount


async def authenticate(
    sm: async_sessionmaker[AsyncSession], *, login: str, password: str
) -> AuthResult | None:
    """R-17/R-18: выборка → scrypt → сравнение, одинаково во всех ветках. Нет строки — scrypt
    над `dummy_hash()`; отключена или пароль сброшен — над настоящим/фиктивным хешем, результат
    всё равно отбрасывается. None = один и тот же 401 у вызывающего."""
    async with sm() as session:
        row = (
            await session.execute(
                select(AdminAccount, User)
                .join(User, User.id == AdminAccount.user_id)
                .where(AdminAccount.login == login)
            )
        ).one_or_none()
    acct: AdminAccount | None = row[0] if row is not None else None
    user: User | None = row[1] if row is not None else None
    stored = acct.password_hash if acct is not None else None
    ok = await verify_password_async(password, stored or dummy_hash())
    if (
        not ok
        or acct is None
        or user is None
        or stored is None
        or acct.disabled_at is not None
        or not user.is_moderator
        or user.deleted_at is not None
    ):
        return None
    if needs_rehash(stored):  # R-13
        fresh = await hash_password_async(password)
        async with sm() as session, session.begin():
            await session.execute(
                update(AdminAccount).where(AdminAccount.id == acct.id).values(password_hash=fresh)
            )
    return AuthResult(user=user, account=acct)


async def touch_login(
    sm: async_sessionmaker[AsyncSession], *, user_id: int, ip: str | None
) -> None:
    """R-46: `last_login_at/ip` на успешной выдаче сессии. Для супера строки нет — no-op."""
    async with sm() as session, session.begin():
        await session.execute(
            update(AdminAccount)
            .where(AdminAccount.user_id == user_id)
            .values(last_login_at=datetime.now(UTC), last_login_ip=ip)
        )


# ---- Управление учётками (супер-only) ------------------------------------------------------


async def bump_tv(session: AsyncSession, user_id: int) -> None:
    await session.execute(
        update(User).where(User.id == user_id).values(token_version=User.token_version + 1)
    )


async def disable_account(
    sm: async_sessionmaker[AsyncSession],
    s: Settings,
    *,
    account_id: int,
    moderator_id: int,
    ip: str | None,
) -> AdminAccount:
    """R-35: `disabled_at` + bump `tv` в ОДНОЙ транзакции — живые сессии гаснут на следующем же
    запросе, а не через 12 ч."""
    async with sm() as session, session.begin():
        acct = await get_account(session, account_id)
        if s.admin_user_id > 0 and acct.user_id == s.admin_user_id:
            raise AppError("forbidden", "Учётку супер-админа отключить нельзя.", 403)  # R-24/R-36
        if acct.disabled_at is None:
            acct.disabled_at = datetime.now(UTC)
        await bump_tv(session, acct.user_id)
        audit_service.record(
            session,
            AdminAuditAction.ADMIN_ACCOUNT_DISABLED,
            moderator_id=moderator_id,
            moderator_ip=ip,
            target_type="admin_account",
            target_id=acct.user_id,
        )
        return acct


async def enable_account(
    sm: async_sessionmaker[AsyncSession],
    s: Settings,
    *,
    account_id: int,
    moderator_id: int,
    ip: str | None,
) -> AdminAccount:
    """R-36: без bump'а — включение ничего не отзывает."""
    async with sm() as session, session.begin():
        acct = await get_account(session, account_id)
        if s.admin_user_id > 0 and acct.user_id == s.admin_user_id:
            raise AppError("forbidden", "У супер-админа нет учётки.", 403)
        if acct.disabled_at is not None:
            acct.disabled_at = None
            audit_service.record(
                session,
                AdminAuditAction.ADMIN_ACCOUNT_ENABLED,
                moderator_id=moderator_id,
                moderator_ip=ip,
                target_type="admin_account",
                target_id=acct.user_id,
            )
        return acct


async def reset_account(
    sm: async_sessionmaker[AsyncSession],
    s: Settings,
    *,
    account_id: int,
    moderator_id: int,
    ip: str | None,
) -> tuple[AdminAccount, AdminInvite, str]:
    """R-30: потеря единственного ключа — через супер-админа. Все ключи off, пароль NULL,
    `disabled_at` до повторной регистрации, bump `tv`, новый инвайт с `account_id` — человек
    остаётся одним `user_id` в журнале. Одна транзакция."""
    now = datetime.now(UTC)
    async with sm() as session, session.begin():
        acct = await get_account(session, account_id)
        if s.admin_user_id > 0 and acct.user_id == s.admin_user_id:
            raise AppError("forbidden", "У супер-админа нет учётки.", 403)
        await session.execute(
            update(AdminPasskey)
            .where(AdminPasskey.user_id == acct.user_id, AdminPasskey.disabled_at.is_(None))
            .values(disabled_at=now)
        )
        acct.password_hash = None
        acct.disabled_at = now
        await bump_tv(session, acct.user_id)
        audit_service.record(
            session,
            AdminAuditAction.ADMIN_ACCOUNT_RESET,
            moderator_id=moderator_id,
            moderator_ip=ip,
            target_type="admin_account",
            target_id=acct.user_id,
        )
        inv, token = await create_invite(
            session,
            s,
            created_by=moderator_id,
            label=acct.display_name,
            ip=ip,
            account_id=acct.id,
        )
        return acct, inv, token


async def ensure_not_last_key(session: AsyncSession, *, user_id: int, key_id: int) -> None:
    """R-29: у ПРИГЛАШЁННОЙ учётки последний рабочий ключ не выключить и не удалить — иначе
    следующий вход упирается в `webauthn_no_keys` (локаут) или падает до одного фактора. Второе
    устройство — синхронизированный passkey либо второй ключ, заведённый в сессии с
    `amr=webauthn`. Довод owner 2026-08-22 (общий пароль, два устройства) к персональной учётке
    не применим; супер-путь этот модуль не трогает."""
    key = await session.get(AdminPasskey, key_id)
    if key is None or key.user_id != user_id or key.disabled_at is not None:
        return  # 404 / no-op отдаст passkey_service; выключенный ключ рабочих не убавляет
    if await passkey_service.count_keys(session, user_id) <= 1:
        raise AppError(
            "passkey_last_one",
            "Это последний рабочий ключ. Заведи второй, прежде чем выключать этот.",
            409,
        )
