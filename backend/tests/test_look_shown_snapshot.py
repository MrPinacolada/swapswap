"""Снимок «что увидел человек» под кадром образа дня (owner 2026-09-04).

Почему это отдельный файл, а не пара кейсов в `test_wardrobe_daily.py`: там проверяется ВЫДАЧА, а
здесь — побочный след выдачи, который живёт дольше неё. Подпись под карточкой пересчитывается на
каждом открытии по свежей погоде, а разбор в CRM идёт спустя дни, когда той погоды уже нет нигде.
Значит единственная гарантия правды — что снимок снят в момент показа и потом не переписан.
Именно эти два свойства тут и заперты.
"""

from __future__ import annotations

import io

import httpx
import pytest
from PIL import Image
from redis.asyncio import Redis
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.api.deps import get_daily_render_enqueuer, get_weather_provider
from app.core.config import get_settings
from app.core.security import create_access_token
from app.main import app
from app.models.look import Look
from app.models.user import User
from app.services import look_caption, weather
from app.services.weather import WeatherSnapshot

WARM = WeatherSnapshot(
    temp_c=17.3,
    feels_like_c=16.5,
    wind_ms=3.8,
    condition="clouds",
    window_min_feels_c=16.5,
    window_max_feels_c=20.1,
    window_swing_c=3.6,
    window_hours=8,
)

CHILLY = WeatherSnapshot(
    temp_c=2.0,
    feels_like_c=-1.0,
    wind_ms=5.0,
    condition="snow",
    window_min_feels_c=-3.0,
    window_max_feels_c=2.0,
    window_swing_c=5.0,
    window_hours=8,
)


class _Weather:
    """Погода, которую можно подменить прямо посреди теста — в этом весь смысл проверки."""

    def __init__(self, snap: WeatherSnapshot) -> None:
        self.snap = snap

    async def fetch(self, *, lat: float, lon: float) -> WeatherSnapshot:
        return self.snap


def _auth(user_id: int) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_access_token(user_id)}"}


def _jpeg() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (60, 60), (200, 180, 160)).save(buf, format="JPEG")
    return buf.getvalue()


async def _no_render(
    user_id: int, look_id: int, model_key: str, plan: list[dict[str, object]], mode: str
) -> None:
    """Отрисовка на фигуре — деньги и внешний вызов. Снимку подписи она не нужна."""


@pytest.fixture
def wardrobe_on(api: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch) -> None:
    """Зависимость от `api` не декоративная: она задаёт порядок подмен — сначала общая заглушка
    из `conftest`, потом эта (тот же приём, что у фикстуры `renders` в `test_wardrobe_daily`)."""
    monkeypatch.setattr(get_settings(), "wardrobe_enabled", True)
    app.dependency_overrides[get_daily_render_enqueuer] = lambda: _no_render


async def _user(sm: async_sessionmaker, phone: str) -> int:
    async with sm() as s, s.begin():
        u = User(phone=phone, district="Вахитовский", city="Казань")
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
    return int(r.json()["id"])


async def _wardrobe(api: httpx.AsyncClient, uid: int) -> None:
    """Шкаф, из которого подбор собирается: два верха и два низа дают порог разнообразия."""
    await _add(api, uid, "TOPS", "LIGHT")
    await _add(api, uid, "TOPS", "MID")
    await _add(api, uid, "BOTTOMS", "MID")
    await _add(api, uid, "BOTTOMS", "LIGHT")


async def _forget_weather(city: str = "Казань") -> None:
    """Забыть кэш погоды города. Ключ берётся из самого модуля, а не переписывается строкой:
    разъедется формат — тест начнёт молча чистить не тот ключ и перестанет проверять то, ради
    чего написан."""
    key = weather._CACHE_KEY.format(city=city)  # noqa: SLF001 — тестовая кухня
    r = Redis.from_url(get_settings().redis_url, decode_responses=True)
    await r.delete(key, f"stale:{key}")
    await r.aclose()


async def _looks(sm: async_sessionmaker, uid: int) -> list[Look]:
    async with sm() as s:
        return list((await s.scalars(select(Look).where(Look.user_id == uid))).all())


