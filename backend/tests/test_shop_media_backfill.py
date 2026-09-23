"""D-0.48: прогон «обработать все фото магазина» (`services/shop_media_backfill`).

Что здесь заперто и почему именно это:

- **пейсинг по глубине очереди** — 23.09 первый прогон Спортмастера положил в общую
  `arq:queue:media` 6 372 задания разом, и пользовательские вырезки гардероба встали бы за ними
  на часы (вычищать пришлось руками через Valkey). Тест на то, что тик молчит, пока очередь
  длинная, и докладывает ровно до цели, когда она рассосалась;
- **идемпотентность по кадрам** — карточка, у которой все кадры уже обработаны, в очередь не
  попадает вовсе: повторный запуск не перекачивает готовое;
- **курсор вперёд** — кадр, который не скачался (мёртвая ссылка магазина), остаётся сырым
  навсегда; без курсора прогон выбирал бы его на каждом тике и не заканчивался никогда;
- **пауза на выключенном магазине** — гасить каталог и продолжать жечь очередь нельзя.
"""

from __future__ import annotations

from typing import Any

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import get_settings
from app.models.enums import ShopNetwork, ShopPlacement, ShopProductStatus
from app.models.shop import ShopProduct, ShopStore
from app.services import shop_media_backfill as backfill

pytestmark = pytest.mark.asyncio

SM = async_sessionmaker[AsyncSession]


def _picture(processed: bool, n: int) -> Any:
    """Обработанный кадр — словарь с `preview_key`, необработанный — голая строка."""
    src = f"https://cdn.example/{n}.jpg"
    return {"src": src, "preview_key": f"shop/1/{n}.jpg"} if processed else src


async def _seed(sm: SM, *, products: list[list[bool]]) -> tuple[int, list[int]]:
    """Магазин с карточками; каждая карточка — список «кадр обработан?»."""
    async with sm() as s, s.begin():
        store = ShopStore(
            connector_key="admitad_finn_flare",
            network=ShopNetwork.ADMITAD,
            external_id="115422",
            name="Магазин А",
            placement=ShopPlacement.MAIN,
        )
        s.add(store)
        await s.flush()
        ids: list[int] = []
        for i, frames in enumerate(products):
            p = ShopProduct(
                store_id=store.id,
                external_key=f"p{i}",
                title=f"Товар {i}",
                price=1000,
                pictures=[_picture(done, j) for j, done in enumerate(frames)],
                out_url="https://ad.example/g/x/?subid={subid}",
                status=ShopProductStatus.ACTIVE,
            )
            s.add(p)
            await s.flush()
            ids.append(p.id)
        return store.id, ids


def _enqueuer(sink: list[int]) -> backfill.EnqueueMedia:
    async def _enqueue(product_id: int, limit: int | None) -> None:
        assert limit is None, "прогон просит ВСЕ кадры карточки, а не первые три"
        sink.append(product_id)

    return _enqueue


async def _tick(sm: SM, store_id: int, *, depth: int, sink: list[int]) -> dict[str, Any]:
    async def _depth() -> int:
        return depth

    async with sm() as s, s.begin():
        store = await s.get(ShopStore, store_id)
        assert store is not None
        return await backfill.tick_store(
            s,
            get_settings(),
            store,
            enqueue=_enqueuer(sink),
            queue_depth=_depth,
            store_is_live=lambda _st: True,
        )


async def test_очередь_занята_ничего_не_кладём(sm: SM) -> None:
    store_id, _ = await _seed(sm, products=[[False, False]] * 5)
    async with sm() as s, s.begin():
        store = await s.get(ShopStore, store_id)
        assert store is not None
        backfill.start(store, moderator_id=1)

    sink: list[int] = []
    target = get_settings().shop_media_backfill_queue_target
    result = await _tick(sm, store_id, depth=target, sink=sink)
    assert result == {"skipped": "queue_busy", "depth": target}
    assert sink == [], "пока медиа-воркер не разгрёб прошлую порцию, новую не подкладываем"


async def test_прогон_идёт_порциями_по_курсору_и_кончается(sm: SM) -> None:
    store_id, ids = await _seed(sm, products=[[False]] * 3)
    async with sm() as s, s.begin():
        store = await s.get(ShopStore, store_id)
        assert store is not None
        backfill.start(store, moderator_id=1)

    settings = get_settings()
    # Порция ограничена и партией, и свободным местом в очереди: берём место на две карточки.
    sink: list[int] = []
    result = await _tick(
        sm, store_id, depth=settings.shop_media_backfill_queue_target - 2, sink=sink
    )
    assert result["queued"] == 2 and sink == ids[:2]

    sink2: list[int] = []
    result = await _tick(sm, store_id, depth=0, sink=sink2)
    assert result["queued"] == 1 and sink2 == ids[2:], "курсор идёт вперёд, повторов нет"

    sink3: list[int] = []
    result = await _tick(sm, store_id, depth=0, sink=sink3)
    assert result == {"done": True} and sink3 == []
    async with sm() as s:
        store = await s.get(ShopStore, store_id)
        assert store is not None
        assert backfill.state_of(store)["status"] == backfill.DONE
        assert backfill.state_of(store)["queued"] == 3


