"""SWAP 2.0, волна 1, шаг 5: «Сегодня» (`08-wave1-spec.md` §5).

День 1 — образ входа; дальше образ дня на ней при открытии, бесплатные утра (2 + за свои вещи) по
готовому кадру, на исчерпании — стена без вызова fashn; смена пояса не даёт второе утро; вещь
магазина в образе; строка П4; «Другие сочетания» картинками.
"""

from __future__ import annotations

import io
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
from PIL import Image
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.api.deps import get_daily_render_enqueuer
from app.core.config import get_settings
from app.core.security import create_access_token
from app.main import app
from app.models.look import Look
from app.models.user import User
from app.services import free_grants, today_service
from app.services.storage import MemoryStorageProvider

SM = async_sessionmaker[AsyncSession]


def _auth(uid: int) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_access_token(uid)}"}


def _jpeg() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (60, 60), (200, 180, 160)).save(buf, "JPEG")
    return buf.getvalue()


@pytest.fixture
def accent_on(monkeypatch: pytest.MonkeyPatch) -> None:
    s = get_settings()
    monkeypatch.setattr(s, "new_accent_enabled", True)
    monkeypatch.setattr(s, "wardrobe_enabled", True)
    monkeypatch.setattr(s, "phone_hash_salt", "s" * 32)


class _Renders:
    def __init__(self) -> None:
        self.jobs: list[tuple[int, int]] = []

    async def __call__(
        self, user_id: int, look_id: int, model_key: str, plan: list[Any], mode: str
    ) -> None:
        self.jobs.append((user_id, look_id))


@pytest.fixture
def renders(api: httpx.AsyncClient) -> _Renders:
    r = _Renders()
    app.dependency_overrides[get_daily_render_enqueuer] = lambda: r
    return r


async def _user(sm: SM, phone: str, **kw: Any) -> int:
    kw.setdefault("trans_border_consent", True)
    async with sm() as s, s.begin():
        u = User(phone=phone, city="Казань", district="Вахитовский", **kw)
        s.add(u)
        await s.flush()
        return u.id


async def _add(api: httpx.AsyncClient, uid: int, group: str) -> None:
    r = await api.post(
        "/wardrobe/items",
        headers=_auth(uid),
        files={"photo": ("x.jpg", _jpeg(), "image/jpeg")},
        data={"group_key": group},
    )
    assert r.status_code == 201, r.text


async def _wardrobe(api: httpx.AsyncClient, uid: int) -> None:
    for group in ("TOPS", "TOPS", "BOTTOMS", "BOTTOMS"):
        await _add(api, uid, group)


async def _shift(monkeypatch: pytest.MonkeyPatch, days: int) -> None:
    monkeypatch.setattr(get_settings(), "dev_today_offset_days", days)


async def _age_looks(sm: SM, uid: int) -> None:
    """Прошлые образы дня созданы «давно»: иначе сработает защита от смены пояса (12 ч)."""
    async with sm() as s, s.begin():
        await s.execute(
            update(Look)
            .where(Look.user_id == uid)
            .values(created_at=datetime.now(UTC) - timedelta(days=3))
        )


async def test_closed_outside_2_0(api: httpx.AsyncClient, sm: SM) -> None:
    uid = await _user(sm, "+79990110001")
    assert (await api.post("/today", headers=_auth(uid))).status_code == 404


async def test_day_one_is_the_onboarding_look(
    api: httpx.AsyncClient, sm: SM, accent_on: None, renders: _Renders
) -> None:
    uid = await _user(sm, "+79990110002", tryon_model_key="tryon-model/me.jpg")
    async with sm() as s, s.begin():
        s.add(
            Look(
                user_id=uid,
                kind="onboarding",
                tryon_result_key="tryon/onb.jpg",
                render_state="ready",
            )
        )
    body = (await api.post("/today", headers=_auth(uid))).json()
    assert body["screen"] == "first_day"
    assert body["look"]["kind"] == "onboarding" and body["look"]["tryon"] == "ready"
    assert renders.jobs == []  # второго рендера в день входа нет


