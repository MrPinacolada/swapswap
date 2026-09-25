"""Раздел «Магазины» в CRM (D-0.36, 08-ui-final §1.5 строка `admin` и §3).

Что здесь заперто тестами, а не глазами:

- список идёт по реестру коннекторов: магазин, который ни разу не снимался, виден с
  `enabled = null` и нулями, а не пропадает;
- PATCH `enabled` каскадом двигает карточки: выключили → все HIDDEN сразу; включили → смапленные
  ACTIVE, несмапленные UNMAPPED, распроданные SOLD_OUT, узел IGNORED остаётся HIDDEN;
- env-выключатель (D-0.34) сильнее CRM: включить или запустить снятие нельзя (409), задача в
  очередь не ставится;
- очередь узлов: PENDING → MANUAL применяет атомик и оживляет карточки, → IGNORED прячет,
  решённая строка уходит из `status=pending`; несуществующий атомик — 400;
- всё за `ModeratorUser`: обычный пользователь получает 403;
- каждое действие пишет строку в `admin_audit_log` (D-113).

Настройки — только `monkeypatch.setattr` на синглтон `get_settings()`, никакого `cache_clear()`
(память проекта: он стирает чужие переопределения).
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.api.deps import get_shop_sync_enqueuer
from app.core.config import get_settings
from app.core.security import create_access_token
from app.main import app
from app.models.admin_audit_log import AdminAuditLog
from app.models.enums import (
    AdminAuditAction,
    ShopCategoryMapStatus,
    ShopNetwork,
    ShopPlacement,
    ShopProductStatus,
)
from app.models.shop import ShopCategoryMap, ShopProduct, ShopStore
from app.models.user import User
from app.services.category_service import seed_categories
from app.shop.registry import CONNECTORS

SM = async_sessionmaker[AsyncSession]

# Ключи из реестра: у первого в тестах есть строка магазина, у второго — нет.
KEY_A = "admitad_finn_flare"
KEY_B = "gdeslon_zarina"
NODE_PENDING = "node-pending"
NODE_AUTO = "node-auto"
NODE_IGNORED = "node-ignored"


def _auth(user_id: int) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_access_token(user_id)}"}


async def _moderator(sm: SM, phone: str = "+79990000101") -> int:
    async with sm() as s, s.begin():
        u = User(phone=phone, is_moderator=True)
        s.add(u)
        await s.flush()
        return u.id


async def _user(sm: SM, phone: str = "+79990000102") -> int:
    async with sm() as s, s.begin():
        u = User(phone=phone)
        s.add(u)
        await s.flush()
        return u.id


def _product(store_id: int, key: str, **kw: Any) -> ShopProduct:
    base: dict[str, Any] = {
        "store_id": store_id,
        "external_key": key,
        "title": f"Товар {key}",
        "price": 2990,
        "pictures": [],
        "out_url": f"https://ad.example/g/{key}/?subid={{subid}}",
        "status": ShopProductStatus.ACTIVE,
    }
    base.update(kw)
    return ShopProduct(**base)


async def _seed_store(sm: SM, *, enabled: bool = True) -> int:
    """Магазин `KEY_A` с картой из трёх узлов и шестью карточками:

    - узел AUTO → `DRESSES_DRESSES`: a1, a2 ACTIVE, a3 SOLD_OUT (два пропуска);
    - узел PENDING: p1, p2, p3 UNMAPPED;
    - узел IGNORED: i1 HIDDEN.
    """
    async with sm() as s, s.begin():
        await seed_categories(s)
        store = ShopStore(
            connector_key=KEY_A,
            network=ShopNetwork.ADMITAD,
            external_id="115422",
            name="Магазин А",
            placement=ShopPlacement.MAIN,
            cities=["Казань"],
            enabled=enabled,
            last_sync_at=datetime(2026, 9, 21, 2, 0, tzinfo=UTC),
            last_sync_stats={"active": 2, "unmapped": 3, "error": None},
        )
        s.add(store)
        await s.flush()
        s.add_all(
            [
                ShopCategoryMap(
                    store_id=store.id,
                    external_category_id=NODE_AUTO,
                    external_path="Женщинам / Платья",
                    category_key="DRESSES_DRESSES",
                    status=ShopCategoryMapStatus.AUTO,
                ),
                ShopCategoryMap(
                    store_id=store.id,
                    external_category_id=NODE_PENDING,
                    external_path="Женщинам / Жакеты",
                    status=ShopCategoryMapStatus.PENDING,
                ),
                ShopCategoryMap(
                    store_id=store.id,
                    external_category_id=NODE_IGNORED,
                    external_path="Женщинам / Бельё",
                    status=ShopCategoryMapStatus.IGNORED,
                ),
            ]
        )
        mapped = {"category_key": "DRESSES_DRESSES", "external_category_id": NODE_AUTO}
        s.add_all(
            [
                _product(store.id, "a1", **mapped),
                _product(store.id, "a2", **mapped),
                _product(
                    store.id,
                    "a3",
                    status=ShopProductStatus.SOLD_OUT,
                    missing_streak=2,
                    **mapped,
                ),
                _product(
                    store.id,
                    "p1",
                    status=ShopProductStatus.UNMAPPED,
                    external_category_id=NODE_PENDING,
                ),
                _product(
                    store.id,
                    "p2",
                    status=ShopProductStatus.UNMAPPED,
                    external_category_id=NODE_PENDING,
                ),
                _product(
                    store.id,
                    "p3",
                    status=ShopProductStatus.UNMAPPED,
                    external_category_id=NODE_PENDING,
                ),
                _product(
                    store.id,
                    "i1",
                    status=ShopProductStatus.HIDDEN,
                    external_category_id=NODE_IGNORED,
                ),
            ]
        )
        return store.id


async def _statuses(sm: SM, store_id: int) -> dict[str, tuple[str, str | None]]:
    async with sm() as s:
        rows = (await s.scalars(select(ShopProduct).where(ShopProduct.store_id == store_id))).all()
    return {p.external_key: (p.status.value, p.category_key) for p in rows}


async def _audit(sm: SM, action: AdminAuditAction) -> list[AdminAuditLog]:
    async with sm() as s:
        return list(
            (
                await s.scalars(
                    select(AdminAuditLog)
                    .where(AdminAuditLog.action == action)
                    .order_by(AdminAuditLog.id)
                )
            ).all()
        )


@pytest.fixture
def sync_calls() -> list[str]:
    return []


@pytest.fixture
def sync_enqueuer(sync_calls: list[str]) -> None:
    """Постановщик снятия — заглушка: в живой ARQ из тестов ходить нельзя (conftest)."""

    async def _enqueue(key: str) -> bool:
        sync_calls.append(key)
        return True

    app.dependency_overrides[get_shop_sync_enqueuer] = lambda: _enqueue


# ── Список ────────────────────────────────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_список_видит_коннекторы_без_строки_магазина(api: httpx.AsyncClient, sm: SM) -> None:
    mod = await _moderator(sm)
    r = await api.get("/admin/shop/stores", headers=_auth(mod))
    assert r.status_code == 200, r.text
    rows = {row["connector_key"]: row for row in r.json()}
    assert set(rows) == set(CONNECTORS)
    for key, row in rows.items():
        assert row["enabled"] is None and row["store_id"] is None
        assert row["env_disabled"] is False
        assert row["counts"] == {
            "active": 0,
            "unmapped": 0,
            "hidden": 0,
            "sold_out": 0,
            "frames_analyzed": 0,
            "frames_eligible": 0,
            "media_done": 0,
            "media_total": 0,
            "media_pending": 0,
            "media_dead": 0,
        }
        assert row["cities"] == [] and row["pending_nodes"] == 0
        assert row["last_sync_at"] is None and row["last_sync_stats"] is None
        assert row["display_name"] == CONNECTORS[key].display_name
        assert row["network"] in {"ADMITAD", "GDESLON"}
        assert row["placement"] in {"MAIN", "KIDS", "BOTH"}


@pytest.mark.asyncio
async def test_список_со_строкой_магазина_несёт_счётчики_и_очередь(
    api: httpx.AsyncClient, sm: SM
) -> None:
    mod = await _moderator(sm)
    store_id = await _seed_store(sm)
    r = await api.get("/admin/shop/stores", headers=_auth(mod))
    assert r.status_code == 200, r.text
    rows = {row["connector_key"]: row for row in r.json()}
    a = rows[KEY_A]
    assert a["store_id"] == store_id and a["enabled"] is True
    assert a["name"] == "Магазин А" and a["display_name"] == CONNECTORS[KEY_A].display_name
    assert a["counts"] == {
        "active": 2,
        "unmapped": 3,
        "hidden": 1,
        "sold_out": 1,
        "frames_analyzed": 0,
        "frames_eligible": 0,
        # D-0.48: кадров у карточек фикстуры нет вовсе, поэтому прогресс пустой.
        "media_done": 0,
        "media_total": 0,
        "media_pending": 0,
        "media_dead": 0,
    }
    assert a["cities"] == ["Казань"] and a["pending_nodes"] == 1
    assert a["last_sync_stats"] == {"active": 2, "unmapped": 3, "error": None}
    assert a["last_sync_at"] is not None
    # Второй коннектор без строки по-прежнему в списке.
    assert rows[KEY_B]["enabled"] is None


# ── PATCH ─────────────────────────────────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_patch_города_и_размещение(api: httpx.AsyncClient, sm: SM) -> None:
    mod = await _moderator(sm)
    await _seed_store(sm)
    r = await api.patch(
        f"/admin/shop/stores/{KEY_A}",
        headers=_auth(mod),
        json={"cities": ["Москва", " Казань ", "Москва"], "placement": "kids"},
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["cities"] == ["Москва", "Казань"]
    assert body["placement"] == "KIDS"
    assert body["enabled"] is True  # флаг не трогали

    # Город не из списка приложения — 400, ничего не сохранилось.
    r = await api.patch(
        f"/admin/shop/stores/{KEY_A}", headers=_auth(mod), json={"cities": ["Атлантида"]}
    )
    assert r.status_code == 400 and r.json()["error"] == "unknown_city"
    r = await api.get("/admin/shop/stores", headers=_auth(mod))
    assert {row["connector_key"]: row for row in r.json()}[KEY_A]["cities"] == ["Москва", "Казань"]
    # QA 21.09, дефект 7 (= security L-5): города и размещение двигают, что видно в ленте, —
    # это журналируется тем же действием, что рубильник. Отклонённый PATCH записи не оставляет.
    log = await _audit(sm, AdminAuditAction.SHOP_STORE_TOGGLED)
    assert [row.reason for row in log] == [
        f"{KEY_A}: cities=Казань→Москва,Казань placement=MAIN→KIDS"
    ]

    # Те же значения повторно — изменения нет, второй строки в журнале тоже.
    r = await api.patch(
        f"/admin/shop/stores/{KEY_A}",
        headers=_auth(mod),
        json={"cities": ["Москва", "Казань"], "placement": "kids"},
    )
    assert r.status_code == 200
    assert len(await _audit(sm, AdminAuditAction.SHOP_STORE_TOGGLED)) == 1


@pytest.mark.asyncio
async def test_patch_enabled_каскадом_прячет_и_оживляет_карточки(
    api: httpx.AsyncClient, sm: SM
) -> None:
    mod = await _moderator(sm)
    store_id = await _seed_store(sm)

    r = await api.patch(f"/admin/shop/stores/{KEY_A}", headers=_auth(mod), json={"enabled": False})
    assert r.status_code == 200, r.text
    assert r.json()["enabled"] is False
    assert r.json()["counts"] == {
        "active": 0,
        "unmapped": 0,
        "hidden": 7,
        "sold_out": 0,
        "frames_analyzed": 0,
        "frames_eligible": 0,
        "media_done": 0,
        "media_total": 0,
        "media_pending": 0,
        "media_dead": 0,
    }
    assert all(st == "HIDDEN" for st, _ in (await _statuses(sm, store_id)).values())

    r = await api.patch(f"/admin/shop/stores/{KEY_A}", headers=_auth(mod), json={"enabled": True})
    assert r.status_code == 200, r.text
    assert r.json()["enabled"] is True
    after = await _statuses(sm, store_id)
    assert after["a1"] == ("ACTIVE", "DRESSES_DRESSES")
    assert after["a2"] == ("ACTIVE", "DRESSES_DRESSES")
    assert after["a3"] == ("SOLD_OUT", "DRESSES_DRESSES")  # два пропуска — не в ленту
    assert after["p1"][0] == after["p2"][0] == after["p3"][0] == "UNMAPPED"
    assert after["i1"][0] == "HIDDEN"  # узел IGNORED (D-0.35) не оживает
    assert r.json()["counts"] == {
        "active": 2,
        "unmapped": 3,
        "hidden": 1,
        "sold_out": 1,
        "frames_analyzed": 0,
        "frames_eligible": 0,
        "media_done": 0,
        "media_total": 0,
        "media_pending": 0,
        "media_dead": 0,
    }

    # Повтор того же значения — no-op без записи в журнал.
    r = await api.patch(f"/admin/shop/stores/{KEY_A}", headers=_auth(mod), json={"enabled": True})
    assert r.status_code == 200
    log = await _audit(sm, AdminAuditAction.SHOP_STORE_TOGGLED)
    assert [row.reason for row in log] == [
        f"{KEY_A}: enabled=false products=6",
        f"{KEY_A}: enabled=true products=6",
    ]
    assert all(row.moderator_id == mod and row.target_id == store_id for row in log)


@pytest.mark.asyncio
async def test_patch_без_строки_магазина_409_и_неизвестный_ключ_404(
    api: httpx.AsyncClient, sm: SM
) -> None:
    mod = await _moderator(sm)
    r = await api.patch(f"/admin/shop/stores/{KEY_B}", headers=_auth(mod), json={"enabled": False})
    assert r.status_code == 409 and r.json()["error"] == "shop_store_not_synced"
    r = await api.patch("/admin/shop/stores/nope", headers=_auth(mod), json={"enabled": False})
    assert r.status_code == 404 and r.json()["error"] == "shop_store_not_found"


# ── env-выключатель ───────────────────────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_env_disabled_блокирует_включение_и_снятие(
    api: httpx.AsyncClient,
    sm: SM,
    monkeypatch: pytest.MonkeyPatch,
    sync_enqueuer: None,
    sync_calls: list[str],
) -> None:
    mod = await _moderator(sm)
    await _seed_store(sm, enabled=False)
    # Регистр и пробелы в Coolify не должны оставлять коннектор тихо включённым.
    monkeypatch.setattr(get_settings(), "shop_disabled_connectors", " Admitad_Finn_Flare ,")

    r = await api.get("/admin/shop/stores", headers=_auth(mod))
    rows = {row["connector_key"]: row for row in r.json()}
    assert rows[KEY_A]["env_disabled"] is True and rows[KEY_B]["env_disabled"] is False

    r = await api.patch(f"/admin/shop/stores/{KEY_A}", headers=_auth(mod), json={"enabled": True})
    assert r.status_code == 409, r.text
    assert r.json()["error"] == "shop_store_env_disabled"
    assert "SHOP_DISABLED_CONNECTORS" in r.json()["message"]

    r = await api.post(f"/admin/shop/stores/{KEY_A}/sync", headers=_auth(mod))
    assert r.status_code == 409 and r.json()["error"] == "shop_store_env_disabled"
    assert sync_calls == []
    assert await _audit(sm, AdminAuditAction.SHOP_SYNC_REQUESTED) == []

    # Города править можно и у env-выключенного: это подготовка, а не включение.
    r = await api.patch(
        f"/admin/shop/stores/{KEY_A}", headers=_auth(mod), json={"cities": ["Москва"]}
    )
    assert r.status_code == 200 and r.json()["cities"] == ["Москва"]
    assert r.json()["enabled"] is False


# ── Снятие ────────────────────────────────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_sync_ставит_задачу_и_пишет_журнал(
    api: httpx.AsyncClient, sm: SM, sync_enqueuer: None, sync_calls: list[str]
) -> None:
    mod = await _moderator(sm)
    # Строки магазина ещё нет — первое снятие её создаст, ставить можно.
    r = await api.post(f"/admin/shop/stores/{KEY_B}/sync", headers=_auth(mod))
    assert r.status_code == 202, r.text
    assert r.json() == {"queued": True}
    assert sync_calls == [KEY_B]
    log = await _audit(sm, AdminAuditAction.SHOP_SYNC_REQUESTED)
    assert len(log) == 1 and log[0].reason == KEY_B and log[0].target_id is None

    store_id = await _seed_store(sm)
    r = await api.post(f"/admin/shop/stores/{KEY_A.upper()}/sync", headers=_auth(mod))
    assert r.status_code == 202 and sync_calls == [KEY_B, KEY_A]
    log = await _audit(sm, AdminAuditAction.SHOP_SYNC_REQUESTED)
    assert log[-1].target_id == store_id

    r = await api.post("/admin/shop/stores/nope/sync", headers=_auth(mod))
    assert r.status_code == 404 and sync_calls == [KEY_B, KEY_A]


@pytest.mark.asyncio
async def test_sync_при_идущем_снятии_409_и_задача_не_ставится(
    api: httpx.AsyncClient, sm: SM, sync_enqueuer: None, sync_calls: list[str]
) -> None:
    """QA 21.09, дефект 6 (= security L-3): пока живёт Valkey-лок коннектора, ручное снятие —
    409, а не 202 с задачей, которая молча выйдет по локу. Лок снят → снова 202."""
    from redis.asyncio import Redis

    from app.services.shop_sync_service import sync_lock_key

    mod = await _moderator(sm)
    redis = Redis.from_url(get_settings().redis_url, decode_responses=True)
    try:
        await redis.set(sync_lock_key(KEY_A), "1", ex=60)
        r = await api.post(f"/admin/shop/stores/{KEY_A}/sync", headers=_auth(mod))
        assert r.status_code == 409, r.text
        assert r.json()["error"] == "shop_sync_running"
        assert sync_calls == []
        assert await _audit(sm, AdminAuditAction.SHOP_SYNC_REQUESTED) == []

        await redis.delete(sync_lock_key(KEY_A))
        r = await api.post(f"/admin/shop/stores/{KEY_A}/sync", headers=_auth(mod))
        assert r.status_code == 202 and sync_calls == [KEY_A]
    finally:
        await redis.delete(sync_lock_key(KEY_A))
        await redis.aclose()


@pytest.mark.asyncio
async def test_sync_очередь_не_приняла_503_без_журнала(api: httpx.AsyncClient, sm: SM) -> None:
    mod = await _moderator(sm)

    async def _refuse(_key: str) -> bool:
        return False

    app.dependency_overrides[get_shop_sync_enqueuer] = lambda: _refuse
    r = await api.post(f"/admin/shop/stores/{KEY_A}/sync", headers=_auth(mod))
    assert r.status_code == 503 and r.json()["error"] == "shop_sync_not_queued"
    assert await _audit(sm, AdminAuditAction.SHOP_SYNC_REQUESTED) == []


# ── Карта категорий ───────────────────────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_очередь_узлов_фильтр_счётчики_примеры_и_справочник(
    api: httpx.AsyncClient, sm: SM
) -> None:
    mod = await _moderator(sm)
    await _seed_store(sm)

    r = await api.get("/admin/shop/category-map", headers=_auth(mod), params={"status": "PENDING"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["total"] == 1 and body["page"] == 1 and body["limit"] == 20
    (row,) = body["rows"]
    assert row["connector_key"] == KEY_A and row["display_name"] == CONNECTORS[KEY_A].display_name
    assert row["external_category_id"] == NODE_PENDING
    assert row["external_path"] == "Женщинам / Жакеты"
    assert row["status"] == "PENDING" and row["category_key"] is None
    assert row["products_count"] == 3
    assert row["examples"] == ["Товар p1", "Товар p2", "Товар p3"]
    # Справочник для селекта — те же группы и атомики, что в GET /categories.
    assert {g["key"] for g in body["groups"]} >= {"TOPS", "DRESSES", "KIDS"}
    keys = {c["key"] for c in body["categories"]}
    assert "DRESSES_DRESSES" in keys and all("group_key" in c for c in body["categories"])

    # Без фильтра — все три узла, по убыванию числа товаров (AUTO: 3, PENDING: 3, IGNORED: 1).
    r = await api.get("/admin/shop/category-map", headers=_auth(mod))
    assert r.json()["total"] == 3
    assert [x["products_count"] for x in r.json()["rows"]] == [3, 3, 1]

    # Статус в query — в любом регистре (ТЗ пишет строчными); мусор — 400, а не 422 и не «все».
    r = await api.get("/admin/shop/category-map", headers=_auth(mod), params={"status": "pending"})
    assert r.status_code == 200 and r.json()["total"] == 1
    r = await api.get("/admin/shop/category-map", headers=_auth(mod), params={"status": "nope"})
    assert r.status_code == 400 and r.json()["error"] == "invalid_status"

    # Фильтр по магазину без строк — пусто, но не ошибка.
    r = await api.get(
        "/admin/shop/category-map", headers=_auth(mod), params={"connector_key": KEY_B}
    )
    assert r.status_code == 200 and r.json()["rows"] == [] and r.json()["total"] == 0

    # Пагинация: limit=1 → три страницы.
    r = await api.get(
        "/admin/shop/category-map", headers=_auth(mod), params={"page": 3, "limit": 1}
    )
    assert len(r.json()["rows"]) == 1 and r.json()["rows"][0]["products_count"] == 1


@pytest.mark.asyncio
async def test_решение_manual_применяет_категорию_и_оживляет_карточки(
    api: httpx.AsyncClient, sm: SM
) -> None:
    mod = await _moderator(sm)
    store_id = await _seed_store(sm)
    async with sm() as s:
        map_id = await s.scalar(
            select(ShopCategoryMap.id).where(ShopCategoryMap.external_category_id == NODE_PENDING)
        )
    assert map_id is not None

    r = await api.put(
        f"/admin/shop/category-map/{map_id}",
        headers=_auth(mod),
        json={"category_key": "tops_tshirts"},  # регистр не важен
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["products_affected"] == 3
    assert body["row"]["status"] == "MANUAL" and body["row"]["category_key"] == "TOPS_TSHIRTS"
    assert body["row"]["decided_by"] == mod and body["row"]["decided_at"] is not None
    assert body["row"]["products_count"] == 3 and len(body["row"]["examples"]) == 3

    after = await _statuses(sm, store_id)
    assert after["p1"] == after["p2"] == after["p3"] == ("ACTIVE", "TOPS_TSHIRTS")
    assert after["a1"] == ("ACTIVE", "DRESSES_DRESSES")  # чужой узел не тронут

    # Решённая строка ушла из очереди pending.
    r = await api.get("/admin/shop/category-map", headers=_auth(mod), params={"status": "PENDING"})
    assert r.json()["total"] == 0 and r.json()["rows"] == []
    r = await api.get("/admin/shop/category-map", headers=_auth(mod), params={"status": "MANUAL"})
    assert [x["id"] for x in r.json()["rows"]] == [map_id]

    log = await _audit(sm, AdminAuditAction.SHOP_CATEGORY_DECIDED)
    assert len(log) == 1 and log[0].target_id == map_id
    assert log[0].reason == f"{KEY_A}:{NODE_PENDING} -> TOPS_TSHIRTS products=3"


@pytest.mark.asyncio
async def test_решение_ignored_прячет_карточки_и_обратимо(api: httpx.AsyncClient, sm: SM) -> None:
    mod = await _moderator(sm)
    store_id = await _seed_store(sm)
    async with sm() as s:
        auto_id = await s.scalar(
            select(ShopCategoryMap.id).where(ShopCategoryMap.external_category_id == NODE_AUTO)
        )
    assert auto_id is not None

    # AUTO → IGNORED поверх словаря коннектора: решение модератора сильнее.
    r = await api.put(
        f"/admin/shop/category-map/{auto_id}", headers=_auth(mod), json={"category_key": None}
    )
    assert r.status_code == 200, r.text
    assert r.json()["row"]["status"] == "IGNORED" and r.json()["row"]["category_key"] is None
    assert r.json()["products_affected"] == 3  # a1, a2 и SOLD_OUT a3 — все гаснут
    after = await _statuses(sm, store_id)
    assert after["a1"][0] == after["a2"][0] == after["a3"][0] == "HIDDEN"

    # Передумали: IGNORED → MANUAL возвращает живые, распроданная остаётся распроданной.
    r = await api.put(
        f"/admin/shop/category-map/{auto_id}",
        headers=_auth(mod),
        json={"category_key": "DRESSES_DRESSES"},
    )
    assert r.status_code == 200, r.text
    after = await _statuses(sm, store_id)
    assert after["a1"] == after["a2"] == ("ACTIVE", "DRESSES_DRESSES")
    assert after["a3"] == ("SOLD_OUT", "DRESSES_DRESSES")

    assert len(await _audit(sm, AdminAuditAction.SHOP_CATEGORY_DECIDED)) == 2


@pytest.mark.asyncio
async def test_решение_manual_не_трогает_карточки_с_атомиком_из_названия(
    api: httpx.AsyncClient, sm: SM
) -> None:
    """QA 21.09, дефект 2: у магазина с узлом-подсказкой группы (Zarina) в одном узле лежат
    юбки, куртки и джинсы. Решение «этот узел — футболки» применяется только к карточкам, у
    которых атомика из названия нет; и не оживляет то, что коннектор выбросил (дефект 8)."""
    mod = await _moderator(sm)
    store_id = await _seed_store(sm)
    async with sm() as s, s.begin():
        map_id = await s.scalar(
            select(ShopCategoryMap.id).where(ShopCategoryMap.external_category_id == NODE_PENDING)
        )
        s.add_all(
            [
                _product(
                    store_id,
                    "t1",
                    status=ShopProductStatus.ACTIVE,
                    external_category_id=NODE_PENDING,
                    category_key="DRESSES_DRESSES",
                    category_from_title=True,
                ),
                _product(
                    store_id,
                    "x1",
                    status=ShopProductStatus.HIDDEN,
                    external_category_id=NODE_PENDING,
                    exclusion_reason="excluded_word:носки",
                ),
            ]
        )

    r = await api.put(
        f"/admin/shop/category-map/{map_id}",
        headers=_auth(mod),
        json={"category_key": "TOPS_TSHIRTS"},
    )
    assert r.status_code == 200, r.text
    assert r.json()["products_affected"] == 3  # только p1, p2, p3

    after = await _statuses(sm, store_id)
    assert after["p1"] == after["p2"] == after["p3"] == ("ACTIVE", "TOPS_TSHIRTS")
    assert after["t1"] == ("ACTIVE", "DRESSES_DRESSES")  # атомик из названия остаётся
    assert after["x1"] == ("HIDDEN", None)  # носки не оживают


@pytest.mark.asyncio
async def test_включение_магазина_не_оживляет_исключённые_карточки(
    api: httpx.AsyncClient, sm: SM
) -> None:
    """Дефект 8 со стороны рубильника: карточка, погашенная по слову названия (D-0.35), при
    включении магазина остаётся HIDDEN — раньше она оживала до ближайшего ночного снятия."""
    mod = await _moderator(sm)
    store_id = await _seed_store(sm, enabled=False)
    async with sm() as s, s.begin():
        s.add(
            _product(
                store_id,
                "x1",
                status=ShopProductStatus.HIDDEN,
                external_category_id=NODE_AUTO,
                category_key="DRESSES_DRESSES",
                exclusion_reason="excluded_word:трусы",
            )
        )

    r = await api.patch(f"/admin/shop/stores/{KEY_A}", headers=_auth(mod), json={"enabled": True})
    assert r.status_code == 200, r.text
    after = await _statuses(sm, store_id)
    assert after["x1"][0] == "HIDDEN"
    assert after["a1"] == ("ACTIVE", "DRESSES_DRESSES")


@pytest.mark.asyncio
async def test_решение_у_выключенного_магазина_ставит_категорию_но_не_оживляет(
    api: httpx.AsyncClient, sm: SM
) -> None:
    mod = await _moderator(sm)
    store_id = await _seed_store(sm, enabled=False)
    async with sm() as s:
        map_id = await s.scalar(
            select(ShopCategoryMap.id).where(ShopCategoryMap.external_category_id == NODE_PENDING)
        )
    r = await api.put(
        f"/admin/shop/category-map/{map_id}",
        headers=_auth(mod),
        json={"category_key": "TOPS_TSHIRTS"},
    )
    assert r.status_code == 200, r.text
    after = await _statuses(sm, store_id)
    assert after["p1"] == ("HIDDEN", "TOPS_TSHIRTS")

    # Включили магазин — карточки узла уже смаплены и выходят в ACTIVE.
    r = await api.patch(f"/admin/shop/stores/{KEY_A}", headers=_auth(mod), json={"enabled": True})
    assert r.status_code == 200
    after = await _statuses(sm, store_id)
    assert after["p1"] == ("ACTIVE", "TOPS_TSHIRTS")


@pytest.mark.asyncio
async def test_решение_с_неизвестным_атомиком_400_и_чужой_id_404(
    api: httpx.AsyncClient, sm: SM
) -> None:
    mod = await _moderator(sm)
    store_id = await _seed_store(sm)
    async with sm() as s:
        map_id = await s.scalar(
            select(ShopCategoryMap.id).where(ShopCategoryMap.external_category_id == NODE_PENDING)
        )
    r = await api.put(
        f"/admin/shop/category-map/{map_id}", headers=_auth(mod), json={"category_key": "TOPS"}
    )
    assert r.status_code == 400 and r.json()["error"] == "unknown_category"  # группа, не атомик
    assert (await _statuses(sm, store_id))["p1"] == ("UNMAPPED", None)
    r = await api.put(
        "/admin/shop/category-map/999999", headers=_auth(mod), json={"category_key": None}
    )
    assert r.status_code == 404 and r.json()["error"] == "shop_category_map_not_found"
    assert await _audit(sm, AdminAuditAction.SHOP_CATEGORY_DECIDED) == []


# ── Доступ ────────────────────────────────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_не_модератор_получает_403_везде(
    api: httpx.AsyncClient, sm: SM, sync_enqueuer: None, sync_calls: list[str]
) -> None:
    user = await _user(sm)
    await _seed_store(sm)
    h = _auth(user)
    calls = [
        api.get("/admin/shop/stores", headers=h),
        api.patch(f"/admin/shop/stores/{KEY_A}", headers=h, json={"enabled": False}),
        api.post(f"/admin/shop/stores/{KEY_A}/sync", headers=h),
        api.get("/admin/shop/category-map", headers=h),
        api.put("/admin/shop/category-map/1", headers=h, json={"category_key": None}),
    ]
    for coro in calls:
        r = await coro
        assert r.status_code == 403, r.text
    assert sync_calls == []
    # Без токена — 401.
    r = await api.get("/admin/shop/stores")
    assert r.status_code == 401


# ── D-0.48: выпуск магазина в ленту и прогон «обработать все фото» ────────────────────────────


async def test_галка_готовности_ставится_один_раз_и_не_снимается(
    api: httpx.AsyncClient, sm: SM, sync_enqueuer: None
) -> None:
    """Владелец 23.09: «если галка поставлена, снять её нельзя, чтобы не было приколов, что вещь
    из магаза уже у кого-то в избранном». Проверяем всю цепочку: дефолт, выставление, аудит,
    идемпотентность повтора и отказ на снятие."""
    mod = await _moderator(sm)
    store_id = await _seed_store(sm)

    r = await api.get("/admin/shop/stores", headers=_auth(mod))
    row = next(x for x in r.json() if x["connector_key"] == KEY_A)
    assert row["ready_for_feed"] is False, "новый магазин в ленту сам не уезжает"
    assert row["ready_for_feed_at"] is None

    r = await api.patch(
        f"/admin/shop/stores/{KEY_A}", headers=_auth(mod), json={"ready_for_feed": True}
    )
    assert r.status_code == 200, r.text
    assert r.json()["ready_for_feed"] is True and r.json()["ready_for_feed_at"] is not None

    # Повтор того же значения — не ошибка и не вторая строка аудита.
    r = await api.patch(
        f"/admin/shop/stores/{KEY_A}", headers=_auth(mod), json={"ready_for_feed": True}
    )
    assert r.status_code == 200, r.text

    # Снять нельзя — и это 409 с внятным кодом, а не 500 от триггера базы.
    r = await api.patch(
        f"/admin/shop/stores/{KEY_A}", headers=_auth(mod), json={"ready_for_feed": False}
    )
    assert r.status_code == 409, r.text
    assert r.json()["error"] == "shop_store_ready_is_one_way"

    async with sm() as s:
        store = await s.get(ShopStore, store_id)
        assert store is not None and store.ready_for_feed is True
        assert store.ready_for_feed_by == mod
        reasons = [
            log.reason
            for log in (await s.scalars(select(AdminAuditLog).order_by(AdminAuditLog.id))).all()
        ]
    assert [x for x in reasons if "ready_for_feed" in (x or "")] == [
        f"{KEY_A}: ready_for_feed=true"
    ]


async def test_база_не_даёт_снять_готовность_мимо_сервиса(sm: SM) -> None:
    """Последнее слово за триггером: мимо CRM ходят psql и будущие скрипты."""
    import sqlalchemy as sa

    store_id = await _seed_store(sm)
    async with sm() as s, s.begin():
        await s.execute(
            sa.text("UPDATE shop_stores SET ready_for_feed = true WHERE id = :i"), {"i": store_id}
        )
    with pytest.raises(Exception, match="one-way"):
        async with sm() as s, s.begin():
            await s.execute(
                sa.text("UPDATE shop_stores SET ready_for_feed = false WHERE id = :i"),
                {"i": store_id},
            )


async def test_прогон_фото_запускается_останавливается_и_продолжается(
    api: httpx.AsyncClient, sm: SM, sync_enqueuer: None
) -> None:
    mod = await _moderator(sm)
    await _seed_store(sm)
    h = _auth(mod)

    r = await api.post(
        f"/admin/shop/stores/{KEY_A}/media-backfill", headers=h, json={"action": "start"}
    )
    assert r.status_code == 200, r.text
    assert r.json()["media_backfill"]["status"] == "running"

    # Второй «запустить» поверх идущего — 409, а не второй прогон.
    r = await api.post(
        f"/admin/shop/stores/{KEY_A}/media-backfill", headers=h, json={"action": "start"}
    )
    assert r.status_code == 409 and r.json()["error"] == "shop_media_backfill_running"

    r = await api.post(
        f"/admin/shop/stores/{KEY_A}/media-backfill", headers=h, json={"action": "stop"}
    )
    assert r.status_code == 200 and r.json()["media_backfill"]["status"] == "paused"

    r = await api.post(
        f"/admin/shop/stores/{KEY_A}/media-backfill", headers=h, json={"action": "stop"}
    )
    assert r.status_code == 409 and r.json()["error"] == "shop_media_backfill_not_running"

    r = await api.post(
        f"/admin/shop/stores/{KEY_A}/media-backfill", headers=h, json={"action": "resume"}
    )
    assert r.status_code == 200 and r.json()["media_backfill"]["status"] == "running"


async def test_frames_budget_roundtrip(
    api: httpx.AsyncClient, sm: SM, monkeypatch: pytest.MonkeyPatch
) -> None:
    """D-0.46, владелец 23.09: бюджет на порядок кадров ставится из CRM в долларах на сутки.
    null — не задан (env-флаг), 0 — стоп, > 0 — работает даже при выключенном флаге; потолок
    1 000 $ и отрицательное — 422. Ставит владелец (M-4 24.09)."""
    mod = await _moderator(sm)
    monkeypatch.setattr(get_settings(), "admin_user_id", mod)
    r = await api.get("/admin/shop/frames", headers=_auth(mod))
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["budget_usd"] is None and body["spent_today_usd"] == 0
    assert body["position_usd"] > 0 and body["pending_positions"] == 0
    assert body["active"] is get_settings().shop_frames_enabled

    r = await api.put("/admin/shop/frames", headers=_auth(mod), json={"budget_usd": 10})
    assert r.status_code == 200, r.text
    assert r.json()["budget_usd"] == 10 and r.json()["active"] is True
    r = await api.put("/admin/shop/frames", headers=_auth(mod), json={"budget_usd": 0})
    assert r.json()["budget_usd"] == 0 and r.json()["active"] is False
    r = await api.put("/admin/shop/frames", headers=_auth(mod), json={"budget_usd": None})
    assert r.json()["budget_usd"] is None
    assert (
        await api.put("/admin/shop/frames", headers=_auth(mod), json={"budget_usd": -1})
    ).status_code == 422
    assert (
        await api.put("/admin/shop/frames", headers=_auth(mod), json={"budget_usd": 5000})
    ).status_code == 422
    # Без модератора — как остальные ручки раздела.
    assert (await api.get("/admin/shop/frames")).status_code in (401, 403)


async def test_frames_budget_is_owner_only_and_audited(
    api: httpx.AsyncClient, sm: SM, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Security 24.09 (M-4): бюджет двигает реальный расход (до $1000/сутки на Anthropic).
    Приглашённый модератор (D-139) его видит, но менять не может — 403, и значение не
    трогается; каждое изменение владельцем — строка аудита «старое → новое» с IP."""
    owner = await _moderator(sm, "+79990000201")
    invited = await _moderator(sm, "+79990000202")
    monkeypatch.setattr(get_settings(), "admin_user_id", owner)

    assert (await api.get("/admin/shop/frames", headers=_auth(invited))).status_code == 200
    r = await api.put("/admin/shop/frames", headers=_auth(invited), json={"budget_usd": 1000})
    assert r.status_code == 403, r.text
    assert r.json()["error"] == "forbidden"
    assert (await api.get("/admin/shop/frames", headers=_auth(owner))).json()["budget_usd"] is None
    assert await _audit(sm, AdminAuditAction.SHOP_FRAMES_BUDGET) == []

    for value in (10, 2.5, None):
        r = await api.put("/admin/shop/frames", headers=_auth(owner), json={"budget_usd": value})
        assert r.status_code == 200, r.text

    log = await _audit(sm, AdminAuditAction.SHOP_FRAMES_BUDGET)
    assert [(e.moderator_id, e.target_type, e.reason, e.amount) for e in log] == [
        (owner, "money_setting", "frames_budget_cents: unset -> $10.00", 1000),
        (owner, "money_setting", "frames_budget_cents: $10.00 -> $2.50", 250),
        (owner, "money_setting", "frames_budget_cents: $2.50 -> unset", None),
    ]
    assert all(e.moderator_ip for e in log)
