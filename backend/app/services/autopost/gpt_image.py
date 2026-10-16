"""Картинка образа дня через OpenAI `gpt-image-1` (спека tg-autopost §16, D-180).

Владелец собирал постер руками в чате GPT по своему паку (референс + system/style + контракт
payload) и принял результат; здесь то же самое через API. На входе STYLE REFERENCE пака
(`assets/autopost/gpt/reference.png`) первой картинкой, затем фото вещей образа `item_1…item_N`
— те же кадры, что идут в ZIP «Скачать фото» (§15.6, `service.look_photos`: наше превью или
кадр магазина через SSRF-гард; пэкшоты не нужны). В промпте — тексты пака (`system.md` +
`user_prompt.md`) и payload из данных поста. PNG ответа проходит `render.prepare_custom_image`
(те же проверки и JPEG, что у своей картинки §15.2) и встаёт в `custom_image_key` поста:
собранный креатив остаётся под ним, «Вернуть собранный» работает как в §15.

Payload — только из данных поста, ничего не выдумываем (правило пака): день, строка погоды,
строка вещей, фраза стилиста (§13), по вещи — слово категории и название без магазина и цены.
Название магазина, цена и erid в картинку не идут; тест держит белый список ключей.

Поток: CRM «Нарисовать GPT» или крон образа дня → `start` (под локом поста: статус
`draft|approved`, версия, потолок дня) → задача медиа-очереди `autopost_gpt_image(post_id,
token)` → `run` (сеть и CPU вне транзакции) → итог под локом поста, только если метка запуска
не сменилась и пост всё ещё `draft|approved`. Сбой — `failed` с причиной в CRM, без автоповтора;
креатив шаблона остаётся. Через `foreign_client` (KZ-прокси, D-05): фото и названия товаров
магазинов и референс дизайна уходят за рубеж, ПД в образе дня нет по построению (§16.3).

Деньги (§16.2): ответ провайдера — строка `feature_usage` (`autopost_gpt_image`, без человека,
`ref_id` = пост, токены входа и выхода из `usage`), в «Деньгах» строка «Картинки GPT
автопостинга». Потолок дня списывается при старте (московские сутки) и возвращается только
если до запроса дело не дошло: ответ пришёл — деньги списаны, как у пэкшотов (§12.4).

Рубрика знака (D-184, владелец 16.10: «картинка должна отличаться от образа дня и быть похожей
на креатив по гороскопу»): свой пак `system_zodiac.md` с тем же `user_prompt.md`, ночной референс
`reference_night.png` (тот же макет на ночной бумаге, `scripts/autopost_make_night_reference.py`),
в payload сверх образа дня имя знака, его глиф (крупный бледный водяной знак позади раскладки)
и цвета знака словами, шапка и подвал в тоне `header.NIGHT`. Образ дня не меняется.
"""

from __future__ import annotations

import asyncio
import base64
import binascii
import json
import logging
import re
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from functools import lru_cache
from typing import Any
from uuid import uuid4

import httpx
from redis.asyncio import Redis
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core import ratelimit
from app.core.config import Settings
from app.core.egress import foreign_client
from app.core.errors import AppError
from app.models.autopost import AutopostPost, PostLook
from app.models.enums import AdminAuditAction, AutopostKind, is_look_kind
from app.models.feature_usage import FeatureUsage
from app.models.shop import ShopProduct, ShopStore
from app.models.shop_product_features import ShopProductFeatures
from app.services import shop_service
from app.services.autopost import geometry, header, render, stylist, wording, zodiac
from app.services.autopost import gpt_image_state as gs
from app.services.autopost import service as svc
from app.services.storage import StorageProvider

_log = logging.getLogger("swap.autopost.gpt_image")

#: Ключ журнала расхода (`feature_usage.feature`) — строка «Картинки GPT автопостинга».
USAGE_FEATURE = "autopost_gpt_image"
#: (post_id, token) → задача медиа-очереди.
GptImageEnqueuer = Callable[[int, str], Awaitable[None]]

#: Тексты и референс пака владельца (§16.4); правятся только вместе с паком.
ASSETS_DIR = geometry.ASSETS_DIR / "autopost" / "gpt"
SYSTEM_FILE = "system.md"
REFERENCE_FILE = "reference.png"
#: Пак рубрики знака (D-184): свой system-текст и ночной референс; `user_prompt.md` общий.
SYSTEM_ZODIAC_FILE = "system_zodiac.md"
REFERENCE_NIGHT_FILE = "reference_night.png"
#: Место под payload в `user_prompt.md` — ровно так, как написано в паке.
PAYLOAD_SLOT = "`[ВСТАВИТЬ DAILY PAYLOAD JSON]`"
#: Служебная шапка `system.md` (кто и когда слил пак) — модели не нужна.
_HTML_COMMENT_RE = re.compile(r"<!--.*?-->\s*", re.DOTALL)

