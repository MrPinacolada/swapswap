"""Moderation loop: PENDING → ACTIVE (GOOD + price) / NEEDS_REVIEW (low confidence) /
REJECTED (reason), idempotent (D-27). Plus the Gemini + Anthropic adapters (parse + data-min)."""

from __future__ import annotations

import json
from typing import Any

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.models.category import Category
from app.models.enums import ItemCondition, ItemStatus
from app.models.item import Item
from app.models.user import User
from app.services import moderation as mod_module
from app.services.moderation import (
    _TEXT_PROMPT,
    _TEXT_TOOL,
    AnthropicModerationProvider,
    GeminiModerationProvider,
    ModerationResult,
    RejectionReason,
    StubModerationProvider,
    _extract_tool_input,
    _parse_gemini_payload,
    moderate_item_text,
)
from app.services.moderation_service import _resolve_effective_condition, process_item_moderation
from app.services.pricing import compute_price_points
from app.services.storage import MemoryStorageProvider


async def _pending_item(sm: async_sessionmaker[AsyncSession], base_price: int = 6) -> int:
    async with sm() as s, s.begin():
        user = User(phone="+79990003333")
        category = Category(key="TOPS_BOTTOMS", name="Верх и низ", base_price_points=base_price)
        s.add_all([user, category])
        await s.flush()
        item = Item(
            owner_id=user.id,
            category_id=category.id,
            photos=["items/x.jpg"],
            title="Вязаная кофта",
            status=ItemStatus.PENDING,
        )
        s.add(item)
        await s.flush()
        return item.id


class _RejectProvider:
    async def moderate(self, **_: Any) -> ModerationResult:
        return ModerationResult(approved=False, reason=RejectionReason.WRONG_CATEGORY)


class _FixedProvider:
    """Returns a pre-built ModerationResult so routing (D-27) can be exercised directly."""

    def __init__(self, result: ModerationResult) -> None:
        self._result = result

    async def moderate(self, **_: Any) -> ModerationResult:
        return self._result


async def _status(sm: async_sessionmaker[AsyncSession], item_id: int) -> ItemStatus:
    async with sm() as s:
        item = await s.get(Item, item_id)
        assert item is not None
        return item.status


async def test_stub_approves_active_good_with_price(sm: async_sessionmaker[AsyncSession]) -> None:
    item_id = await _pending_item(sm, base_price=6)
    await process_item_moderation(sm, item_id, StubModerationProvider())
    async with sm() as s:
        item = await s.get(Item, item_id)
        assert item is not None
        assert item.status == ItemStatus.ACTIVE
        assert item.condition == ItemCondition.GOOD
        assert item.price_points == 7  # 6 × 1.15 → 7


async def test_reject_sets_reason(sm: async_sessionmaker[AsyncSession]) -> None:
    item_id = await _pending_item(sm)
    await process_item_moderation(sm, item_id, _RejectProvider())
    async with sm() as s:
        item = await s.get(Item, item_id)
        assert item is not None
        assert item.status == ItemStatus.REJECTED
        assert item.rejected_reason is not None and "гардероб" in item.rejected_reason.lower()
        assert item.price_points is None


async def test_moderation_is_idempotent(sm: async_sessionmaker[AsyncSession]) -> None:
    item_id = await _pending_item(sm)
    await process_item_moderation(sm, item_id, StubModerationProvider())  # → ACTIVE
    await process_item_moderation(sm, item_id, _RejectProvider())  # no-op (not PENDING)
    async with sm() as s:
        item = await s.get(Item, item_id)
        assert item is not None
        assert item.status == ItemStatus.ACTIVE  # unchanged by the second run


# ───────────────────────────── confidence routing (D-27) ─────────────────────────────


async def test_low_condition_confidence_routes_to_review(
    sm: async_sessionmaker[AsyncSession],
) -> None:
    item_id = await _pending_item(sm)
    result = ModerationResult(
        approved=True, condition=ItemCondition.GOOD,
        confidence_category=0.95, confidence_condition=0.60,  # condition below 0.80
    )
    await process_item_moderation(sm, item_id, _FixedProvider(result), threshold=0.80)
    assert await _status(sm, item_id) == ItemStatus.NEEDS_REVIEW


async def test_low_category_confidence_routes_to_review(
    sm: async_sessionmaker[AsyncSession],
) -> None:
    item_id = await _pending_item(sm)
    result = ModerationResult(
        approved=True, condition=ItemCondition.GOOD,
        confidence_category=0.50, confidence_condition=0.95,
    )
    await process_item_moderation(sm, item_id, _FixedProvider(result), threshold=0.80)
    assert await _status(sm, item_id) == ItemStatus.NEEDS_REVIEW


