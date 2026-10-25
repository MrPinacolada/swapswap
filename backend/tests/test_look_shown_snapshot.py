"""Снимок «что увидел человек» под кадром образа дня (owner 2026-09-04) в разборе CRM.

Подпись под карточкой пересчитывалась на каждом открытии по свежей погоде, а разбор в CRM идёт
спустя дни, когда той погоды уже нет нигде. Снимок писала выдача 1.x (`/wardrobe/daily`), снятая
вместе с линией Даром 25.10; CRM по-прежнему читает сохранённое и кадры на своём фото прячет.
"""

from __future__ import annotations

import io

import httpx
import pytest
from PIL import Image
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.api.deps import get_daily_render_enqueuer, get_weather_provider
from app.core.config import get_settings
from app.core.security import create_access_token
from app.main import app
from app.models.look import Look
from app.models.user import User
from app.models.wardrobe_item import WardrobeItem
from app.services.weather import WeatherSnapshot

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


async def test_admin_sees_the_stored_line_not_a_recount(
    api: httpx.AsyncClient, sm: async_sessionmaker, wardrobe_on: None
) -> None:
    """Ручка CRM отдаёт СОХРАНЁННУЮ подпись, а не пересчитанную по погоде на момент просмотра.

    Снимок писала выдача образов дня 1.x (`/wardrobe/daily`, снята 25.10), поэтому он кладётся в
    строку напрямую. Погода при просмотре другая: если бы ручка считала сама, строка поехала бы
    вслед за ней — ровно то, чего владелец просил не делать.
    """
    from datetime import UTC, date, datetime

    from app.models.enums import LookSlot
    from app.models.look_item import LookItem

    uid = await _user(sm, "+79995551104")
    await _add(api, uid, "TOPS", "LIGHT")
    async with sm() as s, s.begin():
        q = select(WardrobeItem.id).where(WardrobeItem.user_id == uid)
        wid = int((await s.scalars(q)).one())
        stored = {
            "caption": "Сейчас +18°, облачно",
            "condition": "clouds",
            "temp_c": 18.0,
            "scores": {str(wid): 0.7},
        }
        lk = Look(
            user_id=uid,
            daily_on=date.today(),
            shown_at=datetime.now(UTC),
            shown_as=stored,
        )
        s.add(lk)
        await s.flush()
        s.add(LookItem(look_id=lk.id, wardrobe_item_id=wid, slot=LookSlot.TOP))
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
