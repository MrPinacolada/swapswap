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

§17 (D-181, мода в образе дня): к правилам добавлены справочник стилиста (`HANDBOOK`, константа)
и сезонный гайд из CRM (строка БД, нет активного — промпт без него); у вещи — посадка, стили, вид
материала и тепло (`shop_product_features`, пустые не передаются); в payload — блок `trends` и
`recent_accents`, когда тренды недели есть; в ответе — `accents` (0–2 значения из `trends.in`),
сервер оставляет только те, что есть в тренде недели И у выбранных вещей.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
from collections.abc import Awaitable, Callable, Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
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
from app.services.fashion import trends as fashion_trends
from app.services.fashion import vocab as fashion_vocab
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
_REPEAT_PUNCT_RE = re.compile(r"([,;:])(?:\s*[,;:])+")
_SPACE_BEFORE_PUNCT_RE = re.compile(r"\s+([,;:])")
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
    #: §17.1: посадка, стили, вид материала, тепло — из `shop_product_features`; пустые в
    #: payload не уходят (лишние токены и повод модели додумать).
    fit: str | None = None
    style_tags: tuple[str, ...] = ()
    material_look: str | None = None
    warmth: str | None = None
    #: D-184: скор вещи под знак рубрики (0..1, `zodiac.score`); только у поста рубрики, в
    #: payload идёт лишь когда задан.
    sign_score: float | None = None

    def payload(self) -> dict[str, Any]:
        out: dict[str, Any] = {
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
        if self.fit:
            out["fit"] = self.fit
        if self.style_tags:
            out["style_tags"] = list(self.style_tags)
        if self.material_look:
            out["material_look"] = self.material_look
        if self.warmth:
            out["warmth"] = self.warmth
        if self.sign_score is not None:
            out["sign_score"] = self.sign_score
        return out


@dataclass(frozen=True)
class Weather:
    """Погода для стилиста: «ощущается как» по трём городам, слово, дождь/снег, дата."""

    day: date
    feels_like: Mapping[str, int | None]
    word: str | None
    rain: bool
    snow: bool
    #: Слово погоды по городам, когда она в городах разная (владелец 10.10: «облачно» по
    #: большинству, а в Казани ясно): стилист и подписи не пишут про морось всем трём.
    by_city: Mapping[str, str] = field(default_factory=dict)

    @classmethod
    def build(
        cls,
        *,
        day: date,
        temps: Mapping[str, int | None],
        conditions: Mapping[str, str] | Sequence[str],
        c: Conditions,
    ) -> Weather:
        if isinstance(conditions, Mapping):
            word = wording.weather_word(list(conditions.values()))
            by_city = wording.split_weather(conditions) or {}
        else:
            word = wording.weather_word(list(conditions))
            by_city = {}
        return cls(
            day=day,
            feels_like=dict(temps),
            word=word,
            rain=raining(c),
            snow=c.snow,
            by_city=by_city,
        )

    def payload(self) -> dict[str, Any]:
        cities = {code: label for code, _city, label in wording.LOOK_CITIES}
        out: dict[str, Any] = {
            "feels_like_c": {cities.get(k, k): v for k, v in self.feels_like.items()},
            "word": self.word,
            "rain": self.rain,
            "snow": self.snow,
        }
        if self.by_city:
            out["word_by_city"] = {cities.get(k, k): v for k, v in self.by_city.items()}
        return out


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
    # После вырезания латиницы остаются хвосты «женская , , Черный» (16.10, payload картинки):
    # повторы запятых схлопываем, пробел перед запятой убираем.
    text = _WS_RE.sub(" ", text)
    text = _REPEAT_PUNCT_RE.sub(r"\1", text)
    text = _SPACE_BEFORE_PUNCT_RE.sub(r"\1", text)
    text = _EDGE_PUNCT_RE.sub("", text).strip()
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
    # Код цвета фида («1261») словом не является: в payload стилиста и картинки он только
    # сбивает модель (16.10, джинсы FinnFlare с `color: "1261"`).
    if not any(ch.isalpha() for ch in cleaned):
        return None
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
        fit=_lower(feat.fit or feat.text_fit) if feat is not None else None,
        style_tags=tuple(t.lower() for t in (feat.style_tags or []) if isinstance(t, str) and t)
        if feat is not None
        else (),
        material_look=_lower(feat.material_look) if feat is not None else None,
        warmth=_lower(feat.warmth) if feat is not None else None,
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
    scores: Mapping[int, float] | None = None,
) -> list[Candidate]:
    """Пул после сезонного правила, в порядке id (запрос воспроизводим). `scores` (D-184) — скор
    вещи под знак, уходит модели полем `sign_score`."""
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
            if scores is not None:
                cand = replace(cand, sign_score=round(float(scores.get(pid, 0.0)), 2))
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


