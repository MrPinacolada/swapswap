"""Neuromoderation behind a swappable interface (D-05/D-29).

Providers:
- `StubModerationProvider` — MVP/dev/test default: auto-approve, echo the user-declared condition,
  full confidence, no defects.
- `GeminiModerationProvider` — alpha real provider (D-29, owner-directed): Google Gemini
  Flash-Lite vision. FOREIGN (US) → trans-border (ст.12 152-ФЗ): only the item photo bytes +
  a category hint leave РФ, NEVER any user field nor the user's declared condition (the sanitizer
  stays INDEPENDENT so its verdict is an honest cross-check). EXIF/GPS stripped upstream.
- `AnthropicModerationProvider` — Claude vision (owner-directed dev/test): the SAME verdict shape
  via a forced tool call. FOREIGN (US) → trans-border like Gemini (D-05); Anthropic's API is
  no-train by default. Same data-minimization: only photo bytes + a category hint leave РФ.

B-05: sends ALL item photos (≤5) in one call + a structured `responseSchema` — category check,
an independent condition assessment (NEW/LIKE_NEW/GOOD/FAIR), defect tags (a descriptive axis),
and try-on-prep fields (best photo index/type) captured for the deferred fashn.ai feature.

`make_moderation_provider(settings, storage)` is the single swap point; `neuro_provider`
(stub | gemini | anthropic) is the kill-switch — flip to "stub" + restart the worker to revert.
"""

from __future__ import annotations

import base64
import enum
import json
import logging
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Protocol

import httpx

from app.core.config import Settings
from app.models.enums import ItemCondition

if TYPE_CHECKING:
    from app.services.storage import StorageProvider

_log = logging.getLogger("swap.moderation")

# B-05: defect axis shown to the receiver (descriptive, NOT a price input). Vocabulary is fixed so
# the model can't invent tags and the mobile card can map each to a label.
DEFECT_FLAGS: tuple[str, ...] = (
    "stain",
    "pilling",
    "tear",
    "zipper_button",
    "stretched",
    "pet_smell",
    "discoloration",
)
_MAX_PHOTOS_TO_MODEL = 5


class RejectionReason(enum.StrEnum):
    PHOTO_UNCLEAR = "photo_unclear"
    WRONG_CATEGORY = "wrong_category"
    PROHIBITED = "prohibited"


# User-facing reason copy (UX gate §5; PROHIBITED revised by Sprint-7 UX gate — process
# language, not accusation, with a path to the Community Rules).
REASON_TEXT: dict[RejectionReason, str] = {
    RejectionReason.PHOTO_UNCLEAR: "Фото не показывает вещь. Попробуй снять при хорошем освещении.",
    RejectionReason.WRONG_CATEGORY: "Это не похоже на одежду. В SWAP только гардероб.",
    RejectionReason.PROHIBITED: (
        "Вещь не прошла проверку по правилам сообщества — возможно, она не входит "
        "в разрешённые категории. Загляни в Правила сообщества, чтобы узнать подробнее."
    ),
}


@dataclass(frozen=True)
class ModerationResult:
    approved: bool
    condition: ItemCondition | None = None
    category_id: int | None = None  # confirmed/corrected category (None = keep submitted)
    reason: RejectionReason | None = None
    # Per-axis confidence (D-27). Condition is the higher-stakes axis — it sets the price
    # (D-02), so low confidence there must route to the manual queue, not silently price.
    confidence_category: float | None = None
    confidence_condition: float | None = None
    # The provider may demand a human even when confidence is high (borderline-prohibited).
    needs_manual_review: bool = False
    # B-05: neuro-detected defect tags (subset of DEFECT_FLAGS), descriptive only.
    flags: list[str] = field(default_factory=list)
    meta: dict[str, Any] = field(default_factory=dict)


class ModerationProvider(Protocol):
    async def moderate(
        self,
        *,
        item_id: int,
        category_id: int,
        category_key: str,
        declared_condition: ItemCondition | None,
        photo_keys: list[str],
    ) -> ModerationResult: ...