async def test_needs_manual_review_flag_routes_to_review(
    sm: async_sessionmaker[AsyncSession],
) -> None:
    item_id = await _pending_item(sm)
    result = ModerationResult(
        approved=True, condition=ItemCondition.GOOD,
        confidence_category=1.0, confidence_condition=1.0, needs_manual_review=True,
    )
    await process_item_moderation(sm, item_id, _FixedProvider(result), threshold=0.80)
    assert await _status(sm, item_id) == ItemStatus.NEEDS_REVIEW


async def test_approved_without_condition_routes_to_review(
    sm: async_sessionmaker[AsyncSession],
) -> None:
    item_id = await _pending_item(sm)
    result = ModerationResult(approved=True, condition=None, confidence_category=0.99)
    await process_item_moderation(sm, item_id, _FixedProvider(result), threshold=0.80)
    assert await _status(sm, item_id) == ItemStatus.NEEDS_REVIEW


async def test_high_confidence_routes_to_active(sm: async_sessionmaker[AsyncSession]) -> None:
    item_id = await _pending_item(sm, base_price=6)
    result = ModerationResult(
        approved=True, condition=ItemCondition.NEW,
        confidence_category=0.99, confidence_condition=0.99,
    )
    await process_item_moderation(sm, item_id, _FixedProvider(result), threshold=0.80)
    async with sm() as s:
        item = await s.get(Item, item_id)
        assert item is not None
        assert item.status == ItemStatus.ACTIVE
        assert item.condition == ItemCondition.NEW
        assert item.price_points == 10  # 6 × 1.6 → 10 (D-02)


async def test_prohibited_routes_to_rejected(sm: async_sessionmaker[AsyncSession]) -> None:
    item_id = await _pending_item(sm)
    result = ModerationResult(approved=False, reason=RejectionReason.PROHIBITED)
    await process_item_moderation(sm, item_id, _FixedProvider(result), threshold=0.80)
    async with sm() as s:
        item = await s.get(Item, item_id)
        assert item is not None
        assert item.status == ItemStatus.REJECTED
        assert item.rejected_reason is not None and "правил" in item.rejected_reason.lower()


# ───────────────────────────── Gemini adapter (D-29) ─────────────────────────────


def test_gemini_parse_prohibited() -> None:
    r = _parse_gemini_payload("m", {"prohibited": True, "category_confidence": 0.9})
    assert r.approved is False and r.reason == RejectionReason.PROHIBITED
    assert r.meta["trans_border"] is True


def test_gemini_parse_not_clothing() -> None:
    r = _parse_gemini_payload("m", {"is_clothing": False, "category_confidence": 0.4})
    assert r.approved is False and r.reason == RejectionReason.WRONG_CATEGORY


def test_gemini_parse_good_with_confidence() -> None:
    r = _parse_gemini_payload(
        "m",
        {
            "is_clothing": True,
            "category_confidence": 0.92,
            "condition": "FAIR",
            "condition_confidence": 0.81,
            "prohibited": False,
        },
    )
    assert r.approved is True and r.condition == ItemCondition.FAIR
    assert r.confidence_category == 0.92 and r.confidence_condition == 0.81


def test_gemini_parse_unknown_condition_needs_review() -> None:
    r = _parse_gemini_payload("m", {"is_clothing": True, "condition": "???"})
    assert r.approved is True and r.condition is None and r.needs_manual_review is True


def test_gemini_request_is_data_minimized() -> None:
    """The body sent abroad must carry the image + prompt ONLY — no user identifier
    (trans-border data-minimization, license-engineer checklist)."""
    provider = GeminiModerationProvider(
        api_key="k", endpoint="https://x", model_id="gemini-flash-lite-latest",
        timeout_sec=5, no_train=True, storage=MemoryStorageProvider(),
    )
    body = provider._build_request([("BASE64IMG", "image/jpeg")], "DRESSES")
    blob = json.dumps(body)
    assert "BASE64IMG" in blob and "DRESSES" in blob
    # No user-identifying field. ("lat"/"lon" omitted as bare substrings — they collide with the
    # benign schema enum "flat_lay"; geo is never part of the body anyway.)
    for leaked in ("phone", "user_id", "+7999", "district", "avatar", "owner"):
        assert leaked not in blob


