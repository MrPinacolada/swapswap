"""Переписка с Нитью: отправка, повтор, очистка, чтение (волна 4, `18-wave4-spec.md` шаг 1).

Вопрос — строка `author_kind='user'`, сразу `done`. Ответ — строка `author_kind='nit'`, статусы
`queued → answering → done | failed`; на какой вопрос — `payload.reply_to`. Состав образов, строка
магазина, чипы, режим лимита и причина сбоя — тоже в `payload` (новых колонок нет, 9.2).

Отправка идёт под блокировкой человека (`pg_advisory_xact_lock` по строке `stylist:<id>` — не
пересекается с блокировкой баллов по голому id): идемпотентность `client_msg_id`, «один ответ в
работе» и решение по лимиту не разъезжаются у параллельных запросов.
"""

from __future__ import annotations

import hashlib
import json
import secrets
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

from redis.asyncio import Redis
from sqlalchemy import delete, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.errors import AppError
from app.models.enums import ShopProductStatus, WardrobeSourceType
from app.models.look import Look
from app.models.new_accent import MoodBuild, StylistMemory, StylistMessage
from app.models.shop import ShopProduct
from app.models.user import User
from app.models.wardrobe_item import WardrobeItem
from app.schemas.stylist import (
    StylistChipRead,
    StylistContextRead,
    StylistLookMemberRead,
    StylistLookRead,
    StylistMessageRead,
    StylistQuotaRead,
    StylistSendIn,
    StylistShopLineRead,
    StylistThreadRead,
)
from app.services import consent_gate, daily_look_service, geo, shop_service, wardrobe_service
from app.services.autopost import wording
from app.services.storage import StorageProvider
from app.services.stylist import check, chips, compose, quota, texts

LIMIT_TEXT = "Живые ответы на сегодня закончились. Быстрые вопросы работают."


def limit_details(q: quota.Quota) -> dict[str, str | None]:
    """Что клиенту нужно для состояния «лимит в чате»: часть, тариф и когда вернётся (UTC)."""
    return {
        "part": quota.PART,
        "plan": q.plan,
        "reset_at": q.period_end.isoformat() if q.period_end else None,
    }


PAGE_DEFAULT = 30
PAGE_MAX = 50
_LOCK = text("SELECT pg_advisory_xact_lock(hashtextextended(:k, 0))")


class StylistBusy(AppError):
    def __init__(self) -> None:
        super().__init__("stylist_busy", "Нить ещё отвечает на прошлый вопрос.", 409)


class StylistConflict(AppError):
    def __init__(self) -> None:
        super().__init__("stylist_conflict", "Этот вопрос уже отправлен с другим текстом.", 409)


class StylistConsent(AppError):
    def __init__(self) -> None:
        super().__init__(
            "stylist_consent", "Нить работает, когда включены сервисы за рубежом.", 403
        )


def photo_slot_key(user_id: int, photo_id: str) -> str:
    """Фото из `POST /stylist/photo` (шаг 4): ключ объекта, живёт 15 минут до отправки."""
    return f"stylist:photo:{user_id}:{photo_id}"


PHOTO_TTL_SEC = 15 * 60
#: Загруженные, но, может быть, не отправленные фото: ключ объекта → срок. Свип удаляет объект,
#: если его не взял ни один вопрос (`workers.stylist.sweep_stylist_photo_orphans`).
PENDING_PHOTOS = "stylist:photo:pending"


async def hold_photo(redis: Redis, user_id: int, key: str) -> tuple[str, datetime]:
    """Слот фото на 15 минут: вопрос ссылается на `photo_id`, ключ объекта наружу не уходит."""
    photo_id = secrets.token_urlsafe(16)
    expires = datetime.now(UTC) + timedelta(seconds=PHOTO_TTL_SEC)
    pipe = redis.pipeline(transaction=True)
    pipe.set(photo_slot_key(user_id, photo_id), key, ex=PHOTO_TTL_SEC)
    pipe.zadd(PENDING_PHOTOS, {key: expires.timestamp() + 60})
    await pipe.execute()
    return photo_id, expires


async def lock(session: AsyncSession, user_id: int) -> None:
    await session.execute(_LOCK, {"k": f"stylist:{user_id}"})


