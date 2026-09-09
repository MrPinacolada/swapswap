"""Фото в чате сделки (D-80): отправка, скрытие по жалобе, модераторский доступ, ретеншн.

Ключевые инварианты, за которые эти тесты отвечают:
- заблокированное состояние сделки не оставляет осиротевший объект в хранилище;
- ретрай с тем же client_message_id не порождает второе сообщение;
- жалоба скрывает кадр у ОБОИХ участников, но не у модератора и не в хранилище;
- фото уходит по ретеншну втрое раньше текста, и объект уходит вместе со строкой.
"""

from __future__ import annotations

import io
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from PIL import Image
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import get_settings
from app.core.security import create_access_token
from app.models.category import Category
from app.models.chat_message import ChatMessage
from app.models.deal import Deal
from app.models.enums import DealStatus, ItemStatus, UserReportReason
from app.models.item import Item
from app.models.user import User
from app.models.user_report import UserReport
from app.services.storage import MemoryStorageProvider
from app.workers import retention


def _auth(user_id: int) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_access_token(user_id)}"}


def _jpeg(w: int = 800, h: int = 600, *, with_exif: bool = False) -> bytes:
    img = Image.new("RGB", (w, h), (120, 80, 90))
    buf = io.BytesIO()
    if with_exif:
        exif = img.getexif()
        exif[0x0110] = "SecretCam"  # стенд-ин для любого EXIF, включая GPS
        img.save(buf, format="JPEG", exif=exif)
    else:
        img.save(buf, format="JPEG")
    return buf.getvalue()


def _files(data: bytes | None = None) -> dict[str, tuple[str, bytes, str]]:
    return {"photo": ("p.jpg", data if data is not None else _jpeg(), "image/jpeg")}


@pytest.fixture(autouse=True)
def _enable_chat_photos() -> None:
    """Фича за флагом (раскатка: бэк off → OTA → on). В тестах включаем принудительно.

    Настройки правятся мутацией синглтона `get_settings()` — тот же приём, что в остальных
    тестах; `cache_clear()` тут нельзя, он снёс бы оверрайды соседей.
    """
    settings = get_settings()
    before = settings.chat_photos_enabled
    settings.chat_photos_enabled = True
    yield
    settings.chat_photos_enabled = before


async def _user(sm: async_sessionmaker[AsyncSession], phone: str, **kw: object) -> int:
    async with sm() as s, s.begin():
        u = User(phone=phone, name="Аня", city="kazan", **kw)
        s.add(u)
        await s.flush()
        return u.id


async def _deal(
    sm: async_sessionmaker[AsyncSession],
    *,
    giver: int,
    receiver: int,
    status: DealStatus = DealStatus.AGREED,
    created_at: datetime | None = None,
    **deal_kw: object,
) -> int:
    async with sm() as s, s.begin():
        c = Category(key="DRESSES", name="Платья", base_price_points=9)
        s.add(c)
        await s.flush()
        item = Item(
            owner_id=giver,
            category_id=c.id,
            photos=["items/x.jpg"],
            title="Платье",
            status=ItemStatus.RESERVED,
        )
        s.add(item)
        await s.flush()
        deal = Deal(
            item_id=item.id, giver_id=giver, receiver_id=receiver, status=status, **deal_kw
        )
        s.add(deal)
        await s.flush()
        if created_at is not None:
            deal.created_at = created_at
        return deal.id


# ───────────────────────────────── отправка ──────────────────────────────────


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "status", [DealStatus.AGREED, DealStatus.GIVER_CONFIRMED, DealStatus.DISPUTED]
)
async def test_send_photo_in_live_deal(
    api: httpx.AsyncClient,
    sm: async_sessionmaker[AsyncSession],
    mem_storage: MemoryStorageProvider,
    status: DealStatus,
) -> None:
    """Писать можно во всех живых статусах. В DISPUTED — особенно: там стороны догружают
    контекст модератору, и это главный выигрыш эпика."""
    g = await _user(sm, f"+7999100{status.value[:2]}01")
    r = await _user(sm, f"+7999100{status.value[:2]}02")
    did = await _deal(sm, giver=g, receiver=r, status=status)

    resp = await api.post(
        f"/deals/{did}/chat/photo",
        headers=_auth(r),
        files=_files(),
        data={"client_message_id": "abcdef123456", "caption": "вот подъезд"},
    )
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert body["image_status"] == "ready"
    assert body["image_url"] and body["text"] == "вот подъезд"
    assert body["image_w"] and body["image_h"]
    assert len(mem_storage.store) == 1
    assert next(iter(mem_storage.store)).startswith("chat/")