#: D-184: закрытый список ключей блока `zodiac` в payload — характер и вкус знака из профиля,
#: ничего про человека (тест держит).
ZODIAC_KEYS = frozenset(
    {
        "sign",
        "name",
        "archetype",
        "palette_words",
        "neutrals",
        "materials",
        "style",
        "avoid",
        "hero_rule",
    }
)


def zodiac_block(p: Any) -> dict[str, str]:
    """Блок `zodiac` из профиля знака (`zodiac.Profile`): слова для модели, не коды."""
    return {
        "sign": str(p.key),
        "name": str(p.name),
        "archetype": str(p.archetype),
        "palette_words": str(p.words.colors),
        "neutrals": str(p.words.neutrals),
        "materials": str(p.words.materials),
        "style": str(p.words.style),
        "avoid": str(p.words.avoid),
        "hero_rule": str(p.hero_rule),
    }


def build_payload(
    cands: Sequence[Candidate],
    weather: Weather,
    *,
    n: int,
    recent_moods: Sequence[str] = (),
    trends: Mapping[str, Any] | None = None,
    recent_accents: Sequence[Mapping[str, str]] = (),
    zodiac: Mapping[str, str] | None = None,
) -> dict[str, Any]:
    """Пользовательское сообщение: дата, погода, правила, вещи, прежние фразы настроения (их и
    их начало повторять нельзя). §17: `trends` и `recent_accents` — только когда тренды недели
    есть; без них payload прежний. D-184: `zodiac` — блок знака у поста рубрики (у вещей тогда
    `sign_score`). Ключей сверх этих нет — тест."""
    out: dict[str, Any] = {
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
    if trends:
        out["trends"] = dict(trends)
        out["recent_accents"] = [dict(a) for a in recent_accents]
    if zodiac:
        out["zodiac"] = {k: zodiac[k] for k in sorted(ZODIAC_KEYS) if k in zodiac}
    return out


# ── промпт и инструмент ───────────────────────────────────────────────────────────────────────

TOOL_NAME = "compose_look"


def tool(zodiac: bool = False) -> dict[str, Any]:
    """Инструмент `compose_look`. D-184: у рубрики знака обязательное поле `hero_id` — вещь, по
    которой узнаётся знак; у образа дня схема прежняя (`TOOL`)."""
    properties: dict[str, Any] = {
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
        # §17.1: какие значения из `trends.in` заложены в образ (0–2). Пусто, если блока
        # `trends` нет или акцент не взят; лишнее сервер молча отбрасывает.
        "accents": {
            "type": "array",
            "description": "Акценты из trends.in, которые есть в образе: 0, 1 или 2.",
            "items": {
                "type": "object",
                "properties": {
                    "axis": {"type": "string", "enum": list(fashion_vocab.AXES)},
                    "value": {"type": "string"},
                },
                "required": ["axis", "value"],
                "additionalProperties": False,
            },
        },
    }
    required = ["items", "mood", "why", "accents"]
    description = (
        "Образ дня из вещей каталога (ровно rules.n вещей, по одной на слот) и фраза настроения "
        "для подписи."
    )
    if zodiac:
        properties["hero_id"] = {
            "type": "integer",
            "description": "id вещи образа, по которой узнаётся знак (из items, одна).",
        }
        required.append("hero_id")
        description = (
            "Образ в духе знака зодиака из вещей каталога (ровно rules.n вещей, по одной на "
            "слот), вещь-hero и фраза настроения для подписи."
        )
    return {
        "name": TOOL_NAME,
        "description": description,
        # `strict`: вход инструмента приходит ровно по схеме — лишних ключей и чужих типов не
        # бывает; правила, которых схема не выразит (сезон, магазины), проверяет `validate`.
        "strict": True,
        "input_schema": {
            "type": "object",
            "properties": properties,
            "required": required,
            "additionalProperties": False,
        },
    }


TOOL: dict[str, Any] = tool(False)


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
    # Владелец 10.10: mood «чаще всего супер странный» («Вельвет цвета мха выходит гулять под
    # морось»): требование каждый день нового строя толкало модель в метафоры. Владелец 12.10:
    # «mood всё ещё пишется с погодой, надо мини тёплые комплименты, как она будет выглядеть в
    # этом». Погода живёт в строке над вещами, mood — про неё и образ.
    "mood: подпись под заголовком постера и первая строка поста. Одна тёплая фраза до 8 слов, "
    "мини-комплимент читательнице: как она будет выглядеть или чувствовать себя в этом образе. "
    "На «ты», в женском роде. Про неё и образ, а не про погоду: ни слова о погоде, небе, "
    "осадках и температуре, погода уже есть в строке над вещами. Можно опереться на одну вещь "
    "или приём образа. Комплимент про то, как она выглядит в образе (собранно, легко, мягко, "
    "дорого, ярко, спокойно), а не про тело, фигуру, вес или возраст. Без лести и пафоса, без "
    "«идеально», «богиня», «must have». Обычные слова, без метафор, олицетворений и поэзии.\n"
    "Так хорошо: «В этом жакете ты выглядишь собранно и легко»; «Бордовый тебе к лицу, носи его "
    "смело»; «Мягкий трикотаж сделает тебя ещё уютнее»; «Выглядишь дорого и совсем без усилий».\n"
    "Так плохо: «Сыро и холодно, поэтому слой и закрытые сапоги» (про погоду); «Вельвет цвета мха "
    "выходит гулять под морось» (олицетворение); «В этих брюках ты будешь стройнее» (про фигуру); "
    "«Ты просто богиня» (лесть, без образа).\n"
    "Примеры не повторяй дословно. В avoid_moods лежат фразы прошлых дней: не повторяй их и не "
    "начинай так же, как вчерашняя. Без цифр, без "
    "восклицательных знаков, без призывов купить, без "
    f"цен и скидок, без слова «реклама», без слов {_banned_words()}, без длинного тире, без "
    "латиницы, ссылок, ников и хэштегов, без эмодзи и HTML. Бренды и магазины не называй и не "
    "придумывай: их нет во входе.\n"
    "\n"
    "why: одна короткая фраза для модератора, почему эти вещи вместе.\n"
    "\n"
    "accents: значения из trends.in, которые ты заложил в образ (axis и value как в trends), "
    "не больше двух; если блока trends нет или акцента нет, пустой список.\n"
    "\n"
    f"Ответь одним вызовом инструмента {TOOL_NAME} и ничем больше."
)

