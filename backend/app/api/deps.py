"""Shared FastAPI dependencies."""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from functools import partial
from typing import Annotated

import jwt
from fastapi import Depends, Header, Request
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import get_settings
from app.core.db import SessionFactory, get_session
from app.core.errors import AppError
from app.core.flags import new_accent_open
from app.core.redis import redis as _redis
from app.core.security import decode_access_claims, decode_access_payload, decode_pay_claims
from app.models.user import User, is_admin_phone
from app.services import admin_account_service, passkey_service
from app.services.body_photo_check import BodyCheckProvider, make_body_check_provider
from app.services.storage import StorageProvider, make_storage
from app.services.vision_detect import VisionDetectProvider, make_vision_detect_provider
from app.services.weather import WeatherProvider, make_weather_provider
from app.workers.enqueue import (
    enqueue_autopost_gpt_image,
    enqueue_autopost_packshot,
    enqueue_autopost_send,
    enqueue_bg_removal,
    enqueue_daily_render,
    enqueue_look_tryon,
    enqueue_moderation,
    enqueue_mood_build,
    enqueue_onboarding_tryon,
    enqueue_remoderation,
    enqueue_shop_photos,
    enqueue_shop_sync_store,
    enqueue_stylist_answer,
    enqueue_tryon_saved,
)

_storage: StorageProvider = make_storage(get_settings())
# D-67: built once from settings (stateless — operates on raw bytes, no storage/session needed).
_vision_detect: VisionDetectProvider = make_vision_detect_provider(get_settings())
# §3.3: погода строится один раз из настроек — она без состояния, ходит по HTTP и кэширует в
# Valkey, а не в себе. На пустом ключе `make_weather_provider` молча отдаёт стаб: погода —
# украшение, и её отсутствие не имеет права ронять старт.
_weather: WeatherProvider = make_weather_provider(get_settings())
ModerationEnqueuer = Callable[[int], Awaitable[None]]
# §4.1: (user_id, look_id, body_key, plan, charge-токен "" | "quota" | "spend:<key>") →
# постановка цепочки примерки образа (D-55: лук может списываться из кошелька LOOK).
LookTryOnEnqueuer = Callable[[int, int, str, list[dict[str, object]], str], Awaitable[None]]
#: Волна 3 (5.2): (user, look, тело, план, charge, бюджет, surface, товар, режим).
TryonSavedEnqueuer = Callable[..., Awaitable[None]]
# §3.3: (user_id, look_id, model_key, plan, generation_mode) → отрисовка образа дня.
DailyRenderEnqueuer = Callable[[int, int, str, list[dict[str, object]], str], Awaitable[None]]
#: SWAP 2.0, волна 1 (§2.4): (user_id, look_id, [[slot, product_id], …]) → задача входа.
OnboardingTryonEnqueuer = Callable[[int, int, list[list[object]]], Awaitable[None]]
#: Волна 4 (1.3): (id ответа Нити) → задача ответа.
StylistAnswerEnqueuer = Callable[[int], Awaitable[None]]
MoodBuildEnqueuer = Callable[[int], Awaitable[None]]
# D-0.36: (connector_key) → ручное снятие фида магазина из CRM; False = arq задачу не принял.
ShopSyncEnqueuer = Callable[[str], Awaitable[bool]]
# Владелец 21.09: (product_id) → доготовить ОСТАЛЬНЫЕ кадры карточки по сигналу из ленты.
ShopPhotosEnqueuer = Callable[[int], Awaitable[bool]]
# D-175/D-176: (post_id, version, когда) → отложенная отправка поста в Telegram-канал.
AutopostSendEnqueuer = Callable[[int, int, datetime], Awaitable[None]]
# §12.1: (post_id, product_id, метка запуска) → пэкшот вещи образа в очереди медиа.
AutopostPackshotEnqueuer = Callable[[int, int, str], Awaitable[None]]
#: §16: (post_id, token) → задача картинки GPT в медиа-очереди.
AutopostGptImageEnqueuer = Callable[[int, str], Awaitable[None]]


def admin_revoked_key(jti: str) -> str:
    """QS-M10: Valkey denylist entry for a revoked (logged-out) admin token jti."""
    return f"admin:revoked:{jti}"


