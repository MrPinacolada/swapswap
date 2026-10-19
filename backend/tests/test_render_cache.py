"""SWAP 2.0, волна 0 (§2.4, §3.7): кэш кадров цепочки примерки и единая проверка согласия.

Кадры кэша — производные фото тела, то есть ПД. Тест держит, что они уходят при отзыве
трансграничного согласия, смене своего фото и по давности, а сироты в бакете добирает свип.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.models.new_accent import RenderCache
from app.models.user import User
from app.services import consent_gate, render_cache
from app.services.auth_service import ConsentCapture, submit_consent
from app.services.storage import MemoryStorageProvider

NOW = datetime(2026, 10, 19, 12, 0, tzinfo=UTC)


def _row(uid: int, key: str, *, prefix: str = "p", hit: datetime = NOW) -> RenderCache:
    return RenderCache(
        user_id=uid,
        body_hash="b" * 64,
        model_id="tryon-max",
        generation_mode="balanced",
        prefix_key=render_cache.prefix_key([(1, f"g-{prefix}", "tops")]),
        item_ids=[1],
        steps=1,
        s3_key=key,
        last_hit_at=hit,
    )


async def _user(sm: async_sessionmaker, phone: str, **kw: object) -> int:
    async with sm() as s, s.begin():
        u = User(phone=phone, **kw)  # type: ignore[arg-type]
        s.add(u)
        await s.flush()
        return u.id


def test_prefix_key_depends_on_order_file_and_category() -> None:
    a = render_cache.prefix_key([(1, "k1", "bottoms"), (2, "k2", "tops")])
    assert a != render_cache.prefix_key([(2, "k2", "tops"), (1, "k1", "bottoms")])
    assert a != render_cache.prefix_key([(1, "k1", "bottoms"), (2, "k2", "one-pieces")])
    assert a != render_cache.prefix_key([(1, "k1b", "bottoms"), (2, "k2", "tops")])
    assert a == render_cache.prefix_key([(1, "k1", "bottoms"), (2, "k2", "tops")])


async def test_sweep_drops_stale_rows_and_orphans_but_keeps_fresh(sm: async_sessionmaker) -> None:
    storage = MemoryStorageProvider()
    uid = await _user(sm, "+79995550601")
    for key in ("tryon-cache/fresh.jpg", "tryon-cache/stale.jpg", "tryon-cache/orphan.jpg"):
        await storage.put(key, b"x", "image/jpeg")
    storage.put_at["tryon-cache/orphan.jpg"] = NOW - timedelta(hours=30)
    async with sm() as s, s.begin():
        s.add(_row(uid, "tryon-cache/fresh.jpg", prefix="a", hit=NOW - timedelta(days=2)))
        s.add(_row(uid, "tryon-cache/stale.jpg", prefix="b", hit=NOW - timedelta(days=15)))
    out = await render_cache.sweep(sm, storage, now=NOW)
    assert out == {"stale": 1, "orphans": 1}
    assert set(storage.store) == {"tryon-cache/fresh.jpg"}


async def test_withdrawing_trans_border_consent_drops_body_frames(sm: async_sessionmaker) -> None:
    uid = await _user(sm, "+79995550602", trans_border_consent=True)
    async with sm() as s, s.begin():
        s.add(_row(uid, "tryon-cache/mine.jpg"))
    capture = ConsentCapture(
        version="1.0",
        phone_pd=True,
        geo_pd=False,
        trans_border=False,
        age18=True,
        tos=True,
        doc_hash_pp=None,
        doc_hash_tos=None,
        platform="ios",
    )
    keys = await submit_consent(sm, user_id=uid, capture=capture)
    assert keys == ["tryon-cache/mine.jpg"]
    async with sm() as s:
        assert (await s.scalars(select(RenderCache))).all() == []


def test_consent_gate_is_fail_closed_and_spares_the_stock_figure() -> None:
    with_consent = User(id=1, phone="+7", trans_border_consent=True)
    without = User(id=2, phone="+7", trans_border_consent=False)
    deleted = User(id=3, phone="+7", trans_border_consent=True, deleted_at=NOW)
    assert consent_gate.foreign_allowed(with_consent, "stylist")
    assert not consent_gate.foreign_allowed(without, "stylist")
    assert not consent_gate.foreign_allowed(deleted, "stylist")
    assert not consent_gate.foreign_allowed(None, "stylist")
    assert not consent_gate.foreign_allowed(with_consent, "something_new")
    # Готовая фигура — наш сток, согласия не требует; своё фото — требует.
    assert consent_gate.foreign_allowed(without, "tryon_body", body_key="models/m.jpg")
    assert not consent_gate.foreign_allowed(without, "tryon_body", body_key="tryon-model/a.jpg")


# ── кэш в цепочке воркера ────────────────────────────────────────────────────────────────────


@pytest.fixture
def accent_on(monkeypatch: pytest.MonkeyPatch) -> None:
    """Кэш кадров — только тем, кому 2.0 открыт (подпись волны 0, security L-3)."""
    from app.core.config import get_settings

    monkeypatch.setattr(get_settings(), "new_accent_enabled", True)


class _Fashn:
    """Считает вызовы; кадр шага — метка из вещи и входного кадра (видно, на чём рисовали)."""

    def __init__(self, fail_on: str | None = None) -> None:
        self.calls: list[str] = []
        self.fail_on = fail_on

    async def run(self, *, garment: bytes, model: bytes, **_: object) -> bytes:
        self.calls.append(garment.decode())
        if garment.decode() == self.fail_on:
            raise RuntimeError("provider down")
        return model + b"+" + garment


def _plan(*items: tuple[int, str]) -> list[dict[str, object]]:
    return [
        {"wardrobe_item_id": wid, "slot": "TOP", "fashn_category": "tops", "garment_key": key}
        for wid, key in items
    ]


async def _chain(
    sm: async_sessionmaker,
    storage: MemoryStorageProvider,
    uid: int,
    look_id: int,
    plan: list[dict[str, object]],
) -> None:
    from app.workers import look_tryon as worker

    await worker._process_look_tryon(
        sm,
        storage,
        user_id=uid,
        look_id=look_id,
        body_key="models/m.jpg",  # готовая фигура: согласие не нужно
        plan=plan,
        charge="",
        persist_model=True,
        kind="daily_look",
    )


async def test_second_look_pays_only_for_new_steps(
    sm: async_sessionmaker, monkeypatch: pytest.MonkeyPatch, accent_on: None
) -> None:
    from app.models.look import Look
    from app.workers import look_tryon as worker

    storage = MemoryStorageProvider()
    storage.store.update({"models/m.jpg": b"body", "g1": b"g1", "g2": b"g2", "g3": b"g3"})
    uid = await _user(sm, "+79995550611")
    async with sm() as s, s.begin():
        looks = [Look(user_id=uid), Look(user_id=uid)]
        s.add_all(looks)
        await s.flush()
        first, second = looks[0].id, looks[1].id
    fashn = _Fashn()
    monkeypatch.setattr(worker, "make_tryon_provider", lambda _s: fashn)

    await _chain(sm, storage, uid, first, _plan((1, "g1"), (2, "g2")))
    assert fashn.calls == ["g1", "g2"]
    # Тот же низ и верх + новая верхняя: два шага из кэша, платим только за третий, и рисуем его
    # на кадре «тело + g1 + g2», а не на голом теле.
    await _chain(sm, storage, uid, second, _plan((1, "g1"), (2, "g2"), (3, "g3")))
    assert fashn.calls == ["g1", "g2", "g3"]
    async with sm() as s:
        lk = await s.get(Look, second)
        assert lk is not None and lk.tryon_result_key is not None
    assert storage.store[lk.tryon_result_key] == b"body+g1+g2+g3"


async def test_partial_failure_keeps_successful_steps_and_missing_object_is_a_miss(
    sm: async_sessionmaker, monkeypatch: pytest.MonkeyPatch, accent_on: None
) -> None:
    from app.models.look import Look
    from app.workers import look_tryon as worker

    storage = MemoryStorageProvider()
    storage.store.update({"models/m.jpg": b"body", "g1": b"g1", "g2": b"g2"})
    uid = await _user(sm, "+79995550612")
    async with sm() as s, s.begin():
        looks = [Look(user_id=uid), Look(user_id=uid), Look(user_id=uid)]
        s.add_all(looks)
        await s.flush()
        ids = [lk.id for lk in looks]
    fashn = _Fashn(fail_on="g2")
    monkeypatch.setattr(worker, "make_tryon_provider", lambda _s: fashn)
    await _chain(sm, storage, uid, ids[0], _plan((1, "g1"), (2, "g2")))
    assert fashn.calls == ["g1", "g2"]
    # Упал второй шаг — первый всё равно в кэше: повтор не платит за него.
    fashn.fail_on = None
    await _chain(sm, storage, uid, ids[1], _plan((1, "g1"), (2, "g2")))
    assert fashn.calls == ["g1", "g2", "g2"]
    # Объекты кэша пропали из бакета — промах, цепочка целиком, а не падение.
    for key in [k for k in storage.store if k.startswith("tryon-cache/")]:
        del storage.store[key]
    await _chain(sm, storage, uid, ids[2], _plan((1, "g1"), (2, "g2")))
    assert fashn.calls[-2:] == ["g1", "g2"]


async def test_budget_flow_charges_per_step_and_stops_when_exhausted(
    sm: async_sessionmaker, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Волна 0 (§2.3): поток 2.0 списывает бюджет тарифа на КАЖДЫЙ шаг перед провайдером, строки
    расхода несут `funding='budget'`, тариф и период; бюджет кончился посреди — кадр частичный."""
    from datetime import UTC, datetime, timedelta

    from fakeredis.aioredis import FakeRedis

    from app.models.feature_usage import FeatureUsage
    from app.models.look import Look
    from app.workers import look_tryon as worker

    storage = MemoryStorageProvider()
    storage.store.update({"models/m.jpg": b"body", "g1": b"g1", "g2": b"g2"})
    uid = await _user(sm, "+79995550613")
    async with sm() as s, s.begin():
        lk = Look(user_id=uid)
        s.add(lk)
        await s.flush()
        look_id = lk.id
    fashn = _Fashn()
    monkeypatch.setattr(worker, "make_tryon_provider", lambda _s: fashn)
    monkeypatch.setattr(worker, "_budget_redis", FakeRedis(decode_responses=True))
    await worker._process_look_tryon(
        sm,
        storage,
        user_id=uid,
        look_id=look_id,
        body_key="models/m.jpg",
        plan=_plan((1, "g1"), (2, "g2")),
        charge="",
        persist_model=True,
        kind="daily_look",
        budget_ctx={
            "part": "look",
            "period_key": "2026-10-19",
            "plan": "basic",
            "allowance": 2,  # один вызов balanced
            "expire_at": (datetime.now(UTC) + timedelta(days=30)).isoformat(),
        },
    )
    assert fashn.calls == ["g1"]
    async with sm() as s:
        rows = (await s.scalars(select(FeatureUsage).where(FeatureUsage.user_id == uid))).all()
        lk2 = await s.get(Look, look_id)
    assert [(r.funding, r.plan, r.period_key, r.part, r.credits) for r in rows] == [
        ("budget", "basic", "2026-10-19", "look", 2)
    ]
    assert lk2 is not None and lk2.tryon_failed_slot == "TOP"


