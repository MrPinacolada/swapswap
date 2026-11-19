"""Анкета «Твой мудборд» v4 (тест 4, SPEC мудборда v4 шаг 1): каталог, ответы, текст для модели,
профиль, фишки «не хочу» из границ, ручки `/style/v4`."""

from __future__ import annotations

import json

import httpx
import pytest
from redis.asyncio import Redis
from sqlalchemy import select
from sqlalchemy.dialects import postgresql
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import get_settings
from app.core.errors import AppError
from app.core.security import create_access_token
from app.models.shop import ShopProduct
from app.models.user import User
from app.services import style_dicts, style_feed, style_service, style_v4

SM = async_sessionmaker[AsyncSession]
C = style_v4.CATALOG


def _auth(uid: int) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_access_token(uid)}"}


async def _user(sm: SM, phone: str) -> int:
    async with sm() as s, s.begin():
        u = User(phone=phone, city="Казань")
        s.add(u)
        await s.flush()
        return u.id


def _order() -> list[str]:
    core = [s.id for s in C.styles.values() if s.core]
    rest = [s.id for s in C.styles.values() if not s.core]
    return core + rest


#: Ответы участницы 01 (выгрузка теста 17.11), приведённые к каталогу 18.11.
P01: dict = {
    "order": _order(),
    "r": {
        "T04": "try",
        "T08": "part",
        "T05": "mood",
        "T07": "no",
        "T09": "mood",
        "T02": "mood",
        "T14": "no",
        "T06": "try",
        "T03": "no",
        "T13": "mood",
        "T12": "no",
        "T10": "mood",
        "T01": "mood",
        "T11": "part",
        "T19": "mood",
        "T24": "no",
        "T17": "mood",
        "T20": "no",
        "T15": "mood",
        "T28": "no",
        "T25": "part",
        "T18": "mood",
        "T23": "mood",
        "T21": "mood",
        "T22": "yes",
        "T26": "part",
        "T27": "no",
        "T16": "try",
    },
    "tok": {
        "T05": {
            "пудровый": "yes",
            "платье в цветочек": "no",
            "блуза с бантом": "no",
            "кружево": "yes",
        },
        "T17": {"красный акцент": "yes", "джинсы": "yes", "тёмно-синий": "yes"},
        "T01": {"тонкий трикотаж": "yes", "прямые брюки": "no"},
    },
    "q": {
        "Q04": ["чувственность"],
        "Q07": ["выглядеть слишком милой", "выглядеть слишком строгой"],
    },
    "lim": {
        "skirt": ["мини"],
        "dress": ["мини", "до колена", "миди", "в пол"],
        "heel": ["низкий устойчивый"],
        "metal": ["и то и другое"],
        "cno": ["жёлтый", "фуксия"],
        "height": 160,
    },
}


# ── Каталог ───────────────────────────────────────────────────────────────────────────────────


def test_catalog_is_test_4() -> None:
    assert len(C.styles) == 28 and sum(s.core for s in C.styles.values()) == 14
    assert list(C.questions) == [f"Q0{i}" for i in range(1, 8)]
    assert C.questions["Q04"].max == 1 and len(C.colors) == 20
    assert {s.img for s in C.styles.values()} == {f"style4/T{i:02d}.jpg" for i in range(1, 29)}
    for s in C.styles.values():
        assert set(s.tags) <= style_dicts.AXES["styles"]


def test_v4_avoid_chips_load() -> None:
    v4 = {k for k in style_dicts.DICTS.avoid if k.startswith("v4_")}
    assert len(v4) == 30  # 8 длин/видов, 2 каблука, 20 цветов
    assert style_dicts.DICTS.avoid["v4_skirt_midi"].categories == frozenset({"BOTTOMS_SKIRTS"})
    assert style_dicts.DICTS.avoid["v4_skirt_all"].whole


