"""Первый ответ Нити по коллажу входа (SPEC-3, шаг 14, C4).

Держит: опоры — по одной вещи коллажа на группу, без разбора — группы по умолчанию и цвета
профиля; сервер задаёт вопрос сам, повтор по той же сборке второй пары не ставит, без согласия на
передачу за рубеж вопроса нет; ответ — образы из магазинов, лимит не тратит и без префикса
«своих вещей не вижу»; в «активность» и активацию эксперимента такой вопрос не идёт.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import get_settings
from app.models.feature_usage import FeatureUsage
from app.models.new_accent import MoodBuild
from app.models.user import User
from app.services import activity
from app.services.stylist import compose, quota, texts, thread
from tests.test_stylist_answer import WRITE_OK, FakeProvider, _catalog, _run, redis  # noqa: F401

SM = async_sessionmaker[AsyncSession]
READ = {
    "items": [
        {"group": "BOTTOMS", "color": "BLUE", "fit": "NONE", "silhouette": "WIDE"},
        {"group": "OUTERWEAR", "color": "BEIGE", "fit": "LOOSE", "silhouette": "NONE"},
        {"group": "OUTERWEAR", "color": "BLACK", "fit": "NONE", "silhouette": "NONE"},
        {"group": "FOOTWEAR", "color": "BLACK", "fit": "NONE", "silhouette": "NONE"},
        {"group": "BAGS", "color": "BROWN", "fit": "NONE", "silhouette": "NONE"},
    ],
    "palette": ["BEIGE", "BLUE"],
}


def test_picks_one_item_per_group_in_order() -> None:
    picks = compose.collage_picks(READ, None)
    assert [p["group"] for p in picks] == ["OUTERWEAR", "BOTTOMS", "FOOTWEAR"]
    assert picks[0]["color"] == "BEIGE"  # первая верхняя одежда коллажа, а не вторая


def test_without_reading_falls_back_to_profile_colours() -> None:
    picks = compose.collage_picks(None, {"families": ["GREY", "RED"]})
    assert [(p["group"], p["color"]) for p in picks] == [
        ("OUTERWEAR", "GREY"),
        ("DRESSES", "RED"),
        ("TOPS", ""),
    ]


async def _user_with_collage(sm: SM, phone: str, *, consent: bool = True) -> tuple[int, int]:
    async with sm() as s, s.begin():
        u = User(phone=phone, name="Анна", city="Казань", trans_border_consent=consent)
        s.add(u)
        await s.flush()
        b = MoodBuild(
            user_id=u.id,
            req_id=str(uuid.uuid4()),
            trigger="first",
            status="done",
            collage_read=READ,
        )
        s.add(b)
        await s.flush()
        return u.id, b.id


async def _ask_collage(sm: SM, uid: int, build_id: int) -> thread.Sent | None:
    async with sm() as s, s.begin():
        user = await s.get(User, uid)
        assert user is not None
        return await thread.ask_by_collage(s, get_settings(), user, build_id)


async def test_server_asks_once_and_only_with_consent(sm: SM) -> None:
    uid, bid = await _user_with_collage(sm, "+79990720001")
    first = await _ask_collage(sm, uid, bid)
    assert first is not None and first.enqueue and first.created
    assert (first.question.payload or {})["context"]["kind"] == "collage"
    again = await _ask_collage(sm, uid, bid)
    assert again is not None and not again.enqueue and not again.created
    assert again.answer.id == first.answer.id
    no_uid, no_bid = await _user_with_collage(sm, "+79990720002", consent=False)
    assert await _ask_collage(sm, no_uid, no_bid) is None


async def test_answer_is_shop_looks_and_free(sm: SM, redis: Any) -> None:  # noqa: F811
    await _catalog(sm)
    uid, bid = await _user_with_collage(sm, "+79990720003")
    sent = await _ask_collage(sm, uid, bid)
    assert sent is not None
    prov = FakeProvider(write_answer=WRITE_OK)  # разбора вопроса нет: route не зовётся
    row = await _run(sm, redis, sent.answer.id, prov)
    assert row.status == "done" and row.kind == "look", row.payload
    looks = (row.payload or {})["looks"]
    assert 1 <= len(looks) <= compose.COLLAGE_LOOKS
    assert not (row.text or "").startswith(texts.SAVED_PREFIX)
    assert [b["tool_choice"]["name"] for b in prov.bodies] == ["write_answer"]
    async with sm() as s:
        live = await s.scalar(
            select(func.count()).where(
                FeatureUsage.user_id == uid, FeatureUsage.feature == quota.LIVE
            )
        )
        union = activity.raw_union_sql(since=":since")
        acts = await s.scalar(
            text(
                "SELECT count(*) FROM (" + union + ") AS r "  # noqa: S608
                "WHERE r.uid = :uid AND r.kind = 'stylist_ask'"
            ),
            {"since": datetime(2000, 1, 1, tzinfo=UTC), "uid": uid},
        )
    assert live == 0  # лимит не тратит
    assert acts == 0  # вопрос сервера — не её действие
