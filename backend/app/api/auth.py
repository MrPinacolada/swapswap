"""Auth router — thin. SMS request/verify → JWT. Logic lives in services."""

from __future__ import annotations

import contextlib
import secrets

from fastapi import APIRouter, Request, Response
from redis.asyncio import Redis
from sqlalchemy import update

from app.api.deps import RedisDep, SessionmakerDep
from app.core.config import get_settings
from app.core.errors import AppError
from app.core.ratelimit import Window, client_ip, enforce, ip_bucket
from app.core.security import create_access_token, create_refresh_token
from app.models.user import User
from app.schemas.auth import (
    EntryConsentIn,
    LogoutIn,
    ReactivateIn,
    RefreshIn,
    RefreshOut,
    RequestCodeIn,
    RequestCodeOut,
    TokenOut,
    VerifyIn,
)
from app.services import (
    acquisition_service,
    analytics,
    auth_service,
    legal_service,
    tg_bot_service,
)
from app.services.sms_service import DevSmsProvider, SigmaSmsProvider, SmsProvider, SmsService
from app.ws.manager import manager as ws_manager

router = APIRouter(prefix="/auth", tags=["auth"])
_settings = get_settings()

# QS-L3: one-shot reactivation ticket (proves the SMS was just verified for a soft-deleted account).
_REACTIVATE_TICKET_TTL = 600  # 10 min — the user just confirms «Восстановить?» and continues


def _reactivate_key(ticket: str) -> str:
    return f"reactivate:ticket:{ticket}"


def _build_sms_provider() -> SmsProvider:
    # D-11 decided: прод — SigmaSMS (flash call + SMS-каскад); dev — код в UI.
    if _settings.sms_provider == "sigma":
        return SigmaSmsProvider(_settings)
    return DevSmsProvider()


_sms_provider = _build_sms_provider()


def _sms_service(redis_client: Redis) -> SmsService:
    """SmsService строится НА ЗАПРОС вокруг инжектированного клиента Valkey, а не один раз вокруг
    глобального. Глобальный клиент привязывается к тому event loop, в котором его впервые
    использовали: в тестах (loop на тест) это давало «Event loop is closed» в чужом тесте, а с
    dependency-override его вообще не подменить. Провайдер остаётся синглтоном — он без сокетов."""
    return SmsService(redis_client, _sms_provider, _settings)


@router.post("/request-code", response_model=RequestCodeOut)
async def request_code(
    body: RequestCodeIn, request: Request, redis: RedisDep, sm: SessionmakerDep
) -> RequestCodeOut:
    # QS-M2 (B-65): per-IP cap — the per-phone cooldown/daily-cap can't stop one host walking many
    # victims' numbers (SMS-pumping). Sits ahead of the per-phone guards in sms_service.
    # Security review 2026-10-19 (money M-3): второе окно по подсети (/24, /64) — в IPv6 один
    # /64 даёт неограниченно адресов, и окно по точному адресу его не держит, а каждый запрос
    # здесь стоит денег (звонок или SMS Sigma).
    ip = client_ip(request, _settings)
    await enforce(
        redis,
        [
            Window(
                f"rl:reqcode:ip:{ip}",
                _settings.auth_reqcode_ip_per_window,
                _settings.auth_reqcode_ip_window_sec,
            ),
            Window(
                f"rl:reqcode:net:{ip_bucket(ip)}",
                _settings.auth_reqcode_net_per_window,
                _settings.auth_reqcode_ip_window_sec,
            ),
        ],
    )
    code, resend_in = await _sms_service(redis).request_code(body.phone)
    # D-60: вход SMS-воронки (D-34 №1). Без телефона и без коррелятора к verify — пара считается
    # агрегатным ratio (BA-gate: pre-auth, токена нет; pre-auth-коррелятор = псевдо-ПД).
    async with sm() as s, s.begin():
        analytics.emit(s, "sms_sent")
        # D-136: отправка кода — единственная трата, которая случается у КАЖДОГО, и до этого
        # счётчика назвать её было нельзя: событие выше анонимно (user_id в потоке нет by
        # design), а rate-limit живёт в Valkey и стирается. Считаем по номеру, потому что здесь
        # ещё pre-auth и юзера может не быть вовсе.
        #
        # Известный недосчёт, осознанный: коды, отправленные ДО первой верификации (строки ещё
        # нет), сюда не попадают. Поэтому отчёт берёт минимум 1 на существующий аккаунт — за
        # первый код мы заплатили заведомо. Заводить строку юзера раньше верификации ради
        # точности счётчика нельзя: это создало бы аккаунт по чужому номеру без подтверждения.
        await s.execute(
            update(User).where(User.phone == body.phone).values(sms_sent=User.sms_sent + 1)
        )
    # D-11: surface the code only in dev mode (config prod-guard forbids dev mode in prod).
    # channel — мобилке для правильной копии: voice = «продиктуем код», flashcall = «введи
    # последние 6 цифр номера»; каскад до СМС живёт на стороне Sigma, отдельного статуса нет.
    if _settings.sms_provider == "sigma":
        channel = "voice" if _settings.sigma_primary_channel == "otpcall" else "flashcall"
    else:
        channel = "dev"
    return RequestCodeOut(
        resend_in=resend_in,
        dev_code=code if _settings.sms_dev_mode else None,
        channel=channel,
    )


