"""Генератор `backend/assets/style/v4.json` и фишек «не хочу» из границ (SPEC шаг 1.1, 1.4).

Стили, вопросы, границы и цвета берутся из HTML артефакта «Твой мудборд · тест 4» (редакция 18.11) —
без перепечатки руками. Наши метки (стиль-архетипы, семьи цветов, правила «не хочу») — здесь.

Запуск: python3 gen_v4_catalog.py <artifact.html>
"""

import json
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parents[3]
ASSETS = ROOT / "backend/assets/style"

# Стиль → стиль-архетипы детектора (CASUAL, CLASSIC, SPORTY, ROMANTIC, MINIMAL, BOLD), веса 0..1.
TAGS = {
    "T01": {"MINIMAL": 1, "CLASSIC": 0.5},
    "T02": {"CASUAL": 1},
    "T03": {"CLASSIC": 1, "MINIMAL": 0.4},
    "T04": {"BOLD": 1, "ROMANTIC": 0.4},
    "T05": {"ROMANTIC": 1},
    "T06": {"ROMANTIC": 0.7, "CLASSIC": 0.5},
    "T07": {"BOLD": 1},
    "T08": {"BOLD": 0.8, "ROMANTIC": 0.3},
    "T09": {"SPORTY": 1, "CASUAL": 0.4},
    "T10": {"CASUAL": 0.7, "SPORTY": 0.4},
    "T11": {"ROMANTIC": 0.7, "BOLD": 0.6},
    "T12": {"ROMANTIC": 0.6, "CASUAL": 0.5},
    "T13": {"BOLD": 0.8, "CASUAL": 0.3},
    "T14": {"CLASSIC": 0.7, "MINIMAL": 0.5},
    "T15": {"MINIMAL": 1, "CASUAL": 0.4},
    "T16": {"CLASSIC": 1, "MINIMAL": 0.6},
    "T17": {"CLASSIC": 0.7, "CASUAL": 0.5, "ROMANTIC": 0.3},
    "T18": {"ROMANTIC": 0.7, "BOLD": 0.4, "CLASSIC": 0.3},
    "T19": {"CASUAL": 0.7, "ROMANTIC": 0.5},
    "T20": {"ROMANTIC": 0.6, "BOLD": 0.4},
    "T21": {"ROMANTIC": 0.8, "MINIMAL": 0.3},
    "T22": {"BOLD": 0.8, "CASUAL": 0.5},
    "T23": {"MINIMAL": 0.8, "CLASSIC": 0.4},
    "T24": {"CASUAL": 0.7, "BOLD": 0.4},
    "T25": {"CASUAL": 0.7, "SPORTY": 0.5, "BOLD": 0.4},
    "T26": {"CLASSIC": 0.8, "CASUAL": 0.3},
    "T27": {"MINIMAL": 0.7, "BOLD": 0.5},
    "T28": {"BOLD": 1},
}

# 20 цветов границ → семья детектора; стемы — для «не надену», когда семья общая с другим цветом.
COLORS = {
    "белый": ("WHITE", ["белоснеж", "белый", "белая", "белое", "белые"]),
    "молочный": ("WHITE", ["молочн", "айвори", "кремов"]),
    "бежевый": ("BEIGE", []),
    "серый": ("GREY", []),
    "чёрный": ("BLACK", []),
    "тёмно-синий": ("BLUE", ["тёмно-син", "темно-син", "нави", "navy"]),
    "голубой": ("LIGHT_BLUE", ["голуб"]),
    "ярко-синий": ("BLUE", ["ярко-син", "электрик", "кобальт"]),
    "бирюзовый": ("LIGHT_BLUE", ["бирюз"]),
    "зелёный": ("GREEN", ["зелён", "зелен", "изумруд"]),
    "оливковый": ("GREEN", ["олив", "хаки"]),
    "жёлтый": ("YELLOW", []),
    "оранжевый": ("ORANGE", ["оранж", "апельсин"]),
    "терракотовый": ("ORANGE", ["терракот", "кирпич"]),
    "красный": ("RED", ["красн", "алый"]),
    "бордовый": ("RED", ["бордо", "винн", "марсал"]),
    "розовый": ("PINK", ["розов", "пудров"]),
    "фуксия": ("PINK", ["фукси", "малинов"]),
    "сиреневый": ("PURPLE", []),
    "коричневый": ("BROWN", []),
}

# Длины границ → коды оси длины. «До колена» и «миди» сливаются в MIDI (детектор их не различает).
LEN_CODES = {"мини": ["SHORT"], "до колена": ["MIDI"], "миди": ["MIDI"], "в пол": ["LONG", "MAXI"]}
#: Длина по названию — когда у товара нет признака длины (шаг 3.3: юбки длиннее мини не должны
#: просочиться без разметки). Только однозначные слова: «длинн» ловило бы «длинный рукав», «мини» —
#: «минимализм».
LEN_STEMS = {
    "SHORT": ["мини-", "-мини", " мини ", "mini-"],
    "MIDI": ["миди", "midi"],
    "LONG": ["макси", "maxi", "в пол"],
}
SKIRTS = ["BOTTOMS_SKIRTS"]
DRESSES = ["DRESSES_DRESSES", "DRESSES_SUNDRESSES"]