def seed_token_key(user_id: int) -> str:
    """D-86: jti ЕДИНСТВЕННОГО живого доступа к посевному аккаунту.

    Не денайлист, а наоборот — «кто сейчас действующий». Новая выдача перезаписывает ключ, и
    предыдущий токен умирает в ту же секунду. Денайлист копил бы отозванные jti и позволял
    держать пять параллельных доступов к одному аккаунту; здесь их всегда ровно один.
    """
    return f"seed:tok:{user_id}"


# Куда посевному токену нельзя. Он выпущен для одного: публиковать вещи, вести сделки и чаты,
# править собственный профиль — то есть делать ровно то, что делает человек в приложении.
#
# Всё остальное — это либо распоряжение аккаунтом как объектом (удалить себя, переписать
# согласия), либо чужая зона (админка, касса, вход). Разрешать их значит превращать
# «доступ к посевному профилю» в универсальный ключ, а он лежит в localStorage админки.
#
# SWAP 2.0 (security 19.10): у посева в 2.0 назначения нет — стилист, «Сегодня», стиль, звёзды,
# мерки и дата рождения ему закрыты (за ними платные вызовы и ПД).
_SEED_FORBIDDEN_PREFIXES = (
    "/admin",
    "/auth",
    "/billing",
    "/stylist",
    "/today",
    "/style",
    "/stars",
    "/me/entitlements",
    # Префиксом, а не точным путём (security L-7): подпути мерок и даты рождения из волн 1–3
    # (`/users/me/fit/…`) закрыты посеву без правки этого списка.
    "/users/me/fit",
    "/users/me/birth",
    # Волна 1 (§2.3, security M-2): онбординг 2.0 — фото тела и бесплатная примерка входа.
    "/onboarding",
    # Волна 3 (5.2): фоновая примерка на её фигуре — платный вызов и фото тела.
    "/tryon/saved",
    # Волна 7 (security M-5): согласия по целям и настройки профиля — префиксами.
    "/users/me/consents",
    "/users/me/prefs",
)
_SEED_FORBIDDEN_PATHS = (
    "/users/me/consent",
    "/users/me/tryon-consent",
    "/users/me/trans-border-consent",
    "/users/me/telegram-consent",
    "/users/me/mood-face-consent",
    "/users/me/telegram-link-token",
    "/users/me/telegram-link",
)


def _seed_path_allowed(method: str, path: str) -> bool:
    if path.startswith(_SEED_FORBIDDEN_PREFIXES) or path in _SEED_FORBIDDEN_PATHS:
        return False
    # Самоудаление посевного аккаунта идёт только из CRM (`DELETE /admin/seed-accounts/{id}`),
    # где есть проверка на живые сделки и атрибуция модератора.
    return not (method == "DELETE" and path == "/users/me")


async def check_seed_token_state(redis: Redis, user: User, payload: dict[str, object]) -> None:
    """Жив ли посевной токен: аккаунт всё ещё посевной, не на паузе, и это ПОСЛЕДНЯЯ выдача.

    Отдельно от `_enforce_seed_token`, потому что нужна и WebSocket-рукопожатию, где нет
    `Request` и пути ручки: без неё вытесненный или приостановленный посевной токен держал бы
    сокет открытым до конца своего TTL (сверка спеки 2026-09-30).
    """
    jti = payload.get("jti")
    # Аккаунт мог перестать быть посевным (или им и не был, если токен подделан по форме).
    if not user.is_seed:
        raise AppError("unauthorized", "Сессия завершена. Войди снова.", 401)
    if user.seed_disabled_at is not None:
        raise AppError("seed_paused", "Посевной аккаунт на паузе.", 403)
    # Посев — инструмент Даром: с выключенным Даром и выданный раньше токен больше не работает
    # (security второго захода волны 7, LOW).
    if not get_settings().darom_enabled:
        raise AppError("seed_paused", "Посевные аккаунты выключены вместе с Даром.", 403)
    if not isinstance(jti, str) or await redis.get(seed_token_key(user.id)) != jti:
        # Токен вытеснен более поздней выдачей — либо это старая вкладка CRM, либо утёкшая копия.
        raise AppError("unauthorized", "Доступ к аккаунту перевыдан. Обнови страницу.", 401)


