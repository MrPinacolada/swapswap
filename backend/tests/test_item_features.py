"""Признаки вещей Даром и ось kids_gender (план ленты 25.09, Ф3, пакет C4).

Покрытие на ЭФФЕКТ:
- правило записи: мусор по оси → NULL только по ней, стиль-теги ≤ 2 без повторов, уверенность —
  только число, conf < 0,5 помечен `low_confidence`, неуверенный цвет не попадает в журнал;
- миграция: SQL-бэкфилл на синтетике даёт РОВНО те же строки, что писатель Python, покрывает
  все вещи с валидными атрибутами, сверка count ловит расхождение, словари заморожены верно;
- модерация пишет строку в той же транзакции, проход без осей не стирает цвет, правка размера
  доезжает, строка снимается, когда писать нечего;
- свайп снимает семью цвета в `item_interactions.color_family`, неуверенный цвет — NULL;
- kids_gender: без флага взрослый промпт/схема/тул байт в байт прежние, с флагом ось спрашивается
  только у детской одежды и обуви, мусор → None, значение доезжает до item_features;
- vision-регресс: сухой прогон на моках без сети, флаг доходит до провода, расхождение
  вердикта ловится и валит код выхода;
- backfill_neuro: фаза 1 пишет признаки, фаза синхронизации добирает пропущенные.
"""

from __future__ import annotations

import importlib.util
import io
import json
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

import httpx
import pytest
from PIL import Image
from sqlalchemy import select, text, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import get_settings
from app.core.security import create_access_token
from app.models.category import Category
from app.models.enums import ItemCondition, ItemSize, ItemStatus
from app.models.item import Item
from app.models.item_features import ItemFeatures
from app.models.item_interaction import ItemInteraction
from app.models.user import User
from app.services import moderation as mod
from app.services.category_service import _ATOMICS
from app.services.item_features import (
    MIN_CONFIDENCE,
    SOURCE_MODERATION,
    features_from,
    write_item_features,
)
from app.services.moderation import (
    _ANTHROPIC_TOOL,
    _GEMINI_PROMPT,
    _GEMINI_SCHEMA,
    _KIDS_GENDER_ATOMICS,
    ADULT_BRANCH,
    ADULT_KIDS_GENDER_BRANCH,
    KIDS_BRANCH,
    ModerationResult,
    _parse_gemini_payload,
    branch_for,
)
from app.services.moderation_service import process_item_moderation
from app.services.storage import MemoryStorageProvider

_BACKEND = Path(__file__).resolve().parents[1]


def _load(name: str, path: Path) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


MIGRATION = _load(
    "_mig_item_features",
    _BACKEND / "alembic" / "versions" / "76484a1dc387_item_features_color_family.py",
)
REGRESS = _load("_vision_regress", _BACKEND / "scripts" / "vision_regress.py")

_FULL_BLOCK: dict[str, Any] = {
    "color_primary": "RED",
    "color_secondary": "BLACK",
    "print": "SOLID",
    "fit": "SLIM",
    "length": "MIDI",
    "silhouette": "A_LINE",
    "material_look": "KNIT",
    "style_tags": ["CASUAL", "BOLD"],
    "attrs_confidence": 0.87,
}


# ── правило записи (чистая функция) ─────────────────────────────────────────────────────────


def test_writer_keeps_valid_axes_and_nulls_only_the_junk_one() -> None:
    meta = {"visual_attrs": {**_FULL_BLOCK, "fit": 42, "print": "polka"}}
    f = features_from(meta, None)
    assert f is not None
    assert f["color_primary"] == "RED" and f["silhouette"] == "A_LINE"
    assert f["fit"] is None and f["print"] is None  # мусор гасит только свою ось
    assert f["attrs_confidence"] == pytest.approx(0.87)
    assert f["color_confidence"] == pytest.approx(0.87)  # цвет наследует оценку блока
    assert f["low_confidence"] is False


def test_writer_style_tags_known_unique_first_two_in_model_order() -> None:
    meta = {
        "visual_attrs": {"style_tags": ["BOLD", 5, None, "BOLD", "bold", "ROMANTIC", "CLASSIC"]}
    }
    f = features_from(meta, None)
    assert f is not None and f["style_tags"] == ["BOLD", "ROMANTIC"]


@pytest.mark.parametrize(
    ("raw_conf", "expected", "low"),
    [
        (0.3, 0.3, True),
        (MIN_CONFIDENCE, MIN_CONFIDENCE, False),  # порог включительно: 0,5 уже годится
        ("0.9", None, True),  # строка — не число: уверенность неизвестна → не используем
        (True, None, True),  # bool — не число (иначе true стало бы 1.0)
        (7, 1.0, False),  # зажимаем в 0..1, как у всех оценок модели
        (-1, 0.0, True),
        (None, None, True),
    ],
)
def test_writer_confidence_is_strict_and_low_is_flagged(
    raw_conf: Any, expected: float | None, low: bool
) -> None:
    f = features_from(
        {"visual_attrs": {"color_primary": "BLUE", "attrs_confidence": raw_conf}}, None
    )
    assert f is not None
    assert f["attrs_confidence"] == (pytest.approx(expected) if expected is not None else None)
    assert f["low_confidence"] is low


