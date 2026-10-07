"""Слова для постов: формы городов, день недели, дата, погода, категории (спека §2).

Всё здесь — наши строки. Пользовательский текст (название вещи, описание) сюда не попадает по
построению: категория вещи Даром берётся из её атомика, а не из названия.
"""

from __future__ import annotations

from collections import Counter
from datetime import date
from typing import Final

from app.services.geo import CITY_CENTERS
from app.services.shop_saved_push import category_word

#: Формы 31 города (`geo.CITY_CENTERS`): «в Казани», «из Казани». Тест держит покрытие списка.
CITY_FORMS: Final[dict[str, tuple[str, str]]] = {
    "Москва": ("в Москве", "из Москвы"),
    "Санкт-Петербург": ("в Санкт-Петербурге", "из Санкт-Петербурга"),
    "Новосибирск": ("в Новосибирске", "из Новосибирска"),
    "Екатеринбург": ("в Екатеринбурге", "из Екатеринбурга"),
    "Казань": ("в Казани", "из Казани"),
    "Нижний Новгород": ("в Нижнем Новгороде", "из Нижнего Новгорода"),
    "Челябинск": ("в Челябинске", "из Челябинска"),
    "Красноярск": ("в Красноярске", "из Красноярска"),
    "Самара": ("в Самаре", "из Самары"),
    "Уфа": ("в Уфе", "из Уфы"),
    "Ростов-на-Дону": ("в Ростове-на-Дону", "из Ростова-на-Дону"),
    "Краснодар": ("в Краснодаре", "из Краснодара"),
    "Омск": ("в Омске", "из Омска"),
    "Воронеж": ("в Воронеже", "из Воронежа"),
    "Пермь": ("в Перми", "из Перми"),
    "Волгоград": ("в Волгограде", "из Волгограда"),
    "Саратов": ("в Саратове", "из Саратова"),
    "Тюмень": ("в Тюмени", "из Тюмени"),
    "Тольятти": ("в Тольятти", "из Тольятти"),
    "Барнаул": ("в Барнауле", "из Барнаула"),
    "Ижевск": ("в Ижевске", "из Ижевска"),
    "Ульяновск": ("в Ульяновске", "из Ульяновска"),
    "Иркутск": ("в Иркутске", "из Иркутска"),
    "Хабаровск": ("в Хабаровске", "из Хабаровска"),
    "Махачкала": ("в Махачкале", "из Махачкалы"),
    "Ярославль": ("в Ярославле", "из Ярославля"),
    "Владивосток": ("во Владивостоке", "из Владивостока"),
    "Оренбург": ("в Оренбурге", "из Оренбурга"),
    "Томск": ("в Томске", "из Томска"),
    "Кемерово": ("в Кемерове", "из Кемерова"),
    "Сочи": ("в Сочи", "из Сочи"),
}

#: Три города образа дня: ключ в `temps` → (город в `geo`, как пишем в тексте).
LOOK_CITIES: Final[tuple[tuple[str, str, str], ...]] = (
    ("msk", "Москва", "Москва"),
    ("kzn", "Казань", "Казань"),
    ("spb", "Санкт-Петербург", "Питер"),
)

_WEEKDAY_IN: Final = (
    "в понедельник",
    "во вторник",
    "в среду",
    "в четверг",
    "в пятницу",
    "в субботу",
    "в воскресенье",
)
_MONTH_GEN: Final = (
    "января",
    "февраля",
    "марта",
    "апреля",
    "мая",
    "июня",
    "июля",
    "августа",
    "сентября",
    "октября",
    "ноября",
    "декабря",
)

