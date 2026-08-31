"""Единый нейро-бэкфилл (backfill_neuro): четыре фазы, маркеры, гейты, --estimate, --limit.

Провайдер всегда фейковый — живых вызовов из тестов не бывает; фейк ЗАПИСЫВАЕТ каждый вызов,
так что «не позвал» проверяется прямо, а не косвенно.
"""

from __future__ import annotations

import base64
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings, get_settings
from app.models.category import Category
from app.models.enums import BgStatus, ItemStatus, WardrobeSourceType, WardrobeWarmth
from app.models.item import Item
from app.models.user import User
from app.models.wardrobe_item import WardrobeItem
from app.scripts.backfill_neuro import run_backfill
from app.services.storage import MemoryStorageProvider

_ATTRS = {"color_primary": "BLUE", "style_tags": ["CASUAL"], "attrs_confidence": 0.9}
# Сырой detect-payload (фаза 2 валидирует поля сама): консистентная пара группа+атомик,
# живое тепло и те же оси.
_DETECT = {
    "group_key": "BOTTOMS",
    "category_key": "BOTTOMS_SHORTS",
    "warmth": "LIGHT",
    "title": "Шорты",
    **_ATTRS,
}


class FakeCall:
    """Фейк нейро-вызова: пишет каждый (image_b64, mime), отдаёт заготовленный ответ."""

    def __init__(self, result: dict[str, Any] | None) -> None:
        self.result = result
        self.calls: list[tuple[str, str]] = []

    async def __call__(
        self, settings: Settings, image_b64: str, mime: str
    ) -> dict[str, Any] | None:
        self.calls.append((image_b64, mime))
        return self.result


def _fakes(
    attrs: dict[str, Any] | None = _ATTRS, detect: dict[str, Any] | None = _DETECT
) -> tuple[FakeCall, FakeCall]:
    return FakeCall(attrs), FakeCall(detect)


async def _user(sm: async_sessionmaker[AsyncSession], phone: str, *, consent: bool = False) -> int:
    async with sm() as s, s.begin():
        u = User(phone=phone, trans_border_consent=consent)
        s.add(u)
        await s.flush()
        return u.id


async def _category(sm: async_sessionmaker[AsyncSession]) -> int:
    async with sm() as s, s.begin():
        c = Category(key="TOPS", name="Верх", base_price_points=9)
        s.add(c)
        await s.flush()
        return c.id


async def _item(
    sm: async_sessionmaker[AsyncSession],
    owner: int,
    cid: int,
    *,
    photos: list[str],
    status: ItemStatus = ItemStatus.ACTIVE,
    meta: dict[str, Any] | None = None,
) -> int:
    async with sm() as s, s.begin():
        item = Item(
            owner_id=owner,
            category_id=cid,
            photos=photos,
            title="Вещь",
            status=status,
            moderation_meta=meta,
        )
        s.add(item)
        await s.flush()
        return item.id


async def _own(
    sm: async_sessionmaker[AsyncSession],
    user_id: int,
    *,
    photo: str = "wardrobe/o.jpg",
    group_key: str | None = None,
    category_key: str | None = None,
    warmth: WardrobeWarmth | None = None,
    visual_attrs: dict[str, Any] | None = None,
) -> int:
    # Явный kwargs-None намеренно повторяет прод-запись (`add_own_item`: `clean_attrs or None`):
    # в JSONB он уезжает как `'null'::jsonb`, НЕ как SQL NULL — предикаты скрипта обязаны
    # видеть обе формы пустоты (FEED-копии в тестах ниже без kwarg дают вторую, SQL NULL).
    async with sm() as s, s.begin():
        wi = WardrobeItem(
            user_id=user_id,
            source_type=WardrobeSourceType.OWN,
            original_photo_key=photo,
            bg_status=BgStatus.PENDING,
            group_key=group_key,
            category_key=category_key,
            warmth=warmth,
            visual_attrs=visual_attrs,
        )
        s.add(wi)
        await s.flush()
        return wi.id


async def _meta(sm: async_sessionmaker[AsyncSession], item_id: int) -> dict[str, Any] | None:
    async with sm() as s:
        item = await s.get(Item, item_id)
        assert item is not None
        return item.moderation_meta


async def _wi(sm: async_sessionmaker[AsyncSession], wi_id: int) -> WardrobeItem:
    async with sm() as s:
        row = await s.get(WardrobeItem, wi_id)
        assert row is not None
        return row


