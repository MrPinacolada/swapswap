"""D-137: мост «шкаф → лента» — `POST /items` с `wardrobe_item_id` (FR-2/FR-3/FR-4/FR-7).

Главная проверка файла — ту ли КАРТИНКУ мы публикуем. У вещи с готовой вырезкой (`bg_status=DONE`
+ живой `cutout_photo_key`) выдача гардероба отдаёт в `photo` именно вырезку — PNG с альфой, — и
любая реализация, взявшая её, залила бы в ленту прозрачный силуэт. Это был единственный BLOCK
BA-гейта, поэтому тест сравнивает БАЙТЫ: опубликованный кадр обязан прийти от оригинала.
"""

from __future__ import annotations

import io
from datetime import UTC, datetime

import httpx
import pytest
from PIL import Image, ImageStat
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import get_settings
from app.core.security import create_access_token
from app.models.analytics_event import AnalyticsEvent
from app.models.category import Category
from app.models.deal import Deal
from app.models.enums import (
    BgStatus,
    DealStatus,
    ItemStatus,
    WardrobeSourceType,
)
from app.models.item import Item
from app.models.user import User
from app.models.wardrobe_item import WardrobeItem
from app.services.storage import MemoryStorageProvider


def _auth(user_id: int) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_access_token(user_id)}"}


