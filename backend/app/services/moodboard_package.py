"""Пакет для генерации мудборда в ChatGPT, анкета v2.4 (D-182, спека `v2-4/README.md` §5).

CRM отдаёт zip `mood-{id}/`. Всё внутри понятно ChatGPT без оператора:

- `00_START_HERE.md` — промпт (`assets/moodboard/prompt-en.md`) с указанием, где в архиве данные:
  срабатывает, если zip загрузить в чат целиком (тексты ChatGPT распакует и прочитает; картинки из
  архива он не видит, поэтому всё нужное есть и текстом);
- `message.md` — тот же промпт с данными внутри: вставить в чат одним сообщением и приложить
  картинки из `attach/` (надёжный путь, картинки модель видит);
- `data.json` — ответы со стабильными ID, вопросами, вариантами и смысловым статусом;
- `passports.md` — паспорта направлений, на которые она отозвалась;
- `attach/` — карточки выбранных животных и растений, не больше `MAX_ATTACHMENTS`;
- `photo/portrait.jpg` — её фото для ручной вклейки в пустую ячейку, только при разрешении
  `portrait_use`. В ChatGPT не уходит: ТЗ генератора запрещает отдавать лицо генератору, а
  выбирать мир по лицу больше не нужно (миров нет, владелец 15.10);
- `README.txt` — по-русски для оператора.

Значения в `data.json` по-русски дословно, как видел человек; ключи по-английски под промпт.
Подписи вариантов — `moodboard_vocab` (копия лендинга). Контактов в пакете нет.
"""

from __future__ import annotations

import io
import json
import re
import zipfile
from collections.abc import Callable
from functools import cache
from pathlib import Path
from typing import Any, Final

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError
from app.models.enums import AdminAuditAction, MoodboardStatus
from app.models.moodboard import MoodboardApplication
from app.services import audit_service
from app.services import moodboard_vocab as vocab
from app.services.storage import StorageProvider

ASSETS_DIR: Final = Path(__file__).resolve().parents[2] / "assets" / "moodboard"
PACKAGE_FORMAT: Final = "swap-moodboard/2"
# Сколько картинок прикладывать к одному сообщению (ревью 14.10 §4.1: лимиты ChatGPT на сообщение
# 10–20 по разным источникам, держим запас).
MAX_ATTACHMENTS: Final = 8

# Смысловой статус ответа (анкета v2.4, правило 3; таблица §2 промпта).
STYLE_STATUS: Final = {
    "self_style": "self",
    "aspirational_style": "aspirational",
    "aesthetic_like": "aesthetic_like",
    "not_for_me": "not_for_me",
    "unknown": "unknown",
}
SELF_STATUS: Final = {
    "S1": "self",
    "S2": "aspirational",
    "S3": "practical",
    # S4 «как хочется чувствовать себя в одежде» — задача одежды (ТЗ интерпретации v1.1, §4), а
    # не желание стать другой: иначе модель сжимает его до одного маленького фрагмента.
    "S4": "practical",
    "S5": "practical",
    "S6": "self",
    "S7": "limit",
}
PLACE_STATUS: Final = {"self": "self", "like": "aesthetic_like"}
PLANT_STATUS: Final = {
    "self": "self",
    "like": "aesthetic_like",
    "wish": "aspirational",
    "no": "not_for_me",
}

README: Final = """Пакет анкеты «Твой мудборд» №{id} для ChatGPT (анкета v2.4).
{photo_note}
Как отправить:
1. Открой новый чат в ChatGPT (платный план). Лучше временный чат или чат с выключенной памятью,
   иначе ChatGPT перенесёт вкусы прошлой анкеты в эту.
2. Открой message.md, скопируй его целиком и вставь в сообщение.
3. Приложи к этому же сообщению картинки из папки attach/ по порядку номеров.{attach_note}
4. Отправь. ChatGPT напишет паспорт, ядро, концепцию и план фрагментов (по-русски) и нарисует
   один коллаж.

{zip_note}

Проверка: у каждой строки паспорта и каждого фрагмента должны стоять номер и ID ответов.
Если что-то понято неверно, напиши в том же чате «исправь пункт N на …» и попроси
перерисовать.{paste_note}

data.json — те же данные отдельным файлом, для будущей отправки через API.
"""

