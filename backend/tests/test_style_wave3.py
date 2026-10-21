"""SWAP 2.0, волна 3, шаги 2–3 (`14-wave3-spec.md`): мудборд-анкета, расчёт профиля, лупа."""

from __future__ import annotations

import json

import httpx
import pytest
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import get_settings
from app.core.security import create_access_token
from app.models.user import User
from app.services import style_profile, style_service
from app.services.style_dicts import AXES, DICTS

SM = async_sessionmaker[AsyncSession]


def _auth(uid: int) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_access_token(uid)}"}


@pytest.fixture
def accent_on(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_settings(), "new_accent_enabled", True)


async def _user(sm: SM, phone: str) -> int:
    async with sm() as s, s.begin():
        u = User(phone=phone, city="Казань")
        s.add(u)
        await s.flush()
        return u.id


# ── Словари ───────────────────────────────────────────────────────────────────────────────────


def test_dictionaries_are_whole_and_in_the_axis_vocabulary() -> None:
    assert len(DICTS.first) == 10 and len(DICTS.refine) == 4
    assert sorted(DICTS.first + DICTS.refine) == sorted(DICTS.boards) == list(range(1, 15))
    for b in DICTS.boards.values():
        assert b.names and b.palette
        for axis, codes in b.axes.items():
            assert set(codes) <= AXES[axis]
    assert len(DICTS.colors) == 16 and len(DICTS.words) == 10 and len(DICTS.venus) == 12
    assert set(DICTS.avoid) == {
        "mini",
        "rhinestones",
        "neon",
        "ruffles",
        "oversize",
        "heels",
        "prints",
    }


def test_venus_and_board_copy_has_no_forecast_words() -> None:
    banned = ("принес", "привлеч", "сегодня тебе", "прогноз", "удач", "судьб")
    texts = [v.text.lower() for v in DICTS.venus.values()]
    texts += [n.lower() for b in DICTS.boards.values() for n in b.names]
    assert not [t for t in texts for w in banned if w in t]
    assert not [t for t in texts if "—" in t]  # без длинного тире в копии


# ── Расчёт ────────────────────────────────────────────────────────────────────────────────────


def test_me_outweighs_pretty() -> None:
    p = style_profile.compute(
        {"boards": {"1": "like", "3": "like"}, "status": {"1": "pretty", "3": "me"}}
    )
    assert p.top_board == 3 and p.words[0] == DICTS.boards[3].names[0]
    assert p.axes["styles"][0][0] == "ROMANTIC"


def test_one_rejected_board_forbids_nothing() -> None:
    base = {"boards": {"3": "like"}, "status": {"3": "me"}}
    one_no = {**base, "boards": {"3": "like", "9": "no"}}
    assert style_profile.compute(one_no).axes == style_profile.compute(base).axes


def test_features_of_liked_boards_are_never_penalised() -> None:
    """«Однотон» есть на любимой доске — ✕ на двух чужих его не штрафует."""
    p = style_profile.compute(
        {"boards": {"3": "like", "8": "no", "9": "no"}, "status": {"3": "me"}}
    )
    assert p.axes["print"][0][0] == "SOLID"


def test_explicit_colors_come_first_and_name_the_palette() -> None:
    p = style_profile.compute(
        {"boards": {"3": "like"}, "colors": ["graphite", "bordeaux"], "words": ["gentle"]}
    )
    assert [c["family"] for c in p.palette[:2]] == ["GREY", "RED"]
    assert p.words == [DICTS.boards[3].names[0], "Нежная", "Тёплый графит"]


def test_no_words_takes_the_word_of_the_top_style() -> None:
    p = style_profile.compute({"boards": {"10": "like"}, "status": {"10": "me"}})
    assert len(p.words) == 3 and p.words[1] in {w.word for w in DICTS.words.values()}


def test_meh_reasons_change_what_they_promise() -> None:
    base = {
        "boards": {"3": "like", "11": "like"},
        "status": {"3": "me", "11": "want"},
        "colors": ["graphite"],
    }
    p = style_profile.compute(base)
    mood = style_profile.compute({**base, "meh": ["mood"]})
    assert mood.words[0] == DICTS.boards[11].names[0] != p.words[0]
    colors = style_profile.compute({**base, "meh": ["colors"]})
    assert [c["family"] for c in colors.palette] == ["GREY"]  # только её явный цвет
    items = style_profile.compute({**base, "meh": ["items"]})
    assert items.axes == p.axes and items.words == p.words


def test_words_override_and_lens_size() -> None:
    p = style_profile.compute(
        {"boards": {"3": "like"}, "words_override": {"2": "Уверенная"}, "avoid": ["mini"]}
    )
    assert p.words[1] == "Уверенная"
    lens = style_profile.lens(p)
    assert lens["avoid"] == ["mini"] and len(json.dumps(lens)) < 2048


# ── Ручки ─────────────────────────────────────────────────────────────────────────────────────


