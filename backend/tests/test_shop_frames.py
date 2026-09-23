"""Порядок кадров карточки от нейронки (D-0.46, `services/shop_frames.py`). Что заперто:

1. ЧТЕНИЕ: `pictures` в базе всегда в порядке магазина; перестановка применяется при чтении и
   только пока набор `src` тот же и уверенность не ниже порога. Ниже порога → порядок магазина.
2. ЗАПРОС: forced tool со строгой схемой, кадры подписаны Frame i, наружу только название,
   категория и магазин — ничего о пользователях; кадры ужаты до заданной ширины.
3. ОТВЕТ: только перестановка 1..N принимается; кривой ответ → попытка; после потолка попыток
   позиция больше не кандидат, пока набор кадров тот же.
4. ПАРТИЯ: одна в полёте; дневной бюджет; allowlist магазинов; позиции с одним кадром не
   отправляются; результат применяется только к тому набору, что ушёл; переставленным позициям
   досылается превью первых кадров нового порядка; expired/errored → попытка.
5. МЕДИА: `process_product_media(limit=N)` берёт первые N кадров ПОРЯДКА ПОКАЗА.
"""

from __future__ import annotations

import io
import json
from typing import Any

import httpx
import pytest
from PIL import Image
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import get_settings
from app.models.enums import ShopNetwork, ShopProductStatus
from app.models.shop import ShopFrameBatch, ShopProduct, ShopStore
from app.services import money_tables, shop_frames
from app.services.shop_frames import (
    FRAME_TOOL,
    BatchesClient,
    analysis_is_current,
    analysis_order,
    build_prompt,
    build_request,
    collect_batches,
    ordered_pictures,
    parse_result,
    partition_by_head,
    pick_candidates,
    prepare_image,
    submit_batch,
)
from app.services.shop_media import process_product_media
from app.services.storage import MemoryStorageProvider

SM = async_sessionmaker[AsyncSession]

A, B, C = "https://cdn.example/a.jpg", "https://cdn.example/b.jpg", "https://cdn.example/c.jpg"


def _jpeg(width: int = 800, height: int = 1200) -> bytes:
    img = Image.new("RGB", (width, height), (120, 80, 60))
    out = io.BytesIO()
    img.save(out, format="JPEG", quality=80)
    return out.getvalue()


def _analysis(order: list[str], confidence: float = 0.9) -> dict[str, Any]:
    return {"v": 1, "order": order, "confidence": confidence, "frames": {}}


def _product(pictures: list[Any], **kw: Any) -> ShopProduct:
    return ShopProduct(
        store_id=kw.pop("store_id", 1),
        external_key=kw.pop("external_key", "k"),
        title=kw.pop("title", "Широкие брюки"),
        price=1999,
        out_url="https://ad.example/?subid={subid}",
        pictures=pictures,
        status=kw.pop("status", ShopProductStatus.ACTIVE),
        **kw,
    )


# ── 1. Чтение ─────────────────────────────────────────────────────────────────────────────────


