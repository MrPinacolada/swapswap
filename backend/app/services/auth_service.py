"""Auth domain logic — turn a verified phone into a user (+ explicit 152-ФЗ consent capture,
D-28).

Race-safe under concurrent first-verifies: the user is upserted ON CONFLICT(phone) — «новый» ровно
тот запрос, чья вставка прошла, — and the consent audit row + denormalized snapshot are written,
all inside one atomic transaction.
"""

from __future__ import annotations

import contextlib
import hashlib
import logging
import time
from dataclasses import dataclass
from datetime import UTC, datetime

import jwt
from redis.asyncio import Redis
from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import get_settings
from app.core.db import atomic
from app.core.errors import AppError
from app.core.security import create_access_token, create_refresh_token, decode_refresh_token
from app.models.new_accent import MoodBuild
from app.models.user import User
from app.models.user_consent import UserConsent
from app.services import analytics, consent_gate, consents, render_cache

_log = logging.getLogger(__name__)


@dataclass(frozen=True)
class ConsentCapture:
    """The validated consent to persist (the handler has already enforced the required
    flags + version match). doc_hash_* pin the exact text the subject accepted."""

    version: str
    phone_pd: bool
    geo_pd: bool
    trans_border: bool
    age18: bool
    tos: bool
    platform: str | None
    doc_hash_pp: str | None
    doc_hash_tos: str | None
    #: Мудборд v4, шаг 6 (D-197): галка ПД включает и «Примерку на моём фото», и «Моё фото в
    #: мудбордах». `None` — форма этих целей не несёт (клиент 0.1.x): в журнал идёт текущее.
    tryon: bool | None = None
    mood_face: bool | None = None


async def get_or_create_user(
    sm: async_sessionmaker[AsyncSession],
    phone: str,
    *,
    consent_version: str,
    entry_consent: ConsentCapture | None = None,
) -> tuple[int, bool, bool]:
    """Return (user_id, is_new_user, consent_required). No consent is captured here (B-08):
    the user authenticates first (phone = contract basis, ст.6 ч.1 п.5); 152-ФЗ consent is
    submitted post-login via submit_consent. is_new_user is True only on the phone's first-ever
    verification (the `users` row was created by this request). consent_required = no consent on
    file OR a stale version (→ the mobile ConsentGate fires)."""
    async with atomic(sm) as session:
        created = (
            await session.execute(
                pg_insert(User)
                .values(phone=phone)
                .on_conflict_do_nothing(index_elements=["phone"])
                .returning(User.id)
            )
        ).scalar_one_or_none() is not None
        row = (
            await session.execute(
                select(User.id, User.consent_given_at, User.consent_version).where(
                    User.phone == phone
                )
            )
        ).one_or_none()
        if row is None:  # unreachable after the upsert; keeps types honest
            raise AppError("user_create_failed", "Не удалось создать профиль.", 500)
        # «Новичок» — строка `users` создана этим запросом (до выпила Даром признаком был
        # применённый стартовый бонус; от него атрибуция установок и AppMetrica).
        is_new = created
        analytics.emit(session, "sms_verified", props={"is_new_user": is_new})
        consent_required = row.consent_given_at is None or row.consent_version != consent_version
        # SWAP 2.0, волна 1 (§1.1): галки экрана номера пишутся ЗДЕСЬ, той же транзакцией, что и
        # пользователь, — только когда согласие нужно (иначе каждый вход добавлял бы строку в
        # журнал). Своим SAVEPOINT: сбой записи согласия не роняет вход — человек увидит гейт.
        if entry_consent is not None and consent_required:
            try:
                async with session.begin_nested():
                    await write_consent(session, user_id=row.id, capture=entry_consent)
                consent_required = False
            except Exception:  # noqa: BLE001
                _log.warning("entry consent not stored user=%s", row.id, exc_info=True)
        return row.id, is_new, consent_required