def available(settings: Settings) -> bool:
    """Нить может отвечать: выключатель включён и провайдер настоящий. На деве `stub` отвечает
    готовыми текстами — так мобилку можно собирать без платных вызовов."""
    return settings.stylist_enabled and (settings.stylist_live or not settings.is_prod)


def _sig(body: StylistSendIn) -> str:
    raw = json.dumps(
        {
            "text": body.text,
            "chip": body.chip_id,
            "ctx": body.context.model_dump() if body.context else None,
            "photo": body.photo_id,
        },
        ensure_ascii=False,
        sort_keys=True,
    )
    return hashlib.sha256(raw.encode()).hexdigest()[:16]


async def _question_by_client_id(
    session: AsyncSession, user_id: int, client_msg_id: str
) -> StylistMessage | None:
    row: StylistMessage | None = await session.scalar(
        select(StylistMessage).where(
            StylistMessage.user_id == user_id,
            StylistMessage.client_msg_id == client_msg_id,
        )
    )
    return row


async def answer_for(
    session: AsyncSession, user_id: int, question_id: int
) -> StylistMessage | None:
    row: StylistMessage | None = await session.scalar(
        select(StylistMessage)
        .where(
            StylistMessage.user_id == user_id,
            StylistMessage.author_kind == "nit",
            StylistMessage.payload["reply_to"].as_integer() == question_id,
        )
        .order_by(StylistMessage.id.desc())
        .limit(1)
    )
    return row


async def _in_flight(session: AsyncSession, settings: Settings, user_id: int) -> bool:
    since = datetime.now(UTC) - timedelta(seconds=settings.stylist_answer_stale_sec)
    found = await session.scalar(
        select(StylistMessage.id).where(
            StylistMessage.user_id == user_id,
            StylistMessage.author_kind == "nit",
            StylistMessage.status.in_(("queued", "answering")),
            StylistMessage.created_at >= since,
        )
    )
    return found is not None


async def _last_look_answer(session: AsyncSession, user_id: int) -> StylistMessage | None:
    """Ответ с образами, к которому относится уточнение («Ещё варианты», «Попроще»…)."""
    row: StylistMessage | None = await session.scalar(
        select(StylistMessage)
        .where(
            StylistMessage.user_id == user_id,
            StylistMessage.author_kind == "nit",
            StylistMessage.status == "done",
            StylistMessage.kind == "look",
        )
        .order_by(StylistMessage.id.desc())
        .limit(1)
    )
    return row


def _item_word(wi: WardrobeItem) -> str:
    return (
        wording.category_singular(wi.category_key)
        or wording.product_word(wi.title or "", wi.category_key)
        or "вещь"
    )


def _accusative(word: str) -> str:
    """«С чем носить куртку»: у слов категорий меняется только женский род на -а/-я; мужской,
    средний и множественное (пальто, плащ, джинсы) в винительном совпадают с именительным.
    Меняется первое слово: «юбка миди» → «юбку миди»."""
    head, sep, tail = word.partition(" ")
    if head.endswith("а"):
        head = head[:-1] + "у"
    elif head.endswith("я"):
        head = head[:-1] + "ю"
    return head + sep + tail


async def _pair_outer(session: AsyncSession, user_id: int) -> WardrobeItem | None:
    """Вещь вопроса «С чем носить …»: её верхняя одежда, иначе последняя своя вещь."""
    found: WardrobeItem | None = await session.scalar(
        select(WardrobeItem)
        .where(
            WardrobeItem.user_id == user_id,
            WardrobeItem.source_type == WardrobeSourceType.OWN,
        )
        .order_by((WardrobeItem.group_key == "OUTERWEAR").desc(), WardrobeItem.id.desc())
        .limit(1)
    )
    return found


def _pair_label(wi: WardrobeItem) -> str:
    return f"С чем носить {_accusative(_item_word(wi))}"


#: Подпись вопроса, который сервер задаёт сам по готовому коллажу входа (SPEC-3, шаг 14).
COLLAGE_LABEL = "По твоему мудборду"