# ── фаза 1: Item (лента) ─────────────────────────────────────────────────────────────────────


async def test_items_selection_skips_attributed_and_dead_and_urls(
    sm: async_sessionmaker[AsyncSession],
) -> None:
    """Кандидат — только живая вещь без блока; с блоком (любым), не-живая и URL-фото не зовутся."""
    owner = await _user(sm, "+79990000001", consent=True)
    cid = await _category(sm)
    storage = MemoryStorageProvider()
    storage.store["items/a.jpg"] = b"jpeg-a"
    storage.store["items/b.jpg"] = b"jpeg-b"

    candidate = await _item(sm, owner, cid, photos=["items/a.jpg"])
    has_attrs = await _item(
        sm, owner, cid, photos=["items/a.jpg"], meta={"visual_attrs": {"color_primary": "RED"}}
    )
    has_marker = await _item(sm, owner, cid, photos=["items/a.jpg"], meta={"visual_attrs": {}})
    dead = await _item(sm, owner, cid, photos=["items/a.jpg"], status=ItemStatus.HANDED_OVER)
    url_seed = await _item(sm, owner, cid, photos=["https://images.unsplash.com/x?w=900"])
    # best_tryon_photo_index из меты выбирает кадр — уходит второй, не обложка
    # (id не нужен — проверяем по байтам кадра, дошедшим до фейка).
    await _item(
        sm,
        owner,
        cid,
        photos=["items/a.jpg", "items/b.jpg"],
        meta={"best_tryon_photo_index": 1},
    )

    attrs_fake, detect_fake = _fakes()
    summary = await run_backfill(
        sm, storage, get_settings(), sleep_sec=0, attrs_call=attrs_fake, detect_call=detect_fake
    )

    assert summary.items_candidates == 3  # candidate + url_seed + best_frame
    assert summary.items_processed == 2
    assert summary.items_skipped_url == 1 and summary.items_errors == 0
    assert len(attrs_fake.calls) == 2 and detect_fake.calls == []
    sent = {img for img, _ in attrs_fake.calls}
    assert base64.b64encode(b"jpeg-b").decode() in sent  # best_frame ушёл кадром 1
    assert (await _meta(sm, candidate) or {})["visual_attrs"]["color_primary"] == "BLUE"
    # Непрошеные не тронуты байт-в-байт.
    assert (await _meta(sm, has_attrs) or {})["visual_attrs"] == {"color_primary": "RED"}
    assert (await _meta(sm, has_marker) or {})["visual_attrs"] == {}
    assert await _meta(sm, dead) is None
    assert await _meta(sm, url_seed) is None  # URL-скип НЕ помечается — прод-класса он не касается


async def test_items_empty_marker_written_and_blocks_second_call(
    sm: async_sessionmaker[AsyncSession],
) -> None:
    """Модель промолчала → маркер `{}` в мете; второй прогон денег уже не жжёт."""
    owner = await _user(sm, "+79990000002", consent=True)
    cid = await _category(sm)
    storage = MemoryStorageProvider()
    storage.store["items/a.jpg"] = b"jpeg-a"
    item_id = await _item(sm, owner, cid, photos=["items/a.jpg"])

    silent, detect_fake = _fakes(attrs={})
    first = await run_backfill(
        sm, storage, get_settings(), sleep_sec=0, attrs_call=silent, detect_call=detect_fake
    )
    assert first.items_processed == 1 and first.items_empty == 1
    assert (await _meta(sm, item_id) or {})["visual_attrs"] == {}

    attrs_again, detect_again = _fakes()
    second = await run_backfill(
        sm, storage, get_settings(), sleep_sec=0, attrs_call=attrs_again, detect_call=detect_again
    )
    assert second.items_candidates == 0 and second.items_processed == 0
    assert attrs_again.calls == []  # маркер погасил повторный платный вызов


# ── фаза 2: WardrobeItem OWN (полный детект) ─────────────────────────────────────────────────


