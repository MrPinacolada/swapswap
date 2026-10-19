"""Deal endpoints: accept-gate (accept/decline), two-phase confirm (giver/receiver),
dispute, deal chat, and the My Deals list. «Хочу забрать» (request) lives on
/items/{id}/request. Thin router; atomicity + state machine in deal_service / chat_service."""

from __future__ import annotations

import logging
import re
import time
from contextlib import suppress
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, File, Form, Query, Response, UploadFile
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.api.deps import (
    ActiveUser,
    BearerToken,
    CurrentUser,
    RedisDep,
    SessionDep,
    SessionmakerDep,
    StorageDep,
    require_darom_enabled,
)
from app.core.config import get_settings
from app.core.errors import AppError
from app.core.ratelimit import Window, enforce
from app.models.chat_message import ChatMessage
from app.models.deal import Deal
from app.models.enums import DealSettledBy, DealStatus
from app.models.user import User
from app.schemas.deal import (
    CHAT_TEXT_MAX,
    ChatMessageCreate,
    ChatMessageRead,
    CounterpartyProfile,
    DealRead,
    IncomingRequester,
    IncomingRequestRead,
    PostDisputeIn,
    ReceiverConfirmIn,
)
from app.services import (
    analytics,
    chat_service,
    deal_service,
    feed_deck,
    ops_notify,
    push_service,
)
from app.services.deal_service import DealActionView
from app.services.images import process_image_full_async, read_upload_capped
from app.services.storage import StorageProvider, storage_key
from app.ws.manager import manager

# SWAP 2.0 (волна 0, §1.1): весь роутер — линия Даром, `DAROM_ENABLED=false` → 404.
router = APIRouter(prefix="/deals", tags=["deals"], dependencies=[Depends(require_darom_enabled)])
_log = logging.getLogger("swap.deals")


def _post_dispute_available(
    status: DealStatus,
    settled_by: DealSettledBy | None,
    settled_at: datetime | None,
    opened_at: datetime | None,
    resolved_at: datetime | None,
) -> bool:
    """D-59: серверный расчёт доступности «Вещь не получена?» — клиент не гадает по своим часам.
    Только авто-закрытые (AUTO), спор не открывался/не решался, окно от settled_at не истекло."""
    if status != DealStatus.COMPLETED or settled_by != DealSettledBy.AUTO:
        return False
    if opened_at is not None or resolved_at is not None:
        return False
    if settled_at is None:
        return False
    window = timedelta(hours=get_settings().post_dispute_window_hours)
    return datetime.now(UTC) - settled_at <= window


def _to_read(view: DealActionView) -> DealRead:
    return DealRead(
        id=view.deal_id,
        item_id=view.item_id,
        giver_id=view.giver_id,
        receiver_id=view.receiver_id,
        status=view.status,
        accepted_at=view.accepted_at,
        giver_confirmed_at=view.giver_confirmed_at,
        receiver_confirmed_at=view.receiver_confirmed_at,
        disputed_at=view.disputed_at,
        settled_by=view.settled_by,
        post_dispute_opened_at=view.post_dispute_opened_at,
        post_dispute_resolved_at=view.post_dispute_resolved_at,
        post_dispute_outcome=view.post_dispute_outcome,
        post_dispute_available=_post_dispute_available(
            view.status,
            view.settled_by,
            view.settled_at,
            view.post_dispute_opened_at,
            view.post_dispute_resolved_at,
        ),
    )


