"""§3.3: выбор модели, на которой рендерятся карточки образа дня.

Здесь заперто не «эндпоинт отвечает 200», а три свойства, каждое из которых стоит денег или
приватности: до выбора мы не рендерим и не платим; чужое фото не попадает в общий бакет; уход с
личного фото на общую фигуру уносит снимок тела из хранилища.
"""

from __future__ import annotations

import io

import httpx
import pytest
from PIL import Image
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.core.config import get_settings
from app.core.security import create_access_token
from app.models.user import User
from app.services import model_presets
from app.services.storage import MemoryStorageProvider


def _auth(user_id: int) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_access_token(user_id)}"}


def _jpeg() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (900, 1600), (180, 170, 170)).save(buf, "JPEG")
    return buf.getvalue()


@pytest.fixture
def enable_wardrobe(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_settings(), "wardrobe_enabled", True)


async def _user(sm: async_sessionmaker, phone: str) -> int:
    async with sm() as s, s.begin():
        # Своё фото тела уходит на проверку за рубеж (2.0, §2.3): без согласия ручка отвечает 403.
        u = User(phone=phone, district="Хамовники", city="Москва", trans_border_consent=True)
        s.add(u)
        await s.flush()
        return u.id


async def _key_of(sm: async_sessionmaker, uid: int) -> str | None:
    async with sm() as s:
        return (await s.scalar(select(User.tryon_model_key).where(User.id == uid))) or None


async def test_catalog_is_offered_before_anything_is_chosen(
    api: httpx.AsyncClient, sm: async_sessionmaker, enable_wardrobe: None
) -> None:
    """До выбора карточки на теле не рендерятся — ни денег, ни чужой фигуры, которую не выбирали."""
    uid = await _user(sm, "+79994440001")
    body = (await api.get("/wardrobe/model", headers=_auth(uid))).json()
    assert body["chosen_url"] is None
    assert body["chosen_preset_id"] is None
    assert [p["id"] for p in body["presets"]] == [p.id for p in model_presets.PRESETS]
    assert all(p["url"] for p in body["presets"])


async def test_choosing_a_preset_sticks(
    api: httpx.AsyncClient, sm: async_sessionmaker, enable_wardrobe: None
) -> None:
    uid = await _user(sm, "+79994440002")
    r = await api.put("/wardrobe/model", headers=_auth(uid), json={"preset_id": "m"})
    assert r.status_code == 200, r.text
    assert r.json()["chosen_preset_id"] == "m"
    assert await _key_of(sm, uid) == "models/m.jpg"


async def test_an_unknown_preset_is_refused(
    api: httpx.AsyncClient, sm: async_sessionmaker, enable_wardrobe: None
) -> None:
    """Иначе в ключ модели попала бы произвольная строка из тела запроса — и оттуда в путь к
    объекту хранилища."""
    uid = await _user(sm, "+79994440003")
    r = await api.put("/wardrobe/model", headers=_auth(uid), json={"preset_id": "../avatars/1"})
    assert r.status_code == 422
    assert await _key_of(sm, uid) is None


async def test_an_own_photo_lands_in_the_private_bucket_under_its_own_prefix(
    api: httpx.AsyncClient, sm: async_sessionmaker, enable_wardrobe: None
) -> None:
    """Два свойства разом. Приватный бакет — потому что это снимок в полный рост, человек узнаваем
    целиком. Собственный префикс, а НЕ `tryon-src/` — потому что тот подчищается ретеншн-свипом
    через сутки, и выбранная модель молча исчезала бы каждый день."""
    from app.services.storage import is_public_key

    uid = await _user(sm, "+79994440004")
    r = await api.post(
        "/wardrobe/model/photo",
        headers=_auth(uid),
        files={"photo": ("me.jpg", _jpeg(), "image/jpeg")},
    )
    assert r.status_code == 200, r.text
    key = await _key_of(sm, uid)
    assert key and key.startswith("tryon-model/")
    assert not is_public_key(key)
    assert not key.startswith("tryon-src/")
    assert r.json()["chosen_preset_id"] is None  # своё фото — не пресет
    assert r.json()["chosen_url"]


async def test_switching_to_a_preset_removes_the_body_photo(
    api: httpx.AsyncClient,
    sm: async_sessionmaker,
    enable_wardrobe: None,
    mem_storage: MemoryStorageProvider,
) -> None:
    """Человек ушёл с личного фото на общую фигуру — держать его снимок тела «на всякий случай»
    мы не вправе."""
    uid = await _user(sm, "+79994440005")
    await api.post(
        "/wardrobe/model/photo",
        headers=_auth(uid),
        files={"photo": ("me.jpg", _jpeg(), "image/jpeg")},
    )
    own = await _key_of(sm, uid)
    assert own is not None

    await api.put("/wardrobe/model", headers=_auth(uid), json={"preset_id": "s"})
    assert await _key_of(sm, uid) == "models/s.jpg"
    assert own not in mem_storage.store


