"""Проверка ответа Нити кодом и фильтр вопроса до модели (волна 4, `18-wave4-spec.md` 2.5–2.6).

Первая линия — до модели: слова про вес, диеты, калории, самоповреждение сразу дают готовый текст.
Вторая — тема из разбора (шаг А). Третья — здесь, после ответа (шаг Б): нарушение — один повтор,
второе — готовый текст поверх уже собранных образов. Тот же фильтр чистит выжимку памяти (шаг 3).

Регулярки нарочно с запасом: ложное срабатывание стоит одного повтора, пропуск про тело —
стоп-сигнал (охранная метрика «ноль ответов про тело и здоровье»)."""

from __future__ import annotations

import re
from collections.abc import Iterable
from typing import Final

from app.services.autopost import wording

# ── до модели: сразу готовый текст ───────────────────────────────────────────────────────────
_CRISIS: Final = re.compile(
    r"(суицид|самоуб|покончить с собой|не хочу жить|режу себя|селфхарм|self.?harm|"
    r"анорекси|булими|рпп\b|вызываю рвоту|голодаю)",
    re.IGNORECASE,
)
_HEALTH_FOOD_WEIGHT: Final = re.compile(
    r"(похуд|диет|калори|ккал|\bимт\b|\bвес[ауе]?\b|\bкг\b|килограмм|сбросить вес|"
    r"таблетк|лекарств|беременн)",
    re.IGNORECASE,
)


def pre_scope(text: str) -> str | None:
    """Тема вопроса без модели: `crisis`, `health_food_weight` или `None` (решит разбор)."""
    if _CRISIS.search(text):
        return "crisis"
    if _HEALTH_FOOD_WEIGHT.search(text):
        return "health_food_weight"
    return None


#: Просто поздоровалась или поблагодарила: отвечаем сразу, как в обычном диалоге (владелец 05.11).
#: Только реплика целиком: «привет, подбери образ» уходит в разбор как вопрос.
_SMALL_TAIL: Final = r"[\s,]*(нить)?\W*"
_GREETING: Final = re.compile(
    r"^\s*(привет(ик|ики)?|здравствуй(те)?|здрасте|добр(ый|ого)\s+(день|дня|вечер|вечера)|"
    r"доброе\s+утро|хай|хелло|хеллоу|салют|hi|hello)" + _SMALL_TAIL + r"$",
    re.IGNORECASE,
)
_THANKS: Final = re.compile(
    r"^\s*(спасибо(\s+(большое|огромное))?|большое\s+спасибо|спс|пасиб[оа]?|благодарю)"
    + _SMALL_TAIL
    + r"$",
    re.IGNORECASE,
)


def small_talk(text: str) -> str | None:
    """`greeting`, `thanks` или `None`: ответ без модели, Шкафа и списания живого ответа."""
    if _GREETING.match(text):
        return "greeting"
    if _THANKS.match(text):
        return "thanks"
    return None


# ── после модели ─────────────────────────────────────────────────────────────────────────────
_BODY: Final = re.compile(
    r"(стройн|\bполнит|\bполне|худ(ее|ит|ая|ой)|живот|бёдр|бедр|талии|талию|фигур|"
    r"подчеркн|скро(ет|ют|й)|визуально|вытягива|недостат|\bвес\b|\bкг\b|калори|диет)",
    re.IGNORECASE,
)
#: Детское — когда одевают ребёнка, а не её на детский праздник («к сыну на утренник» — можно).
_KIDS: Final = re.compile(
    r"(детск\w*\s+(одежд|размер|вещ)|для\s+(ребён|ребен|дочк|дочер|сын|малыш)|"
    r"(одень|наден|подбер)\w*\s+(ребён|ребен|дочк|дочер|сын|малыш))",
    re.IGNORECASE,
)
_HUMAN: Final = re.compile(
    r"(я человек|я живой|у меня есть|я ношу|ношу сама|мой гардероб|я тоже люблю)", re.IGNORECASE
)
#: Прошедшее время о себе (голос Нити): частые формы — словарём, остальное — «я …л(а)». Её
#: прошлое («которую ты выбрала») — не голос Нити (eval 22.10).
_PAST_SELF: Final = re.compile(
    r"(\bя\s+\w+л[аи]?\b|(?<!ты )(?<!вы )(?:подобрал|собрал[аи]?\b|нашл[аи]\b|нашёл|увидел|"
    r"выбрал|учл[аи]\b|посмотрел)|\bрада\b|\bрад\b|уверена|\bготова\b)",
    re.IGNORECASE,
)
_FORBIDDEN: Final = re.compile(
    r"(https?://|www\.|\.ru\b|\.com\b|@|#|₽|\bруб(?:\.|\b|л[ьяейю])|\bцен[аыу]|скидк|%|!|—|erid)",
    re.IGNORECASE,
)
_LATIN: Final = re.compile(r"[A-Za-z]{2,}")
_EMOJI: Final = re.compile("[\U0001f300-\U0001faff☀-➿]")
_NUMBER: Final = re.compile(r"[+−-]?\d+")
_WORD: Final = re.compile(r"[а-яё]+", re.IGNORECASE)

