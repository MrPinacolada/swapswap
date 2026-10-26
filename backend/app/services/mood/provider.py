"""Провайдер генерации коллажа (`21-wave5-spec.md` шаг 3).

Коллаж целиком рисует модель по тексту и картинкам-референсам (решение владельца 22.10). Один
интерфейс на всех: Higgsfield — основной, OpenAI — запасной путь переключением env, заглушка — дев
и тесты. Автоматического перехода на запасной нет: он удвоил бы расход и спрятал поломку.

Что уходит наружу: текст сцены без её данных и картинки. Наши картинки (референсы владельца, её
доски — генерации владельца) грузятся в Higgsfield один раз и кэшируются. Её фото — только
подписанной ссылкой на наш S3: в их хранилище оно не кладётся (гейт legal 22.10). Ни ключа, ни
заголовков, ни ссылок в текстах ошибок и логах нет.
"""

from __future__ import annotations

import asyncio
import io
import ipaddress
import logging
import socket
import time
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass, field
from typing import Any, Protocol
from urllib.parse import urlsplit

import httpx
from PIL import Image, ImageOps
from redis.asyncio import Redis

from app.core.config import Settings
from app.core.egress import foreign_client
from app.services.autopost import gpt_image
from app.services.mood import ai_xmp, consts

_log = logging.getLogger("swap.mood.provider")

#: Сколько ждём между опросами статуса задачи.
POLL_SEC = 3.0
#: Потолок картинки на скачивание: 2k PNG — единицы МБ, подменённый хост не положит гигабайт.
MAX_IMAGE_BYTES = 32 * 1024 * 1024
#: Ссылка на загруженный в Higgsfield референс живёт у нас в кэше столько (их срок не указан).
REF_URL_TTL_SEC = 12 * 3600
_RETRYABLE = {500, 502, 503, 504}
#: 400 на запуске — места под одновременные задачи кончились: ждать и повторить (3.2).
BUSY_WAIT_SEC = 5.0
BUSY_RETRIES = 3


def _external_url_ok(url: str) -> bool:
    """Адрес из ответа Higgsfield (заливка референса, готовая картинка) — гейт 26.10, M-1 новой
    поверхности. Подменённый ответ не должен увести запрос во внутреннюю сеть или на чужой хост
    с её фото: только https, без логина в адресе, не IP-литерал из частных диапазонов и не
    localhost. Имена не резолвим: на проде их резолвит KZ-прокси, откуда наша сеть недостижима
    (так же у примерки, `tryon._assert_safe_output_url`); редиректы по этим адресам выключены."""
    try:
        parts = urlsplit(url)
        host = parts.hostname
        port = parts.port
    except ValueError:
        return False
    if parts.scheme != "https" or not host or parts.username or parts.password:
        return False
    host = host.rstrip(".")  # `localhost.` — тот же localhost
    if port not in (None, 443) or host in ("", "localhost") or host.endswith(".localhost"):
        return False
    try:
        ip: ipaddress.IPv4Address | ipaddress.IPv6Address = ipaddress.ip_address(host)
    except ValueError:
        # Короткие записи IPv4 (`127.1`, `2130706433`, `0x7f000001`, восьмеричные) Python за IP не
        # считает, а резолвер разворачивает их в адрес: разбираем так же, как он (security 26.10).
        try:
            ip = ipaddress.IPv4Address(socket.inet_aton(host))
        except OSError:
            return True  # имя
    return ip.is_global


@dataclass(frozen=True)
class RefImage:
    """Картинка-референс. `data` — наш файл (референс владельца, доска); `url` — её фото
    подписанной ссылкой на наш S3, к провайдеру не загружается."""

    sha: str
    mime: str
    data: bytes | None = None
    url: str | None = None


@dataclass(frozen=True)
class DrawRequest:
    prompt: str
    negative: str
    refs: tuple[RefImage, ...] = ()
    aspect: str = "2:3"
    resolution: str = "2k"
    seed: int | None = None
    #: `Idempotency-Key`: uuid сборки и номер попытки, без id человека.
    idem_key: str = ""