def test_ordered_pictures_applies_only_matching_confident_order(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(get_settings(), "shop_frames_min_confidence", 0.6)
    prod = _product([A, {"src": B, "preview_key": "p/b"}, C])
    assert ordered_pictures(prod) == [A, {"src": B, "preview_key": "p/b"}, C]

    prod.frame_analysis = _analysis([C, B, A], 0.9)
    assert [shop_frames.picture_src(e) for e in ordered_pictures(prod)] == [C, B, A]
    # Обработанный элемент едет вместе с кадром: превью не теряется от перестановки.
    assert ordered_pictures(prod)[1] == {"src": B, "preview_key": "p/b"}

    # Ниже порога уверенности — порядок магазина, результат при этом хранится.
    prod.frame_analysis = _analysis([C, B, A], 0.5)
    assert analysis_order(prod) is None
    assert [shop_frames.picture_src(e) for e in ordered_pictures(prod)] == [A, B, C]

    # Магазин сменил набор кадров — перестановка гаснет.
    prod.frame_analysis = _analysis([C, B, A], 0.9)
    prod.pictures = [A, B, "https://cdn.example/d.jpg"]
    assert analysis_order(prod) is None
    assert ordered_pictures(prod) == prod.pictures


def test_analysis_is_current_covers_results_and_exhausted_attempts(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    s = get_settings()
    monkeypatch.setattr(s, "shop_frames_max_attempts", 3)
    prod = _product([A, B])
    assert analysis_is_current(prod, s) is False
    prod.frame_analysis = _analysis([B, A], 0.3)  # низкая уверенность — всё равно результат
    assert analysis_is_current(prod, s) is True
    prod.frame_analysis = {"v": 1, "srcs": [A, B], "error": "x", "attempts": 2}
    assert analysis_is_current(prod, s) is False
    prod.frame_analysis = {"v": 1, "srcs": [A, B], "error": "x", "attempts": 3}
    assert analysis_is_current(prod, s) is True
    prod.pictures = [A, C]  # другой набор — попытки не считаются
    assert analysis_is_current(prod, s) is False


# ── 2. Запрос ─────────────────────────────────────────────────────────────────────────────────


def test_request_is_forced_tool_with_labelled_frames_and_no_pd() -> None:
    images = [("AAAA", "aaaa"), ("BBBB", "bbbb")]
    req = build_request(
        custom_id="p7",
        model="claude-haiku-4-5-20251001",
        title="Широкие брюки из хлопка",
        category_key="BOTTOM_TROUSERS",
        store_name="Finn Flare",
        images=images,
    )
    assert req["custom_id"] == "p7"
    params = req["params"]
    assert params["tools"] == [FRAME_TOOL]
    assert params["tool_choice"] == {"type": "tool", "name": "frame_analysis"}
    assert "temperature" not in params
    content = params["messages"][0]["content"]
    assert content[0]["type"] == "text" and "«Широкие брюки из хлопка»" in content[0]["text"]
    assert "top 55%" in content[0]["text"] and "judging by the CARD images" in content[0]["text"]
    labels = [c["text"] for c in content if c["type"] == "text"][1:]
    assert labels == ["Frame 1", "Card 1", "Frame 2", "Card 2"]
    assert [c["source"]["data"] for c in content if c["type"] == "image"] == [
        "AAAA",
        "aaaa",
        "BBBB",
        "bbbb",
    ]
    # Наружу — название, категория, магазин, кадры. Ни полей пользователя, ни телефона.
    body = json.dumps(req)
    assert "user_id" not in body and "phone" not in body and "owner" not in body
    # Схема тула: заперта на перестановку и оценки 0..3.
    props = FRAME_TOOL["input_schema"]["properties"]
    assert FRAME_TOOL["input_schema"]["required"] == ["order", "confidence", "frames"]
    assert props["frames"]["items"]["properties"]["tryon_fit"]["maximum"] == 3
    assert props["frames"]["items"]["properties"]["packshot_fit"]["maximum"] == 3


def test_prepare_image_downscales_to_width_and_cuts_card_view() -> None:
    import base64

    out = prepare_image(_jpeg(800, 1200), 384)
    assert out is not None
    full, card = out
    with Image.open(io.BytesIO(base64.b64decode(full))) as img:
        assert img.size == (384, 576)
    # Вид на карточке — верхние 55 % того же кадра: столько видно в избранном.
    with Image.open(io.BytesIO(base64.b64decode(card))) as img:
        assert img.size == (384, 317)
    # Меньше ширины — не растягиваем.
    out = prepare_image(_jpeg(200, 300), 384)
    assert out is not None
    with Image.open(io.BytesIO(base64.b64decode(out[0]))) as img:
        assert img.size == (200, 300)
    assert prepare_image(b"not an image", 384) is None


# ── 3. Ответ ──────────────────────────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "payload",
    [
        {"order": [2, 1], "confidence": 0.8},  # нет frames — терпимо
        {"order": [2, 1], "confidence": 1, "frames": []},
    ],
)
def test_parse_result_accepts_permutation(payload: dict[str, Any]) -> None:
    parsed = parse_result(payload, 2)
    assert parsed is not None and parsed["order"] == [2, 1]


@pytest.mark.parametrize(
    "payload",
    [
        {"order": [1, 1], "confidence": 0.8, "frames": []},  # не перестановка
        {"order": [1, 2, 3], "confidence": 0.8, "frames": []},  # лишний кадр
        {"order": [0, 1], "confidence": 0.8, "frames": []},  # индексы с 1
        {"order": [2, 1], "confidence": 1.5, "frames": []},  # уверенность вне [0, 1]
        {"order": "2,1", "confidence": 0.8, "frames": []},
        {"confidence": 0.8, "frames": []},
    ],
)
def test_parse_result_rejects_non_permutations(payload: dict[str, Any]) -> None:
    assert parse_result(payload, 2) is None


def test_parse_result_keeps_flags_and_tolerates_junk() -> None:
    parsed = parse_result(
        {
            "order": [2, 1],
            "confidence": 0.7,
            "frames": [
                {
                    "index": 1,
                    "view": "model_partial",
                    "item_visible": "partial",
                    "item_fit": 1,
                    "tryon_fit": 0,
                    "packshot_fit": 0,
                    "other_items": False,
                },
                {"index": 2, "view": "made_up", "item_fit": 9, "tryon_fit": "3"},
                {"index": 5, "view": "detail"},  # чужой индекс — выпадает
                "garbage",
            ],
        },
        2,
    )
    assert parsed is not None
    assert parsed["frames"][1]["view"] == "model_partial" and parsed["frames"][1]["item_fit"] == 1
    assert parsed["frames"][2] == {
        "view": "other",
        "item_visible": None,
        "item_fit": None,
        "tryon_fit": 3,
        "packshot_fit": None,
        "other_items": False,
        "box": None,
    }
    assert 5 not in parsed["frames"]


def test_partition_keeps_other_colours_after_own_frames() -> None:
    """Склеенная карточка (Ostin): нейронка могла поставить чужой цвет первым — код не даёт."""
    assert partition_by_head([3, 1, 2], 2) == [1, 2, 3]
    assert partition_by_head([4, 2, 3, 1], 2) == [2, 1, 4, 3]
    assert partition_by_head([3, 1, 2], None) == [3, 1, 2]
    assert partition_by_head([3, 1, 2], 3) == [3, 1, 2]
    assert partition_by_head([3, 1, 2], 0) == [3, 1, 2]


def test_prompt_mentions_colour_boundary_only_when_it_splits_the_gallery() -> None:
    with_boundary = build_prompt("Платье", "DRESS", "Ostin", 5, 3)
    assert "Frames 1..3 show the product in its own colour" in with_boundary
    assert "frames 4..5 show the same model in OTHER colours" in with_boundary
    for n in (None, 5, 0):
        assert "OTHER colours" not in build_prompt("Платье", "DRESS", "Ostin", 5, n)


# ── 4. Партия ─────────────────────────────────────────────────────────────────────────────────


class FakeBatches:
    """Игрушечный Message Batches API: помнит запросы, отдаёт заготовленные результаты."""

    def __init__(self) -> None:
        self.created: list[list[dict[str, Any]]] = []
        self.status_payload: dict[str, Any] = {"processing_status": "in_progress"}
        self.result_rows: list[dict[str, Any]] = []
        self.seq = 0

    def handler(self, request: httpx.Request) -> httpx.Response:
        assert request.headers["x-api-key"] == "test-key"
        assert request.headers["anthropic-version"] == "2023-06-01"
        path = request.url.path
        if request.method == "POST" and path == "/v1/messages/batches":
            body = json.loads(request.content)
            self.created.append(body["requests"])
            self.seq += 1
            return httpx.Response(
                200, json={"id": f"msgbatch_{self.seq}", "processing_status": "in_progress"}
            )
        if request.method == "GET" and path.startswith("/v1/messages/batches/"):
            return httpx.Response(200, json=self.status_payload)
        if request.method == "GET" and path == "/results":
            text = "\n".join(json.dumps(r) for r in self.result_rows)
            return httpx.Response(200, text=text)
        return httpx.Response(404)

    def client(self) -> BatchesClient:
        transport = httpx.MockTransport(self.handler)
        return BatchesClient(
            endpoint="https://api.example",
            api_key="test-key",
            client_factory=lambda: httpx.AsyncClient(transport=transport),
        )


def _succeeded(custom_id: str, order: list[int], confidence: float = 0.9) -> dict[str, Any]:
    frames = [
        {
            "index": i,
            "view": "model_front",
            "item_visible": "full",
            "item_fit": 3,
            "tryon_fit": 3,
            "packshot_fit": 0,
            "other_items": False,
        }
        for i in order
    ]
    return {
        "custom_id": custom_id,
        "result": {
            "type": "succeeded",
            "message": {
                "stop_reason": "tool_use",
                "content": [
                    {
                        "type": "tool_use",
                        "name": "frame_analysis",
                        "input": {"order": order, "confidence": confidence, "frames": frames},
                    }
                ],
                "usage": {"input_tokens": 1500, "output_tokens": 200},
            },
        },
    }


async def _seed(sm: SM) -> dict[str, int]:
    """Два магазина: Finn Flare (три позиции: 3 кадра, 2 кадра, 1 кадр) и Ostin (2 кадра)."""
    async with sm() as s, s.begin():
        ff = ShopStore(
            connector_key="admitad_finn_flare",
            network=ShopNetwork.ADMITAD,
            ready_for_feed=True,  # D-0.48: фикстура — выпущенный магазин
            external_id="1",
            name="Finn Flare",
        )
        os_ = ShopStore(
            connector_key="admitad_ostin",
            network=ShopNetwork.ADMITAD,
            ready_for_feed=True,  # D-0.48: фикстура — выпущенный магазин
            external_id="2",
            name="Ostin",
        )
        s.add_all([ff, os_])
        await s.flush()
        # ff1 — склеенная карточка: два своих кадра и один другого цвета (attrs.head_frames).
        p1 = _product([A, B, C], store_id=ff.id, external_key="ff1", attrs={"head_frames": 2})
        p2 = _product([A, B], store_id=ff.id, external_key="ff2", title="Юбка")
        p3 = _product([A], store_id=ff.id, external_key="ff3", title="Шапка")
        p4 = _product([B, C], store_id=os_.id, external_key="os1", title="Платье")
        s.add_all([p1, p2, p3, p4])
        await s.flush()
        return {"ff1": p1.id, "ff2": p2.id, "ff3": p3.id, "os1": p4.id}


def _settings(monkeypatch: pytest.MonkeyPatch, **kw: Any) -> None:
    s = get_settings()
    base = {
        "shop_frames_enabled": True,
        "neuro_api_key": "test-key",
        "shop_frames_stores": "admitad_finn_flare",
        "shop_frames_max_per_batch": 100,
        "shop_frames_daily_cap": 2000,
        "shop_frames_min_confidence": 0.6,
        "shop_frames_max_attempts": 3,
        "shop_frames_image_width": 384,
    }
    base.update(kw)
    for k, v in base.items():
        monkeypatch.setattr(s, k, v)


async def _fetch(url: str) -> bytes | None:
    return _jpeg() if url.endswith(".jpg") else None


async def test_submit_picks_allowlisted_multiframe_products_once(
    sm: SM, monkeypatch: pytest.MonkeyPatch
) -> None:
    _settings(monkeypatch)
    ids = await _seed(sm)
    fake = FakeBatches()
    storage = MemoryStorageProvider()
    settings = get_settings()

    batch = await submit_batch(sm, storage, settings, fetch=_fetch, client=fake.client())
    assert batch is not None and batch.batch_id == "msgbatch_1"
    # Finn Flare с ≥ 2 кадрами: ff1, ff2. Ostin вне allowlist, ff3 с одним кадром — нет.
    assert {v["product_id"] for v in batch.items.values()} == {ids["ff1"], ids["ff2"]}
    assert batch.items[f"p{ids['ff1']}"]["srcs"] == [A, B, C]
    assert batch.items[f"p{ids['ff1']}"]["head"] == 2
    assert batch.items[f"p{ids['ff2']}"]["head"] is None
    sent = fake.created[0]
    assert {r["custom_id"] for r in sent} == {f"p{ids['ff1']}", f"p{ids['ff2']}"}
    req = next(r for r in sent if r["custom_id"] == f"p{ids['ff1']}")
    # На кадр два изображения: полное и вид на карточке.
    assert sum(1 for c in req["params"]["messages"][0]["content"] if c["type"] == "image") == 6

    # Партия в полёте — второй submit no-op, ничего не отправлено.
    assert await submit_batch(sm, storage, settings, fetch=_fetch, client=fake.client()) is None
    assert len(fake.created) == 1


async def test_submit_respects_daily_cap_and_batch_size(
    sm: SM, monkeypatch: pytest.MonkeyPatch
) -> None:
    _settings(monkeypatch, shop_frames_max_per_batch=1, shop_frames_daily_cap=1)
    ids = await _seed(sm)
    fake = FakeBatches()
    settings = get_settings()
    batch = await submit_batch(
        sm, MemoryStorageProvider(), settings, fetch=_fetch, client=fake.client()
    )
    assert batch is not None and list(v["product_id"] for v in batch.items.values()) == [ids["ff1"]]
    # Партия завершена, но дневной бюджет исчерпан → no-op.
    async with sm() as s, s.begin():
        row = await s.scalar(select(ShopFrameBatch))
        assert row is not None
        row.status = "ended"
    assert (
        await submit_batch(
            sm, MemoryStorageProvider(), settings, fetch=_fetch, client=fake.client()
        )
        is None
    )


async def test_submit_is_noop_when_disabled_or_without_key(
    sm: SM, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _seed(sm)
    fake = FakeBatches()
    _settings(monkeypatch, shop_frames_enabled=False)
    assert (
        await submit_batch(
            sm, MemoryStorageProvider(), get_settings(), fetch=_fetch, client=fake.client()
        )
        is None
    )
    _settings(monkeypatch, neuro_api_key="")
    assert (
        await submit_batch(
            sm, MemoryStorageProvider(), get_settings(), fetch=_fetch, client=fake.client()
        )
        is None
    )
    assert fake.created == []


async def test_collect_applies_discards_and_counts_attempts(
    sm: SM, monkeypatch: pytest.MonkeyPatch
) -> None:
    _settings(monkeypatch)
    ids = await _seed(sm)
    fake = FakeBatches()
    settings = get_settings()
    storage = MemoryStorageProvider()
    batch = await submit_batch(sm, storage, settings, fetch=_fetch, client=fake.client())
    assert batch is not None

    # Пока партия считается — ничего не применяется.
    enqueued: list[tuple[int, int]] = []

    async def _enqueue(product_id: int, limit: int) -> None:
        enqueued.append((product_id, limit))

    summary = await collect_batches(sm, settings, client=fake.client(), enqueue_media=_enqueue)
    assert summary == {"checked": 1, "ended": 0, "abandoned": 0}

    # ff2 сменил набор кадров, пока партия считалась: результат по нему — мимо.
    async with sm() as s, s.begin():
        p2 = await s.get(ShopProduct, ids["ff2"])
        assert p2 is not None
        p2.pictures = [A, C]

    fake.status_payload = {
        "processing_status": "ended",
        "results_url": "https://api.example/results",
    }
    fake.result_rows = [
        # Модель ставит чужой цвет (кадр 3) первым — код оставляет его после своих.
        _succeeded(f"p{ids['ff1']}", [3, 2, 1], 0.9),
        _succeeded(f"p{ids['ff2']}", [2, 1], 0.9),
    ]
    chained: list[str] = []

    async def _next(batch_id: str) -> None:
        chained.append(batch_id)

    summary = await collect_batches(
        sm, settings, client=fake.client(), enqueue_media=_enqueue, enqueue_submit=_next
    )
    assert summary["ended"] == 1
    # За собранной партией сразу ставится следующий submit (бэклог уезжает без крона).
    assert chained == ["msgbatch_1"]
    async with sm() as s:
        p1 = await s.get(ShopProduct, ids["ff1"])
        p2 = await s.get(ShopProduct, ids["ff2"])
        row = await s.scalar(select(ShopFrameBatch))
        assert p1 is not None and p2 is not None and row is not None
        # База по-прежнему в порядке магазина; показ — по перестановке.
        assert p1.pictures == [A, B, C]
        assert p1.frame_analysis is not None and p1.frame_analysis["order"] == [B, A, C]
        assert p1.frame_analysis["frames"][C]["tryon_fit"] == 3
        assert p1.frame_analysis["usage"] == {"in": 1500, "out": 200}
        assert [shop_frames.picture_src(e) for e in ordered_pictures(p1)] == [B, A, C]
        assert row.items[f"p{ids['ff1']}"]["head"] == 2
        assert p2.frame_analysis is None
        assert row.status == "ended"
        assert row.counts is not None and row.counts["applied"] == 1
        assert row.counts["discarded"] == 1
        # Реальные токены — рядом с оценкой при отправке (`est_usd` нужна дневному бюджету).
        assert row.usage is not None and {k: row.usage[k] for k in ("in", "out")} == {
            "in": 1500,
            "out": 200,
        }
        assert row.usage["est_usd"] > 0
    # Первые кадры нового порядка ушли на превью; ff2 — нет.
    assert enqueued == [(ids["ff1"], 3)]

    # Следующая партия: ff1 актуален, ff2 (новый набор) — кандидат снова.
    fake.status_payload = {"processing_status": "in_progress"}
    batch2 = await submit_batch(sm, storage, settings, fetch=_fetch, client=fake.client())
    assert batch2 is not None
    assert {v["product_id"] for v in batch2.items.values()} == {ids["ff2"]}

    # Кривой ответ и expired → попытки; после потолка позиция выпадает из кандидатов.
    fake.status_payload = {
        "processing_status": "ended",
        "results_url": "https://api.example/results",
    }
    fake.result_rows = [
        {
            "custom_id": f"p{ids['ff2']}",
            "result": {
                "type": "succeeded",
                "message": {
                    "stop_reason": "tool_use",
                    "content": [
                        {"type": "tool_use", "input": {"order": [1, 1], "confidence": 0.9}}
                    ],
                    "usage": {"input_tokens": 10, "output_tokens": 5},
                },
            },
        }
    ]
    await collect_batches(sm, settings, client=fake.client())
    async with sm() as s:
        p2 = await s.get(ShopProduct, ids["ff2"])
        assert p2 is not None and p2.frame_analysis is not None
        assert p2.frame_analysis["attempts"] == 1 and "invalid" in p2.frame_analysis["error"]
    for n in (2, 3):
        fake.status_payload = {"processing_status": "in_progress"}
        b = await submit_batch(sm, storage, settings, fetch=_fetch, client=fake.client())
        assert b is not None, n
        fake.status_payload = {
            "processing_status": "ended",
            "results_url": "https://api.example/results",
        }
        fake.result_rows = [{"custom_id": f"p{ids['ff2']}", "result": {"type": "expired"}}]
        await collect_batches(sm, settings, client=fake.client())
    async with sm() as s:
        p2 = await s.get(ShopProduct, ids["ff2"])
        assert p2 is not None and p2.frame_analysis is not None
        assert p2.frame_analysis["attempts"] == 3
        assert await pick_candidates(s, settings, 10) == []


async def test_collect_keeps_store_order_below_confidence_and_abandons_stale_batches(
    sm: SM, monkeypatch: pytest.MonkeyPatch
) -> None:
    _settings(monkeypatch, shop_frames_abandon_after_h=26)
    ids = await _seed(sm)
    fake = FakeBatches()
    settings = get_settings()
    storage = MemoryStorageProvider()
    batch = await submit_batch(sm, storage, settings, fetch=_fetch, client=fake.client())
    assert batch is not None
    fake.status_payload = {
        "processing_status": "ended",
        "results_url": "https://api.example/results",
    }
    fake.result_rows = [_succeeded(f"p{ids['ff1']}", [3, 1, 2], 0.4)]
    enqueued: list[tuple[int, int]] = []

    async def _enqueue(product_id: int, limit: int) -> None:
        enqueued.append((product_id, limit))

    await collect_batches(sm, settings, client=fake.client(), enqueue_media=_enqueue)
    async with sm() as s:
        p1 = await s.get(ShopProduct, ids["ff1"])
        row = await s.scalar(select(ShopFrameBatch))
        assert p1 is not None and row is not None and row.counts is not None
        assert p1.frame_analysis is not None and p1.frame_analysis["confidence"] == 0.4
        assert ordered_pictures(p1) == [A, B, C]  # ниже порога — порядок магазина
        assert row.counts["kept"] == 1 and row.counts["applied"] == 0
        # ff2 ответа не получил: партия закрыта, он вернётся в пул.
        p2 = await s.get(ShopProduct, ids["ff2"])
        assert p2 is not None and p2.frame_analysis is None
    assert enqueued == []
    # Порог — ручка на чтении: опустили, и перестановка ожила без перепрогона (чужой цвет C
    # остаётся после своих A, B: граница `head_frames` = 2 у ff1).
    monkeypatch.setattr(settings, "shop_frames_min_confidence", 0.3)
    async with sm() as s:
        p1 = await s.get(ShopProduct, ids["ff1"])
        assert p1 is not None
        assert [shop_frames.picture_src(e) for e in ordered_pictures(p1)] == [A, B, C]
        assert p1.frame_analysis is not None and p1.frame_analysis["order"] == [A, B, C]

    # Партия, которая не закончилась за срок, бросается; её позиции — снова кандидаты.
    fake.status_payload = {"processing_status": "in_progress"}
    b2 = await submit_batch(sm, storage, settings, fetch=_fetch, client=fake.client())
    assert b2 is not None
    from datetime import UTC, datetime, timedelta

    async with sm() as s, s.begin():
        row = await s.get(ShopFrameBatch, b2.id)
        assert row is not None
        row.created_at = datetime.now(UTC) - timedelta(hours=30)
    summary = await collect_batches(sm, settings, client=fake.client())
    assert summary["abandoned"] == 1
    async with sm() as s:
        row = await s.get(ShopFrameBatch, b2.id)
        assert row is not None and row.status == "abandoned"
        assert [p.id for p, _ in await pick_candidates(s, settings, 10)] == [ids["ff2"]]


# ── 5. Медиа ──────────────────────────────────────────────────────────────────────────────────


async def test_media_prefetch_follows_display_order(
    sm: SM, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`limit=1` обрабатывает первый кадр ПОКАЗА (после перестановки это C, а не A)."""
    _settings(monkeypatch)
    ids = await _seed(sm)
    async with sm() as s, s.begin():
        p1 = await s.get(ShopProduct, ids["ff1"])
        assert p1 is not None
        p1.frame_analysis = _analysis([C, A, B], 0.9)
    fetched: list[str] = []

    async def _fetch_log(url: str) -> bytes | None:
        fetched.append(url)
        return _jpeg(600, 900)

    storage = MemoryStorageProvider()
    n = await process_product_media(
        sm, storage, ids["ff1"], fetch=_fetch_log, max_dim=1200, limit=1
    )
    assert n == 1 and fetched == [C]
    async with sm() as s:
        p1 = await s.get(ShopProduct, ids["ff1"])
        assert p1 is not None
        # В базе порядок магазина; обработан именно C; полоса карточки — от C.
        assert [shop_frames.picture_src(e) for e in p1.pictures] == [A, B, C]
        assert isinstance(p1.pictures[2], dict) and p1.pictures[2]["src"] == C
        assert p1.picture_blur == p1.pictures[2]["band_key"]


# ── Дневной бюджет из CRM (владелец 23.09: «сколько в сутки готов тратить») ──────────────────


async def _budget(sm: SM, cents: int | None) -> None:
    async with sm() as s:
        await money_tables.set_frames_budget_cents(s, cents)


async def test_submit_caps_the_batch_by_the_daily_budget_and_counts_spend(
    sm: SM, monkeypatch: pytest.MonkeyPatch
) -> None:
    """«Поставлю 10 баксов в сутки — максимум в сутки прогонится кадров на 10 баксов». Партия
    режется по ВЕРХНЕЙ оценке позиции (максимум кадров); отправленная партия «стоит» по
    оценке, завершённая — по реальным токенам; остаток исчерпан → no-op до следующих суток."""
    # Цена позиции поднята в 10 раз (ставки токенов), иначе центовая гранулярность бюджета не
    # даёт выразить «ровно одну позицию»: по замеру пилота позиция стоит около цента.
    _settings(
        monkeypatch,
        shop_frames_max_per_batch=100,
        shop_frames_daily_cap=2000,
        cost_neuro_in_usd_mtok=30.0,
        cost_neuro_out_usd_mtok=150.0,
    )
    ids = await _seed(sm)
    settings = get_settings()
    per = shop_frames.estimate_position_usd(settings)
    assert 0.05 < per < 0.5, per
    await _budget(sm, int(per * 1.5 * 100) + 1)  # хватает ровно на одну позицию
    fake = FakeBatches()
    storage = MemoryStorageProvider()

    batch = await submit_batch(sm, storage, settings, fetch=_fetch, client=fake.client())
    assert batch is not None and len(batch.items) == 1
    est = float((batch.usage or {})["est_usd"])
    assert 0 < est <= per
    async with sm() as s:
        status = await shop_frames.frames_status(s, settings)
    assert status.active is True and status.budget_usd == pytest.approx(per * 1.5, abs=0.011)
    assert status.in_flight_positions == 1
    assert status.spent_today_usd == pytest.approx(est, abs=1e-6), "в полёте — по оценке"

    # Партия завершилась дороже оценки (реальные токены) → бюджет суток съеден, второй submit
    # не отправляет ничего.
    async with sm() as s, s.begin():
        row = await s.scalar(select(ShopFrameBatch))
        assert row is not None
        row.status = "ended"
        row.usage = {**(row.usage or {}), "in": 1_000_000, "out": 100_000}
    async with sm() as s:
        spent = await shop_frames.spent_today_usd(s, settings)
    assert spent == pytest.approx(shop_frames.batch_usd(settings, 1_000_000, 100_000))
    assert await submit_batch(sm, storage, settings, fetch=_fetch, client=fake.client()) is None
    assert len(fake.created) == 1

    # Бюджет подняли → остаток появился, обе позиции без актуального порядка уезжают.
    await _budget(sm, 100_000)
    batch2 = await submit_batch(sm, storage, settings, fetch=_fetch, client=fake.client())
    assert batch2 is not None
    assert {v["product_id"] for v in batch2.items.values()} == {ids["ff1"], ids["ff2"]}


async def test_budget_zero_stops_and_a_set_budget_overrides_the_env_flag(
    sm: SM, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Бюджет из CRM главнее env-флага: 0 — стоп даже при включённом флаге; задан > 0 — идёт
    даже при выключенном; не задан — как раньше, по флагу."""
    await _seed(sm)
    fake = FakeBatches()
    storage = MemoryStorageProvider()

    _settings(monkeypatch)  # env включён
    await _budget(sm, 0)
    async with sm() as s:
        assert await shop_frames.is_active(s, get_settings()) is False
    assert (
        await submit_batch(sm, storage, get_settings(), fetch=_fetch, client=fake.client()) is None
    )
    assert fake.created == []

    _settings(monkeypatch, shop_frames_enabled=False)
    await _budget(sm, 500)  # $5
    async with sm() as s:
        assert await shop_frames.is_active(s, get_settings()) is True
    batch = await submit_batch(sm, storage, get_settings(), fetch=_fetch, client=fake.client())
    assert batch is not None and len(fake.created) == 1

    await _budget(sm, None)
    async with sm() as s:
        assert await shop_frames.is_active(s, get_settings()) is False, "не задан → env-флаг"


# ── 4. Рамка вещи (владелец 23.09) ────────────────────────────────────────────────────────────


def test_tool_asks_for_a_garment_box_and_the_prompt_says_what_it_is_for() -> None:
    """Пэкшот и примерка получают кадр, срезанный до вещи, поэтому модель просят дать рамку
    ИМЕННО названной вещи: без головы, ног и второй вещи, но с рукавами и подолом."""
    frame = FRAME_TOOL["input_schema"]["properties"]["frames"]["items"]
    assert "box" in frame["required"]
    box = frame["properties"]["box"]
    assert box["type"] == ["array", "null"] and box["minItems"] == box["maxItems"] == 4
    assert box["items"] == {"type": "integer", "minimum": 0, "maximum": 100}
    text = shop_frames.build_prompt("Джемпер оверсайз", "TOPS_SWEATERS", "SELA", 2, None)
    assert "Task 3, box" in text and "[left, top, right, bottom]" in text
    assert "no head, no bare legs, no shoes, no other garments" in text
    assert "null when the named garment is not visible" in text


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ([10, 20, 60, 90], (10, 20, 60, 90)),
        (["10", "20", "60", "90"], (10, 20, 60, 90)),  # числа строками — терпимо
        ((0, 0, 100, 100), (0, 0, 100, 100)),
        (None, None),
        ([60, 20, 10, 90], None),  # left > right
        ([10, 20, 12, 90], None),  # уже BOX_MIN_SIDE — шум, не вещь
        ([10, 20, 60], None),
        ([10, 20, 60, 101], None),
        ([-1, 20, 60, 90], None),
        ("10,20,60,90", None),
        ([10, "x", 60, 90], None),
    ],
)
def test_parse_box_keeps_only_sane_boxes(raw: Any, expected: Any) -> None:
    assert shop_frames.parse_box(raw) == expected


def test_parse_result_carries_the_box_per_frame_into_the_record() -> None:
    parsed = parse_result(
        {
            "order": [1, 2],
            "confidence": 0.8,
            "frames": [
                {"index": 1, "box": [25, 10, 75, 90]},
                {"index": 2, "box": None},
            ],
        },
        2,
    )
    assert parsed is not None
    assert parsed["frames"][1]["box"] == (25, 10, 75, 90)
    assert parsed["frames"][2]["box"] is None
    rec = shop_frames.analysis_record(
        srcs=[A, B], parsed=parsed, model="m", batch_id="b", usage=None
    )
    assert rec["v"] == 2 and rec["frames"][A]["box"] == (25, 10, 75, 90)


def test_crop_fraction_pads_by_box_size_clamps_to_the_frame_and_skips_full_frames() -> None:
    # Отступ 8 % от РАЗМЕРА рамки: 50 % ширины → 4 %, 80 % высоты → 6.4 %.
    assert shop_frames.crop_fraction((25, 10, 75, 90), pad=0.08) == pytest.approx(
        (0.21, 0.036, 0.79, 0.964)
    )
    assert shop_frames.crop_fraction((0, 40, 100, 60), pad=0.0) == pytest.approx(
        (0.0, 0.4, 1.0, 0.6)
    )
    # Рамка у самого края: отступ не выводит за кадр.
    assert shop_frames.crop_fraction((2, 3, 60, 97), pad=0.08) == pytest.approx(
        (0.0, 0.0, 0.6464, 1.0)
    )
    # Рамка накрыла весь кадр (сама или отступом) — кропить нечего.
    assert shop_frames.crop_fraction((0, 0, 100, 100), pad=0.08) is None
    assert shop_frames.crop_fraction((2, 3, 98, 97), pad=0.08) is None


def test_wardrobe_frame_carries_the_box_of_the_frame_it_picked() -> None:
    prod = _product([A, B])
    prod.frame_analysis = {
        "v": 2,
        "order": [A, B],
        "confidence": 0.9,
        "frames": {
            A: {"packshot_fit": 0, "tryon_fit": 3, "box": [20, 5, 80, 95]},
            B: {"packshot_fit": 3, "tryon_fit": 0, "box": None},
        },
    }
    frame = shop_frames.wardrobe_frame(prod)
    assert frame is not None
    assert (frame.src, frame.packshot, frame.box) == (B, True, None)
    prod.frame_analysis["frames"][B]["packshot_fit"] = 1  # пэкшота нет — кадр на модели с рамкой
    frame = shop_frames.wardrobe_frame(prod)
    assert frame is not None
    assert (frame.src, frame.packshot, frame.box) == (A, False, (20, 5, 80, 95))
    prod.frame_analysis["frames"][A]["box"] = [80, 5, 20, 95]  # кривая рамка в базе — как её нет
    frame = shop_frames.wardrobe_frame(prod)
    assert frame is not None and frame.box is None
    prod.frame_analysis = None  # разметки нет — кадр целиком
    frame = shop_frames.wardrobe_frame(prod)
    assert frame is not None and frame.box is None
