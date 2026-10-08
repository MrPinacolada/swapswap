"""Стилист образа дня (спека tg-autopost §13): Opus собирает образ из пула кандидатов и пишет
фразу настроения для подписи.

Что уходит провайдеру — ТОЛЬКО поля товара и погода (license 07.10): на кандидата `id`, слот,
номер группы магазина (не имя), категория словом, название без бренда и магазина, цвет,
материалы, принт, силуэт, длина. Ни `user_id`, ни имён, ни модераторов, ни полей, которые
заполняют покупатели (сохранения, клики, размеры в наличии). Состав входа держит тест
`test_stylist_payload_is_product_only`: новое поле сюда добавляется только вместе с ним.

Жёсткие правила стоят и ДО модели (пул после `season_ok`), и ПОСЛЕ (`validate`): ровно `n`
вещей, слоты по группам (платье не вместе с верхом/низом; без платья — верх И низ), не больше
одной вещи из магазина, сезон каждой вещи, линт фразы настроения (тот же, что у подписи поста,
плюс ≤ 8 слов, без «!», без латиницы и ссылок). Любой сбой — выключен, нет ключа, суточный
потолок или недоступный Valkey, сеть, отказ модели, кривой ответ, любое неожиданное исключение —
это `StylistOutcome(ok=False, reason=…)`, и генератор идёт прежним подборщиком по правилам без
настроения. `pick_look` не бросает (tester M-1, security L-1). Пост собирается всегда.

Деньги: ответ провайдера несёт `usage`; его возвращаем наверх, а строку `feature_usage`
(`autopost_stylist`, токены входа/выхода) пишет генератор рядом с постом. Суточный потолок
вызовов — `ratelimit.take_autopost_stylist_call`, списывается ДО запроса.

Промпт написан с чистого листа под эту задачу (license gate).
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
from collections.abc import Awaitable, Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from typing import Any

import httpx
from redis.asyncio import Redis
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.egress import foreign_client
from app.core.ratelimit import take_autopost_stylist_call
from app.models.enums import LookSlot
from app.models.shop import ShopProduct, ShopStore
from app.models.shop_product_features import ShopProductFeatures
from app.services import shop_service
from app.services.autopost import placeholders, wording
from app.services.moderation import anthropic_base
from app.services.wardrobe_service import GROUP_TO_SLOT
from app.services.weather_score import Conditions, raining, season_ok

_log = logging.getLogger("swap.autopost.stylist")

#: Ключ журнала расхода (`feature_usage.feature`) — строка «Стилист автопостинга» в «Деньгах».
USAGE_FEATURE = "autopost_stylist"
#: Фраза настроения: не длиннее этого в словах (§13.2) и в символах (одна строка подписи).
MOOD_MAX_WORDS = 8
MOOD_MAX_CHARS = 120
#: `why` — одна фраза для модератора, в карточку CRM.
WHY_MAX_CHARS = 200
#: Названию товара в запросе хватает этого: дальше идут размеры, артикулы и прочий шум фида.
TITLE_MAX_CHARS = 80
#: Цвету и материалу из фида — тем более (`attrs.color`, `attrs.materials`).
ATTR_MAX_CHARS = 30
MATERIALS_MAX = 3
#: Потолок ответа (размышление + вызов инструмента) — `Settings.autopost_stylist_max_tokens`;
#: выше потолка ответ режется, инструмент не приходит (это «no_tool_use», запасной путь).
#: Один повтор на сетевой сбой или 5xx (§13.2), короткая пауза: крон, время не критично, но
#: держать соединение с базой дольше нужного незачем.
RETRY_PAUSE_SEC = 2.0
_RETRYABLE_STATUS = frozenset({408, 429, 500, 502, 503, 504, 529})
#: Код причины для любого исключения, которому нет своего кода (`pick_look` не бросает).
REASON_EXCEPTION = "exception"

#: Слоты, которые стилист имеет право заполнять — те же, из которых собирается пул (§4.1).
SLOT_NAMES: tuple[str, ...] = tuple(
    s.value
    for s in (LookSlot.TOP, LookSlot.BOTTOM, LookSlot.DRESS, LookSlot.OUTERWEAR, LookSlot.FOOTWEAR)
)

_LATIN_TOKEN_RE = re.compile(r"[A-Za-z][A-Za-z0-9&'’.\-]*")
_WS_RE = re.compile(r"\s+")
_EDGE_PUNCT_RE = re.compile(r"^[\s,.;:/\-–]+|[\s,.;:/\-–]+$")
#: Фраза настроения — русская по спеке (§13.2). Латиница, `@`, `#`, `/`, `_`, схема URL, `www.`
#: и домен вида `.ru`/`.com`/`.me`/`.net` в ней не нужны: так модель не протащит в канал ссылку,
#: ник или бренд (security M-1).
_MOOD_BAD_RE = re.compile(r"[A-Za-z0-9@#/_]|://|www\.|\.(?:ru|com|me|net|рф)\b", re.IGNORECASE)

#: Подменяется в тестах (как `telegram.client_factory`).
client_factory: Callable[[float], httpx.AsyncClient] = foreign_client
sleep: Callable[[float], Awaitable[None]] = asyncio.sleep


class StylistError(Exception):
    """Вызов не состоялся или ответ непригоден; `reason` — короткий код в `data.stylist.reason`."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