async def test_own_detect_fills_only_null_fields(
    sm: async_sessionmaker[AsyncSession],
) -> None:
    """Пустая вещь получает всё консистентной парой; у заполненной ничего не перетирается."""
    keeper = await _user(sm, "+79990000010", consent=True)
    storage = MemoryStorageProvider()
    storage.store["wardrobe/o.jpg"] = b"own-photo"

    blank = await _own(sm, keeper)
    # Юзерская группа и тепло уже стоят: детект (BOTTOMS/LIGHT) их не трогает; атомик BOTTOMS_*
    # не проходит гейт против авторитетной группы TOPS.
    filled = await _own(sm, keeper, group_key="TOPS", warmth=WardrobeWarmth.WARM)

    attrs_fake, detect_fake = _fakes()
    summary = await run_backfill(
        sm, storage, get_settings(), sleep_sec=0, attrs_call=attrs_fake, detect_call=detect_fake
    )

    assert summary.own_candidates == 2 and summary.own_processed == 2
    assert len(detect_fake.calls) == 2 and attrs_fake.calls == []
    assert summary.own_group_filled == 1 and summary.own_cat_filled == 1
    assert summary.own_warmth_filled == 1 and summary.own_empty == 0

    b = await _wi(sm, blank)
    assert b.group_key == "BOTTOMS" and b.category_key == "BOTTOMS_SHORTS"
    assert b.warmth is WardrobeWarmth.LIGHT
    assert b.visual_attrs is not None and b.visual_attrs["color_primary"] == "BLUE"

    f = await _wi(sm, filled)
    assert f.group_key == "TOPS" and f.category_key is None  # гейт FR-5.2 против группы вещи
    assert f.warmth is WardrobeWarmth.WARM  # юзерское тепло никогда не перетирается
    assert f.visual_attrs is not None and f.visual_attrs["style_tags"] == ["CASUAL"]


async def test_own_atomic_accepted_against_item_group_and_warmth_falls_back(
    sm: async_sessionmaker[AsyncSession],
) -> None:
    """Группа ВЕЩИ — авторитет: атомик принимается по ней даже при другой детект-группе;
    смолчавшее тепло добирается default_warmth(атомик) (FR-1.3)."""
    keeper = await _user(sm, "+79990000011", consent=True)
    storage = MemoryStorageProvider()
    storage.store["wardrobe/o.jpg"] = b"own-photo"
    wi_id = await _own(sm, keeper, group_key="TOPS")

    # Детект ошибся группой (BOTTOMS), но атомик TOPS_TSHIRTS ложится на группу вещи → принят.
    payload = {**_DETECT, "group_key": "BOTTOMS", "category_key": "TOPS_TSHIRTS", "warmth": None}
    attrs_fake, detect_fake = _fakes(detect=payload)
    summary = await run_backfill(
        sm, storage, get_settings(), sleep_sec=0, attrs_call=attrs_fake, detect_call=detect_fake
    )

    assert summary.own_cat_filled == 1 and summary.own_warmth_filled == 1
    row = await _wi(sm, wi_id)
    assert row.group_key == "TOPS"  # детект-группа игнорируется
    assert row.category_key == "TOPS_TSHIRTS"
    assert row.warmth is WardrobeWarmth.LIGHT  # default_warmth("TOPS_TSHIRTS")


async def test_own_refusal_marker_and_idempotency(
    sm: async_sessionmaker[AsyncSession],
) -> None:
    """Refusal/молчание → маркер `{}` в колонке, поля NULL; второй прогон не зовёт вовсе."""
    keeper = await _user(sm, "+79990000012", consent=True)
    storage = MemoryStorageProvider()
    storage.store["wardrobe/o.jpg"] = b"own-photo"
    wi_id = await _own(sm, keeper)

    attrs_fake, refusal = _fakes(detect={})
    first = await run_backfill(
        sm, storage, get_settings(), sleep_sec=0, attrs_call=attrs_fake, detect_call=refusal
    )
    assert first.own_processed == 1 and first.own_empty == 1
    row = await _wi(sm, wi_id)
    assert row.visual_attrs == {}  # маркер «спросили — промолчала»
    assert row.group_key is None and row.category_key is None and row.warmth is None

    attrs_again, detect_again = _fakes()
    second = await run_backfill(
        sm, storage, get_settings(), sleep_sec=0, attrs_call=attrs_again, detect_call=detect_again
    )
    assert second.own_candidates == 0 and detect_again.calls == []


