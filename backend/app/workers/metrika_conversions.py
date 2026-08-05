"""D-84: выгрузка офлайн-конверсий по заявкам на выезд в Яндекс.Метрику.

ЗАЧЕМ ЭТО ВООБЩЕ ЕСТЬ. Цель Метрики шлёт браузер. У людей с блокировщиками (а их заметная
доля) `mc.yandex.ru` не грузится вовсе, и конверсия не уходит — при том, что заявка у нас в
базе есть и она настоящая. Пока Директ платил за клики, это была кривая статистика. На оплате
ЗА КОНВЕРСИИ это другое: алгоритм показывает объявление ровно до тех пор, пока видит
конверсии, и чужой блокировщик тихо душит нашу кампанию.

Здесь конверсия отправляется С СЕРВЕРА: строка в базе есть — значит заявка была.

ПОЧЕМУ ДЕДУП ТОЧНЫЙ. Повторная заявка с того же телефона в течение суток НЕ создаёт строки
(дедуп в `api/pickup.py` возвращает существующий тикет). Значит «одна строка = одна конверсия»
выполняется само собой, и никакие клиентские ухищрения не нужны. Защита от повторной ОТПРАВКИ
одной строки — `conversion_uploaded_at`: воркер берёт только NULL и штампует после успеха.

ОТДЕЛЬНАЯ ЦЕЛЬ. `metrika_conversion_target` — НЕ та цель, что шлёт браузер. Если выгружать в
ту же, одна заявка засчиталась бы дважды: клиентским событием и серверной выгрузкой. Две цели
дают заодно и бесплатную диагностику — расхождение между ними показывает, у какой доли
посетительниц счётчик блокируется.

⚠️ ПРОВЕРИТЬ ДО ВКЛЮЧЕНИЯ (`metrika_offline_conversions_enabled`, по умолчанию False):
формат загрузки и ограничения Метрики меняются, а главное — надо убедиться в Директе, что
офлайн-конверсия доступна как цель кампании и корректно тарифицируется при оплате за
конверсии. Это деньги владельца, гадать нельзя.
"""

from __future__ import annotations

import csv
import io
import logging
from datetime import UTC, datetime, timedelta

import httpx
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings, get_settings
from app.core.db import SessionFactory
from app.models.pickup_request import PickupRequest

_log = logging.getLogger("swap.metrika")

_API = "https://api-metrika.yandex.net/management/v1/counter/{counter}/offline_conversions/upload"
_TIMEOUT = 20.0
# Метрика принимает файл целиком; на альфе строк единицы, но батч ограничиваем явно, чтобы
# один сбой не превращался в вечно растущий запрос.
_BATCH = 500


def _enabled(s: Settings) -> bool:
    return bool(
        s.metrika_offline_conversions_enabled
        and s.metrika_counter_id
        and s.metrika_oauth_token
        and s.metrika_conversion_target
    )


def build_csv(rows: list[tuple[str, str, datetime]]) -> str:
    """CSV в формате офлайн-конверсий: ClientId, Target, DateTime (unix), Price, Currency.

    Цена нулевая: услуга бесплатная, и подставлять выдуманную «ценность лида» в отчёты нельзя —
    её потом невозможно отличить от настоящих денег.
    """
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["ClientId", "Target", "DateTime", "Price", "Currency"])
    for client_id, target, created_at in rows:
        w.writerow([client_id, target, int(created_at.timestamp()), 0, "RUB"])
    return buf.getvalue()


async def upload_pickup_conversions(sm: async_sessionmaker[AsyncSession]) -> int:
    """Отправить неотправленные конверсии. Возвращает число выгруженных строк.

    Ошибки НЕ роняют воркер и НЕ штампуют `conversion_uploaded_at` — строка останется в очереди
    и уедет следующим прогоном. Единственное, что мы теряем при долгом сбое, — окно приёма
    Метрики; поэтому слишком старые строки отсекаются на выборке, а не копятся вечно.
    """
    s = get_settings()
    if not _enabled(s):
        return 0

    cutoff = datetime.now(UTC) - timedelta(days=s.metrika_conversion_max_age_days)
    async with sm() as session:
        rows = list(
            (
                await session.scalars(
                    select(PickupRequest)
                    .where(
                        PickupRequest.ym_client_id.is_not(None),
                        PickupRequest.conversion_uploaded_at.is_(None),
                        PickupRequest.created_at >= cutoff,
                    )
                    .order_by(PickupRequest.id)
                    .limit(_BATCH)
                )
            ).all()
        )
        if not rows:
            return 0

        payload = build_csv(
            [(r.ym_client_id or "", s.metrika_conversion_target, r.created_at) for r in rows]
        )
        url = _API.format(counter=s.metrika_counter_id)
        try:
            async with httpx.AsyncClient(timeout=_TIMEOUT) as client:
                resp = await client.post(
                    url,
                    params={"client_id_type": "CLIENT_ID"},
                    headers={"Authorization": f"OAuth {s.metrika_oauth_token}"},
                    files={"file": ("conversions.csv", payload, "text/csv")},
                )
        except httpx.HTTPError as e:
            # Сеть/таймаут — строки остаются в очереди. Тела и токена в лог не пишем.
            _log.warning("metrika_upload_failed: %s", type(e).__name__)
            return 0

        if resp.status_code != 200:
            _log.warning("metrika_upload_http %s", resp.status_code)
            return 0

        now = datetime.now(UTC)
        await session.execute(
            update(PickupRequest)
            .where(PickupRequest.id.in_([r.id for r in rows]))
            .values(conversion_uploaded_at=now)
        )
        await session.commit()

    _log.info("metrika_conversions_uploaded n=%s", len(rows))
    return len(rows)


async def run_pickup_conversion_upload(ctx: dict[str, object] | None = None) -> int:
    """ARQ-обёртка: cron-точка входа. Сессию сюда подставляет глобальная фабрика, а сама работа
    принимает её параметром — тот же приём, что у retention, чтобы тест мог подсунуть свою."""
    return await upload_pickup_conversions(SessionFactory)