async def deleted_user_id(sm: async_sessionmaker[AsyncSession], phone: str) -> int | None:
    """QS-L3: the id of a SOFT-DELETED account for this phone, or None. The phone is still plaintext
    (unique) until the 30d pseudonymization worker HMACs it, so a match here = the same identified
    person re-authenticating within the reactivation window (D-33 gate)."""
    async with sm() as session:
        uid = await session.scalar(
            select(User.id).where(User.phone == phone, User.deleted_at.is_not(None))
        )
        return int(uid) if uid is not None else None


async def reactivate(sm: async_sessionmaker[AsyncSession], user_id: int) -> None:
    """QS-L3 (D-33 gate: PM=reactivate + legal=proceed-with-safeguards): restore a soft-deleted
    account after the user's EXPLICIT «Восстановить аккаунт?» confirmation. Clears deleted_at and
    audits the event; consent was nulled at deletion, so consent_required is True → the ConsentGate
    forces fresh re-consent before anything resumes. Purged artifacts (avatar/items/geo) stay purged
    — the user re-enters them. Idempotent: an already-active row is a no-op."""
    async with atomic(sm) as session:
        user = await session.get(User, user_id, with_for_update=True)
        if user is None or user.deleted_at is None:
            return  # gone / already active
        user.deleted_at = None
        # Волна 7 (security M-2): быстрые флаги целей — тоже заново. Удаление их уже сбрасывает, а
        # здесь — для аккаунтов, удалённых раньше этой правки: гейт зарубежных вызовов смотрит на
        # флаги, и по старому «да» передачи шли бы до нового согласия.
        user.trans_border_consent = False
        user.geo_consent = False
        user.telegram_consent = False
        user.mood_face_consent = None
        # Anonymized funnel signal (no user_id — analytics is PD-free by design, D-34). The per-user
        # accountability legal asked for is the forced re-consent UserConsent row written after
        # (consent_required=True → ConsentGate → /users/me/consent) — an append-only audit.
        analytics.emit(session, "account_reactivated")


async def get_token_version(sm: async_sessionmaker[AsyncSession], user_id: int) -> int:
    """Current refresh-token family version (B-07) — embedded as `tv` in a new refresh."""
    async with sm() as session:
        return await session.scalar(select(User.token_version).where(User.id == user_id)) or 0


async def bump_token_version(
    sm: async_sessionmaker[AsyncSession], user_id: int, *, only_if: int | None = None
) -> bool:
    """Revoke the whole refresh-token family (detected reuse/theft, logout-all): bumping `tv` makes
    every outstanding refresh fail its version check (B-07).

    `only_if` — бампать, только если текущая версия равна этой (одним условным UPDATE, без гонки
    «прочитал — записал»). Нужно повтору refresh: отзывать стоит только ЖИВУЮ семью. True —
    версия выросла.
    """
    stmt = update(User).where(User.id == user_id)
    if only_if is not None:
        stmt = stmt.where(User.token_version == only_if)
    async with sm() as session, session.begin():
        res = await session.execute(stmt.values(token_version=User.token_version + 1))
    return bool(getattr(res, "rowcount", 0))


#: D-188: окно, в которое повтор только что отработанного refresh считается потерянным ответом, а
#: не кражей. Ответ на ротацию не дошёл до хранилища устройства (перезапуск OTA, обрыв связи),
#: и следующий запуск предъявляет прежний токен. Живёт от ПЕРВОГО обмена, повторы его не продлевают.
_REPLAY_GRACE_SEC = 30
_REPLAY_GRACE = "rt:grace:{jti}"


def _net_tag(client_net: str) -> str:
    """Метка сети для окна повтора: сам адрес в Valkey не кладём."""
    return hashlib.sha256(client_net.encode()).hexdigest()[:16]