async def _broadcast(
    view: DealActionView,
    event: str,
    sm: SessionmakerDep,
    extra: dict[str, Any] | None = None,
    *,
    push_to: list[int] | None = None,
) -> None:
    """Fan a deal event out to both participants — WS (realtime) + push (offline, additive,
    no-PD, D-30). In-process; single-slot per deal.

    `push_to` — адресаты ПУША, отдельно от адресатов WS (D-129). Раньше пуш шёл обоим всегда, и
    это было неверно ровно там, где дороже всего: отдающая получала уведомление о СВОЁМ же
    нажатии «Я отдала» секунду назад. WS-эхо себе безобидно (клиент уже на экране), пуш в шторке
    — нет. `[]` = пуша нет вовсе (так закрыт `deal:disputed`: тревога без возможного действия).
    По умолчанию, как раньше, оба."""
    base: dict[str, Any] = {"type": event, "deal_id": view.deal_id, "item_id": view.item_id}
    if extra:
        base.update(extra)
    # Per-recipient `role` so the client never infers giver/receiver from a global balance diff
    # (that misattributes role + amount under concurrent settlements). On deal:completed the giver
    # also carries `credit` (the +N), driving the #13 «Вещь дома» ceremony deterministically.
    giver_payload = {**base, "role": "giver"}
    if event == "deal:completed":
        giver_payload["credit"] = view.credit
    await manager.send_to_user(view.giver_id, giver_payload)
    await manager.send_to_user(view.receiver_id, {**base, "role": "receiver"})
    targets = [view.giver_id, view.receiver_id] if push_to is None else push_to
    if targets:
        await push_service.notify(sm, user_ids=targets, event_type=event, entity_id=view.deal_id)


@router.get("", response_model=list[DealRead])
async def my_deals(
    user: CurrentUser, session: SessionDep, storage: StorageDep, status_filter: str = "active"
) -> list[DealRead]:
    """My deals as giver or receiver. `status_filter=active` (default) → live deals only;
    `all` → full history (D-25 / BA start-gate)."""
    rows = await deal_service.list_deals(
        session, user_id=user.id, active_only=status_filter != "all"
    )
    # D-110: непрочитанное — ОДИН агрегат на весь список, не запрос на строку (список сделок
    # перезапрашивается на каждом фокусе экрана).
    unread = await deal_service.unread_by_deal(
        session, user_id=user.id, deal_ids=[d.id for d, _, _, _ in rows]
    )
    return [
        DealRead(
            id=deal.id,
            item_id=deal.item_id,
            giver_id=deal.giver_id,
            receiver_id=deal.receiver_id,
            status=deal.status,
            accepted_at=deal.accepted_at,
            giver_confirmed_at=deal.giver_confirmed_at,
            receiver_confirmed_at=deal.receiver_confirmed_at,
            disputed_at=deal.disputed_at,
            item_title=title,
            item_photo_url=storage.url(photo) if photo else None,
            item_group_key=group_key,  # D-83 §5.3: слой для секций списка сделок
            created_at=deal.created_at,  # D-39: drives the REQUESTED-row «осталось ~Xч» countdown
            settled_by=deal.settled_by,
            post_dispute_opened_at=deal.post_dispute_opened_at,
            post_dispute_resolved_at=deal.post_dispute_resolved_at,
            post_dispute_outcome=deal.post_dispute_outcome,
            post_dispute_available=_post_dispute_available(
                deal.status,
                deal.settled_by,
                deal.settled_at,
                deal.post_dispute_opened_at,
                deal.post_dispute_resolved_at,
            ),
            unread_count=unread.get(deal.id, (0, None))[0],
            last_message_at=unread.get(deal.id, (0, None))[1],
        )
        for deal, title, photo, group_key in rows
    ]


@router.get("/incoming", response_model=list[IncomingRequestRead])
async def incoming_requests(
    user: CurrentUser, session: SessionDep, storage: StorageDep
) -> list[IncomingRequestRead]:
    """Pending «Хочу забрать» on my items (A). The mobile fetches this on (re)connect so the
    accept-card surfaces requests that arrived while I was offline (deal:requested WS is live-only;
    push is deferred, D-10). Giver-only by construction (filters on giver_id = me)."""
    rows = await deal_service.list_incoming_requests(session, giver_id=user.id)
    return [
        IncomingRequestRead(
            deal_id=r.deal_id,
            item_id=r.item_id,
            item_title=r.item_title,
            created_at=r.created_at,
            requester=IncomingRequester(
                id=r.requester_id,
                name=r.requester_name,
                avatar_url=storage.url(r.requester_avatar) if r.requester_avatar else None,
                rating=r.requester_rating,
                deal_count=r.requester_deal_count,
            ),
        )
        for r in rows
    ]


