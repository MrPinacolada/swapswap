"""Реферальная программа (D-132). Роутер тонкий: логика — в services/referral_service.

Шесть ручек, из них две ПУБЛИЧНЫЕ (`resolve`, `claim-phone`) — вторая публичная форма в проекте
после заявки на вывоз (D-78), и защита у неё та же по составу: honeypot → окна по IP →
`captcha_service.verify()`. Сверх пикапа здесь есть третий ключ — токен ссылки: окна по IP не
ловят владельца ссылки, который перебирает чужие номера с разных адресов, а цель у него ровно
одна — набить себе связей.

Порядок операций в `claim-phone` зафиксирован спекой и повторяет разбор D-78:
  1. Pydantic (422, квота НЕ тратится) — формат, но НЕ существование номера.
  2. Honeypot → тихий «ок». Скрипту не за что зацепиться: успех и дроп неотличимы.
  3. Квоты по IP — ДО капчи, чтобы бот не жёг платные валидации Яндекса за наш счёт.
  4. Капча.
  5. Ветка выключена (пустой ключ HMAC) → тихий «ок», без записи.
  6. Кап «разных номеров на один токен в сутки» — ДО разбора токена, чтобы бюджет тратился
     одинаково на живом и на мусорном токене (иначе разница в расходе = оракул, как в M-9).
     Ключ у него — ПАРА (токен, подсеть), а потолок на сам токен отдаётся тихим «ок»: подробности
     и мотив — в `core/ratelimit.enforce_referral_token_phones_quota`.
  7. Токен (живой, у не забаненного владельца), существующий пользователь, upsert заявки.

⚠️ Сырой номер не выходит за пределы обработчика: он идёт ровно в `phone_hmac()` и больше никуда.
В логах — только `phone_hmac[:8]`. Ни один путь ниже (включая обработчики ошибок в core/errors.py,
которые не печатают ни `msg`, ни `input` валидации) номера не печатает.
"""

from __future__ import annotations

import logging

from fastapi import APIRouter
from starlette.requests import Request

from app.api.deps import ActiveUser, CurrentUser, RedisDep, SessionDep, SessionmakerDep
from app.core.config import get_settings
from app.core.ratelimit import (
    RateLimited,
    client_ip,
    enforce_referral_claim_quota,
    enforce_referral_resolve_quota,
    enforce_referral_token_phones_quota,
)
from app.schemas.referral import (
    ReferralAckOut,
    ReferralClaimIn,
    ReferralClaimOut,
    ReferralMeOut,
    ReferralPendingOut,
    ReferralResolveOut,
)
from app.services import referral_service
from app.services.captcha_service import CaptchaFailed, CaptchaService

router = APIRouter(prefix="/referrals", tags=["referrals"])
_log = logging.getLogger("swap.referral")
_settings = get_settings()
# Читает настройки лениво (держит объект-синглтон, не срез значений) — как в api/pickup.py.
_captcha = CaptchaService(_settings)


@router.get("/me", response_model=ReferralMeOut)
async def my_link(user: ActiveUser, session: SessionDep) -> ReferralMeOut:
    """Моя ссылка + агрегат подтверждённых. Ссылка создаётся лениво; ручка идемпотентна.

    `ActiveUser`, а не `CurrentUser` (ревью 2026-09-02): `get_current_user` бан не режет, режет
    только `ActiveUser`. Без этого забаненный спокойно забирал свою ссылку и продолжал её
    раздавать — а по ней месяц копились хэши чужих номеров ради заведомо мёртвой связи
    (`resolve_token` теперь такую ссылку и не отдаёт, но выдавать её владельцу тем более незачем).
    """
    link = await referral_service.get_or_create_link(session, user.id)
    await session.commit()
    credited_count, points_earned = await referral_service.stats(session, user.id)
    return ReferralMeOut(
        token=link.token,
        link=referral_service.build_link(_settings, link.token),
        credited_count=credited_count,
        points_earned=points_earned,
    )


@router.get("/resolve/{token}", response_model=ReferralResolveOut)
async def resolve(
    token: str, request: Request, session: SessionDep, redis: RedisDep
) -> ReferralResolveOut:
    """Публичная: жива ли ссылка. Имени пригласившей НЕ отдаёт, на мусорный токен — `valid:false`,
    а не 404 (страница показывает общий оффер, а не ошибку).

    Окно по IP (ревью 2026-09-02): ручка неаутентифицированная и на каждый вызов делает SELECT.
    Перебор токенов тут нереален (64 бита) — ограничиваем СТОИМОСТЬ, поэтому окно заметно шире
    claim-формы: resolve зовётся на каждом открытии страницы, ещё до всякого ввода.
    """
    try:
        await enforce_referral_resolve_quota(redis, _settings, ip=client_ip(request, _settings))
    except RateLimited:
        _log.warning("referral_resolve_rate_limited")  # IP в лог не пишем (D-60)
        raise
    link = await referral_service.resolve_token(session, token)
    return ReferralResolveOut(valid=link is not None)


