"""Расчёт по ответам анкеты «Твой мудборд» для пакета генерации (D-182, спека §10).

Порт части `docs/research/mood-2026-10-10/bridge.py` (версия 2.2): таблицы голосов «направления /
полюса / растения / среда → миры», ядро полюсов, рейтинг миров по ответам и подвид. Часть моста
«по лицу» (семь осей, точка → кандидаты) сюда не переносится: её делает человек по фото, а в
пакете мир выбирает ChatGPT из трёх лучших по ответам, глядя на анфас (владелец 14.10).

Таблицы обязаны совпадать с `bridge.py` буква в букву: это держит
`tests/test_moodboard.py::test_bridge_port_matches_bridge`, пока `bridge.py` лежит рядом со
спекой. Правка весов — сначала в `bridge.py`, потом сюда.

Плюс то, чего в мосте нет: описания миров для человека (ранбук §5) и базовая палитра по драпингу
(ранбук §3).
"""

from __future__ import annotations

from typing import Any, Final

from app.services import moodboard_vocab as vocab

HALF: Final = 0.5
# Нормировка: доля = голоса / max(максимум мира, CAP_FLOOR) — как в мосте.
CAP_FLOOR: Final = 3.0
# Сколько миров отдаётся ChatGPT на выбор (владелец 14.10: «из тройки»).
CANDIDATES: Final = 3

Votes = list[tuple[str, float]]

# Миры моста в его порядке (ключи `bridge.WORLDS`).
WORLDS: Final[tuple[str, ...]] = (
    "рококо-богомол",
    "античность-золото",
    "готика",
    "киберсфера",
    "тёплая романтика",
    "ночной нуар",
    "шаманка джунглей",
    "лесная ведьма",
    "античная чувственность",
    "утилитарный город",
    "outdoor",
    "прерия-туман",
    "тихая роскошь",
    "северный лес",
)

# Ранбук §5, «описание для человека».
WORLD_DESCRIPTIONS: Final[dict[str, str]] = {
    "рококо-богомол": "Бледный, прозрачный, странный. Орхидея и богомол, рококо, русалочья чешуя. "
    "Красота, в которой есть что-то нечеловеческое.",
    "античность-золото": "Мрамор на солнце, золото, лев. Спокойная классическая гармония, "
    "пропорция, тепло без суеты.",
    "готика": "Чёрное на бледном, замок или ночной город, роза под стеклом или красная помада. "
    "Драма, тайна, запрет.",
    "киберсфера": "Белый интерьер будущего, хром, гладкость, идеальная симметрия. Холод, который "
    "притягивает.",
    "тёплая романтика": "Юг, закат, цветы в волосах или кружево и крем. Тепло, кожа, мягкая "
    "чувственность.",
    "ночной нуар": "Чёрно-белый город 30-х, кожа, цепи, платформы. Бледное лицо на тёмном фоне.",
    "шаманка джунглей": "Пирамида, пантера, удав, перья, дикость и сила. Деним и пыль дороги.",
    "лесная ведьма": "Огонь, мох, свечи, бархат, тёмная зелень. Знает травы и не боится ночи.",
    "античная чувственность": "Обнажённые статуи, раковины, тёплая кожа, драпировка. Тело как "
    "произведение.",
    "утилитарный город": "Хаки, кожа, карго, серый трикотаж, стекло офиса. Функция, собранность, "
    "ничего лишнего.",
    "outdoor": "Горы, палатка, шапка, яркий пуховик. Движение, воздух, смех.",
    "прерия-туман": "Светлая трава, туман, лён, шёлк, серебро. Тихая, лёгкая, не отсюда.",
    "тихая роскошь": "Бриллианты, жемчуг, Диана, стекло и свет. Благородство без крика.",
    "северный лес": "Берёза, мох, ворон, чёрная вода. Выносливость, холодная среда и тёплый "
    "человек в ней.",
}