#: Атомик → вещь в единственном числе, именительный, строчными («куртка», «джинсы»).
CATEGORY_SINGULAR: Final[dict[str, str]] = {
    "TOPS_TSHIRTS": "футболка",
    "TOPS_SHIRTS": "рубашка",
    "TOPS_SWEATERS": "свитер",
    "TOPS_HOODIES": "худи",
    "TOPS_TOPS": "топ",
    "BOTTOMS_JEANS": "джинсы",
    "BOTTOMS_PANTS": "брюки",
    "BOTTOMS_SKIRTS": "юбка",
    "BOTTOMS_SHORTS": "шорты",
    "BOTTOMS_LEGGINGS": "легинсы",
    "DRESSES_DRESSES": "платье",
    "DRESSES_JUMPSUITS": "комбинезон",
    "DRESSES_SUNDRESSES": "сарафан",
    "OUTERWEAR_JACKETS": "куртка",
    "OUTERWEAR_COATS": "пальто",
    "OUTERWEAR_PUFFERS": "пуховик",
    "OUTERWEAR_RAINCOATS": "плащ",
    "OUTERWEAR_BLAZERS": "жакет",
    "OUTERWEAR_VESTS": "жилет",
    "FOOTWEAR_SNEAKERS": "кроссовки",
    "FOOTWEAR_BOOTS": "ботинки",
    "FOOTWEAR_SHOES": "туфли",
    "FOOTWEAR_SANDALS": "босоножки",
    "FOOTWEAR_HOME": "домашняя обувь",
    "BAGS_BAGS": "сумка",
    "BAGS_BACKPACKS": "рюкзак",
    "BAGS_CLUTCHES": "клатч",
    "ACC_HATS": "шапка",
    "ACC_SCARVES": "шарф",
    "ACC_GLOVES": "перчатки",
    "ACC_BELTS": "ремень",
    "ACC_GLASSES": "очки",
    "ACC_JEWELRY": "украшение",
    "UNDER_SLEEPWEAR": "пижама",
    "SWIM_BEACHWEAR": "пляжная одежда",
    "KIDS_TOPS": "детская кофта",
    "KIDS_BOTTOMS": "детские штаны",
    "KIDS_DRESSES": "детское платье",
    "KIDS_OUTERWEAR": "детская куртка",
    "KIDS_FOOTWEAR": "детская обувь",
    "KIDS_CLOTHING": "детская одежда",
    "KIDS_ACCESSORIES": "детский аксессуар",
    "KIDS_TOYS": "игрушка",
    "KIDS_TOYS_SETS": "настольная игра",
    "KIDS_BOOKS": "детская книга",
}

#: Погода словом. Порядок — от более заметного: при равенстве голосов берём то, что раньше.
_WEATHER_ORDER: Final = (
    ("thunderstorm", "гроза"),
    ("snow", "снег"),
    ("rain", "дождь"),
    ("drizzle", "морось"),
    ("fog", "туман"),
    ("mist", "туман"),
    ("haze", "дымка"),
    ("clouds", "облачно"),
    ("clear", "ясно"),
)


def city_in(city: str | None) -> str | None:
    forms = CITY_FORMS.get(city or "")
    return forms[0] if forms else None


def city_from(city: str | None) -> str | None:
    forms = CITY_FORMS.get(city or "")
    return forms[1] if forms else None


def is_supported_city(city: str | None) -> bool:
    return bool(city) and city in CITY_CENTERS and city in CITY_FORMS


def weekday_in(d: date) -> str:
    return _WEEKDAY_IN[d.weekday()]


def date_text(d: date) -> str:
    return f"{d.day} {_MONTH_GEN[d.month - 1]}"


def temp_text(t: float | int | None) -> str | None:
    """«+9°», «0°», «−3°» (знак минуса, не дефис и не тире)."""
    if t is None:
        return None
    v = round(t)
    if v > 0:
        return f"+{v}°"
    if v < 0:
        return f"−{abs(v)}°"
    return "0°"


def temps_line(temps: dict[str, int | None]) -> str | None:
    """«Москва +9° · Казань +7° · Питер +8°»; город без погоды пропускается."""
    parts = [
        f"{label} {temp_text(temps.get(code))}"
        for code, _city, label in LOOK_CITIES
        if temps.get(code) is not None
    ]
    return " · ".join(parts) or None


def weather_word(conditions: list[str]) -> str | None:
    """Самое частое состояние трёх городов словом; при равенстве — более заметное."""
    norm = [c.strip().lower() for c in conditions if c]
    if not norm:
        return None
    counts = Counter(norm)
    known = [(code, word) for code, word in _WEATHER_ORDER if code in counts]
    if not known:
        return "облачно"
    best = max(known, key=lambda cw: (counts[cw[0]], -_WEATHER_ORDER.index(cw)))
    return best[1]


def days_text(days: int | None) -> str | None:
    """«в тот же день», «за 1 день», «за 3 дня», «за 5 дней»."""
    if days is None or days < 0:
        return None
    if days == 0:
        return "в тот же день"
    n = days % 100
    if 11 <= n <= 14:
        word = "дней"
    elif n % 10 == 1:
        word = "день"
    elif 2 <= n % 10 <= 4:
        word = "дня"
    else:
        word = "дней"
    return f"за {days} {word}"


def category_singular(category_key: str | None) -> str | None:
    return CATEGORY_SINGULAR.get(category_key or "")


def product_word(title: str, category_key: str | None) -> str:
    """Слово для товара в строке `items`: первое существительное названия из фида магазина
    («Джемпер флисовый» → «джемпер»), латиница/бренд → по атомику. Магазин и бренд в пост не
    попадают: `category_word` отказывается от латиницы и коротких слов."""
    word = category_word(title)
    if word:
        return word.lower()
    return category_singular(category_key) or "вещь"


def join_items(words: list[str]) -> str:
    """«джемпер, юбка и ботильоны»."""
    if not words:
        return ""
    if len(words) == 1:
        return words[0]
    return ", ".join(words[:-1]) + " и " + words[-1]