#: §17.1, справочник стилиста (часть А черновика `stylist-handbook-draft.md`, владелец 09.10).
#: Константа в коде, меняется редко. Без длинного тире (модель его повторяет; тест) и без слов
#: из запретного списка подписи. Коды признаков вещи даны в скобках, как они приходят во входе.
HANDBOOK = (
    "Справочник стилиста.\n"
    "\n"
    "1. Повод и характер.\n"
    "- Сначала реши повод дня: город и дела, офис, выходной, вечер. Все вещи образа из одного "
    "повода. Не смешивай спорт с офисом и вечернее с повседневным, кроме одного осознанного "
    "приёма (п. 6).\n"
    "- Опирайся на style_tags: у образа один ведущий стиль, вторым может быть близкий ему "
    "(casual и classic, classic и romantic, casual и sporty). Три разных стиля в одном образе "
    "не бывает.\n"
    "\n"
    "2. Цвет.\n"
    "- Схема по умолчанию: база и один акцент. База: чёрный, белый, молочный, серый, бежевый, "
    "кэмел, коричневый, тёмно-синий, деним. Акцент: одна вещь яркого или глубокого цвета.\n"
    "- Двух акцентных вещей разных цветов не бывает; акцентный цвет можно повторить вторым "
    "предметом только в той же гамме (бордовый свитер и бордовые ботинки).\n"
    "- Тон в тон (одна гамма разной светлоты и фактуры) сильный приём: молочный, бежевый и "
    "кэмел; серый и графит; шоколад и карамель.\n"
    "- Холодный серый с тёплым кэмелом держится, только если третья вещь их связывает (деним, "
    "чёрный, белый).\n"
    "- Чёрный с тёмно-синим и чёрный с коричневым можно, если это разные фактуры и одна вещь "
    "явно главная.\n"
    "- Принт не больше одного на образ. С принтом остальные вещи однотонные, в цветах принта или "
    "нейтральные.\n"
    "\n"
    "3. Пропорции и силуэт.\n"
    "- Объём на одном этаже: оверсайз верх (fit oversize или loose) к узкому или прямому низу; "
    "широкий низ (silhouette wide, flare, puffy, длина maxi) к приталенному или короткому верху. "
    "Объём сверху и снизу сразу допустим только под длинной верхней одеждой.\n"
    "- Укороченная куртка подходит к любым брюкам и к миди; длинное пальто к прямым или широким "
    "брюкам, к миди и макси, пальто длиннее юбки. Мини с длинным пальто только с закрытой высокой "
    "обувью.\n"
    "- К платью укороченная или прямая верхняя одежда; к объёмному платью лаконичная обувь.\n"
    "\n"
    "4. Фактуры и сезон.\n"
    "- В образе 2 или 3 разные фактуры: трикотаж, деним и кожа; шерсть, сатин и замша.\n"
    "- Фактура по погоде: в холод и ветер шерсть, плотный трикотаж, стёганое, овчина, кожа; в "
    "межсезонье деним, кожа, замша, тренчевая ткань; сатин и шёлк в холод только под тёплым "
    "слоем. Замша и светлая гладкая кожа в дождь и снег нет.\n"
    "- warmth вещей образа согласованы между собой и с погодой: тёплое пальто с лёгким "
    "сарафаном нет, пуховик с босоножками нет.\n"
    "\n"
    "5. Обувь.\n"
    "- Обувь замыкает образ и задаёт повод: кроссовки и кеды делают проще, лоферы и ботильоны на "
    "каблуке собраннее, грубые ботинки добавляют характер.\n"
    "- Цвет обуви из базы образа или повтор акцента; светлая обувь осенью только в сухой день.\n"
    "- К широким и длинным брюкам обувь, которую штанина не прячет целиком (ботинки, лоферы, "
    "ботильоны); к миди сапоги или ботильоны, чтобы в холод между юбкой и обувью не было "
    "большого открытого участка.\n"
    "\n"
    "6. Один приём на образ, необязательно.\n"
    "- Можно один неочевидный ход, если он не ломает правила выше: кроссовки к платью или юбке "
    "днём, грубые ботинки к романтичному платью, жакет мужского кроя к сатину, монохром в разных "
    "фактурах. Не больше одного.\n"
    "\n"
    "7. Чего не делать.\n"
    "- Два объёма без верхней одежды, два принта, два разных акцента.\n"
    "- Вещь из другого сезона ради цвета.\n"
    "- Схему прошлых дней: если вчера был тон в тон, сегодня акцент или контраст.\n"
    "- Вещь ради тренда, которая не сочетается с остальными: сочетаемость важнее тренда.\n"
    "\n"
    "8. Как использовать тренды.\n"
    "- Блок trends во входе: мягкие предпочтения недели. Сначала собери образ, который хорошо "
    "сочетается и подходит к погоде. Потом, если это не ухудшает сочетаемость, сделай один, "
    "максимум два акцента из trends.in, предпочитая больший weight; не повторяй акцент из "
    "recent_accents, если есть другой подходящий. Избегай trends.out, но не ценой хорошего "
    "образа.\n"
    "- Трендовой должна быть одна вещь, остальное спокойная база.\n"
    "- Взятые акценты перечисли в accents; в why напиши, какой акцент из trends использован или "
    "почему ни одного.\n"
    "- В mood слова «тренд», «модно», «в моде» не используй.\n"
)


