"""§3.3 «Образ дня»: слейт на день через HTTP.

Правила комбинирования проверяются в `test_outfit_service.py` напрямую — здесь заперто то, что
видно только на уровне запроса: слейт не меняется в течение дня, ежедневные подсказки не лезут в
лукбук и не съедают кап сохранённых образов, а отсутствие погоды не ломает выдачу.
"""

from __future__ import annotations

import io
from datetime import date, timedelta

import httpx
import pytest
from PIL import Image
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.api.deps import get_daily_render_enqueuer, get_weather_provider
from app.core.config import get_settings
from app.core.security import create_access_token
from app.main import app
from app.models.look import Look
from app.models.user import User
from app.services import daily_look_service, model_presets, tryon_model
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


class _Renders:
    """Считает поставленные отрисовки — это прямая строка расхода, и её надо мерить, а не верить."""

    def __init__(self) -> None:
        self.jobs: list[tuple[int, int, str, int, str]] = []

    async def __call__(
        self, user_id: int, look_id: int, model_key: str, plan: list[dict[str, object]], mode: str
    ) -> None:
        self.jobs.append((user_id, look_id, model_key, len(plan), mode))


@pytest.fixture
def renders() -> _Renders:
    r = _Renders()
    app.dependency_overrides[get_daily_render_enqueuer] = lambda: r
    return r


async def test_no_consent_means_no_render_and_no_spend(
    api: httpx.AsyncClient, sm: async_sessionmaker, enable_wardrobe: None, renders: _Renders
) -> None:
    """Без согласия на трансграничную передачу отрисовки нет — кадр уходит зарубежному провайдеру.

    Раньше здесь проверялось ДРУГОЕ правило: «не выбрал фигуру — не рисуем и не тратим». Владелец
    его снял (2026-08-26): образ дня рисуется всем, у кого он собирается, потому что картинка на
    теле и есть то, ради чего человек заходит в гардероб. Согласие — единственное, что осталось
    безусловным запретом, и оно не про деньги."""
    uid = await _user(sm, "+79995551001")
    await _add(api, uid, "TOPS")
    # Второй верх — порог разнообразия (MIN_VARIETY): из шкафа должно собираться минимум
    # два разных образа, иначе «образ дня» превращается в единственный возможный комплект.
    await _add(api, uid, "TOPS")
    await _add(api, uid, "BOTTOMS")
    assert (await api.get("/wardrobe/daily", headers=_auth(uid))).json()["looks"] != []
    assert renders.jobs == []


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
            daily_on=date.today() - timedelta(days=daily_look_service.LOOKBACK_DAYS + 1),
            tryon_result_key=stale_key,
        )
        s.add(lk)

    await api.get("/wardrobe/daily", headers=_auth(uid))
    assert stale_key not in mem_storage.store, "кадр старого слейта осиротел в хранилище"


async def test_no_transborder_consent_means_no_foreign_render(
    api: httpx.AsyncClient, sm: async_sessionmaker, enable_wardrobe: None, renders: _Renders
) -> None:
    """152-ФЗ, Цель 4: без согласия на трансграничную передачу фотографии не уезжают за границу.

    Ручная примерка проверяет это с самого начала (403 `trans_border_consent_required`), а путь
    образа дня — новый, и проверку с соседнего не перенесли. Отличие в том, что здесь отказывать
    некому: рендер асинхронный, и без гарда фото уехали бы МОЛЧА у человека, который согласия не
    давал.

    Слейт при этом отдаётся как обычно — просто без картинок на теле.
    """
    uid = await _user(sm, "+79995551006")
    async with sm() as s, s.begin():
        u = await s.get(User, uid)
        assert u is not None
        u.tryon_model_key = "models/m.jpg"
        u.trans_border_consent = False
    await _add(api, uid, "TOPS")
    # Второй верх — порог разнообразия (MIN_VARIETY): из шкафа должно собираться минимум
    # два разных образа, иначе «образ дня» превращается в единственный возможный комплект.
    await _add(api, uid, "TOPS")
    await _add(api, uid, "BOTTOMS")

    body = (await api.get("/wardrobe/daily", headers=_auth(uid))).json()
    assert body["looks"] != [], "слейт обязан отдаваться и без согласия"
    assert renders.jobs == [], "фото уехали за границу без согласия"