async def test_gemini_unreadable_photo_routes_to_review() -> None:
    """Storage read failure → manual queue, never auto-approve (D-29 fallback)."""

    class _BrokenStorage(MemoryStorageProvider):
        async def get(self, key: str) -> bytes:
            raise RuntimeError("boom")

    provider = GeminiModerationProvider(
        api_key="k", endpoint="https://x", model_id="m",
        timeout_sec=5, no_train=True, storage=_BrokenStorage(),
    )
    r = await provider.moderate(
        item_id=1,
        category_id=2,
        category_key="TOPS_BOTTOMS",
        declared_condition=None,
        photo_keys=["items/x.jpg"],
    )
    assert r.approved is True and r.condition is None and r.needs_manual_review is True


def test_anthropic_request_is_data_minimized_and_forces_the_tool() -> None:
    """Body sent abroad = images + prompt + the forced tool ONLY, no user identifier
    (trans-border data-minimization). Structured output is forced via tool_choice."""
    provider = AnthropicModerationProvider(
        api_key="k", endpoint="https://api.anthropic.com", model_id="claude-sonnet-5",
        timeout_sec=5, no_train=True, storage=MemoryStorageProvider(),
    )
    body = provider._build_request([("BASE64IMG", "image/jpeg")], "DRESSES")
    assert body["tool_choice"] == {"type": "tool", "name": "report_moderation"}
    assert body["tools"][0]["name"] == "report_moderation"
    blob = json.dumps(body)
    assert "BASE64IMG" in blob and "DRESSES" in blob
    for leaked in ("phone", "user_id", "+7999", "district", "avatar", "owner"):
        assert leaked not in blob


def test_anthropic_parser_tags_provider() -> None:
    """The shared parser tags meta.provider so the item's moderation_meta records Claude."""
    r = _parse_gemini_payload(
        "claude-sonnet-5",
        {
            "is_clothing": True, "condition": "GOOD", "category_confidence": 0.9,
            "condition_confidence": 0.8, "prohibited": False, "needs_review": False,
            "defect_flags": [],
        },
        provider="anthropic",
    )
    assert r.approved is True and r.condition is ItemCondition.GOOD
    assert r.meta["provider"] == "anthropic" and r.meta["trans_border"] is True


def test_anthropic_extract_tool_input() -> None:
    """The forced tool_use input is pulled out; a response with no tool block → None (→ manual)."""
    data = {
        "content": [
            {"type": "text", "text": "..."},
            {"type": "tool_use", "name": "report_moderation", "input": {"is_clothing": True}},
        ]
    }
    assert _extract_tool_input(data) == {"is_clothing": True}
    assert _extract_tool_input({"content": [{"type": "text", "text": "no tool"}]}) is None


async def test_anthropic_unreadable_photo_routes_to_review() -> None:
    """Storage read failure → manual queue, never auto-approve (parity with Gemini)."""

    class _BrokenStorage(MemoryStorageProvider):
        async def get(self, key: str) -> bytes:
            raise RuntimeError("boom")

    provider = AnthropicModerationProvider(
        api_key="k", endpoint="https://api.anthropic.com", model_id="m",
        timeout_sec=5, no_train=True, storage=_BrokenStorage(),
    )
    r = await provider.moderate(
        item_id=1,
        category_id=2,
        category_key="TOPS_BOTTOMS",
        declared_condition=None,
        photo_keys=["items/x.jpg"],
    )
    assert r.approved is True and r.condition is None and r.needs_manual_review is True
    assert r.meta["provider"] == "anthropic"


# ───────────────────────────── B-05: condition scale + sanitizer ─────────────────────────────

_C = ItemCondition


async def _pending_declared(
    sm: async_sessionmaker[AsyncSession], declared: ItemCondition, base_price: int = 6
) -> int:
    async with sm() as s, s.begin():
        user = User(phone="+79990005555")
        category = Category(key="TOPS_BOTTOMS", name="Верх и низ", base_price_points=base_price)
        s.add_all([user, category])
        await s.flush()
        item = Item(
            owner_id=user.id,
            category_id=category.id,
            photos=["items/x.jpg"],
            title="Вязаная кофта",
            declared_condition=declared,
            status=ItemStatus.PENDING,
        )
        s.add(item)
        await s.flush()
        return item.id


def test_pricing_like_new_distinct() -> None:
    """LIKE_NEW = 27/20 sits strictly between NEW and GOOD with no integer collision (BA check)."""
    for base in (3, 6, 9, 12):
        new = compute_price_points(base, _C.NEW)
        like = compute_price_points(base, _C.LIKE_NEW)
        good = compute_price_points(base, _C.GOOD)
        assert new > like > good, f"base {base}: {new} {like} {good}"