@router.get("/{deal_id}/partner", response_model=CounterpartyProfile)
async def deal_partner(
    deal_id: int, user: CurrentUser, session: SessionDep, storage: StorageDep
) -> CounterpartyProfile:
    """The other participant's public profile (D-40) — name, avatar, rating, N сделок — so both
    sides know who they're meeting before the handover. Participants only (404 otherwise); exposed
    on AGREED/GIVER_CONFIRMED/DISPUTED/COMPLETED. Strict whitelist; no bio/phone/geo."""
    p = await deal_service.get_partner(session, user_id=user.id, deal_id=deal_id)
    cases = p.name_cases or {}  # D-48
    return CounterpartyProfile(
        id=p.id,
        name=p.name,
        name_dative=cases.get("dative"),
        name_genitive=cases.get("genitive"),
        name_instrumental=cases.get("instrumental"),
        avatar_url=storage.url(p.avatar_key) if p.avatar_key else None,
        rating=p.rating,
        is_seed=p.is_seed,  # D-86: перед личной встречей человек должен знать, кто приедет
        deal_count=p.deal_count,
        is_deleted=p.is_deleted,
    )


@router.post("/{deal_id}/accept", response_model=DealRead)
async def accept(deal_id: int, user: ActiveUser, sm: SessionmakerDep) -> DealRead:
    view = await deal_service.accept(sm, giver_id=user.id, deal_id=deal_id)
    if view.insufficient:
        raise AppError(
            "receiver_insufficient",
            "У получателя не хватило баллов — вещь вернулась в ленту.",
            422,
        )
    await manager.send_to_user(
        view.receiver_id,
        {"type": "deal:accepted", "deal_id": view.deal_id, "item_id": view.item_id},
    )
    await push_service.notify(
        sm, user_ids=[view.receiver_id], event_type="deal:accepted", entity_id=view.deal_id
    )
    return _to_read(view)


@router.post("/{deal_id}/decline", response_model=DealRead)
async def decline(deal_id: int, user: CurrentUser, sm: SessionmakerDep) -> DealRead:
    view = await deal_service.decline(sm, giver_id=user.id, deal_id=deal_id)
    await manager.send_to_user(
        view.receiver_id,
        # item_title — чтобы тост у получателя назвал вещь: он прилетает на ЛЮБОЙ экран, и без
        # названия «эту вещь» указывает в пустоту (owner 2026-08-10). На идемпотентном повторе
        # приходит null, и клиент падает на общую формулировку.
        {
            "type": "deal:declined",
            "deal_id": view.deal_id,
            "item_id": view.item_id,
            "item_title": view.item_title,
        },
    )
    # item back in the feed → clear the stale badge for everyone who favorited it.
    for uid in view.favoriter_ids:
        await manager.send_to_user(uid, {"type": "item:available", "item_id": view.item_id})
    # Отдельный event_type, а не deal:cancelled: «тебе отказали» и «сделка развалилась» — разные
    # новости, и склеивать их в один текст значит врать в одной из двух ситуаций (D-129 A8).
    await push_service.notify(
        sm, user_ids=[view.receiver_id], event_type="deal:declined", entity_id=view.deal_id
    )
    return _to_read(view)


@router.post("/{deal_id}/withdraw", response_model=DealRead)
async def withdraw(
    deal_id: int, user: CurrentUser, sm: SessionmakerDep, redis: RedisDep
) -> DealRead:
    """Receiver «Отменить заявку» (T1d, D-97): REQUESTED→CANCELLED, холда/штрафа/квоты нет,
    item назад в ленту. WS — ТОЛЬКО владельцу (зеркало decline: инициатор получает REST-ответ,
    self-echo не нужен; не _broadcast — тот шлёт обеим сторонам). Тап владельца по устаревшей
    accept-карточке ловит 409 deal_not_requested — «Этот запрос уже не активен»."""
    view = await deal_service.withdraw(sm, receiver_id=user.id, deal_id=deal_id)
    if view.transitioned:
        # M2 (аудит ленты 2026-09-25): отозванная заявка выпадает из аффинности — кэш сбрасываем.
        await feed_deck.invalidate_affinity(redis, user.id)
    # WS ТОЛЬКО на реальном переходе (ревью D-97): идемпотентный replay по сделке, закрытой
    # ДРУГОЙ причиной (GIVER_DECLINE/таймаут/...), слал бы giver'у ложный RECEIVER_WITHDRAW —
    # и превращал бы /withdraw в бесплатный WS-спам по любой исторической CANCELLED-сделке.
    if view.transitioned:
        await manager.send_to_user(
            view.giver_id,
            {
                "type": "deal:cancelled",
                "deal_id": view.deal_id,
                "item_id": view.item_id,
                "reason": "RECEIVER_WITHDRAW",
            },
        )
        # item back in the feed → clear the stale badge for everyone who favorited it.
        for uid in view.favoriter_ids:
            await manager.send_to_user(uid, {"type": "item:available", "item_id": view.item_id})
        # Пуш ТОЛЬКО на реальном переходе, по той же причине, что и WS выше: идемпотентный
        # replay по сделке, закрытой другой причиной, слал бы отдающей ложное «сделка отменилась».
        await push_service.notify(
            sm, user_ids=[view.giver_id], event_type="deal:cancelled", entity_id=view.deal_id
        )
    return _to_read(view)