@router.post("/claim-phone", response_model=ReferralClaimOut)
async def claim_phone(
    body: ReferralClaimIn, request: Request, session: SessionDep, redis: RedisDep
) -> ReferralClaimOut:
    """Публичная: «оставь номер, чтобы приглашение нашло тебя после установки».

    SMS отсюда НЕ отправляется и отправляться не будет: публичная неавторизованная форма,
    шлющая код на произвольный номер, — готовый инструмент SMS-бомбардировки (гейт BA, D-132).
    Мы просто запоминаем производную от строки и молчим; владельца номера узнаём тогда, когда он
    придёт сам и подтвердит владение нашим же обычным входом.
    """
    ip = client_ip(request, _settings)

    if body.hp:
        # Тихий дроп: бот получает такой же ответ и не узнаёт, что его отсеяли. В лог — только
        # факт, без содержимого полей.
        _log.warning("referral_claim_drop_honeypot")
        return ReferralClaimOut()

    try:
        await enforce_referral_claim_quota(redis, _settings, ip=ip)
    except RateLimited:
        _log.warning("referral_claim_rate_limited")  # IP в лог не пишем (D-60)
        raise

    if body.captcha_token:
        if not await _captcha.verify(body.captcha_token, ip):
            _log.warning("referral_claim_captcha_failed")
            raise CaptchaFailed()
    elif _captcha.active:
        # Токена нет, а проверка включена: обход формы мимо браузера. Послабления «виджет не
        # загрузился» тут нет (в отличие от D-78): цена отказа здесь — потерянное приглашение,
        # а не потерянная заявка на вывоз с живым человеком на том конце.
        _log.warning("referral_claim_captcha_failed")
        raise CaptchaFailed()

    digest = referral_service.phone_hmac(_settings, body.phone)
    if digest is None:
        # Либо ключ HMAC не заведён (ветка выключена целиком, §5), либо номер не разобрался.
        # В обоих случаях — обычный ответ и ни строки в базе.
        if not referral_service.hmac_enabled(_settings):
            _log.warning("referral_claim_disabled: REFERRAL_PHONE_HMAC_KEY пуст, заявки не пишутся")
        return ReferralClaimOut()

    try:
        admitted = await enforce_referral_token_phones_quota(
            redis, _settings, token=body.token, phone_hmac=digest, ip=ip
        )
    except RateLimited:
        _log.warning("referral_claim_rate_limited token")
        raise
    if not admitted:
        # Выбран ТИХИЙ потолок на сам токен. Наружу — обычный «ок»: ответ обязан быть одинаковым
        # на всех исходах (§3), а 429 здесь работал бы индикатором «по этой ссылке сегодня уже
        # было N номеров» и позволял бы гасить чужое приглашение до полуночи UTC.
        _log.warning("referral_claim_drop_token_budget phone=%s", referral_service.log_hmac(digest))
        return ReferralClaimOut()

    link = await referral_service.resolve_token(session, body.token)
    if link is None:
        _log.info("referral_claim_drop_token phone=%s", referral_service.log_hmac(digest))
        return ReferralClaimOut()

    # Номер уже принадлежит аккаунту (в том числе владельцу самой ссылки — самоприглашение).
    # Такому человеку заявка не поможет: начисление возможно только тому, кто зарегистрировался
    # ПОСЛЕ клика, и `_pending_claim_query` это проверяет. Значит хранить хэш незачем —
    # минимизация (ст. 5 ч. 5). Проверка стоит ПОСЛЕ всех квот: бюджет обязан тратиться
    # одинаково на обеих ветках, иначе по нему и читается «есть ли такой номер в SWAP».
    if await referral_service.phone_belongs_to_user(session, body.phone):
        _log.info("referral_claim_drop_known phone=%s", referral_service.log_hmac(digest))
        return ReferralClaimOut()

    await referral_service.upsert_claim(
        session, digest=digest, link_id=link.id, ttl_days=_settings.referral_claim_ttl_days
    )
    await session.commit()
    _log.info("referral_claim_stored link=%s phone=%s", link.id, referral_service.log_hmac(digest))
    return ReferralClaimOut()


@router.get("/pending", response_model=ReferralPendingOut | None)
async def pending(user: CurrentUser, session: SessionDep) -> ReferralPendingOut | None:
    """Ждёт ли меня приглашение (первый запуск после верификации). Ищет по HMAC СВОЕГО
    подтверждённого номера — то есть по номеру, владение которым человек только что доказал."""
    invite = await referral_service.pending_invite(session, _settings, user)
    if invite is None:
        return None
    return ReferralPendingOut(referrer_name=invite.referrer_name)


@router.post("/confirm", response_model=ReferralAckOut)
async def confirm(user: CurrentUser, sm: SessionmakerDep) -> ReferralAckOut:
    """«Да, всё верно» → терминальный `Referral` + начисление (если награда включена).

    Ответ одинаков при любом исходе: приглашённому незачем знать, что пригласившая забанена или
    выбрала суточный лимит.
    """
    await referral_service.confirm(sm, _settings, user.id)
    return ReferralAckOut()


@router.post("/decline", response_model=ReferralAckOut)
async def decline(user: CurrentUser, sm: SessionmakerDep, redis: RedisDep) -> ReferralAckOut:
    """«Это не я» → строка заявки удаляется ФИЗИЧЕСКИ, записи `Referral` не создаётся вовсе
    (инвариант 1). Начисления нет и быть не может.

    `redis` — чтобы удаление было настоящим: тот же `phone_hmac` лежит в множестве суточной
    квоты по токену и без уборки ещё двое суток позволял восстановить связь.
    """
    await referral_service.decline(sm, _settings, redis, user.id)
    return ReferralAckOut()