# ── вход: только поля товара и погода ─────────────────────────────────────────────────────────


@dataclass(frozen=True)
class Candidate:
    """Вещь так, как её видит модель. Поля — закрытый список (докстринг модуля)."""

    id: int
    slot: LookSlot
    store_group: int
    category_key: str | None
    category: str
    title: str
    color: str | None
    materials: tuple[str, ...]
    print: str | None
    silhouette: str | None
    length: str | None

    def payload(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "slot": self.slot.value,
            "store_group": self.store_group,
            "category": self.category,
            "title": self.title,
            "color": self.color,
            "materials": list(self.materials),
            "print": self.print,
            "silhouette": self.silhouette,
            "length": self.length,
        }


@dataclass(frozen=True)
class Weather:
    """Погода для стилиста: «ощущается как» по трём городам, слово, дождь/снег, дата."""

    day: date
    feels_like: Mapping[str, int | None]
    word: str | None
    rain: bool
    snow: bool

    @classmethod
    def build(
        cls, *, day: date, temps: Mapping[str, int | None], conditions: Sequence[str], c: Conditions
    ) -> Weather:
        return cls(
            day=day,
            feels_like=dict(temps),
            word=wording.weather_word(list(conditions)),
            rain=raining(c),
            snow=c.snow,
        )

    def payload(self) -> dict[str, Any]:
        cities = {code: label for code, _city, label in wording.LOOK_CITIES}
        return {
            "feels_like_c": {cities.get(k, k): v for k, v in self.feels_like.items()},
            "word": self.word,
            "rain": self.rain,
            "snow": self.snow,
        }


def clean_title(title: str | None, *, drop: Iterable[str] = ()) -> str:
    """Название без бренда и магазина: убираем слова из `drop` (вендор, имя магазина) целиком и
    всё латиницей (бренды, артикулы, «basic»), схлопываем пробелы, режем по длине."""
    # Обратные кавычки и переводы строк — из промпта вон: название фида ложится в JSON-блок
    # промпта стилиста и GPT-картинки, и такой символ мог бы «закрыть» блок (security §16 L-4).
    text = (title or "").replace("`", " ").replace("\n", " ").replace("\r", " ")
    for word in drop:
        w = (word or "").strip()
        if len(w) >= 2:
            text = re.sub(re.escape(w), " ", text, flags=re.IGNORECASE)
    text = _LATIN_TOKEN_RE.sub(" ", text)
    text = _EDGE_PUNCT_RE.sub("", _WS_RE.sub(" ", text)).strip()
    return text[:TITLE_MAX_CHARS].rstrip()


def _lower(value: Any) -> str | None:
    return value.lower() if isinstance(value, str) and value.strip() else None


def _clean_attr(value: Any) -> str | None:
    """Свободный текст фида (`attrs.color`, `attrs.materials`) — через ту же чистку, что
    название (security L-3): латиница в нём это бренд или артикул, а не цвет. Оси Sonnet и
    фида (`color_primary`, `feed_color`, `material_look`) — закрытые перечисления, их не трогаем."""
    if not isinstance(value, str):
        return None
    cleaned = clean_title(value)[:ATTR_MAX_CHARS].rstrip().lower()
    return cleaned or None


def _materials(attrs: Mapping[str, Any], feat: ShopProductFeatures | None) -> tuple[str, ...]:
    raw = attrs.get("materials")
    out: list[str] = []
    if isinstance(raw, list):
        for m in raw:
            cleaned = _clean_attr(m)
            if cleaned:
                out.append(cleaned)
            if len(out) >= MATERIALS_MAX:
                break
    if not out and feat is not None and feat.material_look:
        out.append(feat.material_look.lower())
    return tuple(out)


def garment_color(attrs: Mapping[str, Any], feat: ShopProductFeatures | None) -> str | None:
    """Цвет вещи словом: признак кадра, затем атрибут фида, затем цвет фида из признаков. Общее
    для кандидата стилиста и payload картинки GPT (§16)."""
    if feat is not None and feat.color_primary:
        return feat.color_primary.lower()
    if (feed_color := _clean_attr(attrs.get("color"))) is not None:
        return feed_color
    if feat is not None and feat.feed_color:
        return feat.feed_color.lower()
    return None


