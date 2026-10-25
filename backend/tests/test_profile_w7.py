"""SWAP 2.0, волна 7: бэк профиля (`27-wave7-spec.md` шаги 1, 2, 4).

Согласия по целям одной ручкой и матрица отзыва; выключатель «Образ на мне»; «Удалить фото» с
видео и одиночными примерками, видео не пишется на удалённое; удаление аккаунта (доступ сгорает,
флаги сброшены, токен старой версии мёртв, образы и сохранённое удалены) и тест полноты по всем
ссылкам на `users`; фильтр Даром-пушей; CRM-ручки Даром и публичный профиль под флагом; «Бюджеты»
и журнал согласий в CRM; запреты посевного токена.
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

import app.models  # noqa: F401 — все модели в метаданных для теста полноты
from app.api import deps
from app.core.config import get_settings
from app.core.errors import AppError
from app.core.security import create_access_token
from app.models.analytics_event import AnalyticsEvent
from app.models.base import Base
from app.models.device_token import DeviceToken
from app.models.enums import TelegramLinkState
from app.models.feature_usage import FeatureUsage
from app.models.look import Look
from app.models.new_accent import AccessPeriod
from app.models.telegram_link import TelegramLink
from app.models.tryon_result import TryOnResult
from app.models.user import User
from app.models.user_consent import UserConsent
from app.services import account_service, auth_service, body_photo, push_copy, push_service
from app.services.storage import MemoryStorageProvider
from app.workers import look_video

SM = async_sessionmaker[AsyncSession]


def _auth(uid: int) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_access_token(uid)}"}


async def _user(sm: SM, phone: str, **kw: Any) -> int:
    defaults: dict[str, Any] = {
        "consent_given_at": datetime.now(UTC),
        "consent_version": get_settings().consent_version,
        "trans_border_consent": True,
        "geo_consent": True,
        "telegram_consent": True,
    }
    defaults.update(kw)
    async with sm() as s, s.begin():
        u = User(phone=phone, **defaults)
        s.add(u)
        await s.flush()
        return u.id


async def _journal(sm: SM, uid: int) -> list[UserConsent]:
    async with sm() as s:
        return list(
            (
                await s.scalars(
                    select(UserConsent).where(UserConsent.user_id == uid).order_by(UserConsent.id)
                )
            ).all()
        )


# ── согласия по целям ────────────────────────────────────────────────────────────────────────


async def test_revoke_trans_border_drops_device_tokens_and_is_idempotent(
    api: httpx.AsyncClient, sm: SM
) -> None:
    uid = await _user(sm, "+79997770001")
    async with sm() as s, s.begin():
        s.add(DeviceToken(user_id=uid, token="t-1", platform="fcm"))
    r = await api.get("/users/me/consents", headers=_auth(uid))
    assert r.json() == {
        "trans_border": True,
        "geo": True,
        "telegram": True,
        "mood_face": False,
        "tryon_photo": False,
    }
    r = await api.delete("/users/me/consents/trans_border?platform=ios", headers=_auth(uid))
    assert r.status_code == 200 and r.json()["trans_border"] is False
    [row] = await _journal(sm, uid)
    assert row.trans_border is False and row.geo_pd is True and row.platform == "ios"
    async with sm() as s:
        assert (
            await s.scalar(
                select(func.count()).select_from(DeviceToken).where(DeviceToken.user_id == uid)
            )
            == 0
        )
    # Повтор — без новой строки журнала.
    await api.delete("/users/me/consents/trans_border", headers=_auth(uid))
    assert len(await _journal(sm, uid)) == 1
    # Выдать снова — строка с `true`.
    r = await api.put("/users/me/consents/trans_border", json={}, headers=_auth(uid))
    assert r.json()["trans_border"] is True and len(await _journal(sm, uid)) == 2


async def test_revoke_geo_clears_the_point_telegram_disables_the_link(
    api: httpx.AsyncClient, sm: SM
) -> None:
    uid = await _user(sm, "+79997770002", lat=55.75, lon=49.1, city="Казань")
    async with sm() as s, s.begin():
        s.add(
            TelegramLink(
                user_id=uid,
                chat_id=9001,
                state=TelegramLinkState.ACTIVE,
                linked_at=datetime.now(UTC),
            )
        )
    await api.delete("/users/me/consents/geo", headers=_auth(uid))
    await api.delete("/users/me/consents/telegram", headers=_auth(uid))
    async with sm() as s:
        u = await s.get(User, uid)
        link = await s.get(TelegramLink, uid)
    assert u is not None and (u.lat, u.lon, u.city) == (None, None, "Казань")
    assert u.geo_consent is False and u.telegram_consent is False
    assert link is not None and link.state == TelegramLinkState.DISABLED and link.chat_id == 9001


async def test_grant_needs_base_consent_and_purpose_is_closed(
    api: httpx.AsyncClient, sm: SM
) -> None:
    uid = await _user(sm, "+79997770003", consent_given_at=None, trans_border_consent=False)
    r = await api.put("/users/me/consents/trans_border", json={}, headers=_auth(uid))
    assert r.status_code == 409 and r.json()["error"] == "consent_required"
    assert (
        await api.put("/users/me/consents/push", json={}, headers=_auth(uid))
    ).status_code == 422
    r = await api.put("/users/me/consents/geo", json={"extra": 1}, headers=_auth(uid))
    assert r.status_code == 422


async def test_parallel_toggles_keep_journal_and_flags_in_step(
    api: httpx.AsyncClient, sm: SM
) -> None:
    """Security M-8: запись под `FOR UPDATE` — последняя строка журнала совпадает с флагами."""
    uid = await _user(sm, "+79997770004")
    await asyncio.gather(
        api.delete("/users/me/consents/geo", headers=_auth(uid)),
        api.delete("/users/me/consents/telegram", headers=_auth(uid)),
        api.delete("/users/me/consents/trans_border", headers=_auth(uid)),
    )
    rows = await _journal(sm, uid)
    assert len(rows) == 3
    last = rows[-1]
    assert (last.geo_pd, last.telegram, last.trans_border) == (False, False, False)


# ── выключатель «Образ на мне» ───────────────────────────────────────────────────────────────


async def test_prefs_toggle_daily_on_me(api: httpx.AsyncClient, sm: SM) -> None:
    uid = await _user(sm, "+79997770005")
    r = await api.patch("/users/me/prefs", json={"daily_on_me_enabled": False}, headers=_auth(uid))
    assert r.status_code == 200 and r.json()["daily_on_me_enabled"] is False
    assert (await api.get("/users/me", headers=_auth(uid))).json()["daily_on_me_enabled"] is False


# ── «Удалить фото» и видео ───────────────────────────────────────────────────────────────────


async def test_forget_photo_drops_videos_and_single_tryons(sm: SM) -> None:
    uid = await _user(sm, "+79997770006", tryon_model_key="body/own-1.jpg")
    async with sm() as s, s.begin():
        s.add_all(
            [
                Look(
                    user_id=uid,
                    kind="tryon",
                    tryon_result_key="t/a.jpg",
                    video_key="v/a.mp4",
                    rendered_on_preset=False,
                ),
                Look(
                    user_id=uid,
                    kind="tryon",
                    tryon_result_key="t/p.jpg",
                    video_key="v/p.mp4",
                    rendered_on_preset=True,
                ),
                TryOnResult(user_id=uid, item_id=None, result_key="t/single.jpg"),
            ]
        )
    async with sm() as s, s.begin():
        user = await s.get(User, uid)
        assert user is not None
        _old, objects = await body_photo.forget_own(s, user=user)
    assert {"t/a.jpg", "v/a.mp4", "t/single.jpg"} <= set(objects)
    assert "v/p.mp4" not in objects and "t/p.jpg" not in objects  # готовая фигура — наш сток
    async with sm() as s:
        looks = {
            lk.tryon_result_key: lk.video_key
            for lk in (await s.scalars(select(Look).where(Look.user_id == uid))).all()
        }
        singles = await s.scalar(
            select(func.count()).select_from(TryOnResult).where(TryOnResult.user_id == uid)
        )
    assert looks == {None: None, "t/p.jpg": "v/p.mp4"} and singles == 0


async def test_video_is_not_written_once_the_frame_is_gone(
    sm: SM, monkeypatch: pytest.MonkeyPatch
) -> None:
    uid = await _user(sm, "+79997770007")
    async with sm() as s, s.begin():
        lk = Look(user_id=uid, kind="onboarding", tryon_result_key="t/frame.jpg")
        s.add(lk)
        await s.flush()
        look_id = lk.id
    monkeypatch.setattr(look_video, "SessionFactory", sm)
    assert not await look_video._set_state(
        uid, look_id, frame_key="t/other.jpg", video_key="v/x.mp4"
    )
    assert await look_video._set_state(uid, look_id, frame_key="t/frame.jpg", video_key="v/x.mp4")
    async with sm() as s, s.begin():
        u = await s.get(User, uid)
        assert u is not None
        u.deleted_at = datetime.now(UTC)
    assert not await look_video._set_state(
        uid, look_id, frame_key="t/frame.jpg", video_key="v/y.mp4"
    )


# ── удаление аккаунта ────────────────────────────────────────────────────────────────────────


async def test_delete_burns_access_resets_flags_and_drops_looks(sm: SM) -> None:
    uid = await _user(sm, "+79997770008")
    now = datetime.now(UTC)
    async with sm() as s, s.begin():
        s.add_all(
            [
                AccessPeriod(
                    user_id=uid,
                    plan="basic",
                    starts_at=now - timedelta(days=3),
                    ends_at=now + timedelta(days=27),
                    source="payment",
                ),
                AccessPeriod(
                    user_id=uid,
                    plan="basic",
                    starts_at=now + timedelta(days=27),
                    ends_at=now + timedelta(days=57),
                    source="payment",
                ),
                Look(user_id=uid, kind="daily", reaction="like"),
            ]
        )
        version = (await s.get(User, uid)).token_version  # type: ignore[union-attr]
    await account_service.delete_account(sm, user_id=uid, storage=MemoryStorageProvider())
    async with sm() as s:
        u = await s.get(User, uid)
        periods = (await s.scalars(select(AccessPeriod).where(AccessPeriod.user_id == uid))).all()
        looks = await s.scalar(select(func.count()).select_from(Look).where(Look.user_id == uid))
    assert u is not None and u.trans_border_consent is False and u.geo_consent is False
    assert u.token_version == version + 1
    assert all(p.revoke_reason == "deleted" and p.revoked_at is not None for p in periods)
    assert looks == 0


async def test_reactivation_resets_stale_flags_of_accounts_deleted_before(sm: SM) -> None:
    """Security M-2: аккаунт удалили до волны 7 — флаги остались `true`; возврат их снимает."""
    uid = await _user(sm, "+79997770009", deleted_at=datetime.now(UTC), consent_given_at=None)
    await auth_service.reactivate(sm, uid)
    async with sm() as s:
        u = await s.get(User, uid)
    assert u is not None and u.deleted_at is None
    assert (u.trans_border_consent, u.geo_consent, u.telegram_consent) == (False, False, False)


#: Каждая ссылка на `users` — в одном списке (security M-3). Новая таблица без правила роняет тест.
PURGED_ON_DELETE = {
    ("device_tokens", "user_id"),
    ("event_seen", "user_id"),
    ("feature_quota_hits", "user_id"),
    ("looks", "user_id"),
    ("mood_builds", "user_id"),
    ("render_cache", "user_id"),
    ("shop_favorites", "user_id"),
    ("shop_interactions", "user_id"),
    ("shop_out_intents", "user_id"),
    ("shop_swipes_left", "user_id"),
    ("shop_views", "user_id"),
    ("style_profiles", "user_id"),
    ("stylist_memory", "user_id"),
    ("stylist_messages", "user_id"),
    ("telegram_links", "user_id"),
    ("tryon_results", "user_id"),
    ("user_category_taste", "user_id"),
    ("user_feature_taste", "user_id"),
    ("user_store_taste", "user_id"),
    ("wardrobe_custom_categories", "user_id"),
    ("wardrobe_drawer_prefs", "user_id"),
    ("wardrobe_items", "user_id"),
    ("subscriptions", "user_id"),
}
KEPT_BY_LAW = {
    ("access_periods", "user_id"),
    ("payments", "user_id"),
    ("tryon_credits", "user_id"),
    ("feature_usage", "user_id"),
    ("user_consents", "user_id"),
    ("points_transactions", "user_id"),
    ("subscription_payments", "user_id"),
    ("mood_reports", "user_id"),
    ("stylist_reports", "user_id"),
    ("user_reports", "reporter_id"),
    ("user_reports", "reported_user_id"),
    ("feedback", "user_id"),
    ("promo_campaign_redemptions", "user_id"),
    ("promo_codes", "redeemed_by_id"),
    ("referral_phone_claims", "consumed_user_id"),
    ("referrals", "invitee_user_id"),
    ("referrals", "referrer_user_id"),
}
RETENTION_OR_DAROM = {
    # Ссылка гаснет сменой токена, строка держит учёт рефералки (security L3 волны 7).
    ("referral_links", "owner_user_id"),
    ("items", "owner_id"),
    ("deals", "giver_id"),
    ("deals", "receiver_id"),
    ("chat_messages", "sender_id"),
    ("favorites", "user_id"),
    ("swipe_lefts", "user_id"),
    ("item_interactions", "user_id"),
    ("user_blocks", "blocker_id"),
    ("user_blocks", "blocked_id"),
}
OPERATOR_REFS = {
    ("acquisition_spend", "created_by"),
    ("admin_accounts", "invited_by"),
    ("admin_accounts", "user_id"),
    ("admin_audit_log", "moderator_id"),
    ("admin_invites", "created_by"),
    ("admin_passkeys", "user_id"),
    ("autopost_posts", "decided_by"),
    ("autopost_text_templates", "created_by"),
    ("autopost_text_templates", "updated_by"),
    ("chat_messages", "image_removed_by"),
    ("deals", "cancelled_by"),
    ("events", "created_by"),
    ("fashion_guides", "updated_by"),
    ("fashion_phrases", "updated_by"),
    ("fashion_trend_overrides", "updated_by"),
    ("feedback_replies", "author_id"),
    ("founder_hours_log", "created_by"),
    ("ops_notify_targets", "created_by"),
    ("ops_notify_targets", "user_id"),
    ("promo_campaigns", "created_by_id"),
    ("promo_campaigns", "revoked_by_id"),
    ("promo_codes", "created_by_id"),
    ("promo_codes", "revoked_by_id"),
    ("shop_category_map", "decided_by"),
    ("shop_stores", "ready_for_feed_by"),
    ("user_reports", "resolved_by"),
}


def test_every_reference_to_users_has_a_deletion_rule() -> None:
    refs = {
        (t.name, fk.parent.name)
        for t in Base.metadata.sorted_tables
        for fk in t.foreign_keys
        if fk.column.table.name == "users"
    }
    lists = (PURGED_ON_DELETE, KEPT_BY_LAW, RETENTION_OR_DAROM, OPERATOR_REFS)
    ruled = set().union(*lists)
    assert refs - ruled == set(), f"нет правила удаления: {sorted(refs - ruled)}"
    assert ruled - refs == set(), f"правило без таблицы: {sorted(ruled - refs)}"
    assert sum(len(x) for x in lists) == len(ruled), "ссылка сразу в двух списках"


# ── Даром: пуши, CRM, публичный профиль ──────────────────────────────────────────────────────


async def test_darom_pushes_stop_with_the_flag(sm: SM, monkeypatch: pytest.MonkeyPatch) -> None:
    assert push_copy.is_darom("deal:disputed") and not push_copy.is_darom("event:updated")
    assert len(push_copy.DAROM_PUSH_KEYS) == 15
    uid = await _user(sm, "+79997770010")
    monkeypatch.setattr(get_settings(), "darom_enabled", False)
    await push_service.notify(sm, user_ids=[uid], event_type="deal:accepted", entity_id=1)
    await push_service.notify(sm, user_ids=[uid], event_type="event:updated", entity_id=1)
    async with sm() as s:
        off = await s.scalar(
            select(func.count())
            .select_from(AnalyticsEvent)
            .where(AnalyticsEvent.event_type == "push_send:darom_off")
        )
    assert off == 1


async def test_darom_admin_writes_and_public_profile_close_with_the_flag(
    api: httpx.AsyncClient, sm: SM, monkeypatch: pytest.MonkeyPatch
) -> None:
    mod = await _user(sm, "+79997770011", is_moderator=True)
    other = await _user(sm, "+79997770012")
    assert (await api.get("/admin/me", headers=_auth(mod))).json()["darom_enabled"] is True
    monkeypatch.setattr(get_settings(), "darom_enabled", False)
    assert (await api.get("/admin/me", headers=_auth(mod))).json()["darom_enabled"] is False
    for path in (
        "/admin/deals/1/resolve",
        "/admin/moderation/items/1/approve",
        "/admin/pickup-requests/1/status",
    ):
        r = await api.post(path, json={}, headers=_auth(mod))
        assert r.status_code == 404, path
    r = await api.get(f"/users/{other}/public", headers=_auth(mod))
    assert r.status_code == 404


# ── CRM: «Бюджеты» и журнал согласий ─────────────────────────────────────────────────────────


async def test_budgets_by_plan(
    api: httpx.AsyncClient, sm: SM, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.services import fx

    async def rate(*_a: Any, **_k: Any) -> Any:
        return type("R", (), {"rate": 100.0})()

    monkeypatch.setattr(fx, "usd_rub", rate)
    mod = await _user(sm, "+79997770013", is_moderator=True)
    a = await _user(sm, "+79997770014")
    b = await _user(sm, "+79997770015")
    async with sm() as s, s.begin():
        for uid, credits in ((a, 8), (b, 4)):  # Basic: примерки 8 кредитов на период
            s.add(
                FeatureUsage(
                    feature="tryon",
                    user_id=uid,
                    part="tryon",
                    plan="basic",
                    period_key=f"p{uid}",
                    credits=credits,
                    cost_usd_micro=1_000_000,
                )
            )
    body = (await api.get("/admin/money/budgets", headers=_auth(mod))).json()
    basic = next(p for p in body["plans"] if p["plan"] == "basic")
    [tryon] = basic["parts"]
    assert basic["people"] == 2 and basic["price_rub"] == 399
    assert tryon["capped_pct"] == 50.0 and tryon["avg_used_pct"] == 75.0
    assert basic["cost_per_person_rub"] == 100.0 and basic["margin_rub"] == 299.0


async def test_consent_journal_in_the_card(api: httpx.AsyncClient, sm: SM) -> None:
    mod = await _user(sm, "+79997770016", is_moderator=True)
    uid = await _user(sm, "+79997770017")
    await api.delete("/users/me/consents/geo", headers=_auth(uid))
    rows = (await api.get(f"/admin/users/{uid}/consents", headers=_auth(mod))).json()
    assert len(rows) == 1 and rows[0]["geo"] is False and rows[0]["trans_border"] is True


# ── посевной токен ───────────────────────────────────────────────────────────────────────────


def test_seed_token_cannot_touch_consents_or_prefs() -> None:
    for method, path in (
        ("GET", "/users/me/consents"),
        ("DELETE", "/users/me/consents/trans_border"),
        ("PATCH", "/users/me/prefs"),
    ):
        assert not deps._seed_path_allowed(method, path), path


# ── правки по гейтам 25.10 ───────────────────────────────────────────────────────────────────


async def test_legacy_grant_needs_base_consent_and_does_not_spam_the_journal(
    api: httpx.AsyncClient, sm: SM
) -> None:
    """Security M1: старые ручки выдачи — по тем же правилам, что новая: без базового согласия
    409, повтор того же состояния без новой строки журнала."""
    back = await _user(sm, "+79997770031", consent_given_at=None, trans_border_consent=False)
    r = await api.post("/users/me/trans-border-consent", json={}, headers=_auth(back))
    assert r.status_code == 409 and r.json()["error"] == "consent_required"
    async with sm() as s:
        u = await s.get(User, back)
    assert u is not None and u.trans_border_consent is False

    uid = await _user(sm, "+79997770032", trans_border_consent=False)
    for _ in range(3):
        r = await api.post("/users/me/trans-border-consent", json={}, headers=_auth(uid))
        assert r.status_code == 200
    assert len(await _journal(sm, uid)) == 1


async def test_geo_revoke_through_the_full_form_clears_her_coordinates(
    api: httpx.AsyncClient, sm: SM
) -> None:
    """Security M2: отзыв гео формой согласия стирает и `users.lat/lon`, как `set_purpose`."""
    uid = await _user(sm, "+79997770033", lat=55.75, lon=37.61)
    body = {
        "version": get_settings().consent_version,
        "phone_pd": True,
        "geo_pd": False,
        "trans_border": True,
        "age18": True,
        "tos": True,
        "platform": "ios",
    }
    r = await api.post("/users/me/consent", json=body, headers=_auth(uid))
    assert r.status_code == 200
    async with sm() as s:
        u = await s.get(User, uid)
    assert u is not None and (u.lat, u.lon, u.geo_consent) == (None, None, False)


async def test_delete_journals_the_revocation_and_rotates_the_referral_link(sm: SM) -> None:
    """Security L6 и L3: удаление пишет строку журнала «всё нет»; ссылка приглашения гаснет
    сменой токена, а строка остаётся (каскад снёс бы учёт рефералки)."""
    from app.models.referral import ReferralLink

    uid = await _user(sm, "+79997770034")
    async with sm() as s, s.begin():
        s.add(ReferralLink(owner_user_id=uid, token="w7-old-token"))
    await account_service.delete_account(sm, user_id=uid, storage=MemoryStorageProvider())
    last = (await _journal(sm, uid))[-1]
    assert (last.trans_border, last.geo_pd, last.telegram, last.tryon, last.mood_face) == (
        False,
        False,
        False,
        False,
        False,
    )
    async with sm() as s:
        link = await s.scalar(select(ReferralLink).where(ReferralLink.owner_user_id == uid))
    assert link is not None and link.token != "w7-old-token"


async def test_own_raw_item_tryon_needs_trans_border(sm: SM) -> None:
    """Security M4: своя вещь без вырезки уходит в fashn оригиналом — без согласия 403, и на
    готовой фигуре тоже."""
    import uuid

    from app.models.enums import WardrobeSourceType
    from app.models.wardrobe_item import WardrobeItem
    from app.schemas.tryon_saved import TryonSavedIn
    from app.services import tryon_saved

    uid = await _user(sm, "+79997770035", trans_border_consent=False)
    async with sm() as s, s.begin():
        wi = WardrobeItem(
            user_id=uid,
            source_type=WardrobeSourceType.OWN,
            original_photo_key="wardrobe/own.jpg",
            group_key="DRESSES",
            category_key="dress",
        )
        s.add(wi)
        await s.flush()
        wid = wi.id
    body = TryonSavedIn.model_validate(
        {"req_id": str(uuid.uuid4()), "target": {"wardrobe_item_id": wid}, "surface": "feed"}
    )
    async with sm() as s:
        user = await s.get(User, uid)
        assert user is not None
        with pytest.raises(AppError) as err:
            await tryon_saved._target(
                s,
                MemoryStorageProvider(),
                None,
                get_settings(),
                user,
                body,  # type: ignore[arg-type]
            )
    assert err.value.error == "trans_border_consent_required"


async def test_push_register_without_consent_is_refused_and_frees_the_token(
    api: httpx.AsyncClient, sm: SM
) -> None:
    """Security L7 и tester N1: без трансграничного согласия токен не хранится, ответ — ошибка
    (на 2xx клиент запомнил бы токен и после согласия его не прислал); строка прежнего владельца
    телефона с этим токеном снимается."""
    uid = await _user(sm, "+79997770042", trans_border_consent=False)
    prev = await _user(sm, "+79997770043")
    async with sm() as s, s.begin():
        s.add(DeviceToken(user_id=prev, token="tok-shared-1", platform="fcm"))
    r = await api.post(
        "/push/register",
        json={"device_token": "tok-shared-1", "platform": "fcm"},
        headers=_auth(uid),
    )
    # Свой код: `trans_border_consent_required` поднял бы в приложении модалку согласия (N5).
    assert r.status_code == 409 and r.json()["error"] == "push_consent_required"
    async with sm() as s:
        assert await s.scalar(select(func.count()).select_from(DeviceToken)) == 0


async def test_darom_off_closes_promo_and_seed_issuing(
    api: httpx.AsyncClient, sm: SM, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Security L5: выпуск кодов на баллы и посев — только при живом Даром."""
    mod = await _user(sm, "+79997770044", is_moderator=True)
    monkeypatch.setattr(get_settings(), "darom_enabled", False)
    for path in (
        "/admin/promo-codes",
        "/admin/promo-campaigns",
        "/admin/seed-accounts",
        "/admin/seed-accounts/1/token",
    ):
        r = await api.post(path, json={}, headers=_auth(mod))
        assert r.status_code == 404, path