class StubModerationProvider:
    """Auto-approve every valid upload, echoing the user-declared condition (or GOOD if none) at
    full confidence with no defects. Dev/test default and the prod kill-switch — never routes to
    manual review and never disagrees with the user (so dev flows price at the declared level)."""

    async def moderate(
        self,
        *,
        item_id: int,
        category_id: int,
        category_key: str,
        declared_condition: ItemCondition | None,
        photo_keys: list[str],
    ) -> ModerationResult:
        return ModerationResult(
            approved=True,
            condition=declared_condition or ItemCondition.GOOD,
            category_id=category_id,
            confidence_category=1.0,
            confidence_condition=1.0,
            flags=[],
            meta={"provider": "stub", "auto_approved": True, "trans_border": False},
        )


# The fixed D-02 wardrobe taxonomy the model classifies against (no DB coupling in the
# provider — keeps it user-data-free).
_TAXONOMY = (
    "ACCESSORIES, TOPS_BOTTOMS, KIDSWEAR, DRESSES, FOOTWEAR, BAGS, OUTERWEAR, "
    "SPORTSWEAR, NIGHTWEAR, SWIMWEAR, FORMAL_ACCESSORIES"  # D-41: keep in sync with CATEGORY_SEED
)

_GEMINI_PROMPT = (
    "Ты — модератор площадки, где люди бесплатно отдают б/у одежду, обувь и аксессуары. "
    "На фото (1–5 кадров, индексация с 0) — ОДНА вещь, заявленная в категорию '{hint}'. "
    "Гардеробные категории: " + _TAXONOMY + ". "
    "Оцени НЕЗАВИСИМО, не зная, какое состояние указал пользователь. "
    "Шкала состояния: NEW — не носили; LIKE_NEW — надевали пару раз, износа нет; "
    "GOOD — б/у, опрятное, мелкие следы; FAIR — заметный износ, но вещь рабочая; "
    "UNUSABLE — рваное/грязное/негодное к передаче или вещь не распознаётся. "
    "Дефект-теги (ставь только реально видимые): stain (пятно), pilling (катышки), "
    "tear (дыра/разрыв), zipper_button (дефект молнии/пуговиц), stretched (растянуто), "
    "pet_smell (след питомца/запах), discoloration (выцветание). "
    "best_tryon_photo_index — индекс кадра, где вещь видна целиком спереди, ровно, на нейтральном "
    "фоне (лучший для виртуальной примерки); null, если такого нет. "
    "Будь строгим к запрещёнке, но не придирайся к бытовому качеству фото — это обычные люди "
    "со смартфонами, а не магазин. Верни СТРОГО JSON по заданной схеме."
)

# Gemini structured-output schema (subset of OpenAPI). Forces a parseable object; a partial/
# malformed response still routes to the manual queue (fail-to-human, never auto-price).
_GEMINI_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "is_clothing": {"type": "boolean"},
        "category_confidence": {"type": "number"},
        "category_consistent": {"type": "boolean"},
        "condition": {
            "type": "string",
            "enum": ["NEW", "LIKE_NEW", "GOOD", "FAIR", "UNUSABLE"],
        },
        "condition_confidence": {"type": "number"},
        "prohibited": {"type": "boolean"},
        "needs_review": {"type": "boolean"},
        "defect_flags": {"type": "array", "items": {"type": "string", "enum": list(DEFECT_FLAGS)}},
        "best_tryon_photo_index": {"type": "integer", "nullable": True},
        "best_tryon_photo_type": {
            "type": "string",
            "enum": ["flat_lay", "model", "other"],
            "nullable": True,
        },
        "tryon_available": {"type": "boolean"},
    },
    "required": [
        "is_clothing",
        "category_confidence",
        "condition",
        "condition_confidence",
        "prohibited",
        "needs_review",
        "defect_flags",
        "tryon_available",
    ],
}

_CONDITION_MAP = {
    "NEW": ItemCondition.NEW,
    "LIKE_NEW": ItemCondition.LIKE_NEW,
    "GOOD": ItemCondition.GOOD,
    "FAIR": ItemCondition.FAIR,
    # UNUSABLE has no ItemCondition — it routes to manual review (can't auto-price it).
}


def _as_float(value: Any) -> float | None:
    try:
        return float(value) if value is not None else None
    except (TypeError, ValueError):
        return None


def _clean_flags(value: Any) -> list[str]:
    """Keep only known defect tags (the model can't smuggle arbitrary strings into the card)."""
    if not isinstance(value, list):
        return []
    return [f for f in value if isinstance(f, str) and f in DEFECT_FLAGS]