# ── OpenAI Images API: `POST /v1/images/edits`, multipart ─────────────────────────────────────
# Имена полей сверены с типами официального python-SDK (openai-python) на 08.10.2026. Сверить с
# документацией при смене модели: у `gpt-image-1` нет `response_format` (ответ всегда
# `b64_json`), а несколько картинок на входе — повторяющаяся часть `image[]`.
FIELD_IMAGE = "image[]"
FIELD_PROMPT = "prompt"
FIELD_MODEL = "model"
FIELD_SIZE = "size"
FIELD_QUALITY = "quality"
FIELD_OUTPUT_FORMAT = "output_format"
FIELD_INPUT_FIDELITY = "input_fidelity"
FIELD_N = "n"
#: Портрет 2:3 (§16.1) из перечня `1024x1024 | 1536x1024 | 1024x1536 | auto`.
SIZE = "1024x1536"
OUTPUT_FORMAT = "png"
#: Вещи должны остаться теми же (фасон, цвет, детали): `high`, не `low`. Поле знают только
#: `gpt-image-1` и `gpt-image-1.5` (по SDK; `-mini` — только `low`); у `gpt-image-2` и `2.5` его
#: нет, и лишнее поле дало бы 400 — для них не отправляем.
INPUT_FIDELITY = "high"
INPUT_FIDELITY_MODELS = frozenset({"gpt-image-1", "gpt-image-1.5"})
#: Имя референса в запросе; промпт пака зовёт его STYLE REFERENCE.
REFERENCE_NAME = "style_reference.png"
#: Меньше двух фото вещей — образа нет, рисовать нечего (деньги не тратим).
MIN_PHOTOS = 2
#: Один повтор на сетевой сбой или 5xx (§16.5); 4xx — сразу отказ: тот же запрос даст тот же
#: ответ. Пауза короткая: это задача воркера, время не критично.
RETRY_PAUSE_SEC = 2.0
_RETRYABLE_STATUS = frozenset({500, 502, 503, 504})
_MIME = {"jpg": "image/jpeg", "png": "image/png", "webp": "image/webp"}

#: Подменяется в тестах (как `stylist.client_factory`).
client_factory: Callable[[float], httpx.AsyncClient] = foreign_client
sleep: Callable[[float], Awaitable[None]] = asyncio.sleep

#: Ключи payload по контракту пака `03_INPUT_CONTRACT` (§16.1). Сверх них — ничего: тест
#: держит белый список, чтобы магазин, цена или erid не просочились в картинку.
#: `day_label` и `weather_line` модель получает и рисует, но её шапку потом закрашивает и
#: перерисовывает `header.overlay_header` (владелец 08.10: знак каждый раз выходил иначе).
#: Отдавать их всё равно нужно: без своей шапки модель занимала зону A вещами.
PAYLOAD_KEYS = frozenset(
    {
        "format",
        "day_label",
        "weather_line",
        "title",
        "subtitle",
        "items",
        "annotations",
        "footer_line",
    }
)
#: Рубрика знака (D-184) сверх образа дня: `sign` это имя знака словом (его можно назвать в
#: подписи), `glyph` символ для водяного знака позади раскладки, `palette_words` цвета знака
#: словами из профиля (`zodiac.Words.colors`): только намёк на оттенок звёзд и линии созвездия,
#: вещи под них не перекрашиваются. У образа дня этих ключей нет: `PAYLOAD_KEYS` остаётся его
#: белым списком.
ZODIAC_PAYLOAD_KEYS = PAYLOAD_KEYS | {"sign", "glyph", "palette_words"}
#: `color` и `materials` — только когда известны (признаки товара или атрибуты фида): словами
#: подтверждают фото, потому что модели без `input_fidelity` (gpt-image-2+) уводят оттенок
#: (владелец 08.10: куртка хаки вышла тёмно-коричневой).
ITEM_KEYS = frozenset({"id", "category", "garment_description", "photo_ref", "color", "materials"})


class GptImageError(Exception):
    """Запрос не состоялся или ответ непригоден. `reason` — короткий код для CRM и лога;
    `charged` — провайдер ответил 200 (счёт выставлен), `usage` — его факт токенов, если был."""

    def __init__(self, reason: str, *, charged: bool = False, usage: Usage | None = None) -> None:
        super().__init__(reason)
        self.reason = reason
        self.charged = charged
        self.usage = usage


# ── payload и промпт ──────────────────────────────────────────────────────────────────────────


def _cap(text: str) -> str:
    return text[:1].upper() + text[1:]


def item_id(i: int) -> str:
    return f"item_{i}"


def item_photo_ref(i: int) -> str:
    return f"item_{i}_image"


