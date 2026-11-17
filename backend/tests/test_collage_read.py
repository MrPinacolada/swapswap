"""Разбор коллажа (SPEC-3, шаг 14, C3; юр-гейт 17.11).

Держит: схема проверки закрыта и о человеке ни поля; списки совпадают со словарём каталога; сервер
отбрасывает всё, чего нет в списках, и режет число вещей; отзыв «Моё лицо на коллаже» стирает
разбор сборок с её лицом, остальные не трогает.
"""

from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.models.new_accent import MoodBuild
from app.models.user import User
from app.services import auth_service, shop_attr_lexicon, shop_features
from app.services.mood import prompt

SM = async_sessionmaker[AsyncSession]
_PERSON = ("age", "body", "face", "skin", "hair", "ethnic", "weight", "height", "person")


def _keys(schema: object) -> set[str]:
    out: set[str] = set()
    if isinstance(schema, dict):
        for k, v in schema.items():
            if k == "properties" and isinstance(v, dict):
                out |= set(v)
            out |= _keys(v)
    elif isinstance(schema, list):
        for v in schema:
            out |= _keys(v)
    return out


def test_schema_is_closed_and_says_nothing_about_her() -> None:
    keys = _keys(prompt.CHECK_SCHEMA)
    assert not [k for k in keys if any(p in k.lower() for p in _PERSON)]
    item = prompt.CHECK_SCHEMA["properties"]["items"]["items"]
    assert item["additionalProperties"] is False
    assert set(item["required"]) == set(item["properties"])
    assert prompt.CHECK_SCHEMA["additionalProperties"] is False


def test_lists_match_the_catalog_vocabulary() -> None:
    assert set(prompt.READ_COLORS) == set(shop_features.COLOR_RU)
    fits = shop_attr_lexicon._ALLOWED[shop_attr_lexicon.AXIS_FIT]
    sils = shop_attr_lexicon._ALLOWED[shop_attr_lexicon.AXIS_SILHOUETTE]
    assert set(prompt.READ_FITS) - {"NONE"} == set(fits)
    assert set(prompt.READ_SILHOUETTES) - {"NONE"} == set(sils)


def test_reading_drops_everything_off_the_lists() -> None:
    raw = {
        "items": [
            {"group": "OUTERWEAR", "color": "BEIGE", "fit": "LOOSE", "silhouette": "STRAIGHT"},
            {"group": "FACE", "color": "BEIGE", "fit": "NONE", "silhouette": "NONE"},
            {"group": "BOTTOMS", "color": "TEAL", "fit": "NONE", "silhouette": "NONE"},
            {"group": "FOOTWEAR", "color": "BLACK", "fit": "TIGHT", "silhouette": "x", "age": 30},
            "junk",
        ]
        + [{"group": "TOPS", "color": "WHITE", "fit": "NONE", "silhouette": "NONE"}] * 20,
        "palette": ["BEIGE", "BEIGE", "SKIN", "BLACK", "GREY", "BROWN", "RED", "PINK"],
        "hair": "dark",
    }
    got = prompt.collage_read(raw)
    assert got is not None and set(got) == {"items", "palette"}
    assert got["items"][0] == {
        "group": "OUTERWEAR",
        "color": "BEIGE",
        "fit": "LOOSE",
        "silhouette": "STRAIGHT",
    }
    assert got["items"][1] == {
        "group": "FOOTWEAR",
        "color": "BLACK",
        "fit": "NONE",
        "silhouette": "NONE",
    }
    assert len(got["items"]) == prompt.READ_ITEMS_MAX
    assert got["palette"] == ["BEIGE", "BLACK", "GREY", "BROWN", "RED"]
    assert prompt.collage_read({"items": [], "palette": []}) is None


async def test_face_revoke_erases_reading_of_face_builds_only(sm: SM) -> None:
    async with sm() as s, s.begin():
        u = User(
            phone="+79990700001", city="Казань", trans_border_consent=True, mood_face_consent=True
        )
        s.add(u)
        await s.flush()
        uid = u.id
        read = {"items": [], "palette": ["BEIGE"]}
        for face in (True, False):
            s.add(
                MoodBuild(
                    user_id=uid,
                    req_id=str(uuid.uuid4()),
                    trigger="first",
                    status="done",
                    face_used=face,
                    collage_read=read,
                )
            )
    await auth_service.set_mood_face_consent(sm, user_id=uid, granted=False, version="t")
    async with sm() as s:
        rows = (await s.scalars(select(MoodBuild).where(MoodBuild.user_id == uid))).all()
    assert {r.face_used: r.collage_read for r in rows} == {True: None, False: read}
