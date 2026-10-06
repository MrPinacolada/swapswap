"""Словарь цвета товара → семья цвета (D-0.49, фаза C, 21-feed-personalisation §3а.2).

Товар магазина приносит цвет СЛОВОМ в `shop_products.attrs->>'color'` (Finn Flare / Ostin —
«Черный», «Бежевый», «Голубой»; у части фидов — вендорный код с английским словом: «200 black»,
«101 cosmic blue», «2002 dark grey denim»), а вещь в гардеробе — семьёй из девяти осей
нейроразметки (`moderation._COLORS_PRIMARY`: BLACK, BEIGE, LIGHT_BLUE, …, MULTI). Чтобы сравнить
одно с другим, нужен переводчик, и он здесь.

Правила, по которым таблица собиралась (распределение — dev-база 23.09, ~12k карточек):

- таблица ЯВНАЯ и маленькая: слово → семья; неизвестное слово → `None` (слагаемое цвета для
  такого товара просто не считается — молчать честнее, чем угадывать);
- русские слова сравниваются без регистра и с ё → е («Чёрный» = «Черный» = «черный»);
- вендорный код спереди («200 black», «200 MC black», «252 graphite melange») отбрасывается,
  фабричные суффиксы (melange / меланж) тоже, дальше ищется целая фраза («sea foam», «rose
  water»), потом слова с ХВОСТА («dark grey denim» → denim, «cosmic blue» → blue,
  «темно-синий» → синий: последнее слово в названии цвета — главное);
- «серебряный» по-русски — металлик (так его пишут про фурнитуру и ткань с блеском), а
  английское `silver` у вендорных кодов Finn Flare — серый меланж (211 light silver, 262 silver
  melange), поэтому они разведены сознательно.
"""

from __future__ import annotations

import re
from typing import Final

from app.services.moderation import _COLORS_PRIMARY

# Семьи — ровно те, что у первичной оси цвета нейроразметки (+ MULTI). Другой набор здесь
# завести нельзя: гардероб размечен ими, и сравнение с чем-то ещё было бы сравнением ни с чем.
FAMILIES: Final[frozenset[str]] = frozenset(_COLORS_PRIMARY)

# Соседство семей (план ленты Ф4): соседняя семья получает долю решения, «любит красное» — это
# немного и про розовое. Симметрично; MULTI и METALLIC почти ни с чем не соседствуют.
NEIGHBORS: Final[dict[str, tuple[str, ...]]] = {
    "BLACK": ("GREY",),
    "WHITE": ("BEIGE", "GREY"),
    "GREY": ("BLACK", "WHITE", "METALLIC"),
    "BEIGE": ("WHITE", "BROWN"),
    "BROWN": ("BEIGE", "ORANGE"),
    "RED": ("PINK", "ORANGE"),
    "PINK": ("RED", "PURPLE"),
    "ORANGE": ("RED", "YELLOW", "BROWN"),
    "YELLOW": ("ORANGE",),
    "GREEN": (),
    "BLUE": ("LIGHT_BLUE", "DENIM", "PURPLE"),
    "LIGHT_BLUE": ("BLUE", "DENIM"),
    "PURPLE": ("PINK", "BLUE"),
    "DENIM": ("BLUE", "LIGHT_BLUE"),
    "METALLIC": ("GREY",),
    "MULTI": (),
}


