"""Примерка товара магазина из ленты Shop (05.10): тот же `POST /tryon`, но с `product_id`.

Провайдер в тестах — заглушка, она возвращает фото вещи как есть. Поэтому «какой кадр ушёл
провайдеру» проверяется по цвету результата: кадры товара залиты разными цветами.
"""

from __future__ import annotations

import io
import time
from typing import Any

import httpx
import pytest
from PIL import Image, ImageStat
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import get_settings
from app.core.security import create_access_token
from app.models.analytics_event import AnalyticsEvent
from app.models.category import Category
from app.models.enums import ShopNetwork, ShopPlacement, ShopProductStatus
from app.models.feature_usage import FeatureUsage
from app.models.shop import ShopOutClick, ShopProduct, ShopStore
from app.models.tryon_result import TryOnResult
from app.models.user import User
from app.services import billing_service, shop_frames, wardrobe_service
from app.services.storage import MemoryStorageProvider

SM = async_sessionmaker[AsyncSession]

RED = (200, 40, 40)
GREEN = (40, 180, 60)
BLUE = (40, 60, 200)


def _auth(user_id: int) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_access_token(user_id)}"}


def _jpeg(color: tuple[int, int, int], size: tuple[int, int] = (240, 320)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", color=color, size=size).save(buf, "JPEG")
    return buf.getvalue()


def _mean_rgb(data: bytes) -> tuple[int, int, int]:
    with Image.open(io.BytesIO(data)) as img:
        r, g, b = ImageStat.Stat(img.convert("RGB")).mean
    return round(r), round(g), round(b)


def _close(a: tuple[int, int, int], b: tuple[int, int, int], tol: int = 10) -> bool:
    return all(abs(x - y) <= tol for x, y in zip(a, b, strict=True))


@pytest.fixture
def shop_on(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_settings(), "shop_feed_enabled", True)


async def _user(sm: SM, phone: str) -> int:
    async with sm() as s, s.begin():
        u = User(phone=phone, name="Аня", trans_border_consent=True)
        s.add(u)
        await s.flush()
        return u.id


async def _store(sm: SM, *, placement: ShopPlacement = ShopPlacement.MAIN) -> int:
    async with sm() as s, s.begin():
        s.add(
            Category(key="DRESSES_DRESSES", name="Платья", base_price_points=9, group_key="DRESSES")
        )
        s.add(Category(key="SHOES_SNEAKERS", name="Кеды", base_price_points=9, group_key="SHOES"))
        st = ShopStore(
            connector_key="admitad_a",
            network=ShopNetwork.ADMITAD,
            ready_for_feed=True,
            external_id="1",
            name="Магазин А",
            placement=placement,
            enabled=True,
        )
        s.add(st)
        await s.flush()
        return st.id


def _src(n: int) -> str:
    return f"https://cdn.example/p-{n}.jpg"


async def _pictures(
    storage: MemoryStorageProvider, store_id: int, colors: list[tuple[int, int, int]]
) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for n, color in enumerate(colors):
        key = f"shop/{store_id}/p/{n}.jpg"
        await storage.put(key, _jpeg(color), "image/jpeg")
        out.append({"src": _src(n), "preview_key": key})
    return out


def _analysis(fits: list[tuple[int, int]]) -> dict[str, Any]:
    """`frame_analysis` с оценками по кадрам: пары (tryon_fit, packshot_fit) в порядке кадров."""
    return {
        "v": 1,
        "order": [_src(n) for n in range(len(fits))],
        "confidence": 0.5,
        "frames": {
            _src(n): {"tryon_fit": t, "packshot_fit": p, "item_fit": 2}
            for n, (t, p) in enumerate(fits)
        },
    }


async def _product(
    sm: SM,
    store_id: int,
    pictures: list[Any],
    *,
    frame_analysis: dict[str, Any] | None = None,
    category_key: str = "DRESSES_DRESSES",
    status: ShopProductStatus = ShopProductStatus.ACTIVE,
    attrs: dict[str, Any] | None = None,
) -> int:
    async with sm() as s, s.begin():
        p = ShopProduct(
            store_id=store_id,
            external_key="p",
            title="Платье в цветочек",
            category_key=category_key,
            price=2990,
            pictures=pictures,
            out_url="https://ad.example/g/p/?subid={subid}",
            status=status,
            frame_analysis=frame_analysis,
            attrs=attrs or {},
        )
        s.add(p)
        await s.flush()
        return p.id


def _post(api: httpx.AsyncClient, uid: int, **data: int) -> Any:
    return api.post(
        "/tryon",
        data={k: str(v) for k, v in data.items()},
        files={"file": ("me.jpg", _jpeg((210, 190, 170)), "image/jpeg")},
        headers=_auth(uid),
    )


def _result_bytes(storage: MemoryStorageProvider) -> bytes:
    keys = [k for k in storage.store if k.startswith("tryon/")]
    assert len(keys) == 1
    stored = storage.store[keys[0]]
    return stored[0] if isinstance(stored, tuple) else stored


async def _balance(sm: SM, uid: int) -> int:
    return await billing_service.get_balance(sm, get_settings(), uid)


# ── выбор кадра ──────────────────────────────────────────────────────────────────────────────


async def test_product_tryon_sends_the_frame_sonnet_scored_best(
    api: httpx.AsyncClient, sm: SM, mem_storage: MemoryStorageProvider, shop_on: None
) -> None:
    uid = await _user(sm, "+79995551001")
    store_id = await _store(sm)
    pics = await _pictures(mem_storage, store_id, [RED, GREEN, BLUE])
    pid = await _product(sm, store_id, pics, frame_analysis=_analysis([(1, 0), (3, 0), (0, 3)]))

    r = await _post(api, uid, product_id=pid)

    assert r.status_code == 200, r.text
    body = r.json()
    assert body["remaining_today"] == get_settings().tryon_welcome_credits - 1
    # Первый по порядку магазина кадр красный, пэкшот синий, а провайдеру ушёл зелёный: у него
    # лучший `tryon_fit`.
    assert _close(_mean_rgb(_result_bytes(mem_storage)), GREEN)
    # Фото тела не пережило вызов (delete-after-fetch), как у вещи Даром.
    assert not any(k.startswith("tryon-src/") for k in mem_storage.store)
    async with sm() as s:
        row = (await s.scalars(select(TryOnResult).where(TryOnResult.user_id == uid))).one()
        usage = (await s.scalars(select(FeatureUsage))).all()
        done = (
            await s.scalars(
                select(AnalyticsEvent).where(AnalyticsEvent.event_type == "tryon_succeeded")
            )
        ).one()
    assert (row.item_id, row.shop_product_id) == (None, pid)
    assert [(u.feature, u.user_id, u.ref_id) for u in usage] == [("tryon_feed", uid, row.id)]
    # Источник и способ выбора кадра есть, id товара в событии нет (D-60).
    assert done.props is not None
    assert done.props["source"] == "shop" and done.props["frame"] == "tryon"
    assert done.props["store_id"] == store_id and "product_id" not in done.props


async def test_product_tryon_takes_a_packshot_when_no_frame_fits_tryon(
    api: httpx.AsyncClient, sm: SM, mem_storage: MemoryStorageProvider, shop_on: None
) -> None:
    uid = await _user(sm, "+79995551002")
    store_id = await _store(sm)
    pics = await _pictures(mem_storage, store_id, [RED, BLUE])
    pid = await _product(sm, store_id, pics, frame_analysis=_analysis([(0, 1), (0, 3)]))

    r = await _post(api, uid, product_id=pid)

    assert r.status_code == 200, r.text
    assert _close(_mean_rgb(_result_bytes(mem_storage)), BLUE)


async def test_product_without_analysis_falls_back_to_the_first_frame(
    api: httpx.AsyncClient, sm: SM, mem_storage: MemoryStorageProvider, shop_on: None
) -> None:
    uid = await _user(sm, "+79995551003")
    store_id = await _store(sm)
    pics = await _pictures(mem_storage, store_id, [RED, GREEN])
    pid = await _product(sm, store_id, pics)

    r = await _post(api, uid, product_id=pid)

    assert r.status_code == 200, r.text
    assert _close(_mean_rgb(_result_bytes(mem_storage)), RED)
    async with sm() as s:
        done = (
            await s.scalars(
                select(AnalyticsEvent).where(AnalyticsEvent.event_type == "tryon_succeeded")
            )
        ).one()
    assert done.props is not None and done.props["frame"] == "first"


async def test_product_is_refused_when_sonnet_found_no_usable_frame(
    api: httpx.AsyncClient, sm: SM, mem_storage: MemoryStorageProvider, shop_on: None
) -> None:
    """Разбор был и ни один кадр не годится: отказ ДО списания, и карточка пилюлю не рисует."""
    uid = await _user(sm, "+79995551004")
    store_id = await _store(sm)
    pics = await _pictures(mem_storage, store_id, [RED, GREEN])
    pid = await _product(sm, store_id, pics, frame_analysis=_analysis([(0, 1), (0, 0)]))
    before = await _balance(sm, uid)

    r = await _post(api, uid, product_id=pid)

    assert r.status_code == 422 and r.json()["error"] == "tryon_not_available"
    assert await _balance(sm, uid) == before
    assert not any(k.startswith(("tryon-src/", "tryon/")) for k in mem_storage.store)
    card = await api.get(f"/shop/products/{pid}", headers=_auth(uid))
    assert card.status_code == 200 and card.json()["tryon_available"] is False


def test_tryon_frame_ignores_scores_of_frames_the_store_removed() -> None:
    """Оценки от прежнего набора кадров не считаются разбором: кадр сменился, значит молчим и
    берём первый, а не отказываем по чужому вердикту."""
    prod = ShopProduct(
        store_id=1,
        external_key="p",
        title="Платье",
        price=1,
        pictures=[_src(7), _src(8)],
        out_url="https://ad.example/",
        frame_analysis={"frames": {_src(0): {"tryon_fit": 0, "packshot_fit": 0}}},
    )
    frame = shop_frames.tryon_frame(prod)
    assert frame is not None and (frame.src, frame.source) == (_src(7), "first")


# ── гейты ────────────────────────────────────────────────────────────────────────────────────


async def test_card_flag_and_endpoint_agree_on_what_can_be_tried_on(
    api: httpx.AsyncClient, sm: SM, mem_storage: MemoryStorageProvider, shop_on: None
) -> None:
    uid = await _user(sm, "+79995551005")
    store_id = await _store(sm)
    pics = await _pictures(mem_storage, store_id, [RED])
    ok = await _product(sm, store_id, pics)
    before = await _balance(sm, uid)

    card = await api.get(f"/shop/products/{ok}", headers=_auth(uid))
    assert card.status_code == 200 and card.json()["tryon_available"] is True

    async with sm() as s, s.begin():
        prod = await s.get(ShopProduct, ok)
        assert prod is not None
        prod.attrs = {"branch": "kids"}  # детская ветка: люди у нас взрослые
    card = await api.get(f"/shop/products/{ok}", headers=_auth(uid))
    assert card.json()["tryon_available"] is False
    r = await _post(api, uid, product_id=ok)
    assert r.status_code == 422 and r.json()["error"] == "tryon_not_available"

    async with sm() as s, s.begin():
        prod = await s.get(ShopProduct, ok)
        assert prod is not None
        prod.attrs = {}
        prod.category_key = "SHOES_SNEAKERS"  # обувь не примеряется, как у вещи Даром (D-57)
    card = await api.get(f"/shop/products/{ok}", headers=_auth(uid))
    assert card.json()["tryon_available"] is False
    r = await _post(api, uid, product_id=ok)
    assert r.status_code == 422 and r.json()["error"] == "tryon_not_available"

    async with sm() as s, s.begin():
        prod = await s.get(ShopProduct, ok)
        assert prod is not None
        prod.category_key = "DRESSES_DRESSES"
        prod.status = ShopProductStatus.SOLD_OUT  # распроданное открывается, но не примеряется
    r = await _post(api, uid, product_id=ok)
    assert r.status_code == 422 and r.json()["error"] == "tryon_not_available"

    assert await _balance(sm, uid) == before


async def test_product_tryon_404_for_unknown_product_and_disabled_shop(
    api: httpx.AsyncClient,
    sm: SM,
    mem_storage: MemoryStorageProvider,
    shop_on: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    uid = await _user(sm, "+79995551006")
    store_id = await _store(sm)
    pid = await _product(sm, store_id, await _pictures(mem_storage, store_id, [RED]))

    r = await _post(api, uid, product_id=pid + 1000)
    assert r.status_code == 404 and r.json()["error"] == "not_found"

    monkeypatch.setattr(get_settings(), "shop_feed_enabled", False)
    r = await _post(api, uid, product_id=pid)
    assert r.status_code == 404 and r.json()["error"] == "not_found"


async def test_tryon_needs_exactly_one_target(
    api: httpx.AsyncClient, sm: SM, mem_storage: MemoryStorageProvider, shop_on: None
) -> None:
    uid = await _user(sm, "+79995551007")
    store_id = await _store(sm)
    pid = await _product(sm, store_id, await _pictures(mem_storage, store_id, [RED]))

    neither = await _post(api, uid)
    both = await _post(api, uid, product_id=pid, item_id=1)

    assert neither.status_code == 422 and neither.json()["error"] == "tryon_target_required"
    assert both.status_code == 422 and both.json()["error"] == "tryon_target_required"


async def test_unreachable_store_photo_costs_nothing_and_stores_no_body_photo(
    api: httpx.AsyncClient,
    sm: SM,
    mem_storage: MemoryStorageProvider,
    shop_on: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """CDN магазина не отдал кадр: отказ до списания и до записи фото тела в хранилище."""
    uid = await _user(sm, "+79995551008")
    store_id = await _store(sm)
    pid = await _product(sm, store_id, [_src(0)])  # кадр не обработан, превью в нашем S3 нет
    before = await _balance(sm, uid)

    async def _no_bytes(*_: Any, **__: Any) -> None:
        return None

    monkeypatch.setattr(wardrobe_service, "shop_frame_bytes", _no_bytes)
    r = await _post(api, uid, product_id=pid)

    assert r.status_code == 422 and r.json()["error"] == "tryon_garment_unavailable"
    assert await _balance(sm, uid) == before
    assert not any(k.startswith("tryon-src/") for k in mem_storage.store)


async def test_my_results_tell_a_product_from_an_item(
    api: httpx.AsyncClient, sm: SM, mem_storage: MemoryStorageProvider, shop_on: None
) -> None:
    uid = await _user(sm, "+79995551009")
    store_id = await _store(sm)
    pid = await _product(sm, store_id, await _pictures(mem_storage, store_id, [RED]))
    assert (await _post(api, uid, product_id=pid)).status_code == 200

    r = await api.get("/tryon/results", headers=_auth(uid))

    assert r.status_code == 200
    assert [(x["item_id"], x["product_id"]) for x in r.json()] == [(None, pid)]


# ── уход в магазин после примерки (T-tryon-shop-3) ───────────────────────────────────────────


async def _events(sm: SM, event_type: str) -> list[AnalyticsEvent]:
    async with sm() as s:
        return list(
            await s.scalars(
                select(AnalyticsEvent)
                .where(AnalyticsEvent.event_type == event_type)
                .order_by(AnalyticsEvent.id)
            )
        )


async def _flush_context(sm: SM) -> list[dict[str, Any]]:
    """Сбросить счётчики контекста так, будто наступил следующий час, и вернуть строки."""
    import time

    from redis.asyncio import Redis

    from app.services import shop_signal_service

    r = Redis.from_url(get_settings().redis_url, decode_responses=True)
    try:
        async with sm() as s, s.begin():
            _n, taken = await shop_signal_service.flush_out_context(s, r, now=time.time() + 3600)
        await shop_signal_service.drop_out_context_keys(r, taken)
        leftover = [k async for k in r.scan_iter(match="outctx*")]
    finally:
        await r.aclose()
    assert leftover == [], "сброшенные часы удаляются из Valkey"
    rows = await _events(sm, "shop_out_context")
    assert all(e.session_id is None and e.item_id is None for e in rows)
    return [e.props or {} for e in rows]


def _counts(rows: list[dict[str, Any]], key: str) -> dict[Any, int]:
    out: dict[Any, int] = {}
    for r in rows:
        out[r[key]] = out.get(r[key], 0) + int(r["count"])
    return out


async def test_out_context_counts_uses_after_a_tryon_without_a_row_per_out(
    api: httpx.AsyncClient, sm: SM, mem_storage: MemoryStorageProvider, shop_on: None
) -> None:
    """Путь «примерила → ушла в магазин» считается почасовым агрегатом (security 05.10, M-1):
    строки на уход нет, поэтому признак не склеить с кликом ни по времени, ни по id."""
    uid = await _user(sm, "+79995551010")
    other = await _user(sm, "+79995551011")
    store_id = await _store(sm)
    pid = await _product(sm, store_id, await _pictures(mem_storage, store_id, [RED]))

    assert (await api.post(f"/shop/products/{pid}/out", headers=_auth(uid))).status_code == 200
    assert (await _post(api, uid, product_id=pid)).status_code == 200
    assert (await api.post(f"/shop/products/{pid}/out", headers=_auth(uid))).status_code == 200
    # Чужая примерка не делает уход «после примерки»: признак про этого человека.
    assert (await api.post(f"/shop/products/{pid}/out", headers=_auth(other))).status_code == 200

    # До сброса строк контекста нет вовсе: в момент ухода в базу пишется только клик.
    assert await _events(sm, "shop_out_context") == []
    rows = await _flush_context(sm)
    assert _counts(rows, "after_tryon") == {False: 2, True: 1}
    assert all(set(r) == {"hour", "entry", "in_wardrobe", "after_tryon", "count"} for r in rows)
    # D-183: события клика в потоке больше нет — уход живёт только в журнале, без признаков про
    # человека; товар на месте.
    assert await _events(sm, "shop_out") == []
    async with sm() as s:
        clicks = list(await s.scalars(select(ShopOutClick)))
    assert [c.product_id for c in clicks] == [pid, pid, pid]
    assert {"after_tryon", "in_wardrobe", "entry", "user_id"}.isdisjoint(
        ShopOutClick.__table__.columns.keys()
    )


async def test_out_context_counts_where_the_button_was_pressed(
    api: httpx.AsyncClient, sm: SM, mem_storage: MemoryStorageProvider, shop_on: None
) -> None:
    """Уход из шторки примерки отличим от ухода с экрана товара (`entry`). Незнакомая метка не
    роняет уход: это аналитика на денежной ручке."""
    uid = await _user(sm, "+79995551012")
    store_id = await _store(sm)
    pid = await _product(sm, store_id, await _pictures(mem_storage, store_id, [RED]))

    for body in ({"entry": "tryon"}, {"entry": "feed"}, {"entry": "from-the-future"}, None):
        r = await api.post(f"/shop/products/{pid}/out", json=body, headers=_auth(uid))
        assert r.status_code == 200, r.text

    assert _counts(await _flush_context(sm), "entry") == {"tryon": 1, "feed": 1, "": 2}


async def test_hour_already_written_is_not_written_twice(
    api: httpx.AsyncClient, sm: SM, mem_storage: MemoryStorageProvider, shop_on: None
) -> None:
    """Valkey моргнул между коммитом и удалением ключа: следующий прогон не пишет час второй раз
    (security 05.10, LOW)."""
    import time

    from redis.asyncio import Redis

    from app.services import shop_signal_service

    uid = await _user(sm, "+79995551015")
    store_id = await _store(sm)
    pid = await _product(sm, store_id, await _pictures(mem_storage, store_id, [RED]))
    assert (await api.post(f"/shop/products/{pid}/out", headers=_auth(uid))).status_code == 200

    r = Redis.from_url(get_settings().redis_url, decode_responses=True)
    try:
        for _ in range(2):  # ключ не удалён после первого прогона
            async with sm() as s, s.begin():
                await shop_signal_service.flush_out_context(s, r, now=time.time() + 3600)
    finally:
        await r.aclose()
    assert len(await _events(sm, "shop_out_context")) == 1


async def test_current_hour_is_not_flushed_yet(
    api: httpx.AsyncClient, sm: SM, mem_storage: MemoryStorageProvider, shop_on: None
) -> None:
    """Текущий час ещё копится: сброс его не трогает, иначе в агрегате за час была бы одна
    строка с одним уходом, то есть та же строка на уход."""
    import time

    from redis.asyncio import Redis

    from app.services import shop_signal_service

    uid = await _user(sm, "+79995551014")
    store_id = await _store(sm)
    pid = await _product(sm, store_id, await _pictures(mem_storage, store_id, [RED]))
    assert (await api.post(f"/shop/products/{pid}/out", headers=_auth(uid))).status_code == 200

    r = Redis.from_url(get_settings().redis_url, decode_responses=True)
    try:
        async with sm() as s, s.begin():
            n, _taken = await shop_signal_service.flush_out_context(s, r, now=time.time())
        assert n == 0
        assert [k async for k in r.scan_iter(match="outctx:*")] != []
    finally:
        await r.aclose()
    assert await _events(sm, "shop_out_context") == []


async def test_product_tryon_attempts_are_capped_before_the_store_cdn(
    api: httpx.AsyncClient,
    sm: SM,
    mem_storage: MemoryStorageProvider,
    shop_on: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Security 05.10 (M-2): битое фото тела после скачанного кадра не тратит ни кредит, ни
    дневной слот, поэтому у попыток свой потолок, и он срабатывает ДО похода на CDN."""
    from app.core import ratelimit

    monkeypatch.setattr(ratelimit, "TRYON_TARGET_PER_MIN", 2)
    # Окно фиксированное по сетке минут: без замороженных часов четыре вызова на стыке двух
    # минут считаются 1, 2, 1, 2 и потолок не срабатывает (префлайт 10.10, один раз из многих).
    # Середина будущей минуты, как в `test_feed_read_rate_limit`: прошлое EXPIREAT гасит ключ.
    fixed = (time.time() // 60 + 1) * 60 + 30
    monkeypatch.setattr(ratelimit, "_clock", lambda: fixed)
    uid = await _user(sm, "+79995551013")
    store_id = await _store(sm)
    pid = await _product(sm, store_id, [_src(0)])
    calls: list[int] = []

    async def _count(*_: Any, **__: Any) -> None:
        calls.append(1)
        return None

    monkeypatch.setattr(wardrobe_service, "shop_frame_bytes", _count)
    codes = [(await _post(api, uid, product_id=pid)).status_code for _ in range(4)]

    assert codes == [422, 422, 429, 429]
    assert len(calls) == 2
