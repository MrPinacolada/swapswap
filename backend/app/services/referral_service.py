"""Реферальная регистрация (D-132) — вся логика ссылок, заявок по номеру и начислений.

Контракт: docs/architecture/referral-spec.md. Роутер (`api/referrals.py`) тонкий, как везде.

Три вещи, которые здесь несущие и которые нельзя «упростить» при следующей правке:

1. **Сырой номер не сохраняется нигде, включая логи.** HMAC считается на лету из строки, которую
   принёс запрос, и дальше по коду едет только он. В логах — `phone_hmac[:8]`, не больше.
2. **Начисление живёт в одной транзакции с advisory-локом** (инвариант №1 проекта: баланс =
   Σ журнала). Инфраструктурный сбой откатывает всё целиком — в отличие от `acquisition_service`,
   который любую ошибку глотает: там UTM-метка, здесь реальные баллы, и состояние «баллы
   начислены, реферал потерян» недопустимо.
3. **Отказ — физическое удаление строки, а не статус** (инвариант 1 из §1 спеки). Мягкий флаг при
   проверке читается как фиктивная реализация права субъекта, а запись `Referral` при отказе
   сохранила бы ровно ту связь, против которой человек и возразил.
"""

from __future__ import annotations

import hashlib
import hmac
import logging
import secrets
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, cast

from redis.asyncio import Redis
from sqlalchemy import CursorResult, Select, delete, func, or_, select, text
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.core.db import atomic
from app.core.ratelimit import forget_referral_token_phone
from app.models.enums import PointsTxType, ReferralClaimStatus, ReferralStatus
from app.models.points_transaction import PointsTransaction
from app.models.referral import Referral, ReferralLink, ReferralPhoneClaim
from app.models.user import User
from app.services import points_service
from app.services.sms_service import normalize_phone

_log = logging.getLogger("swap.referral")

# Кап начислений — скользящие 24 часа от `created_at`, а не календарные сутки UTC. Календарная
# граница дарит окно «5 вечером + 5 сразу после полуночи»; скользящее окно такого шва не имеет,
# а для честного человека разница неощутима — он в кап не упирается вовсе.
_CAP_WINDOW = timedelta(hours=24)


@dataclass(frozen=True)
class PendingInvite:
    """Ждущее приглашение: чья ссылка и как зовут пригласившую.

    Имени может не быть (профиль без имени) — тогда шторка покажет обезличенный текст. Отсутствие
    имени НЕ повод скрыть приглашение: связь-то настоящая, а начисление от имени не зависит.
    """

    claim_id: int
    referrer_name: str | None


def hmac_enabled(settings: Settings) -> bool:
    """Ветка заявок включена? Пустой ключ = выключена ЦЕЛИКОМ (§5 спеки).

    Без ключа мы физически не можем псевдонимизировать номер, а класть его сырым — не вариант.
    Поэтому ветка не падает и не отвечает ошибкой, а молча ничего не делает: форма отвечает как
    обычно, шторка приглашения не показывается.
    """
    return bool(settings.referral_phone_hmac_key)


def phone_hmac(settings: Settings, raw_phone: str) -> str | None:
    """`hmac_sha256(ключ, normalize_phone(номер))` в hex. None = считать нечем или нечего.

    Нормализация обязательна ДО хэша: «8900…» и «+7900…» — один номер, и разойтись в дайджесте
    они не имеют права, иначе привязка теряется на ровном месте.

    Возвращает None и на «телефонах», которые телефонами не являются: `pseudo:<hex>` у удалённого
    аккаунта и `seed:<slug>` у посевного. Оба не проходят `normalize_phone` — и не должны: у них
    нет владельца, который мог бы прийти по приглашению.

    ⚠️ Сам номер здесь не логируется и не возвращается — только производная.
    """
    if not hmac_enabled(settings):
        return None
    try:
        normalized = normalize_phone(raw_phone)
    except ValueError:
        return None
    return hmac.new(
        settings.referral_phone_hmac_key.encode(), normalized.encode(), hashlib.sha256
    ).hexdigest()


