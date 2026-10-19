"""deal_service — request / accept-gate / decline (D-18..D-23, transitions T1a–T1c).
Confirm/dispute/timeout land in Sprints 5–6. Every points mutation rides the
points_service atomic pattern (advisory-lock + recompute-in-lock + idempotency) in
the SAME transaction as the Deal + Item status change.

Single-slot: the request locks the Item row (SELECT FOR UPDATE) and re-checks ACTIVE,
so two simultaneous «Хочу забрать» yield exactly one REQUESTED deal (the loser → 409);
the partial unique `uq_deal_live_item` is the DB backstop. The HOLD is placed ONLY on
accept (keyed by deal id), never at request.

ПОРЯДОК ЛОКОВ — ЕДИНЫЙ ДЛЯ ВСЕГО МОДУЛЯ: **Item-row → Deal-row → advisory(user)**.

Это не стилистика, а единственное, что удерживает модуль от дедлоков. Каждая функция, трогающая
и сделку, и вещь, обязана брать локи в этом порядке; развёрнутая пара образует цикл, который
Postgres разрывает, убивая одну из транзакций — то есть 500 на денежном действии.

Способ соблюсти: нелоченное `session.get(Deal, deal_id)` (нужно ТОЛЬКО чтобы узнать `item_id` и
отсеять чужого по 404), затем `get(Item, …, with_for_update=True)`, затем
`session.refresh(deal, with_for_update=True)` — и лишь ПОСЛЕ этого все проверки статуса, потому
что до лока прочитанный статус ничего не гарантирует.

История: QS-L8 развернул порядок в семействе withdraw/cancel/cascade_delete_item, но семейство
confirm (accept / receiver_confirm / admin_resolve / снятый T5) осталось Deal-first, и пара
«хозяйка снимает вещь» ↔ «получатель подтверждает „я забрала“» — обе кнопки живые и нажимаются
одновременно — давала дедлок вплоть до security review 2026-08-19 (MED-4). Журналу это не
угрожало (транзакция откатывается целиком, холд остаётся замороженным), но пользователь получал
ошибку на самом ответственном тапе продукта.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Literal

from redis.asyncio import Redis
from sqlalchemy import case, delete, func, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import get_settings
from app.core.db import atomic
from app.core.errors import AppError
from app.models.category import Category
from app.models.chat_message import ChatMessage
from app.models.deal import Deal
from app.models.enums import (
    ITEM_OUT_OF_CIRCULATION,
    LIVE_DEAL_STATUSES,
    LIVE_ITEM_STATUSES,
    AdminAuditAction,
    DealCancelReason,
    DealSettledBy,
    DealStatus,
    ItemStatus,
    PointsTxType,
    PostDisputeOutcome,
)
from app.models.favorite import Favorite
from app.models.item import Item
from app.models.user import User
from app.services import (
    analytics,
    audit_service,
    chat_service,
    feed_ranking,
    rating_service,
    user_block_service,
)
from app.services.points_service import (
    InsufficientPoints,
    apply_ledger_entry,
    get_balance,
    get_committed,
)

_settings = get_settings()

_LIVE = LIVE_DEAL_STATUSES  # D-26 m-2: single source in models.enums
# Deal statuses surfaced by GET /deals?status_filter=active (the My Deals tab).
# B-16: REQUESTED included too, so a pending request shows for BOTH sides — receiver «ждём ответа»,
# giver «хотят забрать» (accepted via the accept-card, not the row).
_ACTIVE_STATUSES = (
    DealStatus.REQUESTED,
    DealStatus.AGREED,
    DealStatus.GIVER_CONFIRMED,
    DealStatus.DISPUTED,
)

DisputeOutcome = Literal["giver", "receiver"]


@dataclass(frozen=True)
class DealRequestView:
    deal_id: int
    item_id: int
    item_title: str
    giver_id: int
    receiver_id: int
    created_at: datetime  # drives the accept-card / DealRow «осталось ~Xч» countdown (D-39)
    requester_deal_count: int  # COMPLETED deals of the requester → «★ x.x (N сделок)» (D-13)


@dataclass(frozen=True)
class DealActionView:
    deal_id: int
    item_id: int
    giver_id: int
    receiver_id: int
    status: DealStatus
    accepted_at: datetime | None = None
    giver_confirmed_at: datetime | None = None
    receiver_confirmed_at: datetime | None = None
    disputed_at: datetime | None = None
    insufficient: bool = False
    favoriter_ids: tuple[int, ...] = ()
    # Название вещи для WS-события отказа. Заполняется ТОЛЬКО там, где вещь и так загружена
    # (`decline`), — тост «Эту вещь пока не отдают» прилетает на любой экран, и без названия
    # «эту» не на что указывать (owner 2026-08-10). Опционально: на идемпотентном повторе и в
    # остальных действиях вещь не грузится, и клиент падает на общую формулировку.
    item_title: str | None = None
    # #13: the giver's CREDIT (= item.price_points) on a settled deal, surfaced on the
    # deal:completed WS payload so the client shows the +N «Вещь дома» ceremony deterministically
    # (role + amount from the frame) instead of a race-prone balance diff. 0 for non-settle events.
    credit: int = 0
    # D-97: withdraw — реальный переход vs идемпотентный replay. Роутер шлёт WS владельцу ТОЛЬКО
    # на переходе: replay по уже-CANCELLED сделке (в т.ч. закрытой ДРУГОЙ причиной — GIVER_DECLINE/
    # REQUEST_TIMEOUT/...) не должен транслировать giver'у ложный reason=RECEIVER_WITHDRAW.
    transitioned: bool = False
    # D-59: кем/когда закрыто + состояние пост-спора (нужно клиенту для кнопки «Вещь не получена?»).
    settled_by: DealSettledBy | None = None
    settled_at: datetime | None = None
    post_dispute_opened_at: datetime | None = None
    post_dispute_resolved_at: datetime | None = None
    post_dispute_outcome: PostDisputeOutcome | None = None


async def _lock_user(session: AsyncSession, user_id: int) -> None:
    await session.execute(select(func.pg_advisory_xact_lock(user_id)))


def _already_requested(*, mine: bool) -> AppError:
    """409 на занятую вещь. `details.mine` — чья заявка её держит: клиент по этому флагу
    различает «ты уже попросила, ждём хозяйку» и «кто-то опередил» («Корешок», 2026-09-03).
    Текст один на оба случая — на него завязаны тесты и клиентский фолбэк."""
    return AppError(
        "already_requested", "Эту вещь уже кто-то попросил.", 409, details={"mine": mine}
    )


def _view(
    deal: Deal,
    *,
    insufficient: bool = False,
    favoriter_ids: tuple[int, ...] = (),
    credit: int = 0,
    item_title: str | None = None,
    transitioned: bool = False,
) -> DealActionView:
    return DealActionView(
        deal_id=deal.id,
        item_id=deal.item_id,
        item_title=item_title,
        giver_id=deal.giver_id,
        receiver_id=deal.receiver_id,
        status=deal.status,
        accepted_at=deal.accepted_at,
        giver_confirmed_at=deal.giver_confirmed_at,
        receiver_confirmed_at=deal.receiver_confirmed_at,
        disputed_at=deal.disputed_at,
        insufficient=insufficient,
        favoriter_ids=favoriter_ids,
        credit=credit,
        transitioned=transitioned,
        settled_by=deal.settled_by,
        settled_at=deal.settled_at,
        post_dispute_opened_at=deal.post_dispute_opened_at,
        post_dispute_resolved_at=deal.post_dispute_resolved_at,
        post_dispute_outcome=deal.post_dispute_outcome,
    )


async def request(
    sm: async_sessionmaker[AsyncSession], *, user_id: int, item_id: int, source: str | None = None
) -> DealRequestView:
    """«Хочу забрать» (T1a): Deal(REQUESTED), item→PENDING_ACCEPTANCE, drop the favorite.
    NO hold (placed on accept). first-come single-slot via item lock + partial unique.

    «Корешок» (2026-09-03, PM/BA-гейт): заявка теперь уходит в один тап прямо из ленты, и
    ручка обзавелась тремя вещами, которых у неё не было:
    · advisory-лок получателя (после Item-row — порядок модуля соблюдён): под ним считается
      овер-коммит-гард D-97, и его TOCTOU закрыт. Потолка числа заявок НЕТ — владелец:
      «замок это баллы», лимит сверху дублировал бы деньги;
    · `details` в ошибках, по которым клиент рисует состояние корешка, а не тост
      (`already_requested.mine`, `insufficient_points.need/free/committed`);
    · серверная отметка `users.request_hint_seen_at` на первой успешной заявке.
    Порядок проверок: not_found → блок пары (404) → МОЯ живая сделка (409 already_requested,
    mine=true) → чужая живая сделка при PENDING_ACCEPTANCE (409 already_requested, mine=false)
    → любой другой не-ACTIVE статус (409 item_not_available, без details) → self_request →
    owner_unavailable → advisory-лок → гард D-97. Своя сделка идёт раньше статуса, иначе
    повторный тап по своей заявке отвечал бы «кто-то опередил», и `mine` было бы не на чем
    строить; чужая раскрывается только в PENDING_ACCEPTANCE — иначе это оракул «по вещи идёт
    сделка» для RESERVED/GIVER_CONFIRMED/DISPUTED (security-ревью 2026-09-03)."""
    async with atomic(sm) as session:
        item = await session.get(Item, item_id, with_for_update=True)
        if item is None:
            raise AppError("not_found", "Вещь не найдена.", 404)
        # D-63: a blocked pair (either direction) sees the same 404 as a nonexistent item —
        # anti-enum, defense-in-depth to the feed exclusion (a stale card / direct id can't
        # reopen contact). Checked before the status branch so no richer error leaks.
        if await user_block_service.pair_blocked(session, user_id, item.owner_id):
            raise AppError("not_found", "Вещь не найдена.", 404)
        # Живая сделка на вещь — не больше одной (uq_deal_live_item), поэтому scalar. Кто её
        # держит, и есть `mine`; чужой id наружу не уходит — только булево.
        live_receiver = await session.scalar(
            select(Deal.receiver_id).where(Deal.item_id == item_id, Deal.status.in_(_LIVE))
        )
        if live_receiver == user_id:
            raise _already_requested(mine=True)
        # Чужая сделка раскрывается ТОЛЬКО пока вещь в PENDING_ACCEPTANCE — это и так видно из
        # ленты (вещь пропала). RESERVED / GIVER_CONFIRMED / DISPUTED отвечают тем же
        # `item_not_available` без details, что и снятая с публикации вещь: иначе перестановка
        # проверок давала оракул «по вещи N идёт сделка» любому авторизованному (security-ревью
        # «Корешок» 2026-09-03, LOW).
        if live_receiver is not None and item.status == ItemStatus.PENDING_ACCEPTANCE:
            raise _already_requested(mine=False)
        if item.status != ItemStatus.ACTIVE or item.price_points is None:
            raise AppError("item_not_available", "Вещь уже недоступна — кто-то опередил.", 409)
        price = item.price_points  # int — narrowed by the guard; snapshot before any await
        if item.owner_id == user_id:
            raise AppError("self_request", "Нельзя забрать свою вещь.", 422)
        # B-85 (гейт-прогон 2026-08-30): владелец ушёл — заявку принимать НЕКОМУ. Читающие ручки
        # такие вещи с B-85 фильтруют, а пишущая не проверяла ничего: заявка создавалась, вещь
        # уходила в PENDING_ACCEPTANCE (то есть из ленты — у всех остальных тоже), цена
        # резервировалась овер-коммит-гардом (D-97), и человек досиживал до T1c-таймаута ради
        # гарантированного отказа. Ручка обязана быть верной сама по себе — карточка могла
        # приехать из избранного, старого пуша или дип-линка.
        #
        # 409, а не 404: вещь существует и человек её только что видел — «уже недоступна» это
        # правда, а 404 «вещь не найдена» тут был бы враньём (и разошёлся бы с соседним
        # `item_not_available` на том же экране). Текст свой: причина не «кто-то опередил».
        owner = await session.get(User, item.owner_id)
        if owner is None or owner.deleted_at is not None:
            raise AppError(
                "owner_unavailable", "Хозяйка вещи больше не в приложении — забрать не выйдет.", 409
            )
        # Advisory-лок получателя — ДЛЯ ГАРДА D-97 ниже («Корешок», 2026-09-03). Берётся ПОСЛЕ
        # Item-row, как велит порядок локов модуля (Item-row → Deal-row → advisory(user); Deal-row
        # здесь нет). До этого гард шёл без лока, и два параллельных request'а одного человека
        # на разные вещи могли оба проскочить: каждый видел committed без другого (TOCTOU).
        # Теперь они сериализуются здесь, и второй видит первого — READ COMMITTED снимает снапшот
        # на каждый statement, то есть уже после того, как лок отпущен коммитом первого (та же
        # пара «advisory + READ COMMITTED», что и в points_service). Заявка из ленты стала в
        # один тап, и дырка, которую раньше прикрывал accept-time backstop, стала бы заметной.
        await _lock_user(session, user_id)
        # B-17 (gate: PM + business-analyst): «баллы как тормоз» on the request itself, restoring
        # spec §5.3.1 — no balls, no grab. The accept-time check stays as the hard financial
        # backstop for the request→accept race. Read-only → invariant #1 untouched.
        # D-97 (gate: PM + BA, 2026-08-16): overcommit-гард — у REQUESTED холда нет, поэтому цены
        # живых заявок резервируем этой проверкой: available = balance − Σ REQUESTED. Это и есть
        # единственный замок на число одновременных заявок (owner 2026-09-03): отдельного
        # потолка «не больше N» нет — он дублировал бы деньги.
        balance = await get_balance(session, user_id)
        committed = await get_committed(session, user_id)
        if balance - committed < price:
            # have клампится в 0 для сообщения: при админ-DEBIT'е (balance < committed)
            # отрицательное «у тебя −4 свободно» читалось бы как баг.
            raise InsufficientPoints(
                needed=price, have=max(balance - committed, 0), committed=committed
            )
        try:
            # SAVEPOINT вокруг вставки: если сработает uq_deal_live_item, откатывается только он,
            # а транзакция остаётся живой — и можно ЧЕСТНО дочитать, чья сделка нас опередила.
            # Без savepoint'а после IntegrityError любой запрос падал бы, и `mine` пришлось бы
            # выдумывать константой.
            async with session.begin_nested():
                deal = Deal(
                    item_id=item_id,
                    giver_id=item.owner_id,
                    receiver_id=user_id,
                    status=DealStatus.REQUESTED,
                )
                session.add(deal)
                await session.flush()  # assigns deal.id; partial-unique backstops the race
        except IntegrityError as exc:
            # uq_deal_live_item fired on a narrow interleave → surface 409, not a 500. Индекс
            # шире пре-чека (status <> CANCELLED, т.е. и COMPLETED) — читаем его предикатом.
            blocker = await session.scalar(
                select(Deal.receiver_id)
                .where(Deal.item_id == item_id, Deal.status != DealStatus.CANCELLED)
                .limit(1)
            )
            raise _already_requested(mine=blocker == user_id) from exc
        item.status = ItemStatus.PENDING_ACCEPTANCE
        # Feed ranking: a request is the STRONG (with-hold) demand signal; and since the request
        # drops the favorite, keep favorite_count in step. item is locked → atomic with the txn.
        item.request_count += 1
        fav_deleted = await session.scalar(
            delete(Favorite)
            .where(Favorite.user_id == user_id, Favorite.item_id == item_id)
            .returning(Favorite.id)
        )
        if fav_deleted is not None:
            item.favorite_count = max(item.favorite_count - 1, 0)
        # «Корешок»: первая успешная заявка — сервер сам ставит отметку, клиент её только читает
        # из /users/me (`request_hint_seen`). Идемпотентно (WHERE IS NULL), в той же транзакции:
        # откат заявки откатит и отметку. Порядок локов: users-row после Item-row и
        # advisory(user) — как в accept → _recompute_ratings.
        await session.execute(
            update(User)
            .where(User.id == user_id, User.request_hint_seen_at.is_(None))
            .values(request_hint_seen_at=func.now())
        )
        # D-133 §7 / doors-card-spec §5.1: у заявки появился ВТОРОЙ вход (детальный экран рядом с
        # корешком), и без разреза по входу дашборд не отличит их друг от друга. `source` уже
        # прошёл allowlist роутера; ключа в props нет вовсе, когда его не прислали — иначе старые
        # клиенты писали бы `null`, и «нет разреза» было бы неотличимо от «вход неизвестен».
        analytics.emit(
            session,
            "deal_requested",
            item_id=item_id,
            deal_id=deal.id,
            props={"source": source} if source else None,
            actor=user_id,  # D-183: заявку подаёт получатель
        )
        # Trust-profile + countdown data for the giver's accept-card, carried on the WS event so it
        # matches the /deals/incoming fetch (D-13 / D-39). deal_count = the requester's own history.
        # created_at is a server_default → expired after flush; refresh it (async can't lazy-load).
        await session.refresh(deal, ["created_at"])
        deal_count = await rating_service.count_completed_deals(session, user_id=user_id)
        return DealRequestView(
            deal_id=deal.id,
            item_id=item_id,
            item_title=item.title,
            giver_id=item.owner_id,
            receiver_id=user_id,
            created_at=deal.created_at,
            requester_deal_count=deal_count,
        )


async def accept(
    sm: async_sessionmaker[AsyncSession], *, giver_id: int, deal_id: int
) -> DealActionView:
    """Giver «Принять» (T1b): HOLD receiver's price + item→RESERVED + Deal→AGREED, atomic.
    Receiver can't afford now → cancel, item→ACTIVE, flag `insufficient` (router → 422).

    Локи — Item-first (см. «ПОРЯДОК ЛОКОВ» в шапке модуля)."""
    async with atomic(sm) as session:
        deal = await session.get(Deal, deal_id)  # unlocked: нужен item_id + отсев чужого
        if deal is None or deal.giver_id != giver_id:
            raise AppError("not_found", "Сделка не найдена.", 404)
        item = await session.get(Item, deal.item_id, with_for_update=True)  # Item-first
        await session.refresh(deal, with_for_update=True)  # затем сделка + перечитать под локом
        if deal.status == DealStatus.AGREED:
            return _view(deal)  # idempotent: already accepted
        if deal.status != DealStatus.REQUESTED:
            raise AppError("deal_not_requested", "Этот запрос уже не активен.", 409)
        if item is None or item.price_points is None:
            raise AppError("not_found", "Вещь не найдена.", 404)
        price = item.price_points

        await _lock_user(session, deal.receiver_id)
        if await get_balance(session, deal.receiver_id) < price:
            deal.status = DealStatus.CANCELLED
            deal.cancel_reason = DealCancelReason.INSUFFICIENT_BALANCE
            item.status = ItemStatus.ACTIVE
            await session.flush()
            return _view(deal, insufficient=True)

        await apply_ledger_entry(
            session,
            user_id=deal.receiver_id,
            tx_type=PointsTxType.HOLD,
            amount=-price,
            idempotency_key=f"hold:deal:{deal.id}",
            related_item_id=deal.item_id,
            related_deal_id=deal.id,
        )
        deal.status = DealStatus.AGREED
        deal.accepted_at = datetime.now(UTC)
        item.status = ItemStatus.RESERVED
        analytics.emit(
            session, "deal_accepted", item_id=deal.item_id, deal_id=deal.id, actor=giver_id
        )
        # Open the chat with an actionable platform seed (D-25 / UX start-gate).
        chat_service.add_system_message(session, deal.id, chat_service.SEED_AGREED_TEXT)
        # Reaching AGREED is a denominator event for both parties (D-13) → refresh ratings.
        await _recompute_ratings(session, deal.giver_id, deal.receiver_id)
        await session.flush()
        return _view(deal)


async def decline(
    sm: async_sessionmaker[AsyncSession], *, giver_id: int, deal_id: int
) -> DealActionView:
    """Giver «Отклонить» (T1c): Deal→CANCELLED, item→ACTIVE. No hold existed → no release,
    no penalty (D-22). Returns favoriters so the router can fan out item:available.

    Локи — Item-first (см. «ПОРЯДОК ЛОКОВ» в шапке модуля). Здесь лок вещи был НЕЯВНЫМ: строка
    бралась без `with_for_update`, но запись `item.status = ACTIVE` всё равно лочит её при флаше —
    то есть фактический порядок был Deal→Item, инверсия ко всему семейству withdraw/cancel.
    Структурный тест этого не видел, потому что искал явную форму (ревью правок 2026-08-20, M-1)."""
    async with atomic(sm) as session:
        deal = await session.get(Deal, deal_id)  # unlocked: нужен item_id + отсев чужого
        if deal is None or deal.giver_id != giver_id:
            raise AppError("not_found", "Сделка не найдена.", 404)
        item = await session.get(Item, deal.item_id, with_for_update=True)  # Item-first
        await session.refresh(deal, with_for_update=True)  # затем сделка + перечитать под локом
        if deal.status == DealStatus.CANCELLED:
            return _view(deal)  # idempotent
        if deal.status != DealStatus.REQUESTED:
            raise AppError("deal_not_requested", "Запрос уже принят — используй отмену.", 409)
        deal.status = DealStatus.CANCELLED
        deal.cancelled_by = giver_id
        deal.cancel_reason = DealCancelReason.GIVER_DECLINE
        if item is not None and item.status == ItemStatus.PENDING_ACCEPTANCE:
            item.status = ItemStatus.ACTIVE
        analytics.emit(  # D-60; D-183: с человеком — отклоняет отдающая
            session, "deal_declined", item_id=deal.item_id, deal_id=deal.id, actor=giver_id
        )
        favoriters = tuple(
            await session.scalars(select(Favorite.user_id).where(Favorite.item_id == deal.item_id))
        )
        await session.flush()
        return _view(deal, favoriter_ids=favoriters, item_title=item.title if item else None)


async def withdraw(
    sm: async_sessionmaker[AsyncSession], *, receiver_id: int, deal_id: int
) -> DealActionView:
    """Receiver «Отменить заявку» (T1d, D-97): REQUESTED → CANCELLED без последствий — холда не
    было (журнал пуст), рейтинг не тронут (accepted_at NULL → вне знаменателя обеих сторон,
    предикат rating_service), квота честных отмен не тратится. item → ACTIVE (назад в ленту).
    Сиблинг decline(), НЕ ветка cancel() (у того чужая семантика: RELEASE + штрафы D-22).
    Идемпотентный CANCELLED-шорткат стоит ДО записи причины — поздний повтор не перепишет
    REQUEST_TIMEOUT/GIVER_DECLINE задним числом (BA-гейт 2026-08-16). Гонки с accept/decline/
    таймаутом сериализует row-lock сделки: проигравший перечитывает статус и получает 409 или
    идемпотентный ответ. Локи берутся Item-first (QS-L8, как в cancel/cascade_delete_item) —
    Deal-first здесь давал зеркальный дедлок с cascade_delete_item («owner снимает вещь» vs
    «receiver отзывает заявку» — реальная конкуренция, ревью D-97). `transitioned` во view:
    WS владельцу шлётся только на реальном переходе, replay молчит."""
    async with atomic(sm) as session:
        deal = await session.get(Deal, deal_id)  # unlocked read — как в cancel (QS-L8)
        if deal is None or deal.receiver_id != receiver_id:
            raise AppError("not_found", "Сделка не найдена.", 404)
        if deal.status == DealStatus.CANCELLED:
            return _view(deal)  # idempotent — terminal/monotonic, safe without the lock
        item = await session.get(Item, deal.item_id, with_for_update=True)  # Item-first
        await session.refresh(deal, with_for_update=True)  # now lock the deal row + re-read
        if deal.status == DealStatus.CANCELLED:  # type: ignore[comparison-overlap]  # refresh() reloaded it
            # ignore[unreachable]: mypy сузил тип по проверке ДО лока и не знает, что
            # `refresh()` перечитал строку из БД — гонка здесь реальна, ветка достижима.
            return _view(deal)  # type: ignore[unreachable]  # идемпотентно, причину не трогаем
        if deal.status != DealStatus.REQUESTED:
            raise AppError(
                "deal_not_requested", "Заявка уже принята — используй отмену сделки.", 409
            )
        deal.status = DealStatus.CANCELLED
        deal.cancelled_by = receiver_id
        deal.cancel_reason = DealCancelReason.RECEIVER_WITHDRAW
        if item is not None and item.status == ItemStatus.PENDING_ACCEPTANCE:
            item.status = ItemStatus.ACTIVE
        if item is not None:
            # Security-ревью «Корешок» 2026-09-03 (MEDIUM): `request()` даёт вещи +1 к сигналу
            # спроса (feed_w_req — самый тяжёлый вес ленты), а отзыв его не снимал, и ночной
            # healer цементировал дрейф, считая отозванные сделки. Через корешок цикл
            # «забрать → отменить» — два тапа, то есть накрутка своей вещи к верху ленты.
            # Отзыв — не спрос: откатываем ровно то, что дал request(). Отказ хозяйки и таймаут
            # НЕ откатываются — там намерение забрать было настоящим. item под FOR UPDATE.
            item.request_count = max(item.request_count - 1, 0)
        analytics.emit(  # D-60: форма props едина с REQUEST_TIMEOUT (by + reason, BA-гейт)
            session,
            "deal_cancelled",
            item_id=deal.item_id,
            deal_id=deal.id,
            props={"by": "receiver", "reason": deal.cancel_reason.value},
            actor=receiver_id,
        )
        favoriters = tuple(
            await session.scalars(select(Favorite.user_id).where(Favorite.item_id == deal.item_id))
        )
        await session.flush()
        return _view(deal, favoriter_ids=favoriters, transitioned=True)


async def _recompute_ratings(session: AsyncSession, user_a: int, user_b: int) -> None:
    """Recompute two counterparties' ratings in a STABLE id order (QS-L14, B-65). Each recompute
    does UPDATE users; without a fixed order, two mutually-reciprocal settlements (deal A giver=U1/
    receiver=U2, deal B giver=U2/receiver=U1) could grab the users rows in opposite order → a
    Postgres-detected deadlock aborts one txn. Low→high id makes the lock order deterministic."""
    for uid in sorted({user_a, user_b}):
        await rating_service.recompute(session, user_id=uid)


async def _settle_to_giver(
    session: AsyncSession,
    deal: Deal,
    item: Item,
    price: int,
    *,
    mark_receiver_confirmed: bool,
    settled_by: DealSettledBy,
    actor: int | None = None,
) -> None:
    """Close a deal in the giver's favour (T3 / T6 / T8-giver): CREDIT the giver (mint),
    COMPLETED, item HANDED_OVER, recompute both ratings. Лена's HOLD stays as her permanent
    debit (burn, D-07). Idempotent on key=credit:deal:{id} — a replay (double T3, or T3
    racing the Sprint-6 T6 worker) appends no second CREDIT.

    D-59: `settled_by`/`settled_at` — кем и когда закрыто. Пост-спор доступен строго для AUTO;
    settled_at — честный момент (receiver_confirmed_at на T6 штампуется для legacy-совместимости,
    хотя кнопку никто не жал — на него полагаться нельзя)."""
    await apply_ledger_entry(
        session,
        user_id=deal.giver_id,  # advisory-lock(giver) for the CREDIT (mirrors accept)
        tx_type=PointsTxType.CREDIT,
        amount=price,
        idempotency_key=f"credit:deal:{deal.id}",
        related_item_id=deal.item_id,
        related_deal_id=deal.id,
    )
    if mark_receiver_confirmed:
        deal.receiver_confirmed_at = datetime.now(UTC)
    deal.status = DealStatus.COMPLETED
    deal.settled_by = settled_by
    deal.settled_at = datetime.now(UTC)
    item.status = ItemStatus.HANDED_OVER
    # D-60: deal_completed на ВСЕХ settle-путях (раньше — только T3; T6/T8 молчали → воронка
    # недосчитывала как раз молчащих получателей). settled_by различает пути.
    analytics.emit(
        session,
        "deal_completed",
        item_id=deal.item_id,
        deal_id=deal.id,
        props={"settled_by": settled_by.value.lower()},
        # D-183: человек только у «Я забрала» (получатель); автозачёт, спор и CRM — без него.
        actor=actor,
    )
    await _recompute_ratings(session, deal.giver_id, deal.receiver_id)


async def giver_confirm(
    sm: async_sessionmaker[AsyncSession],
    *,
    giver_id: int,
    deal_id: int,
    session_id: str | None = None,
) -> DealActionView:
    """Giver «Я отдала» (T2): AGREED→GIVER_CONFIRMED. **No journal entry** — only arms the
    receiver's «Я забрала» and the Sprint-6 auto-settle timer. Idempotent."""
    async with atomic(sm) as session:
        deal = await session.get(Deal, deal_id, with_for_update=True)
        if deal is None or deal.giver_id != giver_id:
            raise AppError("not_found", "Сделка не найдена.", 404)
        if deal.status == DealStatus.GIVER_CONFIRMED:
            return _view(deal)  # idempotent
        if deal.status != DealStatus.AGREED:
            raise AppError("deal_not_agreed", "Сейчас это действие недоступно.", 409)
        deal.status = DealStatus.GIVER_CONFIRMED
        deal.giver_confirmed_at = datetime.now(UTC)
        # D-60: воронка giver_confirmed→completed (D-34 №4) — раньше шаг не эмитился вовсе.
        analytics.emit(
            session,
            "giver_confirmed",
            session_id=session_id,
            item_id=deal.item_id,
            deal_id=deal.id,
            actor=giver_id,
        )
        await session.flush()
        return _view(deal)