def garment_materials(
    attrs: Mapping[str, Any], feat: ShopProductFeatures | None
) -> tuple[str, ...]:
    return _materials(attrs, feat)


def candidate(
    prod: ShopProduct,
    group: str,
    *,
    store_group: int,
    feat: ShopProductFeatures | None,
    drop: Iterable[str],
) -> Candidate | None:
    """Товар → кандидат. `None` — группа вне слотов образа (в пул §4.1 такие не попадают)."""
    slot = GROUP_TO_SLOT.get(group)
    if slot is None or slot.value not in SLOT_NAMES:
        return None
    attrs = prod.attrs if isinstance(prod.attrs, dict) else {}
    category = wording.product_word(prod.title, prod.category_key)
    title = clean_title(prod.title, drop=(*drop, prod.vendor or "")) or category
    color = garment_color(attrs, feat)
    return Candidate(
        id=int(prod.id),
        slot=slot,
        store_group=store_group,
        category_key=prod.category_key,
        category=category,
        title=title,
        color=color,
        materials=_materials(attrs, feat),
        print=_lower(feat.print or feat.text_print) if feat is not None else None,
        silhouette=_lower(feat.silhouette or feat.text_silhouette) if feat is not None else None,
        length=_lower(feat.length or feat.text_length) if feat is not None else None,
    )


Pool = Mapping[int, tuple[ShopProduct, str]]


def store_groups(pool: Pool) -> dict[int, int]:
    """Магазин → анонимный номер группы (1, 2, …) по возрастанию id магазина: имя магазина в
    запрос не уходит, а правило «не больше одной вещи из магазина» модели всё равно нужно."""
    return {sid: i + 1 for i, sid in enumerate(sorted({p.store_id for p, _g in pool.values()}))}


def candidates(
    pool: Pool,
    c: Conditions | None,
    *,
    features: Mapping[int, ShopProductFeatures],
    store_names: Mapping[int, Sequence[str]],
) -> list[Candidate]:
    """Пул после сезонного правила, в порядке id (запрос воспроизводим)."""
    groups = store_groups(pool)
    out: list[Candidate] = []
    for pid in sorted(pool):
        prod, group = pool[pid]
        if not season_ok(prod.category_key, c):
            continue
        cand = candidate(
            prod,
            group,
            store_group=groups[prod.store_id],
            feat=features.get(pid),
            drop=store_names.get(prod.store_id, ()),
        )
        if cand is not None:
            out.append(cand)
    return out


async def load_context(
    session: AsyncSession, pool: Pool
) -> tuple[dict[int, ShopProductFeatures], dict[int, tuple[str, ...]]]:
    """Признаки товаров (цвет, принт, силуэт, длина — `shop_product_features`) и имена магазинов
    пула. Имена нужны только чтобы ВЫРЕЗАТЬ их из названий — в запрос они не идут."""
    if not pool:
        return {}, {}
    feats = {
        int(f.product_id): f
        for f in await session.scalars(
            select(ShopProductFeatures).where(ShopProductFeatures.product_id.in_(list(pool)))
        )
    }
    store_ids = {p.store_id for p, _g in pool.values()}
    names: dict[int, tuple[str, ...]] = {}
    for st in await session.scalars(select(ShopStore).where(ShopStore.id.in_(list(store_ids)))):
        names[int(st.id)] = (st.name, shop_service.brand_name(st.connector_key, st.name))
    return feats, names


#: Сколько прежних фраз настроения показывать модели, чтобы не повторялась (владелец 08.10:
#: «опус постоянно отдаёт один и тот же mood» — «Сегодня уютно…» день за днём).
RECENT_MOODS_MAX = 12


def build_payload(
    cands: Sequence[Candidate],
    weather: Weather,
    *,
    n: int,
    recent_moods: Sequence[str] = (),
) -> dict[str, Any]:
    """Пользовательское сообщение: дата, погода, правила, вещи, прежние фразы настроения (их и
    их начало повторять нельзя). Ключей сверх этих нет — тест."""
    return {
        "date": weather.day.isoformat(),
        "weather": weather.payload(),
        "rules": {
            "n": n,
            "slots": list(SLOT_NAMES),
            "one_item_per_store_group": True,
            "mood_max_words": MOOD_MAX_WORDS,
            "language": "ru",
        },
        "avoid_moods": list(recent_moods)[:RECENT_MOODS_MAX],
        "items": [cnd.payload() for cnd in cands],
    }


# ── промпт и инструмент ───────────────────────────────────────────────────────────────────────

TOOL_NAME = "compose_look"

