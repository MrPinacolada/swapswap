"""Товар магазина-партнёра в гардеробе ДО покупки (владелец 22.09).

Что здесь держится тестами, а не глазами:

- `POST /shop/products/{id}/wardrobe` заводит вещь-СНИМОК: кадр копируется в приватный ключ
  `wardrobe/`, название и атомик застывают, ссылка на товар живая;
- ручка идемпотентна — повтор не плодит вторую вещь и не ставит вырезку второй раз;
- кадр выбирается по пригодности для пэкшота, а не по порядку показа
  (`shop_frames.wardrobe_frame`);
- товар из шкафа НЕЛЬЗЯ опубликовать в ленту Даром: вещи у человека нет физически;
- ответ гардероба несёт источник, ссылку на товар и ЖИВЫЕ цену с наличием; ушедший из каталога
  товар гасит только ссылку, вещь остаётся;
- воркер вырезки платит за пэкшот fashn РОВНО на кадре с моделью и не платит на готовом пэкшоте
  (22.09), а расход пишется отдельной фичей журнала — чтобы в «Деньгах» чужой ассортимент был
  виден отдельно от вещей людей;
- карточка товара несёт серверную правду «уже в гардеробе» — в ленте, в избранном, на экране
  товара и в сетке магазина;
- уход к магазину помнит, лежал ли товар в шкафу (путь «положила в гардероб → ушла в магазин»).
"""

from __future__ import annotations

import io
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
from PIL import Image, ImageStat
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import get_settings
from app.core.security import create_access_token
from app.models.analytics_event import AnalyticsEvent
from app.models.category import Category
from app.models.enums import (
    BgStatus,
    ShopNetwork,
    ShopPlacement,
    ShopProductStatus,
    WardrobeSourceType,
    WardrobeWarmth,
)
from app.models.feature_usage import FeatureUsage
from app.models.new_accent import AccessPeriod
from app.models.shop import ShopOutClick, ShopProduct, ShopStore
from app.models.user import User
from app.models.wardrobe_item import WardrobeItem
from app.services.packshot import GarmentHint
from app.services.storage import MemoryStorageProvider
from app.workers import wardrobe as wardrobe_worker

SM = async_sessionmaker[AsyncSession]


def _auth(user_id: int) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_access_token(user_id)}"}