async def receiver_confirm(
    sm: async_sessionmaker[AsyncSession],
    *,
    receiver_id: int,
    deal_id: int,
    condition_ok: bool | None = None,
) -> DealActionView:
    """Receiver «Я забрала» (T3): GIVER_CONFIRMED→COMPLETED, CREDIT the giver. Receiver
    can't confirm before the giver → 422 from AGREED. Idempotent (replay → 1 CREDIT).

    D-54 (owner-directed, #7): condition_ok — ответ на «состояние соответствует фото?». False →
    штраф рейтингу отдающего + телеметрия; сеттлмент НЕ трогается (получателю нельзя давать
    денежный рычаг — иначе враньё ради возврата; вещь он уже взял, видя её вживую). Учитывается
    только на СЕТТЛЯЩЕМ вызове (replay идемпотентен и ответ не переигрывает)."""
    async with atomic(sm) as session:
        deal = await session.get(Deal, deal_id)  # unlocked: нужен item_id + отсев чужого
        if deal is None or deal.receiver_id != receiver_id:
            raise AppError("not_found", "Сделка не найдена.", 404)
        item = await session.get(Item, deal.item_id, with_for_update=True)  # Item-first
        await session.refresh(deal, with_for_update=True)  # затем сделка + перечитать под локом
        if deal.status == DealStatus.COMPLETED:
            return _view(deal)  # idempotent
        if deal.status == DealStatus.AGREED:
            raise AppError("giver_not_confirmed", "Сначала отдающий подтверждает передачу.", 422)
        if deal.status != DealStatus.GIVER_CONFIRMED:
            raise AppError("deal_not_confirmable", "Сейчас это действие недоступно.", 409)
        if item is None or item.price_points is None:
            raise AppError("not_found", "Вещь не найдена.", 404)
        price = item.price_points
        await _settle_to_giver(
            session,
            deal,
            item,
            price,
            mark_receiver_confirmed=True,
            settled_by=DealSettledBy.RECEIVER,
            actor=receiver_id,
        )
        # D-54: руки честнее фото — «состояние хуже» бьёт по рейтингу отдающего (дискретный
        # D-22-штраф, кумулятивный в User.rating_penalty). Телеметрия обоих исходов даёт
        # долю мисматчей для тюнинга модерации состояния (NEW-аванс и т.п.).
        if condition_ok is False:
            await rating_service.apply_penalty(
                session, user_id=deal.giver_id, amount=_settings.condition_mismatch_penalty
            )
            analytics.emit(
                session,
                "deal_condition_mismatch",
                item_id=deal.item_id,
                deal_id=deal.id,
                actor=receiver_id,
            )
        elif condition_ok is True:
            analytics.emit(
                session,
                "deal_condition_ok",
                item_id=deal.item_id,
                deal_id=deal.id,
                actor=receiver_id,
            )
        await session.flush()
        return _view(deal, credit=price)  # #13: surface the giver's +N on the WS payload