def log_hmac(digest: str) -> str:
    """Что можно писать в лог: первые 8 символов дайджеста. Хватает, чтобы связать строки одного
    запроса между собой, и не хватает ни для перебора, ни для сопоставления с чужой базой."""
    return digest[:8]


def build_link(settings: Settings, token: str) -> str:
    return f"{settings.referral_link_base.rstrip('/')}/i/{token}"


# ---- ссылка ---------------------------------------------------------------------------------


async def get_or_create_link(session: AsyncSession, user_id: int) -> ReferralLink:
    """Ленивое создание постоянной ссылки. Идемпотентно и при гонке двух параллельных запросов.

    ON CONFLICT DO NOTHING по `owner_user_id` + повторное чтение: два одновременных открытия
    профиля не имеют права породить две ссылки — человек кинул бы подруге одну, а статистика
    считалась бы по другой.
    """
    existing: ReferralLink | None = await session.scalar(
        select(ReferralLink).where(ReferralLink.owner_user_id == user_id)
    )
    if existing is not None:
        return existing
    # Коллизия по 64-битному токену невероятна, но обрабатывается: молча отдать чужую ссылку
    # нельзя ни при каких шансах — это чужие приглашения на твоём балансе.
    for _ in range(5):
        token = secrets.token_urlsafe(8)
        inserted = await session.scalar(
            pg_insert(ReferralLink)
            .values(owner_user_id=user_id, token=token)
            .on_conflict_do_nothing()
            .returning(ReferralLink.id)
        )
        if inserted is not None:
            break
        # Ничего не вставилось: либо ссылка этого человека уже есть (гонка), либо токен занят.
        raced: ReferralLink | None = await session.scalar(
            select(ReferralLink).where(ReferralLink.owner_user_id == user_id)
        )
        if raced is not None:
            return raced
    link: ReferralLink | None = await session.scalar(
        select(ReferralLink).where(ReferralLink.owner_user_id == user_id)
    )
    if link is None:  # pragma: no cover — пять подряд коллизий 64-битного токена
        raise RuntimeError("referral link could not be created")
    return link


async def resolve_token(session: AsyncSession, token: str) -> ReferralLink | None:
    """Живая ссылка по токену или None. Владелец наружу НЕ отдаётся — страница публична (§3).

    «Живая» — значит владелец не удалён и не в активном бане (ревью 2026-09-02). Раньше владелец
    не проверялся вовсе, и ссылка забаненного продолжала собирать заявки: по ней месяц копились
    хэши чужих номеров ради связи, которая при подтверждении всё равно погибнет в
    `VOID_REFERRER_GONE`. Хранить ПД без достижимой цели нельзя (ст. 5 ч. 5), а именно на
    минимизацию ссылается вся модель этой ветки.

    Проверка здесь, а не только в `_decide`, ещё и потому, что этой же функцией живёт публичная
    `resolve`: забаненный не должен видеть свою ссылку рабочей.
    """
    link: ReferralLink | None = await session.scalar(
        select(ReferralLink)
        .join(User, User.id == ReferralLink.owner_user_id)
        .where(
            ReferralLink.token == token,
            User.deleted_at.is_(None),
            or_(User.banned_until.is_(None), User.banned_until <= datetime.now(UTC)),
        )
    )
    return link


async def stats(session: AsyncSession, user_id: int) -> tuple[int, int]:
    """Агрегат для карточки в профиле: (подтверждённых друзей, начислено баллов).

    ⚠️ Только ПОДТВЕРЖДЁННЫЕ. «Сколько всего перешло по ссылке» не считаем и не отдаём (инвариант
    3): по разнице между «перешло» и «подтвердило» реакция конкретного человека становится
    известна третьему лицу, а это уже отдельная цель обработки.
    """
    credited = await session.scalar(
        select(func.count())
        .select_from(Referral)
        .where(Referral.referrer_user_id == user_id, Referral.status == ReferralStatus.CREDITED)
    )
    points = await session.scalar(
        select(func.coalesce(func.sum(PointsTransaction.amount), 0)).where(
            PointsTransaction.user_id == user_id,
            PointsTransaction.type.in_(
                (PointsTxType.REFERRAL_REWARD, PointsTxType.REFERRAL_CLAWBACK)
            ),
        )
    )
    return int(credited or 0), int(points or 0)