def test_writer_own_color_confidence_beats_block_confidence() -> None:
    f = features_from(
        {
            "visual_attrs": {
                "color_primary": "GREEN",
                "color_confidence": 0.95,
                "attrs_confidence": 0.4,
            }
        },
        None,
    )
    assert f is not None
    assert f["low_confidence"] is True  # блок неуверенный…
    assert f["color_confidence"] == pytest.approx(0.95)  # …а цвет модель назвала уверенно


@pytest.mark.parametrize(
    "meta",
    [
        None,
        {},
        {"visual_attrs": {}},  # маркер «спросили — промолчала»
        {"visual_attrs": "garbage"},
        {"visual_attrs": ["RED"]},
        {"visual_attrs": {"attrs_confidence": 0.9}},  # одна уверенность без осей — не блок
        {"visual_attrs": {"color_primary": None, "style_tags": []}},
        {"kids_gender": "girl"},  # вне словаря
    ],
)
def test_writer_nothing_to_write(meta: Any) -> None:
    assert features_from(meta, None) is None


def test_writer_size_only_row_is_not_low_confidence() -> None:
    f = features_from({"visual_attrs": {}}, "APPAREL_44")
    assert f is not None and f["size_code"] == "APPAREL_44"
    assert (
        f["color_primary"] is None and f["low_confidence"] is False
    )  # доверять нечему — и не надо
    assert features_from(None, "NOT_A_SIZE") is None


# ── миграция: SQL-бэкфилл = писатель Python ─────────────────────────────────────────────────

_SYNTHETIC: list[tuple[Any, ItemSize | None]] = [
    (None, None),
    ({}, ItemSize.APPAREL_44),
    ({"visual_attrs": {}}, None),
    ({"visual_attrs": "garbage"}, None),
    ({"visual_attrs": ["RED"]}, ItemSize.APPAREL_46),
    ({"visual_attrs": {**_FULL_BLOCK, "color_secondary": "MULTI"}}, ItemSize.APPAREL_44),
    ({"visual_attrs": {"color_primary": "red", "fit": 42, "attrs_confidence": "0.9"}}, None),
    ({"visual_attrs": {"color_primary": "BLUE", "attrs_confidence": 0.3}}, None),
    ({"visual_attrs": {"color_primary": "BLUE", "attrs_confidence": True}}, None),
    ({"visual_attrs": {"color_primary": "BLUE", "attrs_confidence": 7}}, None),
    ({"visual_attrs": {"color_primary": "BLUE", "attrs_confidence": -1}}, None),
    ({"visual_attrs": {"color_primary": "BLUE", "attrs_confidence": None}}, None),
    (
        {
            "visual_attrs": {
                "style_tags": ["BOLD", 5, None, "BOLD", {"x": 1}, "ROMANTIC", "CLASSIC"]
            }
        },
        None,
    ),
    ({"visual_attrs": {"style_tags": "CASUAL", "attrs_confidence": 0.9}}, None),
    ({"visual_attrs": {"attrs_confidence": 0.9}}, None),
    (
        {
            "visual_attrs": {
                "color_primary": "GREEN",
                "color_confidence": 0.95,
                "attrs_confidence": 0.4,
            }
        },
        None,
    ),
    (
        {
            "visual_attrs": {
                "color_primary": "GREEN",
                "color_confidence": "x",
                "attrs_confidence": 0.8,
            }
        },
        None,
    ),
    ({"kids_gender": "GIRL"}, None),
    ({"kids_gender": "girl", "visual_attrs": {"print": "FLORAL", "attrs_confidence": 0.5}}, None),
    ({"kids_gender": None}, None),
    ({"kids_gender": 1, "visual_attrs": {"print": "FLORAL"}}, ItemSize.APPAREL_48),
]
# Те же правила под ДЕТСКОЙ категорией: пол вещи здесь сохраняется (у взрослой футболки выше —
# `{"kids_gender": "GIRL"}` — он гаснет).
_SYNTHETIC_KIDS: list[tuple[Any, ItemSize | None]] = [
    ({"kids_gender": "GIRL"}, None),
    ({"kids_gender": "BOY", "visual_attrs": {"color_primary": "BLUE", "attrs_confidence": 0.9}},
     ItemSize.KIDS_H_74),
    ({"kids_gender": "boy"}, ItemSize.KIDS_H_62),
]  # fmt: skip
_ROW_FIELDS = (
    "color_primary",
    "color_secondary",
    "print",
    "silhouette",
    "fit",
    "length",
    "material_look",
    "style_tags",
    "warmth",
    "kids_gender",
    "size_code",
    "attrs_confidence",
    "color_confidence",
    "low_confidence",
)


