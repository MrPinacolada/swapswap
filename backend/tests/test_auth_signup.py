"""Auth → user: signup bonus credited once per phone (D-01); consent_required signal (B-08);
post-login consent capture writes the audit row + denormalized snapshot (D-28a)."""

from __future__ import annotations

import httpx
import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.models.user import User
from app.models.user_consent import UserConsent
from app.services.auth_service import ConsentCapture, get_or_create_user, submit_consent
from app.services.points_service import get_balance
from app.services.storage import MemoryStorageProvider


def _capture(
    *, version: str = "1.0", trans_border: bool = True, geo: bool = True
) -> ConsentCapture:
    return ConsentCapture(
        version=version,
        phone_pd=True,
        geo_pd=geo,
        trans_border=trans_border,
        age18=True,
        tos=True,
        platform="android",
        doc_hash_pp="a" * 64,
        doc_hash_tos="b" * 64,
    )


async def test_first_verify_creates_user_grants_bonus_flags_consent(
    sm: async_sessionmaker[AsyncSession],
) -> None:
    uid, is_new, consent_required = await get_or_create_user(
        sm, "+79990000001", signup_bonus=9, consent_version="1.0"
    )
    assert is_new and consent_required  # new user → consent required, none captured at verify
    async with sm() as s:
        assert await get_balance(s, uid) == 9
        # verify captures NO consent anymore (B-08): the audit table stays empty until submit.
        rows = (await s.scalars(select(UserConsent).where(UserConsent.user_id == uid))).all()
        assert len(rows) == 0
        user = await s.get(User, uid)
        assert user is not None and user.consent_given_at is None


async def test_repeat_verify_no_double_bonus(sm: async_sessionmaker[AsyncSession]) -> None:
    uid1, new1, _ = await get_or_create_user(
        sm, "+79990000002", signup_bonus=9, consent_version="1.0"
    )
    uid2, new2, _ = await get_or_create_user(
        sm, "+79990000002", signup_bonus=9, consent_version="1.0"
    )
    assert new1 and not new2 and uid1 == uid2
    async with sm() as s:
        assert await get_balance(s, uid1) == 9  # still 9 — bonus granted once