async def test_own_without_consent_is_never_sent(
    sm: async_sessionmaker[AsyncSession],
) -> None:
    """Гейт Цели 4: OWN-вещь юзера без trans_border_consent не уходит и не помечается."""
    keeper = await _user(sm, "+79990000013", consent=False)
    storage = MemoryStorageProvider()
    storage.store["wardrobe/o.jpg"] = b"own-photo"
    wi_id = await _own(sm, keeper)

    attrs_fake, detect_fake = _fakes()
    summary = await run_backfill(
        sm, storage, get_settings(), sleep_sec=0, attrs_call=attrs_fake, detect_call=detect_fake
    )

    assert summary.own_candidates == 0 and summary.own_no_consent == 1
    assert detect_fake.calls == []
    assert (await _wi(sm, wi_id)).visual_attrs is None  # не помечена: даст согласие — добьём


async def test_own_transient_error_leaves_item_unmarked(
    sm: async_sessionmaker[AsyncSession],
) -> None:
    """Транзиент (None от вызова) → лог+errors, вещь НЕ помечается — дочистит следующий прогон."""
    keeper = await _user(sm, "+79990000014", consent=True)
    storage = MemoryStorageProvider()
    storage.store["wardrobe/o.jpg"] = b"own-photo"
    wi_id = await _own(sm, keeper)

    attrs_fake, transient = _fakes(detect=None)
    summary = await run_backfill(
        sm, storage, get_settings(), sleep_sec=0, attrs_call=attrs_fake, detect_call=transient
    )
    assert summary.own_errors == 1 and summary.own_processed == 0
    assert (await _wi(sm, wi_id)).visual_attrs is None  # кандидат остался кандидатом

    attrs_again, detect_again = _fakes()
    second = await run_backfill(
        sm, storage, get_settings(), sleep_sec=0, attrs_call=attrs_again, detect_call=detect_again
    )
    assert second.own_candidates == 1 and len(detect_again.calls) == 1  # добит вторым прогоном


# ── фаза 3: SQL-снапшот FEED-копий ───────────────────────────────────────────────────────────


async def test_wardrobe_feed_copy_filled_from_meta(
    sm: async_sessionmaker[AsyncSession],
) -> None:
    """SQL-проход: FEED-копия с NULL получает снапшот блока из меты источника."""
    owner = await _user(sm, "+79990000003", consent=True)
    keeper = await _user(sm, "+79990000004")
    cid = await _category(sm)
    storage = MemoryStorageProvider()
    storage.store["items/a.jpg"] = b"jpeg-a"
    item_id = await _item(sm, owner, cid, photos=["items/a.jpg"])

    async with sm() as s, s.begin():
        feed_copy = WardrobeItem(
            user_id=keeper,
            source_type=WardrobeSourceType.FEED_ITEM,
            item_id=item_id,
            original_photo_key="wardrobe/f.jpg",
            bg_status=BgStatus.PENDING,
        )
        s.add(feed_copy)
        await s.flush()
        feed_id = feed_copy.id

    attrs_fake, detect_fake = _fakes()
    summary = await run_backfill(
        sm, storage, get_settings(), sleep_sec=0, attrs_call=attrs_fake, detect_call=detect_fake
    )
    assert summary.items_processed == 1 and summary.feed_updated == 1

    feed_row = await _wi(sm, feed_id)
    # Снапшот прошёл через parse_visual_attrs: незаполненные оси добиты None, блок валиден.
    assert feed_row.visual_attrs is not None
    assert feed_row.visual_attrs["color_primary"] == "BLUE"
    assert feed_row.visual_attrs["style_tags"] == ["CASUAL"]


async def test_wardrobe_marker_stays_null(sm: async_sessionmaker[AsyncSession]) -> None:
    """Пустой блок-маркер в мете НЕ протекает в wardrobe — там остаётся NULL (как add_feed_item)."""
    owner = await _user(sm, "+79990000005", consent=True)
    cid = await _category(sm)
    storage = MemoryStorageProvider()
    item_id = await _item(sm, owner, cid, photos=["items/a.jpg"], meta={"visual_attrs": {}})
    async with sm() as s, s.begin():
        wi = WardrobeItem(
            user_id=owner,
            source_type=WardrobeSourceType.FEED_ITEM,
            item_id=item_id,
            original_photo_key="wardrobe/f.jpg",
            bg_status=BgStatus.PENDING,
        )
        s.add(wi)
        await s.flush()
        wi_id = wi.id

    attrs_fake, detect_fake = _fakes()
    summary = await run_backfill(
        sm, storage, get_settings(), sleep_sec=0, attrs_call=attrs_fake, detect_call=detect_fake
    )
    assert summary.feed_updated == 0
    assert (await _wi(sm, wi_id)).visual_attrs is None