def _entry_consent(consent: EntryConsentIn | None) -> auth_service.ConsentCapture | None:
    """SWAP 2.0, волна 1 (§1.1): галки экрана номера → согласие для журнала. Обе галки и
    актуальная версия — иначе `None`, и человек увидит гейт согласия после входа (422 на verify не
    бывает: вход дороже). Одна галка ПД ставит три цели — ПД, гео и передачу за рубеж (владелец
    13.10 и 14.10; риск legal принят владельцем 19.10); в журнале это три отдельных флага, и отзыв
    каждого отключает своё (`consent_gate`). С мудбордом v4 (D-197) та же галка ставит ещё
    «Примерку на моём фото» и «Моё фото в мудбордах» — той же строкой журнала. Хэши документов —
    серверные."""
    if consent is None or not (consent.pd and consent.terms):
        return None
    if consent.version != _settings.consent_version:
        return None
    return auth_service.ConsentCapture(
        version=consent.version,
        phone_pd=True,
        geo_pd=True,
        trans_border=True,
        age18=True,
        tos=True,
        platform=consent.platform,
        doc_hash_pp=legal_service.document_hash("privacy"),
        doc_hash_tos=legal_service.document_hash("tos"),
        tryon=True,
        mood_face=True,
    )


@router.post("/verify", response_model=TokenOut)
async def verify(
    body: VerifyIn, request: Request, sm: SessionmakerDep, redis: RedisDep
) -> TokenOut:
    # Security review 2026-10-19 (H-1): окно по адресу на самой ручке. Бюджет «пять попыток
    # на код» теперь атомарный в `verify_code`, а это окно держит объём: без него одна машина
    # гоняла бы Valkey тысячами пустых сравнений по чужим номерам.
    ip = client_ip(request, _settings)
    await enforce(
        redis,
        [
            Window(
                f"rl:verify:ip:{ip}",
                _settings.auth_verify_ip_per_window,
                _settings.auth_verify_ip_window_sec,
            ),
            # Подпись волны 0: окно по подсети — IPv6 /64 даёт неограниченно адресов.
            Window(
                f"rl:verify:net:{ip_bucket(ip)}",
                _settings.auth_verify_net_per_window,
                _settings.auth_verify_ip_window_sec,
            ),
        ],
    )
    # Authenticate first; 152-ФЗ consent is captured post-login (B-08) via POST /users/me/consent.
    await _sms_service(redis).verify_code(body.phone, body.code)
    # D-60: вторая половина SMS-воронки. Комментарий у `sms_sent` обещает «агрегатный ratio», но
    # считать его было не из чего: событие о том, что код ДОШЁЛ и подошёл, не отправлялось.
    # Из-за этого пять суток половина логинов падала на валидации провайдера, и заметно это стало
    # только при ручном разборе дампа (2026-08-17). `sms_verified / sms_sent` — и есть та самая
    # доходимость; она проседает и от отказов провайдера, и от недошедших звонков.
    # Эмитим ДО ветки реактивации: код там уже принят, вход состоялся.
    async with sm() as s, s.begin():
        analytics.emit(s, "sms_verified")
    # QS-L3 (B-65, D-33 gate): a verified phone that maps to a SOFT-DELETED account is NOT logged in
    # outright — return a reactivation prompt + one-shot ticket. The mobile shows «Восстановить
    # аккаунт?» then POSTs /auth/reactivate (no silent reactivation — legal). After 30d the phone is
    # HMAC'd so this never matches → a fresh account is created below, as normal.
    deleted_id = await auth_service.deleted_user_id(sm, body.phone)
    if deleted_id is not None:
        ticket = secrets.token_urlsafe(32)
        await redis.set(_reactivate_key(ticket), str(deleted_id), ex=_REACTIVATE_TICKET_TTL)
        return TokenOut(
            access_token="",
            refresh_token="",
            is_new_user=False,
            consent_required=False,
            reactivation_required=True,
            reactivation_ticket=ticket,
        )
    user_id, is_new, consent_required = await auth_service.get_or_create_user(
        sm,
        body.phone,
        consent_version=_settings.consent_version,
        entry_consent=_entry_consent(body.consent),
    )
    # Атрибуция «с какой рекламы пришла» (owner 2026-08-12): для НОВОГО юзера ищем клик
    # «скачать» с того же IP на лендинге за 72ч (см. acquisition_service — почему только IP и
    # почему это примерно). Ошибки глотаются внутри — аналитика не повод сломать вход.
    if is_new:
        await acquisition_service.match_registration(sm, user_id, client_ip(request, _settings))
    # Вошёл через Telegram-бота (D-73) → бот уже подтвердил и номер, и владение чатом: привязку
    # делаем сами, без второго танца с deep-link (owner 2026-07-30). Согласия на уведомления это
    # не даёт — до галки в профиле бот молчит (_active_chat_id), бонус тоже ждёт её.
    await tg_bot_service.link_after_login(sm, redis, _settings, user_id, body.phone)
    token_version = await auth_service.get_token_version(sm, user_id)
    return TokenOut(
        access_token=create_access_token(user_id, token_version=token_version),
        refresh_token=create_refresh_token(user_id, token_version=token_version),
        is_new_user=is_new,
        consent_required=consent_required,
    )