def test_resolve_effective_condition() -> None:
    assert _resolve_effective_condition(_C.NEW, _C.FAIR) == (_C.FAIR, "downgraded")  # ≥2 over
    assert _resolve_effective_condition(_C.NEW, _C.GOOD) == (_C.GOOD, "downgraded")  # 2 over
    assert _resolve_effective_condition(_C.NEW, _C.LIKE_NEW) == (_C.NEW, "minor")  # 1 over → kept
    assert _resolve_effective_condition(_C.LIKE_NEW, _C.GOOD) == (_C.LIKE_NEW, "minor")
    assert _resolve_effective_condition(_C.FAIR, _C.NEW) == (_C.FAIR, None)  # modest → kept
    assert _resolve_effective_condition(_C.GOOD, _C.GOOD) == (_C.GOOD, None)  # agree
    assert _resolve_effective_condition(None, _C.GOOD) == (_C.GOOD, None)  # legacy → neuro


async def test_declared_one_level_over_is_kept(sm: async_sessionmaker[AsyncSession]) -> None:
    item_id = await _pending_declared(sm, _C.NEW, base_price=6)
    neuro = ModerationResult(
        approved=True, condition=_C.LIKE_NEW, confidence_category=1.0, confidence_condition=1.0
    )
    await process_item_moderation(sm, item_id, _FixedProvider(neuro))
    async with sm() as s:
        item = await s.get(Item, item_id)
        assert item is not None and item.status == ItemStatus.ACTIVE
        assert item.condition == _C.NEW  # 1-level over → declared kept (tolerant)
        assert item.price_points == compute_price_points(6, _C.NEW)
        assert (item.moderation_meta or {}).get("condition_conflict") == "minor"


async def test_declared_material_over_is_downgraded(
    sm: async_sessionmaker[AsyncSession],
) -> None:
    item_id = await _pending_declared(sm, _C.NEW, base_price=6)
    neuro = ModerationResult(
        approved=True,
        condition=_C.FAIR,
        confidence_category=1.0,
        confidence_condition=1.0,
        flags=["stain", "pilling"],
    )
    await process_item_moderation(sm, item_id, _FixedProvider(neuro))
    async with sm() as s:
        item = await s.get(Item, item_id)
        assert item is not None and item.status == ItemStatus.ACTIVE
        assert item.condition == _C.FAIR  # ≥2-level over → neuro price
        assert item.price_points == compute_price_points(6, _C.FAIR)
        assert item.defect_flags == ["stain", "pilling"]
        assert (item.moderation_meta or {}).get("condition_conflict") == "downgraded"


async def test_declared_modest_is_kept(sm: async_sessionmaker[AsyncSession]) -> None:
    item_id = await _pending_declared(sm, _C.FAIR, base_price=6)
    neuro = ModerationResult(
        approved=True, condition=_C.NEW, confidence_category=1.0, confidence_condition=1.0
    )
    await process_item_moderation(sm, item_id, _FixedProvider(neuro))
    async with sm() as s:
        item = await s.get(Item, item_id)
        assert item is not None and item.condition == _C.FAIR  # honesty not punished


async def test_material_conflict_low_confidence_to_review(
    sm: async_sessionmaker[AsyncSession],
) -> None:
    item_id = await _pending_declared(sm, _C.NEW, base_price=6)
    neuro = ModerationResult(
        approved=True, condition=_C.FAIR, confidence_category=1.0, confidence_condition=0.4
    )
    await process_item_moderation(sm, item_id, _FixedProvider(neuro))
    # Low neuro confidence → human, never a shaky auto-downgrade.
    assert await _status(sm, item_id) == ItemStatus.NEEDS_REVIEW


def test_gemini_parse_like_new_and_flags() -> None:
    r = _parse_gemini_payload(
        "m",
        {
            "is_clothing": True,
            "condition": "LIKE_NEW",
            "condition_confidence": 0.9,
            "defect_flags": ["pilling", "made_up_tag"],  # unknown tag dropped
            "best_tryon_photo_index": 2,
            "tryon_available": True,
        },
    )
    assert r.approved is True and r.condition == _C.LIKE_NEW
    assert r.flags == ["pilling"]  # vocabulary-filtered
    assert r.meta["best_tryon_photo_index"] == 2 and r.meta["tryon_available"] is True


def test_gemini_parse_unusable_to_review() -> None:
    r = _parse_gemini_payload("m", {"is_clothing": True, "condition": "UNUSABLE"})
    assert r.approved is True and r.condition is None and r.needs_manual_review is True