async def test_close_user_closes_only_her_sockets_and_sends_nothing() -> None:
    """Security L2: служебное событие закрывает её сокеты (4001) и клиенту не уходит."""
    from app.ws.manager import ConnectionManager

    class _WS:
        def __init__(self) -> None:
            self.closed: int | None = None
            self.sent: list[Any] = []

        async def accept(self, subprotocol: str | None = None) -> None:
            return None

        async def close(self, code: int = 1000) -> None:
            self.closed = code

        async def send_json(self, msg: Any) -> None:
            self.sent.append(msg)

    m = ConnectionManager()
    hers, other = _WS(), _WS()
    await m.connect(1, hers)  # type: ignore[arg-type]
    await m.connect(2, other)  # type: ignore[arg-type]
    await m.close_user(1)
    assert hers.closed == 4001 and hers.sent == []
    assert other.closed is None


async def test_budgets_count_quota_refusals_as_capped(
    api: httpx.AsyncClient, sm: SM, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Tester №11: «упёрлись» — и потратившие всю часть, и получившие отказ по лимиту."""
    from app.services import fx, quota_hits

    async def rate(*_a: Any, **_k: Any) -> Any:
        return type("R", (), {"rate": 100.0})()

    monkeypatch.setattr(fx, "usd_rub", rate)
    mod = await _user(sm, "+79997770045", is_moderator=True)
    a = await _user(sm, "+79997770046")
    c = await _user(sm, "+79997770047")
    async with sm() as s, s.begin():
        for uid in (a, c):
            s.add(
                FeatureUsage(
                    feature="tryon",
                    user_id=uid,
                    part="tryon",
                    plan="basic",
                    period_key=f"p{uid}",
                    credits=2,
                    cost_usd_micro=1_000_000,
                )
            )
        await quota_hits.record(s, user_id=c, feature="tryon_feed")
    body = (await api.get("/admin/money/budgets", headers=_auth(mod))).json()
    [tryon] = next(p for p in body["plans"] if p["plan"] == "basic")["parts"]
    assert tryon["capped_pct"] == 50.0 and tryon["avg_used_pct"] == 25.0
