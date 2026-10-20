"""Автопостинг (D-175/D-176) с базой: уникальность дня и сделки, допуск сделок по каждому
условию §4.2, генерация образа дня и поста о сделке, CRM-переходы и контракт §11, отправка
(окно, интервал, потерянный ответ без автоповтора, 429), снятие поста, удаление аккаунта, ручки
приложения `/post-looks`.

Telegram и погода — только подделки: живой сети в тестах нет (conftest).
"""

from __future__ import annotations

import asyncio
import importlib.util
import io
import json
import time
import zipfile
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest
import pytest_asyncio
from PIL import Image
from redis.asyncio import Redis
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.api.deps import (
    get_autopost_gpt_image_enqueuer,
    get_autopost_packshot_enqueuer,
    get_autopost_send_enqueuer,
)
from app.core import ratelimit
from app.core.config import Settings, get_settings
from app.core.security import create_access_token
from app.main import app
from app.models.admin_audit_log import AdminAuditLog
from app.models.autopost import (
    AutopostCreativeTemplate,
    AutopostPost,
    AutopostTextTemplate,
    PostLook,
)
from app.models.category import Category
from app.models.deal import Deal
from app.models.enums import (
    AdminAuditAction,
    AutopostKind,
    DealSettledBy,
    DealStatus,
    ItemCondition,
    ItemStatus,
    ShopNetwork,
    ShopPlacement,
    ShopProductStatus,
)
from app.models.feature_usage import FeatureUsage
from app.models.item import Item
from app.models.shop import ShopFavorite, ShopProduct, ShopStore
from app.models.user import User
from app.services import account_service
from app.services.autopost import (
    geometry,
    gpt_image,
    gpt_image_state,
    packshots,
    placeholders,
    scheduling,
    service,
    stylist,
    telegram,
)
from app.services.category_service import seed_categories
from app.services.packshot import PackshotError
from app.services.storage import MemoryStorageProvider, is_public_key
from app.services.weather import StubWeatherProvider
from app.shop.registry import CONNECTORS, parse_disabled

SM = async_sessionmaker[AsyncSession]
ROOT = Path(__file__).resolve().parents[1]
ASSETS = ROOT / "assets" / "autopost"
NOW = datetime.now(UTC)


def _auth(user_id: int) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_access_token(user_id)}"}


def _jpeg(color: tuple[int, int, int] = (180, 60, 90)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (300, 400), color).save(buf, "JPEG")
    return buf.getvalue()


def _load_migration(pattern: str, name: str) -> Any:
    path = next((ROOT / "alembic" / "versions").glob(pattern))
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _seed_bodies() -> list[tuple[str, str, str]]:
    """Сид §8 так, как он лежит в базе после `alembic upgrade head`: стартовые шаблоны
    `c5e1a9f3d7b2` плюс `{{mood}}` первой строкой у 2 и 5 образа из ревизии стилиста
    `e2b7d4c91a53` (та же подмена, что делает её `upgrade`)."""
    base = _load_migration("*_autopost_tg_d175_d176.py", "autopost_migration_db")
    styl = _load_migration("*_autopost_stylist.py", "autopost_stylist_migration_db")
    return list(styl.with_mood(base.SEED_TEMPLATES))


@pytest_asyncio.fixture
async def redis_client() -> AsyncIterator[Redis]:
    client = Redis.from_url(get_settings().redis_url, decode_responses=True)
    yield client
    await client.aclose()


@pytest.fixture
def autopost_on(monkeypatch: pytest.MonkeyPatch) -> None:
    s = get_settings()
    monkeypatch.setattr(s, "autopost_enabled", True)
    monkeypatch.setattr(s, "tg_bot_token", "123:test")
    monkeypatch.setattr(s, "tg_bot_username", "")  # ops_notify молчит: бот «не настроен»
    monkeypatch.setattr(s, "tg_channel_chat_id", "-1001234567")
    monkeypatch.setattr(s, "tg_channel_test_chat_id", "-100999")
    monkeypatch.setattr(s, "tg_channel_username", "")
    monkeypatch.setattr(service, "sleep", _no_sleep)
    # §13: без ключа стилист молчит (запасной путь по правилам) — иначе личный `.env` разработчика
    # с живым ключом гонял бы образ дня через сеть. Тесты стилиста ставят ключ сами (`stylist_on`).
    monkeypatch.setattr(s, "neuro_api_key", "")
    monkeypatch.setattr(stylist, "sleep", _no_sleep)
    # §16: то же для OpenAI — выключено и без ключа; тесты картинки GPT включают сами (`gpt_on`).
    monkeypatch.setattr(s, "autopost_gpt_image_enabled", False)
    monkeypatch.setattr(s, "autopost_gpt_image_auto", False)
    monkeypatch.setattr(s, "openai_api_key", "")


async def _no_sleep(_s: float) -> None:
    return None


def _fake_tg(
    monkeypatch: pytest.MonkeyPatch, handler: Callable[[httpx.Request], httpx.Response]
) -> list[httpx.Request]:
    seen: list[httpx.Request] = []

    def _h(req: httpx.Request) -> httpx.Response:
        seen.append(req)
        return handler(req)

    monkeypatch.setattr(
        telegram,
        "client_factory",
        lambda timeout: httpx.AsyncClient(transport=httpx.MockTransport(_h), timeout=timeout),
    )
    return seen


def _ok(mid: int = 77) -> Callable[[httpx.Request], httpx.Response]:
    return lambda r: httpx.Response(200, json={"ok": True, "result": {"message_id": mid}})


async def _templates(sm: SM, storage: MemoryStorageProvider, *, legacy: bool = False) -> None:
    """Сид шаблонов текста §8 + креативы: образ на холсте (`look-scene`, §14) и сделка.
    `legacy` — ещё и снятый шаблон со слотами на 3 вещи (`look-3`), выключенный: прежний путь
    рендера и «Другой креатив» на него; в генератор он не попадает (`is_active=False`)."""
    from tests.test_autopost_unit import legacy_geometry

    async with sm() as s, s.begin():
        for kind, name, body in _seed_bodies():
            s.add(AutopostTextTemplate(kind=kind, name=name, body=body))
        for key, kind in (("look-scene", "daily_look"), ("deal-1", "deal_done")):
            geo = json.loads((ASSETS / f"{key}.json").read_text())
            png_key = f"tgpost/templates/{key}.png"
            await storage.put(png_key, (ASSETS / f"{key}.png").read_bytes(), "image/png")
            s.add(
                AutopostCreativeTemplate(
                    kind=kind,
                    key=key,
                    png_key=png_key,
                    geometry=geo,
                    layouts=geometry.layout_counts(geo),
                    sha256="x" * 64,
                )
            )
        if legacy:
            s.add(
                AutopostCreativeTemplate(
                    kind="daily_look",
                    key="look-3",
                    png_key="tgpost/templates/look-scene.png",
                    geometry=legacy_geometry(3),
                    layouts=[3],
                    sha256="y" * 64,
                    is_active=False,
                )
            )


async def _user(sm: SM, phone: str, **kw: Any) -> int:
    async with sm() as s, s.begin():
        u = User(phone=phone, **kw)
        s.add(u)
        await s.flush()
        return u.id


async def _shop(sm: SM, storage: MemoryStorageProvider) -> list[int]:
    """Три магазина и по товару на верх, низ, обувь — с превью в хранилище. Плюс сохранения,
    чтобы популярность что-то значила."""
    keys = list(CONNECTORS)[:3]
    groups = [
        ("TOPS_SWEATERS", "Джемпер вязаный"),
        ("BOTTOMS_SKIRTS", "Юбка миди"),
        ("FOOTWEAR_BOOTS", "Ботильоны кожаные"),
    ]
    ids: list[int] = []
    async with sm() as s, s.begin():
        await seed_categories(s)
        fan = User(phone="+79990007001")
        s.add(fan)
        await s.flush()
        for i, (key, (cat, title)) in enumerate(zip(keys, groups, strict=True)):
            st = ShopStore(
                connector_key=key,
                network=ShopNetwork.ADMITAD,
                external_id=f"ext{i}",
                name=f"Магазин {i}",
                placement=ShopPlacement.MAIN,
                cities=[],
                enabled=True,
                ready_for_feed=True,
            )
            s.add(st)
            await s.flush()
            preview = f"shop/{st.id}/{i}/p.jpg"
            await storage.put(preview, _jpeg((40 * i, 120, 200)), "image/jpeg")
            p = ShopProduct(
                store_id=st.id,
                external_key=f"p{i}",
                title=title,
                price=2990,
                pictures=[{"src": f"https://cdn.example/{i}.jpg", "preview_key": preview}],
                out_url="https://ad.example/g/?subid={subid}",
                status=ShopProductStatus.ACTIVE,
                category_key=cat,
            )
            s.add(p)
            await s.flush()
            s.add(ShopFavorite(user_id=fan.id, product_id=p.id, saved_price=2990))
            ids.append(p.id)
    return ids


def _deps(redis: Redis, storage: MemoryStorageProvider) -> service.Deps:
    async def _no_fetch(_url: str) -> bytes | None:
        return None

    return service.Deps(
        redis=redis, storage=storage, weather=StubWeatherProvider(), fetch_url=_no_fetch
    )


# ── уникальность ──────────────────────────────────────────────────────────────────────────────


async def test_one_live_daily_look_per_day(sm: SM) -> None:
    d = date(2026, 10, 9)
    async with sm() as s, s.begin():
        s.add(AutopostPost(kind="daily_look", status="draft", for_date=d))
    with pytest.raises(IntegrityError):
        async with sm() as s, s.begin():
            s.add(AutopostPost(kind="daily_look", status="approved", for_date=d))
    async with sm() as s, s.begin():
        first = await s.scalar(select(AutopostPost))
        assert first is not None
        first.status = "rejected"
    async with sm() as s, s.begin():  # отклонённый день освобождается
        s.add(AutopostPost(kind="daily_look", status="draft", for_date=d))


async def test_recent_notes_for_stylist(sm: SM) -> None:
    """Владелец 10.10: подписи последних образов идут стилисту в `avoid_notes`: свежие первыми,
    без дублей, посты без подписей пропускаются."""
    async with sm() as s, s.begin():
        s.add(
            AutopostPost(
                kind="daily_look",
                status="published",
                for_date=date(2026, 10, 8),
                data={"stylist": {"notes": {"1": "Стёганое тепло с мехом", "2": "Широкий силуэт"}}},
            )
        )
        s.add(AutopostPost(kind="daily_look", status="rejected", for_date=date(2026, 10, 9)))
        s.add(
            AutopostPost(
                kind="daily_look",
                status="draft",
                for_date=date(2026, 10, 10),
                data={"stylist": {"notes": {"3": "Стёганое тепло с мехом", "4": "Мягкий велюр"}}},
            )
        )
    async with sm() as s:
        assert await service.recent_notes(s) == [
            "Стёганое тепло с мехом",
            "Мягкий велюр",
            "Широкий силуэт",
        ]


async def test_deal_never_posted_twice_even_after_reject(sm: SM) -> None:
    deal_id = await _deal(sm, tag="u1")
    async with sm() as s, s.begin():
        s.add(AutopostPost(kind="deal_done", status="rejected", deal_id=deal_id))
    with pytest.raises(IntegrityError):
        async with sm() as s, s.begin():
            s.add(AutopostPost(kind="deal_done", status="draft", deal_id=deal_id))


# ── допуск сделок (§4.2) ──────────────────────────────────────────────────────────────────────


async def _deal(
    sm: SM,
    *,
    tag: str,
    city: str = "Казань",
    settled_by: DealSettledBy = DealSettledBy.RECEIVER,
    settled_ago: timedelta = timedelta(days=1),
    photos: list[str] | None = None,
) -> int:
    giver = await _user(
        sm, f"+7999{tag}01", name="Аня Секретная", city=city, district="Ново-Савиновский"
    )
    receiver = await _user(sm, f"+7999{tag}02", name="Получательница", city=city)
    async with sm() as s, s.begin():
        c = await s.scalar(select(Category).where(Category.key == "OUTERWEAR_JACKETS"))
        if c is None:
            c = Category(
                key="OUTERWEAR_JACKETS", name="Куртки", base_price_points=12, group_key="OUTERWEAR"
            )
            s.add(c)
            await s.flush()
        it = Item(
            owner_id=giver,
            category_id=c.id,
            photos=["items/p.jpg"] if photos is None else photos,
            title="Куртка от бабушки Зинаиды с ул. Баумана",
            status=ItemStatus.HANDED_OVER,
            condition=ItemCondition.GOOD,
            price_points=12,
            district=city,
            activated_at=NOW - settled_ago - timedelta(days=2),
        )
        s.add(it)
        await s.flush()
        d = Deal(
            item_id=it.id,
            giver_id=giver,
            receiver_id=receiver,
            status=DealStatus.COMPLETED,
            settled_by=settled_by,
            settled_at=NOW - settled_ago,
        )
        s.add(d)
        await s.flush()
        return d.id


async def _eligible(sm: SM) -> set[int]:
    async with sm() as s:
        rows = (await s.execute(service.eligible_deals_query(NOW, get_settings()))).all()
    return {r[0].id for r in rows}


async def _mut_none(sm: SM, deal_id: int) -> None:
    return None


async def _mut_disputed(sm: SM, deal_id: int) -> None:
    async with sm() as s, s.begin():
        d = await s.get(Deal, deal_id)
        assert d is not None
        d.disputed_at = NOW - timedelta(days=2)


async def _mut_admin(sm: SM, deal_id: int) -> None:
    async with sm() as s, s.begin():
        d = await s.get(Deal, deal_id)
        assert d is not None
        d.settled_by = DealSettledBy.ADMIN


async def _mut_auto_window_open(sm: SM, deal_id: int) -> None:
    async with sm() as s, s.begin():
        d = await s.get(Deal, deal_id)
        assert d is not None
        d.settled_by = DealSettledBy.AUTO
        d.settled_at = NOW - timedelta(hours=10)


async def _mut_auto_window_closed(sm: SM, deal_id: int) -> None:
    async with sm() as s, s.begin():
        d = await s.get(Deal, deal_id)
        assert d is not None
        d.settled_by = DealSettledBy.AUTO
        d.settled_at = NOW - timedelta(hours=80)


async def _mut_post_dispute(sm: SM, deal_id: int) -> None:
    await _mut_auto_window_closed(sm, deal_id)
    async with sm() as s, s.begin():
        d = await s.get(Deal, deal_id)
        assert d is not None
        d.post_dispute_opened_at = NOW - timedelta(hours=5)


async def _set_user(sm: SM, deal_id: int, role: str, **kw: Any) -> None:
    async with sm() as s, s.begin():
        d = await s.get(Deal, deal_id)
        assert d is not None
        u = await s.get(User, d.giver_id if role == "giver" else d.receiver_id)
        assert u is not None
        for k, v in kw.items():
            setattr(u, k, v)


async def _mut_giver_deleted(sm: SM, deal_id: int) -> None:
    await _set_user(sm, deal_id, "giver", deleted_at=NOW)


async def _mut_receiver_deleted(sm: SM, deal_id: int) -> None:
    await _set_user(sm, deal_id, "receiver", deleted_at=NOW)


async def _mut_giver_banned(sm: SM, deal_id: int) -> None:
    await _set_user(sm, deal_id, "giver", banned_until=NOW + timedelta(days=3))


async def _mut_receiver_banned(sm: SM, deal_id: int) -> None:
    await _set_user(sm, deal_id, "receiver", banned_until=NOW + timedelta(days=3))


async def _mut_old_ban(sm: SM, deal_id: int) -> None:
    await _set_user(sm, deal_id, "giver", banned_until=NOW - timedelta(days=3))


async def _mut_too_old(sm: SM, deal_id: int) -> None:
    async with sm() as s, s.begin():
        d = await s.get(Deal, deal_id)
        assert d is not None
        d.settled_at = NOW - timedelta(days=6, hours=2)


async def _mut_no_photo(sm: SM, deal_id: int) -> None:
    async with sm() as s, s.begin():
        d = await s.get(Deal, deal_id)
        assert d is not None
        it = await s.get(Item, d.item_id)
        assert it is not None
        it.photos = []


async def _mut_city(sm: SM, deal_id: int) -> None:
    # Город вне списка (`geo.CITY_CENTERS`): Тверь вошла в топ-50 20.10.
    await _set_user(sm, deal_id, "giver", city="Урюпинск")


async def _mut_already_posted(sm: SM, deal_id: int) -> None:
    async with sm() as s, s.begin():
        s.add(AutopostPost(kind="deal_done", status="rejected", deal_id=deal_id))


async def _mut_giver_cooldown(sm: SM, deal_id: int) -> None:
    other = await _deal(sm, tag="zz")
    async with sm() as s, s.begin():
        d = await s.get(Deal, deal_id)
        o = await s.get(Deal, other)
        assert d is not None and o is not None
        o.giver_id = d.giver_id
        s.add(AutopostPost(kind="deal_done", status="published", deal_id=other))


async def _mut_seed_giver(sm: SM, deal_id: int) -> None:
    await _set_user(sm, deal_id, "giver", is_seed=True)


@pytest.mark.parametrize(
    ("mutate", "eligible"),
    [
        (_mut_none, True),
        (_mut_disputed, False),
        (_mut_admin, False),
        (_mut_auto_window_open, False),
        (_mut_auto_window_closed, True),
        (_mut_post_dispute, False),
        (_mut_giver_deleted, False),
        (_mut_receiver_deleted, False),
        (_mut_giver_banned, False),
        (_mut_receiver_banned, False),
        (_mut_old_ban, True),
        (_mut_too_old, False),
        (_mut_no_photo, False),
        (_mut_city, False),
        (_mut_already_posted, False),
        (_mut_giver_cooldown, False),
        (_mut_seed_giver, True),  # посевные не исключаются (владелец 07.10)
    ],
)
async def test_deal_eligibility(sm: SM, mutate: Any, eligible: bool) -> None:
    deal_id = await _deal(sm, tag="e1")
    await mutate(sm, deal_id)
    assert (deal_id in await _eligible(sm)) is eligible


async def test_deal_not_completed_is_skipped(sm: SM) -> None:
    deal_id = await _deal(sm, tag="e2")
    async with sm() as s, s.begin():
        d = await s.get(Deal, deal_id)
        assert d is not None
        d.status = DealStatus.GIVER_CONFIRMED
    assert deal_id not in await _eligible(sm)


# ── генерация ─────────────────────────────────────────────────────────────────────────────────


async def test_generate_daily_look_draft(
    sm: SM, mem_storage: MemoryStorageProvider, redis_client: Redis, autopost_on: None
) -> None:
    await _templates(sm, mem_storage)
    product_ids = await _shop(sm, mem_storage)
    now = scheduling.msk_at(date(2026, 10, 9), 7, 9)
    post = await service.generate_daily_look(
        sm, _deps(redis_client, mem_storage), get_settings(), now=now, notify=False
    )
    assert post is not None and post.status == "draft", post and post.fail_reason
    assert post.image_key and post.image_key.startswith("tgpost/posts/")
    assert mem_storage.store[post.image_key][:2] == b"\xff\xd8"  # JPEG
    async with sm() as s:
        pl = await s.get(PostLook, post.post_look_id)
        assert pl is not None and len(pl.public_id) == 10
        assert sorted(m["product_id"] for m in pl.members) == sorted(product_ids)
        assert pl.temps == {"msk": 14, "kzn": 14, "spb": 14}  # «ощущается как» стаба
    assert "Москва +14°" in post.text
    # Магазинов и брендов в подписи нет.
    assert "Магазин" not in post.text
    assert placeholders.check_post_text(post.text) == []
    # Второй запуск в тот же день ничего не делает.
    again = await service.generate_daily_look(
        sm, _deps(redis_client, mem_storage), get_settings(), now=now, notify=False
    )
    assert again is None


async def test_generate_daily_look_without_weather_fails_visibly(
    sm: SM, mem_storage: MemoryStorageProvider, redis_client: Redis, autopost_on: None
) -> None:
    class _Down(StubWeatherProvider):
        async def fetch(self, *, lat: float, lon: float) -> Any:
            raise RuntimeError("down")

    await _templates(sm, mem_storage)
    deps = service.Deps(redis=redis_client, storage=mem_storage, weather=_Down())
    post = await service.generate_daily_look(
        sm, deps, get_settings(), now=scheduling.msk_at(date(2026, 10, 10), 7), notify=False
    )
    assert post is not None and post.status == "failed"
    assert post.fail_reason and "погоды" in post.fail_reason


async def test_generate_deal_post_whitelist(
    sm: SM, mem_storage: MemoryStorageProvider, redis_client: Redis, autopost_on: None
) -> None:
    await _templates(sm, mem_storage)
    await mem_storage.put("items/p.jpg", _jpeg(), "image/jpeg")
    deal_id = await _deal(sm, tag="g1")
    created = await service.generate_deal_posts(
        sm, _deps(redis_client, mem_storage), get_settings(), now=NOW, notify=False
    )
    assert [p.deal_id for p in created] == [deal_id]
    post = created[0]
    assert post.status == "draft", post.fail_reason
    # Копия фото вещи — в приватном префиксе (security L-1), креатив — в публичном.
    assert post.source_photo_key and post.source_photo_key.startswith("autopost-src/deals/")
    assert not is_public_key(post.source_photo_key)
    assert post.image_key and is_public_key(post.image_key)
    assert post.source_photo_key in mem_storage.store
    # Белый список: в данных только ключи реестра, в тексте ни имени, ни названия, ни района.
    assert set(post.data["values"]) <= placeholders.names(AutopostKind.DEAL_DONE)
    blob = json.dumps(post.data, ensure_ascii=False) + post.text
    for leak in (
        "Аня",
        "Секретная",
        "Получательница",
        "Зинаиды",
        "Баумана",
        "Ново-Савиновский",
        "+7999",
    ):
        assert leak not in blob