def _tryon_meta(payload: dict[str, Any]) -> dict[str, Any]:
    """Capture try-on-prep fields for the deferred fashn.ai feature (B-05: store, don't use)."""
    idx = payload.get("best_tryon_photo_index")
    return {
        "tryon_available": bool(payload.get("tryon_available", False)),
        "best_tryon_photo_index": idx if isinstance(idx, int) else None,
        "best_tryon_photo_type": payload.get("best_tryon_photo_type"),
    }


def _parse_gemini_payload(
    model_id: str, payload: dict[str, Any], *, provider: str = "gemini"
) -> ModerationResult:
    """Map the model's JSON verdict → ModerationResult. Pure (network-free) for testability.
    A malformed/ambiguous verdict routes to the manual queue rather than mis-pricing. Shared by the
    Gemini and Anthropic providers (identical verdict shape); `provider` only tags the meta."""
    meta: dict[str, Any] = {"provider": provider, "model": model_id, "trans_border": True}
    meta.update(_tryon_meta(payload))
    cat_conf = _as_float(payload.get("category_confidence"))
    cond_conf = _as_float(payload.get("condition_confidence"))
    flags = _clean_flags(payload.get("defect_flags"))

    if payload.get("prohibited") is True:
        return ModerationResult(
            approved=False,
            reason=RejectionReason.PROHIBITED,
            confidence_category=cat_conf,
            confidence_condition=cond_conf,
            flags=flags,
            meta=meta,
        )
    if payload.get("is_clothing") is False:
        return ModerationResult(
            approved=False,
            reason=RejectionReason.WRONG_CATEGORY,
            confidence_category=cat_conf,
            confidence_condition=cond_conf,
            flags=flags,
            meta=meta,
        )
    condition = _CONDITION_MAP.get(str(payload.get("condition", "")).upper())
    if condition is None:
        # UNUSABLE or unparseable → can't price → send to a human.
        return ModerationResult(
            approved=True,
            condition=None,
            needs_manual_review=True,
            confidence_category=cat_conf,
            confidence_condition=cond_conf,
            flags=flags,
            meta=meta,
        )
    return ModerationResult(
        approved=True,
        condition=condition,
        confidence_category=cat_conf,
        confidence_condition=cond_conf,
        needs_manual_review=bool(payload.get("needs_review", False)),
        flags=flags,
        meta=meta,
    )


class GeminiModerationProvider:
    """Google Gemini Flash-Lite vision adapter (D-29). Sends ONLY the item photo bytes (≤5) + a
    category hint — no user id/phone/name/geo and NOT the declared condition (independent sanitizer,
    data-minimization). Timeout / transport / parse failure → manual queue (never auto-approve a
    thing we couldn't read)."""

    def __init__(
        self,
        *,
        api_key: str,
        endpoint: str,
        model_id: str,
        timeout_sec: int,
        no_train: bool,
        storage: StorageProvider,
    ) -> None:
        self._api_key = api_key
        self._endpoint = endpoint.rstrip("/")
        self._model_id = model_id
        self._timeout = timeout_sec
        self._no_train = no_train
        self._storage = storage

    def _build_request(self, images: list[tuple[str, str]], hint: str) -> dict[str, Any]:
        """The exact JSON body sent to Gemini. Carries the images + prompt + schema ONLY —
        asserted by test to contain no user-identifying field (trans-border data-minimization)."""
        parts: list[dict[str, Any]] = [{"text": _GEMINI_PROMPT.format(hint=hint)}]
        for image_b64, mime in images:
            parts.append({"inline_data": {"mime_type": mime, "data": image_b64}})
        return {
            "contents": [{"parts": parts}],
            "generationConfig": {
                "responseMimeType": "application/json",
                "responseSchema": _GEMINI_SCHEMA,
                "temperature": 0.0,
            },
        }

    async def moderate(
        self,
        *,
        item_id: int,
        category_id: int,
        category_key: str,
        declared_condition: ItemCondition | None,
        photo_keys: list[str],
    ) -> ModerationResult:
        review = ModerationResult(
            approved=True,
            condition=None,
            needs_manual_review=True,
            meta={
                "provider": "gemini",
                "model": self._model_id,
                "trans_border": True,
                "fallback": "manual_review",
            },
        )
        if not photo_keys:
            return review
        images: list[tuple[str, str]] = []
        for key in photo_keys[:_MAX_PHOTOS_TO_MODEL]:
            try:
                raw = await self._storage.get(key)
            except Exception:  # noqa: BLE001 — unreadable photo → skip it; all unreadable → human
                _log.warning("moderation: could not read photo %s for item %s", key, item_id)
                continue
            mime = "image/png" if key.lower().endswith(".png") else "image/jpeg"
            images.append((base64.b64encode(raw).decode(), mime))
        if not images:
            return review
        body = self._build_request(images, category_key)
        url = f"{self._endpoint}/v1beta/models/{self._model_id}:generateContent"
        headers = {"x-goog-api-key": self._api_key, "Content-Type": "application/json"}
        if self._no_train:
            # Best-effort no-train signal; the binding control is the account-level setting.
            headers["x-goog-user-project-no-train"] = "true"
        try:
            async with httpx.AsyncClient(timeout=self._timeout) as client:
                resp = await client.post(url, headers=headers, json=body)
                resp.raise_for_status()
                text = resp.json()["candidates"][0]["content"]["parts"][0]["text"]
                payload = json.loads(text)
        except Exception:  # noqa: BLE001 — timeout/transport/shape → manual queue (D-29 cost-guard)
            _log.warning("moderation: gemini call failed for item %s → manual queue", item_id)
            return review
        return _parse_gemini_payload(self._model_id, payload)