async def dispute(
    sm: async_sessionmaker[AsyncSession], *, user_id: int, deal_id: int
) -> DealActionView:
    """«Есть проблема» (T7): AGREED|GIVER_CONFIRMED→DISPUTED. Either participant only
    (404 otherwise, anti-enumeration). Freezes timers + HOLD; no journal entry. Idempotent."""
    async with atomic(sm) as session:
        deal = await session.get(Deal, deal_id, with_for_update=True)
        if deal is None or user_id not in (deal.giver_id, deal.receiver_id):
            raise AppError("not_found", "Сделка не найдена.", 404)
        if deal.status == DealStatus.DISPUTED:
            return _view(deal)  # idempotent
        if deal.status not in (DealStatus.AGREED, DealStatus.GIVER_CONFIRMED):
            raise AppError("deal_not_disputable", "Спор сейчас открыть нельзя.", 409)
        deal.status = DealStatus.DISPUTED
        deal.disputed_at = datetime.now(UTC)
        analytics.emit(session, "deal_disputed", item_id=deal.item_id, deal_id=deal.id)  # D-60
        await session.flush()
        return _view(deal)


async def admin_resolve(
    sm: async_sessionmaker[AsyncSession], *, deal_id: int, outcome: DisputeOutcome
) -> DealActionView:
    """Moderator resolves a dispute (T8). `giver` → settle as a completed handover. `receiver`
    → refund (RELEASE, distinct `:dispute` key) + CANCELLED + giver fraud penalty/ban (D-22).
    Idempotent per outcome (replay on the matching terminal status → no-op)."""
    async with atomic(sm) as session:
        deal = await session.get(Deal, deal_id)  # unlocked: нужен только item_id
        if deal is None:
            raise AppError("not_found", "Сделка не найдена.", 404)
        item = await session.get(Item, deal.item_id, with_for_update=True)  # Item-first
        await session.refresh(deal, with_for_update=True)  # затем сделка + перечитать под локом
        if outcome == "giver" and deal.status == DealStatus.COMPLETED:
            return _view(deal)  # idempotent replay
        if outcome == "receiver" and deal.status == DealStatus.CANCELLED:
            return _view(deal)  # idempotent replay
        if deal.status != DealStatus.DISPUTED:
            raise AppError("deal_not_disputed", "Сделка не в споре.", 409)
        if item is None or item.price_points is None:
            raise AppError("not_found", "Вещь не найдена.", 404)
        price = item.price_points
        if outcome == "giver":
            await _settle_to_giver(
                session,
                deal,
                item,
                price,
                mark_receiver_confirmed=False,
                settled_by=DealSettledBy.ADMIN,
            )
        else:
            await apply_ledger_entry(
                session,
                user_id=deal.receiver_id,
                tx_type=PointsTxType.RELEASE,
                amount=price,
                idempotency_key=f"release:deal:{deal.id}:dispute",
                related_item_id=deal.item_id,
                related_deal_id=deal.id,
            )
            deal.status = DealStatus.CANCELLED
            deal.cancel_reason = DealCancelReason.DISPUTE_RECEIVER
            item.status = ItemStatus.ACTIVE
            # Confirmed fraud by the giver («Я отдала» was a lie): penalty + temp-ban (D-22).
            await rating_service.apply_penalty(
                session, user_id=deal.giver_id, amount=_settings.fraud_rating_penalty
            )
            await session.execute(
                update(User)
                .where(User.id == deal.giver_id)
                .values(banned_until=datetime.now(UTC) + timedelta(days=_settings.fraud_ban_days))
            )
            await rating_service.recompute(session, user_id=deal.receiver_id)
        await session.flush()
        # #13: giver-outcome resolve is a settled handover → carry the +N; receiver-outcome refund
        # emits deal:resolved (no ceremony), so credit stays 0.
        return _view(deal, credit=price if outcome == "giver" else 0)


