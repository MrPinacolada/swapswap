"""Плейсхолдеры шаблонов текста и их проверка (спека tg-autopost §2).

Синтаксис `{{name}}` (пробелы внутри скобок допустимы). Реестр — здесь, по списку на вид поста;
CRM получает его ручкой `GET /admin/autopost/placeholders`.

⚠️ Реестр сделки — БЕЛЫЙ СПИСОК данных о человеке: город из списка 31, атомик вещи, сколько
дней шла передача. Дня недели у сделки нет (security L-3, 07.10): юр-тексты его не
перечисляют. Ни имени, ни ника, ни района, ни точки передачи, ни НАЗВАНИЯ вещи (его пишет
человек, там бывает что угодно). Тест держит это так же, как D-88 держит служебные
уведомления: новое поле сюда добавляется только вместе с правкой теста.
"""

from __future__ import annotations

import html
import re
import unicodedata
from collections.abc import Mapping
from dataclasses import dataclass, replace

from app.core.errors import AppError
from app.models.enums import AutopostKind

#: Лимит подписи к фото в Telegram (после разбора разметки).
CAPTION_LIMIT = 1024

PLACEHOLDER_RE = re.compile(r"\{\{\s*([^{}]*?)\s*\}\}")
_TAG_RE = re.compile(r"<\s*(/?)\s*([a-zA-Z0-9]*)[^>]*>")
_ALLOWED_TAG_RE = re.compile(r"</?(?:b|i|u|s)>")
ALLOWED_TAGS = frozenset({"b", "i", "u", "s"})
#: Сущности, которые понимает HTML-разметка Telegram (`&#NNN;` и `&#xHHHH;` — числовые).
_ENTITY = r"(?:amp|lt|gt|quot|#[0-9]{1,7}|#[xX][0-9a-fA-F]{1,6});"
#: Числовая сущность целиком — для проверки диапазона кода (`_bad_entities`).
_NUM_ENTITY_RE = re.compile(r"&#(?:([0-9]{1,7})|[xX]([0-9a-fA-F]{1,6}));")
#: Наибольший код Unicode.
_MAX_CODEPOINT = 0x10FFFF
#: `&`, за которым не сущность, и `<`, с которого не начинается разрешённый тег: Telegram на них
#: отвечает 400 «can't parse entities», и пост падает в `failed` уже в момент отправки.
_RAW_AMP_RE = re.compile(r"&(?!" + _ENTITY + ")")
_BARE_LT_RE = re.compile(r"<(?!/?(?:b|i|u|s)>)")
_WS_RE = re.compile(r"\s+")

#: Запрещённые слова (спека §0) — проверка по подстроке без учёта регистра, плюс длинное тире.
BANNED_WORDS: tuple[str, ...] = (
    "сосед",
    "рядом",
    "в твоём районе",
    "в твоем районе",
    "матч",
    "обмен",
)
EM_DASH = "—"

#: D-184, §18.4 п.3: рубрика знака — про характер и вкус, не гороскоп. Основы слов и обороты
#: прогнозов запрещены в шаблонах `zodiac_look`, в правке текста такого поста, во фразе
#: настроения стилиста и в текстах профилей знаков. Проверка — по нормализованному тексту
#: (`_normalized` плюс «ё» → «е»), подстрокой, как `BANNED_WORDS`.
ZODIAC_BANNED_STEMS: tuple[str, ...] = (
    "гороскоп",
    "прогноз",
    "предсказ",
    "обеща",
    "судьб",
    "асцендент",
    "ретроград",
    "удач",
    "ждет тебя",
    "звезды говорят",
    "звезды велят",
    "звезды сулят",
    "звезды подскажут",
)


@dataclass(frozen=True)
class Placeholder:
    name: str
    label: str
    description: str
    required: bool
    example: str


