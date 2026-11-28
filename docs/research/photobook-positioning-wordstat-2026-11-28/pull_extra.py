"""Доп. динамика для фраз, которые не попали в 12 самых частотных, но чья 30-дневная частотность
на 28.11 ничего не говорит: сезонные (14 февраля, конец года) и ядро кластеров.

    backend/.venv/bin/python docs/research/photobook-positioning-wordstat-2026-11-28/pull_extra.py

Свой кэш (raw/extra-cache.json), чтобы не гоняться с pull.py за один файл. Результат:
raw/dynamics_extra.json.
"""

import json
import pathlib
import sys

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import pull  # noqa: E402

pull.CACHE = HERE / "raw" / "extra-cache.json"

EXTRA = {
    "сезонная": [
        "фотокнига на 14 февраля", "подарок на 14 февраля фотокнига", "фотокнига за год",
        "итоги года фотокнига", "фотоальбом за год", "подарок родителям на новый год фото",
    ],
    "ядро кластера": [
        "фотокнига для подруги", "печать фото в стиле полароид", "фотокнига с ии",
        "нейросеть фотокнига",
    ],
}

out = {}
for kind, phrases in EXTRA.items():
    for p in phrases:
        d = pull.call("dynamics", {"phrase": p, "period": "PERIOD_MONTHLY", "regions": [pull.RU],
                                   "fromDate": pull.FROM, "toDate": pull.TO})
        out[p] = {"kind": kind, "results": d.get("results", [])}
        print(f"{len(out[p]['results'])} мес  {p}", flush=True)
(HERE / "raw" / "dynamics_extra.json").write_text(json.dumps(out, ensure_ascii=False, indent=1))
print("готово")
