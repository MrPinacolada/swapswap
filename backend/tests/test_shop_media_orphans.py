"""Уборка сирот `shop/<store>/…` (роадмап Shop §7 п.7, построено 23.09).

Что заперто и почему:
- **упомянутое не трогаем** — ключи из `pictures` карточек любого статуса живы, даже если
  карточка HIDDEN: строка есть, товар может вернуться;
- **свежее не трогаем** — медиа-задача кладёт объект до коммита строки; ключ моложе grace
  выглядит сиротой ровно в этот зазор, и удалить его значит потерять кадр, который дописывается;
- **логотипы не трогаем** — они под `shop/stores/…`, другой префикс;
- **сухой прогон по умолчанию** — считает и пишет в лог, ничего не удаляет; удаление только с
  флагом. Формат строки лога один в обоих режимах.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import get_settings
from app.models.enums import ShopNetwork, ShopPlacement, ShopProductStatus
from app.models.shop import ShopProduct, ShopStore
from app.services import shop_media_orphans as orphans
from app.services.storage import MemoryStorageProvider

pytestmark = pytest.mark.asyncio

SM = async_sessionmaker[AsyncSession]


async def _seed(sm: SM) -> tuple[int, int]:
    """Магазин с двумя карточками: живой (обработанные кадры) и HIDDEN (тоже обработанные)."""
    async with sm() as s, s.begin():
        store = ShopStore(
            connector_key="admitad_finn_flare",
            network=ShopNetwork.ADMITAD,
            external_id="115422",
            name="Магазин",
            placement=ShopPlacement.MAIN,
            ready_for_feed=True,
        )
        s.add(store)
        await s.flush()
        live = ShopProduct(
            store_id=store.id,
            external_key="p1",
            title="Платье",
            price=1000,
            pictures=[
                {
                    "src": "https://cdn.example/1.jpg",
                    "preview_key": f"shop/{store.id}/1/aaaa.jpg",
                    "band_key": f"shop/{store.id}/1/aaaa-band.png",
                },
                "https://cdn.example/2.jpg",  # ещё не обработан — ключей нет
            ],
            out_url="https://ad.example/g/x/?subid={subid}",
            status=ShopProductStatus.ACTIVE,
        )
        hidden = ShopProduct(
            store_id=store.id,
            external_key="p2",
            title="Юбка",
            price=1000,
            pictures=[
                {
                    "src": "https://cdn.example/3.jpg",
                    "preview_key": f"shop/{store.id}/2/bbbb.jpg",
                    "band_key": f"shop/{store.id}/2/bbbb-band.png",
                }
            ],
            out_url="https://ad.example/g/y/?subid={subid}",
            status=ShopProductStatus.HIDDEN,
        )
        s.add_all([live, hidden])
        await s.flush()
        return store.id, live.id


def _storage(store_id: int, *, now: datetime) -> MemoryStorageProvider:
    st = MemoryStorageProvider()
    old = now - timedelta(days=3)
    fresh = now - timedelta(hours=1)
    keys = {
        # упомянутые
        f"shop/{store_id}/1/aaaa.jpg": old,
        f"shop/{store_id}/1/aaaa-band.png": old,
        f"shop/{store_id}/2/bbbb.jpg": old,
        f"shop/{store_id}/2/bbbb-band.png": old,
        # сироты: старый пересъём той же карточки
        f"shop/{store_id}/1/zzzz.jpg": old,
        f"shop/{store_id}/1/zzzz-band.png": old,
        # свежий, ещё не упомянутый — задача дописывает прямо сейчас
        f"shop/{store_id}/1/cccc.jpg": fresh,
        # логотип магазина — другой префикс
        f"shop/stores/{store_id}/logo-wide-ffff.png": old,
        # чужой магазин с похожим префиксом (1 → 12) — не наш
        f"shop/{store_id}2/9/dddd.jpg": old,
    }
    for key, ts in keys.items():
        st.store[key] = b"x"
        st.put_at[key] = ts
    return st


async def test_dry_run_counts_but_deletes_nothing(
    sm: SM, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setattr(get_settings(), "shop_media_orphan_delete", False)
    store_id, _ = await _seed(sm)
    now = datetime.now(UTC)
    storage = _storage(store_id, now=now)
    before = set(storage.store)

    with caplog.at_level(logging.INFO, logger="swap.shop.media"):
        totals = await orphans.sweep(sm, storage, get_settings(), now=now)

    assert totals == {"stores": 1, "listed": 7, "orphans": 2, "deleted": 0}
    assert set(storage.store) == before, "сухой прогон ничего не удаляет"
    line = next(r.getMessage() for r in caplog.records if "shop-media orphans:" in r.getMessage())
    assert f"store={store_id} listed=7 referenced=4 orphans=2 deleted=0 dry_run=True" in line


async def test_delete_removes_only_old_unreferenced_keys_of_the_store(
    sm: SM, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "shop_media_orphan_delete", True)
    store_id, _ = await _seed(sm)
    now = datetime.now(UTC)
    storage = _storage(store_id, now=now)

    totals = await orphans.sweep(sm, storage, get_settings(), now=now)
    assert totals == {"stores": 1, "listed": 7, "orphans": 2, "deleted": 2}
    left = set(storage.store)
    # Ушли ровно два старых неупомянутых ключа этого магазина.
    assert f"shop/{store_id}/1/zzzz.jpg" not in left
    assert f"shop/{store_id}/1/zzzz-band.png" not in left
    # Упомянутые (в т.ч. у HIDDEN-карточки), свежий, логотип и соседний магазин — на месте.
    for key in (
        f"shop/{store_id}/1/aaaa.jpg",
        f"shop/{store_id}/2/bbbb-band.png",
        f"shop/{store_id}/1/cccc.jpg",
        f"shop/stores/{store_id}/logo-wide-ffff.png",
        f"shop/{store_id}2/9/dddd.jpg",
    ):
        assert key in left, key


async def test_grace_is_a_setting_not_a_constant(sm: SM, monkeypatch: pytest.MonkeyPatch) -> None:
    """Сузили окно до получаса — часовой «свежий» ключ становится сиротой."""
    monkeypatch.setattr(get_settings(), "shop_media_orphan_delete", True)
    monkeypatch.setattr(get_settings(), "shop_media_orphan_grace_hours", 1)
    store_id, _ = await _seed(sm)
    now = datetime.now(UTC)
    storage = _storage(store_id, now=now)
    # Сдвигаем «свежий» ключ на два часа назад: старше нового окна.
    storage.put_at[f"shop/{store_id}/1/cccc.jpg"] = now - timedelta(hours=2)
    totals = await orphans.sweep(sm, storage, get_settings(), now=now)
    assert totals["orphans"] == 3 and totals["deleted"] == 3