#: D-184: плейсхолдеры знака поверх реестра образа дня. `sign` обязателен (любая его форма,
#: см. `REQUIRED_ALIASES`); `items` у рубрики необязателен: сезонный шаблон говорит о знаке, а
#: вещи остаются на креативе.
_ZODIAC_PLACEHOLDERS: tuple[Placeholder, ...] = (
    Placeholder("sign", "Знак", "Имя знака, именительный", True, "Скорпион"),
    Placeholder("sign_gen", "Знак, родительный", "«Образ для …»", False, "Скорпиона"),
    Placeholder("sign_dat", "Знак, дательный", "«… к лицу»", False, "Скорпиону"),
    Placeholder(
        "sign_dates",
        "Даты знака",
        "Словами, без тире; после перевода строки подставится с заглавной",
        False,
        "с 23 октября по 21 ноября",
    ),
    Placeholder(
        "archetype",
        "Характер знака",
        "Одна-две фразы о вкусе и одежде из профиля знака",
        False,
        "Чёрный, бордо и тёмно-синий: кожа, бархат и чёткий силуэт без лишних деталей.",
    ),
)

REGISTRY: dict[AutopostKind, tuple[Placeholder, ...]] = {
    AutopostKind.DAILY_LOOK: (
        # Владелец 10.10: температуры есть на постере, в подписи они не обязательны.
        Placeholder(
            "temps",
            "Температуры трёх городов",
            "Москва, Казань и Питер, целые градусы",
            False,
            "Москва +9° · Казань +7° · Питер +8°",
        ),
        Placeholder(
            "items",
            "Вещи образа",
            "Категории вещей образа, без магазинов и брендов",
            True,
            "джемпер, юбка и ботильоны",
        ),
        Placeholder("temp_msk", "Москва", "Температура в Москве", False, "+9°"),
        Placeholder("temp_kzn", "Казань", "Температура в Казани", False, "+7°"),
        Placeholder("temp_spb", "Питер", "Температура в Санкт-Петербурге", False, "+8°"),
        Placeholder(
            "weather",
            "Погода словом",
            "Одно слово, если в трёх городах одинаково; иначе по городам: «в Москве и Питере "
            "облачно, в Казани ясно»",
            False,
            "облачно",
        ),
        Placeholder("weekday", "День недели", "С предлогом", False, "в четверг"),
        Placeholder("date", "Дата", "Число и месяц", False, "9 октября"),
        Placeholder(
            "meta",
            "Строка данных",
            "День, температуры и погода одной строкой, как на креативе",
            False,
            "в четверг · Москва +9° · Казань +7° · Питер +8° · облачно",
        ),
        # §13.4: фраза настроения от стилиста (Opus). Необязательный: когда образ собран по
        # правилам, значения нет — и шаблон с `{{mood}}` не берётся (правило §8). На креатив
        # не идёт.
        Placeholder(
            "mood",
            "Настроение",
            "Одна фраза от стилиста; без стилиста шаблон с ней не выбирается",
            False,
            "Сегодня чувствуем себя раскрепощённо",
        ),
    ),
    AutopostKind.DEAL_DONE: (
        Placeholder("city", "Город", "Город отдающей, только из списка 31", True, "Казань"),
        Placeholder("city_in", "Город с «в»", "В середине фразы", False, "в Казани"),
        Placeholder("city_from", "Город с «из»", "В середине фразы", False, "из Казани"),
        Placeholder(
            "category",
            "Категория",
            "Атомарная категория вещи, именительный, строчными",
            False,
            "куртка",
        ),
        Placeholder(
            "days_text",
            "Сколько шла передача",
            "От публикации вещи до передачи",
            False,
            "за 3 дня",
        ),
    ),
}
REGISTRY[AutopostKind.ZODIAC_LOOK] = (
    *(
        replace(p, required=False) if p.name == "items" else p
        for p in REGISTRY[AutopostKind.DAILY_LOOK]
    ),
    *_ZODIAC_PLACEHOLDERS,
)