@pytest.mark.asyncio
async def test_photo_only_message_has_no_text(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    """Фото без подписи — обычный случай: text приходит null, а не пустой строкой."""
    g = await _user(sm, "+79991001101")
    r = await _user(sm, "+79991001102")
    did = await _deal(sm, giver=g, receiver=r)

    resp = await api.post(
        f"/deals/{did}/chat/photo",
        headers=_auth(g),
        files=_files(),
        data={"client_message_id": "photoonly001"},
    )
    assert resp.status_code == 201
    assert resp.json()["text"] is None


@pytest.mark.asyncio
async def test_exif_is_stripped_before_storage(
    api: httpx.AsyncClient,
    sm: async_sessionmaker[AsyncSession],
    mem_storage: MemoryStorageProvider,
) -> None:
    """Фото из чата снимают дома или у подъезда — это самая GPS-нагруженная поверхность
    продукта. В бакет обязаны лечь байты без EXIF."""
    g = await _user(sm, "+79991001201")
    r = await _user(sm, "+79991001202")
    did = await _deal(sm, giver=g, receiver=r)
    raw = _jpeg(with_exif=True)
    assert 0x0110 in Image.open(io.BytesIO(raw)).getexif()  # sanity: на входе EXIF есть

    resp = await api.post(
        f"/deals/{did}/chat/photo",
        headers=_auth(g),
        files=_files(raw),
        data={"client_message_id": "exifcase0001"},
    )
    assert resp.status_code == 201
    stored = next(iter(mem_storage.store.values()))
    assert 0x0110 not in Image.open(io.BytesIO(stored)).getexif()


@pytest.mark.asyncio
async def test_terminal_deal_rejects_and_leaves_no_orphan(
    api: httpx.AsyncClient,
    sm: async_sessionmaker[AsyncSession],
    mem_storage: MemoryStorageProvider,
) -> None:
    """Сделка закрыта → 422 И объект в хранилище не остался: компенсация обязана снести то,
    что уже успело лечь до отказа транзакции."""
    g = await _user(sm, "+79991001301")
    r = await _user(sm, "+79991001302")
    did = await _deal(sm, giver=g, receiver=r, status=DealStatus.COMPLETED)

    resp = await api.post(
        f"/deals/{did}/chat/photo",
        headers=_auth(g),
        files=_files(),
        data={"client_message_id": "closeddeal01"},
    )
    assert resp.status_code == 422
    assert resp.json()["error"] == "deal_closed"
    assert mem_storage.store == {}


@pytest.mark.asyncio
async def test_stranger_gets_404_and_uploads_nothing(
    api: httpx.AsyncClient,
    sm: async_sessionmaker[AsyncSession],
    mem_storage: MemoryStorageProvider,
) -> None:
    """Не участник — 404 (анти-энум, не 403) и ни байта в хранилище."""
    g = await _user(sm, "+79991001401")
    r = await _user(sm, "+79991001402")
    outsider = await _user(sm, "+79991001403")
    did = await _deal(sm, giver=g, receiver=r)

    resp = await api.post(
        f"/deals/{did}/chat/photo",
        headers=_auth(outsider),
        files=_files(),
        data={"client_message_id": "outsider0001"},
    )
    assert resp.status_code == 404
    assert mem_storage.store == {}


@pytest.mark.asyncio
async def test_retry_with_same_client_id_is_idempotent(
    api: httpx.AsyncClient,
    sm: async_sessionmaker[AsyncSession],
    mem_storage: MemoryStorageProvider,
) -> None:
    """Потерянный ответ по сотовой сети — норма. Повтор возвращает ТО ЖЕ сообщение (200),
    а не создаёт второе."""
    g = await _user(sm, "+79991001501")
    r = await _user(sm, "+79991001502")
    did = await _deal(sm, giver=g, receiver=r)
    payload = {"client_message_id": "retrysame001"}

    first = await api.post(
        f"/deals/{did}/chat/photo", headers=_auth(r), files=_files(), data=payload
    )
    second = await api.post(
        f"/deals/{did}/chat/photo", headers=_auth(r), files=_files(), data=payload
    )
    assert first.status_code == 201
    assert second.status_code == 200
    assert second.json()["id"] == first.json()["id"]
    async with sm() as s:
        rows = (await s.scalars(select(ChatMessage).where(ChatMessage.deal_id == did))).all()
    assert len([m for m in rows if m.image_key]) == 1
    assert len(mem_storage.store) == 1


@pytest.mark.asyncio
async def test_rate_limit_blocks_the_burst(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    """Ручка чата не была лимитирована вообще — с 8-мегабайтным аплоадом это способ травли."""
    g = await _user(sm, "+79991001601")
    r = await _user(sm, "+79991001602")
    did = await _deal(sm, giver=g, receiver=r)
    settings = get_settings()

    codes = []
    for i in range(settings.chat_photo_burst_per_min + 1):
        resp = await api.post(
            f"/deals/{did}/chat/photo",
            headers=_auth(g),
            files=_files(),
            data={"client_message_id": f"burst{i:08d}"},
        )
        codes.append(resp.status_code)
    assert codes[:-1] == [201] * settings.chat_photo_burst_per_min
    assert codes[-1] == 429


@pytest.mark.asyncio
async def test_empty_message_is_impossible_at_db_level(
    sm: async_sessionmaker[AsyncSession],
) -> None:
    """CHECK, а не только валидация схемы: «фото без подписи» не должно закодироваться
    пустой строкой и сломать рендер с транскриптом."""
    g = await _user(sm, "+79991001701")
    r = await _user(sm, "+79991001702")
    did = await _deal(sm, giver=g, receiver=r)
    with pytest.raises(IntegrityError):
        async with sm() as s, s.begin():
            s.add(ChatMessage(deal_id=did, sender_id=g, text=None))


# ───────────────────────── жалоба скрывает кадр ──────────────────────────────


@pytest.mark.asyncio
async def test_report_hides_photo_from_both_participants(
    api: httpx.AsyncClient,
    sm: async_sessionmaker[AsyncSession],
    mem_storage: MemoryStorageProvider,
) -> None:
    """С момента жалобы ссылка не выдаётся НИКОМУ из участников — включая отправителя.
    Объект при этом жив: жалоба не должна быть способом стереть улику."""
    g = await _user(sm, "+79991002101")
    r = await _user(sm, "+79991002102")
    did = await _deal(sm, giver=g, receiver=r)
    sent = await api.post(
        f"/deals/{did}/chat/photo",
        headers=_auth(g),
        files=_files(),
        data={"client_message_id": "tobereport01"},
    )
    mid = sent.json()["id"]

    reported = await api.post(
        f"/users/{g}/report",
        headers=_auth(r),
        json={"reason": UserReportReason.INAPPROPRIATE_CONTENT.value, "source_message_id": mid},
    )
    assert reported.status_code == 204

    for uid in (r, g):
        page = await api.get(f"/deals/{did}/chat", headers=_auth(uid))
        msg = next(m for m in page.json() if m["id"] == mid)
        assert msg["image_status"] == "hidden", f"user {uid} still sees the photo"
        assert msg["image_url"] is None
    assert len(mem_storage.store) == 1  # объект на месте — он улика

    async with sm() as s:
        report = (await s.scalars(select(UserReport))).one()
    assert report.source_message_id == mid
    assert report.source_deal_id == did


@pytest.mark.asyncio
async def test_report_on_someone_elses_message_is_404(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    """Жалоба должна указывать на сообщение ТОГО, на кого жалуются, и из СВОЕЙ сделки —
    иначе перебором можно выяснять, какие сообщения существуют и кто их писал."""
    g = await _user(sm, "+79991002201")
    r = await _user(sm, "+79991002202")
    outsider = await _user(sm, "+79991002203")
    did = await _deal(sm, giver=g, receiver=r)
    sent = await api.post(
        f"/deals/{did}/chat/photo",
        headers=_auth(g),
        files=_files(),
        data={"client_message_id": "foreignmsg01"},
    )
    mid = sent.json()["id"]

    # чужак вообще не участник этой сделки
    resp = await api.post(
        f"/users/{g}/report",
        headers=_auth(outsider),
        json={"reason": UserReportReason.INAPPROPRIATE_CONTENT.value, "source_message_id": mid},
    )
    assert resp.status_code == 404
    # участник, но целится не в автора сообщения
    resp2 = await api.post(
        f"/users/{r}/report",
        headers=_auth(g),
        json={"reason": UserReportReason.INAPPROPRIATE_CONTENT.value, "source_message_id": mid},
    )
    assert resp2.status_code == 404


@pytest.mark.asyncio
async def test_yesterday_pair_report_does_not_swallow_todays_photo_report(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    """Дедуп по паре молча глотает повтор в 24ч. Для фото это было бы дырой: строка жалобы —
    единственное, что скрывает кадр, и вчерашняя жалоба на человека не должна её съесть."""
    g = await _user(sm, "+79991002301")
    r = await _user(sm, "+79991002302")
    did = await _deal(sm, giver=g, receiver=r)
    first = await api.post(
        f"/users/{g}/report", headers=_auth(r), json={"reason": UserReportReason.SPAM.value}
    )
    assert first.status_code == 204

    sent = await api.post(
        f"/deals/{did}/chat/photo",
        headers=_auth(g),
        files=_files(),
        data={"client_message_id": "afterreport1"},
    )
    mid = sent.json()["id"]
    second = await api.post(
        f"/users/{g}/report",
        headers=_auth(r),
        json={"reason": UserReportReason.INAPPROPRIATE_CONTENT.value, "source_message_id": mid},
    )
    assert second.status_code == 204

    page = await api.get(f"/deals/{did}/chat", headers=_auth(r))
    msg = next(m for m in page.json() if m["id"] == mid)
    assert msg["image_status"] == "hidden"


# ──────────────────────── модераторский контур ───────────────────────────────


@pytest.mark.asyncio
async def test_moderator_sees_photos_only_with_a_trigger(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    """Текст транскрипта модератор видит всегда, фото — только при поводе (спор/жалоба).
    Без повода ссылка не выписывается: «не показали» и «не выдали ссылку» — разные вещи."""
    mod = await _user(sm, "+79991003101", is_moderator=True)
    g = await _user(sm, "+79991003102")
    r = await _user(sm, "+79991003103")
    quiet = await _deal(sm, giver=g, receiver=r)
    sent = await api.post(
        f"/deals/{quiet}/chat/photo",
        headers=_auth(g),
        files=_files(),
        data={"client_message_id": "nodispute001"},
    )
    mid = sent.json()["id"]

    detail = (await api.get(f"/admin/deals/{quiet}", headers=_auth(mod))).json()
    assert detail["photo_access_trigger"] is None
    hidden = next(m for m in detail["messages"] if m["id"] == mid)
    assert hidden["image_status"] == "hidden" and hidden["image_url"] is None

    # спор открылся — повод появился
    async with sm() as s, s.begin():
        deal = await s.get(Deal, quiet)
        assert deal is not None
        deal.status = DealStatus.DISPUTED
        deal.disputed_at = datetime.now(UTC)

    detail2 = (await api.get(f"/admin/deals/{quiet}", headers=_auth(mod))).json()
    assert detail2["photo_access_trigger"] == "dispute"
    shown = next(m for m in detail2["messages"] if m["id"] == mid)
    assert shown["image_status"] == "ready" and shown["image_url"]


@pytest.mark.asyncio
async def test_moderator_sees_photo_hidden_from_participants(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    """Скрытие по жалобе не должно ослеплять модератора — иначе жалоба становится способом
    спрятать улику от того, кто её разбирает."""
    mod = await _user(sm, "+79991003201", is_moderator=True)
    g = await _user(sm, "+79991003202")
    r = await _user(sm, "+79991003203")
    did = await _deal(sm, giver=g, receiver=r)
    sent = await api.post(
        f"/deals/{did}/chat/photo",
        headers=_auth(g),
        files=_files(),
        data={"client_message_id": "modseesit01"},
    )
    mid = sent.json()["id"]
    await api.post(
        f"/users/{g}/report",
        headers=_auth(r),
        json={"reason": UserReportReason.INAPPROPRIATE_CONTENT.value, "source_message_id": mid},
    )

    detail = (await api.get(f"/admin/deals/{did}", headers=_auth(mod))).json()
    assert detail["photo_access_trigger"] == "report"
    msg = next(m for m in detail["messages"] if m["id"] == mid)
    assert msg["image_status"] == "ready" and msg["image_url"]


@pytest.mark.asyncio
async def test_moderator_removes_photo_leaving_the_message(
    api: httpx.AsyncClient,
    sm: async_sessionmaker[AsyncSession],
    mem_storage: MemoryStorageProvider,
) -> None:
    """Иммутабельность — про сообщение, не про бинарник. Строка и подпись остаются уликой,
    объект уходит. Повтор — тоже 204."""
    mod = await _user(sm, "+79991003301", is_moderator=True)
    g = await _user(sm, "+79991003302")
    r = await _user(sm, "+79991003303")
    did = await _deal(sm, giver=g, receiver=r)
    sent = await api.post(
        f"/deals/{did}/chat/photo",
        headers=_auth(g),
        files=_files(),
        data={"client_message_id": "removeme0001", "caption": "подпись"},
    )
    mid = sent.json()["id"]

    gone = await api.delete(f"/admin/chat-messages/{mid}/photo", headers=_auth(mod))
    assert gone.status_code == 204
    assert mem_storage.store == {}
    again = await api.delete(f"/admin/chat-messages/{mid}/photo", headers=_auth(mod))
    assert again.status_code == 204  # идемпотентно

    page = await api.get(f"/deals/{did}/chat", headers=_auth(r))
    msg = next(m for m in page.json() if m["id"] == mid)
    assert msg["image_status"] == "removed"
    assert msg["image_url"] is None
    assert msg["text"] == "подпись"  # улика остаётся


# ────────────────────────────── ретеншн ──────────────────────────────────────


@pytest.mark.asyncio
async def test_photos_of_an_abandoned_live_deal_still_get_purged(
    api: httpx.AsyncClient,
    sm: async_sessionmaker[AsyncSession],
    mem_storage: MemoryStorageProvider,
) -> None:
    """D-142: у брошенной ЖИВОЙ сделки якоря ретеншна не было вовсе.

    До снятия таймаута T5 сделка в AGREED не могла прожить дольше 72 часов и гарантированно
    становилась терминальной. После D-141 она живёт вечно — и фото такой переписки доживали до
    ГОДОВОГО потолка вместо тридцати дней. Сделка, в которой за месяц никто ничего не нажал,
    доказательной ценности не несёт, а лица и интерьеры квартир в ней лежат ровно те же."""
    g = await _user(sm, "+79991004201")
    r = await _user(sm, "+79991004202")
    did = await _deal(sm, giver=g, receiver=r)
    await api.post(
        f"/deals/{did}/chat/photo",
        headers=_auth(g),
        files=_files(),
        data={"client_message_id": "abandoned001", "caption": "вот она"},
    )
    async with sm() as s, s.begin():
        deal = await s.get(Deal, did)
        assert deal is not None
        deal.status = DealStatus.AGREED  # никто ничего не нажал
        deal.accepted_at = datetime.now(UTC) - timedelta(days=31)
        # Якорь — последняя АКТИВНОСТЬ: без сдвига сообщений сделка считалась бы живой беседой.
        await s.execute(
            update(ChatMessage)
            .where(ChatMessage.deal_id == did)
            .values(created_at=datetime.now(UTC) - timedelta(days=31))
        )

    assert await retention.purge_chat_photos(sm, mem_storage, settings=get_settings()) == 1
    assert mem_storage.store == {}


@pytest.mark.asyncio
async def test_a_fresh_live_deal_keeps_its_photos(
    api: httpx.AsyncClient,
    sm: async_sessionmaker[AsyncSession],
    mem_storage: MemoryStorageProvider,
) -> None:
    """Контроль к предыдущему: живая сделка, где люди ещё договариваются, кадры не теряет.

    Проверяется именно ЯКОРЬ ПО АКТИВНОСТИ: сделка принята давно, но переписка свежая — значит
    пара не бросила её, а долго договаривается, и вырывать кадры из живого разговора нельзя."""
    g = await _user(sm, "+79991004203")
    r = await _user(sm, "+79991004204")
    did = await _deal(sm, giver=g, receiver=r)
    await api.post(
        f"/deals/{did}/chat/photo",
        headers=_auth(g),
        files=_files(),
        data={"client_message_id": "freshdeal001", "caption": "вот она"},
    )
    async with sm() as s, s.begin():
        deal = await s.get(Deal, did)
        assert deal is not None
        deal.status = DealStatus.AGREED
        deal.accepted_at = datetime.now(UTC) - timedelta(days=40)  # принята давно…

    # …но переписка свежая: сообщение только что отправлено ручкой выше.
    assert await retention.purge_chat_photos(sm, mem_storage, settings=get_settings()) == 0
    assert mem_storage.store != {}


@pytest.mark.asyncio
async def test_photos_purge_three_times_earlier_than_text(
    api: httpx.AsyncClient,
    sm: async_sessionmaker[AsyncSession],
    mem_storage: MemoryStorageProvider,
) -> None:
    """Фото — 30 дней, текст — 90 (ст. 5 ч. 7). На 31-й день кадра нет ни в хранилище, ни в
    выдаче, а сообщение ещё живо."""
    g = await _user(sm, "+79991004101")
    r = await _user(sm, "+79991004102")
    did = await _deal(sm, giver=g, receiver=r)
    sent = await api.post(
        f"/deals/{did}/chat/photo",
        headers=_auth(g),
        files=_files(),
        data={"client_message_id": "oldphoto0001", "caption": "было"},
    )
    mid = sent.json()["id"]
    async with sm() as s, s.begin():
        deal = await s.get(Deal, did)
        assert deal is not None
        deal.status = DealStatus.COMPLETED
        deal.receiver_confirmed_at = datetime.now(UTC) - timedelta(days=31)

    n = await retention.purge_chat_photos(sm, mem_storage, settings=get_settings())
    assert n == 1
    assert mem_storage.store == {}
    assert await retention.purge_chat_photos(sm, mem_storage, settings=get_settings()) == 0

    async with sm() as s:
        msg = await s.get(ChatMessage, mid)
    assert msg is not None and msg.image_key is None
    assert msg.image_removed_at is not None
    assert msg.image_removed_by is None  # NULL = срок хранения, не модератор
    assert msg.text == "было"


@pytest.mark.asyncio
async def test_purge_chats_takes_the_objects_with_it(
    api: httpx.AsyncClient,
    sm: async_sessionmaker[AsyncSession],
    mem_storage: MemoryStorageProvider,
) -> None:
    """Строки уносят ключи с собой. Иначе объект переживёт удалённую переписку навсегда, и
    опубликованная Политика начнёт врать."""
    g = await _user(sm, "+79991004201")
    r = await _user(sm, "+79991004202")
    did = await _deal(sm, giver=g, receiver=r)
    await api.post(
        f"/deals/{did}/chat/photo",
        headers=_auth(g),
        files=_files(),
        data={"client_message_id": "purgewhole1"},
    )
    async with sm() as s, s.begin():
        deal = await s.get(Deal, did)
        assert deal is not None
        deal.status = DealStatus.COMPLETED
        deal.receiver_confirmed_at = datetime.now(UTC) - timedelta(days=91)

    n = await retention.purge_chats(
        sm, mem_storage, days=90, hard_max_days=365, batch=100
    )
    assert n == 1
    assert mem_storage.store == {}


@pytest.mark.asyncio
async def test_open_report_holds_the_purge(
    api: httpx.AsyncClient,
    sm: async_sessionmaker[AsyncSession],
    mem_storage: MemoryStorageProvider,
) -> None:
    """Legal hold: пока жалоба не разобрана, автоматическое удаление не трогает переписку —
    иначе улика исчезает по расписанию раньше, чем модератор до неё дошёл."""
    g = await _user(sm, "+79991004301")
    r = await _user(sm, "+79991004302")
    did = await _deal(sm, giver=g, receiver=r)
    sent = await api.post(
        f"/deals/{did}/chat/photo",
        headers=_auth(g),
        files=_files(),
        data={"client_message_id": "holdme00001"},
    )
    await api.post(
        f"/users/{g}/report",
        headers=_auth(r),
        json={
            "reason": UserReportReason.INAPPROPRIATE_CONTENT.value,
            "source_message_id": sent.json()["id"],
        },
    )
    async with sm() as s, s.begin():
        deal = await s.get(Deal, did)
        assert deal is not None
        deal.status = DealStatus.COMPLETED
        deal.receiver_confirmed_at = datetime.now(UTC) - timedelta(days=91)

    assert await retention.purge_chat_photos(sm, mem_storage, settings=get_settings()) == 0
    assert await retention.purge_chats(
        sm, mem_storage, days=90, hard_max_days=365, batch=100
    ) == 0
    assert len(mem_storage.store) == 1

    # разобрали — hold снят
    async with sm() as s, s.begin():
        report = (await s.scalars(select(UserReport))).one()
        report.resolved_at = datetime.now(UTC)
    assert await retention.purge_chat_photos(sm, mem_storage, settings=get_settings()) == 1


@pytest.mark.asyncio
async def test_hard_cap_purges_a_deal_stuck_in_dispute(
    api: httpx.AsyncClient,
    sm: async_sessionmaker[AsyncSession],
    mem_storage: MemoryStorageProvider,
) -> None:
    """Сделка, зависшая в DISPUTED, якоря не имеет и не пуржится никогда. Год — это уже не
    идущее разбирательство, а брошенная строка с лицами и интерьером внутри."""
    g = await _user(sm, "+79991004401")
    r = await _user(sm, "+79991004402")
    did = await _deal(sm, giver=g, receiver=r, status=DealStatus.DISPUTED)
    await api.post(
        f"/deals/{did}/chat/photo",
        headers=_auth(g),
        files=_files(),
        data={"client_message_id": "stuckdispute"},
    )
    async with sm() as s, s.begin():
        deal = await s.get(Deal, did)
        assert deal is not None
        deal.disputed_at = datetime.now(UTC) - timedelta(days=400)
        deal.created_at = datetime.now(UTC) - timedelta(days=400)

    assert await retention.purge_chat_photos(sm, mem_storage, settings=get_settings()) == 1
    assert mem_storage.store == {}


@pytest.mark.asyncio
async def test_orphan_sweep_spares_fresh_objects(
    sm: async_sessionmaker[AsyncSession], mem_storage: MemoryStorageProvider
) -> None:
    """Второй эшелон: объект лёг, строка не появилась (процесс умер между put и коммитом).
    Порог по возрасту обязателен — иначе свип снесёт кадр, который прямо сейчас грузится."""
    await mem_storage.put("chat/old-orphan.jpg", b"x", "image/jpeg")
    await mem_storage.put("chat/fresh-orphan.jpg", b"y", "image/jpeg")
    mem_storage.put_at["chat/old-orphan.jpg"] = datetime.now(UTC) - timedelta(days=50)

    purged = await retention.purge_orphan_chat_photos(sm, mem_storage, days=40, batch=100)
    assert purged == 1
    assert "chat/old-orphan.jpg" not in mem_storage.store
    assert "chat/fresh-orphan.jpg" in mem_storage.store


@pytest.mark.asyncio
async def test_orphan_sweep_spares_referenced_objects(
    api: httpx.AsyncClient,
    sm: async_sessionmaker[AsyncSession],
    mem_storage: MemoryStorageProvider,
) -> None:
    """Старый объект, на который ССЫЛАЕТСЯ живое сообщение, свип трогать не имеет права —
    у переписки своё окно, и оно длиннее порога сирот."""
    g = await _user(sm, "+79991004501")
    r = await _user(sm, "+79991004502")
    did = await _deal(sm, giver=g, receiver=r)
    await api.post(
        f"/deals/{did}/chat/photo",
        headers=_auth(g),
        files=_files(),
        data={"client_message_id": "referenced01"},
    )
    key = next(iter(mem_storage.store))
    mem_storage.put_at[key] = datetime.now(UTC) - timedelta(days=50)

    assert await retention.purge_orphan_chat_photos(sm, mem_storage, days=40, batch=100) == 0
    assert key in mem_storage.store