# ─────────────────────────── B-40: text moderation (Haiku) ────────────────────────────


def _anthropic_text_response(tool_input: dict[str, Any]) -> dict[str, Any]:
    """Shape of an Anthropic Messages response with a forced tool_use verdict."""
    block = {"type": "tool_use", "name": "report_text_moderation", "input": tool_input}
    return {"content": [block]}


class _FakeTextHttpClient:
    """Stand-in for httpx.AsyncClient in moderate_item_text: returns a canned tool_use response
    and records the outgoing request body (to assert data-minimisation)."""

    def __init__(self, payload: dict[str, Any], captured: dict[str, Any]) -> None:
        self._payload = payload
        self._captured = captured

    async def __aenter__(self) -> _FakeTextHttpClient:
        return self

    async def __aexit__(self, *_a: object) -> bool:
        return False

    async def post(self, url: str, *, headers: dict[str, str], json: dict[str, Any]) -> Any:
        self._captured["url"] = url
        self._captured["json"] = json

        class _Resp:
            def __init__(self, data: dict[str, Any]) -> None:
                self._data = data

            def raise_for_status(self) -> None:
                return None

            def json(self) -> dict[str, Any]:
                return self._data

        return _Resp(self._payload)


def _patch_text_http(
    monkeypatch: pytest.MonkeyPatch, payload: dict[str, Any], captured: dict[str, Any]
) -> None:
    def _factory(**_kw: object) -> _FakeTextHttpClient:
        return _FakeTextHttpClient(payload, captured)

    monkeypatch.setattr(mod_module.httpx, "AsyncClient", _factory)


def _anthropic_text_settings() -> Settings:
    # _env_file=None → do NOT read backend/.env (which carries the real key); all fields default.
    return Settings(_env_file=None, neuro_provider="anthropic", neuro_api_key="k")


async def test_text_moderation_skips_for_non_anthropic() -> None:
    """Anthropic-only screen — stub/gemini skip it (approve, no network call)."""
    s = Settings(_env_file=None, neuro_provider="stub")
    r = await moderate_item_text(s, title="Джинсы", description="почти новые")
    assert r.approved is True and r.meta.get("text_checked") is False


async def test_text_moderation_approves_clean(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: dict[str, Any] = {}
    _patch_text_http(
        monkeypatch, _anthropic_text_response({"prohibited": False, "reason": None}), captured
    )
    r = await moderate_item_text(
        _anthropic_text_settings(), title="Вязаная кофта", description="почти как новая"
    )
    assert r.approved is True and r.reason is None
    assert r.meta["text_checked"] is True and r.meta["trans_border"] is True
    # data-minimisation: only the listing text leaves РФ.
    blob = json.dumps(captured["json"], ensure_ascii=False)
    assert "Вязаная кофта" in blob
    for leaked in ("user_id", "phone", "district", "avatar", "owner"):
        assert leaked not in blob


async def test_text_moderation_rejects_prohibited(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: dict[str, Any] = {}
    _patch_text_http(
        monkeypatch,
        _anthropic_text_response({"prohibited": True, "reason": "продажа за деньги"}),
        captured,
    )
    r = await moderate_item_text(
        _anthropic_text_settings(), title="Куртка", description="продам, пишите в тг"
    )
    assert r.approved is False and r.reason == RejectionReason.PROHIBITED
    assert r.meta["text_reason"] == "продажа за деньги"


async def test_text_moderation_fails_open_on_error(monkeypatch: pytest.MonkeyPatch) -> None:
    """A transport blow-up must never block an upload → approve, text_checked False."""

    def _boom(**_kw: object) -> Any:
        raise RuntimeError("network down")

    monkeypatch.setattr(mod_module.httpx, "AsyncClient", _boom)
    r = await moderate_item_text(_anthropic_text_settings(), title="Шарф", description=None)
    assert r.approved is True and r.meta.get("text_checked") is False


def test_text_prompt_is_data_minimized() -> None:
    """Only the listing title + description feed the prompt — no user identifier."""
    body = _TEXT_PROMPT.format(title="Куртка Zara", description="звоните +79990001122")
    assert "Куртка Zara" in body and "звоните" in body
    for leaked in ("user_id", "phone_hash", "district", "avatar", "owner_id"):
        assert leaked not in body
    assert _TEXT_TOOL["name"] == "report_text_moderation"
    assert _TEXT_TOOL["input_schema"]["required"] == ["prohibited"]