async def _context(session: AsyncSession, user: User, kind: str, ref: int) -> dict[str, Any]:
    """Контекст вопроса (2.8): образ дня или недели, своя вещь. Чужое и прочее — 404."""
    if kind == "collage" and ref == 0:
        # Вход без коллажа («Продолжить без коллажа»): Нить отвечает по ответам анкеты.
        return {"kind": "collage", "id": 0, "label": COLLAGE_LABEL}
    if kind == "collage":
        build = await session.scalar(
            select(MoodBuild).where(
                MoodBuild.id == ref, MoodBuild.user_id == user.id, MoodBuild.status == "done"
            )
        )
        if build is None:
            raise AppError("not_found", "Мудборд не найден.", 404)
        return {"kind": "collage", "id": build.id, "label": COLLAGE_LABEL}
    if kind == "look":
        look = await session.scalar(
            select(Look).where(
                Look.id == ref,
                Look.user_id == user.id,
                Look.kind.in_(daily_look_service.DAY_KINDS),
            )
        )
        if look is None:
            raise AppError("not_found", "Образ не найден.", 404)
        label = "Про образ недели" if look.kind == "week" else "Про образ на сегодня"
        return {"kind": "look", "id": look.id, "label": label}
    if kind == "product":
        # Товар магазина (B3): в подписи — слово категории, не название из фида (правило 2.5:
        # подпись становится текстом вопроса и уходит в историю для модели).
        prod = await session.scalar(
            select(ShopProduct).where(
                ShopProduct.id == ref, ShopProduct.status == ShopProductStatus.ACTIVE
            )
        )
        if prod is None:
            raise AppError("not_found", "Вещи уже нет в магазине.", 404)
        return {"kind": "product", "id": prod.id, "label": compose.product_word(prod).capitalize()}
    wi = await session.scalar(
        select(WardrobeItem).where(
            WardrobeItem.id == ref,
            WardrobeItem.user_id == user.id,
            WardrobeItem.source_type == WardrobeSourceType.OWN,
        )
    )
    if wi is None:
        raise AppError("not_found", "Вещь не найдена.", 404)
    label = (wi.title or "").strip()[:40] or _item_word(wi).capitalize()
    return {"kind": "item", "id": wi.id, "label": label}


@dataclass(frozen=True)
class Sent:
    question: StylistMessage
    answer: StylistMessage
    #: Ответ надо отдать воркеру (новая пара, не готовый текст и не «Нить недоступна»).
    enqueue: bool
    #: Новая пара, а не повтор того же `client_msg_id`.
    created: bool = True