TOOL: dict[str, Any] = {
    "name": TOOL_NAME,
    "description": (
        "Образ дня из вещей каталога (ровно rules.n вещей, по одной на слот) и фраза настроения "
        "для подписи."
    ),
    # `strict`: вход инструмента приходит ровно по схеме — лишних ключей и чужих типов не бывает;
    # правила, которых схема не выразит (сезон, магазины), проверяет `validate`.
    "strict": True,
    "input_schema": {
        "type": "object",
        "properties": {
            "items": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "id": {"type": "integer", "description": "id вещи из списка"},
                        "slot": {"type": "string", "enum": list(SLOT_NAMES)},
                    },
                    "required": ["id", "slot"],
                    "additionalProperties": False,
                },
            },
            "mood": {
                "type": "string",
                "description": "Фраза настроения дня для подписи: одна, до 8 слов, без «!».",
            },
            "why": {
                "type": "string",
                "description": "Одной фразой для модератора: почему эти вещи вместе.",
            },
        },
        "required": ["items", "mood", "why"],
        "additionalProperties": False,
    },
}


def _banned_words() -> str:
    # Из реестра линта, а не второй копией: список запрещённых слов один на весь автопостинг.
    return ", ".join(f"«{w}»" for w in placeholders.BANNED_WORDS)


#: Без длинного тире (tester L-1): фраза настроения с тире не проходит линт, и промпт, который
#: сам написан через тире, подсказывал бы модели ровно этот знак. Тест держит.
SYSTEM_PROMPT = (
    "Ты стилист женской повседневной одежды для средней полосы России. Тебе дают погоду на день "
    "и список вещей из каталога: у каждой id, слот, номер группы магазина (store_group) и "
    "описание. Собери из них один цельный образ и назови настроение дня для подписи в канале.\n"
    "\n"
    "Образ:\n"
    "- ровно столько вещей, сколько задано в rules.n, по одной на слот; слоты: TOP (верх), "
    "BOTTOM (низ), DRESS (платье), OUTERWEAR (верхняя одежда), FOOTWEAR (обувь);\n"
    "- основа образа: либо верх и низ, либо платье; платье не сочетается ни с верхом, ни с "
    "низом;\n"
    "- верхняя одежда и обувь по погоде: холодно или ветрено, значит нужен слой сверху; дождь "
    "или снег, значит закрытая обувь; в тепло верхняя одежда не нужна;\n"
    "- не больше одной вещи с одним store_group;\n"
    "- вещи должны сочетаться по стилю и поводу: один акцентный цвет, остальные спокойные; "
    "баланс объёмов: свободный верх к узкому низу и наоборот; фактуры по сезону;\n"
    "- выбирай только из списка: id не придумывай и не меняй, slot у вещи бери как указано.\n"
    "\n"
    "mood: одна фраза о настроении дня, до 8 слов, по-русски, по-свойски, как подруге. Каждый "
    "день она новая: в avoid_moods лежат фразы прошлых дней, не повторяй ни их, ни их начало, ни "
    "их строй; не начинай со слова «сегодня» чаще, чем через раз, и не ходи по кругу «уютно, "
    "спокойно». Отталкивайся от погоды, цвета и характера именно этих вещей: про акцент, про "
    "слой, про настроение улицы, про повод. Без восклицательных знаков, без призывов купить, без "
    f"цен и скидок, без слова «реклама», без слов {_banned_words()}, без длинного тире, без "
    "латиницы, ссылок, ников и хэштегов, без эмодзи и HTML. Бренды и магазины не называй и не "
    "придумывай: их нет во входе.\n"
    "\n"
    "why: одна короткая фраза для модератора, почему эти вещи вместе.\n"
    "\n"
    f"Ответь одним вызовом инструмента {TOOL_NAME} и ничем больше."
)


def build_request(model: str, payload: Mapping[str, Any], *, max_tokens: int) -> dict[str, Any]:
    """Тело `POST /v1/messages`. Форму ответа держит `strict`-схема инструмента; принудительный
    выбор инструмента (`tool_choice: tool|any`) не используется — у claude-opus-5-5 он отвечает
    400, и `auto` с просьбой в системном промпте работает у всех моделей одинаково. `max_tokens`
    — `Settings.autopost_stylist_max_tokens`, потолок хвоста счёта (tester L-2)."""
    return {
        "model": model,
        "max_tokens": max_tokens,
        "system": SYSTEM_PROMPT,
        "tools": [TOOL],
        "tool_choice": {"type": "auto", "disable_parallel_tool_use": True},
        "messages": [
            {
                "role": "user",
                "content": json.dumps(payload, ensure_ascii=False, sort_keys=True),
            }
        ],
    }


# ── вызов ─────────────────────────────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class Usage:
    input_tokens: int
    output_tokens: int