def _jpeg(color: tuple[int, int, int], size: tuple[int, int] = (240, 180)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", size, color).save(buf, "JPEG")
    return buf.getvalue()


def _png_with_alpha() -> bytes:
    """Вырезка, как её кладёт воркер удаления фона: RGBA-PNG с прозрачностью."""
    buf = io.BytesIO()
    Image.new("RGBA", (240, 180), (10, 200, 10, 0)).save(buf, "PNG")
    return buf.getvalue()


def _mean_rgb(data: bytes) -> tuple[int, int, int]:
    """Средний цвет кадра. Сравнивать байты в лоб нельзя: копия проходит ТОТ ЖЕ пайплайн, что
    мультипарт (ресайз + перекодирование JPEG q=85), и побайтово с исходником не совпадёт. Цвет
    переживает и то и другое, а перепутанные кадры различает надёжно — они разного цвета."""
    with Image.open(io.BytesIO(data)) as img:
        r, g, b = ImageStat.Stat(img.convert("RGB")).mean
    return round(r), round(g), round(b)


def _close(a: tuple[int, int, int], b: tuple[int, int, int], tol: int = 8) -> bool:
    return all(abs(x - y) <= tol for x, y in zip(a, b, strict=True))


@pytest.fixture
def enable_wardrobe(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_settings(), "wardrobe_enabled", True)


async def _user(sm: async_sessionmaker[AsyncSession], phone: str) -> int:
    async with sm() as s, s.begin():
        u = User(phone=phone, name="Аня", district="Хамовники", trans_border_consent=True)
        s.add(u)
        await s.flush()
        return u.id


async def _category(sm: async_sessionmaker[AsyncSession], key: str = "TOPS_SWEATERS") -> int:
    async with sm() as s, s.begin():
        c = Category(key=key, name="Свитеры", base_price_points=6, group_key="TOPS")
        s.add(c)
        await s.flush()
        return c.id


async def _cut_out_own_item(
    sm: async_sessionmaker[AsyncSession], storage: MemoryStorageProvider, user_id: int
) -> tuple[int, bytes]:
    """Своя вещь с ГОТОВОЙ вырезкой: `display_key` отдаёт PNG с альфой, оригинал — JPEG.

    Ровно та конфигурация, на которой ошибка «опубликовали вырезку» и проявилась бы. Возвращает
    (id вещи шкафа, байты ОРИГИНАЛА)."""
    original = _jpeg((180, 60, 60))
    orig_key = f"wardrobe/orig-{user_id}.jpg"
    cutout_key = f"wardrobe/cut-{user_id}.png"
    await storage.put(orig_key, original, "image/jpeg")
    await storage.put(cutout_key, _png_with_alpha(), "image/png")
    async with sm() as s, s.begin():
        wi = WardrobeItem(
            user_id=user_id,
            source_type=WardrobeSourceType.OWN,
            original_photo_key=orig_key,
            cutout_photo_key=cutout_key,
            bg_status=BgStatus.DONE,
            group_key="TOPS",
            title="Свитер",
        )
        s.add(wi)
        await s.flush()
        return wi.id, original


async def _publish(
    api: httpx.AsyncClient,
    uid: int,
    cid: int,
    wi_id: int | None,
    *,
    photos: list[tuple[str, tuple[str, bytes, str]]] | None = None,
) -> httpx.Response:
    data: dict[str, str] = {
        "category_id": str(cid),
        "title": "Тёплый свитер",
        "declared_condition": "GOOD",
    }
    if wi_id is not None:
        data["wardrobe_item_id"] = str(wi_id)
    return await api.post("/items", data=data, files=photos or [], headers=_auth(uid))


async def _item(sm: async_sessionmaker[AsyncSession], item_id: int) -> Item:
    async with sm() as s:
        it = await s.get(Item, item_id)
        assert it is not None
        return it


async def _wi(sm: async_sessionmaker[AsyncSession], wi_id: int) -> WardrobeItem:
    async with sm() as s:
        wi = await s.get(WardrobeItem, wi_id)
        assert wi is not None
        return wi


async def _set_item_status(
    sm: async_sessionmaker[AsyncSession], item_id: int, status: ItemStatus
) -> None:
    async with sm() as s, s.begin():
        it = await s.get(Item, item_id)
        assert it is not None
        it.status = status


# ── FR-2: публикуется ОРИГИНАЛ, не вырезка ───────────────────────────────────────────────────


async def test_publishes_the_original_not_the_cutout(
    api: httpx.AsyncClient,
    sm: async_sessionmaker[AsyncSession],
    mem_storage: MemoryStorageProvider,
    enqueued: list[int],
    enable_wardrobe: None,
) -> None:
    """Единственный BLOCK BA-гейта, проверенный по байтам.

    Сравнивается не ключ и не размер, а сам КАДР: копия проходит тот же пайплайн, что мультипарт
    (ресайз/EXIF-strip/перекодирование), поэтому побайтово с исходником она не совпадает — а вот с
    результатом того же пайплайна над ОРИГИНАЛОМ обязана совпасть. Вырезка при этом RGBA-PNG, и
    отличается она не оттенком, а наличием альфы.
    """
    uid = await _user(sm, "+79995552001")
    cid = await _category(sm)
    wi_id, original = await _cut_out_own_item(sm, mem_storage, uid)

    r = await _publish(api, uid, cid, wi_id)
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["status"] == "PENDING", "публикация из шкафа идёт через ту же модерацию"
    assert enqueued == [body["id"]], "модерация обязана быть поставлена ровно один раз"

    item = await _item(sm, body["id"])
    assert len(item.photos) == 1 and item.photos[0].startswith("items/"), item.photos
    published = mem_storage.store[item.photos[0]]
    with Image.open(io.BytesIO(published)) as img:
        assert img.format == "JPEG", "в ленту уехал PNG — это вырезка, а не оригинал"
        assert img.mode == "RGB", "у опубликованного кадра альфа-канал — значит взяли вырезку"
    assert _close(_mean_rgb(published), _mean_rgb(original)), "опубликован не тот кадр"


async def test_provenance_is_written_in_the_same_transaction(
    api: httpx.AsyncClient,
    sm: async_sessionmaker[AsyncSession],
    mem_storage: MemoryStorageProvider,
    enable_wardrobe: None,
) -> None:
    """FR-3: `published_item_id` виден в БД сразу после 201, без второго запроса от клиента.

    PATCH-после отклонён BA: обрыв между двумя запросами теряет связь навсегда, а публиковать
    второй раз человек не станет — то есть ни бэнда «Отдана», ни подписи «на проверке» у него уже
    не будет никогда."""
    uid = await _user(sm, "+79995552002")
    cid = await _category(sm)
    wi_id, _ = await _cut_out_own_item(sm, mem_storage, uid)

    r = await _publish(api, uid, cid, wi_id)
    assert r.status_code == 201, r.text
    assert (await _wi(sm, wi_id)).published_item_id == r.json()["id"]


async def test_extra_shots_are_added_to_the_wardrobe_frame_not_instead_of_it(
    api: httpx.AsyncClient,
    sm: async_sessionmaker[AsyncSession],
    mem_storage: MemoryStorageProvider,
    enable_wardrobe: None,
) -> None:
    """D-142: человек доснял кадры прямо в черновике. Раньше кадр шкафа в этой ветке молча
    выбрасывался, хотя черновик показывает его первым слотом и подписан «можно добавить ещё
    кадры» — то есть в ленту уезжало не то, что человек видел перед отправкой.

    Кадр шкафа идёт первым: он и есть главный снимок вещи, досъёмка — дополнение (бирка, дефект,
    вид сзади). Связь со шкафом проставляется в любом случае, иначе метрика моста теряла бы именно
    тех, кто дошёл до конца формы и постарался."""
    uid = await _user(sm, "+79995552003")
    cid = await _category(sm)
    wi_id, original = await _cut_out_own_item(sm, mem_storage, uid)
    fresh = _jpeg((20, 20, 200))

    r = await _publish(api, uid, cid, wi_id, photos=[("photos", ("new.jpg", fresh, "image/jpeg"))])
    assert r.status_code == 201, r.text
    item = await _item(sm, r.json()["id"])
    assert len(item.photos) == 2, "досъёмка обязана ДОБАВИТЬСЯ, а не заменить кадр шкафа"
    assert _close(_mean_rgb(mem_storage.store[item.photos[0]]), _mean_rgb(original))
    assert _close(_mean_rgb(mem_storage.store[item.photos[1]]), _mean_rgb(fresh))
    assert (await _wi(sm, wi_id)).published_item_id == item.id


async def test_extra_shots_are_capped_and_the_wardrobe_frame_survives(
    api: httpx.AsyncClient,
    sm: async_sessionmaker[AsyncSession],
    mem_storage: MemoryStorageProvider,
    enable_wardrobe: None,
) -> None:
    """Обрезка по потолку идёт С КОНЦА: лишними оказываются последние добавленные кадры, а не
    главный снимок вещи."""
    uid = await _user(sm, "+79995552004")
    cid = await _category(sm)
    wi_id, original = await _cut_out_own_item(sm, mem_storage, uid)
    cap = get_settings().max_photos
    extra = [
        ("photos", (f"n{i}.jpg", _jpeg((10 * i, 20, 200)), "image/jpeg")) for i in range(cap)
    ]

    r = await _publish(api, uid, cid, wi_id, photos=extra)
    assert r.status_code == 201, r.text
    item = await _item(sm, r.json()["id"])
    assert len(item.photos) == cap
    assert _close(_mean_rgb(mem_storage.store[item.photos[0]]), _mean_rgb(original))


async def test_missing_photo_asks_to_rephotograph_but_storage_outage_is_a_5xx(
    api: httpx.AsyncClient,
    sm: async_sessionmaker[AsyncSession],
    mem_storage: MemoryStorageProvider,
    monkeypatch: pytest.MonkeyPatch,
    enable_wardrobe: None,
) -> None:
    """D-142: два разных исхода. Объекта НЕТ — состояние данных, честно просим переснять. Хранилище
    НЕДОСТУПНО — наш сбой, и выдавать его за действие пользователя значит просить человека чинить
    нашу поломку, а заодно прятать отказ от мониторинга: 422 не выглядит инцидентом."""
    uid = await _user(sm, "+79995552031")
    cid = await _category(sm)
    wi_id, _ = await _cut_out_own_item(sm, mem_storage, uid)

    async with sm() as s:
        wi = await s.get(WardrobeItem, wi_id)
        assert wi is not None
        key = wi.original_photo_key
    mem_storage.store.pop(key)  # ключ подчищен ретеншном
    gone = await _publish(api, uid, cid, wi_id)
    assert gone.status_code == 422
    assert gone.json()["error"] == "wardrobe_photo_unavailable"

    mem_storage.store[key] = _jpeg((180, 60, 60))

    async def _boom(_key: str) -> bytes:
        raise TimeoutError("s3 unreachable")

    monkeypatch.setattr(mem_storage, "get", _boom)
    down = await _publish(api, uid, cid, wi_id)
    assert down.status_code == 503
    assert down.json()["error"] == "storage_unavailable"


async def test_publishing_without_photos_and_without_wardrobe_item_is_422(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    """`photos` стал необязательным — и это не должно превратить «забыла фото» в 500 или в вещь
    без единого кадра. Прежний код ошибки сохранён: мобилка ловит именно его."""
    uid = await _user(sm, "+79995552004")
    cid = await _category(sm)
    r = await _publish(api, uid, cid, None)
    assert r.status_code == 422, r.text
    assert r.json()["error"] == "invalid_photos"


# ── FR-3: чьё, что и сколько раз можно публиковать ───────────────────────────────────────────


async def test_republish_over_a_rejected_publication_closes_it(
    api: httpx.AsyncClient,
    sm: async_sessionmaker[AsyncSession],
    mem_storage: MemoryStorageProvider,
    enable_wardrobe: None,
) -> None:
    """D-142: REJECTED — единственный «терминал», умеющий вернуться в ленту через пересдачу.
    Пока шкаф считал такую публикацию законченной, человек мог получить ДВЕ живые карточки на один
    предмет: новую из шкафа и починенную старую. По второй придёт заявка, на принятие заморозятся
    чужие баллы, а отдавать будет нечего."""
    owner = await _user(sm, "+79995552021")
    cid = await _category(sm)
    wi_id, _ = await _cut_out_own_item(sm, mem_storage, owner)

    first = await _publish(api, owner, cid, wi_id)
    assert first.status_code == 201, first.text
    item_a = first.json()["id"]
    async with sm() as s, s.begin():
        row = await s.get(Item, item_a)
        assert row is not None
        row.status = ItemStatus.REJECTED

    second = await _publish(api, owner, cid, wi_id)
    assert second.status_code == 201, second.text
    item_b = second.json()["id"]
    assert item_b != item_a

    async with sm() as s:
        a = await s.get(Item, item_a)
        assert a is not None and a.status == ItemStatus.WITHDRAWN  # вытеснена, не воскреснет
        wi = await s.get(WardrobeItem, wi_id)
        assert wi is not None and wi.published_item_id == item_b
        assert await s.scalar(select(func.count()).select_from(Item)) == 2


async def test_rejected_publication_reports_its_remaining_attempts(
    api: httpx.AsyncClient,
    sm: async_sessionmaker[AsyncSession],
    mem_storage: MemoryStorageProvider,
    enable_wardrobe: None,
) -> None:
    """D-142: по этому числу шторка выбирает между «увести чинить» и «отдать заново». У живой и у
    закрытой публикации чинить нечего — там None, иначе число значило бы другое."""
    owner = await _user(sm, "+79995552024")
    cid = await _category(sm)
    wi_id, _ = await _cut_out_own_item(sm, mem_storage, owner)
    item_a = (await _publish(api, owner, cid, wi_id)).json()["id"]

    live = (await api.get("/wardrobe/items?envelope=1", headers=_auth(owner))).json()["items"][0]
    assert live["published_resubmits_left"] is None  # PENDING — чинить нечего

    async with sm() as s, s.begin():
        row = await s.get(Item, item_a)
        assert row is not None
        row.status = ItemStatus.REJECTED
        row.resubmit_count = 1

    body = (await api.get("/wardrobe/items?envelope=1", headers=_auth(owner))).json()
    rejected = body["items"][0]
    assert rejected["item_status"] == "REJECTED"
    assert rejected["published_resubmits_left"] == get_settings().item_max_resubmits - 1


async def test_a_superseded_publication_cannot_come_back_to_the_feed(
    api: httpx.AsyncClient,
    sm: async_sessionmaker[AsyncSession],
    mem_storage: MemoryStorageProvider,
    enable_wardrobe: None,
) -> None:
    """Смысл WITHDRAWN вместо удаления: карточка остаётся историей в «Моих вещах», но кнопка
    «Исправить и отправить снова» гаснет — пересдача пускает обратно только ACTIVE, REJECTED и
    NEEDS_REVIEW."""
    owner = await _user(sm, "+79995552022")
    cid = await _category(sm)
    wi_id, _ = await _cut_out_own_item(sm, mem_storage, owner)

    first = await _publish(api, owner, cid, wi_id)
    item_a = first.json()["id"]
    async with sm() as s, s.begin():
        row = await s.get(Item, item_a)
        assert row is not None
        row.status = ItemStatus.REJECTED
    assert (await _publish(api, owner, cid, wi_id)).status_code == 201

    again = await api.post(
        f"/items/{item_a}/resubmit",
        headers=_auth(owner),
        data={"category_id": str(cid), "title": "Тёплый свитер", "declared_condition": "GOOD"},
        files=[("photos", ("a.jpg", _jpeg((10, 20, 30)), "image/jpeg"))],
    )
    assert again.status_code == 409
    assert again.json()["error"] == "item_not_editable"


async def test_terminal_at_survives_being_superseded(
    api: httpx.AsyncClient,
    sm: async_sessionmaker[AsyncSession],
    mem_storage: MemoryStorageProvider,
    enable_wardrobe: None,
) -> None:
    """`terminal_at` отмечает, когда вещь ВЫШЛА из оборота — это случилось в момент отказа, а не
    в момент вытеснения. Перезапись сдвинула бы вещь в 72-часовой метрике ликвидности задним
    числом."""
    owner = await _user(sm, "+79995552023")
    cid = await _category(sm)
    wi_id, _ = await _cut_out_own_item(sm, mem_storage, owner)

    item_a = (await _publish(api, owner, cid, wi_id)).json()["id"]
    stamped = datetime(2026, 1, 2, 3, 4, tzinfo=UTC)
    async with sm() as s, s.begin():
        row = await s.get(Item, item_a)
        assert row is not None
        row.status = ItemStatus.REJECTED
    # Метка ставится ВТОРОЙ транзакцией: слушатель жизненного цикла штампует `terminal_at` на
    # before_flush той же транзакции, где менялся статус, и затёр бы значение из теста.
    async with sm() as s, s.begin():
        row = await s.get(Item, item_a)
        assert row is not None
        row.terminal_at = stamped
    assert (await _publish(api, owner, cid, wi_id)).status_code == 201

    async with sm() as s:
        a = await s.get(Item, item_a)
        assert a is not None and a.terminal_at == stamped


async def test_bridge_is_closed_when_the_wardrobe_is_off(
    api: httpx.AsyncClient,
    sm: async_sessionmaker[AsyncSession],
    mem_storage: MemoryStorageProvider,
) -> None:
    """Гейт security по гардеробу 2026-09-08: мост «шкаф → лента» — единственная дверь гардероба
    вне роутера /wardrobe, и `require_wardrobe_enabled` её не закрывал. Фикстуры `enable_wardrobe`
    здесь НЕТ намеренно: проверяем поведение при выключенном флаге."""
    owner = await _user(sm, "+79995552011")
    cid = await _category(sm)
    wi_id, _ = await _cut_out_own_item(sm, mem_storage, owner)

    r = await _publish(api, owner, cid, wi_id)
    assert r.status_code == 422, r.text
    assert r.json()["error"] == "wardrobe_disabled"

    # Строки Item не появилось, провенанс не проставлен: отказ отработал ДО всякой работы.
    async with sm() as s:
        assert await s.scalar(select(func.count()).select_from(Item)) == 0
        wi = await s.get(WardrobeItem, wi_id)
        assert wi is not None and wi.published_item_id is None


async def test_disabled_bridge_answers_the_same_for_a_foreign_item(
    api: httpx.AsyncClient,
    sm: async_sessionmaker[AsyncSession],
    mem_storage: MemoryStorageProvider,
) -> None:
    """Флаг не должен становиться оракулом существования: по чужому id при выключенном гардеробе
    ответ обязан быть тем же, что и по своему, иначе разница кодов выдаёт наличие чужой вещи."""
    owner = await _user(sm, "+79995552012")
    stranger = await _user(sm, "+79995552013")
    cid = await _category(sm)
    wi_id, _ = await _cut_out_own_item(sm, mem_storage, owner)

    mine = await _publish(api, owner, cid, wi_id)
    foreign = await _publish(api, stranger, cid, wi_id)
    missing = await _publish(api, stranger, cid, 999999)
    assert mine.status_code == foreign.status_code == missing.status_code == 422
    assert mine.json()["error"] == foreign.json()["error"] == missing.json()["error"]


async def test_foreign_wardrobe_item_is_404(
    api: httpx.AsyncClient,
    sm: async_sessionmaker[AsyncSession],
    mem_storage: MemoryStorageProvider,
    enable_wardrobe: None,
) -> None:
    """404, а не 403: по чужому id нельзя даже подтвердить, что вещь существует (тот же приём,
    что в `_owned` и `get_item`)."""
    owner = await _user(sm, "+79995552005")
    stranger = await _user(sm, "+79995552006")
    cid = await _category(sm)
    wi_id, _ = await _cut_out_own_item(sm, mem_storage, owner)

    r = await _publish(api, stranger, cid, wi_id)
    assert r.status_code == 404, r.text
    assert r.json()["error"] == "not_found"

    missing = await _publish(api, owner, cid, 999999)
    assert missing.status_code == 404


async def test_imported_item_cannot_be_given_away(
    api: httpx.AsyncClient,
    sm: async_sessionmaker[AsyncSession],
    mem_storage: MemoryStorageProvider,
    enable_wardrobe: None,
) -> None:
    """§4 п.5: кандидаты моста — ТОЛЬКО свои вещи. Импорт из «Избранного» — снимок ЧУЖОЙ вещи,
    и отдать её нельзя ни при каких условиях."""
    uid = await _user(sm, "+79995552007")
    other = await _user(sm, "+79995552008")
    cid = await _category(sm)
    key = "wardrobe/imported.jpg"
    await mem_storage.put(key, _jpeg((10, 90, 10)), "image/jpeg")
    async with sm() as s, s.begin():
        src = Item(
            owner_id=other,
            category_id=cid,
            photos=["items/src.jpg"],
            title="Чужое",
            status=ItemStatus.ACTIVE,
            district="Хамовники",
        )
        s.add(src)
        await s.flush()
        wi = WardrobeItem(
            user_id=uid,
            source_type=WardrobeSourceType.FEED_ITEM,
            item_id=src.id,
            original_photo_key=key,
            group_key="TOPS",
        )
        s.add(wi)
        await s.flush()
        wi_id = wi.id

    r = await _publish(api, uid, cid, wi_id)
    assert r.status_code == 422, r.text
    assert r.json()["error"] == "wardrobe_item_not_own"


async def test_second_publish_of_a_live_item_is_409(
    api: httpx.AsyncClient,
    sm: async_sessionmaker[AsyncSession],
    mem_storage: MemoryStorageProvider,
    enable_wardrobe: None,
) -> None:
    """Инвариант FR-3: одна вещь шкафа — не более одной ЖИВОЙ публикации. Этот же гард и есть
    защита от дабл-тапа кнопки «Отдать даром»."""
    uid = await _user(sm, "+79995552009")
    cid = await _category(sm)
    wi_id, _ = await _cut_out_own_item(sm, mem_storage, uid)

    first = await _publish(api, uid, cid, wi_id)
    assert first.status_code == 201, first.text
    second = await _publish(api, uid, cid, wi_id)
    assert second.status_code == 409, second.text
    assert second.json()["error"] == "wardrobe_item_already_published"
    # Вторая вещь не создалась: гард стоит ДО работы с фото и до строки Item.
    async with sm() as s:
        assert len(list((await s.scalars(select(Item))).all())) == 1


@pytest.mark.parametrize(
    "terminal",
    [
        ItemStatus.REJECTED,
        ItemStatus.WITHDRAWN,
        ItemStatus.HANDED_OVER,
        ItemStatus.CHARITY_PENDING,
    ],
)
async def test_republish_is_allowed_after_a_terminal_status(
    api: httpx.AsyncClient,
    sm: async_sessionmaker[AsyncSession],
    mem_storage: MemoryStorageProvider,
    enable_wardrobe: None,
    terminal: ItemStatus,
) -> None:
    """Терминальная публикация ОСВОБОЖДАЕТ вещь: отклонена модерацией, снята, отдана или ушла в
    благотворительность — человек вправе отдать её ещё раз, и провенанс перезаписывается на новую.

    Параметризовано по всем четырём: список терминалов легко разъезжается с `ItemStatus`, а
    забытый в нём статус означает вещь, навсегда запертую 409-м."""
    uid = await _user(sm, "+79995552010")
    cid = await _category(sm)
    wi_id, _ = await _cut_out_own_item(sm, mem_storage, uid)

    first = await _publish(api, uid, cid, wi_id)
    assert first.status_code == 201, first.text
    await _set_item_status(sm, first.json()["id"], terminal)

    second = await _publish(api, uid, cid, wi_id)
    assert second.status_code == 201, second.text
    assert second.json()["id"] != first.json()["id"]
    # Партиал-уник `uq_wardrobe_published_item` держится: ссылка ПЕРЕЗАПИСАНА, а не задвоена.
    assert (await _wi(sm, wi_id)).published_item_id == second.json()["id"]


# ── FR-4: шкаф показывает судьбу публикации ──────────────────────────────────────────────────


async def test_wardrobe_shows_the_publication_status_and_the_given_away_band(
    api: httpx.AsyncClient,
    sm: async_sessionmaker[AsyncSession],
    mem_storage: MemoryStorageProvider,
    enable_wardrobe: None,
) -> None:
    """До D-137 `given_away` у СВОИХ вещей был вечным False: флаг считался по `item_id`, а он у
    OWN всегда NULL. С провенансом он включается сам — но только на завершённой сделке, поэтому
    отдельным полем едет `item_status`: PENDING читается как «на проверке», REJECTED — как «не
    прошла проверку»."""
    giver = await _user(sm, "+79995552011")
    receiver = await _user(sm, "+79995552012")
    cid = await _category(sm)
    wi_id, _ = await _cut_out_own_item(sm, mem_storage, giver)

    published = await _publish(api, giver, cid, wi_id)
    assert published.status_code == 201, published.text
    item_id = published.json()["id"]

    row = (await api.get("/wardrobe/items", headers=_auth(giver))).json()[0]
    assert row["published_item_id"] == item_id
    assert row["item_status"] == "PENDING"
    assert row["given_away"] is False, "вещь ещё никто не забрал"
    assert row["original_photo_url"] is not None, "черновику нужен оригинал, а не вырезка"

    # Вещь отдана: giver + COMPLETED-сделка + HANDED_OVER — те же три условия, что и у импорта.
    async with sm() as s, s.begin():
        it = await s.get(Item, item_id)
        assert it is not None
        it.status = ItemStatus.HANDED_OVER
        s.add(
            Deal(
                item_id=item_id,
                giver_id=giver,
                receiver_id=receiver,
                status=DealStatus.COMPLETED,
            )
        )

    row = (await api.get("/wardrobe/items", headers=_auth(giver))).json()[0]
    assert row["item_status"] == "HANDED_OVER"
    assert row["given_away"] is True, "бэнд «Отдана» на своей вещи так и не включился"


# ── FR-7: устойчивая метрика вклада моста ────────────────────────────────────────────────────


async def test_item_uploaded_carries_from_wardrobe_only_for_the_bridge(
    api: httpx.AsyncClient,
    sm: async_sessionmaker[AsyncSession],
    mem_storage: MemoryStorageProvider,
    enable_wardrobe: None,
) -> None:
    """Провенанс в строке исчезает вместе с вещью, если человек удалит её из шкафа после
    публикации, — событие переживает. Ключ пишется ТОЛЬКО у публикации из шкафа: у обычной форма
    props остаётся прежней, и старые выгрузки с ней сходятся."""
    uid = await _user(sm, "+79995552013")
    cid = await _category(sm)
    wi_id, _ = await _cut_out_own_item(sm, mem_storage, uid)

    assert (await _publish(api, uid, cid, wi_id)).status_code == 201
    assert (
        await _publish(
            api, uid, cid, None, photos=[("photos", ("a.jpg", _jpeg((5, 5, 5)), "image/jpeg"))]
        )
    ).status_code == 201

    async with sm() as s:
        rows = list(
            (
                await s.scalars(
                    select(AnalyticsEvent)
                    .where(AnalyticsEvent.event_type == "item_uploaded")
                    .order_by(AnalyticsEvent.id)
                )
            ).all()
        )
    assert len(rows) == 2
    assert rows[0].props is not None and rows[0].props.get("from_wardrobe") is True
    assert rows[1].props is not None and "from_wardrobe" not in rows[1].props
