"""Атрибуция регистраций к рекламе (owner 2026-08-12): клики лендинга ↔ новые юзеры.

Цепочка: лендинг шлёт POST /analytics/acquisition при каждом клике «скачать» (и приземлении
QR на /get) с UTM-метками → клик ложится в acquisition_clicks с ХЭШЕМ IP → при создании юзера
`match_registration` ищет последний клик с тем же IP за 72 часа и штампует UTM в `User.acq_*`.

Почему только IP, без user-agent: клик по QR буклета происходит в браузере телефона (Safari/
Chrome UA), а регистрация — из приложения (okhttp/CFNetwork UA). UA никогда не совпадёт, а IP
в типовом сценарии (тот же Wi-Fi / тот же оператор в течение часов) — совпадает. Плата —
ложные матчи на CGNAT; для альфы в одной Казани принято как «примерная атрибуция».

Матчинг никогда не роняет вход: любая ошибка здесь глотается с warning — аналитика не повод
сломать регистрацию.
"""

from __future__ import annotations

import hashlib
import logging
from datetime import UTC, datetime, timedelta
from typing import Any, cast

from sqlalchemy import CursorResult, delete, desc, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.models.acquisition_click import AcquisitionClick
from app.models.user import User

_log = logging.getLogger("swap.acquisition")

MATCH_WINDOW = timedelta(hours=72)
# Чистка: окно матчинга 72ч, дальше строки — накопление псевдонимизированных ПД без цели.
RETENTION_DAYS = 7


def ip_hash(ip: str) -> str:
    return hashlib.sha256(ip.encode()).hexdigest()


def _clip(v: str | None, limit: int = 64) -> str | None:
    v = (v or "").strip()
    return v[:limit] or None


async def record_click(
    sm: async_sessionmaker[AsyncSession],
    *,
    ip: str,
    utm_source: str | None,
    utm_medium: str | None,
    utm_campaign: str | None,
    utm_content: str | None,
    platform: str | None,
) -> None:
    async with sm() as s, s.begin():
        s.add(
            AcquisitionClick(
                ip_hash=ip_hash(ip),
                utm_source=_clip(utm_source),
                utm_medium=_clip(utm_medium),
                utm_campaign=_clip(utm_campaign),
                utm_content=_clip(utm_content),
                platform=_clip(platform, 32),
            )
        )


async def match_registration(
    sm: async_sessionmaker[AsyncSession], user_id: int, ip: str
) -> None:
    """Штампует источник в свежесозданного юзера по последнему клику с его IP за 72ч.

    Вызывается ТОЛЬКО для is_new: источник — свойство прихода человека, перезапись при
    повторных входах превратила бы его в «последнюю рекламу, которую он видел».
    """
    try:
        since = datetime.now(UTC) - MATCH_WINDOW
        async with sm() as s, s.begin():
            click = (
                await s.execute(
                    select(AcquisitionClick)
                    .where(
                        AcquisitionClick.ip_hash == ip_hash(ip),
                        AcquisitionClick.created_at >= since,
                    )
                    .order_by(desc(AcquisitionClick.created_at))
                    .limit(1)
                )
            ).scalar_one_or_none()
            if click is None:
                return
            await s.execute(
                update(User)
                .where(User.id == user_id, User.acq_source.is_(None))
                .values(
                    acq_source=click.utm_source,
                    acq_medium=click.utm_medium,
                    acq_campaign=click.utm_campaign,
                    acq_content=click.utm_content,
                )
            )
    except Exception:  # noqa: BLE001 — аналитика не повод сломать вход
        _log.warning("acquisition match failed for user %s", user_id, exc_info=True)


async def cleanup_clicks(
    sm: async_sessionmaker[AsyncSession], *, days: int = RETENTION_DAYS
) -> int:
    """Физическая чистка кликов старше окна (см. RETENTION_DAYS). Возвращает число строк."""
    cutoff = datetime.now(UTC) - timedelta(days=days)
    async with sm() as s, s.begin():
        res = await s.execute(delete(AcquisitionClick).where(AcquisitionClick.created_at < cutoff))
        return int(cast("CursorResult[Any]", res).rowcount or 0)
