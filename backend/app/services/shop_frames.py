"""Порядок кадров карточки товара от нейронки (D-0.46, владелец 22.09).

Зачем. Первым кадром у магазина часто идёт тот, где вещь из названия внизу фото (брюки, юбка,
обувь), а карточка в колоде (4:5) и в избранном (4:3) кропит фото по верху — видно только торс
модели. Кропить по данным нейронки владелец запретил («наловим багов и приколов 100 %»), поэтому
нейронка только ПЕРЕСТАВЛЯЕТ кадры: первым идёт тот, где вещь целиком и ближе к центру видимой
части. Заодно, в тот же вызов, каждому кадру ставится пригодность для примерки (fashn: модель в
рост, анфас, вещь целиком) и для пэкшота гардероба (вещь без модели на ровном фоне) — на будущее.

Как. Claude Haiku через Message Batches API (−50 % к цене, результат обычно в пределах часа,
до 24 ч). Ответ заперт forced tool со строгой схемой (`FRAME_TOOL`): модель не пишет текст, а
заполняет поля. Кадры ужимаются до `shop_frames_image_width` по ширине (≈300 токенов на кадр), и
к каждому прикладывается «вид на карточке» — верхние `CARD_TOP_FRACTION` того же кадра (ещё ≈110
токенов): именно столько видит человек в избранном (4:3, кроп по верху), в колоде чуть больше.
Ранжировать модель просят ПО ВИДУ НА КАРТОЧКЕ, а не по описанию геометрии: проба 22.09 на брюках
показала, что «верхние 60 % фото» словами модель не меряет (кадр в рост получил высший балл, хотя
брюки в нём ниже середины), а картинку-кроп оценивает верно.
Две джобы в медиа-очереди: `submit` собирает кандидатов и отправляет партию, `collect` опрашивает
партии и применяет результаты.

Инварианты.
- `shop_products.pictures` ВСЕГДА в порядке магазина. Перестановка живёт в `frame_analysis.order`
  (список `src`) и применяется при чтении (`ordered_pictures`) только пока набор `src` совпадает с
  текущим: магазин сменил фото — перестановка гаснет до следующего прогона, порядок магазина.
- Порог уверенности (`shop_frames_min_confidence`) проверяется при чтении: ручка без перепрогона.
- Результат применяется, только если `srcs` позиции те же, что были при отправке (снимок в
  `ShopFrameBatch.items`): снятие фида могло сменить набор, пока партия считалась.
- Кривой ответ (не перестановка всех кадров) и ошибки партии пишут `attempts`; после
  `shop_frames_max_attempts` на один набор позиция остаётся в порядке магазина и бюджет не жжёт.
- Позиции с одним кадром не отправляются: переставлять нечего.
- Одна партия в полёте за раз: пока предыдущая не собрана, `submit` — no-op. Проще и хватает:
  партия на 100–2 000 позиций считается за час.

Наружу уходят только название товара, ключ категории, имя магазина и кадры — ничего о
пользователях (каталожные фото магазина, не ПД).
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import io
import json
import logging
import re
from collections.abc import Awaitable, Callable, Collection, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import httpx
from PIL import Image, ImageOps
from sqlalchemy import (
    BigInteger,
    BindParameter,
    ColumnElement,
    String,
    bindparam,
    func,
    literal_column,
    select,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings, get_settings
from app.core.egress import foreign_client
from app.models.enums import ShopProductStatus
from app.models.shop import ShopFrameBatch, ShopProduct, ShopStore
from app.services import money_tables, shop_features
from app.services.moderation import (
    _ATTR_PROMPT,
    _as_float,
    _clamp01,
    attr_props_anthropic,
    parse_visual_attrs,
)
from app.services.shop_media import FEED_PREFETCH_FRAMES, Fetch, is_processed
from app.services.shop_sync_service import picture_src, picture_srcs
from app.services.storage import StorageProvider

_log = logging.getLogger("swap.shop.frames")

ANTHROPIC_VERSION = "2023-06-01"
# 2 (23.09): к флагам кадра добавилась рамка вещи (`box`); записи v1 её не имеют — читатели
# рамки (`wardrobe_frame`) считают это «рамки нет», перепрогон из-за версии не делается.
ANALYSIS_VERSION = 2
# Ответ — один вызов тула с числами и короткими enum'ами: 8 кадров с рамками укладываются в
# ~550 токенов; запас на 20 кадров (`shop_frames_max_frames` ≤ 20).
MAX_TOKENS = 1536
HTTP_TIMEOUT_SEC = 60
# Сколько кадров качаем параллельно при сборке партии.
DOWNLOADS_PARALLEL = 6
# Доля высоты кадра, которую видно на карточке избранного (4:3 при 2:3 кадре, кроп по верху) —
# самая строгая из наших карточек; колода (4:5) показывает ~80 %. Это и есть «вид на карточке».
CARD_TOP_FRACTION = 0.55
# Оценка для лога: токенов на промпт и на ответ; цены — из настроек стоимости по модели
# (`_batch_prices`), Batch API = половина обычных.
_EST_PROMPT_TOKENS = 450
_EST_OUT_TOKENS = 700  # с рамками (23.09): +≈15 токенов на кадр к прежним 560
# «Сутки» бюджета — московские (как календарный месяц в разделе «Деньги»): владелец ставит
# «10 долларов в сутки» по своим часам, а не по UTC.
MSK = ZoneInfo("Europe/Moscow")

EnqueueMedia = Callable[[int, int], Awaitable[None]]
EnqueueSubmit = Callable[[str], Awaitable[None]]

VIEWS = (
    "model_front",
    "model_back",
    "model_side",
    "model_partial",
    "detail",
    "flat_lay",
    "packshot",
    "label",
    "other",
)
VISIBILITY = ("full", "partial", "none")

FRAME_TOOL: dict[str, Any] = {
    "name": "frame_analysis",
    "description": (
        "Ranking of the product photos for the app card and per-frame suitability flags. "
        "Always call this tool exactly once with every frame covered."
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "order": {
                "type": "array",
                "items": {"type": "integer", "minimum": 1},
                "description": ("All frame indices (1..N), best first. Every index exactly once."),
            },
            "confidence": {
                "type": "number",
                "minimum": 0,
                "maximum": 1,
                "description": (
                    "How sure you are that order[0] is a better first frame for the card "
                    "than frame 1 (the store's current first frame). 0.5 = no better, "
                    "1 = clearly better."
                ),
            },
            "frames": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "index": {"type": "integer", "minimum": 1},
                        "view": {"type": "string", "enum": list(VIEWS)},
                        "item_visible": {
                            "type": "string",
                            "enum": list(VISIBILITY),
                            "description": (
                                "Is the garment named in the title visible: fully, partly, "
                                "not at all."
                            ),
                        },
                        "item_fit": {
                            "type": "integer",
                            "minimum": 0,
                            "maximum": 3,
                            "description": (
                                "How well the named garment shows in the CARD VIEW image: "
                                "3 = fully visible, large and centred in the card view; "
                                "2 = fully visible but small or off-centre; 1 = partly cut off "
                                "by the card edge; 0 = mostly hidden or absent."
                            ),
                        },
                        "tryon_fit": {
                            "type": "integer",
                            "minimum": 0,
                            "maximum": 3,
                            "description": (
                                "Suitability as a virtual try-on base: 3 = full-length model, "
                                "front view, garment fully visible, plain background; "
                                "0 = unusable."
                            ),
                        },
                        "packshot_fit": {
                            "type": "integer",
                            "minimum": 0,
                            "maximum": 3,
                            "description": (
                                "Suitability as a wardrobe packshot: 3 = the garment alone on "
                                "a plain background or a clean flat lay, nothing else; "
                                "0 = unusable."
                            ),
                        },
                        "other_items": {
                            "type": "boolean",
                            "description": (
                                "Other products or several garments are prominent in the frame."
                            ),
                        },
                    },
                    "required": [
                        "index",
                        "view",
                        "item_visible",
                        "item_fit",
                        "tryon_fit",
                        "packshot_fit",
                        "other_items",
                    ],
                },
            },
        },
        "required": ["order", "confidence", "frames"],
    },
}


# ── Чтение: перестановка при показе ───────────────────────────────────────────────────────────


def srcs_signature(srcs: list[str]) -> str:
    """Подпись НАБОРА кадров (без порядка): перестановка от нейронки действует, пока набор тот."""
    return hashlib.sha256("\n".join(sorted(srcs)).encode("utf-8")).hexdigest()[:16]


def analysis_order(prod: ShopProduct, settings: Settings | None = None) -> list[str] | None:
    """Порядок `src` от нейронки, если он ещё применим к текущему набору кадров и уверенность
    не ниже порога; иначе None (порядок магазина)."""
    fa = getattr(prod, "frame_analysis", None)
    if not isinstance(fa, dict):
        return None
    order = fa.get("order")
    if not isinstance(order, list) or not order:
        return None
    srcs = picture_srcs(prod.pictures)
    if len(order) != len(srcs) or set(order) != set(srcs):
        return None
    s = settings or get_settings()
    confidence = fa.get("confidence")
    if not isinstance(confidence, int | float) or confidence < s.shop_frames_min_confidence:
        return None
    return [str(x) for x in order]


def ordered_pictures(prod: ShopProduct, settings: Settings | None = None) -> list[Any]:
    """`pictures` в порядке показа: по перестановке нейронки, если она применима, иначе как у
    магазина. Элементы те же объекты — превью и полосы (`shop_media`) едут вместе с кадром."""
    pictures = list(prod.pictures or [])
    order = analysis_order(prod, settings)
    if order is None:
        return pictures
    rank = {src: i for i, src in enumerate(order)}
    return sorted(
        pictures,
        key=lambda e: rank.get(picture_src(e) or "", len(rank)),
    )


#: С какого балла `packshot_fit` кадр считается уже готовым пэкшотом. По шкале промпта 3 — «вещь
#: одна на ровном фоне, больше ничего», 2 — то же, но с оговоркой (тень, чуть завален фон). Ниже
#: начинается модель и интерьер, то есть ровно то, за что мы платим fashn на своих кадрах.
WARDROBE_PACKSHOT_MIN = 2


@dataclass(frozen=True)
class WardrobeFrame:
    """Кадр товара, который уезжает снимком в гардероб (см. `wardrobe_frame`)."""

    #: Элемент `pictures` как есть: строка-оригинал либо словарь с `preview_key` нашего S3.
    entry: Any
    src: str
    #: Кадр УЖЕ пэкшот (`packshot_fit ≥ WARDROBE_PACKSHOT_MIN`). Читает воркер вырезки: платить
    #: fashn за перерисовку товарного кадра в товарный кадр не за что.
    packshot: bool
    #: Рамка вещи на этом кадре от нейронки (23.09), если разбор её дал; по ней импорт в шкаф
    #: кропит кадр до вещи, чтобы пэкшот и примерка видели ЕЁ, а не весь образ на модели.
    box: Box | None = None


def frame_flags(prod: ShopProduct) -> dict[str, Any]:
    """Флаги по кадрам из `frame_analysis` по `src`; пусто, если разбора не было."""
    fa = getattr(prod, "frame_analysis", None)
    frames = fa.get("frames") if isinstance(fa, dict) else None
    return frames if isinstance(frames, dict) else {}


def _fit(flags: dict[str, Any], src: str, key: str) -> int | None:
    entry = flags.get(src)
    return _score(entry.get(key)) if isinstance(entry, dict) else None


def has_packshot_sql() -> ColumnElement[bool]:
    """SQL-зеркало `wardrobe_frame(...).packshot`: у товара есть кадр с `packshot_fit` не ниже
    `WARDROBE_PACKSHOT_MIN`. Для выборок 2.0 (колода входа, добор каталога): пэкшот — у малой доли
    каталога (на деве 46 из 23 тыс.), и отбор после `limit` возвращал пусто. Путь `lax`: товар без
    разбора кадров даёт false, а не ошибку."""
    return func.jsonb_path_exists(
        ShopProduct.frame_analysis,
        literal_column(f"'$.frames.* ? (@.packshot_fit >= {WARDROBE_PACKSHOT_MIN})'::jsonpath"),
    )


def wardrobe_frame(prod: ShopProduct, settings: Settings | None = None) -> WardrobeFrame | None:
    """Какой кадр карточки класть в гардероб (владелец 22.09: «вписывается до покупки»).

    Порядок предпочтений, и он НЕ тот же, что порядок показа. Лента ранжирует по тому, как вещь
    читается в кропе карточки (`item_fit`), а шкафу нужен кадр, из которого выйдет силуэт: вещь
    одна, фон ровный. Поэтому сначала лучший `packshot_fit` (если дотянул до
    `WARDROBE_PACKSHOT_MIN`), потом лучший `tryon_fit` — модель в рост анфас режется маской хуже
    пэкшота, но всё же даёт вещь целиком, — и только потом первый кадр порядка показа.

    `tryon_fit == 0` промптом объявлен «непригоден», поэтому нулём мы не пользуемся: такой выбор
    ничем не лучше первого кадра, а выглядел бы как решение.

    None — у карточки нет ни одной картинки (снятие фида такое пропускает, но каталог чужой).
    """
    entries = [
        (entry, src)
        for entry in ordered_pictures(prod, settings)
        if (src := picture_src(entry)) is not None
    ]
    if not entries:
        return None
    flags = frame_flags(prod)

    def _best(key: str, floor: int) -> tuple[Any, str] | None:
        # max по СТАБИЛЬНОМУ порядку показа: при равных баллах побеждает кадр, который нейронка
        # (или магазин) поставила раньше. Без этого выбор прыгал бы между равными кадрами от
        # запуска к запуску, и снимок в шкафу зависел бы от порядка обхода словаря.
        best: tuple[Any, str] | None = None
        best_fit = floor - 1
        for entry, src in entries:
            fit = _fit(flags, src, key)
            if fit is not None and fit > best_fit:
                best, best_fit = (entry, src), fit
        return best

    def _box(src: str) -> Box | None:
        # Рамка живёт на верхнем уровне `frame_analysis.box` и относится к одному кадру (`src`):
        # сменился кадр для шкафа — рамка чужая, её как бы нет (и `pick_box_candidates` попросит
        # новую).
        state = box_state(prod)
        if state is None or state.get("src") != src:
            return None
        return parse_box(state.get("box"))

    pack = _best("packshot_fit", WARDROBE_PACKSHOT_MIN)
    if pack is not None:
        return WardrobeFrame(entry=pack[0], src=pack[1], packshot=True, box=_box(pack[1]))
    tryon = _best("tryon_fit", 1)
    if tryon is not None:
        return WardrobeFrame(entry=tryon[0], src=tryon[1], packshot=False, box=_box(tryon[1]))
    entry, src = entries[0]
    return WardrobeFrame(entry=entry, src=src, packshot=False, box=_box(src))


@dataclass(frozen=True)
class TryonFrame:
    """Кадр товара, который уходит провайдеру примерки как фото вещи (см. `tryon_frame`)."""

    #: Элемент `pictures` как есть: строка-оригинал либо словарь с `preview_key` нашего S3.
    entry: Any
    src: str
    #: Откуда кадр: `tryon` — лучший `tryon_fit`; `packshot` — годного для примерки нет, взят
    #: пэкшот; `first` — разбора кадров у товара ещё нет, взят первый кадр показа. Уезжает в
    #: событие примерки: по нему видно, какие кадры дают нормальный результат.
    source: str


def tryon_frame(prod: ShopProduct, settings: Settings | None = None) -> TryonFrame | None:
    """Какой кадр товара отдавать примерке из ленты (владелец 05.10: кадр выбирает оценка
    нейронки, а не порядок магазина).

    Порядок: лучший `tryon_fit` (от 1: ноль промптом объявлен «непригоден»), иначе лучший пэкшот
    (от `WARDROBE_PACKSHOT_MIN`: вещь одна на ровном фоне, провайдер такую читает). Разбор был, и
    НИ ОДИН кадр не годится — примерки у товара нет (None): платная услуга по кадру, который
    нейронка сама назвала негодным, хуже отказа (product-гейт 05.10).

    Разбора ещё НЕ было (партия до товара не дошла, набор кадров сменился, разбор упал) — первый
    кадр показа, как у вещи Даром без `best_tryon_photo_index`: молчание нейронки не вердикт
    «не годится».

    None также у карточки без единой картинки. Рамка вещи (`frame_analysis.box`) здесь не
    применяется: она относится к кадру для шкафа, а провайдеру примерки нужен кадр целиком.
    """
    entries = [
        (entry, src)
        for entry in ordered_pictures(prod, settings)
        if (src := picture_src(entry)) is not None
    ]
    if not entries:
        return None
    flags = frame_flags(prod)
    if not any(isinstance(flags.get(src), dict) for _entry, src in entries):
        entry, src = entries[0]
        return TryonFrame(entry=entry, src=src, source="first")

    def _best(key: str, floor: int) -> tuple[Any, str] | None:
        # max по стабильному порядку показа — то же правило и та же причина, что в
        # `wardrobe_frame`: при равных баллах выбор не должен прыгать от запуска к запуску.
        best: tuple[Any, str] | None = None
        best_fit = floor - 1
        for entry, src in entries:
            fit = _fit(flags, src, key)
            if fit is not None and fit > best_fit:
                best, best_fit = (entry, src), fit
        return best

    tryon = _best("tryon_fit", 1)
    if tryon is not None:
        return TryonFrame(entry=tryon[0], src=tryon[1], source="tryon")
    pack = _best("packshot_fit", WARDROBE_PACKSHOT_MIN)
    if pack is not None:
        return TryonFrame(entry=pack[0], src=pack[1], source="packshot")
    return None


def analysis_is_current(prod: ShopProduct, settings: Settings) -> bool:
    """Позицию НЕ надо отправлять: есть результат для текущего набора кадров (любой уверенности)
    или исчерпаны попытки на этот же набор."""
    fa = prod.frame_analysis
    if not isinstance(fa, dict):
        return False
    srcs = picture_srcs(prod.pictures)
    order = fa.get("order")
    if isinstance(order, list) and len(order) == len(srcs) and set(order) == set(srcs):
        return True
    failed_srcs = fa.get("srcs")
    attempts = fa.get("attempts")
    return (
        isinstance(failed_srcs, list)
        and set(failed_srcs) == set(srcs)
        and isinstance(attempts, int)
        and attempts >= settings.shop_frames_max_attempts
    )


# ── Запрос ─────────────────────────────────────────────────────────────────────────────────────


def build_prompt(  # noqa: PLR0913 — параметры запроса, не состояние
    title: str,
    category_key: str | None,
    store_name: str,
    n_frames: int,
    head_frames: int | None = None,
) -> str:
    """Текст запроса: что за товар, как наши карточки режут фото, по каким правилам ранжировать.
    Без ПД: название, категория, магазин. `head_frames` < N — склеенная карточка: кадры после
    границы показывают другие цвета той же модели."""
    pct = round(CARD_TOP_FRACTION * 100)
    colours = ""
    if head_frames is not None and 0 < head_frames < n_frames:
        colours = (
            f"Frames 1..{head_frames} show the product in its own colour; frames "
            f"{head_frames + 1}..{n_frames} show the same model in OTHER colours. Rank the "
            "other-colour frames after all own-colour frames, they must never be first.\n"
        )
    text: str = (
        f"You rank photos of one clothing product for a fashion app.\n"
        f"Product title (Russian): «{title}»\n"
        f"Category key: {category_key or 'unknown'}. Store: {store_name}.\n"
        f"There are {n_frames} photos in the store's order. For each you get two images: "
        f"'Frame i' is the full photo, 'Card i' is the top {pct}% of the same photo, which is "
        "all a user sees on the app card (the card is cropped from the top; the feed card shows "
        "a little more). The app never crops or zooms otherwise, it only chooses which photo goes "
        "first.\n\n"
        "Task 1, order: list all frame indices, best first, judging by the CARD images. The best "
        "frame is the one whose card image shows the garment named in the title most completely, "
        "largest and centred. Rank by: (a) the named garment fully inside the card image and "
        "large; (b) a front view on a model or a clean packshot over back and side views; "
        "(c) detail close-ups, fabric shots and label/composition tags last; (d) frames that do "
        "not show the named garment, or show a different product, last of all. A different "
        "colour of the same garment is fine. If the store's frame 1 is already the best, keep "
        "it first.\n"
        + colours
        + "IMPORTANT: judge Task 1 ONLY by the Card images. Look at each Card image alone and ask: "
        "can a shopper see what the named garment looks like in THIS image? If the garment is "
        "mostly cut off by the bottom edge of the card image, that frame ranks low and gets "
        "item_fit 0 or 1, no matter how good the full photo is. A cropped shot where the garment "
        "fills the card image beats a full-length shot where the garment is cut off.\n\n"
        "Task 2, per-frame flags for every frame, as described in the tool schema; judge "
        "item_fit by the card image, tryon_fit and packshot_fit by the full photo.\n\n"
        "Answer only by calling the tool."
    )
    return text


def _jpeg_b64(img: Image.Image) -> str:
    out = io.BytesIO()
    img.save(out, format="JPEG", quality=80, optimize=True)
    return base64.b64encode(out.getvalue()).decode("ascii")


def prepare_image(raw: bytes, width: int) -> tuple[str, str, tuple[int, int]] | None:
    """Ужать кадр до `width` по ширине → (base64 JPEG полного кадра, base64 JPEG вида на
    карточке — верхние `CARD_TOP_FRACTION`, размер полного кадра в px как он ушёл модели).
    Размер нужен рамке: модель отдаёт её в пикселях ЭТОГО кадра (23.09). None — не картинка."""
    try:
        with Image.open(io.BytesIO(raw)) as img:
            img.load()
            # Тот же поворот, что у `images.process_image`: рамка (`box`) считается по кадру,
            # который видит модель, и применяется к кадру после того же поворота.
            rgb = (ImageOps.exif_transpose(img) or img).convert("RGB")
    except Exception:  # noqa: BLE001 — любая битая картинка: кадр просто выпадает
        return None
    if rgb.width > width:
        height = max(round(rgb.height * width / rgb.width), 1)
        rgb = rgb.resize((width, height), Image.Resampling.LANCZOS)
    card = rgb.crop((0, 0, rgb.width, max(round(rgb.height * CARD_TOP_FRACTION), 1)))
    return _jpeg_b64(rgb), _jpeg_b64(card), (rgb.width, rgb.height)


def build_request(
    *,
    custom_id: str,
    model: str,
    title: str,
    category_key: str | None,
    store_name: str,
    images: list[tuple[str, str]],
    head_frames: int | None = None,
) -> dict[str, Any]:
    """Один элемент `requests` партии: промпт, на каждый кадр полное фото (Frame i) и вид на
    карточке (Card i), forced tool. `images` — пары (полный кадр, вид на карточке) в base64."""
    content: list[dict[str, Any]] = [
        {
            "type": "text",
            "text": build_prompt(title, category_key, store_name, len(images), head_frames),
        }
    ]
    for i, (full, card) in enumerate(images, start=1):
        for label, b64 in ((f"Frame {i}", full), (f"Card {i}", card)):
            content.append({"type": "text", "text": label})
            content.append(
                {
                    "type": "image",
                    "source": {"type": "base64", "media_type": "image/jpeg", "data": b64},
                }
            )
    return {
        "custom_id": custom_id,
        "params": {
            "model": model,
            "max_tokens": MAX_TOKENS,
            "tools": [FRAME_TOOL],
            "tool_choice": {"type": "tool", "name": FRAME_TOOL["name"]},
            "messages": [{"role": "user", "content": content}],
        },
    }


def custom_id_for(product_id: int) -> str:
    return f"p{product_id}"


# ── Рамка вещи: отдельный одиночный запрос по кадру для шкафа (владелец 23.09) ───────────────
#
# Почему не в общем разборе: с восемью кадрами и «видами на карточке» в одном запросе рамка
# плывёт — у 5 из 30 позиций низ обрезался около границы вида на карточке (55 %), и усиление
# инструкции не помогло. На ОДНОМ кадре без второй картинки та же модель отдаёт рамку точно
# (проверено на пяти кадрах 23.09). Отсюда второй вид запроса в той же партии: по одной позиции
# один кадр — тот, что уедет в шкаф (`wardrobe_frame`), — и одна рамка. Кроп один на товар: он же
# идёт в пэкшот и в примерку. Позиции с одним кадром в перестановку не идут (нечего
# переставлять), а рамку получают: у The Cultt весь каталог по одному кадру.
#
# Координаты просим В ПИКСЕЛЯХ кадра, как он ушёл (размер — в промпте): проценты модель считает
# плохо (первый прогон 23.09: рамки на треть кадра мимо), пиксели своего изображения — точно.
# В базу ложатся проценты (`_px_to_pct`): они не зависят от размера кадра в запросе и превью.

BOX_TOOL: dict[str, Any] = {
    "name": "garment_box",
    "description": "Tight bounding box of the named garment in the photo. Call exactly once.",
    "input_schema": {
        "type": "object",
        "properties": {
            "box": {
                "type": ["array", "null"],
                "items": {"type": "integer", "minimum": 0},
                "minItems": 4,
                "maxItems": 4,
                "description": (
                    "[left, top, right, bottom] in PIXELS of the image as given, origin at the "
                    "top-left corner. null when the named garment is not visible."
                ),
            },
            "note": {
                "type": "string",
                "description": "One short sentence: what is inside the box.",
            },
        },
        "required": ["box", "note"],
    },
}
#: Оценка токенов одного рамочного запроса без картинки (промпт + ответ).
_EST_BOX_PROMPT_TOKENS = 220
_EST_BOX_OUT_TOKENS = 60


def custom_id_for_box(product_id: int) -> str:
    return f"b{product_id}"


def build_box_prompt(title: str, category_key: str | None, size: tuple[int, int]) -> str:
    return (
        f"Photo of one clothing product. Product title (Russian): «{title}». "
        f"Category key: {category_key or 'unknown'}.\n"
        f"The image is {size[0]} pixels wide and {size[1]} pixels high. "
        "Give the tight bounding box of the NAMED garment only, in pixel coordinates of this "
        "image: [left, top, right, bottom], origin at the top-left corner. The box is used to cut "
        "the garment out of the photo for a wardrobe packshot and for virtual try-on, so it must "
        "hold the garment and nothing else: exclude the model's head, bare legs, shoes and any "
        "other garment as far as the garment's own outline allows, but keep every part of the "
        "named garment inside (sleeves, hem, straps), even where a hand or a bag overlaps it. "
        "Think about where the garment's topmost and bottommost points are before answering. "
        "When in doubt, make the box a little larger, not smaller. null if the named garment is "
        "not visible. Answer only by calling the tool."
    )


def build_box_request(
    *,
    custom_id: str,
    model: str,
    title: str,
    category_key: str | None,
    image_b64: str,
    size: tuple[int, int],
) -> dict[str, Any]:
    """Один рамочный элемент `requests`: промпт с размером кадра, один кадр, forced tool."""
    return {
        "custom_id": custom_id,
        "params": {
            "model": model,
            "max_tokens": 200,
            "tools": [BOX_TOOL],
            "tool_choice": {"type": "tool", "name": BOX_TOOL["name"]},
            "messages": [
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": build_box_prompt(title, category_key, size)},
                        {
                            "type": "image",
                            "source": {
                                "type": "base64",
                                "media_type": "image/jpeg",
                                "data": image_b64,
                            },
                        },
                    ],
                }
            ],
        },
    }


def parse_box_result(payload: dict[str, Any], size: tuple[int, int]) -> Box | None:
    """Ответ рамочного тула → рамка в процентах кадра; None — вещи не видно или мусор."""
    return parse_box(_px_to_pct(payload.get("box"), size))


def box_state(prod: ShopProduct) -> dict[str, Any] | None:
    """Рамка позиции (верхний уровень `frame_analysis.box`): {src, box | error, attempts, …}."""
    fa = getattr(prod, "frame_analysis", None)
    state = fa.get("box") if isinstance(fa, dict) else None
    return state if isinstance(state, dict) else None


def box_is_current(prod: ShopProduct, settings: Settings) -> bool:
    """Рамку НЕ надо запрашивать: она есть для кадра, который сейчас уедет в шкаф, либо на этом
    кадре исчерпаны попытки. Сменился кадр для шкафа (перестановка, новые фото) — рамка стала
    чужой, запрашиваем заново."""
    state = box_state(prod)
    if state is None:
        return False
    frame = wardrobe_frame(prod, settings)
    if frame is None or state.get("src") != frame.src:
        return False
    if parse_box(state.get("box")) is not None:
        return True
    attempts = state.get("attempts")
    return isinstance(attempts, int) and attempts >= settings.shop_frames_max_attempts


def box_record(
    prod: ShopProduct,
    *,
    src: str,
    box: Box,
    model: str,
    batch_id: str,
    usage: dict[str, Any] | None,
) -> dict[str, Any]:
    """`frame_analysis` с новой рамкой; перестановка и флаги остаются как были."""
    fa = dict(prod.frame_analysis) if isinstance(prod.frame_analysis, dict) else {}
    fa.setdefault("v", ANALYSIS_VERSION)
    fa["box"] = {
        "src": src,
        "box": [round(float(x), 1) for x in box],
        "model": model,
        "batch_id": batch_id,
        "at": datetime.now(UTC).isoformat(timespec="seconds"),
        "usage": {
            "in": int((usage or {}).get("input_tokens") or 0),
            "out": int((usage or {}).get("output_tokens") or 0),
        },
    }
    return fa


def box_failure_record(prod: ShopProduct, *, src: str, error: str) -> dict[str, Any]:
    """Неудача рамки на этом кадре: попытки копятся, пока кадр для шкафа тот же."""
    fa = dict(prod.frame_analysis) if isinstance(prod.frame_analysis, dict) else {}
    fa.setdefault("v", ANALYSIS_VERSION)
    prev = box_state(prod) or {}
    attempts = int(prev.get("attempts") or 0) if prev.get("src") == src else 0
    fa["box"] = {
        "src": src,
        "error": error[:120],
        "attempts": attempts + 1,
        "at": datetime.now(UTC).isoformat(timespec="seconds"),
    }
    return fa


def _without_disabled(q: Any, settings: Settings) -> Any:
    """Отсечь коннекторы, выключенные окружением (license 25.09 п. 3): у такого магазина строка
    может остаться `enabled`, если снятия после выключения ещё не было."""
    skip = excluded_store_keys(settings)
    if skip:
        q = q.where(func.lower(ShopStore.connector_key).not_in(skip))
    return q


async def pick_box_candidates(
    session: AsyncSession,
    settings: Settings,
    limit: int,
    *,
    product_ids: Sequence[int] | None = None,
) -> list[tuple[ShopProduct, ShopStore]]:
    """Позиции, которым нужна рамка: активные, из разрешённых магазинов, кадр для шкафа известен
    (один кадр — он и есть; несколько — есть актуальная перестановка, иначе выбор кадра ещё
    сменится), и рамки для этого кадра нет. `product_ids` — явный список (пилот, повтор):
    allowlist не действует, «рамка уже есть» тоже (повтор и есть намерение)."""
    if limit <= 0:
        return []
    allow = settings.shop_frames_store_keys
    q = (
        select(ShopProduct, ShopStore)
        .join(ShopStore, ShopStore.id == ShopProduct.store_id)
        .where(
            ShopProduct.status == ShopProductStatus.ACTIVE,
            ShopStore.enabled.is_(True),
            ShopStore.ai_processing_disabled.is_(False),
            func.jsonb_array_length(ShopProduct.pictures) >= 1,
        )
        .order_by(ShopProduct.id)
    )
    q = _without_disabled(q, settings)
    if product_ids is not None:
        q = q.where(ShopProduct.id.in_(list(product_ids)))
    elif allow:
        q = q.where(ShopStore.connector_key.in_(sorted(allow)))
    out: list[tuple[ShopProduct, ShopStore]] = []
    async for prod, store in await session.stream(q):
        srcs = picture_srcs(prod.pictures)
        if not srcs:
            continue
        ranked = analysis_order(prod, settings) is not None or analysis_is_current(prod, settings)
        if len(srcs) > 1 and not ranked:
            continue  # кадр для шкафа выберется после перестановки — рамку потом
        if product_ids is None and box_is_current(prod, settings):
            continue
        out.append((prod, store))
        if len(out) >= limit:
            break
    return out


# ── Атрибуты товара: третий вид запроса a{pid} (план ленты 25.09, Ф3) ────────────────────────
#
# Цвет, принт, силуэт, стиль, тепло и пол детской вещи — те же оси, что у нейромодерации Даром
# (`moderation.attr_props_anthropic`, один словарь на три ленты), плюс отдельная уверенность в
# цвете. Один кадр своего цвета (`attr_frame`), название и ключ категории: на модельном кадре
# (свитер + джинсы) без названия непонятно, какая вещь главная. Название — данные партнёра, не
# пользователя, поэтому изоляция B-53 (фото без текста) здесь не нужна.
#
# Почему не в рамочном туле: рамка плывёт от лишнего контекста (см. шапку рамки выше), а она
# режет кадр для шкафа, пэкшота и примерки. BOX_TOOL и его запрос не меняются.
#
# Состав запроса заперт (license 25.09 п. 1): название, ключ категории, один кадр в base64
# нашего JPEG (Pillow, без EXIF). Ни ссылок (ни кадра, ни партнёрской), ни магазина, ни
# чего-либо о пользователях; единственный идентификатор — `custom_id`. Схема тула — только
# enum'ы и числа, свободного текста нет, полей о человеке на фото нет (п. 2).
#
# Статичная часть (инструкция + тул) — в system/tools с `cache_control`: префикс общий у всех
# запросов партии, и кэш промпта (best-effort в Batch) снимает часть входа.

#: Версия запроса атрибутов. Отдельно от `ANALYSIS_VERSION`: перестановка и атрибуты живут
#: разной жизнью, и новая версия одних не должна перепрогонять другие. Поднять — позиции со
#: старой версией станут кандидатами заново (кэш старой версии тоже не читается).
ATTRS_VERSION = 1
WARMTHS: tuple[str, ...] = ("LIGHT", "MID", "WARM")
KIDS_GENDERS: tuple[str, ...] = shop_features.KIDS_GENDERS
_ATTR_MAX_TOKENS = 400
#: Оценка токенов одного атрибутного запроса без картинки (system + тул + название) и ответа —
#: по usage пилота 25.09 (98 позиций, `scripts/shop_frames_pilot.py --attrs`): статичный префикс
#: ≈ 2 470 токенов (из кэша промпта у 97 из 98), некэшируемая часть с кадром 512 px ≈ 705, ответ
#: ≈ 333. Оценка — ВЕРХНЯЯ, без кэша (им бюджет режет партию): ≈ $0,005 за позицию; факт пилота
#: с кэшем — $0,0027.
_EST_ATTR_PROMPT_TOKENS = 2_700
_EST_ATTR_OUT_TOKENS = 340
_URL_RE = re.compile(r"(?i)\b(?:https?://|www\.)\S+")


def _attr_tool() -> dict[str, Any]:
    props: dict[str, Any] = {}
    for name, spec in attr_props_anthropic().items():
        props[name] = spec
        if name == "color_secondary":
            props["color_confidence"] = {
                "type": ["number", "null"],
                "minimum": 0,
                "maximum": 1,
                "description": "Confidence in color_primary alone, 0..1.",
            }
    props["warmth"] = {"type": ["string", "null"], "enum": [*WARMTHS, None]}
    props["kids_gender"] = {
        "type": ["string", "null"],
        "enum": [*KIDS_GENDERS, None],
        "description": (
            "Only for children's products (category key starts with KIDS): who the ITEM itself "
            "is made for, judged by its cut, colour and title. UNCLEAR when only the child "
            "model in the photo suggests a gender. null for adult products."
        ),
    }
    return {
        "name": "report_product_attributes",
        "description": "Visual attributes of the named product only. Call exactly once.",
        "input_schema": {"type": "object", "properties": props, "required": list(props)},
    }


ATTR_TOOL: dict[str, Any] = _attr_tool()

_ATTR_SYSTEM = (
    "Ты размечаешь карточки товаров магазинов одежды для ленты рекомендаций. На фото — товар "
    "магазина, часто на модели вместе с другими вещами образа. В сообщении — название товара "
    "и ключ категории: ГЛАВНАЯ ВЕЩЬ — та, что названа, и описываешь только её. Другие вещи на "
    "модели, фон и саму модель не описывай. Внешность человека на фото (возраст, телосложение, "
    "лицо, волосы, кожа) не оценивай ни в одном поле.\n"
    + _ATTR_PROMPT
    + "color_confidence (0..1) — уверенность именно в color_primary: ниже, если свет искажает "
    "цвет, названная вещь мелкая на кадре или видна частично.\n"
    "warmth — в какую погоду носят названную вещь: LIGHT — для тёплой погоды (майка, шорты, "
    "сарафан, босоножки, ветровка), MID — межсезонье и помещение (рубашка, джинсы, платье миди, "
    "кроссовки, тренч), WARM — холод (свитер, пуховик, пальто, сапоги, шапка). Не разместить — "
    "null.\n"
    "kids_gender — только у детских товаров (ключ категории начинается с KIDS): на кого "
    "рассчитана САМА ВЕЩЬ по крою, цвету и названию. GIRL — девичья, BOY — мальчиковая, "
    "UNISEX — подходит обоим, UNCLEAR — если на пол указывает только ребёнок-модель на фото или "
    "понять нельзя. У взрослых товаров — null.\n"
    "Отвечай только через инструмент."
)


def custom_id_for_attrs(product_id: int) -> str:
    return f"a{product_id}"


def attr_user_text(title: str, category_key: str | None) -> str:
    """Переменная часть запроса. Ссылки из названия вырезаются: партнёрский текст, и ничего,
    похожего на адрес, наружу не уходит (license 25.09 п. 1)."""
    clean = _URL_RE.sub("", title).strip()[:300]
    return f"Товар: «{clean}». Ключ категории: {category_key or 'unknown'}."


def build_attr_request(
    *,
    custom_id: str,
    model: str,
    title: str,
    category_key: str | None,
    image_b64: str,
) -> dict[str, Any]:
    """Один атрибутный элемент `requests`: статичный system с кэшем, кадр, название с
    категорией, forced tool."""
    return {
        "custom_id": custom_id,
        "params": {
            "model": model,
            "max_tokens": _ATTR_MAX_TOKENS,
            "system": [
                {
                    "type": "text",
                    "text": _ATTR_SYSTEM,
                    "cache_control": {"type": "ephemeral"},
                }
            ],
            "tools": [ATTR_TOOL],
            "tool_choice": {"type": "tool", "name": ATTR_TOOL["name"]},
            "messages": [
                {
                    "role": "user",
                    "content": [
                        {
                            "type": "image",
                            "source": {
                                "type": "base64",
                                "media_type": "image/jpeg",
                                "data": image_b64,
                            },
                        },
                        {"type": "text", "text": attr_user_text(title, category_key)},
                    ],
                }
            ],
        },
    }


def parse_attr_result(payload: dict[str, Any], category_key: str | None) -> dict[str, Any] | None:
    """Ответ тула → провалидированный словарь (все оси, None по непрочитанной). Оси независимы,
    как у модерации (`parse_visual_attrs`). None — пустой ответ (ни одной оси): считается
    попыткой, позиция остаётся на фиде. Пол вещи у не-детской категории выбрасывается."""
    visual = parse_visual_attrs(payload)
    warmth = payload.get("warmth")
    warmth = warmth if isinstance(warmth, str) and warmth in WARMTHS else None
    gender = payload.get("kids_gender")
    is_kids = bool(category_key) and str(category_key).startswith("KIDS_")
    gender = gender if is_kids and isinstance(gender, str) and gender in KIDS_GENDERS else None
    if not visual and warmth is None and gender is None:
        return None
    out: dict[str, Any] = {name: visual.get(name) for name in shop_features.SONNET_SCALARS}
    out["style_tags"] = list(visual.get("style_tags") or [])
    out["attrs_confidence"] = visual.get("attrs_confidence")
    color_conf = _clamp01(_as_float(payload.get("color_confidence")))
    out["color_confidence"] = color_conf if out["color_primary"] else None
    out["warmth"] = warmth
    out["kids_gender"] = gender
    return out


def attr_cache_key(raw: bytes, category_key: str | None) -> str:
    """Ключ кэша: хэш байтов кадра + категория (одно фото образа бывает у свитера и у джинсов)."""
    return f"{hashlib.sha256(raw).hexdigest()[:40]}:{category_key or '-'}"


def attr_frame(prod: ShopProduct, settings: Settings | None = None) -> Any | None:
    """Кадр для атрибутов: первый в порядке показа кадр СВОЕГО цвета (у склеек Ostin за ним идут
    другие цвета модели, `attrs.head_frames`), иначе обложка. Порядок показа — от перестановки,
    если она есть: первым стоит кадр, где названная вещь видна лучше всего."""
    shown = ordered_pictures(prod, settings)
    head = _head_frames_of(prod)
    own = {picture_src(e) for e in list(prod.pictures or [])[:head]} if head else None
    for entry in shown:
        src = picture_src(entry)
        if src is not None and (own is None or src in own):
            return entry
    return shown[0] if shown else None


def estimate_attr_usd(settings: Settings, *, positions: int = 1) -> float:
    w = settings.shop_frames_image_width
    per_image = w * round(w * 1.5) // 750
    return batch_usd(
        settings,
        positions * (per_image + _EST_ATTR_PROMPT_TOKENS),
        positions * _EST_ATTR_OUT_TOKENS,
    )


#: Подпись набора кадров в SQL — та же, что `srcs_signature` (sha256 отсортированных `src`
#: через перевод строки, первые 16 hex). COLLATE "C" = порядок кодовых точек, как `sorted` в
#: Python; элемент `pictures` бывает строкой и словарём — `src` из обоих.
_SIG_SQL = """(
    SELECT substr(encode(sha256(convert_to(
               string_agg(x.src, E'\\n' ORDER BY x.src COLLATE "C"), 'UTF8')), 'hex'), 1, 16)
      FROM (SELECT CASE WHEN jsonb_typeof(e.value) = 'string' THEN e.value #>> '{}'
                        ELSE e.value ->> 'src' END AS src
              FROM jsonb_array_elements(p.pictures) AS e(value)) x
)"""


def excluded_store_keys(settings: Settings) -> list[str]:
    """Коннекторы, чьи фото нейронке не отправляются: выключенные окружением (D-0.34) — строка
    магазина может остаться `enabled`, если после выключения не было снятия (license 25.09 п. 3)."""
    return sorted(settings.shop_disabled_connector_keys)


async def pick_attr_candidates(
    session: AsyncSession,
    settings: Settings,
    limit: int,
    *,
    product_ids: Sequence[int] | None = None,
) -> list[ShopProduct]:
    """Позиции, которым нужны атрибуты: активные, магазин включён, не выключен окружением, не
    снесён (`ai_processing_disabled`), атрибуты у магазина не выключены, и нет актуального ответа
    Sonnet (строки нет, она на фиде, версия ниже `ATTRS_VERSION` или набор кадров другой), и не
    исчерпаны попытки на этот набор. Без allowlist перестановки и без ожидания перестановки.
    Порядок: `SHOP_ATTRS_STORE_PRIORITY`, внутри — свежие первыми (новинки под буст свежести).
    Отбор целиком в SQL, включая подпись набора кадров.

    `product_ids` — явный список (пилот, повтор): «ответ уже есть» и попытки не действуют."""
    if limit <= 0:
        return []
    skip = sorted(set(excluded_store_keys(settings)) | settings.shop_attrs_disabled_store_keys)
    explicit = product_ids is not None
    # В строку подставляются только константы модуля; значения — связанными параметрами.
    sql = f"""
        SELECT c.id FROM (
            SELECT p.id, p.first_seen_at, lower(s.connector_key) AS store_key,
                   f.source, f.version, f.sig AS fsig, f.attempts, f.attempt_sig,
                   {_SIG_SQL} AS sig
              FROM shop_products p
              JOIN shop_stores s ON s.id = p.store_id
              LEFT JOIN shop_product_features f ON f.product_id = p.id
             WHERE p.status = 'ACTIVE'
               AND s.enabled
               AND NOT s.ai_processing_disabled
               AND jsonb_array_length(p.pictures) >= 1
               AND NOT (lower(s.connector_key) = ANY(:skip))
               AND (NOT :explicit OR p.id = ANY(:ids))
        ) c
        WHERE c.sig IS NOT NULL
          AND (:explicit OR NOT coalesce(c.source = 'sonnet' AND c.version >= :version
                                          AND c.fsig = c.sig, false))
          AND (:explicit OR NOT coalesce(c.attempt_sig = c.sig
                                          AND c.attempts >= :max_attempts, false))
        ORDER BY array_position(:prio, c.store_key) NULLS LAST, c.first_seen_at DESC, c.id
        LIMIT :limit
    """  # noqa: S608
    params: dict[str, Any] = {
        "skip": skip,
        "explicit": explicit,
        "version": ATTRS_VERSION,
        "max_attempts": settings.shop_frames_max_attempts,
        "prio": list(settings.shop_attrs_store_order),
        "limit": limit,
    }
    params["ids"] = [int(x) for x in product_ids or []]
    binds: list[BindParameter[Any]] = [
        bindparam("skip", type_=ARRAY(String)),
        bindparam("prio", type_=ARRAY(String)),
        bindparam("ids", type_=ARRAY(BigInteger)),
    ]
    ids = list((await session.execute(text(sql).bindparams(*binds), params)).scalars())
    if not ids:
        return []
    rows = await session.scalars(select(ShopProduct).where(ShopProduct.id.in_(ids)))
    by_id = {p.id: p for p in rows}
    return [by_id[i] for i in ids if i in by_id]


def estimate_box_position_usd(settings: Settings) -> float:
    return estimate_box_batch_usd(settings, positions=1)


def estimate_box_batch_usd(settings: Settings, *, positions: int) -> float:
    w = settings.shop_frames_image_width
    per_image = w * round(w * 1.5) // 750
    return batch_usd(
        settings,
        positions * (per_image + _EST_BOX_PROMPT_TOKENS),
        positions * _EST_BOX_OUT_TOKENS,
    )


def _batch_prices(settings: Settings) -> tuple[float, float]:
    """$/MTok (вход, выход) для `shop_frames_model` через Batch API: половина обычной цены.
    Haiku — «текстовые» ставки настроек стоимости, остальное — ставки модерации (Sonnet)."""
    if "haiku" in settings.shop_frames_model.lower():
        return settings.cost_neuro_text_in_usd_mtok / 2, settings.cost_neuro_text_out_usd_mtok / 2
    return settings.cost_neuro_in_usd_mtok / 2, settings.cost_neuro_out_usd_mtok / 2


def batch_usd(settings: Settings, tokens_in: int, tokens_out: int) -> float:
    price_in, price_out = _batch_prices(settings)
    return (tokens_in * price_in + tokens_out * price_out) / 1e6


# ── Ответ ──────────────────────────────────────────────────────────────────────────────────────


def extract_tool_input(message: dict[str, Any]) -> dict[str, Any] | None:
    for block in message.get("content") or []:
        if isinstance(block, dict) and block.get("type") == "tool_use":
            payload = block.get("input")
            if isinstance(payload, dict):
                return payload
    return None


def parse_result(payload: dict[str, Any], n_frames: int) -> dict[str, Any] | None:
    """Проверить ответ тула: `order` — перестановка 1..N, уверенность в [0, 1], флаги по кадрам.
    None — кривой ответ (считается попыткой). Флаги терпимые: кадр без записи получает None."""
    order = payload.get("order")
    if not isinstance(order, list) or len(order) != n_frames:
        return None
    try:
        idx = [int(x) for x in order]
    except (TypeError, ValueError):
        return None
    if sorted(idx) != list(range(1, n_frames + 1)):
        return None
    confidence = payload.get("confidence")
    if not isinstance(confidence, int | float) or not 0 <= confidence <= 1:
        return None
    frames: dict[int, dict[str, Any]] = {}
    for raw in payload.get("frames") or []:
        if not isinstance(raw, dict):
            continue
        try:
            i = int(raw.get("index") or 0)
        except (TypeError, ValueError):
            continue
        if not 1 <= i <= n_frames or i in frames:
            continue
        frames[i] = {
            "view": raw.get("view") if raw.get("view") in VIEWS else "other",
            "item_visible": (
                raw.get("item_visible") if raw.get("item_visible") in VISIBILITY else None
            ),
            "item_fit": _score(raw.get("item_fit")),
            "tryon_fit": _score(raw.get("tryon_fit")),
            "packshot_fit": _score(raw.get("packshot_fit")),
            "other_items": bool(raw.get("other_items")),
        }
    return {"order": idx, "confidence": float(confidence), "frames": frames}


def _px_to_pct(v: Any, size: tuple[int, int]) -> list[float] | None:
    """Пиксели кадра `size` → проценты (одна десятая); мусор пропускаем дальше в `parse_box`,
    он же и отвергнет. Пиксель за краем кадра прижимается к краю: модель иногда отдаёт
    `right = width + 1`, и терять из-за этого рамку целиком не стоит."""
    if not isinstance(v, list | tuple) or len(v) != 4:
        return None
    w, h = size
    if w <= 0 or h <= 0:
        return None
    try:
        left, top, right, bottom = (float(x) for x in v)
    except (TypeError, ValueError):
        return None
    return [
        round(100 * _clamp(left, w) / w, 1),
        round(100 * _clamp(top, h) / h, 1),
        round(100 * _clamp(right, w) / w, 1),
        round(100 * _clamp(bottom, h) / h, 1),
    ]


def _clamp(x: float, upper: int) -> float:
    return min(max(x, 0.0), float(upper))


def partition_by_head(order: list[int], head_frames: int | None) -> list[int]:
    """Кадры представителя (индексы 1..head) в порядке нейронки, затем остальные в её же
    порядке. `head_frames` None или ≥ N — всё своё, порядок как есть."""
    if head_frames is None or head_frames <= 0:
        return list(order)
    own = [i for i in order if i <= head_frames]
    others = [i for i in order if i > head_frames]
    return own + others


def _score(v: Any) -> int | None:
    try:
        n = int(v)
    except (TypeError, ValueError):
        return None
    return n if 0 <= n <= 3 else None


#: Рамка вещи на кадре: [left, top, right, bottom] в процентах ширины и высоты ПОЛНОГО кадра
#: (после EXIF-поворота — `prepare_image` и `images.process_image` поворачивают одинаково).
#: Хранится в процентах (с десятыми), хотя модель отдаёт пиксели своего кадра: проценты не
#: зависят от того, какой размер кадра ушёл в запрос и какой лежит в превью.
Box = tuple[float, float, float, float]
#: Меньше этого (в процентах стороны) рамка — шум модели, не вещь: не храним и не кропим.
BOX_MIN_SIDE = 3


def parse_box(v: Any) -> Box | None:
    """`box` в процентах: четыре числа 0..100, left < right, top < bottom, стороны не уже
    `BOX_MIN_SIDE`. Всё остальное (null, мусор, вырожденная рамка) — «рамки нет»: без неё кадр
    идёт в шкаф целиком, как до 23.09, а неверная рамка стоила бы отрезанного рукава."""
    if not isinstance(v, list | tuple) or len(v) != 4:
        return None
    try:
        left, top, right, bottom = (float(x) for x in v)
    except (TypeError, ValueError):
        return None
    if not (0 <= left < right <= 100 and 0 <= top < bottom <= 100):
        return None
    if right - left < BOX_MIN_SIDE or bottom - top < BOX_MIN_SIDE:
        return None
    return (left, top, right, bottom)


def crop_fraction(box: Box, *, pad: float) -> tuple[float, float, float, float] | None:
    """Рамка → доли кадра для `images.process_image(crop=…)`: отступ `pad` от размера рамки с
    каждой стороны (рамки vision-модели приблизительные, отступ бережёт рукав и подол), край
    кадра не пересекаем. None, когда после отступа рамка накрыла весь кадр: кропить нечего."""
    left, top, right, bottom = box
    dx = (right - left) * pad
    dy = (bottom - top) * pad
    frac = (
        max(0.0, (left - dx) / 100),
        max(0.0, (top - dy) / 100),
        min(1.0, (right + dx) / 100),
        min(1.0, (bottom + dy) / 100),
    )
    if frac == (0.0, 0.0, 1.0, 1.0):
        return None
    return frac


def analysis_record(
    *,
    srcs: list[str],
    parsed: dict[str, Any],
    model: str,
    batch_id: str,
    usage: dict[str, Any] | None,
) -> dict[str, Any]:
    """Что ложится в `shop_products.frame_analysis` при успехе: порядок как список `src`."""
    order = [srcs[i - 1] for i in parsed["order"]]
    frames = {srcs[i - 1]: flags for i, flags in parsed["frames"].items()}
    return {
        "v": ANALYSIS_VERSION,
        "model": model,
        "at": datetime.now(UTC).isoformat(timespec="seconds"),
        "batch_id": batch_id,
        "sig": srcs_signature(srcs),
        "order": order,
        "confidence": parsed["confidence"],
        "frames": frames,
        "usage": {
            "in": int((usage or {}).get("input_tokens") or 0),
            "out": int((usage or {}).get("output_tokens") or 0),
        },
    }


def failure_record(prod: ShopProduct, srcs: list[str], error: str) -> dict[str, Any]:
    """Неудача на этот набор кадров: попытки копятся, пока набор тот же."""
    prev = prod.frame_analysis if isinstance(prod.frame_analysis, dict) else {}
    attempts = 0
    if isinstance(prev.get("srcs"), list) and set(prev["srcs"]) == set(srcs):
        attempts = int(prev.get("attempts") or 0)
    return {
        "v": ANALYSIS_VERSION,
        "at": datetime.now(UTC).isoformat(timespec="seconds"),
        "srcs": srcs,
        "error": error[:120],
        "attempts": attempts + 1,
    }


# ── Anthropic Message Batches ──────────────────────────────────────────────────────────────────


class BatchesClient:
    """Тонкая обёртка над Message Batches API через `foreign_client` (KZ egress на проде).
    `client_factory` подменяется в тестах."""

    def __init__(
        self,
        *,
        endpoint: str,
        api_key: str,
        client_factory: Callable[[], httpx.AsyncClient] | None = None,
    ) -> None:
        self._endpoint = endpoint.rstrip("/")
        self._api_key = api_key
        self._factory = client_factory or (lambda: foreign_client(HTTP_TIMEOUT_SEC))

    def _headers(self) -> dict[str, str]:
        return {
            "x-api-key": self._api_key,
            "anthropic-version": ANTHROPIC_VERSION,
            "content-type": "application/json",
        }

    async def create(self, requests: list[dict[str, Any]]) -> dict[str, Any]:
        async with self._factory() as client:
            resp = await client.post(
                f"{self._endpoint}/v1/messages/batches",
                headers=self._headers(),
                json={"requests": requests},
            )
            resp.raise_for_status()
            data: dict[str, Any] = resp.json()
            return data

    async def status(self, batch_id: str) -> dict[str, Any]:
        async with self._factory() as client:
            resp = await client.get(
                f"{self._endpoint}/v1/messages/batches/{batch_id}", headers=self._headers()
            )
            resp.raise_for_status()
            data: dict[str, Any] = resp.json()
            return data

    async def delete(self, batch_id: str) -> None:
        """Удалить собранную партию у Anthropic (license 25.09 п. 5): иначе входы и результаты
        хранятся там до 29 дней."""
        async with self._factory() as client:
            resp = await client.delete(
                f"{self._endpoint}/v1/messages/batches/{batch_id}", headers=self._headers()
            )
            resp.raise_for_status()

    async def results(self, results_url: str) -> list[dict[str, Any]]:
        """JSONL результатов → список строк. Партии у нас до 2 000 позиций — в память влезает."""
        async with self._factory() as client:
            resp = await client.get(results_url, headers=self._headers())
            resp.raise_for_status()
            text = resp.text
        out: list[dict[str, Any]] = []
        for line in text.splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                row = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(row, dict):
                out.append(row)
        return out


def make_client(settings: Settings) -> BatchesClient:
    return BatchesClient(endpoint=settings.shop_frames_endpoint, api_key=settings.neuro_api_key)


# ── бюджет (владелец 23.09: «сколько в сутки готов тратить») ──────────────────────────────────


def _per_frame_tokens(settings: Settings) -> int:
    """Входные токены на кадр: полное изображение и «вид на карточке» (верхние 55 %), обе
    картинки шириной `shop_frames_image_width` — оценка Anthropic (w·h/750)."""
    w = settings.shop_frames_image_width
    return w * round(w * 1.5) // 750 + w * round(w * 1.5 * CARD_TOP_FRACTION) // 750


def estimate_batch_usd(settings: Settings, *, positions: int, frames: int) -> float:
    return batch_usd(
        settings,
        frames * _per_frame_tokens(settings) + positions * _EST_PROMPT_TOKENS,
        positions * _EST_OUT_TOKENS,
    )


def estimate_position_usd(settings: Settings) -> float:
    """Верхняя оценка одной позиции — с максимумом кадров (`shop_frames_max_frames`): по ней
    режется размер партии под остаток бюджета, поэтому фактическая партия всегда дешевле."""
    return estimate_batch_usd(settings, positions=1, frames=settings.shop_frames_max_frames)


def _day_start() -> datetime:
    """Начало московских суток — в UTC, для сравнения с `created_at`."""
    now_msk = datetime.now(MSK)
    return now_msk.replace(hour=0, minute=0, second=0, microsecond=0).astimezone(UTC)


async def spent_today_usd(session: AsyncSession, settings: Settings) -> float:
    """Сколько уже стоили партии, отправленные с начала московских суток: завершённые — по
    реальным токенам, в полёте — по оценке при отправке (`usage.est_usd`). Партия считается по
    дню ОТПРАВКИ: платим за неё именно тогда, когда отправили."""
    rows = await session.scalars(
        select(ShopFrameBatch).where(ShopFrameBatch.created_at >= _day_start())
    )
    total = 0.0
    for b in rows:
        usage = b.usage or {}
        if b.status == "ended" and ("in" in usage or "out" in usage):
            total += batch_usd(settings, int(usage.get("in") or 0), int(usage.get("out") or 0))
            # Кэш промпта (атрибуты, 25.09): чтение — 0,1 ставки входа, запись — 1,25. В
            # `input_tokens` Anthropic их не включает, без поправки факт занижался бы.
            total += batch_usd(
                settings,
                round(
                    0.1 * int(usage.get("cache_read") or 0)
                    + 1.25 * int(usage.get("cache_write") or 0)
                ),
                0,
            )
        else:
            total += float(usage.get("est_usd") or 0.0)
    return total


async def daily_budget_usd(session: AsyncSession) -> float | None:
    """Бюджет из CRM в долларах; None — не задан."""
    cents = await money_tables.get_frames_budget_cents(session)
    return None if cents is None else cents / 100


async def is_active(session: AsyncSession, settings: Settings) -> bool:
    """Гонять ли прогон кадров вообще. Бюджет из CRM главнее env-флага: задан и больше нуля —
    работаем даже при выключенном `SHOP_FRAMES_ENABLED` (владелец включает из админки, не
    деплоем); ровно ноль — остановлено; не задан — как раньше, по env-флагу и потолку позиций."""
    budget = await daily_budget_usd(session)
    if budget is None:
        return settings.shop_frames_enabled
    return budget > 0


@dataclass(frozen=True)
class FramesStatus:
    """Срез для CRM: бюджет, расход за московские сутки, что в полёте."""

    budget_usd: float | None
    spent_today_usd: float
    in_flight_positions: int
    active: bool
    env_enabled: bool
    position_usd: float
    model: str


async def frames_status(session: AsyncSession, settings: Settings) -> FramesStatus:
    in_flight = await _in_flight(session)
    return FramesStatus(
        budget_usd=await daily_budget_usd(session),
        spent_today_usd=await spent_today_usd(session, settings),
        in_flight_positions=sum(len(b.items or {}) for b in in_flight),
        active=await is_active(session, settings),
        env_enabled=settings.shop_frames_enabled,
        position_usd=estimate_position_usd(settings),
        model=settings.shop_frames_model,
    )


# ── submit ─────────────────────────────────────────────────────────────────────────────────────


async def _in_flight(session: AsyncSession) -> list[ShopFrameBatch]:
    rows = await session.scalars(
        select(ShopFrameBatch).where(ShopFrameBatch.status == "in_progress")
    )
    return list(rows)


async def _submitted_today(session: AsyncSession) -> int:
    rows = await session.scalars(
        select(ShopFrameBatch.items).where(ShopFrameBatch.created_at >= _day_start())
    )
    return sum(len(items or {}) for items in rows)


async def pick_candidates(
    session: AsyncSession,
    settings: Settings,
    limit: int,
    *,
    product_ids: Sequence[int] | None = None,
) -> list[tuple[ShopProduct, ShopStore]]:
    """Позиции для партии: активные, из разрешённых магазинов, с двумя и более кадрами, без
    актуального результата и не в партии в полёте. Порядок — по id: пилот идёт по каталогу
    ровно, а не по случайной выборке.

    `product_ids` — явный список (пилот на выборке, повтор из CRM): те же фильтры по статусу и
    магазину, но allowlist и «результат уже есть» не применяются — явный список и есть намерение
    прогнать именно их, в том числе заново."""
    if limit <= 0:
        return []
    allow = settings.shop_frames_store_keys
    q = (
        select(ShopProduct, ShopStore)
        .join(ShopStore, ShopStore.id == ShopProduct.store_id)
        .where(
            ShopProduct.status == ShopProductStatus.ACTIVE,
            ShopStore.enabled.is_(True),
            ShopStore.ai_processing_disabled.is_(False),
            func.jsonb_array_length(ShopProduct.pictures) >= 2,
        )
        .order_by(ShopProduct.id)
    )
    q = _without_disabled(q, settings)
    if product_ids is not None:
        q = q.where(ShopProduct.id.in_(list(product_ids)))
    elif allow:
        q = q.where(ShopStore.connector_key.in_(sorted(allow)))
    out: list[tuple[ShopProduct, ShopStore]] = []
    # Кандидатов фильтруем в Python: применимость результата зависит от набора `src`, который
    # в jsonb лежит в двух видах (строка / словарь) — в SQL это сравнение не выразить дёшево.
    async for prod, store in await session.stream(q):
        if product_ids is None and analysis_is_current(prod, settings):
            continue
        out.append((prod, store))
        if len(out) >= limit:
            break
    return out


def _head_frames_of(prod: ShopProduct) -> int | None:
    """Граница цветов из `attrs.head_frames` (пишет снятие, D-0.38). Нет — None: позиция снята
    до этого поля, считаем всё своим (у магазинов без склейки так и есть)."""
    attrs = prod.attrs or {}
    n = attrs.get("head_frames")
    return int(n) if isinstance(n, int) and n > 0 else None


async def _frame_bytes(storage: StorageProvider, entry: Any, fetch: Fetch) -> bytes | None:
    """Байты кадра: наше превью из S3, если воркер уже сделал его, иначе оригинал магазина."""
    if is_processed(entry):
        try:
            return await storage.get(str(entry["preview_key"]))
        except Exception as exc:  # noqa: BLE001 — превью пропало: возьмём оригинал
            _log.info("shop frames: preview %s unreadable (%s)", entry["preview_key"], exc)
    src = picture_src(entry)
    return await fetch(src) if src else None


#: Виды запросов партии: атрибуты (a), перестановка (p), рамка (b).
KIND_ATTR = "attr"
KIND_RANK = "rank"
KIND_BOX = "box"
ALL_KINDS: frozenset[str] = frozenset({KIND_ATTR, KIND_RANK, KIND_BOX})


@dataclass(frozen=True)
class _AttrJob:
    product_id: int
    store_id: int
    title: str
    category_key: str | None
    entry: Any
    sig: str


async def submit_batch(  # noqa: PLR0912, PLR0915 — три вида запросов в одной партии
    sm: async_sessionmaker[AsyncSession],
    storage: StorageProvider,
    settings: Settings,
    *,
    fetch: Fetch,
    client: BatchesClient | None = None,
    limit: int | None = None,
    product_ids: Sequence[int] | None = None,
    kinds: Collection[str] = ALL_KINDS,
) -> ShopFrameBatch | None:
    """Собрать партию и отправить. None — отправлять нечего (или нельзя): выключено, нет ключа,
    партия уже в полёте, дневной бюджет исчерпан, кандидатов нет. `product_ids` — явная
    выборка (см. `pick_candidates`), бюджет и потолки действуют как обычно. `kinds` — какие виды
    запросов собирать (пилот гоняет только атрибуты).

    Бюджет (владелец 23.09): если в CRM задан бюджет в долларах на сутки, размер партии режется
    под остаток `бюджет − потрачено сегодня` по ВЕРХНЕЙ оценке позиции (максимум кадров), так
    что реальная партия всегда укладывается; бюджет 0 — не отправляем. Не задан — прежний
    потолок позиций `shop_frames_daily_cap` под env-флагом.

    Атрибуты (план ленты 25.09, Ф3) идут ПЕРВЫМИ в бюджете (дешевле всех и сразу работают на
    ранжирование) со своим потолком `SHOP_ATTRS_MAX_PER_BATCH`, и только когда бюджет задан и
    больше нуля: в env-режиме без бюджета Sonnet на атрибуты не запускается. Кадр, уже
    размеченный под этой категорией (кэш по хэшу картинки), платного запроса не даёт — ответ
    берётся из кэша сразу.
    """
    if not settings.neuro_api_key:
        _log.warning("shop frames: NEURO_API_KEY is empty, nothing sent")
        return None
    async with sm() as session:
        if not await is_active(session, settings):
            _log.info("shop frames: inactive (budget 0 or disabled)")
            return None
        if await _in_flight(session):
            _log.info("shop frames: a batch is still in flight, skipped")
            return None
        budget_usd = await daily_budget_usd(session)
        remaining: float | None = None
        attr_picked: list[ShopProduct] = []
        if budget_usd is not None:
            spent = await spent_today_usd(session, settings)
            remaining = budget_usd - spent
            if KIND_ATTR in kinds and settings.shop_attrs_enabled and budget_usd > 0:
                attr_cap = min(
                    settings.shop_attrs_max_per_batch,
                    max(int(remaining // estimate_attr_usd(settings)), 0),
                )
                if limit is not None:
                    attr_cap = min(attr_cap, limit)
                attr_picked = await pick_attr_candidates(
                    session, settings, attr_cap, product_ids=product_ids
                )
            remaining -= len(attr_picked) * estimate_attr_usd(settings)
            pos_cap = min(
                settings.shop_frames_max_per_batch,
                int(remaining // estimate_position_usd(settings)),
            )
            if pos_cap <= 0 and not attr_picked:
                _log.info("shop frames: daily budget reached ($%.2f of $%.2f)", spent, budget_usd)
                return None
        else:
            used = await _submitted_today(session)
            pos_cap = min(
                settings.shop_frames_max_per_batch, max(settings.shop_frames_daily_cap - used, 0)
            )
            if pos_cap <= 0:
                _log.info("shop frames: daily cap reached (%s sent today)", used)
                return None
        cap = max(pos_cap, 0) if KIND_RANK in kinds else 0
        if limit is not None:
            cap = min(cap, limit)
        picked = await pick_candidates(session, settings, cap, product_ids=product_ids)
        # Рамки — вторым видом запроса в той же партии, по позициям, у которых кадр для шкафа
        # уже известен (одиночный кадр или перестановка применена). Дёшево: один кадр на позицию.
        # В бюджетном режиме — на то, что останется после атрибутов и перестановок.
        box_cap = max(pos_cap, 0) if KIND_BOX in kinds else 0
        if limit is not None:
            box_cap = min(box_cap, limit)
        if remaining is not None and box_cap > 0:
            left = remaining - len(picked) * estimate_position_usd(settings)
            box_cap = min(box_cap, int(left // estimate_box_position_usd(settings)))
        box_picked = (
            await pick_box_candidates(session, settings, box_cap, product_ids=product_ids)
            if box_cap > 0
            else []
        )
        box_jobs: list[tuple[int, str, str | None, Any, str]] = []
        for prod, _store in box_picked:
            frame = wardrobe_frame(prod, settings)
            if frame is not None:
                box_jobs.append((prod.id, prod.title, prod.category_key, frame.entry, frame.src))
        attr_jobs: list[_AttrJob] = []
        for prod in attr_picked:
            entry = attr_frame(prod, settings)
            if entry is not None:
                attr_jobs.append(
                    _AttrJob(
                        product_id=prod.id,
                        store_id=prod.store_id,
                        title=prod.title,
                        category_key=prod.category_key,
                        entry=entry,
                        sig=srcs_signature(picture_srcs(prod.pictures)),
                    )
                )
        # Всё, что нужно для запроса, снимаем здесь: сессия закрывается до сети.
        jobs = [
            (
                prod.id,
                prod.title,
                prod.category_key,
                store.name,
                list(prod.pictures or [])[: settings.shop_frames_max_frames],
                _head_frames_of(prod),
            )
            for prod, store in picked
        ]
    if not jobs and not box_jobs and not attr_jobs:
        _log.info("shop frames: no candidates")
        return None

    sem = asyncio.Semaphore(DOWNLOADS_PARALLEL)

    async def _raw(entry: Any) -> bytes | None:
        async with sem:
            return await _frame_bytes(storage, entry, fetch)

    async def _image(entry: Any) -> tuple[str, str, tuple[int, int]] | None:
        raw = await _raw(entry)
        if raw is None:
            return None
        return await asyncio.to_thread(prepare_image, raw, settings.shop_frames_image_width)

    requests: list[dict[str, Any]] = []
    items: dict[str, dict[str, Any]] = {}

    # Атрибуты: кадры качаются разом, кэш по картинке отвечает сразу, остальное — в партию.
    attr_requests = 0
    cache_hits = 0
    if attr_jobs:
        raws = await asyncio.gather(*(_raw(job.entry) for job in attr_jobs))
        imgs = [
            await asyncio.to_thread(prepare_image, raw, settings.shop_frames_image_width)
            if raw is not None
            else None
            for raw in raws
        ]
        misses: list[tuple[_AttrJob, str, str]] = []
        async with sm() as session, session.begin():
            for job, raw, img in zip(attr_jobs, raws, imgs, strict=True):
                if raw is None or img is None:
                    # Кадр не скачался или не картинка — попытка на этот набор кадров. Без неё
                    # мёртвый кадр вечно стоял бы во главе очереди и занимал место живых.
                    await _record_attr_failure(session, job, "frame unavailable")
                    continue
                key = attr_cache_key(raw, job.category_key)
                cached = await shop_features.cache_get(session, key, ATTRS_VERSION)
                if cached is None:
                    misses.append((job, img[0], key))
                elif await _apply_cached_attrs(session, job, key, cached):
                    cache_hits += 1
        for job, image_b64, key in misses:
            cid = custom_id_for_attrs(job.product_id)
            requests.append(
                build_attr_request(
                    custom_id=cid,
                    model=settings.shop_frames_model,
                    title=job.title,
                    category_key=job.category_key,
                    image_b64=image_b64,
                )
            )
            items[cid] = {
                "kind": KIND_ATTR,
                "product_id": job.product_id,
                "sig": job.sig,
                "key": key,
                "category_key": job.category_key,
            }
            attr_requests += 1

    frames_total = 0
    rank_requests = 0
    for product_id, title, category_key, store_name, entries, head in jobs:
        images = await asyncio.gather(*(_image(e) for e in entries))
        # Кадр, который не скачался, выпадает вместе со своим `src`: перестановка всё равно
        # обязана быть перестановкой того набора, что ушёл в запрос. Граница цветов
        # пересчитывается по оставшимся: свои кадры первые и в галерее, и в запросе.
        own_srcs = {picture_src(e) for e in entries[:head]} if head is not None else None
        kept = [(picture_src(e), img) for e, img in zip(entries, images, strict=True) if img]
        srcs = [src for src, _ in kept if src]
        if len(srcs) < 2:
            continue
        head_kept = sum(1 for src in srcs if src in own_srcs) if own_srcs is not None else None
        cid = custom_id_for(product_id)
        requests.append(
            build_request(
                custom_id=cid,
                model=settings.shop_frames_model,
                title=title,
                category_key=category_key,
                store_name=store_name,
                images=[(img[0], img[1]) for src, img in kept if src],
                head_frames=head_kept,
            )
        )
        items[cid] = {"product_id": product_id, "srcs": srcs, "head": head_kept}
        frames_total += len(srcs)
        rank_requests += 1
    box_requests = 0
    for product_id, title, category_key, entry, src in box_jobs:
        img = await _image(entry)
        if img is None:
            continue
        cid = custom_id_for_box(product_id)
        requests.append(
            build_box_request(
                custom_id=cid,
                model=settings.shop_frames_model,
                title=title,
                category_key=category_key,
                image_b64=img[0],
                size=img[2],
            )
        )
        # `size` — размер кадра, ушедшего модели: `collect` переводит по нему рамку из пикселей
        # в проценты.
        items[cid] = {"kind": "box", "product_id": product_id, "src": src, "size": list(img[2])}
        box_requests += 1
    if not requests:
        _log.info(
            "shop frames: nothing to send among %s candidates (%s attrs from cache)",
            len(jobs) + len(box_jobs) + len(attr_jobs),
            cache_hits,
        )
        return None

    api = client or make_client(settings)
    created = await api.create(requests)
    batch_id = str(created.get("id") or "")
    if not batch_id:
        raise RuntimeError("batch create: no id in response")
    est_in = frames_total * _per_frame_tokens(settings) + rank_requests * _EST_PROMPT_TOKENS
    est_usd = (
        estimate_batch_usd(settings, positions=rank_requests, frames=frames_total)
        + estimate_box_batch_usd(settings, positions=box_requests)
        + (estimate_attr_usd(settings, positions=attr_requests) if attr_requests else 0.0)
    )
    row = ShopFrameBatch(
        batch_id=batch_id,
        model=settings.shop_frames_model,
        status="in_progress",
        items=items,
        # Оценка при отправке — то, что партия в полёте «стоит» для дневного бюджета, пока не
        # пришли реальные токены (`spent_today_usd`).
        usage={"est_usd": round(est_usd, 4)},
    )
    async with sm() as session, session.begin():
        session.add(row)
    _log.info(
        "shop frames: batch %s submitted: %s products, %s frames, %s boxes, %s attrs "
        "(+%s from cache), ~%s input tokens, ~$%.3f",
        batch_id,
        rank_requests,
        frames_total,
        box_requests,
        attr_requests,
        cache_hits,
        est_in,
        est_usd,
    )
    return row


async def _record_attr_failure(session: AsyncSession, job: _AttrJob, error: str) -> None:
    prod = await session.get(ShopProduct, job.product_id, with_for_update=True)
    if prod is None or srcs_signature(picture_srcs(prod.pictures)) != job.sig:
        return
    row = await shop_features.ensure_row(session, prod)
    shop_features.record_failure(row, sig=job.sig, error=error)


async def _apply_cached_attrs(
    session: AsyncSession, job: _AttrJob, key: str, cached: dict[str, Any]
) -> bool:
    """Попадание в кэш по картинке: ответ ложится сразу, без запроса. False — набор кадров
    успел смениться (снятие), тогда позиция просто подождёт следующего прохода."""
    prod = await session.get(ShopProduct, job.product_id, with_for_update=True)
    if prod is None or srcs_signature(picture_srcs(prod.pictures)) != job.sig:
        return False
    row = await shop_features.ensure_row(session, prod)
    shop_features.apply_sonnet(
        row,
        cached,
        sig=job.sig,
        cache_key=key,
        model=None,
        batch_id=None,
        version=ATTRS_VERSION,
    )
    await shop_features.cache_touch(session, key, prod.store_id)
    return True


# ── collect ────────────────────────────────────────────────────────────────────────────────────


def _top_changed(before: list[Any], after: list[Any], n: int) -> bool:
    return [picture_src(e) for e in before[:n]] != [picture_src(e) for e in after[:n]]


async def _apply_row(
    session: AsyncSession,
    settings: Settings,
    batch: ShopFrameBatch,
    row: dict[str, Any],
    counts: dict[str, int],
    usage: dict[str, int],
    reordered: list[int],
) -> None:
    cid = str(row.get("custom_id") or "")
    item = (batch.items or {}).get(cid)
    if not item:
        counts["unknown"] += 1
        return
    if item.get("kind") == "box":
        await _apply_box_row(session, settings, batch, row, item, counts, usage)
        return
    if item.get("kind") == KIND_ATTR:
        await _apply_attr_row(session, batch, row, item, counts, usage)
        return
    product_id = int(item["product_id"])
    srcs = [str(s) for s in item["srcs"]]
    prod = await session.get(ShopProduct, product_id, with_for_update=True)
    if prod is None:
        counts["discarded"] += 1
        return
    current = picture_srcs(prod.pictures)
    if set(current) != set(srcs):
        # Снятие фида сменило кадры, пока партия считалась: результат не про этот набор.
        counts["discarded"] += 1
        return
    result = row.get("result") or {}
    rtype = result.get("type")
    if rtype != "succeeded":
        kind = rtype if rtype in {"errored", "expired", "canceled"} else "errored"
        counts[kind] += 1
        prod.frame_analysis = failure_record(prod, srcs, f"batch:{kind}")
        return
    message = result.get("message") or {}
    u = message.get("usage") or {}
    usage["in"] += int(u.get("input_tokens") or 0)
    usage["out"] += int(u.get("output_tokens") or 0)
    if message.get("stop_reason") == "refusal":
        counts["invalid"] += 1
        prod.frame_analysis = failure_record(prod, srcs, "refusal")
        return
    payload = extract_tool_input(message)
    parsed = parse_result(payload, len(srcs)) if payload else None
    if parsed is None:
        counts["invalid"] += 1
        prod.frame_analysis = failure_record(prod, srcs, "invalid tool input")
        return
    head = item.get("head")
    parsed["order"] = partition_by_head(parsed["order"], int(head) if head else None)
    before = ordered_pictures(prod, settings)
    prod.frame_analysis = analysis_record(
        srcs=srcs, parsed=parsed, model=batch.model, batch_id=batch.batch_id, usage=u
    )
    after = ordered_pictures(prod, settings)
    if analysis_order(prod, settings) is None:
        counts["kept"] += 1  # результат есть, но ниже порога уверенности: порядок магазина
    else:
        counts["applied"] += 1
    if _top_changed(before, after, FEED_PREFETCH_FRAMES):
        reordered.append(product_id)


async def _apply_box_row(
    session: AsyncSession,
    settings: Settings,
    batch: ShopFrameBatch,
    row: dict[str, Any],
    item: dict[str, Any],
    counts: dict[str, int],
    usage: dict[str, int],
) -> None:
    """Рамочный ответ: рамка кладётся на верхний уровень `frame_analysis.box` вместе с `src`
    кадра. Кадр, ушедший из карточки, — результат не про неё (discarded)."""
    product_id = int(item["product_id"])
    src = str(item.get("src") or "")
    raw_size = item.get("size") or [0, 0]
    size = (int(raw_size[0]), int(raw_size[1]))
    prod = await session.get(ShopProduct, product_id, with_for_update=True)
    if prod is None or src not in picture_srcs(prod.pictures):
        counts["discarded"] += 1
        return
    result = row.get("result") or {}
    rtype = result.get("type")
    if rtype != "succeeded":
        kind = rtype if rtype in {"errored", "expired", "canceled"} else "errored"
        counts[kind] += 1
        prod.frame_analysis = box_failure_record(prod, src=src, error=f"batch:{kind}")
        return
    message = result.get("message") or {}
    u = message.get("usage") or {}
    usage["in"] += int(u.get("input_tokens") or 0)
    usage["out"] += int(u.get("output_tokens") or 0)
    payload = extract_tool_input(message)
    box = parse_box_result(payload, size) if payload else None
    if box is None:
        counts["invalid"] += 1
        prod.frame_analysis = box_failure_record(prod, src=src, error="no box")
        return
    prod.frame_analysis = box_record(
        prod, src=src, box=box, model=batch.model, batch_id=batch.batch_id, usage=u
    )
    counts["applied"] += 1


async def _apply_attr_row(  # noqa: PLR0913
    session: AsyncSession,
    batch: ShopFrameBatch,
    row: dict[str, Any],
    item: dict[str, Any],
    counts: dict[str, int],
    usage: dict[str, int],
) -> None:
    """Атрибутный ответ → строка признаков (`source = sonnet`) и кэш по картинке. Набор кадров
    сменился, пока партия считалась, — результат не про эту карточку (discarded). Кривой ответ и
    ошибки партии — попытки на этот набор кадров."""
    product_id = int(item["product_id"])
    sig = str(item.get("sig") or "")
    prod = await session.get(ShopProduct, product_id, with_for_update=True)
    if prod is None or srcs_signature(picture_srcs(prod.pictures)) != sig:
        counts["discarded"] += 1
        return
    feats = await shop_features.ensure_row(session, prod)
    result = row.get("result") or {}
    rtype = result.get("type")
    if rtype != "succeeded":
        kind = rtype if rtype in {"errored", "expired", "canceled"} else "errored"
        counts[kind] += 1
        shop_features.record_failure(feats, sig=sig, error=f"batch:{kind}")
        return
    message = result.get("message") or {}
    u = message.get("usage") or {}
    usage["in"] += int(u.get("input_tokens") or 0)
    usage["out"] += int(u.get("output_tokens") or 0)
    # Кэш промпта (best-effort в Batch): сколько входа прочитано из кэша — для замера экономии.
    usage["cache_read"] = usage.get("cache_read", 0) + int(u.get("cache_read_input_tokens") or 0)
    usage["cache_write"] = usage.get("cache_write", 0) + int(
        u.get("cache_creation_input_tokens") or 0
    )
    if message.get("stop_reason") == "refusal":
        counts["invalid"] += 1
        shop_features.record_failure(feats, sig=sig, error="refusal")
        return
    payload = extract_tool_input(message)
    category_key = item.get("category_key")
    parsed = parse_attr_result(payload, category_key) if payload else None
    if parsed is None:
        counts["invalid"] += 1
        shop_features.record_failure(feats, sig=sig, error="invalid tool input")
        return
    key = str(item.get("key") or "") or None
    shop_features.apply_sonnet(
        feats,
        parsed,
        sig=sig,
        cache_key=key,
        model=batch.model,
        batch_id=batch.batch_id,
        version=ATTRS_VERSION,
    )
    if key is not None:
        await shop_features.cache_put(
            session,
            key,
            attrs=parsed,
            version=ATTRS_VERSION,
            store_id=prod.store_id,
            model=batch.model,
        )
    counts["applied"] += 1
    counts["attrs"] += 1


def _row_product_id(batch: ShopFrameBatch, row: dict[str, Any]) -> int | None:
    item = (batch.items or {}).get(str(row.get("custom_id") or ""))
    return int(item["product_id"]) if item and item.get("product_id") is not None else None


async def _purged_products(session: AsyncSession, batch: ShopFrameBatch) -> set[int]:
    """Позиции партии, чей магазин снесён (`ai_processing_disabled`) после отправки."""
    ids = {
        int(it["product_id"])
        for it in (batch.items or {}).values()
        if isinstance(it, dict) and it.get("product_id") is not None
    }
    if not ids:
        return set()
    rows = await session.scalars(
        select(ShopProduct.id)
        .join(ShopStore, ShopStore.id == ShopProduct.store_id)
        .where(ShopProduct.id.in_(ids), ShopStore.ai_processing_disabled.is_(True))
    )
    return set(rows)


def _count_usage(row: dict[str, Any], usage: dict[str, int]) -> None:
    result = row.get("result") or {}
    if result.get("type") != "succeeded":
        return
    u = (result.get("message") or {}).get("usage") or {}
    usage["in"] += int(u.get("input_tokens") or 0)
    usage["out"] += int(u.get("output_tokens") or 0)
    usage["cache_read"] = usage.get("cache_read", 0) + int(u.get("cache_read_input_tokens") or 0)
    usage["cache_write"] = usage.get("cache_write", 0) + int(
        u.get("cache_creation_input_tokens") or 0
    )


async def collect_batches(
    sm: async_sessionmaker[AsyncSession],
    settings: Settings,
    *,
    client: BatchesClient | None = None,
    enqueue_media: EnqueueMedia | None = None,
    enqueue_submit: EnqueueSubmit | None = None,
) -> dict[str, Any]:
    """Опросить партии в полёте; завершившиеся применить, просроченные бросить. За каждой
    собранной партией — `enqueue_submit(batch_id)`: следующая партия без ожидания крона."""
    api = client or make_client(settings)
    summary: dict[str, Any] = {"checked": 0, "ended": 0, "abandoned": 0}
    async with sm() as session:
        pending = await _in_flight(session)
        pending_ids = [b.id for b in pending]
    for row_id in pending_ids:
        summary["checked"] += 1
        async with sm() as session:
            batch = await session.get(ShopFrameBatch, row_id)
            if batch is None:
                continue
            batch_id, created_at = batch.batch_id, batch.created_at
        try:
            status = await api.status(batch_id)
        except (httpx.HTTPError, ValueError) as exc:
            _log.warning("shop frames: status %s failed: %s", batch_id, type(exc).__name__)
            continue
        if status.get("processing_status") != "ended":
            deadline = created_at + timedelta(hours=settings.shop_frames_abandon_after_h)
            if datetime.now(UTC) > deadline:
                async with sm() as session, session.begin():
                    batch = await session.get(ShopFrameBatch, row_id, with_for_update=True)
                    if batch is not None and batch.status == "in_progress":
                        batch.status = "abandoned"
                        batch.ended_at = datetime.now(UTC)
                summary["abandoned"] += 1
                _log.warning(
                    "shop frames: batch %s abandoned after %sh",
                    batch_id,
                    settings.shop_frames_abandon_after_h,
                )
            continue
        results_url = status.get("results_url")
        if not results_url:
            continue
        try:
            rows = await api.results(str(results_url))
        except httpx.HTTPError as exc:
            _log.warning("shop frames: results %s failed: %s", batch_id, type(exc).__name__)
            continue
        counts: dict[str, int] = {
            k: 0
            for k in (
                "applied",
                "kept",
                "discarded",
                "errored",
                "expired",
                "canceled",
                "invalid",
                "unknown",
                "attrs",
            )
        }
        usage = {"in": 0, "out": 0}
        reordered: list[int] = []
        async with sm() as session, session.begin():
            batch = await session.get(ShopFrameBatch, row_id, with_for_update=True)
            if batch is None or batch.status != "in_progress":
                continue
            blocked = await _purged_products(session, batch)
            for row in rows:
                if _row_product_id(batch, row) in blocked:
                    # Магазин снесён (`purge_store_derived`), пока партия считалась: его данные
                    # обратно не пишутся (license 25.09 п. 4). Токены оплачены — в расход.
                    _count_usage(row, usage)
                    counts["discarded"] += 1
                    continue
                await _apply_row(session, settings, batch, row, counts, usage, reordered)
            # Позиции, ответ по которым не пришёл вовсе (expired без строки), вернутся в пул
            # следующим `submit` — у них нет актуального результата.
            batch.status = "ended"
            batch.ended_at = datetime.now(UTC)
            batch.counts = counts
            batch.usage = {**(batch.usage or {}), **usage}  # `est_usd` остаётся рядом с фактом
        summary["ended"] += 1
        usd = batch_usd(settings, usage["in"], usage["out"])
        _log.info(
            "shop frames: batch %s ended: %s, tokens in=%s out=%s (~$%.3f), reordered top=%s",
            batch_id,
            counts,
            usage["in"],
            usage["out"],
            usd,
            len(reordered),
        )
        # Партия применена — у Anthropic она больше не нужна (license 25.09 п. 5: входы и
        # результаты иначе лежат там до 29 дней). Неудача удаления — только предупреждение:
        # результаты уже у нас, повтор сбора не нужен.
        try:
            await api.delete(batch_id)
        except (httpx.HTTPError, ValueError) as exc:
            _log.warning("shop frames: delete %s failed: %s", batch_id, type(exc).__name__)
        if enqueue_media is not None:
            for product_id in reordered:
                await enqueue_media(product_id, FEED_PREFETCH_FRAMES)
        if enqueue_submit is not None:
            await enqueue_submit(batch_id)
    return summary