async def post_dispute(
    sm: async_sessionmaker[AsyncSession], *, receiver_id: int, deal_id: int, reason: str
) -> DealActionView:
    """D-59 «Вещь не получена?» — спор ПОСЛЕ авто-закрытия (T6). Только для settled_by=AUTO
    (RECEIVER = осознанное «Я забрала», финально; ADMIN = уже отсужено модератором — double
    jeopardy), окно settings.post_dispute_window_hours от settled_at. Статус/Item/деньги при
    открытии НЕ трогаются — флаг + очередь модератору (CRM). One-shot: после вердикта повтор
    → 409 (без релитигации «отклонено»); до вердикта идемпотентен."""
    async with atomic(sm) as session:
        deal = await session.get(Deal, deal_id, with_for_update=True)
        if deal is None or deal.receiver_id != receiver_id:
            raise AppError("not_found", "Сделка не найдена.", 404)
        if deal.post_dispute_resolved_at is not None:
            raise AppError("post_dispute_resolved", "Спор по этой сделке уже рассмотрен.", 409)
        if deal.post_dispute_opened_at is not None:
            return _view(deal)  # идемпотентно до вердикта
        if deal.status != DealStatus.COMPLETED or deal.settled_by != DealSettledBy.AUTO:
            raise AppError("post_dispute_unavailable", "Спор по этой сделке открыть нельзя.", 409)
        window = timedelta(hours=_settings.post_dispute_window_hours)
        if deal.settled_at is None or datetime.now(UTC) - deal.settled_at > window:
            raise AppError("post_dispute_window_closed", "Окно спора по этой сделке истекло.", 409)
        deal.post_dispute_opened_at = datetime.now(UTC)
        deal.post_dispute_reason = reason.strip()
        analytics.emit(session, "post_dispute_opened", item_id=deal.item_id, deal_id=deal.id)
        await session.flush()
        return _view(deal)


async def admin_resolve_post_dispute(
    sm: async_sessionmaker[AsyncSession], *, deal_id: int, outcome: PostDisputeOutcome
) -> DealActionView:
    """D-59 вердикт модератора по пост-спору. Сделка ОСТАЁТСЯ COMPLETED, Item — HANDED_OVER
    (owner: историю/72ч-метрику не переписываем; «возврат» — только баллами, вещь при желании
    перевыставляется руками). FRAUD_CONFIRMED: DEBIT обманщику с ПОЛОМ НА НУЛЕ (журнал запрещает
    минус — если кредит уже потрачен, полное взыскание архитектурно невозможно, это осознанное
    решение D-59, а не баг), RELEASE получателю ПОЛНЫЙ независимой веткой (mint/burn decoupling,
    как D-19 — журнал не обязан балансироваться), D-22 штраф+бан, фрод-сделка выпадает из
    completed-числителя рейтинга обманщика. Идемпотентен (повтор после вердикта → replay)."""
    async with atomic(sm) as session:
        deal = await session.get(Deal, deal_id, with_for_update=True)
        if deal is None:
            raise AppError("not_found", "Сделка не найдена.", 404)
        if deal.post_dispute_opened_at is None:
            raise AppError("post_dispute_not_open", "По сделке нет открытого пост-спора.", 409)
        if deal.post_dispute_resolved_at is not None:
            return _view(deal)  # идемпотентный replay (исход не переигрывается)
        item = await session.get(Item, deal.item_id)
        price = (item.price_points if item is not None else None) or 0
        deal.post_dispute_resolved_at = datetime.now(UTC)
        deal.post_dispute_outcome = outcome
        if outcome == PostDisputeOutcome.FRAUD_CONFIRMED:
            # Оба advisory-лока в порядке id (deadlock-guard, как _recompute_ratings) ДО
            # леджер-операций; apply_ledger_entry возьмёт их повторно — xact-локи стекуются.
            for uid in sorted((deal.giver_id, deal.receiver_id)):
                await session.execute(select(func.pg_advisory_xact_lock(uid)))
            debit = min(price, await get_balance(session, deal.giver_id))
            if debit > 0:
                await apply_ledger_entry(
                    session,
                    user_id=deal.giver_id,
                    tx_type=PointsTxType.DEBIT,
                    amount=-debit,
                    idempotency_key=f"postdispute:debit:deal:{deal.id}",
                    related_item_id=deal.item_id,
                    related_deal_id=deal.id,
                )
            await apply_ledger_entry(
                session,
                user_id=deal.receiver_id,
                tx_type=PointsTxType.RELEASE,
                amount=price,
                idempotency_key=f"postdispute:release:deal:{deal.id}",
                related_item_id=deal.item_id,
                related_deal_id=deal.id,
            )
            # «Я отдала» была ложью → D-22: дискретный штраф + временный бан (как admin_resolve).
            await rating_service.apply_penalty(
                session, user_id=deal.giver_id, amount=_settings.fraud_rating_penalty
            )
            await session.execute(
                update(User)
                .where(User.id == deal.giver_id)
                .values(banned_until=datetime.now(UTC) + timedelta(days=_settings.fraud_ban_days))
            )
            await _recompute_ratings(session, deal.giver_id, deal.receiver_id)
        analytics.emit(session, "post_dispute_resolved", item_id=deal.item_id, deal_id=deal.id)
        await session.flush()
        return _view(deal)


async def list_deals(
    session: AsyncSession, *, user_id: int, active_only: bool
) -> list[tuple[Deal, str, str | None, str]]:
    """My deals as giver or receiver, newest-first. `active_only` → AGREED/GIVER_CONFIRMED/
    DISPUTED (the My Deals tab); otherwise full history.

    Returns (deal, item_title, photo_key, group_key). `group_key` — D-83 §5.3: клиент делит
    список сделок на слои ЗАГОЛОВКАМИ секций. Именно группировка, не фильтрация: спрятанная
    сделка держит холд и вещь вне ленты, пока одна из сторон её не закроет (авто-отмены AGREED
    больше нет, D-141). Оба джойна внутренние: `Item.category_id` и
    `Category.id` — NOT NULL с FK, строка без категории существовать не может."""
    stmt = (
        select(Deal, Item.title, Item.photos, Category.group_key)
        .join(Item, Item.id == Deal.item_id)
        .join(Category, Category.id == Item.category_id)
        .where(or_(Deal.giver_id == user_id, Deal.receiver_id == user_id))
    )
    if active_only:
        stmt = stmt.where(Deal.status.in_(_ACTIVE_STATUSES))
    stmt = stmt.order_by(Deal.id.desc())
    rows = (await session.execute(stmt)).all()
    return [
        (deal, title, photos[0] if photos else None, group_key)
        for deal, title, photos, group_key in rows
    ]


async def unread_by_deal(
    session: AsyncSession, *, user_id: int, deal_ids: list[int]
) -> dict[int, tuple[int, datetime | None]]:
    """{deal_id: (сколько непрочитано мной, время последнего сообщения)} — ОДНИМ запросом.

    Один агрегат на весь список, а не запрос на строку: список сделок — горячий экран, он
    перезапрашивается на каждом фокусе. (Соседний `list_incoming_requests` построчный чек себе
    позволяет и это оговаривает — там список заведомо короткий; здесь повторять его нельзя.)

    Роль разруливается внутри SQL через CASE, а не питоновским циклом по строкам: иначе для
    каждой сделки пришлось бы знать, кто я в ней, ДО запроса.

    Не считаются (гейт BA):
    · системные сообщения (`sender_id IS NULL`) — иначе счётчик загорается сам собой в момент
      accept(), ещё до того как человек написал хоть слово, и это шум, а не сигнал; про эти
      события и так есть отдельные WS-сигналы;
    · свои собственные — защита от «вижу непрочитанное по своей же реплике» структурная, а не
      через порядок операций.
    """
    if not deal_ids:
        return {}
    mine = case((Deal.giver_id == user_id, Deal.giver_read_up_to), else_=Deal.receiver_read_up_to)
    stmt = (
        select(
            ChatMessage.deal_id,
            func.count()
            .filter(
                ChatMessage.sender_id.is_not(None),
                ChatMessage.sender_id != user_id,
                ChatMessage.id > mine,
            )
            .label("unread"),
            func.max(ChatMessage.created_at).label("last_at"),
        )
        .join(Deal, Deal.id == ChatMessage.deal_id)
        .where(ChatMessage.deal_id.in_(deal_ids))
        .group_by(ChatMessage.deal_id)
    )
    rows = (await session.execute(stmt)).all()
    return {deal_id: (int(unread or 0), last_at) for deal_id, unread, last_at in rows}


@dataclass(frozen=True)
class ChatReadMoved:
    """Знак прочтения сдвинулся (D-174): кому сказать и до какого сообщения."""

    partner_id: int
    read_up_to: int
    # Галки видны только там, где виден сам партнёр (`_PARTNER_VISIBLE_STATUSES`): в отменённой
    # сделке отметку не показываем — legal-гейт, тот же принцип, что у профиля (D-40).
    partner_visible: bool


async def mark_chat_read(
    session: AsyncSession, *, user_id: int, deal_id: int, up_to: int | None = None
) -> ChatReadMoved | None:
    """Сдвинуть мой водяной знак до последнего сообщения сделки. Идемпотентно (Notes #10).

    Возвращает, куда сдвинулся знак, или None, если сдвигать было некуда — тогда и событие
    `deal:read` слать незачем.

    `up_to` (D-174) — id последнего сообщения, которое клиент реально ОТРИСОВАЛ. Пока знак служил
    только счётчику непрочитанного, гонка «сообщение прилетело между загрузкой истории и этим
    вызовом» была безвредной: оно становилось прочитанным, а WS всё равно рисовал его живьём.
    С галками это видимое собеседнику утверждение «прочитала», и оно обязано быть правдой (гейт
    BA). Поэтому знак встаёт на последнее сообщение НЕ НОВЕЕ `up_to`. Без `up_to` (старые
    клиенты до OTA) — прежнее поведение, до последнего сообщения сделки.

    `GREATEST` + `col < newest` — вместо лока: повторный или гоняющийся вызов не может откатить
    знак назад, а значит счётчик не уходит в минус и не залипает, и сдвиг виден ровно одному из
    гоняющихся вызовов. Денежной мутации тут нет, конверт уровня леджера не нужен.
    """
    deal = await session.get(Deal, deal_id)
    if deal is None or user_id not in (deal.giver_id, deal.receiver_id):
        raise AppError("deal_not_found", "Сделка не найдена.", 404)
    newest_q = select(func.coalesce(func.max(ChatMessage.id), 0)).where(
        ChatMessage.deal_id == deal_id
    )
    if up_to is not None:
        newest_q = newest_q.where(ChatMessage.id <= up_to)
    newest = newest_q.scalar_subquery()
    is_giver = user_id == deal.giver_id
    col = Deal.giver_read_up_to if is_giver else Deal.receiver_read_up_to
    moved = await session.scalar(
        update(Deal)
        .where(Deal.id == deal_id, col < newest)
        .values({col: func.greatest(col, newest)})
        .returning(col)
    )
    if moved is None:
        return None
    return ChatReadMoved(
        partner_id=deal.receiver_id if is_giver else deal.giver_id,
        read_up_to=int(moved),
        partner_visible=deal.status in _PARTNER_VISIBLE_STATUSES,
    )


