"""§6 (feed-algorithm.md): report → automatic re-moderation (no human «смотритель»). Distinct
reporters accrue in Valkey; at the threshold a one-pass re-check fires ONCE per window and only
DEMOTES clearly-bad items — a clean re-check leaves the item ACTIVE."""

from __future__ import annotations

import httpx
import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import get_settings
from app.core.security import create_access_token
from app.models.category import Category
from app.models.enums import ItemCondition, ItemStatus
from app.models.item import Item
from app.models.user import User
from app.services.moderation import (
    ModerationResult,
    RejectionReason,
    StubModerationProvider,
)
from app.workers.moderation import process_report_recheck


def _auth(user_id: int) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_access_token(user_id)}"}


async def _user(sm: async_sessionmaker[AsyncSession], phone: str) -> int:
    async with sm() as s, s.begin():
        # Волна 7 (M-6): модерация зовёт модель только с согласием владельца.
        u = User(phone=phone, district="Хамовники", city="Москва", trans_border_consent=True)
        s.add(u)
        await s.flush()
        return u.id


async def _category(sm: async_sessionmaker[AsyncSession]) -> int:
    async with sm() as s, s.begin():
        c = Category(key="TOPS_TSHIRTS", name="Футболки", base_price_points=6, group_key="TOPS")
        s.add(c)
        await s.flush()
        return c.id


async def _item(
    sm: async_sessionmaker[AsyncSession],
    owner: int,
    cid: int,
    status: ItemStatus = ItemStatus.ACTIVE,
) -> int:
    async with sm() as s, s.begin():
        it = Item(
            owner_id=owner,
            category_id=cid,
            photos=["items/x.jpg"],
            title="Футболка",
            status=status,
            condition=ItemCondition.GOOD,
            price_points=7,
            district="Хамовники",
        )
        s.add(it)
        await s.flush()
        return it.id


class _RejectingProvider:
    """A vision provider that flags everything prohibited — the «report was right» path."""

    async def moderate(self, **_kw: object) -> ModerationResult:
        return ModerationResult(approved=False, reason=RejectionReason.PROHIBITED)


# ── endpoint: dedup + threshold + fired-guard ───────────────────────────────────────────────────


async def test_report_below_threshold_does_not_enqueue(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession], remoderated: list[int]
) -> None:
    owner = await _user(sm, "+79993000001")
    a = await _user(sm, "+79993000002")
    cid = await _category(sm)
    item = await _item(sm, owner, cid)

    b = await _user(sm, "+79993000003")
    r = await api.post(f"/items/{item}/report", headers=_auth(a))
    assert r.status_code == 204
    # same reporter twice = still one distinct reporter (SADD dedup); + a 2nd distinct still below 3
    assert (await api.post(f"/items/{item}/report", headers=_auth(a))).status_code == 204
    assert (await api.post(f"/items/{item}/report", headers=_auth(b))).status_code == 204
    assert remoderated == []  # 2 distinct < threshold 3 → no re-moderation


async def test_report_threshold_enqueues_once(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession], remoderated: list[int]
) -> None:
    owner = await _user(sm, "+79993000011")
    a = await _user(sm, "+79993000012")
    b = await _user(sm, "+79993000013")
    c = await _user(sm, "+79993000014")
    d = await _user(sm, "+79993000015")
    cid = await _category(sm)
    item = await _item(sm, owner, cid)

    await api.post(f"/items/{item}/report", headers=_auth(a))  # 1 distinct
    await api.post(f"/items/{item}/report", headers=_auth(b))  # 2 distinct — still below 3
    assert remoderated == []
    await api.post(f"/items/{item}/report", headers=_auth(c))  # 3 distinct → fires (M2: ≥3)
    assert remoderated == [item]
    await api.post(f"/items/{item}/report", headers=_auth(d))  # 4th → fired-guard blocks re-enqueue
    assert remoderated == [item]  # exactly once per window


async def test_report_quota_caps_per_user(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    """M2 (security gate): a report fans into a paid vision re-check → per-user daily cap. The
    (N+1)-th report by one user → 429, even across different items."""
    monkeypatch.setattr(get_settings(), "report_max_per_user_per_day", 2)
    owner = await _user(sm, "+79993000081")
    reporter = await _user(sm, "+79993000082")
    cid = await _category(sm)
    items = [await _item(sm, owner, cid) for _ in range(3)]

    assert (await api.post(f"/items/{items[0]}/report", headers=_auth(reporter))).status_code == 204
    assert (await api.post(f"/items/{items[1]}/report", headers=_auth(reporter))).status_code == 204
    r = await api.post(f"/items/{items[2]}/report", headers=_auth(reporter))  # 3rd > cap 2
    assert r.status_code == 429 and r.json()["error"] == "report_quota_exceeded"


async def test_report_own_item_is_404(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    owner = await _user(sm, "+79993000021")
    cid = await _category(sm)
    item = await _item(sm, owner, cid)
    r = await api.post(f"/items/{item}/report", headers=_auth(owner))
    assert r.status_code == 404  # can't report your own item (no self-flag; IDOR-safe)


async def test_report_non_active_item_is_404(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    owner = await _user(sm, "+79993000031")
    reporter = await _user(sm, "+79993000032")
    cid = await _category(sm)
    pending = await _item(sm, owner, cid, status=ItemStatus.PENDING)
    r = await api.post(f"/items/{pending}/report", headers=_auth(reporter))
    assert r.status_code == 404  # only ACTIVE items are reportable; no existence leak


# ── worker re-check: demote bad, keep clean ─────────────────────────────────────────────────────


async def test_recheck_keeps_clean_item(sm: async_sessionmaker[AsyncSession]) -> None:
    owner = await _user(sm, "+79993000041")
    cid = await _category(sm)
    item = await _item(sm, owner, cid)
    outcome = await process_report_recheck(sm, item, StubModerationProvider())
    assert outcome == "kept"
    async with sm() as s:
        it = await s.get(Item, item)
        assert it is not None and it.status == ItemStatus.ACTIVE  # unfounded report → stays in deck
        assert (it.moderation_meta or {}).get("reported_recheck") == "kept"


async def test_recheck_rejects_bad_item(sm: async_sessionmaker[AsyncSession]) -> None:
    owner = await _user(sm, "+79993000051")
    cid = await _category(sm)
    item = await _item(sm, owner, cid)
    outcome = await process_report_recheck(sm, item, _RejectingProvider())
    assert outcome == "rejected"
    async with sm() as s:
        it = await s.get(Item, item)
        assert it is not None and it.status == ItemStatus.REJECTED  # confirmed bad → out of deck


async def test_recheck_without_owner_consent_goes_to_a_human(
    sm: async_sessionmaker[AsyncSession],
) -> None:
    """Волна 7 (tester №2, security L4): без согласия владельца модель не зовём, а вещь уходит в
    ручную очередь — отзыв согласия не защищает вещь от жалоб."""
    from sqlalchemy import update

    owner = await _user(sm, "+79993000061")
    async with sm() as s, s.begin():
        await s.execute(update(User).where(User.id == owner).values(trans_border_consent=False))
    cid = await _category(sm)
    item = await _item(sm, owner, cid)
    outcome = await process_report_recheck(sm, item, _RejectingProvider())
    assert outcome == "manual"
    async with sm() as s:
        it = await s.get(Item, item)
        assert it is not None and it.status == ItemStatus.NEEDS_REVIEW
        assert (it.moderation_meta or {}).get("fallback") == "no_consent"