async def _post(s: Settings, body: Mapping[str, Any]) -> dict[str, Any]:
    """Один запрос и один повтор на сетевой сбой или 5xx. 4xx — сразу запасной путь: повтор того
    же тела даст тот же ответ. Ответ пришёл, но не читается (`DecodingError` и прочие
    `httpx.HTTPError` вне транспорта) — `bad_response:<класс>`, без повтора: счёт за него уже
    выставлен, а второй такой же нам ни к чему. В логи — только код причины, ни тела, ни ключа."""
    url = f"{anthropic_base(s)}/v1/messages"
    headers = {
        "x-api-key": s.neuro_api_key,
        "anthropic-version": "2023-06-01",
        "content-type": "application/json",
    }
    reason = "transport"
    for attempt in range(2):
        if attempt:
            await sleep(RETRY_PAUSE_SEC)
        try:
            async with client_factory(float(s.autopost_stylist_timeout_sec)) as client:
                resp = await client.post(url, headers=headers, json=dict(body))
        except httpx.TransportError as exc:  # таймауты и сеть, включая прокси
            reason = f"transport:{type(exc).__name__}"
            continue
        except httpx.HTTPError as exc:  # DecodingError, TooManyRedirects: ответ есть, но негоден
            raise StylistError(f"bad_response:{type(exc).__name__}") from exc
        if resp.status_code in _RETRYABLE_STATUS:
            reason = f"http_{resp.status_code}"
            continue
        if resp.status_code >= 400:
            raise StylistError(f"http_{resp.status_code}")
        try:
            data = resp.json()
        except ValueError as exc:
            raise StylistError("malformed_json") from exc
        if not isinstance(data, dict):
            raise StylistError("malformed_json")
        return data
    raise StylistError(reason)


def usage_of(data: Mapping[str, Any]) -> Usage | None:
    """Факт токенов из ответа; `None`, если провайдер его не дал или дал не числа. Кривой `usage`
    не роняет годный ответ: строки расхода тогда не будет, образ — будет."""
    raw = data.get("usage")
    if not isinstance(raw, dict):
        return None
    try:
        return Usage(
            input_tokens=max(int(raw.get("input_tokens") or 0), 0),
            output_tokens=max(int(raw.get("output_tokens") or 0), 0),
        )
    except (TypeError, ValueError):
        return None


def parse_response(data: Mapping[str, Any], *, tool_name: str = TOOL_NAME) -> dict[str, Any]:
    """Вход инструмента (`compose_look`, для подписей `write_notes`) из ответа. Отказ модели —
    HTTP 200 со `stop_reason: refusal`; ответ без инструмента (текст, обрезка по `max_tokens`) —
    тоже мимо."""
    if data.get("stop_reason") == "refusal":
        raise StylistError("refusal")
    for block in data.get("content") or []:
        if (
            isinstance(block, dict)
            and block.get("type") == "tool_use"
            and block.get("name") in (tool_name, None)
            and isinstance(block.get("input"), dict)
        ):
            return dict(block["input"])
    raise StylistError("no_tool_use")


# ── проверка ответа (§13.3) ───────────────────────────────────────────────────────────────────


def normalize_mood(raw: str) -> str:
    """Одна строка: любые пробелы и переводы строк — один пробел, края обрезаны."""
    return _WS_RE.sub(" ", raw).strip()


def mood_problem(text: str) -> str | None:
    """Код причины, почему фраза не годится, или `None`. Тот же линт, что у подписи поста
    (запрещённые слова, тире, разметка, плейсхолдеры, пустота), плюс: без латиницы и ссылок
    и цифр (`mood_bad_chars`, security M-1/R-1: Telegram делает ссылками домены, включая `.рф`,
    и телефоны), ≤ 8 слов, без восклицаний."""
    problems = placeholders.check_post_text(text)
    if problems:
        return f"mood_{problems[0].code.removeprefix('autopost_')}"
    if _MOOD_BAD_RE.search(text):
        return "mood_bad_chars"
    if "!" in text:
        return "mood_exclamation"
    if len(text.split()) > MOOD_MAX_WORDS or len(text) > MOOD_MAX_CHARS:
        return "mood_too_long"
    return None


@dataclass(frozen=True)
class Validated:
    members: tuple[tuple[LookSlot, ShopProduct], ...]
    mood: str
    why: str | None


