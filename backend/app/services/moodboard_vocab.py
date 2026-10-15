"""Справочник слагов анкеты «Твой мудборд» (D-182, спека `docs/research/mood-2026-10-10/README.md`
§5, контракт `contract.md`).

Одна константа на всё: схемы ответов проверяют по ней слаги, CRM и экспорт берут отсюда русские
имена. Русские имена совпадают с `bridge.py` (`ANKETA_ANIMALS`, `ANKETA_PLANTS`, ключи
`VOTES['env']` вида «лес/хвойный», `ENV_ATMOSPHERES`) буква в букву: экспорт кормит мост без
перевода. Сверку держит `tests/test_moodboard.py::test_vocab_matches_bridge`, пока `bridge.py`
лежит рядом со спекой.

Порядок словарей значимый: животные и растения идут в порядке `bridge.py` (из него
перемешивается `metaphor_order`), направления по номерам паспортов владельца (14.10).
"""

from __future__ import annotations

import random
from typing import Final

# Направления: номер паспорта владельца → название (описания и картинки живут на лендинге). Набор с
# 14.10 — `docs/research/mood-2026-10-10/passports-14-styles.pdf`, номер = порядок показа.
DIRECTIONS: Final[dict[int, str]] = {
    1: "Холодный минимализм",
    2: "Структурная классика",
    3: "Нежная романтика",
    4: "Итальянская женственность",
    5: "Природная непринуждённость",
    6: "Бохо 70s",
    7: "Спортивный шик",
    8: "Gorpcore / Outdoor",
    9: "Streetwear",
    10: "Rock Feminine",
    11: "Готическая романтика",
    12: "Y2K Feminine",
    13: "Футуризм",
    14: "Креативный максимализм",
}

# Животные, ранбук 4.3; порядок и имена = `bridge.ANKETA_ANIMALS`.
ANIMALS: Final[dict[str, str]] = {
    "koshka": "кошка",
    "lisa": "лиса",
    "rys": "рысь",
    "kosulya": "косуля",
    "loshad": "лошадь",
    "voron": "ворон",
    "sokol": "сокол",
    "pantera": "пантера",
    "lebed": "лебедь",
    "vydra": "выдра",
    "lev": "лев",
    "delfin": "дельфин",
}

# Типы кошки; «другая порода / мой тип» приходит свободным текстом в том же поле `type`.
CAT_TYPES: Final[dict[str, str]] = {
    "abyssinian": "стройная и гладкая (абиссинский тип)",
    "somali": "стройная и пушистая (сомалийский)",
    "british": "округлая и плотная (британский)",
    "oriental": "вытянутая и графичная (ориентальный)",
    "mainecoon": "крупная и фактурная (мейн-кун)",
    "mixed": "смешанный тип",
}

# Чем узнаётся животное, до трёх.
ANIMAL_FEATURES: Final[dict[str, str]] = {
    "lines": "линии тела и головы",
    "proportions": "пропорции и масштаб",
    "gaze": "взгляд",
    "pose": "поза и манера держаться",
    "motion": "плавность / резкость движения",
    "surface": "шерсть, перья, поверхность",
    "silhouette": "силуэт в пространстве",
    "other": "другое",
}

# Растения, ранбук 4.3; порядок и имена = `bridge.ANKETA_PLANTS`.
PLANTS: Final[dict[str, str]] = {
    "anemone": "анемон",
    "poppy": "мак",
    "iris": "ирис",
    "camellia": "камелия",
    "ranunculus": "ранункулюс",
    "magnolia": "магнолия",
    "protea": "протея",
    "dahlia": "георгин",
    "clematis": "клематис",
    "hellebore": "тёмный морозник",
}