def partner_read_up_to(deal: Deal, *, user_id: int) -> int:
    """D-174: до какого сообщения чат прочитал ВТОРОЙ участник — для галок у моих сообщений.

    0 там, где партнёр не виден (`_PARTNER_VISIBLE_STATUSES`): в отменённой сделке галок нет.
    Знак — только наблюдательный: ни таймеры, ни рейтинг его не читают (models/deal.py)."""
    if deal.status not in _PARTNER_VISIBLE_STATUSES:
        return 0
    return deal.receiver_read_up_to if user_id == deal.giver_id else deal.giver_read_up_to


@dataclass(frozen=True)
class IncomingRequestRow:
    """One pending request on my item, with the requester's trust-profile + the accept-window
    countdown source. Named fields (not a positional tuple) since the row now carries 8 values."""

    deal_id: int
    item_id: int
    item_title: str
    created_at: datetime
    requester_id: int
    requester_name: str | None
    requester_avatar: str | None
    requester_rating: float
    requester_deal_count: int


async def is_item_deal_party(session: AsyncSession, *, item_id: int, user_id: int) -> bool:
    """B-87: `user_id` — сторона (giver или receiver) живой либо завершённой сделки по этой вещи.

    Право читать карточку вещи даёт СДЕЛКА, а не интерес к вещи. Предикат специально совпадает
    с `uq_deal_live_item` (partial unique по `item_id WHERE status <> 'CANCELLED'`): у вещи есть
    ровно ОДИН такой слот, поэтому это поиск по уникальному частичному индексу, а не скан.

    Почему `<> CANCELLED`, а не «был участником когда-нибудь»: отменённая сделка не должна давать
    бессрочный доступ к чужой не-ACTIVE вещи — иначе достаточно один раз попросить и отменить,
    чтобы навсегда получить окно в её карточку. И почему НЕ лайк/избранное: свайп вправо ничего
    не резервирует (D-18) и ничего не обещает — это закладка, а не участие.
    """
    found = await session.scalar(
        select(Deal.id)
        .where(
            Deal.item_id == item_id,
            Deal.status != DealStatus.CANCELLED,
            or_(Deal.giver_id == user_id, Deal.receiver_id == user_id),
        )
        .limit(1)
    )
    return found is not None


# Deal statuses where the counterparty profile is exposed (D-40): post-accept, where a real
# meetup is being coordinated or happened. NOT REQUESTED (pre-accept; giver uses IncomingRequester)
# and NOT CANCELLED (no meetup occurred → legal-minimization: close the profile).
_PARTNER_VISIBLE_STATUSES = (
    DealStatus.AGREED,
    DealStatus.GIVER_CONFIRMED,
    DealStatus.DISPUTED,
    DealStatus.COMPLETED,
)


@dataclass(frozen=True)
class PartnerView:
    """The other participant's public profile fields (avatar still a storage key — presigned in the
    router). Mirrors schemas.deal.CounterpartyProfile; strict whitelist, never the raw User."""

    id: int
    name: str | None
    name_cases: dict[str, str] | None  # D-48: {dative, genitive, instrumental} or None
    avatar_key: str | None
    rating: float
    deal_count: int
    is_seed: bool  # D-86: сервисный профиль платформы
    is_deleted: bool


async def get_partner(session: AsyncSession, *, user_id: int, deal_id: int) -> PartnerView:
    """The counterparty's public profile for a deal I'm in (D-40). 404 if the deal doesn't exist,
    I'm not a participant (anti-enumeration), or the status doesn't expose it (REQUESTED/CANCELLED).
    Soft-deleted partner → name/avatar null + is_deleted (D-33). Strict field whitelist."""
    deal = await session.get(Deal, deal_id)
    if deal is None or user_id not in (deal.giver_id, deal.receiver_id):
        raise AppError("not_found", "Сделка не найдена.", 404)
    if deal.status not in _PARTNER_VISIBLE_STATUSES:
        raise AppError("partner_unavailable", "Профиль участника пока недоступен.", 404)
    other_id = deal.receiver_id if user_id == deal.giver_id else deal.giver_id
    other = await session.get(User, other_id)
    if other is None:
        raise AppError("not_found", "Участник не найден.", 404)
    deleted = other.deleted_at is not None
    deal_count = await rating_service.count_completed_deals(session, user_id=other_id)
    return PartnerView(
        id=other.id,
        # Defensive: a soft-deleted account already nulls name/avatar (D-33); never surface them.
        name=None if deleted else other.name,
        name_cases=None if deleted else other.name_cases,  # D-48
        avatar_key=None if deleted else other.avatar_url,
        rating=other.rating,
        deal_count=deal_count,
        is_seed=other.is_seed,  # D-86: и удалённый, и живой сервисный профиль помечены одинаково
        is_deleted=deleted,
    )


async def list_incoming_requests(
    session: AsyncSession, *, giver_id: int
) -> list[IncomingRequestRow]:
    """Pending «Хочу забрать» on MY items (A, B-16): REQUESTED deals where I'm the giver, with the
    item title, the deal's created_at (accept-window countdown, D-39) and the requester's
    trust-profile incl. their COMPLETED-deal count (D-13), newest-first. Lets the giver pick up
    requests that arrived while offline — the deal:requested WS event is live-only (push, D-10)."""
    stmt = (
        select(
            Deal.id.label("deal_id"),
            Deal.item_id.label("item_id"),
            Deal.created_at.label("created_at"),
            Item.title.label("title"),
            User.id.label("req_id"),
            User.name.label("req_name"),
            User.avatar_url.label("req_avatar"),
            User.rating.label("req_rating"),
        )
        .join(Item, Item.id == Deal.item_id)
        .join(User, User.id == Deal.receiver_id)
        .where(Deal.giver_id == giver_id, Deal.status == DealStatus.REQUESTED)
        .order_by(Deal.id.desc())
    )
    rows = (await session.execute(stmt)).all()
    # Per-row count: a tiny extra query each, but the incoming list is small (my open requests).
    out: list[IncomingRequestRow] = []
    for r in rows:
        n = await rating_service.count_completed_deals(session, user_id=r.req_id)
        out.append(
            IncomingRequestRow(
                deal_id=r.deal_id,
                item_id=r.item_id,
                item_title=r.title,
                created_at=r.created_at,
                requester_id=r.req_id,
                requester_name=r.req_name,
                requester_avatar=r.req_avatar,
                requester_rating=r.req_rating,
                requester_deal_count=n,
            )
        )
    return out


# --- Sprint 6: user-cancel, cascade-delete, timeout sweeps, reminders -------------------
# System chat messages (sender_id NULL) — neutral register, docs/ux/sprint-6-microcopy.md.
#
# ⚠️ БЕЗ ИМЁН. «Маша» и «Лена» — UX-персоны из docs/ux (см. chat_service: «первый экран, который
# видят Маша и Лена»), и они утекли прямо в живую переписку: в сделке между двумя реальными
# людьми в чате появлялась третья, посторонняя (owner 2026-08-01).
#
# Подставлять сюда НАСТОЯЩЕЕ имя тоже нельзя. Текст сообщения хранится в chat_messages, а
# delete_account чат сознательно оставляет как аудит: имя, вписанное в текст, переживёт удаление
# аккаунта в месте, которое удаление не чистит. Роль вместо имени решает обе задачи сразу.
_MSG_T6 = "Вещь засчитана как полученная: передачу подтвердили, а время на ответное истекло."
# Без длинного тире (запрет в строках приложения; impeccable 2026-10-01). Пилюля в чате с
# 01.10 — единственное место, где назван исход отмены (полоса и футер его больше не повторяют).
_MSG_CANCEL_GIVER = "Вещь больше не отдают, сделка отменена. Баллы вернулись."
_MSG_CANCEL_RECEIVER_AGREED = "Сделка отменена."
_MSG_CANCEL_RECEIVER_CONFIRMED = "Получение отменено, сделка отменена."
# D-103. Отдельный текст, а не переиспользованный _MSG_CANCEL_GIVER, и это НЕ косметика
# (UX-гейт 2026-08-18). «Вещь больше не отдают» читается как решение хозяйки — при снятии
# модератором это прямая ложь про человека, который ничего не решал: получательница списывает
# срыв на ненадёжность хозяйки и в следующий раз обходит её стороной. Рейтинг мы амнистируем
# в базе, но починить впечатление может только текст.
#
# Причину снятия сюда НЕ подставляем ни при каких условиях (legal-гейт 2026-08-18): свободный
# текст модератора адресован хозяйке, а чат читают двое.
_MSG_CANCEL_TAKEDOWN = (
    "Сделка отменена: вещь сняли с публикации по решению модерации. "
    "Баллы вернулись, рейтинг не пострадал."
)

# Код, который уезжает в `moderation_meta.reason_code` и по которому мобилка ветвит карточку.
# Строкой, а не членом `RejectionReason`: у того enum'а есть парный словарь REASON_TEXT с
# заранее написанным текстом, а здесь текст пишет человек — новый член только притворялся бы,
# что у него есть готовая формулировка, и однажды сломал бы `REASON_TEXT[reason]` по KeyError.
_TAKEDOWN_REASON_CODE = "moderator_takedown"


@dataclass(frozen=True)
class ReminderDue:
    deal_id: int
    receiver_id: int
    giver_id: int
    item_title: str
    timepoint: int


@dataclass(frozen=True)
class AgreedReminderDue:
    """Напоминание по AGREED-сделке, где встреча ещё не случилась (owner 2026-08-03).

    Раньше за все 72 часа до авто-отмены человека не окликали НИ РАЗУ: `due_reminders` брала
    только GIVER_CONFIRMED. С D-141 авто-отмены AGREED нет вовсе — сделку закрывает только
    «Отменить» одной из сторон — и напоминание стало единственным, что не даёт паре молча
    держать вещь вне ленты неделями.

    Уходит ОБЕИМ сторонам, но тексты у них разные: хозяйке говорим то, что правда её касается
    (вещь не видна другим), получательнице — что холд её баллов висит, пока она не решит."""

    deal_id: int
    receiver_id: int
    giver_id: int
    item_title: str
    timepoint: int
    #: D-142: сутки жизни сделки, если напоминание уже в СУТОЧНОЙ фазе; `None` — часовая лестница.
    #: Тексты у фаз разные: часовая ещё уговаривает договориться, суточная говорит правду —
    #: сделка сама не закроется, и висит она до чьей-то кнопки.
    day: int | None = None


async def _has_free_cancel(session: AsyncSession, user_id: int) -> bool:
    """Осталась ли у пользователя квота честных отмен в скользящем окне (owner 2026-08-03).

    Считаем УЖЕ АМНИСТИРОВАННЫЕ отмены, а не все подряд: сверхквотные отмены квоту не «добивают»,
    иначе человек, один раз перебравший лимит, не смог бы отменить по-человечески уже никогда.

    Зачем квота вообще: одним знаменателем развилку не решить. Если своя отмена не считается
    никогда — та, кто сорвала сорок сделок, держит ★5.0; если считается всегда — наказан любой,
    у кого один раз не сложилось, а это ровно то, на что жаловался владелец. Порог разделяет
    «живая жизнь» и «поведение»."""
    since = datetime.now(UTC) - timedelta(days=_settings.free_cancels_window_days)
    used = await session.scalar(
        select(func.count()).where(
            Deal.cancelled_by == user_id,
            Deal.rating_exempt.is_(True),
            Deal.cancelled_at >= since,
        )
    )
    return (used or 0) < _settings.free_cancels_quota