async def rotate_refresh(
    sm: async_sessionmaker[AsyncSession], redis: Redis, refresh_token: str, *, client_net: str
) -> tuple[str, str]:
    """Validate a refresh token, detect reuse, rotate (B-07). Returns (access, new_refresh) or
    raises AppError (401/403). Single-use: the old `jti` is spent in a Valkey set; a replay of a
    spent jti is treated as theft → the whole family is revoked via token_version.

    Исключение одно (D-188): повтор из той же подсети (`ip_bucket`) в первые `_REPLAY_GRACE_SEC`
    получает новую пару без отзыва. Дальше по этому пути идут те же проверки, что и у первого
    обмена: вышедший токен, удалённый аккаунт и отозванная семья пары не получат."""
    try:
        claims = decode_refresh_token(refresh_token)
    except jwt.InvalidTokenError as e:
        raise AppError("unauthorized", "Сессия истекла, войди заново.", 401) from e

    # QS-M3 (B-65): claim the jti ATOMICALLY (SET NX EX) as the single-use spend, BEFORE minting.
    # The old exists()→…→set() was a TOCTOU: two concurrent redemptions of the same token both saw
    # the jti un-spent and both minted a family, defeating theft-detection. Now the first redemption
    # wins the claim; any concurrent/replayed redemption of the same jti fails to claim → reuse.
    if await redis.exists(_LOGGED_OUT.format(jti=claims.jti)):
        # Вышла на этом устройстве (гейт 26.10): обычный 401, остальные её сессии живут.
        raise AppError("unauthorized", "Сессия истекла, войди заново.", 401)
    spent_key = f"rt:spent:{claims.jti}"
    ttl = max(1, claims.exp - int(time.time()))  # spend the old jti for its remaining life
    claimed = await redis.set(spent_key, "1", nx=True, ex=ttl)
    grace_key = _REPLAY_GRACE.format(jti=claims.jti)
    net_tag = _net_tag(client_net)
    if claimed:
        # Не записалось — окна нет, и повтор пойдёт строгим путём ниже: ошибаемся в сторону отзыва.
        with contextlib.suppress(Exception):
            await redis.set(grace_key, net_tag, ex=_REPLAY_GRACE_SEC)
    elif await redis.get(grace_key) == net_tag:
        # Только здесь видно, разовый ли повтор и у кого: кражу из той же подсети иначе не найти.
        _log.warning("auth: refresh replay in grace user=%s jti=%s", claims.user_id, claims.jti[:8])
    else:
        # Повтор отработанного токена = кража, отзываем семью. Но только ЖИВУЮ (HR5 2026-10-19,
        # M-1): токен из уже отозванной семьи (прежняя кража, «выйти везде») иначе бампал бы
        # версию при каждом повторе — постоянный принудительный выход по одному старому токену
        # весь его 30-дневный срок, а «выйти везде» переставало бы помогать.
        await bump_token_version(sm, claims.user_id, only_if=claims.token_version)
        raise AppError(
            "token_reuse", "Сессия отозвана из соображений безопасности. Войди заново.", 401
        )

    async with sm() as session:
        user = await session.get(User, claims.user_id)
        if user is None or user.deleted_at is not None:
            raise AppError("account_deleted", "Аккаунт недоступен.", 403)
        if claims.token_version != user.token_version:
            raise AppError("unauthorized", "Сессия истекла, войди заново.", 401)
        tv = user.token_version

    return (
        create_access_token(claims.user_id, token_version=tv),  # QS-L1: carry tv for revocation
        create_refresh_token(claims.user_id, token_version=tv),
    )


#: refresh, по которому вышли на сервере (`logout`): живёт до истечения самого токена.
_LOGGED_OUT = "rt:out:{jti}"