# Слово (нижний регистр, е вместо ё) → семья. Русская часть — слова из `attrs.color` фидов как
# есть; английская — слова после вендорных кодов.
_WORDS: Final[dict[str, str]] = {
    # ── русские слова фидов (по убыванию частоты в каталоге) ──
    "черный": "BLACK",
    "бежевый": "BEIGE",
    "белый": "WHITE",
    "серый": "GREY",
    "синий": "BLUE",
    "розовый": "PINK",
    "зеленый": "GREEN",
    "коричневый": "BROWN",
    "голубой": "LIGHT_BLUE",
    "фиолетовый": "PURPLE",
    "красный": "RED",
    "желтый": "YELLOW",
    "оранжевый": "ORANGE",
    "мультицвет": "MULTI",
    "мульти": "MULTI",  # The Cultt, 25.09: 58 карточек
    "разноцветный": "MULTI",
    "золотой": "METALLIC",
    "серебряный": "METALLIC",
    "серебристый": "METALLIC",
    "бордовый": "RED",
    "малиновый": "PINK",
    "пудровый": "PINK",
    "коралловый": "PINK",
    "сиреневый": "PURPLE",
    "лиловый": "PURPLE",
    "лавандовый": "PURPLE",
    "хаки": "GREEN",
    "оливковый": "GREEN",
    "мятный": "GREEN",
    "изумрудный": "GREEN",
    "бирюзовый": "LIGHT_BLUE",
    "молочный": "WHITE",
    "кремовый": "BEIGE",
    "песочный": "BEIGE",
    "горчичный": "YELLOW",
    "терракотовый": "BROWN",
    "шоколадный": "BROWN",
    "графитовый": "GREY",
    "графит": "GREY",
    # Gate31, 28.09: те же семьи, что у английских peach / garnet выше и ниже по таблице.
    "пепельный": "GREY",
    "кофейный": "BROWN",
    "персиковый": "ORANGE",
    "гранатовый": "RED",
    # befree, 29.09: «тёмный тинт» — окрашенный деним, «дымчатый индиго» — синий.
    "мультиколор": "MULTI",
    "ванильный": "BEIGE",
    "тинт": "DENIM",
    "индиго": "BLUE",
    "банановый": "YELLOW",
    "табачный": "BROWN",
    "джинсовый": "DENIM",
    "деним": "DENIM",
    # 2MOOD, 05.10: «винный» — тёмно-красный, «теплый каштан» — коричневый (хвостом).
    "винный": "RED",
    "каштан": "BROWN",
    # Gloria Jeans, 06.10: «медиум-лайт/айс» — светлая варка джинсов, фразой: одно «айс» перебило
    # бы основной цвет в «синий /медиум айс/».
    "кирпичный": "BROWN",  # как терракотовый
    "карамель": "BROWN",
    "бирюза": "LIGHT_BLUE",
    "фисташковый": "GREEN",
    "ментоловый": "GREEN",
    "салатовый": "GREEN",
    "лимонный": "YELLOW",
    "золотистый": "METALLIC",
    "леопардовый": "MULTI",
    "лайт айс": "LIGHT_BLUE",
    # ── английские слова после вендорных кодов ──
    "black": "BLACK",
    "noire": "BLACK",
    "white": "WHITE",
    "grey": "GREY",
    "gray": "GREY",
    "graphite": "GREY",
    "silver": "GREY",
    "mouse": "GREY",
    "smoke": "GREY",
    "alloy": "GREY",
    "haze": "GREY",
    "cliff": "GREY",
    "phantom": "GREY",
    "beige": "BEIGE",
    "grain": "BEIGE",
    "oatmeal": "BEIGE",
    "dust": "BEIGE",
    "taupe": "BEIGE",
    "sesame": "BEIGE",
    "cornstalk": "BEIGE",
    "irish cream": "BEIGE",
    "cream": "BEIGE",
    "angora": "BEIGE",
    "pale": "BEIGE",
    "milk": "WHITE",
    "ivory": "WHITE",
    "gardenia": "WHITE",
    "brown": "BROWN",
    "chocolate": "BROWN",
    "carob": "BROWN",
    "shiitake": "BROWN",
    "fungi": "BROWN",
    "java": "BROWN",
    "rum": "BROWN",
    "tawny": "BROWN",
    "burro": "BROWN",
    "red": "RED",
    "vermilion": "RED",
    "garnet": "RED",
    "granat": "RED",
    "salsa": "RED",
    "pink": "PINK",
    "rose": "PINK",
    "rose water": "PINK",
    "woodrose": "PINK",
    "orange": "ORANGE",
    "peach": "ORANGE",
    "yellow": "YELLOW",
    "green": "GREEN",
    "kiwi": "GREEN",
    "mint": "GREEN",
    "forest": "GREEN",
    "forest biome": "GREEN",
    "sea foam": "GREEN",
    "military": "GREEN",
    "khaki": "GREEN",
    "olive": "GREEN",
    "blue": "BLUE",
    "navy": "BLUE",
    "skyline": "BLUE",
    "lake": "BLUE",
    "light blue": "LIGHT_BLUE",
    "sky": "LIGHT_BLUE",
    "purple": "PURPLE",
    "plum": "PURPLE",
    "ciruela": "PURPLE",
    "lilac": "PURPLE",
    "lavender": "PURPLE",
    "violet": "PURPLE",
    "denim": "DENIM",
    "gold": "METALLIC",
    "metallic": "METALLIC",
    "spectrum": "MULTI",
    "multicolor": "MULTI",
}