#: Обязательный плейсхолдер считается на месте, если стоит любая его форма. Сид §8 (шаблоны 2 и
#: 4) называет город только «в Казани» / «из Казани» — это тот же город, а не его отсутствие.
#: У рубрики знак почти всегда стоит в родительном («Образ для Скорпиона»).
REQUIRED_ALIASES: dict[str, frozenset[str]] = {
    "city": frozenset({"city_in", "city_from"}),
    "sign": frozenset({"sign_gen", "sign_dat"}),
}


def registry(kind: AutopostKind) -> tuple[Placeholder, ...]:
    return REGISTRY[kind]


def names(kind: AutopostKind) -> frozenset[str]:
    return frozenset(p.name for p in REGISTRY[kind])


def examples(kind: AutopostKind) -> dict[str, str]:
    return {p.name: p.example for p in REGISTRY[kind]}


def used(body: str) -> list[str]:
    """Плейсхолдеры шаблона в порядке первого появления, без повторов."""
    out: list[str] = []
    for m in PLACEHOLDER_RE.finditer(body):
        if m.group(1) not in out:
            out.append(m.group(1))
    return out


@dataclass(frozen=True)
class Problem:
    code: str
    message: str
    details: dict[str, object] | None = None

    def to_error(self) -> AppError:
        return AppError(self.code, self.message, 422, self.details)


def _bad_entities(text: str) -> list[str]:
    """Числовые сущности вне Unicode: `&#0;`, больше 0x10FFFF и суррогаты (D800–DFFF). Telegram
    на них отвечает 400, а `html.unescape` молча делает из них U+FFFD."""
    out: list[str] = []
    for m in _NUM_ENTITY_RE.finditer(text):
        code = int(m.group(1)) if m.group(1) is not None else int(m.group(2), 16)
        if code < 1 or code > _MAX_CODEPOINT or 0xD800 <= code <= 0xDFFF:
            out.append(m.group(0))
    return out


def _unbalanced_tags(text: str) -> bool:
    """Разрешённые теги закрыты и вложены правильно: `<b>` без `</b>`, `</i>` без открытия и
    `<b><i></b></i>` — ошибка разбора у Telegram."""
    stack: list[str] = []
    for m in _ALLOWED_TAG_RE.finditer(text):
        tag = m.group(0)
        name = tag.strip("</>")
        if not tag.startswith("</"):
            stack.append(name)
        elif not stack or stack.pop() != name:
            return True
    return bool(stack)


def _markup_problem(text: str) -> Problem | None:
    """Теги — только `<b>`, `<i>`, `<u>`, `<s>` без атрибутов, закрытые и правильно вложенные;
    `&` — только в составе сущности (`&amp;`, `&lt;`, `&gt;`, `&quot;`, `&#NNN;`, `&#xHH;` с
    кодом 1..0x10FFFF); `<` — только как начало разрешённого тега."""
    bad = [
        m.group(0)[:40]
        for m in _TAG_RE.finditer(text)
        if m.group(2).lower() not in ALLOWED_TAGS
        or not _ALLOWED_TAG_RE.fullmatch(m.group(0).lower())
    ]
    chars: list[str] = []
    if _RAW_AMP_RE.search(text):
        chars.append("&")
    if _BARE_LT_RE.search(text):
        chars.append("<")
    entities = _bad_entities(text)
    unbalanced = not bad and _unbalanced_tags(text)
    if not bad and not chars and not entities and not unbalanced:
        return None
    parts: list[str] = []
    if bad:
        parts.append("можно только <b>, <i>, <u>, <s>")
    if unbalanced:
        parts.append("каждый тег закрой, вложенные закрывай в обратном порядке: <b><i>…</i></b>")
    if chars:
        parts.append("символы & и < пиши как &amp; и &lt;")
    if entities:
        parts.append("числовой код символа вне диапазона")
    return Problem(
        "autopost_bad_markup",
        "Разметка: " + "; ".join(parts) + ".",
        {
            "tags": list(dict.fromkeys(bad)),
            "chars": chars,
            "entities": list(dict.fromkeys(entities))[:5],
            "unbalanced": unbalanced,
        },
    )