async def logout(
    sm: async_sessionmaker[AsyncSession], redis: Redis, refresh_token: str, *, everywhere: bool
) -> int | None:
    """Выход на сервере (гейт 26.10, security M-1): refresh гасится как отработанный — обменять его
    больше нельзя; `everywhere` — «Выйти на всех устройствах»: версия токенов растёт, и все
    refresh и access человека перестают проходить проверку. Только живой семьи (как у повтора
    refresh): старый токен из уже отозванной семьи ничего не трогает. Чужой или битый токен —
    тихо ничего: ответ одинаков, по нему нельзя проверять токены.

    Возвращает id человека, если все его сессии отозваны сейчас (вызывающий закрывает сокеты).

    Отработанный jti здесь кражей не считается (перепроверка 26.10, L-c не взят): «Выйти», нажатое
    во время рефреша, приходит с прежним токеном, и такая проверка выкидывала бы человека на всех
    устройствах. Свежий токен из этого рефреша клиент гасит сам (`store/auth.ts`)."""
    try:
        claims = decode_refresh_token(refresh_token)
    except jwt.InvalidTokenError:
        return None
    ttl = max(1, claims.exp - int(time.time()))
    # Своя метка, а не «отработан»: повтор отработанного считается кражей и гасит все сессии, а
    # запоздалый refresh этого же устройства после выхода — не кража (см. `rotate_refresh`).
    with contextlib.suppress(Exception):
        await redis.set(_LOGGED_OUT.format(jti=claims.jti), "1", ex=ttl)
    if everywhere and await bump_token_version(sm, claims.user_id, only_if=claims.token_version):
        return claims.user_id
    return None


async def submit_consent(
    sm: async_sessionmaker[AsyncSession], *, user_id: int, capture: ConsentCapture
) -> list[str]:
    """Persist post-login 152-ФЗ consent (B-08, D-28): append the audit row + refresh the User
    snapshot (denormalized consent_given_at/version + trans_border/geo gates), atomically. The
    handler has already enforced required flags + version. Re-submitting (e.g. granting geo
    later) just appends another audit row and re-stamps the snapshot — gate reads the snapshot."""
    async with atomic(sm) as session:
        return await write_consent(session, user_id=user_id, capture=capture)


async def write_consent(
    session: AsyncSession, *, user_id: int, capture: ConsentCapture
) -> list[str]:
    """Тело `submit_consent` в открытой транзакции вызывающего (волна 1, §1.1: запись согласия с
    экрана номера идёт одной транзакцией с созданием пользователя). Возвращает ключи кадров кэша
    рендера, которые вызывающий удаляет после commit (при отзыве трансграничного согласия)."""
    from app.services.mood import consts as mood_consts

    # Лок строки до журнала: параллельный `consents.set_purpose` не разведёт строку и флаги
    # (security L9 волны 7). Строку создают раньше в этой же транзакции (вход) или она есть.
    cur = (
        await session.execute(
            select(
                User.phone,
                User.tryon_consent,
                User.mood_face_consent,
                User.telegram_consent,
                User.onboarding_state,
            )
            .where(User.id == user_id)
            .with_for_update()
        )
    ).one_or_none()
    # Вход 3 (17–20.11) спрашивал «Примерять образы на моём фото» отдельной отметкой: снятая там
    # отметка — её явное «нет», галка нового текста его не перебивает (гейты 20.11, L-1).
    refused_tryon = (
        cur is not None and not cur.tryon_consent and (cur.onboarding_state or {}).get("flow") == 3
    )
    tryon = bool(cur and cur.tryon_consent) or (capture.tryon is True and not refused_tryon)
    mood_face = cur.mood_face_consent if cur is not None else None
    # D-197: галка даёт фото в мудбордах, кроме явного «без моего фото» раньше (его не
    # перебиваем) и демо-логина сторов (там мудборды только без фото).
    face_granted = (
        capture.mood_face is True
        and mood_face is not False
        and not consent_gate.is_demo_phone(cur.phone if cur is not None else None)
    )
    if face_granted:
        mood_face = True
    now = datetime.now(UTC)
    session.add(
        UserConsent(
            user_id=user_id,
            consent_version=capture.version,
            phone_pd=capture.phone_pd,
            geo_pd=capture.geo_pd,
            trans_border=capture.trans_border,
            # Одна трансграничная цель — одна отметка в журнале (owner 2026-08-31, D-129):
            # доставка пушей больше не отдельное согласие, и строка обязана говорить это
            # прямо, а не оставлять `false` у человека, которому мы уведомления шлём.
            push_transborder=capture.trans_border,
            age18=capture.age18,
            tos=capture.tos,
            # Остальные цели строка несёт как есть: иначе журнал «отзывал» бы их молча.
            tryon=tryon,
            telegram=bool(cur and cur.telegram_consent),
            mood_face=mood_face is True,
            mood_face_v=mood_consts.FACE_CONSENT_V if face_granted else None,
            doc_hash_pp=capture.doc_hash_pp,
            doc_hash_tos=capture.doc_hash_tos,
            platform=capture.platform,
        )
    )
    await session.execute(
        update(User)
        .where(User.id == user_id)
        .values(
            consent_given_at=now,
            consent_version=capture.version,
            trans_border_consent=capture.trans_border,
            geo_consent=capture.geo_pd,
            tryon_consent=tryon,
            mood_face_consent=mood_face,
            # Отзыв гео этой же формой стирает и её координаты, как `set_purpose` (security M2).
            **({} if capture.geo_pd else {"lat": None, "lon": None}),
        )
    )
    analytics.emit(
        session,
        "consent_granted",
        props={
            "version": capture.version,
            "geo_pd": capture.geo_pd,
            "trans_border": capture.trans_border,
            "platform": capture.platform,
        },
    )
    # SWAP 2.0, волна 0 (§2.4, security 19.10): трансграничное согласие снято — кадры тела
    # в кэше цепочки рендера больше хранить не на что. Строки — здесь, объекты удаляет
    # вызывающий после commit (ключи возвращаются), остальное добирает свип сирот.
    stale_frames: list[str] = []
    if not capture.trans_border:
        stale_frames = await render_cache.purge_user(session, user_id)
    return stale_frames


