"""SWAP 2.0, волна 3, шаги 2–3 (`14-wave3-spec.md`): расчёт профиля из прежней анкеты, лупа, «Что
учитываю». Ручки самой анкеты сняты шагом 7 мудборда v4 — профиль прошедших её считается так же."""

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
    assert {k for k in DICTS.avoid if not k.startswith("v4_")} == {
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


# ── «Что учитываю в образах» (4.4) ────────────────────────────────────────────────────────────


async def test_explain_has_no_date_and_hides_empty_rows(api: httpx.AsyncClient, sm: SM) -> None:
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
    async with sm() as s, s.begin():
        await style_service.seed_legacy_profile(
            s, None, uid, {"boards": {"3": "like"}, "avoid": ["heels"]}
        )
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
