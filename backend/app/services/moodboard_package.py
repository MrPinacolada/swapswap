"""Пакет для генерации мудборда в ChatGPT (D-182, спека §10, решения владельца 14.10).

CRM отдаёт zip `mood-{id}/`: оператор вставляет `message.md` текстом в чат ChatGPT и прикладывает
картинки из `attach/` по порядку. Сам zip в ChatGPT не грузится: картинки внутри архива модель не
видит (ревью `docs/research/mood-2026-10-10/generation/review-2026-10-14.md` §4.1).

- `message.md` — промпт (`assets/moodboard/prompt-en.md`), в конце вместо плейсхолдера данные:
  `data.json`, справка (паспорта и миры-кандидаты), список вложений;
- `data.json` — те же данные отдельно, для отправки через API потом;
- `attach/` — первым её анфас (ChatGPT выбирает по нему мир из трёх и не рисует её, оператор
  вклеивает это фото в пустую ячейку), дальше карточки животных и растений, которые она выбрала;
- `README.txt` — шаги оператора.

Значения в `data.json` по-русски дословно, как видел человек; ключи по-английски под промпт.
Тексты вопросов — копия `frontend-landing/src/lib/moodboard/content.ts` (общего пакета у проектов
нет): поменялась формулировка на лендинге — поменяй и здесь. Контактов в пакете нет.
"""

from __future__ import annotations

import io
import json
import re
import zipfile
from functools import cache
from pathlib import Path
from typing import Any, Final

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError
from app.models.enums import AdminAuditAction, MoodboardStatus
from app.models.moodboard import MoodboardApplication
from app.services import audit_service
from app.services import moodboard_bridge as bridge
from app.services import moodboard_vocab as vocab
from app.services.storage import StorageProvider

ASSETS_DIR: Final = Path(__file__).resolve().parents[2] / "assets" / "moodboard"
PACKAGE_FORMAT: Final = "swap-moodboard/1"
# Сколько картинок прикладывать к одному сообщению, анфас включительно (ревью §4.1: лимиты
# ChatGPT на сообщение 10–20 по разным источникам, держим запас).
MAX_ATTACHMENTS: Final = 8

MARK: Final = {"love": "Нравится", "meh": "Нейтрально", "no": "Не моё"}
ASPIRATION: Final = {"me": "Это тоже я", "wish": "Хотела бы быть такой"}

_UNKNOWN: Final = "Не знаю, нет такой вещи под рукой"
DRAPING: Final[dict[str, tuple[str, dict[str, str]]]] = {
    "q1": ("Серебро или золото у лица выглядит чище?", {"silver": "Серебро", "gold": "Золото"}),
    "q2": ("Чёрный вплотную к лицу освежает или гасит?", {"fresh": "Освежает", "dull": "Гасит"}),
    "q3": (
        "Пыльная роза или шалфей у лица: гармонирует или делает уставшей?",
        {"fits": "Гармонирует", "tired": "Делает уставшей"},
    ),
    "q4": (
        "Яркий чистый цвет, фуксия или электрик: оживляет или забивает?",
        {"lively": "Оживляет", "kills": "Забивает"},
    ),
}

# Вопрос → (текст, варианты по буквам а–д). На экране варианты перемешивались, поэтому в пакет
# идут тексты, а не буквы.
QUESTIONS: Final[dict[str, tuple[str, tuple[str, ...]]]] = {
    "1": (
        "Когда ты чувствуешь себя наиболее собой, тебе ближе:",
        (
            "Живая, открытая, лёгкая",
            "Сексуальная и уверенная",
            "Спокойная и собранная",
            "Нежная и мягкая",
            "Свободная и немного дикая",
        ),
    ),
    "2": (
        "Когда ты хочешь произвести впечатление, тебе приятнее выглядеть как:",
        (
            "Очень красивая и женственная",
            "Яркая и запоминающаяся",
            "Сексуальная, но без очевидной демонстративности",
            "Необычная и интересная",
            "Спокойная, дорогая, собранная",
        ),
    ),
    "3": (
        "Что тебе важнее в одежде в обычной жизни:",
        (
            "Удобно и легко двигаться",
            "Подчёркивает фигуру",
            "Красиво даже без усилий",
            "Что-то необычное",
            "Одежда не отвлекает от жизни",
        ),
    ),
    "4": (
        "Одно главное ощущение от своего образа:",
        ("Свежесть", "Чувственность", "Лёгкость", "Уверенность", "Нежность"),
    ),
    "5": (
        "Что ближе по энергии:",
        (
            "Солнечная и тёплая",
            "Прохладная и спокойная",
            "Живая и искристая",
            "Глубокая и магнетичная",
            "Мягкая и обволакивающая",
        ),
    ),
    "6": (
        "Что ближе в женственности:",
        ("Мягкость", "Сексуальность", "Игривость", "Элегантность", "Естественность"),
    ),
    "7": (
        "Чего точно не хочешь в образе:",
        (
            "Слишком милой",
            "Слишком строгой",
            "Слишком сексуальной",
            "Слишком правильно и скучно",
            "Слишком эксцентрично",
        ),
    ),
}
# Тип ответа по таблице §2 промпта.
QUESTION_KIND: Final = {
    "1": "A",
    "2": "B",
    "3": "clothing_rule",
    "4": "A",
    "5": "A",
    "6": "A",
    "7": "D",
}