VOTES: Final[dict[str, dict[Any, Votes]]] = {
    # Номера паспортов 14.10. Голоса 2, 5, 7, 8, 9, 14 — черновик по аналогии, ждёт редактора.
    "directions": {
        1: [("утилитарный город", HALF), ("киберсфера", HALF)],
        2: [("тихая роскошь", 1)],
        3: [("тёплая романтика", 1)],
        4: [("тёплая романтика", 1), ("античность-золото", HALF)],
        5: [("прерия-туман", HALF), ("северный лес", HALF)],
        6: [("прерия-туман", HALF), ("лесная ведьма", HALF)],
        7: [("утилитарный город", HALF), ("outdoor", HALF)],
        8: [("outdoor", 1), ("утилитарный город", HALF)],
        9: [("утилитарный город", 1), ("ночной нуар", HALF)],
        10: [("ночной нуар", 1), ("готика", HALF)],
        11: [("готика", 1)],
        12: [("тёплая романтика", HALF), ("киберсфера", HALF)],
        13: [("киберсфера", 1)],
        14: [("шаманка джунглей", HALF)],
    },
    "poles": {
        "живая": [("outdoor", 1), ("тёплая романтика", 1)],
        "сексуальная": [
            ("античная чувственность", 1),
            ("ночной нуар", 1),
            ("тёплая романтика", HALF),
        ],
        "спокойная": [("тихая роскошь", 1), ("северный лес", 1), ("утилитарный город", HALF)],
        "нежная": [("прерия-туман", 1), ("тёплая романтика", 1), ("рококо-богомол", HALF)],
        "дикая": [("шаманка джунглей", 1), ("лесная ведьма", 1), ("outdoor", HALF)],
    },
    "plants": {
        "анемон": [("прерия-туман", 1), ("северный лес", HALF)],
        "мак": [("outdoor", 1)],
        "ирис": [("тихая роскошь", 1), ("античность-золото", 1)],
        "камелия": [("тихая роскошь", 1)],
        "ранункулюс": [("тёплая романтика", 1)],
        "магнолия": [("античная чувственность", 1), ("тихая роскошь", HALF)],
        "протея": [("шаманка джунглей", 1)],
        "георгин": [("ночной нуар", 1)],
        "клематис": [("outdoor", 1), ("северный лес", 1)],
        "тёмный морозник": [("лесная ведьма", 1), ("готика", 1)],
    },
    "env": {
        "лес/хвойный": [("северный лес", 1)],
        "лес/лиственный": [],
        "лес/тропический": [("шаманка джунглей", 1)],
        "лес/смешанный": [],
        "вода/озеро": [],
        "вода/река": [],
        "вода/море": [],
        "вода/океан": [],
        "горы/скалистые": [("outdoor", HALF)],
        "горы/лесистые": [("северный лес", HALF)],
        "горы/снежные": [("outdoor", HALF)],
        "горы/вулканические": [],
        "простор/луг": [("прерия-туман", HALF)],
        "простор/степь": [("прерия-туман", 1)],
        "простор/саванна": [],
        "простор/пустыня": [],
        "город/современный": [("утилитарный город", 1)],
        "город/исторический": [("античность-золото", HALF)],
        "город/готический": [("готика", 1)],
        "город/индустриальный": [("ночной нуар", HALF)],
        "город/малоэтажный": [],
        "дом/современный": [("киберсфера", HALF)],
        "дом/классический": [("тихая роскошь", HALF)],
        "дом/загородный": [],
        "дом/эклектичный": [],
    },
}

# Вопрос → буква → полюс (ранбук 4.2). Вопрос 3 в полюса не идёт, 7 — стоп-лист.
POLE_OF: Final[dict[int, dict[str, str]]] = {
    1: {"а": "живая", "б": "сексуальная", "в": "спокойная", "г": "нежная", "д": "дикая"},
    2: {"а": "нежная", "б": "живая", "в": "сексуальная", "г": "дикая", "д": "спокойная"},
    4: {"а": "живая", "б": "сексуальная", "в": "спокойная", "г": "спокойная", "д": "нежная"},
    5: {"а": "живая", "б": "спокойная", "в": "живая", "г": "сексуальная", "д": "нежная"},
    6: {"а": "нежная", "б": "сексуальная", "в": "живая", "г": "спокойная", "д": "дикая"},
}