def _jpeg(color: tuple[int, int, int], size: tuple[int, int] = (240, 180)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", color=color, size=size).save(buf, "JPEG")
    return buf.getvalue()


def _mean_rgb(data: bytes) -> tuple[int, int, int]:
    """Средний цвет кадра: копия проходит наш пайплайн (ресайз + перекодирование), поэтому
    побайтово с исходником не совпадёт, а цвет переживает и то и другое."""
    with Image.open(io.BytesIO(data)) as img:
        r, g, b = ImageStat.Stat(img.convert("RGB")).mean
    return round(r), round(g), round(b)


def _close(a: tuple[int, int, int], b: tuple[int, int, int], tol: int = 8) -> bool:
    return all(abs(x - y) <= tol for x, y in zip(a, b, strict=True))


@pytest.fixture
def shop_on(monkeypatch: pytest.MonkeyPatch) -> None:
    # Память проекта: только `monkeypatch.setattr` на синглтон, никакого `cache_clear()`.
    monkeypatch.setattr(get_settings(), "shop_feed_enabled", True)


@pytest.fixture
def wardrobe_on(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_settings(), "wardrobe_enabled", True)


async def _user(sm: SM, phone: str) -> int:
    async with sm() as s, s.begin():
        u = User(phone=phone, name="Аня", district="Хамовники", trans_border_consent=True)
        s.add(u)
        await s.flush()
        return u.id


async def _category(sm: SM) -> None:
    async with sm() as s, s.begin():
        s.add(Category(key="DRESSES_DRESSES", name="Платья", group_key="DRESSES"))


async def _store(sm: SM, *, enabled: bool = True) -> int:
    async with sm() as s, s.begin():
        st = ShopStore(
            connector_key="admitad_a",
            network=ShopNetwork.ADMITAD,
            ready_for_feed=True,  # D-0.48: фикстура — выпущенный магазин
            external_id="1",
            name="Магазин А",
            placement=ShopPlacement.MAIN,
            enabled=enabled,
        )
        s.add(st)
        await s.flush()
        return st.id


async def _picture(
    storage: MemoryStorageProvider,
    store_id: int,
    product_key: str,
    n: int,
    color: tuple[int, int, int],
) -> dict[str, Any]:
    """Обработанный элемент `pictures`: превью уже лежит в НАШЕМ S3 (как после `shop_media`)."""
    key = f"shop/{store_id}/{product_key}/{n}.jpg"
    await storage.put(key, _jpeg(color), "image/jpeg")
    return {"src": f"https://cdn.example/{product_key}-{n}.jpg", "preview_key": key}


async def _product(
    sm: SM,
    storage: MemoryStorageProvider,
    store_id: int,
    *,
    key: str = "p1",
    pictures: list[Any] | None = None,
    frame_analysis: dict[str, Any] | None = None,
    status: ShopProductStatus = ShopProductStatus.ACTIVE,
    price: int = 2990,
) -> int:
    pics = (
        pictures
        if pictures is not None
        else [await _picture(storage, store_id, key, 0, (200, 60, 60))]
    )
    async with sm() as s, s.begin():
        p = ShopProduct(
            store_id=store_id,
            external_key=key,
            title="Платье в цветочек",
            category_key="DRESSES_DRESSES",
            price=price,
            pictures=pics,
            out_url=f"https://ad.example/g/{key}/?subid={{subid}}",
            status=status,
            frame_analysis=frame_analysis,
        )
        s.add(p)
        await s.flush()
        return p.id


async def _rows(sm: SM, user_id: int) -> list[WardrobeItem]:
    async with sm() as s:
        return list(
            await s.scalars(
                select(WardrobeItem)
                .where(WardrobeItem.user_id == user_id)
                .order_by(WardrobeItem.id)
            )
        )


# ── Заведение вещи ───────────────────────────────────────────────────────────────────────────


async def test_add_makes_a_snapshot_and_enqueues_the_cutout(
    api: httpx.AsyncClient,
    sm: SM,
    mem_storage: MemoryStorageProvider,
    bg_enqueued: list[int],
    shop_on: None,
    wardrobe_on: None,
) -> None:
    uid = await _user(sm, "+79995559001")
    await _category(sm)
    store_id = await _store(sm)
    pid = await _product(sm, mem_storage, store_id)

    r = await api.post(f"/shop/products/{pid}/wardrobe", headers=_auth(uid))
    assert r.status_code == 200, r.text
    body = r.json()
    # Без `mine` строка магазинная (для образа), и вещью «у меня есть» она не считается (гейт
    # 26.10, tester M-7).
    assert body["in_wardrobe"] is False

    rows = await _rows(sm, uid)
    assert len(rows) == 1
    wi = rows[0]
    assert wi.id == body["wardrobe_item_id"]
    assert wi.source_type is WardrobeSourceType.SHOP_PRODUCT
    assert wi.shop_product_id == pid
    # Снимок: название и атомик застыли, группа и тепло выведены из нашей же категории.
    assert wi.title == "Платье в цветочек"
    assert wi.category_key == "DRESSES_DRESSES"
    assert wi.group_key == "DRESSES"
    assert wi.warmth is WardrobeWarmth.MID, "тепло берётся дефолтом по атомику, как у ленты"
    # Кадр — ПРИВАТНАЯ копия в wardrobe/, а не ссылка на публичный ключ магазина.
    assert wi.original_photo_key.startswith("wardrobe/")
    assert _close(_mean_rgb(await mem_storage.get(wi.original_photo_key)), (200, 60, 60))
    assert wi.bg_status is BgStatus.PENDING
    assert bg_enqueued == [wi.id], "вырезку обязаны поставить ровно один раз"


async def test_add_is_idempotent(
    api: httpx.AsyncClient,
    sm: SM,
    mem_storage: MemoryStorageProvider,
    bg_enqueued: list[int],
    shop_on: None,
    wardrobe_on: None,
) -> None:
    """Дабл-тап и ретрай на таймауте обязаны вернуть ТУ ЖЕ вещь: за повтор не платим ни второй
    строкой в шкафу, ни второй постановкой ONNX-вырезки."""
    uid = await _user(sm, "+79995559002")
    await _category(sm)
    store_id = await _store(sm)
    pid = await _product(sm, mem_storage, store_id)

    first = await api.post(f"/shop/products/{pid}/wardrobe", headers=_auth(uid))
    second = await api.post(f"/shop/products/{pid}/wardrobe", headers=_auth(uid))

    assert first.status_code == second.status_code == 200
    assert first.json() == second.json()
    assert len(await _rows(sm, uid)) == 1
    assert bg_enqueued == [first.json()["wardrobe_item_id"]]


async def test_mine_moves_the_item_to_own_and_drops_the_heart(
    api: httpx.AsyncClient,
    sm: SM,
    mem_storage: MemoryStorageProvider,
    bg_enqueued: list[int],
    shop_on: None,
    wardrobe_on: None,
) -> None:
    """Владелец 26.10: кнопка «В шкаф» = «эта вещь у меня есть» — вещь в «Мои», сердце снято,
    повтор и добавление системой не заводят второй строки. Без признака — как раньше."""
    from app.models.shop import ShopFavorite
    from app.services import wardrobe_service

    uid = await _user(sm, "+79995559011")
    await _category(sm)
    store_id = await _store(sm)
    pid = await _product(sm, mem_storage, store_id)
    async with sm() as s, s.begin():
        s.add(ShopFavorite(user_id=uid, product_id=pid, saved_price=2990))

    plain = await api.post(f"/shop/products/{pid}/wardrobe", headers=_auth(uid), json={})
    assert plain.status_code == 200
    assert (await _rows(sm, uid))[0].source_type is WardrobeSourceType.SHOP_PRODUCT
    # Магазинная строка кнопку не гасит: сказать «у меня есть» можно (гейт 26.10, tester M-7).
    card = (await api.get(f"/shop/products/{pid}", headers=_auth(uid))).json()
    assert card["in_wardrobe"] is False

    r = await api.post(f"/shop/products/{pid}/wardrobe", headers=_auth(uid), json={"mine": True})
    assert r.status_code == 200 and r.json()["wardrobe_item_id"] == plain.json()["wardrobe_item_id"]
    assert r.json()["in_wardrobe"] is True
    card = (await api.get(f"/shop/products/{pid}", headers=_auth(uid))).json()
    assert card["in_wardrobe"] is True
    rows = await _rows(sm, uid)
    assert len(rows) == 1 and rows[0].source_type is WardrobeSourceType.OWN
    assert rows[0].shop_product_id == pid and rows[0].title == "Платье"  # без названия из фида
    async with sm() as s:
        user = await s.get(User, uid)
        hearts = (await s.scalars(select(ShopFavorite).where(ShopFavorite.user_id == uid))).all()
        assert user is not None and hearts == [] and not user.own_items_added  # утр не даёт
        prod = await s.get(ShopProduct, pid)
        assert prod is not None
    # Система кладёт тот же товар (образ, Нить) — та же строка, второй магазинной нет.
    async with sm() as s, s.begin():
        again, created = await wardrobe_service.add_shop_product(
            s, mem_storage, user_id=uid, product=prod, max_dim=1200, max_photo_bytes=8_000_000
        )
    assert not created and again.id == rows[0].id
    own = (await api.get("/wardrobe/items?source=own", headers=_auth(uid))).json()
    assert [it["id"] for it in own] == [rows[0].id]


async def test_remove_is_idempotent_and_drops_the_photo(
    api: httpx.AsyncClient,
    sm: SM,
    mem_storage: MemoryStorageProvider,
    shop_on: None,
    wardrobe_on: None,
) -> None:
    uid = await _user(sm, "+79995559003")
    await _category(sm)
    store_id = await _store(sm)
    pid = await _product(sm, mem_storage, store_id)
    add = await api.post(f"/shop/products/{pid}/wardrobe", headers=_auth(uid))
    key = (await _rows(sm, uid))[0].original_photo_key

    first = await api.delete(f"/shop/products/{pid}/wardrobe", headers=_auth(uid))
    second = await api.delete(f"/shop/products/{pid}/wardrobe", headers=_auth(uid))

    assert first.status_code == second.status_code == 200
    assert first.json()["in_wardrobe"] is False
    assert second.json() == first.json(), "снятие того, чего нет, — не ошибка"
    assert await _rows(sm, uid) == []
    assert key not in mem_storage.store, "приватная копия кадра осталась в S3"
    # Повторно завести можно — уникальность партиальная, а не «один раз в жизни».
    again = await api.post(f"/shop/products/{pid}/wardrobe", headers=_auth(uid))
    assert again.status_code == 200
    assert again.json()["wardrobe_item_id"] != add.json()["wardrobe_item_id"]


async def test_sold_out_and_unknown_product(
    api: httpx.AsyncClient,
    sm: SM,
    mem_storage: MemoryStorageProvider,
    shop_on: None,
    wardrobe_on: None,
) -> None:
    """Смысл фичи — примерка ПЕРЕД покупкой, поэтому распроданное не заводим (422, как у
    сохранения), а невидимое отдаёт 404 без объяснения причины."""
    uid = await _user(sm, "+79995559004")
    await _category(sm)
    store_id = await _store(sm)
    sold = await _product(
        sm, mem_storage, store_id, key="p-sold", status=ShopProductStatus.SOLD_OUT
    )

    r = await api.post(f"/shop/products/{sold}/wardrobe", headers=_auth(uid))
    assert r.status_code == 422 and r.json()["error"] == "sold_out"
    r = await api.post("/shop/products/987654/wardrobe", headers=_auth(uid))
    assert r.status_code == 404 and r.json()["error"] == "not_found"
    assert await _rows(sm, uid) == []


def _cdn_transport(monkeypatch: pytest.MonkeyPatch, *, redirect_inside: bool) -> list[str]:
    """Настоящий `shop_media.guarded_client` (с гардом), но поверх MockTransport, без сети.
    Резолв имени подменён синхронной частью гарда: `cdn.example` в тестовой среде не резолвится,
    а 127.0.0.1 как литерал гард режет и без DNS. Возвращает список хостов, до которых дошли."""
    from app.services import shop_media

    hits: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        hits.append(request.url.host)
        if request.url.host == "cdn.example":
            if redirect_inside:
                return httpx.Response(
                    302, headers={"location": "http://127.0.0.1:18777/internal-secret.png"}
                )
            return httpx.Response(
                200, content=_jpeg((20, 180, 60)), headers={"content-type": "image/jpeg"}
            )
        return httpx.Response(
            200, content=_jpeg((255, 0, 0)), headers={"content-type": "image/jpeg"}
        )

    real = shop_media.guarded_client

    def _client(timeout: float, **_: Any) -> httpx.AsyncClient:
        return real(timeout, transport=httpx.MockTransport(handler))

    async def _verdict(url: str) -> str:
        return "ok" if shop_media.url_allowed(url) else "blocked"

    monkeypatch.setattr(shop_media, "guarded_client", _client)
    monkeypatch.setattr(shop_media, "url_verdict", _verdict)
    return hits


async def test_unprocessed_frame_redirect_to_internal_host_is_refused(
    api: httpx.AsyncClient,
    sm: SM,
    mem_storage: MemoryStorageProvider,
    shop_on: None,
    wardrobe_on: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Security 24.09, M-1: кадр без превью качается прямо в запросе. 302 с CDN магазина на
    внутренний адрес гард режет на переходе — внутренний хост не запрошен, вещь не заведена."""
    hits = _cdn_transport(monkeypatch, redirect_inside=True)
    uid = await _user(sm, "+79995559031")
    await _category(sm)
    store_id = await _store(sm)
    pid = await _product(
        sm, mem_storage, store_id, key="p-ssrf", pictures=[{"src": "https://cdn.example/a.jpg"}]
    )

    r = await api.post(f"/shop/products/{pid}/wardrobe", headers=_auth(uid))
    assert r.status_code == 422 and r.json()["error"] == "product_not_addable", r.text
    assert hits == ["cdn.example"]
    assert await _rows(sm, uid) == []


async def test_unprocessed_frame_is_fetched_from_the_cdn(
    api: httpx.AsyncClient,
    sm: SM,
    mem_storage: MemoryStorageProvider,
    bg_enqueued: list[int],
    shop_on: None,
    wardrobe_on: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Контроль к тесту выше: тот же клиент без редиректа кадр честно приносит."""
    hits = _cdn_transport(monkeypatch, redirect_inside=False)
    uid = await _user(sm, "+79995559032")
    await _category(sm)
    store_id = await _store(sm)
    pid = await _product(
        sm, mem_storage, store_id, key="p-cdn", pictures=[{"src": "https://cdn.example/a.jpg"}]
    )

    r = await api.post(f"/shop/products/{pid}/wardrobe", headers=_auth(uid))
    assert r.status_code == 200, r.text
    assert hits == ["cdn.example"]
    rows = await _rows(sm, uid)
    assert len(rows) == 1
    assert _close(_mean_rgb(await mem_storage.get(rows[0].original_photo_key)), (20, 180, 60))


async def test_routes_follow_both_feature_gates(
    api: httpx.AsyncClient,
    sm: SM,
    mem_storage: MemoryStorageProvider,
    monkeypatch: pytest.MonkeyPatch,
    shop_on: None,
) -> None:
    """Мост живёт на пересечении двух флагов: нет магазинов — нет ручки, нет гардероба — тоже
    нет. Второе важнее: с выключенным шкафом все `/wardrobe/*` отвечают 404, и ручка, которая
    всё-таки заводила бы в нём вещи, была бы дырой в этом самом рубильнике."""
    uid = await _user(sm, "+79995559005")
    await _category(sm)
    store_id = await _store(sm)
    pid = await _product(sm, mem_storage, store_id)

    # Shop включён, гардероб выключен (дефолт) → 404.
    r = await api.post(f"/shop/products/{pid}/wardrobe", headers=_auth(uid))
    assert r.status_code == 404 and r.json()["error"] == "not_found"
    r = await api.delete(f"/shop/products/{pid}/wardrobe", headers=_auth(uid))
    assert r.status_code == 404

    # Гардероб включён, Shop выключен → тоже 404 (гейт роутера).
    monkeypatch.setattr(get_settings(), "wardrobe_enabled", True)
    monkeypatch.setattr(get_settings(), "shop_feed_enabled", False)
    r = await api.post(f"/shop/products/{pid}/wardrobe", headers=_auth(uid))
    assert r.status_code == 404
    assert await _rows(sm, uid) == []


# ── Выбор кадра ──────────────────────────────────────────────────────────────────────────────


async def test_picks_the_packshot_frame_not_the_first_one(
    api: httpx.AsyncClient,
    sm: SM,
    mem_storage: MemoryStorageProvider,
    shop_on: None,
    wardrobe_on: None,
) -> None:
    """Порядок ПОКАЗА выбран под кроп карточки, а шкафу нужен силуэт: вещь одна на ровном фоне.
    Первый кадр здесь — модель в интерьере (`packshot_fit = 0`), второй — пэкшот."""
    uid = await _user(sm, "+79995559010")
    await _category(sm)
    store_id = await _store(sm)
    model = await _picture(mem_storage, store_id, "p-pack", 0, (20, 20, 200))
    packshot = await _picture(mem_storage, store_id, "p-pack", 1, (20, 200, 20))
    pid = await _product(
        sm,
        mem_storage,
        store_id,
        key="p-pack",
        pictures=[model, packshot],
        frame_analysis={
            "v": 1,
            "order": [model["src"], packshot["src"]],
            "confidence": 0.9,
            "frames": {
                model["src"]: {"packshot_fit": 0, "tryon_fit": 3},
                packshot["src"]: {"packshot_fit": 3, "tryon_fit": 0},
            },
        },
    )

    r = await api.post(f"/shop/products/{pid}/wardrobe", headers=_auth(uid))
    assert r.status_code == 200, r.text
    wi = (await _rows(sm, uid))[0]
    assert _close(_mean_rgb(await mem_storage.get(wi.original_photo_key)), (20, 200, 20)), (
        "в шкаф уехал кадр с моделью, хотя у карточки есть пэкшот"
    )


async def test_falls_back_to_the_try_on_frame_then_to_the_first(
    sm: SM, mem_storage: MemoryStorageProvider
) -> None:
    """Без пэкшота берём лучший кадр для примерки (модель в рост анфас), а совсем без разметки —
    первый кадр порядка показа. Прямо на сервисе: тут проверяется правило, а не ручка."""
    from app.services import shop_frames

    store_id = await _store(sm)
    a = await _picture(mem_storage, store_id, "p-fit", 0, (10, 10, 10))
    b = await _picture(mem_storage, store_id, "p-fit", 1, (20, 20, 20))
    prod = ShopProduct(
        store_id=store_id,
        external_key="p-fit",
        title="Платье",
        price=1,
        pictures=[a, b],
        out_url="https://ad.example/?subid={subid}",
        frame_analysis={
            "order": [a["src"], b["src"]],
            "confidence": 0.9,
            # Пэкшотов нет вовсе (1 < порога 2), зато второй кадр годен для примерки.
            "frames": {
                a["src"]: {"packshot_fit": 1, "tryon_fit": 1},
                b["src"]: {"packshot_fit": 1, "tryon_fit": 3},
            },
        },
    )
    frame = shop_frames.wardrobe_frame(prod)
    assert frame is not None and frame.src == b["src"] and frame.packshot is False

    prod.frame_analysis = None  # разметки нет — первый кадр порядка магазина
    frame = shop_frames.wardrobe_frame(prod)
    assert frame is not None and frame.src == a["src"] and frame.packshot is False

    prod.pictures = []
    assert shop_frames.wardrobe_frame(prod) is None


# ── Контракт гардероба ───────────────────────────────────────────────────────────────────────


async def test_wardrobe_list_carries_source_and_live_product(
    api: httpx.AsyncClient,
    sm: SM,
    mem_storage: MemoryStorageProvider,
    shop_on: None,
    wardrobe_on: None,
) -> None:
    """Мобилке нужны метка «хочу» и кнопка «в магазин»: источник, id товара и ЖИВЫЕ цена с
    наличием. Цена берётся из каталога, а не из снимка, — иначе кнопка уводила бы за товаром по
    вчерашней цене."""
    uid = await _user(sm, "+79995559020")
    await _category(sm)
    store_id = await _store(sm)
    pid = await _product(sm, mem_storage, store_id)
    add = await api.post(f"/shop/products/{pid}/wardrobe", headers=_auth(uid))
    wid = add.json()["wardrobe_item_id"]

    # Цена в магазине изменилась уже ПОСЛЕ добавления.
    async with sm() as s, s.begin():
        prod = await s.get(ShopProduct, pid)
        assert prod is not None
        prod.price = 1990

    r = await api.get("/wardrobe/items", headers=_auth(uid))
    assert r.status_code == 200, r.text
    row = next(it for it in r.json() if it["id"] == wid)
    assert row["source_type"] == "SHOP_PRODUCT"
    assert row["shop_product_id"] == pid
    assert row["shop_product"] == {
        "id": pid,
        "title": "Платье в цветочек",
        "price": 1990,
        "store_name": "Магазин А",
        "available": True,
    }
    # Одиночная ручка отвечает тем же набором полей, что список.
    one = await api.get(f"/wardrobe/items/{wid}", headers=_auth(uid))
    assert one.json()["shop_product"] == row["shop_product"]


async def test_counters_keep_shop_goods_out_of_own_items(
    api: httpx.AsyncClient,
    sm: SM,
    mem_storage: MemoryStorageProvider,
    shop_on: None,
    wardrobe_on: None,
) -> None:
    """Главный риск аналитики: товар магазина НЕ должен подменять собой «свои вещи». Пороги
    экрана и ряд активации считаются по `own_total`/`own_live_total`, а «наполненность» по
    `total` — поэтому третье слагаемое отдаётся отдельным числом, иначе из ответа его не вычесть
    ничем, и шкаф «наполнялся» бы карточками, которых человек не купил."""
    uid = await _user(sm, "+79995559022")
    await _category(sm)
    store_id = await _store(sm)
    pid = await _product(sm, mem_storage, store_id)
    await api.post(f"/shop/products/{pid}/wardrobe", headers=_auth(uid))
    r = await api.post(
        "/wardrobe/items",
        headers=_auth(uid),
        files={"photo": ("x.jpg", _jpeg((90, 90, 90)), "image/jpeg")},
        data={"group_key": "TOPS"},
    )
    assert r.status_code == 201, r.text

    page = (await api.get("/wardrobe/items?envelope=1", headers=_auth(uid))).json()
    assert page["total"] == 2
    assert page["own_total"] == 1, "товар магазина посчитали как свою вещь"
    assert page["own_live_total"] == 1
    assert page["shop_total"] == 1


async def test_item_survives_the_product_leaving_the_catalogue(
    api: httpx.AsyncClient,
    sm: SM,
    mem_storage: MemoryStorageProvider,
    shop_on: None,
    wardrobe_on: None,
) -> None:
    """Снятие фида уносит карточку, выключённый магазин гасит наличие — вещь в шкафу остаётся
    снимком в обоих случаях. Иначе человек терял бы вещь из гардероба от чужого действия."""
    uid = await _user(sm, "+79995559021")
    await _category(sm)
    store_id = await _store(sm)
    gone = await _product(sm, mem_storage, store_id, key="p-gone")
    off = await _product(sm, mem_storage, store_id, key="p-off")
    await api.post(f"/shop/products/{gone}/wardrobe", headers=_auth(uid))
    await api.post(f"/shop/products/{off}/wardrobe", headers=_auth(uid))

    async with sm() as s, s.begin():
        prod = await s.get(ShopProduct, gone)
        assert prod is not None
        await s.delete(prod)  # карточку унесло снятие фида
        other = await s.get(ShopProduct, off)
        assert other is not None
        other.status = ShopProductStatus.SOLD_OUT

    r = await api.get("/wardrobe/items", headers=_auth(uid))
    rows = {it["shop_product_id"]: it for it in r.json()}
    assert len(r.json()) == 2, "вещь исчезла из шкафа вслед за чужой карточкой"
    assert rows[None]["source_type"] == "SHOP_PRODUCT"
    assert rows[None]["shop_product"] is None, "ссылка обязана погаснуть вместе с товаром"
    assert rows[off]["shop_product"]["available"] is False


# ── Запрет публикации в ленту Даром ──────────────────────────────────────────────────────────


async def test_shop_item_can_be_worn_in_a_look(
    api: httpx.AsyncClient,
    sm: SM,
    mem_storage: MemoryStorageProvider,
    shop_on: None,
    wardrobe_on: None,
) -> None:
    """Обратная сторона запрета: в образ товар КЛАСТЬ МОЖНО — ради этого вся фича и делается
    («смотришь, как вещь вписывается до покупки»). Запрет касается только отдачи даром."""
    uid = await _user(sm, "+79995559031")
    await _category(sm)
    store_id = await _store(sm)
    pid = await _product(sm, mem_storage, store_id)
    wid = (await api.post(f"/shop/products/{pid}/wardrobe", headers=_auth(uid))).json()[
        "wardrobe_item_id"
    ]
    look = (await api.post("/wardrobe/looks", headers=_auth(uid), json={})).json()["id"]

    r = await api.put(
        f"/wardrobe/looks/{look}/items",
        headers=_auth(uid),
        json={"wardrobe_item_id": wid, "slot": "DRESS"},
    )
    assert r.status_code == 200, r.text
    assert [it["item"]["id"] for it in r.json()["items"]] == [wid]


# ── Воркер вырезки ───────────────────────────────────────────────────────────────────────────


class _RecordingCutout:
    def __init__(self) -> None:
        self.received: list[bytes] = []

    async def remove_background(self, *, image: bytes) -> bytes:
        self.received.append(image)
        return b"cutout-of-" + image


class _OkPackshot:
    async def run(self, *, image: bytes, mime: str = "image/jpeg", garment: object = None) -> bytes:
        return b"packshot-png"


async def _pending_shop_row(
    sm: SM,
    mem_storage: MemoryStorageProvider,
    uid: int,
    pid: int,
    *,
    frame_packshot: bool | None,
    key: str = "wardrobe/shop-original.jpg",
    title: str | None = None,
    category_key: str | None = None,
) -> int:
    await mem_storage.put(key, b"jpeg-bytes", "image/jpeg")
    async with sm() as s, s.begin():
        wi = WardrobeItem(
            user_id=uid,
            source_type=WardrobeSourceType.SHOP_PRODUCT,
            shop_product_id=pid,
            original_photo_key=key,
            bg_status=BgStatus.PENDING,
            shop_frame_packshot=frame_packshot,
            title=title,
            category_key=category_key,
        )
        s.add(wi)
        await s.flush()
        return wi.id


async def _usage_rows(sm: SM) -> list[tuple[str, int | None]]:
    async with sm() as s:
        rows = await s.execute(
            select(FeatureUsage.feature, FeatureUsage.ref_id).order_by(FeatureUsage.id)
        )
    return [(str(f), r) for f, r in rows.all()]


@pytest.mark.parametrize("frame_packshot", [True, None])
async def test_worker_never_pays_when_the_shop_frame_is_already_a_packshot(
    sm: SM, mem_storage: MemoryStorageProvider, frame_packshot: bool | None
) -> None:
    """Кадр уже студийный: вешалки и комнаты, за которые мы платим fashn, в нём нет. Проверяем
    РАСХОД, а не результат: вещь рабочая в обоих случаях, и тест, смотрящий только на
    `bg_status`, прошёл бы и на неограниченных тратах.

    `None` — строки до 22.09 (колонки не было): «не знаем» читается как «не платить», и ошибка в
    эту сторону стоит одного кривого силуэта, а не денег по всему чужому ассортименту.
    """
    uid = await _user(sm, f"+7999555904{1 if frame_packshot else 0}")
    await _category(sm)
    store_id = await _store(sm)
    pid = await _product(sm, mem_storage, store_id)
    wid = await _pending_shop_row(sm, mem_storage, uid, pid, frame_packshot=frame_packshot)
    cut = _RecordingCutout()

    await wardrobe_worker.process_bg_removal(sm, cut, mem_storage, wid, packshot=_OkPackshot())

    assert cut.received == [b"jpeg-bytes"], "резали выход пэкшота — значит за него заплатили"
    async with sm() as s:
        item = await s.get(WardrobeItem, wid)
    assert item is not None
    assert item.bg_status is BgStatus.DONE, "вещь обязана остаться рабочей и без платного шага"
    # None, а не False: False значит «пробовали и не вышло», а здесь не пробовали вовсе.
    assert item.bg_packshot is None
    assert await _usage_rows(sm) == [], "строка расхода без оплаченного кадра"


async def test_worker_pays_for_a_packshot_on_a_shop_frame_with_a_model(
    sm: SM, mem_storage: MemoryStorageProvider
) -> None:
    """Владелец 22.09: «пэкшот должен быть в том числе и на магазинные товары». У карточки без
    годного пэкшота в шкаф уезжает кадр НА МОДЕЛИ — с лицом, руками и куском студии, то есть
    ровно та работа, за которую мы платим на своих вещах. Платный шаг обязан отработать так же,
    как на них: тот же провайдер, та же запись `bg_packshot`, тот же журнал расхода."""
    uid = await _user(sm, "+79995559042")
    await _category(sm)
    store_id = await _store(sm)
    pid = await _product(sm, mem_storage, store_id)
    wid = await _pending_shop_row(sm, mem_storage, uid, pid, frame_packshot=False)
    cut = _RecordingCutout()

    await wardrobe_worker.process_bg_removal(sm, cut, mem_storage, wid, packshot=_OkPackshot())

    assert cut.received == [b"packshot-png"], "резали оригинал — платный шаг не отработал"
    async with sm() as s:
        item = await s.get(WardrobeItem, wid)
    assert item is not None
    assert item.bg_status is BgStatus.DONE
    assert item.bg_packshot is True
    # Расход на ЧУЖОЙ ассортимент пишется своей фичей: вещи шкафа удаляются человеком и
    # ретеншном, и разложить журнал по источникам задним числом было бы уже нечем.
    assert await _usage_rows(sm) == [("wardrobe_add_shop", wid)]


async def test_worker_skips_the_paid_step_without_the_cross_border_consent(
    sm: SM, mem_storage: MemoryStorageProvider
) -> None:
    """Пэкшот — внешний вызов за границу, и на товаре он гейтится той же галочкой, что на своей
    вещи. Отдельный смысл ей здесь не заводим: нет согласия — внешних вызовов нет, точка."""
    uid = await _user(sm, "+79995559043")
    async with sm() as s, s.begin():
        user = await s.get(User, uid)
        assert user is not None
        user.trans_border_consent = False
    await _category(sm)
    store_id = await _store(sm)
    pid = await _product(sm, mem_storage, store_id)
    wid = await _pending_shop_row(sm, mem_storage, uid, pid, frame_packshot=False)
    cut = _RecordingCutout()

    await wardrobe_worker.process_bg_removal(sm, cut, mem_storage, wid, packshot=_OkPackshot())

    assert cut.received == [b"jpeg-bytes"]
    async with sm() as s:
        item = await s.get(WardrobeItem, wid)
    assert item is not None and item.bg_packshot is None
    assert await _usage_rows(sm) == []


async def test_add_remembers_whether_the_chosen_frame_was_a_packshot(
    api: httpx.AsyncClient,
    sm: SM,
    mem_storage: MemoryStorageProvider,
    shop_on: None,
    wardrobe_on: None,
) -> None:
    """Решение «платить ли за этот кадр» принимается при выборе кадра, а исполняется воркером,
    поэтому факт едет НА СТРОКЕ. Перечитать живую карточку воркер не может: магазин меняет фото,
    нейронка переразмечает — и ответ был бы про другой кадр, а не про тот, что лежит в шкафу."""
    uid = await _user(sm, "+79995559044")
    await _category(sm)
    store_id = await _store(sm)
    model = await _picture(mem_storage, store_id, "p-model", 0, (20, 20, 200))
    pack = await _picture(mem_storage, store_id, "p-pack", 0, (20, 200, 20))
    on_model = await _product(
        sm,
        mem_storage,
        store_id,
        key="p-model",
        pictures=[model],
        frame_analysis={
            "order": [model["src"]],
            "confidence": 0.9,
            "frames": {model["src"]: {"packshot_fit": 0, "tryon_fit": 3}},
        },
    )
    packshot = await _product(
        sm,
        mem_storage,
        store_id,
        key="p-pack",
        pictures=[pack],
        frame_analysis={
            "order": [pack["src"]],
            "confidence": 0.9,
            "frames": {pack["src"]: {"packshot_fit": 3, "tryon_fit": 0}},
        },
    )

    for pid, expected in ((on_model, False), (packshot, True)):
        r = await api.post(f"/shop/products/{pid}/wardrobe", headers=_auth(uid))
        assert r.status_code == 200, r.text
        async with sm() as s:
            wi = await s.get(WardrobeItem, r.json()["wardrobe_item_id"])
        assert wi is not None and wi.shop_frame_packshot is expected


# ── «Уже в гардеробе» на карточке товара ─────────────────────────────────────────────────────


async def test_card_carries_in_wardrobe_everywhere_it_is_shown(
    api: httpx.AsyncClient,
    sm: SM,
    mem_storage: MemoryStorageProvider,
    shop_on: None,
    wardrobe_on: None,
) -> None:
    """Состояние кнопки «В гардероб» приезжает с сервера — как у вещи (B-80). Без него карточка,
    открытая второй раз, предлагала бы уже сделанную работу: данным вреда нет (ручка идемпотентна),
    а интерфейс врёт. Один и тот же товар обязан выглядеть одинаково на всех четырёх экранах,
    иначе метка читается как баг."""
    uid = await _user(sm, "+79995559050")
    await _category(sm)
    store_id = await _store(sm)
    mine = await _product(sm, mem_storage, store_id, key="p-mine")
    other = await _product(sm, mem_storage, store_id, key="p-other")
    assert (
        await api.post(f"/shop/products/{mine}/wardrobe", headers=_auth(uid), json={"mine": True})
    ).status_code == 200

    # Лента — ДО сохранения: сохранённые из колоды исключаются (`_user_exclusions`), и проверять
    # метку было бы не на чем.
    feed = {c["id"]: c for c in (await api.get("/shop/feed", headers=_auth(uid))).json()["items"]}
    assert feed[mine]["in_wardrobe"] is True and feed[other]["in_wardrobe"] is False
    for pid in (mine, other):
        assert (
            await api.post(f"/shop/products/{pid}/favorite", headers=_auth(uid))
        ).status_code == 200
    detail = (await api.get(f"/shop/products/{mine}", headers=_auth(uid))).json()
    assert detail["in_wardrobe"] is True
    assert (await api.get(f"/shop/products/{other}", headers=_auth(uid))).json()[
        "in_wardrobe"
    ] is False
    saved = {
        e["product"]["id"]: e["product"]
        for e in (await api.get("/favorites/all", headers=_auth(uid))).json()
        if e["kind"] == "product"
    }
    assert saved[mine]["in_wardrobe"] is True and saved[other]["in_wardrobe"] is False


async def test_in_wardrobe_is_per_person_and_dies_with_the_master_flag(
    api: httpx.AsyncClient,
    sm: SM,
    mem_storage: MemoryStorageProvider,
    monkeypatch: pytest.MonkeyPatch,
    shop_on: None,
    wardrobe_on: None,
) -> None:
    """Метка — про ЭТОГО человека: чужой шкаф её не зажигает. При выключенном `WARDROBE_ENABLED`
    она всегда false и запрос не делается вовсе: роутер `/wardrobe` в этом режиме отвечает 404,
    кнопки на клиенте нет, и ответ заведомо пуст."""
    mine = await _user(sm, "+79995559051")
    stranger = await _user(sm, "+79995559052")
    await _category(sm)
    store_id = await _store(sm)
    pid = await _product(sm, mem_storage, store_id)
    assert (
        await api.post(f"/shop/products/{pid}/wardrobe", headers=_auth(mine), json={"mine": True})
    ).status_code == 200

    assert (await api.get(f"/shop/products/{pid}", headers=_auth(mine))).json()["in_wardrobe"]
    assert not (await api.get(f"/shop/products/{pid}", headers=_auth(stranger))).json()[
        "in_wardrobe"
    ]

    monkeypatch.setattr(get_settings(), "wardrobe_enabled", False)
    assert not (await api.get(f"/shop/products/{pid}", headers=_auth(mine))).json()["in_wardrobe"]


async def test_out_event_remembers_the_item_was_in_the_wardrobe(
    api: httpx.AsyncClient,
    sm: SM,
    mem_storage: MemoryStorageProvider,
    shop_on: None,
    wardrobe_on: None,
) -> None:
    """Владелец хочет видеть путь «положила в гардероб → ушла в магазин». Признак снимается В
    МОМЕНТ ухода и БУЛЕВЫМ: вещь из шкафа потом уберут, а поток событий обезличен (D-60) — по
    `user_id` этот путь не восстановить ни тогда, ни сейчас."""
    uid = await _user(sm, "+79995559053")
    await _category(sm)
    store_id = await _store(sm)
    in_shelf = await _product(sm, mem_storage, store_id, key="p-shelf")
    plain = await _product(sm, mem_storage, store_id, key="p-plain")
    await api.post(f"/shop/products/{in_shelf}/wardrobe", headers=_auth(uid), json={"mine": True})

    for pid in (in_shelf, plain):
        assert (await api.post(f"/shop/products/{pid}/out", headers=_auth(uid))).status_code == 200

    import time

    from redis.asyncio import Redis

    from app.services import shop_signal_service

    r = Redis.from_url(get_settings().redis_url, decode_responses=True)
    try:
        async with sm() as s, s.begin():
            _n, taken = await shop_signal_service.flush_out_context(s, r, now=time.time() + 3600)
        await shop_signal_service.drop_out_context_keys(r, taken)
    finally:
        await r.aclose()
    async with sm() as s:
        ctx = list(
            await s.scalars(
                select(AnalyticsEvent).where(AnalyticsEvent.event_type == "shop_out_context")
            )
        )
        events = list(
            await s.scalars(select(AnalyticsEvent).where(AnalyticsEvent.event_type == "shop_out"))
        )
        clicks = list(await s.scalars(select(ShopOutClick)))
    # Security 05.10 (M-1): признак шкафа живёт в почасовом агрегате без сессии и товара. Рядом
    # с сессией клика он сводил пару «сессия + товар» к одному человеку через `wardrobe_items`.
    by_shelf: dict[bool, int] = {}
    for e in ctx:
        p = e.props or {}
        by_shelf[p["in_wardrobe"]] = by_shelf.get(p["in_wardrobe"], 0) + p["count"]
    assert by_shelf == {True: 1, False: 1}
    assert all(e.session_id is None and "product_id" not in (e.props or {}) for e in ctx)
    # D-183: события `shop_out` в потоке больше нет — уход живёт только в журнале кликов, и там
    # нет ни признака шкафа, ни человека.
    assert events == []
    assert sorted(c.product_id for c in clicks if c.product_id is not None) == sorted(
        [in_shelf, plain]
    )
    assert {"in_wardrobe", "user_id"}.isdisjoint(ShopOutClick.__table__.columns.keys())
    assert store_id


async def test_add_records_where_the_product_screen_was_opened_from(
    api: httpx.AsyncClient,
    sm: SM,
    mem_storage: MemoryStorageProvider,
    bg_enqueued: list[int],
    shop_on: None,
    wardrobe_on: None,
) -> None:
    """Хвост D-0.47 (владелец 22.09: «откуда нажали»): клиент шлёт `entry` телом, событие несёт
    его тем же ключом. Старый клиент тела не шлёт — тогда ключа в событии НЕТ (не «всегда null»:
    мёртвое поле в потоке читалось бы как заполняемое). Набор закрытый: чужое значение — 422."""
    uid = await _user(sm, "+79995559061")
    await _category(sm)
    store_id = await _store(sm)
    from_store = await _product(sm, mem_storage, store_id, key="p-store")
    legacy = await _product(sm, mem_storage, store_id, key="p-legacy")

    r = await api.post(
        f"/shop/products/{from_store}/wardrobe", headers=_auth(uid), json={"entry": "store"}
    )
    assert r.status_code == 200, r.text
    r = await api.post(f"/shop/products/{legacy}/wardrobe", headers=_auth(uid))
    assert r.status_code == 200, r.text
    r = await api.post(
        f"/shop/products/{legacy}/wardrobe", headers=_auth(uid), json={"entry": "telegram"}
    )
    assert r.status_code == 422, "набор входов закрытый, чужое слово в поток не попадает"

    async with sm() as s:
        events = list(
            await s.scalars(
                select(AnalyticsEvent)
                .where(AnalyticsEvent.event_type == "wardrobe_item_added")
                .order_by(AnalyticsEvent.id)
            )
        )
    assert [(e.props or {}).get("kind") for e in events] == ["shop", "shop"]
    assert (events[0].props or {})["entry"] == "store"
    assert "entry" not in (events[1].props or {}), "без тела — без ключа"
    assert all("user_id" not in (e.props or {}) for e in events)


# ── Рамка вещи и подсказка пэкшоту (владелец 23.09) ──────────────────────────────────────────


async def test_add_crops_the_snapshot_by_the_garment_box(
    api: httpx.AsyncClient,
    sm: SM,
    mem_storage: MemoryStorageProvider,
    shop_on: None,
    wardrobe_on: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """На кадре магазина модель в полном образе, и пэкшот не знал, какую вещь вытаскивать.
    Нейронка отдаёт рамку вещи (D-0.46, `box`), импорт режет кадр по ней с отступом — в шкаф,
    пэкшот и примерку едет вещь, а не образ. Лента кропа не видит: `pictures` карточки не
    трогаются. Без рамки — кадр целиком, как раньше."""
    monkeypatch.setattr(get_settings(), "shop_frames_crop_pad", 0.08)
    uid = await _user(sm, "+79995559071")
    await _category(sm)
    store_id = await _store(sm)
    boxed = await _picture(mem_storage, store_id, "p-box", 0, (90, 30, 30))  # 240×180
    pid_boxed = await _product(
        sm,
        mem_storage,
        store_id,
        key="p-box",
        pictures=[boxed],
        frame_analysis={
            "v": 2,
            "order": [boxed["src"]],
            "confidence": 0.9,
            "frames": {boxed["src"]: {"packshot_fit": 0, "tryon_fit": 3}},
            # Рамка — отдельным запросом по кадру для шкафа, на верхнем уровне вместе с `src`.
            "box": {"src": boxed["src"], "box": [25, 10, 75, 90]},
        },
    )
    plain = await _picture(mem_storage, store_id, "p-plain", 0, (30, 90, 30))
    pid_plain = await _product(sm, mem_storage, store_id, key="p-plain", pictures=[plain])

    for pid in (pid_boxed, pid_plain):
        r = await api.post(f"/shop/products/{pid}/wardrobe", headers=_auth(uid))
        assert r.status_code == 200, r.text
    by_pid = {wi.shop_product_id: wi for wi in await _rows(sm, uid)}

    # Рамка [25, 10, 75, 90] % и отступ 8 % от её размера: по x 21..79 %, по y 3.6..96.4 % →
    # из 240×180 выходит 140×168.
    with Image.open(io.BytesIO(await mem_storage.get(by_pid[pid_boxed].original_photo_key))) as im:
        assert im.size == (140, 168)
    assert by_pid[pid_boxed].shop_frame_cropped is True
    with Image.open(io.BytesIO(await mem_storage.get(by_pid[pid_plain].original_photo_key))) as im:
        assert im.size == (240, 180)
    assert by_pid[pid_plain].shop_frame_cropped is False

    async with sm() as s:
        prod = await s.get(ShopProduct, pid_boxed)
    assert prod is not None and prod.pictures == [boxed], "карточка магазина не тронута"
    async with sm() as s:
        events = list(
            await s.scalars(
                select(AnalyticsEvent)
                .where(AnalyticsEvent.event_type == "wardrobe_item_added")
                .order_by(AnalyticsEvent.id)
            )
        )
    assert [(e.props or {}).get("cropped") for e in events] == [True, False]

    # Контракт карточки несёт тот же кроп и отметку кадра для шкафа (дев-обводка на клиенте):
    # доли кадра с отступом, у кадра без рамки — null и wardrobe по правилу выбора кадра.
    r = await api.get(f"/shop/products/{pid_boxed}", headers=_auth(uid))
    assert r.status_code == 200, r.text
    meta = r.json()["pictures_meta"]
    assert len(meta) == 1 and meta[0]["wardrobe"] is True
    assert meta[0]["crop"] == pytest.approx([0.21, 0.036, 0.79, 0.964], abs=1e-4)
    r = await api.get(f"/shop/products/{pid_plain}", headers=_auth(uid))
    assert r.status_code == 200, r.text
    meta = r.json()["pictures_meta"]
    assert meta[0]["crop"] is None and meta[0]["wardrobe"] is True


class _RecordingPackshot:
    def __init__(self) -> None:
        self.garments: list[object] = []

    async def run(self, *, image: bytes, mime: str = "image/jpeg", garment: object = None) -> bytes:
        self.garments.append(garment)
        return b"packshot-png"


async def test_worker_tells_the_packshot_which_garment_to_extract(
    sm: SM, mem_storage: MemoryStorageProvider
) -> None:
    """У пэкшота одна ручка — промпт, и без имени вещи из образа на модели он вытаскивает то, что
    крупнее. Воркер отдаёт провайдеру название и категорию, застывшие на строке шкафа; о человеке
    в подсказке ничего. Срезанный кадр помечен в аналитике вырезки — по нему и судить, помогают
    ли рамки."""
    uid = await _user(sm, "+79995559072")
    await _category(sm)
    store_id = await _store(sm)
    pid = await _product(sm, mem_storage, store_id)
    wid = await _pending_shop_row(
        sm,
        mem_storage,
        uid,
        pid,
        frame_packshot=False,
        title="Платье в цветочек",
        category_key="DRESSES_DRESSES",
    )
    async with sm() as s, s.begin():
        row = await s.get(WardrobeItem, wid)
        assert row is not None
        row.shop_frame_cropped = True
    shot = _RecordingPackshot()

    await wardrobe_worker.process_bg_removal(
        sm, _RecordingCutout(), mem_storage, wid, packshot=shot
    )

    assert shot.garments == [GarmentHint(title="Платье в цветочек", category_key="DRESSES_DRESSES")]
    async with sm() as s:
        events = list(
            await s.scalars(
                select(AnalyticsEvent).where(AnalyticsEvent.event_type == "wardrobe_bg_packshot")
            )
        )
    assert [(e.props or {}).get("cropped") for e in events] == [True]


# ── Квота: платный кадр списывает бакет ленты (security 24.09, M-2) ─────────────────────────


def _packshot_analysis(pic: dict[str, Any], *, packshot: bool) -> dict[str, Any]:
    fit = {"packshot_fit": 3, "tryon_fit": 0} if packshot else {"packshot_fit": 0, "tryon_fit": 3}
    return {"order": [pic["src"]], "confidence": 0.9, "frames": {pic["src"]: fit}}


async def _analysed_product(
    sm: SM, storage: MemoryStorageProvider, store_id: int, key: str, *, packshot: bool
) -> int:
    pic = await _picture(storage, store_id, key, 0, (90, 90, 90))
    return await _product(
        sm,
        storage,
        store_id,
        key=key,
        pictures=[pic],
        frame_analysis=_packshot_analysis(pic, packshot=packshot),
    )


async def test_paid_shop_frame_spends_the_feed_bucket_not_its_own(
    api: httpx.AsyncClient,
    sm: SM,
    mem_storage: MemoryStorageProvider,
    shop_on: None,
    wardrobe_on: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Кадр на модели → воркер заплатит fashn → импорт списывает ОБЩИЙ с лентой бакет, и
    конверт «30 своих + 20 из ленты» не растёт ещё на 20 платных. Готовый пэкшот магазина не
    платный и живёт в своём бакете — лимит ленты его не останавливает."""
    monkeypatch.setattr(get_settings(), "wardrobe_feed_adds_max_per_day", 1)
    monkeypatch.setattr(get_settings(), "wardrobe_shop_adds_max_per_day", 20)
    uid = await _user(sm, "+79995559101")
    await _category(sm)
    store_id = await _store(sm)
    paid_a = await _analysed_product(sm, mem_storage, store_id, "paid-a", packshot=False)
    paid_b = await _analysed_product(sm, mem_storage, store_id, "paid-b", packshot=False)
    free = await _analysed_product(sm, mem_storage, store_id, "free", packshot=True)

    r1 = await api.post(f"/shop/products/{paid_a}/wardrobe", headers=_auth(uid))
    assert r1.status_code == 200, r1.text
    r2 = await api.post(f"/shop/products/{paid_b}/wardrobe", headers=_auth(uid))
    assert r2.status_code == 429, r2.text
    assert r2.json()["error"] == "wardrobe_shop_quota_exceeded"
    assert set(r2.json()) >= {"error", "message", "status_code"}
    r3 = await api.post(f"/shop/products/{free}/wardrobe", headers=_auth(uid))
    assert r3.status_code == 200, r3.text
    assert len(await _rows(sm, uid)) == 2


async def test_paid_shop_add_and_feed_import_share_one_counter(
    api: httpx.AsyncClient,
    sm: SM,
    mem_storage: MemoryStorageProvider,
    shop_on: None,
    wardrobe_on: None,
) -> None:
    """Один и тот же счётчик, а не два с одинаковым числом: платный товар виден импорту из
    ленты как уже потраченное пополнение (и наоборот)."""
    from redis.asyncio import Redis

    from app.core.ratelimit import _wardrobe_feed_quota_key, _wardrobe_shop_quota_key

    uid = await _user(sm, "+79995559102")
    await _category(sm)
    store_id = await _store(sm)
    paid = await _analysed_product(sm, mem_storage, store_id, "paid", packshot=False)
    free = await _analysed_product(sm, mem_storage, store_id, "free", packshot=True)

    for pid in (paid, free):
        r = await api.post(f"/shop/products/{pid}/wardrobe", headers=_auth(uid))
        assert r.status_code == 200, r.text

    client = Redis.from_url(get_settings().redis_url, decode_responses=True)
    try:
        assert await client.get(_wardrobe_feed_quota_key(uid)) == "1"
        assert await client.get(_wardrobe_shop_quota_key(uid)) == "1"
    finally:
        await client.aclose()


async def test_add_remove_add_cycle_is_counted_every_time(
    api: httpx.AsyncClient,
    sm: SM,
    mem_storage: MemoryStorageProvider,
    shop_on: None,
    wardrobe_on: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Квота считает ДОБАВЛЕНИЯ, а не вещи в шкафу: «добавил → убрал → добавил» на платном кадре
    каждый раз создаёт новую строку и каждый раз оплачивает пэкшот — бесплатных повторов нет."""
    monkeypatch.setattr(get_settings(), "wardrobe_feed_adds_max_per_day", 2)
    uid = await _user(sm, "+79995559103")
    await _category(sm)
    store_id = await _store(sm)
    pid = await _analysed_product(sm, mem_storage, store_id, "cycle", packshot=False)
    url = f"/shop/products/{pid}/wardrobe"

    assert (await api.post(url, headers=_auth(uid))).status_code == 200
    # Идемпотентный повтор не списывает — иначе ретрай на таймауте съедал бы бюджет.
    assert (await api.post(url, headers=_auth(uid))).status_code == 200
    assert (await api.delete(url, headers=_auth(uid))).status_code == 200
    assert (await api.post(url, headers=_auth(uid))).status_code == 200
    assert (await api.delete(url, headers=_auth(uid))).status_code == 200
    third = await api.post(url, headers=_auth(uid))
    assert third.status_code == 429, third.text
    assert third.json()["error"] == "wardrobe_shop_quota_exceeded"
    assert await _rows(sm, uid) == []


# ── Цвет вещи из магазина (план ленты 25.09, Ф3: «add_shop_product пишет цвет») ─────────────


async def test_add_writes_feed_colour_as_fallback(
    api: httpx.AsyncClient,
    sm: SM,
    mem_storage: MemoryStorageProvider,
    shop_on: None,
    wardrobe_on: None,
) -> None:
    """Sonnet товар ещё не разметил: в шкаф едет одна ось цвета из слова фида с доверием
    запасного пути; тепло — дефолтом по атомику."""
    from sqlalchemy import update

    uid = await _user(sm, "+79995559101")
    await _category(sm)
    store_id = await _store(sm)
    pid = await _product(sm, mem_storage, store_id)
    async with sm() as s, s.begin():
        await s.execute(
            update(ShopProduct).where(ShopProduct.id == pid).values(attrs={"color": "Чёрный"})
        )
    r = await api.post(f"/shop/products/{pid}/wardrobe", headers=_auth(uid))
    assert r.status_code == 200, r.text
    (wi,) = await _rows(sm, uid)
    assert wi.visual_attrs is not None
    assert wi.visual_attrs["color_primary"] == "BLACK"
    assert wi.visual_attrs["attrs_confidence"] == get_settings().shop_color_feed_confidence
    assert wi.visual_attrs["print"] is None and wi.visual_attrs["style_tags"] == []
    assert wi.warmth is WardrobeWarmth.MID


async def test_add_writes_the_sonnet_block_and_warmth(
    api: httpx.AsyncClient,
    sm: SM,
    mem_storage: MemoryStorageProvider,
    shop_on: None,
    wardrobe_on: None,
) -> None:
    from app.models.shop_product_features import ShopProductFeatures
    from app.services import shop_features

    uid = await _user(sm, "+79995559102")
    await _category(sm)
    store_id = await _store(sm)
    pid = await _product(sm, mem_storage, store_id)
    async with sm() as s, s.begin():
        prod = await s.get(ShopProduct, pid)
        assert prod is not None
        prod.attrs = {"color": "Чёрный"}  # фид говорит «чёрный», Sonnet увидел красное
        row = await shop_features.ensure_row(s, prod)
        shop_features.apply_sonnet(
            row,
            {
                "color_primary": "RED",
                "color_secondary": "WHITE",
                "color_confidence": 0.9,
                "print": "FLORAL",
                "fit": None,
                "length": "MIDI",
                "silhouette": "A_LINE",
                "material_look": "PLAIN",
                "style_tags": ["ROMANTIC"],
                "attrs_confidence": 0.8,
                "warmth": "LIGHT",
                "kids_gender": None,
            },
            sig="x",
            cache_key=None,
            model="m",
            batch_id="b",
            version=1,
        )
    r = await api.post(f"/shop/products/{pid}/wardrobe", headers=_auth(uid))
    assert r.status_code == 200, r.text
    (wi,) = await _rows(sm, uid)
    assert wi.visual_attrs == {
        "color_primary": "RED",
        "color_secondary": "WHITE",
        "print": "FLORAL",
        "fit": None,
        "length": "MIDI",
        "silhouette": "A_LINE",
        "material_look": "PLAIN",
        "style_tags": ["ROMANTIC"],
        "attrs_confidence": 0.8,
    }
    assert wi.warmth is WardrobeWarmth.LIGHT
    async with sm() as s:
        assert (await s.get(ShopProductFeatures, pid)) is not None


# ── Лимит бесплатного Шкафа (D-189) ──────────────────────────────────────────────────────────


@pytest.fixture
def selling_on(monkeypatch: pytest.MonkeyPatch) -> None:
    s = get_settings()
    monkeypatch.setattr(s, "billing_enabled", True)
    monkeypatch.setattr(s, "access_periods_enabled", True)
    monkeypatch.setattr(s, "yookassa_shop_id", "shop-test")
    monkeypatch.setattr(s, "yookassa_secret_key", "sk-test")


async def _upload(api: httpx.AsyncClient, uid: int) -> httpx.Response:
    return await api.post(
        "/wardrobe/items",
        headers=_auth(uid),
        files={"photo": ("x.jpg", _jpeg((10, 20, 30)), "image/jpeg")},
        data={"group_key": "TOPS"},
    )


async def _entitlement(api: httpx.AsyncClient, uid: int) -> bool:
    r = await api.get("/me/entitlements", headers=_auth(uid))
    assert r.status_code == 200, r.text
    return bool(r.json()["wardrobe_full"])


async def test_free_wardrobe_stops_at_five_and_delete_frees_a_place(
    api: httpx.AsyncClient, sm: SM, wardrobe_on: None, selling_on: None
) -> None:
    uid = await _user(sm, "+79995559701")
    ids = []
    for _ in range(5):
        r = await _upload(api, uid)
        assert r.status_code == 201, r.text
        ids.append(r.json()["id"])
    assert await _entitlement(api, uid) is True
    sixth = await _upload(api, uid)
    assert sixth.status_code == 402 and sixth.json()["error"] == "wardrobe_limit"
    assert len(await _rows(sm, uid)) == 5

    assert (await api.delete(f"/wardrobe/items/{ids[0]}", headers=_auth(uid))).status_code == 204
    assert await _entitlement(api, uid) is False
    assert (await _upload(api, uid)).status_code == 201


async def test_paid_plan_and_closed_cassa_have_no_wardrobe_limit(
    api: httpx.AsyncClient,
    sm: SM,
    wardrobe_on: None,
    selling_on: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    now = datetime.now(UTC)
    paid = await _user(sm, "+79995559702")
    async with sm() as s, s.begin():
        s.add(
            AccessPeriod(
                user_id=paid,
                plan="basic",
                starts_at=now - timedelta(days=1),
                ends_at=now + timedelta(days=29),
                source="comp",
                ticket="t",
            )
        )
    for _ in range(6):
        assert (await _upload(api, paid)).status_code == 201
    assert await _entitlement(api, paid) is False

    # Срок кончился: вещи на месте, новую добавить нельзя.
    async with sm() as s, s.begin():
        await s.execute(
            update(AccessPeriod).where(AccessPeriod.user_id == paid).values(ends_at=now)
        )
    assert len(await _rows(sm, paid)) == 6
    assert (await _upload(api, paid)).status_code == 402

    # Доступ не продаётся: вести некуда, лимита нет.
    monkeypatch.setattr(get_settings(), "access_periods_enabled", False)
    assert (await _upload(api, paid)).status_code == 201


async def test_in_wardrobe_button_counts_and_repeat_is_not_refused(
    api: httpx.AsyncClient,
    sm: SM,
    mem_storage: MemoryStorageProvider,
    shop_on: None,
    wardrobe_on: None,
    selling_on: None,
) -> None:
    uid = await _user(sm, "+79995559703")
    await _category(sm)
    store_id = await _store(sm)
    first = await _product(sm, mem_storage, store_id)
    second = await _product(sm, mem_storage, store_id, key="p2")
    for _ in range(4):
        assert (await _upload(api, uid)).status_code == 201

    url = f"/shop/products/{first}/wardrobe"
    assert (await api.post(url, headers=_auth(uid), json={"mine": True})).status_code == 200
    # Пятая вещь её, повтор того же нажатия идемпотентен, а шестая упирается.
    again = await api.post(url, headers=_auth(uid), json={"mine": True})
    assert again.status_code == 200 and again.json()["in_wardrobe"] is True
    other = f"/shop/products/{second}/wardrobe"
    blocked = await api.post(other, headers=_auth(uid), json={"mine": True})
    assert blocked.status_code == 402 and blocked.json()["error"] == "wardrobe_limit"
    # Строка для образа без `mine` не считается и не упирается: образы без лимита.
    system = await api.post(other, headers=_auth(uid))
    assert system.status_code == 200 and system.json()["in_wardrobe"] is False