async def send(
    session: AsyncSession,
    redis: Redis,
    settings: Settings,
    user: User,
    body: StylistSendIn,
) -> Sent:
    """Вопрос и ответ-заготовка в одной транзакции. Коммит и постановка в очередь — у ручки."""
    if (body.text is None) == (body.chip_id is None):
        raise AppError("stylist_bad_question", "Нужен текст вопроса или быстрый вопрос.", 422)
    chip = chips.get(body.chip_id) if body.chip_id else None
    if body.chip_id and (chip is None or chip.kind == chips.Kind.ROUTE):
        raise AppError("stylist_bad_question", "Такого вопроса нет.", 422)
    refine = chip is not None and chip.kind == chips.Kind.REFINE
    if refine and (body.context or body.photo_id):
        raise AppError("stylist_bad_question", "Уточнение — без контекста и фото.", 422)

    await lock(session, user.id)
    sig = _sig(body)
    existing = await _question_by_client_id(session, user.id, body.client_msg_id)
    if existing is not None:
        if (existing.payload or {}).get("sig") != sig:
            raise StylistConflict()
        answer = await answer_for(session, user.id, existing.id)
        if answer is None:  # не бывает: пара создаётся одной транзакцией
            raise AppError("not_found", "Ответ не найден.", 404)
        return Sent(existing, answer, enqueue=False, created=False)

    # Уточнение собирает код, данные за рубеж не уходят — согласие ему не нужно (12н прячет поле,
    # но чипы под прошлыми ответами остаются).
    if not refine and not consent_gate.foreign_allowed(user, "stylist"):
        raise StylistConsent()
    if await _in_flight(session, settings, user.id):
        raise StylistBusy()

    ctx = (
        await _context(session, user, body.context.kind, body.context.id) if body.context else None
    )
    label = _chip_label(chip, user) if chip else None
    if chip is not None and chip.id == "ask_pair_outer" and ctx is None:
        # Вопрос про её вещь — вещь и якорь, и в тексте пузыря (tester M-2, 22.10): раньше пузырь
        # всегда говорил «пальто», а образ собирался без этой вещи.
        outer = await _pair_outer(session, user.id)
        if outer is not None:
            ctx = await _context(session, user, "item", outer.id)
            label = _pair_label(outer)
    refine_of: int | None = None
    if refine:
        prev = await _last_look_answer(session, user.id)
        if prev is None:
            raise AppError("stylist_bad_question", "Уточнять пока нечего.", 422)
        refine_of = prev.id

    q = await quota.quota(session, user)
    live = available(settings)
    # Приветствие и «спасибо» (05.11): как быстрый вопрос, живой ответ не тратит, лимит не трогает.
    small = (
        check.small_talk(body.text)
        if body.text and chip is None and not body.photo_id and ctx is None
        else None
    )
    mode: quota.Mode = (
        await quota.decide_mode(
            redis, settings, user, q, chip=chip is not None or small is not None
        )
        if live
        else "full"
    )
    # Отказ по тексту (кризис, здоровье и вес) отвечается шаблоном без модели — раньше лимита и
    # недоступности: кризисный текст не должен упираться в оплату (гейт 26.10, M-3).
    pre = check.pre_scope(body.text) if body.text and body.chip_id is None else None
    if mode == "limit" and pre is None:
        # Без остатка (D-189): вопрос не пишем, клиент открывает экран доступа и оставляет текст в
        # поле ввода. Ни пузыря, ни платного вызова; фото в слоте ниже тоже не сгорает.
        await quota.note_limit_hit(session, redis, user, q)
        await session.commit()  # событие переживает отказ; до этого места в сессию ничего не писали
        raise AppError("stylist_limit", LIMIT_TEXT, 429, details=limit_details(q))

    photo_key: str | None = None
    if body.photo_id:
        # Слот одноразовый: одно фото — один вопрос (объект потом удаляется одним ключом). Берём
        # после лимитов: отказ по потолку не сжигает загруженное фото.
        raw = await redis.getdel(photo_slot_key(user.id, body.photo_id))
        if raw is None:
            raise AppError("stylist_photo_expired", "Фото устарело, прикрепи ещё раз.", 422)
        photo_key = raw.decode() if isinstance(raw, bytes) else str(raw)
    question = StylistMessage(
        user_id=user.id,
        author_kind="user",
        kind="text",
        text=body.text if body.text is not None else label,
        status="done",
        client_msg_id=body.client_msg_id,
        payload={
            "sig": sig,
            "chip_id": body.chip_id,
            "context": ctx,
            "photo_key": photo_key,
        },
    )
    session.add(question)
    await session.flush()

    payload: dict[str, Any] = {
        "reply_to": question.id,
        "mode": mode,
        "plan": q.plan,
        "period_key": q.period_key,
    }
    if refine_of is not None:
        payload["refine_of"] = refine_of
    answer = StylistMessage(
        user_id=user.id, author_kind="nit", kind="text", status="queued", payload=payload
    )
    enqueue = True
    if pre is not None:
        answer.status = "done"
        answer.kind = "system"
        answer.text = texts.REFUSALS[pre]
        answer.payload = {**payload, "scope": pre}
        enqueue = False
    elif small is not None:
        answer.status = "done"
        answer.kind = "text"
        answer.text = texts.SMALL_TALK[small]
        answer.payload = {
            **payload,
            "scope": "style",
            "chips": [c.id for c in chips.for_surface("start")],
        }
        enqueue = False
    elif not live:
        answer.status = "failed"
        answer.payload = {**payload, "failure": "unavailable"}
        enqueue = False
    session.add(answer)
    await session.flush()
    return Sent(question, answer, enqueue)


