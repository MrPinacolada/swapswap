"""Публичная форма «Заберём и выложим сами» (D-78) — ПЕРВЫЙ неаутентифицированный POST в
проекте (до этого лендинг ходил на бэк только GET'ом за легал-документами). Роутер тонкий:
логика в pickup_service / captcha_service, бюджеты в core/ratelimit.

Порядок операций важен и зафиксирован спекой:
  1. Pydantic-валидация (до обработчика) → 422, квота НЕ тратится.
  2. Honeypot / timing → ТИХИЙ 201 со случайным несохранённым ref'ом. Скрипту не за что
     зацепиться: успешный сабмит и дроп неотличимы.
  3. Дедуп по ОТКРЫТОЙ заявке того же телефона за 24ч → тихий 201 с ref'ом существующей
     строки. Это идемпотентность повторного тапа и сетевого ретрая, поэтому шаг стоит РАНЬШЕ
     квот: иначе второй тап ловит 429 (бурст — 1/5мин) и человек не знает, ушла ли заявка.
  4. Квоты по IP + глобальный дневной cap — ДО капчи, чтобы бот не жёг платные валидации
     Яндекса за наш счёт.
  5. Капча (три осознанных пути мимо проверки — см. services/captcha_service).
  6. Insert + commit.

Ответ ОДИНАКОВ по форме и коду на всех путях: иначе форма превращается в оракул «есть ли у вас
такой телефон». ПД (имя, телефон, район, комментарий) не уходят в логи никогда — дисциплина
D-60 / Feedback.text.
"""

from __future__ import annotations

import logging

from fastapi import APIRouter, BackgroundTasks, Depends
from starlette.requests import Request

from app.api.deps import RedisDep, SessionDep, SessionmakerDep, require_darom_enabled
from app.core.config import get_settings
from app.core.ratelimit import (
    RateLimited,
    client_ip,
    enforce_pickup_no_captcha_quota,
    enforce_pickup_quota,
    enforce_pickup_repeat_quota,
)
from app.models.enums import PickupItemsEstimate
from app.schemas.pickup import PickupRequestCreatedOut, PickupRequestIn
from app.services import ops_notify, pickup_service
from app.services.acquisition_service import UtmMarks
from app.services.captcha_service import CaptchaFailed, CaptchaService

# SWAP 2.0 (волна 0, §1.1): весь роутер — линия Даром, `DAROM_ENABLED=false` → 404.
router = APIRouter(
    prefix="/pickup-requests", tags=["pickup"], dependencies=[Depends(require_darom_enabled)]
)
_log = logging.getLogger("swap.pickup")
_settings = get_settings()
# Читает настройки лениво (держит объект-синглтон, не срез значений) → флаг капчи можно
# щёлкнуть переменной окружения без правок кода.
_captcha = CaptchaService(_settings)

# Ниже этого порога форму заполнил не человек: четыре поля + телефон за три секунды не вводятся.
_MIN_FORM_MS = 3_000

# Человеческие подписи объёма для служебного сигнала владельцу. Ключи — закрытый enum, поэтому
# в сообщение физически не может попасть ни байта пользовательского текста (см. _notify_ops).
_ESTIMATE_RU = {
    PickupItemsEstimate.UP_TO_5: "до 5 вещей",
    PickupItemsEstimate.FROM_6_TO_15: "6-15 вещей",
    PickupItemsEstimate.MORE_THAN_15: "больше 15",
}


def _log_safe(value: str) -> str:
    """Город — свободный текст из НЕаутентифицированной формы, а логи выдаются наружу ручкой
    /admin/logs/dump. Перевод строки внутри значения дорисовал бы в дамп фальшивую строку лога,
    поэтому переносы и управляющие символы схлопываем."""
    return "".join(ch if ch.isprintable() else " " for ch in value)[:40]