# Подвиды слитых миров. Направления — номера паспортов 14.10;
# 5 в богеме и 2 в регентстве — черновик.
SUBTYPES: Final[dict[str, dict[str, dict[str, list[Any]]]]] = {
    "готика": {
        "сказка": {
            "directions": [11, 3],
            "plants": ["тёмный морозник", "ранункулюс"],
            "poles": ["нежная"],
            "env": ["город/готический", "город/исторический", "лес/лиственный", "дом/классический"],
            "atmosphere": ["тёмная и загадочная", "прохладная и туманная"],
        },
        "вамп": {
            "directions": [10, 4],
            "plants": ["георгин", "мак"],
            "poles": ["сексуальная", "дикая"],
            "env": ["город/современный", "город/индустриальный"],
            "atmosphere": ["яркая и динамичная"],
        },
    },
    "тёплая романтика": {
        "солнечная богема": {
            "directions": [6, 4, 12, 5],
            "plants": ["мак", "магнолия", "клематис"],
            "poles": ["живая", "дикая"],
            "env": ["вода/море", "вода/океан", "простор/саванна", "простор/луг", "дом/загородный"],
            "atmosphere": ["мягкая и солнечная", "яркая и динамичная"],
        },
        "регентство": {
            "directions": [3, 2],
            "plants": ["камелия", "ранункулюс", "ирис"],
            "poles": ["нежная", "спокойная"],
            "env": ["дом/классический", "город/исторический", "вода/озеро"],
            "atmosphere": ["тихая и созерцательная", "прохладная и туманная"],
        },
    },
}


def _weight(rows: Votes, world: str) -> float:
    return sum(wt for w, wt in rows if w == world)


def vote_capacity() -> dict[str, float]:
    """Максимум голосов мира: все направления + два лучших полюса + все растения + две лучшие
    разновидности среды (`bridge.vote_capacity`)."""
    cap: dict[str, float] = {}
    for w in WORLDS:
        d = sum(_weight(v, w) for v in VOTES["directions"].values())
        p = sum(sorted((_weight(v, w) for v in VOTES["poles"].values()), reverse=True)[:2])
        pl = sum(_weight(v, w) for v in VOTES["plants"].values())
        e = sum(sorted((_weight(v, w) for v in VOTES["env"].values()), reverse=True)[:2])
        cap[w] = d + p + pl + e
    return cap


def poles_core(answers_42: dict[int, list[str]]) -> tuple[list[str], dict[str, int]]:
    """Ядро из двух полюсов и счёт (`bridge.poles_core`): ничья — у кого голос в вопросе 4, дальше
    алфавит; полюс без голосов в ядро не идёт."""
    score = {p: 0 for p in VOTES["poles"]}
    for q, letters in answers_42.items():
        if q not in POLE_OF:
            continue
        for letter in letters:
            score[POLE_OF[q][letter]] += 1
    q4 = {POLE_OF[4][letter] for letter in answers_42.get(4, [])}
    order = [p for p in sorted(score, key=lambda p: (-score[p], p not in q4, p)) if score[p] > 0]
    return order[:2], score


def world_by_answers(
    hearts_41: list[int],
    poles: list[str],
    hearts_plants: list[str],
    env: list[str],
    crosses_41: list[int],
) -> list[tuple[str, float, float]]:
    """(мир, доля от максимума, сырые голоса) по убыванию доли (`bridge.world_by_answers`)."""
    raw = dict.fromkeys(WORLDS, 0.0)

    def add(rows: Votes, sign: int = 1) -> None:
        for w, wt in rows:
            raw[w] += sign * wt

    for n in hearts_41:
        add(VOTES["directions"][n])
    for n in crosses_41:
        add(VOTES["directions"][n], -1)
    for p in poles:
        add(VOTES["poles"][p])
    for pl in hearts_plants:
        add(VOTES["plants"][pl])
    for e in env[:2]:
        add(VOTES["env"][e])
    cap = vote_capacity()
    rows = sorted(
        ((raw[w] / max(cap[w], CAP_FLOOR), raw[w], w) for w in WORLDS),
        key=lambda r: (-r[0], -r[1], r[2]),
    )
    return [(w, round(share, 2), votes) for share, votes, w in rows]


def subtype(
    world: str,
    hearts_41: list[int],
    poles: list[str],
    hearts_plants: list[str],
    env: list[str],
    atmosphere: str | None,
) -> tuple[str | None, dict[str, int]]:
    """(подвид или None при ничьей, счёт); у миров без подвидов (None, {}) (`bridge.subtype`)."""
    if world not in SUBTYPES:
        return None, {}
    score: dict[str, int] = {}
    for name, rule in SUBTYPES[world].items():
        score[name] = (
            sum(n in rule["directions"] for n in hearts_41)
            + sum(p in rule["poles"] for p in poles)
            + sum(pl in rule["plants"] for pl in hearts_plants)
            + sum(e in rule["env"] for e in env)
            + (1 if atmosphere in rule["atmosphere"] else 0)
        )
    best = sorted(score.items(), key=lambda kv: -kv[1])
    if len(best) > 1 and best[0][1] == best[1][1]:
        return None, score
    return best[0][0], score


# ---- палитра по драпингу, ранбук §3 -------------------------------------------------------------