async def _lens(uid: int) -> dict[str, object] | None:
    r = Redis.from_url(get_settings().redis_url, decode_responses=True)
    try:
        raw = await r.get(style_service.lens_key(uid))
    finally:
        await r.aclose()
    return json.loads(raw) if raw else None


async def test_style_closed_outside_2_0(api: httpx.AsyncClient, sm: SM) -> None:
    uid = await _user(sm, "+79990094001")
    assert (await api.get("/style", headers=_auth(uid))).status_code == 404


async def test_questionnaire_flow(api: httpx.AsyncClient, sm: SM, accent_on: None) -> None:
    uid = await _user(sm, "+79990094002")
    h = _auth(uid)
    st = (await api.get("/style", headers=h)).json()
    assert st["stage"] == "empty" and st["total"] == 10 and len(st["deck"]) == 10
    assert st["deck"][0]["img"].startswith("/style/img/board-")

    await api.put("/style/answers", headers=h, json={"boards": {"3": "like", "9": "no"}})
    st = (await api.put("/style/answers", headers=h, json={"boards": {"11": "like"}})).json()
    assert st["answers"]["boards"] == {"3": "like", "9": "no", "11": "like"}  # слияние по доске
    assert st["stage"] == "partial" and st["seen"] == 3 and st["profile"] is None

    # «не хочу» и явные цвета действуют сразу, до «Собрать».
    await api.put("/style/answers", headers=h, json={"avoid": ["mini"], "colors": ["graphite"]})
    assert await _lens(uid) == {"families": ["GREY"], "axes": {}, "avoid": ["mini"]}

    r = await api.post("/style/complete", headers=h)
    assert r.status_code == 200
    built = r.json()
    assert built["stage"] == "built" and len(built["profile"]["words"]) == 3
    assert built["profile"]["avoid"] == [{"key": "mini", "label": "Мини", "detect": "attr"}]
    lens = await _lens(uid)
    assert lens is not None and lens["axes"] and lens["avoid"] == ["mini"]

    assert (await api.delete("/style/profile", headers=h)).status_code == 204
    assert (await api.get("/style", headers=h)).json()["stage"] == "empty"
    assert await _lens(uid) is None


async def test_bad_answers_are_rejected(api: httpx.AsyncClient, sm: SM, accent_on: None) -> None:
    uid = await _user(sm, "+79990094003")
    h = _auth(uid)
    for body in (
        {"boards": {"99": "like"}},
        {"words": ["nonsense"]},
        {"colors": ["rainbow"]},
        {"animal": "dragon"},
        {"refine": {"plant": "cactus"}},
    ):
        r = await api.put("/style/answers", headers=h, json=body)
        assert r.status_code == 422, body
    r = await api.put(
        "/style/answers", headers=h, json={"words_override": {"1": "пиши на test@mail"}}
    )
    assert r.status_code == 422 and r.json()["error"] == "style_bad_word"
    assert (await api.post("/style/complete", headers=h)).status_code == 409


async def test_none_of_these_clears_avoid(api: httpx.AsyncClient, sm: SM, accent_on: None) -> None:
    uid = await _user(sm, "+79990094004")
    h = _auth(uid)
    r = await api.put("/style/answers", headers=h, json={"avoid": ["mini", "none"]})
    assert r.json()["answers"]["avoid"] == ["none"]


async def test_images_are_public_and_immutable(api: httpx.AsyncClient) -> None:
    name = DICTS.boards[1].img
    r = await api.get(f"/style/img/{name}")
    assert r.status_code == 200 and "immutable" in r.headers["cache-control"]
    assert (await api.get("/style/img/..%2Fextras.json")).status_code == 404
    assert (await api.get("/style/img/nope.jpg")).status_code == 404


# ── «Что учитываю в образах» (4.4) ────────────────────────────────────────────────────────────


async def test_explain_has_no_date_and_hides_empty_rows(
    api: httpx.AsyncClient, sm: SM, accent_on: None
) -> None:
    uid = await _user(sm, "+79990094005")
    h = _auth(uid)
    empty = (await api.get("/style/explain", headers=h)).json()
    assert empty["palette"] == [] and empty["words"] == [] and empty["sign"] is None
    assert empty["avoid"] == [] and empty["city"] == "Казань"

    async with sm() as s, s.begin():
        u = await s.get(User, uid)
        assert u is not None
        u.birth_day, u.birth_month, u.birth_year = 5, 11, 1994
        u.sun_sign, u.venus_sign = "scorpio", "libra"
    await api.put("/style/answers", headers=h, json={"boards": {"3": "like"}, "avoid": ["heels"]})
    await api.post("/style/complete", headers=h)
    got = (await api.get("/style/explain", headers=h)).json()
    assert got["sign"] == "Скорпион, Венера в Весах"
    assert len(got["words"]) == 3 and got["palette"]
    assert got["avoid"] == [{"key": "heels", "label": "Каблуки", "detect": "stem"}]
    raw = json.dumps(got, ensure_ascii=False)
    assert "1994" not in raw and "birth" not in raw  # даты нет никогда


