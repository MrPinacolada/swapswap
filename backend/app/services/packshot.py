"""fashn `packshot`: фото вещи на вешалке / на человеке → чистый товарный кадр (owner 2026-09-04).

ЗАЧЕМ. Локальная маска (`bg_removal.py`) вырезает силуэт, но вешалку считает частью вещи и
ничего не знает о форме: рубашка остаётся висеть криво, с крючком над воротником. Packshot
перерисовывает вещь на белом фоне в носибельной форме — вешалка и комната исчезают. Дальше по
его выходу идёт НАША маска (на белом она режет чисто), и в гардероб ложится вырез с альфой.

ЧТО ТУТ НЕОБЫЧНОГО. Модель живая, но в публичной документации fashn её нет: страница
`docs.fashn.ai/api-reference/packshot` отдаёт 404. Схема входа снята опросом API 2026-09-01 —
подсовыванием неверных полей и чтением, на что он ругается:

    POST /v1/run {"model_name": "packshot", "inputs": {
        product_image      обязательное (data-URL годится)
        prompt             единственная ручка управления
        image_context, resolution 1k|2k|4k, generation_mode fast|balanced|quality,
        output_format png|jpeg, num_images, seed, return_base64 }}

Ни `background`, ни `category`, ни `mode` у неё нет. Раз доки нет — нет и обещания стабильности:
могут переименовать или убрать без объявления. Поэтому провайдер обязан быть НЕОБЯЗАТЕЛЬНЫМ:
любая ошибка здесь — не ошибка вещи, а сигнал воркеру резать оригинал по-старому.

КАКУЮ вещь вытаскивать (владелец 23.09). Раз `prompt` — единственная ручка, в него и кладём
имя вещи: на кадре магазина модель обычно в полном образе, и «this garment only» без имени
модель трактует как ей удобно (вытаскивает то, что крупнее). Перед общим промптом идёт фраза
из `bg_removal_packshot_hint` с `{product}` = «категория «название»» (`describe_garment`):
категория английскими словами из нашего ключа (`TOPS_SWEATERS` → «sweaters (top)»), название
как в карточке. Ничего о человеке: это описание товара, не пользователя.

Цена — замером баланса (иначе узнать неоткуда): 1 кредит на fast/1k, ≈ 6 ₽, ~17 с. Замер 2026-09-04
на живом кадре (рубашка на вешалке): 179 → 178 кредитов.

Известный дефект: модель ПЕРЕРИСОВЫВАЕТ, а не вырезает, и мелкие детали может потерять — на
тестовом кадре пропал нагрудный карман. Для гардероба терпимо (вещь и так узнаётся), для
ленты, где картинка обещает состояние, — нет; поэтому в ленту packshot не идёт.

Сеть, поллинг и SSRF-гард — тот же рисунок, что у `FashnTryOnProvider`, намеренно не общий
код: примерка — денежный путь, и шарить с ней цикл поллинга ради сорока строк значило бы
трогать его при каждой правке здесь.
"""

from __future__ import annotations

import asyncio
import base64
import logging
import time
from dataclasses import dataclass
from typing import Protocol
from urllib.parse import urlsplit

import httpx

from app.core.config import Settings
from app.core.egress import foreign_client
from app.services.tryon import _assert_safe_output_url

_log = logging.getLogger("swap.packshot")


class PackshotError(Exception):
    """Любой отказ провайдера. Наружу не показывается — воркер откатывается на оригинал.

    `charged` — fashn, скорее всего, кредит уже списал: задача принята (`/v1/run` вернул id) и
    либо закончилась `completed`, а сломалось скачивание или проверка результата, либо вышел
    бюджет поллинга (задача у fashn продолжает идти и будет оплачена). Отказ ДО приёма задачи и
    явные `failed`/`canceled` — `False`. Журнал расхода автопостинга пишет строку по этому флагу
    (спека tg-autopost §12.4)."""

    def __init__(self, *args: object, charged: bool = False) -> None:
        super().__init__(*args)
        self.charged = charged