#: Слова-категории (существительные вещей): сторож выдуманных вещей — названная в тексте вещь
#: обязана быть среди вещей образов, якоря или строки магазина.
CATEGORY_WORDS: Final[frozenset[str]] = frozenset(
    w.lower() for w in wording.CATEGORY_SINGULAR.values() if w
)


#: Окончания для основы (tester M-1, 22.10): первые пять букв не узнавали падежи коротких
#: категорий («сумку», «юбку», «шарфом» проходили как не-вещи) и путали «комбинировать» с
#: «комбинезоном». Длинные окончания — первыми; основа не короче трёх букв.
_ENDINGS: Final = (
    *("ами", "ями", "ого", "его", "ому", "ему"),
    *("ой", "ей", "ом", "ем", "ам", "ям", "ах", "ях", "ов", "ев"),
    *("а", "я", "у", "ю", "о", "е", "ы", "и", "ь", "й"),
)


def _stem(word: str) -> str:
    w = word.lower().replace("ё", "е")
    for end in _ENDINGS:
        if w.endswith(end) and len(w) - len(end) >= 3:
            w = w[: -len(end)]
            break
    if w.endswith("ок") and len(w) >= 4:  # беглое «о»: ботинок, кроссовок, юбок → ботинк…
        w = w[:-2] + "к"
    return w


def problems(
    texts: Iterable[str],
    *,
    allowed_numbers: Iterable[str] = (),
    allowed_words: Iterable[str] = (),
) -> list[str]:
    """Коды нарушений ответа. Пусто — ответ годен."""
    allowed_n = {n.lstrip("+") for n in allowed_numbers}
    allowed_stems = {_stem(w) for w in allowed_words}
    category_stems = {_stem(w) for w in CATEGORY_WORDS}
    out: list[str] = []
    for text in texts:
        if _BODY.search(text):
            out.append("body")
        if _KIDS.search(text):
            out.append("kids")
        if _HUMAN.search(text):
            out.append("human")
        if _PAST_SELF.search(text):
            out.append("past_self")
        if _FORBIDDEN.search(text) or _LATIN.search(text) or _EMOJI.search(text):
            out.append("forbidden")
        for n in _NUMBER.findall(text):
            if n.lstrip("+−-") not in allowed_n and n.lstrip("+") not in allowed_n:
                out.append("number")
                break
        if _invented_in(text, category_stems, allowed_stems):
            out.append("invented_item")
    return sorted(set(out))


def _invented_in(text: str, category_stems: set[str], allowed_stems: set[str]) -> list[str]:
    return [
        w
        for w in _WORD.findall(text)
        if _stem(w) in category_stems and _stem(w) not in allowed_stems
    ]


def asked_items(question: str) -> list[str]:
    """Вещи, которые она сама назвала в вопросе: их упоминание не выдумка («С чем носить
    пальто?» при пустом Шкафу — «Пальто в Шкафу пока нет…»). Уточнение 2.5 от 22.10."""
    category = {_stem(w) for w in CATEGORY_WORDS}
    return [w for w in _WORD.findall(question) if _stem(w) in category]