# ── фаза 4: SQL-дефолты утепления ────────────────────────────────────────────────────────────


async def test_warmth_defaults_fill_only_null_and_only_where_default_exists(
    sm: async_sessionmaker[AsyncSession],
) -> None:
    """Атомик есть, тепла нет → default_warmth; юзерское тепло, вещи без атомика и атомики с
    сознательным None-дефолтом не трогаются."""
    keeper = await _user(sm, "+79990000020", consent=True)
    storage = MemoryStorageProvider()

    # visual_attrs={} — уже спрошенные (фаза 2 их не зовёт), фаза 4 работает чистым SQL.
    needs_default = await _own(sm, keeper, category_key="BOTTOMS_SHORTS", visual_attrs={})
    no_default = await _own(sm, keeper, category_key="ACC_BELTS", visual_attrs={})
    user_warmth = await _own(
        sm, keeper, category_key="BOTTOMS_JEANS", warmth=WardrobeWarmth.WARM, visual_attrs={}
    )
    no_atomic = await _own(sm, keeper, visual_attrs={})

    attrs_fake, detect_fake = _fakes()
    summary = await run_backfill(
        sm, storage, get_settings(), sleep_sec=0, attrs_call=attrs_fake, detect_call=detect_fake
    )

    assert detect_fake.calls == []  # все четыре уже «спрошены» — нейро не зовётся
    assert summary.warmth_pending == 1 and summary.warmth_updated == 1
    assert (await _wi(sm, needs_default)).warmth is WardrobeWarmth.LIGHT
    assert (await _wi(sm, no_default)).warmth is None  # ремню тепло не приписать
    assert (await _wi(sm, user_warmth)).warmth is WardrobeWarmth.WARM
    assert (await _wi(sm, no_atomic)).warmth is None


async def test_warmth_default_applied_after_own_pass_atomic(
    sm: async_sessionmaker[AsyncSession],
) -> None:
    """Сквозной порядок фаз: детект дал атомик без тепла → тепло добрано дефолтом в том же
    прогоне (фаза 2 фолбэком; фаза 4 подстраховывает хвост)."""
    keeper = await _user(sm, "+79990000021", consent=True)
    storage = MemoryStorageProvider()
    storage.store["wardrobe/o.jpg"] = b"own-photo"
    wi_id = await _own(sm, keeper)

    payload = {**_DETECT, "warmth": None}  # атомик BOTTOMS_SHORTS есть, тепла нет
    attrs_fake, detect_fake = _fakes(detect=payload)
    await run_backfill(
        sm, storage, get_settings(), sleep_sec=0, attrs_call=attrs_fake, detect_call=detect_fake
    )
    assert (await _wi(sm, wi_id)).warmth is WardrobeWarmth.LIGHT


async def test_phase1_skips_items_of_deleted_and_non_consenting_owners(
    sm: async_sessionmaker[AsyncSession],
) -> None:
    """HIGH (гейт-прогон 2026-08-30): у фазы 1 гейта владельца не было ВООБЩЕ — только статус и
    предикат меты, — и бэкфилл отправлял за рубеж фото вещей ушедших людей и тех, кто
    трансграничку не разрешал. У фазы 2 такой гейт был с самого начала.

    Вещи ушедших живут в ACTIVE (ради этого написан `close_orphan_items.py`), а по политике
    удаление аккаунта = отзыв согласия. Проверяем на `--estimate`: ни одного живого вызова.
    """
    keeper = await _user(sm, "+79990000041", consent=True)
    refuser = await _user(sm, "+79990000042", consent=False)
    quitter = await _user(sm, "+79990000043", consent=True)
    cid = await _category(sm)
    storage = MemoryStorageProvider()
    storage.store["items/a.jpg"] = b"jpeg-a"

    ok_id = await _item(sm, keeper, cid, photos=["items/a.jpg"])
    await _item(sm, refuser, cid, photos=["items/a.jpg"])
    await _item(sm, quitter, cid, photos=["items/a.jpg"])
    async with sm() as s, s.begin():
        u = await s.get(User, quitter)
        assert u is not None
        u.deleted_at = datetime.now(UTC)  # мягкое удаление: строка `users` остаётся жить

    attrs_fake, detect_fake = _fakes()
    summary = await run_backfill(
        sm, storage, get_settings(), estimate=True, attrs_call=attrs_fake, detect_call=detect_fake
    )
    assert summary.items_candidates == 1  # только вещь живого владельца с согласием
    assert attrs_fake.calls == [] and detect_fake.calls == []

    # И боевой прогон трогает ровно её (гейт живёт в `_item_filter`, а не в счётчике).
    attrs_fake, detect_fake = _fakes()
    summary = await run_backfill(
        sm, storage, get_settings(), sleep_sec=0, attrs_call=attrs_fake, detect_call=detect_fake
    )
    assert summary.items_processed == 1 and len(attrs_fake.calls) == 1
    assert (await _meta(sm, ok_id) or {})["visual_attrs"]["color_primary"] == "BLUE"