async def _owner_and_category(
    session: AsyncSession, *, key: str = "TOPS_TSHIRTS", group: str = "TOPS"
) -> tuple[int, int]:
    user = User(phone=f"+7999{abs(hash(key)) % 10_000_000:07d}", trans_border_consent=True)
    category = Category(key=key, name=key, base_price_points=6, group_key=group)
    session.add_all([user, category])
    await session.flush()
    return user.id, category.id


async def _seed_synthetic(sm: async_sessionmaker[AsyncSession]) -> list[int]:
    async with sm() as s, s.begin():
        owner, cid = await _owner_and_category(s)
        _kid_owner, kid_cid = await _owner_and_category(s, key="KIDS_DRESSES", group="KIDS")
        ids: list[int] = []
        seed = [(m, sz, cid) for m, sz in _SYNTHETIC] + [
            (m, sz, kid_cid) for m, sz in _SYNTHETIC_KIDS
        ]
        for meta, size, category_id in seed:
            item = Item(
                owner_id=owner,
                category_id=category_id,
                photos=["items/x.jpg"],
                title="Вещь",
                status=ItemStatus.ACTIVE,
                moderation_meta=meta,
                size=size,
            )
            s.add(item)
            await s.flush()
            ids.append(item.id)
        # Гигантское число в мете (json.loads даст inf) — только сырым SQL, из Python его не
        # записать. Мусор такого рода не должен ни ронять миграцию, ни расходиться с писателем.
        huge = Item(
            owner_id=owner, category_id=cid, photos=["items/x.jpg"], title="Вещь",
            status=ItemStatus.ACTIVE,
        )  # fmt: skip
        s.add(huge)
        await s.flush()
        await s.execute(
            text(
                "UPDATE items SET moderation_meta = "
                '\'{"visual_attrs": {"color_primary": "BLUE", "attrs_confidence": 1e400}}\''
                "::jsonb WHERE id = :id"
            ),
            {"id": huge.id},
        )
        ids.append(huge.id)
        return ids


async def test_migration_backfill_matches_writer(sm: async_sessionmaker[AsyncSession]) -> None:
    ids = await _seed_synthetic(sm)
    async with sm() as s, s.begin():
        await s.execute(text(MIGRATION.BACKFILL_SQL))
        conn = await s.connection()
        total, with_color = await conn.run_sync(MIGRATION.check_backfill)

    async with sm() as s:
        items = {i.id: i for i in (await s.scalars(select(Item).where(Item.id.in_(ids)))).all()}
        rows = {r.item_id: r for r in (await s.scalars(select(ItemFeatures))).all()}
        keys = dict((await s.execute(select(Category.id, Category.key))).tuples().all())

    written = 0
    for item_id in ids:
        item = items[item_id]
        expected = features_from(
            item.moderation_meta,
            item.size.value if item.size else None,
            keys[item.category_id],
        )
        row = rows.get(item_id)
        if expected is None:
            assert row is None, f"item {item_id}: писать было нечего, а строка есть"
            continue
        written += 1
        assert row is not None, f"item {item_id}: писатель пишет строку, миграция — нет"
        assert row.source == "migration" and row.version == 1
        for name in _ROW_FIELDS:
            got, want = getattr(row, name), expected[name]
            if isinstance(want, float):
                assert got == pytest.approx(want), (item_id, name)
            else:
                assert got == want, (item_id, name, got, want)
    assert written == len(rows)
    # Пол вещи дошёл только у детской категории: у взрослой футболки с тем же «GIRL» — NULL.
    assert sorted(r.kids_gender for r in rows.values() if r.kids_gender) == ["BOY", "GIRL"]
    # Покрытие на синтетике: цвет с уверенностью ≥ 0,5 у полного блока, у 7 (зажато в 1), у
    # «1e400», у зелёного с уверенностью цвета 0,95 и у зелёного с мусорной уверенностью цвета
    # (наследует 0,8 блока). Синий на 0,3 / true / −1 / null и «red» не считаются.
    assert total == len(_SYNTHETIC) + 1  # детские в знаменатель взрослой одежды не идут
    assert with_color == 5


async def test_migration_check_fails_when_backfill_missed_a_row(
    sm: async_sessionmaker[AsyncSession],
) -> None:
    """Сверка count не тавтология: пропавшая строка валит миграцию (и откатывает её)."""
    await _seed_synthetic(sm)
    async with sm() as s, s.begin():
        await s.execute(text(MIGRATION.BACKFILL_SQL))
        await s.execute(text("DELETE FROM item_features WHERE color_primary = 'RED'"))
        conn = await s.connection()
        with pytest.raises(RuntimeError, match="mismatch"):
            await conn.run_sync(MIGRATION.check_backfill)


