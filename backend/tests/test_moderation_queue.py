"""Manual moderation queue API (D-27): moderator-only, idempotent-by-status, price via the
same compute_price_points as the auto path."""

from __future__ import annotations

import httpx
import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.security import create_access_token
from app.models.category import Category
from app.models.enums import ItemCondition, ItemStatus
from app.models.item import Item
from app.models.user import User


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
        u = User(phone=phone)
        s.add(u)
        await s.flush()
        return u.id


async def _category(
    sm: async_sessionmaker[AsyncSession], key: str = "OUTERWEAR", base: int = 12
) -> int:
    async with sm() as s, s.begin():
        c = Category(key=key, name="Верхняя одежда", base_price_points=base)
        s.add(c)
        await s.flush()
        return c.id


async def _review_item(
    sm: async_sessionmaker[AsyncSession], owner_id: int, category_id: int
) -> int:
    async with sm() as s, s.begin():
        item = Item(
            owner_id=owner_id,
            category_id=category_id,
            photos=["items/x.jpg"],
            title="Пуховик",
            status=ItemStatus.NEEDS_REVIEW,
            moderation_meta={"confidence_condition": 0.6, "confidence_category": 0.9},
        )
        s.add(item)
        await s.flush()
        return item.id


async def test_queue_lists_only_needs_review(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    mod = await _moderator(sm, "+79991110001")
    owner = await _user(sm, "+79991110002")
    cid = await _category(sm)
    review_id = await _review_item(sm, owner, cid)
    # An ACTIVE item must NOT appear in the queue.
    async with sm() as s, s.begin():
        s.add(Item(owner_id=owner, category_id=cid, photos=["a.jpg"], title="x",
                   status=ItemStatus.ACTIVE, price_points=7, condition=ItemCondition.GOOD))
    r = await api.get("/admin/moderation/queue", headers=_auth(mod))
    assert r.status_code == 200
    ids = [it["id"] for it in r.json()]
    assert ids == [review_id]
    assert r.json()[0]["confidence_condition"] == 0.6


async def test_non_moderator_cannot_access_queue(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    plain = await _user(sm, "+79991110003")
    r = await api.get("/admin/moderation/queue", headers=_auth(plain))
    assert r.status_code == 403


async def test_manual_approve_sets_price_and_active(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    mod = await _moderator(sm, "+79991110010")
    owner = await _user(sm, "+79991110011")
    cid = await _category(sm, base=12)  # OUTERWEAR
    item_id = await _review_item(sm, owner, cid)
    r = await api.post(
        f"/admin/moderation/items/{item_id}/approve",
        json={"condition": "NEW", "category_id": cid},
        headers=_auth(mod),
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["status"] == "ACTIVE" and body["price_points"] == 19  # 12 × 1.6 → 19 (D-02)
    async with sm() as s:
        item = await s.get(Item, item_id)
        assert item is not None and item.condition == ItemCondition.NEW
        assert item.moderation_meta and item.moderation_meta["manual_approve"] is True


async def test_manual_approve_idempotent_second_call_422(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    mod = await _moderator(sm, "+79991110020")
    owner = await _user(sm, "+79991110021")
    cid = await _category(sm)
    item_id = await _review_item(sm, owner, cid)
    body = {"condition": "GOOD", "category_id": cid}
    path = f"/admin/moderation/items/{item_id}/approve"
    first = await api.post(path, json=body, headers=_auth(mod))
    assert first.status_code == 200
    second = await api.post(path, json=body, headers=_auth(mod))
    assert second.status_code == 422 and second.json()["error"] == "not_in_review"


async def test_manual_reject_sets_reason(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    mod = await _moderator(sm, "+79991110030")
    owner = await _user(sm, "+79991110031")
    cid = await _category(sm)
    item_id = await _review_item(sm, owner, cid)
    r = await api.post(
        f"/admin/moderation/items/{item_id}/reject",
        json={"reason": "prohibited"},
        headers=_auth(mod),
    )
    assert r.status_code == 200 and r.json()["status"] == "REJECTED"
    async with sm() as s:
        item = await s.get(Item, item_id)
        assert item is not None and item.status == ItemStatus.REJECTED
        assert item.rejected_reason is not None


async def test_manual_approve_not_found_404(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    mod = await _moderator(sm, "+79991110040")
    cid = await _category(sm)
    r = await api.post(
        "/admin/moderation/items/999999/approve",
        json={"condition": "GOOD", "category_id": cid},
        headers=_auth(mod),
    )
    assert r.status_code == 404


# ── D-85: разбор вердиктов нейронки (админка) ────────────────────────────────────────────────


async def _judged(
    sm: async_sessionmaker[AsyncSession],
    owner_id: int,
    category_id: int,
    *,
    status: ItemStatus,
    branch: str,
    condition: ItemCondition | None = None,
    price: int | None = None,
) -> int:
    async with sm() as s, s.begin():
        item = Item(
            owner_id=owner_id, category_id=category_id, photos=["items/x.jpg"],
            title="Вещь", status=status, condition=condition, price_points=price,
            declared_condition=ItemCondition.NEW,
            moderation_meta={
                "branch": branch, "visible_summary": "На фото плюшевый мишка",
                "confidence_category": 0.9, "confidence_condition": 0.5, "vision_calls": 1,
                "multiple_items": {"labels": ["Мишка"], "visible_item_count": 1},
            },
        )
        s.add(item)
        await s.flush()
        return item.id


async def test_audit_shows_price_arithmetic_and_model_words(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    """Панель существует ради ЦЕНЫ: золотой набор (D-83 фаза 3) закрыл безопасность и воронку,
    но состояние сверять было не с чем. Поэтому в ответе обязаны быть все три звена расчёта
    (база, множитель, итог) и собственные слова модели — по отдельности они бесполезны."""
    mod = await _moderator(sm, "+79991110101")
    owner = await _user(sm, "+79991110102")
    cid = await _category(sm, key="KIDS_TOYS_AUDIT", base=6)
    item_id = await _judged(
        sm, owner, cid, status=ItemStatus.ACTIVE, branch="kids",
        condition=ItemCondition.GOOD, price=7,
    )

    r = await api.get("/admin/moderation/audit", headers=_auth(mod))
    assert r.status_code == 200
    row = next(x for x in r.json() if x["id"] == item_id)

    # цена читается как «6 × 1.15 = 7», а не как голое «7»
    assert row["base_price_points"] == 6
    assert row["condition_factor"] == pytest.approx(1.15)
    assert row["price_points"] == 7
    # расхождение «человек заявил NEW ↔ модель сказала GOOD» видно без раскопок в сырой мете
    assert row["declared_condition"] == "NEW"
    assert row["condition"] == "GOOD"
    # собственные слова модели + разложенные оси
    assert row["visible_summary"] == "На фото плюшевый мишка"
    assert row["branch"] == "kids"
    assert row["item_labels"] == ["Мишка"]
    assert row["vision_calls"] == 1
    assert row["photos"] and row["photos"][0]  # presigned/public URL, не сырой ключ


async def test_audit_filters_by_branch_and_skips_unjudged(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    """Фильтр по ветке — главный инструмент разбора: детская ветка новая, взрослая обкатана.
    PENDING-вещь в выдачу не попадает: она ещё ничего не сказала, разбирать нечего."""
    mod = await _moderator(sm, "+79991110111")
    owner = await _user(sm, "+79991110112")
    cid = await _category(sm, key="KIDS_TOYS_AUDIT2", base=6)
    kids_id = await _judged(sm, owner, cid, status=ItemStatus.ACTIVE, branch="kids",
                            condition=ItemCondition.GOOD, price=7)
    adult_id = await _judged(sm, owner, cid, status=ItemStatus.ACTIVE, branch="adult",
                             condition=ItemCondition.GOOD, price=7)
    async with sm() as s, s.begin():  # ещё не судили — meta пуста
        s.add(Item(owner_id=owner, category_id=cid, photos=["a.jpg"], title="x",
                   status=ItemStatus.PENDING))

    kids = await api.get("/admin/moderation/audit?branch=kids", headers=_auth(mod))
    ids = [x["id"] for x in kids.json()]
    assert kids_id in ids and adult_id not in ids

    every = await api.get("/admin/moderation/audit", headers=_auth(mod))
    assert all(x["meta"] for x in every.json())  # без вердикта в выдачу не попал никто


async def test_audit_is_moderator_only(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    """Панель показывает фото чужих вещей и внутренние поля модели — обычному юзеру нельзя."""
    plain = await _user(sm, "+79991110121")
    r = await api.get("/admin/moderation/audit", headers=_auth(plain))
    assert r.status_code == 403