#: Потолок скачиваемого результата. Пэкшот на 1k — сотни КБ; 12 МБ — щедрый запас на 4k. Без
#: потолка воркер тянул бы с чужого хоста сколько дадут, до `max_jobs` штук разом, вне семафора.
_MAX_OUTPUT_BYTES = 12 * 1024 * 1024


async def _fetch_capped(client: httpx.AsyncClient, url: str) -> bytes:
    """Скачать результат потоком, оборвав сверх потолка ДО того, как байты осели в памяти."""
    async with client.stream("GET", url) as resp:
        resp.raise_for_status()
        declared = resp.headers.get("content-length")
        if declared and int(declared) > _MAX_OUTPUT_BYTES:
            raise PackshotError(f"output too large: {declared} bytes")
        chunks: list[bytes] = []
        total = 0
        async for chunk in resp.aiter_bytes():
            total += len(chunk)
            if total > _MAX_OUTPUT_BYTES:
                raise PackshotError("output too large")
            chunks.append(chunk)
    return b"".join(chunks)


def _verify_image(data: bytes) -> None:
    """Декодируемая ли это картинка. `verify()` читает заголовки и структуру без полного декода.

    Потолок на ПИКСЕЛИ (декомпрессионная бомба) здесь не выставляется нарочно: его держит
    глобальный `Image.MAX_IMAGE_PIXELS` из `services/images.py`, он действует на весь процесс и
    покрывает и эту проверку, и полный декод в `bg_removal._run`. Потолок на БАЙТЫ —
    `_fetch_capped`.
    """
    from io import BytesIO

    from PIL import Image

    with Image.open(BytesIO(data)) as im:
        im.verify()


@dataclass(frozen=True)
class GarmentHint:
    """Что за вещь на кадре — для промпта пэкшота. Оба поля необязательны: у своей вещи
    названия может не быть, у неразмеченной — категории."""

    title: str | None = None
    category_key: str | None = None


#: Группа ключа категории → английское слово для промпта. Ключ атомика после префикса и так
#: английский (`SWEATERS`, `JEANS`), а вот префикс — сокращение (`ACC`, `UNDER`), его надо
#: развернуть; для группы, которую не знаем, обходимся словами атомика.
_GROUP_WORDS = {
    "TOPS": "top",
    "BOTTOMS": "bottoms",
    "DRESSES": "dress",
    "OUTERWEAR": "outerwear",
    "FOOTWEAR": "footwear",
    "BAGS": "bag",
    "ACC": "accessory",
    "UNDER": "underwear or homewear",
    "SWIM": "swimwear",
    "KIDS": "kids' item",
}


def category_words(category_key: str | None) -> str | None:
    """`TOPS_SWEATERS` → «sweaters (top)», `KIDS_TOYS_SETS` → «toys sets (kids' item)»,
    `DRESSES_DRESSES` → «dresses (dress)»; пустой ключ — None."""
    key = (category_key or "").strip().upper()
    if not key:
        return None
    head, _, tail = key.partition("_")
    group = _GROUP_WORDS.get(head)
    words = tail.lower().replace("_", " ").strip()
    if not words:
        return group or head.lower()
    return f"{words} ({group})" if group else words


def describe_garment(garment: GarmentHint | None) -> str | None:
    """«sweaters (top) «Джемпер оверсайз»», «sweaters (top)» или ««Джемпер»» — что есть;
    None, если нет ни названия, ни категории. Название — одной строкой, без переводов
    строки и лишних пробелов (в промпт уходит как текст)."""
    if garment is None:
        return None
    title = " ".join((garment.title or "").split())[:160]
    words = category_words(garment.category_key)
    if title and words:
        return f"{words} «{title}»"
    if title:
        return f"«{title}»"
    return words


