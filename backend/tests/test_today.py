"""SWAP 2.0, волна 1, шаг 5: «Сегодня» (`08-wave1-spec.md` §5).

День 1 — образ входа; дальше образ дня на ней при открытии, бесплатные утра (2 + за свои вещи) по
готовому кадру, на исчерпании — стена без вызова fashn; смена пояса не даёт второе утро; вещь
магазина в образе; строка П4; «Другие сочетания» картинками.
"""

from __future__ import annotations

import io
from datetime import UTC, date, datetime, timedelta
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
from app.models.enums import PaymentStatus
from app.models.feature_usage import FeatureUsage
from app.models.look import Look
from app.models.new_accent import AccessPeriod
from app.models.payment import Payment
from app.models.user import User
from app.services import entitlements, free_grants, today_service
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
    monkeypatch.setattr(s, "wardrobe_enabled", True)
    monkeypatch.setattr(s, "phone_hash_salt", "s" * 32)


class _Renders:
    def __init__(self) -> None:
        self.jobs: list[tuple[int, int]] = []
        self.budgets: list[dict[str, Any] | None] = []

    async def __call__(
        self,
        user_id: int,
        look_id: int,
        model_key: str,
        plan: list[Any],
        mode: str,
        budget_ctx: dict[str, Any] | None = None,
    ) -> None:
        self.jobs.append((user_id, look_id))
        self.budgets.append(budget_ctx)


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
    # Четыре на четыре: составы не повторяются две недели (владелец 26.08), а тестам стены нужно
    # до четырёх утр подряд. Из 2 × 2 свежий состав на третье утро выходил не при каждом зерне
    # подбора — зерно от даты, и тесты падали по календарю (20.10), а не по коду.
    for group in ("TOPS",) * 4 + ("BOTTOMS",) * 4:
        await _add(api, uid, group)


async def _shift(monkeypatch: pytest.MonkeyPatch, days: int) -> None:
    monkeypatch.setattr(get_settings(), "dev_today_offset_days", days)


def _monday() -> int:
    """Сдвиг до ближайшего местного понедельника: дни `_monday()` … `+6` лежат в одной
    ISO-неделе, и тест недельного счёта не зависит от того, в какой день его запустили."""
    today = datetime.now(UTC).date()
    return 7 - today.weekday()


async def _week_look(sm: SM, phone: str, day: str) -> None:
    """Воркер засчитывает образ на своём фото по готовому кадру — за день образа."""
    d = date.fromisoformat(day)
    async with sm() as s, s.begin():
        await free_grants.bump_week_look(
            s, get_settings(), phone=phone, week=entitlements.week_of(d), day=day
        )


async def _age_looks(sm: SM, uid: int) -> None:
    """Прошлые образы дня созданы «давно»: иначе сработает защита от смены пояса (12 ч)."""
    async with sm() as s, s.begin():
        await s.execute(
            update(Look)
            .where(Look.user_id == uid)
            .values(created_at=datetime.now(UTC) - timedelta(days=3))
        )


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