# Плейсхолдер в конце промпта: «[PASTE BELOW … ]». На его место встают данные.
_PLACEHOLDER = re.compile(r"\[PASTE BELOW.*\]\s*$", re.DOTALL)


@cache
def prompt_text() -> str:
    return (ASSETS_DIR / "prompt-en.md").read_text(encoding="utf-8")


@cache
def passports() -> dict[int, dict[str, Any]]:
    data = json.loads((ASSETS_DIR / "passports.json").read_text(encoding="utf-8"))
    return {int(p["n"]): p for p in data["passports"]}


def _card(name: str) -> bytes:
    return (ASSETS_DIR / "cards" / name).read_bytes()


def _labels(codes: list[str], options: dict[str, str]) -> list[str]:
    return [options[c] for c in codes if c in options]


def _labels_other(codes: list[str], options: dict[str, str], other: str | None) -> list[str]:
    """Подписи, где «Другое» с текстом заменено на «Другое: текст» (а не идёт дважды)."""
    if not other:
        return _labels(codes, options)
    return [*_labels([c for c in codes if c != "other"], options), f"Другое: {other}"]


class _Attachments:
    """Картинки для чата по порядку: номер, имя файла в zip, подпись, файл карточки в `cards/`.

    Байты читаются только при сборке zip: `build_data` без файлов нужен и карточке CRM."""

    def __init__(self) -> None:
        self.items: list[tuple[int, str, str, str]] = []

    def add(self, stem: str, what: str, card: str) -> int | None:
        if len(self.items) >= MAX_ATTACHMENTS:
            return None
        n = len(self.items) + 1
        self.items.append((n, f"{n}-{stem}.jpg", what, card))
        return n


# ---- data.json по разделам -------------------------------------------------------------------


def _styles(a: dict[str, Any]) -> tuple[list[dict[str, Any]], list[str]]:
    by_n = {int(s["n"]): s for s in a.get("styles") or [] if s.get("n") in vocab.DIRECTIONS}
    rows: list[dict[str, Any]] = []
    skipped: list[str] = []
    for n, title in vocab.DIRECTIONS.items():
        s = by_n.get(n)
        if s is None or not (s.get("reaction") or s.get("liked") or s.get("disliked")):
            skipped.append(title)
            continue
        reaction = s.get("reaction")
        when = _labels_other(s.get("occasions") or [], vocab.OCCASIONS, s.get("occasion_other"))
        rows.append(
            {
                "id": f"style:{n:02d}",
                "direction": title,
                "passport": n,
                "reaction": vocab.REACTIONS.get(str(reaction)),
                "status": STYLE_STATUS.get(str(reaction), "unknown"),
                "when": when,
                "wearing": vocab.WEARING.get(str(s.get("wearing"))),
                "liked": s.get("liked") or "",
                "disliked": s.get("disliked") or "",
            }
        )
    return rows, skipped


def _details(a: dict[str, Any]) -> list[dict[str, Any]]:
    d = a.get("details") or {}
    out = []
    for dim, (label, options) in vocab.DETAILS.items():
        if d.get(dim) in options:
            out.append(
                {
                    "id": f"details:{dim}",
                    "question": f"Какие детали приятнее видеть в образах? {label}",
                    "options": list(options.values()),
                    "answer": options[d[dim]],
                    "status": "aesthetic_like",
                }
            )
    return out