def test_migration_vocab_frozen_matches_code() -> None:
    """Миграция держит копию словарей (код приложения она не импортирует); расхождение с
    `moderation.py` значит, что бэкфилл отсеял бы валидное значение как мусор."""
    assert dict(MIGRATION.VOCAB) == {k: tuple(v) for k, v in mod._ATTR_ENUMS.items()}
    assert tuple(MIGRATION.STYLE_TAGS) == tuple(mod._STYLE_TAGS)
    assert tuple(MIGRATION.KIDS_GENDERS) == tuple(mod.KIDS_GENDERS)
    assert frozenset(MIGRATION.KIDS_GENDER_ATOMICS) == mod._KIDS_GENDER_ATOMICS
    assert MIGRATION.MAX_STYLE_TAGS == mod._MAX_STYLE_TAGS
    assert MIGRATION.MIN_CONFIDENCE == MIN_CONFIDENCE
    from app.services.item_features import ADULT_APPAREL_GROUPS, ITEM_FEATURES_VERSION

    assert tuple(MIGRATION.ADULT_APPAREL_GROUPS) == ADULT_APPAREL_GROUPS
    assert MIGRATION.FEATURES_VERSION == ITEM_FEATURES_VERSION


# ── модерация пишет признаки ────────────────────────────────────────────────────────────────


class _FixedProvider:
    def __init__(self, result: ModerationResult) -> None:
        self.result = result

    async def moderate(self, **_: Any) -> ModerationResult:
        return self.result


def _approved(**kw: Any) -> ModerationResult:
    return ModerationResult(
        approved=True,
        condition=ItemCondition.GOOD,
        confidence_category=0.95,
        confidence_condition=0.95,
        visible_item_count=1,
        **kw,
    )


async def _pending(
    sm: async_sessionmaker[AsyncSession],
    *,
    key: str = "TOPS_TSHIRTS",
    group: str = "TOPS",
    size: ItemSize | None = None,
) -> int:
    async with sm() as s, s.begin():
        owner, cid = await _owner_and_category(s, key=key, group=group)
        item = Item(
            owner_id=owner,
            category_id=cid,
            photos=["items/x.jpg"],
            title="Вещь",
            status=ItemStatus.PENDING,
            size=size,
        )
        s.add(item)
        await s.flush()
        return item.id


async def _features(sm: async_sessionmaker[AsyncSession], item_id: int) -> ItemFeatures | None:
    async with sm() as s:
        return await s.get(ItemFeatures, item_id)


async def test_moderation_verdict_writes_features(sm: async_sessionmaker[AsyncSession]) -> None:
    item_id = await _pending(sm, size=ItemSize.APPAREL_44)
    await process_item_moderation(
        sm, item_id, _FixedProvider(_approved(visual_attrs=dict(_FULL_BLOCK))), threshold=0.8
    )
    row = await _features(sm, item_id)
    assert row is not None
    assert row.color_primary == "RED" and row.style_tags == ["CASUAL", "BOLD"]
    assert row.size_code == "APPAREL_44" and row.source == SOURCE_MODERATION
    assert row.low_confidence is False


async def test_repass_without_axes_keeps_color_and_picks_up_new_size(
    sm: async_sessionmaker[AsyncSession],
) -> None:
    """Проход без осей (стаб, обрезанный ответ) прошлый блок в мете не стирает — и строка
    признаков тоже: она пересчитывается из ИТОГОВОЙ меты. Размер берётся свежий."""
    item_id = await _pending(sm)
    await process_item_moderation(
        sm, item_id, _FixedProvider(_approved(visual_attrs=dict(_FULL_BLOCK))), threshold=0.8
    )
    async with sm() as s, s.begin():
        await s.execute(
            update(Item)
            .where(Item.id == item_id)
            .values(status=ItemStatus.PENDING, size=ItemSize.APPAREL_48)
        )
    await process_item_moderation(sm, item_id, _FixedProvider(_approved()), threshold=0.8)
    row = await _features(sm, item_id)
    assert row is not None and row.color_primary == "RED" and row.size_code == "APPAREL_48"


async def test_writer_removes_row_when_nothing_left(sm: async_sessionmaker[AsyncSession]) -> None:
    item_id = await _pending(sm, size=ItemSize.APPAREL_44)
    async with sm() as s, s.begin():
        item = await s.get(Item, item_id)
        assert item is not None
        await write_item_features(s, item, source=SOURCE_MODERATION)
    assert await _features(sm, item_id) is not None
    async with sm() as s, s.begin():
        item = await s.get(Item, item_id)
        assert item is not None
        item.size = None
        await s.flush()
        assert await write_item_features(s, item, source=SOURCE_MODERATION) is None
    assert await _features(sm, item_id) is None


