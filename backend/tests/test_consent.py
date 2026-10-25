"""Post-login 152-ФЗ consent (B-08 / D-28a): verify carries no consent + emits consent_required;
POST /users/me/consent gates (age18+tos, version); geo guard; trans-border upload gate; legal
document API; neuro prod-guards (D-29)."""

from __future__ import annotations

import io
from datetime import UTC, datetime

import httpx
import pytest
from PIL import Image
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings, get_settings
from app.core.security import create_access_token
from app.models.category import Category
from app.models.enums import ItemStatus
from app.models.item import Item
from app.models.user import User


def _jpeg() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (640, 480), (120, 60, 60)).save(buf, format="JPEG")
    return buf.getvalue()


def _auth(uid: int) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_access_token(uid)}"}


def _consent_body(**over: object) -> dict[str, object]:
    base: dict[str, object] = {
        # Версия из настроек, а не строкой: она поднимается при каждом существенном изменении
        # согласия (последний раз 2026-08-25 — хранение фото модели), и захардкоженная строка
        # роняла бы половину файла на каждом бампе по причине, к сути тестов не относящейся.
        "version": get_settings().consent_version,
        "phone_pd": True,
        "geo_pd": True,
        "trans_border": True,
        "age18": True,
        "tos": True,
        "platform": "android",
    }
    base.update(over)
    return base


async def _bare_user(sm: async_sessionmaker[AsyncSession], phone: str) -> int:
    """A just-verified user with no consent yet (consent_required == True)."""
    async with sm() as s, s.begin():
        u = User(phone=phone)
        s.add(u)
        await s.flush()
        return u.id


# ───────────────────────────── verify carries no consent (B-08) ─────────────────────────────


async def test_verify_takes_no_consent_and_signals_required(api: httpx.AsyncClient) -> None:
    # Full SMS dance: request-code → verify with ONLY phone+code (no consent field).
    phone = "+79992220006"
    rc = await api.post("/auth/request-code", json={"phone": phone})
    code = rc.json()["dev_code"]
    assert code is not None
    r = await api.post("/auth/verify", json={"phone": phone, "code": code})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["is_new_user"] is True
    assert body["consent_required"] is True  # new user → ConsentGate fires


# ───────────────────────────── post-login consent gate (B-08) ─────────────────────────────


async def test_consent_requires_auth_401(api: httpx.AsyncClient) -> None:
    r = await api.post("/users/me/consent", json=_consent_body())
    assert r.status_code == 401