async def test_cache_is_off_for_users_outside_2_0(
    sm: async_sessionmaker, monkeypatch: pytest.MonkeyPatch
) -> None:
    """До релиза кэш кадров тела не ведётся у тех, кому 2.0 не открыт: срока кэша ещё нет в
    privacy (юр-тексты — в конце 2.0)."""
    from app.core.config import get_settings
    from app.models.look import Look
    from app.workers import look_tryon as worker

    monkeypatch.setattr(get_settings(), "new_accent_enabled", False)
    storage = MemoryStorageProvider()
    storage.store.update({"models/m.jpg": b"body", "g1": b"g1"})
    uid = await _user(sm, "+79995550614")
    async with sm() as s, s.begin():
        lk = Look(user_id=uid)
        s.add(lk)
        await s.flush()
        look_id = lk.id
    monkeypatch.setattr(worker, "make_tryon_provider", lambda _s: _Fashn())
    await _chain(sm, storage, uid, look_id, _plan((1, "g1")))
    assert not [k for k in storage.store if k.startswith("tryon-cache/")]
    async with sm() as s:
        assert (await s.scalars(select(RenderCache))).all() == []


async def test_full_hit_is_free_for_daily_look_but_paid_run_redraws_last_step(
    sm: async_sessionmaker, monkeypatch: pytest.MonkeyPatch, accent_on: None
) -> None:
    """Подпись волны 0 (tester MAJOR-2). Образ дня с полным попаданием не зовёт fashn вовсе.
    Оплаченная ручная примерка того же образа на тех же байтах тела берёт из кэша префикс, но
    последний шаг рисует заново: прежний кадр за списанный кредит — не то, за что платили. Кадры
    разового фото (`tryon-src/`, delete-after-fetch D-37) в кэш не пишутся."""
    from app.models.look import Look
    from app.workers import look_tryon as worker

    storage = MemoryStorageProvider()
    storage.store.update({"models/m.jpg": b"body", "g1": b"g1", "g2": b"g2"})
    uid = await _user(sm, "+79995550615", trans_border_consent=True)
    async with sm() as s, s.begin():
        looks = [Look(user_id=uid) for _ in range(3)]
        s.add_all(looks)
        await s.flush()
        ids = [lk.id for lk in looks]
    fashn = _Fashn()
    monkeypatch.setattr(worker, "make_tryon_provider", lambda _s: fashn)
    plan = _plan((1, "g1"), (2, "g2"))
    await _chain(sm, storage, uid, ids[0], plan)
    await _chain(sm, storage, uid, ids[1], plan)
    assert fashn.calls == ["g1", "g2"]  # второй образ дня — полное попадание, 0 вызовов
    async with sm() as s:
        rows_before = len((await s.scalars(select(RenderCache))).all())

    storage.store["tryon-src/once.jpg"] = b"body"  # разовое фото, байты как у фигуры
    await worker._process_look_tryon(
        sm,
        storage,
        user_id=uid,
        look_id=ids[2],
        body_key="tryon-src/once.jpg",
        plan=plan,
        charge="quota",
    )
    assert fashn.calls == ["g1", "g2", "g2"]  # префикс из кэша, последний шаг заново
    assert "tryon-src/once.jpg" not in storage.store  # D-37: разовое фото удалено
    async with sm() as s:
        assert len((await s.scalars(select(RenderCache))).all()) == rows_before


