"""§3.3 «Образ дня»: слейт на день через HTTP.

Правила комбинирования проверяются в `test_outfit_service.py` напрямую — здесь заперто то, что
видно только на уровне запроса: слейт не меняется в течение дня, ежедневные подсказки не лезут в
лукбук и не съедают кап сохранённых образов, а отсутствие погоды не ломает выдачу.
"""

from __future__ import annotations

import asyncio
import io
from datetime import UTC, date, datetime, timedelta

import httpx
import pytest
from PIL import Image
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.api.deps import (
    get_daily_render_enqueuer,
    get_look_tryon_enqueuer,
    get_weather_provider,
)
from app.core.config import get_settings
from app.core.security import create_access_token
from app.main import app
from app.models.enums import LookSlot, WardrobeSourceType
from app.models.look import Look
from app.models.look_item import LookItem
from app.models.user import User
from app.models.wardrobe_item import WardrobeItem
from app.services import analytics, daily_look_service, geo, model_presets, tryon_model
from app.services.storage import MemoryStorageProvider
from app.services.weather import WeatherSnapshot


def _auth(user_id: int) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_access_token(user_id)}"}


def _jpeg() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (60, 60), (200, 180, 160)).save(buf, format="JPEG")
    return buf.getvalue()


@pytest.fixture
def enable_wardrobe(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_settings(), "wardrobe_enabled", True)


class _Weather:
    """Погода как аргумент теста, а не как «что сегодня на улице»."""

    def __init__(self, snap: WeatherSnapshot | None, fail: bool = False) -> None:
        self.snap = snap
        self.fail = fail

    async def fetch(self, *, lat: float, lon: float) -> WeatherSnapshot:
        if self.fail:
            raise RuntimeError("провайдер лёг")
        assert self.snap is not None
        return self.snap


HOT = WeatherSnapshot(
    temp_c=30.0,
    feels_like_c=30.0,
    wind_ms=1.0,
    condition="clear",
    window_min_feels_c=22.0,
    window_max_feels_c=31.0,
    window_swing_c=9.0,
    window_hours=8,
)


COLD = WeatherSnapshot(
    temp_c=2.0,
    feels_like_c=-1.0,
    wind_ms=5.0,
    condition="clouds",
    window_min_feels_c=-3.0,
    window_max_feels_c=2.0,
    window_swing_c=5.0,
    window_hours=8,
)


@pytest.fixture
def hot_weather() -> None:
    app.dependency_overrides[get_weather_provider] = lambda: _Weather(HOT)


def _today(city: str = "Казань") -> date:
    """«Сегодня» образа дня — местная дата города (волна 0 SWAP 2.0, §3.3), город по умолчанию тот
    же, что у `_user`."""
    return geo.local_day(city, datetime.now(UTC))


async def _user(sm: async_sessionmaker, phone: str, city: str = "Казань") -> int:
    async with sm() as s, s.begin():
        u = User(phone=phone, district="Вахитовский", city=city)
        s.add(u)
        await s.flush()
        return u.id


async def _add(api: httpx.AsyncClient, uid: int, group: str, warmth: str | None = None) -> int:
    data = {"group_key": group}
    if warmth is not None:
        data["warmth"] = warmth
    r = await api.post(
        "/wardrobe/items",
        headers=_auth(uid),
        files={"photo": ("x.jpg", _jpeg(), "image/jpeg")},
        data=data,
    )
    assert r.status_code == 201, r.text
    return r.json()["id"]


async def test_empty_wardrobe_names_the_missing_groups(
    api: httpx.AsyncClient, sm: async_sessionmaker, enable_wardrobe: None
) -> None:
    """Пустой слейт — штатный ответ, а не ошибка. Клиенту нужно, чего именно не хватает: «добавь
    низ» приглашает, «шкаф слишком пуст» отталкивает (ресёрч по холодному старту)."""
    uid = await _user(sm, "+79995550001")
    r = await api.get("/wardrobe/daily", headers=_auth(uid))
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["looks"] == []
    assert body["missing_groups"] == ["TOPS", "BOTTOMS"]


async def test_half_a_wardrobe_names_the_other_half(
    api: httpx.AsyncClient, sm: async_sessionmaker, enable_wardrobe: None
) -> None:
    uid = await _user(sm, "+79995550002")
    await _add(api, uid, "TOPS")
    body = (await api.get("/wardrobe/daily", headers=_auth(uid))).json()
    assert body["looks"] == []
    assert body["missing_groups"] == ["BOTTOMS"]


async def test_a_top_and_a_bottom_make_a_slate(
    api: httpx.AsyncClient, sm: async_sessionmaker, enable_wardrobe: None
) -> None:
    uid = await _user(sm, "+79995550003")
    await _add(api, uid, "TOPS")
    # Второй верх — порог разнообразия (MIN_VARIETY): из шкафа должно собираться минимум
    # два разных образа, иначе «образ дня» превращается в единственный возможный комплект.
    await _add(api, uid, "TOPS")
    await _add(api, uid, "BOTTOMS")
    body = (await api.get("/wardrobe/daily", headers=_auth(uid))).json()
    assert body["missing_groups"] == []
    assert len(body["looks"]) >= 1
    slots = {i["slot"] for i in body["looks"][0]["items"]}
    assert {"TOP", "BOTTOM"} <= slots


async def test_a_given_away_garment_never_enters_the_slate(
    api: httpx.AsyncClient, sm: async_sessionmaker, enable_wardrobe: None
) -> None:
    """D-142: образ дня собирался из ВСЕГО шкафа без единого фильтра по состоянию публикации —
    человека могли одеть в вещь, которую он уже отдал, или в зарезервированную под чужую сделку.
    За отрисовку такого комплекта мы ещё и платим внешнему сервису."""
    from app.models.category import Category
    from app.models.enums import ItemStatus
    from app.models.item import Item
    from app.models.wardrobe_item import WardrobeItem

    uid = await _user(sm, "+79995550031")
    top_a = await _add(api, uid, "TOPS")
    await _add(api, uid, "TOPS")
    await _add(api, uid, "BOTTOMS")

    before = (await api.get("/wardrobe/daily", headers=_auth(uid))).json()
    assert before["missing_groups"] == []

    # Первый верх уехал получателю: строка в шкафу осталась, вещи у человека — нет.
    async with sm() as s, s.begin():
        cat = Category(key="TOPS_GONE", name="Верх", base_price_points=6, group_key="TOPS")
        s.add(cat)
        await s.flush()
        it = Item(
            owner_id=uid,
            category_id=cat.id,
            photos=["items/x.jpg"],
            title="Свитер",
            status=ItemStatus.HANDED_OVER,
            district="Хамовники",
        )
        s.add(it)
        await s.flush()
        wi = await s.get(WardrobeItem, top_a)
        assert wi is not None
        wi.published_item_id = it.id

    # Слейт на день уже посчитан и заморожен — спрашиваем состав напрямую.
    from app.services import daily_look_service

    async with sm() as s:
        items = await daily_look_service.wardrobe_service.wearable_items(
            s,
            user_id=uid,
            rows=await daily_look_service.wardrobe_service.list_items(s, user_id=uid),
        )
    assert top_a not in [i.id for i in items], "отданная вещь осталась носибельной"


async def test_a_received_garment_stays_wearable(
    api: httpx.AsyncClient, sm: async_sessionmaker, enable_wardrobe: None
) -> None:
    """HANDED_OVER значит противоположное для двух сторон сделки. Первая правка фильтра выкидывала
    из образа дня вещь, которую человек ПОЛУЧИЛ через приложение: она у него на руках, снимок
    лежит в его шкафу, а образ дня делал вид, что вещи нет."""
    from app.models.category import Category
    from app.models.deal import Deal
    from app.models.enums import DealStatus, ItemStatus, WardrobeSourceType
    from app.models.item import Item
    from app.models.wardrobe_item import WardrobeItem
    from app.services import wardrobe_service

    me = await _user(sm, "+79995550032")
    owner = await _user(sm, "+79995550033")
    async with sm() as s, s.begin():
        cat = Category(key="TOPS_GOT", name="Верх", base_price_points=6, group_key="TOPS")
        s.add(cat)
        await s.flush()
        it = Item(
            owner_id=owner,
            category_id=cat.id,
            photos=["items/y.jpg"],
            title="Свитер",
            status=ItemStatus.HANDED_OVER,
            district="Хамовники",
        )
        s.add(it)
        await s.flush()
        s.add(Deal(item_id=it.id, giver_id=owner, receiver_id=me, status=DealStatus.COMPLETED))
        mine = WardrobeItem(
            user_id=me,
            source_type=WardrobeSourceType.FEED_ITEM,
            item_id=it.id,
            original_photo_key="wardrobe/got.jpg",
            group_key="TOPS",
            title="Свитер",
        )
        s.add(mine)
        await s.flush()
        mine_id = mine.id

    async with sm() as s:
        items = await wardrobe_service.wearable_items(
            s, user_id=me, rows=await wardrobe_service.list_items(s, user_id=me)
        )
    assert mine_id in [i.id for i in items], "полученную вещь выкинули из образа дня"

    # Контроль: тот же снимок у ПОСТОРОННЕГО — вещь ушла не ему, носить нечего.
    stranger = await _user(sm, "+79995550034")
    async with sm() as s, s.begin():
        s.add(
            WardrobeItem(
                user_id=stranger,
                source_type=WardrobeSourceType.FEED_ITEM,
                item_id=it.id,
                original_photo_key="wardrobe/got2.jpg",
                group_key="TOPS",
                title="Свитер",
            )
        )
    async with sm() as s:
        theirs = await wardrobe_service.wearable_items(
            s, user_id=stranger, rows=await wardrobe_service.list_items(s, user_id=stranger)
        )
    assert theirs == []


async def test_the_slate_does_not_change_during_the_day(
    api: httpx.AsyncClient, sm: async_sessionmaker, enable_wardrobe: None
) -> None:
    """Человек открыл утром, вернулся в обед — комплект тот же. Пересчёт на каждый запрос выдавал
    бы новую тасовку и читался бы как поломка, а не как разнообразие."""
    uid = await _user(sm, "+79995550004")
    for g in ("TOPS", "TOPS", "BOTTOMS", "BOTTOMS"):
        await _add(api, uid, g)
    first = (await api.get("/wardrobe/daily", headers=_auth(uid))).json()["looks"]
    second = (await api.get("/wardrobe/daily", headers=_auth(uid))).json()["looks"]
    assert [lk["id"] for lk in first] == [lk["id"] for lk in second]
    assert first != []


async def test_daily_looks_stay_out_of_the_lookbook(
    api: httpx.AsyncClient, sm: async_sessionmaker, enable_wardrobe: None
) -> None:
    """Человек их не собирал. Видеть в своей коллекции тридцать вчерашних подсказок он не должен."""
    uid = await _user(sm, "+79995550005")
    await _add(api, uid, "TOPS")
    # Второй верх — порог разнообразия (MIN_VARIETY): из шкафа должно собираться минимум
    # два разных образа, иначе «образ дня» превращается в единственный возможный комплект.
    await _add(api, uid, "TOPS")
    await _add(api, uid, "BOTTOMS")
    assert (await api.get("/wardrobe/daily", headers=_auth(uid))).json()["looks"] != []
    assert (await api.get("/wardrobe/looks", headers=_auth(uid))).json() == []