@dataclass(frozen=True)
class DrawResult:
    image: bytes
    provider: str
    model: str
    seed: int | None
    cost_usd_micro: int
    request_id: str | None = None


class ImageError(Exception):
    """Картинки нет. `reason` — код для журнала и экрана; `charged` — деньги могли уйти."""

    def __init__(
        self,
        reason: str,
        *,
        charged: bool = False,
        request_id: str | None = None,
        cost_usd_micro: int = 0,
    ) -> None:
        super().__init__(reason)
        self.reason = reason
        self.charged = charged
        self.request_id = request_id
        self.cost_usd_micro = cost_usd_micro


class MoodImageProvider(Protocol):
    @property
    def name(self) -> str: ...

    @property
    def model(self) -> str: ...

    async def estimate(self, req: DrawRequest) -> int: ...

    async def draw(self, req: DrawRequest) -> DrawResult: ...


ClientFactory = Callable[[float], httpx.AsyncClient]
Sleep = Callable[[float], Awaitable[None]]


def _usd_micro(raw: Any) -> int:
    try:
        return max(0, round(float(raw) * 1_000_000))
    except (TypeError, ValueError):
        return 0


def normalize_image(data: bytes) -> tuple[bytes, int, int]:
    """Картинка провайдера → JPEG q90 без чужих метаданных, с нашей меткой ИИ в XMP. Нечитаемое —
    `ImageError(bad_image)`: деньги ушли, картинки нет."""
    try:
        with Image.open(io.BytesIO(data)) as src:
            im = ImageOps.exif_transpose(src).convert("RGB")
            out = io.BytesIO()
            im.save(out, format="JPEG", quality=90, optimize=True, xmp=ai_xmp())
            return out.getvalue(), im.width, im.height
    except Exception as exc:  # noqa: BLE001 — любой мусор вместо картинки
        raise ImageError("bad_image", charged=True) from exc


# ── Higgsfield ────────────────────────────────────────────────────────────────────────────────


def _qwen_input(req: DrawRequest, urls: list[str]) -> dict[str, Any]:
    body: dict[str, Any] = {
        "prompt": req.prompt,
        "image_urls": urls[:3],
        "negative_prompt": req.negative,
        "aspect_ratio": req.aspect,
        "resolution": req.resolution,
        # Иначе их модель перепишет наш текст своим (license-гейт 22.10).
        "prompt_extend": False,
        "enable_thinking": False,
    }
    if req.seed is not None:
        body["seed"] = req.seed
    return body


def _grok_input(req: DrawRequest, urls: list[str]) -> dict[str, Any]:
    return {
        "prompt": f"{req.prompt}\nAvoid: {req.negative}",
        "image_urls": urls[:10],
        "aspect_ratio": req.aspect,
        "resolution": req.resolution,
        "quality": "medium",
    }


def _flare_input(req: DrawRequest, urls: list[str]) -> dict[str, Any]:
    return {
        "prompt": f"{req.prompt}\nAvoid: {req.negative}"[:5000],
        "image_urls": urls[:16],
        "aspect_ratio": req.aspect,
        "resolution": req.resolution,
        "quality": "medium",
        "enhance_prompt": False,
    }


#: Вход по модели: схемы у Higgsfield строгие, лишнее поле — 422 (3.2).
MODEL_INPUTS: dict[str, Callable[[DrawRequest, list[str]], dict[str, Any]]] = {
    "alibaba/qwen-image-3/edit": _qwen_input,
    "xai/grok-imagine-image-2.0": _grok_input,
    "marketing-studio/image/flare": _flare_input,
}


