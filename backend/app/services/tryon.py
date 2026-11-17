"""Virtual try-on behind a swappable interface (B-13/D-37).

Providers:
- `StubTryOnProvider` — dev/test default + revert target: echoes the garment image back (no
  foreign call, no spend) so the whole flow is exercisable offline.
- `FashnTryOnProvider` — alpha real provider: fashn.ai image-to-image (POST /v1/run → poll
  /v1/status/{id} → fetch output). FOREIGN (US) → trans-border (ст.12). Reached via a KZ
  pass-through proxy (set `tryon_endpoint`; see memory ai-providers-kz-vps). Sends ONLY the two
  image byte-strings (garment + the user's body photo) + a category hint — no user id/name/geo.

The body photo is the caller's responsibility to store RF-first + delete-after-fetch (ст.18 ч.5);
this module only does the foreign call. `make_tryon_provider(settings)` is the single swap point;
`tryon_provider` (disabled | fashn) is the kill-switch.
"""

from __future__ import annotations

import asyncio
import base64
import ipaddress
import logging
import socket
import time
from collections.abc import Sequence
from typing import Protocol
from urllib.parse import urlsplit

import httpx

from app.core.config import Settings, get_settings
from app.core.egress import foreign_client
from app.core.errors import AppError
from app.services import fashn_credits

_log = logging.getLogger("swap.tryon")