def packshot_prompt(base: str, hint_template: str, garment: GarmentHint | None) -> str:
    """Промпт на вызов: подсказка «что за вещь» перед общим текстом. Шаблон подсказки живёт в
    настройках; сломанный плейсхолдер в нём — не повод ронять пэкшот: тогда без подсказки."""
    product = describe_garment(garment)
    if not product:
        return base
    try:
        hint = hint_template.format(product=product)
    except (KeyError, IndexError, ValueError):
        _log.warning("packshot: bg_removal_packshot_hint has a bad placeholder → no hint")
        return base
    return f"{hint.rstrip()} {base}"


class PackshotProvider(Protocol):
    async def run(
        self, *, image: bytes, mime: str = "image/jpeg", garment: GarmentHint | None = None
    ) -> bytes: ...


class FashnPackshotProvider:
    def __init__(
        self,
        *,
        api_key: str,
        endpoint: str,
        prompt: str,
        generation_mode: str,
        resolution: str,
        timeout_sec: int,
        poll_interval_sec: float,
        no_train: bool,
        hint_template: str = "",
    ) -> None:
        self._api_key = api_key
        self._endpoint = endpoint.rstrip("/")
        self._prompt = prompt
        self._hint_template = hint_template
        self._generation_mode = generation_mode
        self._resolution = resolution
        self._timeout = timeout_sec
        self._poll = poll_interval_sec
        self._no_train = no_train

    def _headers(self) -> dict[str, str]:
        headers = {"Authorization": f"Bearer {self._api_key}", "Content-Type": "application/json"}
        if self._no_train:
            headers["X-Fashn-No-Train"] = "true"  # best-effort, как у примерки (R-08)
        return headers

    def _body(
        self, image: bytes, mime: str, garment: GarmentHint | None = None
    ) -> dict[str, object]:
        return {
            "model_name": "packshot",
            "inputs": {
                "product_image": f"data:{mime};base64,{base64.b64encode(image).decode()}",
                "prompt": packshot_prompt(self._prompt, self._hint_template, garment),
                "generation_mode": self._generation_mode,
                "resolution": self._resolution,
                # PNG: следующий шаг — наша маска, и ей лучше без JPEG-артефактов у края.
                "output_format": "png",
                "num_images": 1,  # явный 1 — дефолт-дрейф провайдера не умножит счёт
            },
        }

    async def run(
        self, *, image: bytes, mime: str = "image/jpeg", garment: GarmentHint | None = None
    ) -> bytes:
        # follow_redirects=False: SSRF-гард на output_url нельзя обойти через 3xx (QS-M6).
        async with foreign_client(self._timeout, follow_redirects=False) as client:
            try:
                resp = await client.post(
                    f"{self._endpoint}/v1/run",
                    headers=self._headers(),
                    json=self._body(image, mime, garment),
                )
                resp.raise_for_status()
                job_id = resp.json().get("id")
            except httpx.HTTPStatusError as exc:
                # 400 с «Invalid model_name» — тот самый день, когда модель переименовали.
                # Текст ответа в лог: по нему различаются переименование, кончившиеся кредиты
                # (402) и рейт-лимит (429).
                _log.warning(
                    "packshot: submit failed: HTTP %s body=%.200s",
                    exc.response.status_code,
                    exc.response.text,
                )
                raise PackshotError() from exc
            except Exception as exc:  # noqa: BLE001 — транспорт/форма → фолбэк
                _log.warning("packshot: submit failed: %s", exc)
                raise PackshotError() from exc
            if not job_id:
                raise PackshotError("submit ok but no job id")
            _log.info("packshot: job %s submitted", job_id)

            output_url = await self._poll_until_done(client, str(job_id))
            # Гард бросает TryOnError (пользовательский 502 «Не получилось примерить») — в этом
            # модуле наружу уходит только PackshotError, иначе обещание «любой отказ здесь — не
            # ошибка вещи» держалось бы на том, что воркер ловит всё подряд.
            try:
                await _assert_safe_output_url(output_url)
            except Exception as exc:  # noqa: BLE001
                raise PackshotError("unsafe output url", charged=True) from exc
            _log.info("packshot: job %s output host=%s", job_id, urlsplit(output_url).hostname)
            try:
                data = await _fetch_capped(client, output_url)
            except Exception as exc:  # noqa: BLE001
                _log.warning("packshot: output fetch failed: %s", exc)
                raise PackshotError(charged=True) from exc
            # 200 с не-картинкой (JSON-ошибка, HTML шлюза, пустое тело) — это отказ ПРОВАЙДЕРА, и
            # он обязан стать PackshotError здесь. Пропусти его дальше — маска упадёт на
            # `Image.open`, воркер пометит вещь FAILED, и сторож откатов промолчит ровно в тот
            # день, когда модель переименовали (ревью 2026-09-04, F1).
            try:
                await asyncio.to_thread(_verify_image, data)
            except Exception as exc:  # noqa: BLE001
                _log.warning("packshot: output is not an image (%s)", type(exc).__name__)
                raise PackshotError("output is not an image", charged=True) from exc
            return data

    async def _poll_until_done(self, client: httpx.AsyncClient, job_id: str) -> str:
        """Бюджет по WALL-CLOCK, не по числу итераций (урок примерки, Bug #3): медленные ответы
        поллинга не растягивают «минутный» бюджет до десятков минут."""
        deadline = time.monotonic() + self._timeout
        last: str | None = None
        while time.monotonic() < deadline:
            try:
                resp = await client.get(
                    f"{self._endpoint}/v1/status/{job_id}", headers=self._headers(), timeout=10.0
                )
                resp.raise_for_status()
                data = resp.json()
            except Exception as exc:  # noqa: BLE001 — временный сбой поллинга, ждём в бюджете
                _log.warning("packshot: poll error: %s", exc)
                await asyncio.sleep(self._poll)
                continue
            status = str(data.get("status"))
            last = status
            if status == "completed":
                output = data.get("output") or []
                if output:
                    return str(output[0])
                raise PackshotError(f"job {job_id} completed with empty output", charged=True)
            if status in {"failed", "canceled"}:
                raise PackshotError(f"job {job_id} ended as {status}")
            await asyncio.sleep(self._poll)
        raise PackshotError(
            f"job {job_id} poll budget exhausted (last status={last})", charged=True
        )