# ---- заявка по номеру -----------------------------------------------------------------------


async def upsert_claim(session: AsyncSession, *, digest: str, link_id: int, ttl_days: int) -> None:
    """Положить (или перезаписать) заявку на номер. Last-click-wins.

    Партиал-уникальный индекс `UNIQUE(phone_hmac) WHERE status='PENDING'` держит правило «на номер
    в моменте живёт максимум одна активная заявка», а ON CONFLICT DO UPDATE делает повторный
    переход по ДРУГОЙ ссылке перезаписью той же строки, а не второй строкой. Так ведёт себя
    Google Play, и расходиться с ним незачем: человек, кликнувший последнюю ссылку, ожидает
    именно её.

    Окно TTL при перезаписи стартует заново — новый клик это новое намерение поставить приложение.
    """
    now = datetime.now(UTC)
    await session.execute(
        pg_insert(ReferralPhoneClaim)
        .values(
            phone_hmac=digest,
            referral_link_id=link_id,
            status=ReferralClaimStatus.PENDING,
            expires_at=now + timedelta(days=ttl_days),
        )
        .on_conflict_do_update(
            index_elements=["phone_hmac"],
            index_where=text("status = 'PENDING'"),
            set_={"referral_link_id": link_id, "expires_at": now + timedelta(days=ttl_days)},
        )
    )


async def phone_belongs_to_user(session: AsyncSession, raw_phone: str) -> bool:
    """Есть ли у этого номера аккаунт. Нужно ровно затем, чтобы НЕ сохранять заявку тому, кому
    она не поможет: начисление возможно только зарегистрировавшемуся ПОСЛЕ клика, а хэш чужого
    номера без цели — лишние ПД (ст. 5 ч. 5). Сюда же попадает самоприглашение: владелец ссылки
    заведомо пользователь.

    ⚠️ Наружу этот факт не выходит НИКАК: обе ветки отвечают одинаково и тратят одинаковый
    бюджет квот — иначе форма становится оракулом «этот номер есть в SWAP».
    """
    try:
        normalized = normalize_phone(raw_phone)
    except ValueError:
        return False
    return (await session.scalar(select(User.id).where(User.phone == normalized))) is not None


def _pending_claim_query(
    digest: str, registered_at: datetime, now: datetime
) -> Select[tuple[ReferralPhoneClaim]]:
    """Живая заявка приглашённого: своя по хэшу, ещё не потреблённая, ещё не истёкшая — и
    ОСТАВЛЕННАЯ ДО РЕГИСТРАЦИИ.

    Последнее условие — серверное прочтение «is_new_user» из §4.1 спеки. Без него любой давний
    пользователь мог бы открыть чужую ссылку, вбить собственный номер и подарить приятелю
    начисление: приглашения существуют, чтобы приводить НОВЫХ людей, а не переоформлять старых.
    Клиент шторку такому человеку и не покажет, но защита обязана жить на сервере — клиент
    подделывается, а `is_new_user` живёт ровно один запрос и на бэке не хранится.
    """
    return (
        select(ReferralPhoneClaim)
        .where(
            ReferralPhoneClaim.phone_hmac == digest,
            ReferralPhoneClaim.status == ReferralClaimStatus.PENDING,
            ReferralPhoneClaim.expires_at > now,
            ReferralPhoneClaim.created_at < registered_at,
        )
        .order_by(ReferralPhoneClaim.id.desc())
    )