def _strip_format_chars(text: str) -> str:
    """Без символов категории Unicode `Cf` (нулевой ширины, мягкий перенос, маркеры направления,
    BOM): «сос​ед» читается как «сосед», а подстрокой не ловился (security L-2)."""
    return "".join(ch for ch in text if unicodedata.category(ch) != "Cf")


def _normalized(text: str) -> str:
    """Текст для поиска запрещённых слов: без разрешённых тегов, с раскрытыми сущностями, без
    невидимых символов `Cf`, любые пробелы (неразрывный, несколько подряд, перевод строки) — один
    пробел, строчными. Иначе «в твоём&#160;районе», «в  твоём районе» или «сос&#8203;ед»
    проходили бы мимо проверки."""
    plain = _strip_format_chars(html.unescape(_ALLOWED_TAG_RE.sub("", text)))
    return _WS_RE.sub(" ", plain).lower()


def zodiac_banned(text: str) -> list[str]:
    """Основы гороскопа (`ZODIAC_BANNED_STEMS`) в тексте — по нормализованному тексту без «ё»."""
    low = _normalized(text).replace("ё", "е")
    return [w for w in ZODIAC_BANNED_STEMS if w in low]


def _banned_problem(text: str, *, zodiac: bool = False) -> Problem | None:
    # Проверка — по тексту ПОСЛЕ раскрытия сущностей: `&#8212;` и `&#x2014;` — то же длинное тире.
    low = _normalized(text)
    found = [w for w in BANNED_WORDS if w in low]
    if EM_DASH in low:
        found.append(EM_DASH)
    if zodiac:
        found += [w for w in zodiac_banned(text) if w not in found]
    if not found:
        return None
    shown = ", ".join("длинное тире" if w == EM_DASH else f"«{w}»" for w in found)
    return Problem("autopost_banned_word", f"Запрещённые слова: {shown}.", {"words": found})


def _is_zodiac(kind: AutopostKind | None) -> bool:
    return kind == AutopostKind.ZODIAC_LOOK


def caption_length(rendered: str) -> int:
    """Длина подписи так, как её считает Telegram: без тегов, с раскрытыми сущностями."""
    return len(html.unescape(_ALLOWED_TAG_RE.sub("", rendered)))


def check_template(kind: AutopostKind, body: str) -> list[Problem]:
    """Все проверки шаблона (спека §2, таблица). Пусто — шаблон годится."""
    problems: list[Problem] = []
    known = names(kind)
    unknown = [n for n in used(body) if n not in known]
    if unknown:
        problems.append(
            Problem(
                "autopost_placeholder_unknown",
                "Неизвестный плейсхолдер: " + ", ".join(f"{{{{{n}}}}}" for n in unknown) + ".",
                {"unknown": unknown},
            )
        )
    present = set(used(body))
    missing = [
        p.name
        for p in REGISTRY[kind]
        if p.required and not ({p.name} | REQUIRED_ALIASES.get(p.name, frozenset())) & present
    ]
    if missing:
        problems.append(
            Problem(
                "autopost_placeholder_missing",
                "Нужен обязательный плейсхолдер: "
                + ", ".join(f"{{{{{n}}}}}" for n in missing)
                + ".",
                {"missing": missing},
            )
        )
    if (p := _markup_problem(body)) is not None:
        problems.append(p)
    if (p := _banned_problem(body, zodiac=_is_zodiac(kind))) is not None:
        problems.append(p)
    if not unknown:
        preview = substitute(body, examples(kind))
        n = caption_length(preview)
        if n > CAPTION_LIMIT:
            problems.append(
                Problem(
                    "autopost_too_long",
                    f"Длиннее {CAPTION_LIMIT} символов на примерах ({n}).",
                    {"length": n, "limit": CAPTION_LIMIT},
                )
            )
    return problems