async def _enforce_seed_token(
    request: Request, redis: Redis, user: User, payload: dict[str, object]
) -> None:
    """Проверки, применимые ТОЛЬКО к доступу, выданному из CRM на посевной аккаунт.

    Живут здесь, а не в отдельной зависимости и не в middleware, по одной причине: через
    `get_current_user` проходит каждый аутентифицированный запрос, и «новый роут забыл повесить
    проверку» тут невозможно по построению.
    """
    moderator_id = payload.get("seed")
    await check_seed_token_state(redis, user, payload)
    if not _seed_path_allowed(request.method, request.url.path):
        raise AppError("forbidden", "Это действие недоступно из админки.", 403)

    # Аудит. Токен в лог не попадает никогда — только кто, от чьего имени и куда. Без этой
    # строки действие посевного аккаунта неотличимо от действия живого человека, а объясняться
    # придётся именно по конкретному сообщению в чате или по конкретной вещи.
    if request.method != "GET":
        logging.getLogger("swap.seed").info(
            "seed action mod=%s seed=%s %s %s",
            moderator_id,
            user.id,
            request.method,
            request.url.path,
        )


def bearer_amr(authorization: str | None) -> list[str]:
    """D-87: пройденные факторы из bearer'а (пусто, если их нет). Токен уже провалидирован
    в get_current_user — здесь только читается клейм. Публичная: `GET /admin/me` (R-25)
    отдаёт её фронту."""
    if not authorization or not authorization.lower().startswith("bearer "):
        return []
    try:
        amr = decode_access_payload(authorization[7:].strip()).get("amr")
    except jwt.InvalidTokenError:
        return []
    return amr if isinstance(amr, list) else []


def _bearer_jti(authorization: str | None) -> str | None:
    """Best-effort jti from a bearer access token (None if absent/invalid — the token was already
    validated by get_current_user, so this only reads the claim)."""
    if not authorization or not authorization.lower().startswith("bearer "):
        return None
    try:
        jti = decode_access_payload(authorization[7:].strip()).get("jti")
    except jwt.InvalidTokenError:
        return None
    return jti if isinstance(jti, str) else None


def bearer_token(authorization: Annotated[str | None, Header()] = None) -> str | None:
    """Raw bearer (валидируется соседним get_current_user, здесь только извлечение). D-60:
    нужен аналитике для session-псевдонима sha256(token)[:16] — сам токен никуда не пишется."""
    if authorization and authorization.lower().startswith("bearer "):
        return authorization[7:].strip() or None
    return None


BearerToken = Annotated[str | None, Depends(bearer_token)]


def get_redis() -> Redis:
    """Valkey client (rate-limit, ephemeral). Overridable in tests with a per-test client.

    Объявлен ДО `get_current_user`: `Depends(get_redis)` резолвится в момент определения
    функции, а не вызова, поэтому порядок в файле здесь значимый.
    """
    return _redis


async def get_current_user(
    request: Request,
    authorization: Annotated[str | None, Header()] = None,
    session: AsyncSession = Depends(get_session),
    redis: Redis = Depends(get_redis),
) -> User:
    """Resolve the bearer access token to a User. 401 on any problem."""
    if not authorization or not authorization.lower().startswith("bearer "):
        raise AppError("unauthorized", "Нужна авторизация.", 401)
    token = authorization[7:].strip()
    try:
        payload = decode_access_payload(token)
        user_id, tv = decode_access_claims(token)
    except jwt.InvalidTokenError as exc:
        raise AppError("unauthorized", "Сессия истекла, войди заново.", 401) from exc
    user = await session.get(User, user_id)
    if user is None:
        raise AppError("unauthorized", "Профиль не найден.", 401)
    if user.deleted_at is not None:  # account deleted (D-33) → block auth everywhere
        raise AppError("account_deleted", "Аккаунт удалён.", 403)
    # QS-L1 (B-65): an access token carrying a stale `tv` was revoked by a token_version bump
    # (logout-all / theft response) — refuse it before its TTL. tv is None only for legacy tokens
    # minted before the claim existed → the check is skipped for them. D-139 (R-34): admin CRM
    # tokens carry `tv` too, so «отключить учётку» (bump) kills a live 12h session here.
    if tv is not None and tv != user.token_version:
        raise AppError("unauthorized", "Сессия завершена. Войди снова.", 401)
    # D-139, security M-3: токен именной учётки оператора (`admin:{login}`) — обычный `access`,
    # и без этой строки он открывал бы все пользовательские ручки: `DELETE /users/me` ставил бы
    # `deleted_at` на строку оператора (учётка мертва навсегда, `enable`/`reset` этого не снимают),
    # тем же токеном можно было выдать себе согласия и публиковать вещи от админ-строки.
    # Оператор — не пользователь: вне `/admin/*` — 403. Супер-админ сюда не попадает (у него
    # обычный телефон). Настоящее закрытие — клейм `aud:"crm"` (R-60, TECHDEBT T-13).
    if is_admin_phone(user.phone) and not request.url.path.startswith("/admin"):
        raise AppError("forbidden", "Учётка оператора работает только в админке.", 403)
    # D-86: доступ, выданный модератором на посевной аккаунт, живёт по своим правилам.
    if payload.get("seed") is not None:
        await _enforce_seed_token(request, redis, user, payload)
    return user