async def pending_invite(
    session: AsyncSession, settings: Settings, user: User
) -> PendingInvite | None:
    """Ждёт ли этого человека приглашение. Ничего не меняет — только читает."""
    digest = phone_hmac(settings, user.phone)
    if digest is None:
        return None
    claim = await session.scalar(
        _pending_claim_query(digest, user.created_at, datetime.now(UTC)).limit(1)
    )
    if claim is None:
        return None
    referrer_name = await session.scalar(
        select(User.name)
        .join(ReferralLink, ReferralLink.owner_user_id == User.id)
        .where(ReferralLink.id == claim.referral_link_id)
    )
    return PendingInvite(claim_id=claim.id, referrer_name=referrer_name)


# ---- исход ----------------------------------------------------------------------------------


async def _decide(
    session: AsyncSession, settings: Settings, *, link: ReferralLink, invitee_id: int
) -> ReferralStatus:
    """Проверки §4.2 по порядку: каждая даёт СВОЙ терминальный статус и не бросает исключение.

    Отказ — это не ошибка запроса: человек нажал «да, всё верно», и с его стороны всё правильно.
    Ему одинаково отвечают «ок» во всех случаях, а разница остаётся в журнале для нас.
    """
    if link.owner_user_id == invitee_id:
        return ReferralStatus.VOID_SELF
    # ЛОК ДО ЧТЕНИЯ СЧЁТЧИКОВ — не украшение, а условие работы капа (ревью 2026-09-02).
    #
    # Раньше `credited_today` считался ЗДЕСЬ, а advisory-лок на пригласившей брался двумя вызовами
    # позже, внутри `apply_ledger_entry`. Классический TOCTOU: N параллельных `POST /confirm`
    # каждый видел «сегодня ноль» и каждый начислял — при капе 5 и полусотне одновременных заявок
    # уходило 350 баллов вместо 35. Дыра спала при `REFERRAL_REWARD_POINTS=0` (кап тогда не
    # проверяется вовсе) и просыпалась ровно в момент включения награды.
    #
    # Тот же приём, что в `billing_service._process_payment`: лок → чтение guard'ов → запись, и
    # порядок читается одним куском. `pg_advisory_xact_lock` реентерабелен, поэтому повторный
    # захват того же ключа в `apply_ledger_entry` безвреден.
    #
    # Порядок блокировок не меняется: строка заявки берётся `FOR UPDATE` в `confirm` ПЕРВОЙ и
    # всегда первой, advisory(пригласившая) — после неё; встречного пути «сначала advisory, потом
    # заявка» в коде нет (заявки трогают только `confirm`, `decline` и воркер ретеншна, и ни один
    # из них advisory-локов не берёт). Цикла не образуется.
    await session.execute(select(func.pg_advisory_xact_lock(link.owner_user_id)))
    referrer = await session.get(User, link.owner_user_id)
    now = datetime.now(UTC)
    if (
        referrer is None
        or referrer.deleted_at is not None
        or (referrer.banned_until is not None and referrer.banned_until > now)
    ):
        return ReferralStatus.VOID_REFERRER_GONE
    # При нулевой награде кап не считаем ВОВСЕ. Он ограничивает начисления, а начислений нет:
    # с ним связи 6-го и следующих друзей за сутки погибали бы навсегда ради лимита, который
    # ничего не защищает. «0 = связи копятся» (§5) должно означать именно это.
    if settings.referral_reward_points > 0:
        credited_today = await session.scalar(
            select(func.count())
            .select_from(Referral)
            .where(
                Referral.referrer_user_id == link.owner_user_id,
                Referral.status == ReferralStatus.CREDITED,
                Referral.created_at >= now - _CAP_WINDOW,
            )
        )
        if int(credited_today or 0) >= settings.referral_daily_cap:
            return ReferralStatus.VOID_CAP_EXCEEDED
    return ReferralStatus.CREDITED


