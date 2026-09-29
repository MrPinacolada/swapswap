"""Атрибуты товара Shop (план ленты 25.09, Ф3): запрос a{pid} в партии `shop_frames`, признаки
`shop_product_features`, запасной путь цвета из фида, снос по магазину. Что заперто тестами:

1. СОСТАВ ЗАПРОСА (license п. 1–2): только название, ключ категории и один кадр; ни ссылок, ни
   магазина, ни пользователей; тул — только enum'ы и числа, полей о человеке нет. То же для p и b.
2. ОТВЕТ: оси независимы, мусор по оси — None по ней; пустой ответ — попытка; пол вещи только у
   детской категории.
3. ОЧЕРЕДЬ: отбор в SQL, подпись набора кадров в SQL = `srcs_signature`; порядок магазинов;
   выключенные окружением / по магазину / снесённые магазины не берутся; актуальный ответ и
   исчерпанные попытки не берутся; сменившийся набор кадров — снова кандидат.
4. БЮДЖЕТ: атрибуты только при бюджете CRM > 0 и ПЕРВЫМИ; рамки бит в бит прежние.
5. СБОР: ответ → строка `sonnet` + кэш; перестановка кадров атрибуты не гасит; кэш по картинке
   отвечает без запроса; партия удаляется у Anthropic.
6. ФИД: семья цвета по слову с доверием 0,55 и множителем 0,6; Sonnet всегда вытесняет фид;
   выключатель запасного пути; доля каталога с цветом до Sonnet.
7. СНОС и уборка кэша (license п. 4).
"""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
from sqlalchemy import select, text, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings, get_settings
from app.models.enums import ShopNetwork, ShopProductStatus
from app.models.shop import ShopFrameBatch, ShopProduct, ShopStore
from app.models.shop_product_features import ShopAttrCache, ShopProductFeatures
from app.services import money_tables, shop_features, shop_frames
from app.services.shop_frames import (
    ATTR_TOOL,
    ATTRS_VERSION,
    attr_frame,
    build_attr_request,
    build_box_request,
    build_request,
    collect_batches,
    parse_attr_result,
    pick_attr_candidates,
    srcs_signature,
    submit_batch,
)
from app.services.storage import MemoryStorageProvider
from tests.test_shop_frames import FakeBatches, _fetch, _jpeg, _product, _settings

SM = async_sessionmaker[AsyncSession]

A, B, C = "https://cdn.example/a.jpg", "https://cdn.example/b.jpg", "https://cdn.example/c.jpg"


class DeletingBatches(FakeBatches):
    """Фейк Batches, который ещё и помнит DELETE собранных партий."""

    def __init__(self) -> None:
        super().__init__()
        self.deleted: list[str] = []

    def handler(self, request: httpx.Request) -> httpx.Response:
        if request.method == "DELETE" and request.url.path.startswith("/v1/messages/batches/"):
            self.deleted.append(request.url.path.rsplit("/", 1)[-1])
            return httpx.Response(200, json={"type": "message_batch_deleted"})
        return super().handler(request)


def _attr_payload(**over: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "color_primary": "BLUE",
        "color_secondary": None,
        "color_confidence": 0.9,
        "print": "SOLID",
        "fit": "REGULAR",
        "length": "MIDI",
        "silhouette": "A_LINE",
        "material_look": "PLAIN",
        "style_tags": ["CASUAL"],
        "attrs_confidence": 0.8,
        "warmth": "MID",
        "kids_gender": None,
    }
    base.update(over)
    return base