def make_packshot_provider(settings: Settings) -> PackshotProvider | None:
    """`None` — пэкшот выключен или не сконфигурирован; воркер тогда режет оригинал, как раньше.
    Ключ и адрес — те же, что у примерки: это один аккаунт fashn и один KZ-туннель."""
    if not settings.bg_removal_packshot_enabled:
        return None
    if not (settings.tryon_api_key and settings.tryon_endpoint):
        _log.warning("packshot включён, но нет tryon_api_key/tryon_endpoint → без пэкшота")
        return None
    # Бюджет провайдера СТРОГО меньше бюджета воркера (`asyncio.timeout` в workers/wardrobe.py).
    # При равных первым срабатывал внешний, и в лог уходило общее «TimeoutError» вместо
    # «poll budget exhausted (last status=…)» / «output fetch failed» — то есть терялось ровно
    # то, по чему различают переименование модели, кончившиеся кредиты и лёгший туннель
    # (ревью 2026-09-04, F3).
    # Внутренний бюджет СТРОГО меньше внешнего при любой настройке: иначе при малых значениях
    # причина отказа снова схлопывалась бы в общий TimeoutError воркера.
    outer = settings.bg_removal_packshot_timeout_sec
    inner_budget = max(min(outer - 5, outer - 1), 1)
    return FashnPackshotProvider(
        api_key=settings.tryon_api_key,
        endpoint=settings.tryon_endpoint,
        prompt=settings.bg_removal_packshot_prompt,
        hint_template=settings.bg_removal_packshot_hint,
        generation_mode=settings.bg_removal_packshot_generation_mode,
        resolution=settings.bg_removal_packshot_resolution,
        timeout_sec=inner_budget,
        poll_interval_sec=settings.tryon_poll_interval_sec,
        no_train=settings.tryon_no_train,
    )