def build_payload(
    p: AutopostPost,
    pl: PostLook,
    products: Sequence[ShopProduct],
    values: Mapping[str, str | None],
    *,
    store_names: Mapping[int, Sequence[str]] | None = None,
    features: Mapping[int, ShopProductFeatures] | None = None,
    notes: Mapping[int, str] | None = None,
) -> dict[str, Any]:
    """Payload по контракту пака из данных поста (§16.1). `products` — вещи, у которых есть фото,
    в порядке состава (`service.look_photos`): `items[i]` описывает картинку `item_{i+1}`.
    `store_names` — имена магазинов по `store_id`, чтобы ВЫРЕЗАТЬ их из названий (как у
    стилиста, §13.9); в payload они не идут.

    `day_label` — «В четверг» (`wording.weekday_in` с заглавной); `weather_line` — температуры
    трёх городов и слово погоды, без дня (как `meta` креатива); `title` — строка вещей `items`;
    `subtitle` — подпись под вещами (`gpt_image_state.image_subtitle`: правка модератора, иначе
    фраза стилиста), без неё ключа нет; `category` — слово вещи так же, как его
    берёт строка `items` подписи (`wording.product_word`); `garment_description` — название
    товара без вендора, магазина и латиницы (`stylist.clean_title`): ни магазина, ни цены, ни
    erid. `annotations: auto` — рукописные подписи сочиняет модель; `footer_line: null` — как у
    утверждённого референса."""
    items: list[dict[str, Any]] = []
    for i, prod in enumerate(products, 1):
        category = wording.product_word(prod.title, prod.category_key)
        drop = (*(store_names or {}).get(prod.store_id, ()), prod.vendor or "")
        item: dict[str, Any] = {
            "id": item_id(i),
            "category": category,
            "garment_description": stylist.clean_title(prod.title, drop=drop) or category,
            "photo_ref": item_photo_ref(i),
        }
        # Цвет и материал словами — тот же порядок источников, что у кандидата стилиста
        # (`stylist.candidate`): признаки кадра, затем атрибуты фида.
        feat = (features or {}).get(int(prod.id))
        attrs = prod.attrs if isinstance(prod.attrs, dict) else {}
        color = stylist.garment_color(attrs, feat)
        if color:
            item["color"] = color
        materials = stylist.garment_materials(attrs, feat)
        if materials:
            item["materials"] = list(materials)
        items.append(item)
    title = values.get("items") or wording.join_items([it["category"] for it in items])
    # Подписи — готовыми строками от нашего стилиста (владелец 08.10): модель-художник переносит
    # их буква в букву, а сочиняет и пишет кириллицу плохо. Нет полного набора — `auto`.
    annotations: list[dict[str, str]] | str = "auto"
    if notes is not None and all(int(prod.id) in notes for prod in products):
        annotations = [
            {"item_id": item_id(i), "text": notes[int(prod.id)]}
            for i, prod in enumerate(products, 1)
        ]
    d = p.for_date or pl.for_date
    weather = [part for part in (wording.temps_line(pl.temps), values.get("weather")) if part]
    payload: dict[str, Any] = {
        "format": "portrait_2_3",
        "day_label": _cap(rubric_label(p, values) or wording.weekday_in(d)),
        "weather_line": " · ".join(weather) or None,
        "title": _cap(title),
        "items": items,
        "annotations": annotations,
        "footer_line": None,
    }
    # Подпись под вещами — отдельное поле поста (владелец 12.10): правка модератора в CRM, иначе
    # фраза стилиста. `values` здесь те же `data.values`, что читает `image_subtitle`.
    subtitle = gs.image_subtitle(p)
    if subtitle:
        payload["subtitle"] = subtitle
    # Рубрика знака (D-184): знак словом, глиф для водяного знака и цвета знака словами; у
    # образа дня этих ключей нет.
    prof = zodiac.by_key(p.sign) if is_zodiac(p) else None
    if prof is not None:
        payload["sign"] = prof.name
        payload["glyph"] = prof.glyph
        payload["palette_words"] = prof.words.colors
    return payload


def is_zodiac(p: AutopostPost) -> bool:
    """Пост рубрики знака (D-184): свой пак, ночной референс и тон шапки."""
    return p.kind == AutopostKind.ZODIAC_LOOK.value


def payload_keys(p: AutopostPost) -> frozenset[str]:
    """Белый список ключей payload для поста: у рубрики знака на три ключа больше."""
    return ZODIAC_PAYLOAD_KEYS if is_zodiac(p) else PAYLOAD_KEYS


def tone_for(p: AutopostPost) -> header.Tone:
    """Тон шапки и подвала постера: ночной у рубрики знака, светлый у образа дня."""
    return header.NIGHT if is_zodiac(p) else header.LIGHT


def rubric_label(p: AutopostPost, values: Mapping[str, str | None]) -> str | None:
    """D-184: «Образ для Скорпиона» у поста рубрики (из `values.rubric`, иначе по знаку поста);
    `None` у образа дня."""
    if p.kind != AutopostKind.ZODIAC_LOOK.value:
        return None
    rubric = values.get("rubric")
    if rubric:
        return rubric
    prof = zodiac.by_key(p.sign)
    return prof.rubric if prof is not None else None


def header_style(p: AutopostPost) -> tuple[str, str | None]:
    """`(eyebrow, glyph)` шапки постера: у рубрики имя знака прописными и глиф, у образа дня
    «ОБРАЗ ДНЯ» без глифа."""
    prof = zodiac.by_key(p.sign) if p.kind == AutopostKind.ZODIAC_LOOK.value else None
    if prof is None:
        return header.EYEBROW, None
    return prof.name.upper(), prof.glyph


def day_line(p: AutopostPost, pl: PostLook, values: Mapping[str, str | None]) -> str:
    """Строка шапки «В четверг · Москва +12° · Казань +12° · Питер +11° · облачно» — как `meta`
    креатива: день с заглавной, температуры трёх городов, слово погоды. Рисуется нашим шрифтом
    (`header.overlay_header`), не моделью. Есть `meta` образа — берём её: там погода по городам,
    когда она разная (владелец 10.10); у старых постов без неё — как раньше. D-184: у рубрики
    «Образ для Скорпиона · с 23 октября по 21 ноября»."""
    rubric = rubric_label(p, values)
    if rubric:
        prof = zodiac.by_key(p.sign)
        dates = values.get("sign_dates") or (zodiac.dates_text(prof) if prof else None)
        return " · ".join(part for part in (_cap(rubric), dates) if part)
    meta = values.get("meta")
    if meta:
        return _cap(meta)
    d = p.for_date or pl.for_date
    parts = [
        _cap(wording.weekday_in(d)),
        wording.temps_line(pl.temps),
        values.get("weather"),
    ]
    return " · ".join(part for part in parts if part)