async def confirm(
    sm: async_sessionmaker[AsyncSession], settings: Settings, user_id: int
) -> ReferralStatus | None:
    """«Да, всё верно» → терминальный `Referral` + начисление. Возвращает исход (None = нечего
    подтверждать).

    ВСЁ внутри одной транзакции с `pg_advisory_xact_lock` на пригласившей — как любая мутация
    баланса. Лок берётся в `_decide`, ДО подсчёта суточного капа (иначе кап обходится гонкой, см.
    комментарий там), и повторно, уже безвредно, внутри `apply_ledger_entry`. Порядок блокировок
    безопасен: строка заявки берётся FOR UPDATE ПЕРВОЙ и всегда первой, встречного пути «сначала
    advisory, потом заявка» в коде нет, значит цикла не образуется.

    От ДВОЙНОГО начисления держат два уровня (§4):
      1. `FOR UPDATE` на заявке: два параллельных тапа сериализуются, второй видит уже
         потреблённую заявку;
      2. `UNIQUE(invitee_user_id)` на `referrals` — второй записи о приглашённом не существует.

    ⚠️ `idempotency_key='referral:{id}'` третьим уровнем НЕ является, хотя раньше был записан
    именно так (поймано гейтом `tester` 2026-09-02). Ключ строится из id УЖЕ созданной строки
    `Referral`, поэтому от появления ВТОРОЙ строки он не защищает — он защищает от ретрая одной
    и той же операции, а не от гонки разных. Формулировка «три независимых уровня» давала ложное
    чувство запаса и возвращалась бы в код как «по спеке».
    """
    async with atomic(sm) as session:
        user = await session.get(User, user_id)
        if user is None:  # pragma: no cover — пользователь удалён между auth и обработчиком
            return None
        digest = phone_hmac(settings, user.phone)
        if digest is None:
            return None
        # FOR UPDATE: два параллельных тапа «Да, всё верно» иначе оба увидят PENDING, и второй
        # упрётся уже в UNIQUE(invitee_user_id) исключением вместо тихого повтора.
        claim = await session.scalar(
            _pending_claim_query(digest, user.created_at, datetime.now(UTC))
            .limit(1)
            .with_for_update()
        )
        if claim is None:
            return None
        existing = await session.scalar(select(Referral).where(Referral.invitee_user_id == user_id))
        if existing is not None:
            # Уровень 3 идемпотентности: исход у приглашённого один на всю жизнь. Заявку всё
            # равно гасим — иначе она будет всплывать шторкой до самого TTL.
            _consume(claim, user_id)
            return existing.status
        link = await session.get(ReferralLink, claim.referral_link_id)
        if link is None:  # pragma: no cover — FK + CASCADE делают это недостижимым
            _consume(claim, user_id)
            return None
        status = await _decide(session, settings, link=link, invitee_id=user_id)
        referral = Referral(
            referral_link_id=link.id,
            referrer_user_id=link.owner_user_id,
            invitee_user_id=user_id,
            claim_id=claim.id,
            status=status,
        )
        session.add(referral)
        await session.flush()  # нужен id: он же ключ идемпотентности строки журнала
        # При нулевой награде строка журнала НЕ пишется — не «пишется на ноль». Нулевая запись
        # в append-only журнале это шум, который потом придётся объяснять при разборе баланса, а
        # смысл «связь есть, баллов нет» полностью несёт сам `Referral(CREDITED)`.
        # Волна 7 (2.6, security L-2): награда в баллах — только пока жив Даром; в 2.0 ссылка без
        # награды, баллы после закрытия Даром ничего не покупают.
        if (
            status is ReferralStatus.CREDITED
            and settings.referral_reward_points > 0
            and settings.darom_enabled
        ):
            await points_service.apply_ledger_entry(
                session,
                user_id=link.owner_user_id,
                tx_type=PointsTxType.REFERRAL_REWARD,
                amount=settings.referral_reward_points,
                idempotency_key=f"referral:{referral.id}",
                related_referral_id=referral.id,
            )
        _consume(claim, user_id)
        # ПД в строке нет: ни номера, ни его хэша, ни имён — только идентификаторы наших же
        # сущностей, по которым разбирается фрод.
        _log.info("referral confirmed status=%s link=%s invitee=%s", status.value, link.id, user_id)
        return status