async def test_snapshot_records_the_line_the_person_read(
    api: httpx.AsyncClient, sm: async_sessionmaker, wardrobe_on: None
) -> None:
    """Снимок снимается на выдаче и содержит ГОТОВУЮ фразу, а не сырьё для неё.

    Готовую именно потому, что собрать её умеет только клиент: слова «Сейчас» и «облачно» живут в
    мобилке. Хранили бы сырьё — CRM пришлось бы держать третью копию тех же строк и тихо расходиться
    с экраном.
    """
    app.dependency_overrides[get_weather_provider] = lambda: _Weather(WARM)
    uid = await _user(sm, "+79995551101")
    await _wardrobe(api, uid)

    body = (await api.get("/wardrobe/daily", headers=_auth(uid))).json()
    assert body["looks"], "шкаф собран так, чтобы образ был"
    badge_text = body["looks"][0]["weather_badge"]["text"]

    looks = await _looks(sm, uid)
    assert len(looks) == 1
    shown = looks[0].shown_as
    assert shown is not None
    assert looks[0].shown_at is not None
    # Фраза совпадает с той, что уехала клиенту в этом же ответе, — иначе CRM показывала бы
    # правдоподобную, но другую строку.
    assert shown["caption"] == look_caption.caption(WARM.feels_like_c, WARM.condition, badge_text)
    assert shown["caption"].startswith("Сейчас +17° · облачно · ")
    assert shown["feels_like_c"] == WARM.feels_like_c
    assert shown["condition"] == "clouds"
    assert shown["badge_text"] == badge_text
    # Баллы вещей — снимком: у вещи потом могут переопределить утепление, и пересчёт задним
    # числом описывал бы решение, которого подбор не принимал.
    assert shown["scores"], "баллы участников обязаны попасть в снимок"


async def test_snapshot_is_written_once_and_survives_a_weather_change(
    api: httpx.AsyncClient, sm: async_sessionmaker, wardrobe_on: None
) -> None:
    """Второе открытие в тот же день НЕ переписывает снимок, даже если погода стала другой.

    Это и есть требование владельца: «надо чтобы там было как показалось юзеру». Перезапись
    отвечала бы на другой вопрос — «что человек видел в последний раз», — и разбор поехал бы.
    """
    app.dependency_overrides[get_weather_provider] = lambda: _Weather(WARM)
    uid = await _user(sm, "+79995551102")
    await _wardrobe(api, uid)
    await api.get("/wardrobe/daily", headers=_auth(uid))

    first = (await _looks(sm, uid))[0]
    assert first.shown_as is not None
    caption_then, at_then = first.shown_as["caption"], first.shown_at

    # Погода развернулась на 18 градусов и сменила состояние — снимок обязан остаться прежним.
    # Кэш города чистится руками: снимок лежит в Валки час, и без сброса второй запрос получил бы
    # ту же тёплую погоду, то есть проверка молча выродилась бы в сравнение двух одинаковых
    # ответов и перестала бы что-либо запирать.
    await _forget_weather()
    app.dependency_overrides[get_weather_provider] = lambda: _Weather(CHILLY)
    second_body = (await api.get("/wardrobe/daily", headers=_auth(uid))).json()

    again = (await _looks(sm, uid))[0]
    assert again.shown_as is not None
    assert again.shown_as["caption"] == caption_then
    assert again.shown_at == at_then
    # А вот КЛИЕНТУ уходит уже свежий бадж: на экране подпись обязана обновляться, замораживается
    # только след для разбора. Если эти две вещи слипнутся, сломается либо экран, либо CRM.
    assert second_body["weather"]["condition"] == "snow"


async def test_no_weather_leaves_no_snapshot(
    api: httpx.AsyncClient, sm: async_sessionmaker, wardrobe_on: None
) -> None:
    """Погоды нет — подписи на экране тоже нет, и снимок остаётся пустым.

    Пустота здесь содержательна: она отличает «человек прочитал вот это» от «человеку не показали
    ничего». Подставить сюда пересчёт значило бы придумать строку, которой на экране не было.
    """

    class _Dead:
        async def fetch(self, *, lat: float, lon: float) -> WeatherSnapshot:
            raise RuntimeError("провайдер лёг")

    app.dependency_overrides[get_weather_provider] = lambda: _Dead()
    uid = await _user(sm, "+79995551103")
    await _wardrobe(api, uid)
    body = (await api.get("/wardrobe/daily", headers=_auth(uid))).json()

    assert body["looks"], "без погоды подбор идёт без отсева, а не пустеет"
    look = (await _looks(sm, uid))[0]
    assert look.shown_as is None
    assert look.shown_at is None