# Пространства среды (ранбук 4.4): слаг → (имя, {разновидность → имя}). Ключ голоса моста =
# «{имя пространства}/{имя разновидности}», как в `bridge.VOTES['env']`.
SPACES: Final[dict[str, tuple[str, dict[str, str]]]] = {
    "forest": (
        "лес",
        {
            "coniferous": "хвойный",
            "deciduous": "лиственный",
            "tropical": "тропический",
            "mixed": "смешанный",
        },
    ),
    "water": ("вода", {"lake": "озеро", "river": "река", "sea": "море", "ocean": "океан"}),
    "mountains": (
        "горы",
        {
            "rocky": "скалистые",
            "forested": "лесистые",
            "snowy": "снежные",
            "volcanic": "вулканические",
        },
    ),
    "open": (
        "простор",
        {"meadow": "луг", "steppe": "степь", "savanna": "саванна", "desert": "пустыня"},
    ),
    "city": (
        "город",
        {
            "modern": "современный",
            "historic": "исторический",
            "gothic": "готический",
            "industrial": "индустриальный",
            "lowrise": "малоэтажный",
        },
    ),
    "home": (
        "дом",
        {
            "modern": "современный",
            "classic": "классический",
            "country": "загородный",
            "eclectic": "эклектичный",
        },
    ),
}

#: Разновидность «своё»: допустима у любого пространства, в голоса моста не идёт.
OWN_VARIETY: Final = "own"

# Атмосферы; порядок и имена = `bridge.ENV_ATMOSPHERES`.
ATMOSPHERES: Final[dict[str, str]] = {
    "soft_sunny": "мягкая и солнечная",
    "cool_foggy": "прохладная и туманная",
    "dark_mysterious": "тёмная и загадочная",
    "bright_dynamic": "яркая и динамичная",
    "quiet_contemplative": "тихая и созерцательная",
}

# Вопросы ранбука 4.2: буквы кириллицей, как в `bridge.POLE_OF`.
QUESTION_LETTERS: Final[tuple[str, ...]] = ("а", "б", "в", "г", "д")
QUESTION_KEYS: Final[tuple[str, ...]] = ("1", "2", "3", "4", "5", "6", "7")
#: Одиночный выбор (ровно одна буква).
QUESTIONS_SINGLE: Final[frozenset[str]] = frozenset({"4", "5", "6"})
#: Множественный выбор, хотя бы одна буква. Вопрос 7 — стоп-лист, можно пусто.
QUESTIONS_MULTI_REQUIRED: Final[frozenset[str]] = frozenset({"1", "2", "3"})

# Драпинг, ранбук 3: вопрос → допустимые ответы (третий вариант везде «не знаю»).
DRAPING: Final[dict[str, tuple[str, ...]]] = {
    "q1": ("silver", "gold", "unknown"),
    "q2": ("fresh", "dull", "unknown"),
    "q3": ("fits", "tired", "unknown"),
    "q4": ("lively", "kills", "unknown"),
}

MARKS: Final[tuple[str, ...]] = ("love", "meh", "no")

#: Слоты фото: три обязательных и два любимых.
PHOTO_KINDS: Final[tuple[str, ...]] = ("front", "profile", "full", "fav1", "fav2")
REQUIRED_PHOTO_KINDS: Final[tuple[str, ...]] = ("front", "profile", "full")


def env_bridge_key(space: str, variety: str | None) -> str | None:
    """Ключ `bridge.VOTES['env']` для выбранного пространства; «своё» и пусто → None."""
    if variety is None or variety == OWN_VARIETY or space not in SPACES:
        return None
    name, varieties = SPACES[space]
    variety_name = varieties.get(variety)
    return f"{name}/{variety_name}" if variety_name else None


def shuffled(items: list[str], seed: int) -> list[str]:
    """Порядок показа метафор: все элементы, детерминированно по id заявки (`bridge.shuffled`)."""
    out = list(items)
    random.Random(seed).shuffle(out)  # noqa: S311 — порядок карточек, не криптография
    return out


def metaphor_order(seed: int) -> dict[str, list[str]]:
    """`metaphor_order` заявки: 12 животных и 10 растений, каждый список своим перемешиванием."""
    return {
        "animals": shuffled(list(ANIMALS), seed),
        "plants": shuffled(list(PLANTS), seed),
    }