# Замок на таблицу: семья, которой нет у нейроразметки, — опечатка, и ловить её надо при
# импорте, а не в ленте (тот же приём, что у ×3-шкалы цен в `category_service`).
_unknown = {family for family in _WORDS.values() if family not in FAMILIES}
if _unknown:
    raise ValueError(f"shop_color_map: семьи вне moderation._COLORS_PRIMARY: {sorted(_unknown)}")

# «200 black», «200 MC black», «2002 dark grey denim»: код из цифр (+ маркер MC) в начале.
_VENDOR_CODE = re.compile(r"^\d+\s+(?:mc\s+)?")
# Фабричные суффиксы, которые про фактуру, а не про цвет.
_NOISE = frozenset({"melange", "меланж", "mc"})


def _normalize(raw: str) -> str:
    text = raw.strip().lower().replace("ё", "е")
    text = _VENDOR_CODE.sub("", text)
    # Дефис и слэш — разделители («темно-синий», «черный/белый»), как пробел.
    text = re.sub(r"[-/_,]+", " ", text)
    words = [w for w in text.split() if w not in _NOISE]
    return " ".join(words)


def russian_words() -> dict[str, str]:
    """Русские слова словаря → семья (для стемов парсера поиска, `shop_search`): латинские
    вендорные слова человек в запрос не пишет."""
    return {w: fam for w, fam in _WORDS.items() if re.search(r"[а-я]", w)}


def color_family(raw: str | None) -> str | None:
    """Семья цвета по слову из `attrs->>'color'`; `None` — слово неизвестно или пусто."""
    if not raw:
        return None
    phrase = _normalize(raw)
    if not phrase:
        return None
    if phrase in _WORDS:
        return _WORDS[phrase]
    words = phrase.split()
    # Двухсловные фразы с хвоста («pastel lilac» → lilac, но «rose water» — целиком).
    for i in range(len(words) - 1, -1, -1):
        for j in (i - 1, i):
            if j < 0:
                continue
            candidate = " ".join(words[j : i + 1])
            if candidate in _WORDS:
                return _WORDS[candidate]
    return None


def words_for(families: frozenset[str] | set[str], vocabulary: list[str]) -> list[str]:
    """Какие СЫРЫЕ значения `attrs->>'color'` из словаря каталога попадают в эти семьи.

    Слагаемое цвета в SQL сравнивает `attrs->>'color'` с готовым списком строк (`IN (…)`), а не
    гоняет словарь по каждой строке: словарь прикладывается один раз — к реальному словарю
    каталога (сотня-другая различных значений), и в запрос уезжают только те, что нужны этому
    человеку. Порядок стабильный, чтобы кэш профиля и SQL не плясали от запроса к запросу.
    """
    if not families:
        return []
    return sorted({v for v in vocabulary if v and color_family(v) in families})