async def test_low_confidence_verdict_is_stored_but_flagged(
    sm: async_sessionmaker[AsyncSession],
) -> None:
    item_id = await _pending(sm)
    block = {**_FULL_BLOCK, "attrs_confidence": 0.3}
    await process_item_moderation(
        sm, item_id, _FixedProvider(_approved(visual_attrs=block)), threshold=0.8
    )
    row = await _features(sm, item_id)
    assert row is not None and row.color_primary == "RED"  # хранится — чтобы мерить модель
    assert row.low_confidence is True and row.color_confidence == pytest.approx(0.3)


def test_writer_kids_gender_only_for_kids_apparel_category() -> None:
    meta = {"kids_gender": "GIRL"}
    f = features_from(meta, None, "KIDS_DRESSES")
    assert f is not None and f["kids_gender"] == "GIRL"
    # Взрослая категория, детские игрушки и неизвестный атомик — пол вещи не пишется.
    for atomic in ("DRESSES_DRESSES", "KIDS_TOYS", None):
        assert features_from(meta, None, atomic) is None


async def test_recategorized_to_adult_drops_kids_gender(
    sm: async_sessionmaker[AsyncSession],
) -> None:
    """Ключ `kids_gender` в мете переживает проходы (мета мёржится). Детское платье, перенесённое
    правкой во взрослые «Платья» (D-107), после ремодерации без оси теряет пол в признаках —
    иначе он утёк бы во взрослую линию."""
    item_id = await _pending(sm, key="KIDS_DRESSES", group="KIDS")
    kids = _approved(visual_attrs=dict(_FULL_BLOCK), meta={"kids_gender": "GIRL"})
    await process_item_moderation(sm, item_id, _FixedProvider(kids), threshold=0.8)
    row = await _features(sm, item_id)
    assert row is not None and row.kids_gender == "GIRL"

    async with sm() as s, s.begin():
        adult = Category(
            key="DRESSES_DRESSES", name="Платья", base_price_points=6, group_key="DRESSES"
        )
        s.add(adult)
        await s.flush()
        await s.execute(
            update(Item)
            .where(Item.id == item_id)
            .values(status=ItemStatus.PENDING, category_id=adult.id)
        )
    await process_item_moderation(sm, item_id, _FixedProvider(_approved()), threshold=0.8)
    async with sm() as s:
        item = await s.get(Item, item_id)
        assert item is not None and item.moderation_meta["kids_gender"] == "GIRL"  # мета помнит
    row = await _features(sm, item_id)
    assert row is not None and row.kids_gender is None and row.color_primary == "RED"


async def test_verdict_survives_missing_features_table(
    sm: async_sessionmaker[AsyncSession],
) -> None:
    """Воркер на новом коде раньше миграции (её катит только API): вердикт обязан записаться,
    признаки — пропуститься. Любая другая ошибка писателя по-прежнему роняет транзакцию."""
    item_id = await _pending(sm)
    async with sm() as s, s.begin():
        await s.execute(text("ALTER TABLE item_features RENAME TO item_features_gone"))
    try:
        await process_item_moderation(
            sm, item_id, _FixedProvider(_approved(visual_attrs=dict(_FULL_BLOCK))), threshold=0.8
        )
        async with sm() as s:
            item = await s.get(Item, item_id)
            assert item is not None and item.status == ItemStatus.ACTIVE
            assert item.moderation_meta["visual_attrs"]["color_primary"] == "RED"
    finally:
        async with sm() as s, s.begin():
            await s.execute(text("ALTER TABLE item_features_gone RENAME TO item_features"))
    assert await _features(sm, item_id) is None


# ── снимок семьи цвета в журнал решений ─────────────────────────────────────────────────────


@pytest.mark.parametrize(("conf", "expected"), [(0.9, "RED"), (0.3, None)])
async def test_swipe_snapshots_confident_color_family(
    api: httpx.AsyncClient,
    sm: async_sessionmaker[AsyncSession],
    monkeypatch: pytest.MonkeyPatch,
    conf: float,
    expected: str | None,
) -> None:
    monkeypatch.setattr(get_settings(), "feed_signals_enabled", True)
    item_id = await _pending(sm)
    await process_item_moderation(
        sm,
        item_id,
        _FixedProvider(_approved(visual_attrs={**_FULL_BLOCK, "attrs_confidence": conf})),
        threshold=0.8,
    )
    async with sm() as s, s.begin():
        taker = User(phone="+79995550001")
        s.add(taker)
        await s.flush()
        taker_id = taker.id
    r = await api.post(
        "/swipes/left",
        json={"item_id": item_id, "dwell_ms": 900},
        headers={"Authorization": f"Bearer {create_access_token(taker_id)}"},
    )
    assert r.status_code == 204, r.text
    async with sm() as s:
        rows = (await s.scalars(select(ItemInteraction))).all()
    assert len(rows) == 1
    assert rows[0].color_family == expected