@router.post("/{deal_id}/giver-confirm", response_model=DealRead)
async def giver_confirm(
    deal_id: int, user: CurrentUser, sm: SessionmakerDep, token: BearerToken = None
) -> DealRead:
    """Giver «Я отдала» (T2). Arms the receiver's «Я забрала»; no points move yet."""
    view = await deal_service.giver_confirm(
        sm, giver_id=user.id, deal_id=deal_id, session_id=analytics.session_hash(token)
    )
    # Пуш ТОЛЬКО получателю: отдающая нажала кнопку секунду назад, ей уведомление о собственном
    # действии не нужно (D-129 A3).
    await _broadcast(view, "deal:giver_confirmed", sm, push_to=[view.receiver_id])
    return _to_read(view)


@router.post("/{deal_id}/receiver-confirm", response_model=DealRead)
async def receiver_confirm(
    deal_id: int, user: CurrentUser, sm: SessionmakerDep, body: ReceiverConfirmIn | None = None
) -> DealRead:
    """Receiver «Я забрала» (T3). Settles: CREDIT to the giver, item handed over.
    D-54: необязательный condition_ok («состояние соответствует фото?») — «нет» бьёт по рейтингу
    отдающего; сеттлмент не меняется (тело опционально — старые клиенты шлют пустой POST)."""
    view = await deal_service.receiver_confirm(
        sm,
        receiver_id=user.id,
        deal_id=deal_id,
        condition_ok=body.condition_ok if body else None,
    )
    # Пуш ТОЛЬКО отдающей: подтвердил получатель, и он же смотрит на ответ этого запроса.
    # (Из воркера T6 и из админского resolve закрытие приходит обеим — там инициатора нет.)
    await _broadcast(view, "deal:completed", sm, push_to=[view.giver_id])
    return _to_read(view)


@router.post("/{deal_id}/dispute", response_model=DealRead)
async def dispute(
    deal_id: int, user: CurrentUser, sm: SessionmakerDep, redis: RedisDep
) -> DealRead:
    """«Есть проблема» (T7). Either participant; freezes timers; routes to moderation."""
    view = await deal_service.dispute(sm, user_id=user.id, deal_id=deal_id)
    # Пуша нет сознательно (D-129, §8 ресёрча): «против тебя открыли спор» — тревога, на
    # которую человеку в этот момент нечего ответить. WS остаётся.
    await _broadcast(view, "deal:disputed", sm, push_to=[])
    await _notify_ops_seed_side(
        sm,
        redis,
        event=ops_notify.OpsEvent.SEED_DEAL_DISPUTED,
        deal_id=view.deal_id,
        giver_id=view.giver_id,
        receiver_id=view.receiver_id,
    )
    return _to_read(view)