async def cancel(
    sm: async_sessionmaker[AsyncSession], *, user_id: int, deal_id: int
) -> DealActionView:
    """User «Отменить» (T4a AGREED any side / T4b GIVER_CONFIRMED receiver-only): RELEASE the
    receiver, item→ACTIVE, no CREDIT, D-22 penalty. Idempotent by status — a replay returns
    BEFORE apply_penalty so a double-tap never double-penalizes (D-26 M-4). bare release key."""
    async with atomic(sm) as session:
        # QS-L8 (B-65): acquire locks Item-first (matching request/accept/cascade) to remove the
        # lone lock-order inversion — cancel was Deal→Item while cascade_delete_item is Item→Deal, a
        # rare mutual deadlock. CANCELLED is terminal/monotonic, so the idempotent replay is safe to
        # short-circuit off an UNLOCKED read before touching the item; the live path locks Item then
        # Deal and re-checks status under the deal row lock.
        deal = await session.get(Deal, deal_id)
        if deal is None or user_id not in (deal.giver_id, deal.receiver_id):
            raise AppError("not_found", "Сделка не найдена.", 404)
        if deal.status == DealStatus.CANCELLED:
            return _view(deal)  # idempotent — terminal, safe without the lock
        item = await session.get(Item, deal.item_id, with_for_update=True)
        if item is None or item.price_points is None:
            raise AppError("not_found", "Вещь не найдена.", 404)
        await session.refresh(deal, with_for_update=True)  # now lock the deal row + re-read
        # INVARIANT (D-26 M-4): this CANCELLED short-circuit MUST stay above apply_penalty —
        # apply_penalty is not idempotency-keyed, so a retry/double-tap that reaches it twice
        # would double-penalize. The status-guard (under the row-lock) is the single defense.
        if deal.status == DealStatus.CANCELLED:  # type: ignore[comparison-overlap]  # refresh() reloaded it
            # ignore[unreachable]: см. выше — `refresh()` перечитал строку, сужение mypy неверно.
            return _view(deal)  # type: ignore[unreachable]  # concurrent cancel won → idempotent
        if deal.status == DealStatus.GIVER_CONFIRMED and user_id == deal.giver_id:
            raise AppError("giver_cannot_cancel", "После «Я отдала» отменить нельзя.", 422)
        if deal.status not in (DealStatus.AGREED, DealStatus.GIVER_CONFIRMED):
            raise AppError("deal_not_cancelable", "Сейчас сделку отменить нельзя.", 409)
        prev = deal.status
        await apply_ledger_entry(
            session,
            user_id=deal.receiver_id,
            tx_type=PointsTxType.RELEASE,
            amount=item.price_points,
            idempotency_key=f"release:deal:{deal.id}",
            related_item_id=deal.item_id,
            related_deal_id=deal.id,
        )
        deal.status = DealStatus.CANCELLED
        item.status = ItemStatus.ACTIVE
        deal.cancelled_by = user_id
        pre_meet = prev == DealStatus.AGREED
        deal.cancel_reason = (
            DealCancelReason.USER_CANCEL_PRE_MEET
            if pre_meet
            else DealCancelReason.USER_CANCEL_POST_CONFIRM
        )
        # Квота честных отмен (owner 2026-08-03) действует ТОЛЬКО до «Я отдала»: после того как
        # одна сторона физически отдала вещь, амнистии нет ни у кого. Решение замораживается в
        # строке — иначе рейтинг человека менялся бы задним числом от его будущих поступков.
        deal.rating_exempt = pre_meet and await _has_free_cancel(session, user_id)
        analytics.emit(  # D-60: телеметрия отвала между accepted и completed
            session,
            "deal_cancelled",
            item_id=deal.item_id,
            deal_id=deal.id,
            props={
                "by": "giver" if user_id == deal.giver_id else "receiver",
                "reason": deal.cancel_reason.value,
                "exempt": deal.rating_exempt,
            },
            actor=user_id,
        )
        if user_id == deal.giver_id:
            if not deal.rating_exempt:
                await rating_service.apply_penalty(
                    session,
                    user_id=deal.giver_id,
                    amount=_settings.giver_cancel_penalty,
                    recompute_now=False,
                )
            chat_service.add_system_message(session, deal.id, _MSG_CANCEL_GIVER)
        else:
            if not deal.rating_exempt:
                await rating_service.apply_penalty(
                    session,
                    user_id=deal.receiver_id,
                    amount=_settings.receiver_cancel_penalty,
                    recompute_now=False,
                )
            msg = (
                _MSG_CANCEL_RECEIVER_CONFIRMED
                if prev == DealStatus.GIVER_CONFIRMED
                else _MSG_CANCEL_RECEIVER_AGREED
            )
            chat_service.add_system_message(session, deal.id, msg)
        # Пересчёт ОБЕИМ: сделка уходит из знаменателя контрагента всегда (он её не отменял), а из
        # знаменателя отменившего — если хватило квоты. Раньше здесь пересчитывался только тот,
        # кто нажал, потому что чужая отмена рейтинг второй стороны не двигала.
        await _recompute_ratings(session, deal.giver_id, deal.receiver_id)
        favoriters = tuple(
            await session.scalars(select(Favorite.user_id).where(Favorite.item_id == deal.item_id))
        )
        await session.flush()
        return _view(deal, favoriter_ids=favoriters)


async def cascade_delete_item(
    sm: async_sessionmaker[AsyncSession], *, owner_id: int, item_id: int
) -> tuple[tuple[int, ...], tuple[int, ...]]:
    """Owner withdraws their item (D-23; single executor — D-26). A DISPUTED live deal blocks
    (423). Otherwise auto-cancel REQUESTED (no journal) + AGREED/GIVER_CONFIRMED (RELEASE, NO
    penalty — not the receiver's fault) и вещь переводится в WITHDRAWN.

    Раньше здесь стоял `session.delete(item)`, и Deal + chat улетали по каскадному FK. Это
    молча ломало метрику №1: 72ч-ликвидность считается как `count(*) FROM items WHERE
    activated_at IS NOT NULL`, поэтому снятая вещь исчезала из ЗНАМЕНАТЕЛЯ — каждый
    развалившийся кейс, закрытый снятием, улучшал график вместо того, чтобы его ухудшать.
    Теперь строки живут, а сделки закрываются штатно, как обычная отмена.

    Строки `Favorite` сносим явно: раньше их уносил тот же FK, и сохранившаяся ссылка на снятую
    вещь показала бы человеку «Эту вещь уже отдали» — прямую ложь.

    Возвращает (получатели живых сделок, те, у кого вещь была в избранном) — обоим нужен свой
    сигнал в сокет."""
    async with atomic(sm) as session:
        item = await session.get(Item, item_id, with_for_update=True)
        if item is None or item.owner_id != owner_id:
            raise AppError("not_found", "Вещь не найдена.", 404)
        if item.status == ItemStatus.WITHDRAWN:  # идемпотентность: повтор не пишет второй RELEASE
            return (), ()
        if item.status == ItemStatus.HANDED_OVER:
            # Снятие уже ОТДАННОЙ вещи корёжит метрику №1 с другого конца: activated_at остаётся
            # (вещь в знаменателе), а статус перестаёт быть HANDED_OVER — и она выпадает из
            # ЧИСЛИТЕЛЯ. То есть успешная передача задним числом превращается в провал. Раньше
            # это не стреляло только потому, что строка удалялась физически и уходила из обоих.
            raise AppError("item_handed_over", "Эту вещь уже забрали — её нельзя убрать.", 409)
        live = list(
            await session.scalars(
                select(Deal)
                .where(Deal.item_id == item_id, Deal.status.in_(_LIVE))
                .with_for_update()
            )
        )
        if any(d.status == DealStatus.DISPUTED for d in live):
            raise AppError("item_locked", "Вещь участвует в споре — сначала заверши его.", 423)
        affected: list[int] = []
        for d in live:
            if d.status in (DealStatus.AGREED, DealStatus.GIVER_CONFIRMED) and item.price_points:
                await apply_ledger_entry(
                    session,
                    user_id=d.receiver_id,
                    tx_type=PointsTxType.RELEASE,
                    amount=item.price_points,
                    idempotency_key=f"release:deal:{d.id}:cascade",
                    related_item_id=item_id,
                    related_deal_id=d.id,
                )
            # Закрываем сделку ЯВНО и через ORM-объект: раньше её уносил FK, а теперь без этого
            # она осталась бы «живой» — и через 72 часа таймаут-свипы дописали бы второй RELEASE
            # (ключ `:timeout` не совпадает с `:cascade`, дедуп не спасёт) или CREDIT за
            # неотданную вещь. Через ORM — чтобы сработал before_flush и проставил cancelled_at
            # (якорь ретеншна чатов); на Core-UPDATE листенер не срабатывает.
            d.status = DealStatus.CANCELLED
            d.cancelled_by = owner_id
            d.cancel_reason = DealCancelReason.OWNER_WITHDREW
            # Снятие вещи расходует квоту честных отмен хозяйки наравне с «Отменить»: иначе
            # «убрать вещь» осталось бы бесплатным обходом любого ограничения в один тап.
            d.rating_exempt = await _has_free_cancel(session, owner_id)
            chat_service.add_system_message(session, d.id, _MSG_CANCEL_GIVER)
            analytics.emit(  # D-60: единственный терминальный путь, который раньше был невидим
                session,
                "deal_cancelled",
                item_id=item_id,
                deal_id=d.id,
                props={
                    "by": "item_withdrawn",
                    "reason": DealCancelReason.OWNER_WITHDREW.value,
                    "exempt": d.rating_exempt,
                },
                actor=owner_id,  # D-183: отменила снятием вещи хозяйка
            )
            affected.append(d.receiver_id)
        favoriters = tuple(
            await session.scalars(select(Favorite.user_id).where(Favorite.item_id == item_id))
        )
        await session.execute(delete(Favorite).where(Favorite.item_id == item_id))
        was_active = item.activated_at is not None
        from_status = item.status.value
        item.status = ItemStatus.WITHDRAWN
        analytics.emit(
            session,
            "item_withdrawn",
            item_id=item_id,
            props={
                "from_status": from_status,
                "cancelled_deals": len(live),
                "had_activation": was_active,
            },
            actor=owner_id,
        )
        for receiver_id in affected:
            await _recompute_ratings(session, owner_id, receiver_id)
        await session.flush()
        return tuple(affected), favoriters


@dataclass(frozen=True)
class TakedownResult:
    """Итог снятия вещи модератором — всё, что роутеру нужно разослать и показать."""

    owner_id: int
    receivers: tuple[int, ...]
    favoriters: tuple[int, ...]
    released_points: int
    cancelled_deals: int
    from_status: str