PLANTS: Final[dict[str, tuple[str, str]]] = {
    "anemone": (
        "Анемон",
        "живой, немного дикий, графичный, не слишком сладкий; в тёмной серединке характер и "
        "напряжение.",
    ),
    "poppy": (
        "Мак",
        "живой, яркий, чувственный и немного дерзкий; нежные лепестки, но цвет и форма дают силу.",
    ),
    "iris": (
        "Ирис",
        "собранный и сильный по форме, но женственный; сложность, немного странности и "
        "благородства без сладости.",
    ),
    "camellia": (
        "Камелия",
        "гладкие лепестки, чистая форма, женственность без хрупкости, спокойная чувственность, "
        "немного дорогая и собранная.",
    ),
    "ranunculus": (
        "Ранункулюс",
        "много мягких лепестков, живой объём, нежность без хрупкости, чувственный и тёплый, но не "
        "кукольный.",
    ),
    "magnolia": (
        "Магнолия",
        "крупная, мягкая, очень женственная, тёплая, но сильная и цельная; не девочковая, а "
        "чувственная и уверенная.",
    ),
    "protea": (
        "Протея",
        "крупная, скульптурная, немного дикая, очень сильная по форме; женственность есть, "
        "хрупкости и милоты нет.",
    ),
    "dahlia": (
        "Георгин",
        "много лепестков, но форма собранная и сильная; красота, плотность, немного драматичности "
        "без тяжести.",
    ),
    "clematis": (
        "Клематис",
        "лёгкий, живой, немного дикий, не сладкий; движение, открытость и характер.",
    ),
    "hellebore": (
        "Тёмный морозник",
        "спокойный и странный, сдержанный, немного магический, но не сказочный; мягкость, "
        "глубина, внутренняя сила.",
    ),
}
CAT_TYPES: Final = {
    "abyssinian": "Стройная и гладкая (абиссинский тип)",
    "somali": "Стройная и пушистая (сомалийский)",
    "british": "Округлая и плотная (британский)",
    "oriental": "Вытянутая и графичная (ориентальный)",
    "mainecoon": "Крупная и фактурная (мейн-кун)",
    "mixed": "Смешанный тип (беспородная / другая)",
}
FEATURES: Final = {
    "lines": "Линии тела и головы",
    "proportions": "Пропорции и масштаб",
    "gaze": "Взгляд",
    "pose": "Поза и манера держаться",
    "motion": "Плавность / резкость движения",
    "surface": "Шерсть, перья, поверхность",
    "silhouette": "Силуэт в пространстве",
    "other": "Другое",
}
SPACES: Final = {
    "forest": "Лес",
    "water": "Вода",
    "mountains": "Горы",
    "open": "Открытое пространство",
    "city": "Город",
    "home": "Дом и интерьер",
}
ENV_QUESTION: Final = (
    "Представь место, которое отражает тебя, а не просто подходит для отпуска. Выбери одно или два."
)

README: Final = """Пакет анкеты «Твой мудборд» №{id} для ChatGPT.
Внутри фото её лица: никому не пересылай пакет и удали его после работы.

1. Открой новый чат в ChatGPT (платный план). Лучше временный чат или чат с выключенной памятью,
   иначе ChatGPT перенесёт вкусы прошлой анкеты в эту.
2. Открой message.md, скопируй его целиком и вставь в сообщение.
3. Приложи к этому же сообщению картинки из папки attach/ по порядку номеров, 1-front.jpg первой.
   Сам zip, data.json и README не прикладывай.
4. Отправь. Проверь концепцию и список фрагментов: у каждого фрагмента должен быть ответ, из
   которого он взят. Правки проси по одному фрагменту: «замени фрагмент N на …, остальное не
   трогай».
5. Скачай картинку (1024×1536) и вклей attach/1-front.jpg в пустую ячейку, без цветокоррекции и
   ретуши.

data.json — те же данные отдельным файлом, для будущей отправки через API.
"""

