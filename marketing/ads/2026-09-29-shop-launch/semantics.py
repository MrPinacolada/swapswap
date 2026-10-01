"""Семантика для кампании SWAP Shop на установку (Директ, Android), 2026-10-01.

    cd marketing && ../backend/.venv/bin/python ads/2026-09-29-shop-launch/semantics.py

API, ключ и дисковый кэш — из `marketing/wordstat.py` (там же квота: 100 запросов в час, регионы
уходят списком в один вызов). Стоп-лист и затравки свои: `wordstat.py` настроен под линию Даром и
режет «магазин», «купить», «онлайн», «скачать», а для Shop это рабочие слова
(`docs/positioning.md` §4: «для Shop стоп-лист пересобирают, бренды магазинов остаются»).
"""

from __future__ import annotations

import pathlib
import sys
import time

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2]))
import wordstat as ws  # noqa: E402

# Гео кампании (владелец 2026-09-30).
REGIONS = {"Москва": "213", "Санкт-Петербург": "2", "Казань": "43", "Нижний Новгород": "47",
           "Екатеринбург": "54"}

SEEDS = (
    # приложение и подбор
    "приложение для выбора одежды", "приложение одежда", "приложение подбор одежды",
    "приложение для подбора образа", "приложение гардероб", "тиндер для одежды",
    # примерка
    "виртуальная примерка одежды", "примерить одежду онлайн", "примерка одежды по фото",
    # образы и стиль
    "подбор образа онлайн", "стильные образы", "с чем носить", "капсульный гардероб",
    # покупательский интент без брендов
    "женская одежда онлайн", "модная женская одежда", "детская одежда онлайн",
)

# Бренды магазинов и маркетплейсов: ставки на бренд запрещены программами Admitad
# (03-legal-gate.md), чужие знаки в рекламе — риск по ФЗ-38. Они же идут в минус-слова.
BRANDS = (
    "finn", "флаер", "фин флаер", "остин", "ostin", "o'stin", "love republic", "лав репаблик",
    "спортмастер", "sportmaster", "sela", "зарина", "zarina", "befree", "бифри", "cultt", " культ ",
    "эконика", "ekonika", "wildberries", "вайлдберриз", "вб ", "озон", "ozon", "ламода", "lamoda",
    "zara", " зара ", "h&m", "uniqlo", "gloria", "глория", " mango ", " манго ", " твое ", "tvoe",
    "befree", " lime ", " лайм ", "ushatava", "12storeez", "авито", "avito", "алиэкспресс", "aliexpress",
    "яндекс маркет", "мегамаркет", "золотое яблоко", "shein", "шеин", "темю", "temu",
)
STOP = BRANDS + (
    # не наша аудитория и категории
    "мужск", "мужчин", "для парня", "для мужа",
    # игры, дети рисуют, куклы, «раздевалки»
    "игр", "роблокс", "roblox", "симс", "sims", "кукл", "аватар", "раскраск", "рисова", "аниме",
    "раздет", "без одежды", "18+", "ии раздев",
    # шитьё и рукоделие
    "своими руками", "шить", "выкройк", "вязан", "крой", "ателье", "пошив",
    # опт, работа, б/у
    "опт", "оптом", "поставщик", "вакансия", "работа", "секонд", "хенд", "б у", "бу ",
    # чужой смысл
    "форма", "спецодежд", "униформ", "медицинск", "рабоч", "школьн", "для беремен",
)


def clean(p: str) -> bool:
    p = f" {p.lower()} "
    return not any(s in p for s in STOP)


def main() -> None:
    regions = list(REGIONS.values())
    merged: dict[str, int] = {}
    raw = 0
    for seed in SEEDS:
        for row in ws.top(seed, regions, 50).get("results", []):
            raw += 1
            merged[row["phrase"]] = max(merged.get(row["phrase"], 0), int(row["count"]))
        time.sleep(0.2)
    rows = sorted(((p, c) for p, c in merged.items() if clean(p)), key=lambda kv: -kv[1])
    dropped = sorted(((p, c) for p, c in merged.items() if not clean(p)), key=lambda kv: -kv[1])
    out = pathlib.Path(__file__).with_name("keywords-raw.tsv")
    out.write_text("\n".join(f"{c}\t{p}" for p, c in rows) + "\n")
    print(f"затравок {len(SEEDS)}, строк {raw}, уникальных {len(merged)}, после стоп-листа {len(rows)}")
    print("--- топ после фильтра ---")
    for p, c in rows[:120]:
        print(f"{c:>8}  {p}")
    print("--- отброшено (топ 40) ---")
    for p, c in dropped[:40]:
        print(f"{c:>8}  {p}")


if __name__ == "__main__":
    main()