@router.post("/{deal_id}/post-dispute", response_model=DealRead)
async def post_dispute(
    deal_id: int, body: PostDisputeIn, user: CurrentUser, sm: SessionmakerDep
) -> DealRead:
    """D-59 «Вещь не получена?» — спор ПОСЛЕ авто-закрытия T6 (только settled_by=AUTO, окно
    post_dispute_window_hours). Деньги/статус не трогаются — очередь модератору (CRM).
    Копия на клиенте сдержанная (PM): без обещаний возврата."""
    view = await deal_service.post_dispute(
        sm, receiver_id=user.id, deal_id=deal_id, reason=body.reason
    )
    # Отдающему — best-effort уведомление (реплики на альфе нет — вариант Б D-59; модератор
    # судит по переписке и описанию получателя).
    await manager.send_to_user(
        view.giver_id,
        {"type": "deal:post_disputed", "deal_id": view.deal_id, "item_id": view.item_id},
    )
    return _to_read(view)


@router.post("/{deal_id}/cancel", response_model=DealRead)
async def cancel(deal_id: int, user: CurrentUser, sm: SessionmakerDep) -> DealRead:
    """«Отменить сделку» (T4a AGREED any side / T4b GIVER_CONFIRMED receiver-only). RELEASE,
    item back in the feed, D-22 penalty, no CREDIT. Giver can't cancel after «Я отдала» → 422."""
    view = await deal_service.cancel(sm, user_id=user.id, deal_id=deal_id)
    # Пуш ТОЛЬКО второй стороне: инициатор нажал «Отменить» секунду назад и смотрит на ответ
    # этого запроса — уведомление о собственном действии он и есть тот шум, ради которого
    # `push_to` вообще появился (ср. /withdraw и /decline, где адресат выбран правильно).
    # В ветке воркера (T1c) пуш идёт обеим — там инициатора нет, сделку закрыло время.
    other = view.giver_id if user.id == view.receiver_id else view.receiver_id
    await _broadcast(view, "deal:cancelled", sm, push_to=[other])
    for uid in view.favoriter_ids:
        await manager.send_to_user(uid, {"type": "item:available", "item_id": view.item_id})
    return _to_read(view)


def build_chat_message_read(
    msg: ChatMessage,
    *,
    storage: StorageProvider,
    photo_visible: bool,
    read_by_partner: bool = False,
) -> ChatMessageRead:
    """ORM-строка → контракт, с разрешением состояния фото (D-80).

    `photo_visible` считает ВЫЗЫВАЮЩИЙ, и правила у него разные: участнику кадр не показывают,
    пока по нему висит неразобранная жалоба; модератору — наоборот, показывают именно тогда,
    когда есть спор или жалоба, и не показывают просто так (минимизация, ст. 5 ч. 5).

    Порядок веток важен: `removed` проверяется первым. Там объекта уже нет физически, и
    «скрыто до вердикта» на его месте было бы неправдой.
    """
    if msg.image_removed_at is not None:
        status: Literal["none", "ready", "hidden", "removed"] = "removed"
    elif msg.image_key is None:
        status = "none"
    elif not photo_visible:
        status = "hidden"
    else:
        status = "ready"
    return ChatMessageRead(
        id=msg.id,
        sender_id=msg.sender_id,
        text=msg.text,
        created_at=msg.created_at,
        image_status=status,
        # Ссылка выдаётся ТОЛЬКО в состоянии ready: в hidden/removed её не должно быть даже в
        # теле ответа — иначе «скрыли» означает лишь «не нарисовали», а объект остаётся в одном
        # HTTP-запросе от того, кто читает JSON.
        image_url=storage.url(msg.image_key) if status == "ready" and msg.image_key else None,
        image_w=msg.image_w,
        image_h=msg.image_h,
        image_blurhash=msg.image_blurhash,
        read_by_partner=read_by_partner,
    )


@router.get("/{deal_id}/chat", response_model=list[ChatMessageRead])
async def chat_history(
    deal_id: int,
    user: CurrentUser,
    session: SessionDep,
    storage: StorageDep,
    cursor: int | None = None,
    limit: int = 30,
) -> list[ChatMessageRead]:
    """Newest-first cursor page. Participants only (404 otherwise); readable in any status.

    Presigned-ссылки пересчитываются на каждый ответ — клиенту достаточно перезапросить
    страницу, когда подпись протухла на долго открытом экране (отдельной ручки обновления нет).
    """
    msgs = await chat_service.list_messages(
        session, user_id=user.id, deal_id=deal_id, cursor=cursor, limit=limit
    )
    blocked = await chat_service.blocked_message_ids(
        session, [m.id for m in msgs if m.image_key is not None]
    )
    # D-174: галки. Сделка уже в identity map — `list_messages` проверял по ней участие.
    deal = await session.get(Deal, deal_id)
    partner_mark = deal_service.partner_read_up_to(deal, user_id=user.id) if deal else 0
    return [
        build_chat_message_read(
            m,
            storage=storage,
            photo_visible=m.id not in blocked,
            read_by_partner=m.sender_id == user.id and m.id <= partner_mark,
        )
        for m in msgs
    ]