async def moderator_takedown_item(
    sm: async_sessionmaker[AsyncSession],
    *,
    item_id: int,
    moderator_id: int,
    reason_code: str,
    reason_text: str,
    moderator_label: str | None = None,
    moderator_ip: str | None = None,
) -> TakedownResult:
    """D-103: модератор снимает вещь, УЖЕ ОПУБЛИКОВАННУЮ в ленте, с причиной, которую увидит
    хозяйка. Терминал — REJECTED (а не WITHDRAWN): у REJECTED уже есть весь пользовательский
    аппарат — поле причины на карточке, WS `item:moderated`, ретеншн-якорь; WITHDRAWN же
    означает «хозяйка убрала сама» и не показывает причину вообще.

    Каскад дословно повторяет `cascade_delete_item` и по той же причине: вещь, ушедшая из
    оборота с живой сделкой, обязана вернуть холд получательнице В ТОЙ ЖЕ транзакции. Отличий
    от снятия хозяйкой ровно три, и все три — про то, что инициатор здесь НЕ участник сделки:

    * `cancel_reason = MODERATOR_TAKEDOWN` + `cancelled_by = None` — квоту честных отмен
      takedown не расходует никому. Амнистию рейтинга даёт отдельная ветка в
      `rating_service._rating_value`: общий предикат читает `cancelled_by IS NULL` как
      молчание и оштрафовал бы ОБЕИХ за административное решение.
    * свой текст в чат (`_MSG_CANCEL_TAKEDOWN`) — generic перекладывает вину на хозяйку.
    * своё событие аналитики. `item_moderated:rejected` сюда не годится: воронка модерации
      считает стадии как COUNT(DISTINCT item_id), а снятая вещь уже дала `:active` — она
      попала бы разом в «прошло модерацию» и в «отклонено».

    Ключ идемпотентности RELEASE — `:takedown`, отдельный от `:cascade` и `:timeout`.
    Повторный вызов на уже снятой вещи — no-op: второй RELEASE по тому же ключу не пройдёт
    дедуп, но и лишних отмен/сообщений в чат мы не пишем.
    """
    async with atomic(sm) as session:
        item = await session.get(Item, item_id, with_for_update=True)
        if item is None:
            raise AppError("not_found", "Вещь не найдена.", 404)
        if item.status == ItemStatus.HANDED_OVER:
            # Та же логика, что в cascade_delete_item: activated_at остаётся, а статус перестаёт
            # быть HANDED_OVER — успешная передача задним числом превратилась бы в провал
            # 72ч-метрики. Разбор уже состоявшейся передачи — это спор (D-59), не снятие.
            raise AppError("item_handed_over", "Вещь уже передана — снять её нельзя.", 409)
        # СПИСОК РАЗРЕШЁННЫХ, а не запрещённых. С перечислением запретов сюда проскакивали
        # PENDING (вещь ещё на автомодерации — её судьбу решает `_apply_verdict`, и takedown
        # затёр бы вердикт на полпути), NEEDS_REVIEW (у него своя очередь с approve/reject) и
        # CHARITY_PENDING (вещь уже обещана в благотворительность и из ленты вышла). Запрет
        # легко забыть дописать при новом статусе, разрешение — нет.
        if item.status not in LIVE_ITEM_STATUSES:
            raise AppError("item_not_live", "Вещь не опубликована в ленте — снимать нечего.", 422)
        live = list(
            await session.scalars(
                select(Deal)
                .where(Deal.item_id == item_id, Deal.status.in_(_LIVE))
                .with_for_update()
            )
        )
        if any(d.status == DealStatus.DISPUTED for d in live):
            raise AppError("item_locked", "По вещи идёт спор — сначала заверши его.", 423)

        released = 0
        affected: list[int] = []
        for d in live:
            if d.status in (DealStatus.AGREED, DealStatus.GIVER_CONFIRMED) and item.price_points:
                await apply_ledger_entry(
                    session,
                    user_id=d.receiver_id,
                    tx_type=PointsTxType.RELEASE,
                    amount=item.price_points,
                    idempotency_key=f"release:deal:{d.id}:takedown",
                    related_item_id=item_id,
                    related_deal_id=d.id,
                )
                released += item.price_points
            # Через ORM-объект, а не Core-UPDATE: иначе не сработает before_flush и не
            # проставится cancelled_at — якорь ретеншна чатов.
            d.status = DealStatus.CANCELLED
            d.cancelled_by = None  # снял не участник сделки; см. докстринг выше
            d.cancel_reason = DealCancelReason.MODERATOR_TAKEDOWN
            d.rating_exempt = True
            chat_service.add_system_message(session, d.id, _MSG_CANCEL_TAKEDOWN)
            analytics.emit(
                session,
                "deal_cancelled",
                item_id=item_id,
                deal_id=d.id,
                props={
                    "by": "moderator_takedown",
                    "reason": DealCancelReason.MODERATOR_TAKEDOWN.value,
                    "exempt": True,
                },
            )
            affected.append(d.receiver_id)

        favoriters = tuple(
            await session.scalars(select(Favorite.user_id).where(Favorite.item_id == item_id))
        )
        await session.execute(delete(Favorite).where(Favorite.item_id == item_id))

        from_status = item.status.value
        item.status = ItemStatus.REJECTED
        item.rejected_reason = reason_text
        # Текст и код лежат РАЗДЕЛЬНО (legal-гейт): код — провалидированная категория для
        # аналитики и разбора, текст — то, что человек прочитает. Склеенные в одну строку они
        # перестают быть и тем, и другим.
        item.moderation_meta = {
            **(item.moderation_meta or {}),
            "reason_code": _TAKEDOWN_REASON_CODE,
            "manual_takedown": True,
            "takedown_reason": reason_code,
            "takedown_from_status": from_status,
            "moderator_id": moderator_id,
            # Вход в CRM — общий пароль (D-50), поэтому moderator_id у всех один. Ярлык не
            # заменяет аутентификацию, но даёт хоть какую-то атрибуцию «кто именно написал».
            "moderator_label": moderator_label,
        }
        # D-113: снятие чужой вещи с публикации. `reason_code` — код из закрытого списка, НЕ
        # свободный текст: сюда, как и в аналитику строкой ниже, произвольная причина не идёт,
        # чтобы журнал со сроком 3 года не стал второй копией ПД поверх окон ретеншна.
        audit_service.record(
            session,
            AdminAuditAction.ITEM_TAKEDOWN,
            moderator_id=moderator_id,
            moderator_ip=moderator_ip,
            target_type="item",
            target_id=item_id,
            reason=f"code:{reason_code} from:{from_status}",
            amount=len(live),
        )
        analytics.emit(
            session,
            "item_taken_down",
            item_id=item_id,
            props={
                # Свободный текст причины в аналитику НЕ пишем (legal-гейт): в него может
                # попасть что угодно, включая ПД третьих лиц, а props живут отдельным сроком.
                "reason_code": reason_code,
                "from_status": from_status,
                "cancelled_deals": len(live),
                "released_points": released,
            },
        )
        owner_id = item.owner_id
        for receiver_id in affected:
            await _recompute_ratings(session, owner_id, receiver_id)
        await session.flush()
        return TakedownResult(
            owner_id=owner_id,
            receivers=tuple(affected),
            favoriters=favoriters,
            released_points=released,
            cancelled_deals=len(live),
            from_status=from_status,
        )


async def moderator_restore_item(
    sm: async_sessionmaker[AsyncSession], *, item_id: int, moderator_id: int
) -> int:
    """D-103: вернуть в ленту вещь, снятую по ошибке (или после удовлетворённого обжалования).

    Дверь назад обязана существовать. Resubmit после takedown запрещён — иначе один тап
    отправлял бы вещь на АВТО-модерацию, которая её уже одобряла, и решение живого человека
    перезаписывалось бы машиной. Но запрет без обратного хода превращает ошибку модератора в
    приговор, поэтому отмена решения живёт здесь.

    Восстанавливаем ТОЛЬКО вещи со следом takedown в мете. Обычный реджект (авто- или ручной из
    очереди) сюда не пускаем: у такой вещи может не быть ни `condition`, ни `price_points` —
    в ленте она оказалась бы с ценой NULL, а это ломает и свайп, и холд.

    Фото могли уже сгореть: `terminal_at` запускает ретеншн-часы, и на 7-й день `purge_item_photos`
    чистит объекты в S3. Восстанавливать вещь без единого кадра нельзя — она уйдёт в ленту
    пустой карточкой, поэтому это отдельная понятная ошибка, а не молчаливый успех.

    Сделки НЕ воскрешаем: они закрыты, холды возвращены, чат получил своё сообщение. Вещь
    возвращается свободной, и договариваться по ней надо заново.
    """
    async with atomic(sm) as session:
        item = await session.get(Item, item_id, with_for_update=True)
        if item is None:
            raise AppError("not_found", "Вещь не найдена.", 404)
        if not (item.moderation_meta or {}).get("manual_takedown"):
            raise AppError("not_taken_down", "Эту вещь не снимал модератор.", 422)
        if item.status != ItemStatus.REJECTED:
            raise AppError("item_not_taken_down", "Вещь уже не в снятом состоянии.", 422)
        if item.price_points is None:
            raise AppError("item_unpriced", "У вещи нет цены — вернуть её в ленту нельзя.", 422)
        # B-85: хозяйка удалила аккаунт после снятия вещи. `delete_account` её вещи закрывает, но
        # REJECTED-снятую не трогает (она уже терминальна) — и этот путь вернул бы её в ленту БЕЗ
        # хозяйки. Заявку по такой вещи принять некому: вход удалённому закрыт (403 в `deps`), так
        # что заявка досидела бы до T1c-таймаута, всё это время держа резерв цены у заявителя
        # (D-97). Единственный живой путь появления ACTIVE-вещи без владельца — закрываем здесь.
        owner = await session.get(User, item.owner_id)
        if owner is None or owner.deleted_at is not None:
            raise AppError(
                "owner_deleted", "Хозяйка удалила аккаунт — вернуть вещь в ленту нельзя.", 422
            )
        if not item.photos:
            raise AppError(
                "photos_purged",
                "Фото вещи уже удалены по сроку хранения — её придётся загрузить заново.",
                409,
            )
        item.status = ItemStatus.ACTIVE
        item.rejected_reason = None
        # M5 (аудит ленты 2026-09-25): модератор вернул вещь сам — толпа «мимо» считается с нуля,
        # как при ручном одобрении из очереди (иначе автоскрытие снимало бы её снова).
        feed_ranking.reset_crowd(item, datetime.now(UTC))
        meta = {**(item.moderation_meta or {})}
        meta.pop("reason_code", None)  # иначе карточка снова ветвится как «снята»
        meta["manual_takedown"] = False
        meta["takedown_restored_by"] = moderator_id
        item.moderation_meta = meta
        analytics.emit(session, "item_takedown_restored", item_id=item_id)
        owner_id = item.owner_id
        await session.flush()
        return owner_id


async def _timeout_request(
    sm: async_sessionmaker[AsyncSession], deal_id: int, cutoff: datetime
) -> DealActionView | None:
    """T1c: REQUESTED past the accept window → CANCELLED, item→ACTIVE. No journal, no penalty.

    Локи — Item-first (см. «ПОРЯДОК ЛОКОВ» в шапке модуля): лок вещи здесь был НЕЯВНЫМ, через
    запись `item.status = ACTIVE` при флаше (ревью правок 2026-08-20, M-1)."""
    async with atomic(sm) as session:
        deal = await session.get(Deal, deal_id)  # unlocked: нужен только item_id
        if deal is None:
            return None
        item = await session.get(Item, deal.item_id, with_for_update=True)  # Item-first
        await session.refresh(deal, with_for_update=True)  # затем сделка + перечитать под локом
        if deal.status != DealStatus.REQUESTED or deal.created_at >= cutoff:
            return None  # raced or not actually expired (TOCTOU re-check under lock)
        deal.status = DealStatus.CANCELLED
        deal.cancel_reason = DealCancelReason.REQUEST_TIMEOUT
        analytics.emit(  # D-60; reason в props — единая форма REQUESTED-терминалов (BA-гейт D-97)
            session,
            "deal_cancelled",
            item_id=deal.item_id,
            deal_id=deal.id,
            props={"by": "request_timeout", "reason": deal.cancel_reason.value},
        )
        if item is not None and item.status == ItemStatus.PENDING_ACCEPTANCE:
            item.status = ItemStatus.ACTIVE
        favoriters = tuple(
            await session.scalars(select(Favorite.user_id).where(Favorite.item_id == deal.item_id))
        )
        await session.flush()
        return _view(deal, favoriter_ids=favoriters)


