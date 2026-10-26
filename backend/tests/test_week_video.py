"""Видео образа недели (владелец 26.10: «так же, как видео на онбординге»).

По готовому кадру субботнего образа только у Pro (владелец 26.10: «каждую неделю только у pro»), не
больше лимита срока. У Basic и бесплатного видео недели нет. Расход пишется с тарифом и сроком
(`funding='budget'`), выключатель `week_video_enabled` гасит.
"""

from __future__ import annotations

import io
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from PIL import Image
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import get_settings
from app.models.feature_usage import FeatureUsage
from app.models.look import Look
from app.models.new_accent import AccessPeriod
from app.models.user import User
from app.services.storage import MemoryStorageProvider
from app.workers import look_tryon, look_video

SM = async_sessionmaker[AsyncSession]


def _jpeg() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (40, 40), (200, 180, 160)).save(buf, "JPEG")
    return buf.getvalue()


class _Video:
    def __init__(self) -> None:
        self.submits = 0

    async def submit(self, *, image: bytes, mime: str) -> str:
        self.submits += 1
        return "job-w"

    async def fetch(self, job_id: str) -> bytes | None:
        return b"mp4"


async def _week_look(
    sm: SM, storage: MemoryStorageProvider, phone: str, plan: str | None
) -> tuple[int, int]:
    await storage.put("tryon/week.jpg", _jpeg(), "image/jpeg")
    async with sm() as s, s.begin():
        u = User(phone=phone, tryon_model_key="tryon-model/me.jpg", trans_border_consent=True)
        s.add(u)
        await s.flush()
        if plan is not None:
            now = datetime.now(UTC)
            s.add(
                AccessPeriod(
                    user_id=u.id,
                    plan=plan,
                    starts_at=now - timedelta(days=2),
                    ends_at=now + timedelta(days=28),
                    source="payment",
                )
            )
        look = Look(
            user_id=u.id, kind="week", render_state="ready", tryon_result_key="tryon/week.jpg"
        )
        s.add(look)
        await s.flush()
        return u.id, look.id


@pytest.fixture
def queued(monkeypatch: pytest.MonkeyPatch, sm: SM) -> list[int]:
    from app.workers import enqueue

    jobs: list[int] = []

    async def _enqueue(_user_id: int, look_id: int) -> None:
        jobs.append(look_id)

    monkeypatch.setattr(enqueue, "enqueue_look_video", _enqueue)
    monkeypatch.setattr(look_tryon, "SessionFactory", sm)
    monkeypatch.setattr(look_video, "SessionFactory", sm)
    return jobs


async def _video_state(sm: SM, look_id: int) -> Any:
    async with sm() as s:
        look = await s.get(Look, look_id)
        assert look is not None
        return look.video_state


async def test_pro_gets_week_video_with_plan_budget_up_to_the_limit(
    sm: SM, mem_storage: MemoryStorageProvider, queued: list[int]
) -> None:
    uid, look_id = await _week_look(sm, mem_storage, "+79990880001", "pro")
    await look_tryon._maybe_week_video(uid, look_id)
    assert queued == [look_id] and await _video_state(sm, look_id) == "queued"

    await look_video.process_look_video(mem_storage, None, _Video(), uid, look_id, poll_sec=0)
    assert await _video_state(sm, look_id) == "ready"
    async with sm() as s:
        usage = (await s.scalars(select(FeatureUsage).where(FeatureUsage.ref_id == look_id))).all()
    assert [(u.feature, u.part, u.funding, u.plan) for u in usage] == [
        ("week_video", "video", "budget", "pro")
    ]
    assert usage[0].period_key and usage[0].period_key.startswith("p")

    # Лимит срока выбран — следующий образ недели без видео.
    async with sm() as s, s.begin():
        for _ in range(4):
            s.add(FeatureUsage(feature="week_video", user_id=uid, calls=1, part="video"))
        second = Look(
            user_id=uid, kind="week", render_state="ready", tryon_result_key="tryon/week.jpg"
        )
        s.add(second)
        await s.flush()
        second_id = second.id
    await look_tryon._maybe_week_video(uid, second_id)
    assert queued == [look_id] and await _video_state(sm, second_id) is None


async def test_basic_free_and_switch_off_get_no_week_video(
    sm: SM, mem_storage: MemoryStorageProvider, queued: list[int], monkeypatch: pytest.MonkeyPatch
) -> None:
    for phone, plan in (("+79990880002", None), ("+79990880004", "basic")):
        uid, look_id = await _week_look(sm, mem_storage, phone, plan)
        await look_tryon._maybe_week_video(uid, look_id)
        assert queued == [] and await _video_state(sm, look_id) is None, plan

    uid2, look2 = await _week_look(sm, mem_storage, "+79990880003", "pro")
    monkeypatch.setattr(get_settings(), "week_video_enabled", False)
    await look_tryon._maybe_week_video(uid2, look2)
    assert queued == []
    # Выключатель проверяет и воркер: задача, поставленная до выключения, ничего не тратит.
    video = _Video()
    await look_video.process_look_video(mem_storage, None, video, uid2, look2, poll_sec=0)
    assert video.submits == 0 and await _video_state(sm, look2) == "off"