async def test_deal_drafts_capped_per_day(
    sm: SM,
    mem_storage: MemoryStorageProvider,
    redis_client: Redis,
    autopost_on: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(get_settings(), "autopost_deal_drafts_per_day", 2)
    await _templates(sm, mem_storage)
    await mem_storage.put("items/p.jpg", _jpeg(), "image/jpeg")
    newest = []
    for i, ago in enumerate((3, 1, 2)):
        newest.append((ago, await _deal(sm, tag=f"c{i}", settled_ago=timedelta(days=ago))))
    created = await service.generate_deal_posts(
        sm, _deps(redis_client, mem_storage), get_settings(), now=NOW, notify=False
    )
    want = [d for _ago, d in sorted(newest)][:2]  # новые первыми
    assert [p.deal_id for p in created] == want


# ── CRM: контракт §11 ─────────────────────────────────────────────────────────────────────────


@pytest_asyncio.fixture
async def crm(
    sm: SM, api: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> AsyncIterator[tuple[httpx.AsyncClient, int, list[tuple[int, int, datetime]]]]:
    mod = await _user(sm, "+79990008001", is_moderator=True, name="Модератор Оля")
    monkeypatch.setattr(get_settings(), "admin_user_id", mod)
    enq: list[tuple[int, int, datetime]] = []

    async def _enqueue(post_id: int, version: int, at: datetime) -> None:
        enq.append((post_id, version, at))

    app.dependency_overrides[get_autopost_send_enqueuer] = lambda: _enqueue
    yield api, mod, enq


async def _draft(
    sm: SM, storage: MemoryStorageProvider, *, kind: str = "deal_done", deal_id: int | None = None
) -> int:
    await storage.put("tgpost/posts/x.jpg", _jpeg(), "image/jpeg")
    async with sm() as s, s.begin():
        p = AutopostPost(
            kind=kind,
            status="draft",
            text="Казань: ещё одна вещь нашла новую хозяйку.",
            data={"values": {"city": "Казань", "category": "куртка"}},
            image_key="tgpost/posts/x.jpg",
            deal_id=deal_id,
            for_date=date(2026, 10, 9) if kind == "daily_look" else None,
        )
        s.add(p)
        await s.flush()
        return p.id


async def _packshots_ready(sm: SM, pid: int) -> None:
    """Образ черновика с одной вещью, пэкшот которой готов и креатив нарисован из него (§12.1):
    такой можно одобрять."""
    async with sm() as s, s.begin():
        pl = PostLook(
            public_id=service.new_public_id(),
            for_date=date(2026, 10, 9),
            temps={},
            members=[{"product_id": 1, "slot": "TOP"}],
            title="Образ дня",
        )
        s.add(pl)
        await s.flush()
        row = await s.get(AutopostPost, pid)
        assert row is not None
        row.post_look_id = pl.id
        row.packshots = {
            "1": {"status": "done", "key": f"tgpost/packshots/{pid}/1.png", "attempts": 1},
            "_rendered": row.image_key,
        }


async def test_placeholders_and_template_crud(
    crm: tuple[httpx.AsyncClient, int, list[Any]], sm: SM
) -> None:
    api, mod, _ = crm
    h = _auth(mod)
    r = await api.get("/admin/autopost/placeholders?kind=deal_done", headers=h)
    assert r.status_code == 200
    assert {p["name"] for p in r.json()} == placeholders.names(AutopostKind.DEAL_DONE)

    r = await api.post(
        "/admin/autopost/text-templates",
        json={"kind": "deal_done", "name": "x", "body": "{{city}} рядом", "is_active": True},
        headers=h,
    )
    assert r.status_code == 422
    assert r.json()["error"] == "autopost_banned_word"
    assert r.json()["details"] == {"words": ["рядом"]}

    r = await api.post(
        "/admin/autopost/text-templates",
        json={"kind": "deal_done", "name": "Тест", "body": "<b>{{city}}</b>: вещь нашла хозяйку"},
        headers=h,
    )
    assert r.status_code == 201, r.text
    t = r.json()
    assert t["placeholders"] == ["city"] and t["updated_by"] == "Модератор Оля"

    r = await api.patch(
        f"/admin/autopost/text-templates/{t['id']}", json={"archived": True}, headers=h
    )
    assert r.status_code == 200 and r.json()["archived_at"] and r.json()["is_active"] is False
    assert (await api.get("/admin/autopost/text-templates", headers=h)).json() == []
    arch = (await api.get("/admin/autopost/text-templates?archived=true", headers=h)).json()
    assert [x["id"] for x in arch] == [t["id"]]

    r = await api.post(
        "/admin/autopost/text-templates/preview",
        json={"kind": "daily_look", "body": "{{temps}}, {{weather}}. {{items}}."},
        headers=h,
    )
    assert r.status_code == 200
    assert r.json()["text"].startswith("Москва +9°") and r.json()["warnings"] == []

    async with sm() as s:
        actions = set(await s.scalars(select(AdminAuditLog.action)))
    assert {
        AdminAuditAction.AUTOPOST_TEMPLATE_CREATE,
        AdminAuditAction.AUTOPOST_TEMPLATE_ARCHIVE,
    } <= actions


async def test_template_edit_needs_superadmin(
    crm: tuple[httpx.AsyncClient, int, list[Any]], sm: SM
) -> None:
    api, _mod, _ = crm
    other = await _user(sm, "+79990008002", is_moderator=True)
    r = await api.post(
        "/admin/autopost/text-templates",
        json={"kind": "deal_done", "name": "x", "body": "{{city}}"},
        headers=_auth(other),
    )
    assert r.status_code == 403
    user = await _user(sm, "+79990008003")
    assert (await api.get("/admin/autopost/posts", headers=_auth(user))).status_code == 403


async def test_image_subtitle_edit(
    crm: tuple[httpx.AsyncClient, int, list[Any]],
    sm: SM,
    mem_storage: MemoryStorageProvider,
) -> None:
    """Владелец 12.10: правка текста поста в картинку не попадала. Подпись под вещами — своё
    поле: по умолчанию фраза стилиста с заглавной, правка модератора, пустая — без строки,
    сброс — снова фраза стилиста. Одна строка, без разметки, тот же линт, что у текста поста."""
    api, mod, _ = crm
    h = _auth(mod)
    pid = await _draft(sm, mem_storage, kind="daily_look")
    async with sm() as s, s.begin():
        row = await s.get(AutopostPost, pid)
        assert row is not None
        row.data = {"values": {"mood": "выглядишь дорого и без усилий"}}
    post = (await api.get(f"/admin/autopost/posts/{pid}", headers=h)).json()
    assert post["image_subtitle"] == "Выглядишь дорого и без усилий"
    assert post["image_subtitle_edited"] is False

    url = f"/admin/autopost/posts/{pid}/image-subtitle"
    r = await api.put(url, json={"subtitle": "  Тебе к лицу   бордовый ", "version": 1}, headers=h)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["image_subtitle"] == "Тебе к лицу бордовый" and body["image_subtitle_edited"]
    assert body["version"] == 2
    async with sm() as s:
        row = await s.get(AutopostPost, pid)
        assert row is not None and gpt_image_state.image_subtitle(row) == "Тебе к лицу бордовый"

    r = await api.put(url, json={"subtitle": "", "version": 2}, headers=h)
    assert r.status_code == 200 and r.json()["image_subtitle"] is None
    r = await api.put(url, json={"reset": True, "version": 3}, headers=h)
    assert r.json()["image_subtitle"] == "Выглядишь дорого и без усилий"
    assert r.json()["image_subtitle_edited"] is False

    for bad, code in (
        ("две\nстроки", "autopost_subtitle_bad"),
        ("<b>жирно</b>", "autopost_subtitle_bad"),
        ("а" * 91, "autopost_subtitle_long"),
        ("вещь — ушла", "autopost_banned_word"),
    ):
        r = await api.put(url, json={"subtitle": bad, "version": 4}, headers=h)
        assert r.status_code == 422 and r.json()["error"] == code, (bad, r.text)
    r = await api.put(url, json={"subtitle": "ок", "version": 1}, headers=h)
    assert r.status_code == 409 and r.json()["error"] == "autopost_version_conflict"

    deal = await _draft(sm, mem_storage, deal_id=await _deal(sm, tag="sub1"))
    deal_post = (await api.get(f"/admin/autopost/posts/{deal}", headers=h)).json()
    assert deal_post["image_subtitle"] is None
    r = await api.put(
        f"/admin/autopost/posts/{deal}/image-subtitle",
        json={"subtitle": "x", "version": 1},
        headers=h,
    )
    assert r.status_code == 409 and r.json()["error"] == "autopost_not_look"


async def test_post_flow_approve_version_reject(
    crm: tuple[httpx.AsyncClient, int, list[Any]],
    sm: SM,
    mem_storage: MemoryStorageProvider,
) -> None:
    api, mod, enq = crm
    h = _auth(mod)
    deal_id = await _deal(sm, tag="f1")
    pid = await _draft(sm, mem_storage, deal_id=deal_id)

    r = await api.get(f"/admin/autopost/posts/{pid}", headers=h)
    assert r.status_code == 200
    post = r.json()
    assert post["deal"]["city"] == "Казань" and post["flags"] == {"account_deleted": False}
    assert post["image_url"] == "memory://tgpost/posts/x.jpg"

    r = await api.patch(
        f"/admin/autopost/posts/{pid}", json={"text": "Вещь — ушла", "version": 1}, headers=h
    )
    assert r.status_code == 422 and r.json()["error"] == "autopost_banned_word"
    r = await api.patch(
        f"/admin/autopost/posts/{pid}", json={"text": "<b>Казань</b>", "version": 1}, headers=h
    )
    assert r.status_code == 200 and r.json()["version"] == 2

    r = await api.post(f"/admin/autopost/posts/{pid}/approve", json={"version": 1}, headers=h)
    assert r.status_code == 409 and r.json()["error"] == "autopost_version_conflict"
    assert r.json()["details"] == {"version": 2}

    r = await api.post(f"/admin/autopost/posts/{pid}/approve", json={"version": 2}, headers=h)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["status"] == "approved" and body["decided_by"] == "Модератор Оля"
    sched = datetime.fromisoformat(body["scheduled_for"])
    msk = sched.astimezone(UTC) + scheduling.MSK
    assert 9 <= msk.hour < 21 or (msk.hour, msk.minute) == (21, 0)
    assert enq and enq[-1][0] == pid and enq[-1][1] == body["version"]

    r = await api.get("/admin/autopost/posts?status=approved,publishing", headers=h)
    assert r.status_code == 200 and r.json()["total"] == 1
    r = await api.get("/admin/autopost/posts?status=approved,bogus", headers=h)
    assert r.status_code == 422

    r = await api.post(
        f"/admin/autopost/posts/{pid}/unapprove", json={"version": body["version"]}, headers=h
    )
    assert r.status_code == 200 and r.json()["status"] == "draft"
    v = r.json()["version"]
    await mem_storage.put("autopost-src/deals/c.jpg", _jpeg(), "image/jpeg")
    async with sm() as s, s.begin():
        row = await s.get(AutopostPost, pid)
        assert row is not None
        row.source_photo_key = "autopost-src/deals/c.jpg"
    r = await api.post(
        f"/admin/autopost/posts/{pid}/reject",
        json={"reason": "фото с лицом", "version": v},
        headers=h,
    )
    assert r.status_code == 200
    assert r.json()["status"] == "rejected" and r.json()["fail_reason"] == "фото с лицом"
    # Копия фото и креатив отказной публикации удаляются (privacy §6.4).
    assert "autopost-src/deals/c.jpg" not in mem_storage.store
    assert "tgpost/posts/x.jpg" not in mem_storage.store


async def test_approved_daily_look_waits_for_nine(
    crm: tuple[httpx.AsyncClient, int, list[Any]],
    sm: SM,
    mem_storage: MemoryStorageProvider,
) -> None:
    api, mod, _ = crm
    pid = await _draft(sm, mem_storage, kind="daily_look")
    await _packshots_ready(sm, pid)
    async with sm() as s, s.begin():
        row = await s.get(AutopostPost, pid)
        assert row is not None
        row.for_date = scheduling.msk_date(NOW) + timedelta(days=1)
    r = await api.post(
        f"/admin/autopost/posts/{pid}/approve", json={"version": 1}, headers=_auth(mod)
    )
    assert r.status_code == 200
    sched = datetime.fromisoformat(r.json()["scheduled_for"])
    assert sched == scheduling.msk_at(scheduling.msk_date(NOW) + timedelta(days=1), 9)


async def test_mark_published_and_remove(
    crm: tuple[httpx.AsyncClient, int, list[Any]],
    sm: SM,
    mem_storage: MemoryStorageProvider,
    monkeypatch: pytest.MonkeyPatch,
    autopost_on: None,
) -> None:
    api, mod, _ = crm
    h = _auth(mod)
    pid = await _draft(sm, mem_storage)
    async with sm() as s, s.begin():
        row = await s.get(AutopostPost, pid)
        assert row is not None
        row.status = "failed"
    r = await api.post(f"/admin/autopost/posts/{pid}/mark-published", json={}, headers=h)
    assert r.status_code == 200 and r.json()["status"] == "published"
    async with sm() as s, s.begin():
        row = await s.get(AutopostPost, pid)
        assert row is not None
        row.tg_message_id = 55
    seen = _fake_tg(monkeypatch, lambda req: httpx.Response(200, json={"ok": True, "result": True}))
    r = await api.post(f"/admin/autopost/posts/{pid}/remove", headers=h)
    assert r.status_code == 200 and r.json()["status"] == "removed"
    # HR5 2026-10-19 (M-3): пост, отмеченный вручную, бот из канала не удаляет — сверить, что по
    # ссылке лежит именно он, нельзя; из канала его убирают руками.
    assert not seen


async def test_remove_deletes_in_telegram_what_the_bot_published(
    crm: tuple[httpx.AsyncClient, int, list[Any]],
    sm: SM,
    mem_storage: MemoryStorageProvider,
    monkeypatch: pytest.MonkeyPatch,
    autopost_on: None,
) -> None:
    api, mod, _ = crm
    pid = await _draft(sm, mem_storage)
    async with sm() as s, s.begin():
        row = await s.get(AutopostPost, pid)
        assert row is not None
        row.status, row.tg_chat_id, row.tg_message_id = "published", "-1001234567", 55
    seen = _fake_tg(monkeypatch, lambda req: httpx.Response(200, json={"ok": True, "result": True}))
    r = await api.post(f"/admin/autopost/posts/{pid}/remove", headers=_auth(mod))
    assert r.status_code == 200 and r.json()["status"] == "removed"
    assert seen and seen[0].url.path.endswith("/deleteMessage")
    assert json.loads(seen[0].content) == {"chat_id": "-1001234567", "message_id": 55}


async def test_mark_published_accepts_only_links_into_our_channel(
    crm: tuple[httpx.AsyncClient, int, list[Any]],
    sm: SM,
    mem_storage: MemoryStorageProvider,
    autopost_on: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """HR5 2026-10-19 (M-3): чужой канал и чужой хост — 422; своя ссылка — id в посте и в аудите."""
    api, mod, _ = crm
    h = _auth(mod)
    monkeypatch.setattr(get_settings(), "tg_channel_username", "swap_style")
    pid = await _draft(sm, mem_storage)
    async with sm() as s, s.begin():
        row = await s.get(AutopostPost, pid)
        assert row is not None
        row.status = "failed"
    for bad in (
        "https://t.me/other_channel/77",
        "https://t.me/c/999/77",
        "https://evil.example/swap_style/77",
        "https://t.me/swap_style/77/extra",
    ):
        r = await api.post(
            f"/admin/autopost/posts/{pid}/mark-published",
            json={"tg_message_url": bad},
            headers=h,
        )
        assert r.status_code == 422, bad
        assert r.json()["error"] == "autopost_foreign_message_url"
    r = await api.post(
        f"/admin/autopost/posts/{pid}/mark-published",
        json={"tg_message_url": "https://t.me/c/1234567/77?single"},
        headers=h,
    )
    assert r.status_code == 200, r.text
    async with sm() as s:
        row = await s.get(AutopostPost, pid)
        assert row is not None and row.tg_message_id == 77
        reasons = (
            await s.scalars(
                select(AdminAuditLog.reason).where(
                    AdminAuditLog.target_type == "autopost_post", AdminAuditLog.target_id == pid
                )
            )
        ).all()
        assert "msg:77" in reasons


async def test_remove_fails_loudly_when_telegram_refuses(
    crm: tuple[httpx.AsyncClient, int, list[Any]],
    sm: SM,
    mem_storage: MemoryStorageProvider,
    monkeypatch: pytest.MonkeyPatch,
    autopost_on: None,
) -> None:
    api, mod, _ = crm
    pid = await _draft(sm, mem_storage)
    async with sm() as s, s.begin():
        row = await s.get(AutopostPost, pid)
        assert row is not None
        row.status, row.tg_chat_id, row.tg_message_id = "published", "-1001234567", 9
    _fake_tg(
        monkeypatch,
        lambda req: httpx.Response(
            400, json={"ok": False, "description": "message can't be deleted"}
        ),
    )
    r = await api.post(f"/admin/autopost/posts/{pid}/remove", headers=_auth(mod))
    assert r.status_code == 502 and r.json()["error"] == "autopost_tg_delete_failed"
    async with sm() as s:
        row = await s.get(AutopostPost, pid)
        assert row is not None and row.status == "published"


async def test_generate_endpoint_conflict_and_flag_gates_only_crons(
    crm: tuple[httpx.AsyncClient, int, list[Any]],
    sm: SM,
    mem_storage: MemoryStorageProvider,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """`AUTOPOST_ENABLED=false` не мешает ручной сборке из CRM (владелец 07.10: сначала проверить
    руками), но кроны при нём молчат."""
    from app.workers import autopost as autopost_worker

    api, mod, _ = crm
    monkeypatch.setattr(get_settings(), "autopost_enabled", False)
    async with sm() as s, s.begin():
        s.add(
            AutopostPost(
                kind="daily_look", status="draft", for_date=scheduling.msk_date(datetime.now(UTC))
            )
        )
    # Ручная сборка дошла до проверки дня, а не отбита флагом.
    r = await api.post("/admin/autopost/generate", json={"kind": "daily_look"}, headers=_auth(mod))
    assert r.status_code == 409 and r.json()["error"] == "autopost_day_taken"
    # Кроны с выключенным флагом ничего не делают (до `_deps` не доходят — ctx пустой).
    assert await autopost_worker.autopost_generate_daily({}) == "disabled"
    assert await autopost_worker.autopost_generate_deals({}) == 0


async def test_regenerate_creative_layout_mismatch(
    crm: tuple[httpx.AsyncClient, int, list[Any]],
    sm: SM,
    mem_storage: MemoryStorageProvider,
) -> None:
    api, mod, _ = crm
    await _templates(sm, mem_storage, legacy=True)
    pid = await _draft(sm, mem_storage, kind="daily_look")
    async with sm() as s, s.begin():
        pl = PostLook(
            public_id="AAAAAAAAAA",
            for_date=date(2026, 10, 9),
            temps={"msk": 9, "kzn": 7, "spb": 8},
            members=[{"product_id": 1, "slot": "TOP"}, {"product_id": 2, "slot": "BOTTOM"}],
            title="Образ дня",
        )
        s.add(pl)
        await s.flush()
        row = await s.get(AutopostPost, pid)
        assert row is not None
        row.post_look_id = pl.id
        legacy = await s.scalar(
            select(AutopostCreativeTemplate).where(AutopostCreativeTemplate.key == "look-3")
        )
        assert legacy is not None
        legacy.is_active = True
        creative = legacy.id
    r = await api.post(
        f"/admin/autopost/posts/{pid}/regenerate",
        json={"creative_template_id": creative, "version": 1},
        headers=_auth(mod),
    )
    assert r.status_code == 422 and r.json()["error"] == "autopost_creative_layout_mismatch"


async def test_regenerate_without_ids_picks_other_text(
    crm: tuple[httpx.AsyncClient, int, list[Any]],
    sm: SM,
    mem_storage: MemoryStorageProvider,
) -> None:
    api, mod, _ = crm
    await _templates(sm, mem_storage)
    pid = await _draft(sm, mem_storage)
    async with sm() as s, s.begin():
        row = await s.get(AutopostPost, pid)
        first = await s.scalar(
            select(AutopostTextTemplate.id).where(AutopostTextTemplate.kind == "deal_done")
        )
        assert row is not None
        row.text_template_id = first
        row.data = {
            "values": service.deal_values(
                city="Казань",
                category_key="OUTERWEAR_JACKETS",
                activated_at=NOW - timedelta(days=3),
                settled_at=NOW,
            )
        }
    r = await api.post(
        f"/admin/autopost/posts/{pid}/regenerate", json={"version": 1}, headers=_auth(mod)
    )
    assert r.status_code == 200, r.text
    assert r.json()["text_template_id"] != first and r.json()["status"] == "draft"
    assert "{{" not in r.json()["text"]


# ── отправка (§5) ─────────────────────────────────────────────────────────────────────────────


async def _approved(
    sm: SM, storage: MemoryStorageProvider, *, at: datetime, kind: str = "deal_done"
) -> int:
    pid = await _draft(sm, storage, kind=kind)
    async with sm() as s, s.begin():
        row = await s.get(AutopostPost, pid)
        assert row is not None
        row.status, row.scheduled_for = "approved", at
    return pid


async def test_send_ok(
    sm: SM,
    mem_storage: MemoryStorageProvider,
    redis_client: Redis,
    autopost_on: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pid = await _approved(sm, mem_storage, at=NOW - timedelta(minutes=1))
    seen = _fake_tg(monkeypatch, _ok(101))
    out = await service.send_post(sm, redis_client, mem_storage, get_settings(), post_id=pid)
    assert out == "ok" and len(seen) == 1
    assert b"utm_campaign=deal_done" in seen[0].content
    async with sm() as s:
        row = await s.get(AutopostPost, pid)
        assert row is not None
        assert row.status == "published" and row.tg_message_id == 101 and row.published_at


async def test_send_ignores_autopost_enabled_flag(
    sm: SM,
    mem_storage: MemoryStorageProvider,
    redis_client: Redis,
    autopost_on: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """`AUTOPOST_ENABLED=false` гасит только кроны сборки: одобренный модератором пост уходит
    всегда (владелец 07.10), `send_post` отвечает `ok`, а не «выключено»."""
    monkeypatch.setattr(get_settings(), "autopost_enabled", False)
    pid = await _approved(sm, mem_storage, at=NOW - timedelta(minutes=1))
    seen = _fake_tg(monkeypatch, _ok(55))
    out = await service.send_post(sm, redis_client, mem_storage, get_settings(), post_id=pid)
    assert out == "ok" and len(seen) == 1
    async with sm() as s:
        row = await s.get(AutopostPost, pid)
        assert row is not None and row.status == "published" and row.tg_message_id == 55


async def test_send_not_before_slot_and_skips_unapproved(
    sm: SM,
    mem_storage: MemoryStorageProvider,
    redis_client: Redis,
    autopost_on: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen = _fake_tg(monkeypatch, _ok())
    pid = await _approved(sm, mem_storage, at=NOW + timedelta(hours=1))
    assert (
        await service.send_post(sm, redis_client, mem_storage, get_settings(), post_id=pid)
        == "not_yet"
    )
    async with sm() as s, s.begin():
        row = await s.get(AutopostPost, pid)
        assert row is not None
        row.status = "draft"  # сняли одобрение до отправки
        row.scheduled_for = NOW - timedelta(minutes=1)
    assert (
        await service.send_post(sm, redis_client, mem_storage, get_settings(), post_id=pid)
        == "skip"
    )
    assert seen == []


async def test_send_respects_two_hour_gap(
    sm: SM,
    mem_storage: MemoryStorageProvider,
    redis_client: Redis,
    autopost_on: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen = _fake_tg(monkeypatch, _ok())
    async with sm() as s, s.begin():
        s.add(
            AutopostPost(
                kind="deal_done", status="published", published_at=NOW - timedelta(minutes=30)
            )
        )
    pid = await _approved(sm, mem_storage, at=NOW - timedelta(minutes=1))
    assert (
        await service.send_post(sm, redis_client, mem_storage, get_settings(), post_id=pid)
        == "rescheduled"
    )
    assert seen == []
    async with sm() as s:
        row = await s.get(AutopostPost, pid)
        assert row is not None and row.status == "approved"
        assert row.scheduled_for is not None and row.scheduled_for >= NOW + timedelta(minutes=89)


async def test_lost_response_fails_without_auto_retry(
    sm: SM,
    mem_storage: MemoryStorageProvider,
    redis_client: Redis,
    autopost_on: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def _lost(req: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("timeout", request=req)

    seen = _fake_tg(monkeypatch, _lost)
    pid = await _approved(sm, mem_storage, at=NOW - timedelta(minutes=1))
    assert (
        await service.send_post(sm, redis_client, mem_storage, get_settings(), post_id=pid)
        == "unknown"
    )
    assert len(seen) == 1  # ни одного повтора: дубль в канале хуже пропуска
    async with sm() as s:
        row = await s.get(AutopostPost, pid)
        assert row is not None and row.status == "failed"
        assert row.fail_reason and "неизвестно" in row.fail_reason


async def test_retry_after_then_ok_and_5xx_retries(
    sm: SM,
    mem_storage: MemoryStorageProvider,
    redis_client: Redis,
    autopost_on: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    answers = [
        httpx.Response(429, json={"ok": False, "parameters": {"retry_after": 3}}),
        httpx.Response(502),
        httpx.Response(200, json={"ok": True, "result": {"message_id": 9}}),
    ]
    seen = _fake_tg(monkeypatch, lambda req: answers.pop(0))
    pid = await _approved(sm, mem_storage, at=NOW - timedelta(minutes=1))
    assert (
        await service.send_post(sm, redis_client, mem_storage, get_settings(), post_id=pid) == "ok"
    )
    assert len(seen) == 3


async def test_bad_request_fails_without_retry(
    sm: SM,
    mem_storage: MemoryStorageProvider,
    redis_client: Redis,
    autopost_on: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen = _fake_tg(
        monkeypatch,
        lambda req: httpx.Response(
            403, json={"ok": False, "description": "Forbidden: bot is not a member"}
        ),
    )
    pid = await _approved(sm, mem_storage, at=NOW - timedelta(minutes=1))
    assert (
        await service.send_post(sm, redis_client, mem_storage, get_settings(), post_id=pid)
        == "rejected"
    )
    assert len(seen) == 1
    async with sm() as s:
        row = await s.get(AutopostPost, pid)
        assert row is not None and row.status == "failed" and "403" in (row.fail_reason or "")


async def test_tick_expires_daily_look_at_end_of_day(
    sm: SM, mem_storage: MemoryStorageProvider, redis_client: Redis, autopost_on: None
) -> None:
    d = date(2026, 10, 9)
    async with sm() as s, s.begin():
        s.add(AutopostPost(kind="daily_look", status="draft", for_date=d))
    before = scheduling.msk_at(d, 23, 29)
    stats = await service.tick(sm, redis_client, mem_storage, get_settings(), now=before)
    assert stats["expired"] == 0
    stats = await service.tick(
        sm, redis_client, mem_storage, get_settings(), now=scheduling.msk_at(d, 23, 59)
    )
    assert stats["expired"] == 1
    async with sm() as s:
        row = await s.scalar(select(AutopostPost))
        assert row is not None and row.status == "expired"


# ── удаление аккаунта (§4.3) ──────────────────────────────────────────────────────────────────


async def test_account_deletion_rejects_pending_deal_posts(
    sm: SM, mem_storage: MemoryStorageProvider
) -> None:
    deal_id = await _deal(sm, tag="a1")
    pid = await _draft(sm, mem_storage, deal_id=deal_id)
    await mem_storage.put("autopost-src/deals/c.jpg", _jpeg(), "image/jpeg")
    async with sm() as s, s.begin():
        row = await s.get(AutopostPost, pid)
        assert row is not None
        row.source_photo_key = "autopost-src/deals/c.jpg"
        d = await s.get(Deal, deal_id)
        assert d is not None
        giver = d.giver_id
    await account_service.delete_account(sm, user_id=giver, storage=mem_storage)
    async with sm() as s:
        row = await s.get(AutopostPost, pid)
        assert row is not None
        assert row.status == "rejected" and row.fail_reason == "account_deleted"
        assert row.source_photo_key is None and row.image_key is None
    assert "autopost-src/deals/c.jpg" not in mem_storage.store


async def test_published_deal_post_flags_deleted_account(
    crm: tuple[httpx.AsyncClient, int, list[Any]],
    sm: SM,
    mem_storage: MemoryStorageProvider,
) -> None:
    api, mod, _ = crm
    deal_id = await _deal(sm, tag="a2")
    pid = await _draft(sm, mem_storage, deal_id=deal_id)
    async with sm() as s, s.begin():
        row = await s.get(AutopostPost, pid)
        assert row is not None
        row.status = "published"
        d = await s.get(Deal, deal_id)
        assert d is not None
        giver = d.giver_id
    await account_service.delete_account(sm, user_id=giver, storage=mem_storage)
    r = await api.get(f"/admin/autopost/posts/{pid}", headers=_auth(mod))
    assert r.json()["status"] == "published" and r.json()["flags"] == {"account_deleted": True}


# ── приложение: /post-looks (§6.3) ────────────────────────────────────────────────────────────


async def test_post_looks_endpoints(
    api: httpx.AsyncClient, sm: SM, mem_storage: MemoryStorageProvider
) -> None:
    product_ids = await _shop(sm, mem_storage)
    viewer = await _user(sm, "+79990009001")
    async with sm() as s, s.begin():
        sold = await s.get(ShopProduct, product_ids[2])
        assert sold is not None
        sold.status = ShopProductStatus.SOLD_OUT
        pl = PostLook(
            public_id="Ab3dE5gH9k",
            for_date=date(2026, 10, 9),
            temps={"msk": 9, "kzn": None, "spb": 8},
            members=[
                {"product_id": product_ids[0], "slot": "TOP"},
                {"product_id": product_ids[1], "slot": "BOTTOM"},
                {"product_id": product_ids[2], "slot": "FOOTWEAR"},
            ],
            title="Образ дня, 9 октября",
        )
        s.add(pl)
        await s.flush()
        s.add(
            AutopostPost(
                kind="daily_look",
                status="published",
                post_look_id=pl.id,
                for_date=date(2026, 10, 9),
                published_at=NOW - timedelta(hours=5),
            )
        )
    assert (await api.get("/post-looks/latest")).status_code == 401
    r = await api.get("/post-looks/Ab3dE5gH9k", headers=_auth(viewer))
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["temps"] == {"msk": 9, "kzn": None, "spb": 8}
    assert [m["slot"] for m in body["members"]] == ["TOP", "BOTTOM", "FOOTWEAR"]
    assert body["members"][0]["product"]["id"] == product_ids[0]
    assert body["members"][2]["product"] is None  # снят с продажи
    assert body["scene_url"] is None and body["scene"] is None  # сцены у поста нет (§14.4)
    r = await api.get("/post-looks/latest", headers=_auth(viewer))
    assert r.status_code == 200 and r.json()["public_id"] == "Ab3dE5gH9k"
    assert (await api.get("/post-looks/nope", headers=_auth(viewer))).status_code == 404


async def test_latest_post_look_null_when_stale(api: httpx.AsyncClient, sm: SM) -> None:
    viewer = await _user(sm, "+79990009002")
    async with sm() as s, s.begin():
        pl = PostLook(
            public_id="OldOldOld1", for_date=date(2026, 10, 1), temps={}, members=[], title="x"
        )
        s.add(pl)
        await s.flush()
        s.add(
            AutopostPost(
                kind="daily_look",
                status="published",
                post_look_id=pl.id,
                for_date=date(2026, 10, 1),
                published_at=NOW - timedelta(days=4),
            )
        )
    r = await api.get("/post-looks/latest", headers=_auth(viewer))
    assert r.status_code == 200 and r.json() is None


def test_analytics_allowlist_has_post_look_events() -> None:
    from app.services.analytics import CLIENT_EVENT_ALLOWLIST

    assert {"client:post_look_open", "client:post_look_tryon"} <= CLIENT_EVENT_ALLOWLIST


# ── ревью 07.10: удалённая/забаненная отдающая, сгорание, порядок дня, лок, проверки ─────────


async def _giver_of(sm: SM, deal_id: int) -> int:
    async with sm() as s:
        d = await s.get(Deal, deal_id)
        assert d is not None
        return d.giver_id


async def _with_src(sm: SM, storage: MemoryStorageProvider, pid: int, status: str) -> None:
    await storage.put("autopost-src/deals/c.jpg", _jpeg(), "image/jpeg")
    async with sm() as s, s.begin():
        row = await s.get(AutopostPost, pid)
        assert row is not None
        row.status = status
        row.source_photo_key = "autopost-src/deals/c.jpg"


async def test_account_deletion_rejects_failed_deal_post(
    sm: SM, mem_storage: MemoryStorageProvider
) -> None:
    """Security M-1: `failed` тоже снимается — иначе «Повторить» вернул бы его в очередь."""
    deal_id = await _deal(sm, tag="a3")
    pid = await _draft(sm, mem_storage, deal_id=deal_id)
    await _with_src(sm, mem_storage, pid, "failed")
    await account_service.delete_account(
        sm, user_id=await _giver_of(sm, deal_id), storage=mem_storage
    )
    async with sm() as s:
        row = await s.get(AutopostPost, pid)
        assert row is not None
        assert row.status == "rejected" and row.fail_reason == "account_deleted"
        assert row.source_photo_key is None and row.image_key is None
    assert "autopost-src/deals/c.jpg" not in mem_storage.store
    assert "tgpost/posts/x.jpg" not in mem_storage.store


async def test_retry_and_approve_refuse_gone_giver(
    crm: tuple[httpx.AsyncClient, int, list[Any]],
    sm: SM,
    mem_storage: MemoryStorageProvider,
) -> None:
    """Security M-1 / tester M-1: удалённая (минуя `on_account_deleted` — гонка) или забаненная
    отдающая → 409 `autopost_account_deleted` и на «Повторить», и на «Опубликовать»."""
    api, mod, enq = crm
    h = _auth(mod)
    deal_id = await _deal(sm, tag="a4")
    pid = await _draft(sm, mem_storage, deal_id=deal_id)
    await _mut_giver_banned(sm, deal_id)
    r = await api.post(f"/admin/autopost/posts/{pid}/approve", json={"version": 1}, headers=h)
    assert r.status_code == 409 and r.json()["error"] == "autopost_account_deleted"
    async with sm() as s, s.begin():
        row = await s.get(AutopostPost, pid)
        assert row is not None
        row.status = "failed"
    await _set_user(sm, deal_id, "giver", banned_until=None, deleted_at=NOW)
    r = await api.post(f"/admin/autopost/posts/{pid}/retry", headers=h)
    assert r.status_code == 409 and r.json()["error"] == "autopost_account_deleted"
    async with sm() as s:
        row = await s.get(AutopostPost, pid)
        assert row is not None and row.status == "failed" and row.scheduled_for is None
    assert enq == []


async def test_send_rejects_post_of_gone_giver(
    sm: SM,
    mem_storage: MemoryStorageProvider,
    redis_client: Redis,
    autopost_on: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen = _fake_tg(monkeypatch, _ok())
    deal_id = await _deal(sm, tag="a5")
    pid = await _draft(sm, mem_storage, deal_id=deal_id)
    await _with_src(sm, mem_storage, pid, "approved")
    async with sm() as s, s.begin():
        row = await s.get(AutopostPost, pid)
        assert row is not None
        row.scheduled_for = NOW - timedelta(minutes=1)
    await _mut_giver_deleted(sm, deal_id)
    out = await service.send_post(sm, redis_client, mem_storage, get_settings(), post_id=pid)
    assert out == "account_deleted" and seen == []
    async with sm() as s:
        row = await s.get(AutopostPost, pid)
        assert row is not None
        assert row.status == "rejected" and row.fail_reason == "account_deleted"
        assert row.source_photo_key is None and row.image_key is None
    assert "autopost-src/deals/c.jpg" not in mem_storage.store
    assert "tgpost/posts/x.jpg" not in mem_storage.store


async def test_generator_rechecks_giver_before_commit(
    sm: SM, mem_storage: MemoryStorageProvider, redis_client: Redis, autopost_on: None
) -> None:
    """Гонка: сделку выбрали, потом аккаунт удалили — черновик не пишется, файлов не остаётся."""
    await _templates(sm, mem_storage)
    await mem_storage.put("items/p.jpg", _jpeg(), "image/jpeg")
    deal_id = await _deal(sm, tag="a6")
    async with sm() as s:
        rows = (await s.execute(service.eligible_deals_query(NOW, get_settings()))).all()
    assert [r[0].id for r in rows] == [deal_id]
    await _mut_giver_deleted(sm, deal_id)
    deal, item, category_key, city = rows[0]
    post = await service._make_deal_post(
        sm, _deps(redis_client, mem_storage), deal, item, category_key, str(city)
    )
    assert post is None
    async with sm() as s:
        assert await s.scalar(select(AutopostPost.id)) is None
    assert not [k for k in mem_storage.store if k.startswith(("autopost-src/", "tgpost/posts/"))]


async def test_tick_expires_stale_deal_posts_with_files(
    sm: SM, mem_storage: MemoryStorageProvider, redis_client: Redis, autopost_on: None
) -> None:
    """Security M-2: пост о сделке, не ушедший за 7 дней, сгорает вместе с копией фото."""
    old_ids = []
    for status in ("draft", "failed", "approved"):
        pid = await _draft(sm, mem_storage)
        key = f"autopost-src/deals/{status}.jpg"
        img = f"tgpost/posts/{status}.jpg"
        await mem_storage.put(key, _jpeg(), "image/jpeg")
        await mem_storage.put(img, _jpeg(), "image/jpeg")
        async with sm() as s, s.begin():
            row = await s.get(AutopostPost, pid)
            assert row is not None
            row.status, row.source_photo_key, row.image_key = status, key, img
            row.created_at = NOW - timedelta(days=7, hours=1)
            row.scheduled_for = NOW + timedelta(days=1) if status == "approved" else None
        old_ids.append(pid)
    fresh = await _draft(sm, mem_storage)
    async with sm() as s, s.begin():
        row = await s.get(AutopostPost, fresh)
        assert row is not None
        row.created_at = NOW - timedelta(days=6)
    stats = await service.tick(sm, redis_client, mem_storage, get_settings(), now=NOW)
    assert stats["deals_expired"] == 3
    async with sm() as s:
        for pid in old_ids:
            row = await s.get(AutopostPost, pid)
            assert row is not None and row.status == "expired"
            assert row.source_photo_key is None and row.image_key is None
            assert row.scheduled_for is None
        row = await s.get(AutopostPost, fresh)
        assert row is not None and row.status == "draft"
    assert not [k for k in mem_storage.store if k.startswith("autopost-src/")]


async def test_deal_waits_for_daily_look_until_three(
    sm: SM,
    mem_storage: MemoryStorageProvider,
    redis_client: Redis,
    autopost_on: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Tester M-2: образ дня D в черновике — сделка дня D не уходит до 15:00, переезжает на +2 ч;
    после 15:00 уходит без образа."""
    seen = _fake_tg(monkeypatch, _ok())
    d = scheduling.msk_date(NOW) + timedelta(days=1)
    async with sm() as s, s.begin():
        s.add(AutopostPost(kind="daily_look", status="draft", for_date=d))
    at11 = scheduling.msk_at(d, 11)
    pid = await _approved(sm, mem_storage, at=at11)
    out = await service.send_post(
        sm, redis_client, mem_storage, get_settings(), post_id=pid, now=at11
    )
    assert out == "waiting_look" and seen == []
    async with sm() as s:
        row = await s.get(AutopostPost, pid)
        assert row is not None and row.status == "approved"
        assert row.scheduled_for == scheduling.msk_at(d, 13)
    at14 = scheduling.msk_at(d, 14)
    async with sm() as s, s.begin():
        row = await s.get(AutopostPost, pid)
        assert row is not None
        row.scheduled_for = at14
    out = await service.send_post(
        sm, redis_client, mem_storage, get_settings(), post_id=pid, now=at14
    )
    assert out == "waiting_look"
    async with sm() as s:
        row = await s.get(AutopostPost, pid)
        assert row is not None and row.scheduled_for == scheduling.msk_at(d, 15)  # не позже 15:00
    at15 = scheduling.msk_at(d, 15)
    out = await service.send_post(
        sm, redis_client, mem_storage, get_settings(), post_id=pid, now=at15
    )
    assert out == "ok" and len(seen) == 1


async def test_approved_deal_never_before_eleven(
    crm: tuple[httpx.AsyncClient, int, list[Any]],
    sm: SM,
    mem_storage: MemoryStorageProvider,
) -> None:
    api, mod, _ = crm
    deal_id = await _deal(sm, tag="a7")
    pid = await _draft(sm, mem_storage, deal_id=deal_id)
    r = await api.post(
        f"/admin/autopost/posts/{pid}/approve", json={"version": 1}, headers=_auth(mod)
    )
    assert r.status_code == 200, r.text
    msk = datetime.fromisoformat(r.json()["scheduled_for"]).astimezone(UTC) + scheduling.MSK
    assert (msk.hour, msk.minute) >= (11, 0)


async def test_concurrent_sends_publish_one_per_slot(
    sm: SM,
    mem_storage: MemoryStorageProvider,
    redis_client: Redis,
    autopost_on: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Tester L-8: отправка ждёт глобальный advisory-лок и только под ним смотрит интервал. Пока
    «первая задача» держит лок, вторая стоит; первая успевает перевести свой пост в `publishing`
    — вторая, получив лок, видит это и переезжает на следующий слот, в канал не идёт."""
    seen = _fake_tg(monkeypatch, _ok())
    # Настоящее «сейчас»: интервал меряется от `published_at`, который пишется по часам.
    at = datetime.now(UTC)
    first = await _approved(sm, mem_storage, at=at)
    second = await _approved(sm, mem_storage, at=at)
    async with sm() as holder:
        await holder.execute(select(func.pg_advisory_xact_lock(service.SEND_LOCK_KEY)))
        task = asyncio.create_task(
            service.send_post(sm, redis_client, mem_storage, get_settings(), post_id=second, now=at)
        )
        await asyncio.sleep(0.3)
        assert not task.done()  # ждёт лок, а не проверяет интервал мимо него
        row = await holder.get(AutopostPost, first)
        assert row is not None
        row.status = "publishing"
        await holder.commit()  # коммит отпускает лок
    assert await task == "rescheduled"
    assert seen == []
    async with sm() as s:
        row = await s.get(AutopostPost, second)
        assert row is not None and row.status == "approved"
        assert row.scheduled_for is not None and row.scheduled_for > at


async def test_send_locks_giver_before_post(
    sm: SM,
    mem_storage: MemoryStorageProvider,
    redis_client: Redis,
    autopost_on: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Дедлок «отправка ↔ удаление аккаунта» (tester + security LOW): удаление держит строку
    отдающей и потом берёт её посты. Отправка обязана ждать на строке отдающей, НЕ держа лок
    поста: иначе `NOWAIT` ниже упадёт (а без него Postgres поймал бы дедлок)."""
    seen = _fake_tg(monkeypatch, _ok())
    deal_id = await _deal(sm, tag="a8")
    giver_id = await _giver_of(sm, deal_id)
    pid = await _draft(sm, mem_storage, deal_id=deal_id)
    await _with_src(sm, mem_storage, pid, "approved")
    async with sm() as s, s.begin():
        row = await s.get(AutopostPost, pid)
        assert row is not None
        row.scheduled_for = NOW - timedelta(minutes=1)
    async with sm() as holder:
        user = await holder.get(User, giver_id, with_for_update=True)  # как delete_account
        assert user is not None
        task = asyncio.create_task(
            service.send_post(sm, redis_client, mem_storage, get_settings(), post_id=pid)
        )
        await asyncio.sleep(0.3)
        assert not task.done()  # ждёт строку отдающей
        locked = await holder.scalar(
            select(AutopostPost.id).where(AutopostPost.id == pid).with_for_update(nowait=True)
        )
        assert locked == pid  # строка поста свободна: отправка её ещё не брала
        keys = await service.on_account_deleted(holder, giver_id)
        user.deleted_at = NOW
        await holder.commit()
    assert keys
    assert await task == "skip" and seen == []
    async with sm() as s:
        row = await s.get(AutopostPost, pid)
        assert row is not None
        assert row.status == "rejected" and row.fail_reason == "account_deleted"


async def test_retry_daily_look_after_its_day_is_refused(
    crm: tuple[httpx.AsyncClient, int, list[Any]],
    sm: SM,
    mem_storage: MemoryStorageProvider,
) -> None:
    api, mod, _ = crm
    pid = await _draft(sm, mem_storage, kind="daily_look")
    async with sm() as s, s.begin():
        row = await s.get(AutopostPost, pid)
        assert row is not None
        row.status = "failed"
        row.for_date = scheduling.msk_date(datetime.now(UTC)) - timedelta(days=1)
    r = await api.post(f"/admin/autopost/posts/{pid}/retry", headers=_auth(mod))
    assert r.status_code == 409 and r.json()["error"] == "autopost_day_passed"


async def test_regenerate_runs_post_text_check(
    crm: tuple[httpx.AsyncClient, int, list[Any]],
    sm: SM,
    mem_storage: MemoryStorageProvider,
) -> None:
    """Tester L-4: шаблон на настоящих значениях дал перебор длины → 422, пост прежний."""
    api, mod, _ = crm
    pid = await _draft(sm, mem_storage)
    async with sm() as s, s.begin():
        # Шаблон в обход CRM-проверки: так бывает со старой строкой или длинным значением.
        t = AutopostTextTemplate(kind="deal_done", name="длинный", body="{{city}}: " + "а" * 1100)
        bad = AutopostTextTemplate(kind="deal_done", name="сосед", body="{{city}}: отдала соседке")
        s.add_all([t, bad])
        await s.flush()
        ids = (t.id, bad.id)
    for tid, code in zip(ids, ("autopost_too_long", "autopost_banned_word"), strict=True):
        r = await api.post(
            f"/admin/autopost/posts/{pid}/regenerate",
            json={"text_template_id": tid, "version": 1},
            headers=_auth(mod),
        )
        assert r.status_code == 422 and r.json()["error"] == code
    async with sm() as s:
        row = await s.get(AutopostPost, pid)
        assert row is not None and row.version == 1
        assert row.text == "Казань: ещё одна вещь нашла новую хозяйку."


async def test_post_looks_rate_limited(
    api: httpx.AsyncClient, sm: SM, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Security L-5: потолок чтения образа на человека."""
    monkeypatch.setattr(ratelimit, "POST_LOOK_PER_MIN", 2)
    now = (int(time.time()) // 60) * 60 + 30.25
    monkeypatch.setattr(ratelimit, "_clock", lambda: now)
    viewer = await _user(sm, "+79990009003")
    h = _auth(viewer)
    assert (await api.get("/post-looks/latest", headers=h)).status_code == 200
    assert (await api.get("/post-looks/nope", headers=h)).status_code == 404
    r = await api.get("/post-looks/latest", headers=h)
    assert r.status_code == 429 and r.json()["error"] == "rate_limit_exceeded"
    other = await _user(sm, "+79990009004")
    assert (await api.get("/post-looks/latest", headers=_auth(other))).status_code == 200


# ── §12: пэкшоты образа и внеочередной образ ─────────────────────────────────────────────────


def _png(
    color: tuple[int, int, int] = (255, 255, 255), size: tuple[int, int] = (200, 260)
) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", size, color).save(buf, "PNG")
    return buf.getvalue()


class _FakePackshot:
    """Подделка fashn `packshot`: запоминает вход, отдаёт белый PNG (или падает)."""

    def __init__(self, *, fail: bool = False) -> None:
        self.fail = fail
        self.calls: list[tuple[tuple[int, int], str, Any]] = []

    async def run(self, *, image: bytes, mime: str = "image/jpeg", garment: Any = None) -> bytes:
        with Image.open(io.BytesIO(image)) as im:
            self.calls.append((im.size, mime, garment))
        if self.fail:
            raise RuntimeError("fashn down")
        return _png()


@pytest.fixture
def packshot_on(monkeypatch: pytest.MonkeyPatch) -> None:
    s = get_settings()
    monkeypatch.setattr(s, "bg_removal_packshot_enabled", True)
    monkeypatch.setattr(s, "tryon_api_key", "test-key")
    monkeypatch.setattr(s, "tryon_endpoint", "https://fashn.example")


@pytest_asyncio.fixture
async def ps_crm(
    crm: tuple[httpx.AsyncClient, int, list[Any]],
) -> AsyncIterator[tuple[httpx.AsyncClient, int, list[tuple[int, int, str]]]]:
    api, mod, _ = crm
    jobs: list[tuple[int, int, str]] = []

    async def _enqueue(post_id: int, product_id: int, token: str) -> None:
        jobs.append((post_id, product_id, token))

    app.dependency_overrides[get_autopost_packshot_enqueuer] = lambda: _enqueue
    yield api, mod, jobs


#: Рамка вещи на кадре (проценты): кадр 300×400 режется примерно до 174×232 с запасом 8%.
_BOX = [10, 10, 60, 60]


async def _frames(sm: SM, product_ids: list[int]) -> tuple[int, int, int]:
    """Товар 0 — кадр магазина уже пэкшот (fashn не нужен); товар 1 — с рамкой вещи (кроп);
    товар 2 — без разбора кадров (кадр целиком)."""
    async with sm() as s, s.begin():
        p0 = await s.get(ShopProduct, product_ids[0])
        p1 = await s.get(ShopProduct, product_ids[1])
        assert p0 is not None and p1 is not None
        src0 = p0.pictures[0]["src"]
        p0.frame_analysis = {"frames": {src0: {"packshot_fit": 3}}}
        src1 = p1.pictures[0]["src"]
        p1.frame_analysis = {"box": {"src": src1, "box": _BOX}}
    return product_ids[0], product_ids[1], product_ids[2]


async def _look_draft(sm: SM, storage: MemoryStorageProvider, redis: Redis) -> AutopostPost:
    await _templates(sm, storage)
    await _shop(sm, storage)
    post = await service.generate_daily_look(
        sm,
        _deps(redis, storage),
        get_settings(),
        now=scheduling.msk_at(scheduling.msk_date(NOW), 7, 9),
        notify=False,
    )
    assert post is not None and post.status == "draft", post and post.fail_reason
    return post


async def _run_jobs(
    sm: SM, storage: MemoryStorageProvider, jobs: list[tuple[int, int, str]], provider: Any
) -> list[str]:
    out = []
    for post_id, product_id, token in jobs:
        out.append(
            await packshots.run(
                sm,
                storage,
                get_settings(),
                provider,
                post_id=post_id,
                product_id=product_id,
                token=token,
            )
        )
    jobs.clear()
    return out


async def test_packshot_happy_path_and_approve(
    ps_crm: tuple[httpx.AsyncClient, int, list[tuple[int, int, str]]],
    sm: SM,
    mem_storage: MemoryStorageProvider,
    redis_client: Redis,
    autopost_on: None,
    packshot_on: None,
) -> None:
    api, mod, jobs = ps_crm
    h = _auth(mod)
    post = await _look_draft(sm, mem_storage, redis_client)
    async with sm() as s:
        pl = await s.get(PostLook, post.post_look_id)
        assert pl is not None
        ids = [int(m["product_id"]) for m in pl.members]
    ready_shot, boxed, plain = await _frames(sm, sorted(ids))
    raw_image = post.image_key

    # Без пэкшотов образ не публикуется.
    r = await api.post(f"/admin/autopost/posts/{post.id}/approve", json={"version": 1}, headers=h)
    assert r.status_code == 409 and r.json()["error"] == "autopost_packshot_required"

    r = await api.post(f"/admin/autopost/posts/{post.id}/packshot", json={"version": 1}, headers=h)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["packshot_ready"] is False and body["out_of_turn"] is False
    assert {m["packshot_status"] for m in body["look"]["members"]} == {"pending"}
    assert sorted(j[1] for j in jobs) == sorted(ids)

    fake = _FakePackshot()
    assert await _run_jobs(sm, mem_storage, jobs, fake) == ["done"] * 3
    # Кадр магазина уже пэкшот — fashn не зовётся; рамка — кадр обрезан до вещи.
    assert len(fake.calls) == 2
    sizes = {g.title: size for size, _mime, g in fake.calls}
    async with sm() as s:
        titles = {pid: (await s.get(ShopProduct, pid)).title for pid in ids}  # type: ignore[union-attr]
    assert titles[ready_shot] not in sizes
    assert sizes[titles[plain]] == (300, 400)
    bw, bh = sizes[titles[boxed]]
    assert 150 < bw < 200 and 200 < bh < 260  # 58% кадра с запасом 8% от рамки
    assert all(g.category_key for _s, _m, g in fake.calls)  # подсказка describe_garment
    for pid in ids:
        key = f"tgpost/packshots/{post.id}/{pid}.png"
        assert mem_storage.store[key][:8] == b"\x89PNG\r\n\x1a\n" and is_public_key(key)

    r = await api.get(f"/admin/autopost/posts/{post.id}", headers=h)
    body = r.json()
    assert body["packshot_ready"] is True and body["image_url"] != f"memory://{raw_image}"
    assert raw_image not in mem_storage.store  # сырой креатив заменён и удалён
    assert all(
        m["packshot_status"] == "done" and m["packshot_url"].endswith("?v=1")
        for m in body["look"]["members"]
    )
    async with sm() as s:
        usage = list(
            await s.scalars(
                select(FeatureUsage.ref_id).where(FeatureUsage.feature == "autopost_packshot")
            )
        )
        actions = set(await s.scalars(select(AdminAuditLog.action)))
    assert usage == [post.id, post.id]  # платные — только два fashn-пэкшота
    assert AdminAuditAction.AUTOPOST_POST_PACKSHOT in actions

    # Приложение: коллаж берёт пэкшот.
    viewer = await _user(sm, "+79990009101")
    async with sm() as s:
        pl = await s.get(PostLook, post.post_look_id)
        assert pl is not None
    r = await api.get(f"/post-looks/{pl.public_id}", headers=_auth(viewer))
    assert r.status_code == 200
    assert all(
        m["packshot_url"] == f"memory://tgpost/packshots/{post.id}/{m['product']['id']}.png?v=1"
        for m in r.json()["members"]
    )

    r = await api.post(
        f"/admin/autopost/posts/{post.id}/approve", json={"version": body["version"]}, headers=h
    )
    assert r.status_code == 200, r.text


async def test_packshot_failure_redo_and_conflicts(
    ps_crm: tuple[httpx.AsyncClient, int, list[tuple[int, int, str]]],
    sm: SM,
    mem_storage: MemoryStorageProvider,
    redis_client: Redis,
    autopost_on: None,
    packshot_on: None,
) -> None:
    api, mod, jobs = ps_crm
    h = _auth(mod)
    post = await _look_draft(sm, mem_storage, redis_client)
    async with sm() as s:
        pl = await s.get(PostLook, post.post_look_id)
        assert pl is not None
        ids = [int(m["product_id"]) for m in pl.members]

    r = await api.post(f"/admin/autopost/posts/{post.id}/packshot", json={"version": 1}, headers=h)
    v = r.json()["version"]
    # Уже делается — и целиком, и по вещи.
    r = await api.post(f"/admin/autopost/posts/{post.id}/packshot", json={"version": v}, headers=h)
    assert r.status_code == 409 and r.json()["error"] == "autopost_packshot_in_progress"
    r = await api.post(
        f"/admin/autopost/posts/{post.id}/packshot",
        json={"version": v, "product_id": ids[0]},
        headers=h,
    )
    assert r.status_code == 409 and r.json()["error"] == "autopost_packshot_in_progress"

    # Первая вещь — отказ fashn, остальные — готовы.
    first, rest = jobs[0], jobs[1:]
    jobs[:] = [first]
    assert await _run_jobs(sm, mem_storage, jobs, _FakePackshot(fail=True)) == ["failed"]
    jobs[:] = rest
    assert await _run_jobs(sm, mem_storage, jobs, _FakePackshot()) == ["done", "done"]
    r = await api.get(f"/admin/autopost/posts/{post.id}", headers=h)
    body = r.json()
    by_id = {m["product_id"]: m for m in body["look"]["members"]}
    assert by_id[first[1]]["packshot_status"] == "failed"
    assert "fashn" in by_id[first[1]]["packshot_error"] and by_id[first[1]]["packshot_url"] is None
    assert body["packshot_ready"] is False
    r = await api.post(
        f"/admin/autopost/posts/{post.id}/approve", json={"version": body["version"]}, headers=h
    )
    assert r.status_code == 409 and r.json()["error"] == "autopost_packshot_required"

    # «Пэкшотить заново» по вещи → готово, креатив перерисован.
    r = await api.post(
        f"/admin/autopost/posts/{post.id}/packshot",
        json={"version": body["version"], "product_id": first[1]},
        headers=h,
    )
    assert r.status_code == 200
    assert [j[1] for j in jobs] == [first[1]]
    assert await _run_jobs(sm, mem_storage, jobs, _FakePackshot()) == ["done"]
    body = (await api.get(f"/admin/autopost/posts/{post.id}", headers=h)).json()
    assert body["packshot_ready"] is True
    image_after_all = body["image_url"]

    # Повтор готовой вещи — новый платный пэкшот, ссылка с новой попыткой, новый креатив.
    r = await api.post(
        f"/admin/autopost/posts/{post.id}/packshot",
        json={"version": body["version"], "product_id": ids[1]},
        headers=h,
    )
    assert r.status_code == 200 and r.json()["packshot_ready"] is False
    old_token = jobs[0][2]
    assert await _run_jobs(sm, mem_storage, jobs, _FakePackshot()) == ["done"]
    body = (await api.get(f"/admin/autopost/posts/{post.id}", headers=h)).json()
    m1 = next(m for m in body["look"]["members"] if m["product_id"] == ids[1])
    assert m1["packshot_url"].endswith("?v=2") and body["image_url"] != image_after_all
    assert body["packshot_ready"] is True
    # Задача с прежней меткой (дубль из очереди) ничего не трогает.
    stale = await packshots.run(
        sm,
        mem_storage,
        get_settings(),
        _FakePackshot(),
        post_id=post.id,
        product_id=ids[1],
        token=old_token,
    )
    assert stale == "stale"

    # Всё готово — «Пэкшотить» целиком ничего не запускает.
    r = await api.post(
        f"/admin/autopost/posts/{post.id}/packshot", json={"version": body["version"]}, headers=h
    )
    assert r.status_code == 200 and jobs == []


async def test_packshot_disabled_and_deal_post(
    ps_crm: tuple[httpx.AsyncClient, int, list[tuple[int, int, str]]],
    sm: SM,
    mem_storage: MemoryStorageProvider,
    redis_client: Redis,
    autopost_on: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    api, mod, jobs = ps_crm
    h = _auth(mod)
    post = await _look_draft(sm, mem_storage, redis_client)
    monkeypatch.setattr(get_settings(), "bg_removal_packshot_enabled", False)
    r = await api.post(f"/admin/autopost/posts/{post.id}/packshot", json={"version": 1}, headers=h)
    assert r.status_code == 409 and r.json()["error"] == "autopost_packshot_disabled"
    assert jobs == []
    deal_post = await _draft(sm, mem_storage, deal_id=await _deal(sm, tag="pk1"))
    r = await api.get(f"/admin/autopost/posts/{deal_post}", headers=h)
    assert r.json()["packshot_ready"] is True  # у сделки пэкшотов нет — одобрять можно


class _BarrierSM:
    """Сессии `_done` с жёстким чередованием: второй сеанс (шаг 3) каждого вызова ждёт, пока
    ОБА вызова пройдут шаг 1. Так обе последние вещи видят соседа `pending` — ровно гонка §12.4."""

    def __init__(self, sm: SM, parties: int) -> None:
        self.sm = sm
        self.barrier = asyncio.Barrier(parties)
        self.opened: dict[Any, int] = {}

    def __call__(self) -> Any:
        task = asyncio.current_task()
        n = self.opened.get(task, 0) + 1
        self.opened[task] = n
        if n != 2:
            return self.sm()
        sm, barrier = self.sm, self.barrier

        @asynccontextmanager
        async def _cm() -> AsyncIterator[AsyncSession]:
            await barrier.wait()
            async with sm() as s:
                yield s

        return _cm()


async def test_packshot_last_two_done_concurrently_rerender(
    ps_crm: tuple[httpx.AsyncClient, int, list[tuple[int, int, str]]],
    sm: SM,
    mem_storage: MemoryStorageProvider,
    redis_client: Redis,
    autopost_on: None,
    packshot_on: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    api, mod, jobs = ps_crm
    h = _auth(mod)
    post = await _look_draft(sm, mem_storage, redis_client)
    raw_image = post.image_key
    r = await api.post(f"/admin/autopost/posts/{post.id}/packshot", json={"version": 1}, headers=h)
    assert r.status_code == 200, r.text
    assert len(jobs) == 3
    first, a, b = jobs
    jobs[:] = [first]
    assert await _run_jobs(sm, mem_storage, jobs, _FakePackshot()) == ["done"]

    ensured: list[str] = []
    real_ensure = packshots.ensure_rendered

    async def _spy(*args: Any, **kw: Any) -> str:
        out = await real_ensure(*args, **kw)
        ensured.append(out)
        return out

    monkeypatch.setattr(packshots, "ensure_rendered", _spy)
    for _post_id, pid, _token in (a, b):
        await mem_storage.put(f"tgpost/packshots/{post.id}/{pid}.png", _png(), "image/png")
    bsm = _BarrierSM(sm, 2)
    outs = await asyncio.gather(
        *(
            packshots._done(
                bsm,  # type: ignore[arg-type]
                mem_storage,
                post.id,
                pid,
                token,
                f"tgpost/packshots/{post.id}/{pid}.png",
                paid=False,
            )
            for _post_id, pid, token in (a, b)
        )
    )
    assert outs == ["done", "done"]
    # Ни одна не решила на шаге 1, что последняя; вторая по коммиту дорисовала креатив.
    assert ensured == ["rendered"]
    body = (await api.get(f"/admin/autopost/posts/{post.id}", headers=h)).json()
    assert body["packshot_ready"] is True
    assert body["image_url"] != f"memory://{raw_image}"
    assert {m["packshot_status"] for m in body["look"]["members"]} == {"done"}
    # Повторный проход идемпотентен.
    assert await real_ensure(sm, mem_storage, post.id) == "noop"


async def test_packshot_all_done_unrendered_rerenders_free(
    ps_crm: tuple[httpx.AsyncClient, int, list[tuple[int, int, str]]],
    sm: SM,
    mem_storage: MemoryStorageProvider,
    redis_client: Redis,
    autopost_on: None,
    packshot_on: None,
) -> None:
    api, mod, jobs = ps_crm
    h = _auth(mod)
    post = await _look_draft(sm, mem_storage, redis_client)
    r = await api.post(f"/admin/autopost/posts/{post.id}/packshot", json={"version": 1}, headers=h)
    fake = _FakePackshot()
    assert await _run_jobs(sm, mem_storage, jobs, fake) == ["done"] * 3
    # Перерисовка сорвалась / оборвалась: пэкшоты есть, креатив не из них.
    async with sm() as s, s.begin():
        row = await s.get(AutopostPost, post.id)
        assert row is not None
        state = dict(row.packshots)
        state.pop("_rendered")
        row.packshots = state
        row.fail_reason = "креатив из пэкшотов не собрался (RenderError)"
    body = (await api.get(f"/admin/autopost/posts/{post.id}", headers=h)).json()
    assert body["packshot_ready"] is False
    calls = len(fake.calls)
    async with sm() as s:
        usage_before = await s.scalar(select(func.count(FeatureUsage.id)))

    r = await api.post(
        f"/admin/autopost/posts/{post.id}/packshot", json={"version": body["version"]}, headers=h
    )
    assert r.status_code == 200, r.text
    assert r.json()["packshot_ready"] is True and r.json()["fail_reason"] is None
    assert jobs == [] and len(fake.calls) == calls  # без fashn
    async with sm() as s:
        assert await s.scalar(select(func.count(FeatureUsage.id))) == usage_before


async def test_packshot_daily_credit_cap(
    ps_crm: tuple[httpx.AsyncClient, int, list[tuple[int, int, str]]],
    sm: SM,
    mem_storage: MemoryStorageProvider,
    redis_client: Redis,
    autopost_on: None,
    packshot_on: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    api, mod, jobs = ps_crm
    h = _auth(mod)
    post = await _look_draft(sm, mem_storage, redis_client)
    async with sm() as s:
        pl = await s.get(PostLook, post.post_look_id)
        assert pl is not None
        ids = sorted(int(m["product_id"]) for m in pl.members)
    ready_shot, boxed, _plain = await _frames(sm, ids)
    s_ = get_settings()
    # Платных вещи две (кадр товара 0 — пэкшот магазина), а бюджет — одна.
    monkeypatch.setattr(s_, "autopost_packshot_credits_per_day", 1)
    r = await api.post(f"/admin/autopost/posts/{post.id}/packshot", json={"version": 1}, headers=h)
    assert r.status_code == 429, r.text
    err = r.json()
    assert err["error"] == "autopost_quota" and "нужно 2, осталось 1 из 1" in err["message"]
    assert jobs == []
    body = (await api.get(f"/admin/autopost/posts/{post.id}", headers=h)).json()
    assert {m["packshot_status"] for m in body["look"]["members"]} == {"none"}
    assert await redis_client.get(ratelimit.autopost_packshot_credits_key()) in (None, "0")

    monkeypatch.setattr(s_, "autopost_packshot_credits_per_day", 2)
    r = await api.post(
        f"/admin/autopost/posts/{post.id}/packshot", json={"version": body["version"]}, headers=h
    )
    assert r.status_code == 200, r.text
    assert len(jobs) == 3  # бесплатная вещь тоже в очереди, но из бюджета не берёт
    assert await redis_client.get(ratelimit.autopost_packshot_credits_key()) == "2"
    assert await _run_jobs(sm, mem_storage, jobs, _FakePackshot()) == ["done"] * 3
    body = (await api.get(f"/admin/autopost/posts/{post.id}", headers=h)).json()

    # Повтор платной вещи — сверх бюджета; повтор кадра-пэкшота магазина — бесплатно.
    r = await api.post(
        f"/admin/autopost/posts/{post.id}/packshot",
        json={"version": body["version"], "product_id": boxed},
        headers=h,
    )
    assert r.status_code == 429 and r.json()["error"] == "autopost_quota"
    r = await api.post(
        f"/admin/autopost/posts/{post.id}/packshot",
        json={"version": body["version"], "product_id": ready_shot},
        headers=h,
    )
    assert r.status_code == 200, r.text


async def test_packshot_enqueue_failure_refunds_credits(
    crm: tuple[httpx.AsyncClient, int, list[Any]],
    sm: SM,
    mem_storage: MemoryStorageProvider,
    redis_client: Redis,
    autopost_on: None,
    packshot_on: None,
) -> None:
    api, mod, _ = crm

    async def _broken(post_id: int, product_id: int, token: str) -> None:
        raise ConnectionError("queue down")

    app.dependency_overrides[get_autopost_packshot_enqueuer] = lambda: _broken
    post = await _look_draft(sm, mem_storage, redis_client)
    r = await api.post(
        f"/admin/autopost/posts/{post.id}/packshot", json={"version": 1}, headers=_auth(mod)
    )
    assert r.status_code == 200, r.text
    assert {m["packshot_status"] for m in r.json()["look"]["members"]} == {"failed"}
    assert await redis_client.get(ratelimit.autopost_packshot_credits_key()) == "0"


async def test_packshot_charged_failure_is_logged(
    ps_crm: tuple[httpx.AsyncClient, int, list[tuple[int, int, str]]],
    sm: SM,
    mem_storage: MemoryStorageProvider,
    redis_client: Redis,
    autopost_on: None,
    packshot_on: None,
) -> None:
    """fashn принял задачу, а кадр не дошёл (бюджет поллинга) — кредит списан, строка расхода
    есть; отказ до приёма задачи — без строки."""
    api, mod, jobs = ps_crm
    post = await _look_draft(sm, mem_storage, redis_client)
    r = await api.post(
        f"/admin/autopost/posts/{post.id}/packshot", json={"version": 1}, headers=_auth(mod)
    )
    assert r.status_code == 200

    class _Raising:
        def __init__(self, exc: Exception) -> None:
            self.exc = exc

        async def run(self, **_kw: Any) -> bytes:
            raise self.exc

    j0, j1, j2 = jobs
    jobs[:] = [j0]
    charged = PackshotError("poll budget exhausted", charged=True)
    assert await _run_jobs(sm, mem_storage, jobs, _Raising(charged)) == ["failed"]
    jobs[:] = [j1]
    assert await _run_jobs(sm, mem_storage, jobs, _Raising(PackshotError())) == ["failed"]
    jobs[:] = [j2]
    assert await _run_jobs(sm, mem_storage, jobs, _Raising(TimeoutError())) == ["failed"]
    async with sm() as s:
        usage = list(
            await s.scalars(
                select(FeatureUsage.ref_id).where(FeatureUsage.feature == "autopost_packshot")
            )
        )
    assert usage == [post.id]


# ── §14: вырезка, холст, раскладка модератора ────────────────────────────────────────────────


def _rgba_png(
    color: tuple[int, int, int] = (200, 30, 60), size: tuple[int, int] = (160, 240)
) -> bytes:
    """Вырезка с прозрачными полями, как отдаёт `bg_removal`."""
    im = Image.new("RGBA", size, (0, 0, 0, 0))
    im.paste((*color, 255), (20, 20, size[0] - 20, size[1] - 20))
    buf = io.BytesIO()
    im.save(buf, "PNG")
    return buf.getvalue()


class _FakeBg:
    """Подделка локальной вырезки (§14.1): отдаёт RGBA PNG, `None` (стаб) или падает."""

    def __init__(self, *, mode: str = "cut") -> None:
        self.mode = mode
        self.calls = 0

    async def remove_background(self, *, image: bytes) -> bytes | None:
        self.calls += 1
        with Image.open(io.BytesIO(image)) as im:
            assert im.format == "PNG"  # на вход — PNG пэкшота
        if self.mode == "fail":
            raise RuntimeError("onnx down")
        if self.mode == "none":
            return None
        return _rgba_png()


async def _run_jobs_bg(
    sm: SM,
    storage: MemoryStorageProvider,
    jobs: list[tuple[int, int, str]],
    provider: Any,
    bg: Any,
) -> list[str]:
    out = []
    for post_id, product_id, token in jobs:
        out.append(
            await packshots.run(
                sm,
                storage,
                get_settings(),
                provider,
                post_id=post_id,
                product_id=product_id,
                token=token,
                bg=bg,
            )
        )
    jobs.clear()
    return out


def _mode(data: bytes) -> str:
    with Image.open(io.BytesIO(data)) as im:
        return im.mode


async def test_scene_cutout_layout_and_approve(
    ps_crm: tuple[httpx.AsyncClient, int, list[tuple[int, int, str]]],
    sm: SM,
    mem_storage: MemoryStorageProvider,
    redis_client: Redis,
    autopost_on: None,
    packshot_on: None,
) -> None:
    """Черновик на холсте → пэкшоты с вырезкой → автораскладка и сцена → редактор → публикация."""
    api, mod, jobs = ps_crm
    h = _auth(mod)
    post = await _look_draft(sm, mem_storage, redis_client)
    body = (await api.get(f"/admin/autopost/posts/{post.id}", headers=h)).json()
    # Черновик с сырыми фото: холст у шаблона есть, сцены и раскладки ещё нет.
    assert body["scene"] == {
        "x": 240,
        "y": 262,
        "w": 600,
        "h": 900,
        "canvas_w": 1080,
        "canvas_h": 1350,
    }
    assert body["layout"] is None and body["layout_ready"] is False
    assert {m["slot"] for m in body["look"]["members"]} == {"TOP", "BOTTOM", "FOOTWEAR"}
    assert all(m["auto"] is None and m["packshot_w"] is None for m in body["look"]["members"])
    ids = [m["product_id"] for m in body["look"]["members"]]
    # Редактор до пэкшотов закрыт и на сервере.
    r = await api.patch(
        f"/admin/autopost/posts/{post.id}/layout", json={"version": 1, "items": []}, headers=h
    )
    assert r.status_code == 409 and r.json()["error"] == "autopost_packshot_required"

    r = await api.post(f"/admin/autopost/posts/{post.id}/packshot", json={"version": 1}, headers=h)
    assert r.status_code == 200, r.text
    bg = _FakeBg()
    assert await _run_jobs_bg(sm, mem_storage, jobs, _FakePackshot(), bg) == ["done"] * 3
    assert bg.calls == 3  # вырезка и после fashn, и у кадра-пэкшота магазина
    for pid in ids:
        assert _mode(mem_storage.store[f"tgpost/packshots/{post.id}/{pid}.png"]) == "RGBA"

    body = (await api.get(f"/admin/autopost/posts/{post.id}", headers=h)).json()
    assert body["packshot_ready"] is True and body["layout_ready"] is True
    assert body["layout"] == {"auto": True, "items": []}
    for m in body["look"]["members"]:
        assert (m["packshot_w"], m["packshot_h"]) == (160, 240)
        assert m["auto"]["product_id"] == m["product_id"] and m["auto"]["w"] > 0
    autos = {m["slot"]: m["auto"] for m in body["look"]["members"]}
    assert autos["TOP"]["y"] < autos["BOTTOM"]["y"] and autos["FOOTWEAR"]["deg"] == -9
    async with sm() as s:
        row = await s.get(AutopostPost, post.id)
        assert row is not None and row.scene_key and is_public_key(row.scene_key)
        assert row.scene_key.startswith("tgpost/scenes/")
        scene_key, v1 = row.scene_key, row.version
        usage_before = len(list(await s.scalars(select(FeatureUsage.id))))
    assert _mode(mem_storage.store[scene_key]) == "RGB"

    # Приложение видит сцену.
    viewer = await _user(sm, "+79990009102")
    async with sm() as s:
        pl = await s.get(PostLook, post.post_look_id)
        assert pl is not None
    r = await api.get(f"/post-looks/{pl.public_id}", headers=_auth(viewer))
    assert r.status_code == 200 and r.json()["scene_url"] == f"memory://{scene_key}"
    assert r.json()["scene"] == {"w": 600, "h": 900}  # пропорция кадра — из холста шаблона

    # Раскладка вне границ и чужая вещь — 422 на весь набор, пост не тронут.
    r = await api.patch(
        f"/admin/autopost/posts/{post.id}/layout",
        json={"version": v1, "items": [{"product_id": ids[0], "dx": 2}]},
        headers=h,
    )
    assert r.status_code == 422 and r.json()["error"] == "autopost_layout_invalid"
    r = await api.patch(
        f"/admin/autopost/posts/{post.id}/layout",
        json={"version": v1, "items": [{"product_id": 999999, "dx": 0.1}]},
        headers=h,
    )
    assert r.status_code == 422 and r.json()["error"] == "autopost_layout_invalid"
    assert r.json()["details"] == {"product_id": 999999}

    # Сохранить и перерисовать: новый креатив и новая сцена, прежние удалены, готов к публикации.
    image_v1 = body["image_url"]
    items = [{"product_id": ids[0], "dx": 0.05, "dy": -0.03, "scale": 1.2, "deg": 5, "z": 1}]
    r = await api.patch(
        f"/admin/autopost/posts/{post.id}/layout", json={"version": v1, "items": items}, headers=h
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["layout"]["auto"] is False and body["layout"]["items"][0]["product_id"] == ids[0]
    assert body["layout"]["items"][0]["scale"] == 1.2 and body["layout"]["items"][0]["z"] == 1
    assert body["layout_ready"] is True and body["packshot_ready"] is True
    assert body["image_url"] != image_v1 and body["version"] == v1 + 1
    async with sm() as s:
        row = await s.get(AutopostPost, post.id)
        assert row is not None and row.scene_key != scene_key
        scene_v2 = row.scene_key
        assert image_v1.removeprefix("memory://") not in mem_storage.store
        assert scene_key not in mem_storage.store and scene_v2 in mem_storage.store
        assert len(list(await s.scalars(select(FeatureUsage.id)))) == usage_before  # денег нет
        actions = list(
            await s.scalars(
                select(AdminAuditLog).where(
                    AdminAuditLog.action == AdminAuditAction.AUTOPOST_POST_LAYOUT
                )
            )
        )
    assert len(actions) == 1 and actions[0].reason is None
    # Версия — оптимистичная: повтор со старой версией отбивается.
    r = await api.patch(
        f"/admin/autopost/posts/{post.id}/layout", json={"version": v1, "items": items}, headers=h
    )
    assert r.status_code == 409 and r.json()["error"] == "autopost_version_conflict"

    # Креатив не из текущей раскладки (сдвинули отпечаток) — «Опубликовать» отбивается.
    async with sm() as s, s.begin():
        row = await s.get(AutopostPost, post.id)
        assert row is not None
        row.packshots = {**row.packshots, "_rendered_layout": "stale"}
    body = (await api.get(f"/admin/autopost/posts/{post.id}", headers=h)).json()
    assert body["packshot_ready"] is True and body["layout_ready"] is False
    r = await api.post(
        f"/admin/autopost/posts/{post.id}/approve", json={"version": body["version"]}, headers=h
    )
    assert r.status_code == 409 and r.json()["error"] == "autopost_layout_required"

    # «Сбросить» — автораскладка, перерисовка, снова готов.
    r = await api.post(
        f"/admin/autopost/posts/{post.id}/layout/reset",
        json={"version": body["version"]},
        headers=h,
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["layout"] == {"auto": True, "items": []} and body["layout_ready"] is True
    async with sm() as s:
        reasons = list(
            await s.scalars(
                select(AdminAuditLog.reason).where(
                    AdminAuditLog.action == AdminAuditAction.AUTOPOST_POST_LAYOUT
                )
            )
        )
        row = await s.get(AutopostPost, post.id)
        assert row is not None and row.scene_key != scene_v2 and scene_v2 not in mem_storage.store
    assert sorted(reasons, key=str) == [None, "reset"]

    # Набор из одних нулевых дельт хранится как автораскладка: статус и «Сбросить» в CRM не врут.
    zero = [{"product_id": ids[0], "dx": 0, "dy": 0, "scale": 1, "deg": 0, "z": None}]
    r = await api.patch(
        f"/admin/autopost/posts/{post.id}/layout",
        json={"version": body["version"], "items": zero},
        headers=h,
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["layout"] == {"auto": True, "items": []} and body["layout_ready"] is True

    # Повтор пэкшота одной вещи дельты не трогает, а до перерисовки образ не готов.
    r = await api.patch(
        f"/admin/autopost/posts/{post.id}/layout",
        json={"version": body["version"], "items": items},
        headers=h,
    )
    assert r.status_code == 200
    body = r.json()
    r = await api.post(
        f"/admin/autopost/posts/{post.id}/packshot",
        json={"version": body["version"], "product_id": ids[1]},
        headers=h,
    )
    assert r.status_code == 200 and r.json()["layout_ready"] is False
    assert r.json()["layout"]["items"][0]["product_id"] == ids[0]
    assert await _run_jobs_bg(sm, mem_storage, jobs, _FakePackshot(), _FakeBg()) == ["done"]
    body = (await api.get(f"/admin/autopost/posts/{post.id}", headers=h)).json()
    assert body["layout_ready"] is True and body["layout"]["items"][0]["dx"] == 0.05

    r = await api.post(
        f"/admin/autopost/posts/{post.id}/approve", json={"version": body["version"]}, headers=h
    )
    assert r.status_code == 200, r.text
    # В одобренном раскладку ещё можно поправить (§14.5: draft|approved).
    r = await api.post(
        f"/admin/autopost/posts/{post.id}/layout/reset",
        json={"version": r.json()["version"]},
        headers=h,
    )
    assert r.status_code == 200 and r.json()["status"] == "approved"


async def test_cutout_fallback_keeps_white_packshot(
    ps_crm: tuple[httpx.AsyncClient, int, list[tuple[int, int, str]]],
    sm: SM,
    mem_storage: MemoryStorageProvider,
    redis_client: Redis,
    autopost_on: None,
    packshot_on: None,
) -> None:
    """Вырезка упала или ничего не дала (стаб) — остаётся пэкшот на белом, вещь `done`."""
    api, mod, jobs = ps_crm
    h = _auth(mod)
    post = await _look_draft(sm, mem_storage, redis_client)
    r = await api.post(f"/admin/autopost/posts/{post.id}/packshot", json={"version": 1}, headers=h)
    assert r.status_code == 200
    j0, j1, j2 = jobs
    jobs[:] = [j0]
    assert await _run_jobs_bg(sm, mem_storage, jobs, _FakePackshot(), _FakeBg(mode="fail")) == [
        "done"
    ]
    jobs[:] = [j1]
    assert await _run_jobs_bg(sm, mem_storage, jobs, _FakePackshot(), _FakeBg(mode="none")) == [
        "done"
    ]
    jobs[:] = [j2]
    assert await _run_jobs(sm, mem_storage, jobs, _FakePackshot()) == ["done"]  # без вырезки вовсе
    for _pid, pid, _t in (j0, j1, j2):
        assert _mode(mem_storage.store[f"tgpost/packshots/{post.id}/{pid}.png"]) == "RGB"
    body = (await api.get(f"/admin/autopost/posts/{post.id}", headers=h)).json()
    assert {m["packshot_status"] for m in body["look"]["members"]} == {"done"}
    assert body["layout_ready"] is True  # белые прямоугольники легли на холст, образ готов
    assert all((m["packshot_w"], m["packshot_h"]) == (200, 260) for m in body["look"]["members"])


async def test_legacy_slot_template_has_no_layout(
    ps_crm: tuple[httpx.AsyncClient, int, list[tuple[int, int, str]]],
    sm: SM,
    mem_storage: MemoryStorageProvider,
    redis_client: Redis,
    autopost_on: None,
    packshot_on: None,
) -> None:
    """«Другой креатив» на шаблон со слотами: сцены нет, раскладка не нужна, `layout_ready`
    совпадает с `packshot_ready`; редактор отвечает 409. У сделки — тоже 409."""
    api, mod, jobs = ps_crm
    h = _auth(mod)
    await _templates(sm, mem_storage, legacy=True)
    await _shop(sm, mem_storage)
    post = await service.generate_daily_look(
        sm,
        _deps(redis_client, mem_storage),
        get_settings(),
        now=scheduling.msk_at(scheduling.msk_date(NOW), 7, 9),
        notify=False,
    )
    assert post is not None and post.status == "draft", post and post.fail_reason
    r = await api.post(f"/admin/autopost/posts/{post.id}/packshot", json={"version": 1}, headers=h)
    assert await _run_jobs_bg(sm, mem_storage, jobs, _FakePackshot(), _FakeBg()) == ["done"] * 3
    body = (await api.get(f"/admin/autopost/posts/{post.id}", headers=h)).json()
    assert body["layout_ready"] is True and body["scene"] is not None
    async with sm() as s, s.begin():
        legacy = await s.scalar(
            select(AutopostCreativeTemplate).where(AutopostCreativeTemplate.key == "look-3")
        )
        assert legacy is not None
        legacy.is_active = True
        legacy_id = legacy.id
        row = await s.get(AutopostPost, post.id)
        assert row is not None
        old_scene = row.scene_key
    assert old_scene and old_scene in mem_storage.store
    r = await api.post(
        f"/admin/autopost/posts/{post.id}/regenerate",
        json={"creative_template_id": legacy_id, "version": body["version"]},
        headers=h,
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["scene"] is None and body["packshot_ready"] is True and body["layout_ready"] is True
    assert all(m["auto"] is None for m in body["look"]["members"])
    async with sm() as s:
        row = await s.get(AutopostPost, post.id)
        assert row is not None and row.scene_key is None
    assert old_scene not in mem_storage.store
    r = await api.patch(
        f"/admin/autopost/posts/{post.id}/layout",
        json={"version": body["version"], "items": []},
        headers=h,
    )
    assert r.status_code == 409 and r.json()["error"] == "autopost_layout_unsupported"
    r = await api.post(
        f"/admin/autopost/posts/{post.id}/approve", json={"version": body["version"]}, headers=h
    )
    assert r.status_code == 200, r.text
    deal_post = await _draft(sm, mem_storage, deal_id=await _deal(sm, tag="ly1"))
    r = await api.post(
        f"/admin/autopost/posts/{deal_post}/layout/reset", json={"version": 1}, headers=h
    )
    assert r.status_code == 409 and r.json()["error"] == "autopost_layout_unsupported"
    assert (await api.get(f"/admin/autopost/posts/{deal_post}", headers=h)).json()[
        "layout_ready"
    ] is True


async def test_out_of_turn_daily_cap(
    crm: tuple[httpx.AsyncClient, int, list[Any]],
    sm: SM,
    mem_storage: MemoryStorageProvider,
    autopost_on: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    api, mod, _ = crm
    await _templates(sm, mem_storage)
    await _shop(sm, mem_storage)
    monkeypatch.setattr(get_settings(), "autopost_out_of_turn_per_day", 1)
    body = {"kind": "daily_look", "out_of_turn": True}
    r = await api.post("/admin/autopost/generate", json=body, headers=_auth(mod))
    assert r.status_code == 200, r.text
    r = await api.post("/admin/autopost/generate", json=body, headers=_auth(mod))
    assert r.status_code == 429
    assert r.json()["error"] == "autopost_quota"
    assert "внеочередных образов достаточно (лимит 1" in r.json()["message"]


def test_look_stages_prefer_boxed() -> None:
    pool: dict[int, Any] = {
        1: ("top-boxed", "TOPS"),
        2: ("top-plain", "TOPS"),
        3: ("skirt-plain", "BOTTOMS"),
        4: ("boots-boxed", "FOOTWEAR"),
    }
    stages = service.look_stages(pool, {1, 4})
    assert [sorted(st) for st in stages] == [[1, 4], [1, 3, 4], [1, 2, 3, 4]]
    assert [sorted(st) for st in service.look_stages(pool, set())] == [[1, 2, 3, 4]]


async def test_generator_prefers_boxed_products(
    sm: SM, mem_storage: MemoryStorageProvider, redis_client: Redis, autopost_on: None
) -> None:
    """§12.1: у каждой группы есть товар с рамкой и (популярнее) без — образ из товаров с
    рамкой."""
    await _templates(sm, mem_storage)
    plain = await _shop(sm, mem_storage)  # популярные (есть сохранения), без рамки
    boxed: list[int] = []
    async with sm() as s, s.begin():
        prods = [await s.get(ShopProduct, pid) for pid in plain]
        for i, src in enumerate(prods):
            assert src is not None
            store_id = prods[(i + 1) % 3].store_id  # другой магазин: образ собирается целиком
            preview = f"shop/{store_id}/b{i}/p.jpg"
            await mem_storage.put(preview, _jpeg(), "image/jpeg")
            pic = f"https://cdn.example/b{i}.jpg"
            p = ShopProduct(
                store_id=store_id,
                external_key=f"b{i}",
                title=f"{src.title} с рамкой",
                price=2990,
                pictures=[{"src": pic, "preview_key": preview}],
                out_url="https://ad.example/g/?subid={subid}",
                status=ShopProductStatus.ACTIVE,
                category_key=src.category_key,
                frame_analysis={"box": {"src": pic, "box": _BOX}},
            )
            s.add(p)
            await s.flush()
            boxed.append(p.id)
    post = await service.generate_daily_look(
        sm,
        _deps(redis_client, mem_storage),
        get_settings(),
        now=scheduling.msk_at(date(2026, 10, 11), 7, 9),
        notify=False,
    )
    assert post is not None and post.status == "draft", post and post.fail_reason
    async with sm() as s:
        pl = await s.get(PostLook, post.post_look_id)
        assert pl is not None
        assert sorted(int(m["product_id"]) for m in pl.members) == sorted(boxed)


async def test_out_of_turn_generate_permissions_and_uniqueness(
    crm: tuple[httpx.AsyncClient, int, list[Any]],
    sm: SM,
    mem_storage: MemoryStorageProvider,
    redis_client: Redis,
    autopost_on: None,
) -> None:
    api, owner, _ = crm
    other = await _user(sm, "+79990008011", is_moderator=True, name="Модератор Катя")
    await _templates(sm, mem_storage)
    await _shop(sm, mem_storage)
    today = scheduling.msk_date(datetime.now(UTC))
    async with sm() as s, s.begin():
        s.add(AutopostPost(kind="daily_look", status="draft", for_date=today))
    # «Собрать заново» — только владельцу; вне очереди — любому модератору, даже при живом дне.
    r = await api.post(
        "/admin/autopost/generate", json={"kind": "daily_look"}, headers=_auth(other)
    )
    assert r.status_code == 403
    r = await api.post(
        "/admin/autopost/generate",
        json={"kind": "daily_look", "out_of_turn": True},
        headers=_auth(other),
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["out_of_turn"] is True and body["status"] == "draft"
    assert body["for_date"] == today.isoformat() and body["post_look_public_id"]
    assert body["look"]["members"] and all(m["admin_url"] for m in body["look"]["members"])
    # Второй внеочередной в тот же день — тоже можно (уникальность дня его не касается).
    async with sm() as s, s.begin():
        s.add(AutopostPost(kind="daily_look", status="draft", for_date=today, out_of_turn=True))
    # А второй обычный — нет.
    with pytest.raises(IntegrityError):
        async with sm() as s, s.begin():
            s.add(AutopostPost(kind="daily_look", status="draft", for_date=today))
    _ = owner


async def test_out_of_turn_sends_now_and_never_expires(
    crm: tuple[httpx.AsyncClient, int, list[Any]],
    sm: SM,
    mem_storage: MemoryStorageProvider,
    redis_client: Redis,
    autopost_on: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    api, mod, enq = crm
    # Соседний пост одобрен на завтра 09:00, а другой только что ушёл в канал (пауза 2 ч).
    tomorrow9 = scheduling.msk_at(scheduling.msk_date(NOW) + timedelta(days=1), 9)
    neighbour = await _approved(sm, mem_storage, at=tomorrow9)
    async with sm() as s, s.begin():
        s.add(
            AutopostPost(
                kind="deal_done",
                status="published",
                published_at=datetime.now(UTC) - timedelta(minutes=5),
                tg_message_id=1,
            )
        )
    pid = await _draft(sm, mem_storage, kind="daily_look")
    await _packshots_ready(sm, pid)
    async with sm() as s, s.begin():
        row = await s.get(AutopostPost, pid)
        assert row is not None
        row.out_of_turn = True
    before = datetime.now(UTC)
    r = await api.post(
        f"/admin/autopost/posts/{pid}/approve", json={"version": 1}, headers=_auth(mod)
    )
    assert r.status_code == 200, r.text
    sched = datetime.fromisoformat(r.json()["scheduled_for"])
    assert before - timedelta(seconds=1) <= sched <= datetime.now(UTC)  # сразу, без окна
    assert enq[-1][0] == pid
    async with sm() as s:
        nb = await s.get(AutopostPost, neighbour)
        assert nb is not None and nb.scheduled_for == tomorrow9  # расписание не сдвинулось
    seen = _fake_tg(monkeypatch, _ok(303))
    out = await service.send_post(sm, redis_client, mem_storage, get_settings(), post_id=pid)
    assert out == "ok" and len(seen) == 1  # пауза 2 ч не держит
    assert b"utm_campaign=daily_look" in seen[0].content  # та же кнопка, что у образа дня

    # Не сгорает в конце дня (черновик вне очереди за вчера).
    stale = await _draft(sm, mem_storage, kind="daily_look")
    async with sm() as s, s.begin():
        row = await s.get(AutopostPost, stale)
        assert row is not None
        row.out_of_turn = True
        row.for_date = scheduling.msk_date(NOW) - timedelta(days=1)
    await service.tick(sm, redis_client, mem_storage, get_settings())
    async with sm() as s:
        row = await s.get(AutopostPost, stale)
        assert row is not None and row.status == "draft"


async def test_deal_does_not_wait_for_out_of_turn_look(
    sm: SM,
    mem_storage: MemoryStorageProvider,
    redis_client: Redis,
    autopost_on: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen = _fake_tg(monkeypatch, _ok())
    d = scheduling.msk_date(NOW) + timedelta(days=1)
    async with sm() as s, s.begin():
        s.add(AutopostPost(kind="daily_look", status="draft", for_date=d, out_of_turn=True))
    at11 = scheduling.msk_at(d, 11)
    pid = await _approved(sm, mem_storage, at=at11)
    out = await service.send_post(
        sm, redis_client, mem_storage, get_settings(), post_id=pid, now=at11
    )
    assert out == "ok" and len(seen) == 1


# ── стилист (§13): Opus собирает образ и пишет настроение ─────────────────────────────────────


@pytest.fixture
def stylist_on(autopost_on: None, monkeypatch: pytest.MonkeyPatch) -> None:
    s = get_settings()
    monkeypatch.setattr(s, "neuro_api_key", "k")
    monkeypatch.setattr(s, "autopost_stylist_enabled", True)
    monkeypatch.setattr(s, "autopost_stylist_model", "claude-opus-5-5")
    monkeypatch.setattr(s, "autopost_stylist_per_day", 10)


def _fake_stylist(
    monkeypatch: pytest.MonkeyPatch, handler: Callable[[httpx.Request], httpx.Response]
) -> list[httpx.Request]:
    seen: list[httpx.Request] = []

    def _h(req: httpx.Request) -> httpx.Response:
        seen.append(req)
        return handler(req)

    monkeypatch.setattr(
        stylist,
        "client_factory",
        lambda timeout: httpx.AsyncClient(transport=httpx.MockTransport(_h), timeout=timeout),
    )
    return seen


def _stylist_payload(req: httpx.Request) -> dict[str, Any]:
    body = json.loads(req.content)
    return dict(json.loads(body["messages"][0]["content"]))


def _tool_reply(
    items: list[dict[str, Any]],
    mood: str,
    why: str = "Спокойные тона, объём сверху и узкий низ",
    *,
    usage: tuple[int, int] = (3000, 500),
) -> httpx.Response:
    return httpx.Response(
        200,
        json={
            "id": "msg_1",
            "type": "message",
            "role": "assistant",
            "model": "claude-opus-5-5",
            "stop_reason": "tool_use",
            "content": [
                {"type": "thinking", "thinking": "", "signature": "x"},
                {
                    "type": "tool_use",
                    "id": "toolu_1",
                    "name": "compose_look",
                    "input": {"items": items, "mood": mood, "why": why},
                },
            ],
            "usage": {"input_tokens": usage[0], "output_tokens": usage[1]},
        },
    )


def _pick_by_slot(payload: dict[str, Any], slots: list[str]) -> list[dict[str, Any]]:
    """Первая вещь каждого слота из того, что реально ушло модели."""
    out: list[dict[str, Any]] = []
    for slot in slots:
        it = next(i for i in payload["items"] if i["slot"] == slot)
        out.append({"id": it["id"], "slot": slot})
    return out


async def _mood_templates_only(sm: SM) -> None:
    """Оставить активными только шаблоны образа с `{{mood}}` — иначе выбор шаблона случайный."""
    async with sm() as s, s.begin():
        rows = await s.scalars(
            select(AutopostTextTemplate).where(AutopostTextTemplate.kind == "daily_look")
        )
        for t in rows:
            t.is_active = "{{mood}}" in t.body


async def _extra_products(
    sm: SM, storage: MemoryStorageProvider, product_ids: list[int]
) -> dict[str, int]:
    """Юбка в магазине джемпера (дубль магазина) и босоножки (сезон, стаб +14°) — для кривых
    ответов стилиста. Обе попадают в пул, босоножки — не в запрос."""
    async with sm() as s, s.begin():
        top = await s.get(ShopProduct, product_ids[0])
        boots = await s.get(ShopProduct, product_ids[2])
        assert top is not None and boots is not None
        spec = {
            "skirt_same_store": (top.store_id, "BOTTOMS_SKIRTS", "Юбка карандаш"),
            "sandals": (boots.store_id, "FOOTWEAR_SANDALS", "Босоножки на ремешках"),
        }
        out: dict[str, int] = {}
        for key, (store_id, cat, title) in spec.items():
            preview = f"shop/{store_id}/{key}/p.jpg"
            await storage.put(preview, _jpeg(), "image/jpeg")
            p = ShopProduct(
                store_id=store_id,
                external_key=key,
                title=title,
                price=1990,
                pictures=[{"src": f"https://cdn.example/{key}.jpg", "preview_key": preview}],
                out_url="https://ad.example/g/?subid={subid}",
                status=ShopProductStatus.ACTIVE,
                category_key=cat,
            )
            s.add(p)
            await s.flush()
            out[key] = p.id
    return out


def _day(plus: int = 0) -> datetime:
    """Утро образа дня; `plus` дней — следующий образ вне 14-дневного карантина товаров."""
    return scheduling.msk_at(date(2026, 10, 9) + timedelta(days=plus), 7, 9)


async def _generate(
    sm: SM, storage: MemoryStorageProvider, redis: Redis, **kw: Any
) -> AutopostPost:
    kw.setdefault("now", _day())
    post = await service.generate_daily_look(
        sm, _deps(redis, storage), get_settings(), notify=False, **kw
    )
    assert post is not None
    return post


async def _stylist_usage(
    sm: SM,
) -> list[tuple[int | None, int | None, int, int | None, int | None]]:
    async with sm() as s:
        rows = await s.scalars(
            select(FeatureUsage).where(FeatureUsage.feature == "autopost_stylist")
        )
        return [(r.ref_id, r.user_id, r.calls, r.input_tokens, r.output_tokens) for r in rows]


async def test_stylist_picks_look_and_mood(
    sm: SM,
    mem_storage: MemoryStorageProvider,
    redis_client: Redis,
    stylist_on: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Счастливый путь: образ — из ответа модели, фраза настроения — первой строкой подписи
    (шаблон с `{{mood}}` стал годен), строка журнала с токенами, в карточке CRM — бейдж и `why`."""
    await _templates(sm, mem_storage)
    await _mood_templates_only(sm)
    product_ids = await _shop(sm, mem_storage)
    box: dict[str, Any] = {}

    def handler(req: httpx.Request) -> httpx.Response:
        payload = _stylist_payload(req)
        box["payload"] = payload
        return _tool_reply(
            _pick_by_slot(payload, ["TOP", "BOTTOM", "FOOTWEAR"]), "сегодня хочется тепла и уюта"
        )

    seen = _fake_stylist(monkeypatch, handler)
    post = await _generate(sm, mem_storage, redis_client)
    assert post.status == "draft", post.fail_reason
    assert len(seen) == 1
    req = seen[0]
    assert req.url.path == "/v1/messages"
    assert req.headers["x-api-key"] == "k" and req.headers["anthropic-version"] == "2023-06-01"
    body = json.loads(req.content)
    assert body["model"] == "claude-opus-5-5" and body["tools"][0]["strict"] is True
    assert body["tool_choice"]["type"] == "auto"
    payload = box["payload"]
    raw = json.dumps(payload, ensure_ascii=False)
    assert "Магазин" not in raw and "+7999" not in raw  # ни имён магазинов, ни телефонов
    assert sorted(i["id"] for i in payload["items"]) == sorted(product_ids)
    assert payload["rules"]["n"] == 3 and payload["weather"]["feels_like_c"]["Москва"] == 14
    assert {i["store_group"] for i in payload["items"]} == {1, 2, 3}
    assert post.data["stylist"] == {
        "model": "claude-opus-5-5",
        "ok": True,
        "reason": None,
        "why": "Спокойные тона, объём сверху и узкий низ",
    }
    assert post.data["values"]["mood"] == "сегодня хочется тепла и уюта"
    assert post.text.startswith("Сегодня хочется тепла и уюта\n")
    assert placeholders.check_post_text(post.text) == []
    assert await _stylist_usage(sm) == [(post.id, None, 1, 3000, 500)]
    async with sm() as s:
        out = await service.post_out(s, mem_storage, get_settings(), post)
    assert out.look is not None and out.look.stylist is not None
    assert out.look.stylist.ok is True
    assert out.look.stylist.why == "Спокойные тона, объём сверху и узкий низ"
    assert out.data["stylist"]["ok"] is True


async def test_stylist_gets_trends_guide_and_accents_are_filtered(
    sm: SM,
    mem_storage: MemoryStorageProvider,
    redis_client: Redis,
    stylist_on: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """§17.1 (D-181): гайд из CRM — в системном промпте вместе со справочником (длинное тире
    гайда заменено); блок `trends` недели — в payload, в нём только значения, у которых в
    каталоге есть вещи; из `accents` ответа сервер оставляет только то, что есть в тренде И у
    выбранных вещей, и пишет в `data.stylist.accents`."""
    from app.models.fashion import FashionGuide, FashionTrend
    from app.models.shop_product_features import ShopProductFeatures
    from app.services.fashion import service as fashion_service

    monkeypatch.setattr(get_settings(), "fashion_trends_enabled", True)
    await _templates(sm, mem_storage)
    await _mood_templates_only(sm)
    product_ids = await _shop(sm, mem_storage)
    async with sm() as s, s.begin():
        top = await s.get(ShopProduct, product_ids[0])
        assert top is not None
        s.add(
            ShopProductFeatures(
                product_id=top.id,
                store_id=top.store_id,
                source="sonnet",
                color_primary="RED",
                attrs_confidence=0.9,
                fit="OVERSIZE",
                style_tags=["CASUAL"],
                warmth="WARM",
            )
        )
        s.add(FashionGuide(text="Бордовый — главный цвет", is_active=True))
        s.add(
            FashionTrend(
                week=fashion_service.current_week(_day()),
                items=[
                    {
                        "axis": "color",
                        "value": "RED",
                        "z": {"ru": 0.8},
                        "score": 0.8,
                        "categories": [],
                        "catalog": {"TOPS_SWEATERS": 1},
                    },
                    {
                        "axis": "print",
                        "value": "FLORAL",
                        "z": {"ru": 0.9},
                        "score": 0.9,
                        "categories": [],
                        "catalog": {},
                    },
                ],
            )
        )
    box: dict[str, Any] = {}

    def handler(req: httpx.Request) -> httpx.Response:
        box["body"] = json.loads(req.content)
        payload = _stylist_payload(req)
        box["payload"] = payload
        data = _tool_reply(
            _pick_by_slot(payload, ["TOP", "BOTTOM", "FOOTWEAR"]), "бордовый держит весь день"
        ).json()
        data["content"][1]["input"]["accents"] = [
            {"axis": "color", "value": "red"},
            {"axis": "print", "value": "floral"},  # не в тренде (нет в каталоге)
            {"axis": "color", "value": "red"},  # дубль
        ]
        return httpx.Response(200, json=data)

    _fake_stylist(monkeypatch, handler)
    post = await _generate(sm, mem_storage, redis_client)
    assert post.status == "draft", post.fail_reason
    system = box["body"]["system"]
    assert "Справочник стилиста" in system and "Бордовый - главный цвет" in system
    assert placeholders.EM_DASH not in system
    payload = box["payload"]
    assert payload["trends"]["in"] == [{"axis": "color", "value": "red", "weight": 0.8}]
    assert payload["recent_accents"] == []
    top_item = next(i for i in payload["items"] if i["id"] == product_ids[0])
    assert top_item["fit"] == "oversize" and top_item["style_tags"] == ["casual"]
    assert top_item["warmth"] == "warm"
    assert post.data["stylist"]["accents"] == [{"axis": "color", "value": "RED"}]


@pytest.mark.parametrize(
    "case", ["unknown_id", "duplicate_store", "season", "mood_banned_word", "mood_too_long"]
)
async def test_stylist_bad_answer_falls_back_to_rules(
    case: str,
    sm: SM,
    mem_storage: MemoryStorageProvider,
    redis_client: Redis,
    stylist_on: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """§13.3: кривой ответ → образ по правилам, без настроения, шаблон с `{{mood}}` не выбран;
    счёт провайдер выставил — строка журнала есть."""
    await _templates(sm, mem_storage)
    product_ids = await _shop(sm, mem_storage)
    extra = await _extra_products(sm, mem_storage, product_ids)

    def handler(req: httpx.Request) -> httpx.Response:
        payload = _stylist_payload(req)
        assert extra["sandals"] not in {i["id"] for i in payload["items"]}  # сезон — до модели
        items = _pick_by_slot(payload, ["TOP", "BOTTOM", "FOOTWEAR"])
        mood = "Сегодня хочется тепла и уюта"
        if case == "unknown_id":
            items[2] = {"id": 999_999, "slot": "FOOTWEAR"}
        elif case == "duplicate_store":
            items[1] = {"id": extra["skirt_same_store"], "slot": "BOTTOM"}
        elif case == "season":
            items[2] = {"id": extra["sandals"], "slot": "FOOTWEAR"}
        elif case == "mood_banned_word":
            mood = "Сегодня тепло где-то рядом"
        elif case == "mood_too_long":
            mood = "Сегодня хочется тепла уюта пледа какао книги и тишины"
        return _tool_reply(items, mood)

    seen = _fake_stylist(monkeypatch, handler)
    post = await _generate(sm, mem_storage, redis_client)
    assert post.status == "draft", post.fail_reason
    assert len(seen) == 1
    assert post.data["stylist"] == {
        "model": "claude-opus-5-5",
        "ok": False,
        "reason": case,
        "why": None,
    }
    assert post.data["values"]["mood"] is None
    async with sm() as s:
        t = await s.get(AutopostTextTemplate, post.text_template_id)
        assert t is not None and "{{mood}}" not in t.body
        pl = await s.get(PostLook, post.post_look_id)
        assert pl is not None
        ids = {int(m["product_id"]) for m in pl.members}
    assert len(ids) == 3 and 999_999 not in ids and extra["sandals"] not in ids
    assert await _stylist_usage(sm) == [(post.id, None, 1, 3000, 500)]
    async with sm() as s:
        out = await service.post_out(s, mem_storage, get_settings(), post)
    assert out.look is not None and out.look.stylist is not None
    assert out.look.stylist.ok is False and out.look.stylist.why is None


async def test_stylist_timeout_retries_once_then_falls_back(
    sm: SM,
    mem_storage: MemoryStorageProvider,
    redis_client: Redis,
    stylist_on: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await _templates(sm, mem_storage)
    await _shop(sm, mem_storage)

    def handler(req: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("slow", request=req)

    seen = _fake_stylist(monkeypatch, handler)
    post = await _generate(sm, mem_storage, redis_client)
    assert post.status == "draft", post.fail_reason
    assert len(seen) == 2  # один повтор, не больше
    assert post.data["stylist"]["ok"] is False
    assert post.data["stylist"]["reason"] == "transport:ReadTimeout"
    assert post.data["values"]["mood"] is None
    assert await _stylist_usage(sm) == []  # ответа не было — счёта нет
    # Потолок списан ДО запроса и после сбоя не возвращается: таймаут — тоже попытка (tester).
    assert await redis_client.get(ratelimit.autopost_stylist_key()) == "1"


async def test_stylist_retries_5xx_once_and_refusal_is_final(
    sm: SM,
    mem_storage: MemoryStorageProvider,
    redis_client: Redis,
    stylist_on: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await _templates(sm, mem_storage)
    await _shop(sm, mem_storage)
    calls = {"n": 0}

    def flaky(req: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        if calls["n"] == 1:
            return httpx.Response(503, json={"type": "error", "error": {"type": "overloaded"}})
        payload = _stylist_payload(req)
        return _tool_reply(_pick_by_slot(payload, ["TOP", "BOTTOM", "FOOTWEAR"]), "Тепло и уют")

    seen = _fake_stylist(monkeypatch, flaky)
    post = await _generate(sm, mem_storage, redis_client)
    assert post.status == "draft" and len(seen) == 2
    assert post.data["stylist"]["ok"] is True and post.data["values"]["mood"] == "Тепло и уют"

    # Отказ модели — HTTP 200 со stop_reason=refusal: без повтора, по правилам; счёт есть.
    def refusal(_req: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "stop_reason": "refusal",
                "content": [],
                "usage": {"input_tokens": 5, "output_tokens": 1},
            },
        )

    seen2 = _fake_stylist(monkeypatch, refusal)
    post2 = await _generate(sm, mem_storage, redis_client, now=_day(15))
    assert post2.status == "draft" and len(seen2) == 1
    assert post2.data["stylist"]["ok"] is False and post2.data["stylist"]["reason"] == "refusal"
    assert (post2.id, None, 1, 5, 1) in await _stylist_usage(sm)
    assert await redis_client.get(ratelimit.autopost_stylist_key()) == "2"  # отказ — попытка
    # 4xx — сразу по правилам, без повтора.
    seen3 = _fake_stylist(monkeypatch, lambda _r: httpx.Response(400, json={"type": "error"}))
    post3 = await _generate(sm, mem_storage, redis_client, now=_day(30))
    assert post3.status == "draft" and len(seen3) == 1
    assert post3.data["stylist"]["reason"] == "http_400"
    assert len(await _stylist_usage(sm)) == 2  # 4xx счёта не несёт
    assert await redis_client.get(ratelimit.autopost_stylist_key()) == "3"  # но потолок списан


async def test_stylist_no_tool_use_on_max_tokens_falls_back(
    sm: SM,
    mem_storage: MemoryStorageProvider,
    redis_client: Redis,
    stylist_on: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Ответ упёрся в `max_tokens` (размышление съело потолок, инструмента нет): `no_tool_use`,
    образ по правилам без настроения, а счёт провайдер выставил — строка журнала с токенами
    есть, потолок списан."""
    await _templates(sm, mem_storage)
    await _shop(sm, mem_storage)

    def cut(_req: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "stop_reason": "max_tokens",
                "content": [{"type": "text", "text": "Думаю над образом"}],
                "usage": {"input_tokens": 2900, "output_tokens": 3000},
            },
        )

    seen = _fake_stylist(monkeypatch, cut)
    post = await _generate(sm, mem_storage, redis_client)
    assert post.status == "draft", post.fail_reason
    assert len(seen) == 1  # не сеть и не 5xx: повтора нет
    assert json.loads(seen[0].content)["max_tokens"] == get_settings().autopost_stylist_max_tokens
    assert post.data["stylist"] == {
        "model": "claude-opus-5-5",
        "ok": False,
        "reason": "no_tool_use",
        "why": None,
    }
    assert post.data["values"]["mood"] is None
    async with sm() as s:
        t = await s.get(AutopostTextTemplate, post.text_template_id)
        assert t is not None and "{{mood}}" not in t.body
        assert post.post_look_id is not None
    assert await _stylist_usage(sm) == [(post.id, None, 1, 2900, 3000)]
    assert await redis_client.get(ratelimit.autopost_stylist_key()) == "1"


async def test_stylist_exception_in_generator_falls_back(
    sm: SM,
    mem_storage: MemoryStorageProvider,
    redis_client: Redis,
    stylist_on: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Стилист бросил что угодно (M-1): образ дня всё равно собирается по правилам, в `data` —
    `reason: exception`, расхода нет."""
    await _templates(sm, mem_storage)
    await _shop(sm, mem_storage)

    async def _boom(*_a: Any, **_kw: Any) -> stylist.StylistOutcome:
        raise RuntimeError("features table on fire")

    monkeypatch.setattr(service, "_stylist_pick", _boom)
    post = await _generate(sm, mem_storage, redis_client)
    assert post.status == "draft", post.fail_reason
    assert post.data["stylist"] == {
        "model": "claude-opus-5-5",
        "ok": False,
        "reason": "exception",
        "why": None,
    }
    assert post.data["values"]["mood"] is None and post.post_look_id is not None
    assert await _stylist_usage(sm) == []


async def test_stylist_daily_cap_skips_call(
    sm: SM,
    mem_storage: MemoryStorageProvider,
    redis_client: Redis,
    stylist_on: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """§13.5: потолок вызовов в сутки на крон и CRM разом; сверх — по правилам, без запроса."""
    await _templates(sm, mem_storage)
    await _shop(sm, mem_storage)
    monkeypatch.setattr(get_settings(), "autopost_stylist_per_day", 1)

    def handler(req: httpx.Request) -> httpx.Response:
        payload = _stylist_payload(req)
        return _tool_reply(_pick_by_slot(payload, ["TOP", "BOTTOM", "FOOTWEAR"]), "Тепло и уют")

    seen = _fake_stylist(monkeypatch, handler)
    first = await _generate(sm, mem_storage, redis_client)
    assert first.data["stylist"]["ok"] is True and len(seen) == 1
    second = await _generate(sm, mem_storage, redis_client, now=_day(15))
    assert second.status == "draft" and len(seen) == 1  # запроса не было
    assert second.data["stylist"] == {
        "model": "claude-opus-5-5",
        "ok": False,
        "reason": "daily_cap",
        "why": None,
    }
    assert second.data["values"]["mood"] is None
    assert await redis_client.get(ratelimit.autopost_stylist_key()) == "1"
    assert len(await _stylist_usage(sm)) == 1


async def test_stylist_disabled_or_without_key_makes_no_call(
    sm: SM,
    mem_storage: MemoryStorageProvider,
    redis_client: Redis,
    autopost_on: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await _templates(sm, mem_storage)
    await _shop(sm, mem_storage)
    seen = _fake_stylist(monkeypatch, lambda _r: httpx.Response(500))
    # Включён, но ключ пуст (`autopost_on`): запроса нет. Включать надо явно — в тестах стилист
    # выключен автофикстурой `conftest._stylist_off` (tester M-2).
    monkeypatch.setattr(get_settings(), "autopost_stylist_enabled", True)
    post = await _generate(sm, mem_storage, redis_client)
    assert post.status == "draft" and seen == []
    assert post.data["stylist"]["ok"] is False and post.data["stylist"]["reason"] == "no_api_key"
    monkeypatch.setattr(get_settings(), "neuro_api_key", "k")
    monkeypatch.setattr(get_settings(), "autopost_stylist_enabled", False)
    post2 = await _generate(sm, mem_storage, redis_client, now=_day(15))
    assert post2.status == "draft" and seen == []
    assert post2.data["stylist"]["reason"] == "disabled"
    assert await redis_client.get(ratelimit.autopost_stylist_key()) is None
    assert await _stylist_usage(sm) == []


async def test_generate_without_stylist_fixture_is_disabled_by_default(
    sm: SM, mem_storage: MemoryStorageProvider, redis_client: Redis, autopost_on: None
) -> None:
    """Автофикстура `conftest._stylist_off`: тест, который про стилиста ничего не знает, не
    ходит в сеть и не упирается в ключ — просто `disabled` и образ по правилам."""
    await _templates(sm, mem_storage)
    await _shop(sm, mem_storage)
    assert get_settings().autopost_stylist_enabled is False
    post = await _generate(sm, mem_storage, redis_client)
    assert post.status == "draft" and post.data["stylist"]["reason"] == "disabled"


async def test_excluded_connector_filtered_from_pool(
    sm: SM,
    mem_storage: MemoryStorageProvider,
    redis_client: Redis,
    autopost_on: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """§13.6: товары коннекторов из `AUTOPOST_EXCLUDED_CONNECTORS` в образы канала не берутся."""
    assert Settings.model_fields["autopost_excluded_connectors"].default == "admitad_gloria_jeans"
    await _templates(sm, mem_storage)
    product_ids = await _shop(sm, mem_storage)
    key0 = list(CONNECTORS)[0]
    async with sm() as s:
        full, _ = await service._look_pool(s, NOW)
        cut, _ = await service._look_pool(s, NOW, excluded_connectors=frozenset({key0}))
    assert set(full) == set(product_ids)
    assert set(cut) == set(product_ids) - {product_ids[0]}
    # Через настройку: без верха образ на три вещи не собирается — пост `failed`, виден в CRM.
    monkeypatch.setattr(get_settings(), "autopost_excluded_connectors", f" {key0.upper()} ,")
    assert parse_disabled(get_settings().autopost_excluded_connectors) == {key0}
    post = await _generate(sm, mem_storage, redis_client)
    assert post.status == "failed" and post.fail_reason and "не собрался" in post.fail_reason


# ── своя картинка и фото поста (§15) ──────────────────────────────────────────────────────────


def _custom_png() -> bytes:
    """Картинка модератора, проходящая проверки §15.2 (сторона ≥ 300)."""
    return _png((20, 200, 40), (400, 500))


async def _upload(
    api: httpx.AsyncClient,
    h: dict[str, str],
    pid: int,
    version: int,
    raw: bytes,
    *,
    name: str = "a.png",
    mime: str = "image/png",
) -> httpx.Response:
    return await api.post(
        f"/admin/autopost/posts/{pid}/image",
        files={"file": (name, raw, mime)},
        data={"version": str(version)},
        headers=h,
    )


async def test_custom_image_upload_replace_clear_and_conflicts(
    crm: tuple[httpx.AsyncClient, int, list[Any]],
    sm: SM,
    mem_storage: MemoryStorageProvider,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    api, mod, _ = crm
    h = _auth(mod)
    deal_id = await _deal(sm, tag="i1")
    pid = await _draft(sm, mem_storage, deal_id=deal_id)

    r = await _upload(api, h, pid, 1, _custom_png())
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["image_custom"] is True and body["version"] == 2
    key1 = body["image_url"].removeprefix("memory://")
    assert key1.startswith("tgpost/posts/") and key1 != "tgpost/posts/x.jpg"
    assert is_public_key(key1) and mem_storage.store[key1][:2] == b"\xff\xd8"  # стал JPEG
    assert "tgpost/posts/x.jpg" in mem_storage.store  # собранный лежит под своей
    r = await api.get(f"/admin/autopost/posts/{pid}", headers=h)
    assert r.json()["image_url"] == f"memory://{key1}" and r.json()["image_custom"] is True

    # Повтор заменяет прежнюю свою картинку, её файл удаляется.
    r = await _upload(api, h, pid, 2, _jpeg((5, 5, 200)), name="b.jpg", mime="image/jpeg")
    assert r.status_code == 200, r.text
    key2 = r.json()["image_url"].removeprefix("memory://")
    assert key2 != key1 and key2 in mem_storage.store and key1 not in mem_storage.store

    # Чужая версия — 409, файлы не тронуты.
    r = await _upload(api, h, pid, 2, _custom_png())
    assert r.status_code == 409 and r.json()["error"] == "autopost_version_conflict"
    assert key2 in mem_storage.store
    # Не картинка — 422 с причиной, пост не тронут.
    r = await _upload(api, h, pid, 3, b"definitely not a picture")
    assert r.status_code == 422 and r.json()["error"] == "autopost_image_invalid"
    assert "картинка" in r.json()["message"]
    # Больше потолка — 422 `photo_too_large` (потолок опущен, чтобы не гонять 8 МБ).
    cap = get_settings().max_photo_bytes
    monkeypatch.setattr(get_settings(), "max_photo_bytes", 100)
    r = await _upload(api, h, pid, 3, _custom_png())
    assert r.status_code == 422 and r.json()["error"] == "photo_too_large"
    monkeypatch.setattr(get_settings(), "max_photo_bytes", cap)
    assert (await api.get(f"/admin/autopost/posts/{pid}", headers=h)).json()["version"] == 3

    # «Вернуть собранный»: файл своей удалён, собранный на месте, без перерисовки.
    r = await api.post(f"/admin/autopost/posts/{pid}/image/clear", json={"version": 3}, headers=h)
    assert r.status_code == 200, r.text
    assert r.json()["image_custom"] is False and r.json()["version"] == 4
    assert r.json()["image_url"] == "memory://tgpost/posts/x.jpg"
    assert key2 not in mem_storage.store and "tgpost/posts/x.jpg" in mem_storage.store
    # Повторный «Вернуть» без своей картинки ничего не меняет.
    r = await api.post(f"/admin/autopost/posts/{pid}/image/clear", json={"version": 4}, headers=h)
    assert r.status_code == 200 and r.json()["version"] == 4

    # Опубликованный пост своей картинки не принимает и не снимает.
    async with sm() as s, s.begin():
        row = await s.get(AutopostPost, pid)
        assert row is not None
        row.status = "published"
    r = await _upload(api, h, pid, 4, _custom_png())
    assert r.status_code == 409 and r.json()["error"] == "autopost_bad_status"
    r = await api.post(f"/admin/autopost/posts/{pid}/image/clear", json={"version": 4}, headers=h)
    assert r.status_code == 409 and r.json()["error"] == "autopost_bad_status"

    async with sm() as s:
        reasons = list(
            await s.scalars(
                select(AdminAuditLog.reason)
                .where(AdminAuditLog.action == AdminAuditAction.AUTOPOST_POST_IMAGE)
                .order_by(AdminAuditLog.id)
            )
        )
    assert reasons == ["custom", "custom", "restore"]


async def test_custom_image_skips_look_gates(
    crm: tuple[httpx.AsyncClient, int, list[Any]],
    sm: SM,
    mem_storage: MemoryStorageProvider,
) -> None:
    """§15.1: при своей картинке «Опубликовать» не ждёт пэкшотов и раскладки; без неё — как
    раньше, 409."""
    api, mod, _ = crm
    h = _auth(mod)
    pid = await _draft(sm, mem_storage, kind="daily_look")
    await _packshots_ready(sm, pid)
    async with sm() as s, s.begin():
        row = await s.get(AutopostPost, pid)
        assert row is not None
        row.packshots = {}  # пэкшотов нет — гейт §12.1 закрыт
        row.for_date = scheduling.msk_date(NOW) + timedelta(days=1)
    body = (await api.get(f"/admin/autopost/posts/{pid}", headers=h)).json()
    assert body["packshot_ready"] is False and body["layout_ready"] is False
    r = await api.post(f"/admin/autopost/posts/{pid}/approve", json={"version": 1}, headers=h)
    assert r.status_code == 409 and r.json()["error"] == "autopost_packshot_required"

    r = await _upload(api, h, pid, 1, _custom_png())
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["image_custom"] is True
    assert body["packshot_ready"] is True and body["layout_ready"] is True
    r = await api.post(
        f"/admin/autopost/posts/{pid}/approve", json={"version": body["version"]}, headers=h
    )
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "approved"
    # В одобренном снять свою картинку нельзя, пока собранный креатив не прошёл бы
    # «Опубликовать» (tester §15 M-1): иначе крон унёс бы в канал образ из сырых фото.
    version = r.json()["version"]
    r = await api.post(
        f"/admin/autopost/posts/{pid}/image/clear", json={"version": version}, headers=h
    )
    assert r.status_code == 409 and r.json()["error"] == "autopost_packshot_required"
    body = (await api.get(f"/admin/autopost/posts/{pid}", headers=h)).json()
    assert body["status"] == "approved" and body["image_custom"] is True
    # Сняли с публикации — в черновике возврат к собранному открыт, гейты возвращаются.
    r = await api.post(
        f"/admin/autopost/posts/{pid}/unapprove", json={"version": version}, headers=h
    )
    assert r.status_code == 200 and r.json()["status"] == "draft"
    r = await api.post(
        f"/admin/autopost/posts/{pid}/image/clear",
        json={"version": r.json()["version"]},
        headers=h,
    )
    assert r.status_code == 200 and r.json()["status"] == "draft"
    assert r.json()["image_custom"] is False and r.json()["packshot_ready"] is False


async def test_reject_deletes_custom_image_of_deal(
    crm: tuple[httpx.AsyncClient, int, list[Any]],
    sm: SM,
    mem_storage: MemoryStorageProvider,
) -> None:
    """§15.2: у сделки своя картинка живёт как креатив — уходит вместе с отказом."""
    api, mod, _ = crm
    h = _auth(mod)
    deal_id = await _deal(sm, tag="i2")
    pid = await _draft(sm, mem_storage, deal_id=deal_id)
    r = await _upload(api, h, pid, 1, _custom_png())
    assert r.status_code == 200, r.text
    key = r.json()["image_url"].removeprefix("memory://")
    r = await api.post(
        f"/admin/autopost/posts/{pid}/reject", json={"reason": "не то", "version": 2}, headers=h
    )
    assert r.status_code == 200 and r.json()["image_url"] is None
    assert key not in mem_storage.store and "tgpost/posts/x.jpg" not in mem_storage.store
    async with sm() as s:
        row = await s.get(AutopostPost, pid)
        assert row is not None and row.custom_image_key is None and row.image_key is None


async def test_custom_image_goes_to_telegram(
    crm: tuple[httpx.AsyncClient, int, list[Any]],
    sm: SM,
    mem_storage: MemoryStorageProvider,
    redis_client: Redis,
    autopost_on: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """§15.1: в Telegram («Тест» и отправка в канал) уходит своя картинка, а не собранный."""
    api, mod, _ = crm
    h = _auth(mod)
    pid = await _draft(sm, mem_storage)
    r = await _upload(api, h, pid, 1, _custom_png())
    assert r.status_code == 200, r.text
    custom = mem_storage.store[r.json()["image_url"].removeprefix("memory://")]
    built = mem_storage.store["tgpost/posts/x.jpg"]
    assert custom != built
    seen = _fake_tg(monkeypatch, _ok(5))

    r = await api.post(f"/admin/autopost/posts/{pid}/test-send", headers=h)
    assert r.status_code == 200 and r.json() == {"ok": True, "error": None}
    assert len(seen) == 1 and custom in seen[0].content and built not in seen[0].content

    async with sm() as s, s.begin():
        row = await s.get(AutopostPost, pid)
        assert row is not None
        row.status, row.scheduled_for = "approved", NOW - timedelta(minutes=1)
    out = await service.send_post(sm, redis_client, mem_storage, get_settings(), post_id=pid)
    assert out == "ok" and len(seen) == 2
    assert custom in seen[1].content and built not in seen[1].content


async def test_photos_zip_look_and_deal(
    crm: tuple[httpx.AsyncClient, int, list[Any]],
    sm: SM,
    mem_storage: MemoryStorageProvider,
    redis_client: Redis,
    autopost_on: None,
) -> None:
    """§15.6: ZIP с фото вещей в порядке состава и пэкшотами; фото, которого нет, пропускается;
    у сделки — копия фото вещи в любом статусе; пустой состав — 404."""
    api, mod, _ = crm
    h = _auth(mod)
    post = await _look_draft(sm, mem_storage, redis_client)
    async with sm() as s:
        pl = await s.get(PostLook, post.post_look_id)
        assert pl is not None
        ids = [int(m["product_id"]) for m in pl.members]
    assert len(ids) == 3
    # У второй вещи готов пэкшот; у третьей фото не достать (картинок у товара не осталось).
    shot_key = f"tgpost/packshots/{post.id}/{ids[1]}.png"
    await mem_storage.put(shot_key, _png(), "image/png")
    async with sm() as s, s.begin():
        row = await s.get(AutopostPost, post.id)
        assert row is not None
        row.packshots = {str(ids[1]): {"status": "done", "key": shot_key, "attempts": 1}}
        p3 = await s.get(ShopProduct, ids[2])
        assert p3 is not None
        p3.pictures = []
    r = await api.get(f"/admin/autopost/posts/{post.id}/photos.zip", headers=h)
    assert r.status_code == 200, r.text
    assert r.headers["content-type"] == "application/zip"
    assert r.headers["content-disposition"] == f'attachment; filename="post-{post.id}.zip"'
    with zipfile.ZipFile(io.BytesIO(r.content)) as zf:
        assert zf.namelist() == [
            f"1-{ids[0]}.jpg",
            f"2-{ids[1]}.jpg",
            f"2-{ids[1]}-packshot.png",
        ]
        assert zf.read(f"1-{ids[0]}.jpg")[:2] == b"\xff\xd8"
        assert zf.read(f"2-{ids[1]}-packshot.png") == _png()

    deal_id = await _deal(sm, tag="z1")
    pid = await _draft(sm, mem_storage, deal_id=deal_id)
    r = await api.get(f"/admin/autopost/posts/{pid}/photos.zip", headers=h)
    assert r.status_code == 404 and r.json()["error"] == "autopost_photos_missing"
    await _with_src(sm, mem_storage, pid, "rejected")  # любой статус, не только живой
    r = await api.get(f"/admin/autopost/posts/{pid}/photos.zip", headers=h)
    assert r.status_code == 200, r.text
    with zipfile.ZipFile(io.BytesIO(r.content)) as zf:
        assert zf.namelist() == ["1-deal.jpg"] and zf.read("1-deal.jpg") == _jpeg()


# ── §15: перепроверка tester 08.10 (перенесено из scratch-прогона гейта) ────────────────────


async def _set(sm: SM, pid: int, **fields: Any) -> None:
    async with sm() as s, s.begin():
        row = await s.get(AutopostPost, pid)
        assert row is not None
        for k, v in fields.items():
            setattr(row, k, v)


async def test_clear_in_approved_deal_without_built_creative_409(
    crm: tuple[httpx.AsyncClient, int, list[Any]], sm: SM, mem_storage: MemoryStorageProvider
) -> None:
    """Coordinator check 1a: deal, approved, custom on, image_key gone -> 409 autopost_no_image,
    post untouched (still approved, custom still there, file still in storage)."""
    api, mod, _ = crm
    h = _auth(mod)
    pid = await _draft(sm, mem_storage, deal_id=await _deal(sm, tag="qa1"))
    r = await _upload(api, h, pid, 1, _custom_png())
    assert r.status_code == 200, r.text
    key = r.json()["image_url"].removeprefix("memory://")
    r = await api.post(f"/admin/autopost/posts/{pid}/approve", json={"version": 2}, headers=h)
    assert r.status_code == 200 and r.json()["status"] == "approved", r.text
    await _set(sm, pid, image_key=None)
    r = await api.post(f"/admin/autopost/posts/{pid}/image/clear", json={"version": 3}, headers=h)
    assert r.status_code == 409 and r.json()["error"] == "autopost_no_image", r.text
    body = (await api.get(f"/admin/autopost/posts/{pid}", headers=h)).json()
    assert body["status"] == "approved" and body["image_custom"] is True and body["version"] == 3
    assert key in mem_storage.store


async def test_clear_in_draft_without_built_creative_200(
    crm: tuple[httpx.AsyncClient, int, list[Any]], sm: SM, mem_storage: MemoryStorageProvider
) -> None:
    """Coordinator: in draft clear has no conditions even without image_key."""
    api, mod, _ = crm
    h = _auth(mod)
    pid = await _draft(sm, mem_storage, deal_id=await _deal(sm, tag="qa2"))
    r = await _upload(api, h, pid, 1, _custom_png())
    assert r.status_code == 200, r.text
    key = r.json()["image_url"].removeprefix("memory://")
    await _set(sm, pid, image_key=None)
    r = await api.post(f"/admin/autopost/posts/{pid}/image/clear", json={"version": 2}, headers=h)
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "draft" and r.json()["image_custom"] is False
    assert r.json()["image_url"] is None and key not in mem_storage.store


async def test_clear_in_approved_look_with_ready_packshots_stays_approved(
    crm: tuple[httpx.AsyncClient, int, list[Any]], sm: SM, mem_storage: MemoryStorageProvider
) -> None:
    """Coordinator check 1b: look with packshots+layout ready, custom on, approved -> clear 200,
    post stays approved, built creative is back, schedule kept."""
    api, mod, _ = crm
    h = _auth(mod)
    pid = await _draft(sm, mem_storage, kind="daily_look")
    await _packshots_ready(sm, pid)
    await _set(sm, pid, for_date=scheduling.msk_date(NOW) + timedelta(days=1))
    body = (await api.get(f"/admin/autopost/posts/{pid}", headers=h)).json()
    assert body["packshot_ready"] is True and body["layout_ready"] is True
    r = await _upload(api, h, pid, 1, _custom_png())
    assert r.status_code == 200, r.text
    key = r.json()["image_url"].removeprefix("memory://")
    r = await api.post(f"/admin/autopost/posts/{pid}/approve", json={"version": 2}, headers=h)
    assert r.status_code == 200 and r.json()["status"] == "approved", r.text
    scheduled = r.json()["scheduled_for"]
    assert scheduled is not None
    r = await api.post(f"/admin/autopost/posts/{pid}/image/clear", json={"version": 3}, headers=h)
    assert r.status_code == 200, r.text
    b = r.json()
    assert b["status"] == "approved" and b["image_custom"] is False and b["version"] == 4
    assert b["image_url"] == "memory://tgpost/posts/x.jpg"
    assert b["packshot_ready"] is True and b["layout_ready"] is True
    assert b["scheduled_for"] == scheduled
    assert key not in mem_storage.store and "tgpost/posts/x.jpg" in mem_storage.store


async def test_clear_in_approved_look_rendered_but_layout_stale_409(
    crm: tuple[httpx.AsyncClient, int, list[Any]], sm: SM, mem_storage: MemoryStorageProvider
) -> None:
    """Гейт идёт через `_layout_ready`, а не только через пэкшоты: сцена есть, отпечатка раскладки
    нет → 409 `autopost_layout_required` (код тот же, что у «Опубликовать»)."""
    api, mod, _ = crm
    h = _auth(mod)
    pid = await _draft(sm, mem_storage, kind="daily_look")
    await _packshots_ready(sm, pid)
    await _set(sm, pid, for_date=scheduling.msk_date(NOW) + timedelta(days=1))
    r = await _upload(api, h, pid, 1, _custom_png())
    assert r.status_code == 200, r.text
    r = await api.post(f"/admin/autopost/posts/{pid}/approve", json={"version": 2}, headers=h)
    assert r.status_code == 200, r.text
    # Scene exists but no `_rendered_layout` mark -> layout_ready False while packshot_ready True.
    await _set(
        sm,
        pid,
        scene_key=f"tgpost/scenes/{pid}-abc.png",
        layout={
            "auto": False,
            "items": [{"product_id": 1, "dx": 0.2, "dy": 0, "scale": 1, "deg": 0, "z": 0}],
        },
    )
    r = await api.post(f"/admin/autopost/posts/{pid}/image/clear", json={"version": 3}, headers=h)
    assert r.status_code == 409 and r.json()["error"] == "autopost_layout_required", r.text


async def test_photos_zip_skips_non_image_bytes(
    crm: tuple[httpx.AsyncClient, int, list[Any]],
    sm: SM,
    mem_storage: MemoryStorageProvider,
    redis_client: Redis,
    autopost_on: None,
) -> None:
    """Coordinator check 5: junk bytes behind a preview key / deal copy never land in the ZIP."""
    api, mod, _ = crm
    h = _auth(mod)
    post = await _look_draft(sm, mem_storage, redis_client)
    async with sm() as s:
        pl = await s.get(PostLook, post.post_look_id)
        assert pl is not None
        ids = [int(m["product_id"]) for m in pl.members]
        prods = {
            p.id: p
            for p in await s.scalars(
                __import__("sqlalchemy").select(ShopProduct).where(ShopProduct.id.in_(ids))
            )
        }
    # Product 1: preview bytes are an HTML error page; product 2: packshot only, preview junk too.
    for pid in ids[:2]:
        entry = service._preview_entry(prods[pid])
        assert entry is not None
        await mem_storage.put(str(entry["preview_key"]), b"<html>503 from CDN</html>", "text/html")
    shot_key = f"tgpost/packshots/{post.id}/{ids[1]}.png"
    await mem_storage.put(shot_key, _png(), "image/png")
    await _set(
        sm, post.id, packshots={str(ids[1]): {"status": "done", "key": shot_key, "attempts": 1}}
    )
    r = await api.get(f"/admin/autopost/posts/{post.id}/photos.zip", headers=h)
    assert r.status_code == 200, r.text
    with zipfile.ZipFile(io.BytesIO(r.content)) as zf:
        assert zf.namelist() == [f"2-{ids[1]}-packshot.png", f"3-{ids[2]}.jpg"]
    # Deal: junk at the copy -> nothing to pack -> 404.
    pid = await _draft(sm, mem_storage, deal_id=await _deal(sm, tag="qa3"))
    await _with_src(sm, mem_storage, pid, "draft")
    await mem_storage.put("autopost-src/deals/c.jpg", b"GIF89a-not-allowed", "image/gif")
    r = await api.get(f"/admin/autopost/posts/{pid}/photos.zip", headers=h)
    assert r.status_code == 404 and r.json()["error"] == "autopost_photos_missing", r.text


def test_image_ext_by_magic() -> None:
    assert service._image_ext(b"\xff\xd8\xff\xe0" + b"\x00" * 8) == "jpg"
    assert service._image_ext(b"\x89PNG\r\n\x1a\n" + b"\x00" * 8) == "png"
    assert service._image_ext(b"RIFF\x00\x00\x00\x00WEBPVP8 ") == "webp"
    assert service._image_ext(b"\xff\xd8\x00") is None  # truncated SOI without marker
    assert service._image_ext(b"GIF89a") is None
    assert service._image_ext(b"") is None


def test_photo_url_filters_non_http() -> None:
    class _P:
        pictures = [
            {"src": "javascript:alert(1)"},
            {"src": "data:text/html;base64,PHNjcmlwdD4="},
            {"src": "//cdn.example/x.jpg"},
            {"src": "HTTPS://cdn.example/ok.jpg"},
        ]

    class _S:
        def url(self, k: str) -> str:
            return "memory://" + k

    assert service._photo_url(_S(), _P()) == "HTTPS://cdn.example/ok.jpg"  # type: ignore[arg-type]
    _P.pictures = [{"src": "ftp://x/y.jpg"}, "mailto:a@b"]
    assert service._photo_url(_S(), _P()) is None  # type: ignore[arg-type]


# ── §16: картинка образа дня через GPT ───────────────────────────────────────────────────────


@pytest.fixture
def gpt_on(autopost_on: None, monkeypatch: pytest.MonkeyPatch) -> None:
    s = get_settings()
    monkeypatch.setattr(s, "autopost_gpt_image_enabled", True)
    monkeypatch.setattr(s, "openai_api_key", "k")
    monkeypatch.setattr(s, "autopost_gpt_image_quality", "high")
    monkeypatch.setattr(s, "autopost_gpt_images_per_day", 5)
    monkeypatch.setattr(s, "autopost_gpt_image_auto", False)
    monkeypatch.setattr(gpt_image, "sleep", _no_sleep)


@pytest_asyncio.fixture
async def gpt_crm(
    crm: tuple[httpx.AsyncClient, int, list[Any]],
) -> AsyncIterator[tuple[httpx.AsyncClient, int, list[tuple[int, str]]]]:
    api, mod, _ = crm
    jobs: list[tuple[int, str]] = []

    async def _enqueue(post_id: int, token: str) -> None:
        jobs.append((post_id, token))

    app.dependency_overrides[get_autopost_gpt_image_enqueuer] = lambda: _enqueue
    yield api, mod, jobs


def _poster() -> bytes:
    """Ответ модели как он есть: PNG-портрет 1024×1536 на пудровом фоне пака."""
    return _png((244, 235, 239), (1024, 1536))


_GPT_USAGE = gpt_image.Usage(12000, 6240, 11000, 1000)


class _FakeGpt:
    """Подделка `gpt_image.generate`: запоминает промпт и картинки запроса, отдаёт постер (или
    мусор / исключение). `hook` — что случается «пока рисует» (гонка с действием в CRM)."""

    def __init__(
        self,
        *,
        exc: Exception | None = None,
        png: bytes | None = None,
        usage: gpt_image.Usage | None = _GPT_USAGE,
        hook: Callable[[], Awaitable[None]] | None = None,
    ) -> None:
        self.exc, self.png, self.usage, self.hook = exc, png or _poster(), usage, hook
        self.calls: list[tuple[str, list[tuple[str, bytes, str]]]] = []

    async def __call__(self, _s: Settings, *, prompt: str, images: Any) -> gpt_image.Generated:
        self.calls.append((prompt, list(images)))
        if self.hook is not None:
            await self.hook()
        if self.exc is not None:
            raise self.exc
        return gpt_image.Generated(png=self.png, usage=self.usage)


async def _run_gpt(
    sm: SM, storage: MemoryStorageProvider, redis: Redis, jobs: list[tuple[int, str]]
) -> list[str]:
    out = [
        await gpt_image.run(
            sm, get_settings(), redis, post_id=pid, token=tok, deps=_deps(redis, storage)
        )
        for pid, tok in jobs
    ]
    jobs.clear()
    return out


async def _gpt_usage(sm: SM) -> list[tuple[int | None, int | None, int | None, int | None]]:
    async with sm() as s:
        rows = await s.scalars(
            select(FeatureUsage)
            .where(FeatureUsage.feature == "autopost_gpt_image")
            .order_by(FeatureUsage.id)
        )
        return [(r.ref_id, r.user_id, r.input_tokens, r.output_tokens) for r in rows]


async def _gpt_row(sm: SM, post_id: int) -> AutopostPost:
    async with sm() as s:
        row = await s.get(AutopostPost, post_id)
        assert row is not None
        return row


async def test_gpt_image_button_gates(
    gpt_crm: tuple[httpx.AsyncClient, int, list[tuple[int, str]]],
    sm: SM,
    mem_storage: MemoryStorageProvider,
    redis_client: Redis,
    gpt_on: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """§16.6: 409 `unavailable` с причиной (выключено, чужое качество), только образ дня, 409
    `busy` при `pending`, 429 `autopost_quota` сверх потолка дня; 4xx провайдера — `failed` без
    строки расхода и без возврата квоты (запрос был)."""
    api, mod, jobs = gpt_crm
    h = _auth(mod)
    s = get_settings()
    post = await _look_draft(sm, mem_storage, redis_client)
    url = f"/admin/autopost/posts/{post.id}/gpt-image"

    monkeypatch.setattr(s, "autopost_gpt_image_enabled", False)
    r = await api.post(url, json={"version": 1}, headers=h)
    assert r.status_code == 409 and r.json()["error"] == "autopost_gpt_image_unavailable"
    assert "AUTOPOST_GPT_IMAGE_ENABLED" in r.json()["message"]
    body = (await api.get(f"/admin/autopost/posts/{post.id}", headers=h)).json()
    assert body["gpt_image"] is None and body["gpt_image_reason"] and body["version"] == 1
    monkeypatch.setattr(s, "autopost_gpt_image_enabled", True)
    monkeypatch.setattr(s, "autopost_gpt_image_quality", "ultra")
    r = await api.post(url, json={"version": 1}, headers=h)
    assert r.status_code == 409 and r.json()["error"] == "autopost_gpt_image_unavailable"
    assert "качество" in r.json()["message"]
    monkeypatch.setattr(s, "autopost_gpt_image_quality", "high")
    # Сделка — не образ дня; в карточке кнопка закрыта причиной.
    deal_post = await _draft(sm, mem_storage, deal_id=await _deal(sm, tag="g1"))
    r = await api.post(
        f"/admin/autopost/posts/{deal_post}/gpt-image", json={"version": 1}, headers=h
    )
    assert r.status_code == 409 and r.json()["error"] == "autopost_gpt_image_unsupported"
    body = (await api.get(f"/admin/autopost/posts/{deal_post}", headers=h)).json()
    assert body["gpt_image"] is None and body["gpt_image_reason"]
    # Чужая версия — 409 раньше всего остального.
    r = await api.post(url, json={"version": 9}, headers=h)
    assert r.status_code == 409 and r.json()["error"] == "autopost_version_conflict"
    assert jobs == [] and await redis_client.get(ratelimit.autopost_gpt_image_key()) is None

    # Запуск: `pending` с меткой, задача в медиа-очереди, аудит `gpt`, квота списана.
    monkeypatch.setattr(s, "autopost_gpt_images_per_day", 1)
    r = await api.post(url, json={"version": 1}, headers=h)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["gpt_image"]["status"] == "pending" and body["gpt_image"]["error"] is None
    assert body["gpt_image"]["started_at"] and body["gpt_image_reason"] is None
    assert body["image_custom"] is False and body["version"] == 2
    assert len(jobs) == 1 and jobs[0][0] == post.id and len(jobs[0][1]) == 32
    assert await redis_client.get(ratelimit.autopost_gpt_image_key()) == "1"
    r = await api.post(url, json={"version": 2}, headers=h)
    assert r.status_code == 409 and r.json()["error"] == "autopost_gpt_image_busy"

    monkeypatch.setattr(gpt_image, "generate", _FakeGpt(exc=gpt_image.GptImageError("http_400")))
    assert await _run_gpt(sm, mem_storage, redis_client, jobs) == ["failed"]
    body = (await api.get(f"/admin/autopost/posts/{post.id}", headers=h)).json()
    assert body["gpt_image"]["status"] == "failed" and body["gpt_image"]["error"] == "http_400"
    assert body["image_custom"] is False and await _gpt_usage(sm) == []
    assert body["image_url"] == f"memory://{post.image_key}"  # креатив шаблона на месте
    r = await api.post(url, json={"version": body["version"]}, headers=h)
    assert r.status_code == 429 and r.json()["error"] == "autopost_quota"
    assert "картинок GPT" in r.json()["message"]
    async with sm() as s_:
        reasons = list(
            await s_.scalars(
                select(AdminAuditLog.reason).where(
                    AdminAuditLog.action == AdminAuditAction.AUTOPOST_POST_IMAGE
                )
            )
        )
    assert reasons == ["gpt"]


async def test_gpt_image_enqueue_failure_refunds_quota(
    crm: tuple[httpx.AsyncClient, int, list[Any]],
    sm: SM,
    mem_storage: MemoryStorageProvider,
    redis_client: Redis,
    gpt_on: None,
) -> None:
    api, mod, _ = crm

    async def _broken(post_id: int, token: str) -> None:
        raise ConnectionError("queue down")

    app.dependency_overrides[get_autopost_gpt_image_enqueuer] = lambda: _broken
    post = await _look_draft(sm, mem_storage, redis_client)
    r = await api.post(
        f"/admin/autopost/posts/{post.id}/gpt-image", json={"version": 1}, headers=_auth(mod)
    )
    assert r.status_code == 200, r.text
    st = r.json()["gpt_image"]
    assert st["status"] == "failed" and "очередь" in st["error"]
    assert await redis_client.get(ratelimit.autopost_gpt_image_key()) == "0"


async def test_gpt_image_job_applies_result_and_bills(
    gpt_crm: tuple[httpx.AsyncClient, int, list[tuple[int, str]]],
    sm: SM,
    mem_storage: MemoryStorageProvider,
    redis_client: Redis,
    gpt_on: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Счастливый путь: в запрос идут референс и ТОЛЬКО магазинные кадры (готовый пэкшот — нет,
    владелец 08.10); результат — своя картинка поста (`image_custom`), `done`, строка расхода
    с токенами. Повтор заменяет прежнюю; своя картинка руками и «Вернуть собранный» снимают
    состояние GPT; поздний результат по чужой метке выброшен, файла нет."""
    api, mod, jobs = gpt_crm
    h = _auth(mod)
    post = await _look_draft(sm, mem_storage, redis_client)
    url = f"/admin/autopost/posts/{post.id}/gpt-image"
    async with sm() as s_:
        pl = await s_.get(PostLook, post.post_look_id)
        assert pl is not None
        ids = [int(m["product_id"]) for m in pl.members]
        previews = []
        for pid in ids:
            prod = await s_.get(ShopProduct, pid)
            assert prod is not None
            previews.append(mem_storage.store[prod.pictures[0]["preview_key"]])
    shot_key = f"tgpost/packshots/{post.id}/{ids[0]}.png"
    shot = _png((1, 2, 3))
    await mem_storage.put(shot_key, shot, "image/png")
    async with sm() as s_, s_.begin():
        row = await s_.get(AutopostPost, post.id)
        assert row is not None
        row.packshots = {str(ids[0]): {"status": "done", "key": shot_key, "attempts": 1}}

    r = await api.post(url, json={"version": 1}, headers=h)
    assert r.status_code == 200, r.text
    fake = _FakeGpt()
    monkeypatch.setattr(gpt_image, "generate", fake)
    assert await _run_gpt(sm, mem_storage, redis_client, jobs) == ["done"]
    prompt, images = fake.calls[0]
    assert [n for n, _b, _m in images] == [
        "style_reference.png",
        "item_1.jpg",
        "item_2.jpg",
        "item_3.jpg",
    ]
    assert images[0][1] == gpt_image.reference_png() and images[0][2] == "image/png"
    assert [b for _n, b, _m in images[1:]] == previews  # магазинные кадры в порядке состава
    assert all(m == "image/jpeg" for _n, _b, m in images[1:])
    assert shot not in [b for _n, b, _m in images]
    assert "SYSTEM INSTRUCTIONS" in prompt and '"title"' in prompt and '"day_label"' in prompt
    assert "Магазин" not in prompt and "2990" not in prompt

    body = (await api.get(f"/admin/autopost/posts/{post.id}", headers=h)).json()
    assert body["image_custom"] is True and body["gpt_image"]["status"] == "done"
    assert body["gpt_image"]["error"] is None and body["gpt_image_reason"] is None
    key1 = body["image_url"].removeprefix("memory://")
    assert key1.startswith("tgpost/posts/") and key1 != post.image_key and is_public_key(key1)
    assert mem_storage.store[key1][:2] == b"\xff\xd8"  # PNG модели стал JPEG для канала
    with Image.open(io.BytesIO(mem_storage.store[key1])) as im:
        assert im.size == (1024, 1280)  # 4:5 на всю ширину пузыря Telegram
    assert post.image_key in mem_storage.store  # собранный креатив лежит под низом
    assert body["packshot_ready"] is True and body["layout_ready"] is True
    assert await _gpt_usage(sm) == [(post.id, None, 12000, 6240)]

    # Повтор при `done` — новая картинка, прежняя удалена, ещё одна строка расхода.
    r = await api.post(url, json={"version": body["version"]}, headers=h)
    assert r.status_code == 200 and r.json()["gpt_image"]["status"] == "pending"
    assert await _run_gpt(sm, mem_storage, redis_client, jobs) == ["done"]
    body = (await api.get(f"/admin/autopost/posts/{post.id}", headers=h)).json()
    key2 = body["image_url"].removeprefix("memory://")
    assert key2 != key1 and key2 in mem_storage.store and key1 not in mem_storage.store
    assert len(await _gpt_usage(sm)) == 2

    # Своя картинка руками снимает состояние GPT целиком.
    r = await _upload(api, h, post.id, body["version"], _custom_png())
    assert r.status_code == 200, r.text
    assert r.json()["gpt_image"] is None and r.json()["image_custom"] is True
    assert key2 not in mem_storage.store

    # Запуск, затем «Вернуть собранный»: поздний результат выброшен по метке, запроса нет.
    r = await api.post(url, json={"version": r.json()["version"]}, headers=h)
    assert r.status_code == 200 and r.json()["gpt_image"]["status"] == "pending"
    r = await api.post(
        f"/admin/autopost/posts/{post.id}/image/clear",
        json={"version": r.json()["version"]},
        headers=h,
    )
    assert r.status_code == 200, r.text
    assert r.json()["gpt_image"] is None and r.json()["image_custom"] is False
    n_files, n_calls = len(mem_storage.store), len(fake.calls)
    assert await _run_gpt(sm, mem_storage, redis_client, jobs) == ["discarded"]
    assert len(mem_storage.store) == n_files and len(fake.calls) == n_calls
    assert len(await _gpt_usage(sm)) == 2

    # Метка сменилась, пока модель рисовала (своя картинка руками): результат выброшен, файла
    # нет, но ответ оплачен — строка расхода есть.
    r = await api.post(url, json={"version": r.json()["version"]}, headers=h)
    assert r.status_code == 200, r.text
    pending_version = r.json()["version"]

    async def _upload_meanwhile() -> None:
        async with sm() as s_:
            await service.set_custom_image(
                s_,
                mem_storage,
                post_id=post.id,
                version=pending_version,
                raw=_custom_png(),
                actor_id=mod,
                actor_ip=None,
            )

    monkeypatch.setattr(gpt_image, "generate", _FakeGpt(hook=_upload_meanwhile))
    n_files = len(mem_storage.store)
    assert await _run_gpt(sm, mem_storage, redis_client, jobs) == ["discarded"]
    assert len(mem_storage.store) == n_files + 1  # только своя картинка, без результата GPT
    body = (await api.get(f"/admin/autopost/posts/{post.id}", headers=h)).json()
    assert body["gpt_image"] is None and body["image_custom"] is True
    assert len(await _gpt_usage(sm)) == 3


async def test_gpt_image_failed_paths(
    gpt_crm: tuple[httpx.AsyncClient, int, list[tuple[int, str]]],
    sm: SM,
    mem_storage: MemoryStorageProvider,
    redis_client: Redis,
    gpt_on: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Картинка модели не прошла проверку §15.2 — `failed`, но ответ оплачен (строка есть);
    исключение без кода — `failed` без строки; ответ без `usage` — строка без токенов; нет фото
    вещей — отказ ДО запроса: `failed`, квота возвращена."""
    api, mod, jobs = gpt_crm
    h = _auth(mod)
    post = await _look_draft(sm, mem_storage, redis_client)
    url = f"/admin/autopost/posts/{post.id}/gpt-image"
    key = ratelimit.autopost_gpt_image_key()

    r = await api.post(url, json={"version": 1}, headers=h)
    assert r.status_code == 200, r.text
    monkeypatch.setattr(
        gpt_image,
        "generate",
        _FakeGpt(png=b"definitely not a picture", usage=gpt_image.Usage(100, 10)),
    )
    assert await _run_gpt(sm, mem_storage, redis_client, jobs) == ["failed"]
    body = (await api.get(f"/admin/autopost/posts/{post.id}", headers=h)).json()
    assert body["gpt_image"]["status"] == "failed"
    assert "не прошла проверку" in body["gpt_image"]["error"] and body["image_custom"] is False
    assert await _gpt_usage(sm) == [(post.id, None, 100, 10)]

    r = await api.post(url, json={"version": body["version"]}, headers=h)
    assert r.status_code == 200, r.text
    monkeypatch.setattr(gpt_image, "generate", _FakeGpt(exc=RuntimeError("boom")))
    assert await _run_gpt(sm, mem_storage, redis_client, jobs) == ["failed"]
    body = (await api.get(f"/admin/autopost/posts/{post.id}", headers=h)).json()
    assert body["gpt_image"]["error"] == "exception:RuntimeError"
    assert len(await _gpt_usage(sm)) == 1

    r = await api.post(url, json={"version": body["version"]}, headers=h)
    assert r.status_code == 200, r.text
    monkeypatch.setattr(gpt_image, "generate", _FakeGpt(usage=None))
    assert await _run_gpt(sm, mem_storage, redis_client, jobs) == ["done"]
    assert (await _gpt_usage(sm))[-1] == (post.id, None, None, None)
    body = (await api.get(f"/admin/autopost/posts/{post.id}", headers=h)).json()
    assert body["image_custom"] is True and body["gpt_image"]["status"] == "done"
    # Применена — бейдж «картинка GPT»; метка запуска модератору не отдаётся (security L-2).
    assert body["gpt_image"]["applied"] is True
    assert "token" not in body["data"]["gpt_image"]

    # Без фото одной из вещей не рисуем (tester L-2): заголовок назвал бы вещь, которой модель не
    # видела. Отказ до запроса: квота возвращена, прежняя картинка GPT и её бейдж на месте.
    used = int(await redis_client.get(key) or 0)
    r = await api.post(url, json={"version": body["version"]}, headers=h)
    assert r.status_code == 200, r.text
    assert r.json()["gpt_image"]["status"] == "pending" and r.json()["gpt_image"]["applied"] is True
    async with sm() as s_, s_.begin():
        pl = await s_.get(PostLook, post.post_look_id)
        assert pl is not None
        prod = await s_.get(ShopProduct, int(pl.members[0]["product_id"]))
        assert prod is not None
        prod.pictures = []
    fake = _FakeGpt()
    monkeypatch.setattr(gpt_image, "generate", fake)
    assert await _run_gpt(sm, mem_storage, redis_client, jobs) == ["failed"]
    body = (await api.get(f"/admin/autopost/posts/{post.id}", headers=h)).json()
    assert body["gpt_image"]["error"] == "нет фото у 1 из вещей" and fake.calls == []
    assert int(await redis_client.get(key) or 0) == used
    assert body["image_custom"] is True and body["gpt_image"]["applied"] is True

    used = int(await redis_client.get(key) or 0)
    r = await api.post(url, json={"version": body["version"]}, headers=h)
    assert r.status_code == 200, r.text
    assert int(await redis_client.get(key) or 0) == used + 1
    async with sm() as s_, s_.begin():
        pl = await s_.get(PostLook, post.post_look_id)
        assert pl is not None
        for m in pl.members:
            prod = await s_.get(ShopProduct, int(m["product_id"]))
            assert prod is not None
            prod.pictures = []
    fake = _FakeGpt()
    monkeypatch.setattr(gpt_image, "generate", fake)
    assert await _run_gpt(sm, mem_storage, redis_client, jobs) == ["failed"]
    body = (await api.get(f"/admin/autopost/posts/{post.id}", headers=h)).json()
    assert body["gpt_image"]["error"] == "нет фото вещей" and fake.calls == []
    assert int(await redis_client.get(key) or 0) == used
    assert body["image_custom"] is True  # прежняя картинка GPT на месте


async def test_gpt_image_stale_pending_reads_failed(
    gpt_crm: tuple[httpx.AsyncClient, int, list[tuple[int, str]]],
    sm: SM,
    mem_storage: MemoryStorageProvider,
    redis_client: Redis,
    gpt_on: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """`pending` старше 15 минут читается как `failed` («не дождались»), в базу не пишется;
    кнопка не заперта, а задача с прежней меткой ничего не делает и не платит."""
    api, mod, jobs = gpt_crm
    h = _auth(mod)
    post = await _look_draft(sm, mem_storage, redis_client)
    old = (NOW - timedelta(minutes=20)).isoformat()
    async with sm() as s_, s_.begin():
        row = await s_.get(AutopostPost, post.id)
        assert row is not None
        row.data = {
            **row.data,
            "gpt_image": {"status": "pending", "error": None, "started_at": old, "token": "old"},
        }
    body = (await api.get(f"/admin/autopost/posts/{post.id}", headers=h)).json()
    assert body["gpt_image"]["status"] == "failed"
    assert body["gpt_image"]["error"] == gpt_image_state.STALE_ERROR
    assert (await _gpt_row(sm, post.id)).data["gpt_image"]["status"] == "pending"

    r = await api.post(f"/admin/autopost/posts/{post.id}/gpt-image", json={"version": 1}, headers=h)
    assert r.status_code == 200, r.text
    assert r.json()["gpt_image"]["status"] == "pending" and jobs[0][1] != "old"
    fake = _FakeGpt()
    monkeypatch.setattr(gpt_image, "generate", fake)
    stale = await gpt_image.run(
        sm,
        get_settings(),
        redis_client,
        post_id=post.id,
        token="old",
        deps=_deps(redis_client, mem_storage),
    )
    assert stale == "discarded" and fake.calls == [] and await _gpt_usage(sm) == []
    assert await _run_gpt(sm, mem_storage, redis_client, jobs) == ["done"]


async def test_gpt_image_cron_auto_start(
    sm: SM,
    mem_storage: MemoryStorageProvider,
    redis_client: Redis,
    gpt_on: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """§16.6: крон образа дня ставит картинку только при `ENABLED` и `AUTO`; потолок дня и
    недоступная очередь — пропуск с warning, черновик живёт; без аудита (модератора нет).
    Крон воркера зовёт автозапуск только для черновика образа дня."""
    s = get_settings()
    post = await _look_draft(sm, mem_storage, redis_client)
    key = ratelimit.autopost_gpt_image_key()
    jobs: list[tuple[int, str]] = []

    async def _enqueue(post_id: int, token: str) -> None:
        jobs.append((post_id, token))

    assert await gpt_image.auto_start(sm, s, redis_client, post_id=post.id, enqueue=_enqueue) is (
        False
    )
    assert jobs == [] and "gpt_image" not in (await _gpt_row(sm, post.id)).data

    monkeypatch.setattr(s, "autopost_gpt_image_auto", True)
    assert await gpt_image.auto_start(sm, s, redis_client, post_id=post.id, enqueue=_enqueue) is (
        True
    )
    assert len(jobs) == 1 and jobs[0][0] == post.id
    row = await _gpt_row(sm, post.id)
    assert row.data["gpt_image"]["status"] == "pending" and row.version == 2
    assert row.status == "draft" and await redis_client.get(key) == "1"
    async with sm() as s_:
        assert list(await s_.scalars(select(AdminAuditLog.id))) == []

    # Потолок дня — пропуск, состояние не тронуто (`pending` занято — тоже пропуск, 409 busy).
    assert await gpt_image.auto_start(sm, s, redis_client, post_id=post.id, enqueue=_enqueue) is (
        False
    )
    async with sm() as s_, s_.begin():
        row = await s_.get(AutopostPost, post.id)
        assert row is not None
        row.data = {**row.data, "gpt_image": {**row.data["gpt_image"], "status": "failed"}}
    monkeypatch.setattr(s, "autopost_gpt_images_per_day", 1)
    assert await gpt_image.auto_start(sm, s, redis_client, post_id=post.id, enqueue=_enqueue) is (
        False
    )
    assert len(jobs) == 1 and (await _gpt_row(sm, post.id)).data["gpt_image"]["status"] == "failed"
    assert await redis_client.get(key) == "1"
    # `ENABLED` важнее `AUTO`.
    monkeypatch.setattr(s, "autopost_gpt_images_per_day", 5)
    monkeypatch.setattr(s, "autopost_gpt_image_enabled", False)
    assert await gpt_image.auto_start(sm, s, redis_client, post_id=post.id, enqueue=_enqueue) is (
        False
    )
    assert len(jobs) == 1
    monkeypatch.setattr(s, "autopost_gpt_image_enabled", True)

    # Очередь недоступна — `failed`, квота возвращена, крон не падает.
    async def _broken(post_id: int, token: str) -> None:
        raise ConnectionError("queue down")

    assert await gpt_image.auto_start(sm, s, redis_client, post_id=post.id, enqueue=_broken) is (
        False
    )
    row = await _gpt_row(sm, post.id)
    assert (
        row.data["gpt_image"]["status"] == "failed" and "очередь" in row.data["gpt_image"]["error"]
    )
    assert row.status == "draft" and await redis_client.get(key) == "1"

    # Крон воркера: автозапуск только для черновика образа дня (не `failed`, не «уже есть»).
    from app.workers import autopost as w

    calls: list[int] = []

    async def _auto(_sm: Any, _s: Any, _r: Any, *, post_id: int, enqueue: Any) -> bool:
        calls.append(post_id)
        return True

    monkeypatch.setattr(w.gpt_image, "auto_start", _auto)

    class _P:
        def __init__(self, pid: int, status: str) -> None:
            self.id, self.status = pid, status

    outcomes: list[Any] = [_P(7, "draft"), _P(8, "failed"), None]

    async def _gen(*_a: Any, **_k: Any) -> Any:
        return outcomes.pop(0)

    monkeypatch.setattr(w.service, "generate_daily_look", _gen)
    ctx: dict[Any, Any] = {"storage": mem_storage}
    assert await w.autopost_generate_daily(ctx) == "draft" and calls == [7]
    assert await w.autopost_generate_daily(ctx) == "failed" and calls == [7]
    assert await w.autopost_generate_daily(ctx) == "exists" and calls == [7]


async def test_gpt_image_notes_from_stylist(
    gpt_crm: tuple[httpx.AsyncClient, int, list[tuple[int, str]]],
    sm: SM,
    mem_storage: MemoryStorageProvider,
    redis_client: Redis,
    gpt_on: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """§16 (владелец 08.10): подписи к вещам пишет наш стилист — уходят в payload готовыми
    строками, сохраняются в `data.stylist.notes` и при перерисовке второй раз не оплачиваются;
    за ответ стилиста — строка расхода. Стилист недоступен — `annotations: auto`."""
    api, mod, jobs = gpt_crm
    h = _auth(mod)
    post = await _look_draft(sm, mem_storage, redis_client)
    url = f"/admin/autopost/posts/{post.id}/gpt-image"
    calls: list[dict[str, Any]] = []
    phrases = ["Фактура и уют", "Широкий силуэт", "Светлая обувь освежает", "Тёплый слой сверху"]

    async def fake_notes(_redis: Redis, _s: Settings, **kw: Any) -> stylist.NotesOutcome:
        calls.append(kw)
        notes = {int(it["id"]): phrases[i] for i, it in enumerate(kw["items"])}
        return stylist.NotesOutcome(True, notes=notes, usage=stylist.Usage(80, 30))

    monkeypatch.setattr(stylist, "write_notes", fake_notes)
    fake = _FakeGpt()
    monkeypatch.setattr(gpt_image, "generate", fake)
    r = await api.post(url, json={"version": 1}, headers=h)
    assert r.status_code == 200, r.text
    assert await _run_gpt(sm, mem_storage, redis_client, jobs) == ["done"]
    prompt = fake.calls[0][0]
    assert '"annotations": [' in prompt and '"text": "Фактура и уют"' in prompt
    assert '"annotations": "auto"' not in prompt
    for it in calls[0]["items"]:
        assert set(it) == {
            "id",
            "category",
            "title",
            "color",
            "materials",
            "print",
            "silhouette",
            "length",
        }
    row = await _gpt_row(sm, post.id)
    expected = {str(int(it["id"])): phrases[i] for i, it in enumerate(calls[0]["items"])}
    assert row.data["stylist"]["notes"] == expected
    async with sm() as s_:
        rows = await s_.scalars(
            select(FeatureUsage).where(FeatureUsage.feature == stylist.USAGE_FEATURE)
        )
        assert [(x.ref_id, x.input_tokens, x.output_tokens) for x in rows] == [(post.id, 80, 30)]

    # Перерисовка берёт подписи из поста: стилиста не зовём, строки расхода не прибавляется.
    body = (await api.get(f"/admin/autopost/posts/{post.id}", headers=h)).json()
    r = await api.post(url, json={"version": body["version"]}, headers=h)
    assert r.status_code == 200, r.text
    assert await _run_gpt(sm, mem_storage, redis_client, jobs) == ["done"]
    assert len(calls) == 1 and '"text": "Фактура и уют"' in fake.calls[1][0]

    # Стилист недоступен (и подписей в посте нет) — модель сочиняет сама, строки расхода нет.
    async with sm() as s_, s_.begin():
        p = await s_.get(AutopostPost, post.id)
        assert p is not None
        data = dict(p.data or {})
        data["stylist"] = {k: v for k, v in dict(data.get("stylist") or {}).items() if k != "notes"}
        p.data = data

    async def no_notes(_redis: Redis, _s: Settings, **_kw: Any) -> stylist.NotesOutcome:
        return stylist.NotesOutcome(False, "disabled")

    monkeypatch.setattr(stylist, "write_notes", no_notes)
    body = (await api.get(f"/admin/autopost/posts/{post.id}", headers=h)).json()
    r = await api.post(url, json={"version": body["version"]}, headers=h)
    assert r.status_code == 200, r.text
    assert await _run_gpt(sm, mem_storage, redis_client, jobs) == ["done"]
    assert '"annotations": "auto"' in fake.calls[2][0]
    async with sm() as s_:
        n = len(
            list(
                await s_.scalars(
                    select(FeatureUsage).where(FeatureUsage.feature == stylist.USAGE_FEATURE)
                )
            )
        )
        assert n == 1


async def test_autopost_caps_zero_means_unlimited(
    redis_client: Redis, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Владелец 08.10: суточные потолки автопостинга сняты. `0` — без потолка: счётчик дня
    ведётся (возвраты и глаз в Valkey), но отказа нет ни у картинок GPT, ни у стилиста, ни у
    внеочередных образов, ни у кредитов пэкшотов. Ненулевое значение включает потолок обратно."""
    s = get_settings()
    for name in (
        "autopost_gpt_images_per_day",
        "autopost_stylist_per_day",
        "autopost_out_of_turn_per_day",
        "autopost_packshot_credits_per_day",
    ):
        monkeypatch.setattr(s, name, 0)
    for _ in range(7):
        await ratelimit.enforce_autopost_gpt_images(redis_client, s)
        await ratelimit.enforce_autopost_out_of_turn(redis_client, s)
        await ratelimit.enforce_autopost_packshot_credits(redis_client, s, amount=3)
        assert await ratelimit.take_autopost_stylist_call(redis_client, s) is True
    assert int(await redis_client.get(ratelimit.autopost_gpt_image_key()) or 0) == 7
    monkeypatch.setattr(s, "autopost_gpt_images_per_day", 7)
    with pytest.raises(ratelimit.AutopostQuotaExceeded):
        await ratelimit.enforce_autopost_gpt_images(redis_client, s)


async def test_m13_flags_only_posts_whose_live_publication_was_marked_by_hand(sm: SM) -> None:
    """Подпись волны 0 (security L-5): посты, отмеченные опубликованными вручную ДО правки,
    получают `marked_manually` по журналу аудита — «Снять» у них не зовёт `deleteMessage` по id
    из вставленной оператором ссылки. Пост, который после снятия отправил сам бот, флага не
    получает: его сообщение наше."""
    from sqlalchemy import text

    from app.models.admin_audit_log import AdminAuditLog
    from app.models.enums import AdminAuditAction

    mod = _load_migration("*_w0_autopost_marked_manually.py", "w0_autopost_marked_manually")
    t0 = datetime(2026, 10, 1, 12, 0, tzinfo=UTC)
    async with sm() as s, s.begin():
        posts = {
            "marked": AutopostPost(
                kind="daily_look", status="published", for_date=date(2026, 10, 1)
            ),
            "re_sent": AutopostPost(
                kind="daily_look", status="published", for_date=date(2026, 10, 2)
            ),
            "bot": AutopostPost(kind="daily_look", status="published", for_date=date(2026, 10, 3)),
            "removed": AutopostPost(
                kind="daily_look", status="removed", for_date=date(2026, 10, 4)
            ),
        }
        s.add_all(posts.values())
        await s.flush()

        def audit(post: str, action: AdminAuditAction, minutes: int) -> AdminAuditLog:
            return AdminAuditLog(
                action=action,
                target_type="autopost_post",
                target_id=posts[post].id,
                created_at=t0 + timedelta(minutes=minutes),
            )

        s.add_all(
            [
                audit("marked", AdminAuditAction.AUTOPOST_POST_MARK_PUBLISHED, 0),
                audit("re_sent", AdminAuditAction.AUTOPOST_POST_MARK_PUBLISHED, 0),
                audit("re_sent", AdminAuditAction.AUTOPOST_POST_REMOVE, 5),
                audit("removed", AdminAuditAction.AUTOPOST_POST_MARK_PUBLISHED, 0),
            ]
        )
        ids = {k: p.id for k, p in posts.items()}
    async with sm() as s, s.begin():
        await s.execute(text(mod.BACKFILL_SQL))
    async with sm() as s:
        flagged = {
            k
            for k, pid in ids.items()
            if ((await s.get(AutopostPost, pid)) or AutopostPost()).data.get("marked_manually")
        }
    assert flagged == {"marked"}
