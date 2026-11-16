"""Образ одним запросом `/v1/agent/images` (SPEC-2, шаг 11): второй путь рядом с цепочкой.

Держит: путь включается только выключателем, зовёт провайдера один раз на образ и пишет одну строку
расхода в один кредит; отказ нового способа уводит тот же образ в цепочку; режим без снятой цены и
образ из одной вещи идут цепочкой; в задании нет ничего, кроме слов из закрытого списка.
"""

from __future__ import annotations

from collections.abc import Sequence

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.core.config import get_settings
from app.models.feature_usage import FeatureUsage
from app.models.look import Look
from app.models.user import User
from app.services import fashn_credits, tryon
from app.services.storage import MemoryStorageProvider
from app.workers import look_tryon as worker


class _Fashn:
    def __init__(self, *, agent_fails: bool = False) -> None:
        self.chain: list[str] = []
        self.agent: list[tuple[list[str], bool]] = []
        self.agent_fails = agent_fails

    async def run(self, *, garment: bytes, model: bytes, **_: object) -> bytes:
        self.chain.append(garment.decode())
        return model + b"+" + garment

    async def run_look(
        self,
        *,
        model: bytes,
        garments: Sequence[tuple[bytes, str, str]],
        dressed: bool = False,
        **_: object,
    ) -> bytes:
        self.agent.append(([slot for _b, _m, slot in garments], dressed))
        if self.agent_fails:
            raise RuntimeError("experimental endpoint down")
        return model + b"*" + b"*".join(g for g, _m, _s in garments)


def _plan(*items: tuple[int, str, str]) -> list[dict[str, object]]:
    return [
        {"wardrobe_item_id": wid, "slot": slot, "fashn_category": "tops", "garment_key": key}
        for wid, key, slot in items
    ]


THREE = _plan((1, "g1", "BOTTOM"), (2, "g2", "TOP"), (3, "g3", "OUTERWEAR"))


async def _setup(
    sm: async_sessionmaker, phone: str, n: int = 1
) -> tuple[int, list[int], MemoryStorageProvider]:
    storage = MemoryStorageProvider()
    storage.store.update({"models/m.jpg": b"body", "g1": b"g1", "g2": b"g2", "g3": b"g3"})
    async with sm() as s, s.begin():
        u = User(phone=phone)
        s.add(u)
        await s.flush()
        looks = [Look(user_id=u.id) for _ in range(n)]
        s.add_all(looks)
        await s.flush()
        return u.id, [lk.id for lk in looks], storage


async def _run(
    sm: async_sessionmaker,
    storage: MemoryStorageProvider,
    uid: int,
    look_id: int,
    plan: list[dict[str, object]],
    mode: str | None = None,
) -> None:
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
        generation_mode=mode,
    )


async def _usage(sm: async_sessionmaker, look_id: int) -> list[tuple[str | None, int, int]]:
    async with sm() as s:
        rows = await s.scalars(
            select(FeatureUsage).where(FeatureUsage.ref_id == look_id).order_by(FeatureUsage.id)
        )
        return [(r.model, r.calls, r.credits or 0) for r in rows]


async def _frame(sm: async_sessionmaker, storage: MemoryStorageProvider, look_id: int) -> bytes:
    async with sm() as s:
        lk = await s.get(Look, look_id)
        assert lk is not None and lk.tryon_result_key is not None
        assert lk.render_state == "ready"
        return storage.store[lk.tryon_result_key]


async def test_agent_mode_makes_one_call_and_one_credit(
    sm: async_sessionmaker, monkeypatch: pytest.MonkeyPatch
) -> None:
    uid, (look_id,), storage = await _setup(sm, "+79995551101")
    fashn = _Fashn()
    monkeypatch.setattr(worker, "make_tryon_provider", lambda _s: fashn)
    assert get_settings().tryon_look_mode == "agent"  # по умолчанию (владелец 16.11)

    await _run(sm, storage, uid, look_id, THREE)

    assert fashn.agent == [(["BOTTOM", "TOP", "OUTERWEAR"], False)] and fashn.chain == []
    assert await _frame(sm, storage, look_id) == b"body*g1*g2*g3"
    assert await _usage(sm, look_id) == [("agent-images", 1, 1)]


async def test_chain_mode_is_the_rollback(
    sm: async_sessionmaker, monkeypatch: pytest.MonkeyPatch
) -> None:
    uid, (look_id,), storage = await _setup(sm, "+79995551102")
    fashn = _Fashn()
    monkeypatch.setattr(worker, "make_tryon_provider", lambda _s: fashn)
    monkeypatch.setattr(get_settings(), "tryon_look_mode", "chain")  # откат одним env

    await _run(sm, storage, uid, look_id, THREE)

    assert fashn.agent == [] and fashn.chain == ["g1", "g2", "g3"]
    assert await _usage(sm, look_id) == [("tryon-max", 1, 2)] * 3


