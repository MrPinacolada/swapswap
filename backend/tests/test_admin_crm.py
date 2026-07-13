"""Admin CRM (D-49 follow-up): shared-password login → moderator token, and the dispute-triage
list/detail endpoints the Vue panel consumes."""

from __future__ import annotations

from datetime import UTC, datetime

import httpx
import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import get_settings
from app.core.security import create_access_token
from app.models.category import Category
from app.models.chat_message import ChatMessage
from app.models.deal import Deal
from app.models.enums import DealStatus, ItemStatus
from app.models.item import Item
from app.models.user import User

_PASSWORD = "test-admin-password-abcdef"  # ≥16 (prod-guard shape)


def _auth(user_id: int) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_access_token(user_id)}"}


async def _moderator(sm: async_sessionmaker[AsyncSession], phone: str) -> int:
    async with sm() as s, s.begin():
        u = User(phone=phone, is_moderator=True)
        s.add(u)
        await s.flush()
        return u.id


async def _user(sm: async_sessionmaker[AsyncSession], phone: str) -> int:
    async with sm() as s, s.begin():
        u = User(phone=phone, name=phone[-3:])
        s.add(u)
        await s.flush()
        return u.id


async def _category(sm: async_sessionmaker[AsyncSession]) -> int:
    async with sm() as s, s.begin():
        c = Category(key="OUTERWEAR", name="Верхняя одежда", base_price_points=12)
        s.add(c)
        await s.flush()
        return c.id


async def _disputed_deal(
    sm: async_sessionmaker[AsyncSession],
    *,
    giver: int,
    receiver: int,
    cid: int,
    status: DealStatus = DealStatus.DISPUTED,
    with_chat: bool = False,
) -> int:
    async with sm() as s, s.begin():
        item = Item(
            owner_id=giver,
            category_id=cid,
            photos=["items/x.jpg"],
            title="Пуховик",
            status=ItemStatus.RESERVED,
        )
        s.add(item)
        await s.flush()
        deal = Deal(
            item_id=item.id,
            giver_id=giver,
            receiver_id=receiver,
            status=status,
            disputed_at=datetime.now(UTC) if status == DealStatus.DISPUTED else None,
        )
        s.add(deal)
        await s.flush()
        if with_chat:
            s.add(ChatMessage(deal_id=deal.id, sender_id=giver, text="Договоримся у метро"))
            s.add(ChatMessage(deal_id=deal.id, sender_id=receiver, text="Не пришёл("))
        return deal.id


# ---- Login ---------------------------------------------------------------------------------


async def test_login_disabled_when_no_password(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "admin_password", "")
    r = await api.post("/admin/login", json={"password": "whatever"})
    assert r.status_code == 403 and r.json()["error"] == "admin_login_disabled"


async def test_login_wrong_password_401(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    mod = await _moderator(sm, "+79993330001")
    monkeypatch.setattr(get_settings(), "admin_password", _PASSWORD)
    monkeypatch.setattr(get_settings(), "admin_user_id", mod)
    r = await api.post("/admin/login", json={"password": "nope"})
    assert r.status_code == 401 and r.json()["error"] == "invalid_password"


async def test_login_misconfigured_user_403(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    plain = await _user(sm, "+79993330002")  # NOT a moderator
    monkeypatch.setattr(get_settings(), "admin_password", _PASSWORD)
    monkeypatch.setattr(get_settings(), "admin_user_id", plain)
    r = await api.post("/admin/login", json={"password": _PASSWORD})
    assert r.status_code == 403 and r.json()["error"] == "admin_misconfigured"


async def test_login_success_token_works_on_admin_route(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    mod = await _moderator(sm, "+79993330010")
    monkeypatch.setattr(get_settings(), "admin_password", _PASSWORD)
    monkeypatch.setattr(get_settings(), "admin_user_id", mod)
    r = await api.post("/admin/login", json={"password": _PASSWORD})
    assert r.status_code == 200, r.text
    token = r.json()["access_token"]
    # The minted token must pass the ModeratorUser gate on a real admin route.
    guarded = await api.get("/admin/deals", headers={"Authorization": f"Bearer {token}"})
    assert guarded.status_code == 200


# ---- Disputes list / detail ----------------------------------------------------------------


async def test_deals_lists_disputed_only_with_participants(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    mod = await _moderator(sm, "+79993330020")
    giver = await _user(sm, "+79993330021")
    receiver = await _user(sm, "+79993330022")
    cid = await _category(sm)
    disputed = await _disputed_deal(sm, giver=giver, receiver=receiver, cid=cid)
    # An AGREED (non-disputed) deal must NOT show in the default DISPUTED list.
    await _disputed_deal(sm, giver=giver, receiver=receiver, cid=cid, status=DealStatus.AGREED)

    r = await api.get("/admin/deals", headers=_auth(mod))
    assert r.status_code == 200, r.text
    body = r.json()
    assert [d["deal_id"] for d in body] == [disputed]
    row = body[0]
    assert row["giver"]["id"] == giver and row["receiver"]["id"] == receiver
    assert row["status"] == "DISPUTED" and row["item_title"] == "Пуховик"


async def test_deals_non_moderator_forbidden(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    plain = await _user(sm, "+79993330030")
    assert (await api.get("/admin/deals", headers=_auth(plain))).status_code == 403


async def test_deal_detail_includes_chat_in_order(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    mod = await _moderator(sm, "+79993330040")
    giver = await _user(sm, "+79993330041")
    receiver = await _user(sm, "+79993330042")
    cid = await _category(sm)
    deal_id = await _disputed_deal(sm, giver=giver, receiver=receiver, cid=cid, with_chat=True)

    r = await api.get(f"/admin/deals/{deal_id}", headers=_auth(mod))
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["deal_id"] == deal_id
    texts = [m["text"] for m in body["messages"]]
    assert texts == ["Договоримся у метро", "Не пришёл("]  # oldest-first evidence order


async def test_deal_detail_unknown_404(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    mod = await _moderator(sm, "+79993330050")
    assert (await api.get("/admin/deals/999999", headers=_auth(mod))).status_code == 404


async def test_admin_logout_revokes_token(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    """QS-M10 (B-65): POST /admin/logout denylists the token jti — the token stops working at once,
    not only at its 12h TTL (mitigates a leaked/localStorage-stolen moderator token)."""
    from app.core.security import create_admin_access_token

    mod = await _moderator(sm, "+79993339000")
    hdr = {"Authorization": f"Bearer {create_admin_access_token(mod)}"}
    assert (await api.get("/admin/moderation/queue", headers=hdr)).status_code == 200  # works
    assert (await api.post("/admin/logout", headers=hdr)).status_code == 204  # revoke
    after = await api.get("/admin/moderation/queue", headers=hdr)  # same token now refused
    assert after.status_code == 401 and after.json()["error"] == "unauthorized"