async def test_consent_round_trip_clears_required(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    uid = await _bare_user(sm, "+79992220020")
    assert (await api.get("/users/me", headers=_auth(uid))).json()["consent_required"] is True
    r = await api.post("/users/me/consent", json=_consent_body(), headers=_auth(uid))
    assert r.status_code == 200, r.text
    assert r.json()["consent_required"] is False
    assert (await api.get("/users/me", headers=_auth(uid))).json()["consent_required"] is False


async def test_consent_age_false_422(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    uid = await _bare_user(sm, "+79992220021")
    r = await api.post("/users/me/consent", json=_consent_body(age18=False), headers=_auth(uid))
    assert r.status_code == 422 and r.json()["error"] == "age_required"


async def test_consent_tos_false_422(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    uid = await _bare_user(sm, "+79992220022")
    r = await api.post("/users/me/consent", json=_consent_body(tos=False), headers=_auth(uid))
    assert r.status_code == 422 and r.json()["error"] == "tos_required"


async def test_consent_version_mismatch_422(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    uid = await _bare_user(sm, "+79992220023")
    r = await api.post("/users/me/consent", json=_consent_body(version="0.9"), headers=_auth(uid))
    assert r.status_code == 422 and r.json()["error"] == "consent_version_mismatch"


async def test_consent_phone_pd_false_no_longer_blocks(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    # phone_pd is audit-only now (phone runs on contract basis ст.6 ч.1 п.5) → consent succeeds.
    uid = await _bare_user(sm, "+79992220024")
    r = await api.post("/users/me/consent", json=_consent_body(phone_pd=False), headers=_auth(uid))
    assert r.status_code == 200 and r.json()["consent_required"] is False


# ───────────────────────────── geo consent guard (B-08) ─────────────────────────────


async def test_patch_lat_lon_blocked_without_geo_consent(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    uid = await _bare_user(sm, "+79992220030")
    r = await api.patch(
        "/users/me", json={"district": "Москва", "lat": 55.7, "lon": 37.6}, headers=_auth(uid)
    )
    assert r.status_code == 422 and r.json()["error"] == "geo_consent_required"


async def test_patch_district_only_allowed_without_geo_consent(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    # Manual district (D-17) is the geo-denied fallback — allowed without geo consent.
    uid = await _bare_user(sm, "+79992220031")
    r = await api.patch("/users/me", json={"district": "Москва"}, headers=_auth(uid))
    assert r.status_code == 200, r.text


async def test_patch_lat_lon_allowed_after_geo_consent(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    uid = await _bare_user(sm, "+79992220032")
    await api.post("/users/me/consent", json=_consent_body(geo_pd=True), headers=_auth(uid))
    r = await api.patch(
        "/users/me", json={"district": "Москва", "lat": 55.7, "lon": 37.6}, headers=_auth(uid)
    )
    assert r.status_code == 200, r.text


async def test_geo_consent_withdrawal_purges_item_geo(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    """M1 (security-audit / D-43 «при отзыве геосогласия точка удаляется»): re-submitting consent
    with geo_pd=False purges the private pickup point on the user's still-pinned items."""
    async with sm() as s, s.begin():
        u = User(phone="+79992220099", geo_consent=True)
        c = Category(key="TOPS_TSHIRTS", name="Футболки", base_price_points=6, group_key="TOPS")
        s.add_all([u, c])
        await s.flush()
        item = Item(
            owner_id=u.id,
            category_id=c.id,
            photos=["a.jpg"],
            title="x",
            status=ItemStatus.ACTIVE,
            geo_pinned=True,
            lat=55.76,
            lon=37.62,
        )
        s.add(item)
        await s.flush()
        uid, iid = u.id, item.id
    r = await api.post("/users/me/consent", json=_consent_body(geo_pd=False), headers=_auth(uid))
    assert r.status_code == 200, r.text
    async with sm() as s:
        it = await s.get(Item, iid)
        assert it is not None and it.geo_pinned is False and it.lat is None and it.lon is None
        u2 = await s.get(User, uid)
        assert u2 is not None and u2.geo_consent is False


# ───────────────────────────── trans-border upload gate (D-28/D-29) ─────────────────────


async def _user(sm: async_sessionmaker[AsyncSession], phone: str, *, trans_border: bool) -> int:
    async with sm() as s, s.begin():
        # Волна 7 (M1): точечная выдача требует базового согласия — у пользователей оно есть.
        u = User(
            phone=phone,
            name="Аня",
            district="Хамовники",
            trans_border_consent=trans_border,
            consent_given_at=datetime.now(UTC),
            consent_version=get_settings().consent_version,
        )
        s.add(u)
        await s.flush()
        return u.id


async def _category(sm: async_sessionmaker[AsyncSession]) -> int:
    async with sm() as s, s.begin():
        c = Category(key="TOPS_BOTTOMS", name="Верх и низ", base_price_points=6)
        s.add(c)
        await s.flush()
        return c.id


async def test_upload_blocked_without_trans_border_consent(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    uid = await _user(sm, "+79992220010", trans_border=False)
    cid = await _category(sm)
    r = await api.post(
        "/items",
        files=[("photos", ("a.jpg", _jpeg(), "image/jpeg"))],
        data={"category_id": str(cid), "title": "Кофта", "declared_condition": "GOOD"},
        headers=_auth(uid),
    )
    assert r.status_code == 422 and r.json()["error"] == "trans_border_consent_required"


async def test_upload_allowed_with_trans_border_consent(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    uid = await _user(sm, "+79992220011", trans_border=True)
    cid = await _category(sm)
    r = await api.post(
        "/items",
        files=[("photos", ("a.jpg", _jpeg(), "image/jpeg"))],
        data={"category_id": str(cid), "title": "Кофта", "declared_condition": "GOOD"},
        headers=_auth(uid),
    )
    assert r.status_code == 201, r.text


async def test_point_of_use_grant_unblocks_upload_and_keeps_other_purposes(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    """Отказ → выдача Цели 4 точечной ручкой → публикация проходит, а ГЕО не откатывается.

    Ровно та ловушка, ради которой ручка и заведена: единственный существовавший путь (POST
    /users/me/consent) перезаписывает все цели сразу, и клиент, не знающий текущего geo_pd,
    отозвал бы его вместе с точками самовывоза."""
    uid = await _user(sm, "+79992220012", trans_border=False)
    async with sm() as s, s.begin():
        u = await s.get(User, uid)
        assert u is not None
        u.geo_consent = True  # гео уже выдано на гейте — не должно пострадать

    cid = await _category(sm)
    blocked = await api.post(
        "/items",
        files=[("photos", ("a.jpg", _jpeg(), "image/jpeg"))],
        data={"category_id": str(cid), "title": "Кофта", "declared_condition": "GOOD"},
        headers=_auth(uid),
    )
    assert blocked.json()["error"] == "trans_border_consent_required"

    granted = await api.post(
        "/users/me/trans-border-consent", json={"platform": "android"}, headers=_auth(uid)
    )
    assert granted.status_code == 200, granted.text

    async with sm() as s:
        u = await s.get(User, uid)
        assert u is not None
        assert u.trans_border_consent is True
        assert u.geo_consent is True  # ← вся суть теста

    r = await api.post(
        "/items",
        files=[("photos", ("a.jpg", _jpeg(), "image/jpeg"))],
        data={"category_id": str(cid), "title": "Кофта", "declared_condition": "GOOD"},
        headers=_auth(uid),
    )
    assert r.status_code == 201, r.text


# ───────────────────────────── legal document API (D-14) ─────────────────────────────


async def test_legal_documents_list(api: httpx.AsyncClient) -> None:
    r = await api.get("/legal/documents")
    assert r.status_code == 200
    slugs = {d["slug"] for d in r.json()}
    assert {"privacy", "tos", "community-rules", "pd-consent"} <= slugs


async def test_legal_document_body(api: httpx.AsyncClient) -> None:
    r = await api.get("/legal/documents/privacy")
    assert r.status_code == 200
    body = r.json()
    # Версия privacy.md, а не согласия: это разные документы с разными версиями, и сверять их
    # одним числом — как раз тот способ, которым они однажды разъедутся незаметно.
    assert body["version"] and len(body["body"]) > 200


async def test_legal_unknown_document_404(api: httpx.AsyncClient) -> None:
    r = await api.get("/legal/documents/nope")
    assert r.status_code == 404


# ───────────────────────────── neuro prod-guards (D-29) ─────────────────────────────


def _prod(**over: object) -> dict[str, object]:
    base: dict[str, object] = {
        "environment": "prod",
        "jwt_secret": "x" * 40,
        "sms_dev_mode": False,
        "phone_hash_salt": "prod-salt",  # required in prod (D-32); set so neuro guards are tested
        "item_geo_secret": "y" * 40,  # required in prod (B-55); set so neuro guards are reached
        # D-06: prod requires real Timeweb S3 — set so the OTHER guards are reached.
        "storage_backend": "s3",
        "s3_access_key": "real-key",
        "s3_secret_key": "real-secret",
        "s3_public_bucket": "swap-public",
        "s3_private_bucket": "swap-private",
        "s3_public_url_base": "https://cdn.example/swap-public",
    }
    base.update(over)
    return base


def test_prod_memory_storage_refuses_boot() -> None:
    with pytest.raises(ValueError, match="STORAGE_BACKEND"):
        Settings(_env_file=None, **_prod(storage_backend="memory"))  # type: ignore[arg-type]


def test_prod_minio_creds_refuse_boot() -> None:
    with pytest.raises(ValueError, match="Timeweb creds"):
        Settings(_env_file=None, **_prod(s3_secret_key="minioadmin"))  # type: ignore[arg-type]


def test_prod_non_https_public_base_refuses_boot() -> None:
    with pytest.raises(ValueError, match="S3_PUBLIC_URL_BASE"):
        Settings(_env_file=None, **_prod(s3_public_url_base="http://cdn.example/x"))  # type: ignore[arg-type]


def test_prod_gemini_without_key_refuses_boot() -> None:
    with pytest.raises(ValueError, match="NEURO_API_KEY"):
        Settings(_env_file=None, **_prod(neuro_provider="gemini", neuro_api_key=""))  # type: ignore[arg-type]


def test_prod_gemini_no_train_false_refuses_boot() -> None:
    with pytest.raises(ValueError, match="NEURO_NO_TRAIN"):
        Settings(
            _env_file=None,
            **_prod(
                neuro_provider="gemini",
                neuro_api_key="k",
                neuro_endpoint="https://x",
                neuro_no_train=False,
            ),  # type: ignore[arg-type]
        )


def test_prod_stub_warns() -> None:
    with pytest.warns(UserWarning, match="auto-approve"):
        Settings(_env_file=None, **_prod(neuro_provider="stub"))  # type: ignore[arg-type]


def test_prod_gemini_configured_ok() -> None:
    s = Settings(
        _env_file=None,
        **_prod(neuro_provider="gemini", neuro_api_key="k", neuro_endpoint="https://x"),  # type: ignore[arg-type]
    )
    assert s.neuro_is_trans_border is True


async def test_the_version_the_client_will_send_matches_the_one_the_server_expects(
    api: httpx.AsyncClient,
) -> None:
    """Единственная связка, из-за которой бамп версии запирает вход ВСЕМ.

    Клиент не хранит версию согласий в сборке: `mobile/src/store/consent.ts:pickVersion` берёт её у
    ПЕРВОГО документа из `GET /legal/documents`, а первый там — по алфавиту (`legal_service._load`
    собирает через `sorted(glob("*.md"))`), то есть `community-rules.md`. Сервер же сравнивает
    присланное с `settings.consent_version` строго (`api/users.py`) и отвечает 422
    «Обновите приложение» — обновление при этом не помогает, версия читается из документов.

    Так и случилось 25-27 августа: `consent_version` подняли до 1.1, шапку `community-rules.md`
    оставили на 1.0. Никто бы не вошёл в приложение — ни существующие, ни новые. Отловлено разбором
    перед выкатом, потому что ни один тест этой пары не касался: соседний
    `test_consent_version_mismatch_422` подставляет в запрос серверную версию и по построению
    слеп.

    Тест намеренно ходит через HTTP, а не читает файлы: проверять надо ровно то, что УВИДИТ клиент.
    """
    docs = (await api.get("/legal/documents")).json()
    assert docs, "список документов пуст — клиенту неоткуда взять версию"
    client_version = docs[0]["version"]
    assert client_version == get_settings().consent_version, (
        f"клиент пришлёт версию {client_version!r} (первый документ — {docs[0].get('slug')!r}), "
        f"а сервер ждёт {get_settings().consent_version!r}: экран согласий станет непроходимым "
        f"для всех, включая новые регистрации"
    )
