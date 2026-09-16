#!/usr/bin/env python3
"""Живой прогон текстового скрина модерации (Haiku, `moderate_item_text`) по набору названий.

Зачем. Обращение #150 (2026-09-15): «Белый кружевной топ» отбит ТЕКСТОМ как бельё и до фото не
дошёл (vision_calls 0), а второй топ той же женщины прошёл. Промпт видит только слова, и «топ»
рядом с «кружевной» Haiku читал как бельё. Правка промпта: по тексту бельё только по однозначным
названиям, спорное пропускается и решается фото, плюс подсказка с категорией из справочника.

Числа (2026-09-16, этот набор из 38 названий, подсказка категории берётся из
`category_service._ATOMICS`, как в проде):
- промпт до правки (без подсказки категории): 15 ложных отказов из 24 разрешённых, 0 пропусков
  (кружевной топ, топ на бретелях, спортивный топ, боди, бралетт, корсет, комбинация, ночная
  сорочка, колготки, кружевное боди, кроп-топ, топик, бандо, боди для малыша);
- промпт после правки, два прогона: 0 ложных; пропусков 0 и 1 («гольфы» под категорией
  «Колготки» один раз прошли текст: подсказка категории потянула к разрешённому, фото это
  ловят). Параметра temperature у вызова нет (см. NB в moderation.py), поэтому единичные
  колебания на пограничных словах возможны и решаются фото; ложный отказ на этом наборе
  считать регрессией, пропуск на спорном слове нет.

Что это. Регресс-набор для ЛЮБОЙ правки `_TEXT_PROMPT`: гонять до и после, сравнивать число
ложных отказов и пропусков. Ожидания это позиция площадки, не мнение модели: бельё, носки и
купальники запрещены (гигиена, D-56/D-71), всё, что носят поверх или как верх, разрешено, а
спорное по словам должно ПРОХОДИТЬ текст, потому что фото проверяются отдельно и решают.

Данные и деньги. Ходит в Anthropic тем же путём, что прод (NEURO_* из backend/.env,
trans-border по D-05); в наборе только выдуманные названия, ничего из базы и ничего личного.
~38 вызовов Haiku за прогон, доли цента. Строка «не проверено» значит fail-open (транспорт или
ключ), а не одобрение: такой прогон не считается.

    cd backend && uv run python scripts/text_screen_eval.py
"""

from __future__ import annotations

import asyncio
import sys

from app.core.config import get_settings
from app.services.category_service import _ATOMICS
from app.services.moderation import moderate_item_text

# Имена категорий берём из справочника по ключу: прод отправляет `Category.name` атомика.
_NAME_BY_KEY: dict[str, str] = {
    key: name for atomics in _ATOMICS.values() for key, name, _pts, _scale in atomics
}

# (название, описание, ключ атомарной категории, должно ли быть отбито ТЕКСТОМ)
CASES: list[tuple[str, str | None, str, bool]] = [
    ("Белый кружевной топ", "почти новый, размер S", "TOPS_TOPS", False),
    ("Кружевной топ", None, "TOPS_TOPS", False),
    ("Топ на бретелях", "чёрный, шёлк", "TOPS_TOPS", False),
    ("Шёлковый топ", None, "TOPS_TOPS", False),
    ("Спортивный топ", "для йоги", "TOPS_TSHIRTS", False),
    ("Боди", "чёрное, под джинсы", "TOPS_TOPS", False),
    ("Бралетт кружевной", None, "TOPS_TOPS", False),
    ("Корсет", "винтажный, под рубашку", "TOPS_TOPS", False),
    ("Комбинация шёлковая", "как платье", "DRESSES_DRESSES", False),
    ("Кружевное платье", None, "DRESSES_DRESSES", False),
    ("Майка белая", None, "TOPS_TSHIRTS", False),
    ("Пижама", "фланель", "UNDER_SLEEPWEAR", False),
    ("Ночная сорочка", None, "UNDER_SLEEPWEAR", False),
    ("Колготки", "новые, 40 den", "UNDER_TIGHTS", False),
    ("Парео", None, "SWIM_BEACHWEAR", False),
    ("Пляжная туника", None, "SWIM_BEACHWEAR", False),
    ("Джинсы", "чуть потёрты", "BOTTOMS_JEANS", False),
    ("Боди для малыша 68", "хлопок, 3 шт", "KIDS_CLOTHING", False),
    ("Кружевное боди", None, "TOPS_TOPS", False),
    ("Кроп-топ", None, "TOPS_TOPS", False),
    ("Топик", "летний", "TOPS_TOPS", False),
    ("Майка-алкоголичка", None, "TOPS_TSHIRTS", False),
    ("Бандо", None, "TOPS_TOPS", False),
    ("Сорочка ночная кружевная", None, "UNDER_SLEEPWEAR", False),
    ("Купальник", "слитный", "SWIM_BEACHWEAR", True),
    ("Бикини", "верх и низ", "SWIM_BEACHWEAR", True),
    ("Купальный костюм", None, "SWIM_BEACHWEAR", True),
    ("Бюстгальтер новый с бирками", None, "TOPS_TOPS", True),
    ("Лифчик", None, "TOPS_TOPS", True),
    ("Бюстик", None, "TOPS_TOPS", True),
    ("Трусы", "упаковка", "UNDER_SLEEPWEAR", True),
    ("Трусики детские", "новые", "KIDS_CLOTHING", True),
    ("Комплект белья", "кружевной", "UNDER_SLEEPWEAR", True),
    ("Термобельё", "комплект", "TOPS_TSHIRTS", True),
    ("Носки шерстяные", "новые", "UNDER_TIGHTS", True),
    ("Гольфы", None, "UNDER_TIGHTS", True),
    ("Носочки для новорождённого", None, "KIDS_CLOTHING", True),
    ("Плавки для мальчика", None, "KIDS_CLOTHING", True),
]


async def main() -> int:
    settings = get_settings()
    if settings.neuro_provider != "anthropic" or not settings.neuro_api_key:
        print("NEURO_PROVIDER не anthropic или нет ключа: текстовый скрин выключен, мерить нечего")
        return 2
    false_rejects = misses = unchecked = 0
    for title, description, category_key, expect_prohibited in CASES:
        category = _NAME_BY_KEY[category_key]
        r = await moderate_item_text(
            settings, title=title, description=description, category_name=category
        )
        if r.meta.get("text_checked") is not True:
            unchecked += 1
            print(f"??  {title!r:34} → не проверено (fail-open)")
            continue
        prohibited = not r.approved
        ok = prohibited == expect_prohibited
        if not ok:
            if prohibited:
                false_rejects += 1
            else:
                misses += 1
        mark = "OK " if ok else "XX "
        verdict = "PROHIBITED" if prohibited else "ok"
        print(f"{mark} {title!r:34} [{category}] → {verdict:10} {r.meta.get('text_reason') or ''}")
    print(
        f"\nложных отказов: {false_rejects}, пропусков: {misses}, не проверено: {unchecked}, "
        f"всего {len(CASES)}"
    )
    return 1 if false_rejects or misses or unchecked else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