async def test_picking_a_model_after_the_slate_exists_still_renders(
    api: httpx.AsyncClient, sm: async_sessionmaker, enable_wardrobe: None, renders: _Renders
) -> None:
    """Порядок событий в жизни ровно такой: человек открывает гардероб (слейт создаётся, модели
    ещё нет), видит в ленте предложение выбрать фигуру и выбирает её — то есть УЖЕ ПОСЛЕ создания
    слейта.

    Привязка отрисовки к признаку «слейт только что создан» это ломала: на втором запросе
    `created` уже False, рендер не ставился, и человек, выбравший фигуру, смотрел на пустые
    карточки до завтра. Маркер на образ снимает зависимость от порядка.
    """
    uid = await _user(sm, "+79995551007")
    await _add(api, uid, "TOPS")
    # Второй верх — порог разнообразия (MIN_VARIETY): из шкафа должно собираться минимум
    # два разных образа, иначе «образ дня» превращается в единственный возможный комплект.
    await _add(api, uid, "TOPS")
    await _add(api, uid, "BOTTOMS")

    # 1. Открыла гардероб — слейт есть, модели нет, денег не тратим.
    assert (await api.get("/wardrobe/daily", headers=_auth(uid))).json()["looks"] != []
    assert renders.jobs == []

    # 2. Выбрала фигуру и дала согласие — и вот теперь рендер обязан пойти.
    async with sm() as s, s.begin():
        u = await s.get(User, uid)
        assert u is not None
        u.tryon_model_key = "models/m.jpg"
        u.trans_border_consent = True
    assert (await api.get("/wardrobe/daily", headers=_auth(uid))).json()["looks"] != []
    assert renders.jobs, "выбор модели после создания слейта не запустил отрисовку"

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


async def test_choosing_a_figure_drops_todays_render(
    api: httpx.AsyncClient,
    sm: async_sessionmaker,
    enable_wardrobe: None,
    renders: _Renders,
    mem_storage: MemoryStorageProvider,
) -> None:
    """Выбрал XL — увидел XL, а не M.

    Кадр, нарисованный ДО выбора фигуры (на средней), показывает не ту фигуру. Отрисовка ставится
    только образам без кадра, поэтому без сброса он дожил бы до конца суток — ровно на том экране,
    который и вёл человека к выбору."""
    uid = await _user(sm, "+79995559005")
    async with sm() as s, s.begin():
        await s.execute(
            text("UPDATE users SET trans_border_consent = true WHERE id = :u"), {"u": uid}
        )
    await _add(api, uid, "TOPS")
    await _add(api, uid, "TOPS")
    await _add(api, uid, "BOTTOMS")

    body = (await api.get("/wardrobe/daily", headers=_auth(uid))).json()
    look_id = body["looks"][0]["id"]
    assert len(renders.jobs) == 1
    # Воркер дошёл: кадр на месте.
    await mem_storage.put("tryon/on-m.jpg", b"m-frame", "image/jpeg")
    async with sm() as s, s.begin():
        await s.execute(
            text("UPDATE looks SET tryon_result_key = 'tryon/on-m.jpg' WHERE id = :l"),
            {"l": look_id},
        )

    r = await api.put("/wardrobe/model", headers=_auth(uid), json={"preset_id": "xl"})
    assert r.status_code == 200, r.text

    again = (await api.get("/wardrobe/daily", headers=_auth(uid))).json()
    assert again["looks"][0]["id"] == look_id, "образ дня пересобрался — должен был остаться тот же"
    assert len(renders.jobs) == 2, "отрисовка на выбранной фигуре не поставлена"
    assert renders.jobs[1][2] == model_presets.key_of("xl")
    assert "tryon/on-m.jpg" not in mem_storage.store, "старый кадр остался в хранилище"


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
