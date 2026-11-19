"""Анкета «Твой мудборд» v4 — тест 4 владельца (SPEC мудборда v4, шаг 1).

Каталог (`assets/style/v4.json`; генератор —
`docs/research/moodboard-v4-2026-11-18/gen_v4_catalog.py`):
28 стилей с пятью ответами и словами «да/нет», 7 вопросов «о себе», границы. Ответы — в
`style_profiles.answers["v4"]`; из них:
- текст для модели (`main_text`, `plan_text`, `try_text`) — перенос функций теста 4 без смысловых
  правок;
- стиль-профиль (`compute`) — тот же `style_profile.Profile`, что читают лента, «Сегодня» и Нить.

Чистые функции от ответов и каталога, без БД.
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Final

from app.core.errors import AppError
from app.services.style_dicts import AXES, DICTS, FAMILIES
from app.services.style_profile import PALETTE_MAX, TOP_K, Profile

_PATH: Final = Path(__file__).resolve().parents[2] / "assets" / "style" / "v4.json"

REACTS: Final = ("yes", "try", "mood", "part", "no")
#: «Под настроение» и «частично» — приправа (как в тексте теста): их у одной анкеты бывает 10+,
#: и при весе 0.3 они перевешивали её единственный «свой» стиль (выгрузка участницы 01, 19.11).
REACT_WEIGHT: Final[dict[str, float]] = {
    "yes": 1.0,
    "try": 0.5,
    "mood": 0.1,
    "part": 0.1,
    "no": -0.3,
}
WORD_YES: Final = 0.4
WORD_NO: Final = -0.5
OPEN_MAX: Final = 300
NO_OWN_MAX: Final = 200
HEIGHT_RANGE: Final = (130, 210)
NOT_WORN: Final = "не ношу"
_STOP: Final = re.compile(r"\d{5,}|@|https?:|www\.|\.ru\b|\.com\b", re.IGNORECASE)

#: Слово стиля → признаки (ось, код). Стемы, чтобы ловить падежи («атласное платье», «атлас»).
WORD_AXES: Final[tuple[tuple[str, str, str], ...]] = (
    ("атлас", "material", "SATIN"),
    ("шёлк", "material", "SATIN"),
    ("кружев", "material", "LACE"),
    ("замш", "material", "SUEDE"),
    ("косух", "material", "LEATHER"),
    ("кожан", "material", "LEATHER"),
    ("джинс", "material", "DENIM"),
    ("деним", "material", "DENIM"),
    ("трикотаж", "material", "KNIT"),
    ("свитер", "material", "KNIT"),
    ("кашемир", "material", "KNIT"),
    ("водолазк", "material", "KNIT"),
    ("джемпер", "material", "KNIT"),
    ("перь", "material", "FUR"),
    ("горош", "print", "POLKA_DOT"),
    ("цветоч", "print", "FLORAL"),
    ("клетч", "print", "CHECK"),
    ("мини", "length", "SHORT"),
    ("миди", "length", "MIDI"),
    ("в пол", "length", "MAXI"),
    ("длинн", "length", "LONG"),
    ("широк", "silhouette", "WIDE"),
    ("прям", "silhouette", "STRAIGHT"),
    ("пышн", "silhouette", "PUFFY"),
    ("по фигуре", "fit", "SLIM"),
    ("оверсайз", "fit", "OVERSIZE"),
    ("свободн", "fit", "LOOSE"),
)

#: Цветовые слова стилей → семья (палитра профиля). Порядок важен: составные раньше простых.
WORD_FAMILIES: Final[tuple[tuple[str, str], ...]] = (
    ("тёмно-зел", "GREEN"),
    ("кислотно-зел", "GREEN"),
    ("тёмно-син", "BLUE"),
    ("ледяной голуб", "LIGHT_BLUE"),
    ("серо-розов", "PINK"),
    ("серый меланж", "GREY"),
    ("светло-сер", "GREY"),
    ("выцветший чёрн", "BLACK"),
    ("выцветший деним", "DENIM"),
    ("чёрный и белый", "BLACK"),
    ("чёрн", "BLACK"),
    ("бел", "WHITE"),
    ("молочн", "WHITE"),
    ("кремов", "WHITE"),
    ("бежев", "BEIGE"),
    ("песочн", "BEIGE"),
    ("сер", "GREY"),
    ("графит", "GREY"),
    ("голуб", "LIGHT_BLUE"),
    ("син", "BLUE"),
    ("кобальт", "BLUE"),
    ("изумруд", "GREEN"),
    ("хаки", "GREEN"),
    ("жёлт", "YELLOW"),
    ("горчич", "YELLOW"),
    ("охр", "YELLOW"),
    ("апельсин", "ORANGE"),
    ("кирпич", "ORANGE"),
    ("терракот", "ORANGE"),
    ("красн", "RED"),
    ("вишн", "RED"),
    ("винн", "RED"),
    ("бордов", "RED"),
    ("розов", "PINK"),
    ("пудров", "PINK"),
    ("фукси", "PINK"),
    ("лаванд", "PURPLE"),
    ("сливов", "PURPLE"),
    ("коричн", "BROWN"),
    ("золот", "METALLIC"),
    ("серебр", "METALLIC"),
)

#: Подписи вопросов в тексте для модели — как `QL` теста 4.
Q_LABELS: Final[dict[str, str]] = {
    "Q01": "Собой я чувствую себя",
    "Q02": "Когда хочу произвести впечатление, хочу выглядеть",
    "Q03": "В одежде в обычной жизни мне важно",
    "Q04": "Главное ощущение",
    "Q05": "Моя энергия",
    "Q06": "В женственности мне ближе",
    "Q07": "Чего я точно не хочу",
}

#: Фото входа: слот → как она названа в тексте для модели.
PHOTO_SLOTS: Final[dict[str, str]] = {
    "face1": "лицо прямо",
    "face2": "лицо в повороте",
    "body": "фигура в полный рост",
}


@dataclass(frozen=True, slots=True)
class Style:
    id: str
    core: bool
    name: str
    words: tuple[str, ...]
    pal: tuple[str, ...]
    img: str
    tags: dict[str, float]


@dataclass(frozen=True, slots=True)
class Question:
    id: str
    text: str
    max: int
    options: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class Catalog:
    styles: dict[str, Style]
    questions: dict[str, Question]
    lengths: tuple[str, ...]
    heel: tuple[str, ...]
    metal: tuple[str, ...]
    #: имя → (hex, семья)
    colors: dict[str, tuple[str, str]]
    length_codes: dict[str, tuple[str, ...]]
    react_labels: dict[str, str]


class CatalogError(ValueError):
    pass


def load(path: Path = _PATH) -> Catalog:
    raw = json.loads(path.read_text(encoding="utf-8"))
    styles: dict[str, Style] = {}
    for s in raw["styles"]:
        tags = {str(k): float(v) for k, v in s["tags"].items()}
        if not set(tags) <= AXES["styles"] or not all(0 < v <= 1 for v in tags.values()):
            raise CatalogError(f"стиль {s['id']}: метки вне словаря")
        styles[str(s["id"])] = Style(
            str(s["id"]),
            bool(s["core"]),
            str(s["name"]),
            tuple(s["words"]),
            tuple(s["pal"]),
            str(s["img"]),
            tags,
        )
    if len(styles) != 28 or sum(1 for s in styles.values() if s.core) != 14:
        raise CatalogError("нужно 28 стилей, из них 14 ядровых")
    questions = {
        str(q["id"]): Question(str(q["id"]), str(q["text"]), int(q["max"]), tuple(q["options"]))
        for q in raw["questions"]
    }
    if list(questions) != list(Q_LABELS):
        raise CatalogError("вопросы теста 4 изменились — сверить Q_LABELS")
    lim = raw["limits"]
    colors = {str(c["name"]): (str(c["hex"]), str(c["family"])) for c in lim["colors"]}
    if not {fam for _, fam in colors.values()} <= FAMILIES:
        raise CatalogError("семья цвета границ вне словаря")
    react = {str(r["key"]): str(r["label"]) for r in raw["react"]}
    if tuple(react) != REACTS:
        raise CatalogError("ответы на стиль изменились")
    return Catalog(
        styles=styles,
        questions=questions,
        lengths=tuple(lim["lengths"]),
        heel=tuple(lim["heel"]),
        metal=tuple(lim["metal"]),
        colors=colors,
        length_codes={str(k): tuple(v) for k, v in lim["length_codes"].items()},
        react_labels=react,
    )


CATALOG: Final[Catalog] = load()


# ── Ответы ────────────────────────────────────────────────────────────────────────────────────


def empty() -> dict[str, Any]:
    return {
        "order": [],
        "r": {},
        "tok": {},
        "q": {},
        "open": "",
        "lim": {
            "skirt": [],
            "dress": [],
            "heel": [],
            "metal": [],
            "cwant": [],
            "cno": [],
            "noOwn": "",
            "height": None,
        },
    }


def _bad(msg: str) -> AppError:
    return AppError("style_v4_invalid", msg, 422)


def _text(value: object, limit: int, what: str) -> str:
    s = str(value or "").strip()
    if len(s) > limit:
        raise _bad(f"{what}: не длиннее {limit} знаков.")
    if _STOP.search(s):
        raise _bad(f"{what}: без телефонов и ссылок.")
    return s


def _lengths(values: Any) -> list[str]:
    vals = [str(v) for v in values or []]
    if not set(vals) <= set(CATALOG.lengths) or len(set(vals)) != len(vals):
        raise _bad("Длина: неизвестное значение.")
    if NOT_WORN in vals and len(vals) > 1:
        raise _bad("«Не ношу» — только отдельно.")
    return vals


def merge(
    current: Mapping[str, Any] | None, patch: Mapping[str, Any], c: Catalog = CATALOG
) -> dict[str, Any]:
    """Частичное сохранение шага: проверяет и вливает `patch` в ответы. Порядок стилей ставится один
    раз (перестановка теряла бы, где она остановилась)."""
    out = empty()
    for k, v in (current or {}).items():
        out[k] = v
    out["lim"] = {**empty()["lim"], **(out.get("lim") or {})}
    if "order" in patch:
        order = [str(x) for x in patch["order"] or []]
        if sorted(order) != sorted(c.styles) or any(not c.styles[i].core for i in order[:14]):
            raise _bad("Порядок стилей: все 28, сначала 14 ядровых.")
        if not out["order"]:
            out["order"] = order
    for sid, verdict in (patch.get("r") or {}).items():
        if sid not in c.styles or (verdict is not None and verdict not in REACTS):
            raise _bad("Ответ на стиль: неизвестное значение.")
        r = dict(out["r"])
        if verdict is None:
            r.pop(sid, None)
        else:
            r[sid] = verdict
        out["r"] = r
    for sid, marks in (patch.get("tok") or {}).items():
        if sid not in c.styles or not isinstance(marks, Mapping):
            raise _bad("Слова стиля: неизвестный стиль.")
        clean = {str(w): str(v) for w, v in marks.items() if v is not None}
        if not set(clean) <= set(c.styles[sid].words) or not set(clean.values()) <= {"yes", "no"}:
            raise _bad("Слова стиля: неизвестное слово.")
        out["tok"] = {**out["tok"], sid: clean}
    for qid, picks in (patch.get("q") or {}).items():
        q = c.questions.get(qid)
        vals = [str(p) for p in picks or []]
        if (
            q is None
            or not set(vals) <= set(q.options)
            or len(set(vals)) != len(vals)
            or len(vals) > q.max
        ):
            raise _bad("Ответ на вопрос: неизвестное значение.")
        out["q"] = {**out["q"], qid: vals}
    if "open" in patch:
        out["open"] = _text(patch["open"], OPEN_MAX, "Своими словами")
    lim_patch = patch.get("lim") or {}
    lim = dict(out["lim"])
    for key in ("skirt", "dress"):
        if key in lim_patch:
            lim[key] = _lengths(lim_patch[key])
    for key, allowed in (("heel", c.heel), ("metal", c.metal)):
        if key in lim_patch:
            vals = [str(v) for v in lim_patch[key] or []]
            if len(vals) > 1 or not set(vals) <= set(allowed):
                raise _bad("Граница: одно значение из списка.")
            lim[key] = vals
    for key in ("cwant", "cno"):
        if key in lim_patch:
            vals = [str(v) for v in lim_patch[key] or []]
            if not set(vals) <= set(c.colors) or len(set(vals)) != len(vals):
                raise _bad("Цвет: неизвестное значение.")
            lim[key] = vals
    if set(lim["cwant"]) & set(lim["cno"]):
        raise _bad("Один цвет не может быть и «хочу», и «не надену».")
    if "noOwn" in lim_patch:
        lim["noOwn"] = _text(lim_patch["noOwn"], NO_OWN_MAX, "Не надену")
    if "height" in lim_patch:
        h = lim_patch["height"]
        if h in (None, ""):
            lim["height"] = None
        else:
            try:
                hv = int(h)
            except (TypeError, ValueError):
                raise _bad("Рост: число в сантиметрах.") from None
            if not HEIGHT_RANGE[0] <= hv <= HEIGHT_RANGE[1]:
                raise _bad("Рост: от 130 до 210 см.")
            lim["height"] = hv
    out["lim"] = lim
    return out


def styles_done(a: Mapping[str, Any], c: Catalog = CATALOG) -> bool:
    return set(a.get("r") or {}) >= set(c.styles)


def next_style(a: Mapping[str, Any]) -> str | None:
    """Первый неотвеченный по её порядку — куда вернуть после закрытия приложения."""
    r = a.get("r") or {}
    return next((sid for sid in a.get("order") or () if sid not in r), None)


# ── Текст для модели (перенос теста 4) ────────────────────────────────────────────────────────


def _marks(a: Mapping[str, Any], sid: str, v: str) -> list[str]:
    tok = (a.get("tok") or {}).get(sid) or {}
    # Порядок — как она отмечала (`Object.keys` теста 4), слова вне карточки отбрасываются.
    words = set(CATALOG.styles[sid].words)
    return [w for w, val in tok.items() if val == v and w in words]


def _clash(a: Mapping[str, Any], w: str) -> bool:
    """Слова, которые спорят с её границами, в текст не идут (`clash` теста 4)."""
    lim = a.get("lim") or {}
    skirt, dress, heel = lim.get("skirt") or [], lim.get("dress") or [], lim.get("heel") or []
    if skirt[:1] == [NOT_WORN] and "юбк" in w:
        return True
    if dress[:1] == [NOT_WORN] and "плать" in w:
        return True
    if skirt and "в пол" not in skirt and w == "длинная юбка":
        return True
    if (
        dress
        and "в пол" not in dress
        and w in ("длинное платье", "вечернее платье в пол", "длинное платье по фигуре")
    ):
        return True
    return bool(heel) and heel[0] in ("без каблука", "низкий устойчивый") and w == "туфли-лодочки"


def _style_line(a: Mapping[str, Any], sid: str, full: bool) -> str:
    s = CATALOG.styles[sid]
    yes = [w for w in _marks(a, sid, "yes") if not _clash(a, w)]
    no = _marks(a, sid, "no")
    rest = [w for w in s.words if w not in no and w not in yes and not _clash(a, w)]
    tail = f"; не моё — {', '.join(no)}" if no else ""
    if not full:
        return f"— {s.name}: {', '.join(yes)}{tail}" if yes else f"— {s.name}{tail}"
    if not yes:
        return f"— {s.name}: {', '.join(rest)}{tail}"
    more = f"; ещё — {', '.join(rest)}" if rest else ""
    return f"— {s.name}: особенно моё — {', '.join(yes)}{more}{tail}"


def _by(a: Mapping[str, Any], v: str) -> list[str]:
    r = a.get("r") or {}
    return [sid for sid in a.get("order") or sorted(CATALOG.styles) if r.get(sid) == v]


def limit_lines(a: Mapping[str, Any]) -> list[str]:
    lim = a.get("lim") or {}
    out: list[str] = []
    for key, noun in (("skirt", "Юбки"), ("dress", "Платья")):
        vals = lim.get(key) or []
        if vals:
            out.append(
                f"{noun} не ношу." if vals[0] == NOT_WORN else f"{noun} ношу: {', '.join(vals)}."
            )
    heel = lim.get("heel") or []
    if heel and heel[0] != "неважно":
        out.append(f"Каблук: {heel[0]}.")
    metal = lim.get("metal") or []
    if metal:
        out.append(
            f"Украшения: {'и серебро, и золото' if metal[0] == 'и то и другое' else metal[0]}."
        )
    if lim.get("cwant"):
        out.append(f"Мои цвета: {', '.join(lim['cwant'])}.")
    if lim.get("cno"):
        out.append(f"Цвета, которые не надену: {', '.join(lim['cno'])}.")
    if (lim.get("noOwn") or "").strip():
        out.append(f"Не надену: {lim['noOwn'].strip()}.")
    h = lim.get("height")
    if isinstance(h, int) and HEIGHT_RANGE[0] <= h <= HEIGHT_RANGE[1]:
        out.append(f"Рост {h} см.")
    return out


def answers_block(a: Mapping[str, Any]) -> str:
    lines = ["МОИ ОТВЕТЫ", ""]
    q = a.get("q") or {}
    for qid, label in Q_LABELS.items():
        if q.get(qid):
            lines.append(f"{label}: {'; '.join(q[qid])}.")
    yes, tr, md, pt, no = (_by(a, v) for v in REACTS)
    if yes or tr:
        lines += [
            "",
            (
                "Главное — стили, которые я назвала своими. «Под настроение» и «частично» — "
                "только как приправа, не основа мудборда."
                if yes
                else "Главное — стили, которые мне нравятся. «Под настроение» и «частично» — "
                "только как приправа."
            ),
        ]
    if yes:
        lines += ["", "Стили, которые я назвала своими:", *(_style_line(a, s, True) for s in yes)]
    if tr:
        lines += ["", "Нравится, но не носила:", *(_style_line(a, s, True) for s in tr)]
    if md:
        lines += [
            "",
            "Под настроение (беру только эти детали):",
            *(_style_line(a, s, False) for s in md),
        ]
    if pt:
        lines += [
            "",
            "Частично моё (беру только эти детали):",
            *(_style_line(a, s, False) for s in pt),
        ]
    if no:
        lines += ["", f"Не моё: {', '.join(CATALOG.styles[s].name.lower() for s in no)}."]
    if (a.get("open") or "").strip():
        lines += ["", f"Чего в тесте не было, а мне близко: {a['open'].strip()}"]
    lim = limit_lines(a)
    if lim:
        lines += ["", *lim]
    return "\n".join(lines)


_LIKENESS: Final = (
    "Самое важное — сходство. Это должна быть я, а не похожая девушка: те же черты лица, форма "
    "лица, глаза, "
    "нос, губы, брови, естественная асимметрия, кожа, возраст и причёска, как на моих фото. Не "
    "улучшай, не "
    "омолаживай, не делай красивее и не меняй пропорции тела. Крупный портрет — самое похожее "
    "изображение на "
    "мудборде.\n\n"
    "Каждый мудборд — вертикальный коллаж 4:5. Я появляюсь ровно три раза с лицом: крупный "
    "портрет, в полный "
    "рост с обувью и ещё один момент; на мне три разных образа. Вокруг вещи отдельно, украшения, "
    "предметы, "
    "места, фактуры — много фрагментов разного размера. Одежду с моих фото не повторяй. Без "
    "надписей и других "
    "узнаваемых людей."
)
_NO_PHOTO: Final = (
    "Каждый мудборд — вертикальный коллаж 4:5. Своих фото я не даю, поэтому людей с лицами на "
    "мудбордах нет: "
    "три образа покажи целиком — выкладкой или на манекене, с обувью и аксессуарами. Вокруг вещи "
    "отдельно, "
    "украшения, предметы, места, фактуры — много фрагментов разного размера. Без надписей и "
    "узнаваемых людей."
)


def main_text(a: Mapping[str, Any]) -> str:
    """Текст 1 теста 4 как есть (шесть фото, «2–3», «дальше») — эталон для теста переноса."""
    return (
        "Ты арт-директор модного журнала и мой личный стилист. Я прикладываю шесть своих "
        "фотографий: первые три "
        "показывают лицо, последние три фигуру. Ниже мои ответы в стилевом тесте. Прочитай их и "
        "сам реши, какие "
        "2–3 мудборда мне сделать: какие настроения, места, время суток, одежда, предметы. "
        "Мудборды должны "
        "заметно отличаться друг от друга. Ничего у меня не уточняй.\n\n"
        "Сначала коротко, в 2–3 строки на каждый, напиши, какие мудборды ты придумал. Потом "
        "сразу сгенерируй "
        "первый. Следующий — когда я напишу «дальше».\n\n"
        f"{_LIKENESS}\n\n{answers_block(a)}\n"
    )


def plan_text(a: Mapping[str, Any], photos: tuple[str, ...]) -> str:
    """Текст шага замысла: три мудборда, пока без рисования; фото — по её слотам (0–3)."""
    if photos:
        listed = "; ".join(f"{i + 1} — {PHOTO_SLOTS[s]}" for i, s in enumerate(photos))
        intro = f"Я прикладываю свои фотографии: {listed}. "
        body = _LIKENESS
    else:
        intro = ""
        body = _NO_PHOTO
    return (
        f"Ты арт-директор модного журнала и мой личный стилист. {intro}Ниже мои ответы в стилевом "
        "тесте. "
        "Прочитай их и сам реши, какие три мудборда мне сделать: какие настроения, места, время "
        "суток, одежда, "
        "предметы. Мудборды должны заметно отличаться друг от друга. Ничего у меня не уточняй.\n\n"
        "Сначала коротко, в 2–3 строки на каждый, напиши, какие мудборды ты придумал. Пока "
        "ничего не рисуй: "
        "рисовать будешь по моей команде, каждый мудборд отдельно.\n\n"
        f"{body}\n\n{answers_block(a)}\n"
    )


def try_text(a: Mapping[str, Any]) -> str:
    """Текст 2 теста 4 — «три неожиданных направления»."""
    lim = a.get("lim") or {}
    hints = len(_by(a, "try")) + len(_by(a, "mood")) + len(_by(a, "part"))
    b: list[str] = []
    if lim.get("skirt"):
        b.append(f"юбки {', '.join(lim['skirt'])}")
    if lim.get("dress"):
        b.append(f"платья {', '.join(lim['dress'])}")
    q7 = [re.sub(r"^выглядеть ", "", x) for x in (a.get("q") or {}).get("Q07") or []]
    if q7:
        b.append("не " + " и не ".join(q7))
    if (lim.get("noOwn") or "").strip():
        b.append(f"не надену: {lim['noOwn'].strip()}")
    return (
        "Теперь придумай ещё три неожиданных стилевых направления, которых мы пока не пробовали, "
        "сохранив мою "
        "внешность и индивидуальность."
        + (
            " Подсказка — то, что у меня «нравится, но не носила», «под настроение» и «частично "
            "моё»."
            if hints
            else ""
        )
        + (" Стили, которые я назвала не моими, не бери." if _by(a, "no") else "")
        + (f" Мои границы остаются: {'; '.join(b)}." if b else "")
        + "\n\nСначала коротко напиши замысел трёх, потом сразу сгенерируй первый. "
        "Следующий — когда я напишу «дальше».\n"
    )


def bounds_line(a: Mapping[str, Any]) -> str:
    """Её границы одной строкой — повторяется в каждой команде «нарисуй» (прогон 18.11: без повтора
    модель теряла «низкий устойчивый каблук»)."""
    lim = a.get("lim") or {}
    parts: list[str] = []
    for key, noun in (("skirt", "юбки"), ("dress", "платья")):
        vals = lim.get(key) or []
        if vals:
            parts.append(
                f"{noun} не ношу" if vals[0] == NOT_WORN else f"{noun} только {', '.join(vals)}"
            )
    heel = (lim.get("heel") or [""])[0]
    if heel == "без каблука":
        parts.append("обувь без каблука")
    elif heel == "низкий устойчивый":
        parts.append("каблук только низкий и устойчивый (никаких шпилек и тонких каблуков)")
    elif heel == "средний":
        parts.append("каблук не выше среднего, без шпилек")
    if lim.get("cno"):
        parts.append("без цветов: " + ", ".join(lim["cno"]))
    return f"Соблюдай мои границы на этой картинке: {'; '.join(parts)}." if parts else ""


# ── Профиль стиля ─────────────────────────────────────────────────────────────────────────────


def _word_axes(word: str) -> list[tuple[str, str]]:
    w = word.lower()
    return [(axis, code) for stem, axis, code in WORD_AXES if stem in w]


def _word_family(word: str) -> str | None:
    w = word.lower()
    return next((fam for stem, fam in WORD_FAMILIES if stem in w), None)


def avoid_keys(a: Mapping[str, Any]) -> list[str]:
    """Границы → фишки «не хочу» (`avoid.json`, ключи `v4_*`; «без каблука» — прежняя «Каблуки»)."""
    lim = a.get("lim") or {}
    out: list[str] = []
    for key in ("skirt", "dress"):
        vals = lim.get(key) or []
        if not vals:
            continue
        if vals[0] == NOT_WORN:
            out.append(f"v4_{key}_all")
            continue
        allowed = {code for v in vals for code in CATALOG.length_codes.get(v, ())}
        for code in ("SHORT", "MIDI", "LONG"):
            group = {"LONG", "MAXI"} if code == "LONG" else {code}
            if not group & allowed:
                out.append(f"v4_{key}_{code.lower()}")
    heel = (lim.get("heel") or [""])[0]
    out += {
        "без каблука": ["heels"],
        "низкий устойчивый": ["v4_high_heels"],
        "средний": ["v4_stiletto"],
    }.get(heel, [])
    names = list(CATALOG.colors)
    out += [f"v4_color_{names.index(n):02d}" for n in lim.get("cno") or () if n in names]
    return [k for k in out if k in DICTS.avoid]


#: Слой «на мудбордах» (шаг 3.4): вещи замысла весят половину её ответов — самый частый признак
#: замысла получает половину веса её главного признака той же оси.
PLAN_WEIGHT: Final = 0.5
#: Оси вещи замысла → оси профиля.
PLAN_AXES: Final[dict[str, str]] = {
    "length": "length",
    "fit": "fit",
    "silhouette": "silhouette",
    "material": "material",
    "print": "print",
}


def plan_items(plan: Mapping[str, Any] | None) -> list[dict[str, Any]]:
    """Вещи всех образов тройки — компактно, без названий: вход слоя «на мудбордах»."""
    out: list[dict[str, Any]] = []
    for board in (plan or {}).get("boards") or ():
        for look in (board or {}).get("looks") or ():
            for it in (look or {}).get("items") or ():
                if isinstance(it, Mapping) and it.get("category"):
                    out.append(
                        {
                            k: it.get(k)
                            for k in ("category", "group", "color", *PLAN_AXES)
                            if it.get(k)
                        }
                    )
    return out


def _plan_layer(
    items: Sequence[Mapping[str, Any]],
    scores: dict[str, dict[str, float]],
    fam_score: dict[str, float],
) -> None:
    def layer(target: dict[str, float], values: list[str]) -> None:
        if not values:
            return
        counts: dict[str, int] = {}
        for v in values:
            counts[v] = counts.get(v, 0) + 1
        peak = max((v for v in target.values() if v > 0), default=1.0)
        top = max(counts.values())
        for code, n in counts.items():
            target[code] = target.get(code, 0.0) + PLAN_WEIGHT * peak * n / top

    for key, axis in PLAN_AXES.items():
        allowed = AXES[axis]
        layer(scores[axis], [str(it[key]) for it in items if it.get(key) in allowed])
    layer(fam_score, [str(it["color"]) for it in items if it.get("color") in FAMILIES])


def compute(a: Mapping[str, Any], mood_items: Sequence[Mapping[str, Any]] = ()) -> Profile:
    """Профиль из ответов теста; `mood_items` — вещи последней тройки (слой «на мудбордах»)."""
    r = a.get("r") or {}
    scores: dict[str, dict[str, float]] = {axis: {} for axis in AXES}
    fam_score: dict[str, float] = {}

    def add(axis: str, code: str, w: float) -> None:
        scores[axis][code] = scores[axis].get(code, 0.0) + w

    for sid, verdict in r.items():
        s = CATALOG.styles.get(sid)
        if s is None:
            continue
        rw = REACT_WEIGHT[verdict]
        for tag, tw in s.tags.items():
            add("styles", tag, rw * tw)
        yes, no = set(_marks(a, sid, "yes")), set(_marks(a, sid, "no"))
        # «Свои» и «нравится» — весь стиль; «под настроение» и «частично» — только отмеченное.
        words = [
            w
            for w in s.words
            if (verdict in ("yes", "try") or w in yes) and w not in no and not _clash(a, w)
        ]
        for w in words:
            wt = max(rw, 0.0) + (WORD_YES if w in yes else 0.0)
            for axis, code in _word_axes(w):
                add(axis, code, wt)
            fam = _word_family(w)
            if fam is not None and wt > 0:
                fam_score[fam] = fam_score.get(fam, 0.0) + wt
        for w in no:
            for axis, code in _word_axes(w):
                add(axis, code, WORD_NO)

    _plan_layer(mood_items, scores, fam_score)
    axes: dict[str, list[tuple[str, float]]] = {}
    for axis, sc in scores.items():
        positive = sorted(((c, v) for c, v in sc.items() if v > 0), key=lambda x: (-x[1], x[0]))
        top = positive[: TOP_K[axis]]
        peak = top[0][1] if top else 1.0
        axes[axis] = [(c, round(v / peak, 3)) for c, v in top]

    lim = a.get("lim") or {}
    # Семья уходит из палитры, только если «не надену» все её цвета: «фуксия» не отменяет розовый.
    cno = set(lim.get("cno") or ())
    banned = {
        fam
        for fam in {f for _, f in CATALOG.colors.values()}
        if all(n in cno for n, (_, f) in CATALOG.colors.items() if f == fam)
    }
    palette: list[dict[str, str]] = []
    for n in lim.get("cwant") or ():
        hex_, fam = CATALOG.colors[n]
        if fam not in {p["family"] for p in palette}:
            palette.append({"family": fam, "hex": hex_, "name": n.capitalize()})
    for fam in sorted(fam_score, key=lambda f: (-fam_score[f], f)):
        if len(palette) >= PALETTE_MAX:
            break
        if fam in banned or fam in {p["family"] for p in palette}:
            continue
        hex_, name = next(
            ((h, n) for n, (h, f) in CATALOG.colors.items() if f == fam), ("#999999", fam.lower())
        )
        palette.append({"family": fam, "hex": hex_, "name": name.capitalize()})

    yes_names = [CATALOG.styles[s].name for s in _by(a, "yes")]
    words = yes_names[:2] or [CATALOG.styles[s].name for s in _by(a, "try")][:2]
    if palette:
        words.append(palette[0]["name"])
    return Profile(palette, axes, avoid_keys(a), words[:3], None)
