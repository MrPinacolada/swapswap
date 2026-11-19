"""Провайдер мудбордов v4 (`SPEC.md` шаг 2): OpenAI Responses API, как беседа в ChatGPT.

Два вида вызова одной беседы: замысел (текст + структура, без рисования) и рисование мудборда N
(инструмент `image_generation`). `store=false`: у OpenAI беседа не хранится, поэтому каждый вызов
несёт её целиком — её фото, текст 1, ответ-замысел, команду (кэш токенов работает и так, прогон
18.11). Через KZ-прокси, как автопостинг. Заглушка — дев и тесты, без сети и денег.

Что уходит наружу: её ответы теста, рост и до трёх фото (только при согласии `mood_face`), без
имени и номера. Ни ключа, ни тела запроса в логах и текстах ошибок нет.
"""

from __future__ import annotations

import asyncio
import base64
import io
import json
import logging
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Protocol

import httpx
from PIL import Image, ImageDraw, ImageOps

from app.core.config import Settings
from app.core.egress import foreign_client
from app.services.mood import ai_xmp, consts
from app.services.mood import plan as mood_plan

_log = logging.getLogger("swap.mood.provider")

_RETRYABLE = frozenset({500, 502, 503, 504})


@dataclass(frozen=True)
class Photo:
    """Её фото для беседы: ≤ 1536 px без EXIF (JPEG; PNG остаётся PNG — `process_image`)."""

    slot: str
    data: bytes
    mime: str = "image/jpeg"


@dataclass(frozen=True)
class Turn:
    """Реплика беседы до текущей команды: `user` — текст, `assistant` — ответ модели."""

    role: str
    text: str


@dataclass(frozen=True)
class Spend:
    """Расход одного вызова. Токены картинки — отдельно (`tool_usage.image_gen`)."""

    text_in: int = 0
    text_cached: int = 0
    text_out: int = 0
    image_text_in: int = 0
    image_in: int = 0
    image_out: int = 0

    @property
    def usd_micro(self) -> int:
        c = consts
        return round(
            (self.text_in - self.text_cached) * c.USD_TEXT_IN
            + self.text_cached * c.USD_TEXT_CACHED
            + self.text_out * c.USD_TEXT_OUT
            + self.image_text_in * c.USD_IMAGE_TEXT_IN
            + self.image_in * c.USD_IMAGE_IN
            + self.image_out * c.USD_IMAGE_OUT
        )


@dataclass(frozen=True)
class PlanResult:
    plan: dict[str, Any]
    spend: Spend
    model: str
    response_id: str | None = None


@dataclass(frozen=True)
class BoardResult:
    image: bytes
    spend: Spend
    model: str
    response_id: str | None = None


class ImageError(Exception):
    """Вызов не дал результата. `reason` — код для журнала и экрана; `charged` — деньги могли уйти,
    `spend` — сколько, если ответ успел сказать."""

    def __init__(
        self,
        reason: str,
        *,
        charged: bool = False,
        spend: Spend | None = None,
        response_id: str | None = None,
    ) -> None:
        super().__init__(reason)
        self.reason = reason
        self.charged = charged
        self.spend = spend or Spend()
        self.response_id = response_id


class MoodBoardsProvider(Protocol):
    @property
    def name(self) -> str: ...

    @property
    def model(self) -> str: ...

    async def plan(self, photos: Sequence[Photo], turns: Sequence[Turn]) -> PlanResult: ...

    async def draw(self, photos: Sequence[Photo], turns: Sequence[Turn]) -> BoardResult: ...


ClientFactory = Callable[[float], httpx.AsyncClient]
Sleep = Callable[[float], Awaitable[None]]


def normalize_image(data: bytes) -> tuple[bytes, int, int]:
    """Картинка модели → JPEG q90 без чужих метаданных, с нашей меткой ИИ в XMP. Нечитаемое —
    `ImageError(bad_image)`: деньги ушли, картинки нет."""
    try:
        with Image.open(io.BytesIO(data)) as src:
            im = ImageOps.exif_transpose(src).convert("RGB")
            out = io.BytesIO()
            im.save(out, format="JPEG", quality=90, optimize=True, xmp=ai_xmp())
            return out.getvalue(), im.width, im.height
    except Exception as exc:  # noqa: BLE001 — любой мусор вместо картинки
        raise ImageError("bad_image", charged=True) from exc