async def test_two_free_mornings_then_the_wall(
    api: httpx.AsyncClient,
    sm: SM,
    accent_on: None,
    renders: _Renders,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    uid = await _user(sm, "+79990110003", tryon_model_key="tryon-model/me.jpg")
    await _wardrobe(api, uid)
    async with sm() as s, s.begin():
        await s.execute(update(User).where(User.id == uid).values(own_items_added=0))
    h = _auth(uid)
    for day in (1, 2):
        await _shift(monkeypatch, day)
        body = (await api.post("/today", headers=h)).json()
        assert body["screen"] in ("day", "week") and body["look"]["tryon"] == "pending"
        # Воркер засчитывает утро по готовому кадру.
        async with sm() as s, s.begin():
            await free_grants.bump_opening(
                s, get_settings(), phone="+79990110003", day=body["date"]
            )
        await _age_looks(sm, uid)
    assert body["wall_hint"] is True  # второе утро — последнее бесплатное
    await _shift(monkeypatch, 3)
    body = (await api.post("/today", headers=h)).json()
    assert body["screen"] == "wall" and body["look"]["tryon"] == "wall"
    assert len(renders.jobs) == 2  # стена — без вызова fashn
    # Своих вещей ещё не было: новая своя вещь даст утро — стена может это сказать.
    assert body["wall"]["can_earn"] is True


async def test_wall_hero_is_pinned_for_the_day(
    api: httpx.AsyncClient,
    sm: SM,
    accent_on: None,
    renders: _Renders,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Героиня стены — одна на утро: повторный заход на вкладку не выжигает пул любимых
    (impeccable 19.10). Новое утро — следующий любимый."""
    uid = await _user(sm, "+79990110023", tryon_model_key="tryon-model/me.jpg")
    await _wardrobe(api, uid)
    async with sm() as s, s.begin():
        await s.execute(update(User).where(User.id == uid).values(own_items_added=0))
        for i in range(2):
            src = Look(user_id=uid, kind="daily", tryon_result_key=f"tryon/src{i}.jpg")
            s.add(src)
            await s.flush()
            s.add(
                Look(
                    user_id=uid,
                    kind="manual",
                    src_look_id=src.id,
                    tryon_result_key=f"tryon/fav{i}.jpg",
                )
            )
    h = _auth(uid)
    for day in (1, 2):
        await _shift(monkeypatch, day)
        body = (await api.post("/today", headers=h)).json()
        async with sm() as s, s.begin():
            await free_grants.bump_opening(
                s, get_settings(), phone="+79990110023", day=body["date"]
            )
        await _age_looks(sm, uid)
    await _shift(monkeypatch, 3)
    first = (await api.post("/today", headers=h)).json()["wall"]
    again = (await api.post("/today", headers=h)).json()["wall"]
    assert first["hero_look_id"] is not None and first["hero_kind"] == "liked"
    assert again["hero_look_id"] == first["hero_look_id"]
    await _age_looks(sm, uid)
    await _shift(monkeypatch, 4)
    nxt = (await api.post("/today", headers=h)).json()["wall"]
    assert nxt["hero_look_id"] not in (None, first["hero_look_id"])


async def test_failed_render_does_not_spend_a_morning(
    api: httpx.AsyncClient, sm: SM, accent_on: None, renders: _Renders
) -> None:
    """Открытие засчитывает воркер по ГОТОВОМУ кадру: открытие без кадра утро не тратит."""
    uid = await _user(sm, "+79990110004", tryon_model_key="tryon-model/me.jpg")
    await _wardrobe(api, uid)
    await api.post("/today", headers=_auth(uid))
    async with sm() as s:
        used = await free_grants.counter(
            s, get_settings(), phone="+79990110004", name="openings_used"
        )
    assert used == 0


async def test_city_hop_does_not_give_a_second_morning(
    api: httpx.AsyncClient, sm: SM, accent_on: None, renders: _Renders
) -> None:
    uid = await _user(sm, "+79990110005", tryon_model_key="tryon-model/me.jpg")
    await _wardrobe(api, uid)
    first = (await api.post("/today", headers=_auth(uid))).json()
    async with sm() as s, s.begin():
        await s.execute(update(User).where(User.id == uid).values(city="Владивосток"))
    second = (await api.post("/today", headers=_auth(uid))).json()
    assert second["look"]["look"]["id"] == first["look"]["look"]["id"]
    assert len(renders.jobs) == 1


async def test_no_photo_screen_and_no_render(
    api: httpx.AsyncClient, sm: SM, accent_on: None, renders: _Renders
) -> None:
    uid = await _user(sm, "+79990110006")
    await _wardrobe(api, uid)
    body = (await api.post("/today", headers=_auth(uid))).json()
    assert body["screen"] == "no_photo" and body["look"]["tryon"] == "none"
    assert renders.jobs == []


async def test_daily_on_me_switch_off_means_flat_look(
    api: httpx.AsyncClient, sm: SM, accent_on: None, renders: _Renders
) -> None:
    uid = await _user(
        sm, "+79990110007", tryon_model_key="tryon-model/me.jpg", daily_on_me_enabled=False
    )
    await _wardrobe(api, uid)
    body = (await api.post("/today", headers=_auth(uid))).json()
    assert body["look"]["tryon"] == "none" and renders.jobs == []


async def test_push_row_every_three_days_at_most_three_times(
    api: httpx.AsyncClient, sm: SM, accent_on: None, renders: _Renders
) -> None:
    uid = await _user(sm, "+79990110008", tryon_model_key="tryon-model/me.jpg")
    await _wardrobe(api, uid)
    h = _auth(uid)
    body = (await api.post("/today", headers=h)).json()
    assert body["push_row"] is True
    assert (
        await api.post("/today/push-row", headers=h, json={"action": "shown"})
    ).status_code == 204
    assert (await api.post("/today", headers=h)).json()["push_row"] is False  # раз в 3 дня
    await api.post("/today/push-row", headers=h, json={"action": "dismissed"})
    async with sm() as s:
        u = await s.get(User, uid)
        assert u is not None and (u.push_ask_state or {})["never"] is True


def test_composition_labels() -> None:
    from app.models.enums import WardrobeSourceType
    from app.models.look_item import LookItem
    from app.models.wardrobe_item import WardrobeItem

    def wi(src: WardrobeSourceType) -> WardrobeItem:
        return WardrobeItem(source_type=src, original_photo_key="k")

    own = (LookItem(), wi(WardrobeSourceType.OWN))
    shop = (LookItem(), wi(WardrobeSourceType.SHOP_PRODUCT))
    assert today_service.composition([shop, shop, shop], None, None) == "3 вещи из отмеченного"
    assert today_service.composition([own, shop, shop], None, None) == "1 твоя · 2 из отмеченного"
    assert (
        today_service.composition([own, own, own], "missing", "FOOTWEAR")
        == "3 твои · не хватает обуви"
    )
    assert (
        today_service.composition([own, own, own], "to_look", "BAGS")
        == "3 твои · к образу: сумка из магазина"
    )


async def test_alternatives_are_flat_combos(
    api: httpx.AsyncClient, sm: SM, accent_on: None, renders: _Renders
) -> None:
    uid = await _user(sm, "+79990110009", tryon_model_key="tryon-model/me.jpg")
    await _wardrobe(api, uid)
    today = (await api.post("/today", headers=_auth(uid))).json()
    alts = (await api.get("/today/alternatives", headers=_auth(uid))).json()
    assert 1 <= len(alts) <= 3
    today_ids = sorted(i["item"]["id"] for i in today["look"]["look"]["items"])
    assert all(sorted(i["item"]["id"] for i in a["look"]["items"]) != today_ids for a in alts)
    async with sm() as s:
        n = len((await s.scalars(select(Look).where(Look.user_id == uid))).all())
    assert n == 1  # сочетания не сохраняются как образы


async def test_daily_look_carries_a_shop_item(
    api: httpx.AsyncClient,
    sm: SM,
    mem_storage: MemoryStorageProvider,
    accent_on: None,
    renders: _Renders,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """§27: в образе дня всегда вещь магазина — здесь «Не хватает: обуви» пэкшотом."""
    from tests.test_onboarding2 import _catalog

    monkeypatch.setattr(get_settings(), "shop_feed_enabled", True)
    [shoe] = await _catalog(sm, mem_storage, [("FOOTWEAR_SNEAKERS", "FOOTWEAR")])
    uid = await _user(sm, "+79990110010", tryon_model_key="tryon-model/me.jpg")
    await _wardrobe(api, uid)
    body = (await api.post("/today", headers=_auth(uid))).json()
    slot = body["look"]["shop_slot"]
    assert slot is not None and slot["role"] == "missing" and slot["product"]["id"] == shoe
    assert body["look"]["composition"].endswith("· не хватает обуви")


async def test_week_look_on_saturday_for_regulars(
    api: httpx.AsyncClient,
    sm: SM,
    accent_on: None,
    renders: _Renders,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    uid = await _user(sm, "+79990110011", tryon_model_key="tryon-model/me.jpg")
    await _wardrobe(api, uid)
    async with sm() as s:
        u = await s.get(User, uid)
        assert u is not None
        base = today_service.today_of(u, get_settings(), datetime.now(UTC))
    to_saturday = (5 - base.weekday()) % 7 or 7
    # Два открытия на неделе до субботы, суббота — третье.
    for offset in (to_saturday - 2, to_saturday - 1):
        await _shift(monkeypatch, offset)
        await api.post("/today", headers=_auth(uid))
        await _age_looks(sm, uid)
    await _shift(monkeypatch, to_saturday)
    body = (await api.post("/today", headers=_auth(uid))).json()
    assert body["screen"] == "week" and body["look"]["kind"] == "week"


async def test_morning_push_at_nine_local_once_and_only_to_regulars(
    api: httpx.AsyncClient,
    sm: SM,
    accent_on: None,
    renders: _Renders,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """9:00 по Казани: образ вещами собран, пуш «Образ на сегодня собран» ушёл один раз и без
    рендера. Вне окна, без открытий за неделю и без флага утренних пушей — не шлём."""
    from fakeredis.aioredis import FakeRedis

    from app.services import push_service
    from app.workers import today_push

    sent: list[tuple[list[int], str]] = []

    async def _notify(_sm: object, *, user_ids: list[int], event_type: str, **_k: object) -> None:
        sent.append((user_ids, event_type))

    monkeypatch.setattr(push_service, "notify", _notify)
    monkeypatch.setattr(today_push, "SessionFactory", sm)
    regular = await _user(sm, "+79990110012", tryon_model_key="tryon-model/me.jpg")
    silent = await _user(sm, "+79990110013", tryon_model_key="tryon-model/me.jpg")
    await _wardrobe(api, regular)
    await api.post("/today", headers=_auth(regular))  # открывала «Сегодня» на этой неделе
    await _age_looks(sm, regular)
    async with sm() as s, s.begin():
        for uid in (regular, silent):
            await s.execute(
                update(User).where(User.id == uid).values(push_ask_state={"morning": True})
            )
    ctx = {"redis": FakeRedis(decode_responses=True)}
    tomorrow_nine = datetime.now(UTC).replace(hour=6, minute=5) + timedelta(days=1)  # 09:05 МСК
    assert await today_push.today_morning_push(ctx, now=tomorrow_nine) == 1
    assert sent == [([regular], "today:ready")]
    assert await today_push.today_morning_push(ctx, now=tomorrow_nine) == 0  # маркер дня
    assert await today_push.today_morning_push(ctx, now=tomorrow_nine.replace(hour=7)) == 0
    assert renders.jobs[-1:] == renders.jobs[:1]  # утренний пуш не ставит рендер
    # Слейт, собранный самим пушем, «открытием» не считается: неделю не открывала — пуш молчит
    # (tester 19.10 M-5).
    await _age_looks(sm, regular)
    assert await today_push.today_morning_push(ctx, now=tomorrow_nine + timedelta(days=8)) == 0


_CATALOG = {
    "top": ("TOPS_TOPS", "TOPS"),
    "bottom": ("BOTTOMS_JEANS", "BOTTOMS"),
    "coat": ("OUTERWEAR_COATS", "OUTERWEAR"),
    "top2": ("TOPS_TOPS", "TOPS"),
}


async def _shop_catalog(
    sm: SM,
    storage: MemoryStorageProvider,
    spec: dict[str, tuple[str, str]] | None = None,
    store_key: str = "admitad_t",
) -> dict[str, int]:
    """Товары с пэкшот-кадром: по умолчанию верх, низ, верхний слой (образ входа) и второй верх."""
    from app.models.category import Category
    from app.models.enums import ShopNetwork, ShopPlacement, ShopProductStatus
    from app.models.shop import ShopProduct, ShopStore

    spec = spec or _CATALOG
    async with sm() as s, s.begin():
        for key, group in {v for v in spec.values()}:
            if await s.scalar(select(Category).where(Category.key == key)) is None:
                s.add(Category(key=key, name=key, base_price_points=9, group_key=group))
        st = ShopStore(
            connector_key=store_key,
            network=ShopNetwork.ADMITAD,
            ready_for_feed=True,
            external_id=store_key,
            name="Магазин",
            placement=ShopPlacement.MAIN,
            enabled=True,
        )
        s.add(st)
        await s.flush()
        store_id = st.id
    ids: dict[str, int] = {}
    for i, (name, (cat, _g)) in enumerate(spec.items()):
        pkey = f"shop/{store_id}/{name}{i}/0.jpg"
        await storage.put(pkey, _jpeg(), "image/jpeg")
        src = f"https://cdn.example/{store_key}/{name}{i}.jpg"
        async with sm() as s, s.begin():
            p = ShopProduct(
                store_id=store_id,
                external_key=f"{store_key}-{name}",
                title=f"Вещь {name}",
                category_key=cat,
                price=2990,
                pictures=[{"src": src, "preview_key": pkey}],
                out_url="https://ad.example/g/?subid={subid}",
                status=ShopProductStatus.ACTIVE,
                available=True,
                attrs={"color": f"c{i}"},
                frame_analysis={
                    "v": 1,
                    "order": [src],
                    "confidence": 0.9,
                    "frames": {src: {"packshot_fit": 3, "tryon_fit": 1}},
                },
            )
            s.add(p)
            await s.flush()
            ids[name] = p.id
    return ids


async def test_newcomer_without_own_items_gets_a_look_on_days_2_and_3(
    api: httpx.AsyncClient,
    sm: SM,
    mem_storage: MemoryStorageProvider,
    accent_on: None,
    renders: _Renders,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """tester 19.10 H-1: после входа в Шкафу только три вещи образа входа — один состав, порог
    разнообразия его не пропускал, и со второго дня «Сегодня» был пуст. Теперь Шкаф растёт из
    отмеченного по вещи в день, а порог у новенькой — один образ."""
    from app.models.enums import WardrobeSourceType
    from app.models.shop import ShopFavorite, ShopProduct
    from app.models.wardrobe_item import WardrobeItem
    from app.services import wardrobe_service

    uid = await _user(sm, "+79990110021", tryon_model_key="tryon-model/me.jpg")
    ids = await _shop_catalog(sm, mem_storage)
    async with sm() as s, s.begin():
        for name in ("top", "bottom", "coat"):  # перенос образа входа в Шкаф
            prod = await s.get(ShopProduct, ids[name])
            assert prod is not None
            await wardrobe_service.add_shop_product(
                s, mem_storage, user_id=uid, product=prod, max_dim=1200, max_photo_bytes=8_000_000
            )
        s.add(Look(user_id=uid, kind="onboarding", tryon_result_key="tryon/onb.jpg"))
        s.add(ShopFavorite(user_id=uid, product_id=ids["top2"], saved_price=2990))
    await _age_looks(sm, uid)
    h = _auth(uid)

    await _shift(monkeypatch, 1)
    body = (await api.post("/today", headers=h)).json()
    assert body["screen"] == "day", body
    assert body["look"]["tryon"] == "pending" and len(renders.jobs) == 1
    async with sm() as s:
        rows = (await s.scalars(select(WardrobeItem).where(WardrobeItem.user_id == uid))).all()
        assert {r.shop_product_id for r in rows} == set(ids.values())  # сердце переехало в Шкаф
        assert all(r.source_type == WardrobeSourceType.SHOP_PRODUCT for r in rows)
    # Повтор в тот же день не растит Шкаф второй раз и не ставит второй рендер.
    again = (await api.post("/today", headers=h)).json()
    assert again["look"]["look"]["id"] == body["look"]["look"]["id"] and len(renders.jobs) == 1

    async with sm() as s, s.begin():
        await free_grants.bump_opening(s, get_settings(), phone="+79990110021", day=body["date"])
    await _age_looks(sm, uid)
    await _shift(monkeypatch, 2)
    day3 = (await api.post("/today", headers=h)).json()
    assert day3["screen"] == "day" and day3["look"]["look"]["id"] != body["look"]["look"]["id"]


async def test_photo_skipped_newcomer_gets_a_whole_look_on_day_one(
    api: httpx.AsyncClient,
    sm: SM,
    mem_storage: MemoryStorageProvider,
    accent_on: None,
    renders: _Renders,
    bg_enqueued: list[int],
) -> None:
    """tester 19.10 N-2: «Потом» на фото — Шкаф пуст, и по одной вещи образ не собирался бы
    несколько дней. Переносится целый состав из отмеченного, без рендера; вещам — вырезка фона."""
    from app.models.shop import ShopFavorite

    uid = await _user(sm, "+79990110031")
    ids = await _shop_catalog(sm, mem_storage)
    async with sm() as s, s.begin():
        u = await s.get(User, uid)
        assert u is not None
        u.onboarding_state = {
            "step": "done",
            "photo_skipped": True,
            "deck_ids": [ids["top"], ids["bottom"], ids["coat"]],
        }
        for name in ("top", "bottom", "coat"):
            s.add(ShopFavorite(user_id=uid, product_id=ids[name], saved_price=2990))
    body = (await api.post("/today", headers=_auth(uid))).json()
    assert body["screen"] == "no_photo", body
    assert body["look"] is not None and len(body["look"]["look"]["items"]) >= 2
    assert renders.jobs == []  # без фото не рендерим
    assert len(bg_enqueued) >= 2  # перенесённым вещам поставлена вырезка фона


async def test_growth_skips_a_saved_item_that_makes_no_new_look(
    api: httpx.AsyncClient,
    sm: SM,
    mem_storage: MemoryStorageProvider,
    accent_on: None,
    renders: _Renders,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """tester 19.10 N-2: вход на платье, а последнее отмеченное — одинокий верх: из него образа
    нет. Рост берёт вещь, с которой собирается новый образ (добор каталога), а не верх."""
    from app.models.shop import ShopFavorite, ShopProduct
    from app.models.wardrobe_item import WardrobeItem
    from app.services import wardrobe_service

    uid = await _user(sm, "+79990110032", tryon_model_key="tryon-model/me.jpg")
    ids = await _shop_catalog(
        sm,
        mem_storage,
        {
            "dress": ("DRESSES_DRESSES", "DRESSES"),
            "coat": ("OUTERWEAR_COATS", "OUTERWEAR"),
            "top": ("TOPS_TOPS", "TOPS"),
            "coat2": ("OUTERWEAR_COATS", "OUTERWEAR"),
        },
        store_key="admitad_d",
    )
    async with sm() as s, s.begin():
        for name in ("dress", "coat"):
            prod = await s.get(ShopProduct, ids[name])
            assert prod is not None
            await wardrobe_service.add_shop_product(
                s, mem_storage, user_id=uid, product=prod, max_dim=1200, max_photo_bytes=8_000_000
            )
        s.add(Look(user_id=uid, kind="onboarding", tryon_result_key="tryon/onb.jpg"))
        s.add(ShopFavorite(user_id=uid, product_id=ids["top"], saved_price=2990))
    await _age_looks(sm, uid)
    await _shift(monkeypatch, 1)
    body = (await api.post("/today", headers=_auth(uid))).json()
    assert body["screen"] == "day", body
    async with sm() as s:
        have = {
            r.shop_product_id
            for r in (
                await s.scalars(select(WardrobeItem).where(WardrobeItem.user_id == uid))
            ).all()
        }
    assert ids["top"] not in have  # одинокий верх к платью образа не даёт
    assert len(have) == 3
