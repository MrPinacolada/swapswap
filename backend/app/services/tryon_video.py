"""Видео образа на её фото (SWAP 2.0, волна 1, `08-wave1-spec.md` §2.5).

fashn `image-to-video`: вход — готовый кадр примерки, выход — mp4 5 с 720p без звука. Отдельный
вызов поверх фото-примерки (README §11). Провайдер раздельный: `submit` возвращает id задачи
fashn, `fetch` опрашивает её один раз. Воркер записывает id ДО опроса, чтобы повтор ARQ продолжил
опрос, а не заплатил второй раз (architect 11).

Безопасность (security M-5, license 19.10): кадр уходит data URI, подсказка движения — константа
без текста человека; результат скачивается через `_assert_safe_output_url`, без редиректов, с
потолком размера и проверкой типа `video/mp4`; клиенту — только свой presign.
"""

from __future__ import annotations

import base64
import logging
from typing import Protocol

import httpx

from app.core.config import Settings
from app.core.egress import foreign_client
from app.services.tryon import TryOnError, _assert_safe_output_url

#: Свой presign для видео и кадра входа — не дольше 10 минут (§2.5, security 19.10 M-2): утёкшая
#: ссылка на ролик с лицом и телом не должна жить час, как обычный кадр.
MEDIA_TTL_SEC = 600

_log = logging.getLogger("swap.tryon_video")

#: Потолок размера mp4: 5 с 720p — единицы мегабайт; больше — не то, что заказывали.
MAX_VIDEO_BYTES = 25 * 1024 * 1024
#: Подсказка движения — константа (license 19.10), без текста человека. 03.11 (владелец: «лицо
#: превратилось в фильм ужасов»): шаг и поворот головы убраны — на повороте видеомодель
#: перерисовывает лицо. 04.11 («побольше движений»): двигается тело и одежда, голова на месте.
MOTION_PROMPT = (
    "The person shifts her weight from one leg to the other, sways her hips and shoulders gently "
    "and moves one arm slightly at her side, so the clothes move naturally. The head stays facing "
    "the camera and the face stays still and unchanged. Hands away from the face, camera still."
)


class VideoProvider(Protocol):
    async def submit(self, *, image: bytes, mime: str) -> str: ...

    async def fetch(self, job_id: str) -> bytes | None:
        """Готово — байты mp4; ещё идёт — `None`; провал — `TryOnError`."""
        ...


class StubVideoProvider:
    """Дев и тесты: платных вызовов нет."""

    async def submit(self, *, image: bytes, mime: str) -> str:
        return "stub-video"

    async def fetch(self, job_id: str) -> bytes | None:
        return b"\x00\x00\x00\x18ftypmp42stub"


class FashnVideoProvider:
    def __init__(self, *, api_key: str, endpoint: str, timeout_sec: int, no_train: bool) -> None:
        self._api_key = api_key
        self._endpoint = endpoint.rstrip("/")
        self._timeout = timeout_sec
        self._no_train = no_train

    def _headers(self) -> dict[str, str]:
        headers = {"Authorization": f"Bearer {self._api_key}", "Content-Type": "application/json"}
        if self._no_train:
            headers["X-Fashn-No-Train"] = "true"
        return headers

    async def submit(self, *, image: bytes, mime: str) -> str:
        frame = f"data:{mime};base64,{base64.b64encode(image).decode()}"
        body = {
            "model_name": "image-to-video",
            "inputs": {
                "image": frame,
                # Последний кадр = первый (03.11): лицо закреплено с двух концов и не уплывает,
                # а ролик замыкается в бесшовную петлю — раскрытие играет его по кругу.
                "end_image": frame,
                "duration": 5,
                "resolution": "720p",
                "prompt": MOTION_PROMPT,
            },
        }
        async with foreign_client(self._timeout, follow_redirects=False) as client:
            try:
                resp = await client.post(
                    f"{self._endpoint}/v1/run", headers=self._headers(), json=body
                )
                resp.raise_for_status()
                job_id = resp.json().get("id")
            except Exception as exc:  # noqa: BLE001
                _log.warning("video: fashn submit failed: %s", exc)
                raise TryOnError() from exc
        if not job_id:
            raise TryOnError()
        return str(job_id)

    async def fetch(self, job_id: str) -> bytes | None:
        async with foreign_client(self._timeout, follow_redirects=False) as client:
            try:
                resp = await client.get(
                    f"{self._endpoint}/v1/status/{job_id}", headers=self._headers(), timeout=10.0
                )
                resp.raise_for_status()
                data = resp.json()
            except Exception:  # noqa: BLE001 — временный сбой опроса: попробуем ещё
                return None
            status = data.get("status")
            if status in {"failed", "canceled"}:
                raise TryOnError()
            if status != "completed":
                return None
            output = data.get("output") or []
            if not output:
                raise TryOnError()
            url = str(output[0])
            await _assert_safe_output_url(url)
            data = await _download(client, url)
            # Тип по сигнатуре, а не по заголовку: `octet-stream` и пустой тип пропускались бы с
            # чем угодно внутри (security 19.10 L-8). У mp4 в байтах 4–8 стоит `ftyp`.
            if data[4:8] != b"ftyp":
                raise TryOnError()
            return data


async def _download(client: httpx.AsyncClient, url: str) -> bytes:
    async with client.stream("GET", url) as resp:
        resp.raise_for_status()
        ctype = resp.headers.get("content-type", "").split(";")[0].strip().lower()
        if ctype and ctype not in ("video/mp4", "application/octet-stream"):
            raise TryOnError()
        chunks: list[bytes] = []
        total = 0
        async for chunk in resp.aiter_bytes():
            total += len(chunk)
            if total > MAX_VIDEO_BYTES:
                raise TryOnError()
            chunks.append(chunk)
    return b"".join(chunks)


def make_video_provider(settings: Settings) -> VideoProvider:
    if settings.tryon_provider == "fashn" and settings.tryon_api_key and settings.tryon_endpoint:
        return FashnVideoProvider(
            api_key=settings.tryon_api_key,
            endpoint=settings.tryon_endpoint,
            timeout_sec=30,
            no_train=settings.tryon_no_train,
        )
    return StubVideoProvider()