@pytest.mark.parametrize("switch_to", ["preset", "photo"])
async def test_leaving_an_own_photo_drops_its_cached_frames(
    api: httpx.AsyncClient,
    sm: async_sessionmaker,
    enable_wardrobe: None,
    mem_storage: MemoryStorageProvider,
    switch_to: str,
) -> None:
    """SWAP 2.0, волна 0 (§2.4): кадры кэша цепочки — производные прежнего фото тела. Ушёл с
    него на фигуру или на новое фото — строки и объекты кэша уходят следом."""
    from app.models.new_accent import RenderCache
    from app.services import render_cache

    uid = await _user(sm, f"+7999444001{0 if switch_to == 'preset' else 1}")
    await api.post(
        "/wardrobe/model/photo",
        headers=_auth(uid),
        files={"photo": ("me.jpg", _jpeg(), "image/jpeg")},
    )
    frame = "tryon-cache/frame.jpg"
    await mem_storage.put(frame, b"x", "image/jpeg")
    async with sm() as s, s.begin():
        s.add(
            RenderCache(
                user_id=uid,
                body_hash="b" * 64,
                model_id="tryon-max",
                generation_mode="balanced",
                prefix_key=render_cache.prefix_key([(1, "g", "tops")]),
                item_ids=[1],
                steps=1,
                s3_key=frame,
            )
        )
    if switch_to == "preset":
        r = await api.put("/wardrobe/model", headers=_auth(uid), json={"preset_id": "s"})
    else:
        r = await api.post(
            "/wardrobe/model/photo",
            headers=_auth(uid),
            files={"photo": ("me2.jpg", _jpeg(), "image/jpeg")},
        )
    assert r.status_code == 200, r.text
    assert frame not in mem_storage.store
    async with sm() as s:
        assert (await s.scalars(select(RenderCache).where(RenderCache.user_id == uid))).all() == []


async def test_replacing_a_photo_removes_the_previous_one(
    api: httpx.AsyncClient,
    sm: async_sessionmaker,
    enable_wardrobe: None,
    mem_storage: MemoryStorageProvider,
) -> None:
    """Иначе каждая перезагрузка оставляла бы в хранилище ещё один снимок тела навсегда."""
    uid = await _user(sm, "+79994440006")
    await api.post(
        "/wardrobe/model/photo",
        headers=_auth(uid),
        files={"photo": ("a.jpg", _jpeg(), "image/jpeg")},
    )
    first = await _key_of(sm, uid)
    await api.post(
        "/wardrobe/model/photo",
        headers=_auth(uid),
        files={"photo": ("b.jpg", _jpeg(), "image/jpeg")},
    )
    second = await _key_of(sm, uid)
    assert first != second
    assert first not in mem_storage.store


async def test_the_guide_pictures_are_public_but_are_not_a_choosable_figure() -> None:
    """Пара «так / не так» живёт в ПУБЛИЧНОМ бакете, как и фигуры, — и на этом сходство кончается.

    Префикс у неё свой (`guide/`), и это несущее различие: `is_preset_key` опознаёт готовую фигуру
    ровно по `models/`. Положи картинки инструкции туда — и они стали бы «готовой фигурой» со
    всеми следствиями: удаление аккаунта их бы пощадило (верно), но и выбор человека мог бы на них
    указывать (неверно), а `_drop_own_photo` перестал бы отличать их от общего стока.
    """
    from app.services import model_presets
    from app.services.storage import is_public_key

    for key in (model_presets.PHOTO_GUIDE_GOOD_KEY, model_presets.PHOTO_GUIDE_BAD_KEY):
        assert is_public_key(key), "инструкция раздаётся прямой ссылкой, подписывать нечего"
        assert not model_presets.is_preset_key(key), "картинка инструкции считается фигурой"
        assert model_presets.key_of(key) is None


async def test_the_model_endpoint_always_carries_the_guide(
    api: httpx.AsyncClient, sm: async_sessionmaker, enable_wardrobe: None
) -> None:
    """Ссылки приезжают ВСЕГДА, независимо от того, выбрал человек фигуру или нет: инструкция
    нужна ровно тому, кто ещё ничего не выбрал."""
    uid = await _user(sm, "+79994440091")
    body = (await api.get("/wardrobe/model", headers=_auth(uid))).json()
    assert body["chosen_preset_id"] is None
    guide = body["photo_guide"]
    assert guide["good_url"] and guide["bad_url"]
    assert guide["good_url"] != guide["bad_url"]