@router.post("/reactivate", response_model=TokenOut)
async def reactivate(
    body: ReactivateIn, request: Request, sm: SessionmakerDep, redis: RedisDep
) -> TokenOut:
    """QS-L3 (B-65): the user confirmed «Восстановить аккаунт?» → consume the one-shot ticket,
    restore the account, mint tokens. consent_required=True (consent was nulled at deletion) → the
    ConsentGate forces fresh re-consent before anything resumes (legal)."""
    # Гейт 26.10, M-2: ручка до входа — то же окно по IP, что у refresh.
    await enforce(redis, [_refresh_window(request)])
    raw = await redis.getdel(_reactivate_key(body.ticket))  # single-use
    if raw is None:
        raise AppError("reactivation_expired", "Время на восстановление истекло.", 401)
    user_id = int(raw)
    await auth_service.reactivate(sm, user_id)
    token_version = await auth_service.get_token_version(sm, user_id)
    return TokenOut(
        access_token=create_access_token(user_id, token_version=token_version),
        refresh_token=create_refresh_token(user_id, token_version=token_version),
        is_new_user=False,
        consent_required=True,  # consent nulled at deletion → fresh re-consent required (legal)
    )


@router.post("/refresh", response_model=RefreshOut)
async def refresh(
    body: RefreshIn, request: Request, sm: SessionmakerDep, redis: RedisDep
) -> RefreshOut:
    """B-07: redeem a refresh token for a new access (+ rotated refresh). Per-IP rate-limited
    (DoS / secret brute-force). Reuse of a rotated token revokes the family (401 token_reuse),
    кроме короткого окна повтора из той же сети (D-188)."""
    await enforce(redis, [_refresh_window(request)])
    access, new_refresh = await auth_service.rotate_refresh(
        sm, redis, body.refresh_token, client_net=ip_bucket(client_ip(request, _settings))
    )
    return RefreshOut(access_token=access, refresh_token=new_refresh)


def _refresh_window(request: Request) -> Window:
    ip = client_ip(request, _settings)  # QS-M1: proxy-aware
    return Window(
        f"rl:refresh:ip:{ip}",
        _settings.auth_refresh_ip_per_window,
        _settings.auth_refresh_ip_window_sec,
    )


@router.post("/logout", status_code=204, response_class=Response)
async def logout(
    body: LogoutIn, request: Request, sm: SessionmakerDep, redis: RedisDep
) -> Response:
    """Выход на сервере (гейт 26.10, security M-1): «Выйти» гасит этот refresh, «Выйти на всех
    устройствах» (`all`) — все сессии человека. Без access-токена: он мог уже истечь. Ответ всегда
    204, по нему нельзя проверять токены."""
    await enforce(redis, [_refresh_window(request)])
    revoked = await auth_service.logout(sm, redis, body.refresh_token, everywhere=body.all)
    if revoked is not None:
        # Токен сокета проверяется только на рукопожатии: открытые сокеты на украденном телефоне
        # иначе получали бы события дальше (перепроверка 26.10, L-b). Как при удалении аккаунта.
        with contextlib.suppress(Exception):
            await ws_manager.close_user(revoked)
    return Response(status_code=204)