async def _notify_ops_seed_side(
    sm: async_sessionmaker[AsyncSession],
    redis: Redis,
    *,
    event: ops_notify.OpsEvent,
    deal_id: int,
    giver_id: int,
    receiver_id: int,
    sender_id: int | None = None,
) -> None:
    """D-88: сигнал оператору, если одна из сторон сделки — ПОСЕВНОЙ аккаунт (D-86).

    Проверка живёт здесь, одной точкой на событие: разбросанные по роутерам `if is_seed` —
    это гарантированная забытая ветка и молча непришедшее уведомление. Сообщение обезличено,
    текст переписки в него не попадает — только факт и номер сделки.
    """
    async with sm() as session:
        giver = await session.get(User, giver_id)
        receiver = await session.get(User, receiver_id)
    seed = next((u for u in (giver, receiver) if u is not None and u.is_seed), None)
    if seed is None:
        return
    # Своё же сообщение из CRM будить оператора не должно.
    if sender_id is not None and sender_id == seed.id:
        return
    await ops_notify.send(
        sm,
        redis,
        get_settings(),
        event=event,
        # Чат шумит: дедупим по сделке+часу, иначе каждая реплика — отдельный интеррапт.
        entity_id=f"{deal_id}:{int(time.time()) // 3600}"
        if event is ops_notify.OpsEvent.SEED_DEAL_MESSAGE
        else deal_id,
        payload={"deal_id": deal_id, "seed_name": seed.name},
    )


@router.post("/{deal_id}/chat/read", status_code=204, response_class=Response)
async def mark_chat_read(
    deal_id: int,
    user: CurrentUser,
    session: SessionDep,
    up_to: Annotated[int | None, Query(ge=1)] = None,
) -> Response:
    """D-110: «я прочитал этот чат» — сдвигает мой водяной знак до последнего сообщения.

    Идемпотентно (Notes #10): повторный вызов не откатывает знак назад (`GREATEST` в сервисе), так
    что счётчик не уходит в минус и не залипает. Без статус-гейта — читать чат можно в любом
    статусе сделки, ровно как `GET /chat`; без rate-limit — стоимость O(1), это не отправка фото.

    D-174: `up_to` — последнее сообщение, которое клиент отрисовал (см. сервис). Если знак
    сдвинулся, второй стороне уходит `deal:read` — ТОЛЬКО по WS, без пуша: галка меняется тихо
    (UX-гейт), уведомление «она прочитала» и было бы тем давлением, которого боялся D-110.
    """
    moved = await deal_service.mark_chat_read(
        session, user_id=user.id, deal_id=deal_id, up_to=up_to
    )
    await session.commit()
    if moved is not None and moved.partner_visible:
        await manager.send_to_user(
            moved.partner_id,
            {"type": "deal:read", "deal_id": deal_id, "read_up_to": moved.read_up_to},
        )
    return Response(status_code=204)


@router.post("/{deal_id}/chat", response_model=ChatMessageRead, status_code=201)
async def chat_send(
    deal_id: int,
    body: ChatMessageCreate,
    user: CurrentUser,
    sm: SessionmakerDep,
    redis: RedisDep,
) -> ChatMessageRead:
    """Send a message. Participants only; writable while the deal is live (D-25)."""
    posted = await chat_service.post_message(sm, user_id=user.id, deal_id=deal_id, text=body.text)
    message = ChatMessageRead(
        id=posted.id, sender_id=posted.sender_id, text=posted.text, created_at=posted.created_at
    )
    await _broadcast_message(posted, message, sm)
    await _notify_ops_seed_side(
        sm,
        redis,
        event=ops_notify.OpsEvent.SEED_DEAL_MESSAGE,
        deal_id=posted.deal_id,
        giver_id=posted.giver_id,
        receiver_id=posted.receiver_id,
        sender_id=posted.sender_id,
    )
    return message