async def _timeout_giver_confirmed(
    sm: async_sessionmaker[AsyncSession], deal_id: int, cutoff: datetime
) -> DealActionView | None:
    """T6 auto-settle: GIVER_CONFIRMED idle 72h → COMPLETED in the giver's favour (CREDIT, item
    HANDED_OVER, receiver neutral). Frozen if disputed (re-checked under the row-lock, B-1).

    Локи — Item-first (см. «ПОРЯДОК ЛОКОВ» в шапке модуля)."""
    async with atomic(sm) as session:
        deal = await session.get(Deal, deal_id)  # unlocked: нужен только item_id
        if deal is None:
            return None
        item = await session.get(Item, deal.item_id, with_for_update=True)  # Item-first
        await session.refresh(deal, with_for_update=True)  # затем сделка + перечитать под локом
        if deal.status != DealStatus.GIVER_CONFIRMED or deal.disputed_at is not None:
            return None
        if deal.giver_confirmed_at is None or deal.giver_confirmed_at >= cutoff:
            return None
        if item is None or item.price_points is None:
            return None
        if item.status in ITEM_OUT_OF_CIRCULATION:
            # Без этой защиты T6 через 72 часа записал бы CREDIT отдающей и поставил выведенной
            # вещи HANDED_OVER — то есть загнал бы её в ЧИСЛИТЕЛЬ 72ч-ликвидности. Точная
            # инверсия того, ради чего заводились и WITHDRAWN, и takedown (D-103).
            return None
        await _settle_to_giver(
            session,
            deal,
            item,
            item.price_points,
            mark_receiver_confirmed=True,
            settled_by=DealSettledBy.AUTO,
        )
        chat_service.add_system_message(session, deal.id, _MSG_T6)
        await session.flush()
        return _view(deal, credit=item.price_points)  # #13: +N on the T6 auto-settle payload


async def sweep_request_timeouts(
    sm: async_sessionmaker[AsyncSession], *, hours: int
) -> list[DealActionView]:
    cutoff = datetime.now(UTC) - timedelta(hours=hours)
    async with sm() as session:
        ids = list(
            await session.scalars(
                select(Deal.id).where(Deal.status == DealStatus.REQUESTED, Deal.created_at < cutoff)
            )
        )
    return [v for did in ids if (v := await _timeout_request(sm, did, cutoff)) is not None]


async def sweep_giver_confirmed_timeouts(
    sm: async_sessionmaker[AsyncSession], *, hours: int
) -> list[DealActionView]:
    cutoff = datetime.now(UTC) - timedelta(hours=hours)
    async with sm() as session:
        ids = list(
            await session.scalars(
                select(Deal.id).where(
                    Deal.status == DealStatus.GIVER_CONFIRMED,
                    Deal.disputed_at.is_(None),
                    Deal.giver_confirmed_at < cutoff,
                )
            )
        )
    return [v for did in ids if (v := await _timeout_giver_confirmed(sm, did, cutoff)) is not None]


@dataclass(frozen=True)
class RequestExpiryDue:
    """Заявка, которой остался час до сгорания (D-129 A7). Адресат — ОТДАЮЩАЯ: это она сейчас
    ничего не делает, и это её вещь вернётся в ленту, а получатель уже всё, что мог, сделал."""

    deal_id: int
    giver_id: int
    receiver_id: int
    item_title: str


def reminder_guard_key(deal_id: int, timepoint: int) -> str:
    """Ключ одноразового гарда лестницы напоминаний. Вынесен из тела `due_reminders`, потому что
    его теперь трогает и воркер: пуш, заглушённый тихими часами, обязан вернуться утром, а не
    исчезнуть навсегда вместе со сгоревшим гардом (см. `deal_timeout._defer_guard`)."""
    return f"reminder:{deal_id}:{timepoint}"


def agreed_reminder_guard_key(deal_id: int, timepoint: int) -> str:
    """То же для лестницы AGREED. Префикс `agreed:` намеренный: у той же сделки те же timepoint'ы
    встречаются в обеих лестницах, без префикса они глушили бы друг друга."""
    return f"reminder:agreed:{deal_id}:{timepoint}"


def agreed_daily_guard_key(deal_id: int, day: int) -> str:
    """Ключ суточной фазы (D-142): свой на КАЖДЫЕ сутки жизни сделки.

    Раньше вся лестница дедуплицировалась ключом с недельным сроком жизни, и это работало ровно
    потому, что сделка не могла прожить дольше 72 часов. С отменой таймаута (D-141) сделка живёт
    вечно, ключ протухал — и напоминание возвращалось само собой раз в неделю. Отдельный ключ на
    сутки делает повтор ЯВНЫМ и управляемым: одно напоминание в день, ровно как решил владелец.
    """
    return f"reminder:agreed:daily:{deal_id}:{day}"


async def due_request_expiry_warnings(
    sm: async_sessionmaker[AsyncSession],
    redis: Redis,
    *,
    timeout_hours: int,
    lead_hours: int = 1,
    ttl_sec: int = 7 * 86_400,
) -> list[RequestExpiryDue]:
    """REQUESTED-заявки, которым до автосгорания осталось меньше `lead_hours`.

    Новая ТОЧКА, а не новый механизм: крон уже ходит каждые 5 минут и уже считает возраст заявки
    ради T1c. Здесь тот же возраст читается на час раньше — чтобы у отдающей был шанс ответить,
    а не узнать постфактум, что вещь вернулась в ленту.

    Дедуп — тот же Valkey-NX, что у остальных напоминаний, с ОТДЕЛЬНЫМ префиксом
    `reminder:request_expiry:`: без него ключ столкнулся бы с лестницей `reminder:{deal_id}:{tp}`
    у той же сделки. Один раз за жизнь заявки: TTL ключа (7 дней) заведомо длиннее окна ответа.
    """
    now = datetime.now(UTC)
    warn_after = now - timedelta(hours=max(timeout_hours - lead_hours, 0))
    hard_cutoff = now - timedelta(hours=timeout_hours)
    async with sm() as session:
        rows = (
            await session.execute(
                select(Deal.id, Deal.giver_id, Deal.receiver_id, Item.title)
                .join(Item, Item.id == Deal.item_id)
                .where(
                    Deal.status == DealStatus.REQUESTED,
                    Deal.created_at < warn_after,
                    # Уже просроченные не трогаем: их в этом же прогоне закрывает T1c, и
                    # «заявка скоро сгорит» вдогонку сгоревшей — ровно та ложь, ради недопуска
                    # которой тихие часы отбрасывают, а не откладывают.
                    Deal.created_at >= hard_cutoff,
                    Item.status.not_in(ITEM_OUT_OF_CIRCULATION),
                )
            )
        ).all()
    due: list[RequestExpiryDue] = []
    for deal_id, giver_id, receiver_id, title in rows:
        if await redis.set(f"reminder:request_expiry:{deal_id}", "1", ex=ttl_sec, nx=True):
            due.append(RequestExpiryDue(deal_id, giver_id, receiver_id, title))
    return due


async def due_agreed_reminders(
    sm: async_sessionmaker[AsyncSession],
    redis: Redis,
    *,
    timepoints: list[int],
    ttl_sec: int = 7 * 86_400,
) -> list[AgreedReminderDue]:
    """Напоминания по AGREED-сделкам, где встреча ещё не состоялась. Отсчёт от `accepted_at`.

    Ключ дедупа НАМЕРЕННО с префиксом `agreed:`: обычная лестница напоминаний живёт на
    `reminder:{deal_id}:{tp}`, у той же сделки те же timepoint'ы (24/48) встречаются и там —
    без префикса напоминания глушили бы друг друга."""
    now = datetime.now(UTC)
    async with sm() as session:
        rows = (
            await session.execute(
                select(Deal.id, Deal.receiver_id, Deal.giver_id, Deal.accepted_at, Item.title)
                .join(Item, Item.id == Deal.item_id)
                .where(
                    Deal.status == DealStatus.AGREED,
                    Deal.disputed_at.is_(None),
                    Item.status.not_in(ITEM_OUT_OF_CIRCULATION),
                )
            )
        ).all()
    due: list[AgreedReminderDue] = []
    ladder_top = max(timepoints) if timepoints else 0
    for deal_id, receiver_id, giver_id, accepted_at, title in rows:
        if accepted_at is None:
            continue
        elapsed_h = (now - accepted_at).total_seconds() / 3600
        # D-142, СУТОЧНАЯ ФАЗА. Часовая лестница отрабатывает один раз, дальше — раз в сутки,
        # бессрочно (решение владельца 2026-09-09). Обе фазы не пересекаются: суточная начинается
        # с первых полных суток ПОСЛЕ верхней ступени лестницы, иначе в день перехода человек
        # получил бы два напоминания подряд.
        day = int(elapsed_h // 24)
        if elapsed_h >= ladder_top and day >= int(ladder_top // 24) + 1:
            # Срок жизни ключа — двое суток, а не неделя: у каждых суток он свой, и переживать
            # следующие сутки ему незачем.
            if await redis.set(agreed_daily_guard_key(deal_id, day), "1", ex=2 * 86_400, nx=True):
                due.append(
                    AgreedReminderDue(deal_id, receiver_id, giver_id, title, ladder_top, day=day)
                )
            continue
        passed = sorted(tp for tp in timepoints if elapsed_h >= tp)
        if not passed:
            continue
        highest = passed[-1]
        if await redis.set(agreed_reminder_guard_key(deal_id, highest), "1", ex=ttl_sec, nx=True):
            for tp in passed[:-1]:  # прошедшие раньше — гасим без досылки (D-26 M-1)
                await redis.set(agreed_reminder_guard_key(deal_id, tp), "1", ex=ttl_sec, nx=True)
            due.append(AgreedReminderDue(deal_id, receiver_id, giver_id, title, highest))
    return due


async def due_reminders(
    sm: async_sessionmaker[AsyncSession],
    redis: Redis,
    *,
    timepoints: list[int],
    ttl_sec: int = 7 * 86_400,
) -> list[ReminderDue]:
    """Receiver reminders for GIVER_CONFIRMED deals awaiting «Я забрала». Per (deal, timepoint)
    Valkey-NX dedup; emits only the HIGHEST passed timepoint per run, marking lower passed ones
    sent without emitting (no backfill, D-26 M-1)."""
    now = datetime.now(UTC)
    async with sm() as session:
        rows = (
            await session.execute(
                select(
                    Deal.id, Deal.receiver_id, Deal.giver_id, Deal.giver_confirmed_at, Item.title
                )
                .join(Item, Item.id == Deal.item_id)
                .where(
                    Deal.status == DealStatus.GIVER_CONFIRMED,
                    Deal.receiver_confirmed_at.is_(None),
                    Deal.disputed_at.is_(None),
                    # Раньше защитой служил сам JOIN — строки Item не существовало. Теперь она
                    # есть, и без фильтра получателю капали бы пуши «Подтверди получение "…"»
                    # по вещи, которую хозяйка убрала или снял модератор (D-103).
                    Item.status.not_in(ITEM_OUT_OF_CIRCULATION),
                )
            )
        ).all()
    due: list[ReminderDue] = []
    for deal_id, receiver_id, giver_id, gca, title in rows:
        if gca is None:
            continue
        elapsed_h = (now - gca).total_seconds() / 3600
        passed = sorted(tp for tp in timepoints if elapsed_h >= tp)
        if not passed:
            continue
        highest = passed[-1]
        if await redis.set(reminder_guard_key(deal_id, highest), "1", ex=ttl_sec, nx=True):
            for tp in passed[:-1]:  # mark earlier-passed as sent, don't backfill
                await redis.set(reminder_guard_key(deal_id, tp), "1", ex=ttl_sec, nx=True)
            due.append(ReminderDue(deal_id, receiver_id, giver_id, title, highest))
    return due