async def require_new_accent_enabled(user: User = Depends(get_current_user)) -> User:
    """Гейт роутеров SWAP 2.0 (волна 0, §1.1): `NEW_ACCENT_ENABLED` или allowlist, иначе 404.

    404, а не 403 — как у магазина (`api/shop.require_shop_enabled`): до релиза ручек 2.0 для
    остальных не существует. Пользователь кэшируется зависимостями FastAPI, так что ручка, которая
    сама берёт `CurrentUser`, второй раз токен не разбирает. Настройки читаются на каждом запросе —
    тесты подменяют синглтон через `get_settings()`.
    """
    if not new_accent_open(get_settings(), user_id=user.id, phone=user.phone):
        raise AppError("not_found", "Не найдено.", 404)
    return user


def require_darom_enabled() -> None:
    """Гейт роутеров Даром для дня релиза 2.0 (§1.1): `DAROM_ENABLED=false` → 404 без
    переходного режима (владелец 19.10: покупок ноль, старые сборки упираются в стену
    обновления). Навешивается на `APIRouter(dependencies=…)` целиком; `/ws`, `/users/me`,
    `/events`, `/app/*` им не закрываются."""
    if not get_settings().darom_enabled:
        raise AppError("not_found", "Не найдено.", 404)


async def get_payer(
    request: Request,
    authorization: Annotated[str | None, Header()] = None,
    session: AsyncSession = Depends(get_session),
    redis: Redis = Depends(get_redis),
) -> User:
    """Кто платит: обычная сессия приложения ИЛИ токен оплаты сайта (`pay`, волна 6, 4.4). Токен
    оплаты пускают только ручки кассы, которые явно берут `PayerUser`; остальные его не принимают
    по типу. Проверки те же: аккаунт жив, `tv` свежий, учётка оператора не платит, бан — 403."""
    token = (
        (authorization or "")[7:].strip()
        if (authorization or "").lower().startswith("bearer ")
        else ""
    )
    try:
        user_id, tv = decode_pay_claims(token)
    except jwt.InvalidTokenError:
        user = await get_current_user(request, authorization, session, redis)
    else:
        found = await session.get(User, user_id)
        if found is None or (tv is not None and tv != found.token_version):
            raise AppError("unauthorized", "Сессия оплаты истекла. Запроси код заново.", 401)
        if found.deleted_at is not None:
            raise AppError("account_deleted", "Аккаунт удалён.", 403)
        if is_admin_phone(found.phone):
            raise AppError("forbidden", "Учётка оператора работает только в админке.", 403)
        user = found
    if user.banned_until is not None and user.banned_until > datetime.now(UTC):
        raise AppError("account_banned", "Аккаунт временно ограничен из-за нарушения.", 403)
    return user


async def get_active_user(user: User = Depends(get_current_user)) -> User:
    """A signed-in user who is NOT under a temp-ban (D-22). Gate for actions a banned
    fraudster must not take: «Хочу забрать» (request) and accept."""
    if user.banned_until is not None and user.banned_until > datetime.now(UTC):
        raise AppError("account_banned", "Аккаунт временно ограничен из-за нарушения.", 403)
    return user


