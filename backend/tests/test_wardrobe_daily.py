"""§3.3 «Образ дня»: слейт на день через HTTP.

Правила комбинирования проверяются в `test_outfit_service.py` напрямую — здесь заперто то, что
видно только на уровне запроса: слейт не меняется в течение дня, ежедневные подсказки не лезут в
лукбук и не съедают кап сохранённых образов, а отсутствие погоды не ломает выдачу.
"""

from __future__ import annotations

import io
from datetime import UTC, date, datetime

import httpx
import pytest
from PIL import Image
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.core.config import get_settings
from app.core.security import create_access_token
from app.models.enums import WardrobeSourceType
from app.models.look import Look
from app.models.look_item import LookItem
from app.models.user import User
from app.models.wardrobe_item import WardrobeItem
from app.services import daily_look_service, geo


def _auth(user_id: int) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_access_token(user_id)}"}


def _jpeg() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (60, 60), (200, 180, 160)).save(buf, format="JPEG")
    return buf.getvalue()


@pytest.fixture
def enable_wardrobe(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_settings(), "wardrobe_enabled", True)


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


async def test_slate_renders_run_one_at_a_time_per_user(monkeypatch: pytest.MonkeyPatch) -> None:
    """Инцидент 2026-08-25: лента ставила все свои образы на отрисовку разом, ARQ гнал их
    параллельно, и все они попадали в ОДНУ внешнюю очередь fashn. Замер той ночи: один и тот же
    кадр, та же вещь, тот же режим — 22,1с в одиночку против больше 60с втроём. Третья цепочка не
    уложилась в бюджет, была брошена в статусе `processing`, и провайдер всё равно списал за неё
    кредит. Заплатили за результат, который выкинули.

    Здесь заперто ровно это: пока чья-то цепочка идёт, вторая НЕ начинает работу, а возвращается
    в очередь с отсрочкой. Ждать в занятом слоте воркера нельзя — он держит всю очередь.

    Шаги после кадра (учёт утра, видео недели) ходят в базу через `SessionFactory`, то есть по
    `DATABASE_URL` процесса, а не по тестовой базе: в preflight его нет, и тест падал на
    подключении (26.10). Лок к ним отношения не имеет — глушим.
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

    async def _no_db(*_a: object, **_k: object) -> None:
        return None

    monkeypatch.setattr(mod, "_count_opening", _no_db)
    monkeypatch.setattr(mod, "_maybe_week_video", _no_db)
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

# ── D-125: разовый анонс образа дня тем, у кого шкаф пустой ──────────────────────────────────


# ── SWAP 2.0, волна 1 (§5.1): шов со «Сегодня» ──────────────────────────────────────────────


async def test_week_look_is_the_days_look_and_onboarding_look_counts_as_shown(
    sm: async_sessionmaker,
) -> None:
    """Образ недели заменяет образ дня, а не становится вторым (architect 8). Образ входа — без
    `daily_on`, но его состав уже «показан»: иначе на второй день человеку собрали бы ровно то, в
    чём он себя уже видел."""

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