async def test_render_cache_metric_lands_in_analytics(
    sm: async_sessionmaker, monkeypatch: pytest.MonkeyPatch, accent_on: None
) -> None:
    """§2.4/§3.9: `look_render_cache {hit_steps, total_steps, calls}` — событием, без человека."""
    from app.models.analytics_event import AnalyticsEvent
    from app.models.look import Look
    from app.workers import look_tryon as worker

    storage = MemoryStorageProvider()
    storage.store.update({"models/m.jpg": b"body", "g1": b"g1", "g2": b"g2"})
    uid = await _user(sm, "+79995550616")
    async with sm() as s, s.begin():
        looks = [Look(user_id=uid), Look(user_id=uid)]
        s.add_all(looks)
        await s.flush()
        ids = [lk.id for lk in looks]
    monkeypatch.setattr(worker, "make_tryon_provider", lambda _s: _Fashn())
    await _chain(sm, storage, uid, ids[0], _plan((1, "g1")))
    await _chain(sm, storage, uid, ids[1], _plan((1, "g1"), (2, "g2")))
    async with sm() as s:
        rows = (
            await s.scalars(
                select(AnalyticsEvent)
                .where(AnalyticsEvent.event_type == "look_render_cache")
                .order_by(AnalyticsEvent.id)
            )
        ).all()
    assert [r.props for r in rows] == [
        {"hit_steps": 0, "total_steps": 1, "calls": 1},
        {"hit_steps": 1, "total_steps": 2, "calls": 1},
    ]
    assert all(r.actor_id is None for r in rows)