# ── Аналитика: знак не уходит ни под каким ключом (1.4) ───────────────────────────────────────


def test_sign_values_are_banned_from_props() -> None:
    from app.services import analytics

    assert analytics.prop_value_forbidden({"note": "Скорпион, Венера в Весах"})
    assert analytics.prop_value_forbidden({"k": "scorpio"})
    assert analytics.prop_value_forbidden({"k": "во Льве"})
    assert not analytics.prop_value_forbidden({"surface": "feed", "city": "Казань", "n": 3})
    # Гейт tester 21.10 (L-12): обходы закрыты, а обычные слова — не знаки.
    assert analytics.prop_value_forbidden({"k": "sign:scorpio"})
    assert analytics.prop_value_forbidden({"k": ["feed", {"x": "Деву"}]})
    assert analytics.prop_value_forbidden({"k": "\u264f\ufe0e"})
    assert analytics.prop_value_forbidden({"k": "между Овном и Тельцом"})
    assert not analytics.prop_value_forbidden({"k": "девушка в весеннем пальто", "s": "leopard"})
    with pytest.raises(ValueError, match="zodiac"):
        analytics.emit(None, "catalog_fill", props={"reason": "Дева"})  # type: ignore[arg-type]


def test_wave3_client_events_are_closed() -> None:
    from app.services import analytics

    schemas = analytics.CLIENT_PROP_SCHEMAS
    for ev in (
        "client:stars_card_open",
        "client:mood_meh",
        "client:mood_word_change",
        "client:style_source_change",
        "client:style_feed_open",
        "client:tryon_bg_start",
    ):
        assert ev in analytics.CLIENT_EVENT_ALLOWLIST and ev in schemas
    rule = schemas["client:mood_meh"].keys["reasons"]
    assert rule.fullmatch("colors,mood") and not rule.fullmatch("colors,scorpio")  # type: ignore[union-attr]


async def test_built_profile_offers_word_alternatives(
    api: httpx.AsyncClient, sm: SM, accent_on: None
) -> None:
    uid = await _user(sm, "+79990094006")
    h = _auth(uid)
    await api.put(
        "/style/answers",
        headers=h,
        json={"boards": {"3": "like", "11": "like"}, "status": {"3": "me"}, "words": ["gentle"]},
    )
    prof = (await api.post("/style/complete", headers=h)).json()["profile"]
    alts = prof["alternatives"]
    assert set(alts) == {"1", "2", "3"}
    for slot, word in zip(("1", "2", "3"), prof["words"], strict=False):
        assert word not in alts[slot] and len(alts[slot]) <= 5
    assert alts["1"]  # имена её досок


async def test_board_keys_only_from_the_dictionary(
    api: httpx.AsyncClient, sm: SM, accent_on: None
) -> None:
    """Гейты 21.10 (security M-3, L-1): ключи досок и статусов — только номера досок словаря;
    иначе тысячи ключей копились в JSONB, а «²» или 5000 цифр давали 500."""
    h = _auth(await _user(sm, "+79990094090"))
    for body in (
        {"status": {"100000": "me"}},
        {"boards": {"\u00b2": "like"}},
        {"boards": {"1" * 5000: "like"}},
        {"status": {"999": "me"}},
    ):
        r = await api.put("/style/answers", headers=h, json=body)
        assert r.status_code == 422, (body, r.status_code)
    ok = await api.put("/style/answers", headers=h, json={"status": {"3": "me"}})
    assert ok.status_code == 200


async def test_plant_and_place_do_not_overwrite_each_other(
    api: httpx.AsyncClient, sm: SM, accent_on: None
) -> None:
    """Гейт tester 21.10 (M-5): «Растение» и «Место» уходят отдельными запросами."""
    h = _auth(await _user(sm, "+79990094091"))
    plant = sorted(style_service._KEYS["plants"])[0]
    place = sorted(style_service._KEYS["places"])[0]
    await api.put("/style/answers", headers=h, json={"refine": {"plant": plant}})
    st = (await api.put("/style/answers", headers=h, json={"refine": {"place": [place]}})).json()
    assert st["answers"]["refine"] == {"plant": plant, "place": [place]}


async def test_two_first_answers_at_once_both_land(
    api: httpx.AsyncClient, sm: SM, accent_on: None
) -> None:
    """Гейт tester 21.10 (L-1): первые ответы приходят разом — строка профиля создаётся без
    гонки на первичном ключе (было 500)."""
    import asyncio

    h = _auth(await _user(sm, "+79990094092"))
    a, b = await asyncio.gather(
        api.put("/style/answers", headers=h, json={"boards": {"3": "like"}}),
        api.put("/style/answers", headers=h, json={"avoid": ["mini"]}),
    )
    assert (a.status_code, b.status_code) == (200, 200)
    st = (await api.get("/style", headers=h)).json()
    assert st["answers"]["boards"] == {"3": "like"} and st["answers"]["avoid"] == ["mini"]