# ── Anthropic (Claude) vision provider ──────────────────────────────────────────────────────
# Same verdict shape as Gemini (reuses _parse_gemini_payload) but structured output is FORCED via
# tool-use (Claude fills the tool's input_schema) instead of Gemini's responseSchema. Anthropic's
# commercial API does NOT train on inputs by default → no per-request no-train header needed; a
# plus for the trans-border (ст.12 152-ФЗ) posture. Only photo bytes + a category hint leave РФ.
def _anthropic_input_schema() -> dict[str, Any]:
    """`_GEMINI_SCHEMA` as valid JSON Schema for a Claude tool: OpenAPI `nullable: true` becomes a
    `["<type>", "null"]` union. Derived from the Gemini schema so the two never drift."""
    props: dict[str, Any] = {}
    for name, raw in _GEMINI_SCHEMA["properties"].items():
        spec = dict(raw)
        if spec.pop("nullable", None) and isinstance(spec.get("type"), str):
            spec["type"] = [spec["type"], "null"]
        props[name] = spec
    return {"type": "object", "properties": props, "required": list(_GEMINI_SCHEMA["required"])}


_ANTHROPIC_TOOL: dict[str, Any] = {
    "name": "report_moderation",
    "description": "Верни вердикт модерации вещи строго по полям схемы.",
    "input_schema": _anthropic_input_schema(),
}


def _extract_tool_input(data: dict[str, Any]) -> dict[str, Any] | None:
    """Pull the forced tool_use input (the structured verdict) out of a Messages response."""
    for block in data.get("content", []):
        if isinstance(block, dict) and block.get("type") == "tool_use":
            payload = block.get("input")
            if isinstance(payload, dict):
                return payload
    return None