def _attr_row(custom_id: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
    return {
        "custom_id": custom_id,
        "result": {
            "type": "succeeded",
            "message": {
                "stop_reason": "tool_use",
                "content": [
                    {
                        "type": "tool_use",
                        "name": ATTR_TOOL["name"],
                        "input": payload if payload is not None else _attr_payload(),
                    }
                ],
                "usage": {
                    "input_tokens": 900,
                    "output_tokens": 150,
                    "cache_read_input_tokens": 700,
                },
            },
        },
    }


async def _store(
    sm: SM, key: str, *, name: str = "Магазин", enabled: bool = True, **kw: Any
) -> int:
    async with sm() as s, s.begin():
        st = ShopStore(
            connector_key=key,
            network=ShopNetwork.ADMITAD,
            ready_for_feed=True,  # D-0.48: фикстура — выпущенный магазин
            external_id=key,
            name=name,
            enabled=enabled,
            **kw,
        )
        s.add(st)
        await s.flush()
        return st.id


async def _prod(sm: SM, store_id: int, key: str, pictures: list[Any], **kw: Any) -> int:
    async with sm() as s, s.begin():
        p = _product(pictures, store_id=store_id, external_key=key, **kw)
        s.add(p)
        await s.flush()
        return p.id


async def _budget(sm: SM, cents: int | None) -> None:
    async with sm() as s, s.begin():
        await money_tables.set_frames_budget_cents(s, cents)


async def _features(sm: SM, pid: int) -> ShopProductFeatures | None:
    async with sm() as s:
        return await s.get(ShopProductFeatures, pid)


def _attrs_on(monkeypatch: pytest.MonkeyPatch, **kw: Any) -> None:
    base: dict[str, Any] = {
        "shop_frames_stores": "",
        "shop_attrs_enabled": True,
        "shop_attrs_disabled_stores": "",
        "shop_disabled_connectors": "",
        "shop_attrs_max_per_batch": 400,
        "shop_attrs_store_priority": "admitad_sela,admitad_love_republic,admitad_ostin",
        "shop_color_feed_fallback": True,
    }
    base.update(kw)
    _settings(monkeypatch, **base)


def _text_fields(obj: Any) -> list[str]:
    """Все строки запроса, кроме base64 кадров."""
    out: list[str] = []
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k == "data":
                continue
            out.extend(_text_fields(v))
    elif isinstance(obj, list):
        for v in obj:
            out.extend(_text_fields(v))
    elif isinstance(obj, str):
        out.append(obj)
    return out


# ── 1. Состав запроса ─────────────────────────────────────────────────────────────────────────


def test_attr_request_carries_only_title_category_and_one_frame() -> None:
    req = build_attr_request(
        custom_id="a7",
        model="claude-sonnet-5",
        title="Платье миди https://evil.example/?erid=1&subid=2 синее",
        category_key="DRESSES_DRESSES",
        image_b64="QUJD",
    )
    assert req["custom_id"] == "a7"
    params = req["params"]
    assert set(params) == {"model", "max_tokens", "system", "tools", "tool_choice", "messages"}
    assert params["tool_choice"] == {"type": "tool", "name": ATTR_TOOL["name"]}
    # Статика кэшируется: одна инструкция с cache_control, тул тот же у всех запросов партии.
    assert params["system"][0]["cache_control"] == {"type": "ephemeral"}
    assert params["tools"] == [ATTR_TOOL]
    (msg,) = params["messages"]
    assert [c["type"] for c in msg["content"]] == ["image", "text"]
    assert msg["content"][0]["source"] == {
        "type": "base64",
        "media_type": "image/jpeg",
        "data": "QUJD",
    }
    user_text = msg["content"][1]["text"]
    assert "Платье миди" in user_text and "DRESSES_DRESSES" in user_text
    for field in _text_fields(req):
        low = field.lower()
        assert "http" not in low and "erid" not in low and "subid" not in low, field
    body = json.dumps(req, ensure_ascii=False)
    assert "user_id" not in body and "store" not in body.lower().replace("store's", "")


def test_rank_and_box_requests_carry_no_links() -> None:
    rank = build_request(
        custom_id="p1",
        model="m",
        title="Юбка",
        category_key="BOTTOMS_SKIRTS",
        store_name="Магазин",
        images=[("AAAA", "aaaa"), ("BBBB", "bbbb")],
    )
    box = build_box_request(
        custom_id="b1",
        model="m",
        title="Юбка",
        category_key="BOTTOMS_SKIRTS",
        image_b64="AAAA",
        size=(384, 576),
    )
    for req in (rank, box):
        for field in _text_fields(req):
            low = field.lower()
            assert "http" not in low and "erid" not in low and "subid" not in low, field
        assert "user_id" not in json.dumps(req)


def test_attr_tool_describes_only_the_item() -> None:
    schema = ATTR_TOOL["input_schema"]
    props = schema["properties"]
    assert set(props) == {
        "color_primary",
        "color_secondary",
        "color_confidence",
        "print",
        "fit",
        "length",
        "silhouette",
        "material_look",
        "style_tags",
        "attrs_confidence",
        "warmth",
        "kids_gender",
    }
    assert schema["required"] == list(props), "каждая ось обязательна (null — это ответ)"
    for name, spec in props.items():
        types = spec["type"] if isinstance(spec["type"], list) else [spec["type"]]
        if "string" in types:
            assert "enum" in spec, f"{name}: свободного текста в туле быть не должно"
        elif "array" in types:
            assert "enum" in spec["items"], name
        else:
            assert set(types) <= {"number", "null"}, name
    assert props["kids_gender"]["enum"] == ["GIRL", "BOY", "UNISEX", "UNCLEAR", None]
    # Цвет — из того же словаря, что у модерации Даром (один словарь на три ленты).
    from app.services.moderation import _COLORS_PRIMARY

    assert props["color_primary"]["enum"] == [*_COLORS_PRIMARY, None]


# ── 2. Ответ ──────────────────────────────────────────────────────────────────────────────────


def test_parse_attr_result_is_per_axis_and_rejects_empty() -> None:
    parsed = parse_attr_result(
        _attr_payload(
            print="ZEBRA", color_confidence=1.7, style_tags=["BOLD", "X", "CASUAL", "MINIMAL"]
        ),
        "DRESSES_DRESSES",
    )
    assert parsed is not None
    assert parsed["print"] is None, "мусор по одной оси гасит только её"
    assert parsed["color_primary"] == "BLUE" and parsed["color_confidence"] == 1.0
    assert parsed["style_tags"] == ["BOLD", "CASUAL"]
    assert parsed["warmth"] == "MID"
    # Уверенность в цвете без цвета не хранится.
    no_color = parse_attr_result(_attr_payload(color_primary=None), "DRESSES_DRESSES")
    assert no_color is not None and no_color["color_confidence"] is None
    # Пустой ответ (ни одной оси) — не результат, а попытка.
    empty = dict.fromkeys(_attr_payload())
    assert parse_attr_result(empty, "DRESSES_DRESSES") is None


def test_kids_gender_only_for_kids_categories() -> None:
    adult = parse_attr_result(_attr_payload(kids_gender="GIRL"), "DRESSES_DRESSES")
    kids = parse_attr_result(_attr_payload(kids_gender="GIRL"), "KIDS_DRESSES")
    junk = parse_attr_result(_attr_payload(kids_gender="WOMAN"), "KIDS_DRESSES")
    assert adult is not None and adult["kids_gender"] is None
    assert kids is not None and kids["kids_gender"] == "GIRL"
    assert junk is not None and junk["kids_gender"] is None


def test_attr_frame_is_own_colour_first_in_display_order(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(get_settings(), "shop_frames_min_confidence", 0.6)
    # Склейка Ostin: A, B — свой цвет, C — другой. Перестановка поставила C первым (чего
    # partition_by_head не допустил бы, но проверяем защиту и здесь) — берём B.
    prod = _product([A, B, C], attrs={"head_frames": 2})
    prod.frame_analysis = {"v": 2, "order": [C, B, A], "confidence": 0.9, "frames": {}}
    assert shop_frames.picture_src(attr_frame(prod)) == B
    # Без склейки — первый кадр порядка показа.
    plain = _product([A, B])
    plain.frame_analysis = {"v": 2, "order": [B, A], "confidence": 0.9, "frames": {}}
    assert shop_frames.picture_src(attr_frame(plain)) == B


# ── 3. Очередь ────────────────────────────────────────────────────────────────────────────────


async def test_sql_signature_equals_python_signature(sm: SM) -> None:
    store = await _store(sm, "admitad_sela")
    pictures = [
        "https://cdn.example/Ё-2.jpg",
        {"src": "https://cdn.example/a-1.jpg", "preview_key": "shop/1/x.jpg"},
        "https://cdn.example/B-3.jpg",
        {"src": "https://cdn.example/_z.jpg"},
    ]
    pid = await _prod(sm, store, "sig", pictures)
    async with sm() as s:
        sql_sig = (
            await s.execute(
                text(f"SELECT {shop_frames._SIG_SQL} FROM shop_products p WHERE p.id = :id"),  # noqa: S608
                {"id": pid},
            )
        ).scalar_one()
    assert sql_sig == srcs_signature(shop_frames.picture_srcs(pictures))


async def test_pick_attr_candidates_order_and_exclusions(
    sm: SM, monkeypatch: pytest.MonkeyPatch
) -> None:
    _attrs_on(
        monkeypatch,
        shop_disabled_connectors="admitad_sportmaster",
        shop_attrs_disabled_stores="admitad_off",
    )
    s = get_settings()
    ff = await _store(sm, "admitad_finn_flare")
    sela = await _store(sm, "admitad_sela")
    ostin = await _store(sm, "admitad_ostin")
    sport = await _store(sm, "admitad_sportmaster")  # выключен окружением, строка enabled
    off = await _store(sm, "admitad_off")  # атрибуты выключены по магазину
    purged = await _store(sm, "admitad_purged", ai_processing_disabled=True)
    hidden = await _store(sm, "admitad_hidden", enabled=False)
    now = datetime.now(UTC)
    ids = {
        "ff": await _prod(sm, ff, "ff", [A], first_seen_at=now),
        "sela_old": await _prod(sm, sela, "s1", [A], first_seen_at=now - timedelta(days=3)),
        "sela_new": await _prod(sm, sela, "s2", [A, B], first_seen_at=now),
        "ostin": await _prod(sm, ostin, "o1", [A], first_seen_at=now),
        "sold": await _prod(sm, sela, "s3", [A], status=ShopProductStatus.SOLD_OUT),
    }
    for store in (sport, off, purged, hidden):
        await _prod(sm, store, f"x{store}", [A])

    async with sm() as session:
        picked = [p.id for p in await pick_attr_candidates(session, s, 100)]
    assert picked == [ids["sela_new"], ids["sela_old"], ids["ostin"], ids["ff"]]

    async with sm() as session:
        assert [p.id for p in await pick_attr_candidates(session, s, 2)] == picked[:2]


async def test_current_sonnet_answer_and_exhausted_attempts_are_skipped(
    sm: SM, monkeypatch: pytest.MonkeyPatch
) -> None:
    _attrs_on(monkeypatch, shop_frames_max_attempts=2)
    s = get_settings()
    store = await _store(sm, "admitad_sela")
    done = await _prod(sm, store, "done", [A, B])
    feed_only = await _prod(sm, store, "feed", [A], attrs={"color": "Чёрный"})
    stale = await _prod(sm, store, "stale", [A, B])
    tired = await _prod(sm, store, "tired", [A])
    old_version = await _prod(sm, store, "oldv", [C])
    async with sm() as session, session.begin():
        for pid in (done, feed_only, stale, tired, old_version):
            prod = await session.get(ShopProduct, pid)
            assert prod is not None
            await shop_features.ensure_row(session, prod)
        await session.flush()
        sig = srcs_signature([A, B])
        for pid, row_sig in ((done, sig), (stale, srcs_signature([A]))):
            row = await session.get(ShopProductFeatures, pid)
            assert row is not None
            shop_features.apply_sonnet(
                row,
                _attr_payload(),
                sig=row_sig,
                cache_key=None,
                model="m",
                batch_id="b",
                version=ATTRS_VERSION,
            )
        row = await session.get(ShopProductFeatures, old_version)
        assert row is not None
        shop_features.apply_sonnet(
            row,
            _attr_payload(),
            sig=srcs_signature([C]),
            cache_key=None,
            model="m",
            batch_id="b",
            version=ATTRS_VERSION - 1,
        )
        row = await session.get(ShopProductFeatures, tired)
        assert row is not None
        shop_features.record_failure(row, sig=srcs_signature([A]), error="x")
        shop_features.record_failure(row, sig=srcs_signature([A]), error="x")
    async with sm() as session:
        picked = {p.id for p in await pick_attr_candidates(session, s, 100)}
    assert picked == {feed_only, stale, old_version}

    # Магазин сменил кадры у «уставшей» позиции — попытки на новый набор считаются заново.
    async with sm() as session, session.begin():
        await session.execute(
            update(ShopProduct).where(ShopProduct.id == tired).values(pictures=[B])
        )
    async with sm() as session:
        assert tired in {p.id for p in await pick_attr_candidates(session, s, 100)}
        # Явный список (пилот) берёт и размеченные.
        explicit = await pick_attr_candidates(session, s, 100, product_ids=[done])
        assert [p.id for p in explicit] == [done]


# ── 4. Бюджет и соседство с перестановкой/рамками ─────────────────────────────────────────────


async def _seed_mixed(sm: SM) -> dict[str, int]:
    sela = await _store(sm, "admitad_sela", name="SELA")
    return {
        "multi": await _prod(sm, sela, "m1", [A, B, C], title="Платье"),
        "single": await _prod(sm, sela, "m2", [A], title="Шапка"),
    }


async def test_attrs_need_a_crm_budget(sm: SM, monkeypatch: pytest.MonkeyPatch) -> None:
    """Env-режим (бюджета в CRM нет): перестановка и рамки как раньше, атрибутов нет."""
    _attrs_on(monkeypatch)
    await _seed_mixed(sm)
    fake = DeletingBatches()
    batch = await submit_batch(
        sm, MemoryStorageProvider(), get_settings(), fetch=_fetch, client=fake.client()
    )
    assert batch is not None
    assert not any(v.get("kind") == "attr" for v in batch.items.values())
    assert not any(r["custom_id"].startswith("a") for r in fake.created[0])


async def test_attrs_are_off_by_default_even_with_budget(
    sm: SM, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Гейт 25.09: бюджет кадров в CRM живёт отдельно от `SHOP_FEED_ENABLED`, поэтому дефолт
    env не должен слать фото мерчантов в Anthropic до sign-off license (D-155). Env-дефолт
    SHOP_ATTRS_ENABLED — false: при бюджете > 0 партия уходит без a{pid}."""
    assert Settings.model_fields["shop_attrs_enabled"].default is False
    _attrs_on(monkeypatch, shop_attrs_enabled=Settings.model_fields["shop_attrs_enabled"].default)
    await _seed_mixed(sm)
    await _budget(sm, 1000)
    fake = DeletingBatches()
    batch = await submit_batch(
        sm, MemoryStorageProvider(), get_settings(), fetch=_fetch, client=fake.client()
    )
    assert batch is not None  # кадры (p/b) идут, как шли
    assert not any(cid.startswith("a") for cid in batch.items)


async def test_budget_zero_or_attrs_off_sends_no_attrs(
    sm: SM, monkeypatch: pytest.MonkeyPatch
) -> None:
    _attrs_on(monkeypatch)
    await _seed_mixed(sm)
    fake = DeletingBatches()
    await _budget(sm, 0)
    assert (
        await submit_batch(
            sm, MemoryStorageProvider(), get_settings(), fetch=_fetch, client=fake.client()
        )
        is None
    )
    _attrs_on(monkeypatch, shop_attrs_enabled=False)
    await _budget(sm, 1000)
    batch = await submit_batch(
        sm, MemoryStorageProvider(), get_settings(), fetch=_fetch, client=fake.client()
    )
    assert batch is not None
    assert not any(v.get("kind") == "attr" for v in batch.items.values())


async def test_attrs_go_first_in_the_budget(sm: SM, monkeypatch: pytest.MonkeyPatch) -> None:
    """Бюджета хватает на атрибуты, но не на перестановку: уходят только a{pid}."""
    # Ставки ×10, как в бюджетном тесте кадров: иначе центовая гранулярность бюджета не даёт
    # выразить «два атрибута и половину перестановки».
    _attrs_on(monkeypatch, cost_neuro_in_usd_mtok=30.0, cost_neuro_out_usd_mtok=150.0)
    ids = await _seed_mixed(sm)
    s = get_settings()
    attr_usd = shop_frames.estimate_attr_usd(s)
    pos_usd = shop_frames.estimate_position_usd(s)
    assert attr_usd < pos_usd, "предпосылка теста: атрибут дешевле перестановки"
    cents = int((2 * attr_usd + 0.5 * pos_usd) * 100) + 1
    await _budget(sm, cents)
    fake = DeletingBatches()
    batch = await submit_batch(sm, MemoryStorageProvider(), s, fetch=_fetch, client=fake.client())
    assert batch is not None
    kinds = {cid[0] for cid in batch.items}
    assert kinds == {"a"}, batch.items
    assert {v["product_id"] for v in batch.items.values()} == {ids["multi"], ids["single"]}
    # Потолок атрибутов на партию.
    async with sm() as session, session.begin():
        await session.execute(update(ShopFrameBatch).values(status="ended"))
        await session.execute(text("DELETE FROM shop_frame_batches"))
    _attrs_on(
        monkeypatch,
        shop_attrs_max_per_batch=1,
        cost_neuro_in_usd_mtok=30.0,
        cost_neuro_out_usd_mtok=150.0,
    )
    await _budget(sm, 10_000)
    batch = await submit_batch(sm, MemoryStorageProvider(), s, fetch=_fetch, client=fake.client())
    assert batch is not None
    assert sum(1 for cid in batch.items if cid.startswith("a")) == 1


async def test_spent_counts_prompt_cache_tokens(sm: SM, monkeypatch: pytest.MonkeyPatch) -> None:
    """Чтение кэша промпта — 0,1 ставки входа, запись — 1,25; `input_tokens` их не включает."""
    _attrs_on(monkeypatch)
    s = get_settings()
    async with sm() as session, session.begin():
        session.add(
            ShopFrameBatch(
                batch_id="b-cache",
                model="m",
                status="ended",
                items={},
                usage={"in": 1000, "out": 100, "cache_read": 20_000, "cache_write": 2_000},
            )
        )
    async with sm() as session:
        spent = await shop_frames.spent_today_usd(session, s)
    expected = shop_frames.batch_usd(s, 1000 + 2_000 + 2_500, 100)
    assert spent == pytest.approx(expected)


async def test_box_requests_are_bit_for_bit_unchanged_by_attrs(
    sm: SM, monkeypatch: pytest.MonkeyPatch
) -> None:
    _attrs_on(monkeypatch, shop_attrs_enabled=False)
    ids = await _seed_mixed(sm)
    await _budget(sm, 10_000)
    storage = MemoryStorageProvider()

    async def _boxes(fake: DeletingBatches) -> dict[str, Any]:
        batch = await submit_batch(
            sm,
            storage,
            get_settings(),
            fetch=_fetch,
            client=fake.client(),
            product_ids=[ids["single"]],
        )
        assert batch is not None
        async with sm() as session, session.begin():
            await session.execute(text("DELETE FROM shop_frame_batches"))
        return {r["custom_id"]: r for r in fake.created[-1] if r["custom_id"].startswith("b")}

    without = await _boxes(DeletingBatches())
    _attrs_on(monkeypatch, shop_attrs_enabled=True)
    fake = DeletingBatches()
    with_attrs = await _boxes(fake)
    assert without and json.dumps(without, sort_keys=True) == json.dumps(with_attrs, sort_keys=True)
    assert any(r["custom_id"].startswith("a") for r in fake.created[-1])


# ── 5. Сбор ───────────────────────────────────────────────────────────────────────────────────


async def _submit_attrs_only(sm: SM, fake: DeletingBatches, **kw: Any) -> ShopFrameBatch:
    batch = await submit_batch(
        sm,
        MemoryStorageProvider(),
        get_settings(),
        fetch=_fetch,
        client=fake.client(),
        kinds={"attr"},
        **kw,
    )
    assert batch is not None
    return batch


async def test_collect_writes_sonnet_row_cache_and_deletes_the_batch(
    sm: SM, monkeypatch: pytest.MonkeyPatch
) -> None:
    _attrs_on(monkeypatch)
    ids = await _seed_mixed(sm)
    await _budget(sm, 10_000)
    fake = DeletingBatches()
    batch = await _submit_attrs_only(sm, fake)
    fake.status_payload = {
        "processing_status": "ended",
        "results_url": "https://api.example/results",
    }
    fake.result_rows = [
        _attr_row(f"a{ids['multi']}"),
        _attr_row(f"a{ids['single']}", dict.fromkeys(_attr_payload())),  # пустой ответ
    ]
    summary = await collect_batches(sm, get_settings(), client=fake.client())
    assert summary["ended"] == 1
    assert fake.deleted == [batch.batch_id], "собранная партия удаляется у Anthropic"

    row = await _features(sm, ids["multi"])
    assert row is not None and row.source == "sonnet"
    assert (row.color_primary, row.color_confidence, row.warmth) == ("BLUE", 0.9, "MID")
    assert row.sig == srcs_signature([A, B, C]) and row.version == ATTRS_VERSION
    empty = await _features(sm, ids["single"])
    assert empty is not None and empty.source == "feed" and empty.attempts == 1

    async with sm() as s:
        cached = await s.get(ShopAttrCache, row.cache_key)
        stored = await s.scalar(select(ShopFrameBatch))
    assert cached is not None and cached.attrs["color_primary"] == "BLUE"
    assert cached.store_ids == [row.store_id]
    assert stored is not None and stored.counts is not None and stored.counts["attrs"] == 1
    assert stored.usage is not None and stored.usage["cache_read"] == 1400


async def test_reordering_frames_does_not_void_attrs(
    sm: SM, monkeypatch: pytest.MonkeyPatch
) -> None:
    _attrs_on(monkeypatch)
    ids = await _seed_mixed(sm)
    await _budget(sm, 10_000)
    fake = DeletingBatches()
    await _submit_attrs_only(sm, fake, product_ids=[ids["multi"]])
    fake.status_payload = {
        "processing_status": "ended",
        "results_url": "https://api.example/results",
    }
    fake.result_rows = [_attr_row(f"a{ids['multi']}")]
    await collect_batches(sm, get_settings(), client=fake.client())
    # Пришла перестановка кадров (p{pid}) — набор тот же, порядок другой.
    async with sm() as s, s.begin():
        await s.execute(
            update(ShopProduct)
            .where(ShopProduct.id == ids["multi"])
            .values(frame_analysis={"v": 2, "order": [C, A, B], "confidence": 0.9, "frames": {}})
        )
    async with sm() as s:
        picked = {p.id for p in await pick_attr_candidates(s, get_settings(), 100)}
        prod = await s.get(ShopProduct, ids["multi"])
        row = await s.get(ShopProductFeatures, ids["multi"])
    assert ids["multi"] not in picked
    assert prod is not None
    got = shop_features.effective_color(row, prod)
    assert got is not None and (got.family, got.source) == ("BLUE", "sonnet")


async def test_changed_frames_discard_the_result(sm: SM, monkeypatch: pytest.MonkeyPatch) -> None:
    _attrs_on(monkeypatch)
    ids = await _seed_mixed(sm)
    await _budget(sm, 10_000)
    fake = DeletingBatches()
    await _submit_attrs_only(sm, fake, product_ids=[ids["multi"]])
    async with sm() as s, s.begin():
        await s.execute(
            update(ShopProduct).where(ShopProduct.id == ids["multi"]).values(pictures=[A, B])
        )
    fake.status_payload = {
        "processing_status": "ended",
        "results_url": "https://api.example/results",
    }
    fake.result_rows = [_attr_row(f"a{ids['multi']}")]
    await collect_batches(sm, get_settings(), client=fake.client())
    row = await _features(sm, ids["multi"])
    assert row is None or row.source == "feed"


async def test_image_cache_answers_duplicates_without_a_request(
    sm: SM, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Та же картинка у другого магазина под той же категорией — разметка из кэша, без запроса;
    магазин добавляется в происхождение записи."""
    _attrs_on(monkeypatch)
    ids = await _seed_mixed(sm)
    other = await _store(sm, "admitad_ostin")
    dup = await _prod(sm, other, "dup", [A, B, C], title="Платье")
    await _budget(sm, 10_000)
    fake = DeletingBatches()
    await _submit_attrs_only(sm, fake, product_ids=[ids["multi"]])
    fake.status_payload = {
        "processing_status": "ended",
        "results_url": "https://api.example/results",
    }
    fake.result_rows = [_attr_row(f"a{ids['multi']}")]
    await collect_batches(sm, get_settings(), client=fake.client())

    before = len(fake.created)
    batch = await submit_batch(
        sm,
        MemoryStorageProvider(),
        get_settings(),
        fetch=_fetch,
        client=fake.client(),
        kinds={"attr"},
        product_ids=[dup],
    )
    assert batch is None and len(fake.created) == before, "ответ из кэша — без партии"
    row = await _features(sm, dup)
    assert row is not None and row.source == "sonnet" and row.color_primary == "BLUE"
    assert row.sig == srcs_signature([A, B, C])
    async with sm() as s:
        cached = await s.get(ShopAttrCache, row.cache_key)
    first = await _features(sm, ids["multi"])
    assert first is not None and first.cache_key == row.cache_key
    assert cached is not None and sorted(cached.store_ids) == sorted([first.store_id, other])
    # Ключ кэша — хэш байтов кадра + категория.
    assert row.cache_key == f"{hashlib.sha256(_jpeg()).hexdigest()[:40]}:-"


async def test_dead_frame_is_an_attempt_not_an_eternal_head_of_queue(
    sm: SM, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Кадр не скачивается: запроса нет, но попытка засчитана; после потолка позиция уходит из
    очереди и не занимает место живых."""
    _attrs_on(monkeypatch, shop_frames_max_attempts=2)
    store = await _store(sm, "admitad_sela")
    dead = await _prod(sm, store, "dead", ["https://cdn.example/dead.png"])
    await _budget(sm, 10_000)
    fake = DeletingBatches()
    for _ in range(2):
        assert (
            await submit_batch(
                sm,
                MemoryStorageProvider(),
                get_settings(),
                fetch=_fetch,
                client=fake.client(),
                kinds={"attr"},
            )
            is None
        )
    assert fake.created == []
    row = await _features(sm, dead)
    assert row is not None and row.attempts == 2 and row.error == "frame unavailable"
    async with sm() as s:
        assert await pick_attr_candidates(s, get_settings(), 100) == []


# ── 6. Фид и правило источников ───────────────────────────────────────────────────────────────


async def test_feed_fallback_covers_the_catalog_until_sonnet(
    sm: SM, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Синтетический каталог как на деве 25.09: у 72 % карточек слово цвета в фиде (SELA и Love
    Republic без цвета). До Sonnet цвет есть ровно у них, с доверием 0,55 и множителем 0,6."""
    _attrs_on(monkeypatch)
    words = ["Черный", "200 black", "Бежевый", "101 cosmic blue", "Голубой", "темно-синий"]
    with_color = await _store(sm, "admitad_ostin")
    without = await _store(sm, "admitad_sela")
    for i in range(18):
        await _prod(sm, with_color, f"c{i}", [A], attrs={"color": words[i % len(words)]})
    for i in range(7):
        await _prod(sm, without, f"n{i}", [A])
    async with sm() as s, s.begin():
        assert await shop_features.refresh_store_feed(s, with_color) == 18
        assert await shop_features.refresh_store_feed(s, without) == 7
    async with sm() as s, s.begin():
        # Повтор без изменений ничего не пишет.
        assert await shop_features.refresh_store_feed(s, with_color) == 0
        cov = await shop_features.coverage(s)
    assert cov == {"active": 25, "color_sonnet": 0, "color_feed": 18, "no_color": 7, "no_row": 0}
    assert cov["color_feed"] / cov["active"] == pytest.approx(0.72)

    async with sm() as s:
        row = await s.scalar(
            select(ShopProductFeatures).where(ShopProductFeatures.feed_color == "BLUE").limit(1)
        )
    got = shop_features.effective_color(row)
    assert got is not None and (got.family, got.confidence, got.weight, got.source) == (
        "BLUE",
        0.55,
        0.6,
        "feed",
    )
    _attrs_on(monkeypatch, shop_color_feed_fallback=False)
    assert shop_features.effective_color(row) is None
    async with sm() as s:
        assert (await shop_features.coverage(s))["color_feed"] == 0


async def test_sonnet_always_displaces_feed(sm: SM, monkeypatch: pytest.MonkeyPatch) -> None:
    _attrs_on(monkeypatch)
    store = await _store(sm, "admitad_ostin")
    pid = await _prod(sm, store, "x", [A], attrs={"color": "Черный"})
    async with sm() as s, s.begin():
        await shop_features.refresh_store_feed(s, store)
    async with sm() as s, s.begin():
        row = await s.get(ShopProductFeatures, pid)
        assert row is not None
        shop_features.apply_sonnet(
            row,
            _attr_payload(color_primary=None, color_confidence=None),
            sig=srcs_signature([A]),
            cache_key=None,
            model="m",
            batch_id="b",
            version=ATTRS_VERSION,
        )
    async with sm() as s, s.begin():
        # Ночное снятие не возвращает строку на фид и не трогает ответ Sonnet.
        await s.execute(update(ShopProduct).where(ShopProduct.id == pid).values(price=12_000))
        await shop_features.refresh_store_feed(s, store)
    row = await _features(sm, pid)
    assert row is not None and row.source == "sonnet" and row.feed_color == "BLACK"
    assert row.price_band == 5
    assert shop_features.effective_color(row) is None, "Sonnet цвета не разглядел — фид молчит"

    async with sm() as s, s.begin():
        live = await s.get(ShopProductFeatures, pid)
        assert live is not None
        live.color_primary = "GREEN"
    async with sm() as s:
        sql_color = await s.scalar(
            select(shop_features.effective_color_sql()).where(ShopProductFeatures.product_id == pid)
        )
    assert sql_color == "GREEN"


def test_price_bands() -> None:
    assert [shop_features.price_band(p) for p in (None, 0, 999, 1000, 3499, 5999, 9999, 10000)] == [
        None,
        None,
        0,
        1,
        2,
        3,
        4,
        5,
    ]


async def test_feed_gender_comes_from_the_segment(sm: SM, monkeypatch: pytest.MonkeyPatch) -> None:
    _attrs_on(monkeypatch)
    store = await _store(sm, "admitad_ostin")
    girl = await _prod(sm, store, "g", [A], attrs={"branch": "kids", "audience": "GIRL"})
    adult = await _prod(sm, store, "w", [A], attrs={"branch": "women"})
    junk = await _prod(sm, store, "j", [A], attrs={"branch": "kids", "audience": "GIRLS"})
    async with sm() as s, s.begin():
        await shop_features.refresh_store_feed(s, store)
    assert (await _features(sm, girl)).feed_gender == "GIRL"  # type: ignore[union-attr]
    assert (await _features(sm, adult)).feed_gender is None  # type: ignore[union-attr]
    assert (await _features(sm, junk)).feed_gender is None  # type: ignore[union-attr]


# ── 7. Снос по магазину и уборка кэша ─────────────────────────────────────────────────────────


async def test_purge_store_wipes_derived_data_and_stops_requests(
    sm: SM, monkeypatch: pytest.MonkeyPatch
) -> None:
    _attrs_on(monkeypatch)
    ids = await _seed_mixed(sm)
    other = await _store(sm, "admitad_ostin")
    dup = await _prod(sm, other, "dup", [A, B, C], title="Платье")
    await _budget(sm, 10_000)
    fake = DeletingBatches()
    await _submit_attrs_only(sm, fake, product_ids=[ids["multi"]])
    fake.status_payload = {
        "processing_status": "ended",
        "results_url": "https://api.example/results",
    }
    fake.result_rows = [_attr_row(f"a{ids['multi']}")]
    await collect_batches(sm, get_settings(), client=fake.client())
    await submit_batch(  # дубль у второго магазина из кэша
        sm,
        MemoryStorageProvider(),
        get_settings(),
        fetch=_fetch,
        client=fake.client(),
        kinds={"attr"},
        product_ids=[dup],
    )
    async with sm() as s, s.begin():
        await s.execute(
            update(ShopProduct)
            .where(ShopProduct.id == ids["multi"])
            .values(frame_analysis={"v": 2, "order": [B, A, C], "confidence": 0.9, "frames": {}})
        )
    key = (await _features(sm, ids["multi"])).cache_key  # type: ignore[union-attr]

    async with sm() as s, s.begin():
        out = await shop_features.purge_store_derived(s, "admitad_sela")
    assert out["features_cleared"] == 1 and out["frames_cleared"] == 1
    async with sm() as s:
        prod = await s.get(ShopProduct, ids["multi"])
        row = await s.get(ShopProductFeatures, ids["multi"])
        cached = await s.get(ShopAttrCache, key)
        store = await s.scalar(select(ShopStore).where(ShopStore.connector_key == "admitad_sela"))
        s_ = get_settings()
        attr_picked = await pick_attr_candidates(s, s_, 100)
        rank_picked = await shop_frames.pick_candidates(s, s_, 100)
        box_picked = await shop_frames.pick_box_candidates(s, s_, 100)
    assert prod is not None and prod.frame_analysis is None
    assert row is not None and row.source == "feed" and row.color_primary is None
    # Запись кэша осталась за вторым магазином, первый из происхождения ушёл.
    assert cached is not None and cached.store_ids == [other]
    assert store is not None and store.ai_processing_disabled is True
    sela_ids = set(ids.values())
    assert not sela_ids & {p.id for p in attr_picked}
    assert not sela_ids & {p.id for p, _ in rank_picked}
    assert not sela_ids & {p.id for p, _ in box_picked}

    # Снос второго магазина удаляет запись кэша целиком.
    async with sm() as s, s.begin():
        out = await shop_features.purge_store_derived(s, "admitad_ostin")
    assert out["cache_deleted"] == 1


async def test_purge_while_batch_in_flight_does_not_write_back(
    sm: SM, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Претензия пришла, пока партия считалась (до 24 ч): сбор после сноса не возвращает
    магазину ни атрибутов, ни кэша, ни порядка кадров, а партия всё равно удаляется."""
    _attrs_on(monkeypatch)
    ids = await _seed_mixed(sm)
    await _budget(sm, 10_000)
    fake = DeletingBatches()
    batch = await submit_batch(
        sm, MemoryStorageProvider(), get_settings(), fetch=_fetch, client=fake.client()
    )
    assert batch is not None
    kinds = {v.get("kind", "rank") for v in batch.items.values()}
    assert {"attr", "rank"} <= kinds
    async with sm() as s, s.begin():
        await shop_features.purge_store_derived(s, "admitad_sela")
    fake.status_payload = {
        "processing_status": "ended",
        "results_url": "https://api.example/results",
    }
    fake.result_rows = [_attr_row(f"a{ids['multi']}"), _attr_row(f"a{ids['single']}")]
    await collect_batches(sm, get_settings(), client=fake.client())
    assert fake.deleted == [batch.batch_id]
    for pid in ids.values():
        row = await _features(sm, pid)
        assert row is None or (row.source == "feed" and row.color_primary is None)
    async with sm() as s:
        assert await s.scalar(select(ShopAttrCache.key).limit(1)) is None
        stored = await s.get(ShopFrameBatch, batch.id)
    assert stored is not None and stored.status == "ended"
    assert stored.counts is not None and stored.counts["discarded"] == 2
    assert stored.counts["attrs"] == 0
    # Токены оплачены — расход суток их видит.
    assert stored.usage is not None and stored.usage["in"] == 1800


async def test_env_disabled_connector_is_not_sent_for_rank_or_box(
    sm: SM, monkeypatch: pytest.MonkeyPatch
) -> None:
    _attrs_on(monkeypatch, shop_disabled_connectors=" Admitad_Sela ")
    await _seed_mixed(sm)
    s = get_settings()
    async with sm() as session:
        assert await shop_frames.pick_candidates(session, s, 100) == []
        assert await shop_frames.pick_box_candidates(session, s, 100) == []
        assert await pick_attr_candidates(session, s, 100) == []


async def test_attr_cache_gc_keeps_referenced_and_fresh(
    sm: SM, monkeypatch: pytest.MonkeyPatch
) -> None:
    _attrs_on(monkeypatch, shop_attr_cache_ttl_days=30)
    store = await _store(sm, "admitad_sela")
    live = await _prod(sm, store, "live", [A])
    old = datetime.now(UTC) - timedelta(days=45)
    async with sm() as s, s.begin():
        for key, used in (("ref", old), ("orphan", old), ("fresh", datetime.now(UTC))):
            s.add(
                ShopAttrCache(
                    key=key, version=ATTRS_VERSION, attrs={}, store_ids=[store], last_used_at=used
                )
            )
        prod = await s.get(ShopProduct, live)
        assert prod is not None
        row = await shop_features.ensure_row(s, prod)
        row.cache_key = "ref"
    async with sm() as s, s.begin():
        assert await shop_features.gc_attr_cache(s) == 1
    async with sm() as s:
        left = set(await s.scalars(select(ShopAttrCache.key)))
    assert left == {"ref", "fresh"}

    # Срок — с последней ССЫЛКИ: позиция ушла из фида, но уборка видела её живой — запись
    # переживает уход на TTL, а не удаляется следующим же проходом.
    async with sm() as s, s.begin():
        await s.execute(
            update(ShopProduct)
            .where(ShopProduct.id == live)
            .values(status=ShopProductStatus.HIDDEN)
        )
    async with sm() as s, s.begin():
        assert await shop_features.gc_attr_cache(s) == 0
    async with sm() as s, s.begin():
        await s.execute(
            update(ShopAttrCache)
            .where(ShopAttrCache.key == "ref")
            .values(last_used_at=datetime.now(UTC) - timedelta(days=31))
        )
    async with sm() as s, s.begin():
        assert await shop_features.gc_attr_cache(s) == 1


# ── 8. Shop не зависит от Anthropic (license п. 6) ────────────────────────────────────────────


async def test_feed_ranks_without_any_colour_and_loses_nothing(
    api: httpx.AsyncClient, sm: SM, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Ни атрибутов Sonnet, ни слова цвета в фиде, ни строк признаков — а у человека цветной
    шкаф (профиль просит цвет). Лента ранжирует без цветового слагаемого, не падает и отдаёт
    все карточки."""
    from app.models.enums import BgStatus, WardrobeSourceType
    from app.models.wardrobe_item import WardrobeItem
    from tests.test_shop_api import _feed_ids, _seed_shop, _user

    monkeypatch.setattr(get_settings(), "shop_feed_enabled", True)
    ids = await _seed_shop(sm)
    uid = await _user(sm, "+79995558801")
    async with sm() as s, s.begin():
        for i in range(6):
            s.add(
                WardrobeItem(
                    user_id=uid,
                    source_type=WardrobeSourceType.OWN,
                    original_photo_key=f"wardrobe/{uid}/{i}.jpg",
                    bg_status=BgStatus.DONE,
                    group_key="DRESSES",
                    visual_attrs={"color_primary": "BLACK"},
                )
            )
    async with sm() as s:
        assert await s.scalar(select(ShopProductFeatures.product_id).limit(1)) is None
    main, cursor = await _feed_ids(api, uid)
    assert set(main) == {ids["a1"], ids["a2"], ids["a3"], ids["a4"], ids["b1"]}
    assert cursor is None