def _self_answers(a: dict[str, Any]) -> list[dict[str, Any]]:
    answers = a.get("self_answers") or {}
    out = []
    for key, q in vocab.SELF.items():
        ans = answers.get(key)
        if not ans or not (ans.get("options") or ans.get("own")):
            continue
        chosen = [c for c in ans.get("options") or [] if c != vocab.OWN]
        row: dict[str, Any] = {
            "id": key,
            "question": q.text,
            "options": [v for k, v in q.options.items() if k != vocab.OWN],
            "chosen": _labels(chosen, q.options),
            "own": ans.get("own"),
            "status": SELF_STATUS[key],
        }
        if key == "S2" and ans.get("where"):
            row["where"] = _labels(ans["where"], vocab.S2_WHERE)
        if key == "S7" and ans.get("too_much"):
            row["too_much"] = ans["too_much"]
        out.append(row)
    return out


def _places(a: dict[str, Any]) -> list[dict[str, Any]]:
    out = []
    for i, p in enumerate(a.get("places") or [], 1):
        label, varieties = vocab.SPACES.get(str(p.get("space")), (str(p.get("space")), {}))
        variety = p.get("variety")
        atmosphere = p.get("atmosphere")
        main = _labels_other(p.get("main") or [], vocab.PLACE_MAIN, p.get("main_other"))
        out.append(
            {
                "id": f"place:{i}",
                "place": label,
                "variety": p.get("own") if variety == vocab.OWN else varieties.get(str(variety)),
                "relevance": vocab.RELEVANCE_PLACE.get(str(p.get("relevance"))),
                # Место выбрано, но «про меня» или «нравится» не сказано: выбор сам по себе
                # отклик, вторичный (v2.4, шаг 4), а не «нет ответа».
                "status": PLACE_STATUS.get(str(p.get("relevance")), "aesthetic_like"),
                "atmosphere": (
                    p.get("atmosphere_own")
                    if atmosphere == vocab.OWN
                    else vocab.ATMOSPHERES.get(str(atmosphere))
                ),
                "what_matters": main,
            }
        )
    return out


def _colors(a: dict[str, Any]) -> dict[str, Any]:
    c = a.get("colors") or {}
    favorite: list[dict[str, Any]] = []
    for i, pick in enumerate(c.get("favorite") or [], 1):
        if pick.get("slug") in vocab.COLORS:
            name, hex_ = vocab.COLORS[pick["slug"]]
            favorite.append({"id": f"color:fav{i}", "color": name, "hex": hex_})
        elif pick.get("own"):
            favorite.append({"id": f"color:fav{i}", "color": pick["own"], "hex": None})
    comparisons = []
    for comp in c.get("comparisons") or []:
        left, right = vocab.COMPARISONS[comp["id"]]
        answer = comp.get("answer")
        shown = vocab.COMPARISON_ANSWERS.get(str(answer))
        if answer == "left":
            shown = f"{shown}: {left}"
        elif answer == "right":
            shown = f"{shown}: {right}"
        comparisons.append(
            {
                "id": comp["id"],
                "left": left,
                "right": right,
                "answer": shown,
                "noticed": comp.get("noticed") or "",
                "confidence": vocab.CONFIDENCE.get(str(comp.get("confidence"))),
                "status": "observation",
            }
        )
    seen = c.get("observations") or {}
    observations = [
        {
            "id": f"obs:{key}",
            "question": question,
            "answer": options[seen[key]],
            "status": "observation",
        }
        for key, (question, options) in vocab.OBSERVATIONS.items()
        if seen.get(key) in options
    ]
    return {
        "favorite": {
            "question": "Любимые оттенки в одежде и образах",
            "status": "aesthetic_like",
            "items": favorite,
        },
        "avoid": (
            {"id": "color:avoid", "text": c["avoid"], "status": "limit"} if c.get("avoid") else None
        ),
        "face_comparisons": comparisons,
        "face_observations": observations,
    }