@router.post("", status_code=201, response_model=PickupRequestCreatedOut)
async def create_pickup_request(
    body: PickupRequestIn,
    request: Request,
    session: SessionDep,
    sm: SessionmakerDep,
    redis: RedisDep,
    background: BackgroundTasks,
) -> PickupRequestCreatedOut:
    """Оставить заявку на выездной сбор вещей. Без авторизации, всегда 201."""
    ip = client_ip(request, _settings)

    if body.hp_website or (body.form_open_ms is not None and body.form_open_ms < _MIN_FORM_MS):
        # Тихий дроп: бот получает такой же 201 с валидным на вид номером и не узнаёт, что
        # его отсеяли. Логируем ТОЛЬКО факт, без содержимого полей.
        _log.warning("pickup_drop_%s", "honeypot" if body.hp_website else "timing")
        return PickupRequestCreatedOut(ticket=pickup_service.generate_public_ref())

    # Дедуп стоит ДО квот (ревью D-78). Прод-дефолт бурста — 1 запрос / 5 минут, поэтому при
    # прежнем порядке повторный тап «Отправить» получал 429 вместо того же тикета: человек, у
    # которого ответ потерялся в сети, видел «слишком часто» и не знал, ушла заявка или нет.
    # Цена перестановки — один индексированный SELECT на запрос; это дешевле и капчи, и
    # потерянной заявки. Бюджеты списываются ниже, на пути реального создания.
    existing_ref = await pickup_service.find_recent_by_phone(
        session, phone=body.phone, hours=_settings.pickup_dedup_hours
    )
    if existing_ref is not None:
        # Ветка дедупа тоже ПЛАТНАЯ — по суточному окну (security review 2026-08-19, M-9). Пока
        # она была бесплатной, разница в расходе бюджета превращала ручку в оракул «есть ли у
        # этого номера открытая заявка»: отправь чужой номер, затем свой — прошёл свой, значит у
        # чужого заявки не было. Бурст-окно намеренно НЕ списываем: в нём живёт законный повторный
        # тап, ради которого D-78 и поставил дедуп перед квотами.
        try:
            await enforce_pickup_repeat_quota(redis, _settings, ip=ip)
        except RateLimited:
            _log.warning("pickup_rate_limited")  # IP в лог не пишем (D-60)
            raise
        # Отдаём номер УЖЕ СОЗДАННОЙ заявки: человек видит тот же тикет, что и в первый раз,
        # а второй строки в очереди модератора не появляется.
        _log.warning("pickup_drop_dedup")
        return PickupRequestCreatedOut(ticket=existing_ref)

    try:
        await enforce_pickup_quota(redis, _settings, ip=ip)
    except RateLimited:
        _log.warning("pickup_rate_limited")  # IP в лог не пишем (D-60)
        raise

    captcha_unavailable = False
    if body.captcha_token:
        if not await _captcha.verify(body.captcha_token, ip):
            _log.warning("pickup_captcha_failed")
            raise CaptchaFailed()
    elif _captcha.active:
        # Токена нет, а проверка включена: либо у посетителя не загрузился виджет (клиент
        # честно сказал об этом), либо это обход формы мимо браузера.
        if not body.captcha_unavailable:
            _log.warning("pickup_captcha_failed")
            raise CaptchaFailed()
        try:
            await enforce_pickup_no_captcha_quota(redis, _settings, ip=ip)
        except RateLimited:
            _log.warning("pickup_rate_limited")
            raise
        # Флаг ставим ТОЛЬКО когда проверка была включена: при выключенной капче непроверены
        # ВСЕ строки, и бейдж «капча не грузилась» в каждой строке очереди — шум, а не сигнал.
        captcha_unavailable = True

    ref = await pickup_service.create_request(
        session,
        contact_name=body.contact_name,
        phone=body.phone,
        city=body.city,
        district=body.district,
        items_estimate=body.items_estimate,
        comment=body.comment,
        captcha_unavailable=captcha_unavailable,
        ym_client_id=body.ym_client_id,
        # P2.4 (code-fixes.md): метки визита из того же `swap.utm`, что кормит
        # `/analytics/acquisition`. Заявка с `/zaberem` - конверсионный шаг, у которого до этой
        # правки не было ответа «какая кампания его привела» (разрыв №7).
        utm=UtmMarks(
            utm_source=body.utm_source,
            utm_medium=body.utm_medium,
            utm_campaign=body.utm_campaign,
            utm_content=body.utm_content,
            utm_term=body.utm_term,
            click_id=body.click_id,
            click_id_kind=body.click_id_kind,
        ),
    )
    await session.commit()
    # Город и объём — не ПД и нужны для «куда ехать и на чём»; имени, телефона, района и
    # комментария в логах нет и быть не должно.
    _log.info(
        "pickup_request_created ref=%s city=%s estimate=%s captcha_unavailable=%s",
        ref,
        _log_safe(body.city),
        body.items_estimate.value,
        captcha_unavailable,
    )
    # Сигнал владельцу — ПОСЛЕ ответа (BackgroundTasks), не внутри запроса: у Bot API таймаут
    # 10 секунд, и подвисший Telegram не должен держать человека на кнопке «Отправляем…».
    # Стоит только здесь, на пути реального создания: honeypot, тайминг и дедуп выходят выше и
    # ничего не будят — иначе бот стал бы усилителем того же спама, от которого мы отбиваемся.
    #
    # В тексте НЕТ ни одного пользовательского байта: номер обращения генерируем мы, объём —
    # закрытый enum. Имя, телефон, район и комментарий за границу РФ не уезжают (152-ФЗ), их
    # владелец читает в CRM.
    # D-88: тот же фанаут, что у сигналов по посевным аккаунтам. Второй параллельный транспорт
    # строить нельзя: часть сигналов уходила бы в env-чат, часть в таблицу адресатов, и при
    # смене оператора половина терялась бы молча. `ops_notify` сам падает обратно на env-чат,
    # если включённых целей нет, — поведение до появления таблицы сохраняется.
    background.add_task(
        ops_notify.send,
        sm,
        redis,
        _settings,
        event=ops_notify.OpsEvent.PICKUP_REQUESTED,
        entity_id=ref,
        payload={
            "public_ref": ref,
            "city": _log_safe(body.city),
            "items_estimate": _ESTIMATE_RU[body.items_estimate],
        },
    )
    return PickupRequestCreatedOut(ticket=ref)