def _consume(claim: ReferralPhoneClaim, user_id: int) -> None:
    claim.status = ReferralClaimStatus.CONSUMED
    claim.consumed_at = datetime.now(UTC)
    claim.consumed_user_id = user_id


async def decline(
    sm: async_sessionmaker[AsyncSession], settings: Settings, redis: Redis, user_id: int
) -> bool:
    """«Это не я» → строка заявки удаляется ФИЗИЧЕСКИ. Возвращает, была ли она.

    Инвариант 1 (§1 спеки, `legal-advisor`): не статус, не флаг, не «VOID» — удаление. Мягкая
    пометка при проверке читается как фиктивная реализация права субъекта, а человек здесь
    возражает против обработки СВОЕГО номера, который он вообще не оставлял.

    Удаление касается ВСЕХ мест, где след живёт, а не только таблицы (ревью 2026-09-02): тот же
    `phone_hmac` лежит в множестве суточной квоты по токену, и без уборки связь «номер ↔ ссылка»
    оставалась восстановимой ещё двое суток — при инварианте, заявленном абсолютно.

    Записи `Referral` при отказе не создаётся ВОВСЕ. Строка `Referral(VOID_DECLINED)` сохранила бы
    ровно ту связь «этот номер приглашал вот этот человек», против которой он и возразил, — то
    есть удаление заявки было бы декорацией поверх сохранённой привязки.

    Начисления, разумеется, нет — и не может быть: `Referral` не создан, а журнал баллов пишется
    только по нему.
    """
    async with sm() as session, session.begin():
        user = await session.get(User, user_id)
        if user is None:  # pragma: no cover
            return False
        digest = phone_hmac(settings, user.phone)
        if digest is None:
            return False
        claim = await session.scalar(
            _pending_claim_query(digest, user.created_at, datetime.now(UTC))
            .limit(1)
            .with_for_update()
        )
        if claim is None:
            return False
        link_id = claim.referral_link_id
        token = await session.scalar(select(ReferralLink.token).where(ReferralLink.id == link_id))
        await session.delete(claim)
    # Вычеркнуть hmac из множества квоты — ПОСЛЕ коммита: если удаление строки не доехало, чистить
    # нечего, а лишний SREM по живой заявке молча вернул бы ей бюджет.
    if token is not None:
        await forget_referral_token_phone(redis, token=token, phone_hmac=digest)
    # Инвариант 3: пригласившей НЕ показываем, что по этому приглашению был отказ. Для антифрода
    # остаётся обезличенная строка в журнале — по ней видно «на эту ссылку много отказов», но не
    # видно, КТО отказался: привязка «номер ↔ ссылка» именно что уничтожена, а не переехала в лог.
    _log.info("referral declined link=%s", link_id)
    return True


# ---- ретеншн --------------------------------------------------------------------------------


async def purge_expired_claims(sm: async_sessionmaker[AsyncSession]) -> int:
    """Физически снести заявки, у которых вышло окно (§5: «дальше воркер физически удаляет»).

    Сносятся ВСЕ просроченные, а не только PENDING. У потреблённой заявки цель уже достигнута —
    исход записан в `referrals`, и хэш чужого номера дальше висит без основания; `Referral.claim_id`
    переживает удаление (FK стоит на SET NULL), так что история начислений не страдает.

    Физическое удаление, а не статус EXPIRED: та же логика, что у отказа. Заявка существует ровно
    затем, чтобы дожить до входа приглашённого; не дожила — хранить нечего.
    """
    async with sm() as session, session.begin():
        result = await session.execute(
            delete(ReferralPhoneClaim).where(ReferralPhoneClaim.expires_at < datetime.now(UTC))
        )
        return cast("CursorResult[Any]", result).rowcount or 0