async def test_one_free_look_on_photo_a_week_and_no_wall(
    api: httpx.AsyncClient,
    sm: SM,
    accent_on: None,
    renders: _Renders,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """SPEC-2, шаг 5: образ на своём фото у бесплатной один в местную неделю; в остальные дни —
    образ вещами без стены и с днём возврата; новая своя вещь даёт ещё один, раз в неделю."""
    phone = "+79990110003"
    uid = await _user(sm, phone, tryon_model_key="tryon-model/me.jpg")
    await _wardrobe(api, uid)
    h = _auth(uid)
    mon = _monday()

    await _shift(monkeypatch, mon)
    body = (await api.post("/today", headers=h)).json()
    assert body["screen"] in ("day", "week") and body["look"]["tryon"] == "pending"
    monday = date.fromisoformat(body["date"])
    assert monday.weekday() == 0
    await _week_look(sm, phone, body["date"])
    await _age_looks(sm, uid)

    await _shift(monkeypatch, mon + 1)
    body = (await api.post("/today", headers=h)).json()
    assert body["screen"] == "liked" and body["look"]["tryon"] == "none"
    assert body["wall_hint"] is False
    assert len(renders.jobs) == 1  # неделя потрачена — fashn не зовём
    assert body["wall"]["next_at"] == (monday + timedelta(days=7)).isoformat()
    assert body["wall"]["can_earn"] is True  # новая своя вещь даст ещё один образ на этой неделе
    await _age_looks(sm, uid)

    async with sm() as s, s.begin():
        assert await free_grants.grant_week_bonus(
            s, get_settings(), phone=phone, week=entitlements.week_of(monday)
        )
    await _shift(monkeypatch, mon + 2)
    body = (await api.post("/today", headers=h)).json()
    assert body["look"]["tryon"] == "pending" and len(renders.jobs) == 2
    await _week_look(sm, phone, body["date"])
    await _age_looks(sm, uid)

    await _shift(monkeypatch, mon + 3)
    body = (await api.post("/today", headers=h)).json()
    assert body["screen"] == "liked" and len(renders.jobs) == 2  # и награда потрачена
    await _age_looks(sm, uid)

    await _shift(monkeypatch, mon + 7)  # новая неделя — счёт с нуля
    body = (await api.post("/today", headers=h)).json()
    assert body["look"]["tryon"] == "pending" and len(renders.jobs) == 3


async def test_spent_week_never_walls_even_with_a_payment_in_flight(
    api: httpx.AsyncClient, sm: SM, accent_on: None, renders: _Renders
) -> None:
    """Сверка 25.10 держала «платёж в пути — стены нет». Стены у бесплатных больше нет вовсе
    (SPEC-2, шаг 5); платёж в пути образ на фото сам не возвращает."""
    phone = "+79990110013"
    uid = await _user(sm, phone, tryon_model_key="tryon-model/me.jpg")
    await _wardrobe(api, uid)
    async with sm() as s, s.begin():
        s.add(
            Payment(
                id="pay-today-wall-1",
                user_id=uid,
                product_key="basic_30",
                amount_rub=399,
                credits=0,
                channel="app",
                status=PaymentStatus.PENDING,
            )
        )
    first = (await api.post("/today", headers=_auth(uid))).json()
    # И образ недели, и награда за новую вещь (её дал `_wardrobe`) потрачены: два дня той же недели.
    d = date.fromisoformat(first["date"])
    other = d - timedelta(days=1) if d.weekday() else d + timedelta(days=1)
    await _week_look(sm, phone, d.isoformat())
    async with sm() as s, s.begin():
        await free_grants.bump_week_look(
            s, get_settings(), phone=phone, week=entitlements.week_of(d), day=other.isoformat()
        )
    async with sm() as s, s.begin():  # сегодняшний образ остался без кадра: открываем заново
        await s.execute(update(Look).where(Look.user_id == uid).values(render_state=None))
    body = (await api.post("/today", headers=_auth(uid))).json()
    assert body["screen"] != "wall" and body["look"]["tryon"] == "none"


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
    mon = _monday()
    await _shift(monkeypatch, mon)
    body = (await api.post("/today", headers=h)).json()
    await _week_look(sm, "+79990110023", body["date"])  # образ на фото на этой неделе был
    await _age_looks(sm, uid)
    await _shift(monkeypatch, mon + 1)
    first = (await api.post("/today", headers=h)).json()["wall"]
    again = (await api.post("/today", headers=h)).json()["wall"]
    assert first["hero_look_id"] is not None and first["hero_kind"] == "liked"
    assert again["hero_look_id"] == first["hero_look_id"]
    await _age_looks(sm, uid)
    await _shift(monkeypatch, mon + 2)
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
    assert (
        today_service.composition([shop, shop, shop], "to_look", "BAGS")
        == "из отмеченного · своих пока нет"
    )
    assert today_service.composition([own, shop, shop], None, None) == "1 твоя · 2 из отмеченного"
    assert (
        today_service.composition([own, own, own], "missing", "FOOTWEAR")
        == "3 твои · не хватает обуви"
    )
    assert (
        today_service.composition([own, own, own], "to_look", "BAGS") == "3 твои · к образу: сумка"
    )


def test_why_line_says_weather_top_layer_and_source() -> None:
    """Строка «почему так» (холст `TodayDay2`, `TodayFirstItem`, `TodayNoCity`): раньше на
    обычный день она молчала — `weather_note` говорит только про промах мимо погоды."""
    from app.models.enums import WardrobeSourceType
    from app.models.look_item import LookItem
    from app.models.wardrobe_item import WardrobeItem
    from app.services.weather import WeatherSnapshot

    def wi(src: WardrobeSourceType, group: str, cat: str) -> tuple[LookItem, WardrobeItem]:
        item = WardrobeItem(
            source_type=src, original_photo_key="k", group_key=group, category_key=cat
        )
        return LookItem(), item

    shop, own = WardrobeSourceType.SHOP_PRODUCT, WardrobeSourceType.OWN
    coat = wi(shop, "OUTERWEAR", "OUTERWEAR_COATS")
    sweater = wi(shop, "TOPS", "TOPS_SWEATERS")
    jeans = wi(own, "BOTTOMS", "BOTTOMS_JEANS")
    rain = WeatherSnapshot(temp_c=8.2, feels_like_c=6.0, wind_ms=3.0, condition="rain")

    assert (
        today_service.why_line(
            [coat, sweater, wi(shop, "BOTTOMS", "BOTTOMS_JEANS")], rain, has_city=True
        )
        == "Дождь и +8: пальто сверху."  # всё из отмеченного — без строки источника (23.10)
    )
    assert (
        today_service.why_line([coat, sweater, jeans], rain, has_city=True)
        == "Дождь и +8: пальто сверху. Твои джинсы, остальное из отмеченного."
    )
    mine = [wi(own, "OUTERWEAR", "OUTERWEAR_COATS"), wi(own, "TOPS", "TOPS_SWEATERS"), jeans]
    assert today_service.why_line(mine, rain, has_city=True) == "Дождь и +8: пальто сверху."
    assert (
        today_service.why_line(mine, None, has_city=False)
        == "Пальто сверху. С погодой подберу точнее."
    )
    # Летнее платье в мороз — не «можно без верхней одежды», а честное «будет прохладно».
    frost = WeatherSnapshot(temp_c=-12.0, feels_like_c=-18.0, wind_ms=5.0, condition="snow")
    dress = [wi(own, "DRESSES", "DRESSES_SUNDRESSES"), wi(own, "FOOTWEAR", "FOOTWEAR_SANDALS")]
    assert today_service.why_line(dress, frost, has_city=True) == "Снег и −12: будет прохладно."
    assert today_service.why_line([], rain, has_city=True) is None


def test_items_line_lists_the_look_top_down() -> None:
    """9д (холст `TodayLoading`): «Пальто, свитер и джинсы. Примеряю на тебе.» — раньше вместо
    состава там стояла подпись полосы «4 вещи из отмеченного · к образу: аксессуар из магазина»."""
    from app.models.enums import WardrobeSourceType
    from app.models.look_item import LookItem
    from app.models.wardrobe_item import WardrobeItem

    def wi(group: str, cat: str | None) -> tuple[LookItem, WardrobeItem]:
        item = WardrobeItem(
            source_type=WardrobeSourceType.OWN,
            original_photo_key="k",
            group_key=group,
            category_key=cat,
        )
        return LookItem(), item

    look = [
        wi("BOTTOMS", "BOTTOMS_JEANS"),
        wi("OUTERWEAR", "OUTERWEAR_COATS"),
        wi("TOPS", "TOPS_SWEATERS"),
    ]
    assert today_service.items_line(look) == "Пальто, свитер и джинсы"
    assert today_service.items_line([wi("DRESSES", "DRESSES_DRESSES")]) == "Платье"
    assert today_service.items_line([wi("TOPS", None)]) is None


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
                s.add(Category(key=key, name=key, group_key=group))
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
    # Добранная вещь — в сохранённом (владелец 26.10, tester M-8): иначе её не видно ни в «Мои», ни
    # в «Из магазинов». Сердце системное — в воронку как её решение не идёт.
    from app.models.analytics_event import AnalyticsEvent

    (grown,) = have - {ids["dress"], ids["coat"]}
    async with sm() as s:
        hearts = set(
            await s.scalars(select(ShopFavorite.product_id).where(ShopFavorite.user_id == uid))
        )
        emitted = (
            await s.scalars(
                select(AnalyticsEvent).where(AnalyticsEvent.event_type == "shop_favorite_add")
            )
        ).all()
    assert grown in hearts and emitted == []
    async with sm() as s:
        fav = await s.scalar(
            select(ShopFavorite).where(
                ShopFavorite.user_id == uid, ShopFavorite.product_id == grown
            )
        )
        assert fav is not None and fav.by_system is True  # m21: на нём не учатся


# ── Вещь магазина по погоде (владелец 19.10: «летняя панама в конце октября») ─────────────────


def test_product_warmth_reads_sonnet_then_feed_season_then_title() -> None:
    from app.models.enums import WardrobeWarmth as W
    from app.models.shop import ShopProduct
    from app.models.shop_product_features import ShopProductFeatures
    from app.services.shop_features import product_warmth

    def prod(title: str, season: str | None = None) -> ShopProduct:
        return ShopProduct(title=title, attrs={"season": season} if season is not None else {})

    assert product_warmth(ShopProductFeatures(warmth="WARM"), prod("Летняя панама")) == W.WARM
    assert product_warmth(None, prod("Шапка", "Зима")) == W.WARM
    assert product_warmth(None, prod("Шапка", "Демисезон,Зима")) == W.WARM
    assert product_warmth(None, prod("Сандалии", "Лето")) == W.LIGHT
    assert product_warmth(None, prod("Куртка", "Демисезон")) == W.MID
    # Всесезонное и «лето + демисезон» о тепле молчат — дальше название.
    assert product_warmth(None, prod("Сумка", "Лето,Всесезонный")) is None
    assert product_warmth(None, prod("Двусторонняя летняя панама", "")) == W.LIGHT
    assert product_warmth(None, prod("Утеплённые ботинки")) == W.WARM
    assert product_warmth(None, prod("Кроссовки")) is None


def test_fits_weather_keeps_summer_out_of_cold_and_winter_out_of_heat() -> None:
    from app.models.enums import WardrobeWarmth as W
    from app.services.weather_score import Conditions

    cold, mild, hot = Conditions(t_ref=6), Conditions(t_ref=15), Conditions(t_ref=25)
    assert not today_service.fits_weather(W.LIGHT, cold)
    assert today_service.fits_weather(W.LIGHT, hot)
    assert not today_service.fits_weather(W.WARM, hot)
    assert today_service.fits_weather(W.WARM, cold)
    assert all(today_service.fits_weather(w, mild) for w in (W.LIGHT, W.MID, W.WARM))
    assert today_service.fits_weather(None, cold) and today_service.fits_weather(W.LIGHT, None)


async def test_shop_slot_skips_summer_item_in_the_cold(
    sm: SM, mem_storage: MemoryStorageProvider, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.models.shop import ShopProduct
    from app.services.weather_score import Conditions
    from tests.test_onboarding2 import _catalog

    monkeypatch.setattr(get_settings(), "shop_feed_enabled", True)
    summer, sneakers = await _catalog(
        sm, mem_storage, [("FOOTWEAR_SANDALS", "FOOTWEAR"), ("FOOTWEAR_SNEAKERS", "FOOTWEAR")]
    )
    uid = await _user(sm, "+79990110031")
    async with sm() as s, s.begin():
        await s.execute(
            update(ShopProduct).where(ShopProduct.id == summer).values(title="Летние сандалии")
        )
        user = await s.get(User, uid)
        assert user is not None
        look = Look(user_id=uid, title="Образ дня", kind="daily")
        s.add(look)
        await s.flush()
        await today_service._fill_shop_slot(s, user, look, [], Conditions(t_ref=6))
        assert look.shop_slot_product_id == sneakers
        # В жару летнее снова уместно — его и предложим, если оно первое в подборе.
        look.shop_slot_product_id = None
        await today_service._fill_shop_slot(s, user, look, [], Conditions(t_ref=25))
        assert look.shop_slot_product_id in {summer, sneakers}


async def test_shop_slot_looks_past_a_saved_summer_item(
    sm: SM, mem_storage: MemoryStorageProvider, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Сохранённое — первый уровень подбора: летняя вещь в сохранённом не должна оставлять образ
    без вещи магазина, подбор спрашивается снова без неё."""
    from app.models.shop import ShopFavorite, ShopProduct
    from app.services.weather_score import Conditions
    from tests.test_onboarding2 import _catalog

    monkeypatch.setattr(get_settings(), "shop_feed_enabled", True)
    summer, sneakers = await _catalog(
        sm, mem_storage, [("FOOTWEAR_SANDALS", "FOOTWEAR"), ("FOOTWEAR_SNEAKERS", "FOOTWEAR")]
    )
    uid = await _user(sm, "+79990110032")
    async with sm() as s, s.begin():
        await s.execute(
            update(ShopProduct).where(ShopProduct.id == summer).values(title="Летние сандалии")
        )
        s.add(ShopFavorite(user_id=uid, product_id=summer, saved_price=1990))
        user = await s.get(User, uid)
        assert user is not None
        look = Look(user_id=uid, title="Образ дня", kind="daily")
        s.add(look)
        await s.flush()
        await today_service._fill_shop_slot(s, user, look, [], Conditions(t_ref=3))
        assert look.shop_slot_product_id == sneakers


async def test_no_photo_days_count_from_entry_not_registration(
    api: httpx.AsyncClient, sm: SM, accent_on: None, renders: _Renders
) -> None:
    """Старый аккаунт прошёл вход 2.0 сегодня — это 8в, а не 8г (владелец 19.10)."""
    uid = await _user(sm, "+79990110033")
    await _wardrobe(api, uid)
    now = datetime.now(UTC)
    async with sm() as s, s.begin():
        await s.execute(
            update(User)
            .where(User.id == uid)
            .values(
                created_at=now - timedelta(days=60),
                onboarding_state={"step": "done", "started_at": now.isoformat()},
            )
        )
    body = (await api.post("/today", headers=_auth(uid))).json()
    assert body["screen"] == "no_photo", body
    async with sm() as s, s.begin():
        await s.execute(
            update(User)
            .where(User.id == uid)
            .values(
                onboarding_state={
                    "step": "done",
                    "started_at": (now - timedelta(days=5)).isoformat(),
                }
            )
        )
    body = (await api.post("/today", headers=_auth(uid))).json()
    assert body["screen"] == "no_photo_later", body


async def test_paid_render_goes_with_plan_budget_then_falls_back_to_liked(
    api: httpx.AsyncClient, sm: SM, accent_on: None, renders: _Renders
) -> None:
    """Сверка 25.10 (волна 0, 07 §2.3): у Basic образ на ней тратит бюджет тарифа, а выбранный
    бюджет недели — «из любимых» без кассы и с днём возврата, без вызова fashn."""
    uid = await _user(sm, "+79990110021", tryon_model_key="tryon-model/me.jpg")
    await _wardrobe(api, uid)
    now = datetime.now(UTC)
    async with sm() as s, s.begin():
        period = AccessPeriod(
            user_id=uid,
            plan="basic",
            starts_at=now - timedelta(days=1),
            ends_at=now + timedelta(days=29),
            source="payment",
        )
        s.add(period)
        await s.flush()
        period_key = f"p{period.id}"
    body = (await api.post("/today", headers=_auth(uid))).json()
    assert body["look"]["tryon"] == "pending" and renders.jobs
    ctx = renders.budgets[-1]
    assert ctx is not None and (ctx["part"], ctx["plan"], ctx["period_key"]) == (
        "look",
        "basic",
        period_key,
    )

    # Бюджет первой недели выбран (половина периода — 10 кредитов у Basic).
    async with sm() as s, s.begin():
        s.add(
            FeatureUsage(
                feature="daily_look",
                user_id=uid,
                calls=5,
                credits=10,
                part="look",
                funding="budget",
                plan="basic",
                period_key=period_key,
            )
        )
        src = Look(user_id=uid, kind="daily", tryon_result_key="tryon/src-liked.jpg")
        s.add(src)
        await s.flush()
        s.add(
            Look(
                user_id=uid,
                kind="manual",
                src_look_id=src.id,
                tryon_result_key="tryon/fav-liked.jpg",
                reaction="like",
            )
        )
        await s.execute(
            update(Look)
            .where(Look.user_id == uid, Look.kind.in_(("daily", "week")))
            .values(created_at=now - timedelta(days=3), render_state=None, tryon_result_key=None)
        )
    jobs_before = len(renders.jobs)
    async with sm() as s, s.begin():
        await s.execute(update(User).where(User.id == uid).values(onboarding_state=None))
    body = (await api.post("/today", headers=_auth(uid))).json()
    assert body["screen"] == "liked", body
    assert body["look"]["tryon"] == "none" and len(renders.jobs) == jobs_before
    assert body["wall"]["hero_kind"] == "liked" and body["wall"]["hero_url"]
    assert body["wall"]["can_earn"] is False and body["wall"]["next_at"] is not None


async def test_budget_covers_whole_chain_and_pro_saturday_uses_the_period(
    sm: SM, accent_on: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Гейт 26.10: допуск проверяется на всю цепочку (иначе образ без последней вещи), а субботний
    образ Pro берёт из бюджета срока без недельного темпа (иначе видео недели не случалось)."""
    # Тест про цепочку `tryon-max`: путь по умолчанию теперь образ одним запросом (SPEC-2, шаг 11).
    monkeypatch.setattr(get_settings(), "tryon_look_mode", "chain")
    from fakeredis.aioredis import FakeRedis

    from app.services import fashn_credits, tryon_model

    redis = FakeRedis(decode_responses=True)

    s = get_settings()
    now = datetime.now(UTC)
    uid = await _user(sm, "+79990110031", tryon_model_key="tryon-model/me.jpg")
    async with sm() as ss, ss.begin():
        period = AccessPeriod(
            user_id=uid,
            plan="pro",
            starts_at=now - timedelta(days=8),
            ends_at=now + timedelta(days=22),
            source="payment",
        )
        ss.add(period)
        await ss.flush()
        key = f"p{period.id}"
    src = tryon_model.ModelSource(key="tryon-model/me.jpg", is_preset=False, generation_mode=None)
    cpc = fashn_credits.credits_for(None, s)
    async with sm() as ss:
        user = await ss.get(User, uid)
        assert user is not None
        # Вторая неделя Pro: допуск 16 + 6 = 22. Потрачено 22 — неделя выбрана.
        weekly, _ = await today_service._look_budget(ss, redis, s, user, src, now)
    assert weekly is not None  # ещё ничего не потрачено
    async with sm() as ss, ss.begin():
        ss.add(
            FeatureUsage(
                feature="daily_look",
                user_id=uid,
                calls=11,
                credits=22,
                part="look",
                funding="budget",
                plan="pro",
                period_key=key,
            )
        )
    async with sm() as ss:
        user = await ss.get(User, uid)
        assert user is not None
        day, _ = await today_service._look_budget(ss, redis, s, user, src, now, calls=2)
        sat, _ = await today_service._look_budget(ss, redis, s, user, src, now, calls=2, week=True)
        tight, _ = await today_service._look_budget(
            ss, redis, s, user, src, now, calls=(32 - 22) // cpc + 1, week=True
        )
    assert day is None and sat is not None and sat["allowance"] == (32 // cpc) * cpc
    assert tight is None  # на всю цепочку не хватает и бюджета срока