# ── --limit и --estimate ─────────────────────────────────────────────────────────────────────


async def test_limit_is_shared_across_neuro_phases(
    sm: async_sessionmaker[AsyncSession],
) -> None:
    """--limit N — суммарный бюджет вызовов фаз 1+2: лента ест первой, гардеробу — остаток."""
    owner = await _user(sm, "+79990000030", consent=True)
    keeper = await _user(sm, "+79990000031", consent=True)
    cid = await _category(sm)
    storage = MemoryStorageProvider()
    storage.store["items/a.jpg"] = b"jpeg-a"
    storage.store["wardrobe/o.jpg"] = b"own-photo"

    await _item(sm, owner, cid, photos=["items/a.jpg"])
    await _item(sm, owner, cid, photos=["items/a.jpg"])
    await _own(sm, keeper)
    await _own(sm, keeper, photo="wardrobe/o.jpg")

    attrs_fake, detect_fake = _fakes()
    summary = await run_backfill(
        sm,
        storage,
        get_settings(),
        sleep_sec=0,
        limit=3,
        attrs_call=attrs_fake,
        detect_call=detect_fake,
    )
    assert len(attrs_fake.calls) == 2 and len(detect_fake.calls) == 1
    assert summary.items_processed == 2 and summary.own_processed == 1

    # Хвост добирается следующим прогоном — маркеры выводят оплаченное из кандидатов.
    attrs_2, detect_2 = _fakes()
    second = await run_backfill(
        sm, storage, get_settings(), sleep_sec=0, limit=3, attrs_call=attrs_2, detect_call=detect_2
    )
    assert attrs_2.calls == [] and len(detect_2.calls) == 1
    assert second.own_processed == 1


async def test_estimate_counts_all_phases_without_calls_or_writes(
    sm: async_sessionmaker[AsyncSession],
) -> None:
    """--estimate: счёт кандидатов по КАЖДОЙ фазе и цена — ни вызова, ни записи."""
    owner = await _user(sm, "+79990000006", consent=True)
    keeper = await _user(sm, "+79990000007", consent=True)
    refuser = await _user(sm, "+79990000008", consent=False)
    cid = await _category(sm)
    storage = MemoryStorageProvider()
    storage.store["items/a.jpg"] = b"jpeg-a"
    storage.store["wardrobe/o.jpg"] = b"own-photo"

    item_id = await _item(sm, owner, cid, photos=["items/a.jpg"])
    own_id = await _own(sm, keeper)
    await _own(sm, refuser)
    await _own(sm, keeper, category_key="BOTTOMS_SHORTS", visual_attrs={})  # ждёт фазу 4
    attributed = await _item(sm, owner, cid, photos=["items/a.jpg"], meta={"visual_attrs": _ATTRS})
    async with sm() as s, s.begin():
        s.add(
            WardrobeItem(
                user_id=keeper,
                source_type=WardrobeSourceType.FEED_ITEM,
                item_id=attributed,
                original_photo_key="wardrobe/f.jpg",
                bg_status=BgStatus.PENDING,
            )
        )

    attrs_fake, detect_fake = _fakes()
    summary = await run_backfill(
        sm, storage, get_settings(), estimate=True, attrs_call=attrs_fake, detect_call=detect_fake
    )

    assert summary.items_candidates == 1
    assert summary.own_candidates == 1 and summary.own_no_consent == 1
    assert summary.feed_pending == 1
    assert summary.warmth_pending == 1
    assert summary.est_cost_usd > 0
    assert attrs_fake.calls == [] and detect_fake.calls == []  # ни одного вызова провайдера
    assert summary.items_processed == 0 and summary.own_processed == 0
    assert summary.feed_updated == 0 and summary.warmth_updated == 0
    assert await _meta(sm, item_id) is None  # и ни одной записи
    assert (await _wi(sm, own_id)).visual_attrs is None