# ── Ответы ────────────────────────────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "patch",
    [
        {"r": {"T99": "yes"}},
        {"r": {"T01": "maybe"}},
        {"tok": {"T01": {"нет такого слова": "yes"}}},
        {"tok": {"T01": {"водолазка": "perhaps"}}},
        {"q": {"Q04": ["свежесть", "лёгкость"]}},  # один ответ
        {"q": {"Q01": ["не из списка"]}},
        {"lim": {"skirt": ["мини", "не ношу"]}},
        {"lim": {"heel": ["низкий устойчивый", "высокий"]}},
        {"lim": {"cwant": ["жёлтый"], "cno": ["жёлтый"]}},
        {"lim": {"height": 300}},
        {"open": "пиши на test@mail.ru"},
        {"order": ["T01"]},
    ],
)
def test_bad_answers_are_rejected(patch: dict) -> None:
    with pytest.raises(AppError):
        style_v4.merge(None, patch)


def test_order_is_set_once_and_answers_merge() -> None:
    a = style_v4.merge(None, {"order": _order(), "r": {"T01": "yes"}})
    reversed_core = list(reversed(_order()[:14])) + _order()[14:]
    a = style_v4.merge(a, {"order": reversed_core, "r": {"T02": "no"}})
    assert a["order"] == _order() and a["r"] == {"T01": "yes", "T02": "no"}
    assert style_v4.next_style(a) == next(s for s in _order() if s not in ("T01", "T02"))
    a = style_v4.merge(a, {"r": {"T01": None}})
    assert "T01" not in a["r"]


# ── Текст для модели ──────────────────────────────────────────────────────────────────────────


def test_text_is_test_4() -> None:
    a = style_v4.merge(None, P01)
    t = style_v4.main_text(a)
    assert t.startswith("Ты арт-директор модного журнала и мой личный стилист. Я прикладываю шесть")
    assert "Стили, которые я назвала своими:\n— Нулевые (Y2K): розовый, голубой, серебро," in t
    # «Под настроение» без отметок — только название; с отметками — только отмеченное, в её порядке.
    assert "\n— Утилитарный\n" in t
    assert "— Французский шик: красный акцент, джинсы, тёмно-синий\n" in t
    assert "— Нежная романтика: пудровый, кружево; не моё — платье в цветочек, блуза с бантом" in t
    assert "Чего я точно не хочу: выглядеть слишком милой; выглядеть слишком строгой." in t
    assert t.endswith(
        "Юбки ношу: мини.\nПлатья ношу: мини, до колена, миди, в пол.\nКаблук: низкий устойчивый.\n"
        "Украшения: и серебро, и золото.\nЦвета, которые не надену: жёлтый, фуксия.\nРост 160 см.\n"
    )


def test_plan_text_three_boards_and_photos() -> None:
    a = style_v4.merge(None, P01)
    with_photo = style_v4.plan_text(a, ("face1", "body"))
    assert "какие три мудборда" in with_photo and "Пока ничего не рисуй" in with_photo
    assert "1 — лицо прямо; 2 — фигура в полный рост" in with_photo
    assert "Самое важное — сходство" in with_photo
    no_photo = style_v4.plan_text(a, ())
    assert "Самое важное — сходство" not in no_photo and "на манекене" in no_photo
    assert "Я прикладываю" not in no_photo


def test_clash_drops_words_against_limits() -> None:
    a = style_v4.merge(None, {"r": {"T11": "yes"}, "lim": {"dress": ["мини"]}})
    assert "длинное платье" not in style_v4.main_text(a)
    b = style_v4.merge(None, {"r": {"T11": "yes"}})
    assert "длинное платье" in style_v4.main_text(b)


def test_bounds_line_and_try_text() -> None:
    a = style_v4.merge(None, P01)
    line = style_v4.bounds_line(a)
    assert "юбки только мини" in line and "никаких шпилек" in line and "жёлтый, фуксия" in line
    assert style_v4.bounds_line(style_v4.empty()) == ""
    assert "Стили, которые я назвала не моими, не бери." in style_v4.try_text(a)


# ── Профиль ───────────────────────────────────────────────────────────────────────────────────


def test_profile_from_p01() -> None:
    p = style_v4.compute(style_v4.merge(None, P01))
    tags = [t for t, _ in p.axes["styles"]]
    assert "BOLD" in tags  # её единственный «свой» стиль не тонет в «под настроение»
    fams = [c["family"] for c in p.palette]
    assert "PINK" in fams and "YELLOW" not in fams  # «фуксия» не отменяет розовый, жёлтый — да
    assert set(p.avoid) == {
        "v4_skirt_midi",
        "v4_skirt_long",
        "v4_high_heels",
        "v4_color_11",
        "v4_color_17",
    }
    assert p.words[0] == "Нулевые (Y2K)"