# ── kids_gender ──────────────────────────────────────────────────────────────────────────────


def test_kids_gender_atomics_are_kids_apparel() -> None:
    kids = {key for key, _n, _p, _s in _ATOMICS["KIDS"]}
    assert kids >= _KIDS_GENDER_ATOMICS
    assert {"KIDS_TOYS", "KIDS_TOYS_SETS", "KIDS_BOOKS", "KIDS_ACCESSORIES"}.isdisjoint(
        _KIDS_GENDER_ATOMICS
    )
    assert kids - _KIDS_GENDER_ATOMICS == {
        "KIDS_TOYS",
        "KIDS_TOYS_SETS",
        "KIDS_BOOKS",
        "KIDS_ACCESSORIES",
    }


def test_branch_for_without_flag_is_untouched() -> None:
    for key in (*_KIDS_GENDER_ATOMICS, "BOTTOMS_JEANS", "KIDS_ACCESSORIES", ""):
        assert branch_for(key) is ADULT_BRANCH
    assert branch_for("KIDS_TOYS") is KIDS_BRANCH


def test_branch_for_with_flag_only_kids_apparel() -> None:
    for key in _KIDS_GENDER_ATOMICS:
        assert branch_for(key, kids_gender=True) is ADULT_KIDS_GENDER_BRANCH
    for key in ("BOTTOMS_JEANS", "DRESSES_DRESSES", "KIDS_ACCESSORIES", "", "UNKNOWN"):
        assert branch_for(key, kids_gender=True) is ADULT_BRANCH
    for key in ("KIDS_TOYS", "KIDS_TOYS_SETS", "KIDS_BOOKS"):
        assert branch_for(key, kids_gender=True) is KIDS_BRANCH


def test_adult_prompt_untouched_by_kids_gender() -> None:
    """Вариант с осью = взрослый промпт + один довесок перед «верни JSON»; всё остальное —
    байт в байт. Взрослая ветка по-прежнему несёт прежние объекты."""
    assert ADULT_BRANCH.prompt is _GEMINI_PROMPT and ADULT_BRANCH.schema is _GEMINI_SCHEMA
    assert ADULT_BRANCH.tool is _ANTHROPIC_TOOL and not ADULT_BRANCH.kids_gender
    assert "kids_gender" not in _GEMINI_PROMPT
    assert "kids_gender" not in _GEMINI_SCHEMA["properties"]
    variant = ADULT_KIDS_GENDER_BRANCH.prompt
    tail = "Верни СТРОГО JSON по заданной схеме."
    head = _GEMINI_PROMPT[: -len(tail)]
    assert variant.startswith(head) and variant.endswith(tail)
    assert "kids_gender" in variant[len(head) :]
    v_props = ADULT_KIDS_GENDER_BRANCH.schema["properties"]
    assert {k: v for k, v in v_props.items() if k != "kids_gender"} == _GEMINI_SCHEMA["properties"]
    assert list(v_props)[-1] == "kids_gender"  # последним ключом: вердикт фиксируется раньше
    assert ADULT_KIDS_GENDER_BRANCH.name == "adult"  # фильтр аудита по ветке детское не теряет
    # Промпт форматируется без KeyError (в довеске нет фигурных скобок).
    assert "'KIDS'" in variant.format(hint="KIDS", focus="")


def test_kids_gender_prompt_is_about_the_item_not_the_child() -> None:
    """Условие license/legal-гейтов: пол читается по вещи; ребёнок в кадре — не признак."""
    addendum = mod._KIDS_GENDER_PROMPT
    assert "ребёнок в кадре" in addendum and "UNCLEAR" in addendum
    tool_enum = ADULT_KIDS_GENDER_BRANCH.tool["input_schema"]["properties"]["kids_gender"]["enum"]
    assert tool_enum == ["GIRL", "BOY", "UNISEX", "UNCLEAR", None]  # null — «вещь не детская»


def _payload(**extra: Any) -> dict[str, Any]:
    return {
        "is_clothing": True,
        "condition": "GOOD",
        "category_confidence": 0.9,
        "condition_confidence": 0.9,
        "prohibited": False,
        "needs_review": False,
        "defect_flags": [],
        **extra,
    }


@pytest.mark.parametrize(("raw", "expected"), [("GIRL", "GIRL"), ("girl", None), (3, None)])
def test_parser_reads_kids_gender_only_on_its_branch(raw: Any, expected: str | None) -> None:
    kg = _parse_gemini_payload("m", _payload(kids_gender=raw), branch=ADULT_KIDS_GENDER_BRANCH)
    assert kg.kids_gender == expected
    assert "kids_gender" in kg.meta and kg.meta["kids_gender"] == expected  # «спросили»
    adult = _parse_gemini_payload("m", _payload(kids_gender="GIRL"), branch=ADULT_BRANCH)
    assert adult.kids_gender is None and "kids_gender" not in adult.meta  # «не спрашивали»