def _animal_rows(
    an: dict[str, Any], role: str, att: _Attachments, me_slugs: set[str]
) -> list[dict[str, Any]]:
    out = []
    for i, pick in enumerate(an.get(role) or []):
        slug = str(pick.get("slug"))
        if slug not in vocab.ANIMALS:
            continue
        name = vocab.ANIMALS[slug]
        type_ = pick.get("type")
        cat_type = slug == "koshka" and type_ in vocab.CAT_TYPES
        type_label = vocab.CAT_TYPES[type_] if cat_type else type_
        image = None
        if role == "me":
            image = att.add(
                f"animal-me-{slug}",
                f"{name}, «Это я», карточка из анкеты",
                f"animal-{slug}.jpg",
            )
            if cat_type:
                att.add(
                    f"cat-type-{type_}",
                    f"Тип кошки: {type_label}, её выбор",
                    f"cat-{type_}.jpg",
                )
        elif i == 0 and slug not in me_slugs:
            image = att.add(
                f"animal-wish-{slug}", f"{name}, «Хочу такой образ»", f"animal-{slug}.jpg"
            )
        out.append(
            {
                "id": f"animal:{role}:{slug}",
                "animal": name,
                "type": type_label,
                "status": "self" if role == "me" else "aspirational",
                "image": image,
            }
        )
    return out


def _plant_order(a: dict[str, Any], app: MoodboardApplication) -> tuple[dict[str, Any], list[str]]:
    by_slug = {str(p.get("slug")): p for p in (a.get("plants") or {}).get("items") or []}
    shown = (app.metaphor_order or {}).get("plants") or list(vocab.PLANTS)
    return by_slug, [s for s in shown if s in by_slug and s in vocab.PLANTS]


def _add_plants(
    by_slug: dict[str, Any],
    order: list[str],
    att: _Attachments,
    wanted: Callable[[str | None], bool],
    *,
    limit: int | None = None,
) -> dict[str, int | None]:
    out: dict[str, int | None] = {}
    for slug in order:
        relevance = by_slug[slug].get("relevance")
        if not wanted(relevance) or (limit is not None and len(out) >= limit):
            continue
        name = vocab.PLANTS[slug][0]
        label = vocab.RELEVANCE_PLANT.get(str(relevance))
        what = f"{name}, «{label}»" if label else f"{name}, выбрано"
        out[slug] = att.add(f"plant-{relevance or 'chosen'}-{slug}", what, f"plant-{slug}.jpg")
    return out


def build_data(app: MoodboardApplication, *, portrait: bool) -> tuple[dict[str, Any], _Attachments]:
    """`data.json` и вложения. Порядок вложений (ревью 14.10 §4.2, по смыслу v2.4): животные «это
    я» (и тип кошки), растения «это тоже я», остальные выбранные растения кроме «не моё» и
    «хотела бы», одно животное «хочу», одно растение «хотела бы»."""
    a = app.answers
    att = _Attachments()
    an = a.get("animals") or {}
    me_slugs = {str(x.get("slug")) for x in an.get("me") or []}
    animals_me = _animal_rows(an, "me", att, me_slugs)
    by_slug, order = _plant_order(a, app)
    images = _add_plants(by_slug, order, att, lambda r: r == "self")
    images |= _add_plants(by_slug, order, att, lambda r: r in ("like", None))
    animals_wish = _animal_rows(an, "wish", att, me_slugs)
    images |= _add_plants(by_slug, order, att, lambda r: r == "wish", limit=1)

    plants = []
    for slug in order:
        p = by_slug[slug]
        name, card = vocab.PLANTS[slug]
        relevance = p.get("relevance")
        plants.append(
            {
                "id": f"plant:{slug}",
                "plant": name,
                "card": card,
                "relevance": vocab.RELEVANCE_PLANT.get(str(relevance)),
                "status": PLANT_STATUS.get(str(relevance), "aesthetic_like"),
                "refine": _labels(p.get("refine") or [], vocab.PLANT_REFINE),
                "text": p.get("text") or "",
                "image": images.get(slug),
            }
        )
    pl = a.get("plants") or {}
    final = a.get("final") or {}
    styles, skipped = _styles(a)
    data: dict[str, Any] = {
        "package": PACKAGE_FORMAT,
        "questionnaire_version": app.version,
        "application_id": app.id,
        "format": {"aspect": "2:3", "size": "1024x1536"},
        "photo": {"portrait_cell": portrait, "photo_sent_to_you": False},
        "attachments": [
            {"n": n, "file": f"attach/{name}", "what": what} for n, name, what, _ in att.items
        ],
        "final": {
            "main_association": (
                {
                    "id": "final:main",
                    "question": "Если в мудборде должна остаться только одна твоя ассоциация, "
                    "что это будет?",
                    "text": final["main_association"],
                    "status": "self",
                }
                if final.get("main_association")
                else None
            ),
            "missing": (
                {
                    "id": "final:missing",
                    "question": "Есть что-то важное в твоей эстетике, чего не было в вопросах?",
                    "text": final["missing"],
                    "status": "self",
                }
                if final.get("missing")
                else None
            ),
        },
        "styles": styles,
        "styles_not_answered": skipped,
        "details": _details(a),
        "self_answers": _self_answers(a),
        "places": _places(a),
        "colors": _colors(a),
        "animals": {
            "question": "Есть животное, в котором ты узнаёшь себя?",
            "me": animals_me,
            "wish": animals_wish,
            "own": {"id": "animal:own", "text": an["own"], "status": "self"}
            if an.get("own")
            else None,
            "none": bool(an.get("none")),
            "recognises": {
                "id": "animal:features",
                "chosen": _labels(an.get("features") or [], vocab.ANIMAL_FEATURES),
                "other": an.get("feature_other"),
                "text": an.get("text") or "",
            },
        },
        "plants": {
            "question": "Какое растение откликается тебе?",
            "items": plants,
            "own": {"id": "plant:own", "text": pl["own"], "status": "self"}
            if pl.get("own")
            else None,
            "none": bool(pl.get("none")),
        },
    }
    return data, att