async def test_daily_looks_do_not_eat_the_saved_looks_cap(
    api: httpx.AsyncClient,
    sm: async_sessionmaker,
    enable_wardrobe: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Владелец выбрал писать образы дня в ту же таблицу (2026-08-25) вопреки рекомендации гейтов.
    Цена решения — вот это разделение: без него ежедневные подсказки забили бы кап в 20 образов за
    три недели и вытеснили бы то, что человек собрал сам."""
    monkeypatch.setattr(get_settings(), "wardrobe_max_looks", 2)
    uid = await _user(sm, "+79995550006")
    await _add(api, uid, "TOPS")
    # Второй верх — порог разнообразия (MIN_VARIETY): из шкафа должно собираться минимум
    # два разных образа, иначе «образ дня» превращается в единственный возможный комплект.
    await _add(api, uid, "TOPS")
    await _add(api, uid, "BOTTOMS")
    assert (await api.get("/wardrobe/daily", headers=_auth(uid))).json()["looks"] != []

    for _ in range(2):
        r = await api.post("/wardrobe/looks", headers=_auth(uid), json={"title": "мой"})
        assert r.status_code == 201, r.text
    r = await api.post("/wardrobe/looks", headers=_auth(uid), json={"title": "третий"})
    assert r.status_code == 422  # кап дошёл ровно на третьем СОХРАНЁННОМ, а не раньше


async def test_no_coat_offered_in_the_heat(
    api: httpx.AsyncClient, sm: async_sessionmaker, enable_wardrobe: None, hot_weather: None
) -> None:
    """§5 п.1 сквозь весь стек: от снимка погоды до JSON. Кардиган при +30 убивает доверие ко всей
    механике разом, поэтому здесь отсев, а не понижение в выдаче."""
    uid = await _user(sm, "+79995550007")
    await _add(api, uid, "TOPS")
    # Второй верх — порог разнообразия (MIN_VARIETY): из шкафа должно собираться минимум
    # два разных образа, иначе «образ дня» превращается в единственный возможный комплект.
    await _add(api, uid, "TOPS")
    await _add(api, uid, "BOTTOMS")
    await _add(api, uid, "OUTERWEAR")
    body = (await api.get("/wardrobe/daily", headers=_auth(uid))).json()
    assert body["weather"]["temp_c"] == 30.0
    assert body["looks"] != []
    for lk in body["looks"]:
        assert all(i["slot"] != "OUTERWEAR" for i in lk["items"])


async def test_a_dead_weather_provider_does_not_break_the_slate(
    api: httpx.AsyncClient, sm: async_sessionmaker, enable_wardrobe: None
) -> None:
    """Погода — украшение, а не условие работы. Провайдер лёг — подбор идёт без отсева."""
    app.dependency_overrides[get_weather_provider] = lambda: _Weather(None, fail=True)
    uid = await _user(sm, "+79995550008")
    await _add(api, uid, "TOPS")
    # Второй верх — порог разнообразия (MIN_VARIETY): из шкафа должно собираться минимум
    # два разных образа, иначе «образ дня» превращается в единственный возможный комплект.
    await _add(api, uid, "TOPS")
    await _add(api, uid, "BOTTOMS")
    r = await api.get("/wardrobe/daily", headers=_auth(uid))
    assert r.status_code == 200
    body = r.json()
    assert body["weather"] is None
    assert body["looks"] != []


async def test_the_slate_is_private(
    api: httpx.AsyncClient, sm: async_sessionmaker, enable_wardrobe: None
) -> None:
    """Чужие вещи в мой образ дня попасть не могут — подбор идёт по МОЕМУ шкафу."""
    mine = await _user(sm, "+79995550009")
    other = await _user(sm, "+79995550010")
    await _add(api, other, "TOPS")
    await _add(api, other, "BOTTOMS")
    body = (await api.get("/wardrobe/daily", headers=_auth(mine))).json()
    assert body["looks"] == []


async def test_an_off_weather_look_carries_its_flag_and_band(
    api: httpx.AsyncClient, sm: async_sessionmaker, enable_wardrobe: None
) -> None:
    """B-77 этап 2 сквозь весь стек: шкаф из одних платьев в мороз → ослабленный проход. Флаг
    обязан доехать до строки И до JSON — бадж пересчитывается по текущей погоде и у такого
    образа может честно молчать, тогда подпись держится только на флаге (BA FR-3.2). Полоса
    уместности приходит ТОЛЬКО здесь (FR-4.1) и у платья ограничена снизу."""
    app.dependency_overrides[get_weather_provider] = lambda: _Weather(COLD)
    uid = await _user(sm, "+79995550901")
    # Три платья, не два: порог разнообразия считается генератором, а из двух платьев он собирает
    # ровно один образ (ротация курсора), и слейт честно отвечает variety_short.
    await _add(api, uid, "DRESSES")
    await _add(api, uid, "DRESSES")
    await _add(api, uid, "DRESSES")
    body = (await api.get("/wardrobe/daily", headers=_auth(uid))).json()
    assert body["looks"] != []
    lk = body["looks"][0]
    assert lk["off_weather"] is True
    band = lk["comfort_band"]
    assert band is not None
    assert band["min_c"] is not None and band["max_c"] is None  # платью холодно СНИЗУ
    async with sm() as s:  # daily_look_service записал флаг в строку, а не только в ответ
        row = await s.get(Look, lk["id"])
        assert row is not None and row.off_weather is True


async def test_a_weather_fit_look_has_no_flag_and_no_band(
    api: httpx.AsyncClient, sm: async_sessionmaker, enable_wardrobe: None
) -> None:
    """Обратная половина FR-4.1: у образа, собранного ПО погоде, ни флага, ни полосы — подпись
    на каждой карточке была бы шумом, владелец её уже отклонил."""
    uid = await _user(sm, "+79995550902")
    await _add(api, uid, "TOPS")
    await _add(api, uid, "TOPS")
    await _add(api, uid, "BOTTOMS")
    body = (await api.get("/wardrobe/daily", headers=_auth(uid))).json()
    assert body["looks"] != []
    lk = body["looks"][0]
    assert lk["off_weather"] is False
    assert lk["comfort_band"] is None


class _Renders:
    """Считает поставленные отрисовки — это прямая строка расхода, и её надо мерить, а не верить."""

    def __init__(self) -> None:
        self.jobs: list[tuple[int, int, str, int, str]] = []

    async def __call__(
        self, user_id: int, look_id: int, model_key: str, plan: list[dict[str, object]], mode: str
    ) -> None:
        self.jobs.append((user_id, look_id, model_key, len(plan), mode))


@pytest.fixture
def renders(api: httpx.AsyncClient) -> _Renders:
    """Счётчик вместо общей заглушки из `conftest`. Зависимость от `api` не декоративная: она
    задаёт порядок — сначала общая заглушка, потом эта, а не наоборот."""
    r = _Renders()
    app.dependency_overrides[get_daily_render_enqueuer] = lambda: r
    return r


async def test_a_stock_figure_is_rendered_without_transborder_consent(
    api: httpx.AsyncClient, sm: async_sessionmaker, enable_wardrobe: None, renders: _Renders
) -> None:
    """D-122: на СТОКОВОЙ фигуре образ дня рисуется и без согласия на трансграничную передачу.

    За границу в этом случае уезжает наша собственная картинка из публичного бакета, а не
    изображение человека, — согласие ему давать не за что.

    Прежнее правило гейтило согласием любой рендер, и било оно ровно по тем, у кого своего фото и
    нет: галочку на входе не поставил, фигуру не выбирал, рисуем мы его на средней — а картинку,
    ради которой в гардероб и заходят, он всё равно не видел.

    Здесь фигура НЕ выбрана вовсе — самый частый случай, и эффективная фигура берётся дефолтная
    (`resolve_or_default` → M). Проверяем заодно, что рендер уходит именно на неё, а не на
    случайный ключ."""
    uid = await _user(sm, "+79995551001")
    await _add(api, uid, "TOPS")
    # Второй верх — порог разнообразия (MIN_VARIETY): из шкафа должно собираться минимум
    # два разных образа, иначе «образ дня» превращается в единственный возможный комплект.
    await _add(api, uid, "TOPS")
    await _add(api, uid, "BOTTOMS")
    body = (await api.get("/wardrobe/daily", headers=_auth(uid))).json()
    assert body["looks"] != []
    assert renders.jobs, "стоковую фигуру не отрисовали, хотя согласия она не требует"
    assert all(j[2] == model_presets.key_of(tryon_model.DEFAULT_PRESET_ID) for j in renders.jobs)
    assert body["looks"][0]["tryon_pending"] is True, "карточке не сказали, что кадр едет"


async def test_renders_are_queued_once_per_day_not_once_per_open(
    api: httpx.AsyncClient, sm: async_sessionmaker, enable_wardrobe: None, renders: _Renders
) -> None:
    """Самая дорогая ошибка этой фичи: поставить отрисовку на КАЖДОЕ открытие экрана. Человек,
    заглянувший в гардероб пять раз за утро, оплатил бы пятнадцать рендеров вместо трёх.

    Слейт создаётся раз в сутки, поэтому расход ограничен сутками по построению — отдельного
    счётчика не нужно, и его отсутствие проверяется здесь.
    """
    uid = await _user(sm, "+79995551002")
    async with sm() as s, s.begin():
        u = await s.get(User, uid)
        assert u is not None
        u.tryon_model_key = "models/m.jpg"
        u.trans_border_consent = True  # предусловие рендера, см. тест про Цель 4
    await _add(api, uid, "TOPS")
    # Второй верх — порог разнообразия (MIN_VARIETY): из шкафа должно собираться минимум
    # два разных образа, иначе «образ дня» превращается в единственный возможный комплект.
    await _add(api, uid, "TOPS")
    await _add(api, uid, "BOTTOMS")

    body = (await api.get("/wardrobe/daily", headers=_auth(uid))).json()
    first = len(renders.jobs)
    assert first == len(body["looks"]) >= 1

    for _ in range(4):
        await api.get("/wardrobe/daily", headers=_auth(uid))
    assert len(renders.jobs) == first, "отрисовка ушла повторно — платим за каждое открытие"


async def test_a_preset_renders_in_the_cheap_mode(
    api: httpx.AsyncClient, sm: async_sessionmaker, enable_wardrobe: None, renders: _Renders
) -> None:
    """Готовая фигура — иллюстрация: дешёвый режим. Своё фото — дорогой. Разница вдвое по кредитам,
    и перепутать их значит тихо платить лишнее (или тихо ухудшить то, на что человек смотрит)."""
    s = get_settings()
    uid = await _user(sm, "+79995551003")
    async with sm() as ses, ses.begin():
        u = await ses.get(User, uid)
        assert u is not None
        u.tryon_model_key = "models/l.jpg"
        u.trans_border_consent = True
    await _add(api, uid, "TOPS")
    # Второй верх — порог разнообразия (MIN_VARIETY): из шкафа должно собираться минимум
    # два разных образа, иначе «образ дня» превращается в единственный возможный комплект.
    await _add(api, uid, "TOPS")
    await _add(api, uid, "BOTTOMS")
    await api.get("/wardrobe/daily", headers=_auth(uid))
    assert renders.jobs
    assert all(j[2] == "models/l.jpg" for j in renders.jobs)
    assert all(j[4] == s.tryon_generation_mode_preset for j in renders.jobs)


async def test_an_own_photo_renders_in_the_expensive_mode(
    api: httpx.AsyncClient, sm: async_sessionmaker, enable_wardrobe: None, renders: _Renders
) -> None:
    s = get_settings()
    uid = await _user(sm, "+79995551004")
    async with sm() as ses, ses.begin():
        u = await ses.get(User, uid)
        assert u is not None
        u.tryon_model_key = "tryon-model/mine.jpg"
        u.trans_border_consent = True
    await _add(api, uid, "TOPS")
    # Второй верх — порог разнообразия (MIN_VARIETY): из шкафа должно собираться минимум
    # два разных образа, иначе «образ дня» превращается в единственный возможный комплект.
    await _add(api, uid, "TOPS")
    await _add(api, uid, "BOTTOMS")
    await api.get("/wardrobe/daily", headers=_auth(uid))
    assert renders.jobs
    assert all(j[4] == s.tryon_generation_mode for j in renders.jobs)


async def test_old_slates_take_their_rendered_frames_with_them(
    api: httpx.AsyncClient,
    sm: async_sessionmaker,
    enable_wardrobe: None,
    mem_storage: MemoryStorageProvider,
) -> None:
    """Уборка старых слейтов обязана уносить и картинки.

    Строки удалялись, а отрисованные кадры оставались в хранилище навсегда: три штуки в день на
    человека, и заметить это было бы некому — счёт за хранение растёт молча. Ручное удаление
    образа так не делает, и расхождение здесь было чистым недосмотром.
    """
    uid = await _user(sm, "+79995551005")
    await _add(api, uid, "TOPS")
    # Второй верх — порог разнообразия (MIN_VARIETY): из шкафа должно собираться минимум
    # два разных образа, иначе «образ дня» превращается в единственный возможный комплект.
    await _add(api, uid, "TOPS")
    await _add(api, uid, "BOTTOMS")

    # Слейт позавчерашней давности с «отрисованным» кадром.
    stale_key = "tryon/old-frame.jpg"
    await mem_storage.put(stale_key, b"frame", "image/jpeg")
    async with sm() as s, s.begin():
        lk = Look(
            user_id=uid,
            # Местная дата города человека, а НЕ date.today() и не UTC: с волны 0 SWAP 2.0 подбор
            # живёт по ней (§3.3), а с полуночи до трёх ночи МСК UTC отстаёт на сутки.
            daily_on=_today() - timedelta(days=daily_look_service.LOOKBACK_DAYS + 1),
            kind="daily",
            tryon_result_key=stale_key,
        )
        s.add(lk)

    await api.get("/wardrobe/daily", headers=_auth(uid))
    assert stale_key not in mem_storage.store, "кадр старого слейта осиротел в хранилище"


async def test_an_own_photo_without_consent_is_not_sent_abroad(
    api: httpx.AsyncClient, sm: async_sessionmaker, enable_wardrobe: None, renders: _Renders
) -> None:
    """152-ФЗ, Цель 4: СВОЁ фото без согласия за границу не едет (D-122).

    Пара к соседнему тесту про сток, и разность между ними — вся суть правила: там наружу уходит
    наша картинка, здесь — снимок человека в полный рост, на котором он узнаваем целиком.

    Отличие от ручной примерки в том, что здесь отказывать некому: рендер асинхронный, 403
    вернуть не в чем, и без гарда фото уехало бы МОЛЧА. Слейт при этом отдаётся как обычно —
    просто без картинок на теле.
    """
    uid = await _user(sm, "+79995551006")
    async with sm() as s, s.begin():
        u = await s.get(User, uid)
        assert u is not None
        u.tryon_model_key = "tryon-model/mine.jpg"
        u.trans_border_consent = False
    await _add(api, uid, "TOPS")
    # Второй верх — порог разнообразия (MIN_VARIETY): из шкафа должно собираться минимум
    # два разных образа, иначе «образ дня» превращается в единственный возможный комплект.
    await _add(api, uid, "TOPS")
    await _add(api, uid, "BOTTOMS")

    body = (await api.get("/wardrobe/daily", headers=_auth(uid))).json()
    assert body["looks"] != [], "слейт обязан отдаваться и без согласия"
    assert renders.jobs == [], "своё фото уехало за границу без согласия"
    assert body["looks"][0]["tryon_pending"] is False, "карточка ждёт кадра, которого не будет"


async def test_picking_a_model_after_the_slate_exists_still_renders(
    api: httpx.AsyncClient, sm: async_sessionmaker, enable_wardrobe: None, renders: _Renders
) -> None:
    """Отрисовка обязана уметь стартовать НЕ на том открытии гардероба, что создало слейт.

    Привязка к признаку «слейт только что создан» это ломала: на втором запросе `created` уже
    False, рендер не ставился, и человек до завтра смотрел на пустые карточки. Маркер на образ
    снимает зависимость от порядка.

    Порядок здесь взят самый неприятный из живых: человек загрузил СВОЁ фото, но галочку про
    трансграничную передачу на входе не поставил (D-122 — единственный оставшийся случай, когда
    рендер не идёт), увидел плоскую раскладку, дал согласие — и оно обязано сработать на том же
    сегодняшнем слейте, а не на завтрашнем.
    """
    uid = await _user(sm, "+79995551007")
    async with sm() as s, s.begin():
        u = await s.get(User, uid)
        assert u is not None
        u.tryon_model_key = "tryon-model/mine.jpg"
        u.trans_border_consent = False
    await _add(api, uid, "TOPS")
    # Второй верх — порог разнообразия (MIN_VARIETY): из шкафа должно собираться минимум
    # два разных образа, иначе «образ дня» превращается в единственный возможный комплект.
    await _add(api, uid, "TOPS")
    await _add(api, uid, "BOTTOMS")

    # 1. Открыла гардероб — слейт есть, но своё фото без согласия наружу не едет.
    assert (await api.get("/wardrobe/daily", headers=_auth(uid))).json()["looks"] != []
    assert renders.jobs == []

    # 2. Дала согласие — и вот теперь рендер обязан пойти по УЖЕ существующему слейту.
    await _consent(sm, uid)
    assert (await api.get("/wardrobe/daily", headers=_auth(uid))).json()["looks"] != []
    assert renders.jobs, "согласие, данное после создания слейта, не запустило отрисовку"
    assert all(j[2] == "tryon-model/mine.jpg" for j in renders.jobs)

    # 3. И по-прежнему один раз, а не на каждое открытие.
    before = len(renders.jobs)
    for _ in range(3):
        await api.get("/wardrobe/daily", headers=_auth(uid))
    assert len(renders.jobs) == before


async def test_a_sweater_and_a_tank_top_are_told_apart_end_to_end(
    api: httpx.AsyncClient, sm: async_sessionmaker, enable_wardrobe: None, hot_weather: None
) -> None:
    """D-118 сквозь весь стек — вопрос владельца 2026-08-25 в виде теста.

    Обе вещи в группе `TOPS`, и до появления оси утепления они были для системы одной строкой:
    при +30 генератор с равной охотой предлагал шерстяной свитер. Теперь свитер не проходит отсев,
    а майка идёт в образ — при том, что обе по-прежнему `TOPS`.
    """
    uid = await _user(sm, "+79995550031")
    sweater = await _add(api, uid, "TOPS", "WARM")
    tank = await _add(api, uid, "TOPS", "LIGHT")
    await _add(api, uid, "BOTTOMS", "LIGHT")

    body = (await api.get("/wardrobe/daily", headers=_auth(uid))).json()
    assert body["weather"]["temp_c"] == 30.0
    assert body["looks"] != []
    shown = {i["item"]["id"] for lk in body["looks"] for i in lk["items"]}
    assert sweater not in shown, "свитер предложен при +30"
    assert tank in shown
    # Утепление доезжает до клиента в самой вещи — по нему рисуется бирка и правится ошибка.
    warmths = {i["item"]["id"]: i["item"]["warmth"] for lk in body["looks"] for i in lk["items"]}
    assert warmths[tank] == "LIGHT"


async def test_an_item_added_without_warmth_still_works(
    api: httpx.AsyncClient, sm: async_sessionmaker, enable_wardrobe: None, hot_weather: None
) -> None:
    """Условие выката: клиент старой версии (и любой, у кого распознавание промолчало) шлёт вещь
    без утепления. Она обязана заводиться и попадать в образы, считаясь по кривой своей группы."""
    uid = await _user(sm, "+79995550032")
    await _add(api, uid, "TOPS")
    # Второй верх — порог разнообразия (MIN_VARIETY): из шкафа должно собираться минимум
    # два разных образа, иначе «образ дня» превращается в единственный возможный комплект.
    await _add(api, uid, "TOPS")
    await _add(api, uid, "BOTTOMS")
    body = (await api.get("/wardrobe/daily", headers=_auth(uid))).json()
    assert body["looks"] != []
    items = [i["item"] for lk in body["looks"] for i in lk["items"]]
    assert all(i["warmth"] is None for i in items)


async def test_a_bogus_warmth_is_rejected_at_the_border(
    api: httpx.AsyncClient, sm: async_sessionmaker, enable_wardrobe: None
) -> None:
    """Мусор не должен доехать до колонки: неверное утепление уводит подбор молча, и отличить его
    потом от честного «не распознали» будет нечем."""
    uid = await _user(sm, "+79995550033")
    r = await api.post(
        "/wardrobe/items",
        headers=_auth(uid),
        files={"photo": ("x.jpg", _jpeg(), "image/jpeg")},
        data={"group_key": "TOPS", "warmth": "ОЧЕНЬ ТЁПЛАЯ"},
    )
    assert r.status_code == 422


async def test_slate_renders_run_one_at_a_time_per_user() -> None:
    """Инцидент 2026-08-25: лента ставила все свои образы на отрисовку разом, ARQ гнал их
    параллельно, и все они попадали в ОДНУ внешнюю очередь fashn. Замер той ночи: один и тот же
    кадр, та же вещь, тот же режим — 22,1с в одиночку против больше 60с втроём. Третья цепочка не
    уложилась в бюджет, была брошена в статусе `processing`, и провайдер всё равно списал за неё
    кредит. Заплатили за результат, который выкинули.

    Здесь заперто ровно это: пока чья-то цепочка идёт, вторая НЕ начинает работу, а возвращается
    в очередь с отсрочкой. Ждать в занятом слоте воркера нельзя — он держит всю очередь.
    """
    from redis.asyncio import Redis

    from app.core.config import get_settings
    from app.workers.look_tryon import _SLATE_LOCK, run_daily_look_render

    redis = Redis.from_url(get_settings().redis_url, decode_responses=True)
    uid = 990001
    lock = _SLATE_LOCK.format(user_id=uid)
    await redis.delete(lock)

    requeued: list[tuple[object, ...]] = []

    class _Arq(Redis):  # type: ignore[misc]
        async def enqueue_job(self, *args: object, **kw: object) -> None:
            requeued.append((args, kw))

    arq = _Arq.from_url(get_settings().redis_url, decode_responses=True)
    started: list[int] = []

    async def _never_runs(*_a: object, **_k: object) -> None:
        started.append(1)

    import app.workers.look_tryon as mod

    original = mod.process_look_tryon
    mod.process_look_tryon = _never_runs  # type: ignore[assignment]
    try:
        # Чужая цепочка уже идёт.
        await arq.set(lock, "77", nx=True, ex=900)
        await run_daily_look_render(
            {"redis": arq, "storage": None}, uid, 42, "models/m.jpg", [], "fast"
        )
        assert started == [], "вторая цепочка стартовала поверх идущей"
        assert len(requeued) == 1, "вторую цепочку не вернули в очередь"
        args, kw = requeued[0]
        assert args[0] == "run_daily_look_render" and args[2] == 42
        assert args[6] == 1, "счётчик попыток не растёт — можно уйти в вечный круг"
        assert "_defer_by" in kw, "возврат без отсрочки = busy-loop по очереди"

        # Очередь освободилась — работа идёт, и лок снимается за собой.
        await arq.delete(lock)
        await run_daily_look_render(
            {"redis": arq, "storage": None}, uid, 42, "models/m.jpg", [], "fast"
        )
        assert started == [1], "цепочка не пошла на свободной очереди"
        assert await arq.get(lock) is None, "лок не снят — следующий образ не отрисуется никогда"
    finally:
        mod.process_look_tryon = original  # type: ignore[assignment]
        await redis.delete(lock)
        await redis.aclose()
        await arq.aclose()


async def test_slate_render_gives_up_instead_of_requeueing_forever() -> None:
    """Верхняя граница обязана быть: без неё занятый лок (например, оставшийся от жёстко убитого
    воркера до истечения TTL) гонял бы задачу по кругу до конца суток."""
    from redis.asyncio import Redis

    from app.core.config import get_settings
    from app.workers.look_tryon import _SLATE_LOCK, _SLATE_MAX_ATTEMPTS, run_daily_look_render

    uid = 990002
    lock = _SLATE_LOCK.format(user_id=uid)
    requeued: list[object] = []

    class _Arq(Redis):  # type: ignore[misc]
        async def enqueue_job(self, *args: object, **kw: object) -> None:
            requeued.append(args)

    arq = _Arq.from_url(get_settings().redis_url, decode_responses=True)
    try:
        await arq.set(lock, "77", nx=True, ex=900)
        await run_daily_look_render(
            {"redis": arq, "storage": None},
            uid,
            42,
            "models/m.jpg",
            [],
            "fast",
            _SLATE_MAX_ATTEMPTS,
        )
        assert requeued == [], "исчерпав попытки, задача всё равно вернулась в очередь"
    finally:
        await arq.delete(lock)
        await arq.aclose()


async def test_a_wardrobe_with_a_single_possible_outfit_gets_no_daily_look(
    api: httpx.AsyncClient, sm: async_sessionmaker, enable_wardrobe: None
) -> None:
    """Порог разнообразия (owner 2026-08-26): один верх и один низ дают РОВНО один комплект, и
    показывать его как «образ дня» — значит выдавать единственное имеющееся за подбор. Такому шкафу
    честнее сказать, чего не хватает, чем изображать выбор.

    Скелет при этом набран: `missing_groups` пуст. То есть пустой слейт здесь означает не «добавь
    низ», а «добавь разнообразия» — и клиент обязан различать эти два случая."""
    uid = await _user(sm, "+79995559001")
    await _add(api, uid, "TOPS")
    await _add(api, uid, "BOTTOMS")

    body = (await api.get("/wardrobe/daily", headers=_auth(uid))).json()
    assert body["looks"] == []
    assert body["missing_groups"] == []

    # Второй верх поднимает разнообразие до двух комплектов — образ дня включается.
    await _add(api, uid, "TOPS")
    assert (await api.get("/wardrobe/daily", headers=_auth(uid))).json()["looks"] != []


async def test_the_badge_is_recomputed_on_every_open(
    api: httpx.AsyncClient, sm: async_sessionmaker, enable_wardrobe: None
) -> None:
    """Смысл баджа (owner 2026-08-26): образ подобран ОДИН РАЗ за сутки, а бадж пересчитывается на
    каждом открытии. Первый вход в тепле даёт «сейчас норм»; вернулся, когда похолодало — тот же
    образ, но бадж уже предупреждает."""
    uid = await _user(sm, "+79995559002")
    await _add(api, uid, "TOPS", "LIGHT")
    await _add(api, uid, "TOPS", "LIGHT")
    await _add(api, uid, "BOTTOMS", "LIGHT")

    app.dependency_overrides[get_weather_provider] = lambda: _Weather(HOT)
    warm = (await api.get("/wardrobe/daily", headers=_auth(uid))).json()
    assert warm["looks"], warm
    assert warm["looks"][0]["weather_badge"]["tone"] == "ok"
    look_id = warm["looks"][0]["id"]

    # Снимок погоды кэшируется на час (weather_cache_ttl_sec) — и это правильно: провайдер платный,
    # а погода за минуту не меняется. Но в тесте «прошло полдня» надо изобразить явно, иначе второй
    # запрос прочитает утренний снимок из кэша и проверять будет нечего.
    from redis.asyncio import Redis

    r = Redis.from_url(get_settings().redis_url, decode_responses=True)
    for key in await r.keys("weather:*"):
        await r.delete(key)
    await r.aclose()

    app.dependency_overrides[get_weather_provider] = lambda: _Weather(COLD)
    cold = (await api.get("/wardrobe/daily", headers=_auth(uid))).json()
    # Образ ТОТ ЖЕ — пересборки не случилось, денег не потрачено.
    assert cold["looks"][0]["id"] == look_id
    assert cold["looks"][0]["weather_badge"]["tone"] == "cold"
    assert cold["looks"][0]["weather_badge"]["text"] == "будет прохладно"


async def test_a_look_is_never_repeated_and_then_stops(
    api: httpx.AsyncClient, sm: async_sessionmaker, enable_wardrobe: None
) -> None:
    """Owner 2026-08-26: «образы не должны повторяться; если два дня показали, а на третий уже
    нечего — не показываем и не генерим».

    Шкаф из двух верхов и одного низа даёт РОВНО два состава. Значит два дня подряд приходят разные
    образы, а на третий слейт пуст — и это правильный ответ, а не сбой: повтор вчерашнего выдавал бы
    старое за подсказку, да ещё и с платной отрисовкой."""
    uid = await _user(sm, "+79995559003")
    await _add(api, uid, "TOPS")
    await _add(api, uid, "TOPS")
    await _add(api, uid, "BOTTOMS")

    seen: list[frozenset[int]] = []
    for day in range(2):
        body = (await api.get("/wardrobe/daily", headers=_auth(uid))).json()
        assert body["looks"], f"день {day + 1}: слейт пуст"
        seen.append(frozenset(i["item"]["id"] for i in body["looks"][0]["items"]))
        # Следующие сутки: слейт ищется строго по дате.
        async with sm() as s, s.begin():
            await s.execute(
                text("UPDATE looks SET daily_on = daily_on - INTERVAL '1 day' WHERE user_id = :u"),
                {"u": uid},
            )

    assert seen[0] != seen[1], "второй день повторил состав первого"
    assert (await api.get("/wardrobe/daily", headers=_auth(uid))).json()["looks"] == []


async def test_no_model_still_renders_on_the_default_figure(
    api: httpx.AsyncClient, sm: async_sessionmaker, enable_wardrobe: None, renders: _Renders
) -> None:
    """Фигура не выбрана — образ дня всё равно рисуется, на средней (owner 2026-08-26). Раньше
    здесь стоял отказ, и картинки не видел ровно тот, кого она и должна привести в гардероб."""
    uid = await _user(sm, "+79995559004")
    async with sm() as s, s.begin():
        await s.execute(
            text("UPDATE users SET trans_border_consent = true WHERE id = :u"), {"u": uid}
        )
    await _add(api, uid, "TOPS")
    await _add(api, uid, "TOPS")
    await _add(api, uid, "BOTTOMS")

    r = await api.get("/wardrobe/daily", headers=_auth(uid))
    assert r.status_code == 200, r.text
    assert r.json()["looks"], "слейт пуст — нечего и рисовать"
    assert len(renders.jobs) == 1, "отрисовка не поставлена в очередь"
    assert renders.jobs[0][2] == model_presets.key_of(tryon_model.DEFAULT_PRESET_ID)


async def test_reveal_only_once_a_day_and_only_with_a_ready_frame(
    api: httpx.AsyncClient, sm: async_sessionmaker, enable_wardrobe: None
) -> None:
    """D-120: признак полноэкранного показа.

    Пока кадра нет — показывать нечего: плоская раскладка это не то, ради чего экран заказан.
    Отметку ставит клиент и только после того, как экран появился; на выдаче слейта её ставить
    нельзя, иначе единственный за сутки показ сгорал бы от простого захода в гардероб."""
    uid = await _user(sm, "+79995559006")
    await _add(api, uid, "TOPS")
    await _add(api, uid, "TOPS")
    await _add(api, uid, "BOTTOMS")

    first = (await api.get("/wardrobe/daily", headers=_auth(uid))).json()
    assert first["reveal"] is False, "кадра ещё нет — показывать нечего"
    look_id = first["looks"][0]["id"]

    async with sm() as s, s.begin():
        await s.execute(
            text("UPDATE looks SET tryon_result_key = 'tryon/ready.jpg' WHERE id = :l"),
            {"l": look_id},
        )
    assert (await api.get("/wardrobe/daily", headers=_auth(uid))).json()["reveal"] is True

    assert (await api.post("/wardrobe/daily/revealed", headers=_auth(uid))).status_code == 204
    assert (await api.get("/wardrobe/daily", headers=_auth(uid))).json()["reveal"] is False


async def test_hiding_todays_look_does_not_buy_another_one(
    api: httpx.AsyncClient, sm: async_sessionmaker, enable_wardrobe: None
) -> None:
    """D-121: «скрыть» — не «удалить» и не «нарисуй другой».

    Три вещи заперты разом, и каждая ломается по-своему:

    1. Скрытая карточка не отдаётся, но слейт помечен `hidden`. Без флага клиент сказал бы
       человеку с полным шкафом «нет ничего подходящего» сразу после его же действия.
    2. НОВЫЙ образ взамен не собирается. Отрисовка на фигуре — платный внешний вызов, и наивный
       фильтр `hidden_at IS NULL` внутри подбора превратил бы кнопку в способ гонять его без счёта.
    3. Строка ЖИВЁТ. Она же память ротации: сотри её — и отвергнутый состав вернётся как новый.
    """
    uid = await _user(sm, "+79995559021")
    await _add(api, uid, "TOPS")
    await _add(api, uid, "TOPS")
    await _add(api, uid, "BOTTOMS")

    first = (await api.get("/wardrobe/daily", headers=_auth(uid))).json()
    look_id = first["looks"][0]["id"]

    assert (
        await api.post(f"/wardrobe/looks/{look_id}/hide", headers=_auth(uid))
    ).status_code == 204

    after = (await api.get("/wardrobe/daily", headers=_auth(uid))).json()
    assert after["looks"] == [], "скрытая карточка всё ещё отдаётся"
    assert after["hidden"] is True, "клиенту нечем отличить «убрали» от «нечего показать»"

    async with sm() as s:
        rows = (
            await s.execute(
                text("SELECT id, hidden_at FROM looks WHERE user_id = :u AND daily_on IS NOT NULL"),
                {"u": uid},
            )
        ).all()
    assert len(rows) == 1, "взамен скрытого собрали новый образ — это платный рендер по кнопке"
    assert rows[0][0] == look_id and rows[0][1] is not None

    assert (
        await api.post(f"/wardrobe/looks/{look_id}/unhide", headers=_auth(uid))
    ).status_code == 204
    back = (await api.get("/wardrobe/daily", headers=_auth(uid))).json()
    assert [lk["id"] for lk in back["looks"]] == [look_id], "«Отменить» не вернул карточку"
    assert back["hidden"] is False


async def test_a_look_you_built_yourself_cannot_be_hidden(
    api: httpx.AsyncClient, sm: async_sessionmaker, enable_wardrobe: None
) -> None:
    """Скрытие — только для предложений. Свой образ удаляется насовсем, и второй способ убрать то
    же самое с глаз дал бы два похожих действия рядом и вопрос «куда оно делось»."""
    uid = await _user(sm, "+79995559022")
    mine = (await api.post("/wardrobe/looks", json={"title": "Мой"}, headers=_auth(uid))).json()

    r = await api.post(f"/wardrobe/looks/{mine['id']}/hide", headers=_auth(uid))
    assert r.status_code == 400
    assert r.json()["error"] == "not_daily"


# --- деньги на пути образа дня -------------------------------------------------------------------
# Отрисовка образа дня — это цепочка ПЛАТНЫХ вызовов fashn, заказанная не кнопкой «примерить», а
# самим фактом открытия гардероба. Ниже заперты четыре предохранителя, каждого из которых на этом
# пути не было, хотя у соседней ручной примерки все четыре стоят.

#: Слоты, за которые платят: шаг цепочки = один вызов провайдера. Сумки и аксессуары в fashn
#: не уходят вовсе (см. `look_tryon._CHAIN_ORDER`).
_WEARABLE = {"TOP", "BOTTOM", "DRESS", "OUTERWEAR", "FOOTWEAR"}


async def _consent(sm: async_sessionmaker, uid: int) -> None:
    """Согласие на трансграничную передачу — предусловие любой отрисовки (Цель 4)."""
    async with sm() as s, s.begin():
        await s.execute(
            text("UPDATE users SET trans_border_consent = true WHERE id = :u"), {"u": uid}
        )


async def _forget_render_marker(look_id: int) -> None:
    """Сделать вид, что цепочка сорвалась: маркер «отрисовка поставлена» истёк.

    С D-123 это ЕДИНСТВЕННЫЙ путь, которым образ дня может заказать вторую цепочку за сутки —
    смена фигуры сегодняшний кадр больше не трогает. Значит и упереться в дневной кап можно только
    так, и тесты про кап обязаны ходить этой дорогой, а не прежней.
    """
    from redis.asyncio import Redis

    redis = Redis.from_url(get_settings().redis_url, decode_responses=True)
    await redis.delete(f"look:daily_render:{look_id}")
    await redis.aclose()


async def _pretend_frame_arrived(sm: async_sessionmaker, uid: int, key: str) -> None:
    """Сделать вид, что воркер дошёл и кадр на месте.

    Нужен там, где проверяется поведение ПОСЛЕ прихода кадра: пока `tryon_result_key` пуст, образ
    считается ждущим отрисовки, и тест мерил бы отсутствие воркера, а не то, ради чего написан.
    """
    async with sm() as s, s.begin():
        await s.execute(
            text(
                "UPDATE looks SET tryon_result_key = :k WHERE user_id = :u AND daily_on IS NOT NULL"
            ),
            {"k": key, "u": uid},
        )


async def test_picking_the_figure_you_are_already_drawn_on_keeps_the_paid_frame(
    api: httpx.AsyncClient,
    sm: async_sessionmaker,
    enable_wardrobe: None,
    hot_weather: None,
    renders: _Renders,
    mem_storage: MemoryStorageProvider,
) -> None:
    """Первый выбор «M» у человека, который фигуру ещё не выбирал, — не смена фигуры.

    Кадр ему уже нарисован: до выбора образ дня рисуется на средней (`resolve_or_default`), и
    средняя — это ровно M. Гард «та же фигура» сравнивал СЫРОЕ поле, а поле у такого человека
    пустое, — значит самый вероятный первый выбор в ранний выход не попадал. И приглашает к нему
    сам интерфейс: подпись под лентой говорит «Образ показан на средней фигуре, выбери свою».

    Дальше по шагам ровно тот дефект, который гард и заводился закрыть: оплаченный кадр удаляется
    из хранилища, маркер снимается, следующее открытие гардероба заказывает новую цепочку платных
    вызовов — и приезжает картинка, неотличимая от стёртой.
    """
    uid = await _user(sm, "+79995559036")
    await _consent(sm, uid)
    await _add(api, uid, "TOPS")
    await _add(api, uid, "TOPS")  # порог разнообразия (MIN_VARIETY)
    await _add(api, uid, "BOTTOMS")

    body = (await api.get("/wardrobe/daily", headers=_auth(uid))).json()
    assert len(renders.jobs) == 1, "первую отрисовку не поставили — мерить нечего"
    assert renders.jobs[0][2] == model_presets.key_of(tryon_model.DEFAULT_PRESET_ID)
    look_id = body["looks"][0]["id"]
    await mem_storage.put("tryon/on-m.jpg", b"m-frame", "image/jpeg")
    await _pretend_frame_arrived(sm, uid, "tryon/on-m.jpg")

    r = await api.put(
        "/wardrobe/model",
        headers=_auth(uid),
        json={"preset_id": tryon_model.DEFAULT_PRESET_ID},
    )
    assert r.status_code == 200, r.text
    # Выбор всё равно ЗАПИСАН: до него `chosen_preset_id` пуст, и ранний выход без записи оставил
    # бы пикер без отметки на фигуре, по которой человек только что ткнул.
    assert r.json()["chosen_preset_id"] == tryon_model.DEFAULT_PRESET_ID

    assert "tryon/on-m.jpg" in mem_storage.store, "снесли кадр, который сами же и показываем"
    again = (await api.get("/wardrobe/daily", headers=_auth(uid))).json()
    assert again["looks"][0]["id"] == look_id
    assert again["looks"][0]["tryon_result_url"] is not None, "кадр пропал из выдачи"
    assert len(renders.jobs) == 1, (
        "выбор средней фигуры перезаказал кадр, идентичный уже оплаченному"
    )


async def test_changing_the_figure_leaves_todays_frame_alone(
    api: httpx.AsyncClient,
    sm: async_sessionmaker,
    enable_wardrobe: None,
    renders: _Renders,
    mem_storage: MemoryStorageProvider,
) -> None:
    """D-123: смена фигуры в течение суток не перерисовывает сегодняшний образ.

    Решение владельца 2026-08-26, дословно: «человек, который увидел новую фичу на фигуре M,
    пошёл выбрал фигуру L — увидит слейт образ всё ещё на фигуре M, и это окей. Новая фигура
    применится в новые сутки».

    Утром того же дня это чинили ровно наоборот (B-71 «выбрал XL, вижу M»): смена фигуры сбрасывала
    кадры и заказывала новую цепочку. Вместе с тем решением ушли сброс кадров, снятие redis-маркера
    и гард «та же фигура — ничего не делаем»; здесь заперто, что они не вернутся втихую.

    Перебор всего размерного ряда не стоит НИ ОДНОЙ цепочки — раньше стоил по одной на размер.
    """
    uid = await _user(sm, "+79995559005")
    await _consent(sm, uid)
    await _add(api, uid, "TOPS")
    await _add(api, uid, "TOPS")
    await _add(api, uid, "BOTTOMS")

    body = (await api.get("/wardrobe/daily", headers=_auth(uid))).json()
    look_id = body["looks"][0]["id"]
    assert len(renders.jobs) == 1, "первую отрисовку не поставили — мерить нечего"
    assert renders.jobs[0][2] == model_presets.key_of("m"), "рисовали не на средней фигуре"
    await mem_storage.put("tryon/on-m.jpg", b"m-frame", "image/jpeg")
    await _pretend_frame_arrived(sm, uid, "tryon/on-m.jpg")

    for preset in ("xs", "s", "m", "l", "xl"):
        r = await api.put("/wardrobe/model", headers=_auth(uid), json={"preset_id": preset})
        assert r.status_code == 200, r.text
        slate = (await api.get("/wardrobe/daily", headers=_auth(uid))).json()
        assert slate["looks"][0]["id"] == look_id, "образ дня пересобрался"
        assert slate["looks"][0]["tryon_result_url"] is not None, (
            f"кадр пропал после выбора {preset} — сегодняшний образ трогать нельзя"
        )

    assert len(renders.jobs) == 1, (
        f"перебор фигур оплатил {len(renders.jobs) - 1} лишних цепочек: сегодняшний образ "
        f"перерисовываться не должен"
    )
    assert "tryon/on-m.jpg" in mem_storage.store, "готовый кадр удалён из хранилища"


async def test_a_figure_chosen_before_the_frame_arrived_is_the_one_drawn(
    api: httpx.AsyncClient,
    sm: async_sessionmaker,
    enable_wardrobe: None,
    renders: _Renders,
) -> None:
    """Обратная сторона D-123: фича не заморожена.

    «Не перерисовываем» значит «не выбрасываем ГОТОВЫЙ кадр». Если кадра ещё нет — цепочка
    сорвалась, маркер истёк, упёрлись в дневной кап — следующее открытие гардероба честно пробует
    снова, и вот эта попытка обязана идти на ТЕКУЩУЮ фигуру, а не на ту, что была утром. Без этого
    человек, сменивший фигуру до прихода первого кадра, залип бы на средней навсегда.
    """
    uid = await _user(sm, "+79995559026")
    await _consent(sm, uid)
    await _add(api, uid, "TOPS")
    await _add(api, uid, "TOPS")
    await _add(api, uid, "BOTTOMS")

    first = (await api.get("/wardrobe/daily", headers=_auth(uid))).json()
    look_id = first["looks"][0]["id"]
    assert len(renders.jobs) == 1
    assert first["looks"][0]["tryon_result_url"] is None, "кадра ещё нет — на том и стоим"

    await api.put("/wardrobe/model", headers=_auth(uid), json={"preset_id": "xl"})
    # Цепочка сорвалась: маркер истёк, кадра так и не появилось.
    from redis.asyncio import Redis

    redis = Redis.from_url(get_settings().redis_url, decode_responses=True)
    await redis.delete(f"look:daily_render:{look_id}")
    await redis.aclose()

    (await api.get("/wardrobe/daily", headers=_auth(uid))).json()
    assert len(renders.jobs) == 2, "повтор не поставлен — образ остался бы без картинки навсегда"
    assert renders.jobs[1][2] == model_presets.key_of("xl"), (
        "повтор поехал на прежнюю фигуру, хотя человек выбрал другую до прихода кадра"
    )


async def test_an_honest_day_costs_exactly_one_chain(
    api: httpx.AsyncClient,
    sm: async_sessionmaker,
    enable_wardrobe: None,
    renders: _Renders,
    mem_storage: MemoryStorageProvider,
) -> None:
    """Дневной кап отрисовок (3) не имеет права мешать нормальному человеку.

    До D-123 честный сценарий стоил восьми цепочек: каждая смена фигуры сбрасывала кадр, и
    следующее открытие гардероба покупало новую. Теперь слейт один, кадр к нему один, а перебор
    фигур не стоит ничего — сколько бы раз человек ни открывал приложение за день.
    """
    uid = await _user(sm, "+79995559042")
    await _consent(sm, uid)
    await _add(api, uid, "TOPS")
    await _add(api, uid, "TOPS")
    await _add(api, uid, "BOTTOMS")

    for _ in range(5):  # пять заходов за утро
        assert (await api.get("/wardrobe/daily", headers=_auth(uid))).status_code == 200
    await mem_storage.put("tryon/on-m.jpg", b"m-frame", "image/jpeg")
    await _pretend_frame_arrived(sm, uid, "tryon/on-m.jpg")
    for preset in ("s", "l", "xl"):  # и перебрал фигуры
        assert (
            await api.put("/wardrobe/model", headers=_auth(uid), json={"preset_id": preset})
        ).status_code == 200
    slate = (await api.get("/wardrobe/daily", headers=_auth(uid))).json()

    assert len(renders.jobs) == 1, (
        f"честные сутки обошлись в {len(renders.jobs)} платных цепочек вместо одной"
    )
    assert slate["tryon_quota_reached"] is False, "честный человек упёрся в кап"


async def test_the_cap_refusal_is_told_apart_from_the_consent_refusal(
    api: httpx.AsyncClient,
    sm: async_sessionmaker,
    enable_wardrobe: None,
    hot_weather: None,
    renders: _Renders,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """«Картинки не будет из-за квоты» и «картинки не будет из-за согласия» приходили одинаково.

    `tryon_pending=false` отвечает на вопрос «ждать ли», и этого хватало, пока причина была одна.
    Причин три, и человеку они означают разное: согласие чинится тумблером в профиле прямо сейчас,
    кап пройдёт сам в полночь UTC, «нечего надевать» не чинится вовсе. Про согласие клиент знает
    сам, про состав образа — по карточке; про кап знает только сервер.
    """
    monkeypatch.setattr(get_settings(), "daily_look_renders_max_per_day", 1)
    uid = await _user(sm, "+79995559040")
    await _consent(sm, uid)
    await _add(api, uid, "TOPS")
    await _add(api, uid, "TOPS")  # порог разнообразия (MIN_VARIETY)
    await _add(api, uid, "BOTTOMS")

    first = (await api.get("/wardrobe/daily", headers=_auth(uid))).json()
    assert first["tryon_quota_reached"] is False, "кап отмечен там, где в него не упирались"
    assert first["looks"][0]["tryon_pending"] is True

    # Цепочка сорвалась, кадра нет — следующее открытие честно пробует снова и упирается в кап.
    await _forget_render_marker(first["looks"][0]["id"])

    capped = (await api.get("/wardrobe/daily", headers=_auth(uid))).json()
    assert len(renders.jobs) == 1, "кап не удержал — мерить нечего"
    assert capped["looks"][0]["tryon_pending"] is False
    assert capped["tryon_quota_reached"] is True, (
        "упор в кап неотличим от отказа по согласию — клиенту нечем объяснить пустую карточку"
    )

    # Контроль: без согласия рендера тоже нет, но кап тут ни при чём, и говорить про него нельзя.
    # Фигура — СВОЁ фото: с D-122 только там отказ по согласию и остался.
    other = await _user(sm, "+79995559043")  # согласия НЕТ
    async with sm() as s, s.begin():
        u = await s.get(User, other)
        assert u is not None
        u.tryon_model_key = "tryon-model/hers.jpg"
    await _add(api, other, "TOPS")
    await _add(api, other, "TOPS")
    await _add(api, other, "BOTTOMS")
    no_consent = (await api.get("/wardrobe/daily", headers=_auth(other))).json()
    assert no_consent["looks"][0]["tryon_pending"] is False
    assert no_consent["tryon_quota_reached"] is False, (
        "отказ по согласию выдан за упор в кап — человек будет ждать полуночи вместо тумблера"
    )


async def test_a_banned_account_cannot_drive_the_daily_render(
    api: httpx.AsyncClient,
    sm: async_sessionmaker,
    enable_wardrobe: None,
    hot_weather: None,
    renders: _Renders,
) -> None:
    """Security review 2026-08-19 (M-7) на новых ручках: временно забаненный (D-22) не должен
    гонять платный путь. Оба входа ручной примерки и загрузка своего фото закрыты с самого начала,
    а образ дня и выбор фигуры остались на `CurrentUser` — то есть на самом дорогом пути гейта не
    было. Одно слово в сигнатуре, поэтому регрессия сюда тихая.
    """
    from datetime import UTC, datetime

    uid = await _user(sm, "+79995559032")
    await _consent(sm, uid)
    await _add(api, uid, "TOPS")
    await _add(api, uid, "TOPS")
    await _add(api, uid, "BOTTOMS")
    async with sm() as s, s.begin():
        u = await s.get(User, uid)
        assert u is not None
        u.banned_until = datetime.now(UTC) + timedelta(days=7)

    slate = await api.get("/wardrobe/daily", headers=_auth(uid))
    assert slate.status_code == 403, slate.text
    assert slate.json()["error"] == "account_banned"

    model = await api.put("/wardrobe/model", headers=_auth(uid), json={"preset_id": "xl"})
    assert model.status_code == 403, model.text
    assert model.json()["error"] == "account_banned"

    assert renders.jobs == [], "забаненный оплатил цепочку"


async def test_the_cold_four_piece_set_goes_into_the_chain_whole(
    api: httpx.AsyncClient, sm: async_sessionmaker, enable_wardrobe: None, renders: _Renders
) -> None:
    """Холодный комплект «верх + низ + верхняя одежда + обувь» отрисовывается ЦЕЛИКОМ: куртка в
    цепочке, обувь — пэкшотом рядом (владелец 2026-10-19, SWAP 2.0: обувь вне цепочки, кап 3).

    Это самый частый холодный комплект, и прежний кап в три вещи с обувью внутри резал куртку —
    молча и с хвоста. Теперь обуви в цепочке нет вовсе, и три шага — это ровно низ, верх и
    верхняя одежда.

    Тест намеренно смотрит на ДЛИНУ ПЛАНА, уехавшую в задачу, а не на состав карточки: карточка
    показывает все четыре вещи, режется (или нет) именно цепочка.
    """
    app.dependency_overrides[get_weather_provider] = lambda: _Weather(COLD)
    uid = await _user(sm, "+79995559035")
    await _consent(sm, uid)
    await _add(api, uid, "TOPS")
    await _add(api, uid, "TOPS")  # порог разнообразия (MIN_VARIETY)
    await _add(api, uid, "BOTTOMS")
    await _add(api, uid, "OUTERWEAR")
    await _add(api, uid, "FOOTWEAR")

    body = (await api.get("/wardrobe/daily", headers=_auth(uid))).json()
    assert body["looks"], "слейт пуст — мерить нечего"
    wearable = [i for i in body["looks"][0]["items"] if i["slot"] in _WEARABLE]
    assert len(wearable) == 4, (
        f"подбор дал {len(wearable)} надеваемых вместо четырёх — тест проверяет не то, что думает"
    )
    assert renders.jobs, "отрисовка не поставлена"
    assert all(j[3] == 3 for j in renders.jobs), (
        f"холодный комплект обрезали или обувь попала в цепочку: {[j[3] for j in renders.jobs]}"
    )


async def test_a_five_piece_layered_look_is_still_cut_to_the_paid_chain_cap(
    api: httpx.AsyncClient, sm: async_sessionmaker, enable_wardrobe: None, renders: _Renders
) -> None:
    """Кап длины цепочки на пути образа дня — то, что от него осталось после подъёма 3→4.

    План строит тот же `build_plan`, что и ручная примерка, но проверку длины делал только ручной
    путь: там больше `wardrobe_tryon_chain_max_garments` вещей — 422, здесь молча уезжало пять
    вызовов. То есть за витрину платили дороже, чем за то, что человек заказал сам.

    Пять надеваемых — это слоистый образ D-98: платье поверх верха и низа, плюс верхняя одежда и
    обувь. Кап в четыре его не покрывает и покрывать не должен (см. `config.py`), так что обрезка
    остаётся живой веткой, а не мёртвым кодом.

    Образ собран РУКАМИ, а не подбором: скелет `DRESS + TOP + BOTTOM` стоит последним в
    предпочтениях (`outfit_service.SKELETONS`), и на шкафу, где складывается обычный верх+низ, до
    него не доходит. Проверяем обрезку, а не вероятность выпадения скелета.
    """
    app.dependency_overrides[get_weather_provider] = lambda: _Weather(COLD)
    cap = get_settings().wardrobe_tryon_chain_max_garments
    uid = await _user(sm, "+79995559033")
    await _consent(sm, uid)
    by_slot = {
        LookSlot.BOTTOM: await _add(api, uid, "BOTTOMS"),
        LookSlot.TOP: await _add(api, uid, "TOPS"),
        LookSlot.DRESS: await _add(api, uid, "DRESSES"),
        LookSlot.OUTERWEAR: await _add(api, uid, "OUTERWEAR"),
        LookSlot.FOOTWEAR: await _add(api, uid, "FOOTWEAR"),
    }
    async with sm() as s, s.begin():
        look = Look(user_id=uid, daily_on=_today(), kind="daily")
        s.add(look)
        await s.flush()
        for slot, item_id in by_slot.items():
            s.add(LookItem(look_id=look.id, wardrobe_item_id=item_id, slot=slot))

    body = (await api.get("/wardrobe/daily", headers=_auth(uid))).json()
    assert body["looks"], "слейт пуст — платить не за что, и тест ничего не проверяет"
    wearable = [i for i in body["looks"][0]["items"] if i["slot"] in _WEARABLE]
    assert len(wearable) == 5 > cap, (
        f"в образе {len(wearable)} надеваемых вещей при капе {cap} — тест не про то, что проверяет"
    )

    assert renders.jobs, "отрисовка не поставлена"
    assert all(j[3] == cap for j in renders.jobs), (
        f"цепочка длиннее оплаченного капа: {[j[3] for j in renders.jobs]} при капе {cap}"
    )


async def test_the_daily_look_cannot_be_edited_or_deleted(
    api: httpx.AsyncClient,
    sm: async_sessionmaker,
    enable_wardrobe: None,
    hot_weather: None,
    renders: _Renders,
) -> None:
    """D-121: образ дня скрывают, а не переделывают.

    Строка образа дня — единственная память ротации: `_recently_shown` и `_shown_combos` читают
    её две недели, чтобы не предлагать то же самое. Удалить строку значит вернуть отвергнутый
    состав как новый — и заодно заплатить: `GET /wardrobe/daily` не найдёт сегодняшний слейт,
    соберёт новый и закажет новую цепочку у fashn.

    Корзина конструктора образ дня различает (B-72), но она не единственный вход. Конструктор сам
    удаляет «опустевший безымянный» образ при выходе — значит достаточно снять из образа дня все
    вещи, и удаление приезжает по обычному `DELETE /wardrobe/looks/{id}`. Отсюда закрыты и правки
    состава: помимо того, что они ведут к удалению, они рассинхронизируют уже ОПЛАЧЕННЫЙ кадр с
    содержимым карточки.
    """
    uid = await _user(sm, "+79995559035")
    await _consent(sm, uid)
    top = await _add(api, uid, "TOPS")
    await _add(api, uid, "TOPS")  # порог разнообразия (MIN_VARIETY)
    bottom = await _add(api, uid, "BOTTOMS")

    body = (await api.get("/wardrobe/daily", headers=_auth(uid))).json()
    look_id = body["looks"][0]["id"]
    worn = {it["item"]["id"] for it in body["looks"][0]["items"]}
    assert len(renders.jobs) == 1

    gone = await api.delete(f"/wardrobe/looks/{look_id}", headers=_auth(uid))
    assert gone.status_code == 400, gone.text
    assert gone.json()["error"] == "look_is_daily"

    # Опустошение состава — тот самый путь к удалению, поэтому закрыт вместе с ним.
    for wid in worn:
        r = await api.delete(f"/wardrobe/looks/{look_id}/items/{wid}", headers=_auth(uid))
        assert r.status_code == 400, r.text
        assert r.json()["error"] == "look_is_daily"

    swap = await api.put(
        f"/wardrobe/looks/{look_id}/items",
        headers=_auth(uid),
        json={"wardrobe_item_id": bottom if top in worn else top, "slot": "BOTTOM"},
    )
    assert swap.status_code == 400, swap.text

    named = await api.patch(f"/wardrobe/looks/{look_id}", headers=_auth(uid), json={"title": "мой"})
    assert named.status_code == 400, named.text

    # Память ротации на месте, слейт тот же, новых денег не потрачено.
    again = (await api.get("/wardrobe/daily", headers=_auth(uid))).json()
    assert again["looks"][0]["id"] == look_id, "образ дня пересобрался — строку всё-таки снесли"
    assert {it["item"]["id"] for it in again["looks"][0]["items"]} == worn
    assert len(renders.jobs) == 1, "оплатили вторую цепочку"

    # А скрыть — по-прежнему можно: замену запрету оставляем работающей.
    hidden = await api.post(f"/wardrobe/looks/{look_id}/hide", headers=_auth(uid))
    assert hidden.status_code == 204, hidden.text


async def test_used_up_rotation_is_not_reported_as_bad_weather(
    api: httpx.AsyncClient,
    sm: async_sessionmaker,
    enable_wardrobe: None,
    hot_weather: None,
    renders: _Renders,
) -> None:
    """Свежие составы кончились — и клиент обязан узнать об этом отдельным словом.

    Шкаф из двух верхов и низа собирает ровно два разных образа. Показали оба — на третий день
    правило «не повторяем состав две недели» честно отвечает пустотой. Но снаружи эта пустота
    выглядела так же, как «шкаф беден» и «погода срезала всё», и человек с полным шкафом читал
    «в шкафу нет ничего подходящего под такую погоду» — неправду: подходящее есть, оно просто уже
    было на этой неделе.

    Погода здесь жаркая и вещи её проходят, `missing_groups` пуст — то есть ни одно из двух
    прежних объяснений к этому ответу не подходит.
    """
    uid = await _user(sm, "+79995559036")
    await _add(api, uid, "TOPS")
    await _add(api, uid, "TOPS")
    await _add(api, uid, "BOTTOMS")

    # UTC-дата: сервис создаёт слейт по ней, и локальная с полуночи до трёх ночи на сутки
    # старше — тогда UPDATE ниже не находит ни одной строки и тест врёт про ротацию.
    today = _today()
    shown: list[frozenset[int]] = []
    for day_back in (2, 1):
        body = (await api.get("/wardrobe/daily", headers=_auth(uid))).json()
        assert body["looks"], "шкаф перестал собирать образы раньше, чем кончилась ротация"
        assert body["rotation_exhausted"] is False, "ротация объявлена исчерпанной слишком рано"
        shown.append(frozenset(it["item"]["id"] for it in body["looks"][0]["items"]))
        # Отправляем показанный слейт в прошлое: сегодняшний день освобождается, а состав
        # остаётся в окне ротации — ровно то, что происходит за сутки на самом деле.
        async with sm() as s, s.begin():
            await s.execute(
                text("UPDATE looks SET daily_on = :d WHERE user_id = :u AND daily_on = :t"),
                {"d": today - timedelta(days=day_back), "u": uid, "t": today},
            )
    assert shown[0] != shown[1], "два дня подряд показали один состав — тест не про то"

    body = (await api.get("/wardrobe/daily", headers=_auth(uid))).json()
    assert body["looks"] == [], "третий образ взялся из шкафа, который собирает только два"
    assert body["missing_groups"] == [], "шкаф не пуст — объяснять пустоту нехваткой групп нельзя"
    assert body["hidden"] is False
    assert body["rotation_exhausted"] is True, (
        "свежие составы кончились, а ответ неотличим от «погода срезала всё»"
    )


async def _use_up_the_rotation(api: httpx.AsyncClient, sm: async_sessionmaker, uid: int) -> None:
    """Показать оба возможных состава и отправить их во вчера-позавчера.

    Шкаф из двух верхов и низа даёт РОВНО два разных образа. После этого сегодняшний день свободен,
    а оба состава лежат в окне ротации — ровно то, что происходит за двое суток на самом деле."""
    today = _today()
    for day_back in (2, 1):
        body = (await api.get("/wardrobe/daily", headers=_auth(uid))).json()
        assert body["looks"], "шкаф перестал собирать образы раньше, чем кончилась ротация"
        async with sm() as s, s.begin():
            await s.execute(
                text("UPDATE looks SET daily_on = :d WHERE user_id = :u AND daily_on = :t"),
                {"d": today - timedelta(days=day_back), "u": uid, "t": today},
            )


async def test_a_used_up_rotation_is_not_undone_by_adding_a_thing(
    api: httpx.AsyncClient,
    sm: async_sessionmaker,
    enable_wardrobe: None,
    hot_weather: None,
    renders: _Renders,
) -> None:
    """B-81 (owner 2026-08-29): «зашёл в гардероб — увидел сообщение, что все возможные дневные
    образы уже собрались — добавил шмотку в гардероб — образ вдруг автоматом начал собираться —
    так не должно быть».

    Решение «на сегодня свежих составов нет» нигде не фиксировалось и жило до конца запроса.
    Добавленная вещь давала подбору новый состав, и следующее же открытие гардероба собирало образ
    задним числом — вдобавок ПЛАТИЛО за отрисовку на модели. Отметка дня (`daily_look_exhausted_on`)
    держит ответ до полуночи: и образа нет, и строки в `looks` не появилось, и рендер не поставлен.
    """
    uid = await _user(sm, "+79995559041")
    await _add(api, uid, "TOPS")
    await _add(api, uid, "TOPS")
    await _add(api, uid, "BOTTOMS")
    await _use_up_the_rotation(api, sm, uid)

    today = _today()
    spent = len(renders.jobs)
    first = (await api.get("/wardrobe/daily", headers=_auth(uid))).json()
    assert first["looks"] == []
    assert first["rotation_exhausted"] is True

    # Человек делает ровно то, что описал владелец: доносит вещь в шкаф и открывает гардероб снова.
    await _add(api, uid, "TOPS")
    again = (await api.get("/wardrobe/daily", headers=_auth(uid))).json()
    assert again["looks"] == [], "добавленная вещь родила образ задним числом"
    assert again["rotation_exhausted"] is True, "ответ дня передумал вслед за шкафом"
    assert again["variety_short"] is False, "шкаф богат — валить пустоту на бедность нельзя"

    async with sm() as s:
        made = await s.scalar(
            select(func.count())
            .select_from(Look)
            .where(Look.user_id == uid, Look.daily_on == today)
        )
    assert made == 0, "строка образа дня всё-таки создана — завтрашняя ротация уже отравлена"
    assert len(renders.jobs) == spent, "за отменённое решение дня заплатили отрисовкой"


async def test_the_frozen_rotation_lets_go_the_next_day(
    api: httpx.AsyncClient,
    sm: async_sessionmaker,
    enable_wardrobe: None,
    hot_weather: None,
) -> None:
    """B-81: заморозка на сутки, а не насовсем.

    Отметка — ДАТА, поэтому отпускает сама: завтра она перестаёт совпадать с сегодняшним днём, и
    вещь, добавленная вчера в ответ на «все сочетания уже показывали», работает как обещано. Ни
    воркера, ни ночной чистки для этого не нужно — и именно поэтому дата, а не булев флаг."""
    uid = await _user(sm, "+79995559042")
    await _add(api, uid, "TOPS")
    await _add(api, uid, "TOPS")
    await _add(api, uid, "BOTTOMS")
    await _use_up_the_rotation(api, sm, uid)

    assert (await api.get("/wardrobe/daily", headers=_auth(uid))).json()["rotation_exhausted"] is (
        True
    )
    await _add(api, uid, "TOPS")

    today = _today()
    async with sm() as s:
        frozen_on = await s.scalar(select(User.daily_look_exhausted_on).where(User.id == uid))
    assert frozen_on == today, "решение дня не записалось — держаться ему не на чем"

    # Наступают следующие сутки. Отметка сдвигается во вчера тем же приёмом, каким соседние тесты
    # сдвигают показанные слейты: часы процесса не переводятся, переводится история.
    async with sm() as s, s.begin():
        await s.execute(
            text("UPDATE users SET daily_look_exhausted_on = :d WHERE id = :u"),
            {"d": today - timedelta(days=1), "u": uid},
        )

    tomorrow = (await api.get("/wardrobe/daily", headers=_auth(uid))).json()
    assert tomorrow["looks"] != [], "заморозка пережила сутки и заперла фичу насовсем"
    assert tomorrow["rotation_exhausted"] is False


async def test_a_poor_wardrobe_is_never_frozen_for_the_day(
    api: httpx.AsyncClient, sm: async_sessionmaker, enable_wardrobe: None, hot_weather: None
) -> None:
    """B-81, обратный случай — и он важнее самой заморозки.

    `variety_short` («в шкафу один комплект») тоже отдаёт пустой слейт, но означает
    ПРОТИВОПОЛОЖНОЕ: пустой экран прямо зовёт «добавь ещё пару вещей». Заморозь этот ответ на
    сутки — и призыв станет ложью: человек сделает ровно то, о чём просили, и не получит ничего до
    полуночи. Поэтому отметка дня ставится ТОЛЬКО на исчерпание ротации, и здесь она обязана
    остаться пустой."""
    uid = await _user(sm, "+79995559043")
    await _add(api, uid, "TOPS")
    await _add(api, uid, "BOTTOMS")

    body = (await api.get("/wardrobe/daily", headers=_auth(uid))).json()
    assert body["looks"] == []
    assert body["variety_short"] is True
    assert body["rotation_exhausted"] is False

    async with sm() as s:
        frozen_on = await s.scalar(select(User.daily_look_exhausted_on).where(User.id == uid))
    assert frozen_on is None, (
        "бедный шкаф заморозили как исчерпанную ротацию — призыв «добавь вещей» становится ложью"
    )

    # И самое главное: вещь, добавленная в ответ на призыв, приводит к образу В ТОТ ЖЕ ДЕНЬ.
    await _add(api, uid, "TOPS")
    again = (await api.get("/wardrobe/daily", headers=_auth(uid))).json()
    assert again["looks"] != [], "добавили вещь по просьбе экрана и остались без образа"
    assert again["variety_short"] is False


async def test_a_single_outfit_wardrobe_is_not_blamed_on_the_weather(
    api: httpx.AsyncClient, sm: async_sessionmaker, enable_wardrobe: None, hot_weather: None
) -> None:
    """Порог разнообразия обязан выходить наружу отдельным словом.

    Это САМАЯ частая причина пустого слейта: медиана шкафа — две вещи, то есть ровно одна
    комбинация (замер первой недели гардероба). А снаружи она выглядела неотличимо от «погода
    срезала всё»: `missing_groups` пуст (скелет-то набран), `rotation_exhausted` ложь, погода
    известна — и клиент говорил «в шкафу нет ничего подходящего под такую погоду». Погода тут ни
    при чём: порог считается ДО погодного прохода и намеренно без него.

    Массовому случаю доставалось объяснение, из которого нельзя вывести ни одного полезного
    действия. Полезное здесь ровно одно — «добавь ещё пару вещей», и сказать его можно, только
    отличив этот случай от остальных.
    """
    uid = await _user(sm, "+79995559040")
    await _add(api, uid, "TOPS")
    await _add(api, uid, "BOTTOMS")

    body = (await api.get("/wardrobe/daily", headers=_auth(uid))).json()
    assert body["looks"] == []
    assert body["missing_groups"] == [], "скелет набран — валить пустоту на нехватку группы нельзя"
    assert body["rotation_exhausted"] is False
    assert body["weather"] is not None, "погода известна — значит без флага винили бы её"
    assert body["variety_short"] is True, (
        "шкаф на один комплект неотличим от «погода срезала всё» — самому частому случаю "
        "достаётся чужое объяснение"
    )

    # Второй верх поднимает разнообразие до двух комплектов: флаг обязан погаснуть, иначе он
    # обвиняет в бедности шкаф, который уже работает.
    await _add(api, uid, "TOPS")
    again = (await api.get("/wardrobe/daily", headers=_auth(uid))).json()
    assert again["looks"] != []
    assert again["variety_short"] is False


async def test_the_render_cap_says_no_picture_instead_of_a_forever_spinner(
    api: httpx.AsyncClient,
    sm: async_sessionmaker,
    enable_wardrobe: None,
    hot_weather: None,
    renders: _Renders,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Упор в дневной кап отрисовок не имеет права оставлять карточку в вечном спиннере.

    Задумано было «слейт отдаётся, просто без новой картинки» — но клиент отличал «готовится» от
    «не будет» единственным способом: пустой `tryon_result_url` = рисуем скелет со спиннером
    «Образ готовится». То есть человек, упершийся в кап, смотрел на загрузку того, что не приедет
    никогда, и чинилось это только сменой суток.

    `tryon_pending` и есть та половина решения, которой не хватало: `true` — картинка едет и ждать
    по делу, `false` при пустом кадре — картинки не будет, рисуй раскладку вещей.

    Заодно здесь заперта ветка СНЯТИЯ redis-маркера при отказе. Маркер значит «отрисовка
    поставлена», а её не поставили; оставить его — значит запретить рендер этого образа ещё на
    полчаса и после того, как кап перестанет быть при чём. Проверяется это единственным честным
    способом: подняли кап и убедились, что новая цепочка ВСТАЁТ. Не будь маркер снят, `nx` не
    сработал бы, и слейт вернулся бы с `tryon_pending=true` при том же числе цепочек — то есть с
    тем же вечным спиннером, только с другой стороны.
    """
    monkeypatch.setattr(get_settings(), "daily_look_renders_max_per_day", 1)
    uid = await _user(sm, "+79995559041")
    await _consent(sm, uid)
    await _add(api, uid, "TOPS")
    await _add(api, uid, "TOPS")  # порог разнообразия (MIN_VARIETY)
    await _add(api, uid, "BOTTOMS")

    first = (await api.get("/wardrobe/daily", headers=_auth(uid))).json()
    assert len(renders.jobs) == 1
    assert first["looks"][0]["tryon_pending"] is True, "цепочка поставлена, а карточка не ждёт"

    # Цепочка сорвалась, кадра так и нет — следующее открытие пробует снова и упирается в кап.
    await _forget_render_marker(first["looks"][0]["id"])

    capped = (await api.get("/wardrobe/daily", headers=_auth(uid))).json()
    assert capped["looks"], "кап не должен ломать витрину — слейт человек получает как обычно"
    assert capped["looks"][0]["tryon_result_url"] is None, "кадра нет — на том и стоим"
    assert len(renders.jobs) == 1, "кап не удержал"
    assert capped["looks"][0]["tryon_pending"] is False, (
        "упор в кап оставил карточку в вечном спиннере: клиент читает пустой кадр как «готовится»"
    )

    # Кап отпустил (в жизни — сменились сутки). Маркер обязан быть снят, иначе цепочка не встанет.
    monkeypatch.setattr(get_settings(), "daily_look_renders_max_per_day", 5)
    freed = (await api.get("/wardrobe/daily", headers=_auth(uid))).json()
    assert len(renders.jobs) == 2, (
        "маркер «отрисовка поставлена» остался после отказа по капу — образ заперт на полчаса"
    )
    assert freed["looks"][0]["tryon_pending"] is True


async def test_no_consent_means_the_card_stops_waiting_too(
    api: httpx.AsyncClient,
    sm: async_sessionmaker,
    enable_wardrobe: None,
    hot_weather: None,
    renders: _Renders,
) -> None:
    """Тот же вечный спиннер, но по второй причине — и её надо закрыть тем же флагом.

    Своё фото без согласия на трансграничную передачу (Цель 4) наружу не едет, и рендер не
    ставится вовсе. Отказ намеренно молчаливый: слейт отдаётся как обычно, разницу объясняет
    клиент. Объяснить он её мог, только зная, что ждать нечего, — а до `tryon_pending` он этого не
    знал и крутил спиннер человеку, который картинку не получит никогда.

    Фигура здесь именно СВОЁ фото: на стоковой рендер идёт и без согласия (D-122), и спиннер там
    крутится по делу.
    """
    uid = await _user(sm, "+79995559042")  # согласия НЕТ
    async with sm() as s, s.begin():
        u = await s.get(User, uid)
        assert u is not None
        u.tryon_model_key = "tryon-model/mine.jpg"
    await _add(api, uid, "TOPS")
    await _add(api, uid, "TOPS")
    await _add(api, uid, "BOTTOMS")

    body = (await api.get("/wardrobe/daily", headers=_auth(uid))).json()
    assert body["looks"], body
    assert renders.jobs == [], "своё фото ушло за границу без согласия"
    assert body["looks"][0]["tryon_result_url"] is None
    assert body["looks"][0]["tryon_pending"] is False, (
        "карточка ждёт картинку, которой без согласия не будет никогда"
    )


async def test_the_daily_look_can_still_be_tried_on_and_saved(
    api: httpx.AsyncClient,
    sm: async_sessionmaker,
    enable_wardrobe: None,
    hot_weather: None,
    renders: _Renders,
) -> None:
    """Запрет на ПРАВКУ образа дня (D-121) не должен зацепить то, ради чего он и стоит.

    `_editable_look` закрывает четыре ручки: переименование, удаление и обе правки состава. Всё
    остальное обязано работать как работало — иначе запрет отнимает у человека выход вместо того,
    чтобы указать на него: «переделать нельзя, но можно скрыть или положить к себе копией».

    Гард, поставленный на пару функций шире, выглядит в тестах точно так же, как правильный, а на
    проде это «сохранить образ дня перестало работать» — тихо, без ошибки в логах бэка.
    """
    uid = await _user(sm, "+79995559043")
    await _consent(sm, uid)
    await _add(api, uid, "TOPS")
    await _add(api, uid, "TOPS")
    await _add(api, uid, "BOTTOMS")

    body = (await api.get("/wardrobe/daily", headers=_auth(uid))).json()
    look_id = body["looks"][0]["id"]

    # Раскладка и силуэт — это то, КАК человек разложил вещи на сцене, а не состав образа.
    layout = await api.put(
        f"/wardrobe/looks/{look_id}/layout",
        headers=_auth(uid),
        json={"items": []},
    )
    assert layout.status_code == 200, layout.text
    mann = await api.put(
        f"/wardrobe/looks/{look_id}/mannequin", headers=_auth(uid), json={"on": False}
    )
    assert mann.status_code == 200, mann.text

    # Копия к себе — прямая замена запрещённой правке: её править можно сколько угодно.
    # Примерка образа дня — то, ради чего человек в него и заходит. Запрет на правку состава к ней
    # отношения не имеет: она состав не трогает.
    tryons: list[int] = []

    async def _capture(
        user_id: int, lid: int, body_key: str, plan: list[dict[str, object]], charge: object
    ) -> None:
        tryons.append(lid)

    app.dependency_overrides[get_look_tryon_enqueuer] = lambda: _capture
    fitted = await api.post(
        f"/wardrobe/looks/{look_id}/tryon",
        headers=_auth(uid),
        files={"file": ("body.jpg", _jpeg(), "image/jpeg")},
    )
    assert fitted.status_code == 202, fitted.text
    assert tryons == [look_id], "примерку образа дня заблокировали вместе с его правкой"

    saved = await api.post(f"/wardrobe/looks/{look_id}/save", headers=_auth(uid))
    assert saved.status_code == 201, saved.text
    copy_id = saved.json()["id"]
    assert copy_id != look_id
    renamed = await api.patch(
        f"/wardrobe/looks/{copy_id}", headers=_auth(uid), json={"title": "суббота"}
    )
    assert renamed.status_code == 200, "копия образа дня — обычный образ, её правка не запрещена"
    assert (await api.delete(f"/wardrobe/looks/{copy_id}", headers=_auth(uid))).status_code == 204


async def test_two_simultaneous_opens_make_one_slate(
    api: httpx.AsyncClient, sm: async_sessionmaker, enable_wardrobe: None
) -> None:
    """Пять одновременных `slate()` на одного человека дают ОДИН образ и один `created=True`.

    Держит advisory-лок в `daily_look_service.slate`. Тестер снял его на прогоне 27.08 — и все 102
    теста образа дня остались зелёными, потому что каждый из них ходит в ручку по одному разу.
    Лок при этом рабочий: без него два запроса на холодном старте (мобилка легко шлёт два) видят
    пустую историю оба, собирают ДВА разных образа на одну дату и заказывают ДВЕ платные
    отрисовки. Человеку это «образ дня» во множественном числе, нам — двойной счёт от fashn.

    Проверяется `created`, а не только число строк: без флага тест прошёл бы и на коде, который
    собирает слейт заново на каждое открытие, — а именно на `created` висит решение «ставить ли
    отрисовку» (`api.daily_slate`).

    Вызовы идут мимо HTTP, каждый в СВОЕЙ сессии: лок транзакционный
    (`pg_advisory_xact_lock`), и накрыть пять параллельных транзакций одной сессией нельзя — в ней
    они выстроились бы в очередь и без него.
    """
    uid = await _user(sm, "+79995559100")
    for g in ("TOPS", "TOPS", "BOTTOMS", "BOTTOMS"):
        await _add(api, uid, g)
    today = _today()

    async def _slate() -> daily_look_service.Slate:
        async with sm() as s, s.begin():
            return await daily_look_service.slate(s, user_id=uid, on_date=today, c=None)

    results = await asyncio.gather(*(_slate() for _ in range(5)))

    assert sum(1 for r in results if r.created) == 1, (
        "слейт собрали больше одного раза — advisory-лок в slate() снят или не работает"
    )
    async with sm() as s:
        q = select(Look).where(Look.user_id == uid, Look.daily_on == today)
        rows = list(await s.scalars(q))
    assert len(rows) == 1, f"на одну дату записано {len(rows)} образов дня вместо одного"
    assert all([lk.id for lk in r.looks] == [rows[0].id] for r in results), (
        "параллельные вызовы вернули разные образы — человек увидит разное на двух экранах"
    )


async def test_two_simultaneous_opens_respect_the_frozen_rotation(
    api: httpx.AsyncClient, sm: async_sessionmaker, enable_wardrobe: None
) -> None:
    """B-81: отметка «на сегодня свежих составов нет» читается ВНУТРИ того же advisory-лока.

    Строку юзера роутер загружает ДО лока, поэтому соблазн проверить отметку по ней стоит дорого:
    у второго из параллельных открытий это дозамочный снимок, отметки в нём ещё нет — и заморозка
    протекает ровно в том случае, ради которого лок и заводили (мобилка на холодном старте легко
    шлёт два запроса). Здесь пять одновременных вызовов после заморозки: ни одного нового образа,
    ни одной оплаченной отрисовки.
    """
    uid = await _user(sm, "+79995559101")
    await _add(api, uid, "TOPS")
    await _add(api, uid, "TOPS")
    await _add(api, uid, "BOTTOMS")
    await _use_up_the_rotation(api, sm, uid)
    today = _today()

    assert (await api.get("/wardrobe/daily", headers=_auth(uid))).json()["rotation_exhausted"] is (
        True
    )
    await _add(api, uid, "TOPS")  # свежий состав появился — соблазн собрать образ максимальный

    async def _slate() -> daily_look_service.Slate:
        async with sm() as s, s.begin():
            return await daily_look_service.slate(s, user_id=uid, on_date=today, c=None)

    results = await asyncio.gather(*(_slate() for _ in range(5)))
    assert all(r.looks == [] and r.rotation_exhausted for r in results), (
        "заморозка протекла на параллельном открытии — образ собран после решения дня"
    )
    async with sm() as s:
        made = await s.scalar(
            select(func.count())
            .select_from(Look)
            .where(Look.user_id == uid, Look.daily_on == today)
        )
    assert made == 0


# ── D-125: разовый анонс образа дня тем, у кого шкаф пустой ──────────────────────────────────


async def _promo_due(api: httpx.AsyncClient, uid: int) -> bool:
    r = await api.get("/users/me", headers=_auth(uid))
    assert r.status_code == 200, r.text
    return bool(r.json()["daily_look_promo_due"])


async def _aged_user(
    sm: async_sessionmaker, phone: str, *, age: timedelta = timedelta(days=2)
) -> int:
    """Аккаунт, проживший достаточно, чтобы анонс стал уместен (`PROMO_MIN_ACCOUNT_AGE`).

    Обычный `_user` заводит аккаунт «только что», и с возрастным условием (owner 2026-08-27) он
    анонса не получает — это правильное поведение, а не помеха, поэтому тесты про ОСТАЛЬНЫЕ
    условия берут человека постарше, чтобы возраст в них ничего не решал.
    """
    async with sm() as s, s.begin():
        u = User(
            phone=phone,
            district="Вахитовский",
            city="Казань",
            created_at=datetime.now(UTC) - age,
        )
        s.add(u)
        await s.flush()
        return u.id


async def test_a_brand_new_account_waits_a_day_for_the_promo(
    api: httpx.AsyncClient, sm: async_sessionmaker, enable_wardrobe: None
) -> None:
    """Анонс — разовый рассказ про новую фичу, а не ещё один экран онбординга (owner 2026-08-27:
    «старым показываем анонс сразу, новым — на 2 день юзания апки»).

    Без возрастного условия в установившемся режиме анонс доставался бы КАЖДОЙ новой регистрации
    на второй сессии: шкаф у неё пуст по определению, отметки нет, образ дня не показывали. Разовым
    он при этом оставался бы только на человека — на продукте это был бы постоянный экран, который
    ловит людей в первый час жизни аккаунта.

    Живая база порог проходит сама собой: её аккаунты старше суток, и залп на выкате (D-125) идёт
    как решили.
    """
    fresh = await _aged_user(sm, "+79995559107", age=timedelta(hours=2))
    assert await _promo_due(api, fresh) is False, "анонс поймал человека в первый час"

    a_day_in = await _aged_user(sm, "+79995559108", age=timedelta(hours=25))
    assert await _promo_due(api, a_day_in) is True


async def test_promo_is_due_on_an_empty_wardrobe_and_burns_exactly_once(
    api: httpx.AsyncClient, sm: async_sessionmaker, enable_wardrobe: None
) -> None:
    """Тот самый человек, ради которого экран заказан: вещей ноль, про образ дня узнать неоткуда.
    Отметка ставится один раз за жизнь аккаунта и переживает переустановку, потому что лежит на
    сервере. Повтор запроса — no-op и НЕ надувает число показов в аналитике."""
    from app.models.analytics_event import AnalyticsEvent

    uid = await _aged_user(sm, "+79995559101")
    assert await _promo_due(api, uid) is True

    seen = "/users/me/daily-look-promo-seen"
    assert (await api.post(seen, headers=_auth(uid))).status_code == 204
    assert (await api.post(seen, headers=_auth(uid))).status_code == 204

    assert await _promo_due(api, uid) is False
    async with sm() as s:
        n = await s.scalar(
            select(func.count())
            .select_from(AnalyticsEvent)
            .where(AnalyticsEvent.event_type == "daily_look_promo_shown")
        )
    assert n == 1


async def test_one_item_is_enough_to_suppress_the_promo(
    api: httpx.AsyncClient, sm: async_sessionmaker, enable_wardrobe: None
) -> None:
    """Порог — НОЛЬ вещей, а не MIN_VARIETY, и этот тест стоит здесь именно как замок на порог.

    Одна вещь до образа дня не дотягивает (нужно 3-4 в разных группах), но человек с одной вещью
    гардероб уже НАЧАЛ. Не «уже видел приглашение» — вещь можно завести и из «Избранного», ни разу
    не открыв вкладку с лентой «Сегодня»; но полноэкранное «в гардеробе можно собирать образ» тому,
    кто вещь уже завёл, приходит с опозданием. Подняв порог до MIN_VARIETY, вы включите этот экран
    людям, которые фичу уже щупали.
    """
    uid = await _aged_user(sm, "+79995559102")
    assert await _promo_due(api, uid) is True
    await _add(api, uid, "TOPS")
    assert await _promo_due(api, uid) is False


async def test_the_promo_stays_off_after_the_wardrobe_is_emptied(
    api: httpx.AsyncClient, sm: async_sessionmaker, enable_wardrobe: None
) -> None:
    """Человек собрал шкаф, увидел образ дня, потом всё раздал. Шкаф снова пуст, но фичу он видел
    своими глазами — рассказывать ему про неё с нуля значит выглядеть глупо. Держится на
    `daily_look_revealed_on`, который к этому моменту уже проставлен."""
    uid = await _aged_user(sm, "+79995559103")
    wid = await _add(api, uid, "TOPS")
    assert (await api.post("/wardrobe/daily/revealed", headers=_auth(uid))).status_code == 204
    assert (await api.delete(f"/wardrobe/items/{wid}", headers=_auth(uid))).status_code == 204

    assert await _promo_due(api, uid) is False


async def test_promo_marking_does_not_touch_other_accounts(
    api: httpx.AsyncClient, sm: async_sessionmaker, enable_wardrobe: None
) -> None:
    """Отметка идёт по своему user_id, а не по «всем, у кого NULL»."""
    mine = await _aged_user(sm, "+79995559104")
    hers = await _aged_user(sm, "+79995559105")

    assert (
        await api.post("/users/me/daily-look-promo-seen", headers=_auth(mine))
    ).status_code == 204

    assert await _promo_due(api, mine) is False
    assert await _promo_due(api, hers) is True


async def test_no_promo_while_the_wardrobe_is_switched_off(
    api: httpx.AsyncClient, sm: async_sessionmaker
) -> None:
    """Без `enable_wardrobe`: мастер-флаг выключен, весь роутер `/wardrobe` отвечает 404 — и
    единственная кнопка анонса вела бы в закрытую дверь."""
    uid = await _aged_user(sm, "+79995559106")
    assert await _promo_due(api, uid) is False


async def _promo_shown_at(
    sm: async_sessionmaker,
    phone: str,
    *,
    shown_ago: timedelta,
    added_after: timedelta | None = None,
    seed: bool = False,
) -> None:
    """Аккаунт, которому анонс показали `shown_ago` назад и который (может быть) завёл первую вещь
    спустя `added_after` после показа.

    Пишется напрямую в базу, а не через ручки, по единственной причине: обеим отметкам времени
    нужно ПРОШЛОЕ, а ручки ставят `now()`.
    """
    shown = datetime.now(UTC) - shown_ago
    async with sm() as s, s.begin():
        u = User(
            phone=phone,
            district="Вахитовский",
            city="Казань",
            created_at=shown - timedelta(days=1),
            daily_look_promo_seen_at=shown,
            is_seed=seed,
        )
        s.add(u)
        await s.flush()
        if added_after is not None:
            s.add(
                WardrobeItem(
                    user_id=u.id,
                    source_type=WardrobeSourceType.OWN,
                    original_photo_key="wardrobe/x.jpg",
                    created_at=shown + added_after,
                )
            )


async def test_the_promo_cohort_query_counts_who_added_a_thing_after_seeing_it(
    sm: async_sessionmaker,
) -> None:
    """D-125 обещал: «если конверсия окажется хуже контекстных 8%, спор решают эти числа».

    Числа взять было неоткуда. Показ — серверное событие без человека, добавление вещи —
    клиентское событие без человека (и `user_id` там запрещён политикой ПД), а между ними неделя;
    сшить одно с другим в потоке событий невозможно в принципе. Поэтому когорта считается по
    боевым таблицам — тем же приёмом, что метрика №1.

    Здесь заперт как раз смысл запроса, а не его синтаксис. Шесть человек:

    * двое завели вещь в неделю после показа (один в тот же день — он и в `added_24h`);
    * один не завёл ничего;
    * один завёл на восьмой день — это уже не про экран, в числитель не идёт, но в знаменателе
      остаётся;
    * у одного неделя ЕЩЁ НЕ ЗАКОНЧИЛАСЬ — не считается вовсе, иначе свежая когорта выглядела бы
      не «плохой», а недосозревшей, и ровно в тот момент, когда на неё смотрят;
    * один — посевной аккаунт владельца (не мерим сами себя, как и в метрике №1).

    Плюс седьмой, которому анонса не показывали: его в знаменателе быть не должно.
    """
    await _promo_shown_at(
        sm, "+79995559110", shown_ago=timedelta(days=10), added_after=timedelta(hours=3)
    )
    await _promo_shown_at(
        sm, "+79995559111", shown_ago=timedelta(days=10), added_after=timedelta(days=4)
    )
    await _promo_shown_at(sm, "+79995559112", shown_ago=timedelta(days=10))
    await _promo_shown_at(
        sm, "+79995559113", shown_ago=timedelta(days=10), added_after=timedelta(days=8)
    )
    await _promo_shown_at(
        sm, "+79995559114", shown_ago=timedelta(days=2), added_after=timedelta(hours=1)
    )
    await _promo_shown_at(
        sm,
        "+79995559115",
        shown_ago=timedelta(days=10),
        added_after=timedelta(hours=1),
        seed=True,
    )
    await _user(sm, "+79995559116")

    async with sm() as s:
        rows = (await s.execute(text(analytics.daily_look_promo_cohort_sql))).all()

    assert len(rows) == 1, "все зачтённые показы в одной неделе — строка должна быть одна"
    row = rows[0]
    assert row.promo_shown == 4, "в знаменателе не те: посев, недозревший или невидевший"
    assert row.added_7d == 2, "восьмой день — уже не про экран"
    assert row.added_24h == 1
    assert float(row.conversion_pct) == 50.0


async def test_the_render_switch_turns_off_frames_but_not_the_slate(
    api: httpx.AsyncClient,
    sm: async_sessionmaker,
    enable_wardrobe: None,
    renders: _Renders,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """`DAILY_LOOK_RENDER_ENABLED=false` (owner 2026-09-12): образ собирается, кадр не заказывается.

    Ровно отрисовка, а не витрина: слейт приходит, и клиент получает то же «кадра не будет», что
    при упоре в кап, но БЕЗ признака капа — иначе карточка подписала бы человеку лимит, в который
    он не упирался. Отдельно держим, что выключатель не трогает ни маркер «уже поставлено», ни
    дневной бакет: включили обратно — первое же открытие рисует, а не ждёт полуночи."""
    monkeypatch.setattr(get_settings(), "daily_look_render_enabled", False)
    uid = await _user(sm, "+79995559071")
    await _consent(sm, uid)
    await _add(api, uid, "TOPS")
    await _add(api, uid, "TOPS")  # порог разнообразия (MIN_VARIETY)
    await _add(api, uid, "BOTTOMS")

    off = (await api.get("/wardrobe/daily", headers=_auth(uid))).json()
    assert off["looks"] != [], "выключатель отрисовки погасил саму витрину"
    assert renders.jobs == [], "цепочка поставлена при выключенной отрисовке"
    assert off["looks"][0]["tryon_pending"] is False, "карточка ждёт кадра, которого не будет"
    assert off["tryon_quota_reached"] is False, "выключатель выдан за упор в кап"

    # Включили обратно — рисуем сразу, без следов от выключенного состояния.
    monkeypatch.setattr(get_settings(), "daily_look_render_enabled", True)
    on = (await api.get("/wardrobe/daily", headers=_auth(uid))).json()
    assert len(renders.jobs) == 1, "после включения кадр не заказан"
    assert on["looks"][0]["tryon_pending"] is True


# ── SWAP 2.0, волна 1 (§5.1): шов со «Сегодня» ──────────────────────────────────────────────


async def test_old_daily_path_does_not_render_for_people_on_2_0(
    api: httpx.AsyncClient,
    sm: async_sessionmaker,
    enable_wardrobe: None,
    renders: _Renders,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Людям 2.0 рендер ставит только «Сегодня»: там счётчик открытий, стена и выключатель «образ
    на мне». Старый `GET /wardrobe/daily` (его зовёт нынешний экран Шкафа) иначе ставил бы
    цепочку мимо всех трёх. Слейт он по-прежнему отдаёт. Остальным — всё как было."""
    monkeypatch.setattr(get_settings(), "new_accent_enabled", True)
    uid = await _user(sm, "+79995551901")
    for group in ("TOPS", "TOPS", "BOTTOMS"):
        await _add(api, uid, group)
    body = (await api.get("/wardrobe/daily", headers=_auth(uid))).json()
    assert body["looks"] != []
    assert renders.jobs == []
    monkeypatch.setattr(get_settings(), "new_accent_enabled", False)
    other = await _user(sm, "+79995551902")
    for group in ("TOPS", "TOPS", "BOTTOMS"):
        await _add(api, other, group)
    await api.get("/wardrobe/daily", headers=_auth(other))
    assert [j[0] for j in renders.jobs] == [other]
    async with sm() as s:
        state = await s.scalar(
            text("SELECT render_state FROM looks WHERE user_id = :u AND daily_on IS NOT NULL"),
            {"u": other},
        )
    assert state == "queued"  # волна 1: «поставлено» видно в базе


async def test_week_look_is_the_days_look_and_onboarding_look_counts_as_shown(
    sm: async_sessionmaker,
) -> None:
    """Образ недели заменяет образ дня, а не становится вторым (architect 8). Образ входа — без
    `daily_on`, но его состав уже «показан»: иначе на второй день человеку собрали бы ровно то, в
    чём он себя уже видел."""
    from app.models.enums import WardrobeSourceType
    from app.models.look import Look
    from app.models.look_item import LookItem
    from app.models.wardrobe_item import WardrobeItem
    from app.services import daily_look_service

    uid = await _user(sm, "+79995551903")
    today = _today()
    async with sm() as s, s.begin():
        items = [
            WardrobeItem(
                user_id=uid, source_type=WardrobeSourceType.OWN, original_photo_key=f"k{i}"
            )
            for i in range(2)
        ]
        s.add_all(items)
        await s.flush()
        week = Look(user_id=uid, daily_on=today, kind="week")
        onb = Look(user_id=uid, kind="onboarding")
        manual = Look(user_id=uid, daily_on=today, kind="manual")
        s.add_all([week, onb, manual])
        await s.flush()
        s.add_all(
            [
                LookItem(look_id=onb.id, wardrobe_item_id=items[0].id, slot="TOP"),
                LookItem(look_id=onb.id, wardrobe_item_id=items[1].id, slot="BOTTOM"),
            ]
        )
        week_id = week.id
        combo = frozenset(wi.id for wi in items)
    async with sm() as s:
        existing = await daily_look_service._existing(s, uid, today)
        shown = await daily_look_service._shown_combos(s, uid, today)
    assert [lk.id for lk in existing] == [week_id]
    assert combo in shown