def _pack_texts(system_file: str) -> tuple[str, str]:
    system = _HTML_COMMENT_RE.sub("", (ASSETS_DIR / system_file).read_text("utf-8")).strip()
    user = (ASSETS_DIR / "user_prompt.md").read_text("utf-8").strip()
    if PAYLOAD_SLOT not in user:
        raise RuntimeError("autopost gpt image: user_prompt.md без места под payload")
    return system, user


@lru_cache(maxsize=1)
def pack_texts() -> tuple[str, str]:
    """Тексты пака образа дня, читаются один раз на процесс: `system.md` без служебной шапки и
    `user_prompt.md` с местом под payload."""
    return _pack_texts(SYSTEM_FILE)


#: Имя рубрики в общем `user_prompt.md` («Нарисуй один постер «SWAP · Образ дня»…»): у рубрики
#: знака подменяется строкой, сам файл образа дня не меняется.
_DAILY_TITLE = "«SWAP · Образ дня»"
_ZODIAC_TITLE = "«SWAP · Образ для знака»"


@lru_cache(maxsize=1)
def pack_texts_zodiac() -> tuple[str, str]:
    """Тексты пака рубрики знака (D-184): `system_zodiac.md` и тот же `user_prompt.md` с именем
    рубрики вместо «Образ дня»."""
    system, user = _pack_texts(SYSTEM_ZODIAC_FILE)
    return system, user.replace(_DAILY_TITLE, _ZODIAC_TITLE)


@lru_cache(maxsize=1)
def reference_png() -> bytes:
    return (ASSETS_DIR / REFERENCE_FILE).read_bytes()


@lru_cache(maxsize=1)
def reference_night_png() -> bytes:
    """Ночной референс рубрики: тот же макет, что `reference.png`, на бумаге `header.NIGHT`."""
    return (ASSETS_DIR / REFERENCE_NIGHT_FILE).read_bytes()


def reference_for(p: AutopostPost) -> bytes:
    return reference_night_png() if is_zodiac(p) else reference_png()


def build_prompt(payload: Mapping[str, Any], *, zodiac: bool = False) -> str:
    """Один текст запроса: инструкции пака, затем user-сообщение с подставленным JSON payload
    (`ensure_ascii=False`: модель читает кириллицу как есть). `zodiac` берёт пак рубрики знака;
    без него промпт образа дня как был."""
    system, user = pack_texts_zodiac() if zodiac else pack_texts()
    body = "```json\n" + json.dumps(payload, ensure_ascii=False, indent=2) + "\n```"
    return f"{system}\n\n{user.replace(PAYLOAD_SLOT, body)}"


# ── запрос к OpenAI ───────────────────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class Usage:
    """Факт токенов ответа. `image_tokens` / `text_tokens` — разбивка входа из
    `input_tokens_details`, если провайдер её дал; в журнал идут только суммы."""

    input_tokens: int
    output_tokens: int
    image_tokens: int | None = None
    text_tokens: int | None = None


@dataclass(frozen=True)
class Generated:
    png: bytes
    usage: Usage | None


#: Картинки запроса: (имя файла, байты, MIME) — референс первым, затем `item_1…`.
Images = Sequence[tuple[str, bytes, str]]


def _opt_int(raw: Any) -> int | None:
    if raw is None or isinstance(raw, bool):
        return None
    return max(int(raw), 0)


def usage_of(data: Mapping[str, Any]) -> Usage | None:
    """`usage` ответа; `None`, если провайдер его не дал или дал не числа. Кривой `usage` не
    роняет годную картинку: строка расхода тогда без токенов (оценка по качеству в «Деньгах»)."""
    raw = data.get("usage")
    if not isinstance(raw, dict):
        return None
    details = raw.get("input_tokens_details")
    det = details if isinstance(details, dict) else {}
    try:
        return Usage(
            input_tokens=max(int(raw.get("input_tokens") or 0), 0),
            output_tokens=max(int(raw.get("output_tokens") or 0), 0),
            image_tokens=_opt_int(det.get("image_tokens")),
            text_tokens=_opt_int(det.get("text_tokens")),
        )
    except (TypeError, ValueError):
        return None


#: Потолок тела ответа до разбора (security §16 L-3): PNG 1024×1536 в base64 — единицы МБ,
#: 32 МБ хватает с запасом, а бесконечный ответ подменённого хоста в память не ляжет.
MAX_RESPONSE_BYTES = 32 * 1024 * 1024


