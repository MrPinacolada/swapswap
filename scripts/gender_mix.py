#!/usr/bin/env python3
"""Сколько в ленте МУЖСКИХ вещей — по данным, которые уже есть, без правки нейромодели.

Зачем. Владелец попросил отклонять мужские вещи (2026-08-18). Отклонять — значит резать supply,
а supply это знаменатель метрики №1 (72ч-ликвидность) и узкое место альфы. Прежде чем вводить
запрет, надо знать цену: доля мужского в загрузках, и отдельно — в каких категориях она сидит.

Откуда данные. `visible_summary` (B-56, describe-first) пишется в `moderation_meta` при КАЖДОМ
вердикте: модель своими словами описывает, что видит, ДО того как узнает выбранную человеком
категорию. Она уже пишет «пара мужских кожаных туфель» — просто на это никто не смотрел.
Отдельной оси «пол» в схеме нет, поэтому считаем по тексту.

Что это НЕ. Не точный классификатор: модель упоминает пол не всегда, поэтому число —
ОЦЕНКА СНИЗУ. Порядок величины она даёт, и этого хватает, чтобы решить «резать или ранжировать».
Отдельной строкой печатается детское: мальчиковая одежда в SWAP разрешена и в запрет попасть
не должна (мама разбирает детский шкаф — ядро сценария), а по тексту описания эти случаи
смешиваются, и без разделения число врёт в опасную сторону.

    DATABASE_URL=postgresql+asyncpg://... python3 scripts/gender_mix.py
"""

from __future__ import annotations

import asyncio
import os
import re
import sys
from collections import Counter

# «мужская», «мужские», «мужской», «для мужчин». `\b` по началу слова, чтобы не ловить
# «замужем». Отрицания вроде «не мужская» здесь не отсекаются — при оценке снизу это шум
# в пределах погрешности, а усложнять регулярку значит делать вид, что это классификатор.
MENS = re.compile(r"\bмужск|\bмужчин", re.IGNORECASE)
# Мальчиковое отделяем ОТ мужского: это разрешённый детский гардероб, а не то, что просят резать.
BOYS = re.compile(r"\bмальчик|детск|подростк", re.IGNORECASE)

SQL = """
SELECT c.group_key,
       c.name,
       i.status::text,
       i.moderation_meta->>'visible_summary' AS summary
FROM items i
JOIN categories c ON c.id = i.category_id
WHERE i.moderation_meta ? 'visible_summary'
"""


async def main() -> int:
    url = os.environ.get("DATABASE_URL")
    if not url:
        print("нужен DATABASE_URL (postgresql+asyncpg://…)", file=sys.stderr)
        return 2

    from sqlalchemy import text
    from sqlalchemy.ext.asyncio import create_async_engine

    engine = create_async_engine(url)
    async with engine.connect() as conn:
        rows = (await conn.execute(text(SQL))).all()
    await engine.dispose()

    if not rows:
        print("вердиктов с описанием нет — считать нечего")
        return 0

    mens_by_cat: Counter[str] = Counter()
    total_by_cat: Counter[str] = Counter()
    mens = boys_only = live_mens = 0

    for group_key, cat_name, status, summary in rows:
        total_by_cat[f"{group_key} · {cat_name}"] += 1
        if not summary or not MENS.search(summary):
            continue
        if BOYS.search(summary):
            # «футболка для мальчика» — детское, под запрет не подпадает. Считаем отдельно,
            # иначе итог завышен ровно на разрешённые вещи.
            boys_only += 1
            continue
        mens += 1
        mens_by_cat[f"{group_key} · {cat_name}"] += 1
        if status in ("ACTIVE", "PENDING_ACCEPTANCE", "RESERVED"):
            live_mens += 1

    total = len(rows)
    print(f"вердиктов с описанием: {total}")
    print(f"похоже на мужское: {mens} ({mens / total:.1%}) — оценка СНИЗУ")
    print(f"из них сейчас в ленте: {live_mens}")
    print(f"детское/мальчиковое (в запрет НЕ попадает): {boys_only}")

    if mens_by_cat:
        print("\nгде сидит мужское:")
        for cat, n in mens_by_cat.most_common(12):
            share = n / total_by_cat[cat]
            print(f"  {n:>4}  из {total_by_cat[cat]:>4} ({share:>5.1%})  {cat}")
        print(
            "\nЕсли доля заметная — запрет режет supply, а не мусор. Тогда стоит сравнить с "
            "понижением в ранжировании: вещь остаётся, но в ленту женщинам не лезет."
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