# Ответ драпинга → сторона: холодная или тёплая (третий вариант «не знаю» стороны не даёт).
_COOL: Final = {"q1": "silver", "q2": "fresh", "q3": "tired"}
_WARM: Final = {"q1": "gold", "q2": "dull", "q3": "fits"}


def palette_base(draping: dict[str, Any]) -> dict[str, Any]:
    """Температура, металл и база палитры по ответам 1–3, хрома акцентов по ответу 4.

    Правила ранбука §3 по порядку: все три в одну сторону — эта сторона; две в одну и третий «не
    знаю» — эта сторона; любое другое сочетание — нейтральная. Вопрос 4: «оживляет» — чистые
    акценты до 30 %, «забивает» и «не знаю» — только приглушённые.
    """
    cool = sum(draping.get(q) == a for q, a in _COOL.items())
    warm = sum(draping.get(q) == a for q, a in _WARM.items())
    unknown = sum(draping.get(q) == "unknown" for q in _COOL)
    if cool == 3 or (cool == 2 and unknown == 1):
        temperature, metal, base = "холодная", "серебро", "чёрный, холодные нейтралы"
    elif warm == 3 or (warm == 2 and unknown == 1):
        temperature, metal, base = (
            "тёплая",
            "золото",
            "тёплые нейтралы, чёрный только вдали от лица",
        )
    else:
        temperature, metal, base = (
            "нейтральная",
            "серебро и золото",
            "по оттенку волос (смотри анфас): блонд и русый — к крему и серому, рыжий и тёмный — "
            "к чёрному и коричневому",
        )
    accents = (
        "чистые яркие акценты допустимы, до 30 % палитры"
        if draping.get("q4") == "lively"
        else "только приглушённые акценты"
    )
    not_near_face = []
    if draping.get("q2") == "dull":
        not_near_face.append("чёрный")
    if draping.get("q3") == "tired":
        not_near_face.append("пыльная роза и шалфей")
    if draping.get("q4") == "kills":
        not_near_face.append("яркие чистые цвета (фуксия, электрик)")
    return {
        "temperature": temperature,
        "metal": metal,
        "base": base,
        "accents": accents,
        "not_near_face": not_near_face,
    }


# ---- всё вместе для пакета ---------------------------------------------------------------------


def compute(answers: dict[str, Any]) -> dict[str, Any]:
    """Расчёт для `data.json`: полюса, три мира-кандидата с описаниями и подвидами, палитра.

    Входы моста из ответов: ❤️ направлений без разбора оговорок (их читает модель по
    комментариям), ❌ направлений, растения с ❤️ кроме «хотела бы быть такой» (ранбук 4.3:
    аспирация в мир не идёт), до двух разновидностей среды, атмосфера.
    """
    directions = answers.get("directions") or []
    hearts_41 = [
        int(d["n"])
        for d in directions
        if d.get("mark") == "love" and d.get("n") in VOTES["directions"]
    ]
    crosses_41 = [
        int(d["n"])
        for d in directions
        if d.get("mark") == "no" and d.get("n") in VOTES["directions"]
    ]
    hearts_plants = [
        vocab.PLANTS[p["slug"]]
        for p in answers.get("plants") or []
        if p.get("mark") == "love"
        and p.get("aspiration") != "wish"
        and p.get("slug") in vocab.PLANTS
    ]
    env_answers = answers.get("env") or {}
    env: list[str] = []
    for space in env_answers.get("spaces") or []:
        key = vocab.env_bridge_key(str(space.get("space")), space.get("variety"))
        if key is not None:
            env.append(key)
    atmosphere = vocab.ATMOSPHERES.get(str(env_answers.get("atmosphere")))
    questions = answers.get("questions") or {}
    answers_42 = {int(q): list(letters) for q, letters in questions.items() if str(q).isdigit()}

    core, score = poles_core(answers_42)
    ranking = world_by_answers(hearts_41, core, hearts_plants, env, crosses_41)
    candidates = []
    for world, share, votes in ranking[:CANDIDATES]:
        name, sub_score = subtype(world, hearts_41, core, hearts_plants, env, atmosphere)
        candidates.append(
            {
                "world": world,
                "share": share,
                "votes": votes,
                "description": WORLD_DESCRIPTIONS[world],
                "subtype": {"name": name, "score": sub_score} if sub_score else None,
            }
        )
    return {
        "poles": {"score": score, "core": core},
        "world_candidates": candidates,
        "palette_base": palette_base(answers.get("draping") or {}),
    }
