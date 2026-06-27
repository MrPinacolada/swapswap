"""Neuromoderation behind a swappable interface (D-05/D-29).

Providers:
- `StubModerationProvider` — MVP/dev/test default: auto-approve as GOOD, full confidence.
- `GeminiModerationProvider` — alpha real provider (D-29, owner-directed): Google Gemini
  Flash-Lite vision. FOREIGN (US) → trans-border (ст.12 152-ФЗ): only the photo bytes +
  a category hint leave РФ, NEVER any user field (data-minimization, license-engineer
  checklist). EXIF/GPS is already stripped upstream (Sprint 2, images.py).

`make_moderation_provider(settings, storage)` is the single swap point; `neuro_provider`
(stub | gemini) is the kill-switch — flip to "stub" + restart the worker to revert.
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
    meta: dict[str, Any] = field(default_factory=dict)


class ModerationProvider(Protocol):
    async def moderate(
        self, *, item_id: int, category_id: int, photo_keys: list[str]
    ) -> ModerationResult: ...


class StubModerationProvider:
    """Auto-approve every valid upload as GOOD at full confidence, keep submitted category.
    Dev/test default and the prod kill-switch — never routes to manual review."""

    async def moderate(
        self, *, item_id: int, category_id: int, photo_keys: list[str]
    ) -> ModerationResult:
        return ModerationResult(
            approved=True,
            condition=ItemCondition.GOOD,
            category_id=category_id,
            confidence_category=1.0,
            confidence_condition=1.0,
            needs_manual_review=False,
            meta={"provider": "stub", "auto_approved": True, "trans_border": False},
        )


# The fixed D-02 wardrobe taxonomy the model classifies against (no DB coupling in the
# provider — keeps it user-data-free).
_TAXONOMY = "ACCESSORIES, TOPS_BOTTOMS, KIDSWEAR, DRESSES, FOOTWEAR, BAGS, OUTERWEAR"

_GEMINI_PROMPT = (
    "Ты — модератор площадки отдачи б/у одежды даром. На фото — вещь, заявленная "
    "в категорию '{hint}'. Гардеробные категории: " + _TAXONOMY + ". "
    "Верни СТРОГО JSON без markdown со схемой: {{"
    '"is_clothing": bool, '
    '"category_confidence": number (0..1), '
    '"condition": "NEW"|"GOOD"|"FAIR", '
    '"condition_confidence": number (0..1), '
    '"prohibited": bool, '
    '"needs_review": bool}}'
)

_CONDITION_MAP = {
    "NEW": ItemCondition.NEW,
    "GOOD": ItemCondition.GOOD,
    "FAIR": ItemCondition.FAIR,
}


def _as_float(value: Any) -> float | None:
    try:
        return float(value) if value is not None else None
    except (TypeError, ValueError):
        return None


def _parse_gemini_payload(model_id: str, payload: dict[str, Any]) -> ModerationResult:
    """Map the model's JSON verdict → ModerationResult. Pure (network-free) for testability.
    A malformed/ambiguous verdict routes to the manual queue rather than mis-pricing."""
    meta: dict[str, Any] = {"provider": "gemini", "model": model_id, "trans_border": True}
    cat_conf = _as_float(payload.get("category_confidence"))
    cond_conf = _as_float(payload.get("condition_confidence"))

    if payload.get("prohibited") is True:
        return ModerationResult(
            approved=False,
            reason=RejectionReason.PROHIBITED,
            confidence_category=cat_conf,
            confidence_condition=cond_conf,
            meta=meta,
        )
    if payload.get("is_clothing") is False:
        return ModerationResult(
            approved=False,
            reason=RejectionReason.WRONG_CATEGORY,
            confidence_category=cat_conf,
            confidence_condition=cond_conf,
            meta=meta,
        )
    condition = _CONDITION_MAP.get(str(payload.get("condition", "")).upper())
    if condition is None:
        # Approved-looking but no usable condition → can't price → send to a human.
        return ModerationResult(
            approved=True,
            condition=None,
            needs_manual_review=True,
            confidence_category=cat_conf,
            confidence_condition=cond_conf,
            meta=meta,
        )
    return ModerationResult(
        approved=True,
        condition=condition,
        confidence_category=cat_conf,
        confidence_condition=cond_conf,
        needs_manual_review=bool(payload.get("needs_review", False)),
        meta=meta,
    )


class GeminiModerationProvider:
    """Google Gemini Flash-Lite vision adapter (D-29). Sends ONLY the photo bytes + a
    category hint — no user id/phone/name/geo (data-minimization). Timeout / transport /
    parse failure → manual queue (never auto-approve a thing we couldn't read)."""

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

    def _build_request(self, image_b64: str, mime: str, hint: str) -> dict[str, Any]:
        """The exact JSON body sent to Gemini. Carries the image + prompt ONLY — asserted
        by test to contain no user-identifying field (trans-border data-minimization)."""
        return {
            "contents": [
                {
                    "parts": [
                        {"text": _GEMINI_PROMPT.format(hint=hint)},
                        {"inline_data": {"mime_type": mime, "data": image_b64}},
                    ]
                }
            ],
            "generationConfig": {"responseMimeType": "application/json", "temperature": 0.0},
        }

    async def moderate(
        self, *, item_id: int, category_id: int, photo_keys: list[str]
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
        key = photo_keys[0]
        try:
            raw = await self._storage.get(key)
        except Exception:  # noqa: BLE001 — unreadable photo → human, not auto-anything
            _log.warning("moderation: could not read photo for item %s", item_id)
            return review
        mime = "image/png" if key.lower().endswith(".png") else "image/jpeg"
        body = self._build_request(base64.b64encode(raw).decode(), mime, str(category_id))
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


def make_moderation_provider(
    settings: Settings, storage: StorageProvider | None = None
) -> ModerationProvider:
    """Pick the provider by `neuro_provider` (the kill-switch). Falls back to the stub if a
    real provider is mis-configured (missing key/endpoint/storage) so the worker never dies."""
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