def parse_response(data: Mapping[str, Any]) -> Generated:
    """`data[0].b64_json` → байты картинки. Ответ 200 без картинки — счёт уже выставлен."""
    usage = usage_of(data)
    items = data.get("data")
    first = items[0] if isinstance(items, list) and items else None
    b64 = first.get("b64_json") if isinstance(first, dict) else None
    if not isinstance(b64, str) or not b64:
        raise GptImageError("no_image", charged=True, usage=usage)
    try:
        png = base64.b64decode(b64, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise GptImageError("bad_base64", charged=True, usage=usage) from exc
    return Generated(png=png, usage=usage)


def request_fields(s: Settings, prompt: str) -> dict[str, str]:
    """Текстовые поля multipart (без картинок) — одной функцией, чтобы тест видел ровно их."""
    fields = {
        FIELD_MODEL: s.autopost_gpt_image_model,
        FIELD_PROMPT: prompt,
        FIELD_SIZE: SIZE,
        FIELD_QUALITY: s.autopost_gpt_image_quality,
        FIELD_OUTPUT_FORMAT: OUTPUT_FORMAT,
        FIELD_N: "1",
    }
    if s.autopost_gpt_image_model in INPUT_FIDELITY_MODELS:
        fields[FIELD_INPUT_FIDELITY] = INPUT_FIDELITY
    return fields


async def generate(s: Settings, *, prompt: str, images: Images) -> Generated:
    """Один запрос `images/edits` и один повтор на сетевой сбой или 5xx. 4xx — сразу
    `http_<код>`: повтор того же тела даст тот же ответ. Ответ пришёл, но не читается
    (`DecodingError` и прочие `httpx.HTTPError` вне транспорта, кривой JSON) — без повтора: счёт
    за него уже выставлен. В логи — только код причины, ни тела, ни ключа."""
    url = f"{s.openai_base_url.rstrip('/')}/v1/images/edits"
    headers = {"Authorization": f"Bearer {s.openai_api_key}"}
    fields = request_fields(s, prompt)
    files = [(FIELD_IMAGE, (name, blob, mime)) for name, blob, mime in images]
    reason = "transport"
    for attempt in range(2):
        if attempt:
            await sleep(RETRY_PAUSE_SEC)
        try:
            async with client_factory(float(s.autopost_gpt_image_timeout_sec)) as client:
                resp = await client.post(url, headers=headers, data=fields, files=files)
        except httpx.ReadTimeout as exc:
            # Запрос ушёл, ответа не дождались: картинка могла быть нарисована и оплачена —
            # повторять нельзя (второй счёт), считаем оплаченной (security §16 L-5).
            raise GptImageError("timeout", charged=True) from exc
        except httpx.TransportError as exc:  # сеть до отправки, включая прокси
            reason = f"transport:{type(exc).__name__}"
            continue
        except httpx.HTTPError as exc:  # DecodingError, TooManyRedirects: ответ есть, но негоден
            raise GptImageError(f"bad_response:{type(exc).__name__}", charged=True) from exc
        if resp.status_code in _RETRYABLE_STATUS:
            reason = f"http_{resp.status_code}"
            continue
        if resp.status_code >= 400:
            raise GptImageError(f"http_{resp.status_code}")
        if len(resp.content) > MAX_RESPONSE_BYTES:
            raise GptImageError("too_large", charged=True)
        try:
            data = resp.json()
        except ValueError as exc:
            raise GptImageError("malformed_json", charged=True) from exc
        if not isinstance(data, dict):
            raise GptImageError("malformed_json", charged=True)
        return parse_response(data)
    raise GptImageError(reason)


def estimate_usd(s: Settings, usage: Usage) -> float:
    """Оценка счёта за ответ по прайсу OpenAI — для лога воркера. Здесь разбивка входа ещё
    есть (картинки и текст по своим ставкам); «Деньги» считают по журналу, где её нет."""
    if usage.image_tokens is not None and usage.text_tokens is not None:
        tin = (
            usage.image_tokens * s.cost_gpt_image_in_usd_mtok
            + usage.text_tokens * s.cost_gpt_image_text_in_usd_mtok
        )
    else:
        tin = usage.input_tokens * s.cost_gpt_image_in_usd_mtok
    return (tin + usage.output_tokens * s.cost_gpt_image_out_usd_mtok) / 1e6


# ── запуск: кнопка CRM и крон ─────────────────────────────────────────────────────────────────


def _now() -> datetime:
    return svc._now()


async def start(
    session: AsyncSession,
    s: Settings,
    redis: Redis,
    *,
    post_id: int,
    version: int | None,
    actor_id: int | None,
    actor_ip: str | None,
    enqueue: GptImageEnqueuer,
    by_cron: bool = False,
) -> AutopostPost:
    """«Нарисовать GPT» (платно, повтор заменяет прежнюю картинку) или автозапуск кроном
    (`by_cron`: без версии и без аудита, модератора нет). Под локом поста: `draft|approved`,
    только образ дня; 409 `autopost_gpt_image_unavailable` — выключено, нет ключа или чужое
    качество; 409 `autopost_gpt_image_busy` — уже рисует; 429 `autopost_quota` — потолок дня.
    Потолок списывается до записи `pending`; задача не встала в очередь — картинка
    возвращается в бюджет, запись `failed`."""
    p = await svc._locked(session, post_id)
    svc._check(p, version, svc._EDITABLE)
    if not is_look_kind(p.kind):
        raise AppError("autopost_gpt_image_unsupported", "Картинка GPT: только у образа дня.", 409)
    reason = gs.unavailable_reason(s)
    if reason is not None:
        raise AppError("autopost_gpt_image_unavailable", reason, 409)
    now = _now()
    current = gs.read_state(p, now)
    if current is not None and current.status == gs.PENDING:
        raise AppError(
            "autopost_gpt_image_busy", "GPT уже рисует картинку: дождись результата.", 409
        )
    await ratelimit.enforce_autopost_gpt_images(redis, s)
    token = uuid4().hex
    prev = gs.entry(p) or {}
    gs.with_entry(
        p,
        {
            "status": gs.PENDING,
            "error": None,
            "started_at": now.isoformat(),
            "token": token,
            # Повтор поверх применённой картинки GPT: она всё ещё под постом, бейдж остаётся.
            "applied": bool(prev.get("applied")),
        },
    )
    svc._touch(p)
    if actor_id is not None and not by_cron:
        svc._audit(session, AdminAuditAction.AUTOPOST_POST_IMAGE, p, actor_id, actor_ip, "gpt")
    await session.commit()
    try:
        await enqueue(p.id, token)
    except Exception:  # noqa: BLE001 — очередь недоступна: `failed`, кнопка «ещё раз»
        _log.warning("autopost gpt image: enqueue failed #%s", p.id)
        try:
            await ratelimit.refund_autopost_gpt_image(redis)
        except Exception:  # noqa: BLE001 — недовозврат лишь ужимает бюджет до конца суток
            _log.warning("autopost gpt image: quota refund failed #%s", p.id)
        p = await svc._locked(session, post_id)
        e = gs.entry(p)
        if e is not None and e.get("token") == token:
            gs.with_entry(p, {**e, "status": gs.FAILED, "error": "очередь недоступна"})
            svc._touch(p)
        await session.commit()
    return p


async def auto_start(
    sm: async_sessionmaker[AsyncSession],
    s: Settings,
    redis: Redis,
    *,
    post_id: int,
    enqueue: GptImageEnqueuer,
) -> bool:
    """Крон образа дня (§16.6): сразу после коммита черновика — запуск под флагами
    `AUTOPOST_GPT_IMAGE_ENABLED` и `AUTOPOST_GPT_IMAGE_AUTO`. Внеочередной образ из CRM сюда не
    попадает (владелец: кнопкой). Любой отказ — выключено, нет ключа, потолок дня, очередь,
    исключение — warning в лог, черновик живёт как обычно. `True` — задача поставлена."""
    if not (s.autopost_gpt_image_enabled and s.autopost_gpt_image_auto):
        return False
    try:
        async with sm() as session:
            p = await start(
                session,
                s,
                redis,
                post_id=post_id,
                version=None,
                actor_id=None,
                actor_ip=None,
                enqueue=enqueue,
                by_cron=True,
            )
            st = gs.read_state(p, _now())
            return st is not None and st.status == gs.PENDING
    except AppError as exc:
        _log.warning("autopost gpt image: auto start skipped #%s (%s)", post_id, exc.error)
    except Exception as exc:  # noqa: BLE001 — картинка не роняет крон образа дня
        _log.warning("autopost gpt image: auto start failed #%s (%s)", post_id, type(exc).__name__)
    return False


# ── задача воркера ─────────────────────────────────────────────────────────────────────────────


def _live(p: AutopostPost, token: str, now: datetime) -> bool:
    """Запуск ещё актуален: та же метка, `pending` не протух, пост `draft|approved`."""
    st = gs.read_state(p, now)
    return (
        st is not None
        and st.status == gs.PENDING
        and st.token == token
        and p.status in svc._EDITABLE
    )


def _token_matches(p: AutopostPost, token: str) -> bool:
    e = gs.entry(p)
    return e is not None and e.get("token") == token


async def _features(session: AsyncSession, ids: Sequence[int]) -> dict[int, ShopProductFeatures]:
    """Признаки кадров вещей (цвет, материал) — для слов в payload; нет строки — нет слов."""
    if not ids:
        return {}
    rows = await session.scalars(
        select(ShopProductFeatures).where(ShopProductFeatures.product_id.in_(list(ids)))
    )
    return {int(f.product_id): f for f in rows}


async def _store_names(
    session: AsyncSession, products: Sequence[ShopProduct]
) -> dict[int, tuple[str, ...]]:
    """Имена магазинов вещей (и имя программы в сети) — только чтобы вырезать их из названий,
    как `stylist.load_context`; в запрос они не идут."""
    store_ids = {prod.store_id for prod in products}
    if not store_ids:
        return {}
    out: dict[int, tuple[str, ...]] = {}
    for st in await session.scalars(select(ShopStore).where(ShopStore.id.in_(list(store_ids)))):
        out[int(st.id)] = (st.name, shop_service.brand_name(st.connector_key, st.name))
    return out


def _usage(session: AsyncSession, post_id: int, usage: Usage | None) -> None:
    session.add(
        FeatureUsage(
            feature=USAGE_FEATURE,
            user_id=None,
            calls=1,
            ref_id=post_id,
            input_tokens=usage.input_tokens if usage else None,
            output_tokens=usage.output_tokens if usage else None,
        )
    )


async def run(
    sm: async_sessionmaker[AsyncSession],
    s: Settings,
    redis: Redis,
    *,
    post_id: int,
    token: str,
    deps: svc.Deps,
) -> str:
    """Картинка одного поста. Исход строкой (логи и тесты): `discarded` (метка сменилась или
    пост уже не `draft|approved` — ничего не делаем и не платим) | `done` | `failed`.

    Сеть и обработка — вне транзакции; итог — под локом поста только при той же метке. Потолок
    дня возвращается лишь при отказе ДО запроса (нет образа, нет фото): ответ пришёл — деньги
    списаны, строка расхода пишется и при `failed` (как `PackshotError.charged`)."""
    async with sm() as session:
        p = await session.get(AutopostPost, post_id)
        if p is None or not _live(p, token, _now()):
            return "discarded"
        pl = await session.get(PostLook, p.post_look_id) if p.post_look_id else None
        if pl is None:
            return await _fail(sm, redis, post_id, token, "у поста нет образа", refund=True)
        values = dict((p.data or {}).get("values") or {})
        try:
            photos = await svc.look_photos(session, deps, p)
        except Exception as exc:  # noqa: BLE001 — S3 или CDN магазина
            _log.warning("autopost gpt image: photos failed #%s (%s)", post_id, type(exc).__name__)
            return await _fail(
                sm,
                redis,
                post_id,
                token,
                f"фото вещей не скачались ({type(exc).__name__})",
                refund=True,
            )
        store_names = await _store_names(session, [prod for prod, _d in photos])
        features = await _features(session, [int(prod.id) for prod, _d in photos])
        recent = await svc.recent_notes(session)
        members = len(pl.members)
    if len(photos) < MIN_PHOTOS:
        return await _fail(sm, redis, post_id, token, "нет фото вещей", refund=True)
    if len(photos) < members:
        # Заголовок и правило «ровно столько предметов» назвали бы вещь, фото которой модель не
        # видела, и она бы её дорисовала (tester §16 L-2). Без полного набора не рисуем.
        return await _fail(
            sm, redis, post_id, token, f"нет фото у {members - len(photos)} из вещей", refund=True
        )
    products = [prod for prod, _d in photos]
    # Подписи к вещам — из поста или одним запросом стилисту (владелец 08.10); сбой стилиста
    # картинку не останавливает: тогда подписи сочиняет модель (`annotations: auto`).
    notes, notes_outcome = await _notes_for(
        s,
        redis,
        p,
        pl,
        products,
        values,
        features=features,
        store_names=store_names,
        recent_notes=recent,
    )

    try:
        # Сборка промпта и референса — в том же `try` (tester §16 L-5): битый ассет должен дать
        # `failed` с причиной, а не `pending` до stale.
        payload = build_payload(
            p,
            pl,
            products,
            values,
            store_names=store_names,
            features=features,
            notes=notes,
        )
        prompt = build_prompt(payload, zodiac=is_zodiac(p))
        images: list[tuple[str, bytes, str]] = [(REFERENCE_NAME, reference_for(p), "image/png")]
        for i, (_prod, data) in enumerate(photos, 1):
            ext = svc._image_ext(data) or "jpg"
            images.append((f"{item_id(i)}.{ext}", data, _MIME.get(ext, "image/jpeg")))
        # Общий бюджет на запрос с повтором (tester §16 L-3): таймаут httpx пофазный, а срыв по
        # таймауту задачи ARQ оставил бы `pending` без причины.
        async with asyncio.timeout(
            2 * float(s.autopost_gpt_image_timeout_sec) + RETRY_PAUSE_SEC + 10
        ):
            gen = await generate(s, prompt=prompt, images=images)
    except TimeoutError:
        _log.warning("autopost gpt image: overall timeout #%s", post_id)
        return await _fail(sm, redis, post_id, token, "timeout", charged=True, notes=notes_outcome)
    except GptImageError as exc:
        _log.warning("autopost gpt image: request failed #%s (%s)", post_id, exc.reason)
        return await _fail(
            sm,
            redis,
            post_id,
            token,
            exc.reason,
            usage=exc.usage,
            charged=exc.charged,
            notes=notes_outcome,
        )
    except Exception as exc:  # noqa: BLE001 — клиент не собрался и прочее без своего кода
        _log.warning("autopost gpt image: unexpected #%s (%s)", post_id, type(exc).__name__)
        return await _fail(
            sm, redis, post_id, token, f"exception:{type(exc).__name__}", notes=notes_outcome
        )
    try:
        # Шапка и подвал наши (владелец 08.10): логотип с ровно разрезанной `S`, «ОБРАЗ ДНЯ»,
        # строка дня и погоды, линия, заголовок и подпись стилиста — нашими шрифтами поверх
        # закрашенных зон A и C; модель рисовала знак каждый раз иначе, а текст подвала клеила к
        # левому краю. У рубрики знака имя знака с глифом и ночной тон (D-184).
        subtitle = payload.get("subtitle")
        eyebrow, glyph = header_style(p)
        png = await asyncio.to_thread(
            header.overlay,
            gen.png,
            day_line=day_line(p, pl, values),
            title=str(payload["title"]),
            subtitle=str(subtitle) if subtitle else None,
            eyebrow=eyebrow,
            glyph=glyph,
            tone=tone_for(p),
        )
        jpeg = await asyncio.to_thread(render.prepare_custom_image, png)
    except render.RenderError as exc:
        _log.warning("autopost gpt image: result rejected #%s", post_id)
        return await _fail(
            sm,
            redis,
            post_id,
            token,
            f"картинка не прошла проверку: {exc}",
            usage=gen.usage,
            charged=True,
            notes=notes_outcome,
        )
    if gen.usage is not None:
        _log.info(
            "autopost gpt image: #%s drawn, tokens in=%s out=%s, ≈ $%.3f",
            post_id,
            gen.usage.input_tokens,
            gen.usage.output_tokens,
            estimate_usd(s, gen.usage),
        )
    return await _done(sm, deps.storage, post_id, token, jpeg, gen.usage, notes=notes_outcome)


async def _notes_for(
    s: Settings,
    redis: Redis,
    p: AutopostPost,
    pl: PostLook,
    products: Sequence[ShopProduct],
    values: Mapping[str, str | None],
    *,
    features: Mapping[int, ShopProductFeatures],
    store_names: Mapping[int, Sequence[str]],
    recent_notes: Sequence[str] = (),
) -> tuple[dict[int, str] | None, stylist.NotesOutcome | None]:
    """Подписи к вещам: сохранённые в `data.stylist.notes`, если есть для всех вещей (перерисовка
    второй раз не платит), иначе один запрос стилисту. `(подписи | None, исход запроса | None)`."""
    ids = [int(prod.id) for prod in products]
    saved = ((p.data or {}).get("stylist") or {}).get("notes")
    if isinstance(saved, dict):
        got = {int(k): v for k, v in saved.items() if str(k).isdigit() and isinstance(v, str)}
        if all(pid in got for pid in ids):
            return {pid: got[pid] for pid in ids}, None
    items = [
        stylist.describe_item(
            prod, features.get(int(prod.id)), drop=store_names.get(prod.store_id, ())
        )
        for prod in products
    ]
    outcome = await stylist.write_notes(
        redis,
        s,
        items=items,
        weather_word=values.get("weather"),
        feels_like=dict(pl.temps or {}),
        mood=values.get("mood"),
        recent_notes=recent_notes,
    )
    return (outcome.notes if outcome.ok else None), outcome


def _persist_notes(
    session: AsyncSession,
    p: AutopostPost | None,
    post_id: int,
    outcome: stylist.NotesOutcome | None,
) -> None:
    """Под локом поста: строка расхода стилиста за ответ (как у образа, §13.5) и подписи в
    `data.stylist.notes` — чтобы перерисовка брала готовое."""
    if outcome is None:
        return
    if outcome.usage is not None:
        session.add(
            FeatureUsage(
                feature=stylist.USAGE_FEATURE,
                user_id=None,
                calls=1,
                ref_id=post_id,
                input_tokens=outcome.usage.input_tokens,
                output_tokens=outcome.usage.output_tokens,
            )
        )
    if p is not None and outcome.ok and outcome.notes:
        data = dict(p.data or {})
        st = dict(data.get("stylist") or {})
        st["notes"] = {str(k): v for k, v in outcome.notes.items()}
        data["stylist"] = st
        p.data = data


async def _done(
    sm: async_sessionmaker[AsyncSession],
    storage: StorageProvider,
    post_id: int,
    token: str,
    jpeg: bytes,
    usage: Usage | None,
    *,
    notes: stylist.NotesOutcome | None = None,
) -> str:
    """Применить картинку под локом поста. Файл кладётся ДО коммита и только при живой метке:
    строка никогда не указывает на то, чего нет в хранилище, а опоздавший результат файла не
    оставляет. Прежняя своя картинка удаляется после коммита (best effort, как в §15)."""
    key = f"tgpost/posts/{uuid4().hex}.jpg"
    old: str | None = None
    applied = False
    async with sm() as session:
        p = await session.scalar(
            select(AutopostPost).where(AutopostPost.id == post_id).with_for_update()
        )
        _usage(session, post_id, usage)  # ответ пришёл — счёт выставлен при любом исходе
        _persist_notes(session, p, post_id, notes)
        if p is not None and _live(p, token, _now()):
            e = gs.entry(p) or {}
            try:
                await storage.put(key, jpeg, "image/jpeg")
            except Exception as exc:  # noqa: BLE001 — S3 лёг: счёт остаётся, итог `failed`
                _log.warning(
                    "autopost gpt image: store failed #%s (%s)", post_id, type(exc).__name__
                )
                gs.with_entry(p, {**e, "status": gs.FAILED, "error": "хранилище недоступно"})
                svc._touch(p)
                await session.commit()
                return "failed"
            old = p.custom_image_key
            p.custom_image_key = key
            gs.with_entry(
                p,
                {
                    **e,
                    "status": gs.DONE,
                    "error": None,
                    "finished_at": _now().isoformat(),
                    "applied": True,
                },
            )
            svc._touch(p)
            applied = True
        try:
            await session.commit()
        except Exception:
            if applied:
                await svc._delete_files(storage, [key])
            raise
    if not applied:
        return "discarded"
    if old:
        await svc._delete_files(storage, [old])
    return "done"


async def _fail(
    sm: async_sessionmaker[AsyncSession],
    redis: Redis,
    post_id: int,
    token: str,
    error: str,
    *,
    usage: Usage | None = None,
    charged: bool = False,
    refund: bool = False,
    notes: stylist.NotesOutcome | None = None,
) -> str:
    if refund:
        try:
            await ratelimit.refund_autopost_gpt_image(redis)
        except Exception:  # noqa: BLE001 — недовозврат лишь ужимает бюджет до конца суток
            _log.warning("autopost gpt image: quota refund failed #%s", post_id)
    async with sm() as session:
        p = await session.scalar(
            select(AutopostPost).where(AutopostPost.id == post_id).with_for_update()
        )
        if charged:
            _usage(session, post_id, usage)
        _persist_notes(session, p, post_id, notes)
        if p is not None and _token_matches(p, token):
            e = gs.entry(p) or {}
            gs.with_entry(p, {**e, "status": gs.FAILED, "error": error[:300]})
            svc._touch(p)
        await session.commit()
    return "failed"
