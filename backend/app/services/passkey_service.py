"""D-87: WebAuthn (passkey) вторым фактором входа в CRM.

Первый фактор остаётся прежним — общий пароль. Passkey закрывает ровно один сценарий: пароль
утёк (скриншот, чужая машина, коммит), и знания его больше недостаточно. Персонального аудита
это НЕ даёт: учётка по-прежнему одна на всех, и два человека со своими ключами в журнале
неотличимы.

Челлендж лежит в Valkey и читается через GETDEL — одноразово. Иначе перехваченный ответ
аутентификатора валиден весь TTL, и второй фактор превращается в формальность.
"""

from __future__ import annotations

import secrets
from datetime import UTC, datetime
from typing import Any

import webauthn
from redis.asyncio import Redis
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from webauthn.helpers import base64url_to_bytes, bytes_to_base64url
from webauthn.helpers.exceptions import (
    InvalidAuthenticationResponse,
    InvalidRegistrationResponse,
)
from webauthn.helpers.structs import (
    AuthenticatorSelectionCriteria,
    PublicKeyCredentialDescriptor,
    ResidentKeyRequirement,
    UserVerificationRequirement,
)

from app.core.config import Settings
from app.core.errors import AppError
from app.models.admin_passkey import AdminPasskey

_CHALLENGE_KEY = "admin:webauthn:{purpose}:{user_id}"


def _challenge_key(purpose: str, user_id: int) -> str:
    return _CHALLENGE_KEY.format(purpose=purpose, user_id=user_id)


async def list_keys(
    session: AsyncSession, user_id: int, *, only_enabled: bool = False
) -> list[AdminPasskey]:
    """`only_enabled` — для ПРОВЕРКИ входа. Список в интерфейсе показывает и выключенные: иначе
    выключенный ключ пропадал бы с глаз, и включить его обратно было бы нечем."""
    q = select(AdminPasskey).where(AdminPasskey.user_id == user_id)
    if only_enabled:
        q = q.where(AdminPasskey.disabled_at.is_(None))
    rows = await session.scalars(q.order_by(AdminPasskey.created_at))
    return list(rows)


async def count_keys(session: AsyncSession, user_id: int) -> int:
    """Сколько РАБОЧИХ ключей у админ-учётки. От этого зависит, спит гейт или работает: ноль
    ключей — гейт спит ВСЕГДА, даже при включённом флаге. Это единственная защита от того, чтобы
    включённый раньше времени рубильник запер владельца снаружи.

    Выключенные не считаются намеренно — в этом весь смысл выключателя: владелец гасит ключ на
    том устройстве, где он есть, и заходит по паролю на другом. Считать их здесь значило бы
    оставить гейт включённым и запереть человека ровно тем действием, которым он открывается."""
    rows = await session.scalars(
        select(AdminPasskey.id).where(
            AdminPasskey.user_id == user_id, AdminPasskey.disabled_at.is_(None)
        )
    )
    return len(list(rows))


async def _store_challenge(redis: Redis, s: Settings, purpose: str, user_id: int) -> bytes:
    """Кладём челлендж в base64url, а не сырыми байтами: общий Valkey-клиент декодирует ответы
    как UTF-8, и произвольные 32 байта на чтении падают с UnicodeDecodeError — то есть вход по
    ключу ломался бы на первой же попытке."""
    challenge = secrets.token_bytes(32)
    await redis.set(
        _challenge_key(purpose, user_id),
        bytes_to_base64url(challenge),
        ex=s.webauthn_challenge_ttl_sec,
    )
    return challenge


async def _take_challenge(redis: Redis, purpose: str, user_id: int) -> bytes:
    """Забрать челлендж ОДНОРАЗОВО. `getdel` атомарен: даже параллельные попытки не получат
    один и тот же челлендж дважды."""
    raw = await redis.getdel(_challenge_key(purpose, user_id))
    if raw is None:
        raise AppError("webauthn_challenge_expired", "Время истекло — начни вход заново.", 400)
    return base64url_to_bytes(raw.decode() if isinstance(raw, bytes) else str(raw))


async def registration_options(
    session: AsyncSession, redis: Redis, s: Settings, *, user_id: int, user_name: str
) -> str:
    """Опции для `navigator.credentials.create()`, готовым JSON."""
    challenge = await _store_challenge(redis, s, "reg", user_id)
    existing = await list_keys(session, user_id)
    options = webauthn.generate_registration_options(
        rp_id=s.webauthn_rp_id,
        rp_name=s.webauthn_rp_name,
        user_id=str(user_id).encode(),
        user_name=user_name,
        user_display_name=user_name,
        challenge=challenge,
        # attestation=none: не тянем цепочку сертификатов и не ходим в FIDO MDS наружу — нам
        # важно «ключ на этом устройстве», а не «какой именно вендор его сделал».
        attestation=webauthn.helpers.structs.AttestationConveyancePreference.NONE,
        authenticator_selection=AuthenticatorSelectionCriteria(
            resident_key=ResidentKeyRequirement.PREFERRED,
            user_verification=UserVerificationRequirement.PREFERRED,
        ),
        # Иначе на одном устройстве заведётся второй ключ поверх первого, и владелец будет
        # уверен, что у него два независимых, а на деле — один.
        exclude_credentials=[PublicKeyCredentialDescriptor(id=k.credential_id) for k in existing],
    )
    return webauthn.options_to_json(options)