def validate(
    answer: Mapping[str, Any], *, pool: Pool, c: Conditions | None, n: int
) -> Validated | str:
    """Ответ модели против жёстких правил. Строка — код причины для `data.stylist.reason`."""
    items = answer.get("items")
    if not isinstance(items, list):
        return "bad_shape"
    if len(items) != n:
        return "n_mismatch"
    picked: list[tuple[LookSlot, ShopProduct]] = []
    ids: set[int] = set()
    for it in items:
        if not isinstance(it, dict):
            return "bad_shape"
        pid, slot_raw = it.get("id"), it.get("slot")
        if isinstance(pid, bool) or not isinstance(pid, int) or not isinstance(slot_raw, str):
            return "bad_shape"
        if pid in ids:
            return "duplicate_id"
        ids.add(pid)
        entry = pool.get(pid)
        if entry is None:
            return "unknown_id"
        prod, group = entry
        slot = GROUP_TO_SLOT.get(group)
        if slot is None or slot.value not in SLOT_NAMES or slot_raw != slot.value:
            return "slot_mismatch"
        picked.append((slot, prod))
    slots = [slot for slot, _p in picked]
    if len(set(slots)) != len(slots):
        return "duplicate_slot"
    has_dress = LookSlot.DRESS in slots
    has_sep = LookSlot.TOP in slots or LookSlot.BOTTOM in slots
    if has_dress and has_sep:
        return "dress_with_separates"
    if not has_dress and not (LookSlot.TOP in slots and LookSlot.BOTTOM in slots):
        return "no_base"
    if len({p.store_id for _s, p in picked}) != len(picked):
        return "duplicate_store"
    if any(not season_ok(p.category_key, c) for _s, p in picked):
        return "season"
    mood_raw = answer.get("mood")
    if not isinstance(mood_raw, str):
        return "mood_bad_shape"
    mood = normalize_mood(mood_raw)
    if (problem := mood_problem(mood)) is not None:
        return problem
    why_raw = answer.get("why")
    why = normalize_mood(why_raw)[:WHY_MAX_CHARS] if isinstance(why_raw, str) else ""
    return Validated(members=tuple(picked), mood=mood, why=why or None)


# ── итог для генератора ───────────────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class StylistOutcome:
    """Что записать в `data.stylist` поста и (при `ok`) какие вещи и настроение брать."""

    model: str
    ok: bool
    reason: str | None = None
    why: str | None = None
    mood: str | None = None
    members: tuple[tuple[LookSlot, ShopProduct], ...] | None = None
    #: Факт токенов — есть, когда провайдер ответил (и выставил счёт), даже если ответ не прошёл.
    usage: Usage | None = None

    def as_data(self) -> dict[str, Any]:
        return {"model": self.model, "ok": self.ok, "reason": self.reason, "why": self.why}


async def pick_look(
    redis: Redis,
    s: Settings,
    *,
    pool: Pool,
    c: Conditions | None,
    n: int,
    weather: Weather,
    features: Mapping[int, ShopProductFeatures],
    store_names: Mapping[int, Sequence[str]],
    recent_moods: Sequence[str] = (),
) -> StylistOutcome:
    """Один запрос на образ (владелец 07.10). Никогда не бросает (tester M-1, security L-1):
    любой сбой, включая исключение, которому нет своего кода, — `ok=False` с причиной, генератор
    собирает образ по правилам. В лог — код причины и класс исключения, не текст: в тексте может
    быть тело ответа или адрес прокси."""
    model = s.autopost_stylist_model
    if not s.autopost_stylist_enabled:
        return StylistOutcome(model, False, "disabled")
    if not s.neuro_api_key:
        return StylistOutcome(model, False, "no_api_key")
    try:
        return await _attempt(
            redis,
            s,
            model=model,
            pool=pool,
            c=c,
            n=n,
            weather=weather,
            features=features,
            store_names=store_names,
            recent_moods=recent_moods,
        )
    except StylistError as exc:
        _log.warning("autopost stylist: call failed (%s)", exc.reason)
        return StylistOutcome(model, False, exc.reason)
    except Exception as exc:  # noqa: BLE001 — запасной путь важнее точного класса
        _log.warning("autopost stylist: unexpected %s, rules fallback", type(exc).__name__)
        return StylistOutcome(model, False, REASON_EXCEPTION)


async def _attempt(
    redis: Redis,
    s: Settings,
    *,
    model: str,
    pool: Pool,
    c: Conditions | None,
    n: int,
    weather: Weather,
    features: Mapping[int, ShopProductFeatures],
    store_names: Mapping[int, Sequence[str]],
    recent_moods: Sequence[str] = (),
) -> StylistOutcome:
    """Сама попытка: пул → потолок → запрос → разбор → проверка. Бросает только то, что ловит
    `pick_look`; `StylistError` несёт готовый код причины."""
    cands = candidates(pool, c, features=features, store_names=store_names)
    if len(cands) < n:
        return StylistOutcome(model, False, "pool_too_small")
    try:
        allowed = await take_autopost_stylist_call(redis, s)
    except Exception as exc:  # noqa: BLE001 — RedisError и всё, что под ним
        # Без потолка платный запрос не делаем: лучше образ по правилам, чем счёт без учёта.
        _log.warning("autopost stylist: cap unavailable (%s), rules fallback", type(exc).__name__)
        return StylistOutcome(model, False, "cap_unavailable")
    if not allowed:
        _log.info("autopost stylist: daily cap reached, rules fallback")
        return StylistOutcome(model, False, "daily_cap")
    body = build_request(
        model,
        build_payload(cands, weather, n=n, recent_moods=recent_moods),
        max_tokens=s.autopost_stylist_max_tokens,
    )
    data = await _post(s, body)
    usage = usage_of(data)
    try:
        answer = parse_response(data)
    except StylistError as exc:
        _log.warning("autopost stylist: unusable response (%s)", exc.reason)
        return StylistOutcome(model, False, exc.reason, usage=usage)
    checked = validate(answer, pool=pool, c=c, n=n)
    if isinstance(checked, str):
        _log.warning("autopost stylist: answer rejected (%s)", checked)
        return StylistOutcome(model, False, checked, usage=usage)
    return StylistOutcome(
        model,
        True,
        why=checked.why,
        mood=checked.mood,
        members=checked.members,
        usage=usage,
    )