async def ask_by_collage(
    session: AsyncSession, settings: Settings, user: User, build_id: int
) -> Sent | None:
    """Первый ответ Нити во входе (SPEC-3, шаг 14, C4): вопрос задаёт сервер, как только коллаж
    готов. Суточный лимит не тратит (`payload.auto`, ответ не засчитывается), повтор по той же
    сборке второй пары не ставит. Без согласия на передачу за рубеж или без живой Нити — `None`:
    вход тогда показывает образы каталога без текста. Коммит и очередь — у вызывающего."""
    if not consent_gate.foreign_allowed(user, "stylist") or not available(settings):
        return None
    await lock(session, user.id)
    client_id = f"collage:{build_id}"
    existing = await _question_by_client_id(session, user.id, client_id)
    if existing is not None:
        answer = await answer_for(session, user.id, existing.id)
        return Sent(existing, answer, enqueue=False, created=False) if answer else None
    ctx = await _context(session, user, "collage", build_id)
    q = await quota.quota(session, user)
    question = StylistMessage(
        user_id=user.id,
        author_kind="user",
        kind="text",
        text=COLLAGE_LABEL,
        status="done",
        client_msg_id=client_id,
        payload={"sig": "collage", "context": ctx, "auto": "collage"},
    )
    session.add(question)
    await session.flush()
    answer = StylistMessage(
        user_id=user.id,
        author_kind="nit",
        kind="text",
        status="queued",
        payload={
            "reply_to": question.id,
            "mode": "full",
            "plan": q.plan,
            "period_key": q.period_key,
            "auto": "collage",
        },
    )
    session.add(answer)
    await session.flush()
    return Sent(question, answer, enqueue=True)


#: Повторов на один упавший ответ. Каждый — снова платные вызовы, поэтому их мало и каждый идёт
#: через технические потолки (security H-1 / tester M-4, 22.10).
RETRY_MAX = 2


async def retry(
    session: AsyncSession, redis: Redis, settings: Settings, user: User, answer_id: int
) -> StylistMessage:
    """«Повторить» (12к): тот же вопрос, тот же пузырь. Период не списывается повторно (засчитан
    только удавшийся ответ), но технические потолки — минутный, суточный, демо — как у новой
    отправки, и остаток периода перепроверяется: упавшие ответы не копятся в обход лимита."""
    await lock(session, user.id)
    answer = await session.scalar(
        select(StylistMessage).where(
            StylistMessage.id == answer_id,
            StylistMessage.user_id == user.id,
            StylistMessage.author_kind == "nit",
        )
    )
    if answer is None:
        raise AppError("not_found", "Ответ не найден.", 404)
    if answer.status != "failed":
        raise AppError("stylist_not_failed", "Этот ответ уже есть.", 409)
    if not available(settings):
        raise AppError("stylist_unavailable", "Нить сейчас недоступна.", 503)
    if (answer.payload or {}).get("refine_of") is None and not consent_gate.foreign_allowed(
        user, "stylist"
    ):
        raise StylistConsent()
    if await _in_flight(session, settings, user.id):
        raise StylistBusy()
    payload = dict(answer.payload or {})
    tries = int(payload.get("retries") or 0)
    if tries >= RETRY_MAX:
        raise AppError("stylist_retry_limit", "Повторить не получится. Задай вопрос ещё раз.", 429)
    q = await quota.quota(session, user)
    mode = await quota.decide_mode(redis, settings, user, q, chip=payload.get("mode") == "chip")
    if mode == "limit":
        raise AppError("stylist_limit", LIMIT_TEXT, 429, details=limit_details(q))
    payload.pop("failure", None)
    # Период — нынешний: удачный повтор после смены периода засчитывается в новый (security
    # LOW-1, 22.10).
    payload.update(mode=mode, retries=tries + 1, plan=q.plan, period_key=q.period_key)
    answer.payload = payload
    answer.status = "queued"
    answer.created_at = datetime.now(UTC)  # свип отсчитывает от новой попытки
    await session.flush()
    return answer


async def clear(session: AsyncSession, user_id: int) -> list[str]:
    """«Очистить переписку»: сообщения и память. Ключи фото из вопросов — вызывающему, удалить
    объекты после коммита (блокер 4: собрать ДО удаления строк). Лимит не сбрасывается — он в
    `feature_usage`. Образы, уже лайкнутые на полку, и вещи в Шкафу остаются (решение 21.10)."""
    await lock(session, user_id)
    keys = await photo_keys(session, user_id)
    await session.execute(delete(StylistMessage).where(StylistMessage.user_id == user_id))
    await session.execute(delete(StylistMemory).where(StylistMemory.user_id == user_id))
    return keys


