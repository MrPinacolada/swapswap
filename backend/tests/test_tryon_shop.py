"""Примерка товара магазина (05.10): выбор кадра по оценкам Sonnet и счётчики контекста ухода
в магазин (`shop_out_context`). Ручка `POST /tryon` клиента 1.x снята вместе с ним (25.10);
примерка 2.0 — `tryon_saved`, её тесты в `test_tryon_saved.py`.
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
from app.models.shop import ShopProduct, ShopStore
from app.models.user import User
from app.services import billing_service, shop_frames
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
            Category(key="DRESSES_DRESSES", name="Платья", group_key="DRESSES")
        )
        s.add(Category(key="SHOES_SNEAKERS", name="Кеды", group_key="SHOES"))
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
    assert all(e.session_id is None for e in rows)
    return [e.props or {} for e in rows]


def _counts(rows: list[dict[str, Any]], key: str) -> dict[Any, int]:
    out: dict[Any, int] = {}
    for r in rows:
        out[r[key]] = out.get(r[key], 0) + int(r["count"])
    return out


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