def check_post_text(text: str, kind: AutopostKind | None = None) -> list[Problem]:
    """Правка готовой подписи модератором: тот же набор, только плейсхолдеров быть не должно
    (значения уже подставлены) и обязательных нет. `kind=ZODIAC_LOOK` добавляет основы гороскопа
    (D-184); без вида проверка прежняя."""
    problems: list[Problem] = []
    left = used(text)
    if left:
        problems.append(
            Problem(
                "autopost_placeholder_unknown",
                "В готовом тексте не должно быть плейсхолдеров.",
                {"unknown": left},
            )
        )
    if (p := _markup_problem(text)) is not None:
        problems.append(p)
    if (p := _banned_problem(text, zodiac=_is_zodiac(kind))) is not None:
        problems.append(p)
    n = caption_length(text)
    if n > CAPTION_LIMIT:
        problems.append(
            Problem(
                "autopost_too_long",
                f"Длиннее {CAPTION_LIMIT} символов ({n}).",
                {"length": n, "limit": CAPTION_LIMIT},
            )
        )
    if not text.strip():
        problems.append(Problem("autopost_empty", "Текст пустой."))
    return problems


def raise_first(problems: list[Problem]) -> None:
    if problems:
        raise problems[0].to_error()


def _escape_plain(fragment: str) -> str:
    """Кусок шаблона между разрешёнными тегами: сущности (`&amp;` и т.п.) остаются как есть —
    шаблон пишется той же HTML-разметкой, что и готовый пост; одиночные `&`, `<`, `>`
    экранируются (до сохранения их не пустит `check_template`, а превью и старые строки не должны
    ломать Telegram)."""
    fragment = _RAW_AMP_RE.sub("&amp;", fragment)
    return fragment.replace("<", "&lt;").replace(">", "&gt;")


def _escape_static(fragment: str) -> str:
    """Текст шаблона вне разрешённых тегов экранируется (`&`, `<`, `>` у Telegram — разметка)."""
    out: list[str] = []
    pos = 0
    for m in _ALLOWED_TAG_RE.finditer(fragment):
        out.append(_escape_plain(fragment[pos : m.start()]))
        out.append(m.group(0))
        pos = m.end()
    out.append(_escape_plain(fragment[pos:]))
    return "".join(out)


def _sentence_start(prefix_plain: str) -> bool:
    """Значение стоит в начале предложения: начало текста, после `.`, `?`, `!` или перевода
    строки (пробелы между ними не мешают)."""
    stripped = prefix_plain.rstrip(" \t")
    return stripped == "" or stripped[-1] in ".?!\n"


def _cap(value: str) -> str:
    return value[:1].upper() + value[1:] if value else value


def substitute(body: str, values: Mapping[str, str | None]) -> str:
    """Шаблон → HTML-подпись. Значения экранируются; первая буква заглавная в начале
    предложения. Отсутствующее значение — пустая строка (вызывающий заранее проверяет
    `missing_values`)."""
    out: list[str] = []
    plain_prefix = ""
    pos = 0
    for m in PLACEHOLDER_RE.finditer(body):
        static = body[pos : m.start()]
        out.append(_escape_static(static))
        plain_prefix += _ALLOWED_TAG_RE.sub("", static)
        value = values.get(m.group(1)) or ""
        if _sentence_start(plain_prefix):
            value = _cap(value)
        out.append(html.escape(value, quote=False))
        plain_prefix += value
        pos = m.end()
    out.append(_escape_static(body[pos:]))
    return "".join(out)


def missing_values(body: str, values: Mapping[str, str | None]) -> list[str]:
    """Плейсхолдеры шаблона, для которых в данных нет значения — шаблон не годится (§8)."""
    return [n for n in used(body) if not values.get(n)]