def spend_of(body: Mapping[str, Any]) -> Spend:
    """`usage` (думающая модель) + `tool_usage.image_gen` (картинка) → расход."""

    def sub(m: Mapping[str, Any], k: str) -> Mapping[str, Any]:
        v = m.get(k)
        return v if isinstance(v, Mapping) else {}

    u = sub(body, "usage")
    det = sub(u, "input_tokens_details")
    ig = sub(sub(body, "tool_usage"), "image_gen")
    igd = sub(ig, "input_tokens_details")

    def n(m: Mapping[str, Any], k: str) -> int:
        try:
            return max(0, int(m.get(k) or 0))
        except (TypeError, ValueError):
            return 0

    image_in = n(igd, "image_tokens")
    image_text_in = n(igd, "text_tokens") if igd else n(ig, "input_tokens")
    return Spend(
        text_in=n(u, "input_tokens"),
        text_cached=min(n(det, "cached_tokens"), n(u, "input_tokens")),
        text_out=n(u, "output_tokens"),
        image_text_in=image_text_in,
        image_in=image_in,
        image_out=n(ig, "output_tokens"),
    )


def _input(photos: Sequence[Photo], turns: Sequence[Turn]) -> list[dict[str, Any]]:
    """Беседа целиком. Фото — в первой реплике, перед текстом 1 (как в прогоне)."""
    out: list[dict[str, Any]] = []
    for i, t in enumerate(turns):
        if t.role == "assistant":
            out.append({"role": "assistant", "content": [{"type": "output_text", "text": t.text}]})
            continue
        content: list[dict[str, Any]] = []
        if i == 0:
            content += [
                {
                    "type": "input_image",
                    "image_url": f"data:{p.mime};base64," + base64.b64encode(p.data).decode(),
                }
                for p in photos
            ]
        content.append({"type": "input_text", "text": t.text})
        out.append({"role": "user", "content": content})
    return out


def _tools() -> list[dict[str, Any]]:
    """Один список у замысла и у картинок: инструменты — начало запроса, по нему и кэш."""
    return [
        mood_plan.TOOL,
        {
            "type": "image_generation",
            "model": consts.IMAGE_MODEL,
            "size": consts.IMAGE_SIZE,
            "quality": consts.IMAGE_QUALITY,
        },
    ]


@dataclass
class OpenAIBoardsProvider:
    settings: Settings
    client_factory: ClientFactory = foreign_client
    sleep: Sleep = asyncio.sleep
    name: str = "openai"
    model: str = consts.TEXT_MODEL
    timeout_sec: float = float(consts.CALL_TIMEOUT_SEC)

    def _url(self) -> str:
        return f"{self.settings.openai_base_url.rstrip('/')}{consts.RESPONSES_PATH}"

    async def _post(self, body: Mapping[str, Any]) -> Mapping[str, Any]:
        """Один вызов с одним повтором на сеть и 5xx. Таймаут чтения — без повтора и «оплачено»:
        модель могла дорисовать и списать."""
        reason = "transport"
        for attempt in range(2):
            try:
                async with self.client_factory(self.timeout_sec) as client:
                    resp = await client.post(
                        self._url(),
                        headers={"Authorization": f"Bearer {self.settings.openai_api_key}"},
                        json=dict(body),
                    )
            except httpx.ReadTimeout as exc:
                raise ImageError("timeout", charged=True) from exc
            except httpx.TransportError as exc:
                reason = f"transport:{type(exc).__name__}"
                if attempt == 0:
                    await self.sleep(2.0)
                    continue
                raise ImageError(reason) from exc
            if resp.status_code in _RETRYABLE:
                reason = f"http_{resp.status_code}"
                if attempt == 0:
                    await self.sleep(2.0)
                    continue
                raise ImageError(reason)
            if resp.status_code == 429 and "insufficient_quota" in resp.text:
                raise ImageError("credits")  # кончился баланс — владельцу другой сигнал
            if resp.status_code == 429:
                raise ImageError("busy")
            if resp.status_code in (401, 403):
                raise ImageError("auth")
            if resp.status_code == 400 and "moderation" in resp.text:
                raise ImageError("refused")
            if resp.status_code >= 400:
                raise ImageError(f"http_{resp.status_code}")
            if len(resp.content) > consts.MAX_RESPONSE_BYTES:
                raise ImageError("too_large", charged=True)
            try:
                data = resp.json()
            except ValueError as exc:
                raise ImageError("bad_response", charged=True) from exc
            if not isinstance(data, Mapping):
                raise ImageError("bad_response", charged=True)
            return data
        raise ImageError(reason)

    async def plan(self, photos: Sequence[Photo], turns: Sequence[Turn]) -> PlanResult:
        data = await self._post(
            {
                "model": self.model,
                "store": False,
                "input": _input(photos, turns),
                "tools": _tools(),
                "tool_choice": {"type": "function", "name": mood_plan.TOOL_NAME},
            }
        )
        spend, rid = spend_of(data), _rid(data)
        if data.get("status") not in (None, "completed"):
            raise ImageError("incomplete", charged=True, spend=spend, response_id=rid)
        text = next(
            (
                str(o.get("arguments") or "")
                for o in data.get("output") or []
                if isinstance(o, Mapping)
                and o.get("type") == "function_call"
                and o.get("name") == mood_plan.TOOL_NAME
            ),
            "",
        )
        refusal = any(
            isinstance(c, Mapping) and c.get("type") == "refusal"
            for o in data.get("output") or []
            if isinstance(o, Mapping)
            for c in o.get("content") or []
        )
        if refusal:
            raise ImageError("refused", charged=True, spend=spend, response_id=rid)
        slots = [p.slot for p in photos]
        try:
            parsed = mood_plan.parse(json.loads(text), slots)
        except (ValueError, mood_plan.PlanError) as exc:
            raise ImageError("plan_bad", charged=True, spend=spend, response_id=rid) from exc
        return PlanResult(plan=parsed, spend=spend, model=self.model, response_id=rid)

    async def draw(self, photos: Sequence[Photo], turns: Sequence[Turn]) -> BoardResult:
        data = await self._post(
            {
                "model": self.model,
                "store": False,
                "input": _input(photos, turns),
                "tools": _tools(),
                "tool_choice": {"type": "image_generation"},
            }
        )
        spend, rid = spend_of(data), _rid(data)
        image = next(
            (
                str(o["result"])
                for o in data.get("output") or []
                if isinstance(o, Mapping)
                and o.get("type") == "image_generation_call"
                and o.get("result")
            ),
            None,
        )
        if image is None:
            raise ImageError("no_image", charged=True, spend=spend, response_id=rid)
        try:
            raw = base64.b64decode(image, validate=True)
        except ValueError as exc:
            raise ImageError("bad_image", charged=True, spend=spend, response_id=rid) from exc
        return BoardResult(image=raw, spend=spend, model=consts.IMAGE_MODEL, response_id=rid)