# D-139 (draft), R-26: куда пускает сессия приглашённой учётки БЕЗ ключа (amr=[pwd]). Точное
# множество `(method, path)`, НЕ префикс: ничего с `{key_id}` (disable/enable/delete) здесь нет —
# иначе сессия одного пароля могла бы снимать второй фактор.
ENROLL_ALLOWLIST: frozenset[tuple[str, str]] = frozenset(
    {
        ("GET", "/admin/me"),
        ("POST", "/admin/logout"),
        ("GET", "/admin/passkeys"),
        ("POST", "/admin/passkeys/register/begin"),
        ("POST", "/admin/passkeys/register/finish"),
    }
)


async def get_moderator(
    request: Request,
    authorization: Annotated[str | None, Header()] = None,
    user: User = Depends(get_current_user),
    redis: Redis = Depends(get_redis),
    session: AsyncSession = Depends(get_session),
) -> User:
    """A signed-in moderator (D-24). Role lives in the DB (User.is_moderator), read per
    request — not encoded in the JWT — so revocation is immediate. 403 otherwise.

    D-87: здесь же — и второй фактор. Именно здесь, а не на префиксе `/admin`: через эту
    зависимость ходят и `admin.py`, и `admin_analytics.py`, и `ops.py` с `GET /admin/logs/dump`,
    роутер которого лежит ВНЕ admin-префикса. Гейт на пути оставил бы дамп логов однофакторным.

    D-139 (draft), R-26: две категории модераторов с РАЗНЫМИ правилами второго фактора.
    Супер-админ (`ADMIN_USER_ID`, строки в `admin_accounts` нет) — D-87 как есть: гейт спит при
    нуле ключей, слушает `WEBAUTHN_REQUIRED`. Приглашённая учётка (строка есть) — ключ обязателен
    ВСЕГДА, флаг не участвует; без ключа доступен только enrollment (`ENROLL_ALLOWLIST`).
    """
    if not user.is_moderator:
        raise AppError("forbidden", "Недостаточно прав.", 403)
    # QS-M10 (B-65): honour a server-side revocation — a /admin/logout denylists the token's jti, so
    # a leaked/stolen admin token stops working at once instead of surviving up to 12h.
    jti = _bearer_jti(authorization)
    if jti is not None and await redis.exists(admin_revoked_key(jti)):
        raise AppError("unauthorized", "Сессия завершена. Войди снова.", 401)
    acct = await admin_account_service.by_user_id(session, user.id)
    if acct is None:
        await _require_passkey_factor(authorization, user, session)
        return user
    # R-35 (belt-and-braces к bump'у tv): legacy-токен без `tv` в первые 12 ч после выката, или
    # любой другой путь мимо версии, — отключённая учётка не проходит ни в одну ручку.
    if acct.disabled_at is not None:
        raise AppError("unauthorized", "Сессия завершена. Войди снова.", 401)
    allowed = (request.method, request.url.path) in ENROLL_ALLOWLIST
    if await passkey_service.count_keys(session, user.id) == 0:
        if allowed:
            return user
        # 403, не 401: это «доделай регистрацию», а не «войди заново».
        raise AppError("passkey_enrollment_required", "Сначала заведи ключ входа (passkey).", 403)
    if "webauthn" not in bearer_amr(authorization):
        if allowed:  # чтобы /me и /logout работали из сессии одного пароля
            return user
        raise AppError("passkey_required", "Нужен вход с ключом. Войди заново.", 401)
    return user


async def _require_passkey_factor(
    authorization: str | None, user: User, session: AsyncSession
) -> None:
    """D-87. Гейт СПИТ, пока у учётки ноль ключей — даже при включённом рубильнике.

    Это не послабление, а единственная защита от локаута: включить `WEBAUTHN_REQUIRED=true`
    раньше, чем заведён первый ключ, иначе значит закрыть админку навсегда, включая ручки, через
    которые ключ заводится. Порядок раскатки: выкатить с флагом → завести ДВА ключа → включить.

    D-139: применяется ТОЛЬКО к супер-админу (строки в `admin_accounts` нет) — см. get_moderator.
    """
    s = get_settings()
    if not s.webauthn_required:
        return
    if await passkey_service.count_keys(session, user.id) == 0:
        return
    if "webauthn" not in bearer_amr(authorization):
        # 401, а не 403: это «войди заново, теперь с ключом», а не «тебе сюда нельзя».
        raise AppError("passkey_required", "Нужен вход с ключом. Войди заново.", 401)


