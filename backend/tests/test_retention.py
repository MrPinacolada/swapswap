"""Retention workers (D-32) + account deletion (D-33) + lifecycle anchors + consent survival."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import httpx
import pytest
from pydantic import ValidationError
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings, get_settings
from app.core.security import create_access_token
from app.models.category import Category
from app.models.chat_message import ChatMessage
from app.models.deal import Deal
from app.models.device_token import DeviceToken
from app.models.enums import (
    BgStatus,
    DealStatus,
    InteractionOutcome,
    ItemStatus,
    TasteSeason,
    WardrobeSourceType,
)
from app.models.favorite import Favorite
from app.models.item import Item
from app.models.item_interaction import ItemInteraction
from app.models.swipe_left import SwipeLeft
from app.models.user import User
from app.models.user_category_taste import UserCategoryTaste
from app.models.user_consent import UserConsent
from app.models.wardrobe_item import WardrobeItem
from app.services import account_service, swipe_service
from app.services.storage import MemoryStorageProvider
from app.workers import feed_ranking as feed_worker
from app.workers import retention
from app.workers.moderation import sweep_stuck_wardrobe_bg


def _auth(uid: int) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_access_token(uid)}"}


async def _user(sm: async_sessionmaker[AsyncSession], phone: str) -> int:
    async with sm() as s, s.begin():
        u = User(phone=phone, name="Аня", city="moscow")
        s.add(u)
        await s.flush()
        return u.id


async def _category(sm: async_sessionmaker[AsyncSession]) -> int:
    async with sm() as s, s.begin():
        c = Category(key="DRESSES", name="Платья", base_price_points=9)
        s.add(c)
        await s.flush()
        return c.id


# ───────────────────────────── lifecycle anchors (D-32) ─────────────────────────────


async def test_lifecycle_stamps_activated_and_terminal(
    sm: async_sessionmaker[AsyncSession],
) -> None:
    uid = await _user(sm, "+79993330001")
    cid = await _category(sm)
    async with sm() as s, s.begin():
        item = Item(owner_id=uid, category_id=cid, photos=["a.jpg"], title="x")
        s.add(item)
    async with sm() as s, s.begin():
        item = await s.get(Item, item.id)
        assert item is not None and item.activated_at is None and item.terminal_at is None
        item.status = ItemStatus.ACTIVE
    async with sm() as s:
        item = await s.get(Item, item.id)
        assert item is not None and item.activated_at is not None  # first activation stamped
        first_activated = item.activated_at
    async with sm() as s, s.begin():
        item = await s.get(Item, item.id)
        item.status = ItemStatus.REJECTED
    async with sm() as s:
        item = await s.get(Item, item.id)
        assert item is not None and item.terminal_at is not None
        assert item.activated_at == first_activated  # not reset
    # Resubmit (REJECTED → PENDING) clears terminal_at so it isn't purged.
    async with sm() as s, s.begin():
        item = await s.get(Item, item.id)
        item.status = ItemStatus.PENDING
    async with sm() as s:
        item = await s.get(Item, item.id)
        assert item is not None and item.terminal_at is None


async def test_lifecycle_stamps_deal_cancelled(sm: async_sessionmaker[AsyncSession]) -> None:
    g = await _user(sm, "+79993330010")
    r = await _user(sm, "+79993330011")
    cid = await _category(sm)
    async with sm() as s, s.begin():
        item = Item(owner_id=g, category_id=cid, photos=["a.jpg"], title="x")
        s.add(item)
        await s.flush()
        deal = Deal(item_id=item.id, giver_id=g, receiver_id=r, status=DealStatus.REQUESTED)
        s.add(deal)
    async with sm() as s, s.begin():
        deal = await s.get(Deal, deal.id)
        assert deal is not None and deal.cancelled_at is None
        deal.status = DealStatus.CANCELLED
    async with sm() as s:
        deal = await s.get(Deal, deal.id)
        assert deal is not None and deal.cancelled_at is not None


# ───────────────────────────── photo purge (D-32) ─────────────────────────────


async def test_photo_purge_window_and_idempotent(
    sm: async_sessionmaker[AsyncSession], mem_storage: MemoryStorageProvider
) -> None:
    uid = await _user(sm, "+79993330020")
    cid = await _category(sm)
    await mem_storage.put("items/old.jpg", b"x", "image/jpeg")
    await mem_storage.put("items/recent.jpg", b"y", "image/jpeg")
    now = datetime.now(UTC)
    async with sm() as s, s.begin():
        old = Item(
            owner_id=uid,
            category_id=cid,
            photos=["items/old.jpg"],
            title="old",
            status=ItemStatus.HANDED_OVER,
        )
        recent = Item(
            owner_id=uid,
            category_id=cid,
            photos=["items/recent.jpg"],
            title="new",
            status=ItemStatus.REJECTED,
        )
        s.add_all([old, recent])
        await s.flush()
        old.terminal_at = now - timedelta(days=8)  # past the 7d window
        recent.terminal_at = now - timedelta(days=2)  # still inside
    n = await retention.purge_item_photos(sm, mem_storage, days=7, batch=50)
    assert n == 1
    async with sm() as s:
        assert (await s.get(Item, old.id)).photos == []
        assert (await s.get(Item, recent.id)).photos == ["items/recent.jpg"]
    assert "items/old.jpg" not in mem_storage.store
    assert await retention.purge_item_photos(sm, mem_storage, days=7, batch=50) == 0  # idempotent


# ───────────────────────────── chat purge (D-32) ─────────────────────────────


async def test_chat_purge_window_and_idempotent(sm: async_sessionmaker[AsyncSession]) -> None:
    g = await _user(sm, "+79993330030")
    r = await _user(sm, "+79993330031")
    cid = await _category(sm)
    now = datetime.now(UTC)
    async with sm() as s, s.begin():
        item = Item(owner_id=g, category_id=cid, photos=["a.jpg"], title="x")
        s.add(item)
        await s.flush()
        old = Deal(
            item_id=item.id,
            giver_id=g,
            receiver_id=r,
            status=DealStatus.COMPLETED,
            receiver_confirmed_at=now - timedelta(days=91),
        )
        s.add(old)
        await s.flush()
        s.add(ChatMessage(deal_id=old.id, sender_id=g, text="привет"))
    storage = MemoryStorageProvider()
    n = await retention.purge_chats(sm, storage, days=90, hard_max_days=365, batch=100)
    assert n == 1
    # idempotent (no messages left)
    assert await retention.purge_chats(sm, storage, days=90, hard_max_days=365, batch=100) == 0


# ───────────────────────────── phone pseudonymization (D-32) ─────────────────────────────


def _settings() -> Settings:
    return Settings(
        _env_file=None,  # type: ignore[call-arg]
        phone_hash_salt="test-salt",
        phone_pseudonymize_days=30,
        phone_hash_ttl_days=365,
    )


async def test_phone_pseudonymize_window_and_profile_null(
    sm: async_sessionmaker[AsyncSession],
) -> None:
    now = datetime.now(UTC)
    async with sm() as s, s.begin():
        u = User(
            phone="+79993330040",
            name="Аня",
            avatar_url="http://a",
            city="moscow",
            deleted_at=now - timedelta(days=31),
        )
        s.add(u)
        await s.flush()
        s.add(DeviceToken(user_id=u.id, token="tok", platform="fcm"))
        uid = u.id
    n = await retention.pseudonymize_phones(sm, settings=_settings())
    assert n == 1
    async with sm() as s:
        u = await s.get(User, uid)
        assert u is not None and u.phone.startswith("pseudo:") and u.name is None and u.city is None
        # Device tokens of a deleted account are dropped.
        assert await s.scalar(text("SELECT count(*) FROM device_tokens")) == 0
    # Fresh deletion (29d) is NOT pseudonymized.
    async with sm() as s, s.begin():
        s.add(User(phone="+79993330041", deleted_at=now - timedelta(days=29)))
    await retention.pseudonymize_phones(sm, settings=_settings())
    async with sm() as s:
        fresh = await s.scalar(text("SELECT phone FROM users WHERE phone = '+79993330041'"))
        assert fresh == "+79993330041"  # untouched


async def test_phone_hash_purged_after_ttl(sm: async_sessionmaker[AsyncSession]) -> None:
    now = datetime.now(UTC)
    async with sm() as s, s.begin():
        u = User(phone="pseudo:" + "a" * 64, deleted_at=now - timedelta(days=400))
        s.add(u)
        await s.flush()
        uid = u.id
    await retention.pseudonymize_phones(sm, settings=_settings())
    async with sm() as s:
        u = await s.get(User, uid)
        assert u is not None and u.phone == f"purged:{uid}"


# ───────────────────────────── account deletion (D-33) ─────────────────────────────


async def test_delete_account_blocks_auth_and_idempotent(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    uid = await _user(sm, "+79993330050")
    r = await api.delete("/users/me", headers=_auth(uid))
    assert r.status_code == 204
    # Auth blocked everywhere after deletion.
    assert (await api.get("/users/me", headers=_auth(uid))).status_code == 403
    async with sm() as s:
        u = await s.get(User, uid)
        assert u is not None and u.deleted_at is not None and u.name is None


async def test_delete_account_purges_item_geo(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    """M2 (security-audit / D-43): deleting an account nulls the private pickup point on the user's
    pinned items immediately (not only whenever the retention purge_precise_geo eventually fires),
    so the true home-area coordinate never lingers."""
    uid = await _user(sm, "+79993330070")
    cid = await _category(sm)
    async with sm() as s, s.begin():
        item = Item(
            owner_id=uid,
            category_id=cid,
            photos=["a.jpg"],
            title="x",
            status=ItemStatus.ACTIVE,
            geo_pinned=True,
            lat=55.76,
            lon=37.62,
        )
        s.add(item)
        await s.flush()
        iid = item.id
    assert (await api.delete("/users/me", headers=_auth(uid))).status_code == 204
    async with sm() as s:
        it = await s.get(Item, iid)
        assert it is not None and it.geo_pinned is False and it.lat is None and it.lon is None


async def test_delete_account_closes_open_items(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    """BA-gap fix: deleting an account retires its still-open items (→ REJECTED) so a deleted
    account's giveaways leave the feed and can't spawn a deal with an absent giver. An already
    terminal item (HANDED_OVER) is left untouched.

    B-85: `terminal_at` проверяется отдельно. Закрытие идёт массовым `update()`, а слушатель
    `models/lifecycle.py` сидит на `before_flush` и видит только ORM-присваивания — то есть на
    этом пути не срабатывал вовсе, вопреки комментарию в коде. Якорь оставался NULL, а
    `purge_item_photos` берёт строки строго по `terminal_at IS NOT NULL`: фото вещей удалившегося
    аккаунта не покрывались ретеншном НИКОГДА."""
    uid = await _user(sm, "+79993330080")
    cid = await _category(sm)
    async with sm() as s, s.begin():
        active = Item(
            owner_id=uid, category_id=cid, photos=["a.jpg"], title="x", status=ItemStatus.ACTIVE
        )
        done = Item(
            owner_id=uid,
            category_id=cid,
            photos=["b.jpg"],
            title="y",
            status=ItemStatus.HANDED_OVER,
        )
        s.add_all([active, done])
        await s.flush()
        aid, did = active.id, done.id
    assert (await api.delete("/users/me", headers=_auth(uid))).status_code == 204
    async with sm() as s:
        a = await s.get(Item, aid)
        d = await s.get(Item, did)
        assert a is not None and a.status == ItemStatus.REJECTED  # open item retired
        assert a.terminal_at is not None  # B-85: якорь ретеншна проставлен явно
        assert d is not None and d.status == ItemStatus.HANDED_OVER  # terminal stays as-is


async def test_delete_account_blocked_by_live_deal(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession]
) -> None:
    g = await _user(sm, "+79993330060")
    r = await _user(sm, "+79993330061")
    cid = await _category(sm)
    async with sm() as s, s.begin():
        item = Item(
            owner_id=g, category_id=cid, photos=["a.jpg"], title="x", status=ItemStatus.RESERVED
        )
        s.add(item)
        await s.flush()
        s.add(Deal(item_id=item.id, giver_id=g, receiver_id=r, status=DealStatus.AGREED))
    resp = await api.delete("/users/me", headers=_auth(g))
    assert resp.status_code == 409 and resp.json()["error"] == "active_deal_exists"


async def test_consent_survives_physical_user_deletion(
    sm: async_sessionmaker[AsyncSession],
) -> None:
    uid = await _user(sm, "+79993330070")
    async with sm() as s, s.begin():
        s.add(
            UserConsent(
                user_id=uid,
                consent_version="1.0",
                phone_pd=True,
                geo_pd=True,
                trans_border=True,
                age18=True,
                tos=True,
            )
        )
    # Physical delete of the user → SET NULL keeps the consent audit row (D-33).
    async with sm() as s, s.begin():
        await s.execute(text("DELETE FROM users WHERE id = :i"), {"i": uid})
    async with sm() as s:
        row = await s.scalar(text("SELECT user_id FROM user_consents WHERE consent_version='1.0'"))
        cnt = await s.scalar(text("SELECT count(*) FROM user_consents"))
        assert cnt == 1 and row is None  # survives, user_id nulled


async def test_chat_purge_admin_giver_dispute(sm: async_sessionmaker[AsyncSession]) -> None:
    """QS-H3 (B-65): a dispute resolved for the GIVER (admin_resolve outcome=giver) → COMPLETED with
    BOTH receiver_confirmed_at AND cancelled_at NULL. purge_chats must still delete its (mod-
    read, most sensitive) transcript — anchored on disputed_at. Previously it was never purged."""
    g = await _user(sm, "+79993330090")
    r = await _user(sm, "+79993330091")
    cid = await _category(sm)
    now = datetime.now(UTC)
    async with sm() as s, s.begin():
        item = Item(owner_id=g, category_id=cid, photos=["a.jpg"], title="x")
        s.add(item)
        await s.flush()
        deal = Deal(item_id=item.id, giver_id=g, receiver_id=r, status=DealStatus.COMPLETED)
        s.add(deal)
        await s.flush()
        deal.disputed_at = now - timedelta(days=91)  # disputed + resolved long ago
        assert deal.receiver_confirmed_at is None and deal.cancelled_at is None  # the H3 shape
        s.add(ChatMessage(deal_id=deal.id, sender_id=g, text="спор о передаче"))
    n = await retention.purge_chats(
        sm, MemoryStorageProvider(), days=90, hard_max_days=365, batch=100
    )
    assert n == 1  # purged via the disputed_at fallback anchor (was 0 before the fix)


@pytest.mark.asyncio
async def test_purge_orphan_tryon_src() -> None:
    """Ревью-неблокер (tester MEDIUM-2): tryon-src старше N часов — сирота (цепочка живёт
    минуты) → удаляется; свежие и чужие префиксы не трогаются."""
    storage = MemoryStorageProvider()
    await storage.put("tryon-src/old.jpg", b"x", "image/jpeg")
    await storage.put("tryon-src/fresh.jpg", b"y", "image/jpeg")
    await storage.put("tryon/result.png", b"z", "image/png")  # не под префиксом — не трогаем
    storage.put_at["tryon-src/old.jpg"] = datetime.now(UTC) - timedelta(hours=25)
    purged = await retention.purge_orphan_tryon_src(storage, hours=24)
    assert purged == 1
    assert "tryon-src/old.jpg" not in storage.store
    assert "tryon-src/fresh.jpg" in storage.store
    assert "tryon/result.png" in storage.store


@pytest.mark.asyncio
async def test_sweep_stuck_wardrobe_bg(sm: async_sessionmaker[AsyncSession]) -> None:
    """Ревью-неблокер (tester LOW-1): PENDING без живой bg-джобы старше N минут → FAILED
    (у юзера появляется «Повторить»); свежий PENDING не трогается."""
    uid = await _user(sm, "+79993330092")
    async with sm() as s, s.begin():
        stuck = WardrobeItem(
            user_id=uid,
            source_type=WardrobeSourceType.OWN,
            original_photo_key="wardrobe/stuck.jpg",
            bg_status=BgStatus.PENDING,
        )
        fresh = WardrobeItem(
            user_id=uid,
            source_type=WardrobeSourceType.OWN,
            original_photo_key="wardrobe/fresh.jpg",
            bg_status=BgStatus.PENDING,
        )
        s.add_all([stuck, fresh])
        await s.flush()
        # Явный сет updated_at подавляет onupdate → бэкдейт сохранится.
        stuck.updated_at = datetime.now(UTC) - timedelta(minutes=31)
        stuck_id, fresh_id = stuck.id, fresh.id
    swept = await sweep_stuck_wardrobe_bg(sm, minutes=30)
    assert swept == 1
    async with sm() as s:
        assert (await s.get(WardrobeItem, stuck_id)).bg_status is BgStatus.FAILED  # type: ignore[union-attr]
        assert (await s.get(WardrobeItem, fresh_id)).bg_status is BgStatus.PENDING  # type: ignore[union-attr]


# ───────────── гарды конфигурации и изоляция проходов (security review 2026-08-19) ─────────────


@pytest.mark.parametrize(
    "field",
    [
        "chat_hard_max_days",
        "chat_purge_days",
        "chat_photo_purge_days",
        "chat_photo_orphan_days",
        "photo_purge_days",
        "phone_pseudonymize_days",
        "phone_hash_ttl_days",
        "swipe_left_retention_days",
        "analytics_session_retention_days",
        # D-183: снятие привязки событий к человеку — тот же предикат `created_at < now - N`.
        "analytics_actor_retention_days",
        "feedback_retention_days",
        "pickup_request_retention_days",
        "pickup_request_max_age_days",
        "tryon_src_orphan_hours",
        "tryon_orphan_grace_hours",
        # Ревью правок 2026-08-20: окно журнала модератора (D-113) приехало ПОСЛЕ H-3 и в этот
        # список никто не дописал. `purge_admin_audit` устроен так же (`created_at < now - N`),
        # то есть при N=0 первый же ночной прогон сносит журнал целиком — а он append-only и
        # восстановлению не подлежит.
        "admin_audit_retention_days",
    ],
)
def test_retention_window_rejects_zero(field: str) -> None:
    """H-3: у окон не было нижней границы, а предикаты — `created_at < now - N`.

    При N=0 порог становится «сейчас» и проход сносит ВСЁ, что попадает под остальные условия —
    включая переписку живых сделок и необработанные заявки на вывоз. Ноль здесь особенно опасен
    тем, что это ровно то значение, которым оператор попытался бы «выключить» проход: семантики
    `0 = off` в модуле нет нигде. Прод-конфиг живёт в UI Coolify, где он правится руками и уже
    однажды разъезжался между бэком и воркером.
    """
    with pytest.raises(ValidationError):
        Settings(_env_file=None, **{field: 0})  # type: ignore[call-arg,arg-type]
    with pytest.raises(ValidationError):
        Settings(_env_file=None, **{field: -1})  # type: ignore[call-arg,arg-type]
    assert getattr(Settings(_env_file=None, **{field: 1}), field) == 1  # type: ignore[call-arg,arg-type]


@pytest.mark.parametrize(
    "field",
    [
        "wardrobe_own_uploads_max_per_day",
        "look_tryon_daily_cap",
        # §3.3: кап отрисовок образа дня. Приехал после этого теста и в список не попал, а устроен
        # он ровно так же — при cap=0 гардероб перестал бы показывать картинку у ВСЕХ и с первого
        # запроса, молча (упор в кап намеренно не ошибка, слейт отдаётся без кадра).
        "daily_look_renders_max_per_day",
    ],
)
def test_daily_cap_rejects_zero(field: str) -> None:
    """Ревью правок 2026-08-20: у дневных капов гардероба и примерки образа нет нижней границы.

    Это H-3 наоборот. Там ноль СНОСИЛ данные, здесь — глушит фичу: `_enforce_day_bucket`
    сравнивает `счётчик >= cap`, и при cap<=0 условие истинно ещё до первого инкремента, то есть
    429 приходит на КАЖДЫЙ запрос, включая самый первый за сутки. Гардероб и примерка перестают
    работать у всех разом, а выглядит это как «сервис лежит», не как «сработал лимит».

    Ноль здесь особенно вероятен: семантики `0 = без ограничения` в модуле нет нигде, но ровно
    его впишет оператор, желая «выключить кап». Прод-конфиг живёт в UI Coolify и правится руками.

    Отдельный тест, а не строка в `test_retention_window_rejects_zero`: у окон ретеншна и у
    квотных капов совпадает только запрет нуля, а последствия и мотивировка разные — слив их в
    один список, мы бы потеряли объяснение, ради которого гард и стоит.
    """
    with pytest.raises(ValidationError):
        Settings(_env_file=None, **{field: 0})  # type: ignore[call-arg,arg-type]
    with pytest.raises(ValidationError):
        Settings(_env_file=None, **{field: -1})  # type: ignore[call-arg,arg-type]
    assert getattr(Settings(_env_file=None, **{field: 1}), field) == 1  # type: ignore[call-arg,arg-type]


async def test_run_retention_isolates_a_failing_pass(
    sm: async_sessionmaker[AsyncSession],
    mem_storage: MemoryStorageProvider,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """M-10: `run_retention` была плоской цепочкой `await` без единого try/except.

    Сбой ЛЮБОГО прохода (икота S3, таймаут БД) обрывал все следующие — включая
    `pseudonymize_phones`, `purge_feedback`, `purge_pickup_requests`. Молча: финальный `_log.info`
    просто не выполнялся, и в тот день ПД жили дольше опубликованной политики без единого сигнала.

    Это entrypoint крона — он бежит ночью, без человека. Тестов у него не было вообще.
    """
    monkeypatch.setattr(retention, "SessionFactory", sm)
    ran: list[str] = []

    async def boom(*a: object, **kw: object) -> int:
        raise RuntimeError("S3 икнул")

    async def later(*a: object, **kw: object) -> int:
        ran.append("phones")
        return 7

    monkeypatch.setattr(retention, "purge_item_photos", boom)  # ПЕРВЫЙ проход
    monkeypatch.setattr(retention, "pseudonymize_phones", later)  # сильно ПОЗЖЕ по цепочке

    result = await retention.run_retention({"storage": mem_storage})

    assert ran == ["phones"], "падение первого прохода отменило последующие"
    assert result["photos"] == retention._FAILED  # отличимо от «0 строк подошло»
    assert result["phones"] == 7


async def test_run_retention_reports_failure_distinctly_from_zero(
    sm: async_sessionmaker[AsyncSession],
    mem_storage: MemoryStorageProvider,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Сентинел `_FAILED` (−1), а не 0: «упал» и «нечего было чистить» — разные события, и на
    пустой базе все проходы честно возвращают 0. Если бы сбой писался нулём, ночная авария
    выглядела бы в логе как спокойная ночь."""
    monkeypatch.setattr(retention, "SessionFactory", sm)
    clean = await retention.run_retention({"storage": mem_storage})
    assert set(clean.values()) == {0}, clean
    assert retention._FAILED not in clean.values()