async def _store(
    sm: async_sessionmaker, storage: MemoryStorageProvider, uid: int, *, own: bool
) -> None:
    await render_cache.store(
        sm,
        storage,
        user_id=uid,
        body="b" * 64,
        model_id="tryon-max",
        mode="balanced",
        prefix=render_cache.prefix_key([(1, "g", "tops")]),
        item_ids=[1],
        frame=b"frame",
        ext="jpg",
        content_type="image/jpeg",
        own_photo=own,
    )


async def test_store_conflict_drops_its_own_object(sm: async_sessionmaker) -> None:
    """Параллельная цепочка успела раньше: строка одна, лишний объект удалён сразу (это ПД), а не
    оставлен свипу сирот."""
    storage = MemoryStorageProvider()
    uid = await _user(sm, "+79995550617", trans_border_consent=True)
    await _store(sm, storage, uid, own=True)
    await _store(sm, storage, uid, own=True)
    async with sm() as s:
        rows = (await s.scalars(select(RenderCache))).all()
    assert len(rows) == 1
    assert [k for k in storage.store if k.startswith("tryon-cache/")] == [rows[0].s3_key]


async def test_store_after_consent_withdrawal_keeps_nothing(sm: async_sessionmaker) -> None:
    """Согласие сняли, пока провайдер рисовал шаг (security L-2): кадр своего тела не встаёт ни
    строкой, ни объектом. Кадр на готовой фигуре согласия не требует."""
    storage = MemoryStorageProvider()
    uid = await _user(sm, "+79995550618", trans_border_consent=False)
    await _store(sm, storage, uid, own=True)
    async with sm() as s:
        assert (await s.scalars(select(RenderCache))).all() == []
    assert not [k for k in storage.store if k.startswith("tryon-cache/")]
    await _store(sm, storage, uid, own=False)
    async with sm() as s:
        assert len((await s.scalars(select(RenderCache))).all()) == 1


async def test_store_skips_frame_of_a_photo_replaced_mid_step(sm: async_sessionmaker) -> None:
    """Security, повторная проверка 19.10: своё фото сменили, пока провайдер рисовал шаг на
    прежнем, — кадр прежнего тела в кэш не встаёт."""
    storage = MemoryStorageProvider()
    uid = await _user(
        sm, "+79995550619", trans_border_consent=True, tryon_model_key="tryon-model/new.jpg"
    )
    await render_cache.store(
        sm,
        storage,
        user_id=uid,
        body="b" * 64,
        model_id="tryon-max",
        mode="balanced",
        prefix=render_cache.prefix_key([(1, "g", "tops")]),
        item_ids=[1],
        frame=b"frame",
        ext="jpg",
        content_type="image/jpeg",
        own_photo=True,
        body_key="tryon-model/old.jpg",
    )
    async with sm() as s:
        assert (await s.scalars(select(RenderCache))).all() == []
    assert not [k for k in storage.store if k.startswith("tryon-cache/")]