def test_not_worn_and_no_heel() -> None:
    a = style_v4.merge(None, {"lim": {"skirt": ["не ношу"], "heel": ["без каблука"]}})
    assert style_v4.avoid_keys(a) == ["v4_skirt_all", "heels"]


# ── «Не хочу» из границ ───────────────────────────────────────────────────────────────────────


def test_length_chip_hits_skirts_not_trousers() -> None:
    chip = style_dicts.DICTS.avoid["v4_skirt_midi"]
    midi = {"length": "MIDI"}
    assert style_dicts.avoid_hit(
        chip, attrs=midi, title="Юбка", group="BOTTOMS", category="BOTTOMS_SKIRTS"
    )
    assert not style_dicts.avoid_hit(
        chip, attrs=midi, title="Брюки", group="BOTTOMS", category="BOTTOMS_PANTS"
    )
    assert not style_dicts.avoid_hit(chip, attrs=midi, title="Юбка", group="BOTTOMS", category=None)


def test_color_and_heel_chips() -> None:
    yellow = style_dicts.DICTS.avoid["v4_color_11"]
    assert yellow.axis == "color"
    assert style_dicts.avoid_hit(
        yellow, attrs={"color_primary": "YELLOW"}, title="Топ", group="TOPS"
    )
    fuchsia = style_dicts.DICTS.avoid["v4_color_17"]
    assert fuchsia.axis is None and style_dicts.avoid_hit(
        fuchsia, attrs={}, title="Платье фуксия", group="DRESSES"
    )
    heels = style_dicts.DICTS.avoid["v4_high_heels"]
    assert style_dicts.avoid_hit(heels, attrs=None, title="Туфли на шпильке", group="FOOTWEAR")
    assert not style_dicts.avoid_hit(heels, attrs=None, title="Лоферы", group="FOOTWEAR")


def test_avoid_sql_uses_category_and_color() -> None:
    expr = style_feed.avoid_sql(["v4_skirt_midi", "v4_color_11", "v4_skirt_all"])
    assert expr is not None
    sql = str(select(ShopProduct.id).where(expr).compile(dialect=postgresql.dialect()))
    assert "category_key IN" in sql and "color_primary" in sql


# ── Ручки ─────────────────────────────────────────────────────────────────────────────────────


async def _lens(uid: int) -> dict | None:
    r = Redis.from_url(get_settings().redis_url, decode_responses=True)
    try:
        raw = await r.get(style_service.lens_key(uid))
    finally:
        await r.aclose()
    return json.loads(raw) if raw else None


async def test_v4_flow(api: httpx.AsyncClient, sm: SM) -> None:
    uid = await _user(sm, "+79990094101")
    h = _auth(uid)
    st = (await api.get("/style/v4", headers=h)).json()
    assert len(st["catalog"]["styles"]) == 28 and st["catalog"]["styles"][0]["img"].endswith(
        "style4/T01.jpg"
    )
    assert st["styles_done"] is False and st["profile"] is None

    st = (
        await api.put(
            "/style/v4/answers", headers=h, json={"order": _order(), "r": {_order()[0]: "yes"}}
        )
    ).json()
    assert st["next_style"] == _order()[1] and st["profile"] is None

    rest = {sid: "mood" for sid in _order()[1:]}
    st = (
        await api.put("/style/v4/answers", headers=h, json={"r": rest, "lim": {"skirt": ["мини"]}})
    ).json()
    assert st["styles_done"] is True and st["next_style"] is None and st["profile"] is not None
    lens = await _lens(uid)
    assert lens is not None and "v4_skirt_midi" in lens["avoid"]

    r = await api.put("/style/v4/answers", headers=h, json={"r": {"T99": "yes"}})
    assert r.status_code == 422 and r.json()["error"] == "style_v4_invalid"
    r = await api.put("/style/v4/answers", headers=h, json={"x": 1})
    assert r.status_code == 422