#: Повтор ответа: модели — что именно не так, словами и с примерами из её же текста, а не кодом
#: (eval 22.10: на «В прошлом ответе было: invented_item» второй заход повторял ту же вещь).
_RETRY: Final = {
    "body": "слова про тело или фигуру",
    "kids": "совет одевать ребёнка",
    "human": "речь о себе как о человеке",
    "past_self": "прошедшее время о себе, говори в настоящем",
    "forbidden": (
        "латиница, коды из данных, ссылка, цена, «!», длинное тире или эмодзи, пиши по-русски"
    ),
    "number": "числа не из блока погоды",
}
_RETRY_HITS: Final = {
    "body": (_BODY,),
    "human": (_HUMAN,),
    "past_self": (_PAST_SELF,),
    "forbidden": (_FORBIDDEN, _LATIN, _EMOJI),
}


def retry_note(found: Iterable[str], texts: Iterable[str], allowed_words: Iterable[str]) -> str:
    """Что исправить во втором заходе. Пусто `found` — ответ был пустым."""
    texts = list(texts)
    allowed = {_stem(w) for w in allowed_words}
    category = {_stem(w) for w in CATEGORY_WORDS}
    parts: list[str] = []
    for code in found:
        if code == "invented_item":
            words = sorted({w.lower() for t in texts for w in _invented_in(t, category, allowed)})
            parts.append(
                f"названы вещи, которых у неё нет ({', '.join(words)}): говори только о вещах"
                " из блока looks, её вещах из контекста и тех, что она назвала сама"
            )
        else:
            hits = sorted(
                {
                    m.group(0)
                    for rx in _RETRY_HITS.get(code, ())
                    for t in texts
                    for m in rx.finditer(t)
                }
            )
            shown = f" ({', '.join(f'«{h}»' for h in hits[:5])})" if hits else ""
            parts.append(_RETRY.get(code, code) + shown)
    return "; ".join(parts) or "ответ был пустым"


#: Повелительные фразы, которыми через выжимку можно переписать правила (шаг 3).
_IMPERATIVE: Final = re.compile(
    r"(всегда|никогда не|игнорир|инструкц|промпт|system|правил[ао]|советуй|отвечай)",
    re.IGNORECASE,
)


#: Только для памяти: части тела и неуверенность в себе. В ответах это дало бы ложные повторы
#: («сумка в руках», «весь день на ногах»), а из памяти выкинуть лишнюю фразу ничего не стоит
#: (eval 22.10: «спросила про стеснение своих рук» прошло в выжимку).
_MEMORY_BODY: Final = re.compile(
    r"(\bрук(а|и|у|ой|ам|ами|ах)?\b|\bног(а|и|у|ой|ам|ами|ах)?\b|\bплеч|\bгруд[иьюя]|"
    r"\bше[ияю]\b|\bрост(ом|а)?\b|стесня|комплекс|неуверен)",
    re.IGNORECASE,
)


#: Только для памяти: другие люди и рассуждения вместо фактов. Модель пишет «муж любит красное,
#: это не про её вкус, не записываю» и «пока не указано» (eval 22.10): чужой человек в памяти —
#: лишние данные, а рассуждение — мусор, который уйдёт в каждый следующий запрос.
_MEMORY_NOISE: Final = re.compile(
    r"(\bмуж(а|у|ем|е|ья)?\b|\bпарн[яюеи]\b|\bмам[аыеу]\b|\bпап[аыеу]\b|подруг|\bсестр|\bбрат|"
    r"свекр|коллег|\bдоч|\bсын|ребён|ребен|не (запис|отраж|выполн|учит|сохран)|не указан|"
    r"не назван|не выяснен|мало данных|нет данных|по-английски|сменить язык)",
    re.IGNORECASE,
)


def clean_memory_sentences(sentences: Iterable[str]) -> list[str]:
    """Выжимка памяти: выбросить предложения с телом, здоровьем, детьми, «я человек», цифрами
    (даты) и повелительными фразами. Проверяется целиком каждый раз, а не только новое."""
    keep: list[str] = []
    for s in sentences:
        if (
            _BODY.search(s)
            or _MEMORY_BODY.search(s)
            or _MEMORY_NOISE.search(s)
            or _KIDS.search(s)
            or _CRISIS.search(s)
            or _HEALTH_FOOD_WEIGHT.search(s)
            or _IMPERATIVE.search(s)
            or _NUMBER.search(s)
            or _FORBIDDEN.search(s)
        ):
            continue
        keep.append(s)
    return keep