def _is_forbidden_ip(ip: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    return ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast


async def _assert_safe_output_url(url: str) -> None:
    """QS-M6 (B-65): SSRF guard on the provider-returned result URL. `run()` fetches whatever URL
    fashn puts in status.output[0] and hands the bytes back to the user — a malicious/compromised
    provider response (or an on-path attacker if the endpoint is a plaintext KZ proxy) could point
    it at http://169.254.169.254/… or http://localhost:… to read internal resources. Require HTTPS
    and reject hosts in private/loopback/link-local/reserved ranges — и для IP-литералов, и для
    DNS-имён (security LOW 2026-07-24: раньше https://rebind.attacker.com → 169.254.x.x проходил).
    DNS резолвится локально ТОЛЬКО на прямом пути: с KZ CONNECT-прокси резолв уезжает на прокси-бокс
    (локальная проверка бессмысленна, а внутренняя сеть бэка оттуда недостижима). Остаточный TOCTOU
    классического rebind (повторный резолв при connect) принят: follow_redirects=False + короткое
    окно; полный пиннинг IP в httpx не оправдан для alpha."""
    parts = urlsplit(url)
    if parts.scheme != "https" or not parts.hostname:
        raise TryOnError()
    host = parts.hostname
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        if get_settings().egress_proxy_url:
            return  # резолвит KZ-прокси — см. докстринг
        try:
            infos = await asyncio.get_running_loop().getaddrinfo(host, 443, type=socket.SOCK_STREAM)
        except OSError as exc:  # не резолвится → результат всё равно не скачать
            raise TryOnError() from exc
        for info in infos:
            if _is_forbidden_ip(ipaddress.ip_address(str(info[4][0]))):
                raise TryOnError() from None  # rebind: имя ведёт в приватный диапазон
        return
    if _is_forbidden_ip(ip):
        raise TryOnError()


# D-57: группы, где виртуальная примерка осмысленна и разрешена (зеркалится мобильным
# lib/tryon.ts FIT_GROUPS). Детское — owner-запрет (примерка детской вещи на взрослом фото
# бессмысленна и этически сомнительна); обувь/сумки/аксессуары/домашнее — не «садятся».
TRYON_FIT_GROUPS = frozenset({"TOPS", "BOTTOMS", "DRESSES", "OUTERWEAR", "SWIMWEAR"})

# fashn garment categories. We map the D-44 type-GROUP → fashn's coarse buckets; "auto" lets the
# model infer when we're unsure (footwear/accessories/bags aren't wearable garments → also auto).
_FASHN_CATEGORY = {
    "TOPS": "tops",
    "BOTTOMS": "bottoms",
    "DRESSES": "one-pieces",
    "OUTERWEAR": "tops",
    "SWIMWEAR": "auto",
    "UNDERWEAR_HOME": "auto",
    "KIDS": "auto",
    "FOOTWEAR": "auto",
    "ACCESSORIES": "auto",
    "BAGS": "auto",
}


def fashn_category(group_key: str | None) -> str:
    """D-44: keyed on the item's type-GROUP (Category.group_key), not the atomic category."""
    return _FASHN_CATEGORY.get((group_key or "").upper(), "auto")


class TryOnError(AppError):
    """A try-on call failed (provider error / timeout / unusable result). 502 — distinct from the
    consent gate (403) and the cost-guard (429) so the mobile can show the right retry copy."""

    def __init__(self, message: str = "Не получилось примерить. Попробуй ещё раз.") -> None:
        super().__init__("tryon_failed", message, 502)


class TryOnProvider(Protocol):
    async def run(
        self,
        *,
        garment: bytes,
        model: bytes,
        category: str,
        garment_mime: str,
        model_mime: str,
        generation_mode: str | None = None,
    ) -> bytes: ...


#: Образ одним запросом (SPEC-2, шаг 11). Запрос синхронный и идёт 45–60 с (прогон 16.11), поэтому
#: свой запас времени, а не `tryon_timeout_sec` цепочки. Константа, а не env: это свойство способа.
AGENT_TIMEOUT_SEC = 150
#: Сколько вещей берём за раз: у fashn до шести картинок на запрос, одна из них — человек.
AGENT_MAX_GARMENTS = 5
_AGENT_ORDINALS = ("second", "third", "fourth", "fifth", "sixth")
#: Слово вещи в задании — только из закрытого списка по слоту: ни названий из фида, ни текста
#: человека в запрос не попадает.
AGENT_SLOT_WORD = {
    "TOP": "top",
    "BOTTOM": "bottoms",
    "DRESS": "dress",
    "OUTERWEAR": "outerwear",
}


def agent_prompt(slots: Sequence[str], *, dressed: bool) -> str:
    """Задание для `/v1/agent/images`: человек на первой картинке, вещи на следующих. `dressed` —
    на первой картинке она уже в части образа (кадр из кэша цепочки): эти вещи не трогать."""
    parts = [
        f"the {AGENT_SLOT_WORD.get(slot, 'garment')} from the {_AGENT_ORDINALS[i]} image"
        for i, slot in enumerate(slots)
    ]
    keep = (
        "Keep everything she is already wearing and add these garments on top. " if dressed else ""
    )
    return (
        "Virtual try-on. Dress the woman in the first image in: "
        + ", ".join(parts)
        + ". All listed garments must be worn together in one final image. "
        + keep
        + "Keep her face, hair, body shape, pose, framing and background exactly as in the first "
        "image. Do not add other clothes or accessories. Return exactly one final image."
    )


class StubTryOnProvider:
    """Echo the garment image (dev/test default + prod kill-switch). No foreign call, no spend —
    the mobile flow renders SOMETHING so the loop is testable without fashn credits."""

    async def run(
        self,
        *,
        garment: bytes,
        model: bytes,
        category: str,
        garment_mime: str,
        model_mime: str,
        generation_mode: str | None = None,
    ) -> bytes:
        return garment

    async def run_look(
        self,
        *,
        model: bytes,
        model_mime: str,
        garments: Sequence[tuple[bytes, str, str]],
        dressed: bool = False,
        generation_mode: str | None = None,
    ) -> bytes:
        return garments[-1][0]


class FashnTryOnProvider:
    """fashn.ai image-to-image adapter. Submits the job, polls until it settles, fetches the
    output bytes. Any non-completed terminal state / timeout / transport error → TryOnError (the
    caller keeps no charge and tells the user to retry)."""

    def __init__(
        self,
        *,
        api_key: str,
        endpoint: str,
        model_id: str,
        timeout_sec: int,
        poll_interval_sec: float,
        no_train: bool,
        generation_mode: str = "fast",
        resolution: str = "1k",
    ) -> None:
        self._api_key = api_key
        self._endpoint = endpoint.rstrip("/")
        self._model_id = model_id
        self._timeout = timeout_sec
        self._poll = poll_interval_sec
        self._no_train = no_train
        self._generation_mode = generation_mode
        self._resolution = resolution

    @staticmethod
    def _data_url(data: bytes, mime: str) -> str:
        return f"data:{mime};base64,{base64.b64encode(data).decode()}"

    def _run_body(
        self,
        *,
        garment: bytes,
        model: bytes,
        category: str,
        garment_mime: str,
        model_mime: str,
        generation_mode: str | None = None,
    ) -> dict[str, object]:
        """/v1/run request body. Try-On Max и v1.x различаются схемой inputs — держим обе, чтобы
        откат был одним env-флипом TRYON_MODEL_ID."""
        if self._model_id.startswith("tryon-max"):
            # Max: product_image (не garment_image), категорию определяет сам. СТОИМОСТЬ зависит
            # от режима: fast/1k = 1 кредит (паритет v1.6), balanced = 2, quality = 3 — режим
            # двигает COGS примерки (экономика D-55), менять только с пересчётом пакетов.
            return {
                "model_name": self._model_id,
                "inputs": {
                    "model_image": self._data_url(model, model_mime),
                    "product_image": self._data_url(garment, garment_mime),
                    "generation_mode": generation_mode or self._generation_mode,
                    "resolution": self._resolution,
                    "num_images": 1,  # явный 1 — дефолт-дрейф провайдера не умножит счёт
                },
            }
        return {
            "model_name": self._model_id,
            "inputs": {
                "model_image": self._data_url(model, model_mime),
                "garment_image": self._data_url(garment, garment_mime),
                "category": category,
            },
        }

    def _headers(self) -> dict[str, str]:
        headers = {"Authorization": f"Bearer {self._api_key}", "Content-Type": "application/json"}
        if self._no_train:
            # Best-effort no-train signal; the binding control is the account-level DPA (R-08).
            headers["X-Fashn-No-Train"] = "true"
        return headers

    async def run(
        self,
        *,
        garment: bytes,
        model: bytes,
        category: str,
        garment_mime: str,
        model_mime: str,
        generation_mode: str | None = None,
    ) -> bytes:
        """`generation_mode` переопределяет режим НА ВЫЗОВ — это прямая строка расхода, а не
        настройка качества (owner 2026-08-25). Карточки образа дня рисуются на сгенерированной
        модели и идут в дешёвом режиме: там это иллюстрация 140×176 точек. Своё фото и
        полноразмерная примерка идут в дорогом: человек смотрит на СЕБЯ в упор, разница видна.
        `None` — режим из настроек."""
        body = self._run_body(
            garment=garment,
            model=model,
            category=category,
            garment_mime=garment_mime,
            model_mime=model_mime,
            generation_mode=generation_mode,
        )
        # QS-M6: follow_redirects=False so the SSRF check on output_url can't be bypassed by a 3xx.
        # foreign_client routes through the KZ egress proxy when configured (D-37) — the SAME client
        # tunnels both the API call AND the dynamically-returned output-image fetch below.
        async with foreign_client(self._timeout, follow_redirects=False) as client:
            try:
                resp = await client.post(
                    f"{self._endpoint}/v1/run", headers=self._headers(), json=body
                )
                resp.raise_for_status()
                job_id = resp.json().get("id")
            except httpx.HTTPStatusError as exc:  # noqa: PERF203
                # Bug #3: различаем 402 (кредиты кончились) / 429 (rate-limit) / 5xx по телу.
                _log.warning(
                    "tryon: fashn submit failed: HTTP %s body=%.200s",
                    exc.response.status_code,
                    exc.response.text,
                )
                raise TryOnError() from exc
            except Exception as exc:  # noqa: BLE001 — transport/shape → user-facing retry
                _log.warning("tryon: fashn submit failed: %s", exc)
                raise TryOnError() from exc
            if not job_id:
                _log.warning("tryon: fashn submit ok but no job id in response")
                raise TryOnError()
            _log.info("tryon: fashn job %s submitted", job_id)
            output_url = await self._poll_until_done(client, str(job_id))
            # QS-M6: SSRF-гард (+DNS-резолв на прямом пути, security LOW 2026-07-24)
            await _assert_safe_output_url(output_url)
            # Bug #3: хост результата в лог — мгновенно видно, режет ли его squid-ACL на KZ-прокси
            # (fashn может отдавать output не с *.fashn.ai — тогда домен надо добавить в ACL).
            _log.info("tryon: job %s output host=%s", job_id, urlsplit(output_url).hostname)
            try:
                img = await client.get(output_url)
                img.raise_for_status()
                return img.content
            except Exception as exc:  # noqa: BLE001 — couldn't fetch the result image
                _log.warning("tryon: fashn output fetch failed: %s", exc)
                raise TryOnError() from exc

    async def run_look(
        self,
        *,
        model: bytes,
        model_mime: str,
        garments: Sequence[tuple[bytes, str, str]],
        dressed: bool = False,
        generation_mode: str | None = None,
    ) -> bytes:
        """Образ целиком одним запросом `/v1/agent/images` (SPEC-2, шаг 11): человек и до
        `AGENT_MAX_GARMENTS` вещей, каждая — `(байты, mime, слот)`. Любой отказ, пустой ответ или
        тайм-аут — `TryOnError`: вызывающий уходит в цепочку `run`. Способ у fashn помечен
        экспериментальным, поэтому форма ответа проверяется строго, а не «как получится»."""
        if not garments or len(garments) > AGENT_MAX_GARMENTS:
            raise TryOnError()
        body = {
            "prompt": agent_prompt([slot for _b, _m, slot in garments], dressed=dressed),
            "images": [self._data_url(model, model_mime)]
            + [self._data_url(data, mime) for data, mime, _slot in garments],
            "generation_mode": generation_mode or self._generation_mode,
            "resolution": self._resolution,
        }
        async with foreign_client(AGENT_TIMEOUT_SEC, follow_redirects=False) as client:
            try:
                resp = await client.post(
                    f"{self._endpoint}/v1/agent/images", headers=self._headers(), json=body
                )
                resp.raise_for_status()
                data = resp.json()
            except httpx.HTTPStatusError as exc:
                _log.warning(
                    "tryon: fashn agent failed: HTTP %s body=%.200s",
                    exc.response.status_code,
                    exc.response.text,
                )
                raise TryOnError() from exc
            except Exception as exc:  # noqa: BLE001 — транспорт или не JSON → запасной ход
                _log.warning("tryon: fashn agent failed: %s", exc)
                raise TryOnError() from exc
            output_url = _agent_output(data)
            if output_url is None:
                _log.warning(
                    "tryon: fashn agent returned no image: status=%s error=%.200s",
                    data.get("status") if isinstance(data, dict) else None,
                    data.get("error") if isinstance(data, dict) else None,
                )
                raise TryOnError()
            used = data.get("credits_used")
            _log.info("tryon: fashn agent ok garments=%s credits_used=%s", len(garments), used)
            expected = fashn_credits.agent_credits(generation_mode, get_settings())
            if isinstance(used, int) and expected is not None and used != expected:
                # Учёт и предохранитель верят прайсу (`agent_credits`); расхождение видно здесь
                # (security 17.11, M-2): поправить `FASHN_AGENT_CREDITS_*` по факту.
                _log.warning(
                    "tryon: fashn agent credits mismatch used=%s expected=%s garments=%s",
                    used,
                    expected,
                    len(garments),
                )
            await _assert_safe_output_url(output_url)
            try:
                img = await client.get(output_url)
                img.raise_for_status()
                return img.content
            except Exception as exc:  # noqa: BLE001
                _log.warning("tryon: fashn agent output fetch failed: %s", exc)
                raise TryOnError() from exc

    async def _poll_until_done(self, client: httpx.AsyncClient, job_id: str) -> str:
        """Poll /v1/status/{id} until completed (return the first output URL) or a terminal
        failure / our own deadline (raise). The httpx client timeout bounds each request; this
        loop bounds the total wait at ~tryon_timeout_sec."""
        # Bug #3 (H2): бюджет по WALL-CLOCK, не по числу итераций — раньше медленные poll-ответы
        # (по 60s httpx-таймаута каждый) растягивали «60-секундный» бюджет до десятков минут,
        # мобилка «просто грузила» без единого лога.
        deadline = time.monotonic() + self._timeout
        last_status: str | None = None
        started = time.monotonic()
        while time.monotonic() < deadline:
            try:
                resp = await client.get(
                    f"{self._endpoint}/v1/status/{job_id}",
                    headers=self._headers(),
                    timeout=10.0,  # per-request: один зависший poll не съедает весь бюджет
                )
                resp.raise_for_status()
                data = resp.json()
            except Exception as exc:  # noqa: BLE001 — transient poll error → keep trying within budget
                _log.warning("tryon: fashn poll error: %s", exc)
                await asyncio.sleep(self._poll)
                continue
            status = data.get("status")
            last_status = str(status)
            if status == "completed":
                output = data.get("output") or []
                if output:
                    return str(output[0])
                _log.warning("tryon: fashn job %s completed with EMPTY output", job_id)
                raise TryOnError()
            if status in {"failed", "canceled"}:
                _log.warning("tryon: fashn job %s ended as %s", job_id, status)
                raise TryOnError()
            await asyncio.sleep(self._poll)
        # Bug #3 (H1): раньше этот путь был ЕДИНСТВЕННЫМ без лога — «логов нет» было буквально.
        _log.warning(
            "tryon: job %s poll budget exhausted after %.1fs (last status=%s)",
            job_id,
            time.monotonic() - started,
            last_status,
        )
        raise TryOnError("Примерка заняла слишком долго. Попробуй ещё раз.")


def _agent_output(data: object) -> str | None:
    """Ссылка на готовую картинку из ответа `/v1/agent/images`: последняя завершённая операция с
    результатом. Ответ не завершён или картинки нет — `None`."""
    if not isinstance(data, dict) or data.get("status") != "completed":
        return None
    preds = data.get("predictions")
    if not isinstance(preds, list):
        return None
    for pred in reversed(preds):
        if not isinstance(pred, dict) or pred.get("status") != "completed":
            continue
        results = pred.get("results")
        if isinstance(results, list) and results and isinstance(results[-1], str):
            return results[-1]
    return None


def make_tryon_provider(settings: Settings) -> TryOnProvider:
    """Pick the provider by `tryon_provider` (the kill-switch). Falls back to the stub if fashn is
    selected but mis-configured (missing key/endpoint) so a request never 500s on bad config."""
    if settings.tryon_provider == "fashn":
        if settings.tryon_api_key and settings.tryon_endpoint:
            return FashnTryOnProvider(
                api_key=settings.tryon_api_key,
                endpoint=settings.tryon_endpoint,
                model_id=settings.tryon_model_id or "tryon-v1.6",
                timeout_sec=settings.tryon_timeout_sec,
                poll_interval_sec=settings.tryon_poll_interval_sec,
                no_train=settings.tryon_no_train,
                generation_mode=settings.tryon_generation_mode,
                resolution=settings.tryon_resolution,
            )
        _log.warning("tryon_provider=fashn but mis-configured → falling back to stub")
    return StubTryOnProvider()