class AnthropicModerationProvider:
    """Anthropic Claude vision adapter. Sends ONLY item photo bytes (≤5) + a category hint — no user
    field, NOT the declared condition (independent sanitizer, data-minimization). Structured output
    via a forced tool call; timeout / transport / missing-tool → manual queue (never auto-approve a
    thing we couldn't read)."""

    def __init__(
        self,
        *,
        api_key: str,
        endpoint: str,
        model_id: str,
        timeout_sec: int,
        no_train: bool,
        storage: StorageProvider,
        max_tokens: int = 1024,
    ) -> None:
        self._api_key = api_key
        self._endpoint = endpoint.rstrip("/")
        self._model_id = model_id
        self._timeout = timeout_sec
        self._no_train = no_train  # Anthropic API is no-train by default; kept for parity/meta.
        self._storage = storage
        self._max_tokens = max_tokens

    def _build_request(self, images: list[tuple[str, str]], hint: str) -> dict[str, Any]:
        """The exact JSON body sent to Anthropic — images + prompt + the forced tool ONLY.
        Asserted by test to carry no user-identifying field (trans-border data-minimization)."""
        content: list[dict[str, Any]] = [{"type": "text", "text": _GEMINI_PROMPT.format(hint=hint)}]
        for image_b64, mime in images:
            content.append(
                {
                    "type": "image",
                    "source": {"type": "base64", "media_type": mime, "data": image_b64},
                }
            )
        # NB: no `temperature` — deprecated on newer Claude models (sonnet-5+) → 400. The forced
        # tool call already pins the output shape; determinism isn't a knob here.
        return {
            "model": self._model_id,
            "max_tokens": self._max_tokens,
            "tools": [_ANTHROPIC_TOOL],
            "tool_choice": {"type": "tool", "name": _ANTHROPIC_TOOL["name"]},
            "messages": [{"role": "user", "content": content}],
        }

    async def moderate(
        self,
        *,
        item_id: int,
        category_id: int,
        category_key: str,
        declared_condition: ItemCondition | None,
        photo_keys: list[str],
    ) -> ModerationResult:
        review = ModerationResult(
            approved=True,
            condition=None,
            needs_manual_review=True,
            meta={
                "provider": "anthropic",
                "model": self._model_id,
                "trans_border": True,
                "fallback": "manual_review",
            },
        )
        if not photo_keys:
            return review
        images: list[tuple[str, str]] = []
        for key in photo_keys[:_MAX_PHOTOS_TO_MODEL]:
            try:
                raw = await self._storage.get(key)
            except Exception:  # noqa: BLE001 — unreadable photo → skip it; all unreadable → human
                _log.warning("moderation: could not read photo %s for item %s", key, item_id)
                continue
            mime = "image/png" if key.lower().endswith(".png") else "image/jpeg"
            images.append((base64.b64encode(raw).decode(), mime))
        if not images:
            return review
        body = self._build_request(images, category_key)
        url = f"{self._endpoint}/v1/messages"
        headers = {
            "x-api-key": self._api_key,
            "anthropic-version": "2023-06-01",
            "content-type": "application/json",
        }
        try:
            async with httpx.AsyncClient(timeout=self._timeout) as client:
                resp = await client.post(url, headers=headers, json=body)
                resp.raise_for_status()
                payload = _extract_tool_input(resp.json())
        except Exception:  # noqa: BLE001 — timeout/transport/shape → manual queue (D-29 cost-guard)
            _log.warning("moderation: anthropic call failed for item %s → manual queue", item_id)
            return review
        if payload is None:  # forced tool didn't come back → can't trust a verdict → human
            return review
        return _parse_gemini_payload(self._model_id, payload, provider="anthropic")


def make_moderation_provider(
    settings: Settings, storage: StorageProvider | None = None
) -> ModerationProvider:
    """Pick the provider by `neuro_provider` (stub | gemini | anthropic — the kill-switch). Falls
    back to the stub if a real provider is mis-configured (missing key/storage) so the worker never
    dies."""
    if settings.neuro_provider == "anthropic":
        if settings.neuro_api_key and storage is not None:
            endpoint = settings.neuro_endpoint
            if not endpoint or "googleapis.com" in endpoint:  # leftover Gemini default → Anthropic
                endpoint = "https://api.anthropic.com"
            model = settings.neuro_model_id
            if not model or model == "gemini-flash-lite-latest":  # Gemini default → Claude default
                model = "claude-sonnet-5"
            return AnthropicModerationProvider(
                api_key=settings.neuro_api_key,
                endpoint=endpoint,
                model_id=model,
                timeout_sec=settings.neuro_timeout_sec,
                no_train=settings.neuro_no_train,
                storage=storage,
            )
        _log.warning("neuro_provider=anthropic but mis-configured → falling back to stub")
    if settings.neuro_provider == "gemini":
        if settings.neuro_api_key and settings.neuro_endpoint and storage is not None:
            return GeminiModerationProvider(
                api_key=settings.neuro_api_key,
                endpoint=settings.neuro_endpoint,
                model_id=settings.neuro_model_id or "gemini-flash-lite-latest",
                timeout_sec=settings.neuro_timeout_sec,
                no_train=settings.neuro_no_train,
                storage=storage,
            )
        _log.warning("neuro_provider=gemini but mis-configured → falling back to stub")
    return StubModerationProvider()