def test_kids_gender_on_rejected_verdict_too() -> None:
    """Как пол D-104: ось едет и на реджекте — иначе долю заполнения не измерить честно."""
    r = _parse_gemini_payload(
        "m", _payload(prohibited=True, kids_gender="BOY"), branch=ADULT_KIDS_GENDER_BRANCH
    )
    assert not r.approved and r.kids_gender == "BOY"


async def test_flag_reaches_the_wire_and_item_features(
    sm: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Сквозняком: флаг из настроек → провайдер выбирает вариант → в тул уходит ось → ответ
    модели доезжает до `item_features.kids_gender`. Сеть подменена."""
    sent: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        sent.append(body)
        payload = _payload(
            detected_group="KIDS",
            category_consistent=True,
            declared_group_match="main_match",
            declared_match_confidence=0.9,
            visible_item_count=1,
            items_matching_declared_category=1,
            item_count_confidence=0.9,
            presentation_quality=0.7,
            photo_issues=[],
            color_primary="PINK",
            attrs_confidence=0.9,
        )
        if "kids_gender" in body["tools"][0]["input_schema"]["properties"]:
            payload["kids_gender"] = "GIRL"
        return httpx.Response(
            200,
            json={"content": [{"type": "tool_use", "name": "report_moderation", "input": payload}]},
        )

    def fake_client(timeout: float, *, follow_redirects: bool = True) -> httpx.AsyncClient:
        return httpx.AsyncClient(transport=httpx.MockTransport(handler))

    monkeypatch.setattr(mod, "foreign_client", fake_client)
    monkeypatch.setattr(get_settings(), "moderation_kids_gender", True)
    storage = MemoryStorageProvider()
    await storage.put("items/x.jpg", b"jpeg", "image/jpeg")
    provider = mod.AnthropicModerationProvider(
        api_key="k", endpoint="https://x", model_id="m", timeout_sec=5, no_train=True,
        storage=storage,
    )  # fmt: skip
    item_id = await _pending(sm, key="KIDS_DRESSES", group="KIDS")
    await process_item_moderation(sm, item_id, provider, threshold=0.8)

    assert sent and all("kids_gender" in b["tools"][0]["input_schema"]["properties"] for b in sent)
    row = await _features(sm, item_id)
    assert row is not None and row.kids_gender == "GIRL" and row.color_primary == "PINK"


# ── vision-регресс: сухой режим ─────────────────────────────────────────────────────────────


def _jpeg(color: tuple[int, int, int]) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (64, 64), color).save(buf, format="JPEG")
    return buf.getvalue()


def _manifest(tmp_path: Path) -> Path:
    cases = [
        ("kids-dress", "KIDS_DRESSES", (250, 120, 180), "GIRL"),
        ("kids-boots", "KIDS_FOOTWEAR", (40, 40, 40), "UNISEX"),
        ("jeans", "BOTTOMS_JEANS", (20, 40, 120), None),
        ("teddy", "KIDS_TOYS", (150, 100, 50), None),
    ]
    entries = []
    for cid, atomic, color, gender in cases:
        (tmp_path / f"{cid}.jpg").write_bytes(_jpeg(color))
        entry: dict[str, Any] = {"id": cid, "photos": [f"{cid}.jpg"], "atomic": atomic}
        if gender:
            entry["expect_kids_gender"] = gender
            entry["mock_kids_gender"] = gender
        entries.append(entry)
    path = tmp_path / "cases.json"
    path.write_text(json.dumps(entries), encoding="utf-8")
    return path


async def test_vision_regress_dry_run_no_network_no_degradation(tmp_path: Path) -> None:
    cases = REGRESS.load_manifest(_manifest(tmp_path))
    before = get_settings().moderation_kids_gender
    result = await REGRESS.run_cases(cases)
    assert get_settings().moderation_kids_gender == before  # флаг вернули как был

    assert result["live"] is False
    assert result["http_calls"] == 2 * len(cases)  # все вызовы ушли в мок, ни одного в сеть
    off, on = result["variants"]["off"], result["variants"]["on"]
    assert REGRESS.compare_rows(off, on) == []
    assert all(not r["kids_gender_asked"] for r in off)  # без флага ось не спрашивается нигде
    fill = REGRESS.kids_gender_fill(on, cases)
    assert fill["kids_cases"] == 2 and fill["asked"] == 2 and fill["filled"] == 2
    assert fill["correct"] == 2 and fill["leaked_to_adult"] == 0
    assert REGRESS._report([], fill) == 0
    jeans = next(r for r in on if r["id"] == "jeans")
    assert jeans["price"] is not None and jeans["condition"] == "GOOD"


def test_vision_regress_flags_verdict_and_price_drift() -> None:
    a = [{"id": "x", "atomic": "BOTTOMS_JEANS", "approved": True, "condition": "GOOD", "price": 7}]
    b = [
        {"id": "x", "atomic": "BOTTOMS_JEANS", "approved": False, "condition": None, "price": None}
    ]
    diffs = REGRESS.compare_rows(a, b)
    assert {d["field"] for d in diffs} == {"approved", "condition", "price"}
    assert REGRESS._report(diffs, None) == 1


def test_vision_regress_low_fill_fails() -> None:
    rows = [
        {"id": "a", "atomic": "KIDS_DRESSES", "kids_gender": "UNCLEAR", "kids_gender_asked": True},
        {"id": "b", "atomic": "KIDS_TOPS", "kids_gender": "GIRL", "kids_gender_asked": True},
    ]
    fill = REGRESS.kids_gender_fill(rows)
    assert fill["fill_rate"] == pytest.approx(0.5)
    assert REGRESS._report([], fill) == 1


def test_vision_regress_manifest_rejects_unknown_atomic(tmp_path: Path) -> None:
    (tmp_path / "a.jpg").write_bytes(_jpeg((0, 0, 0)))
    path = tmp_path / "m.json"
    path.write_text(json.dumps([{"id": "a", "photos": ["a.jpg"], "atomic": "NOPE"}]))
    with pytest.raises(ValueError, match="атомик"):
        REGRESS.load_manifest(path)


# ── backfill_neuro ──────────────────────────────────────────────────────────────────────────


async def test_backfill_phase1_writes_features_and_sync_fills_gaps(
    sm: async_sessionmaker[AsyncSession],
) -> None:
    from app.scripts.backfill_neuro import run_backfill

    async with sm() as s, s.begin():
        owner, cid = await _owner_and_category(s)
        fresh = Item(
            owner_id=owner, category_id=cid, photos=["items/a.jpg"], title="Вещь",
            status=ItemStatus.ACTIVE,
        )  # fmt: skip
        # Блок есть, строки признаков нет (миграцию катили до того, как блок появился).
        orphan = Item(
            owner_id=owner, category_id=cid, photos=["items/b.jpg"], title="Вещь",
            status=ItemStatus.ACTIVE, moderation_meta={"visual_attrs": dict(_FULL_BLOCK)},
        )  # fmt: skip
        s.add_all([fresh, orphan])
        await s.flush()
        fresh_id, orphan_id = fresh.id, orphan.id

    storage = MemoryStorageProvider()
    await storage.put("items/a.jpg", b"jpeg", "image/jpeg")

    async def fake_attrs(_settings: Any, _b64: str, _mime: str) -> dict[str, Any]:
        return {**_FULL_BLOCK, "color_primary": "GREEN"}

    summary = await run_backfill(
        sm, storage, get_settings(), limit=10, sleep_sec=0, attrs_call=fake_attrs
    )
    assert summary.features_pending == 1  # orphan (fresh ещё без блока)
    fresh_row, orphan_row = await _features(sm, fresh_id), await _features(sm, orphan_id)
    assert fresh_row is not None and fresh_row.color_primary == "GREEN"
    assert fresh_row.source == "backfill"
    assert orphan_row is not None and orphan_row.color_primary == "RED"
    assert summary.coverage_total == 2 and summary.coverage_with_color == 2


async def test_backfill_features_sync_runs_in_batches(
    sm: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Фаза 5 пачками под локом строк: все вещи без строки признаков дописаны, лишних нет."""
    from app.scripts import backfill_neuro

    monkeypatch.setattr(backfill_neuro, "_FEATURES_BATCH", 2)
    async with sm() as s, s.begin():
        owner, cid = await _owner_and_category(s)
        items = [
            Item(
                owner_id=owner, category_id=cid, photos=["items/a.jpg"], title="Вещь",
                status=ItemStatus.ACTIVE,
                moderation_meta={"visual_attrs": {**_FULL_BLOCK, "color_primary": color}},
            )
            for color in ("RED", "BLUE", "GREEN", "PINK", "BLACK")
        ]  # fmt: skip
        s.add_all(items)
        await s.flush()
        ids = [i.id for i in items]
    summary = backfill_neuro.BackfillSummary()
    await backfill_neuro._features_sync_pass(sm, summary, resync=False)
    assert summary.features_written == 5
    async with sm() as s:
        rows = (await s.scalars(select(ItemFeatures).order_by(ItemFeatures.item_id))).all()
    assert [r.item_id for r in rows] == ids
    assert [r.color_primary for r in rows] == ["RED", "BLUE", "GREEN", "PINK", "BLACK"]