async def get_superadmin(user: User = Depends(get_moderator)) -> User:
    """D-139 (draft), R-39/R-41: супер-админ = `ADMIN_USER_ID` (и только он). Поверх
    `get_moderator`, роль в токен не кладётся (как `is_moderator`, D-24). Приглашённый — 403;
    фронт не рисует `/admins` не-суперу, но это удобство, не защита."""
    if not admin_account_service.is_superadmin(user, get_settings()):
        raise AppError("forbidden", "Только для владельца.", 403)
    return user


def get_session_factory() -> async_sessionmaker[AsyncSession]:
    """The session FACTORY (not a request session) for services that open their own
    transaction — the points/interest atomic pattern. Overridable in tests."""
    return SessionFactory


def get_storage() -> StorageProvider:
    return _storage


def get_vision_detect_provider() -> VisionDetectProvider:
    """D-67 photo auto-detect provider (stub | anthropic). Overridable in tests with a fake."""
    return _vision_detect


def get_weather_provider() -> WeatherProvider:
    """§3.3 источник погоды (stub | openweather). Подменяется в тестах: подбор одежды не должен
    зависеть от того, какая сегодня погода на улице."""
    return _weather


def get_moderation_enqueuer() -> ModerationEnqueuer:
    return enqueue_moderation


def get_remoderation_enqueuer() -> ModerationEnqueuer:
    return enqueue_remoderation


def get_bg_removal_enqueuer() -> ModerationEnqueuer:
    """D-66: enqueue self-host background removal for a wardrobe item (takes the item id)."""
    return enqueue_bg_removal


def get_feed_bg_removal_enqueuer() -> ModerationEnqueuer:
    """D-142: та же постановка вырезки, но С ЗАДЕРЖКОЙ — для вещей, добавленных ИЗ ЛЕНТЫ.

    Спека обещала окно отмены, интерфейс показывает его тостом, а платный пэкшот стартовал в
    момент тапа: «Отменить» возвращал строку уже после того, как деньги ушли. Отдельная
    зависимость, а не параметр на общей: у своего фото окна отмены нет и в интерфейсе, и задержка
    там была бы просто торможением.
    """
    return partial(enqueue_bg_removal, delay_sec=get_settings().wardrobe_feed_bg_delay_sec)


def get_look_tryon_enqueuer() -> LookTryOnEnqueuer:
    """§4.1: enqueue the look try-on chain (worker + WS transport)."""
    return enqueue_look_tryon


def get_tryon_saved_enqueuer() -> TryonSavedEnqueuer:
    """Волна 3 (5.2): фоновая примерка одной вещи. Зависимостью, чтобы тесты подменяли очередь."""
    return enqueue_tryon_saved


def get_stylist_answer_enqueuer() -> StylistAnswerEnqueuer:
    """Волна 4 (1.3): ответ Нити. Зависимостью, чтобы тесты подменяли очередь."""
    return enqueue_stylist_answer


def get_mood_build_enqueuer() -> MoodBuildEnqueuer:
    """Волна 5 (1.3): сборка коллажа. Зависимостью, чтобы тесты подменяли очередь."""
    return enqueue_mood_build


def get_daily_render_enqueuer() -> DailyRenderEnqueuer:
    """§3.3: отрисовка образа дня на выбранной модели. Отдельно от примерки: без списания,
    модель постоянная, режим рендера зависит от того, чьё фото."""
    return enqueue_daily_render


def get_onboarding_tryon_enqueuer() -> OnboardingTryonEnqueuer:
    """SWAP 2.0, волна 1 (§2.4): примерка входа. Зависимостью, чтобы тесты подменяли очередь."""
    return enqueue_onboarding_tryon


def get_body_check_provider() -> BodyCheckProvider:
    """SWAP 2.0, волна 1 (§2.3): проверка фото тела. Собирается на запрос из настроек — это
    дёшево; зависимостью, чтобы тесты подменяли провайдер."""
    return make_body_check_provider(get_settings())


