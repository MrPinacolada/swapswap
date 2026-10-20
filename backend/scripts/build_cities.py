"""Сборка справочника городов РФ `app/data/cities.json` из hflabs/city (CC BY-SA 4.0).

Запуск (из `backend/`):

    curl -sSL -o /tmp/city.csv https://raw.githubusercontent.com/hflabs/city/master/city.csv
    .venv/bin/python scripts/build_cities.py /tmp/city.csv

Что делаем с исходником (это и есть «изменено» для атрибуции, `app/data/cities.LICENSE.md`):
оставляем название, регион, координаты центра, часовой пояс и население; остальные поля
(индекс, КЛАДР, ФИАС, ОКАТО и т. п.) не берём. Название уникально: из одноимённых городов голое
имя у самого крупного, остальные — «Киров, Калужская обл.». Строка файла:
`[название, регион, широта, долгота, сдвиг UTC в часах, население]`.
"""

from __future__ import annotations

import csv
import json
import sys
from collections import defaultdict
from pathlib import Path

OUT = Path(__file__).resolve().parent.parent / "app" / "data" / "cities.json"


def _name(row: dict[str, str]) -> str:
    if row["city"]:
        return row["city"]
    if row["region_type"] == "г":  # Москва, Санкт-Петербург, Севастополь — города-регионы
        return row["region"]
    # Несколько городов Подмосковья лежат без поля `city`: «Московская обл, г Дмитров».
    tail = row["address"].rsplit(", ", 1)[-1]
    return tail.removeprefix("г ").strip()


def _region(row: dict[str, str]) -> str:
    kind, name = row["region_type"], row["region"]
    if kind == "обл":
        return name if "област" in name else f"{name} обл."
    if kind == "край":
        return f"{name} край"
    if kind == "г":
        return ""
    if kind == "Аобл":
        return f"{name} авт. обл."
    if kind == "АО":
        return name if "округ" in name else f"{name} АО"
    if kind == "Респ":
        # «Татарстан», «Крым» читаются сами; прилагательное без типа — нет («Удмуртская»).
        name = name.replace(" /Якутия/", " (Якутия)")
        return f"{name} Респ." if name.endswith("ая") else name
    return name  # «Чувашская Республика»: тип уже в имени


def build(src: Path) -> list[list[object]]:
    rows = list(csv.DictReader(src.open(encoding="utf-8")))
    groups: dict[str, list[dict[str, str]]] = defaultdict(list)
    for row in rows:
        groups[_name(row)].append(row)
    out: list[list[object]] = []
    for name, same in groups.items():
        same.sort(key=lambda r: -int(r["population"] or 0))
        for i, row in enumerate(same):
            region = _region(row)
            shown = name if i == 0 else f"{name}, {region or row['region']}"
            offset = int(row["timezone"].removeprefix("UTC"))
            out.append(
                [
                    shown,
                    region,
                    round(float(row["geo_lat"]), 4),
                    round(float(row["geo_lon"]), 4),
                    offset,
                    int(row["population"] or 0),
                ]
            )
    out.sort(key=lambda r: -int(r[5]))  # type: ignore[call-overload]
    names = [r[0] for r in out]
    if len(names) != len(set(names)):
        raise SystemExit("в справочнике остались одинаковые названия")
    return out


def main() -> None:
    if len(sys.argv) != 2:
        raise SystemExit(__doc__)
    data = build(Path(sys.argv[1]))
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(
        "[\n" + ",\n".join(json.dumps(r, ensure_ascii=False) for r in data) + "\n]\n",
        encoding="utf-8",
    )
    print(f"{OUT}: {len(data)} городов")


if __name__ == "__main__":
    main()