# ---- тексты пакета ------------------------------------------------------------------------------


def _palette(p: dict[str, Any]) -> str:
    return ", ".join(f"{c['name']} {c['hex']}" for c in p["palette"])


def passports_md(data: dict[str, Any]) -> str:
    """Описания направлений: целиком для «мой стиль» и «хочу попробовать»; для «красиво, но не
    для меня» без комплектов, силуэтов и палитры (нравится как идея, носить не хочет: ревью
    промпт-инженера 15.10, генератор §12 — «розовый коллаж из "нравится нежная романтика"»);
    коротко для «не моё» с её текстом. Остальные не нужны: модель начнёт брать из чужих."""
    pp = passports()
    full = [s for s in data["styles"] if s["status"] in {"self", "aspirational"}]
    idea = [s for s in data["styles"] if s["status"] == "aesthetic_like"]
    short = [
        s for s in data["styles"] if s["status"] == "not_for_me" and (s["liked"] or s["disliked"])
    ]
    out = [
        "# passports.md",
        "",
        "Описания направлений от SWAP, не её слова: её тексты «нравится / не нравится» главнее.",
        "",
    ]
    for s in full:
        p = pp[s["passport"]]
        out += [
            f"## {p['n']}. {p['title']} ({p['title_alt']}) — {s['reaction']} [{s['id']}]",
            p["lead"],
            f"- Ключевые слова: {', '.join(p['keywords'])}",
            f"- Настроение: {p['mood']}",
            f"- Обязательные визуальные признаки: {'; '.join(p['features'])}",
            f"- Силуэты и пропорции: {p['silhouettes']}",
            f"- Характерные комплекты: {'; '.join(p['outfits'])}",
            f"- Палитра стиля: {_palette(p)}",
            f"- Материалы: {', '.join(p['materials'])}",
            f"- Аксессуары: {p['accessories']}",
            f"- Среда и атмосфера: {p['environment']}",
            f"- Не путать: {p['not_confuse']}",
            "",
        ]
    for s in idea:
        p = pp[s["passport"]]
        out += [
            f"## {p['n']}. {p['title']} — Красиво, но не для меня [{s['id']}]",
            "Не её одежда: отсюда не больше одного акцента, не одежда и не палитра.",
            f"- Ключевые слова: {', '.join(p['keywords'])}",
            f"- Настроение: {p['mood']}",
            f"- Материалы: {', '.join(p['materials'])}",
            f"- Ей здесь нравится: «{s['liked']}»" if s["liked"] else "- Ей здесь нравится: —",
            f"- Не нравится: «{s['disliked']}»" if s["disliked"] else "- Не нравится: —",
            "",
        ]
    for s in short:
        p = pp[s["passport"]]
        out += [
            f"## {p['n']}. {p['title']} — Не моё [{s['id']}]",
            f"- Ключевые слова стиля: {', '.join(p['keywords'])}",
            f"- Ей здесь нравится: «{s['liked']}»" if s["liked"] else "- Ей здесь нравится: —",
            f"- Не нравится: «{s['disliked']}»" if s["disliked"] else "- Не нравится: —",
            "",
        ]
    if not full and not idea and not short:
        out += ["Нет направлений, на которые она отозвалась.", ""]
    return "\n".join(out).rstrip() + "\n"