async def grant_tryon_consent(
    sm: async_sessionmaker[AsyncSession],
    *,
    user_id: int,
    platform: str | None = None,
    doc_hash_pp: str | None = None,
) -> None:
    """Capture the point-of-use Цель 5 consent for try-on (B-13/D-37): flip the User.tryon_consent
    fast gate + append a UserConsent audit row (tryon=True) carrying the user's CURRENT other flags
    forward. This is specific, informed consent at the moment the body photo is first sent abroad —
    legally stronger than a global re-consent bump. Re-granting just appends another audit row."""
    async with atomic(sm) as session:
        # Лок строки: параллельное переключение не разведёт журнал и флаги (волна 7, M-8).
        user = await session.get(User, user_id, with_for_update=True)
        if user is None:
            raise AppError("account_deleted", "Аккаунт недоступен.", 403)
        if user.tryon_consent:
            return  # повтор — без новой строки журнала (security M1 волны 7)
        consents.require_base(user)
        session.add(
            UserConsent(
                user_id=user_id,
                consent_version=user.consent_version or get_settings().consent_version,
                phone_pd=True,  # contract basis (ст.6 ч.1 п.5) — always logged true
                geo_pd=user.geo_consent,
                trans_border=user.trans_border_consent,
                age18=True,  # gated at registration; a using account has accepted it
                tos=True,
                tryon=True,
                telegram=user.telegram_consent,
                push_transborder=user.trans_border_consent,  # D-129: следует за trans_border
                doc_hash_pp=doc_hash_pp,
                platform=platform,
            )
        )
        user.tryon_consent = True
        analytics.emit(session, "tryon_consent_granted", props={"platform": platform})