async def test_admin_sees_the_stored_line_not_a_recount(
    api: httpx.AsyncClient, sm: async_sessionmaker, wardrobe_on: None
) -> None:
    """Ручка CRM отдаёт СОХРАНЁННУЮ подпись, а не пересчитанную по погоде на момент просмотра.

    Проверяется сменой погоды между показом и просмотром: если бы ручка считала сама, строка
    поехала бы вслед за погодой — ровно то, чего владелец просил не делать.
    """
    app.dependency_overrides[get_weather_provider] = lambda: _Weather(WARM)
    uid = await _user(sm, "+79995551104")
    await _wardrobe(api, uid)
    await api.get("/wardrobe/daily", headers=_auth(uid))
    stored = (await _looks(sm, uid))[0].shown_as
    assert stored is not None

    async with sm() as s, s.begin():
        mod = User(phone="+79995551190", district="Вахитовский", city="Казань", is_moderator=True)
        s.add(mod)
        await s.flush()
        mod_id = mod.id

    app.dependency_overrides[get_weather_provider] = lambda: _Weather(CHILLY)
    r = await api.get("/admin/analytics/daily-looks?days=3", headers=_auth(mod_id))
    assert r.status_code == 200, r.text
    rows = [row for row in r.json() if row["user_id"] == uid]
    assert len(rows) == 1
    row = rows[0]
    assert row["caption"] == stored["caption"]
    assert row["condition"] == "clouds", "погода в CRM — та, что была на показе, а не сегодняшняя"
    assert row["shown_at"] is not None
    assert row["items"], "состав нужен для разбора"
    assert all(i["score"] is not None for i in row["items"]), "баллы приходят из снимка"
    # HR5 2026-10-19 (data M-5): фото чужих шкафов в CRM — в журнал просмотров.
    from app.models.admin_audit_log import AdminAuditLog
    from app.models.enums import AdminAuditAction

    async with sm() as s:
        views = (
            await s.scalars(
                select(AdminAuditLog).where(
                    AdminAuditLog.action == AdminAuditAction.WARDROBE_PHOTO_VIEW
                )
            )
        ).all()
    assert len(views) == 1 and views[0].moderator_id == mod_id
    assert views[0].reason is not None and views[0].reason.startswith("looks:")


async def test_admin_hides_frames_rendered_on_the_persons_own_photo(
    api: httpx.AsyncClient, sm: async_sessionmaker, wardrobe_on: None
) -> None:
    """Кадр примерки в CRM — только на готовой фигуре (наш сток). На своём фото человека он по
    согласию «доступен только самому пользователю» (security review 2026-09-04, HIGH-2).

    Три случая на одном юзере, который СЕЙЧАС на стоке: (1) кадр помечен как стоковый — отдаём;
    (2) помечен как «на своём фото» — прячем, хотя текущая фигура стоковая (тот самый опасный
    дрейф «своё фото → сток»); (3) легаси без отметки — ПРЯЧЕМ: пресетный ключ сейчас не
    исключает своего фото тогда (ревью 2026-09-04, N8). Легаси отдаётся только тому, кто фигуру
    никогда не выбирал — четвёртым случаем ниже.
    """
    from datetime import date

    from app.models.look import Look

    uid = await _user(sm, "+79995551105")
    async with sm() as s, s.begin():
        me = await s.get(User, uid)
        assert me is not None
        me.tryon_model_key = "models/m.png"  # готовая фигура прямо сейчас
        mod = User(phone="+79995551191", district="Вахитовский", city="Казань", is_moderator=True)
        s.add(mod)
        looks = [
            Look(
                user_id=uid,
                daily_on=date.today(),
                tryon_result_key="tryon/a.png",
                rendered_on_preset=True,
            ),
            Look(
                user_id=uid,
                daily_on=date.today(),
                tryon_result_key="tryon/b.png",
                rendered_on_preset=False,
            ),
            Look(
                user_id=uid,
                daily_on=date.today(),
                tryon_result_key="tryon/c.png",
                rendered_on_preset=None,
            ),
        ]
        s.add_all(looks)
        await s.flush()
        mod_id = mod.id
        ids = [lk.id for lk in looks]

    r = await api.get("/admin/analytics/daily-looks?days=3", headers=_auth(mod_id))
    assert r.status_code == 200, r.text
    by_id = {row["id"]: row for row in r.json() if row["user_id"] == uid}
    assert set(by_id) == set(ids)

    on_preset, on_own, legacy = (by_id[i] for i in ids)
    assert on_preset["frame_url"] and not on_preset["frame_hidden"]
    assert on_own["frame_url"] is None and on_own["frame_hidden"]
    assert legacy["frame_url"] is None and legacy["frame_hidden"]

    # Тот же юзер переключился на СВОЁ фото: помеченный стоковым — по-прежнему виден (отметка
    # сильнее текущей фигуры), легаси — по-прежнему спрятан.
    async with sm() as s, s.begin():
        me = await s.get(User, uid)
        assert me is not None
        me.tryon_model_key = "tryon-model/own.jpg"
    r = await api.get("/admin/analytics/daily-looks?days=3", headers=_auth(mod_id))
    by_id = {row["id"]: row for row in r.json() if row["user_id"] == uid}
    assert by_id[ids[0]]["frame_url"] and not by_id[ids[0]]["frame_hidden"]
    assert by_id[ids[2]]["frame_url"] is None and by_id[ids[2]]["frame_hidden"]

    # Четвёртый случай: человек фигуру никогда не выбирал (ключа нет) — рендер шёл на пресете по
    # умолчанию, своего фото у него не было, легаси-кадр показать безопасно.
    async with sm() as s, s.begin():
        me = await s.get(User, uid)
        assert me is not None
        me.tryon_model_key = None
    r = await api.get("/admin/analytics/daily-looks?days=3", headers=_auth(mod_id))
    by_id = {row["id"]: row for row in r.json() if row["user_id"] == uid}
    assert by_id[ids[2]]["frame_url"] and not by_id[ids[2]]["frame_hidden"]