@dataclass
class HiggsfieldProvider:
    settings: Settings
    redis: Redis | None = None
    client_factory: ClientFactory = foreign_client
    sleep: Sleep = asyncio.sleep
    clock: Callable[[], float] = time.monotonic
    name: str = "higgsfield"
    #: Модель, адрес и срок — константы (`consts`); eval и тесты подставляют свои.
    model: str = consts.MODEL
    base_url: str = consts.HIGGSFIELD_BASE_URL
    timeout_sec: float = consts.GEN_TIMEOUT_SEC
    _estimates: dict[tuple[str, str, int], tuple[float, int]] = field(default_factory=dict)

    def _base(self) -> str:
        return self.base_url.rstrip("/")

    def _headers(self, idem: str | None = None) -> dict[str, str]:
        h = {
            "Authorization": f"Key {self.settings.higgsfield_credentials}",
            "Content-Type": "application/json",
        }
        if idem:
            h["Idempotency-Key"] = idem
        return h

    def _input(self, req: DrawRequest, urls: list[str]) -> dict[str, Any]:
        build = MODEL_INPUTS.get(self.model)
        if build is None:
            raise ImageError("unknown_model")
        return build(req, urls)

    async def _ref_url(self, client: httpx.AsyncClient, ref: RefImage) -> tuple[str, bool]:
        """Наш файл → ссылка в их хранилище, один раз на 12 ч (кэш в Valkey по хэшу файла).
        Второе — ссылка взята из кэша (могла протухнуть у них)."""
        if ref.url:
            return ref.url, False
        key = f"mood:refs:{ref.sha}"
        if self.redis is not None:
            try:
                cached = await self.redis.get(key)
                if cached:
                    return (cached.decode() if isinstance(cached, bytes) else str(cached)), True
            except Exception:  # noqa: BLE001 — кэш, не правда
                _log.debug("mood ref cache read failed", exc_info=True)
        resp = await client.post(
            f"{self._base()}/files/generate-upload-url",
            headers=self._headers(),
            json={"content_type": ref.mime},
        )
        if resp.status_code >= 400:
            raise ImageError(f"upload_{resp.status_code}")
        info = resp.json()
        upload_url, url = str(info["upload_url"]), str(info["public_url"])
        if not (_external_url_ok(upload_url) and _external_url_ok(url)):
            raise ImageError("upload_bad_url")
        put = await client.put(
            upload_url,
            headers=dict(info.get("upload_headers") or {}),
            content=ref.data or b"",
            follow_redirects=False,
        )
        if put.status_code >= 400:
            raise ImageError(f"upload_put_{put.status_code}")
        if self.redis is not None:
            try:
                await self.redis.set(key, url, ex=REF_URL_TTL_SEC)
            except Exception:  # noqa: BLE001
                _log.debug("mood ref cache write failed", exc_info=True)
        return url, False

    async def _urls(self, client: httpx.AsyncClient, req: DrawRequest) -> tuple[list[str], bool]:
        """Ссылки референсов и признак «хоть одна — из кэша»."""
        got = [await self._ref_url(client, r) for r in req.refs]
        return [u for u, _hit in got], any(hit for _u, hit in got)

    async def _forget_refs(self, req: DrawRequest) -> bool:
        """Сбросить кэш ссылок на залитые референсы. True — было что сбрасывать: тогда отказ
        «bad_input» мог быть из-за протухшей у них ссылки, и есть смысл залить заново."""
        if self.redis is None:
            return False
        keys = [f"mood:refs:{r.sha}" for r in req.refs if not r.url]
        if not keys:
            return False
        try:
            return bool(await self.redis.delete(*keys))
        except Exception:  # noqa: BLE001 — кэш, не правда
            return False

    async def estimate(self, req: DrawRequest) -> int:
        """Цена до запуска (`POST /estimate/<model>`), кэш на сутки по модели, разрешению и
        числу референсов. Суммы нет (сбой, у Flare — описание вместо числа) — запасная цена
        `consts.USD_FALLBACK_MICRO`: на нуле суточный потолок молча выключался (security M-2).
        Генерация на этом не встаёт."""
        ck = (self.model, req.resolution, len(req.refs))
        hit = self._estimates.get(ck)
        if hit and self.clock() - hit[0] < 86_400:
            return hit[1]
        fake_urls = ["https://example.invalid/ref.jpg"] * len(req.refs)
        try:
            async with self.client_factory(15.0) as client:
                resp = await client.post(
                    f"{self._base()}/estimate/{self.model}",
                    headers=self._headers(),
                    json=self._input(req, fake_urls),
                )
            usd = _usd_micro(resp.json().get("usd")) if resp.status_code < 400 else 0
        except (httpx.HTTPError, ValueError):
            usd = 0
        if not usd:
            return consts.USD_FALLBACK_MICRO
        self._estimates[ck] = (self.clock(), usd)
        return usd

    async def draw(self, req: DrawRequest) -> DrawResult:
        timeout = float(self.timeout_sec)
        async with self.client_factory(60.0) as client:
            urls, from_cache = await self._urls(client, req)
            body = self._input(req, urls)
            try:
                request_id, status, cancel_url = await self._submit(client, body, req.idem_key)
            except ImageError as exc:
                # 422 на запуске при ссылках из кэша — скорее всего, у них истёк залитый снимок
                # (срок хранения они не называют, сверка 26.10): заливаем заново, один повтор.
                if exc.reason != "bad_input" or not from_cache or not await self._forget_refs(req):
                    raise
                urls, _ = await self._urls(client, req)
                body = self._input(req, urls)
                request_id, status, cancel_url = await self._submit(
                    client, body, f"{req.idem_key}:refs"
                )
            cost = await self.estimate(req)
            deadline = self.clock() + timeout
            data: Mapping[str, Any] = {}
            while True:
                if status == "completed":
                    break
                if status in ("failed", "nsfw", "canceled"):
                    # Их правило: `failed` и `nsfw` не списываются, отменённое тоже.
                    raise ImageError(status, request_id=request_id)
                if self.clock() >= deadline:
                    if status == "queued":
                        await self._cancel(client, request_id, cancel_url)
                        raise ImageError("timeout", request_id=request_id)
                    # В работе: может доделаться у них и списаться.
                    raise ImageError(
                        "timeout", charged=True, request_id=request_id, cost_usd_micro=cost
                    )
                await self.sleep(POLL_SEC)
                data = await self._status(client, request_id)
                status = str(data.get("status") or "")
            images = data.get("images") if isinstance(data, dict) else None
            first = images[0] if isinstance(images, list) and images else None
            url = first.get("url") if isinstance(first, dict) else None
            if not isinstance(url, str) or not url:
                raise ImageError(
                    "no_image", charged=True, request_id=request_id, cost_usd_micro=cost
                )
            image = await self._download(client, url, request_id, cost)
        return DrawResult(
            image=image,
            provider=self.name,
            model=self.model,
            seed=req.seed,
            cost_usd_micro=cost,
            request_id=request_id,
        )

    async def _submit(
        self, client: httpx.AsyncClient, body: Mapping[str, Any], idem: str
    ) -> tuple[str, str, str | None]:
        """Запуск с одним повтором на сеть и 5xx — с тем же `Idempotency-Key`, второго счёта нет.
        400 — у них кончились места под одновременные задачи: ждём 5 с, не больше трёх раз
        (3.2; tester 22.10, M-3). Возвращает `(request_id, status, cancel_url)`."""
        reason = "transport"
        net_retries = 0
        busy_waits = 0
        while True:
            try:
                resp = await client.post(
                    f"{self._base()}/{self.model}", headers=self._headers(idem), json=dict(body)
                )
            except httpx.TransportError as exc:
                reason = f"transport:{type(exc).__name__}"
                resp = None
            if resp is None or resp.status_code in _RETRYABLE:
                if resp is not None:
                    reason = f"http_{resp.status_code}"
                net_retries += 1
                if net_retries > 1:
                    raise ImageError(reason)
                await self.sleep(2.0)
                continue
            if resp.status_code == 400:
                busy_waits += 1
                if busy_waits > BUSY_RETRIES:
                    raise ImageError("busy")
                await self.sleep(BUSY_WAIT_SEC)
                continue
            if resp.status_code == 403 and "not_enough_credits" in resp.text:
                # Кончился баланс: не ключ, а деньги — владельцу другой сигнал (eval 22.10).
                raise ImageError("credits")
            if resp.status_code in (401, 403):
                raise ImageError("auth")
            if resp.status_code == 422:
                raise ImageError("bad_input")
            if resp.status_code >= 400:
                raise ImageError(f"http_{resp.status_code}")
            try:
                data = resp.json()
            except ValueError as exc:
                raise ImageError("bad_response") from exc
            rid = str(data.get("request_id") or "")
            if not rid:
                raise ImageError("bad_response")
            cancel = data.get("cancel_url")
            status = str(data.get("status") or "queued")
            return rid, status, cancel if isinstance(cancel, str) else None

    async def _status(self, client: httpx.AsyncClient, request_id: str) -> Mapping[str, Any]:
        try:
            resp = await client.get(
                f"{self._base()}/requests/{request_id}/status", headers=self._headers()
            )
            if resp.status_code >= 400:
                return {"status": "in_progress"}  # сбой опроса — не сбой задачи, спросим снова
            data = resp.json()
            return data if isinstance(data, dict) else {"status": "in_progress"}
        except (httpx.HTTPError, ValueError):
            return {"status": "in_progress"}

    async def _cancel(
        self, client: httpx.AsyncClient, request_id: str, cancel_url: str | None
    ) -> None:
        """Отменить можно только задачу в очереди — `cancel_url` из ответа на запуск."""
        # Со слэшем: `https://api.higgsfield.ai.evil.com` начинается с базы и унёс бы ключ.
        if not cancel_url or not cancel_url.startswith(self._base() + "/"):
            return
        try:
            await client.post(cancel_url, headers=self._headers())
        except httpx.HTTPError:
            _log.info("mood cancel failed request=%s", request_id)

    async def _download(
        self, client: httpx.AsyncClient, url: str, request_id: str, cost: int
    ) -> bytes:
        def fail() -> ImageError:
            return ImageError("download", charged=True, request_id=request_id, cost_usd_micro=cost)

        if not _external_url_ok(url):
            raise fail()
        # Потоком и с потолком: подменённый хост не раздует воркер, отдав гигабайт.
        chunks: list[bytes] = []
        total = 0
        try:
            async with client.stream("GET", url, follow_redirects=False) as resp:
                if resp.status_code != 200:  # 3xx с телом — тоже не картинка
                    raise fail()
                async for chunk in resp.aiter_bytes():
                    total += len(chunk)
                    if total > MAX_IMAGE_BYTES:
                        raise fail()
                    chunks.append(chunk)
        except httpx.HTTPError as exc:
            raise fail() from exc
        if not total:
            raise fail()
        return b"".join(chunks)


