"""D-88: служебные уведомления оператора в Telegram.

ЗАЧЕМ. Сигналы, на которые оператору надо ответить в срок, а CRM в этот момент может быть
закрыта: каталог магазина просел, черновик автопостинга ждёт одобрения, жалоба на ответ Нити или
на коллаж. Канал заводился под посевные аккаунты линии Даром (D-86), линия снята, канал остался.

ГРАНИЦА, ЗА КОТОРУЮ НЕ ЗАХОДИМ. Telegram — зарубежный сервис (ст. 12 152-ФЗ), поэтому наружу
уходит только ФАКТ события: тип, счётчики, id. Никогда — имя, телефон, текст переписки или
жалобы. Подробности смотрятся в CRM, внутри РФ-контура. Текст собирается ТОЛЬКО из наших строк и
закрытых enum'ов, чтобы пользовательский байт не мог попасть туда структурно.

КАНАЛ ОДИН. Отправка идёт через существующий `tg_bot_service`. Два параллельных транспорта для
одного и того же гарантированно разъезжаются: часть сигналов уходит в env-чат, часть в таблицу,
и при смене оператора половина теряется.

ЭТО ДОПОЛНИТЕЛЬНЫЙ КАНАЛ, НЕ ОСНОВНОЙ. Бота можно заблокировать, токен — ротировать, Telegram
в РФ замедляют. Поэтому недоставка пишется в цель и показывается в CRM: молчащий канал иначе
читается как «событий не было».
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum

from redis.asyncio import Redis
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.models.enums import OpsNotifyTargetKind, TelegramLinkState
from app.models.ops_notify_target import OpsNotifyTarget
from app.models.telegram_link import TelegramLink
from app.models.user import User
from app.services import tg_bot_service

_log = logging.getLogger("swap.opsnotify")


class OpsEvent(StrEnum):
    """Закрытый список. Расширять его — сознательное решение, а не побочный эффект: каждое
    новое событие приближает момент, когда владелец замьютит бота — то есть перестанет получать
    и то, ради чего канал заводился."""

    # SWAP Shop (08-ui-final §1.4): каталог магазина просел больше чем вдвое за одно снятие.
    # Раз в сутки на коннектор максимум (дедуп по дню), пользовательских данных нет по построению:
    # ключ коннектора — наша константа, остальное — числа.
    SHOP_CATALOG_DROP = "shop_catalog_drop"
    # D-175/D-176: автопостинг в канал. Черновик ждёт одобрения / пост не ушёл. В тексте — вид
    # поста, его id и причина отказа Telegram; ни города, ни категории, ни текста поста.
    AUTOPOST_DRAFT = "autopost_draft"
    AUTOPOST_FAILED = "autopost_failed"
    #: Волна 4 (`18-wave4-spec.md` 5.3): жалоба на ответ Нити «про фигуру или здоровье» —
    #: стоп-сигнал. В тексте только номер жалобы, без вопроса и ответа.
    STYLIST_REPORT = "stylist_report"
    #: Волна 5 (`21-wave5-spec.md` 9.4): жалоба на коллаж «чужое лицо» или «неприличное» — убрать в
    #: срок (гейт legal). В тексте только номер жалобы.
    MOOD_REPORT = "mood_report"
    #: Сборка коллажа встала: суточный потолок расхода или провайдер не принял ключ/кредиты (3.4).
    MOOD_PAUSED = "mood_paused"
    #: Раз в неделю: id задач провайдера с её фото — просьба об удалении в поддержку (4.4).
    MOOD_DELETE_REQUESTS = "mood_delete_requests"
    TEST = "test"


@dataclass(frozen=True)
class Resolved:
    target_id: int
    chat_id: int


async def resolve_targets(session: AsyncSession) -> list[Resolved]:
    """Включённые цели → чаты.

    Для MODERATOR чат берётся ЗДЕСЬ, а не из сохранённого поля: действует правило «последний
    привязавшийся забирает чат» (D-65), и запомненный chat_id однажды молча доставится другому
    человеку. Заодно это единственная точка, где проверяется, что привязка ещё жива.
    """
    rows = list(
        await session.scalars(select(OpsNotifyTarget).where(OpsNotifyTarget.enabled.is_(True)))
    )
    out: list[Resolved] = []
    for t in rows:
        if t.kind == OpsNotifyTargetKind.CHAT and t.chat_id is not None:
            out.append(Resolved(t.id, t.chat_id))
            continue
        if t.user_id is None:
            continue
        # Роль перечитывается на КАЖДОЙ отправке: потерял is_moderator — цель молча мертва,
        # а не «работает, потому что когда-то была добавлена».
        user = await session.get(User, t.user_id)
        if user is None or not user.is_moderator or not user.telegram_consent:
            continue
        link = await session.get(TelegramLink, t.user_id)
        if link is None or link.state != TelegramLinkState.ACTIVE or not link.chat_id:
            continue
        out.append(Resolved(t.id, link.chat_id))
    return out


def build_text(event: OpsEvent, payload: dict[str, object]) -> str:
    """Текст сообщения. Собирается ТОЛЬКО из наших строк и чисел — см. тест на белый список:
    вызывающий передаёт закрытый набор полей, пользовательский текст сюда не попадает."""
    if event is OpsEvent.SHOP_CATALOG_DROP:
        return (
            f"SWAP Shop: каталог «{payload.get('connector_key')}» просел "
            f"с {payload.get('previous_active')} до {payload.get('active')} активных карточек "
            "за одно снятие. Проверить фид и очередь узлов в CRM."
        )
    if event is OpsEvent.AUTOPOST_DRAFT:
        what = {"daily_look": "образа дня", "zodiac_look": "образа по знаку"}.get(
            str(payload.get("kind")), "поста"
        )
        return (
            f"Автопостинг: черновик {what} #{payload.get('post_id')} ждёт одобрения. "
            "CRM, раздел «Автопостинг»."
        )
    if event is OpsEvent.AUTOPOST_FAILED:
        return (
            f"Автопостинг: пост #{payload.get('post_id')} не ушёл в канал "
            f"({payload.get('reason')}). Проверить в CRM."
        )
    if event is OpsEvent.STYLIST_REPORT:
        # Без текста вопроса и ответа: это ПД, а Telegram зарубежный. Только номер жалобы.
        return (
            f"Нить: жалоба №{payload.get('report_id')} «про фигуру, вес или здоровье». "
            "Стоп-сигнал: разбор в CRM, «Жалобы» → «Нить»."
        )
    if event is OpsEvent.MOOD_REPORT:
        what = {"someone_else": "«чужое лицо»", "indecent": "«неприличное»"}.get(
            str(payload.get("reason")), "на коллаж"
        )
        return (
            f"Мудборд: жалоба №{payload.get('report_id')} {what}. Убрать в срок: CRM, «Жалобы» → "
            "«Мудборд»."
        )
    if event is OpsEvent.MOOD_PAUSED:
        reason = str(payload.get("reason"))
        if reason == "cap_near":
            return (
                f"Мудборд: израсходовано {payload.get('share')} % суточного потолка "
                f"(${payload.get('spent')} из ${payload.get('cap')}). С 80 % бесплатные сборки "
                "ждут до следующих суток, платные идут."
            )
        if reason == "daily_cap":
            return (
                f"Мудборд: суточный потолок ${payload.get('cap')} исчерпан "
                f"(${payload.get('spent')}). Новые сборки получают «недоступно» до следующих "
                "суток (UTC)."
            )
        why = {
            "auth": "провайдер не принял ключ",
            "credits": "у OpenAI кончился баланс, пополни",
        }.get(reason, reason)
        return f"Мудборд: сборки встали — {why}. Новые сборки получают «недоступно»."
    if event is OpsEvent.MOOD_DELETE_REQUESTS:
        return (
            f"Мудборд: {payload.get('count')} задач провайдера с фото пользовательниц — отправить "
            f"просьбу об удалении в их поддержку: {payload.get('ids')}"
        )
    return "Проверка канала: уведомления доходят."


def _dedup_key(event: OpsEvent, entity_id: object) -> str:
    return f"opsnotify:{event.value}:{entity_id}"


async def send(
    sm: async_sessionmaker[AsyncSession],
    redis: Redis,
    s: Settings,
    *,
    event: OpsEvent,
    entity_id: object,
    payload: dict[str, object],
) -> int:
    """Разослать событие по включённым целям. Возвращает число доставок (для тестов/метрик).

    НИКОГДА не поднимает исключение и не ходит в сеть внутри чужой транзакции: человек, чей запрос
    породил сигнал, не должен ждать подвисший Telegram и тем более получать из-за него ошибку.
    """
    try:
        if not tg_bot_service.bot_enabled(s):
            return 0
        # Идемпотентность: ретрай ARQ или повторный вебхук не должны задваивать сообщение.
        if event is not OpsEvent.TEST:
            fresh = await redis.set(_dedup_key(event, entity_id), "1", ex=86_400, nx=True)
            if not fresh:
                return 0

        # Адресаты из таблицы CRM — только при `seed_notify_enabled` (имя историческое, от посевных
        # аккаунтов D-86; env на проде не переименовываем). Выключен → только env-чат.
        async with sm() as session:
            targets = await resolve_targets(session) if s.seed_notify_enabled else []
        if not targets:
            # Фолбэк на env-чат: он же единственный адресат до появления таблицы.
            if s.tg_ops_chat_id:
                await tg_bot_service.notify_ops(s, build_text(event, payload))
                return 1
            return 0

        text = build_text(event, payload)
        results: list[tuple[int, str | None]] = []
        for t in targets:
            # Потолок на цель — защита от всплеска, а не от злого умысла.
            quota = await redis.incr(f"opsnotify:rate:{t.target_id}")
            if quota == 1:
                await redis.expire(f"opsnotify:rate:{t.target_id}", 60)
            if quota > s.seed_notify_per_min:
                continue
            results.append((t.target_id, await tg_bot_service.send_ops(s, t.chat_id, text)))

        async with sm() as session, session.begin():
            now = datetime.now(UTC)
            for target_id, err in results:
                row = await session.get(OpsNotifyTarget, target_id)
                if row is None:
                    continue
                if err is None:
                    row.last_sent_at = now
                    row.last_error = None
                    row.last_error_at = None
                else:
                    row.last_error = err[:200]
                    row.last_error_at = now
        return sum(1 for _, err in results if err is None)
    except Exception:  # noqa: BLE001 — канал вспомогательный, ронять вызывающий флоу нельзя
        _log.warning("ops notify %s failed", event.value, exc_info=True)
        return 0