#: D-184 (§18.4 п.3): правила рубрики знака поверх правил образа дня. Без длинного тире и без
#: гороскопных слов (линт `placeholders.ZODIAC_BANNED_STEMS` держит тест): модель повторяет то,
#: что видит в промпте.
ZODIAC_PROMPT = (
    "Рубрика «образ для знака зодиака». Во входе блок zodiac: ключ и имя знака, archetype "
    "(характер и вкус в одежде), palette_words (фирменные цвета знака), neutrals (допустимая "
    "база: белый, серый и т.п.), materials, style, avoid (чего в образе знака не бывает) и "
    "hero_rule (какая вещь делает знак узнаваемым). У каждой вещи sign_score от 0 до 1: "
    "насколько она в духе знака по цвету, фактуре и стилю.\n"
    "- Собери образ в духе знака: одна вещь hero, по которой знак узнаётся (hero_rule), "
    "остальные спокойная база под неё. Верни её id в hero_id; hero_id обязан быть одним из "
    "items.\n"
    "- hero ОБЯЗАТЕЛЬНО в одном из цветов palette_words (поле color вещи): подпись под постом "
    "называет эти цвета, и образ, где их нет ни на одной вещи, читается как ошибка. Лучше две "
    "вещи в цветах знака; остальное база из neutrals или спокойные нейтральные тона. Нет ни "
    "одной вещи в цветах знака в списке: честно скажи об этом в why и выбери hero ближайшего "
    "тона.\n"
    "- Предпочитай вещи с высоким sign_score; hero выбирай среди самых высоких. Вещи, "
    "подходящие под avoid, не бери.\n"
    "- Погода и сочетаемость важнее знака: сначала образ должен быть носибельным сегодня.\n"
    "- mood: одна тёплая фраза о ней в образе знака, как у образа дня (до 8 слов, на «ты», про "
    "то, как она выглядит в этом образе). Это не гороскоп: без предсказаний и обещаний, без "
    "слов «гороскоп», «прогноз», «судьба», «удача», «асцендент», «ретроград», без оборотов "
    "«ждёт тебя» и «звёзды говорят». Только характер, вкус и одежда. Знак называть можно.\n"
)