_CLIENT_MSG_ID_RE = re.compile(r"^[A-Za-z0-9_-]{8,64}$")


async def _broadcast_message(
    posted: chat_service.PostedMessage, message: ChatMessageRead, sm: SessionmakerDep
) -> None:
    """Persist-before-broadcast: строка уже закоммичена, теперь фанаут обоим участникам.
    Форма события не менялась с D-25 (`deal:message` + вложенный ChatMessageRead) — клиент
    мержит по id, и фото приезжает тем же путём, что текст, без второй ветки рендера.

    Пуш (D-129 B1) — только НЕ-отправителю и с тремя ограничителями, потому что чат единственная
    поверхность, где человек физически может нажать «отправить» двадцать раз подряд:
    · не чаще 1/мин на (сделку, адресата) — иначе диалог превращается в очередь уведомлений;
    · идемпотентность по id СООБЩЕНИЯ, а не по deal_id: иначе второе сообщение в сделке не
      уведомило бы никогда;
    · пропуск, если адресат уже прочитал чат (например, на другом устройстве) — водяной знак
      D-110 знает это точно, гадать по времени не нужно."""
    event = {
        "type": "deal:message",
        "deal_id": posted.deal_id,
        "message": message.model_dump(mode="json"),
    }
    await manager.send_to_user(posted.giver_id, event)
    await manager.send_to_user(posted.receiver_id, event)
    # Системных сообщений здесь быть не может: `chat_service.add_system_message` пишет строку с
    # NULL-отправителем прямо в транзакции вызывающего и через эту функцию не проходит, а
    # `PostedMessage.sender_id` — обычный int. Прежний гард `recipient == posted.sender_id` был
    # недостижим по построению (получатель выбран как НЕ-отправитель) и обещал защиту, которой
    # нет: попади сюда системное сообщение, оно ушло бы отдающей.
    recipient = posted.receiver_id if posted.sender_id == posted.giver_id else posted.giver_id
    try:
        async with sm() as session:
            unread = await deal_service.unread_by_deal(
                session, user_id=recipient, deal_ids=[posted.deal_id]
            )
    except Exception:  # noqa: BLE001 — не смогли прочитать знак: уведомить важнее, чем угадать
        _log.warning("push: unread lookup failed for deal %s", posted.deal_id)
        unread = {}
    count, _last = unread.get(posted.deal_id, (1, None))
    if count <= 0:
        return
    await push_service.notify(
        sm,
        user_ids=[recipient],
        event_type="deal:message",
        entity_id=posted.deal_id,
        dedup=str(posted.id),
        rate_limit=True,
    )