# Плейсхолдер в конце промпта: «[PASTE BELOW … ]». В `message.md` на его место встают данные.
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


def _cap(s: str) -> str:
    return s[:1].upper() + s[1:]


# ---- data.json -------------------------------------------------------------------------------


def _direction_kind(mark: str | None) -> str:
    return {"love": "B", "meh": "neutral", "no": "D"}.get(str(mark), "neutral")


def _plant_kind(mark: str | None, aspiration: str | None) -> str:
    if mark == "love":
        return {"me": "A", "wish": "C"}.get(str(aspiration), "B")
    return "D" if mark == "no" else "neutral"


def _animal_type(slug: str, type_: str | None) -> str | None:
    if not type_:
        return None
    return CAT_TYPES.get(type_, type_) if slug == "koshka" else type_


class _Attachments:
    """Картинки для чата по порядку: номер, имя файла, подпись, байты."""

    def __init__(self) -> None:
        self.items: list[tuple[int, str, str, bytes]] = []

    def add(self, stem: str, what: str, data: bytes) -> int | None:
        if len(self.items) >= MAX_ATTACHMENTS:
            return None
        n = len(self.items) + 1
        self.items.append((n, f"{n}-{stem}.jpg", what, data))
        return n


def build_data(app: MoodboardApplication, front: bytes) -> tuple[dict[str, Any], _Attachments]:
    """`data.json` и вложения. Порядок вложений (ревью §4.2): анфас, животные «это я» (и тип
    кошки), растения «это тоже я», остальные растения с ❤️, одно животное «хочу», одно растение
    «хотела бы»; не больше `MAX_ATTACHMENTS`."""
    a = app.answers
    att = _Attachments()
    att.add(
        "front",
        "Её анфас: дневной свет, без фильтров. Для цветотипа и выбора мира; потом вклеивается в "
        "пустую ячейку.",
        front,
    )

    animals = a.get("animals") or {}
    me_slugs = [str(x.get("slug")) for x in animals.get("me") or []]

    def animal_rows(role: str) -> list[dict[str, Any]]:
        rows = []
        for i, pick in enumerate(animals.get(role) or []):
            slug = str(pick.get("slug"))
            if slug not in vocab.ANIMALS:
                continue
            name = _cap(vocab.ANIMALS[slug])
            image: int | None = None
            if role == "me":
                image = att.add(
                    f"animal-me-{slug}",
                    f"{name}, «Это я», карточка из анкеты",
                    _card(f"animal-{slug}.jpg"),
                )
                type_ = pick.get("type")
                if slug == "koshka" and type_ in CAT_TYPES:
                    att.add(
                        f"cat-type-{type_}",
                        f"Тип кошки: {CAT_TYPES[type_]}, её выбор",
                        _card(f"cat-{type_}.jpg"),
                    )
            elif i == 0 and slug not in me_slugs:
                image = att.add(
                    f"animal-wish-{slug}",
                    f"{name}, «Хочу такой образ»",
                    _card(f"animal-{slug}.jpg"),
                )
            rows.append(
                {"animal": name, "type": _animal_type(slug, pick.get("type")), "image": image}
            )
        return rows

    animals_me = animal_rows("me")

    order = (app.metaphor_order or {}).get("plants") or list(vocab.PLANTS)
    by_slug = {str(p.get("slug")): p for p in a.get("plants") or []}
    plant_images: dict[str, int | None] = {}
    for want in ("me", None):  # сначала «это тоже я», потом остальные ❤️
        for slug in order:
            p = by_slug.get(slug)
            if p and p.get("mark") == "love" and p.get("aspiration") == want and slug in PLANTS:
                stem = "plant-me" if want == "me" else "plant-love"
                what = f"{PLANTS[slug][0]}, «Нравится»" + (
                    " + «Это тоже я»" if want == "me" else ""
                )
                plant_images[slug] = att.add(f"{stem}-{slug}", what, _card(f"plant-{slug}.jpg"))
    animals_wish = animal_rows("wish")
    for slug in order:
        p = by_slug.get(slug)
        if p and p.get("mark") == "love" and p.get("aspiration") == "wish" and slug in PLANTS:
            what = f"{PLANTS[slug][0]}, «Нравится» + «Хотела бы быть такой»"
            plant_images[slug] = att.add(f"plant-wish-{slug}", what, _card(f"plant-{slug}.jpg"))
            break

    directions: list[dict[str, Any]] = []
    folded: dict[str, list[str]] = {}
    for d in sorted(a.get("directions") or [], key=lambda d: int(d.get("n", 0))):
        n = int(d.get("n", 0))
        title = vocab.DIRECTIONS.get(n, f"Направление {n}")
        comment = str(d.get("text") or "")
        ticked = list(d.get("chips") or [])
        if d.get("mark") != "love" and not comment and not ticked:
            folded.setdefault(MARK.get(str(d.get("mark")), "?"), []).append(title)
            continue
        row: dict[str, Any] = {
            "passport": n,
            "title": title,
            "mark": MARK.get(str(d.get("mark")), "?"),
            "comment": comment,
        }
        if ticked:
            row["ticked"] = ticked
        row["kind"] = _direction_kind(d.get("mark"))
        directions.append(row)

    plants = []
    for slug in order:
        p = by_slug.get(slug)
        if not p or slug not in PLANTS:
            continue
        name, card = PLANTS[slug]
        plants.append(
            {
                "plant": name,
                "card": card,
                "mark": MARK.get(str(p.get("mark")), "?"),
                "ticked": list(p.get("chips") or []),
                "comment": str(p.get("text") or ""),
                "aspiration": ASPIRATION.get(str(p.get("aspiration"))),
                "kind": _plant_kind(p.get("mark"), p.get("aspiration")),
                "image": plant_images.get(slug),
            }
        )

    draping = a.get("draping") or {}
    env = a.get("env") or {}
    questions = a.get("questions") or {}
    data: dict[str, Any] = {
        "package": PACKAGE_FORMAT,
        "application_id": app.id,
        "format": {"aspect": "2:3", "size": "1024x1536"},
        "photos": {"front_attached": True, "portrait_cell": True},
        "height_cm": app.height_cm,
        "computed": {
            "_note": "Calculated from her quiz answers only, without any reading of her face "
            "(bridge.py 2.2). Do not recompute. Liked directions are counted without reading "
            "conditions in the comments. Vote weights of directions 2, 5, 7, 8, 9, 14 are a draft.",
            **bridge.compute(a),
        },
        "attachments": [
            {"n": n, "file": f"attach/{name}", "what": what} for n, name, what, _ in att.items
        ],
        "draping": [
            {
                "q": text,
                "options": [*opts.values(), _UNKNOWN],
                "answer": opts.get(
                    str(draping.get(key)), _UNKNOWN if draping.get(key) == "unknown" else None
                ),
                "kind": "A",
            }
            for key, (text, opts) in DRAPING.items()
        ],
        "directions": directions,
        "directions_no_comment": folded,
        "questions": [
            {
                "id": int(qid),
                "q": text,
                "options": list(opts),
                "chosen": [
                    opts[vocab.QUESTION_LETTERS.index(x)]
                    for x in questions.get(qid) or []
                    if x in vocab.QUESTION_LETTERS
                ],
                "kind": QUESTION_KIND[qid],
            }
            for qid, (text, opts) in QUESTIONS.items()
        ],
        "animals": {
            "me": animals_me,
            "wish": animals_wish,
            "own": animals.get("own"),
            "features": [FEATURES[f] for f in animals.get("features") or [] if f in FEATURES],
            "feature_other": animals.get("feature_other"),
            "text": animals.get("text") or "",
            "kind": {"me": "A", "wish": "C", "own": "A"},
        },
        "plants": plants,
        "environment": {
            "q": ENV_QUESTION,
            "places": [
                {
                    "space": SPACES.get(str(s.get("space")), str(s.get("space"))),
                    "variety": _variety(str(s.get("space")), s.get("variety")),
                    "own": s.get("own"),
                }
                for s in env.get("spaces") or []
            ],
            "atmosphere": _cap(vocab.ATMOSPHERES.get(str(env.get("atmosphere")), "")) or None,
            "kind": "A",
        },
    }
    return data, att