# Последний блок сообщения (ревью промпт-инженера 15.10): после ~300 строк данных инструкции сверху
# теряются, ChatGPT переспрашивает «сгенерировать?», а русские цитаты в промпте картинки
# протекают в неё буквами. Слово «portrait» в промпте картинки рисует человека в пустой ячейке.
NOW: Final = (
    "## Now\n\n"
    "Portrait cell: {cell}.\n"
    "Write sections 1–4 in Russian, then generate the image in this same answer. "
    "Do not ask for confirmation.\n"
    "Write the image prompt in English: the cell layout, each cell's content from your plan, the "
    "palette hex codes, and the rules: no people, no faces, no text, letters, numbers, signage, "
    "labels or logos.{cell_rule} Do not quote her Russian words in it.\n"
)


def _payload(data: dict[str, Any]) -> str:
    attach = "\n".join(
        f"{a['n']}. {a['file'].removeprefix('attach/')} — {a['what']}" for a in data["attachments"]
    )
    return (
        "## data.json\n\n```json\n"
        # Компактно: в чат идёт текст, а отступы удваивают объём (mood-4: 7,5K → 5,2K).
        + json.dumps(data, ensure_ascii=False, separators=(",", ":"))
        + "\n```\n\n"
        + passports_md(data)
        + "\n## Attached images, in this order\n\n"
        + (attach or "No images.")
        + "\n\n"
        + _now(data)
    )


def _replace_placeholder(prompt: str, payload: str) -> str:
    if not _PLACEHOLDER.search(prompt):
        return prompt.rstrip() + "\n\n" + payload
    return _PLACEHOLDER.sub(lambda _: payload, prompt)


def message(data: dict[str, Any]) -> str:
    """Промпт с данными вместо плейсхолдера: вставляется в чат одним сообщением."""
    return _replace_placeholder(prompt_text(), _payload(data))


def _now(data: dict[str, Any]) -> str:
    cell = data["photo"]["portrait_cell"]
    return NOW.format(
        cell="YES" if cell else "NO",
        cell_rule=(
            ' Call the empty cell "an empty solid #hex placeholder block", never "portrait".'
            if cell
            else ""
        ),
    )


def start_here(data: dict[str, Any]) -> str:
    """Промпт для случая «загрузили zip целиком»: данные лежат рядом в архиве."""
    note = (
        "This archive is the package of one questionnaire. Her data is in the files next to this "
        "one: `data.json` (her answers) and `passports.md` (style passports). The images in "
        "`attach/` are the quiz cards of the animals and plants she chose; if you cannot view "
        "images from the archive, rely on the text in `data.json`. Ignore `README.txt` (it is for "
        "the operator) and `message.md` (the same data as one message). Do not open or use "
        "anything from `photo/`: that is her portrait for manual pasting after generation.\n\n"
        + _now(data)
    )
    return _replace_placeholder(prompt_text(), note)