async def test_готовые_карточки_в_очередь_не_попадают(sm: SM) -> None:
    """Идемпотентность: перекачивать уже обработанные кадры незачем."""
    store_id, ids = await _seed(sm, products=[[True, True], [True, False], [True]])
    async with sm() as s, s.begin():
        store = await s.get(ShopStore, store_id)
        assert store is not None
        backfill.start(store, moderator_id=1)
    sink: list[int] = []
    result = await _tick(sm, store_id, depth=0, sink=sink)
    assert sink == [ids[1]], "только карточка с сырым кадром"
    assert result["queued"] == 1


async def test_выключенный_магазин_ставит_прогон_на_паузу(sm: SM) -> None:
    store_id, _ = await _seed(sm, products=[[False]])
    async with sm() as s, s.begin():
        store = await s.get(ShopStore, store_id)
        assert store is not None
        backfill.start(store, moderator_id=1)

    sink: list[int] = []

    async def _depth() -> int:
        return 0

    async with sm() as s, s.begin():
        store = await s.get(ShopStore, store_id)
        assert store is not None
        result = await backfill.tick_store(
            s,
            get_settings(),
            store,
            enqueue=_enqueuer(sink),
            queue_depth=_depth,
            store_is_live=lambda _st: False,
        )
    assert result == {"paused": "store_disabled"} and sink == []
    async with sm() as s:
        store = await s.get(ShopStore, store_id)
        assert store is not None
        state = backfill.state_of(store)
        assert state["status"] == backfill.PAUSED and state["stopped_reason"] == "store_disabled"


async def test_прогресс_считается_по_кадрам_а_не_по_карточкам(sm: SM) -> None:
    store_id, _ = await _seed(sm, products=[[True, False, False], [True, True], [False]])
    async with sm() as s:
        done, total = await backfill.progress(s, store_id)
        pending = await backfill.queued_products(s, store_id)
    assert (done, total) == (3, 6)
    assert pending == 2, "карточек с сырыми кадрами — две из трёх"


async def test_курсор_не_возвращается_к_несмогшим_кадрам(sm: SM) -> None:
    """Кадр не скачался — карточка остаётся сырой. В рамках ОДНОГО прогона её больше не берём
    (иначе прогон не кончится), а повторный запуск даёт ей новый шанс."""
    store_id, ids = await _seed(sm, products=[[False]])
    async with sm() as s, s.begin():
        store = await s.get(ShopStore, store_id)
        assert store is not None
        backfill.start(store, moderator_id=1)
    sink: list[int] = []
    await _tick(sm, store_id, depth=0, sink=sink)
    assert sink == ids
    # Кадр так и не обработался — второй тик того же прогона его не повторяет.
    sink2: list[int] = []
    result = await _tick(sm, store_id, depth=0, sink=sink2)
    assert result == {"done": True} and sink2 == []
    # Новый запуск — новый шанс.
    async with sm() as s, s.begin():
        store = await s.get(ShopStore, store_id)
        assert store is not None
        backfill.start(store, moderator_id=1)
    sink3: list[int] = []
    await _tick(sm, store_id, depth=0, sink=sink3)
    assert sink3 == ids


# ── Мёртвые кадры (хвост D-0.48, 23.09) ─────────────────────────────────────────────────────


def _dead(n: int) -> dict[str, Any]:
    from app.services.shop_sync_service import MEDIA_DEAD_AFTER

    return {
        "src": f"https://cdn.example/dead-{n}.jpg",
        "fails": MEDIA_DEAD_AFTER,
        "failed_at": "2026-09-23T00:00:00",
    }


async def test_прогон_берёт_мёртвые_кадры_снова_это_ручное_попробуй_ещё_раз(sm: SM) -> None:
    """Снятие фида мёртвый кадр не гоняет (`test_shop_sync`), а запуск прогона из CRM — гоняет:
    это единственный способ дать ему ещё попытку после того, как магазин починил CDN."""
    store_id, ids = await _seed(sm, products=[[True], [True, False]])
    async with sm() as s, s.begin():
        first = await s.get(ShopProduct, ids[0])
        assert first is not None
        first.pictures = [_picture(True, 0), _dead(1)]
        store = await s.get(ShopStore, store_id)
        assert store is not None
        backfill.start(store, moderator_id=1)

    sink: list[int] = []
    result = await _tick(sm, store_id, depth=0, sink=sink)
    assert result["queued"] == 2 and sink == ids, "и мёртвый, и просто необработанный"


async def test_счётчики_CRM_считают_мёртвые_кадры_отдельно(sm: SM) -> None:
    """`_media_counts`: обработано / всего / карточек с необработанными / мёртвых. Мёртвый кадр
    входит и во «всего», и в «карточек с необработанными» — прогресс честно не доходит до 100 %,
    а отдельное число объясняет, почему. Запись со счётчиком — НЕ обработанная: в «обработано»
    её нет, хотя это словарь."""
    from app.services.admin_shop_service import _media_counts

    store_id, ids = await _seed(sm, products=[[True, False], [False]])
    async with sm() as s, s.begin():
        second = await s.get(ShopProduct, ids[1])
        assert second is not None
        # Две неудачи — ещё не мёртвый: считается просто необработанным.
        second.pictures = [_dead(1), {**_dead(2), "fails": 2}]
    async with sm() as s:
        counts = await _media_counts(s, store_id=store_id)
        done, total = await backfill.progress(s, store_id)
    assert counts[store_id] == (1, 4, 2, 1)
    assert (done, total) == (1, 4), "прогресс тем же правилом: словарь без preview_key не готов"