async def revoke_tryon_consent(
    sm: async_sessionmaker[AsyncSession],
    *,
    user_id: int,
    platform: str | None = None,
    doc_hash_pp: str | None = None,
) -> None:
    """Снятая отметка «Примерять образы на моём фото» (вход 3; security 17.11, M-2): флаг гаснет,
    строка журнала с `tryon=False`. Фото не удаляется: оно может служить лицу на коллаже, а
    без обеих отметок его удаляет вызывающий."""
    async with atomic(sm) as session:
        user = await session.get(User, user_id, with_for_update=True)
        if user is None or not user.tryon_consent:
            return
        session.add(
            UserConsent(
                user_id=user_id,
                consent_version=user.consent_version or get_settings().consent_version,
                phone_pd=True,
                geo_pd=user.geo_consent,
                trans_border=user.trans_border_consent,
                age18=True,
                tos=True,
                tryon=False,
                telegram=user.telegram_consent,
                push_transborder=user.trans_border_consent,
                mood_face=user.mood_face_consent,
                doc_hash_pp=doc_hash_pp,
                platform=platform,
            )
        )
        user.tryon_consent = False


async def set_mood_face_consent(
    sm: async_sessionmaker[AsyncSession],
    *,
    user_id: int,
    granted: bool,
    version: str,
    platform: str | None = None,
    doc_hash_pp: str | None = None,
) -> list[str]:
    """Волна 5 (2.5): «Разрешить» / «Нарисовать без моего фото». Флип быстрого гейта и строка
    журнала с `mood_face` и версией текста экрана, остальные флаги переносятся. Отзыв → id задач
    провайдера с её фото (просьба об удалении, 4.4). Демо-логину цель закрыта."""
    from app.services.mood import builds as mood_builds

    async with atomic(sm) as session:
        # Лок строки: параллельное переключение не разведёт журнал и флаги (волна 7, M-8).
        user = await session.get(User, user_id, with_for_update=True)
        if user is None:
            raise AppError("account_deleted", "Аккаунт недоступен.", 403)
        if granted and consent_gate.is_demo_2_0(user):
            raise AppError("mood_face_demo", "В демо-режиме коллаж рисуется без фото.", 403)
        if user.mood_face_consent is granted:
            return []  # то же решение — без новой строки журнала (security M1 волны 7)
        if granted:
            consents.require_base(user)
        session.add(
            UserConsent(
                user_id=user_id,
                consent_version=user.consent_version or get_settings().consent_version,
                phone_pd=True,
                geo_pd=user.geo_consent,
                trans_border=user.trans_border_consent,
                age18=True,
                tos=True,
                tryon=user.tryon_consent,
                telegram=user.telegram_consent,
                push_transborder=user.trans_border_consent,
                mood_face=granted,
                mood_face_v=version,
                doc_hash_pp=doc_hash_pp,
                platform=platform,
            )
        )
        was = user.mood_face_consent
        user.mood_face_consent = granted
        if was is True and not granted:
            # Разбор коллажа с её лицом уходит вместе с согласием (SPEC-3, шаг 14; юр-гейт 17.11).
            await session.execute(
                update(MoodBuild)
                .where(MoodBuild.user_id == user_id, MoodBuild.face_used.is_(True))
                .values(collage_read=None)
            )
            return await mood_builds.face_request_ids(session, user_id)
        return []