def _js_obj(src: str) -> object:
    """JS-литерал теста → JSON: кавычки ключей и одинарные строки."""
    s = re.sub(r"([{,])\s*([a-zA-Z_][a-zA-Z0-9_]*)\s*:", r'\1"\2":', src)
    s = re.sub(r"'((?:[^'\\]|\\.)*)'", lambda m: json.dumps(m.group(1), ensure_ascii=False), s)
    return json.loads(s)


def _between(html: str, start: str, end: str) -> str:
    i = html.index(start) + len(start)
    return html[i : html.index(end, i)]


def chips() -> list[dict]:
    out: list[dict] = []
    for name, groups, cats in (("skirt", ["BOTTOMS"], SKIRTS), ("dress", ["DRESSES"], DRESSES)):
        noun = "Юбки" if name == "skirt" else "Платья"
        for code, label in (("SHORT", "мини"), ("MIDI", "миди"), ("LONG", "в пол")):
            values = ["LONG", "MAXI"] if code == "LONG" else [code]
            out.append({
                "key": f"v4_{name}_{code.lower()}", "label": f"{noun} {label}", "v4": True,
                "rule": {"axis": "length", "values": values, "stems": LEN_STEMS[code],
                         "groups": groups, "categories": cats},
                "detect": "attr",
            })
        out.append({
            "key": f"v4_{name}_all", "label": f"{noun}", "v4": True,
            "rule": {"groups": groups, "categories": cats, "all": True}, "detect": "attr",
        })
    out.append({
        "key": "v4_stiletto", "label": "Шпилька", "v4": True,
        "rule": {"stems": ["шпильк", "stiletto"], "groups": ["FOOTWEAR"]}, "detect": "stem",
    })
    out.append({
        "key": "v4_high_heels", "label": "Высокий каблук", "v4": True,
        "rule": {"stems": ["шпильк", "stiletto", "высокий каблук", "высоком каблук", "высоким каблук",
                           "на платформе и каблук"], "groups": ["FOOTWEAR"]},
        "detect": "stem",
    })
    fam_count: dict[str, int] = {}
    for fam, _ in COLORS.values():
        fam_count[fam] = fam_count.get(fam, 0) + 1
    for i, (name, (fam, stems)) in enumerate(COLORS.items()):
        rule = {"axis": "color", "values": [fam]} if fam_count[fam] == 1 else {"stems": stems}
        out.append({
            "key": f"v4_color_{i:02d}", "label": name.capitalize(), "v4": True, "color": name,
            "rule": rule, "detect": "attr" if "axis" in rule else "stem",
        })
    return out


def main() -> None:
    html = pathlib.Path(sys.argv[1]).read_text(encoding="utf-8")
    qs = _js_obj(_between(html, "const QS=", ";\n/*"))
    styles = _js_obj(_between(html, "const STYLES=", ";\n\nconst SIMG"))
    lens = _js_obj(_between(html, "const LENS=", ";"))
    heel = _js_obj(_between(html, "const HEEL=", ";"))
    metal = _js_obj(_between(html, "const METAL=", ";"))
    hexes = _js_obj(_between(html, "const COLOR_HEX=", ";"))
    react = _js_obj(_between(html, "const REACT=", ";"))
    assert len(styles) == 28 and sum(1 for s in styles if s.get("core")) == 14, "28 стилей, 14 ядро"
    assert list(hexes) == list(COLORS), "цвета теста изменились — сверить COLORS"
    catalog = {
        "_source": "Артефакт «Твой мудборд · тест 4» (редакция 18.11); генератор docs/research/moodboard-v4-2026-11-18/gen_v4_catalog.py",
        "react": [{"key": k, "label": label} for k, label in react],
        "styles": [
            {
                "id": s["id"], "core": bool(s.get("core")), "name": s["n"], "words": s["w"],
                "pal": s["pal"], "img": f"style4/{s['id']}.jpg", "tags": TAGS[s["id"]],
            }
            for s in styles
        ],
        "questions": [{"id": q["id"], "text": q["t"], "max": q["max"], "options": q["o"]} for q in qs],
        "limits": {
            "lengths": lens, "heel": heel, "metal": metal,
            "colors": [{"name": n, "hex": h, "family": COLORS[n][0]} for n, h in hexes.items()],
            "length_codes": LEN_CODES,
        },
    }
    (ASSETS / "v4.json").write_text(json.dumps(catalog, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    av = json.loads((ASSETS / "avoid.json").read_text(encoding="utf-8"))
    av["chips"] = [c for c in av["chips"] if not c.get("v4")] + chips()
    (ASSETS / "avoid.json").write_text(json.dumps(av, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print("ok", len(catalog["styles"]), "styles,", len(av["chips"]), "chips")


if __name__ == "__main__":
    main()