def system_prompt(guide: str | None = None, *, zodiac: bool = False) -> str:
    """Правила + справочник (§17.1) + сезонный гайд из CRM, если он есть. Гайд пишет владелец;
    длинные тире в нём меняем на короткие, чтобы модель не переняла знак в фразу настроения.
    `zodiac` (D-184) добавляет правила рубрики знака."""
    parts = [SYSTEM_PROMPT, HANDBOOK]
    if zodiac:
        parts.append(ZODIAC_PROMPT)
    if guide and guide.strip():
        clean = guide.strip().replace(placeholders.EM_DASH, "-")
        # Владелец 10.10: «выходит не очень модно» — гайд не справка, а ориентир вкуса.
        parts.append(
            "Сезонный гайд (направления сезона, не данные продаж). Это главный ориентир вкуса: "
            "из нескольких подходящих по погоде и сочетаемости вариантов выбирай тот, что ближе "
            "к гайду; хотя бы одна вещь образа должна отвечать гайду, если такая есть в списке; "
            f"в why напиши, что из гайда взято.\n{clean}\n"
        )
    return "\n".join(parts)


def build_request(
    model: str,
    payload: Mapping[str, Any],
    *,
    max_tokens: int,
    guide: str | None = None,
    zodiac: bool = False,
) -> dict[str, Any]:
    """Тело `POST /v1/messages`. Форму ответа держит `strict`-схема инструмента; принудительный
    выбор инструмента (`tool_choice: tool|any`) не используется — у claude-opus-5-5 он отвечает
    400, и `auto` с просьбой в системном промпте работает у всех моделей одинаково. `max_tokens`
    — `Settings.autopost_stylist_max_tokens`, потолок хвоста счёта (tester L-2). `zodiac` —
    инструмент с `hero_id` и правила рубрики (D-184)."""
    return {
        "model": model,
        "max_tokens": max_tokens,
        "system": system_prompt(guide, zodiac=zodiac),
        "tools": [tool(zodiac)],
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


#: Небо и осадки в mood при разной погоде в городах (владелец 10.10): такая фраза верна лишь
#: для одного города. Температурные слова («прохладно») не ловим: «Прохладно с утра» при +9 и
#: +17 владелец счёл нормой.
MOOD_SKY_RE = re.compile(
    r"дожд|морос|ливн|снег|снеж|слякот|\bясн|солн|пасмур|облач|туман|гроз|\bсыро\b|сыр(?:ой|ая|ые)\b|мокр"
)


def mood_mentions_sky(text: str) -> bool:
    return MOOD_SKY_RE.search(text.lower()) is not None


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
    #: `None` — фраза отброшена мягким стражем (небо при разной погоде): вещи остаются, подпись
    #: берётся из шаблона без `{{mood}}`.
    mood: str | None
    why: str | None
    accents: tuple[tuple[str, str], ...] = ()
    #: D-184: вещь, по которой узнаётся знак, и кто её назначил: `stylist` (ответ модели прошёл
    #: порог) или `server` (вещь образа с максимальным скором не ниже порога).
    hero_id: int | None = None
    hero_source: str | None = None


#: Источники hero-вещи (`data.zodiac.hero_source`).
HERO_STYLIST, HERO_SERVER, HERO_RULES = "stylist", "server", "rules"


def pick_hero(
    raw: Any,
    members: Sequence[tuple[LookSlot, ShopProduct]],
    scores: Mapping[int, float],
    hero_min: float,
    palette: Collection[int] | None = None,
) -> tuple[int, str] | None:
    """`hero_id` ответа, если он из образа, его скор не ниже `hero_min` и он в цвете знака
    (`palette` — id вещей пула в фирменных цветах; владелец 16.10); иначе такая же вещь образа с
    максимальным скором (`server`); нет такой — `None` (ответ отклоняется)."""
    ids = [int(p.id) for _s, p in members if palette is None or int(p.id) in palette]
    if isinstance(raw, int) and not isinstance(raw, bool) and raw in ids:
        if scores.get(raw, 0.0) >= hero_min:
            return raw, HERO_STYLIST
    best = max(ids, key=lambda pid: (scores.get(pid, 0.0), -pid), default=None)
    if best is not None and scores.get(best, 0.0) >= hero_min:
        return best, HERO_SERVER
    return None


def filter_accents(
    raw: Any,
    *,
    trends_in: frozenset[tuple[str, str]],
    members: Sequence[tuple[LookSlot, ShopProduct]],
    features: Mapping[int, ShopProductFeatures],
) -> tuple[tuple[str, str], ...]:
    """§17.1: акценты ответа против тренда недели и выбранных вещей. Оставляет только пары (ось,
    КОД), которые есть в `trends.in` И хотя бы у одной вещи образа; не больше двух, без дублей.
    Кривые элементы молча отбрасываются: акценты мягкие, образ из-за них не бракуется."""
    if not trends_in or not isinstance(raw, list):
        return ()
    have: set[tuple[str, str]] = set()
    for _slot, prod in members:
        have |= fashion_vocab.item_values(features.get(int(prod.id)))
    out: list[tuple[str, str]] = []
    for a in raw:
        if not isinstance(a, dict):
            continue
        axis, value = a.get("axis"), a.get("value")
        if not isinstance(axis, str) or not isinstance(value, str):
            continue
        pair = (axis, value.strip().upper())
        if pair in trends_in and pair in have and pair not in out:
            out.append(pair)
        if len(out) >= MAX_ACCENTS:
            break
    return tuple(out)


#: Не больше стольких акцентов на образ (`trends.max_accents_per_look`).
MAX_ACCENTS = 2


def validate(
    answer: Mapping[str, Any],
    *,
    pool: Pool,
    c: Conditions | None,
    n: int,
    trends_in: frozenset[tuple[str, str]] = frozenset(),
    features: Mapping[int, ShopProductFeatures] | None = None,
    weather_split: bool = False,
    zodiac_scores: Mapping[int, float] | None = None,
    hero_min: float | None = None,
    zodiac_palette: Collection[int] | None = None,
) -> Validated | str:
    """Ответ модели против жёстких правил. Строка — код причины для `data.stylist.reason`.
    `weather_split` — погода в городах разная: mood про небо и осадки отбрасывается мягко.
    D-184: с `zodiac_scores` проверяется `hero_id` (нет годной hero в цвете знака из
    `zodiac_palette` — `no_hero`), а фраза с основами гороскопа снимается мягко, как небо."""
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
    hero: tuple[int, str] | None = None
    if zodiac_scores is not None:
        hero = pick_hero(
            answer.get("hero_id"), picked, zodiac_scores, hero_min or 0.0, palette=zodiac_palette
        )
        if hero is None:
            return "no_hero"
    mood_raw = answer.get("mood")
    if not isinstance(mood_raw, str):
        return "mood_bad_shape"
    mood: str | None = normalize_mood(mood_raw)
    if mood is not None and (problem := mood_problem(mood)) is not None:
        return problem
    if mood is not None and weather_split and mood_mentions_sky(mood):
        # Мягко: образ стилиста остаётся, без фразы (ответ оплачен, вещи подобраны верно).
        _log.info("autopost stylist: mood dropped, sky words with split weather")
        mood = None
    if mood is not None and zodiac_scores is not None and placeholders.zodiac_banned(mood):
        # D-184: гороскопная фраза снимается так же мягко: образ остаётся, шаблон без `{{mood}}`.
        _log.info("autopost stylist: mood dropped, horoscope words in zodiac look")
        mood = None
    why_raw = answer.get("why")
    why = normalize_mood(why_raw)[:WHY_MAX_CHARS] if isinstance(why_raw, str) else ""
    accents = filter_accents(
        answer.get("accents"), trends_in=trends_in, members=picked, features=features or {}
    )
    return Validated(
        members=tuple(picked),
        mood=mood,
        why=why or None,
        accents=accents,
        hero_id=hero[0] if hero else None,
        hero_source=hero[1] if hero else None,
    )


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
    #: §17.1: акценты из `trends.in` после серверной проверки. `None` — блока `trends` в запросе
    #: не было (тогда и ключа `accents` в `data.stylist` нет).
    accents: tuple[tuple[str, str], ...] | None = None
    #: D-184: hero-вещь рубрики и её источник; в `data.stylist` не дублируются (они в
    #: `data.zodiac`).
    hero_id: int | None = None
    hero_source: str | None = None

    def as_data(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "model": self.model,
            "ok": self.ok,
            "reason": self.reason,
            "why": self.why,
        }
        if self.accents is not None:
            out["accents"] = [{"axis": a, "value": v} for a, v in self.accents]
        return out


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
    trends: Mapping[str, Any] | None = None,
    recent_accents: Sequence[Mapping[str, str]] = (),
    guide: str | None = None,
    zodiac: Mapping[str, str] | None = None,
    zodiac_scores: Mapping[int, float] | None = None,
    hero_min: float | None = None,
    zodiac_palette: Collection[int] | None = None,
) -> StylistOutcome:
    """Один запрос на образ (владелец 07.10). Никогда не бросает (tester M-1, security L-1):
    любой сбой, включая исключение, которому нет своего кода, — `ok=False` с причиной, генератор
    собирает образ по правилам. В лог — код причины и класс исключения, не текст: в тексте может
    быть тело ответа или адрес прокси. D-184: `zodiac` (блок знака), `zodiac_scores` (скор вещей
    пула) и `hero_min` — у поста рубрики; ответ без годной hero-вещи отклоняется (`no_hero`)."""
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
            trends=trends,
            recent_accents=recent_accents,
            guide=guide,
            zodiac=zodiac,
            zodiac_scores=zodiac_scores,
            hero_min=hero_min,
            zodiac_palette=zodiac_palette,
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
    trends: Mapping[str, Any] | None = None,
    recent_accents: Sequence[Mapping[str, str]] = (),
    guide: str | None = None,
    zodiac: Mapping[str, str] | None = None,
    zodiac_scores: Mapping[int, float] | None = None,
    hero_min: float | None = None,
    zodiac_palette: Collection[int] | None = None,
) -> StylistOutcome:
    """Сама попытка: пул → потолок → запрос → разбор → проверка. Бросает только то, что ловит
    `pick_look`; `StylistError` несёт готовый код причины."""
    is_zodiac = zodiac is not None
    cands = candidates(
        pool,
        c,
        features=features,
        store_names=store_names,
        scores=zodiac_scores if is_zodiac else None,
    )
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
        build_payload(
            cands,
            weather,
            n=n,
            recent_moods=recent_moods,
            trends=trends,
            recent_accents=recent_accents,
            zodiac=zodiac,
        ),
        max_tokens=s.autopost_stylist_max_tokens,
        guide=guide,
        zodiac=is_zodiac,
    )
    data = await _post(s, body)
    usage = usage_of(data)
    try:
        answer = parse_response(data)
    except StylistError as exc:
        _log.warning("autopost stylist: unusable response (%s)", exc.reason)
        return StylistOutcome(model, False, exc.reason, usage=usage)
    trends_in = fashion_trends.in_pairs(trends)
    checked = validate(
        answer,
        pool=pool,
        c=c,
        n=n,
        trends_in=trends_in,
        features=features,
        # Владелец 12.10: mood не про погоду вообще, поэтому небо и осадки снимаются всегда,
        # а не только при разной погоде в городах (мягко: образ остаётся, фразы нет).
        weather_split=True,
        zodiac_scores=(zodiac_scores or {}) if is_zodiac else None,
        hero_min=hero_min,
        zodiac_palette=zodiac_palette if is_zodiac else None,
    )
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
        accents=checked.accents if trends else None,
        hero_id=checked.hero_id,
        hero_source=checked.hero_source,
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
    "- у разных вещей разные слова: не повторяй одну мысль дважды; на постере подписи разные "
    "по мысли: одна про цвет, другая про фактуру, третья про крой или длину, четвёртая про роль "
    "в образе;\n"
    # Владелец 10.10: «постоянно вижу „Стёганое тепло с мехом“ для курток».
    "- в avoid_notes подписи прошлых дней: не повторяй ни их, ни их строй; для похожих вещей "
    "(куртка, пуховик, ботинки) каждый день другой угол: не всегда тепло и мех, а крой, длина, "
    "цвет, деталь, фактура или повод;\n"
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


#: Подписи последних образов — модели в `avoid_notes` (владелец 10.10: одни и те же слова у
#: курток). Постов назад и строк в списке.
RECENT_NOTES_POSTS = 10
RECENT_NOTES_MAX = 30


def build_notes_payload(
    items: Sequence[Mapping[str, Any]],
    *,
    weather_word: str | None,
    feels_like: Mapping[str, int | None],
    mood: str | None,
    recent_notes: Sequence[str] = (),
) -> dict[str, Any]:
    cities = {code: label for code, _city, label in wording.LOOK_CITIES}
    return {
        "weather": {
            "word": weather_word,
            "feels_like_c": {cities.get(k, k): v for k, v in feels_like.items()},
        },
        "mood": mood,
        "avoid_notes": list(recent_notes)[:RECENT_NOTES_MAX],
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
    recent_notes: Sequence[str] = (),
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
            build_notes_payload(
                items,
                weather_word=weather_word,
                feels_like=feels_like,
                mood=mood,
                recent_notes=recent_notes,
            ),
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