async def photo_keys(session: AsyncSession, user_id: int) -> list[str]:
    rows = await session.scalars(
        select(StylistMessage.payload["photo_key"].as_string()).where(
            StylistMessage.user_id == user_id,
            StylistMessage.author_kind == "user",
            StylistMessage.payload["photo_key"].as_string().is_not(None),
        )
    )
    return [k for k in rows if k]


# ── чтение ─────────────────────────────────────────────────────────────────────────────────────


@dataclass
class _Media:
    wardrobe: dict[int, WardrobeItem]
    product_images: dict[int, str | None]
    storage: StorageProvider
    #: Образы, которые рисовались «На мне» (SPEC-2, шаг 12), по id строки образа.
    renders: dict[int, Look] = field(default_factory=dict)


async def _media(
    session: AsyncSession, storage: StorageProvider, user_id: int, rows: Iterable[StylistMessage]
) -> _Media:
    wids: set[int] = set()
    pids: set[int] = set()
    lids: set[int] = set()
    for row in rows:
        p = row.payload or {}
        for look in p.get("looks") or ():
            if look.get("render_look_id"):
                lids.add(int(look["render_look_id"]))
            for m in look.get("members") or ():
                if m.get("wid"):
                    wids.add(int(m["wid"]))
                if m.get("pid"):
                    pids.add(int(m["pid"]))
        line = p.get("shop_line")
        if line and line.get("pid"):
            pids.add(int(line["pid"]))
    wardrobe: dict[int, WardrobeItem] = {}
    if wids:
        for wi in await session.scalars(
            select(WardrobeItem).where(WardrobeItem.id.in_(wids), WardrobeItem.user_id == user_id)
        ):
            wardrobe[wi.id] = wi
    images: dict[int, str | None] = {}
    if pids:
        ordered = sorted(pids)
        cards = shop_service.cards_for(
            storage, await shop_service._hydrate(session, ordered), ordered
        )
        for card in cards:
            images[card.id] = card.pictures[0] if card.pictures else None
    renders: dict[int, Look] = {}
    if lids:
        for lk in await session.scalars(
            select(Look).where(Look.id.in_(lids), Look.user_id == user_id)
        ):
            renders[lk.id] = lk
    return _Media(wardrobe, images, storage, renders)


def _member(m: dict[str, Any], media: _Media) -> StylistLookMemberRead:
    wid, pid = m.get("wid"), m.get("pid")
    image: str | None = None
    gone = False
    if wid:
        wi = media.wardrobe.get(int(wid))
        if wi is None:
            gone = True
        else:
            image = media.storage.url(wardrobe_service.display_key(wi))
    elif pid:
        if int(pid) not in media.product_images:
            gone = True
        image = media.product_images.get(int(pid))
    return StylistLookMemberRead(
        slot=str(m.get("slot") or ""),
        role=m.get("role") or "own",
        wardrobe_item_id=int(wid) if wid else None,
        product_id=int(pid) if pid else None,
        image=image,
        word=str(m.get("word") or "вещь"),
        gone=gone,
    )


def _look_read(look: dict[str, Any], i: int, media: _Media) -> StylistLookRead:
    # Состояние «На мне» читается со строки образа, а не из ответа: зависшая отрисовка сама
    # возвращает плитку к раскладке (`on_me.state_of`).
    from app.services.stylist import on_me

    rendered = media.renders.get(int(look.get("render_look_id") or 0))
    state = on_me.state_of(rendered, datetime.now(UTC))
    return StylistLookRead(
        n=int(look.get("n") or i),
        members=[_member(m, media) for m in look.get("members") or ()],
        look_id=look.get("look_id"),
        reaction=look.get("reaction"),
        reasons=list(look.get("reasons") or ()),
        off_weather=bool(look.get("off_weather")),
        on_me="ready" if state == "ready" else "pending" if state == "pending" else None,
        on_me_url=media.storage.url(rendered.tryon_result_key)
        if state == "ready" and rendered is not None and rendered.tryon_result_key
        else None,
    )


