"""Словари осей признаков по ТЕКСТУ: принт, посадка, силуэт, длина (поиск в ленте, 02.10.2026,
`docs/research/shop-search-2026-10-02/04-architecture.md` §1, §3).

Одни словари на оба конца. Этими же формами ночное снятие размечает товар по названию и
описанию (`shop_features.refresh_store_feed` → `text_*` в `shop_product_features`), и этими же
формами парсер разбирает запрос человека (`shop_search.parse_query`). Тогда слово запроса находит
товар ровно там, где товар был размечен, и «ничего не нашлось» из-за расхождения синонимов не
бывает.

Значения осей — те же коды, что у Sonnet и у нейромодерации Даром (`moderation._PRINTS`,
`_FITS`, `_SILHOUETTES`, `_LENGTHS`): фильтр и скор читают один словарь. Единственное своё
значение — `PRINT_ANY`: текст сказал «с принтом», не назвав вид.

Форма — ПРЕФИКС нормализованного токена (`base.tokens`: нижний регистр, ё→е, слова по
`[a-zа-я0-9]+`), а не подстрока: «принт» ловит «принтом» и «принтованные», но не «спринтер».
Форма без звёздочки сравнивается точно: «мом» как префикс поймал бы «момент», «прям» — «прямо».
Отрицание («без принта», «не однотонный») снимает ближайшую ось: FTS-стеммер стоп-слово «без»
выбрасывает и отрицание теряет, поэтому его разбирает этот слой.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Final

from app.services.moderation import _FITS, _LENGTHS, _PRINTS, _SILHOUETTES
from app.shop.connectors.base import tokens

AXIS_PRINT: Final = "print"
AXIS_FIT: Final = "fit"
AXIS_SILHOUETTE: Final = "silhouette"
AXIS_LENGTH: Final = "length"
AXES: Final[tuple[str, ...]] = (AXIS_PRINT, AXIS_FIT, AXIS_SILHOUETTE, AXIS_LENGTH)

#: Текст сказал «принт» без вида. `SOLID` — текст сказал «однотонный».
PRINT_ANY: Final = "PRINT"
PRINT_SOLID: Final = "SOLID"

# Формы: «цветочн*» — префикс токена, «мини» — точное слово. Русские формы первыми, латиница
# для фидов с английскими словами (Finn Flare, The Cultt).
_PRINT_FORMS: Final[dict[str, tuple[str, ...]]] = {
    "FLORAL": ("цветочн*", "цветоч*", "флорал*", "растительн*", "floral"),
    "STRIPES": ("полоск*", "полосат*", "полоса*", "тельняшк*", "stripe*"),
    "CHECK": ("клетк*", "клетчат*", "тартан*", "виши", "check*", "plaid"),
    "POLKA_DOT": ("горош*", "горох*", "polka*"),
    "ANIMAL": ("леопард*", "анималист*", "зебр*", "змеин*", "питон*", "тигров*", "leopard*"),
    "GRAPHIC": ("надпис*", "графич*", "логотип*", "graphic*"),
    "ABSTRACT": ("абстрактн*", "геометрич*", "abstract*"),
    PRINT_ANY: (
        "принт*",
        "рисунк*",
        "рисунок",
        "узор*",
        "орнамент*",
        "вышивк*",
        "вышит*",
        "print*",
    ),
    PRINT_SOLID: ("однотонн*", "solid"),
}
_FIT_FORMS: Final[dict[str, tuple[str, ...]]] = {
    "SLIM": ("облегающ*", "приталенн*", "слим", "slim", "fitted"),
    "REGULAR": ("классическ*", "regular"),
    "LOOSE": ("свободн*", "relaxed", "loose"),
    "OVERSIZE": ("оверсайз*", "oversize*"),
}
_SILHOUETTE_FORMS: Final[dict[str, tuple[str, ...]]] = {
    "SKINNY": ("скинни", "узк*", "зауженн*", "skinny", "slim"),
    "STRAIGHT": ("прям*", "straight"),
    "WIDE": ("широк*", "палаццо", "баллон*", "багги", "baggy", "wide", "palazzo"),
    "FLARE": ("клеш", "клеша", "расклешен*", "flare*", "bootcut"),
    "MOM": ("мом", "mom", "бойфренд*", "boyfriend*"),
    "A_LINE": ("трапец*",),
    "PENCIL": ("карандаш*", "pencil"),
    "PUFFY": ("пышн*", "puff*"),
}
_LENGTH_FORMS: Final[dict[str, tuple[str, ...]]] = {
    "CROPPED": ("укорочен*", "кроп", "cropped", "crop"),
    "SHORT": ("коротк*", "мини", "mini", "short"),
    "MIDI": ("миди", "midi"),
    "LONG": ("длинн*", "удлинен*", "long"),
    "MAXI": ("макси", "maxi"),
}
# Токены, которые префиксу не отдаём: наречия и служебные слова описаний.
_PREFIX_EXCLUDED: Final[frozenset[str]] = frozenset({"прямо", "узко", "коротко"})
# Отрицание: ближайшая ось после этих слов снимается (в пределах `_NEGATION_SPAN` токенов).
NEGATION_WORDS: Final[frozenset[str]] = frozenset({"без", "не"})
_NEGATION_SPAN: Final = 2

# «slim» и в посадке, и в силуэте — оба верны (slim-брюки это узкий силуэт, slim-рубашка это
# облегающая посадка); оси независимы, конфликта нет.
_FORMS_BY_AXIS: Final[dict[str, dict[str, tuple[str, ...]]]] = {
    AXIS_PRINT: _PRINT_FORMS,
    AXIS_FIT: _FIT_FORMS,
    AXIS_SILHOUETTE: _SILHOUETTE_FORMS,
    AXIS_LENGTH: _LENGTH_FORMS,
}
_ALLOWED: Final[dict[str, frozenset[str]]] = {
    AXIS_PRINT: frozenset((*_PRINTS, PRINT_ANY)),
    AXIS_FIT: frozenset(_FITS),
    AXIS_SILHOUETTE: frozenset(_SILHOUETTES),
    AXIS_LENGTH: frozenset(_LENGTHS),
}


@dataclass(frozen=True)
class _Form:
    text: str
    prefix: bool


def _compile(forms: dict[str, tuple[str, ...]], allowed: frozenset[str]) -> list[tuple[_Form, str]]:
    out: list[tuple[_Form, str]] = []
    for value, raw_forms in forms.items():
        if value not in allowed:
            raise ValueError(f"shop attr lexicon: unknown value {value!r}")
        for raw in raw_forms:
            text = raw.rstrip("*")
            if not text or " " in text:
                raise ValueError(f"shop attr lexicon: bad form {raw!r}")
            out.append((_Form(text, raw.endswith("*")), value))
    # Точные формы раньше префиксных: «клеш» точно, а не «клетк*» по префиксу «кле».
    out.sort(key=lambda fv: (fv[0].prefix, -len(fv[0].text)))
    return out


_COMPILED: Final[dict[str, list[tuple[_Form, str]]]] = {
    axis: _compile(forms, _ALLOWED[axis]) for axis, forms in _FORMS_BY_AXIS.items()
}


def match_token(axis: str, token: str) -> str | None:
    """Значение оси по одному нормализованному токену; None — токен к оси не относится."""
    if token in _PREFIX_EXCLUDED:
        return None
    for form, value in _COMPILED[axis]:
        if form.prefix:
            if token.startswith(form.text):
                return value
        elif token == form.text:
            return value
    return None


@dataclass(frozen=True)
class TextAxes:
    """Оси из текста магазина (название и описание). None — текст молчит."""

    print: str | None = None
    fit: str | None = None
    silhouette: str | None = None
    length: str | None = None

    def as_tuple(self) -> tuple[str | None, str | None, str | None, str | None]:
        return (self.print, self.fit, self.silhouette, self.length)


def _axes_of(text: str) -> dict[str, str]:
    """Первое совпадение по каждой оси в порядке слов; отрицание снимает ближайшую ось. Для
    принта «без принта» — это однотонная вещь (`SOLID`), не молчание."""
    found: dict[str, str] = {}
    negate_left = 0
    for tok in tokens(text):
        if tok in NEGATION_WORDS:
            negate_left = _NEGATION_SPAN
            continue
        for axis in AXES:
            if axis in found and not negate_left:
                continue
            value = match_token(axis, tok)
            if value is None:
                continue
            if negate_left:
                if axis == AXIS_PRINT and value != PRINT_SOLID:
                    found[AXIS_PRINT] = PRINT_SOLID
                elif axis == AXIS_PRINT:
                    found[AXIS_PRINT] = PRINT_ANY  # «не однотонный»
                else:
                    found.pop(axis, None)
                negate_left = 0
            elif axis not in found:
                found[axis] = value
        if negate_left:
            negate_left -= 1
    return found


# Фразы описаний, которые про другую вещь: «сочетайте с футболкой с принтом», «дополните образ
# широкими брюками». Предложение с таким словом в разметку товара не идёт.
_ADVICE_MARKERS: Final[tuple[str, ...]] = (
    "сочета",
    "дополн",
    "носит",
    "образ",
    "комплект",
    "идеально",
)
_SENTENCE_SPLIT: Final = ("\n", ".", ";", "!", "?", "•", "- ")


def _own_sentences(description: str) -> str:
    text = description
    for sep in _SENTENCE_SPLIT:
        text = text.replace(sep, "\n")
    keep = [
        line
        for line in text.split("\n")
        if line.strip() and not any(m in line.lower() for m in _ADVICE_MARKERS)
    ]
    return "\n".join(keep)


def text_axes(title: str | None, description: str | None = None) -> TextAxes:
    """Оси по тексту магазина: название главнее, описание добирает только то, о чём название
    молчит, и только предложениями про саму вещь (`_own_sentences`): «сочетайте с футболкой с
    принтом» размечать джинсы принтом не должно."""
    found = _axes_of(title or "")
    if description:
        for axis, value in _axes_of(_own_sentences(description)).items():
            found.setdefault(axis, value)
    return TextAxes(
        print=found.get(AXIS_PRINT),
        fit=found.get(AXIS_FIT),
        silhouette=found.get(AXIS_SILHOUETTE),
        length=found.get(AXIS_LENGTH),
    )


def axis_values(axis: str) -> tuple[str, ...]:
    """Все значения оси, которые знает словарь (для валидации параметров API и фасетов)."""
    return tuple(sorted(_ALLOWED[axis]))