def _rid(data: Mapping[str, Any]) -> str | None:
    rid = data.get("id")
    return str(rid)[:64] if isinstance(rid, str) and rid else None


# ── заглушка ──────────────────────────────────────────────────────────────────────────────────

_STUB_PALETTES = ((236, 224, 208), (214, 222, 236), (238, 214, 222))


def _stub_plan(slots: Sequence[str]) -> dict[str, Any]:
    looks = [
        {"items": [{"category": "DRESSES_DRESSES", "color": "BEIGE"}]},
        {
            "items": [
                {"category": "BOTTOMS_SKIRTS", "color": "BLUE", "length": "MIDI"},
                {"category": "TOPS_SHIRTS", "color": "WHITE"},
            ]
        },
        {
            "items": [
                {"category": "BOTTOMS_JEANS", "color": "DENIM"},
                {"category": "TOPS_SWEATERS", "color": "BEIGE", "material": "KNIT"},
            ]
        },
    ]
    raw = {
        "plan": "1. Утро у моря: лён и солнце.\n2. Город вечером: синий и белый.\n"
        "3. Выходной: джинсы и мягкий трикотаж.",
        "boards": [
            {"title": t, "line": "Заглушка дев-стенда.", "palette": ["молочный"], "looks": looks}
            for t in ("Утро у моря", "Город вечером", "Выходной")
        ],
        "photos": [{"slot": s, "verdict": "ok"} for s in slots],
    }
    return mood_plan.parse(raw, slots)


@dataclass
class StubProvider:
    """Дев и тесты: замысел-заглушка и однотонный лист 4:5 с номером, без сети и денег."""

    name: str = "stub"
    model: str = "stub"
    plans: list[tuple[int, int]] = field(default_factory=list)

    async def plan(self, photos: Sequence[Photo], turns: Sequence[Turn]) -> PlanResult:
        self.plans.append((len(photos), len(turns)))
        return PlanResult(plan=_stub_plan([p.slot for p in photos]), spend=Spend(), model="stub")

    async def draw(self, photos: Sequence[Photo], turns: Sequence[Turn]) -> BoardResult:
        last = turns[-1].text if turns else ""
        n = next((int(ch) for ch in last if ch.isdigit()), 1)
        im = Image.new("RGB", (1024, 1280), _STUB_PALETTES[(n - 1) % 3])
        ImageDraw.Draw(im).text((60, 60), f"stub {n}", fill=(40, 33, 40))
        out = io.BytesIO()
        im.save(out, format="PNG")
        return BoardResult(image=out.getvalue(), spend=Spend(), model="stub")


def make_provider(settings: Settings) -> MoodBoardsProvider | None:
    """`None` — рисовать нечем (`off`, нет ключа, заглушка на проде): сборка отвечает
    `mood_unavailable`, как и пишет стартовый гард."""
    kind = settings.mood_image_provider
    if kind == "stub":
        return None if settings.is_prod else StubProvider()
    if kind == "openai" and settings.openai_api_key:
        return OpenAIBoardsProvider(settings)
    return None
