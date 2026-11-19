"""Структура замысла мудбордов v4 (`SPEC.md` шаг 2.2) — наследница разбора коллажа (SPEC-3, шаг 14).

Держит: схема закрыта и о человеке ни поля (кроме вердикта по её фото); списки — словарь
каталога; отзыв «Моё лицо» стирает прежний разбор сборок с её лицом, остальные не трогает.
"""

from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.models.new_accent import MoodBuild
from app.models.user import User
from app.services import auth_service, shop_attr_lexicon, shop_features
from app.services.mood import plan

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


def test_schema_says_nothing_about_her() -> None:
    keys = _keys(plan.SCHEMA)
    assert not [k for k in keys if any(p in k.lower() for p in _PERSON)]
    # О её фото — только «годится ли» из закрытого списка, без описания внешности.
    photo = plan.SCHEMA["properties"]["photos"]["items"]
    assert set(photo["properties"]) == {"slot", "verdict"}
    assert photo["properties"]["verdict"]["enum"] == list(plan.PHOTO_VERDICTS)


def test_lists_match_the_catalog_vocabulary() -> None:
    assert set(plan.COLORS) == set(shop_features.COLOR_RU)
    fits = shop_attr_lexicon._ALLOWED[shop_attr_lexicon.AXIS_FIT]
    sils = shop_attr_lexicon._ALLOWED[shop_attr_lexicon.AXIS_SILHOUETTE]
    assert set(plan.ITEM_AXES["fit"]) == set(fits)
    assert set(plan.ITEM_AXES["silhouette"]) == set(sils)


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