async def test_the_orphan_sweep_does_not_stand_before_the_pd_passes(
    sm: async_sessionmaker[AsyncSession],
    mem_storage: MemoryStorageProvider,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Свип осиротевших кадров примерки (`tryon/`) не имеет права стоять перед ПД-проходами.

    `_pass` (M-10) изолирует ИСКЛЮЧЕНИЕ внутри прохода, и это ровно та защита, которой здесь мало.
    Единственный реальный способ уронить цепочку другой: `WorkerSettings.job_timeout` один на все
    джобы и посчитан от лестницы модерации, а не от ретеншна. Когда он истекает, ARQ отменяет
    корутину — а `CancelledError` это BaseException, `except Exception` его не ловит, и всё, что
    стоит ПОСЛЕ, в ту ночь не бежит вовсе.

    Именно так это здесь и воспроизведено: отмена, а не `RuntimeError`. Свип листает весь префикс
    `tryon/`, где композиты копятся месяцами (он судит по ссылкам, а не по возрасту), то есть он
    самый вероятный кандидат съесть остаток бюджета. За ним стояли четыре прохода со своими
    ПД-обязательствами — `feedback`, `admin_audit`, `wardrobes`, `pickup_requests`, — и цена их
    пропуска это сутки хранения чужих телефонов и свободного текста сверх опубликованной политики.
    """
    import asyncio

    monkeypatch.setattr(retention, "SessionFactory", sm)
    ran: list[str] = []

    def _recorder(label: str):
        async def _pass_body(*a: object, **kw: object) -> int:
            ran.append(label)
            return 0

        return _pass_body

    for name, label in (
        ("purge_feedback", "feedback"),
        ("purge_admin_audit", "admin_audit"),
        ("purge_deleted_user_wardrobes", "wardrobes"),
        ("purge_pickup_requests", "pickup_requests"),
    ):
        monkeypatch.setattr(retention, name, _recorder(label))

    async def cancelled(*a: object, **kw: object) -> int:
        raise asyncio.CancelledError

    monkeypatch.setattr(retention, "purge_orphan_tryon_composites", cancelled)

    with pytest.raises(asyncio.CancelledError):
        await retention.run_retention({"storage": mem_storage})

    assert ran == ["feedback", "admin_audit", "wardrobes", "pickup_requests"], (
        f"свип сирот съел бюджет раньше ПД-проходов, успели только {ran}"
    )


# ───────────── гардероб при удалении аккаунта (security review 2026-08-19, HIGH) ─────────────


async def _wardrobe_photo(
    sm: async_sessionmaker[AsyncSession], storage: MemoryStorageProvider, uid: int, tag: str
) -> tuple[int, str, str]:
    """Вещь гардероба с ОБОИМИ файлами в хранилище: оригинал + вырезанный силуэт."""
    orig, cut = f"wardrobe/{tag}-orig.jpg", f"wardrobe/{tag}-cut.png"
    await storage.put(orig, b"orig-bytes", "image/jpeg")
    await storage.put(cut, b"cut-bytes", "image/png")
    async with sm() as s, s.begin():
        wi = WardrobeItem(
            user_id=uid,
            source_type=WardrobeSourceType.OWN,
            original_photo_key=orig,
            cutout_photo_key=cut,
            bg_status=BgStatus.DONE,
        )
        s.add(wi)
        await s.flush()
        return wi.id, orig, cut


async def test_delete_account_purges_wardrobe_photos(
    sm: async_sessionmaker[AsyncSession], mem_storage: MemoryStorageProvider
) -> None:
    """HIGH: слова `wardrobe` не было ни в `account_service`, ни в `retention` — ни разу.

    Фото своей одежды снимают дома; `storage.py` сам их классифицирует как «могут включать
    интерьеры квартир». Удаление аккаунта — SOFT, строка `User` не исчезает никогда, поэтому
    `ondelete=CASCADE` на `wardrobe_items.user_id` не срабатывает и подобрать их было некому:
    интерьер квартиры удалившегося человека жил в S3 бессрочно, вопреки докстрингу
    `delete_account` («no file kept past its reference») и п. 6.8 оферты.
    """
    uid = await _user(sm, "+79993330200")
    wid, orig, cut = await _wardrobe_photo(sm, mem_storage, uid, "gone")
    assert await mem_storage.get(orig) == b"orig-bytes"

    await account_service.delete_account(sm, user_id=uid, storage=mem_storage)

    async with sm() as s:
        assert await s.get(WardrobeItem, wid) is None, "строка гардероба пережила удаление"
    assert orig not in mem_storage.store and cut not in mem_storage.store


async def test_delete_account_leaves_other_users_wardrobe_alone(
    sm: async_sessionmaker[AsyncSession], mem_storage: MemoryStorageProvider
) -> None:
    """Контроль на слишком широкий `delete`: чистится ТОЛЬКО гардероб удаляемого."""
    victim = await _user(sm, "+79993330201")
    bystander = await _user(sm, "+79993330202")
    _, v_orig, _ = await _wardrobe_photo(sm, mem_storage, victim, "victim")
    b_id, b_orig, _ = await _wardrobe_photo(sm, mem_storage, bystander, "bystander")

    await account_service.delete_account(sm, user_id=victim, storage=mem_storage)

    async with sm() as s:
        assert await s.get(WardrobeItem, b_id) is not None
    assert await mem_storage.get(b_orig) == b"orig-bytes"
    assert v_orig not in mem_storage.store


async def test_retention_sweeps_wardrobes_of_already_deleted_accounts(
    sm: async_sessionmaker[AsyncSession], mem_storage: MemoryStorageProvider
) -> None:
    """Бэклог: у всех, кто удалился ДО правки, фото остались, а `delete_account` для них выходит
    рано по идемпотентности (`deleted_at is not None`) и второй раз не отработает. Этот проход —
    единственный, кто их подберёт; он же страховка на будущее."""
    uid = await _user(sm, "+79993330203")
    wid, orig, cut = await _wardrobe_photo(sm, mem_storage, uid, "backlog")
    # Имитируем «удалён ещё до правки»: аккаунт закрыт, гардероб на месте.
    async with sm() as s, s.begin():
        u = await s.get(User, uid)
        assert u is not None
        u.deleted_at = datetime.now(UTC) - timedelta(days=200)

    n = await retention.purge_deleted_user_wardrobes(sm, mem_storage, batch=100, grace_days=30)

    assert n == 1
    async with sm() as s:
        assert await s.get(WardrobeItem, wid) is None
    assert orig not in mem_storage.store and cut not in mem_storage.store
    # Идемпотентность: повтор — no-op, как у всех проходов ретеншна.
    assert (
        await retention.purge_deleted_user_wardrobes(sm, mem_storage, batch=100, grace_days=30) == 0
    )


async def test_retention_never_touches_a_live_users_wardrobe(
    sm: async_sessionmaker[AsyncSession], mem_storage: MemoryStorageProvider
) -> None:
    """Якорь прохода — `deleted_at`, и только он. Живой гардероб трогать нельзя ни при каких
    окнах: у этого прохода порога по возрасту нет вовсе, так что ошибка была бы мгновенной."""
    alive = await _user(sm, "+79993330204")
    wid, orig, _ = await _wardrobe_photo(sm, mem_storage, alive, "alive")
    assert (
        await retention.purge_deleted_user_wardrobes(sm, mem_storage, batch=100, grace_days=30) == 0
    )
    async with sm() as s:
        assert await s.get(WardrobeItem, wid) is not None
    assert await mem_storage.get(orig) == b"orig-bytes"


async def test_wardrobe_purge_respects_the_reactivation_window(
    sm: async_sessionmaker[AsyncSession], mem_storage: MemoryStorageProvider
) -> None:
    """Ревью деплоя 2026-08-20: `/auth/reactivate` возвращает аккаунт 30 дней (пока
    `pseudonymize_phones` не захешировал телефон). Проход же уносил бы шкаф ПЕРВОЙ ЖЕ ночью —
    человек восстанавливался бы в пустой гардероб, и починить это было бы нечем.

    Окно берём то же самое, что у псевдонимизации: пока аккаунт можно вернуть, его шкаф
    неприкосновенен.
    """
    uid = await _user(sm, "+79993330205")
    wid, orig, _ = await _wardrobe_photo(sm, mem_storage, uid, "recent")
    async with sm() as s, s.begin():
        u = await s.get(User, uid)
        assert u is not None
        u.deleted_at = datetime.now(UTC) - timedelta(days=3)  # ещё можно восстановиться

    assert (
        await retention.purge_deleted_user_wardrobes(sm, mem_storage, batch=100, grace_days=30) == 0
    )
    async with sm() as s:
        assert await s.get(WardrobeItem, wid) is not None
    assert await mem_storage.get(orig) == b"orig-bytes"

    # Окно истекло — теперь уносим.
    async with sm() as s, s.begin():
        u = await s.get(User, uid)
        assert u is not None
        u.deleted_at = datetime.now(UTC) - timedelta(days=31)
    assert (
        await retention.purge_deleted_user_wardrobes(sm, mem_storage, batch=100, grace_days=30) == 1
    )


async def test_wardrobe_row_is_kept_when_the_photo_delete_fails(
    sm: async_sessionmaker[AsyncSession],
    mem_storage: MemoryStorageProvider,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Ревью деплоя 2026-08-20: комментарий обещал «остаток подберёт следующий прогон», а это
    было НЕПРАВДОЙ — строки удалялись первыми, и следующий прогон выводит ключи джойном к уже
    удалённым строкам. Один сетевой сбой = фото интерьера квартиры остаётся в приватном бакете
    навсегда, без единой ссылки на него. Свипа по префиксу `wardrobe/` в проекте нет.

    Теперь строка — указатель для ретрая: не удалось снести объект, строку не трогаем.
    """
    uid = await _user(sm, "+79993330206")
    wid, orig, _ = await _wardrobe_photo(sm, mem_storage, uid, "flaky")
    async with sm() as s, s.begin():
        u = await s.get(User, uid)
        assert u is not None
        u.deleted_at = datetime.now(UTC) - timedelta(days=31)

    async def boom(key: str) -> None:
        raise RuntimeError("S3 недоступен")

    monkeypatch.setattr(mem_storage, "delete", boom)
    assert (
        await retention.purge_deleted_user_wardrobes(sm, mem_storage, batch=100, grace_days=30) == 0
    )
    async with sm() as s:
        assert await s.get(WardrobeItem, wid) is not None, "строку снесли — ключ потерян навсегда"

    # S3 ожил — следующий прогон действительно подбирает остаток.
    monkeypatch.undo()
    assert (
        await retention.purge_deleted_user_wardrobes(sm, mem_storage, batch=100, grace_days=30) == 1
    )
    assert orig not in mem_storage.store


async def test_run_retention_actually_invokes_every_pass(
    sm: async_sessionmaker[AsyncSession],
    mem_storage: MemoryStorageProvider,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Крон обязан ДЁРГАТЬ каждый проход, а не просто иметь ключ в результате.

    Ревью правок 2026-08-20 (P1-5): если отвязать `purge_admin_audit` и
    `purge_deleted_user_wardrobes` от `run_retention`, оставив их ключи в возвращаемом словаре с
    нулями, набор остаётся зелёным. Существующий `..._reports_failure_distinctly_from_zero`
    сверяет ЗНАЧЕНИЯ (`set(values) == {0}`), а не факт вызова, поэтому молчит.

    Цена молчания: единственный проход, подбирающий бэклог гардеробов уже удалённых аккаунтов
    (находка HIGH), тихо не бежит; журнал аудита копится сверх трёх лет — хранение без цели,
    ст. 5 ч. 7.

    Проверяем именно ВЫЗОВ: подменяем каждый проход счётчиком.
    """
    monkeypatch.setattr(retention, "SessionFactory", sm)
    called: list[str] = []

    def _spy(name: str, value: int = 0):  # noqa: ANN202 — локальная фабрика заглушек
        async def _fake(*_a: object, **_kw: object) -> int:
            called.append(name)
            return value

        return _fake

    passes = {
        "purge_item_photos": "photos",
        "purge_precise_geo": "geo",
        "purge_chat_photos": "chat_photos",
        "purge_chats": "chats",
        "purge_orphan_chat_photos": "chat_photo_orphans",
        "pseudonymize_phones": "phones",
        "cleanup_swipe_lefts": "swipe_lefts",
        "purge_session_analytics": "analytics",
        "purge_orphan_tryon_src": "tryon_src_orphans",
        "purge_orphan_tryon_composites": "tryon_composite_orphans",
        "purge_orphan_tryon_videos": "tryon_video_orphans",
        "purge_feedback": "feedback",
        "purge_pickup_requests": "pickup_requests",
        "purge_moodboard": "moodboard",  # D-182
        "purge_orphan_moodboard_photos": "moodboard_photo_orphans",
        "purge_admin_audit": "admin_audit",
        "purge_deleted_user_wardrobes": "wardrobes",
        "purge_deleted_user_signals": "deleted_user_signals",
        "purge_shop_out_intents": "shop_out_intents",
        "purge_shop_interactions": "shop_interactions",
        "null_stale_shop_positions": "shop_interaction_positions",
    }
    for attr, label in passes.items():
        monkeypatch.setattr(retention, attr, _spy(label))

    result = await retention.run_retention({"storage": mem_storage})

    missing = sorted(set(passes.values()) - set(called))
    assert missing == [], f"крон не вызвал проходы: {missing}"
    # И результат обязан нести ключ на каждый — иначе сбой прохода потеряется в отчёте.
    for label in passes.values():
        assert label in result, f"{label} нет в результате run_retention"


async def test_orphan_model_photos_go_but_chosen_ones_stay(
    sm: async_sessionmaker, mem_storage: MemoryStorageProvider
) -> None:
    """§3.3: у фото модели правило уборки ДРУГОЕ, чем у одноразового фото тела, и перепутать их
    дорого.

    Фото тела одноразовое: всё старше пары часов — гарантированный сирота. Фото модели постоянное:
    человек выбрал его один раз и пользуется месяцами, так что «старое» ничего не значит. Сирота
    здесь — то, на что не ссылается ни один пользователь. Возраст остаётся только защитой от окна
    между заливкой и коммитом строки.
    """
    old = datetime.now(UTC) - timedelta(days=30)
    async with sm() as s, s.begin():
        u = User(phone="+79997770099", district="Хамовники")
        u.tryon_model_key = "tryon-model/chosen.jpg"
        s.add(u)

    await mem_storage.put("tryon-model/chosen.jpg", b"mine", "image/jpeg")
    await mem_storage.put("tryon-model/dropped.jpg", b"old", "image/jpeg")
    await mem_storage.put("tryon-model/fresh.jpg", b"new", "image/jpeg")
    mem_storage.put_at["tryon-model/chosen.jpg"] = old
    mem_storage.put_at["tryon-model/dropped.jpg"] = old

    purged = await retention.purge_orphan_tryon_models(sm, mem_storage, hours=24)
    assert purged == 1
    assert "tryon-model/chosen.jpg" in mem_storage.store, "выбранное фото удалено — модель пропала"
    assert "tryon-model/dropped.jpg" not in mem_storage.store
    assert "tryon-model/fresh.jpg" in mem_storage.store, "свежее ещё не привязано — не сирота"


async def test_orphan_tryon_composites_go_but_referenced_frames_stay(
    sm: async_sessionmaker, mem_storage: MemoryStorageProvider
) -> None:
    """Свип `tryon/` — самые чувствительные объекты проекта, и до сих пор их не подметал никто.

    Это не фото вещи и не фото тела до примерки: это готовый кадр, где на фигуре человека надета
    вещь, а у своего фото — ещё и с его лицом. Соседние префиксы `tryon-src/` и `tryon-model/`
    закрыты свипами с самого начала, этот не был закрыт ничем.

    Дыра детерминированная, а не «моргнул S3»: строка исчезает раньше файла в трёх местах, и все
    три глушат ошибку хранилища через `contextlib.suppress` — чистка старых слейтов, сброс кадра
    при смене фигуры и ручное удаление образа. Одного неудачного `delete` хватает, чтобы ключ был
    потерян навсегда: строки, которая на него указывала, уже нет.

    Правило — как у фото модели, а не как у одноразового фото тела: сирота тот, на кого не
    ссылается ни одна строка, а не тот, кто просто стар. Кадр примерки живёт столько же, сколько
    образ, то есть месяцами. Возраст остаётся защитой от окна между заливкой и коммитом.

    Ссылок ДВЕ таблицы: образ (`Look.tryon_result_key`) и одиночная примерка вещи
    (`TryOnResult.result_key`). Забыть вторую значит стирать людям оплаченные результаты.
    """
    from app.models.look import Look
    from app.models.tryon_result import TryOnResult

    old = datetime.now(UTC) - timedelta(days=30)
    uid = await _user(sm, "+79997770101")
    async with sm() as s, s.begin():
        s.add(Look(user_id=uid, tryon_result_key="tryon/look.jpg"))
        s.add(TryOnResult(user_id=uid, item_id=None, result_key="tryon/single.jpg"))

    for key in ("tryon/look.jpg", "tryon/single.jpg", "tryon/lost.jpg", "tryon/just-now.jpg"):
        await mem_storage.put(key, b"frame", "image/jpeg")
    # Соседние префиксы обязаны остаться нетронутыми: у них свои свипы и свои правила.
    await mem_storage.put("tryon-src/body.jpg", b"body", "image/jpeg")
    await mem_storage.put("tryon-model/figure.jpg", b"figure", "image/jpeg")
    for key in ("tryon/look.jpg", "tryon/single.jpg", "tryon/lost.jpg", "tryon-src/body.jpg"):
        mem_storage.put_at[key] = old

    purged = await retention.purge_orphan_tryon_composites(sm, mem_storage, hours=24)
    assert purged == 1
    assert "tryon/lost.jpg" not in mem_storage.store, "осиротевший кадр примерки остался лежать"
    assert "tryon/look.jpg" in mem_storage.store, "стёрли кадр живого образа"
    assert "tryon/single.jpg" in mem_storage.store, "стёрли оплаченный результат примерки вещи"
    assert "tryon/just-now.jpg" in mem_storage.store, "кадр ещё заливается — не сирота"
    assert "tryon-src/body.jpg" in mem_storage.store, "свип залез в чужой префикс"
    assert "tryon-model/figure.jpg" in mem_storage.store, "свип залез в чужой префикс"


async def test_orphan_tryon_videos_go_but_referenced_stay(
    sm: async_sessionmaker, mem_storage: MemoryStorageProvider
) -> None:
    """SWAP 2.0 (security 19.10 HIGH-1): видео на ней без строки образа — сирота с лицом и телом.
    Удаление образа входа глушит ошибку хранилища, и без свипа ключ терялся навсегда."""
    from app.models.look import Look

    old = datetime.now(UTC) - timedelta(days=30)
    uid = await _user(sm, "+79997770111")
    async with sm() as s, s.begin():
        s.add(Look(user_id=uid, kind="onboarding", video_key="tryon-video/live.mp4"))
    for key in ("tryon-video/live.mp4", "tryon-video/lost.mp4", "tryon-video/just-now.mp4"):
        await mem_storage.put(key, b"video", "video/mp4")
    await mem_storage.put("tryon/frame.jpg", b"frame", "image/jpeg")
    for key in ("tryon-video/live.mp4", "tryon-video/lost.mp4", "tryon/frame.jpg"):
        mem_storage.put_at[key] = old

    assert await retention.purge_orphan_tryon_videos(sm, mem_storage, hours=24) == 1
    assert "tryon-video/lost.mp4" not in mem_storage.store
    assert "tryon-video/live.mp4" in mem_storage.store
    assert "tryon-video/just-now.mp4" in mem_storage.store
    assert "tryon/frame.jpg" in mem_storage.store, "свип залез в чужой префикс"


async def test_a_failing_composite_sweep_does_not_take_the_passes_after_it(
    sm: async_sessionmaker[AsyncSession],
    mem_storage: MemoryStorageProvider,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Свип кадров примерки стоит в СЕРЕДИНЕ цепочки — двенадцатым из шестнадцати.

    Он ходит в хранилище, то есть падает от той же икоты S3, что и соседи, а после него идут
    четыре прохода с собственными ПД-обязательствами: `feedback` (D-72), `admin_audit` (D-113),
    `wardrobes` (находка HIGH 2026-08-19) и `pickup_requests`. Не будь изоляции, один сбой
    оставлял бы их всех непрогнанными на сутки — и в логе это выглядело бы как один упавший джоб.

    Изоляция общая (`_pass`, M-10) и заводить её отдельно не пришлось — но новый проход внесён в
    середину уже готовой цепочки, а такие вставки и ломают инварианты, которых никто не проверял
    на этом конкретном месте. Поэтому проверяем именно ЭТУ вставку, а не `_pass` вообще.
    """
    monkeypatch.setattr(retention, "SessionFactory", sm)
    ran: list[str] = []

    async def boom(*a: object, **kw: object) -> int:
        raise RuntimeError("S3 икнул на списке ключей")

    def _spy(name: str, value: int):  # noqa: ANN202 — локальная фабрика заглушек
        async def _fake(*_a: object, **_kw: object) -> int:
            ran.append(name)
            return value

        return _fake

    monkeypatch.setattr(retention, "purge_orphan_tryon_composites", boom)
    monkeypatch.setattr(retention, "purge_feedback", _spy("feedback", 1))
    monkeypatch.setattr(retention, "purge_admin_audit", _spy("admin_audit", 2))
    monkeypatch.setattr(retention, "purge_deleted_user_wardrobes", _spy("wardrobes", 3))
    monkeypatch.setattr(retention, "purge_pickup_requests", _spy("pickup_requests", 4))

    result = await retention.run_retention({"storage": mem_storage})

    assert result["tryon_composite_orphans"] == retention._FAILED
    assert ran == ["feedback", "admin_audit", "wardrobes", "pickup_requests"], (
        "падение свипа кадров примерки унесло проходы, идущие за ним"
    )
    assert result["feedback"] == 1
    assert result["wardrobes"] == 3
    assert result["pickup_requests"] == 4


async def test_shortening_the_body_photo_window_does_not_eat_paid_frames(
    sm: async_sessionmaker[AsyncSession],
    mem_storage: MemoryStorageProvider,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Две настройки, потому что причины разные.

    `tryon_src_orphan_hours` — ПД-политика сырого фото тела (D-37, ст. 18 ч. 5): сутки и ни часом
    больше, и правят её по юридическому поводу. `tryon_orphan_grace_hours` — техническая отсрочка
    для свипов, которые ищут сироту ПО ССЫЛКАМ: окно между `storage.put` и коммитом строки.

    Пока обе роли висели на одной переменной, разумная правка «пусть тело живёт не сутки, а час»
    начинала стирать кадры примерки, залитые час назад: строка у них ещё не закоммичена, значит по
    ссылкам они сироты, а по возрасту — уже старые. Оплачено, необратимо, без сигнала в логе.
    """
    monkeypatch.setattr(retention, "SessionFactory", sm)
    st = get_settings()
    monkeypatch.setattr(st, "tryon_src_orphan_hours", 1)  # укоротили ради 152-ФЗ
    monkeypatch.setattr(st, "tryon_orphan_grace_hours", 24)  # окно гонки не трогали

    two_hours_ago = datetime.now(UTC) - timedelta(hours=2)
    await mem_storage.put("tryon-src/body.jpg", b"body", "image/jpeg")
    await mem_storage.put("tryon/fresh-frame.jpg", b"frame", "image/jpeg")
    await mem_storage.put("tryon-model/fresh-figure.jpg", b"figure", "image/jpeg")
    for key in ("tryon-src/body.jpg", "tryon/fresh-frame.jpg", "tryon-model/fresh-figure.jpg"):
        mem_storage.put_at[key] = two_hours_ago

    result = await retention.run_retention({"storage": mem_storage})

    assert result["tryon_src_orphans"] == 1
    assert "tryon-src/body.jpg" not in mem_storage.store, "ПД-окно не сработало"
    assert "tryon/fresh-frame.jpg" in mem_storage.store, (
        "правка ПД-окна стёрла двухчасовой кадр примерки — за него уже заплачено"
    )
    assert "tryon-model/fresh-figure.jpg" in mem_storage.store, (
        "правка ПД-окна стёрла свежее фото фигуры"
    )


# ───────── сырьё/агрегат вкуса и закладки удалённых аккаунтов (гейт-прогон 2026-08-30) ─────────


async def _signal_rows(sm: async_sessionmaker[AsyncSession], uid: int) -> tuple[int, int, int]:
    """(item_interactions, user_category_taste, favorites) этого юзера."""
    async with sm() as s:
        counts = []
        for model in (ItemInteraction, UserCategoryTaste, Favorite):
            n = await s.scalar(select(func.count()).select_from(model).where(model.user_id == uid))
            counts.append(n or 0)
    return counts[0], counts[1], counts[2]


async def _seed_signals(
    sm: async_sessionmaker[AsyncSession], uid: int, item_id: int, *, n: int = 3
) -> None:
    async with sm() as s, s.begin():
        for _ in range(n):
            s.add(
                ItemInteraction(
                    user_id=uid,
                    item_id=item_id,
                    category_key="DRESSES",
                    group_key="DRESSES",
                    outcome=InteractionOutcome.SKIP,
                )
            )
        s.add(
            UserCategoryTaste(
                user_id=uid,
                category_key="DRESSES",
                season=TasteSeason.WINTER,
                season_year=2025,
                group_key="DRESSES",
                favorite_rate=0.7,
                skip_rate=0.3,
                sample_count=n,
                zoom_rate=0.0,
            )
        )
        s.add(Favorite(user_id=uid, item_id=item_id))


async def test_deleted_user_signals_purged_alive_untouched(
    sm: async_sessionmaker[AsyncSession],
) -> None:
    """HIGH (гейт-прогон 2026-08-30): сырьё вкуса, агрегат вкуса и закладки удалившегося жили
    бессрочно. `ondelete="CASCADE"` на всех трёх FK не срабатывает НИКОГДА — удаление аккаунта
    мягкое, строка `users` остаётся; в `retention.py` этих таблиц не было вовсе."""
    gone = await _user(sm, "+79993339001")
    alive = await _user(sm, "+79993339002")
    owner = await _user(sm, "+79993339003")
    cid = await _category(sm)
    async with sm() as s, s.begin():
        item = Item(owner_id=owner, category_id=cid, photos=["a.jpg"], title="x")
        s.add(item)
        await s.flush()
        item_id = item.id
    await _seed_signals(sm, gone, item_id)
    await _seed_signals(sm, alive, item_id)
    async with sm() as s, s.begin():
        u = await s.get(User, gone)
        assert u is not None
        u.deleted_at = datetime.now(UTC) - timedelta(days=31)

    purged = await retention.purge_deleted_user_signals(sm, batch=100, grace_days=30)

    assert purged == 5  # 3 сырья + 1 срез вкуса + 1 закладка
    assert await _signal_rows(sm, gone) == (0, 0, 0)
    assert await _signal_rows(sm, alive) == (3, 1, 1)  # живой не задет
    # Идемпотентность: повторный прогон не находит ничего и ничего не ломает.
    assert await retention.purge_deleted_user_signals(sm, batch=100, grace_days=30) == 0
    assert await _signal_rows(sm, alive) == (3, 1, 1)


async def test_deleted_user_signals_respect_grace_window(
    sm: async_sessionmaker[AsyncSession],
) -> None:
    """Grace — то же окно, что у псевдонимизации телефона и гардероба: пока `/auth/reactivate`
    может вернуть аккаунт, его лента и закладки неприкосновенны (иначе человек восстанавливается
    в пустоту, и починить это нечем)."""
    fresh = await _user(sm, "+79993339011")
    owner = await _user(sm, "+79993339012")
    cid = await _category(sm)
    async with sm() as s, s.begin():
        item = Item(owner_id=owner, category_id=cid, photos=["a.jpg"], title="x")
        s.add(item)
        await s.flush()
        item_id = item.id
    await _seed_signals(sm, fresh, item_id)
    async with sm() as s, s.begin():
        u = await s.get(User, fresh)
        assert u is not None
        u.deleted_at = datetime.now(UTC) - timedelta(days=5)  # внутри grace

    assert await retention.purge_deleted_user_signals(sm, batch=100, grace_days=30) == 0
    assert await _signal_rows(sm, fresh) == (3, 1, 1)


async def test_deleted_user_signals_batched_beyond_one_page(
    sm: async_sessionmaker[AsyncSession],
) -> None:
    """Батч меньше объёма → цикл обязан пройти несколько раз (item_interactions — будущая
    крупнейшая таблица, одиночный DELETE тут образцом не годится, §12.1)."""
    gone = await _user(sm, "+79993339021")
    owner = await _user(sm, "+79993339022")
    cid = await _category(sm)
    async with sm() as s, s.begin():
        item = Item(owner_id=owner, category_id=cid, photos=["a.jpg"], title="x")
        s.add(item)
        await s.flush()
        item_id = item.id
    await _seed_signals(sm, gone, item_id, n=7)
    async with sm() as s, s.begin():
        u = await s.get(User, gone)
        assert u is not None
        u.deleted_at = datetime.now(UTC) - timedelta(days=31)

    assert await retention.purge_deleted_user_signals(sm, batch=2, grace_days=30) == 9
    assert await _signal_rows(sm, gone) == (0, 0, 0)


# ───────── кумулятивный числитель «мимо» (аудит прод-логов 2026-09-01) ─────────
#
# Ретеншн `swipe_lefts` (7 суток, в строках `user_id`) и ночной пересчёт `left_count` вместе
# обнуляли числитель штрафа за отказы каждую неделю — при знаменателе `impressions`, который не
# режется ничем. Вещь, которую все листают мимо, со временем всплывала обратно наверх.


async def _item_with_lefts(
    sm: async_sessionmaker[AsyncSession], *, old: int, fresh: int, phone_seed: int
) -> tuple[int, list[int]]:
    """ACTIVE-вещь + `old` протухших «мимо» и `fresh` свежих. `left_count` выставлен так, как его
    оставил бы быстрый путь (`swipe_service.skip` инкрементит на каждый реальный insert)."""
    owner = await _user(sm, f"+7999{phone_seed:07d}")
    cid = await _category(sm)
    stale_at = datetime.now(UTC) - timedelta(days=8)
    viewers: list[int] = []
    async with sm() as s, s.begin():
        item = Item(
            owner_id=owner,
            category_id=cid,
            photos=["a.jpg"],
            title="x",
            status=ItemStatus.ACTIVE,
            left_count=old + fresh,
        )
        s.add(item)
        await s.flush()
        for i in range(old + fresh):
            viewer = User(phone=f"+7998{phone_seed:04d}{i:03d}", name="Аня", city="moscow")
            s.add(viewer)
            await s.flush()
            viewers.append(viewer.id)
            row = SwipeLeft(user_id=viewer.id, item_id=item.id)
            if i < old:
                row.created_at = stale_at  # явный сет подавляет server_default
            s.add(row)
        return item.id, viewers


async def _counters(sm: async_sessionmaker[AsyncSession], item_id: int) -> tuple[int, int, int]:
    """(left_count, left_count_archived, живых строк swipe_lefts)."""
    async with sm() as s:
        item = await s.get(Item, item_id)
        assert item is not None
        live = await s.scalar(
            select(func.count()).select_from(SwipeLeft).where(SwipeLeft.item_id == item_id)
        )
        return item.left_count, item.left_count_archived, live or 0


async def test_cleanup_swipe_lefts_keeps_left_count_after_heal(
    sm: async_sessionmaker[AsyncSession],
) -> None:
    """Главный регресс: строки удалены, а числитель штрафа НЕ просел.

    До правки `heal_feed_counters` считал `left_count` из уже обрезанной таблицы и возвращал 1
    вместо 3 — при `impressions`, которые не режутся ничем, штраф таял сам собой.
    """
    item_id, _ = await _item_with_lefts(sm, old=2, fresh=1, phone_seed=5100001)
    assert await _counters(sm, item_id) == (3, 0, 3)

    assert await retention.cleanup_swipe_lefts(sm, days=7) == 2  # унесены только протухшие
    assert await _counters(sm, item_id) == (3, 2, 1)

    async with sm() as s, s.begin():
        await feed_worker.heal_feed_counters(s)
    # 2 архивных + 1 живой. Ключевое — что НЕ 1.
    assert await _counters(sm, item_id) == (3, 2, 1)


async def test_cleanup_swipe_lefts_does_not_double_count(
    sm: async_sessionmaker[AsyncSession],
) -> None:
    """Идемпотентность: аккумулятор append-only, второго шанса ошибиться быть не должно.

    Защита не от ключа, а от предиката — учтённые строки удалены тем же стейтментом, поэтому
    следующий прогон их не видит. Проверяем и повторный прогон, и повторный heal (он тоже
    выполняется каждую ночь и обязан быть чистым пересчётом).
    """
    item_id, _ = await _item_with_lefts(sm, old=2, fresh=1, phone_seed=5100002)
    assert await retention.cleanup_swipe_lefts(sm, days=7) == 2

    for _ in range(2):
        assert await retention.cleanup_swipe_lefts(sm, days=7) == 0  # брать больше нечего
        async with sm() as s, s.begin():
            await feed_worker.heal_feed_counters(s)
        assert await _counters(sm, item_id) == (3, 2, 1)


async def test_live_left_increment_survives_the_archive(
    sm: async_sessionmaker[AsyncSession],
) -> None:
    """Быстрый путь (`swipe_service.skip`, +1 на реальный insert) и аккумулятор складываются, а не
    спорят: новый «мимо» после архивации даёт 4, а ночной пересчёт это подтверждает.

    Заодно закрыт откат (`reclaim`): он снимает ЖИВУЮ строку (окно возврата 72ч короче ретеншна в
    7 суток, так что архивной ему не достать) и честно уводит счётчик обратно к 3, не ниже архива.
    """
    item_id, _ = await _item_with_lefts(sm, old=2, fresh=1, phone_seed=5100003)
    assert await retention.cleanup_swipe_lefts(sm, days=7) == 2

    latecomer = await _user(sm, "+79995100399")
    async with sm() as s, s.begin():
        await swipe_service.skip(s, user_id=latecomer, item_id=item_id)
    assert await _counters(sm, item_id) == (4, 2, 2)  # быстрый путь: 3 → 4

    async with sm() as s, s.begin():
        await feed_worker.heal_feed_counters(s)
    assert await _counters(sm, item_id) == (4, 2, 2)  # пересчёт согласен с быстрым путём

    async with sm() as s, s.begin():
        await swipe_service.reclaim(s, user_id=latecomer, item_id=item_id, within_hours=72)
    assert await _counters(sm, item_id) == (3, 2, 1)  # откат не проваливается сквозь архив
    async with sm() as s, s.begin():
        await feed_worker.heal_feed_counters(s)
    assert await _counters(sm, item_id) == (3, 2, 1)


async def test_archive_skips_lefts_before_manual_approve_reset(
    sm: async_sessionmaker[AsyncSession],
) -> None:
    """M5 (аудит ленты 2026-09-25): ручное одобрение обнуляет толпу (`feed_reset_at`). Протухшие
    «мимо», поставленные ДО одобрения, удаляются, но в аккумулятор не идут — иначе ночь
    возвращала бы одобренной вещи прежний числитель и автоскрытие срабатывало бы снова."""
    item_id, _ = await _item_with_lefts(sm, old=2, fresh=1, phone_seed=5100004)
    async with sm() as s, s.begin():
        item = await s.get(Item, item_id)
        assert item is not None
        item.feed_reset_at = datetime.now(UTC) - timedelta(days=7, hours=12)  # между 8д и 7д
        item.left_count = 0
    viewer = await _user(sm, "+79995100499")
    async with sm() as s, s.begin():
        # Один протухший «мимо» ПОСЛЕ одобрения (7,2 суток назад) — он в аккумулятор идёт.
        s.add(
            SwipeLeft(
                user_id=viewer,
                item_id=item_id,
                created_at=datetime.now(UTC) - timedelta(days=7, hours=5),
            )
        )
    assert await retention.cleanup_swipe_lefts(sm, days=7) == 3
    async with sm() as s, s.begin():
        await feed_worker.heal_feed_counters(s)
    assert await _counters(sm, item_id) == (2, 1, 1)  # архив 1 (после сброса) + 1 живой


# ── Security 21.09: H-1 (shop_favorites/shop_swipes_left ушедших) и M-4 (subid 12 мес) ────────
async def _shop_product(sm: async_sessionmaker[AsyncSession]) -> int:
    from app.models.enums import ShopNetwork, ShopPlacement, ShopProductStatus
    from app.models.shop import ShopProduct, ShopStore

    async with sm() as s, s.begin():
        store = ShopStore(
            connector_key="fx_store",
            network=ShopNetwork.ADMITAD,
            ready_for_feed=True,  # D-0.48: фикстура — выпущенный магазин
            external_id="1",
            name="Магазин",
            placement=ShopPlacement.MAIN,
            enabled=True,
        )
        s.add(store)
        await s.flush()
        p = ShopProduct(
            store_id=store.id,
            external_key="k1",
            title="Пальто",
            price=2490,
            pictures=[],
            attrs={},
            has_sizes=False,
            out_url="https://ad.example/g/x/",
            available=True,
            status=ShopProductStatus.ACTIVE,
            content_hash="h",
        )
        s.add(p)
        await s.flush()
        return p.id


async def test_deleted_user_shop_rows_purged(sm: async_sessionmaker[AsyncSession]) -> None:
    from sqlalchemy import func, select

    from app.models.shop import ShopFavorite, ShopSwipeLeft

    gone = await _user(sm, "+79993339101")
    alive = await _user(sm, "+79993339102")
    pid = await _shop_product(sm)
    async with sm() as s, s.begin():
        for uid in (gone, alive):
            s.add(ShopFavorite(user_id=uid, product_id=pid, saved_price=2490))
            s.add(ShopSwipeLeft(user_id=uid, product_id=pid, until=datetime.now(UTC)))
        u = await s.get(User, gone)
        assert u is not None
        u.deleted_at = datetime.now(UTC) - timedelta(days=31)

    purged = await retention.purge_deleted_user_signals(sm, batch=100, grace_days=30)
    assert purged >= 2
    async with sm() as s:
        for model in (ShopFavorite, ShopSwipeLeft):
            assert await s.scalar(select(func.count()).where(model.user_id == gone)) == 0
            assert await s.scalar(select(func.count()).where(model.user_id == alive)) == 1


async def test_shop_out_click_subid_nulled_after_ttl(sm: async_sessionmaker[AsyncSession]) -> None:
    from sqlalchemy import select

    from app.models.shop import ShopOutClick

    pid = await _shop_product(sm)
    async with sm() as s, s.begin():
        old = ShopOutClick(product_id=pid, subid="a" * 16)
        old.created_at = datetime.now(UTC) - timedelta(days=400)
        fresh = ShopOutClick(product_id=pid, subid="b" * 16)
        s.add_all([old, fresh])
        await s.flush()
        old_id, fresh_id = old.id, fresh.id

    await retention.purge_session_analytics(sm, days=365)
    async with sm() as s:
        rows = {c.id: c.subid for c in (await s.scalars(select(ShopOutClick))).all()}
    assert rows[old_id] is None and rows[fresh_id] == "b" * 16


# ── D-0.49 фаза B (юрист §5 п.2): намерения 120 дней, чистка ушедших, удаление аккаунта ───────


async def _store_of(sm: async_sessionmaker[AsyncSession], product_id: int) -> int:
    from app.models.shop import ShopProduct

    async with sm() as s:
        store_id = await s.scalar(select(ShopProduct.store_id).where(ShopProduct.id == product_id))
    assert store_id is not None
    return int(store_id)


async def _seed_phase_b(
    sm: async_sessionmaker[AsyncSession], uid: int, pid: int, store_id: int
) -> None:
    """Намерение + оба агрегата вкуса одного человека."""
    from app.models.shop_out_intent import ShopOutIntent
    from app.models.user_store_taste import UserStoreTaste

    async with sm() as s, s.begin():
        s.add(
            ShopOutIntent(
                user_id=uid, product_token=f"t{pid}", store_id=store_id, category_key="DRESSES"
            )
        )
        s.add(
            UserCategoryTaste(
                user_id=uid,
                category_key="DRESSES",
                season=TasteSeason.WINTER,
                season_year=2025,
                group_key="DRESSES",
                favorite_rate=0.7,
                skip_rate=0.3,
                sample_count=1,
                zoom_rate=0.0,
            )
        )
        s.add(UserStoreTaste(user_id=uid, store_id=store_id, taste_score=4.0))


async def _phase_b_rows(sm: async_sessionmaker[AsyncSession], uid: int) -> tuple[int, int, int]:
    """(shop_out_intents, user_category_taste, user_store_taste) этого юзера."""
    from app.models.shop_out_intent import ShopOutIntent
    from app.models.user_store_taste import UserStoreTaste

    async with sm() as s:
        counts = []
        for model in (ShopOutIntent, UserCategoryTaste, UserStoreTaste):
            n = await s.scalar(select(func.count()).select_from(model).where(model.user_id == uid))
            counts.append(n or 0)
    return counts[0], counts[1], counts[2]


async def test_shop_out_intents_purged_after_120_days(sm: async_sessionmaker[AsyncSession]) -> None:
    """Сырые намерения живут `shop_intent_retention_days` = 120 (окно пересчёта 90 + буфер);
    старше — хранение без цели. Граница строгая: 119 дней остаётся, 121 уходит. Идемпотентно."""
    from app.models.shop_out_intent import ShopOutIntent

    assert get_settings().shop_intent_retention_days == 120
    uid = await _user(sm, "+79993339201")
    pid = await _shop_product(sm)
    store_id = await _store_of(sm, pid)

    def _intent() -> ShopOutIntent:
        return ShopOutIntent(
            user_id=uid, product_token=f"t{pid}", store_id=store_id, category_key="DRESSES"
        )

    async with sm() as s, s.begin():
        stale, edge, fresh = _intent(), _intent(), _intent()
        stale.created_at = datetime.now(UTC) - timedelta(days=121)
        edge.created_at = datetime.now(UTC) - timedelta(days=119)
        s.add_all([stale, edge, fresh])
        await s.flush()
        edge_id, fresh_id = edge.id, fresh.id

    days = get_settings().shop_intent_retention_days
    assert await retention.purge_shop_out_intents(sm, days=days) == 1
    async with sm() as s:
        left = set((await s.scalars(select(ShopOutIntent.id))).all())
    assert left == {edge_id, fresh_id}
    assert await retention.purge_shop_out_intents(sm, days=days) == 0


async def test_deleted_user_intents_and_store_taste_purged(
    sm: async_sessionmaker[AsyncSession],
) -> None:
    """`purge_deleted_user_signals` подбирает и намерения, и вкус по магазину ушедших (бэклог и
    страховка к немедленной чистке в `delete_account`); живой не задет; grace уважается."""
    gone = await _user(sm, "+79993339211")
    alive = await _user(sm, "+79993339212")
    fresh = await _user(sm, "+79993339213")
    pid = await _shop_product(sm)
    store_id = await _store_of(sm, pid)
    for uid in (gone, alive, fresh):
        await _seed_phase_b(sm, uid, pid, store_id)
    async with sm() as s, s.begin():
        u = await s.get(User, gone)
        f = await s.get(User, fresh)
        assert u is not None and f is not None
        u.deleted_at = datetime.now(UTC) - timedelta(days=31)
        f.deleted_at = datetime.now(UTC) - timedelta(days=5)  # внутри grace

    purged = await retention.purge_deleted_user_signals(sm, batch=100, grace_days=30)
    assert purged == 3  # намерение + срез вкуса + вкус по магазину
    assert await _phase_b_rows(sm, gone) == (0, 0, 0)
    assert await _phase_b_rows(sm, alive) == (1, 1, 1)
    assert await _phase_b_rows(sm, fresh) == (1, 1, 1)
    assert await retention.purge_deleted_user_signals(sm, batch=100, grace_days=30) == 0


async def test_delete_account_wipes_intents_and_both_taste_tables_immediately(
    sm: async_sessionmaker[AsyncSession], mem_storage: MemoryStorageProvider
) -> None:
    """Юрист §5 п.2: при удалении аккаунта намерения и профиль вкуса чистятся СРАЗУ, в той же
    транзакции, а не на 30-й день — CASCADE при мягком удалении не сработает. Чужие строки целы."""
    uid = await _user(sm, "+79993339221")
    other = await _user(sm, "+79993339222")
    pid = await _shop_product(sm)
    store_id = await _store_of(sm, pid)
    for who in (uid, other):
        await _seed_phase_b(sm, who, pid, store_id)
    assert await _phase_b_rows(sm, uid) == (1, 1, 1)

    await account_service.delete_account(sm, user_id=uid, storage=mem_storage)

    assert await _phase_b_rows(sm, uid) == (0, 0, 0)
    assert await _phase_b_rows(sm, other) == (1, 1, 1)
    async with sm() as s:
        u = await s.get(User, uid)
    assert u is not None and u.deleted_at is not None