def readme(app_id: int, *, portrait: bool, attachments: int) -> str:
    photo_note = (
        "Внутри фото её лица (photo/portrait.jpg): никому не пересылай пакет и удали его после "
        "работы.\n"
        if portrait
        else ""
    )
    attach_note = "" if attachments else " (здесь их нет — пропусти)"
    zip_note = (
        "Zip целиком в ChatGPT не загружай: внутри её фото. Только путь через message.md."
        if portrait
        else "Если не хочется копировать: загрузи в чат этот zip целиком и напиши «Сделай по "
        "00_START_HERE.md».\nТексты ChatGPT прочитает, но карточки животных и растений внутри "
        "архива он не увидит."
    )
    paste_note = (
        "\n\nПотом скачай картинку (1024×1536) и вклей photo/portrait.jpg в пустую ячейку, без "
        "цветокоррекции и ретуши. В ChatGPT это фото не отправляй."
        if portrait
        else ""
    )
    return README.format(
        id=app_id,
        photo_note=photo_note,
        attach_note=attach_note,
        zip_note=zip_note,
        paste_note=paste_note,
    )


# ---- zip ----------------------------------------------------------------------------------------


def portrait_key(app: MoodboardApplication) -> str | None:
    """Ключ портрета для пакета: только при разрешении `portrait_use` и до обезличивания."""
    if not (app.answers.get("photo") or {}).get("portrait_use") or app.anonymized_at is not None:
        return None
    keys = {p["kind"]: p.get("key") for p in app.photos if p.get("key")}
    return keys.get("front") or keys.get("second")


def readable(app: MoodboardApplication) -> dict[str, Any] | None:
    """`data.json` пакета без файлов, для карточки CRM. Только анкеты v2.4."""
    if app.version != vocab.VERSION:
        return None
    return build_data(app, portrait=portrait_key(app) is not None)[0]


async def build(
    session: AsyncSession,
    storage: StorageProvider,
    app_id: int,
    *,
    moderator_id: int,
    moderator_ip: str | None,
) -> bytes:
    """Zip пакета. Только отправленная анкета v2.4. Портрет — только при разрешении
    `portrait_use` и до обезличивания; его выдача пишется в журнал CRM (`MOODBOARD_PHOTO_VIEW`)
    в транзакцию вызывающего."""
    app = await session.get(MoodboardApplication, app_id)
    if app is None:
        raise AppError("not_found", "Анкета не найдена.", 404)
    if app.status != MoodboardStatus.SUBMITTED:
        raise AppError("moodboard_package_unavailable", "Анкета ещё не отправлена.", 409)
    if app.version != vocab.VERSION:
        raise AppError(
            "moodboard_package_unavailable", "Пакет собирается только для анкет v2.4.", 409
        )
    key = portrait_key(app)
    photo = await storage.get(key) if key else None

    data, att = build_data(app, portrait=photo is not None)
    root = f"mood-{app.id}/"
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        texts = {
            "00_START_HERE.md": start_here(data),
            "README.txt": readme(app.id, portrait=photo is not None, attachments=len(att.items)),
            "message.md": message(data),
            "data.json": json.dumps(data, ensure_ascii=False, indent=2),
            "passports.md": passports_md(data),
        }
        for name, body in texts.items():
            z.writestr(root + name, body, zipfile.ZIP_DEFLATED)
        for _n, name, _what, card in att.items:
            z.writestr(root + "attach/" + name, _card(card), zipfile.ZIP_STORED)
        if photo is not None:
            z.writestr(root + "photo/portrait.jpg", photo, zipfile.ZIP_STORED)
    if photo is not None:
        audit_service.record(
            session,
            AdminAuditAction.MOODBOARD_PHOTO_VIEW,
            moderator_id=moderator_id,
            moderator_ip=moderator_ip,
            target_type="moodboard",
            target_id=app.id,
            reason="package:portrait",
        )
    return buf.getvalue()