# ── подписи к вещам для картинки GPT (§16, владелец 08.10: «вординг через нашего стилиста») ──
#
# Картинку рисует gpt-image, а слова на ней пишет наш стилист: модель-художник плохо сочиняет и
# пишет кириллицу, зато переносит готовую строку буква в букву. Один запрос на образ, итог
# хранится в `data.stylist.notes` поста и повторно не оплачивается (перерисовка берёт готовое).

NOTES_TOOL_NAME = "write_notes"
#: Подпись: 2–5 слов, одна короткая строка рукописным почерком рядом с вещью.
NOTE_MIN_WORDS = 2
NOTE_MAX_WORDS = 5
NOTE_MAX_CHARS = 48

NOTES_TOOL: dict[str, Any] = {
    "name": NOTES_TOOL_NAME,
    "description": "Короткие редакционные подписи к вещам образа дня, по одной на вещь.",
    "strict": True,
    "input_schema": {
        "type": "object",
        "properties": {
            "notes": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "id": {"type": "integer", "description": "id вещи из списка"},
                        "text": {
                            "type": "string",
                            "description": "Подпись к этой вещи: 2–5 слов по-русски, без «!».",
                        },
                    },
                    "required": ["id", "text"],
                    "additionalProperties": False,
                },
            }
        },
        "required": ["notes"],
        "additionalProperties": False,
    },
}

NOTES_SYSTEM_PROMPT = (
    "Ты редактор модной рубрики «Образ дня». Тебе дают погоду, настроение дня и список вещей "
    "образа: у каждой id, категория, название, цвет, материал, принт, силуэт, длина. Напиши к "
    "КАЖДОЙ вещи одну рукописную редакционную подпись, как пометку карандашом на полях.\n"
    "\n"
    "Подпись:\n"
    "- 2–5 слов, по-русски, именительный падеж, без точки в конце, без восклицаний;\n"
    "- про видимое свойство именно этой вещи или её роль в образе: цвет, фактура, крой, длина, "
    "акцент, тепло; например «Фактура и уют», «Широкий силуэт как акцент», «Светлая обувь "
    "освежает образ»;\n"
    "- у разных вещей разные слова: не повторяй одну мысль дважды;\n"
    "- без цен, скидок, призывов купить, без слова «реклама», без слов "
    f"{_banned_words()}, без длинного тире, без латиницы, ссылок, ников, хэштегов, эмодзи и HTML. "
    "Бренды и магазины не называй и не придумывай: их нет во входе;\n"
    "- id бери из списка, по одной подписи на каждый id, ничего не пропускай.\n"
    "\n"
    f"Ответь одним вызовом инструмента {NOTES_TOOL_NAME} и ничем больше."
)


def describe_item(
    prod: ShopProduct, feat: ShopProductFeatures | None, *, drop: Iterable[str] = ()
) -> dict[str, Any]:
    """Вещь для подписи — те же закрытые поля, что у кандидата стилиста (без слота и магазина)."""
    attrs = prod.attrs if isinstance(prod.attrs, dict) else {}
    category = wording.product_word(prod.title, prod.category_key)
    return {
        "id": int(prod.id),
        "category": category,
        "title": clean_title(prod.title, drop=(*drop, prod.vendor or "")) or category,
        "color": garment_color(attrs, feat),
        "materials": list(garment_materials(attrs, feat)),
        "print": _lower(feat.print or feat.text_print) if feat is not None else None,
        "silhouette": _lower(feat.silhouette or feat.text_silhouette) if feat is not None else None,
        "length": _lower(feat.length or feat.text_length) if feat is not None else None,
    }


def build_notes_payload(
    items: Sequence[Mapping[str, Any]],
    *,
    weather_word: str | None,
    feels_like: Mapping[str, int | None],
    mood: str | None,
) -> dict[str, Any]:
    cities = {code: label for code, _city, label in wording.LOOK_CITIES}
    return {
        "weather": {
            "word": weather_word,
            "feels_like_c": {cities.get(k, k): v for k, v in feels_like.items()},
        },
        "mood": mood,
        "items": [dict(it) for it in items],
    }