async def register_finish(
    session: AsyncSession,
    redis: Redis,
    s: Settings,
    *,
    user_id: int,
    credential: dict[str, Any],
    label: str,
) -> AdminPasskey:
    challenge = await _take_challenge(redis, "reg", user_id)
    try:
        verified = webauthn.verify_registration_response(
            credential=credential,
            expected_challenge=challenge,
            expected_rp_id=s.webauthn_rp_id,
            expected_origin=s.webauthn_origins,
        )
    except InvalidRegistrationResponse as exc:
        raise AppError("webauthn_register_failed", f"Ключ не принят: {exc}", 400) from exc

    key = AdminPasskey(
        user_id=user_id,
        credential_id=verified.credential_id,
        public_key=verified.credential_public_key,
        sign_count=verified.sign_count,
        backed_up=verified.credential_backed_up,
        label=label.strip()[:60] or "Ключ",
    )
    session.add(key)
    await session.flush()
    return key


async def authentication_options(
    session: AsyncSession, redis: Redis, s: Settings, *, user_id: int
) -> str:
    """Опции для `navigator.credentials.get()`."""
    keys = await list_keys(session, user_id, only_enabled=True)
    if not keys:
        raise AppError("webauthn_no_keys", "У этой учётки нет рабочих ключей.", 400)
    challenge = await _store_challenge(redis, s, "auth", user_id)
    options = webauthn.generate_authentication_options(
        rp_id=s.webauthn_rp_id,
        challenge=challenge,
        allow_credentials=[PublicKeyCredentialDescriptor(id=k.credential_id) for k in keys],
        user_verification=UserVerificationRequirement.PREFERRED,
    )
    return webauthn.options_to_json(options)


async def authenticate_finish(
    session: AsyncSession, redis: Redis, s: Settings, *, user_id: int, credential: dict[str, Any]
) -> AdminPasskey:
    challenge = await _take_challenge(redis, "auth", user_id)
    raw_id = credential.get("rawId") or credential.get("id")
    if not isinstance(raw_id, str):
        raise AppError("webauthn_verify_failed", "Ключ не распознан.", 400)
    credential_id = base64url_to_bytes(raw_id)

    # Выключенный ключ отсекается ЗДЕСЬ, а не только списком allow_credentials в челлендже:
    # тот список — подсказка браузеру, а не защита. Аутентификатор волен подписать чем угодно,
    # что у него есть, и без этого условия выключенный ключ продолжал бы пускать внутрь.
    key = await session.scalar(
        select(AdminPasskey).where(
            AdminPasskey.user_id == user_id,
            AdminPasskey.credential_id == credential_id,
            AdminPasskey.disabled_at.is_(None),
        )
    )
    if key is None:
        raise AppError("webauthn_verify_failed", "Этот ключ здесь не зарегистрирован.", 400)

    try:
        verified = webauthn.verify_authentication_response(
            credential=credential,
            expected_challenge=challenge,
            expected_rp_id=s.webauthn_rp_id,
            expected_origin=s.webauthn_origins,
            credential_public_key=key.public_key,
            credential_current_sign_count=key.sign_count,
        )
    except InvalidAuthenticationResponse as exc:
        raise AppError("webauthn_verify_failed", f"Ключ не подошёл: {exc}", 400) from exc

    # Счётчик подписей растёт только у аппаратных ключей. У синхронизированных passkey
    # (iCloud/Google) он всегда 0, поэтому правило «новый ≤ сохранённого = клон» применимо
    # ТОЛЬКО когда оба больше нуля — иначе владелец получит отказ на втором же входе.
    if key.sign_count > 0 and verified.new_sign_count > 0:
        if verified.new_sign_count <= key.sign_count:
            raise AppError("webauthn_verify_failed", "Ключ отклонён: похоже на копию.", 400)
    key.sign_count = verified.new_sign_count
    key.backed_up = verified.credential_backed_up
    key.last_used_at = datetime.now(UTC)
    return key


async def set_key_enabled(
    session: AsyncSession, *, user_id: int, key_id: int, enabled: bool
) -> AdminPasskey:
    """Выключить ключ или включить обратно (owner 2026-08-22).

    Выключение ПОСЛЕДНЕГО рабочего ключа разрешено — в этом и смысл: гейт входа спит, пока
    рабочих ключей ноль, и владелец заходит по паролю на устройстве, где ключа нет. Удаление
    последнего по-прежнему запрещено (`delete_key`), и разница не косметическая: удалённый ключ
    не вернуть, выключенный виден в списке и включается одним тапом. Цену этого шага называет
    интерфейс, а сам факт пишется в журнал привилегированных действий.
    """
    key = await session.scalar(
        select(AdminPasskey).where(AdminPasskey.id == key_id, AdminPasskey.user_id == user_id)
    )
    if key is None:
        raise AppError("passkey_not_found", "Ключ не найден.", 404)
    key.disabled_at = None if enabled else datetime.now(UTC)
    await session.flush()
    return key


async def delete_key(session: AsyncSession, s: Settings, *, user_id: int, key_id: int) -> None:
    """Удалить ключ. Последний удалить нельзя: один клик иначе снимает второй фактор целиком — и
    делает это молча, выглядя как обычная уборка.

    НЕ завязано на `s.webauthn_required` (security review 2026-08-19, H-5): вход требует пасскей
    от ПРИСУТСТВИЯ ключа (`admin.py`), а не от рубильника — `webauthn_required=False` дефолтен
    (`.env.example`). С флагом в условии любой с админ-сессией сносил MFA насовсем, без аудита и
    алерта, ровно тем действием, для которого рубильник и задуман как защита."""
    key = await session.scalar(
        select(AdminPasskey).where(AdminPasskey.id == key_id, AdminPasskey.user_id == user_id)
    )
    if key is None:
        raise AppError("passkey_not_found", "Ключ не найден.", 404)
    if await count_keys(session, user_id) <= 1:
        raise AppError(
            "passkey_last_one",
            "Это последний ключ. Заведи второй, прежде чем удалять этот — иначе вход останется "
            "на одном пароле.",
            409,
        )
    await session.delete(key)