def get_shop_sync_enqueuer() -> ShopSyncEnqueuer:
    """D-0.36: ручное снятие фида из CRM (`POST /admin/shop/stores/{key}/sync`). Зависимость,
    а не прямой импорт: тесты подменяют её, как и остальные постановщики, — в живой ARQ из
    тестов ходить нельзя (чужой event loop, см. conftest)."""
    return enqueue_shop_sync_store


def get_shop_photos_enqueuer() -> ShopPhotosEnqueuer:
    """Сигнал из ленты «человек листает фото — готовь остальные кадры» (владелец 21.09).
    Зависимостью, как и остальные постановщики: в живой ARQ из тестов ходить нельзя."""
    return enqueue_shop_photos


def get_autopost_send_enqueuer() -> AutopostSendEnqueuer:
    """D-175/D-176: отложенная отправка одобренного поста. Зависимостью — тесты подменяют её,
    в живой ARQ из тестов ходить нельзя."""
    return enqueue_autopost_send


def get_autopost_packshot_enqueuer() -> AutopostPackshotEnqueuer:
    """§12.1: пэкшот вещи образа дня. Зависимостью — тесты подменяют её."""
    return enqueue_autopost_packshot


def get_autopost_gpt_image_enqueuer() -> AutopostGptImageEnqueuer:
    """§16: картинка образа дня через GPT. Зависимостью — тесты подменяют её."""
    return enqueue_autopost_gpt_image


CurrentUser = Annotated[User, Depends(get_current_user)]
ActiveUser = Annotated[User, Depends(get_active_user)]
PayerUser = Annotated[User, Depends(get_payer)]
ModeratorUser = Annotated[User, Depends(get_moderator)]
SuperAdminUser = Annotated[User, Depends(get_superadmin)]
SessionDep = Annotated[AsyncSession, Depends(get_session)]
SessionmakerDep = Annotated[async_sessionmaker[AsyncSession], Depends(get_session_factory)]
RedisDep = Annotated[Redis, Depends(get_redis)]
StorageDep = Annotated[StorageProvider, Depends(get_storage)]
VisionDetectDep = Annotated[VisionDetectProvider, Depends(get_vision_detect_provider)]
EnqueueDep = Annotated[ModerationEnqueuer, Depends(get_moderation_enqueuer)]
RemoderateDep = Annotated[ModerationEnqueuer, Depends(get_remoderation_enqueuer)]
BgRemovalEnqueueDep = Annotated[ModerationEnqueuer, Depends(get_bg_removal_enqueuer)]
FeedBgRemovalEnqueueDep = Annotated[ModerationEnqueuer, Depends(get_feed_bg_removal_enqueuer)]
LookTryOnEnqueueDep = Annotated[LookTryOnEnqueuer, Depends(get_look_tryon_enqueuer)]
TryonSavedEnqueueDep = Annotated[TryonSavedEnqueuer, Depends(get_tryon_saved_enqueuer)]
StylistAnswerEnqueueDep = Annotated[StylistAnswerEnqueuer, Depends(get_stylist_answer_enqueuer)]
MoodBuildEnqueueDep = Annotated[MoodBuildEnqueuer, Depends(get_mood_build_enqueuer)]
DailyRenderEnqueueDep = Annotated[DailyRenderEnqueuer, Depends(get_daily_render_enqueuer)]
OnboardingTryonEnqueueDep = Annotated[
    OnboardingTryonEnqueuer, Depends(get_onboarding_tryon_enqueuer)
]
BodyCheckDep = Annotated[BodyCheckProvider, Depends(get_body_check_provider)]
ShopSyncEnqueueDep = Annotated[ShopSyncEnqueuer, Depends(get_shop_sync_enqueuer)]
ShopPhotosEnqueueDep = Annotated[ShopPhotosEnqueuer, Depends(get_shop_photos_enqueuer)]
AutopostSendEnqueueDep = Annotated[AutopostSendEnqueuer, Depends(get_autopost_send_enqueuer)]
AutopostPackshotEnqueueDep = Annotated[
    AutopostPackshotEnqueuer, Depends(get_autopost_packshot_enqueuer)
]
AutopostGptImageEnqueueDep = Annotated[
    AutopostGptImageEnqueuer, Depends(get_autopost_gpt_image_enqueuer)
]
WeatherDep = Annotated[WeatherProvider, Depends(get_weather_provider)]