def build_notes_request(
    model: str, payload: Mapping[str, Any], *, max_tokens: int
) -> dict[str, Any]:
    return {
        "model": model,
        "max_tokens": max_tokens,
        "system": NOTES_SYSTEM_PROMPT,
        "tools": [NOTES_TOOL],
        "tool_choice": {"type": "auto", "disable_parallel_tool_use": True},
        "messages": [
            {"role": "user", "content": json.dumps(payload, ensure_ascii=False, sort_keys=True)}
        ],
    }


def note_problem(text: str) -> str | None:
    """Тот же линт, что у фразы настроения (`mood_problem`), плюс длина подписи: 2–5 слов."""
    problem = mood_problem(text)
    if problem is not None:
        return problem.replace("mood_", "note_", 1)
    words = len(text.split())
    if words < NOTE_MIN_WORDS or words > NOTE_MAX_WORDS or len(text) > NOTE_MAX_CHARS:
        return (
            "note_too_long"
            if words > NOTE_MAX_WORDS or len(text) > NOTE_MAX_CHARS
            else "note_too_short"
        )
    return None


def validate_notes(answer: Mapping[str, Any], ids: Sequence[int]) -> dict[int, str] | str:
    """Подписи модели против правил: ровно по одной на каждый id, каждая проходит линт. Строка —
    код причины. Всё или ничего: без полного набора картинка идёт с `annotations: auto`."""
    raw = answer.get("notes")
    if not isinstance(raw, list):
        return "bad_shape"
    out: dict[int, str] = {}
    for it in raw:
        if not isinstance(it, dict):
            return "bad_shape"
        pid, text_raw = it.get("id"), it.get("text")
        if isinstance(pid, bool) or not isinstance(pid, int) or not isinstance(text_raw, str):
            return "bad_shape"
        if pid not in ids:
            return "unknown_id"
        if pid in out:
            return "duplicate_id"
        text = normalize_mood(text_raw)
        if (problem := note_problem(text)) is not None:
            return problem
        out[pid] = text
    if set(out) != set(ids):
        return "n_mismatch"
    return out


@dataclass(frozen=True)
class NotesOutcome:
    ok: bool
    reason: str | None = None
    notes: dict[int, str] | None = None
    #: Факт токенов — когда провайдер ответил (и выставил счёт), даже если ответ не прошёл.
    usage: Usage | None = None


async def write_notes(
    redis: Redis,
    s: Settings,
    *,
    items: Sequence[Mapping[str, Any]],
    weather_word: str | None,
    feels_like: Mapping[str, int | None],
    mood: str | None,
) -> NotesOutcome:
    """Подписи к вещам одним запросом. Никогда не бросает: любой сбой — `ok=False` с причиной,
    картинка рисуется с `annotations: auto`. Потолок дня общий со стилистом образа."""
    if not s.autopost_stylist_enabled:
        return NotesOutcome(False, "disabled")
    if not s.neuro_api_key:
        return NotesOutcome(False, "no_api_key")
    ids = [int(it["id"]) for it in items]
    if not ids:
        return NotesOutcome(False, "no_items")
    try:
        try:
            allowed = await take_autopost_stylist_call(redis, s)
        except Exception as exc:  # noqa: BLE001 — RedisError и всё, что под ним
            _log.warning("autopost notes: cap unavailable (%s)", type(exc).__name__)
            return NotesOutcome(False, "cap_unavailable")
        if not allowed:
            _log.info("autopost notes: daily cap reached")
            return NotesOutcome(False, "daily_cap")
        body = build_notes_request(
            s.autopost_stylist_model,
            build_notes_payload(items, weather_word=weather_word, feels_like=feels_like, mood=mood),
            max_tokens=s.autopost_stylist_max_tokens,
        )
        data = await _post(s, body)
        usage = usage_of(data)
        try:
            answer = parse_response(data, tool_name=NOTES_TOOL_NAME)
        except StylistError as exc:
            _log.warning("autopost notes: unusable response (%s)", exc.reason)
            return NotesOutcome(False, exc.reason, usage=usage)
        checked = validate_notes(answer, ids)
        if isinstance(checked, str):
            _log.warning("autopost notes: answer rejected (%s)", checked)
            return NotesOutcome(False, checked, usage=usage)
        return NotesOutcome(True, notes=checked, usage=usage)
    except StylistError as exc:
        _log.warning("autopost notes: call failed (%s)", exc.reason)
        return NotesOutcome(False, exc.reason)
    except Exception as exc:  # noqa: BLE001 — запасной путь важнее точного класса
        _log.warning("autopost notes: unexpected %s", type(exc).__name__)
        return NotesOutcome(False, REASON_EXCEPTION)