# ── OpenAI, запасной путь ─────────────────────────────────────────────────────────────────────


@dataclass
class OpenAIProvider:
    """`images/edits` с референсами. Свои модель и качество (`mood_openai_*`), не автопостинга.
    Её фото здесь приходится скачать с нашей подписанной ссылки и отправить файлом."""

    settings: Settings
    client_factory: ClientFactory = foreign_client
    name: str = "openai"

    @property
    def model(self) -> str:
        return consts.OPENAI_MODEL

    async def estimate(self, req: DrawRequest) -> int:
        # 1024×1536 medium ≈ 1584 токена выхода по $40/млн + вход; точнее — по факту `usage`.
        s = self.settings
        return round(1584 * s.cost_gpt_image_out_usd_mtok + 3000 * s.cost_gpt_image_in_usd_mtok)

    async def _bytes(self, ref: RefImage) -> bytes:
        if ref.data is not None:
            return ref.data
        async with httpx.AsyncClient(timeout=20.0) as client:  # наш S3 — внутри РФ, без прокси
            resp = await client.get(str(ref.url))
        if resp.status_code >= 400:
            raise ImageError("ref_download")
        return resp.content

    async def draw(self, req: DrawRequest) -> DrawResult:
        s = self.settings
        files = []
        for i, ref in enumerate(req.refs[:16]):
            ext = "png" if ref.mime == "image/png" else "jpg"
            files.append(("image[]", (f"ref_{i}.{ext}", await self._bytes(ref), ref.mime)))
        fields = {
            "model": consts.OPENAI_MODEL,
            "prompt": f"{req.prompt}\nAvoid: {req.negative}",
            "size": "1024x1536",
            "quality": consts.OPENAI_QUALITY,
            "output_format": "jpeg",
            "n": "1",
        }
        url = f"{s.openai_base_url.rstrip('/')}/v1/images/edits"
        try:
            async with self.client_factory(float(consts.GEN_TIMEOUT_SEC)) as client:
                resp = await client.post(
                    url,
                    headers={"Authorization": f"Bearer {s.openai_api_key}"},
                    data=fields,
                    files=files,
                )
        except httpx.ReadTimeout as exc:
            raise ImageError("timeout", charged=True) from exc
        except httpx.HTTPError as exc:
            raise ImageError(f"transport:{type(exc).__name__}") from exc
        if resp.status_code >= 400:
            raise ImageError(f"http_{resp.status_code}")
        if len(resp.content) > gpt_image.MAX_RESPONSE_BYTES:
            raise ImageError("too_large", charged=True)
        try:
            got = gpt_image.parse_response(resp.json())
        except gpt_image.GptImageError as exc:
            raise ImageError(exc.reason, charged=True) from exc
        except ValueError as exc:
            raise ImageError("bad_response", charged=True) from exc
        cost = await self.estimate(req)
        if got.usage is not None:
            cost = round(
                got.usage.input_tokens * s.cost_gpt_image_in_usd_mtok
                + got.usage.output_tokens * s.cost_gpt_image_out_usd_mtok
            )
        return DrawResult(
            image=got.png, provider=self.name, model=self.model, seed=None, cost_usd_micro=cost
        )


