"""Мостик мудборда v4 (`docs/research/moodboard-v4-2026-11-18/SPEC.md`, шаг 3).

Держит: якорь образа — главная вещь первого образа мудборда, найденная в той же атомарной
категории (юбки ≠ брюки); нет товара нужной категории — образ не подменяется чужой категорией;
границы (длина юбок, каблук) — жёсткий фильтр, в том числе по названию без разметки; пэкшот нужен
только первому образу; каждая вещь замысла — событие `mood_bridge`; вещи замысла — слоем «на
мудбордах» в профиле, без «устаревания» мудбордов.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
from redis.asyncio import Redis
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from test_mood_collage import _build, _profile, _user, queued  # noqa: F401
from test_style_v4 import P01

from app.core.config import get_settings
from app.models.analytics_event import AnalyticsEvent
from app.models.category import Category
from app.models.enums import ItemSize, ShopNetwork, ShopPlacement, ShopProductStatus
from app.models.new_accent import StyleProfile
from app.models.shop import ShopProduct, ShopSku, ShopStore
from app.models.shop_product_features import ShopProductFeatures
from app.models.user import User
from app.services import style_profile, style_service, style_v4
from app.services.storage import MemoryStorageProvider
from app.services.stylist import answer as stylist_answer
from app.services.stylist import compose

SM = async_sessionmaker[AsyncSession]
CATS = {
    "BOTTOMS_SKIRTS": "BOTTOMS",
    "BOTTOMS_PANTS": "BOTTOMS",
    "DRESSES_DRESSES": "DRESSES",
    "TOPS_SHIRTS": "TOPS",
    "FOOTWEAR_SHOES": "FOOTWEAR",
}


def _item(category: str, color: str, **axes: str) -> dict[str, Any]:
    return {"category": category, "group": CATS[category], "color": color, **axes}


#: Структура замысла как у прогона 18.11: мини-юбка, платье, рубашка — с туфлями.
PLAN = {
    "text": "1. …\n2. …\n3. …",
    "boards": [
        {
            "title": "После полуночи",
            "looks": [
                {
                    "items": [
                        _item("FOOTWEAR_SHOES", "PINK"),
                        _item("TOPS_SHIRTS", "WHITE"),
                        _item("BOTTOMS_SKIRTS", "PINK", length="SHORT"),
                    ]
                }
            ],
        },
        {"title": "Бархатный антракт", "looks": [{"items": [_item("DRESSES_DRESSES", "GREEN")]}]},
        {"title": "Ривьера", "looks": [{"items": [_item("TOPS_SHIRTS", "BLUE")]}]},
    ],
    "photos": {},
}


@pytest.fixture(autouse=True)
def _shop_on(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_settings(), "shop_feed_enabled", True)


async def _catalog(sm: SM) -> tuple[int, int]:
    async with sm() as s, s.begin():
        for key, group in CATS.items():
            if await s.scalar(select(Category.id).where(Category.key == key)) is None:
                s.add(Category(key=key, name=key, group_key=group))
        st = ShopStore(
            connector_key=f"admitad_{uuid.uuid4().hex[:6]}",
            network=ShopNetwork.ADMITAD,
            ready_for_feed=True,
            external_id=uuid.uuid4().hex[:8],
            name="Магазин",
            placement=ShopPlacement.MAIN,
            enabled=True,
        )
        u = User(
            phone="+79990730001",
            city="Казань",
            trans_border_consent=True,
            size_top=ItemSize.APPAREL_44.value,
            size_bottom=ItemSize.APPAREL_44.value,
        )
        s.add_all([st, u])
        await s.flush()
        return st.id, u.id


async def _product(
    sm: SM,
    store: int,
    title: str,
    cat: str,
    *,
    packshot: bool = True,
    color: str | None = None,
    length: str | None = None,
    hours: int = 1,
) -> int:
    src = f"https://cdn.example/{uuid.uuid4().hex[:8]}.jpg"
    async with sm() as s, s.begin():
        p = ShopProduct(
            store_id=store,
            external_key=uuid.uuid4().hex[:10],
            title=title,
            category_key=cat,
            price=2990,
            pictures=[src],
            out_url="https://ad.example/g/?subid={subid}",
            status=ShopProductStatus.ACTIVE,
            available=True,
            first_seen_at=datetime.now(UTC) - timedelta(hours=hours),
            frame_analysis=(
                {"v": 1, "order": [src], "confidence": 0.9, "frames": {src: {"packshot_fit": 3}}}
                if packshot
                else None
            ),
        )
        s.add(p)
        await s.flush()
        if not cat.startswith("FOOTWEAR"):
            s.add(
                ShopSku(
                    product_id=p.id,
                    external_id=f"{p.id}-44",
                    size_label="44",
                    size=ItemSize.APPAREL_44,
                    stock=3,
                )
            )
        if color or length:
            s.add(
                ShopProductFeatures(
                    product_id=p.id, store_id=store, feed_color=color, text_length=length
                )
            )
        return p.id


def _lens() -> dict[str, Any]:
    return style_profile.lens(style_v4.compute(P01))


async def _compose(sm: SM, uid: int, plan: dict[str, Any]) -> compose.Composed:
    async with sm() as s, s.begin():
        user = await s.get(User, uid)
        assert user is not None
        return await compose.plan_compose(s, user, plan, c=None, lens=_lens(), seed=1)


def test_anchor_is_the_main_item_of_the_first_look() -> None:
    looks = compose.plan_looks(PLAN)
    assert [compose.plan_anchor(items)["category"] for items in looks] == [  # type: ignore[index]
        "BOTTOMS_SKIRTS",
        "DRESSES_DRESSES",
        "TOPS_SHIRTS",
    ]
    # Обувь, сумка и аксессуар якорем не бывают.
    assert compose.plan_anchor([_item("FOOTWEAR_SHOES", "BLACK")]) is None
    lens = compose.plan_item_lens(_item("BOTTOMS_SKIRTS", "PINK", length="SHORT"), _lens())
    assert lens["families"][0] == "PINK" and lens["axes"]["length"] == {"SHORT": 1.0}
    assert "v4_skirt_midi" in lens["avoid"] and "v4_high_heels" in lens["avoid"]


async def test_bridge_keeps_category_limits_and_skips_instead_of_swapping(sm: SM) -> None:
    store, uid = await _catalog(sm)
    mini = await _product(
        sm, store, "Юбка мини атласная", "BOTTOMS_SKIRTS", color="PINK", length="SHORT"
    )
    # Миди без разметки длины — узнаётся по названию; брюки той же группы якорем не становятся.
    midi = await _product(sm, store, "Юбка миди плиссе", "BOTTOMS_SKIRTS", color="PINK", hours=0)
    pants = await _product(sm, store, "Брюки широкие", "BOTTOMS_PANTS", color="PINK", hours=0)
    stiletto = await _product(
        sm, store, "Туфли на шпильке", "FOOTWEAR_SHOES", color="PINK", hours=0
    )
    block = await _product(sm, store, "Туфли на устойчивом каблуке", "FOOTWEAR_SHOES", color="PINK")
    shirt = await _product(sm, store, "Рубашка белая", "TOPS_SHIRTS", color="WHITE")
    # У второго образа пэкшот не обязателен.
    blue = await _product(sm, store, "Рубашка голубая", "TOPS_SHIRTS", color="BLUE", packshot=False)

    got = await _compose(sm, uid, PLAN)
    pids = [[m.pid for m in look.members] for look in got.looks]
    # Платьев в каталоге нет — образ «Бархатный антракт» пропущен, а не собран из чужой категории.
    assert len(got.looks) == 2
    assert mini in pids[0] and shirt in pids[0] and block in pids[0]
    assert blue in pids[1]
    shown = {p for look in pids for p in look}
    assert not shown & {midi, stiletto}
    # Брюки не встают на место юбки замысла; пустой низ второго образа (у рубашки в замысле его
    # нет) закрывает обычный добор — там брюки законны.
    assert pants not in pids[0]

    async with sm() as s:
        rows = list(
            await s.scalars(
                select(AnalyticsEvent.props).where(AnalyticsEvent.event_type == "mood_bridge")
            )
        )
    by = {(r["board"], r["role"], r["category"]): r for r in rows if r}
    assert by[(0, "anchor", "BOTTOMS_SKIRTS")]["found"] is True
    assert by[(0, "anchor", "BOTTOMS_SKIRTS")]["color_match"] is True
    assert by[(0, "slot", "FOOTWEAR_SHOES")]["found"] is True
    assert by[(1, "anchor", "DRESSES_DRESSES")] | {"reason": None} == {
        "board": 1,
        "role": "anchor",
        "category": "DRESSES_DRESSES",
        "found": False,
        "level": "none",
        "color_match": False,
        "reason": None,
    }
    assert by[(1, "anchor", "DRESSES_DRESSES")]["reason"] == "stock"


async def test_first_look_needs_a_packshot(sm: SM) -> None:
    store, uid = await _catalog(sm)
    await _product(
        sm, store, "Юбка мини", "BOTTOMS_SKIRTS", color="PINK", length="SHORT", packshot=False
    )
    plan = {"boards": [PLAN["boards"][0]], "photos": {}}
    got = await _compose(sm, uid, plan)
    assert got.looks == []  # примерять на ней не на чем — первого образа нет


async def test_length_limits_read_titles_without_markup(sm: SM) -> None:
    """Юбки «только мини»: миди и макси без разметки длины не проходят по названию."""
    store, uid = await _catalog(sm)
    await _product(sm, store, "Юбка макси в пол", "BOTTOMS_SKIRTS", color="PINK")
    await _product(sm, store, "Юбка midi", "BOTTOMS_SKIRTS", color="PINK")
    plan = {"boards": [PLAN["boards"][0]], "photos": {}}
    got = await _compose(sm, uid, plan)
    assert got.looks == []


def test_plan_layer_adds_mood_colours_and_axes_at_half_weight() -> None:
    items = style_v4.plan_items(
        {
            "boards": [
                {"looks": [{"items": [_item("DRESSES_DRESSES", "GREEN", material="SATIN")]}] * 3}
            ]
            * 3
        }
    )
    assert len(items) == 9 and items[0] == {
        "category": "DRESSES_DRESSES",
        "group": "DRESSES",
        "color": "GREEN",
        "material": "SATIN",
    }
    base = style_v4.compute(P01)
    with_plan = style_v4.compute(P01, items)
    assert "GREEN" not in [c["family"] for c in base.palette]
    assert "GREEN" in [c["family"] for c in with_plan.palette]
    satin = dict(with_plan.axes["material"]).get("SATIN")
    # Половина веса её главного материала, а не перебивает ответы теста.
    assert satin is not None and satin <= 0.5 + 1e-9
    # Её «не надену» слой не отменяет: жёлтого и фуксии не прибавляется.
    yellow = style_v4.compute(P01, [_item("TOPS_SHIRTS", "YELLOW")] * 5)
    assert yellow.avoid == base.avoid


async def test_apply_plan_does_not_make_moodboards_stale(sm: SM) -> None:
    uid = await _user(sm, "+79990730010")
    await _profile(sm, uid)
    async with sm() as s, s.begin():
        await style_service.apply_plan(s, None, uid, PLAN)
    async with sm() as s:
        row = await s.get(StyleProfile, uid)
    assert row is not None and row.answers_rev == 1
    assert [i["category"] for i in row.answers["mood_items"]] == [
        "FOOTWEAR_SHOES",
        "TOPS_SHIRTS",
        "BOTTOMS_SKIRTS",
        "DRESSES_DRESSES",
        "TOPS_SHIRTS",
    ]
    assert "GREEN" in [p["family"] for p in row.palette or []]
    # Пустой замысел (прежний коллаж) слой не трогает.
    async with sm() as s, s.begin():
        await style_service.apply_plan(s, None, uid, None)
    async with sm() as s:
        row = await s.get(StyleProfile, uid)
    assert row is not None and len(row.answers["mood_items"]) == 5


async def test_ready_triple_feeds_the_profile(
    api: httpx.AsyncClient,
    sm: SM,
    mem_storage: MemoryStorageProvider,
    queued: list[int],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    s = get_settings()
    monkeypatch.setattr(s, "mood_collage_enabled", True)
    monkeypatch.setattr(s, "mood_image_provider", "stub")
    redis = Redis.from_url(s.redis_url, decode_responses=True)
    try:
        uid = await _user(sm, "+79990730011")
        await _profile(sm, uid)
        got = await _build(api, sm, redis, mem_storage, uid)
        assert got["collage"]["status"] == "done"
        async with sm() as ses:
            row = await ses.get(StyleProfile, uid)
        assert row is not None and row.answers.get("mood_items") and row.answers_rev == 1
        cached = await redis.get(style_service.lens_key(uid))
        assert cached is not None and "BEIGE" in cached
    finally:
        await redis.aclose()


def test_plan_words_for_nit_carry_titles_and_catalog_words_only() -> None:
    words = stylist_answer._plan_words(PLAN)
    assert words.startswith("После полуночи: юбка · розовый")
    assert "Бархатный антракт: платье · зелёный" in words