@router.post("/{deal_id}/chat/photo", response_model=ChatMessageRead, status_code=201)
async def chat_send_photo(
    deal_id: int,
    user: CurrentUser,
    session: SessionDep,
    sm: SessionmakerDep,
    redis: RedisDep,
    storage: StorageDep,
    token: BearerToken,
    response: Response,
    photo: Annotated[UploadFile, File()],
    client_message_id: Annotated[str, Form()],
    caption: Annotated[str | None, Form()] = None,
) -> ChatMessageRead:
    """Отправить фото в чат сделки (D-80).

    Однофазная загрузка (multipart), а не «получи ссылку → залей сам в S3». Двухфазная схема
    отвергнута BA-гейтом по блокирующей причине: presigned PUT снимает серверный EXIF/GPS-strip
    и проверку формата декодером, а фото из чата снимается дома или у подъезда — это самая
    GPS-нагруженная поверхность продукта. Плюс она потребовала бы таблицу заявленных ключей с
    проверкой владения, иначе клиент подставит чужой ключ.

    Порядок шагов выбран так, чтобы отказ не стоил ни памяти, ни бюджета: сначала дешёвая
    проверка участия и статуса, потом дедуп, потом квоты, и только потом чтение тела.
    """
    settings = get_settings()
    if not settings.chat_photos_enabled:
        raise AppError("feature_disabled", "Отправка фото пока недоступна.", 422)
    if not _CLIENT_MSG_ID_RE.match(client_message_id):
        raise AppError("bad_client_message_id", "Некорректный идентификатор сообщения.", 422)

    await chat_service.assert_can_write(session, user_id=user.id, deal_id=deal_id)

    # Идемпотентность (паттерн D-26 M-1): фото уходит по сотовой сети, и потерянный ответ здесь
    # вероятнее, чем у текста. Ключ скоупится user+deal — клиентский id не должен адресовать
    # чужую строку. Победитель держит маркер «в процессе», после коммита пишет туда id.
    dedup_key = f"chat:photo:dedup:{user.id}:{deal_id}:{client_message_id}"
    fresh = await redis.set(dedup_key, "pending", ex=settings.chat_photo_dedup_ttl_sec, nx=True)
    if not fresh:
        prior = await redis.get(dedup_key)
        prior_str = prior.decode() if isinstance(prior, bytes) else str(prior or "")
        if prior_str.isdigit():
            existing = await session.get(ChatMessage, int(prior_str))
            if existing is not None and existing.deal_id == deal_id:
                blocked = await chat_service.blocked_message_ids(session, [existing.id])
                response.status_code = 200
                return build_chat_message_read(
                    existing, storage=storage, photo_visible=existing.id not in blocked
                )
        raise AppError("upload_in_progress", "Фото ещё отправляется.", 409)

    key: str | None = None
    try:
        await enforce(
            redis,
            [
                Window(f"rl:chat-photo:user:{user.id}", settings.chat_photo_user_per_hour, 3600),
                Window(f"rl:chat-photo:deal:{deal_id}", settings.chat_photo_deal_per_day, 86_400),
                Window(f"rl:chat-photo:burst:{user.id}", settings.chat_photo_burst_per_min, 60),
            ],
        )

        raw = await read_upload_capped(photo, settings.chat_photo_max_bytes)
        if len(raw) > settings.chat_photo_max_bytes:
            raise AppError("photo_too_large", "Фото слишком большое. Нужно до 8 МБ.", 422)
        # Содержимое кадра НЕ проверяется (owner-decided, D-80): личное сообщение — не
        # публикация. Валидация здесь чисто техническая — формат по декодеру, размер, EXIF.
        # Ресайз, размеры и blurhash — один прыжок в поток: всё это CPU по одним и тем же
        # байтам, а синхронно оно держало event loop на всё время обработки кадра.
        img = await process_image_full_async(raw, settings.chat_photo_max_dimension)
        key = storage_key(img.ext, "chat")
        await storage.put(key, img.data, img.content_type)

        cleaned_caption = (caption or "").strip() or None
        if cleaned_caption is not None and len(cleaned_caption) > CHAT_TEXT_MAX:
            raise AppError("caption_too_long", f"Подпись: до {CHAT_TEXT_MAX} символов.", 422)

        posted = await chat_service.post_photo_message(
            sm,
            user_id=user.id,
            deal_id=deal_id,
            image_key=key,
            image_w=img.width,
            image_h=img.height,
            image_blurhash=img.blurhash,
            caption=cleaned_caption,
            session_id=analytics.session_hash(token),
        )
    except Exception:
        # Компенсация: объект уже мог лечь в S3, а строка не появиться (сделка успела закрыться,
        # упала БД). Без этого он останется сиротой — вторым эшелоном его подберёт свип, но
        # платить сутки хранения за предсказуемую ошибку незачем.
        if key is not None:
            with suppress(Exception):
                await storage.delete(key)
        # Дедуп-ключ снимаем, иначе ретрай после сетевой ошибки упрётся в 409 на сутки.
        with suppress(Exception):
            await redis.delete(dedup_key)
        raise

    with suppress(Exception):
        await redis.set(dedup_key, str(posted.id), ex=settings.chat_photo_dedup_ttl_sec)

    message = ChatMessageRead(
        id=posted.id,
        sender_id=posted.sender_id,
        text=posted.text,
        created_at=posted.created_at,
        image_status="ready",
        image_url=storage.url(key) if key else None,
        image_w=posted.image_w,
        image_h=posted.image_h,
        image_blurhash=posted.image_blurhash,
    )
    await _broadcast_message(posted, message, sm)
    return message