def _variety(space: str, variety: Any) -> str | None:
    if variety == vocab.OWN_VARIETY:
        return "Своё"
    names = vocab.SPACES.get(space, ("", {}))[1]
    name = names.get(str(variety))
    return _cap(name) if name else None


# ---- справка ----------------------------------------------------------------------------------


def _palette(p: dict[str, Any]) -> str:
    return ", ".join(f"{c['name']} {c['hex']}" for c in p["palette"])


def references(data: dict[str, Any]) -> str:
    """Паспорта направлений с «Нравится» полностью, с «Не моё» и комментарием коротко, описания
    трёх миров-кандидатов (ревью §4.5: все 14 паспортов не давать, модель начнёт брать из чужих)."""
    pp = passports()
    out = ["## references.md", ""]
    liked = [d for d in data["directions"] if d["kind"] == "B"]
    rejected = [d for d in data["directions"] if d["kind"] == "D" and d["comment"]]
    out += ["### Паспорта направлений, которые ей понравились", ""]
    if not liked:
        out += ["Нет.", ""]
    for d in liked:
        p = pp[d["passport"]]
        out += [
            f"#### {p['n']}. {p['title']} ({p['title_alt']})",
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
    if rejected:
        out += ["### Направления «Не моё» с её комментарием", ""]
        for d in rejected:
            p = pp[d["passport"]]
            out += [
                f"#### {p['n']}. {p['title']}",
                f"- Ключевые слова: {', '.join(p['keywords'])}",
                f"- Палитра стиля: {_palette(p)}",
                f"- Её комментарий: «{d['comment']}»",
                "",
            ]
    out += ["### Миры-кандидаты (выбери ведущий из трёх, раздел 3 промпта)", ""]
    for i, c in enumerate(data["computed"]["world_candidates"], 1):
        line = f"#### {i}. {_cap(c['world'])} (доля {c['share']})"
        out += [line, c["description"]]
        sub = c.get("subtype")
        if sub:
            out.append(
                f"- Подвид: {sub['name']}"
                if sub["name"]
                else f"- Подвид: ничья {sub['score']}, выбери по анфасу и ответам"
            )
        out.append("")
    return "\n".join(out).rstrip() + "\n"


def message(data: dict[str, Any]) -> str:
    """Промпт с данными вместо плейсхолдера: вставляется в чат одним сообщением."""
    attach = "\n".join(
        f"{a['n']}. {a['file'].removeprefix('attach/')} — {a['what']}" for a in data["attachments"]
    )
    payload = (
        "## data.json\n\n```json\n"
        + json.dumps(data, ensure_ascii=False, indent=2)
        + "\n```\n\n"
        + references(data)
        + "\n## Attached images, in this order\n\n"
        + attach
        + "\n"
    )
    prompt = prompt_text()
    if not _PLACEHOLDER.search(prompt):
        return prompt.rstrip() + "\n\n" + payload
    return _PLACEHOLDER.sub(lambda _: payload, prompt)


# ---- zip ----------------------------------------------------------------------------------------


async def build(
    session: AsyncSession,
    storage: StorageProvider,
    app_id: int,
    *,
    moderator_id: int,
    moderator_ip: str | None,
) -> bytes:
    """Zip пакета. Только отправленная анкета с анфасом; выдача фото пишется в журнал CRM
    (`MOODBOARD_PHOTO_VIEW`, как просмотр карточки) в транзакцию вызывающего."""
    app = await session.get(MoodboardApplication, app_id)
    if app is None:
        raise AppError("not_found", "Анкета не найдена.", 404)
    if app.status != MoodboardStatus.SUBMITTED:
        raise AppError("moodboard_package_unavailable", "Анкета ещё не отправлена.", 409)
    front_key = next((p.get("key") for p in app.photos if p.get("kind") == "front"), None)
    if app.anonymized_at is not None or not front_key:
        raise AppError(
            "moodboard_package_unavailable", "Фото анкеты уже удалены: пакет не собрать.", 409
        )
    front = await storage.get(front_key)

    data, att = build_data(app, front)
    root = f"mood-{app.id}/"
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr(root + "README.txt", README.format(id=app.id), zipfile.ZIP_DEFLATED)
        z.writestr(root + "message.md", message(data), zipfile.ZIP_DEFLATED)
        z.writestr(
            root + "data.json", json.dumps(data, ensure_ascii=False, indent=2), zipfile.ZIP_DEFLATED
        )
        for _n, name, _what, blob in att.items:
            z.writestr(root + "attach/" + name, blob, zipfile.ZIP_STORED)
    audit_service.record(
        session,
        AdminAuditAction.MOODBOARD_PHOTO_VIEW,
        moderator_id=moderator_id,
        moderator_ip=moderator_ip,
        target_type="moodboard",
        target_id=app.id,
        reason="package:front",
    )
    return buf.getvalue()