async def grant_trans_border_consent(
    sm: async_sessionmaker[AsyncSession],
    *,
    user_id: int,
    platform: str | None = None,
    doc_hash_pp: str | None = None,
) -> None:
    """Точечное согласие Цели 4 (фото вещи → зарубежный модератор), выданное В МОМЕНТ отказа.

    Зачем отдельная ручка, а не повторный POST /users/me/consent: тот перезаписывает ВСЕ цели
    разом, и отправка `geo_pd=false` (клиент не знает текущего значения) молча отозвала бы
    геосогласие вместе с точками самовывоза. Здесь остальные флаги переносятся из БД, а меняется
    ровно тот, из-за которого пришёл отказ.

    До этого вернуть снятую на старте галку было НЕЧЕМ: гейт согласий больше не показывался, а
    алерт при публикации звал в настройки профиля, где такого экрана нет (owner 2026-08-06).
    Зеркало grant_tryon_consent: флип быстрого гейта + append-only строка аудита.

    ⚠️ С 2026-08-31 (owner, D-129) эта же галка включает и ДОСТАВКУ УВЕДОМЛЕНИЙ: все
    трансграничные цели сведены в одну, `push_service` гейтит фанаут этим самым флагом. Отдельной
    ручки на пуши больше нет. Значит и текст, который человек видит перед этой отметкой, обязан
    называть обе передачи — фото и идентификатор устройства (`legal/pd-consent.md` §11.1)."""
    async with atomic(sm) as session:
        # Лок строки: параллельное переключение не разведёт журнал и флаги (волна 7, M-8).
        user = await session.get(User, user_id, with_for_update=True)
        if user is None:
            raise AppError("account_deleted", "Аккаунт недоступен.", 403)
        if user.trans_border_consent:
            return  # повтор — без новой строки журнала (security M1 волны 7)
        consents.require_base(user)
        session.add(
            UserConsent(
                user_id=user_id,
                consent_version=user.consent_version or get_settings().consent_version,
                phone_pd=True,  # contract basis (ст.6 ч.1 п.5) — always logged true
                geo_pd=user.geo_consent,
                trans_border=True,
                push_transborder=True,  # D-129: одна цель — одна отметка, см. submit_consent
                age18=True,  # gated at registration; a using account has accepted it
                tos=True,
                tryon=user.tryon_consent,
                telegram=user.telegram_consent,
                doc_hash_pp=doc_hash_pp,
                platform=platform,
            )
        )
        user.trans_border_consent = True
        analytics.emit(session, "trans_border_consent_granted", props={"platform": platform})


async def grant_telegram_consent(
    sm: async_sessionmaker[AsyncSession],
    *,
    user_id: int,
    platform: str | None = None,
    doc_hash_pp: str | None = None,
) -> None:
    """Point-of-use согласие на Telegram-канал (D-65 FR-6 / D-55 PR-B2): трансграничная передача
    chat_id + фактов событий в Telegram FZ-LLC (ОАЭ). Зеркало grant_tryon_consent: флип
    fast-гейта + append-only аудит-строка (telegram=True) с текущими остальными флагами.
    Берётся В МОМЕНТ подключения бота (кнопка в приложении), до выдачи link-токена."""
    async with atomic(sm) as session:
        # Лок строки: параллельное переключение не разведёт журнал и флаги (волна 7, M-8).
        user = await session.get(User, user_id, with_for_update=True)
        if user is None:
            raise AppError("account_deleted", "Аккаунт недоступен.", 403)
        if user.telegram_consent:
            return  # повтор — без новой строки журнала (security M1 волны 7)
        consents.require_base(user)
        session.add(
            UserConsent(
                user_id=user_id,
                consent_version=user.consent_version or get_settings().consent_version,
                phone_pd=True,
                geo_pd=user.geo_consent,
                trans_border=user.trans_border_consent,
                age18=True,
                tos=True,
                tryon=user.tryon_consent,
                telegram=True,
                push_transborder=user.trans_border_consent,  # D-129: следует за trans_border
                doc_hash_pp=doc_hash_pp,
                platform=platform,
            )
        )
        user.telegram_consent = True
        analytics.emit(session, "telegram_consent_granted", props={"platform": platform})


# `grant_push_transborder_consent` / `revoke_push_transborder_consent` УДАЛЕНЫ 2026-08-31 (owner,
# D-129): отдельного согласия на пуши больше нет — доставку гейтит `trans_border_consent`, а его
# выдаёт `grant_trans_border_consent` выше. Отзыв этой цели остаётся общим (обращение на
# support@ / удаление аккаунта, `legal/pd-consent.md` §11.4) и НЕ производится автоматически по
# системному переключателю уведомлений: тот же флаг держит модерацию фото и примерку, и молчаливый
# отзыв по «выключил уведомления» отнял бы у человека публикацию вещей.