async def test_darom_off_no_signup_bonus_but_new_user_still_detected(
    sm: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    """SWAP 2.0 (волна 0, §3.5): с закрытием Даром баллов за регистрацию нет, а признак «новичок»
    (онбординг, аналитика) берётся из того, что строку `users` создал этот вход."""
    from app.core.config import get_settings

    monkeypatch.setattr(get_settings(), "darom_enabled", False)
    uid1, new1, _ = await get_or_create_user(
        sm, "+79990000099", signup_bonus=9, consent_version="1.0"
    )
    uid2, new2, _ = await get_or_create_user(
        sm, "+79990000099", signup_bonus=9, consent_version="1.0"
    )
    assert new1 and not new2 and uid1 == uid2
    async with sm() as s:
        assert await get_balance(s, uid1) == 0


async def test_consent_required_clears_after_submit(
    sm: async_sessionmaker[AsyncSession],
) -> None:
    uid, _, req_before = await get_or_create_user(
        sm, "+79990000003", signup_bonus=9, consent_version="1.0"
    )
    assert req_before is True
    await submit_consent(sm, user_id=uid, capture=_capture())
    # Same version after capture → a subsequent login no longer flags consent_required.
    _, _, req_after = await get_or_create_user(
        sm, "+79990000003", signup_bonus=9, consent_version="1.0"
    )
    assert req_after is False
    async with sm() as s:
        rows = (await s.scalars(select(UserConsent).where(UserConsent.user_id == uid))).all()
        assert len(rows) == 1 and rows[0].trans_border is True and rows[0].consent_version == "1.0"
        user = await s.get(User, uid)
        assert user is not None
        assert user.trans_border_consent is True and user.consent_version == "1.0"


async def test_submit_consent_appends_and_updates_snapshot(
    sm: async_sessionmaker[AsyncSession],
) -> None:
    uid, _, _ = await get_or_create_user(sm, "+79990000004", signup_bonus=9, consent_version="1.0")
    await submit_consent(sm, user_id=uid, capture=_capture(trans_border=False, geo=False))
    async with sm() as s:
        user = await s.get(User, uid)
        assert user is not None and user.trans_border_consent is False and user.geo_consent is False
    # Re-submit granting geo + trans-border later → snapshot flips, second audit row appended.
    await submit_consent(sm, user_id=uid, capture=_capture(trans_border=True, geo=True))
    async with sm() as s:
        user = await s.get(User, uid)
        assert user is not None and user.trans_border_consent is True and user.geo_consent is True
        count = await s.scalar(
            select(func.count()).select_from(UserConsent).where(UserConsent.user_id == uid)
        )
        assert count == 2


async def test_reactivation_flow(
    api: httpx.AsyncClient,
    sm: async_sessionmaker[AsyncSession],
    mem_storage: MemoryStorageProvider,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """QS-L3 (B-65, D-33 gate): a soft-deleted account → /auth/verify returns a reactivation prompt
    (NO tokens, still deleted) → /auth/reactivate restores it with FORCED re-consent. Ticket is
    single-use; the signup bonus is NOT re-granted; deletion is honored until the user confirms."""
    import app.api.auth as auth_api
    from app.services import account_service

    # Тест про реактивацию, а не про код из SMS: сверку кода обходим. Патчим КЛАСС — SmsService
    # теперь строится на каждый запрос вокруг инжектированного Valkey (auth._sms_service).
    async def _skip_sms(*_a: object, **_k: object) -> None:
        return None

    monkeypatch.setattr(auth_api.SmsService, "verify_code", _skip_sms)

    phone = "+79990009100"
    uid, is_new, _ = await get_or_create_user(sm, phone, signup_bonus=9, consent_version="1.0")
    assert is_new
    await submit_consent(sm, user_id=uid, capture=_capture())
    async with sm() as s:
        assert (await s.get(User, uid)).consent_given_at is not None

    await account_service.delete_account(sm, user_id=uid, storage=mem_storage)
    async with sm() as s:
        u = await s.get(User, uid)
        assert u is not None and u.deleted_at is not None
        assert u.consent_given_at is None and u.consent_version is None  # snapshot cleared (legal)

    # re-verify → reactivation prompt (no tokens; NOT silently reactivated)
    vb = (await api.post("/auth/verify", json={"phone": phone, "code": "000000"})).json()
    assert vb["reactivation_required"] is True and vb["reactivation_ticket"]
    assert vb["access_token"] == "" and vb["refresh_token"] == ""
    async with sm() as s:
        assert (await s.get(User, uid)).deleted_at is not None  # still deleted until confirmed

    # confirm → reactivate: tokens + forced re-consent
    rb = (await api.post("/auth/reactivate", json={"ticket": vb["reactivation_ticket"]})).json()
    assert rb["access_token"] and rb["is_new_user"] is False and rb["consent_required"] is True
    async with sm() as s:
        assert (await s.get(User, uid)).deleted_at is None  # restored
        assert await get_balance(s, uid) == 9  # bonus NOT re-granted

    # ticket is single-use
    again = await api.post("/auth/reactivate", json={"ticket": vb["reactivation_ticket"]})
    assert again.status_code == 401 and again.json()["error"] == "reactivation_expired"

    # the minted token authenticates (account active again)
    me = await api.get("/users/me", headers={"Authorization": f"Bearer {rb['access_token']}"})
    assert me.status_code == 200


async def test_demo_login_fixed_code_no_send(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Guideline 2.1 (App Review): демо-номер получает ФИКСИРОВАННЫЙ код и провайдер не
    дёргается (звонок ревьюеру в Купертино не дойдёт); обычный номер идёт обычным путём.
    Неверный код для демо-номера отбивается как всегда (общий verify-путь)."""
    import app.api.auth as auth_api
    from app.core.config import get_settings

    monkeypatch.setattr(get_settings(), "demo_login_phone", "+79990001111")
    monkeypatch.setattr(get_settings(), "demo_login_code", "1234")
    sent: list[str] = []

    async def _spy(phone: str, code: str) -> None:
        sent.append(phone)

    # Провайдер — модульный синглтон, который _sms_service читает в момент вызова.
    monkeypatch.setattr(auth_api, "_sms_provider", type("P", (), {"send": staticmethod(_spy)})())

    r = await api.post("/auth/request-code", json={"phone": "+79990001111"})
    assert r.status_code == 200
    assert sent == []  # демо: наружу ничего не ушло

    bad = await api.post("/auth/verify", json={"phone": "+79990001111", "code": "9999"})
    assert bad.status_code in (400, 401, 422)  # неверный код бьётся общим путём

    ok = await api.post("/auth/verify", json={"phone": "+79990001111", "code": "1234"})
    assert ok.status_code == 200 and ok.json()["access_token"]

    # обычный номер — обычный путь: провайдер вызван
    r2 = await api.post("/auth/request-code", json={"phone": "+79990002222"})
    assert r2.status_code == 200
    assert sent == ["+79990002222"]


async def test_deleting_an_account_takes_the_model_photo_but_spares_the_shared_figure(
    sm: async_sessionmaker[AsyncSession], mem_storage: MemoryStorageProvider
) -> None:
    """§3.3: своё фото модели — снимок в полный рост, человек узнаваем целиком, и при удалении
    аккаунта оно обязано уйти вместе с остальным.

    Подобрать его было бы НЕКОМУ: уборка сирот считает сиротой то, на что не ссылается ни один
    пользователь, а удаление аккаунта у нас мягкое — строка остаётся и продолжает ссылаться. Тот
    же класс промаха, что уже ловили с фото гардероба (ревью 2026-08-19): интерьер квартиры
    удалившегося человека жил в хранилище бессрочно.

    Обратная половина не менее важна: готовую фигуру трогать НЕЛЬЗЯ — она общая, и удалив её, мы
    сломали бы выбор у всех остальных.
    """
    from app.services import account_service

    mine, _, _ = await get_or_create_user(sm, "+79992220041", signup_bonus=9, consent_version="1.0")
    async with sm() as s, s.begin():
        u = await s.get(User, mine)
        assert u is not None
        u.tryon_model_key = "tryon-model/mine.jpg"
    await mem_storage.put("tryon-model/mine.jpg", b"me", "image/jpeg")
    await mem_storage.put("models/m.jpg", b"figure", "image/jpeg")

    await account_service.delete_account(sm, user_id=mine, storage=mem_storage)
    assert "tryon-model/mine.jpg" not in mem_storage.store
    async with sm() as s:
        assert (await s.get(User, mine)).tryon_model_key is None

    shared, _, _ = await get_or_create_user(
        sm, "+79992220042", signup_bonus=9, consent_version="1.0"
    )
    async with sm() as s, s.begin():
        u = await s.get(User, shared)
        assert u is not None
        u.tryon_model_key = "models/m.jpg"
    await account_service.delete_account(sm, user_id=shared, storage=mem_storage)
    assert "models/m.jpg" in mem_storage.store, "общая фигура удалена — сломана у всех"


async def test_deleting_an_account_purges_everything_2_0_knows(
    sm: async_sessionmaker[AsyncSession], mem_storage: MemoryStorageProvider
) -> None:
    """SWAP 2.0, волна 0 (§3.8): удаление мягкое, FK CASCADE новых таблиц не срабатывают, поэтому
    кэш рендера (кадры тела), тред и память Нити, стиль-профиль с коллажем, журнал просмотров
    ленты и живая подписка обязаны уйти явно. Мерки и дата рождения — ПД, обнуляются."""
    from sqlalchemy import select

    from app.models.enums import ShopNetwork, ShopPlacement
    from app.models.new_accent import (
        RenderCache,
        ShopView,
        StyleProfile,
        StylistMemory,
        StylistMessage,
        Subscription,
    )
    from app.models.shop import ShopProduct, ShopStore
    from app.services import account_service

    uid, _, _ = await get_or_create_user(sm, "+79992220051", signup_bonus=9, consent_version="1.0")
    await mem_storage.put("tryon-cache/a.jpg", b"frame", "image/jpeg")
    await mem_storage.put("style/collage.jpg", b"collage", "image/jpeg")
    async with sm() as s, s.begin():
        u = await s.get(User, uid)
        assert u is not None
        u.height_cm, u.size_top, u.birth_day, u.birth_month, u.sun_sign = 168, "M", 3, 4, "aries"
        u.own_items_added = 5
        store = ShopStore(
            connector_key="admitad_x",
            network=ShopNetwork.ADMITAD,
            external_id="1",
            name="Магазин",
            placement=ShopPlacement.MAIN,
        )
        s.add(store)
        await s.flush()
        product = ShopProduct(
            store_id=store.id,
            external_key="p1",
            title="Платье",
            price=2990,
            out_url="https://ad.example/g/?subid={subid}",
        )
        s.add(product)
        await s.flush()
        s.add_all(
            [
                RenderCache(
                    user_id=uid,
                    body_hash="b" * 64,
                    model_id="tryon-max",
                    generation_mode="balanced",
                    prefix_key="p" * 64,
                    item_ids=[1],
                    steps=1,
                    s3_key="tryon-cache/a.jpg",
                ),
                StylistMessage(user_id=uid, author_kind="user", kind="text", status="done"),
                StylistMemory(user_id=uid, summary="любит зелёный"),
                StyleProfile(user_id=uid, collage_key="style/collage.jpg"),
                ShopView(user_id=uid, product_id=product.id, visible_ms=300),
                Subscription(user_id=uid, plan="basic", status="active"),
            ]
        )

    await account_service.delete_account(sm, user_id=uid, storage=mem_storage)

    assert "tryon-cache/a.jpg" not in mem_storage.store
    assert "style/collage.jpg" not in mem_storage.store
    async with sm() as s:
        for model in (RenderCache, StylistMessage, StylistMemory, StyleProfile, ShopView):
            assert (await s.scalars(select(model).where(model.user_id == uid))).all() == [], model
        sub = await s.scalar(select(Subscription).where(Subscription.user_id == uid))
        assert sub is not None and sub.status == "cancelled"
        assert sub.cancel_reason == "account_deleted"
        u = await s.get(User, uid)
        assert u is not None
        assert (u.height_cm, u.size_top, u.birth_day, u.birth_month, u.sun_sign) == (
            None,
            None,
            None,
            None,
            None,
        )
        assert u.own_items_added == 5  # маркер бесплатных грантов живёт по номеру, не здесь