# ── заглушка ──────────────────────────────────────────────────────────────────────────────────


@dataclass
class StubProvider:
    """Дев и тесты: веер из присланных референсов на бумаге 2:3, без сети и денег."""

    name: str = "stub"
    model: str = "stub"

    async def estimate(self, req: DrawRequest) -> int:
        return 0

    async def draw(self, req: DrawRequest) -> DrawResult:
        w, h = 1200, 1800
        canvas = Image.new("RGB", (w, h), (244, 235, 239))
        sources = [r.data for r in req.refs if r.data][:3]
        for i, blob in enumerate(sources):
            with Image.open(io.BytesIO(blob)) as im:
                tile = im.convert("RGB")
                tile.thumbnail((int(w * 0.62), int(h * 0.62)))
                angle = (-7, 4, -2)[i % 3]
                rotated = tile.rotate(angle, expand=True, fillcolor=(244, 235, 239))
                x = int(w * (0.08 + 0.16 * i))
                y = int(h * (0.08 + 0.2 * i))
                canvas.paste(rotated, (x, y))
        out = io.BytesIO()
        canvas.save(out, format="JPEG", quality=88)
        return DrawResult(
            image=out.getvalue(),
            provider=self.name,
            model=self.model,
            seed=req.seed,
            cost_usd_micro=0,
        )


def make_provider(settings: Settings, redis: Redis | None = None) -> MoodImageProvider | None:
    """`None` — генерации нет (`off`, нет ключа, заглушка на проде): сборка отвечает
    `mood_unavailable`, как и пишет стартовый гард. Склейка досок на проде тратила бы лимит на
    не-коллаж (security 22.10, L-9)."""
    kind = settings.mood_image_provider
    if kind == "stub":
        return None if settings.is_prod else StubProvider()
    if kind == "higgsfield" and ":" in settings.higgsfield_credentials:
        return HiggsfieldProvider(settings, redis)
    if kind == "openai" and settings.openai_api_key:
        return OpenAIProvider(settings)
    return None