async def test_agent_failure_falls_back_to_the_chain(
    sm: async_sessionmaker, monkeypatch: pytest.MonkeyPatch
) -> None:
    uid, (look_id,), storage = await _setup(sm, "+79995551103")
    fashn = _Fashn(agent_fails=True)
    monkeypatch.setattr(worker, "make_tryon_provider", lambda _s: fashn)

    await _run(sm, storage, uid, look_id, THREE)

    assert len(fashn.agent) == 1 and fashn.chain == ["g1", "g2", "g3"]
    assert await _frame(sm, storage, look_id) == b"body+g1+g2+g3"
    # Попытка нового способа в журнале есть, цепочка следом: расход виден целиком.
    assert [m for m, _c, _k in await _usage(sm, look_id)] == ["agent-images"] + ["tryon-max"] * 3


async def test_single_garment_and_unpriced_mode_stay_on_the_chain(
    sm: async_sessionmaker, monkeypatch: pytest.MonkeyPatch
) -> None:
    uid, (one, quality), storage = await _setup(sm, "+79995551104", n=2)
    fashn = _Fashn()
    monkeypatch.setattr(worker, "make_tryon_provider", lambda _s: fashn)

    await _run(sm, storage, uid, one, _plan((1, "g1", "TOP")))
    assert fashn.agent == [] and fashn.chain == ["g1"]
    # Режим входа `quality`: цена нового способа в нём не снята, идём цепочкой (свой ключ кэша).
    await _run(sm, storage, uid, quality, THREE, mode="quality")
    assert fashn.agent == [] and fashn.chain == ["g1", "g1", "g2", "g3"]


async def test_agent_starts_from_the_cached_prefix(
    sm: async_sessionmaker, monkeypatch: pytest.MonkeyPatch
) -> None:
    uid, (first, second), storage = await _setup(sm, "+79995551105", n=2)
    fashn = _Fashn()
    monkeypatch.setattr(worker, "make_tryon_provider", lambda _s: fashn)
    await _run(sm, storage, uid, first, _plan((1, "g1", "BOTTOM")))  # кадр «тело + низ» в кэше
    assert fashn.agent == []  # одна вещь идёт `tryon-max`

    await _run(sm, storage, uid, second, THREE)

    # Низ уже надет на кадре из кэша: одним запросом идут только две оставшиеся вещи.
    assert fashn.agent == [(["TOP", "OUTERWEAR"], True)]
    assert await _frame(sm, storage, second) == b"body+g1*g2*g3"


def test_prompt_uses_only_closed_words() -> None:
    text = tryon.agent_prompt(["BOTTOM", "TOP", "что-то из фида"], dressed=False)
    assert "the bottoms from the second image" in text and "the top from the third image" in text
    assert "the garment from the fourth image" in text and "фида" not in text
    assert "already wearing" not in text
    assert "already wearing" in tryon.agent_prompt(["TOP", "OUTERWEAR"], dressed=True)


def test_agent_output_requires_a_completed_image() -> None:
    ok = {
        "status": "completed",
        "predictions": [
            {"tool": "plan", "status": "completed", "results": []},
            {"tool": "generate-image", "status": "completed", "results": ["https://cdn/x.png"]},
        ],
    }
    assert tryon._agent_output(ok) == "https://cdn/x.png"
    assert tryon._agent_output({**ok, "status": "failed"}) is None
    assert tryon._agent_output({"status": "completed", "predictions": []}) is None
    assert tryon._agent_output({"status": "completed"}) is None
    assert tryon._agent_output("nope") is None


def test_look_credits_follow_the_mode(monkeypatch: pytest.MonkeyPatch) -> None:
    s = get_settings()
    assert fashn_credits.look_credits(3, None, s) == 1  # образ целиком
    monkeypatch.setattr(s, "tryon_look_mode", "chain")
    assert fashn_credits.look_credits(3, None, s) == 6  # цепочка: 2 кредита на вещь
    monkeypatch.setattr(s, "tryon_look_mode", "agent")
    assert fashn_credits.look_credits(1, None, s) == 2  # одна вещь идёт `tryon-max`
    assert fashn_credits.look_credits(3, "quality", s) == 9  # цена не снята — цепочка
    assert fashn_credits.agent_credits("fast", s) is None
