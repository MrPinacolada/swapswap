"""Спрос в Яндексе по теме SWAP 2.0 (вся Россия, регион 225): сколько раз в месяц ищут фразы
про «что надеть», гардероб, примерку и стилиста. Нужен ключ Wordstat API в `marketing/.env`
(тот же, что у `marketing/wordstat.py`). Квота 100 запросов в час; здесь 15 запросов.

Запуск из корня репо (хост searchapi.api.cloud.yandex.net из сети Claude не отвечает,
2026-11-06, поэтому запускает владелец):

    backend/.venv/bin/python docs/research/marketing-2026-11-06/wordstat_demand.py

Результат (числа и хвосты) вставить в `README.md` этого ресёрча, раздел про поисковый спрос.
"""

import pathlib
import sys
import time

ROOT = pathlib.Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "marketing"))
import wordstat  # noqa: E402

wordstat.CACHE = pathlib.Path.home() / ".cache" / "swap-wordstat-demand.json"
wordstat.CACHE.parent.mkdir(parents=True, exist_ok=True)

PHRASES = [
    "что надеть",
    "что надеть сегодня",
    "что надеть на свидание",
    "капсульный гардероб",
    "приложение для гардероба",
    "виртуальная примерочная",
    "примерить одежду онлайн",
    "примерка одежды нейросеть",
    "ии стилист",
    "стилист онлайн",
    "подобрать образ",
    "цветотип",
    "образ по знаку зодиака",
    "одежда по гороскопу",
    "с чем носить",
]

for ph in PHRASES:
    d = wordstat.top(ph, ["225"], 12)
    print(f"=== {ph} · Россия · всего {d.get('totalCount')} ===")
    for r in d.get("results", [])[:8]:
        print(f"  {int(r['count']):>8}  {r['phrase']}")
    time.sleep(0.3)