def message_read(
    row: StylistMessage, media: _Media, *, reported: frozenset[int] = frozenset()
) -> StylistMessageRead:
    p = row.payload or {}
    ctx = p.get("context")
    looks = [_look_read(look, i, media) for i, look in enumerate(p.get("looks") or ())]
    line = p.get("shop_line")
    photo_key = p.get("photo_key")
    chip_rows = [chips.get(c) for c in p.get("chips") or ()]
    return StylistMessageRead(
        id=row.id,
        author=row.author_kind,
        kind=row.kind,
        status=row.status,
        text=row.text,
        created_at=row.created_at,
        reply_to=p.get("reply_to"),
        context=StylistContextRead(**ctx) if ctx else None,
        photo_url=media.storage.url(photo_key) if photo_key else None,
        photo_gone=bool(p.get("photo_gone")),
        looks=looks,
        shop_line=StylistShopLineRead(
            text=str(line["text"]), product_id=int(line["pid"]), look_n=int(line.get("look_n") or 0)
        )
        if line and line.get("pid")
        else None,
        chips=[StylistChipRead(id=c.id, label=c.label) for c in chip_rows if c is not None],
        failure=p.get("failure"),
        reported=row.id in reported,
    )


async def read_messages(
    session: AsyncSession, storage: StorageProvider, user_id: int, rows: Sequence[StylistMessage]
) -> list[StylistMessageRead]:
    from app.models.new_accent import StylistReport

    ids = [r.id for r in rows if r.author_kind == "nit"]
    reported: frozenset[int] = frozenset()
    if ids:
        reported = frozenset(
            await session.scalars(
                select(StylistReport.message_id).where(
                    StylistReport.user_id == user_id, StylistReport.message_id.in_(ids)
                )
            )
        )
    media = await _media(session, storage, user_id, rows)
    return [message_read(r, media, reported=reported) for r in rows]


async def has_own_items(session: AsyncSession, user_id: int) -> bool:
    found = await session.scalar(
        select(WardrobeItem.id)
        .where(
            WardrobeItem.user_id == user_id,
            WardrobeItem.source_type == WardrobeSourceType.OWN,
        )
        .limit(1)
    )
    return found is not None


def _chip_label(chip: chips.Chip, user: User) -> str:
    if chip.id == "ask_base":
        return chips.base_label(geo.local_day(user.city, datetime.now(UTC)))
    return chip.label


def entry_chips(user: User, *, own: bool) -> list[StylistChipRead]:
    """Быстрые вопросы первого захода. Шкаф пуст (Д6) — свой набор: без «С чем носить…» (на
    экране кнопка «Прислать фото вещи») и без «Чего не хватает в Шкафу»."""
    surface = "start" if own else "start_empty"
    return [
        StylistChipRead(id=c.id, label=_chip_label(c, user)) for c in chips.for_surface(surface)
    ]


async def thread(
    session: AsyncSession,
    storage: StorageProvider,
    settings: Settings,
    user: User,
    *,
    before_id: int | None,
    after_id: int | None,
    limit: int,
) -> StylistThreadRead:
    limit = max(1, min(limit, PAGE_MAX))
    stmt = select(StylistMessage).where(StylistMessage.user_id == user.id)
    if after_id is not None:
        stmt = (
            stmt.where(StylistMessage.id > after_id)
            .order_by(StylistMessage.id.asc())
            .limit(PAGE_MAX)
        )
        rows = list(await session.scalars(stmt))
        more = False
    else:
        if before_id is not None:
            stmt = stmt.where(StylistMessage.id < before_id)
        stmt = stmt.order_by(StylistMessage.id.desc()).limit(limit + 1)
        page = list(await session.scalars(stmt))
        more = len(page) > limit
        rows = list(reversed(page[:limit]))
    q = await quota.quota(session, user)
    own = await has_own_items(session, user.id)
    memory = await session.scalar(
        select(StylistMemory.user_id).where(StylistMemory.user_id == user.id)
    )
    return StylistThreadRead(
        messages=await read_messages(session, storage, user.id, rows),
        has_more=more,
        quota=StylistQuotaRead(left=q.left, period_end=q.period_end),
        consent=consent_gate.foreign_allowed(user, "stylist"),
        available=available(settings),
        chips=entry_chips(user, own=own),
        wardrobe_empty=not own,
        context_chips={
            surface: [StylistChipRead(id=c.id, label=c.label) for c in chips.for_surface(surface)]
            for surface in ("today", "item")
        },
        memory=memory is not None,
    )
