"""Разбор поискового запроса в лентах магазинов (02.10.2026,
`docs/research/shop-search-2026-10-02/04-architecture.md` §3).

«джинсы с принтом до 3000» → категория `BOTTOMS_JEANS`, ось принта `PRINT`, потолок цены 3000;
«красное платье 44» → семья цвета `RED`, категория, размер `APPAREL_44`; остаток слов
(«заплатками») уходит в `to_tsquery('russian', …)` по `shop_products.search_tsv`. На запросе
текст каталога не читается: всё, что парсер вытащил, становится структурным WHERE по
индексированным колонкам (`shop_service._filter_where`).

Морфология — стеммером Postgres (`ts_lexize('russian_stem', …)`), без новой зависимости:
`SHOP_TITLE_LEXICON` держит только именительный падеж («джинсы»), а человек пишет «джинсов»,
«кедах», «платьев». Индекс «стем → значение» строится при первом запросе одним SQL по всем
формам лексиконов и живёт в процессе. Короткие стемы («пол» от «поло», «бод» от «боди»)
матчатся только точной формой: по стему они поймали бы «половина» и «бодрый». Коллизия стемов
двух атомиков — предупреждение в лог и стем выбрасывается (точные формы остаются), а не падение
запроса.

Отрицание («без принта», «не чёрное») снимает ближайшую ось: FTS выбрасывает «без» как
стоп-слово и теряет его. Числа: «до 3000», «3 тыс», «3000 ₽» — потолок цены; голое число в
шкале выбранной категории — размер; иначе слово остаётся как есть (чип-цитата).
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from typing import Final

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.enums import ItemSize, SizeScale
from app.services import shop_attr_lexicon as lex
from app.services import shop_color_map
from app.services.category_service import ATOMIC_LABEL_LEXICON
from app.shop.connectors.base import ATOMIC_SIZE_SCALE, SHOP_TITLE_LEXICON, tokens

_log = logging.getLogger("swap.shop.search")

#: Короче этого стем не матчится по стему, только точной формой («кед» от «кеды» ещё можно,
#: двухбуквенных стемов словарь не знает).
MIN_STEM_LEN: Final = 3
#: Стемы, которые совпадают с обычными словами и матчатся только точной формой: «пол» это
#: «поло», но и «пол», «полы».
_EXACT_ONLY_STEMS: Final[frozenset[str]] = frozenset({"пол", "бод", "топ", "мом"})
#: Префикс `:*` в tsquery только у токенов от этой длины: «топ:*» зацепил бы «топлёный».
MIN_PREFIX_LEN: Final = 5
#: Потолок токенов запроса: длиннее — хвост отбрасывается (защита парсера и tsquery).
MAX_TOKENS: Final = 12
MAX_QUERY_CHARS: Final = 120

# Служебные слова запроса, которые ни в одну ось не идут и в остаток не попадают.
_STOP: Final[frozenset[str]] = frozenset(
    {
        "с",
        "со",
        "и",
        "в",
        "во",
        "на",
        "для",
        "из",
        "под",
        "по",
        "а",
        "у",
        "к",
        "о",
        "об",
        "от",
        "же",
    }
)
_PRICE_LEAD: Final[frozenset[str]] = frozenset({"до", "дешевле", "максимум", "не"})
_PRICE_UNITS: Final[frozenset[str]] = frozenset({"р", "руб", "рублей", "рубля", "₽", "rub"})
_THOUSANDS: Final[frozenset[str]] = frozenset({"тыс", "тысяч", "тысячи", "к", "k"})
_NUM_RE: Final = re.compile(r"^\d{1,7}$")
_RUB_RE: Final = re.compile(r"^(\d{1,7})(р|руб|₽)$")
# «10к», «5тыс» одним токеном (`tokens()` не режет буквы от цифр).
_THOUSANDS_RE: Final = re.compile(r"^(\d{1,4})(к|k|тыс|тысяч)$")

_KIND_ATOMIC: Final = "atomic"
_KIND_COLOR: Final = "color"


@dataclass(frozen=True)
class ParsedQuery:
    """Что парсер понял. Пустые поля — ось не упоминалась."""

    category_keys: tuple[str, ...] = ()
    colors: tuple[str, ...] = ()
    print: tuple[str, ...] = ()
    fit: tuple[str, ...] = ()
    silhouette: tuple[str, ...] = ()
    length: tuple[str, ...] = ()
    price_max: int | None = None
    sizes: tuple[ItemSize, ...] = ()
    # Слова, которые ни одна ось не узнала: уходят в `search_tsv` и остаются чипом-цитатой.
    rest: tuple[str, ...] = ()
    # Оси, которые человек снял словом «без» / «не»: `{"print": ("PRINT",)}`.
    negated: dict[str, tuple[str, ...]] = field(default_factory=dict)

    @property
    def empty(self) -> bool:
        return not (
            self.category_keys
            or self.colors
            or self.print
            or self.fit
            or self.silhouette
            or self.length
            or self.price_max is not None
            or self.sizes
            or self.rest
        )


@dataclass
class StemIndex:
    """«стем → (вид, значение)» по формам лексиконов; `exact` — формы, которые матчатся только
    целиком (короткие стемы и формы, чей стем столкнулся с чужим)."""

    by_stem: dict[str, tuple[str, str]]
    exact: dict[str, tuple[str, str]]


_index: StemIndex | None = None


def _forms() -> dict[str, tuple[str, str]]:
    """Все формы, которым нужен стем: атомики (оба лексикона) и русские слова цвета."""
    out: dict[str, tuple[str, str]] = {}
    for lexicon in (ATOMIC_LABEL_LEXICON, SHOP_TITLE_LEXICON):
        for atomic, forms in lexicon.items():
            for form in forms:
                out[form.lower().replace("ё", "е")] = (_KIND_ATOMIC, atomic)
    for word, family in shop_color_map.russian_words().items():
        if " " not in word:
            out.setdefault(word, (_KIND_COLOR, family))
    return out


async def stems_of(session: AsyncSession, words: list[str]) -> list[str | None]:
    """`ts_lexize('russian_stem', w)` по списку одним запросом; None — стеммер слова не знает."""
    if not words:
        return []
    rows = (
        await session.execute(
            text(
                "SELECT w, ts_lexize('russian_stem', w) AS stem "
                "FROM unnest(CAST(:words AS text[])) AS w"
            ),
            {"words": list(words)},
        )
    ).all()
    got = {str(word): (str(stem[0]) if stem else None) for word, stem in rows}
    return [got.get(word) for word in words]


async def stem_index(session: AsyncSession) -> StemIndex:
    """Индекс строится один раз на процесс (первый запрос), дальше читается из памяти."""
    global _index  # noqa: PLW0603 — кэш процесса, как `_token_index` у коннекторов
    if _index is not None:
        return _index
    forms = _forms()
    words = sorted(forms)
    stems = await stems_of(session, words)
    by_stem: dict[str, tuple[str, str]] = {}
    exact: dict[str, tuple[str, str]] = {}
    clashed: set[str] = set()
    for word, stem in zip(words, stems, strict=True):
        target = forms[word]
        if stem is None or len(stem) < MIN_STEM_LEN or stem in _EXACT_ONLY_STEMS:
            exact[word] = target
            continue
        prev = by_stem.get(stem)
        if prev is not None and prev != target:
            clashed.add(stem)
            exact[word] = target
            continue
        by_stem[stem] = target
    for stem in clashed:
        lost = by_stem.pop(stem, None)
        _log.warning("shop search: stem %r shared by %s, kept exact forms only", stem, lost)
    _index = StemIndex(by_stem=by_stem, exact=exact)
    return _index


def reset_index() -> None:
    """Для тестов: следующий разбор перестроит индекс."""
    global _index  # noqa: PLW0603
    _index = None


def _price_from(tok: str) -> int | None:
    m = _RUB_RE.match(tok)
    if m:
        return int(m.group(1))
    return None


def _size_for(number: int, category_keys: tuple[str, ...]) -> ItemSize | None:
    """Число как размер: по шкале выбранной категории; без категории — одежда 38…60 или обувь
    35…42, если число однозначно лежит в одной из них."""
    scales: set[SizeScale] = set()
    for key in category_keys:
        scale = ATOMIC_SIZE_SCALE.get(key)
        if scale is not None:
            scales.add(scale)
    if not scales:
        if 35 <= number <= 42:
            scales = {SizeScale.SHOE}
        elif 44 <= number <= 60:
            scales = {SizeScale.APPAREL}
        else:
            return None
    for scale in sorted(scales, key=lambda z: z.value):
        prefix = {
            SizeScale.APPAREL: "APPAREL_",
            SizeScale.SHOE: "SHOE_",
            SizeScale.KIDS_HEIGHT: "KIDS_H_",
        }.get(scale)
        if prefix is None:
            continue
        try:
            return ItemSize(f"{prefix}{number}")
        except ValueError:
            continue
    return None


async def parse_query(session: AsyncSession, text: str) -> ParsedQuery:
    """Разбор запроса (см. шапку). Один SQL на стемы токенов плюс индекс лексиконов из памяти."""
    index = await stem_index(session)
    toks = tokens(text[:MAX_QUERY_CHARS])[:MAX_TOKENS]
    stems = await stems_of(session, toks)

    categories: list[str] = []
    colors: list[str] = []
    axes: dict[str, list[str]] = {axis: [] for axis in lex.AXES}
    negated: dict[str, list[str]] = {}
    rest: list[str] = []
    price_max: int | None = None
    sizes: list[ItemSize] = []
    numbers: list[int] = []
    negate_left = 0
    price_lead = False

    def hit(kind: str, value: str) -> None:
        nonlocal negate_left
        if negate_left:
            # «не чёрное», «не джинсы», «без принта»: снятое видно клиенту чипом, в фильтр не
            # идёт (исключающих условий у ленты пока нет, гейт tester 02.10 MEDIUM-2).
            key = {_KIND_ATOMIC: "categories", _KIND_COLOR: "colors"}.get(kind, kind)
            negated.setdefault(key, []).append(value)
            negate_left = 0
            return
        if kind == _KIND_ATOMIC:
            if value not in categories:
                categories.append(value)
        elif kind == _KIND_COLOR:
            if value not in colors:
                colors.append(value)
        elif value not in axes[kind]:
            axes[kind].append(value)

    for tok, stem in zip(toks, stems, strict=True):
        rub = _price_from(tok)
        if rub is not None:
            price_max = rub
            price_lead = False
            continue
        kilo = _THOUSANDS_RE.match(tok)
        if kilo:
            price_max = int(kilo.group(1)) * 1000
            price_lead = False
            continue
        if _NUM_RE.match(tok):
            n = int(tok)
            if price_lead or n >= 300:
                price_max = n
            else:
                numbers.append(n)
            price_lead = False
            continue
        if tok in _THOUSANDS:
            # «10 тыс»: тысячи относятся к последнему числу, даже без «до» (tester 02.10, M-1).
            if price_max is not None and price_max < 1000:
                price_max *= 1000
            elif numbers:
                price_max = numbers.pop() * 1000
            continue
        if tok in _PRICE_UNITS:
            continue
        if tok in _PRICE_LEAD:
            price_lead = tok != "не"
            if tok == "не":
                negate_left = lex._NEGATION_SPAN
            continue
        if tok in lex.NEGATION_WORDS:
            negate_left = lex._NEGATION_SPAN
            continue
        if tok in _STOP:
            continue
        target = index.exact.get(tok) or (index.by_stem.get(stem) if stem else None)
        if target is not None:
            hit(*target)
            continue
        if stem is None and tok not in index.exact:
            # Стоп-слово стеммера («как», «это», «для»): в остаток не идёт — `to_tsquery` его
            # всё равно выбросит, а пустой запрос это «ничего не нашлось» на ровном месте.
            continue
        matched = False
        for axis in lex.AXES:
            value = lex.match_token(axis, tok)
            if value is not None and value != lex.PRINT_SOLID:
                hit(axis, value)
                matched = True
                break
            if value == lex.PRINT_SOLID:
                # «однотонное» = без принта: это снятие оси, не её значение.
                negated.setdefault(lex.AXIS_PRINT, []).append(lex.PRINT_ANY)
                matched = True
                break
        if matched:
            continue
        if negate_left:
            negate_left -= 1
        rest.append(tok)

    cat_tuple = tuple(categories)
    for n in numbers:
        size = _size_for(n, cat_tuple)
        if size is not None and size not in sizes:
            sizes.append(size)
        else:
            rest.append(str(n))

    return ParsedQuery(
        category_keys=cat_tuple,
        colors=tuple(colors),
        print=tuple(axes[lex.AXIS_PRINT]),
        fit=tuple(axes[lex.AXIS_FIT]),
        silhouette=tuple(axes[lex.AXIS_SILHOUETTE]),
        length=tuple(axes[lex.AXIS_LENGTH]),
        price_max=price_max,
        sizes=tuple(sizes),
        rest=tuple(rest),
        negated={axis: tuple(vals) for axis, vals in negated.items()},
    )


def tsquery_text(rest: tuple[str, ...] | list[str]) -> str | None:
    """Строка для `to_tsquery('russian', …)`: токены через `&`, префикс у длинных. Токены уже
    прошли `tokens()` (`[a-zа-я0-9]+`), спецсимволов tsquery в них нет."""
    parts = [f"{t}:*" if len(t) >= MIN_PREFIX_LEN else t for t in list(rest)[:MAX_TOKENS] if t]
    return " & ".join(parts) if parts else None