# ── B-40: text moderation (title/description) ────────────────────────────────────────────────
# A cheap Haiku screen of the listing TEXT for prohibited goods, contacts-to-bypass-the-app,
# toxicity, and selling-for-money (the platform is give-away only). Separate from photo moderation
# and run FIRST, so a prohibited listing is rejected before the pricier vision call. Anthropic-only
# for now (owner's Claude key); stub/gemini skip (approve). Fail-open on transport error — photos
# stay the primary gate, an upload must never be blocked by a text-check hiccup. Data-minimisation:
# only title + description leave РФ (no user id/phone/geo); trans-border like the photo path (D-05).
_TEXT_MODEL = "claude-haiku-4-5-20251001"

_TEXT_TOOL: dict[str, Any] = {
    "name": "report_text_moderation",
    "description": "Вердикт модерации текста объявления.",
    "input_schema": {
        "type": "object",
        "properties": {
            "prohibited": {"type": "boolean"},
            "reason": {"type": ["string", "null"]},
        },
        "required": ["prohibited"],
    },
}

_TEXT_PROMPT = (
    "Ты — модератор ТЕКСТА объявления на площадке, где отдают б/у одежду, обувь и аксессуары "
    "ДАРОМ. Проверь название и описание на запрещённое: незаконные/запрещённые товары, "
    "оскорбления и токсичность, спам, попытку увести сделку из приложения или продать за "
    "деньги (телефон, мессенджер, ссылка, цена, «продам», «пишите в тг» — площадка ТОЛЬКО "
    "про дарение даром). Обычные слова про одежду и бытовое состояние — НЕ нарушение. Верни "
    "prohibited (true при нарушении) и краткую причину.\n"
    "Название: «{title}»\nОписание: «{description}»"
)


@dataclass(frozen=True)
class TextModerationResult:
    approved: bool
    reason: RejectionReason | None = None
    meta: dict[str, Any] = field(default_factory=dict)


async def moderate_item_text(
    settings: Settings, *, title: str, description: str | None
) -> TextModerationResult:
    """B-40: cheap Haiku screen of the listing text. Runs only for the anthropic provider; other
    providers skip (approve). Fail-open on any transport/shape error."""
    if settings.neuro_provider != "anthropic" or not settings.neuro_api_key:
        return TextModerationResult(approved=True, meta={"text_checked": False})
    endpoint = settings.neuro_endpoint
    if not endpoint or "googleapis.com" in endpoint:  # leftover Gemini default → Anthropic
        endpoint = "https://api.anthropic.com"
    body = {
        "model": _TEXT_MODEL,
        "max_tokens": 256,
        "tools": [_TEXT_TOOL],
        "tool_choice": {"type": "tool", "name": _TEXT_TOOL["name"]},
        "messages": [
            {
                "role": "user",
                "content": _TEXT_PROMPT.format(title=title, description=description or "—"),
            }
        ],
    }
    headers = {
        "x-api-key": settings.neuro_api_key,
        "anthropic-version": "2023-06-01",
        "content-type": "application/json",
    }
    try:
        async with httpx.AsyncClient(timeout=settings.neuro_timeout_sec) as client:
            url = f"{endpoint.rstrip('/')}/v1/messages"
            resp = await client.post(url, headers=headers, json=body)
            resp.raise_for_status()
            payload = _extract_tool_input(resp.json())
    except Exception:  # noqa: BLE001 — fail-open: never block an upload on a text-check hiccup
        _log.warning("text moderation call failed → fail-open (approve)")
        return TextModerationResult(approved=True, meta={"text_checked": False})
    if payload is None:
        return TextModerationResult(approved=True, meta={"text_checked": False})
    meta: dict[str, Any] = {
        "text_checked": True,
        "text_provider": "anthropic",
        "text_model": _TEXT_MODEL,
        "trans_border": True,
    }
    if payload.get("prohibited") is True:
        meta["text_reason"] = payload.get("reason")
        return TextModerationResult(approved=False, reason=RejectionReason.PROHIBITED, meta=meta)
    return TextModerationResult(approved=True, meta=meta)
